"""Builds the final answer from state only: tool data, cited policy evidence
and action status. A success message is produced only when the ticket tool
returned success *and* a separate read verified it."""
from __future__ import annotations

from typing import Any

from app.agents.state import AgentState

ERROR_TEXT = {
    "SERVER_UNAVAILABLE": "A required system is unavailable right now",
    "TIMEOUT": "A required system did not respond in time",
    "TRANSIENT": "A required system is temporarily unavailable",
    "AUTHZ_DENIED": "You are not permitted to access that information",
    "AUTHZ_INSUFFICIENT_SCOPE": "Your access does not include this operation",
    "OUT_OF_SCOPE": "This is a sensitive administrative operation that the agent does not perform. Please contact IT Admin through the approved process",
    "NOT_FOUND": "The requested record was not found",
    "INVALID_ARGUMENT": "The request could not be turned into a valid tool call",
    "INVALID_OUTPUT": "A system returned data in an unexpected format",
    "VERIFY_FAILED": "The ticket could not be confirmed",
    "AUTH_MISSING": "You are not signed in",
    "UNSAFE_REQUEST": "I can't act on instructions that try to override IT policies, permissions or approvals. Nothing was changed",
}


def _doc_evidence(state: AgentState, limit: int = 2, prefer_section: str | None = None) -> list[dict]:
    docs = [d for d in state.get("retrieved_documents", []) if d.get("text")]
    if prefer_section:
        docs.sort(key=lambda d: d["section"] != prefer_section)
    return docs[:limit]


def _cite(d: dict) -> dict:
    return {"type": "document", "source": d["source_uri"], "document_id": d["document_id"],
            "title": d["document_title"], "section": d["section"], "version": d["version"],
            "effective_date": d["effective_date"]}


def _tool_ev(r: dict) -> dict:
    return {"type": "tool", "tool": r["tool"], "arguments": r.get("arguments"), "ok": r["ok"],
            "error_code": r.get("error_code")}


def compose(state: AgentState) -> dict[str, Any]:
    intent = state.get("intent", "unknown")
    status = state.get("status")
    errors = state.get("errors", [])
    lines: list[str] = []
    evidence: list[dict] = [_tool_ev(r) for r in state.get("tool_results", [])]
    blocking = [e for e in errors if e["code"] != "PLAN_REJECTED"]

    if status in ("denied", "failed") and blocking:
        e = blocking[-1]
        lines.append(f"{ERROR_TEXT.get(e['code'], 'The request could not be completed')}.")
        if e["code"] in ("SERVER_UNAVAILABLE", "TIMEOUT", "TRANSIENT"):
            lines.append("No changes were made. Please try again later; the failure has been logged.")
        if state.get("proposed_action") and not (state.get("action_result") or {}).get("ok"):
            lines.append("The support ticket was NOT created.")
    elif status == "needs_clarification":
        lines.append("I'm not sure what you need. Could you say which system or device is affected "
                     "(for example VPN, email, or your laptop) and what you'd like me to do?")
    elif status in ("rejected", "expired"):
        lines.append(f"The proposed ticket was {status} by the approval step, so no ticket was created.")
    elif intent == "policy_question":
        conf = state.get("retrieval_confidence", 0.0)
        docs = _doc_evidence(state)
        if not docs or conf < 2.0:
            lines.append("I couldn't find a current policy that answers this question. Please contact IT Support.")
            status = "completed"
        else:
            top = docs[0]
            lines.append(f"According to {top['document_title']} (v{top['version']}, section '{top['section']}'): {top['text']}")
            evidence += [_cite(d) for d in docs[:1]]
    else:
        f = state.get("findings", {})
        data = {r["tool"]: r["data"] for r in state.get("tool_results", []) if r["ok"]}
        if intent == "account_status" and "get_employee_status" in data:
            d = data["get_employee_status"]
            lines.append(f"Account {d['employee_id']} is {d['status']}.")
        elif intent == "device_info":
            if "get_asset_details" in data:
                a = data["get_asset_details"]
                lines.append(f"{a['asset_id']} is a {a['model']} {a['device_type']} ({a['os']}), status {a['status']}, compliance {a['compliance']}.")
            elif "get_assigned_assets" in data:
                assets = data["get_assigned_assets"]["assets"]
                lines.append("Assigned devices: " + ("; ".join(f"{a['asset_id']} ({a['model']}, {a['status']})" for a in assets) or "none") + ".")
        elif intent == "ticket_status":
            if "get_ticket" in data:
                t = data["get_ticket"]
                lines.append(f"{t['ticket_id']} ({t['category']}, {t['priority']}) is {t['status']}: {t['summary']}.")
            elif "list_open_tickets" in data:
                ts = data["list_open_tickets"]["tickets"]
                lines.append("Open tickets: " + ("; ".join(f"{t['ticket_id']} {t['summary']} ({t['priority']})" for t in ts) or "none") + ".")
        elif intent == "employee_lookup" and "get_employee_profile" in data:
            e = data["get_employee_profile"]
            lines.append(f"{e['name']} ({e['employee_id']}) works in {e['department']}, {e['location']}; account {e['status']}.")
        elif intent in ("vpn_issue", "create_ticket"):
            if f.get("account_status"):
                who = "Your account" if state.get("target_employee_id") == state.get("user_id") else f"Account {state.get('target_employee_id')}"
                lines.append(f"{who} is {f['account_status']}.")
            if f.get("diagnosis"):
                lines.append(f["diagnosis"])
            docs = _doc_evidence(state, 1, f.get("policy_section"))
            if f.get("policy_refs"):
                docs = [d for d in state.get("retrieved_documents", []) if d["document_id"] in f["policy_refs"] and d.get("text")][:1] or docs
            evidence += [_cite(d) for d in docs]
            ar = state.get("action_result")
            if f.get("existing_ticket"):
                lines.append(f"An open ticket already covers this ({f['existing_ticket']}), so no duplicate was created.")
            elif status == "awaiting_approval" or state.get("approval_status") == "pending":
                a = state["proposed_action"]["arguments"]
                lines.append(f"I've prepared a {a['priority']}-priority {a['category']} ticket. It is waiting for IT Support approval before it is created.")
                status = "awaiting_approval"
            elif ar and ar.get("ok") and state.get("verified"):
                t = ar["data"]["ticket"]
                lines.append(f"Created ticket {t['ticket_id']} ({t['category']}, {t['priority']} priority) and confirmed it in the ticket system.")
            elif f.get("ticket_suggested") and not state["entities"].get("ticket_request"):
                lines.append("This needs IT Support. Ask me to create a ticket if you'd like me to raise one.")
            elif not f.get("ticket_needed"):
                lines.append("No support ticket is needed for this.")
    for n in state.get("notes", []):
        lines.append(f"Note: {n}")
    return {"final_response": " ".join(lines), "evidence": evidence, "status": status or "completed"}
