"""Runs the agent graph for the API, the evaluation harness and the demos."""
from __future__ import annotations

import uuid
from typing import Any

from langgraph.types import Command

from app.agents.graph import build_graph
from app.agents.nodes.core import APPROVER_ROLES, AgentRuntime
from app.agents.response import compose
from app.audit.log import AuditLog, audit_log
from app.auth.tokens import Principal, exchange_for_mcp_token
from app.config import settings
from app.mcp.client import MCPToolClient, default_servers
from app.ontology.graph import KnowledgeGraph, build_graph as build_kg
from app.rag.ingestion import ingest_directory
from app.rag.retrieval import HybridRetriever
from app.store.repository import repo


def build_runtime(audit: AuditLog | None = None, **overrides) -> AgentRuntime:
    rt = AgentRuntime(
        mcp=MCPToolClient(default_servers()),
        retriever=HybridRetriever(ingest_directory(settings.policy_dir)),
        kg=KnowledgeGraph(build_kg(repo)),
        audit=audit or audit_log,
    )
    for k, v in overrides.items():
        setattr(rt, k, v)
    return rt


class ApprovalError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class AgentService:
    def __init__(self, runtime: AgentRuntime | None = None, checkpointer=None):
        self.rt = runtime or build_runtime()
        self.graph = build_graph(self.rt, checkpointer)

    async def start(self) -> None:
        await self.rt.mcp.discover()

    def _response(self, state: dict, thread_id: str) -> dict[str, Any]:
        if state.get("final_response") is None or state.get("approval_status") == "pending":
            state = {**state, **compose({**state, "status": "awaiting_approval"})}
        action = state.get("action_result") or {}
        return {
            "request_id": state.get("request_id"),
            "workflow_id": thread_id,
            "status": state.get("status"),
            "intent": state.get("intent"),
            "answer": state.get("final_response"),
            "evidence": state.get("evidence", []),
            "actions": ([{"tool": action.get("tool"), "ok": action.get("ok"), "verified": state.get("verified"),
                          "ticket": (action.get("data") or {}).get("ticket")}] if action else []),
            "requires_approval": state.get("approval_status") == "pending",
            "approval_id": thread_id if state.get("approval_status") == "pending" else None,
            "proposed_action": state.get("proposed_action"),
            "errors": state.get("errors", []),
        }

    async def submit(self, message: str, principal: Principal, request_id: str | None = None) -> dict[str, Any]:
        request_id = request_id or f"req-{uuid.uuid4().hex[:12]}"
        thread_id = request_id
        config = {"configurable": {"thread_id": thread_id, "mcp_token": exchange_for_mcp_token(principal)}}
        init = {"request_id": request_id, "user_id": principal.subject, "user_roles": list(principal.roles),
                "user_scopes": list(principal.scopes), "user_request": message, "final_response": None}
        await self.graph.ainvoke(init, config)
        snap = await self.graph.aget_state(config)
        return self._response(dict(snap.values), thread_id)

    async def decide(self, approval_id: str, approver: Principal, decision: str, comment: str | None = None,
                     decided_at: float | None = None) -> dict[str, Any]:
        config = {"configurable": {"thread_id": approval_id, "mcp_token": exchange_for_mcp_token(approver)}}
        snap = await self.graph.aget_state(config)
        if not snap.values:
            raise ApprovalError("NOT_FOUND", "Unknown approval")
        if snap.values.get("approval_status") != "pending" or not snap.next:
            raise ApprovalError("CONFLICT", "This approval has already been decided")
        if not set(approver.roles) & APPROVER_ROLES:
            raise ApprovalError("FORBIDDEN", "Only IT Support or IT Admin can decide approvals")
        if approver.subject == snap.values["proposed_action"]["requested_by"]:
            raise ApprovalError("FORBIDDEN", "Requesters cannot approve their own actions")
        payload = {"decision": decision, "approver_id": approver.subject, "approver_roles": list(approver.roles),
                   "comment": comment}
        if decided_at is not None:
            payload["decided_at"] = decided_at
        await self.graph.ainvoke(Command(resume=payload), config)
        snap = await self.graph.aget_state(config)
        return self._response(dict(snap.values), approval_id)

    async def get_workflow(self, workflow_id: str) -> dict[str, Any] | None:
        snap = await self.graph.aget_state({"configurable": {"thread_id": workflow_id}})
        if not snap.values:
            return None
        return self._response(dict(snap.values), workflow_id) | {"next_nodes": list(snap.next)}
