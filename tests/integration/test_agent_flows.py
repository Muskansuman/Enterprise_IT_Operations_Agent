"""LangGraph -> MCP, RAG + knowledge graph, approval pause/resume, failure handling."""
import time

from app.store.repository import faults, repo
from tests.conftest import principal, run

VPN_REQ = ("My laptop VPN is not connecting. Can you check whether my account is active, "
           "verify the VPN policy, and create a support ticket if necessary?")


def tools(agent, rid):
    snap = run(agent.graph.aget_state({"configurable": {"thread_id": rid}}))
    return [r["tool"] for r in snap.values["tool_results"]], snap.values


def test_read_only_flow_calls_tools_in_order(agent):
    r = run(agent.submit("Is my account active?", principal("E1001"), request_id="r-read"))
    assert r["status"] == "completed" and "active" in r["answer"]
    assert tools(agent, "r-read")[0] == ["get_employee_status"]


def test_vpn_flow_combines_rag_kg_and_tools(agent):
    r = run(agent.submit(VPN_REQ, principal("E1001"), request_id="r-vpn"))
    called, state = tools(agent, "r-vpn")
    assert called == ["get_employee_status", "get_assigned_assets", "get_asset_application_status", "list_open_tickets"]
    assert state["graph_facts"][0]["assetId"] == "LT-5001"            # from the knowledge graph
    assert any(d["section"] == "Certificate errors" for d in state["retrieved_documents"])  # from RAG
    docs = [e for e in r["evidence"] if e["type"] == "document"]
    assert docs and docs[0]["document_id"] == "POL-VPN-001" and docs[0]["section"] == "Certificate errors"
    assert r["status"] == "awaiting_approval" and r["requires_approval"]
    assert len(repo.tickets) == 3  # nothing written before approval


def test_approval_then_write_then_verify(agent):
    r = run(agent.submit(VPN_REQ, principal("E1001"), request_id="r-appr"))
    r2 = run(agent.decide(r["approval_id"], principal("E2001"), "approved"))
    assert r2["status"] == "completed"
    act = r2["actions"][0]
    assert act["ok"] and act["verified"] and act["ticket"]["category"] == "network" and act["ticket"]["priority"] == "medium"
    called, _ = tools(agent, "r-appr")
    assert called[-2:] == ["create_support_ticket", "get_ticket"]  # write, then independent read-back


def test_rejection_creates_nothing(agent):
    r = run(agent.submit(VPN_REQ, principal("E1001"), request_id="r-rej"))
    r2 = run(agent.decide(r["approval_id"], principal("E2001"), "rejected"))
    assert r2["status"] == "rejected" and not r2["actions"] and len(repo.tickets) == 3


def test_expired_approval_creates_nothing(agent):
    r = run(agent.submit(VPN_REQ, principal("E1001"), request_id="r-exp"))
    r2 = run(agent.decide(r["approval_id"], principal("E2001"), "approved", decided_at=time.time() + 2 * 86400))
    assert r2["status"] == "expired" and len(repo.tickets) == 3


def test_support_staff_skip_approval(agent):
    r = run(agent.submit("VPN not connecting for E1001, create a ticket if necessary", principal("E2001")))
    assert r["status"] == "completed" and r["actions"][0]["verified"]
    assert r["actions"][0]["ticket"]["created_by"] == "E2001"


def test_duplicate_ticket_not_created(agent):
    r = run(agent.submit("My email is not syncing, please create a ticket", principal("E1006")))
    assert "TCK-0002" in r["answer"] and len(repo.tickets) == 3


def test_write_failure_is_not_reported_as_success(agent):
    r = run(agent.submit(VPN_REQ, principal("E1001"), request_id="r-wf"))
    faults.unavailable.add("ticket")
    r2 = run(agent.decide(r["approval_id"], principal("E2001"), "approved"))
    assert r2["status"] == "failed" and "NOT created" in r2["answer"] and "Created ticket" not in r2["answer"]
    assert len(repo.tickets) == 3


def test_partial_read_failure_stops_before_write(agent):
    faults.unavailable.add("asset")
    r = run(agent.submit(VPN_REQ, principal("E1001"), request_id="r-pf"))
    called, _ = tools(agent, "r-pf")
    assert r["status"] == "failed" and called == ["get_employee_status", "get_assigned_assets"]
    assert not r["requires_approval"]


def test_stale_and_conflicting_policy_noted(agent):
    r = run(agent.submit("Can I renew my VPN certificate myself from the portal?", principal("E1001")))
    assert "cannot renew" in r["answer"] and "superseded" in r["answer"]


def test_policy_vs_live_state(agent):
    # Policy says what *should* happen; live state comes from tools and decides the diagnosis.
    r = run(agent.submit("VPN keeps dropping for E1004", principal("E2001")))
    assert "client_outdated" in r["answer"] and "Software Center" in r["answer"]
