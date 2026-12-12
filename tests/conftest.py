from __future__ import annotations

import asyncio
import logging

import pytest

from app.agents.service import AgentService, build_runtime
from app.audit.log import AuditLog
from app.auth.rbac import scopes_for_roles
from app.auth.tokens import Principal, dev_idp
from app.config import settings
from app.mcp.client import MCPToolClient, default_servers
from app.store.repository import faults, repo

logging.getLogger("mcp").setLevel(logging.CRITICAL)

ROLES = {"E1001": ["employee"], "E1002": ["employee"], "E1004": ["employee"], "E1006": ["employee"],
         "E2001": ["employee", "it_support"], "E2002": ["employee", "it_admin"], "E3001": ["auditor"]}


@pytest.fixture(autouse=True)
def clean_state():
    repo.reset()
    faults.reset()
    yield
    faults.reset()


def principal(user: str) -> Principal:
    roles = ROLES[user]
    return Principal(user, tuple(roles), tuple(scopes_for_roles(roles)), "test")


def mcp_token(user: str, **kw) -> str:
    roles = ROLES[user]
    return dev_idp.issue(user, roles, scopes_for_roles(roles), audience=kw.pop("audience", settings.mcp_audience), **kw)


def api_token(user: str, **kw) -> str:
    roles = ROLES[user]
    return dev_idp.issue(user, roles, scopes_for_roles(roles), **kw)


@pytest.fixture
def mcp_client() -> MCPToolClient:
    c = MCPToolClient(default_servers())
    asyncio.run(c.discover())
    return c


@pytest.fixture
def audit() -> AuditLog:
    return AuditLog(path="/tmp/itops_test_audit.jsonl")


@pytest.fixture
def agent(audit) -> AgentService:
    svc = AgentService(build_runtime(audit=audit))
    asyncio.run(svc.start())
    return svc


def run(coro):
    return asyncio.run(coro)
