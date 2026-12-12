"""Unit tests for the Dagster GraphQL parsers and run-id guard (no server)."""

import pytest

from hios.web.dagster import parse_launch, parse_logs, parse_run, run_id_literal

RID = "11111111-2222-3333-4444-555555555555"


def test_parse_launch_success() -> None:
    payload = {
        "data": {
            "launchRun": {
                "__typename": "LaunchRunSuccess",
                "run": {"runId": RID, "status": "QUEUED"},
            }
        }
    }
    out = parse_launch(payload)
    assert out["ok"] is True
    assert out["run_id"] == RID


def test_parse_launch_config_invalid() -> None:
    payload = {
        "data": {
            "launchRun": {
                "__typename": "RunConfigValidationInvalid",
                "pipelineName": "simulate_feed_job",
            }
        }
    }
    out = parse_launch(payload)
    assert out["ok"] is False
    assert "run configuration" in out["error"]


def test_parse_launch_python_error() -> None:
    payload = {"data": {"launchRun": {"__typename": "PythonError", "message": "boom"}}}
    assert parse_launch(payload)["error"] == "boom"


def test_parse_launch_graphql_errors() -> None:
    assert parse_launch({"errors": [{"message": "bad vars"}]})["error"] == "bad vars"


def test_parse_run_terminal_with_stats() -> None:
    payload = {
        "data": {
            "runOrError": {
                "__typename": "Run",
                "runId": RID,
                "status": "SUCCESS",
                "jobName": "simulate_feed_job",
                "stats": {
                    "__typename": "RunStatsSnapshot",
                    "stepsSucceeded": 1,
                    "stepsFailed": 0,
                    "materializations": 0,
                },
            }
        }
    }
    run = parse_run(payload)["run"]
    assert run["terminal"] is True
    assert run["steps_succeeded"] == 1


def test_parse_run_running_is_not_terminal() -> None:
    payload = {
        "data": {
            "runOrError": {
                "__typename": "Run",
                "runId": RID,
                "status": "STARTED",
                "stats": {
                    "__typename": "RunStatsSnapshot",
                    "stepsSucceeded": 0,
                    "stepsFailed": 0,
                    "materializations": 0,
                },
            }
        }
    }
    assert parse_run(payload)["run"]["terminal"] is False


def test_parse_run_without_stats_invents_nothing() -> None:
    payload = {
        "data": {
            "runOrError": {
                "__typename": "Run",
                "runId": RID,
                "status": "STARTED",
                "stats": {"__typename": "PythonError", "message": "x"},
            }
        }
    }
    run = parse_run(payload)["run"]
    assert run["has_stats"] is False
    assert run["steps_succeeded"] is None


def test_parse_run_not_found() -> None:
    payload = {"data": {"runOrError": {"__typename": "RunNotFoundError", "message": "nope"}}}
    out = parse_run(payload)
    assert out["not_found"] is True
    assert out["run"] is None


def test_parse_logs_tail_and_truncation() -> None:
    events = [
        {
            "__typename": "LogMessageEvent",
            "message": f"line{i}",
            "level": "INFO",
            "timestamp": "1700000000000",
            "stepKey": "simulate_feed",
        }
        for i in range(30)
    ]
    payload = {
        "data": {
            "logsForRun": {
                "__typename": "EventConnection",
                "events": events,
                "cursor": "c",
                "hasMore": False,
            }
        }
    }
    out = parse_logs(payload)
    assert len(out["logs"]) == 20
    assert out["logs"][-1]["message"] == "line29"
    assert out["truncated"] is True


def test_run_id_literal_rejects_non_ids() -> None:
    assert run_id_literal(RID) == '"' + RID + '"'
    for bad in ['x") { evil }', "abc", '"' + RID, RID + " "]:
        with pytest.raises(ValueError):
            run_id_literal(bad)
