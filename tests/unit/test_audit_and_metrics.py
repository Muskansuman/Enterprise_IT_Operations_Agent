import math

from app.audit.log import AuditLog, redact
from app.evaluation.runner import ndcg_at_k, recall_at_k
from tests.conftest import api_token


def test_redaction_of_tokens_and_secret_keys():
    tok = api_token("E1001")
    out = redact({"authorization": f"Bearer {tok}", "nested": {"note": f"leaked {tok}", "client_secret": "s3"},
                  "list": [f"Bearer {tok}"]})
    blob = str(out)
    assert tok not in blob and "s3" not in blob
    assert out["authorization"] == "[REDACTED]"


def test_audit_log_writes_redacted(tmp_path):
    log = AuditLog(path=str(tmp_path / "a.jsonl"))
    tok = api_token("E1001")
    log.record("x", request_id="r1", actor="E1001", header=f"Bearer {tok}")
    assert tok not in (tmp_path / "a.jsonl").read_text()
    assert len(log.events("r1")) == 1


def test_ir_metrics():
    assert recall_at_k(["a", "b", "c"], ["b", "z"]) == 0.5
    assert ndcg_at_k(["a", "b"], ["a"]) == 1.0
    assert 0 < ndcg_at_k(["x", "a"], ["a"]) < 1
    assert math.isnan(recall_at_k(["a"], []))
