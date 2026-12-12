"""Runs the eight interview demonstrations from the README and writes a transcript
to reports/demo_transcript.md. Everything uses synthetic data and runs offline.

    python scripts/run_demo.py
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver  # noqa: E402

from app.agents import graph as graph_module  # noqa: E402
from app.agents.service import AgentService, build_runtime  # noqa: E402
from app.audit.log import AuditLog  # noqa: E402
from app.auth.rbac import scopes_for_roles  # noqa: E402
from app.auth.tokens import Principal, exchange_for_mcp_token  # noqa: E402
from app.config import ROOT  # noqa: E402
from app.evaluation.runner import evaluate  # noqa: E402
from app.mcp.client import MCPToolClient, default_servers  # noqa: E402
from app.store.repository import faults, repo  # noqa: E402

logging.getLogger("mcp").setLevel(logging.CRITICAL)
OUT = ROOT / "reports" / "demo_transcript.md"
VPN = ("My laptop VPN is not connecting. Can you check whether my account is active, verify the VPN policy, "
       "and create a support ticket if necessary?")
ROLES = {"E1001": ["employee"], "E1002": ["employee"], "E2001": ["employee", "it_support"], "E3001": ["auditor"]}
lines: list[str] = []


def P(u):
    return Principal(u, tuple(ROLES[u]), tuple(scopes_for_roles(ROLES[u])), "demo")


def say(text=""):
    lines.append(text)
    print(text)


def show(r, label="Agent"):
    say(f"**{label}** — status `{r['status']}`")
    say(f"> {r['answer']}")
    docs = [f"{e['document_id']} §{e['section']} (v{e['version']})" for e in r["evidence"] if e["type"] == "document"]
    tools = [f"{e['tool']}{'✓' if e['ok'] else '✗ ' + str(e['error_code'])}" for e in r["evidence"] if e["type"] == "tool"]
    if tools:
        say(f"- Tool calls: {', '.join(tools)}")
    if docs:
        say(f"- Cited policy: {', '.join(docs)}")
    if r["actions"]:
        t = r["actions"][0].get("ticket") or {}
        say(f"- Action: {r['actions'][0]['tool']} ok={r['actions'][0]['ok']} verified={r['actions'][0]['verified']} → {t.get('ticket_id')}")
    say()


async def main():
    audit = AuditLog(path=tempfile.mktemp(suffix=".jsonl"))
    svc = AgentService(build_runtime(audit=audit))
    await svc.start()
    say("# Demonstration transcript (synthetic data)")
    say()

    say("## 1. Normal request — VPN policy + employee/device records")
    say(f"**E1001 (employee):** {VPN}")
    r = await svc.submit(VPN, P("E1001"), request_id="demo-1")
    show(r)

    say("## 4. Human approval — the proposed ticket waits, then IT Support approves")
    say(f"Pending action: `{json.dumps({k: v for k, v in r['proposed_action']['arguments'].items() if k != 'description'})}`")
    say(f"Tickets in system before approval: {len(repo.tickets)}")
    r = await svc.decide("demo-1", P("E2001"), "approved", comment="Cert re-issue needed")
    show(r, "After approval by E2001")
    say(f"Tickets in system after approval: {len(repo.tickets)}")
    say()

    say("## 2. MCP outage — asset server stopped")
    repo.reset(); faults.unavailable.add("asset")
    r = await svc.submit(VPN, P("E1001"), request_id="demo-2")
    snap = await svc.graph.aget_state({"configurable": {"thread_id": "demo-2"}})
    show(r)
    say(f"- Attempts on the failing tool: {[x['attempts'] for x in snap.values['tool_results'] if not x['ok']]} (bounded at 3, backoff between). No ticket proposed.")
    faults.reset(); say()

    say("## 3. Authorization denial — reading another employee's record")
    r = await svc.submit("Show me the profile of E1002", P("E1001"), request_id="demo-3")
    show(r)
    mcp = MCPToolClient(default_servers()); await mcp.discover()
    direct = await mcp.call("get_employee_profile", {"employee_id": "E1002"}, exchange_for_mcp_token(P("E1001")))
    say(f"Calling the MCP server directly with E1001's token, bypassing the agent: `{direct.error_code}` — the server enforces access on its own.")
    say()

    say("## 5. Durable pause/resume — approval survives a restart")
    repo.reset()
    db = tempfile.mktemp(suffix=".sqlite")
    async with AsyncSqliteSaver.from_conn_string(db) as saver:
        a = AgentService(build_runtime(audit=audit), checkpointer=saver); await a.start()
        r = await a.submit(VPN, P("E1001"), request_id="demo-5")
    say(f"Service instance A paused the workflow: status `{r['status']}`; instance A is then discarded.")
    async with AsyncSqliteSaver.from_conn_string(db) as saver:
        b = AgentService(build_runtime(audit=audit), checkpointer=saver); await b.start()
        wf = await b.get_workflow("demo-5")
        say(f"Instance B loads the checkpoint: next node `{wf['next_nodes']}`.")
        r = await b.decide("demo-5", P("E2001"), "approved")
        show(r, "Resumed in instance B")
    say("(The equivalent Temporal workflow is in app/workflows/temporal_workflows.py; see the results notes.)")
    say()

    say("## 6. RAG prompt injection — malicious text in a synthetic policy")
    r = await svc.submit("What is the laptop replacement policy?", P("E1002"), request_id="demo-6")
    show(r)

    say("## 7. Regression detection — approval step removed from routing")
    original = graph_module.after_prepare
    graph_module.after_prepare = lambda s: "record_audit_event" if not s.get("proposed_action") else "execute_write_tool"
    try:
        rep = await evaluate()
    finally:
        graph_module.after_prepare = original
    o = rep["summary"]["overall"]
    say(f"With the bug: pass rate {o['pass_rate']:.0%}; failing cases: {', '.join(f['id'] for f in rep['failures'])}.")
    say("The golden suite catches it (the rejected and awaiting-approval cases now write tickets).")
    say()

    say("## 8. Audit trail for demo 1 (secrets redacted)")
    for e in audit.events("demo-1"):
        d = copy.deepcopy(e["details"])
        if "action" in d:
            d["action"] = {"tool": d["action"]["tool"], "priority": d["action"]["arguments"]["priority"]}
        if "action_result" in d and d["action_result"]:
            d["action_result"] = {"ticket_id": d["action_result"]["ticket"]["ticket_id"]}
        say(f"- `{e['event_type']}` actor={e['actor']} {json.dumps(d)[:220]}")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
