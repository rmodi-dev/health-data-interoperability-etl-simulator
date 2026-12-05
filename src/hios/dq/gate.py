"""Persistence for the DQA verdict. Caller owns the transaction boundary.

Findings are a recomputed verdict, not an append-only log: re-gating replaces
the row's findings in the same transaction. Raw and staged rows stay immutable;
quarantined rows are never deleted.
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from hios.db.models import DqaFinding, StagedLabResult
from hios.dq.rules import evaluate, verdict


def gate_staged(session: Session, staged: StagedLabResult) -> int:
    """Evaluate one staged row, replace its findings, set its disposition."""
    drafts = evaluate(staged)
    session.execute(delete(DqaFinding).where(DqaFinding.staged_result_id == staged.id))
    for d in drafts:
        session.add(
            DqaFinding(
                id=uuid.uuid4(),
                raw_message_id=staged.raw_message_id,
                staged_result_id=staged.id,
                rule_code=d.rule_code,
                rule_title=d.rule_title,
                dama_dimension=d.dama_dimension,
                severity=d.severity,
                field_name=d.field_name,
                observed_value=d.observed_value,
                detail=d.detail,
            )
        )
    staged.dqa_disposition = verdict(drafts)
    session.flush()
    return len(drafts)


def gate_pending(session: Session, *, include_decided: bool = False) -> dict[str, int]:
    """Gate pending rows (or every row with include_decided); never commits."""
    stmt = select(StagedLabResult)
    if not include_decided:
        stmt = stmt.where(StagedLabResult.dqa_disposition == "pending")
    rows = session.execute(stmt).scalars().all()
    passed = quarantined = findings = 0
    for row in rows:
        findings += gate_staged(session, row)
        if row.dqa_disposition == "passed":
            passed += 1
        else:
            quarantined += 1
    return {"gated": len(rows), "passed": passed, "quarantined": quarantined, "findings": findings}
