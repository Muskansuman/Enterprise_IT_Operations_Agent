"""Temporal workflows for durable ticket creation with an approval wait.

Workflow code is deterministic: it only waits for signals/timers and calls
activities. All I/O (MCP calls) happens in activities, which carry bounded
retry policies; the ticket write is idempotent via a key derived from the
workflow ID, so activity retries or workflow replays never duplicate tickets.

Run a worker with:  python scripts/run_temporal_worker.py  (needs TEMPORAL_ADDRESS)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from app.auth.rbac import scopes_for_roles
    from app.auth.tokens import Principal, exchange_for_mcp_token


@dataclass
class TicketRequest:
    request_id: str
    requested_by: str
    arguments: dict[str, Any]
    approval_timeout_s: int = 24 * 3600


@dataclass
class ApprovalSignal:
    decision: str            # "approved" | "rejected"
    approver_id: str
    approver_roles: list[str] = field(default_factory=list)
    comment: str | None = None


@dataclass
class ActivityInput:
    actor_id: str
    actor_roles: list[str]
    tool: str
    arguments: dict[str, Any]


NON_RETRYABLE = ["AUTHZ_DENIED", "AUTHZ_INSUFFICIENT_SCOPE", "INVALID_ARGUMENT", "NOT_FOUND", "AUTH_EXPIRED"]


async def _call_tool(inp: ActivityInput) -> dict:
    from app.mcp.client import MCPToolClient, default_servers  # imported in the activity worker only
    client = MCPToolClient(default_servers())
    principal = Principal(inp.actor_id, tuple(inp.actor_roles), tuple(scopes_for_roles(inp.actor_roles)), "")
    outcome = await client.call(inp.tool, inp.arguments, exchange_for_mcp_token(principal))
    if not outcome.ok:
        # The error code becomes the type, so the retry policy skips non-retryable ones.
        raise ApplicationError(outcome.error_message or "tool failed", type=outcome.error_code,
                               non_retryable=outcome.error_code in NON_RETRYABLE)
    return outcome.data or {}


@activity.defn
async def create_ticket_activity(inp: ActivityInput) -> dict:
    return await _call_tool(inp)


@activity.defn
async def verify_ticket_activity(inp: ActivityInput) -> dict:
    return await _call_tool(inp)


ACTIVITY_RETRY = RetryPolicy(initial_interval=timedelta(seconds=1), backoff_coefficient=2.0,
                             maximum_attempts=4, non_retryable_error_types=NON_RETRYABLE)


@workflow.defn
class CreateSupportTicketWorkflow:
    def __init__(self) -> None:
        self._approval: ApprovalSignal | None = None
        self._status = "awaiting_approval"
        self._ticket: dict | None = None

    @workflow.signal
    def approve(self, signal: ApprovalSignal) -> None:
        if self._approval is None:
            self._approval = signal

    @workflow.query
    def status(self) -> dict:
        return {"status": self._status, "ticket": self._ticket}

    @workflow.run
    async def run(self, req: TicketRequest) -> dict:
        try:
            await workflow.wait_condition(lambda: self._approval is not None,
                                          timeout=timedelta(seconds=req.approval_timeout_s))
        except TimeoutError:
            self._status = "expired"
            return self.status()
        a = self._approval
        valid = (a.decision == "approved" and a.approver_id != req.requested_by
                 and bool(set(a.approver_roles) & {"it_support", "it_admin"}))
        if not valid:
            self._status = "rejected"
            return self.status()
        args = dict(req.arguments)
        args["idempotency_key"] = f"{workflow.info().workflow_id}:create_support_ticket"
        self._status = "creating"
        result = await workflow.execute_activity(
            create_ticket_activity, ActivityInput(a.approver_id, a.approver_roles, "create_support_ticket", args),
            start_to_close_timeout=timedelta(seconds=30), retry_policy=ACTIVITY_RETRY)
        ticket = result["ticket"]
        check = await workflow.execute_activity(
            verify_ticket_activity, ActivityInput(a.approver_id, a.approver_roles, "get_ticket", {"ticket_id": ticket["ticket_id"]}),
            start_to_close_timeout=timedelta(seconds=30), retry_policy=ACTIVITY_RETRY)
        self._ticket = ticket
        self._status = "completed" if check.get("ticket_id") == ticket["ticket_id"] else "verify_failed"
        return self.status()
