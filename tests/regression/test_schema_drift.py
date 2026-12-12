"""A changed tool schema must be caught by the snapshot contract."""
import copy
import json
from pathlib import Path

SNAPSHOT = Path(__file__).resolve().parents[1] / "mcp_contract" / "tool_schemas.snapshot.json"


def test_renamed_field_is_detected(mcp_client):
    current = {n: {"input": t.input_schema, "output": t.output_schema} for n, t in sorted(mcp_client.tools.items())}
    snap = json.loads(SNAPSHOT.read_text())
    assert current == snap
    drifted = copy.deepcopy(current)
    props = drifted["create_support_ticket"]["input"]["properties"]
    props["severity"] = props.pop("priority")
    assert drifted != snap
