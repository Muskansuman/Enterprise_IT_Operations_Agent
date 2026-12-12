"""Runs an MCP server as a separate process over stdio, as it would be deployed."""
import sys

from mcp.client.stdio import StdioServerParameters

from app.config import ROOT
from app.mcp.client import MCPToolClient
from tests.conftest import mcp_token, run


def test_employee_server_over_stdio():
    params = StdioServerParameters(command=sys.executable, args=["-m", "app.mcp.servers.run", "employee"], cwd=str(ROOT))
    client = MCPToolClient({"employee": params})
    run(client.discover())
    assert {"get_employee_status", "get_employee_profile", "get_employee_department"} <= set(client.tools)
    ok = run(client.call("get_employee_status", {"employee_id": "E1001"}, mcp_token("E1001")))
    denied = run(client.call("get_employee_status", {"employee_id": "E1002"}, mcp_token("E1001")))
    assert ok.ok and ok.data["status"] == "active"
    assert denied.error_code == "AUTHZ_DENIED"
