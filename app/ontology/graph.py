"""Builds the RDF knowledge graph and runs SPARQL queries over it.

The graph holds *stable* structure: who owns which device, which apps run on
it, which policy governs an app, and which policies supersede others. It
deliberately does not hold live status (account active, VPN healthy); the
agent reads that from the authoritative MCP tools.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from rdflib import RDF, Graph, Literal, Namespace, URIRef
from rdflib.namespace import XSD

from app.config import settings
from app.rag.ingestion import parse_document
from app.store.repository import Repository

EX = Namespace("https://example.org/itops#")
SCHEMA = Path(__file__).with_name("schema.ttl")
QUERIES = Path(__file__).with_name("queries")

# Application -> (governing policy, default ticket category)
APP_GOVERNANCE = {
    "GlobalVPN": ("POL-VPN-001", "network"),
    "MailClient": ("POL-DEV-002", "email"),
}


def _uri(kind: str, ident: str) -> URIRef:
    return EX[f"{kind}/{ident}"]


def build_graph(repo: Repository, policy_dir: Path | None = None) -> Graph:
    g = Graph()
    g.bind("ex", EX)
    g.parse(SCHEMA, format="turtle")
    g.add((EX.snapshot, EX.snapshotDate, Literal(date.today().isoformat(), datatype=XSD.date)))

    for path in sorted((policy_dir or settings.policy_dir).glob("*.md")):
        meta, _ = parse_document(path)
        p = _uri("policy", meta["document_id"])
        g.add((p, RDF.type, EX.Policy))
        g.add((p, EX.policyId, Literal(meta["document_id"])))
        g.add((p, EX.title, Literal(meta["title"])))
        g.add((p, EX.effectiveDate, Literal(meta["effective_date"], datatype=XSD.date)))
        if meta.get("superseded_by"):
            g.add((_uri("policy", meta["superseded_by"]), EX.supersedes, p))

    for app_name, (policy_id, category) in APP_GOVERNANCE.items():
        a = _uri("app", app_name)
        g.add((a, RDF.type, EX.Application))
        g.add((a, EX.appName, Literal(app_name)))
        g.add((a, EX.governedBy, _uri("policy", policy_id)))
        g.add((a, EX.ticketCategory, Literal(category)))

    for emp in repo.employees.values():
        e = _uri("employee", emp["employee_id"])
        g.add((e, RDF.type, EX.Employee))
        g.add((e, EX.employeeId, Literal(emp["employee_id"])))
        dept = _uri("department", emp["department"].replace(" ", "_"))
        g.add((dept, RDF.type, EX.Department))
        g.add((dept, EX.title, Literal(emp["department"])))
        g.add((e, EX.belongsTo, dept))

    for asset in repo.assets.values():
        d = _uri("device", asset["asset_id"])
        g.add((d, RDF.type, EX.Laptop if asset["device_type"] == "laptop" else EX.Phone))
        g.add((d, EX.assetId, Literal(asset["asset_id"])))
        g.add((_uri("employee", asset["assigned_to"]), EX.owns, d))
        for app_name in asset["applications"]:
            g.add((d, EX.uses, _uri("app", app_name)))

    for t in repo.tickets.values():
        tk = _uri("ticket", t["ticket_id"])
        g.add((tk, RDF.type, EX.SupportTicket))
        g.add((tk, EX.ticketId, Literal(t["ticket_id"])))
        g.add((tk, EX.category, Literal(t["category"])))
        g.add((tk, EX.reportedBy, _uri("employee", t["employee_id"])))
        if t.get("asset_id"):
            g.add((tk, EX.concerns, _uri("device", t["asset_id"])))
    return g


class KnowledgeGraph:
    def __init__(self, graph: Graph):
        self.g = graph
        self._queries = {p.stem: p.read_text() for p in QUERIES.glob("*.rq")}

    def run(self, name: str, **bindings: str) -> list[dict]:
        q = self._queries[name]
        init = {k: Literal(v) for k, v in bindings.items()}
        rows = self.g.query(q, initBindings=init)
        return [{str(var): (str(row[var]) if row[var] is not None else None) for var in rows.vars} for row in rows]

    def devices_using_app(self, employee_id: str, app_name: str) -> list[dict]:
        return self.run("devices_using_app", employeeId=employee_id, appName=app_name)

    def governing_policy(self, app_name: str) -> list[dict]:
        return self.run("governing_policy", appName=app_name)

    def employee_devices(self, employee_id: str) -> list[dict]:
        return self.run("employee_devices", employeeId=employee_id)

    def superseded_policies(self) -> list[dict]:
        return self.run("superseded_policies")
