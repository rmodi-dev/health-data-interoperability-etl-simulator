"""Integration tests: the gate quarantines, persists findings, and re-gates cleanly."""

import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from hios.db.models import DqaFinding, StagedLabResult
from hios.db.repository import land_message, stage_result
from hios.db.session import build_session_factory
from hios.dq.gate import gate_pending
from hios.ingest.hl7 import parse_oru_r01
from hios.ingest.mllp import CR, EB, unwrap_frame, wrap_frame
from hios.ingest.server import serve
from hios.simulator.generator import generate_batch

pytestmark = pytest.mark.integration


def _stage_payload(db_session: Session, payload: str, control_id: str) -> None:
    landing = land_message(
        db_session,
        channel="hl7_mllp",
        source_system="SYNTH_LIS",
        external_control_id=control_id,
        payload=payload,
    )
    for record in parse_oru_r01(payload):
        stage_result(db_session, landing.message.id, record)


def test_missing_pid_row_is_quarantined_with_finding(db_session: Session) -> None:
    normal = generate_batch(1, seed=42, malformed_ratio=0.0)[0]
    lines = [s for s in normal.payload.split("\r") if s and not s.startswith("PID|")]
    _stage_payload(db_session, "\r".join(lines) + "\r", "DQ-MISSING-PID")
    summary = gate_pending(db_session)
    assert summary["gated"] == 1
    assert summary["quarantined"] == 1
    assert summary["findings"] >= 1
    finding = db_session.execute(select(DqaFinding)).scalar_one()
    assert finding.rule_code == "DQ-01"
    assert finding.dama_dimension == "completeness"
    staged = db_session.execute(select(StagedLabResult)).scalar_one()
    assert staged.dqa_disposition == "quarantined"


def test_non_numeric_nm_carries_value_type_and_warns(db_session: Session) -> None:
    payload = (
        "MSH|^~&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|DQ-NM|P|2.5.1\r"
        "PID|1||MRN-123^^^SYNTH^MR||SYNTHETIC^Test||19800101|M\r"
        "OBR|1|ORD-1|FIL-1|718-7^Hemoglobin^LN|||20260101000000\r"
        "OBX|1|NM|718-7^Hemoglobin^LN||n/a|g/dL|12.0-16.0|N|||F||||20260101010000\r"
    )
    _stage_payload(db_session, payload, "DQ-NM")
    staged = db_session.execute(select(StagedLabResult)).scalar_one()
    assert staged.value_type == "NM"
    assert staged.value_numeric is None
    assert staged.value_text == "n/a"
    summary = gate_pending(db_session)
    assert summary["passed"] == 1
    assert summary["quarantined"] == 0
    finding = db_session.execute(
        select(DqaFinding).where(DqaFinding.rule_code == "DQ-08")
    ).scalar_one()
    assert finding.severity == "warning"


def test_clean_batch_passes_and_regate_is_idempotent(db_session: Session) -> None:
    batch = generate_batch(3, seed=42, malformed_ratio=0.0)
    for m in batch:
        _stage_payload(db_session, m.payload, m.control_id)
    expected = sum(m.obx_count for m in batch)  # gate counts observations, not messages
    first = gate_pending(db_session)
    assert first["gated"] == expected
    assert first["passed"] == expected
    assert first["quarantined"] == 0
    findings_after_first = db_session.execute(
        select(func.count()).select_from(DqaFinding)
    ).scalar_one()
    second = gate_pending(db_session)
    assert second["gated"] == 0
    assert (
        db_session.execute(select(func.count()).select_from(DqaFinding)).scalar_one()
        == findings_after_first
    )


def test_regate_all_replaces_verdict_without_duplicates(db_session: Session) -> None:
    normal = generate_batch(1, seed=42, malformed_ratio=0.0)[0]
    _stage_payload(db_session, normal.payload, "DQ-REGATE")
    staged = db_session.execute(select(StagedLabResult)).scalar_one()
    staged.value_numeric = Decimal("13.5")
    staged.reference_range_text = "12.0-16.0"
    staged.abnormal_flag = "N"
    db_session.flush()
    assert gate_pending(db_session)["findings"] == 0
    staged.abnormal_flag = "H"  # disagree with an in-range value
    db_session.flush()
    assert gate_pending(db_session, include_decided=True)["findings"] == 1
    staged.abnormal_flag = "N"
    db_session.flush()
    summary = gate_pending(db_session, include_decided=True)
    assert summary["findings"] == 0
    assert db_session.execute(select(func.count()).select_from(DqaFinding)).scalar_one() == 0


def test_warning_only_row_passes_with_finding(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    normal = generate_batch(1, seed=42, malformed_ratio=0.0)[0]
    asyncio.run(_send_one(factory, normal.payload))
    staged = db_session.execute(select(StagedLabResult)).scalar_one()
    staged.value_numeric = Decimal("99.0")  # outside 12-16 while flag says N
    db_session.flush()
    summary = gate_pending(db_session)
    assert summary["passed"] == 1
    assert summary["quarantined"] == 0
    finding = db_session.execute(select(DqaFinding)).scalar_one()
    assert finding.rule_code == "DQ-06"
    assert finding.severity == "warning"


async def _send_one(factory: sessionmaker[Session], payload: str) -> None:
    server = await serve(factory, host="127.0.0.1", port=0)
    port = server.sockets[0].getsockname()[1]
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(wrap_frame(payload.encode("ascii")))
        await writer.drain()
        unwrap_frame(await reader.readuntil(EB + CR))
        writer.close()
        await writer.wait_closed()
    finally:
        server.close()
        await server.wait_closed()


def test_inverted_timestamps_quarantined_with_temporal_finding(db_session: Session) -> None:
    payload = (
        "MSH|^~&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101120000||ORU^R01|DQ-TIME|P|2.5.1\r"
        "PID|1||MRN-123^^^SYNTH^MR||SYNTHETIC^Test||19800101|M\r"
        "OBR|1|ORD-1|FIL-1|718-7^Hemoglobin^LN|||20260101120000\r"
        "OBX|1|NM|718-7^Hemoglobin^LN||13.5|g/dL|12.0-16.0|N|||F||||20260101110000\r"
    )
    _stage_payload(db_session, payload, "DQ-TIME")
    summary = gate_pending(db_session)
    assert summary["quarantined"] == 1
    finding = db_session.execute(
        select(DqaFinding).where(DqaFinding.rule_code == "DQ-07")
    ).scalar_one()
    assert finding.dama_dimension == "consistency"
    assert finding.severity == "error"
    staged = db_session.execute(select(StagedLabResult)).scalar_one()
    assert staged.dqa_disposition == "quarantined"


def test_absent_code_system_is_quarantined_by_dq_05(db_session: Session) -> None:
    payload = (
        "MSH|^~&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|DQ-SYS|P|2.5.1\r"
        "PID|1||MRN-123^^^SYNTH^MR||SYNTHETIC^Test||19800101|M\r"
        "OBR|1|ORD-1|FIL-1|718-7^Hemoglobin|||20260101000000\r"
        "OBX|1|NM|718-7^Hemoglobin||13.5|g/dL|12.0-16.0|N|||F||||20260101010000\r"
    )
    _stage_payload(db_session, payload, "DQ-SYS")
    summary = gate_pending(db_session)
    assert summary["quarantined"] == 1
    finding = db_session.execute(
        select(DqaFinding).where(DqaFinding.rule_code == "DQ-05")
    ).scalar_one()
    assert finding.dama_dimension == "consistency"
    assert finding.severity == "error"
