"""Start a Temporal worker for the ticket workflows. Requires a Temporal server
(docker compose up temporal) and TEMPORAL_ADDRESS, default localhost:7233."""
import asyncio
import os

from temporalio.client import Client
from temporalio.worker import Worker

from app.workflows.temporal_workflows import (
    CreateSupportTicketWorkflow, create_ticket_activity, verify_ticket_activity,
)

TASK_QUEUE = "itops-tickets"


async def main() -> None:
    client = await Client.connect(os.environ.get("TEMPORAL_ADDRESS", "localhost:7233"))
    worker = Worker(client, task_queue=TASK_QUEUE, workflows=[CreateSupportTicketWorkflow],
                    activities=[create_ticket_activity, verify_ticket_activity])
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
