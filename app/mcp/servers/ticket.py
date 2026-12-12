"""Support Ticket MCP server: read tools plus one write tool."""
from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from app.mcp.servers.common import guard, not_found, principal_from
from app.auth.rbac import can_call_tool
from app.store.repository import repo

server = MCPServer("support-tickets", instructions="Synthetic ticketing system.")

Category = Literal["network", "software", "hardware", "access", "security", "email"]
Priority = Literal["low", "medium", "high"]


class Ticket(BaseModel):
    ticket_id: str
    employee_id: str
    category: str
    summary: str
    description: str
    priority: str
    status: str
    asset_id: str | None = None
    created_by: str


class TicketList(BaseModel):
    employee_id: str
    tickets: list[Ticket]


class CreateTicketResult(BaseModel):
    ticket: Ticket
    created: bool = Field(description="False when the idempotency key was already used; the existing ticket is returned.")


@server.tool(description="Get one ticket by ID.")
async def get_ticket(ticket_id: str = Field(pattern=r"^TCK-\d{4}$"), ctx: Context = None) -> Ticket:
    principal = principal_from(ctx)
    t = repo.ticket(ticket_id)
    if t is None and not can_call_tool(principal, "get_ticket", None).allowed:
        raise ToolError("AUTHZ_DENIED: Caller may only access their own records")
    await guard(ctx, "get_ticket", t["employee_id"] if t else None)
    if t is None:
        raise not_found("ticket", ticket_id)
    return Ticket(**t)


@server.tool(description="List open tickets for an employee.")
async def list_open_tickets(employee_id: str = Field(pattern=r"^E\d{4}$"), ctx: Context = None) -> TicketList:
    await guard(ctx, "list_open_tickets", employee_id)
    return TicketList(employee_id=employee_id, tickets=[Ticket(**t) for t in repo.open_tickets(employee_id)])


@server.tool(description="Create a support ticket for an authorized employee. Idempotent per idempotency_key.")
async def create_support_ticket(
    employee_id: str = Field(pattern=r"^E\d{4}$"),
    category: Category = Field(),
    summary: str = Field(min_length=5, max_length=120),
    description: str = Field(min_length=5, max_length=2000),
    priority: Priority = Field(),
    idempotency_key: str = Field(min_length=8, max_length=128),
    asset_id: str | None = Field(default=None, pattern=r"^[A-Z]{2}-\d{4}$"),
    ctx: Context = None,
) -> CreateTicketResult:
    principal = await guard(ctx, "create_support_ticket", employee_id)
    emp = repo.employee(employee_id)
    if emp is None:
        raise not_found("employee", employee_id)
    if asset_id is not None:
        a = repo.asset(asset_id)
        if a is None or a["assigned_to"] != employee_id:
            raise ToolError("INVALID_ARGUMENT: asset is not assigned to this employee")
    ticket, created = repo.create_ticket(
        employee_id=employee_id, category=category, summary=summary, description=description,
        priority=priority, asset_id=asset_id, created_by=principal.subject, idempotency_key=idempotency_key,
    )
    return CreateTicketResult(ticket=Ticket(**ticket), created=created)
