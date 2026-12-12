"""Temporal activities are tested directly. The full workflow test needs the Temporal
time-skipping test server, which the SDK downloads on first use; it is skipped when unavailable."""
import asyncio
import uuid

import pytest

from app.store.repository import repo
from app.workflows.temporal_workflows import (
    ActivityInput, ApprovalSignal, CreateSupportTicketWorkflow, TicketRequest,
    create_ticket_activity, verify_ticket_activity,
)

ARGS = {"employee_id": "E1001", "category": "network", "summary": "VPN not connecting",
        "description": "Certificate expired on LT-5001", "priority": "medium", "asset_id": "LT-5001"}


def test_create_activity_is_idempotent():
    inp = ActivityInput("E2001", ["employee", "it_support"], "create_support_ticket", {**ARGS, "idempotency_key": "wf-1:create"})
    a = asyncio.run(create_ticket_activity(inp))
    b = asyncio.run(create_ticket_activity(inp))  # e.g. an activity retry after a lost response
    assert a["ticket"]["ticket_id"] == b["ticket"]["ticket_id"] and b["created"] is False
    v = asyncio.run(verify_ticket_activity(ActivityInput("E2001", ["it_support"], "get_ticket", {"ticket_id": a["ticket"]["ticket_id"]})))
    assert v["status"] == "open"


def test_activity_raises_non_retryable_on_authz():
    from temporalio.exceptions import ApplicationError
    inp = ActivityInput("E3001", ["auditor"], "create_support_ticket", {**ARGS, "idempotency_key": "wf-2:create"})
    with pytest.raises(ApplicationError) as exc:
        asyncio.run(create_ticket_activity(inp))
    assert exc.value.non_retryable


@pytest.mark.temporal
def test_workflow_waits_for_approval_then_creates_once():
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker

    async def scenario():
        try:
            env = await WorkflowEnvironment.start_time_skipping()
        except Exception as exc:  # no network to download the test server
            pytest.skip(f"Temporal test server unavailable: {exc.__class__.__name__}")
        async with env:
            async with Worker(env.client, task_queue="t", workflows=[CreateSupportTicketWorkflow],
                              activities=[create_ticket_activity, verify_ticket_activity]):
                wid = f"wf-{uuid.uuid4().hex[:6]}"
                h = await env.client.start_workflow(CreateSupportTicketWorkflow.run, TicketRequest("r1", "E1001", ARGS),
                                                    id=wid, task_queue="t")
                assert (await h.query(CreateSupportTicketWorkflow.status))["status"] == "awaiting_approval"
                await h.signal(CreateSupportTicketWorkflow.approve, ApprovalSignal("approved", "E2001", ["it_support"]))
                return await h.result()

    out = asyncio.run(scenario())
    assert out["status"] == "completed"
    assert sum(1 for t in repo.tickets.values() if t["summary"] == ARGS["summary"]) == 1
