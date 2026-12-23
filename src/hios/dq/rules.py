"""Pure DQA rules over staged rows: no database, no I/O.

Each rule carries a DAMA-DMBOK dimension so findings speak the vocabulary of
data governance, not ad-hoc error strings. Severity semantics: any 'error'
quarantines the row; 'warning' findings pass with the row still promotion-eligible.
"""

from __future__ import annotations

from dataclasses import dataclass

from hios.db.models import LOINC_SYSTEM, StagedLabResult
from hios.values import compatible_flags, parse_reference_range


@dataclass(frozen=True, slots=True)
class FindingDraft:
    rule_code: str
    rule_title: str
    dama_dimension: str
    severity: str
    field_name: str | None
    observed_value: str | None
    detail: str


def _finding(
    code: str,
    title: str,
    dimension: str,
    severity: str,
    field: str | None,
    observed: str | None,
    detail: str,
) -> FindingDraft:
    return FindingDraft(
        rule_code=code,
        rule_title=title,
        dama_dimension=dimension,
        severity=severity,
        field_name=field,
        observed_value=(observed or "")[:256] or None,
        detail=detail,
    )


def evaluate(staged: StagedLabResult) -> list[FindingDraft]:
    """Apply the nine rules; return drafts in rule order."""
    findings: list[FindingDraft] = []

    if not staged.patient_identifier:
        findings.append(
            _finding(
                "DQ-01",
                "Patient identifier present",
                "completeness",
                "error",
                "patient_identifier",
                staged.patient_identifier,
                "A curated patient identity cannot be built without an identifier.",
            )
        )
    if not staged.filler_order_id:
        findings.append(
            _finding(
                "DQ-02",
                "Filler order id present",
                "completeness",
                "error",
                "filler_order_id",
                staged.filler_order_id,
                "A curated order is keyed by filler order id plus source system.",
            )
        )
    if staged.observed_at is None:
        findings.append(
            _finding(
                "DQ-03",
                "Observation time present",
                "validity",
                "error",
                "observed_at",
                None,
                "A curated result requires an observation timestamp (UTC).",
            )
        )
    if staged.value_numeric is None and staged.value_text is None:
        findings.append(
            _finding(
                "DQ-04",
                "Result value present",
                "validity",
                "error",
                "value_numeric",
                None,
                "A result with neither numeric nor text value carries no information.",
            )
        )
    if staged.test_code_system != LOINC_SYSTEM:
        findings.append(
            _finding(
                "DQ-05",
                "Test code system is LOINC",
                "consistency",
                "error",
                "test_code_system",
                staged.test_code_system,
                "The ingest edge normalises LN/LOINC to the LOINC URI; anything else "
                "is an unmapped vocabulary and must not reach the curated layer.",
            )
        )
    low, high = parse_reference_range(staged.reference_range_text)
    if staged.value_numeric is not None and low is not None and high is not None:
        allowed = compatible_flags(staged.value_numeric, low, high)
        if staged.abnormal_flag and staged.abnormal_flag not in allowed:
            findings.append(
                _finding(
                    "DQ-06",
                    "Abnormal flag agrees with value vs range",
                    "accuracy",
                    "warning",
                    "abnormal_flag",
                    staged.abnormal_flag,
                    f"Value {staged.value_numeric} against {low}-{high} is consistent with "
                    f"{sorted(allowed)}, but the feed declared '{staged.abnormal_flag}'.",
                )
            )
    if (
        staged.observed_at is not None
        and staged.issued_at is not None
        and staged.issued_at < staged.observed_at
    ):
        findings.append(
            _finding(
                "DQ-07",
                "Issue time is not earlier than observation time",
                "consistency",
                "error",
                "issued_at",
                staged.issued_at.isoformat(),
                f"issued_at {staged.issued_at.isoformat()} precedes observed_at "
                f"{staged.observed_at.isoformat()}; issue cannot precede observation.",
            )
        )
    if staged.value_type == "NM" and staged.value_numeric is None and staged.value_text is not None:
        findings.append(
            _finding(
                "DQ-08",
                "Numeric (NM) observation parsed as a number",
                "validity",
                "warning",
                "value_text",
                staged.value_text,
                f"OBX-2 declared NM but the value {staged.value_text!r} is not numeric; "
                "it was kept as text so the observation is not lost, but the numeric "
                "contract is unmet.",
            )
        )
    if staged.value_numeric is not None and (
        not staged.unit_code or not staged.reference_range_text
    ):
        missing_field = "unit_code" if not staged.unit_code else "reference_range_text"
        findings.append(
            _finding(
                "DQ-09",
                "Numeric result carries a unit and a reference range",
                "completeness",
                "warning",
                missing_field,
                staged.unit_code if missing_field == "unit_code" else staged.reference_range_text,
                "A numeric result needs a unit and a reference range to be interpreted "
                "and flag-checked; the value is kept but its context is incomplete.",
            )
        )
    return findings


def verdict(findings: list[FindingDraft]) -> str:
    """Any error quarantines; warnings alone pass."""
    return "quarantined" if any(f.severity == "error" for f in findings) else "passed"
