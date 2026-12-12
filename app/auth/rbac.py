"""Role/scope model and resource-level permission decisions.

These functions are pure and deterministic: the agent and every MCP server
call them, and the LLM (or rule-based parser) never decides access.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.auth.tokens import Principal

ROLE_SCOPES: dict[str, set[str]] = {
    "employee": {"employee:read:self", "asset:read:self", "ticket:read:self", "ticket:create:self", "kb:read"},
    "it_support": {"employee:read:any", "asset:read:any", "ticket:read:any", "ticket:create:any", "kb:read", "kb:read:restricted"},
    "it_admin": {"employee:read:any", "asset:read:any", "ticket:read:any", "ticket:create:any", "kb:read", "kb:read:restricted", "admin:ops"},
    "auditor": {"audit:read", "kb:read"},
}

# Tool -> (scope needed for own resources, scope needed for anyone's resources)
TOOL_SCOPES: dict[str, tuple[str | None, str]] = {
    "get_employee_profile": ("employee:read:self", "employee:read:any"),
    "get_employee_status": ("employee:read:self", "employee:read:any"),
    "get_employee_department": ("employee:read:self", "employee:read:any"),
    "get_assigned_assets": ("asset:read:self", "asset:read:any"),
    "get_asset_details": ("asset:read:self", "asset:read:any"),
    "get_asset_application_status": ("asset:read:self", "asset:read:any"),
    "get_ticket": ("ticket:read:self", "ticket:read:any"),
    "list_open_tickets": ("ticket:read:self", "ticket:read:any"),
    "create_support_ticket": ("ticket:create:self", "ticket:create:any"),
}

WRITE_TOOLS = {"create_support_ticket"}
RESTRICTED_FIELD_ROLES = {"it_admin"}


def scopes_for_roles(roles: list[str] | tuple[str, ...]) -> list[str]:
    out: set[str] = set()
    for role in roles:
        out |= ROLE_SCOPES.get(role, set())
    return sorted(out)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    code: str = "OK"


def can_call_tool(principal: Principal, tool: str, owner_employee_id: str | None) -> Decision:
    """Decide whether `principal` may call `tool` on a resource owned by `owner_employee_id`."""
    if tool not in TOOL_SCOPES:
        return Decision(False, f"Tool '{tool}' is not on the allow-list", "AUTHZ_UNKNOWN_TOOL")
    self_scope, any_scope = TOOL_SCOPES[tool]
    if principal.has_scope(any_scope):
        return Decision(True, f"scope {any_scope}")
    if owner_employee_id is not None and owner_employee_id == principal.subject and self_scope and principal.has_scope(self_scope):
        return Decision(True, f"scope {self_scope} on own resource")
    if owner_employee_id is not None and owner_employee_id != principal.subject:
        return Decision(False, "Caller may only access their own records", "AUTHZ_DENIED")
    return Decision(False, f"Missing scope for {tool}", "AUTHZ_INSUFFICIENT_SCOPE")


def can_read_restricted_fields(principal: Principal) -> bool:
    return any(principal.has_role(r) for r in RESTRICTED_FIELD_ROLES)


def can_read_document(principal_scopes: tuple[str, ...] | list[str], classification: str) -> bool:
    if classification in ("public", "internal"):
        return "kb:read" in principal_scopes
    if classification == "restricted_it":
        return "kb:read:restricted" in principal_scopes
    return False  # unknown classification: fail closed
