"""Unit tests for Dagster definitions (no Dagster instance, no database)."""

from dagster import DefaultScheduleStatus

from hios.pipeline.assets import (
    curated,
    fhir_resources,
    gated,
    hourly_refresh,
    refresh_pipeline,
    simulate_feed_job,
)


def test_asset_keys_and_job_names() -> None:
    assert {k.to_user_string() for k in gated.keys} == {"gated"}
    assert {k.to_user_string() for k in curated.keys} == {"curated"}
    assert {k.to_user_string() for k in fhir_resources.keys} == {"fhir_resources"}
    assert refresh_pipeline.name == "refresh_pipeline"
    assert simulate_feed_job.name == "simulate_feed_job"


def test_schedule_is_hourly_and_stopped_by_default() -> None:
    assert hourly_refresh.cron_schedule == "0 * * * *"
    assert hourly_refresh.default_status == DefaultScheduleStatus.STOPPED
