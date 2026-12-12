"""Shared guard used by every MCP tool.

Each tool independently validates the caller's token (passed in the MCP
request `_meta.authorization`, never as a tool argument, so it never reaches
a prompt), checks scopes and resource ownership, and applies any injected
faults. Failures are raised as ToolError with a stable `CODE: message` text.
"""
from __future__ import annotations

import anyio
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

from app.auth.rbac import can_call_tool
from app.auth.tokens import AuthenticationError, Principal, TokenValidator
from app.config import settings
from app.store.repository import faults

_validator: TokenValidator | None = None


def validator() -> TokenValidator:
    global _validator
    if _validator is None:
        _validator = TokenValidator(audience=settings.mcp_audience)
    return _validator


def principal_from(ctx: Context) -> Principal:
    meta = ctx.request_context.meta or {}
    token = meta.get("authorization") if isinstance(meta, dict) else None
    try:
        return validator().validate(token)
    except AuthenticationError as exc:
        raise ToolError(f"{exc.code}: {exc}") from None


async def guard(ctx: Context, tool: str, owner_employee_id: str | None) -> Principal:
    principal = principal_from(ctx)
    decision = can_call_tool(principal, tool, owner_employee_id)
    if not decision.allowed:
        raise ToolError(f"{decision.code}: {decision.reason}")
    await apply_faults(tool)
    return principal


async def apply_faults(tool: str) -> None:
    delay = faults.delays_s.get(tool)
    if delay:
        await anyio.sleep(delay)
    left = faults.fail_next.get(tool, 0)
    if left > 0:
        faults.fail_next[tool] = left - 1
        raise ToolError("TRANSIENT: backend temporarily unavailable")


def not_found(kind: str, ident: str) -> ToolError:
    return ToolError(f"NOT_FOUND: {kind} {ident} does not exist")
