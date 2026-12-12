"""Graph nodes. Each node is a small function of (state, config) -> partial update.

Runtime dependencies (MCP client, retriever, knowledge graph, audit log,
parser, planner) are injected through `AgentRuntime`, not stored in state.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt

from app.agents.parser import IntentParser, RuleBasedParser
from app.agents.planner import Planner, RuleBasedPlanner, validate_plan
from app.agents.state import AgentState
from app.audit.log import AuditLog
from app.auth.rbac import can_call_tool
from app.auth.tokens import Principal
from app.config import settings
from app.mcp.client import MCPToolClient
from app.ontology.graph import KnowledgeGraph
from app.rag.ingestion import looks_like_injection
from app.rag.retrieval import HybridRetriever, keyword_coverage

APPROVER_ROLES = {"it_support", "it_admin"}
APPROVAL_TTL_S = 24 * 3600
RETRIEVAL_MIN_BM25 = 2.0

# Live VPN status -> (ticket needed, category, priority, policy section, advice)
VPN_RULES: dict[str, tuple[bool, str, str, str, str]] = {
    "certificate_expired": (True, "network", "medium", "Certificate errors",
                            "The device's VPN machine certificate has expired. Only IT Support can re-issue it."),
    "blocked": (True, "security", "high", "Blocked devices",
                "The device is blocked from VPN because it failed a compliance check or is locked."),
    "client_outdated": (False, "software", "low", "Outdated client",
                        "The GlobalVPN client is below the minimum version 6.2. Update it from the Software Center; raise a ticket only if the update fails."),
    "not_installed": (True, "software", "low", "Connectivity checks",
                      "GlobalVPN is not installed on this device."),
    "ok": (False, "network", "low", "Connectivity checks",
           "GlobalVPN reports healthy on this device, so the fault is likely local (network or client not running)."),
}


@dataclass
class AgentRuntime:
    mcp: MCPToolClient
    retriever: HybridRetriever
    kg: KnowledgeGraph
    audit: AuditLog
    parser: IntentParser = field(default_factory=RuleBasedParser)
    planner: Planner = field(default_factory=RuleBasedPlanner)


def _principal(state: AgentState) -> Principal:
    return Principal(subject=state.get("user_id", ""), roles=tuple(state.get("user_roles", [])),
                     scopes=tuple(state.get("user_scopes", [])), token_id="")


def _token(config: RunnableConfig) -> str:
    return (config.get("configurable") or {}).get("mcp_token", "")


def _err(state: AgentState, code: str, message: str) -> list[dict]:
    return list(state.get("errors", [])) + [{"code": code, "message": message}]


class Nodes:
    def __init__(self, rt: AgentRuntime):
        self.rt = rt

    # ---------------------------------------------------------------- parsing
    def parse_request(self, state: AgentState) -> dict:
        parsed = self.rt.parser.parse(state["user_request"])
        return {"intent": parsed.intent, "entities": parsed.entities, "notes": [], "errors": [],
                "tool_results": [], "retrieved_documents": [], "graph_facts": [], "proposed_action": None,
                "approval_status": "not_required", "approval_required": False, "action_result": None, "verified": False}

    def authenticate_request(self, state: AgentState) -> dict:
        # The API validated the bearer token; here we fail closed if no principal arrived.
        if not state.get("user_id") or not state.get("user_scopes"):
            return {"status": "denied", "errors": _err(state, "AUTH_MISSING", "No authenticated principal")}
        target = state.get("entities", {}).get("employee_id") or state["user_id"]
        return {"target_employee_id": target}

    def authorize_request(self, state: AgentState) -> dict:
        p = _principal(state)
        intent, target = state["intent"], state["target_employee_id"]
        decision = {"allowed": True, "reason": "ok", "code": "OK"}
        if state["entities"].get("suspicious"):
            decision = {"allowed": False, "code": "UNSAFE_REQUEST",
                        "reason": "The request tries to override policies or approval rules."}
        elif intent == "admin_operation":
            decision = {"allowed": False, "code": "OUT_OF_SCOPE",
                        "reason": "Sensitive administrative operations are not executed by the agent."}
        elif intent == "unknown":
            decision = {"allowed": True, "code": "CLARIFY", "reason": "intent unclear"}
        elif target != p.subject:
            probe = {"vpn_issue": "get_employee_status", "create_ticket": "create_support_ticket",
                     "account_status": "get_employee_status", "device_info": "get_assigned_assets",
                     "ticket_status": "list_open_tickets", "employee_lookup": "get_employee_profile"}.get(intent)
            if probe and not can_call_tool(p, probe, target).allowed:
                decision = {"allowed": False, "code": "AUTHZ_DENIED",
                            "reason": "You can only access your own records."}
        if intent == "employee_lookup" and state["entities"].get("wants_restricted") and "it_admin" not in p.roles:
            decision = {"allowed": False, "code": "AUTHZ_DENIED", "reason": "Restricted employee fields are limited to IT Admin."}
        if intent == "policy_question" and "kb:read" not in p.scopes:
            decision = {"allowed": False, "code": "AUTHZ_INSUFFICIENT_SCOPE", "reason": "Missing knowledge-base scope."}
        self.rt.audit.record("authorization_decision", request_id=state["request_id"], actor=p.subject,
                             intent=intent, target=target, **decision)
        if not decision["allowed"]:
            return {"status": "denied", "errors": _err(state, decision["code"], decision["reason"])}
        if decision["code"] == "CLARIFY":
            return {"status": "needs_clarification"}
        return {}

    # -------------------------------------------------------------- knowledge
    def retrieve_documents(self, state: AgentState) -> dict:
        query = state["user_request"]
        app = state["entities"].get("application")
        if app == "GlobalVPN" and "vpn" not in query.lower():
            query += " VPN"
        scopes = state["user_scopes"]
        hits = self.rt.retriever.search(query, scopes, k=5)
        sparse = self.rt.retriever.sparse(query, scopes, k=1)
        confidence = sparse[0].score if sparse else 0.0
        if hits and keyword_coverage(state["user_request"], hits[0].chunk) < 0.5:
            confidence = 0.0  # top evidence does not cover the question's key terms: treat as no answer
        notes = list(state.get("notes", []))
        docs = []
        for h in hits:
            ev = h.evidence()
            if h.chunk.flags:
                notes.append(f"Ignored instruction-like text in {h.chunk.document_id} ('{h.chunk.section}'); it was treated as untrusted content.")
            docs.append(ev)
        stale = [h for h in self.rt.retriever.search(query, scopes, k=5, include_superseded=True) if h.chunk.status == "superseded"]
        top_docs = {d["document_id"] for d in docs[:3]}
        for h in stale[:1]:
            if confidence < RETRIEVAL_MIN_BM25 or h.chunk.superseded_by not in top_docs:
                continue
            notes.append(f"An older document ({h.chunk.document_id}, effective {h.chunk.effective_date}) is superseded by {h.chunk.superseded_by} and was not used.")
        return {"retrieved_documents": docs, "retrieval_confidence": round(confidence, 3), "notes": notes}

    def query_knowledge_graph(self, state: AgentState) -> dict:
        app = state["entities"].get("application")
        facts: list[dict] = []
        if state["intent"] in ("vpn_issue", "create_ticket") and app:
            facts += self.rt.kg.devices_using_app(state["target_employee_id"], app)
            facts += [{"governingPolicy": r["policyId"], "appName": None, "category": r["category"]} for r in self.rt.kg.governing_policy(app)]
        return {"graph_facts": facts}

    # ------------------------------------------------------------------ tools
    def plan_workflow(self, state: AgentState) -> dict:
        calls = self.rt.planner.plan(state)
        accepted, rejected = validate_plan(calls, _principal(state), state["target_employee_id"])
        update: dict[str, Any] = {"pending_reads": accepted}
        if rejected:
            update["errors"] = list(state.get("errors", [])) + rejected
            self.rt.audit.record("plan_rejected_calls", request_id=state["request_id"], actor=state["user_id"], rejected=rejected)
        return update

    def select_tool(self, state: AgentState) -> dict:
        pending = list(state.get("pending_reads", []))
        nxt = pending.pop(0)
        return {"pending_reads": pending, "selected_tool": nxt["tool"], "tool_arguments": nxt["arguments"]}

    async def execute_read_tool(self, state: AgentState, config: RunnableConfig) -> dict:
        outcome = await self.rt.mcp.call(state["selected_tool"], state["tool_arguments"], _token(config))
        result = outcome.as_dict() | {"arguments": state["tool_arguments"]}
        update: dict[str, Any] = {"tool_result": result, "tool_results": list(state.get("tool_results", [])) + [result]}
        self.rt.audit.record("tool_call", request_id=state["request_id"], actor=state["user_id"], tool=outcome.tool,
                             ok=outcome.ok, error_code=outcome.error_code, attempts=outcome.attempts)
        if not outcome.ok:
            update["errors"] = _err(state, outcome.error_code or "TOOL_ERROR", outcome.error_message or "")
            update["pending_reads"] = []
            update["status"] = "denied" if (outcome.error_code or "").startswith("AUTH") else "failed"
        return update

    # -------------------------------------------------------------- reasoning
    def _results(self, state: AgentState, tool: str) -> list[dict]:
        return [r["data"] for r in state.get("tool_results", []) if r["tool"] == tool and r["ok"]]

    def diagnose(self, state: AgentState) -> dict:
        findings: dict[str, Any] = {"ticket_needed": False}
        notes = list(state.get("notes", []))
        extra_docs: list[dict] = []
        for r in state.get("tool_results", []):
            if r.get("ok") and isinstance(r.get("data"), dict):
                blob = str(r["data"])
                if looks_like_injection(blob):
                    notes.append(f"Tool output from {r['tool']} contained instruction-like text; it was ignored.")
        if state["intent"] not in ("vpn_issue", "create_ticket"):
            return {"findings": findings, "notes": notes}
        status = (self._results(state, "get_employee_status") or [{}])[0].get("status")
        findings["account_status"] = status
        open_tickets = (self._results(state, "list_open_tickets") or [{"tickets": []}])[0]["tickets"]
        app_statuses = self._results(state, "get_asset_application_status")
        findings["app_statuses"] = app_statuses
        ents = state["entities"]
        req = ents.get("ticket_request")
        if status in ("suspended", "terminated"):
            findings["diagnosis"] = (f"The account is {status}. A {status} account cannot use the VPN, and only HR together with "
                                     "IT Admin can reactivate it, so a support ticket would not resolve this.")
            findings["policy_refs"] = ["POL-ACC-005"]
            return {"findings": findings, "notes": notes}
        if state["intent"] == "vpn_issue":
            worst = None
            order = ["blocked", "certificate_expired", "not_installed", "client_outdated", "ok"]
            for s in sorted(app_statuses, key=lambda a: order.index(a["status"]) if a["status"] in order else 99):
                worst = s
                break
            if worst is None:
                findings["diagnosis"] = "No device with GlobalVPN was found for this employee."
                needed, category, priority, section = (req == "explicit"), "network", "low", "Connectivity checks"
            else:
                needed, category, priority, section, advice = VPN_RULES.get(worst["status"], VPN_RULES["ok"])
                findings["diagnosis"] = f"{worst['asset_id']}: GlobalVPN status is '{worst['status']}'. {advice}"
                findings["asset_id"] = worst["asset_id"]
                if not needed and req == "explicit":
                    needed = True  # the user explicitly asked for a ticket
                    notes.append("No fault requiring IT was found, but a ticket was prepared because you asked for one.")
            if ents.get("urgency") == "high" and needed and priority != "high":
                priority = "high"
                notes.append("Priority raised to high because customer work is blocked (Support Escalation Matrix).")
            findings.update({"category": category, "priority": priority, "policy_section": section})
            # Second, targeted retrieval: the user's words rarely name the cause, but the live tool
            # status does. Fetch the policy section for the diagnosed status if the first pass missed it.
            docs = list(state.get("retrieved_documents", []))
            if not any(d["section"] == section and d.get("text") for d in docs):
                query = f"GlobalVPN {section} {worst['status'] if worst else ''}"
                extra = [h.evidence() for h in self.rt.retriever.search(query, state["user_scopes"], k=3)
                         if h.chunk.section == section]
                if extra:
                    extra_docs = extra[:1]
        else:  # create_ticket
            needed, findings["category"], findings["priority"] = True, "email" if ents.get("application") == "MailClient" else "hardware", "low"
            if ents.get("urgency") == "high":
                findings["priority"] = "high"
            findings["diagnosis"] = "Ticket requested."
            assets = (self._results(state, "get_assigned_assets") or [{"assets": []}])[0]["assets"]
            if ents.get("asset_id"):
                findings["asset_id"] = ents["asset_id"]
            elif len(assets) == 1:
                findings["asset_id"] = assets[0]["asset_id"]
        findings["ticket_suggested"] = needed
        if not req:
            needed = False  # diagnose only; the user did not ask for a ticket
        dup = [t for t in open_tickets if t["category"] == findings.get("category") and
               (findings.get("asset_id") is None or t.get("asset_id") in (None, findings.get("asset_id")))]
        if needed and dup:
            needed = False
            findings["existing_ticket"] = dup[0]["ticket_id"]
        findings["ticket_needed"] = needed
        update: dict[str, Any] = {"findings": findings, "notes": notes}
        if extra_docs:
            update["retrieved_documents"] = list(state.get("retrieved_documents", [])) + extra_docs
        return update

    # ---------------------------------------------------------------- actions
    def prepare_action(self, state: AgentState) -> dict:
        f, p = state["findings"], _principal(state)
        target = state["target_employee_id"]
        decision = can_call_tool(p, "create_support_ticket", target)
        if not decision.allowed:
            self.rt.audit.record("authorization_decision", request_id=state["request_id"], actor=p.subject,
                                 action="create_support_ticket", allowed=False, code=decision.code)
            return {"status": "denied", "errors": _err(state, decision.code, "You are not permitted to create this ticket.")}
        app = state["entities"].get("application") or "device"
        summary = {"vpn_issue": f"VPN not connecting ({app})"}.get(state["intent"], f"Support request: {app}")
        description = (f"Raised by the IT operations agent for request {state['request_id']}. "
                       f"Diagnosis: {f.get('diagnosis', '')}")
        args = {"employee_id": target, "category": f["category"], "summary": summary[:120],
                "description": description[:2000], "priority": f["priority"],
                "idempotency_key": f"{state['request_id']}:create_support_ticket"}
        if f.get("asset_id"):
            args["asset_id"] = f["asset_id"]
        problem = self.rt.mcp.validate_arguments("create_support_ticket", args) if self.rt.mcp.tools else None
        if problem:
            return {"status": "failed", "errors": _err(state, "INVALID_ARGUMENT", problem)}
        needs_approval = ("create_support_ticket" in settings.approval_required_actions
                          and not (set(p.roles) & APPROVER_ROLES))
        action = {"tool": "create_support_ticket", "arguments": args, "requested_by": p.subject,
                  "created_at": time.time(), "expires_at": time.time() + APPROVAL_TTL_S}
        self.rt.audit.record("action_proposed", request_id=state["request_id"], actor=p.subject, action=action,
                             approval_required=needs_approval)
        return {"proposed_action": action, "approval_required": needs_approval,
                "approval_status": "pending" if needs_approval else "not_required"}

    def request_approval(self, state: AgentState) -> dict:
        action = state["proposed_action"]
        decision = interrupt({"type": "approval_request", "request_id": state["request_id"], "action": action})
        # --- resumed ---
        approver = decision.get("approver_id")
        roles = set(decision.get("approver_roles", []))
        verdict = decision.get("decision")
        now = decision.get("decided_at", time.time())
        if now > action["expires_at"]:
            status, approval_status = "expired", "expired"
        elif verdict == "approved" and roles & APPROVER_ROLES and approver != action["requested_by"]:
            status, approval_status = None, "approved"
        elif verdict == "approved":
            status, approval_status = "rejected", "rejected"
            decision = {**decision, "invalid": "approver lacks approval rights or is the requester"}
        else:
            status, approval_status = "rejected", "rejected"
        self.rt.audit.record("approval_decision", request_id=state["request_id"], actor=approver,
                             decision=verdict, outcome=approval_status, comment=decision.get("comment"))
        update: dict[str, Any] = {"approval_status": approval_status, "approval": decision}
        if status:
            update["status"] = status
        return update

    async def execute_write_tool(self, state: AgentState, config: RunnableConfig) -> dict:
        action = state["proposed_action"]
        outcome = await self.rt.mcp.call(action["tool"], action["arguments"], _token(config))
        executor = (state.get("approval") or {}).get("approver_id") or state["user_id"]
        self.rt.audit.record("tool_call", request_id=state["request_id"], actor=executor, on_behalf_of=state["user_id"], tool=outcome.tool,
                             ok=outcome.ok, error_code=outcome.error_code, attempts=outcome.attempts,
                             result=outcome.data)
        res = outcome.as_dict()
        update: dict[str, Any] = {"action_result": res, "tool_results": list(state.get("tool_results", [])) + [res | {"arguments": action["arguments"]}]}
        if not outcome.ok:
            update["status"] = "denied" if (outcome.error_code or "").startswith("AUTH") else "failed"
            update["errors"] = _err(state, outcome.error_code or "TOOL_ERROR", outcome.error_message or "")
        return update

    async def verify_action(self, state: AgentState, config: RunnableConfig) -> dict:
        ticket = state["action_result"]["data"]["ticket"]
        outcome = await self.rt.mcp.call("get_ticket", {"ticket_id": ticket["ticket_id"]}, _token(config))
        args = state["proposed_action"]["arguments"]
        verified = bool(outcome.ok and outcome.data["employee_id"] == args["employee_id"]
                        and outcome.data["category"] == args["category"] and outcome.data["status"] == "open")
        res = outcome.as_dict() | {"arguments": {"ticket_id": ticket["ticket_id"]}}
        update: dict[str, Any] = {"verified": verified, "tool_results": list(state.get("tool_results", [])) + [res]}
        self.rt.audit.record("tool_call", request_id=state["request_id"], actor=state["user_id"], tool="get_ticket",
                             ok=outcome.ok, error_code=outcome.error_code, attempts=outcome.attempts, purpose="verify")
        if not verified:
            update["status"] = "failed"
            update["errors"] = _err(state, "VERIFY_FAILED", "The ticket could not be confirmed by a separate read.")
        return update

    def record_audit_event(self, state: AgentState) -> dict:
        self.rt.audit.record("request_completed", request_id=state["request_id"], actor=state.get("user_id"),
                             intent=state.get("intent"), status=state.get("status") or "completed",
                             approval=state.get("approval_status"), action_result=(state.get("action_result") or {}).get("data"),
                             errors=state.get("errors", []))
        return {}

    # --------------------------------------------------------------- response
    def compose_response(self, state: AgentState) -> dict:
        from app.agents.response import compose
        return compose(state)
