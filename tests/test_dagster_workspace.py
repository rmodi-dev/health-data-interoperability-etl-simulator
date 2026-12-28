"""Unit tests: the Dagster workspace and the console selector agree on one location."""

from pathlib import Path

import yaml

from hios.web.settings import WebSettings

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_workspace_loads_the_module_under_the_selector_location_name() -> None:
    workspace = yaml.safe_load((REPO_ROOT / "workspace.yaml").read_text(encoding="utf-8"))
    (entry,) = workspace["load_from"]
    module = entry["python_module"]
    assert module["module_name"] == "hios.pipeline.assets"
    assert module["location_name"] == WebSettings().dagster_location_name


def test_dagster_up_detaches_both_and_down_stops_both() -> None:
    """setsid makes each a group leader, so down can signal the whole tree.

    Killing only the uv wrapper left the dagster children running: the target
    reported success while four processes survived.
    """
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    assert "nohup setsid uv run dagster-daemon run -w workspace.yaml" in makefile
    assert "nohup setsid uv run dagster-webserver -w workspace.yaml" in makefile
    down = makefile.split("dagster-down:")[1].split("\n\n")[0]
    assert "daemon.pid" in down
    assert "webserver.pid" in down
    assert down.count("kill -TERM -- -") == 2


def test_dagster_up_starts_daemon_and_webserver_from_the_shared_workspace() -> None:
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    assert "dagster-daemon run -w workspace.yaml" in makefile
    assert "dagster-webserver -w workspace.yaml" in makefile
