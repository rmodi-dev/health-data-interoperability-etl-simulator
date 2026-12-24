"""Integration tests: the golden replay reaches its declared outcomes, repeatably."""

import pytest
from sqlalchemy.orm import Session

from hios.replay import CASES, run_replay

pytestmark = pytest.mark.integration


def test_golden_replay_matches_every_expectation(db_session: Session) -> None:
    reports = run_replay(db_session)
    assert len(reports) == len(CASES)
    for case, _outcome, issues in reports:
        assert issues == (), f"{case.name}: {issues}"


def test_golden_replay_is_idempotent_on_a_second_run(db_session: Session) -> None:
    run_replay(db_session)
    for case, _outcome, issues in run_replay(db_session):
        assert issues == (), f"{case.name}: {issues}"
