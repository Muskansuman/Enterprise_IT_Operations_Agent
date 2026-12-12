"""MCP client used by the agent.

Responsibilities:
- discover tools from each server and keep their JSON schemas;
- validate arguments against the schema *before* calling (unknown fields are
  rejected, matching `additionalProperties: false` in the tool contract);
- attach the caller's service token in `_meta.authorization`;
- enforce a per-call timeout;
- retry only transient failures (server unavailable, timeout, TRANSIENT), with
  bounded attempts and backoff; never retry auth denials or invalid arguments;
- validate structured output against the tool's output schema;
- return a typed ToolOutcome so callers can never mistake a failure for success.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

import anyio
import jsonschema
from mcp import Client
from mcp.server.mcpserver import MCPServer

from app.config import settings
from app.store.repository import faults

TRANSIENT_CODES = {"SERVER_UNAVAILABLE", "TIMEOUT", "TRANSIENT"}


@dataclass
class ToolOutcome:
    tool: str
    ok: bool
    data: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    attempts: int = 0
    latency_ms: float = 0.0
    server: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


@dataclass
class _ToolSpec:
    server_name: str
    input_schema: dict
    output_schema: dict | None
    description: str


def _strict(schema: dict) -> dict:
    s = dict(schema)
    s.setdefault("additionalProperties", False)
    return s


def _parse_error(text: str) -> tuple[str, str]:
    # Server texts look like "Error executing tool X: CODE: message"
    body = text.split(": ", 1)[1] if text.startswith("Error executing tool") and ": " in text else text
    head, _, rest = body.partition(": ")
    if re.fullmatch(r"[A-Z][A-Z_]+", head):
        return head, rest or head
    if "validation error" in text.lower() or "rejected arguments" in text.lower():
        return "INVALID_ARGUMENT", "Arguments failed server-side validation"
    return "TOOL_ERROR", "The tool reported an error"


class MCPToolClient:
    def __init__(self, servers: dict[str, MCPServer | Any]):
        """servers: name -> MCPServer instance (in-process), URL string or StdioServerParameters."""
        self.servers = servers
        self.tools: dict[str, _ToolSpec] = {}

    async def discover(self) -> dict[str, _ToolSpec]:
        for name, target in self.servers.items():
            async with Client(target) as client:
                listing = await client.list_tools()
                for t in listing.tools:
                    self.tools[t.name] = _ToolSpec(name, t.input_schema, t.output_schema, t.description or "")
        return self.tools

    def validate_arguments(self, tool: str, arguments: dict[str, Any]) -> str | None:
        spec = self.tools.get(tool)
        if spec is None:
            return f"Unknown tool '{tool}'"
        try:
            jsonschema.validate(arguments, _strict(spec.input_schema))
        except jsonschema.ValidationError as exc:
            return f"{'/'.join(map(str, exc.path)) or 'arguments'}: {exc.message}"
        return None

    async def call(self, tool: str, arguments: dict[str, Any], token: str) -> ToolOutcome:
        if not self.tools:
            await self.discover()
        start = time.perf_counter()
        spec = self.tools.get(tool)
        if spec is None:
            return ToolOutcome(tool, False, error_code="UNKNOWN_TOOL", error_message=f"Tool '{tool}' is not registered")
        problem = self.validate_arguments(tool, arguments)
        if problem:
            return ToolOutcome(tool, False, error_code="INVALID_ARGUMENT", error_message=problem, server=spec.server_name)

        outcome = ToolOutcome(tool, False, server=spec.server_name)
        for attempt in range(1, settings.tool_max_attempts + 1):
            outcome.attempts = attempt
            code, message, data = await self._call_once(spec, tool, arguments, token)
            if code is None:
                outcome.ok, outcome.data = True, data
                break
            outcome.error_code, outcome.error_message = code, message
            if code not in TRANSIENT_CODES:
                break
            if attempt < settings.tool_max_attempts:
                await anyio.sleep(settings.tool_backoff_s * (2 ** (attempt - 1)))
        outcome.latency_ms = round((time.perf_counter() - start) * 1000, 1)
        return outcome

    async def _call_once(self, spec: _ToolSpec, tool: str, arguments: dict, token: str):
        if spec.server_name in faults.unavailable:
            return "SERVER_UNAVAILABLE", f"MCP server '{spec.server_name}' is unreachable", None
        try:
            with anyio.fail_after(settings.tool_timeout_s):
                async with Client(self.servers[spec.server_name]) as client:
                    meta = {"authorization": f"Bearer {token}"} if token else None
                    result = await client.call_tool(tool, arguments, meta=meta)
        except TimeoutError:
            return "TIMEOUT", f"Tool '{tool}' exceeded {settings.tool_timeout_s}s", None
        except (OSError, anyio.BrokenResourceError, anyio.ClosedResourceError):
            return "SERVER_UNAVAILABLE", f"MCP server '{spec.server_name}' is unreachable", None
        if result.is_error:
            text = " ".join(getattr(c, "text", "") for c in result.content)
            code, msg = _parse_error(text)
            return code, msg, None
        data = result.structured_content
        if spec.output_schema is not None:
            try:
                jsonschema.validate(data, spec.output_schema)
            except jsonschema.ValidationError as exc:
                return "INVALID_OUTPUT", f"Tool output failed schema validation: {exc.message}", None
        return None, None, data


def default_servers() -> dict[str, MCPServer]:
    from app.mcp.servers import asset, employee, ticket
    return {"employee": employee.server, "asset": asset.server, "ticket": ticket.server}
