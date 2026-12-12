"""Workflow planning and plan validation.

The planner proposes read-only tool calls. Whatever proposes them (these
rules, or an LLM), `validate_plan` enforces the boundary in code: only
allow-listed read tools, only for the authorised target, only with scopes the
caller holds. Write actions are never planned here; they are built by
`prepare_action` and go through approval.
"""
from __future__ import annotations

from typing import Protocol

from app.agents.state import AgentState, ToolCall
from app.auth.rbac import TOOL_SCOPES, WRITE_TOOLS, can_call_tool
from app.auth.tokens import Principal

READ_TOOLS = set(TOOL_SCOPES) - WRITE_TOOLS


class Planner(Protocol):
    def plan(self, state: AgentState) -> list[ToolCall]: ...


def _call(tool: str, purpose: str, **arguments) -> ToolCall:
    return {"tool": tool, "arguments": arguments, "purpose": purpose}


class RuleBasedPlanner:
    def plan(self, state: AgentState) -> list[ToolCall]:
        intent = state["intent"]
        ents = state.get("entities", {})
        target = state["target_employee_id"]
        calls: list[ToolCall] = []
        if intent in ("vpn_issue", "create_ticket"):
            calls.append(_call("get_employee_status", "Is the account active?", employee_id=target))
            calls.append(_call("get_assigned_assets", "Which devices are assigned?", employee_id=target))
            app = ents.get("application")
            if app:
                assets = [f["assetId"] for f in state.get("graph_facts", []) if f.get("appName") == app]
                if ents.get("asset_id"):
                    assets = [ents["asset_id"]]
                for asset_id in assets:
                    calls.append(_call("get_asset_application_status", f"Live {app} status on {asset_id}",
                                       asset_id=asset_id, application_name=app))
            calls.append(_call("list_open_tickets", "Avoid duplicate tickets", employee_id=target))
        elif intent == "account_status":
            calls.append(_call("get_employee_status", "Account status", employee_id=target))
        elif intent == "device_info":
            if ents.get("asset_id"):
                calls.append(_call("get_asset_details", "Device details", asset_id=ents["asset_id"]))
            else:
                calls.append(_call("get_assigned_assets", "Assigned devices", employee_id=target))
        elif intent == "ticket_status":
            if ents.get("ticket_id"):
                calls.append(_call("get_ticket", "Ticket details", ticket_id=ents["ticket_id"]))
            else:
                calls.append(_call("list_open_tickets", "Open tickets", employee_id=target))
        elif intent == "employee_lookup":
            calls.append(_call("get_employee_profile", "Directory profile", employee_id=target))
        return calls


def validate_plan(calls: list[ToolCall], principal: Principal, target: str) -> tuple[list[ToolCall], list[dict]]:
    accepted, rejected = [], []
    for c in calls:
        tool, args = c.get("tool"), c.get("arguments", {})
        if tool not in READ_TOOLS:
            rejected.append({"code": "PLAN_REJECTED", "message": f"'{tool}' is not an allowed read tool"})
            continue
        if "employee_id" in args and args["employee_id"] != target:
            rejected.append({"code": "PLAN_REJECTED", "message": f"{tool} targets an employee outside this request"})
            continue
        owner = args.get("employee_id", target)
        if not can_call_tool(principal, tool, owner).allowed:
            rejected.append({"code": "PLAN_REJECTED", "message": f"caller lacks permission for {tool}"})
            continue
        accepted.append(c)
    return accepted, rejected
