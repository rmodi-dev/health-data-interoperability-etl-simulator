"""Dagster definitions: batch chain gate -> promote -> publish, plus the feed job.

The MLLP listener is event-driven and stays outside Dagster; Dagster owns the
batch chain and its run/asset visibility (ADR 0002). The hourly schedule is
defined but STOPPED by default: enable it deliberately from the ops GUI.
"""

from __future__ import annotations

from dagster import (
    ConfigurableResource,
    DefaultScheduleStatus,
    Definitions,
    MaterializeResult,
    asset,
    define_asset_job,
    schedule,
)
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from hios.core.promote import promote_passed
from hios.db.session import build_engine, build_session_factory, session_scope
from hios.dq.gate import gate_pending
from hios.fhir.r4b import publish_core
from hios.pipeline.feed import simulate_feed_job


class DbResource(ConfigurableResource):
    """Session factory.

    If database_url is empty, uses Settings(); otherwise uses the provided URL.
    """

    database_url: str = ""

    def session_factory(self) -> sessionmaker[Session]:
        if self.database_url:
            engine = create_engine(self.database_url, pool_pre_ping=True)
            return build_session_factory(engine)
        return build_session_factory(build_engine())


@asset(group_name="quality")
def gated(db: DbResource) -> MaterializeResult:
    with session_scope(db.session_factory()) as session:
        summary = gate_pending(session)
    return MaterializeResult(metadata=summary)


@asset(group_name="curation", deps=[gated])
def curated(db: DbResource) -> MaterializeResult:
    with session_scope(db.session_factory()) as session:
        summary = promote_passed(session)
    return MaterializeResult(metadata=summary)


@asset(group_name="fhir", deps=[curated])
def fhir_resources(db: DbResource) -> MaterializeResult:
    with session_scope(db.session_factory()) as session:
        summary = publish_core(session)
    return MaterializeResult(metadata=summary)


refresh_pipeline = define_asset_job("refresh_pipeline", selection=[gated, curated, fhir_resources])


@schedule(
    cron_schedule="0 * * * *",
    job=refresh_pipeline,
    default_status=DefaultScheduleStatus.STOPPED,
)
def hourly_refresh():
    return {}


definitions = Definitions(
    assets=[gated, curated, fhir_resources],
    jobs=[refresh_pipeline, simulate_feed_job],
    schedules=[hourly_refresh],
    resources={"db": DbResource()},
)
