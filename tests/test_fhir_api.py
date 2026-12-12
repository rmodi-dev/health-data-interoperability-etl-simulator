"""Unit tests: FHIR builders and the anonymous API guard (no database)."""

from fastapi.testclient import TestClient

from hios.web.app import create_app
from hios.web.fhir_api import (
    SUPPORTED_TYPES,
    capability_statement,
    operation_outcome,
    search_bundle,
)

BASE = "https://hios.example.org"


def test_capability_declares_r4b_and_fhir_json() -> None:
    cap = capability_statement(BASE)
    assert cap["resourceType"] == "CapabilityStatement"
    assert cap["fhirVersion"] == "4.3.0"
    assert cap["format"] == ["application/fhir+json"]


def test_capability_lists_only_supported_types() -> None:
    cap = capability_statement(BASE)
    declared = [r["type"] for r in cap["rest"][0]["resource"]]
    assert declared == list(SUPPORTED_TYPES)


def test_capability_declares_read_and_search() -> None:
    cap = capability_statement(BASE)
    for resource in cap["rest"][0]["resource"]:
        codes = {i["code"] for i in resource["interaction"]}
        assert codes == {"read", "search-type"}


def test_capability_declares_no_write_interactions() -> None:
    cap = capability_statement(BASE)
    forbidden = {"create", "update", "delete", "patch", "vread", "history-type"}
    for resource in cap["rest"][0]["resource"]:
        codes = {i["code"] for i in resource["interaction"]}
        assert not codes & forbidden


def test_capability_does_not_claim_a_profile_canonical() -> None:
    cap = capability_statement(BASE)
    for resource in cap["rest"][0]["resource"]:
        assert "profile" not in resource
        assert "not an AU Core conformance claim" in resource["documentation"]


def test_operation_outcome_shape() -> None:
    outcome = operation_outcome("error", "not-found", "absent")
    assert outcome["resourceType"] == "OperationOutcome"
    assert outcome["issue"][0]["code"] == "not-found"


def test_search_bundle_entries_and_total() -> None:
    bundle = search_bundle("Observation", [{"id": "a"}, {"id": "b"}], BASE)
    assert bundle["type"] == "searchset"
    assert bundle["total"] == 2
    assert bundle["entry"][0]["fullUrl"] == f"{BASE}/fhir/Observation/a"


def test_anonymous_fhir_requests_get_401_operation_outcome() -> None:
    with TestClient(create_app()) as client:
        for path in ("/fhir/metadata", "/fhir/Observation", "/fhir/Observation/abc"):
            r = client.get(path)
            assert r.status_code == 401
            assert r.json()["resourceType"] == "OperationOutcome"
            assert r.headers["content-type"].startswith("application/fhir+json")
