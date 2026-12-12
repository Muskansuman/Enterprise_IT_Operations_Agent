"""Conditional-edge functions. Pure functions of state, unit-tested directly."""
from __future__ import annotations

from app.agents.state import AgentState

TERMINAL = {"denied", "failed", "rejected", "expired", "needs_clarification"}


def _stopped(state: AgentState) -> bool:
    return state.get("status") in TERMINAL


def after_authenticate(state: AgentState) -> str:
    return "record_audit_event" if _stopped(state) else "authorize_request"


def after_authorize(state: AgentState) -> str:
    return "record_audit_event" if _stopped(state) else "retrieve_documents"


def after_plan(state: AgentState) -> str:
    return "select_tool" if state.get("pending_reads") else "diagnose"


def after_read(state: AgentState) -> str:
    if _stopped(state):
        return "record_audit_event"
    return "select_tool" if state.get("pending_reads") else "diagnose"


def after_diagnose(state: AgentState) -> str:
    return "prepare_action" if state.get("findings", {}).get("ticket_needed") else "record_audit_event"


def after_prepare(state: AgentState) -> str:
    if _stopped(state) or not state.get("proposed_action"):
        return "record_audit_event"
    return "request_approval" if state.get("approval_required") else "execute_write_tool"


def after_approval(state: AgentState) -> str:
    return "execute_write_tool" if state.get("approval_status") == "approved" else "record_audit_event"


def after_write(state: AgentState) -> str:
    return "record_audit_event" if _stopped(state) else "verify_action"


def after_verify(state: AgentState) -> str:
    return "record_audit_event"
