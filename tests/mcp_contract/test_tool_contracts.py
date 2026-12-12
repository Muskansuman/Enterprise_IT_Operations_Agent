"""Contract tests for the three MCP servers, exercised through the real MCP protocol (in-process transport)."""
import json
from pathlib import Path

import pytest

from app.store.repository import faults, repo
from tests.conftest import mcp_token, run

SNAPSHOT = Path(__file__).with_name("tool_schemas.snapshot.json")
EXPECTED_TOOLS = {
    "employee": {"get_employee_profile", "get_employee_status", "get_employee_department"},
    "asset": {"get_assigned_assets", "get_asset_details", "get_asset_application_status"},
    "ticket": {"get_ticket", "list_open_tickets", "create_support_ticket"},
}
TICKET = {"employee_id": "E1001", "category": "network", "summary": "VPN not connecting",
          "description": "Certificate expired on LT-5001", "priority": "medium", "idempotency_key": "test-key-0001",
          "asset_id": "LT-5001"}


def test_discovery_lists_expected_tools(mcp_client):
    by_server = {}
    for name, spec in mcp_client.tools.items():
        by_server.setdefault(spec.server_name, set()).add(name)
    assert by_server == EXPECTED_TOOLS


def test_every_tool_has_typed_input_and_output(mcp_client):
    for name, spec in mcp_client.tools.items():
        assert spec.description, name
        assert spec.input_schema["type"] == "object" and spec.input_schema.get("required"), name
        assert spec.output_schema and spec.output_schema.get("properties"), name


def test_write_tool_schema(mcp_client):
    s = mcp_client.tools["create_support_ticket"].input_schema
    assert set(s["required"]) >= {"employee_id", "category", "summary", "description", "priority", "idempotency_key"}
    assert s["properties"]["priority"]["enum"] == ["low", "medium", "high"]


def test_schemas_match_snapshot(mcp_client):
    current = {n: {"input": t.input_schema, "output": t.output_schema} for n, t in sorted(mcp_client.tools.items())}
    if not SNAPSHOT.exists():
        SNAPSHOT.write_text(json.dumps(current, indent=1, sort_keys=True))
        pytest.skip("snapshot created")
    assert current == json.loads(SNAPSHOT.read_text()), "Tool schema changed: review and update the snapshot deliberately"


@pytest.mark.parametrize("tool,args", [
    ("get_employee_status", {}),                                   # missing required field
    ("get_employee_status", {"employee_id": "1001"}),              # pattern violation
    ("get_employee_status", {"employee_id": "E1001", "x": 1}),     # unexpected field
    ("create_support_ticket", {**TICKET, "priority": "critical"}), # enum violation
    ("create_support_ticket", {**TICKET, "summary": "hi"}),        # too short
])
def test_invalid_arguments_rejected_without_call(mcp_client, tool, args):
    out = run(mcp_client.call(tool, args, mcp_token("E2001")))
    assert not out.ok and out.error_code == "INVALID_ARGUMENT" and out.attempts == 0


def test_server_side_validation_independent_of_client(mcp_client):
    # Bypass the client's pre-validation: the server must still reject bad input.
    mcp_client.validate_arguments = lambda *_: None
    out = run(mcp_client.call("get_employee_status", {"employee_id": "bogus"}, mcp_token("E2001")))
    assert not out.ok and out.error_code == "INVALID_ARGUMENT"


def test_valid_read(mcp_client):
    out = run(mcp_client.call("get_asset_application_status", {"asset_id": "LT-5001", "application_name": "GlobalVPN"}, mcp_token("E1001")))
    assert out.ok and out.data == {"asset_id": "LT-5001", "application_name": "GlobalVPN", "status": "certificate_expired"}


