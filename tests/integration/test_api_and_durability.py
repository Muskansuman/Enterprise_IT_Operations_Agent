"""FastAPI + OAuth-protected endpoints, and approval durability across a process restart."""
import asyncio
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.agents.service import AgentService, build_runtime
from app.audit.log import AuditLog
from app.main import create_app
from app.store.repository import repo
from tests.conftest import api_token, principal

VPN_REQ = "My VPN is not connecting, please create a ticket if necessary"


@pytest.fixture
def client(tmp_path):
    db = str(tmp_path / "cp.sqlite")

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncSqliteSaver.from_conn_string(db) as saver:
            svc = AgentService(build_runtime(audit=AuditLog(str(tmp_path / "a.jsonl"))), checkpointer=saver)
            await svc.start()
            app.state.agent = svc
            yield

    with TestClient(create_app(lifespan)) as c:
        yield c


def h(user, **kw):
    return {"Authorization": f"Bearer {api_token(user, **kw)}"}


def test_unauthenticated_rejected(client):
    assert client.post("/api/v1/agent/requests", json={"message": "Is my account active?"}).status_code == 401
    r = client.post("/api/v1/agent/requests", json={"message": "Is my account active?"}, headers=h("E1001", ttl_s=-5))
    assert r.status_code == 401 and r.json()["detail"]["code"] == "AUTH_EXPIRED"
    r = client.post("/api/v1/agent/requests", json={"message": "Is my account active?"}, headers=h("E1001", audience="other"))
    assert r.json()["detail"]["code"] == "AUTH_BAD_AUDIENCE"


def test_request_schema_rejects_unknown_fields(client):
    r = client.post("/api/v1/agent/requests", json={"message": "Is my account active?", "role": "admin"}, headers=h("E1001"))
    assert r.status_code == 422


def test_dev_login_and_read(client):
    tok = client.post("/dev/token", json={"employee_id": "E1001"}).json()["access_token"]
    r = client.post("/api/v1/agent/requests", json={"message": "Is my account active?"}, headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200 and r.json()["status"] == "completed"


def test_inactive_user_cannot_log_in(client):
    assert client.post("/dev/token", json={"employee_id": "E1003"}).status_code == 403


def test_full_approval_flow_over_http(client):
    r = client.post("/api/v1/agent/requests", json={"message": VPN_REQ}, headers=h("E1001")).json()
    assert r["status"] == "awaiting_approval"
    aid = r["approval_id"]
    # requester cannot approve, plain employees cannot approve
    assert client.post(f"/api/v1/approvals/{aid}/decision", json={"decision": "approved"}, headers=h("E1001")).status_code == 403
    assert client.post(f"/api/v1/approvals/{aid}/decision", json={"decision": "approved"}, headers=h("E1002")).status_code == 403
    # another employee cannot see the workflow
    assert client.get(f"/api/v1/workflows/{aid}", headers=h("E1002")).status_code == 404
    wf = client.get(f"/api/v1/workflows/{aid}", headers=h("E1001")).json()
    assert wf["next_nodes"] == ["request_approval"]
    done = client.post(f"/api/v1/approvals/{aid}/decision", json={"decision": "approved"}, headers=h("E2001")).json()
    assert done["status"] == "completed" and done["actions"][0]["verified"]
    # deciding twice is a conflict, not a second ticket
    again = client.post(f"/api/v1/approvals/{aid}/decision", json={"decision": "approved"}, headers=h("E2001"))
    assert again.status_code == 409 and len(repo.tickets) == 4


def test_audit_endpoint_requires_auditor(client):
    r = client.post("/api/v1/agent/requests", json={"message": "Is my account active?"}, headers=h("E1001")).json()
    assert client.get("/api/v1/audit", headers=h("E1001")).status_code == 403
    events = client.get(f"/api/v1/audit?request_id={r['request_id']}", headers=h("E3001")).json()["events"]
    kinds = [e["event_type"] for e in events]
    assert kinds[0] == "authorization_decision" and "tool_call" in kinds and kinds[-1] == "request_completed"


def test_approval_survives_restart(tmp_path):
    """Pause for approval in one service instance, resume it from a brand-new instance (simulated worker restart)."""
    db = str(tmp_path / "durable.sqlite")

    async def scenario():
        async with AsyncSqliteSaver.from_conn_string(db) as saver:
            svc1 = AgentService(build_runtime(), checkpointer=saver)
            await svc1.start()
            r = await svc1.submit(VPN_REQ, principal("E1001"), request_id="durable-1")
        assert r["status"] == "awaiting_approval"
        del svc1  # "process" gone; only the SQLite checkpoint remains
        async with AsyncSqliteSaver.from_conn_string(db) as saver:
            svc2 = AgentService(build_runtime(), checkpointer=saver)
            await svc2.start()
            wf = await svc2.get_workflow("durable-1")
            assert wf["requires_approval"]
            return await svc2.decide("durable-1", principal("E2001"), "approved")

    out = asyncio.run(scenario())
    assert out["status"] == "completed" and out["actions"][0]["verified"]
    assert sum(1 for t in repo.tickets.values() if t["employee_id"] == "E1001" and t["status"] == "open") == 1
