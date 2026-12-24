"""Golden replay: a committed synthetic corpus with declarative expectations.

Each case names a fixture, the defect it carries, and the DQA rules and disposition
it must produce. run_replay() drives every case through the real ingest path --
land, stage, gate, promote, publish -- and compares observed against expected.

Expectations are STATE-based, not delta-based, so the replay is re-runnable:
landing is idempotent, so a second run must reach the same verdicts. The one
exception is the duplicate case, which must never create a new raw row.

All data is synthetic. Every control id is prefixed GOLDEN- so replay traffic is
identifiable in raw.ingest_message and never mistaken for a real feed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hios.core.promote import promote_passed
from hios.db.models import DqaFinding, FhirResource, LabResult, StagedLabResult
from hios.db.repository import land_message, set_ingest_status, stage_result
from hios.dq.gate import gate_pending
from hios.fhir.r4b import publish_core
from hios.ingest.astm import AstmFramingError, parse_header, parse_lis2a2, unwrap_frame, wrap_frame
from hios.ingest.hl7 import parse_oru_r01
from hios.ingest.mllp import parse_msh_fields

FIXTURES = Path(__file__).parent / "fixtures"


@dataclass(frozen=True)
class ReplayCase:
    """One golden case: fixture, declared defect, and expected outcome."""

    name: str
    protocol: str  # "hl7" | "astm"
    fixture: str
    defect: str  # none | bad_checksum | inverted_timestamp | unmapped_code | duplicate
    expect_rules: tuple[str, ...]
    expect_disposition: str  # passed | quarantined | rejected


CASES: tuple[ReplayCase, ...] = (
    ReplayCase("hl7_valid", "hl7", "hl7_valid.hl7", "none", (), "passed"),
    ReplayCase("astm_valid", "astm", "astm_valid.astm", "none", (), "passed"),
    ReplayCase("astm_bad_checksum", "astm", "astm_valid.astm", "bad_checksum", (), "rejected"),
    ReplayCase(
        "hl7_inverted_timestamp",
        "hl7",
        "hl7_inverted.hl7",
        "inverted_timestamp",
        ("DQ-07",),
        "quarantined",
    ),
    ReplayCase(
        "hl7_unmapped_code", "hl7", "hl7_unmapped.hl7", "unmapped_code", ("DQ-05",), "quarantined"
    ),
    ReplayCase("hl7_duplicate", "hl7", "hl7_valid.hl7", "duplicate", (), "passed"),
)


def load_fixture(name: str) -> str:
    """Read a committed fixture and normalise its line endings to CR.

    Fixtures are stored as ordinary LF text so they stay readable and diffable;
    both wire protocols are CR-delimited, so the loader normalises here rather
    than committing control bytes.
    """
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return text.replace("\r\n", "\r").replace("\n", "\r")


@dataclass(frozen=True)
class CaseOutcome:
    """What one replay case actually did."""

    name: str
    disposition: str
    rules: tuple[str, ...]
    new_raw: bool
    fhir_resources: int


def _identity(case: ReplayCase, text: str) -> tuple[str, str]:
    """Return (control id, sender) from the protocol's own header."""
    if case.protocol == "astm":
        header = parse_header(text)
        return header.control_id, header.sender
    msh = parse_msh_fields(text.encode("ascii"))
    return msh.control_id, msh.sending_app


def run_case(session: Session, case: ReplayCase) -> CaseOutcome:
    """Replay one case through the real ingest path and report what happened.

    Never commits: the caller owns the transaction boundary, exactly as the
    listeners do.
    """
    text = load_fixture(case.fixture)

    if case.defect == "bad_checksum":
        frame = bytearray(wrap_frame(text))
        frame[-3] = ord("0") if frame[-3] != ord("0") else ord("1")
        try:
            unwrap_frame(bytes(frame))
        except AstmFramingError:
            return CaseOutcome(case.name, "rejected", (), False, 0)
        raise AssertionError(f"{case.name}: a corrupted frame was accepted")

    control_id, sender = _identity(case, text)
    channel = "lis2a2" if case.protocol == "astm" else "hl7_mllp"
    parse = parse_lis2a2 if case.protocol == "astm" else parse_oru_r01
    try:
        records = parse(text)
    except ValueError:
        records = None

    landing = land_message(
        session,
        channel=channel,
        source_system=sender,
        external_control_id=control_id,
        payload=text,
    )
    if records is None:
        set_ingest_status(session, landing.message.id, "parse_failed")
    else:
        for record in records:
            stage_result(session, landing.message.id, record)
        set_ingest_status(session, landing.message.id, "parsed")
    session.flush()

    gate_pending(session)
    promote_passed(session)
    publish_core(session)

    staged = (
        session.execute(
            select(StagedLabResult).where(StagedLabResult.raw_message_id == landing.message.id)
        )
        .scalars()
        .all()
    )
    rules = tuple(
        sorted(
            session.execute(
                select(DqaFinding.rule_code).where(DqaFinding.raw_message_id == landing.message.id)
            )
            .scalars()
            .all()
        )
    )
    if records is None:
        disposition = "parse_failed"
    elif staged:
        disposition = staged[0].dqa_disposition
    else:
        disposition = "no_observations"

    fhir = session.execute(
        select(func.count())
        .select_from(FhirResource)
        .join(LabResult, FhirResource.core_lab_result_id == LabResult.id)
        .join(StagedLabResult, LabResult.staged_result_id == StagedLabResult.id)
        .where(StagedLabResult.raw_message_id == landing.message.id)
    ).scalar_one()

    return CaseOutcome(case.name, disposition, rules, landing.created, fhir)


def problems(case: ReplayCase, outcome: CaseOutcome) -> tuple[str, ...]:
    """Compare observed against expected; empty means the case is green."""
    issues: list[str] = []
    if outcome.disposition != case.expect_disposition:
        issues.append(f"disposition {outcome.disposition!r} != {case.expect_disposition!r}")
    if outcome.rules != case.expect_rules:
        issues.append(f"rules {outcome.rules} != {case.expect_rules}")
    if case.defect == "duplicate" and outcome.new_raw:
        issues.append("duplicate created a new raw row")
    if case.expect_disposition == "passed" and outcome.fhir_resources < 1:
        issues.append("passed case produced no FHIR resource")
    if case.expect_disposition != "passed" and outcome.fhir_resources:
        issues.append(f"expected no FHIR rows, observed {outcome.fhir_resources}")
    return tuple(issues)


def run_replay(session: Session) -> list[tuple[ReplayCase, CaseOutcome, tuple[str, ...]]]:
    """Replay every case in declared order; never commits."""
    reports: list[tuple[ReplayCase, CaseOutcome, tuple[str, ...]]] = []
    for case in CASES:
        outcome = run_case(session, case)
        reports.append((case, outcome, problems(case, outcome)))
    return reports