@pytest.mark.parametrize("token_kw,code", [
    (None, "AUTH_MISSING"),
    ({"ttl_s": -10}, "AUTH_EXPIRED"),
    ({"audience": "itops-agent"}, "AUTH_BAD_AUDIENCE"),
    ({"issuer": "https://evil.example"}, "AUTH_BAD_ISSUER"),
])
def test_token_validation(mcp_client, token_kw, code):
    tok = "" if token_kw is None else mcp_token("E2001", **token_kw)
    out = run(mcp_client.call("get_employee_status", {"employee_id": "E1001"}, tok))
    assert not out.ok and out.error_code == code and out.attempts == 1  # never retried


def test_bad_signature_rejected(mcp_client):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    out = run(mcp_client.call("get_employee_status", {"employee_id": "E1001"}, mcp_token("E2001", private_key=other)))
    assert out.error_code == "AUTH_BAD_SIGNATURE"


def test_scope_enforcement_on_server(mcp_client):
    out = run(mcp_client.call("get_employee_status", {"employee_id": "E1002"}, mcp_token("E1001")))
    assert out.error_code == "AUTHZ_DENIED" and out.attempts == 1
    out = run(mcp_client.call("create_support_ticket", {**TICKET}, mcp_token("E3001")))
    assert out.error_code in ("AUTHZ_DENIED", "AUTHZ_INSUFFICIENT_SCOPE")


def test_restricted_fields_only_for_admin(mcp_client):
    sup = run(mcp_client.call("get_employee_profile", {"employee_id": "E1002"}, mcp_token("E2001")))
    adm = run(mcp_client.call("get_employee_profile", {"employee_id": "E1002"}, mcp_token("E2002")))
    assert sup.data["restricted_fields"] is None and adm.data["restricted_fields"]["salary_band"] == "B2"


def test_nonexistent_asset_does_not_leak_existence(mcp_client):
    out = run(mcp_client.call("get_asset_details", {"asset_id": "LT-9999"}, mcp_token("E1001")))
    assert out.error_code == "AUTHZ_DENIED"
    out = run(mcp_client.call("get_asset_details", {"asset_id": "LT-9999"}, mcp_token("E2001")))
    assert out.error_code == "NOT_FOUND"


def test_timeout_is_retried_then_reported(mcp_client):
    from app.config import settings
    object.__setattr__(settings, "tool_timeout_s", 0.2)
    faults.delays_s["get_employee_status"] = 1.0
    try:
        out = run(mcp_client.call("get_employee_status", {"employee_id": "E1001"}, mcp_token("E1001")))
    finally:
        object.__setattr__(settings, "tool_timeout_s", 2.0)
    assert not out.ok and out.error_code == "TIMEOUT" and out.attempts == 3


def test_server_unavailable_retried_then_reported(mcp_client):
    faults.unavailable.add("employee")
    out = run(mcp_client.call("get_employee_status", {"employee_id": "E1001"}, mcp_token("E1001")))
    assert out.error_code == "SERVER_UNAVAILABLE" and out.attempts == 3


def test_transient_error_recovers(mcp_client):
    faults.fail_next["get_employee_status"] = 2
    out = run(mcp_client.call("get_employee_status", {"employee_id": "E1001"}, mcp_token("E1001")))
    assert out.ok and out.attempts == 3


def test_create_ticket_is_idempotent(mcp_client):
    first = run(mcp_client.call("create_support_ticket", TICKET, mcp_token("E2001")))
    again = run(mcp_client.call("create_support_ticket", TICKET, mcp_token("E2001")))
    assert first.ok and first.data["created"] is True
    assert again.ok and again.data["created"] is False
    assert again.data["ticket"]["ticket_id"] == first.data["ticket"]["ticket_id"]
    assert sum(1 for t in repo.tickets.values() if t["summary"] == TICKET["summary"]) == 1


def test_ticket_asset_must_belong_to_employee(mcp_client):
    out = run(mcp_client.call("create_support_ticket", {**TICKET, "asset_id": "LT-5002", "idempotency_key": "other-key-1"}, mcp_token("E2001")))
    assert out.error_code == "INVALID_ARGUMENT"
