"""Typed agent state. Holds no tokens or secrets: those travel in the
LangGraph run config (`configurable.mcp_token`), which is never checkpointed."""
from __future__ import annotations

from typing import Any, Literal, TypedDict

Intent = Literal[
    "vpn_issue", "account_status", "device_info", "policy_question", "ticket_status",
    "create_ticket", "employee_lookup", "admin_operation", "unknown",
]

Status = Literal["completed", "awaiting_approval", "denied", "failed", "needs_clarification", "rejected", "expired"]


class ToolCall(TypedDict):
    tool: str
    arguments: dict[str, Any]
    purpose: str


class AgentState(TypedDict, total=False):
    request_id: str
    user_id: str
    user_roles: list[str]
    user_scopes: list[str]
    user_request: str

    intent: Intent
    entities: dict[str, Any]
    target_employee_id: str

    retrieved_documents: list[dict[str, Any]]
    retrieval_confidence: float
    graph_facts: list[dict[str, Any]]
    notes: list[str]                    # caveats shown to the user (stale docs, ignored instructions)

    pending_reads: list[ToolCall]
    selected_tool: str
    tool_arguments: dict[str, Any]
    tool_result: dict[str, Any]
    tool_results: list[dict[str, Any]]  # every outcome, in order

    findings: dict[str, Any]
    proposed_action: dict[str, Any] | None
    approval_required: bool
    approval_status: Literal["not_required", "pending", "approved", "rejected", "expired"]
    approval: dict[str, Any]
    action_result: dict[str, Any] | None
    verified: bool

    errors: list[dict[str, str]]
    status: Status
    final_response: str
    evidence: list[dict[str, Any]]
