"""Read-only FHIR R4B facade over published fhir.resource rows.

Access is authenticated and audited (ADR 0005): publicly reachable over Tailscale
Funnel, but a console session is required. No write interactions exist.

The CapabilityStatement declares only what is implemented. PROFILE_DECLARED is a
whitespace-free URN (valid canonical syntax), but no StructureDefinition is
published for it, so it is reported as documentation rather than as a `profile`
canonical.

Builders are pure so they are unit-testable without a database.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hios.db.models import FhirResource
from hios.fhir.r4b import PROFILE_DECLARED

FHIR_VERSION = "4.3.0"
FHIR_MEDIA_TYPE = "application/fhir+json"
SUPPORTED_TYPES = ("Patient", "Specimen", "Observation", "DiagnosticReport")
SUBJECT_TYPES = ("Specimen", "Observation", "DiagnosticReport")
DEFAULT_COUNT = 20
MAX_COUNT = 100

SYNTHETIC_NOTE = (
    "Synthetic data only. Not for clinical use. AU Core-inspired subset; "
    "not an AU Core conformance claim."
)


def search_params_for(rtype: str) -> tuple[str, ...]:
    """Search parameters this facade actually implements for a resource type."""
    if rtype == "Patient":
        return ("identifier", "_count")
    return ("patient", "_count")


def operation_outcome(severity: str, code: str, diagnostics: str) -> dict[str, Any]:
    return {
        "resourceType": "OperationOutcome",
        "issue": [{"severity": severity, "code": code, "diagnostics": diagnostics}],
    }


def capability_statement(base_url: str) -> dict[str, Any]:
    resources: list[dict[str, Any]] = []
    for rtype in SUPPORTED_TYPES:
        params = [
            {
                "name": name,
                "type": "token" if name == "identifier" else "reference",
                "documentation": (
                    "Matches the first identifier value written by the projection."
                    if name == "identifier"
                    else "Matches subject.reference exactly, e.g. Patient/<id>."
                ),
            }
            for name in search_params_for(rtype)
            if name != "_count"
        ]
        resources.append(
            {
                "type": rtype,
                "documentation": f"{SYNTHETIC_NOTE} Profile: {PROFILE_DECLARED}",
                "interaction": [{"code": "read"}, {"code": "search-type"}],
                "searchParam": params,
            }
        )
    return {
        "resourceType": "CapabilityStatement",
        "status": "active",
        "kind": "instance",
        "fhirVersion": FHIR_VERSION,
        "format": ["application/fhir+json"],
        "software": {"name": "HIOS synthetic FHIR facade"},
        "implementation": {"description": SYNTHETIC_NOTE, "url": f"{base_url}/fhir"},
        "rest": [
            {
                "mode": "server",
                "documentation": (
                    "Read-only. A console session is required (ADR 0005); "
                    "reads and searches are audited."
                ),
                "security": {"description": "Authenticated console session; no anonymous access."},
                "resource": resources,
            }
        ],
    }


def search_bundle(rtype: str, payloads: list[dict[str, Any]], base_url: str) -> dict[str, Any]:
    entries = [
        {
            "fullUrl": f"{base_url}/fhir/{rtype}/{payload.get('id')}",
            "resource": payload,
        }
        for payload in payloads
    ]
    return {
        "resourceType": "Bundle",
        "type": "searchset",
        "total": len(entries),
        "entry": entries,
    }


def read_resource(session: Session, rtype: str, logical_id: str) -> dict[str, Any] | None:
    """Latest version of one resource, or None."""
    row = (
        session.execute(
            select(FhirResource)
            .where(FhirResource.resource_type == rtype, FhirResource.logical_id == logical_id)
            .order_by(FhirResource.version_id.desc())
        )
        .scalars()
        .first()
    )
    return row.payload if row is not None else None


def search_resources(
    session: Session,
    rtype: str,
    *,
    patient: str | None = None,
    identifier: str | None = None,
    count: int = DEFAULT_COUNT,
) -> list[dict[str, Any]]:
    stmt = select(FhirResource).where(FhirResource.resource_type == rtype)
    if patient:
        stmt = stmt.where(
            func.jsonb_extract_path_text(FhirResource.payload, "subject", "reference")
            == f"Patient/{patient}"
        )
    if identifier:
        stmt = stmt.where(
            func.jsonb_extract_path_text(FhirResource.payload, "identifier", "0", "value")
            == identifier
        )
    rows = session.execute(stmt.order_by(FhirResource.logical_id).limit(count)).scalars().all()
    return [row.payload for row in rows]
