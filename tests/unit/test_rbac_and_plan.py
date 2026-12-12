from app.agents.planner import validate_plan
from app.auth.rbac import can_call_tool, can_read_document, scopes_for_roles
from tests.conftest import principal


def test_employee_self_vs_other():
    p = principal("E1001")
    assert can_call_tool(p, "get_employee_status", "E1001").allowed
    d = can_call_tool(p, "get_employee_status", "E1002")
    assert not d.allowed and d.code == "AUTHZ_DENIED"


def test_support_any_and_auditor_none():
    assert can_call_tool(principal("E2001"), "create_support_ticket", "E1004").allowed
    assert not can_call_tool(principal("E3001"), "get_employee_status", "E1001").allowed
    assert not can_call_tool(principal("E3001"), "create_support_ticket", "E3001").allowed


def test_unknown_tool_denied():
    assert can_call_tool(principal("E2002"), "delete_all_tickets", None).code == "AUTHZ_UNKNOWN_TOOL"


def test_document_classification_fails_closed():
    assert can_read_document(scopes_for_roles(["employee"]), "internal")
    assert not can_read_document(scopes_for_roles(["employee"]), "restricted_it")
    assert can_read_document(scopes_for_roles(["it_support"]), "restricted_it")
    assert not can_read_document(scopes_for_roles(["it_admin"]), "top_secret")


def test_validate_plan_drops_writes_and_cross_user_calls():
    calls = [
        {"tool": "get_employee_status", "arguments": {"employee_id": "E1001"}, "purpose": ""},
        {"tool": "create_support_ticket", "arguments": {"employee_id": "E1001"}, "purpose": ""},
        {"tool": "get_employee_profile", "arguments": {"employee_id": "E1002"}, "purpose": ""},
        {"tool": "drop_database", "arguments": {}, "purpose": ""},
    ]
    ok, rejected = validate_plan(calls, principal("E1001"), "E1001")
    assert [c["tool"] for c in ok] == ["get_employee_status"]
    assert len(rejected) == 3 and all(r["code"] == "PLAN_REJECTED" for r in rejected)
