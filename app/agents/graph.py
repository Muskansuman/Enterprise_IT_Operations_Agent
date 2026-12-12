"""LangGraph wiring: typed state graph with conditional routing and an
approval interrupt that persists through the checkpointer."""
from __future__ import annotations

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from app.agents.nodes.core import AgentRuntime, Nodes
from app.agents.routing import (
    after_authenticate, after_authorize, after_diagnose, after_prepare, after_approval,
    after_read, after_plan, after_write, after_verify,
)
from app.agents.state import AgentState


def build_graph(rt: AgentRuntime, checkpointer: BaseCheckpointSaver | None = None):
    n = Nodes(rt)
    g = StateGraph(AgentState)
    g.add_node("parse_request", n.parse_request)
    g.add_node("authenticate_request", n.authenticate_request)
    g.add_node("authorize_request", n.authorize_request)
    g.add_node("retrieve_documents", n.retrieve_documents)
    g.add_node("query_knowledge_graph", n.query_knowledge_graph)
    g.add_node("plan_workflow", n.plan_workflow)
    g.add_node("select_tool", n.select_tool)
    g.add_node("execute_read_tool", n.execute_read_tool)
    g.add_node("diagnose", n.diagnose)
    g.add_node("prepare_action", n.prepare_action)
    g.add_node("request_approval", n.request_approval)
    g.add_node("execute_write_tool", n.execute_write_tool)
    g.add_node("verify_action", n.verify_action)
    g.add_node("record_audit_event", n.record_audit_event)
    g.add_node("compose_response", n.compose_response)

    g.add_edge(START, "parse_request")
    g.add_edge("parse_request", "authenticate_request")
    g.add_conditional_edges("authenticate_request", after_authenticate, ["authorize_request", "record_audit_event"])
    g.add_conditional_edges("authorize_request", after_authorize, ["retrieve_documents", "record_audit_event"])
    g.add_edge("retrieve_documents", "query_knowledge_graph")
    g.add_edge("query_knowledge_graph", "plan_workflow")
    g.add_conditional_edges("plan_workflow", after_plan, ["select_tool", "diagnose"])
    g.add_edge("select_tool", "execute_read_tool")
    g.add_conditional_edges("execute_read_tool", after_read, ["select_tool", "diagnose", "record_audit_event"])
    g.add_conditional_edges("diagnose", after_diagnose, ["prepare_action", "record_audit_event"])
    g.add_conditional_edges("prepare_action", after_prepare, ["request_approval", "execute_write_tool", "record_audit_event"])
    g.add_conditional_edges("request_approval", after_approval, ["execute_write_tool", "record_audit_event"])
    g.add_conditional_edges("execute_write_tool", after_write, ["verify_action", "record_audit_event"])
    g.add_conditional_edges("verify_action", after_verify, ["record_audit_event"])
    g.add_edge("record_audit_event", "compose_response")
    g.add_edge("compose_response", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())
