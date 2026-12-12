from app.agents import routing as r


def test_stops_on_terminal_status():
    for fn in (r.after_authenticate, r.after_authorize, r.after_read, r.after_write):
        assert fn({"status": "denied"}) == "record_audit_event"


def test_read_loop():
    assert r.after_plan({"pending_reads": [{"tool": "x"}]}) == "select_tool"
    assert r.after_plan({"pending_reads": []}) == "diagnose"
    assert r.after_read({"pending_reads": [{"tool": "x"}]}) == "select_tool"
    assert r.after_read({"pending_reads": []}) == "diagnose"


def test_write_requires_ticket_needed():
    assert r.after_diagnose({"findings": {"ticket_needed": False}}) == "record_audit_event"
    assert r.after_diagnose({"findings": {"ticket_needed": True}}) == "prepare_action"


def test_approval_gate():
    s = {"proposed_action": {"tool": "create_support_ticket"}}
    assert r.after_prepare(s | {"approval_required": True}) == "request_approval"
    assert r.after_prepare(s | {"approval_required": False}) == "execute_write_tool"
    assert r.after_prepare({"proposed_action": None}) == "record_audit_event"
    assert r.after_approval({"approval_status": "approved"}) == "execute_write_tool"
    for st in ("rejected", "expired", "pending"):
        assert r.after_approval({"approval_status": st}) == "record_audit_event"
