"""Employee Directory MCP server (read-only)."""
from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver import Context, MCPServer
from pydantic import BaseModel, Field

from app.auth.rbac import can_read_restricted_fields
from app.mcp.servers.common import guard, not_found
from app.store.repository import repo

server = MCPServer("employee-directory", instructions="Read-only access to synthetic employee records.")

EmployeeId = Field(pattern=r"^E\d{4}$", description="Employee ID, e.g. E1001")


class EmployeeProfile(BaseModel):
    employee_id: str
    name: str
    email: str
    department: str
    status: Literal["active", "suspended", "terminated"]
    location: str
    restricted_fields: dict[str, str] | None = None


class EmployeeStatus(BaseModel):
    employee_id: str
    status: Literal["active", "suspended", "terminated"]


class EmployeeDepartment(BaseModel):
    employee_id: str
    department: str


def _load(employee_id: str) -> dict:
    e = repo.employee(employee_id)
    if e is None:
        raise not_found("employee", employee_id)
    return e


@server.tool(description="Get an employee's directory profile. Restricted fields are returned to IT Admin only.")
async def get_employee_profile(employee_id: str = EmployeeId, ctx: Context = None) -> EmployeeProfile:
    principal = await guard(ctx, "get_employee_profile", employee_id)
    e = _load(employee_id)
    if not can_read_restricted_fields(principal):
        e["restricted_fields"] = None
    e.pop("roles", None)
    return EmployeeProfile(**e)


@server.tool(description="Get whether an employee account is active, suspended or terminated.")
async def get_employee_status(employee_id: str = EmployeeId, ctx: Context = None) -> EmployeeStatus:
    await guard(ctx, "get_employee_status", employee_id)
    e = _load(employee_id)
    return EmployeeStatus(employee_id=employee_id, status=e["status"])


@server.tool(description="Get an employee's department.")
async def get_employee_department(employee_id: str = EmployeeId, ctx: Context = None) -> EmployeeDepartment:
    await guard(ctx, "get_employee_department", employee_id)
    e = _load(employee_id)
    return EmployeeDepartment(employee_id=employee_id, department=e["department"])
