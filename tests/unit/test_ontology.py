import pytest
from rdflib import OWL, RDF

from app.ontology.graph import EX, KnowledgeGraph, build_graph
from app.store.repository import Repository


@pytest.fixture(scope="module")
def kg():
    return KnowledgeGraph(build_graph(Repository()))


def test_schema_classes_and_properties(kg):
    for cls in ("Employee", "Device", "Application", "Policy", "SupportTicket"):
        assert (EX[cls], RDF.type, OWL.Class) in kg.g
    for prop in ("owns", "uses", "governedBy", "belongsTo", "reportedBy", "concerns"):
        assert (EX[prop], RDF.type, OWL.ObjectProperty) in kg.g


def test_devices_using_vpn(kg):
    rows = kg.devices_using_app("E1001", "GlobalVPN")
    assert rows == [{"assetId": "LT-5001", "appName": "GlobalVPN", "policyId": "POL-VPN-001", "category": "network"}]


def test_phone_without_vpn_not_returned(kg):
    assert all(r["assetId"] != "PH-7001" for r in kg.devices_using_app("E1001", "GlobalVPN"))


def test_employee_devices_and_department(kg):
    rows = kg.employee_devices("E1001")
    assert {r["assetId"] for r in rows} == {"LT-5001", "PH-7001"}
    assert {r["department"] for r in rows} == {"Engineering"}


def test_superseded_policy_relation(kg):
    assert kg.superseded_policies() == [{"oldPolicyId": "POL-VPN-000", "newPolicyId": "POL-VPN-001"}]


def test_graph_holds_no_live_status(kg):
    # Live account/VPN status must come from tools, never from the snapshot.
    assert not list(kg.g.triples((None, EX.status, None)))
