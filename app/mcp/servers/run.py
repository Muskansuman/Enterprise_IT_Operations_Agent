"""Run one MCP server as its own process over stdio or streamable HTTP.

    python -m app.mcp.servers.run employee            # stdio
    python -m app.mcp.servers.run ticket --http 8102   # streamable HTTP

The agent can then point MCPToolClient at StdioServerParameters or the URL
instead of the in-process server objects used in tests.
"""
import argparse

from app.mcp.servers import asset, employee, ticket

SERVERS = {"employee": employee.server, "asset": asset.server, "ticket": ticket.server}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name", choices=sorted(SERVERS))
    ap.add_argument("--http", type=int, default=None)
    a = ap.parse_args()
    srv = SERVERS[a.name]
    if a.http:
        srv.run(transport="streamable-http", port=a.http)
    else:
        srv.run()
