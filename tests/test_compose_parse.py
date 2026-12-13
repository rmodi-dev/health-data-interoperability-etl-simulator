"""Static checks for compose.yaml (no Docker runtime required)."""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


def _compose() -> dict:
    return yaml.safe_load((REPO_ROOT / "compose.yaml").read_text(encoding="utf-8"))


def test_compose_parses_and_names_services() -> None:
    compose = _compose()
    assert compose["name"] == "hios"
    assert "postgres" in compose["services"]
    assert compose["services"]["postgres"]["container_name"] == "hios-postgres"


def test_postgres_has_healthcheck_and_volume() -> None:
    compose = _compose()
    svc = compose["services"]["postgres"]
    assert "healthcheck" in svc
    assert "pgdata" in svc["volumes"][0]
    assert "pgdata" in compose["volumes"]


def test_all_published_ports_are_loopback_only() -> None:
    compose = _compose()
    ports: list[str] = []
    for svc in compose["services"].values():
        ports.extend(svc.get("ports", []))
    assert ports, "expected at least one published port"
    assert all(str(p).startswith("127.0.0.1:") for p in ports), f"non-loopback port: {ports}"
    assert "127.0.0.1:5432:5432" in ports
    assert "127.0.0.1:2575:2575" in ports


def test_password_is_required_not_defaulted() -> None:
    compose = _compose()
    for svc in compose["services"].values():
        env = svc.get("environment", {})
        if "POSTGRES_PASSWORD" in env:
            assert "${POSTGRES_PASSWORD:?" in env["POSTGRES_PASSWORD"]


def test_mllp_waits_for_healthy_postgres() -> None:
    compose = _compose()
    mllp = compose["services"]["mllp"]
    assert mllp["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert mllp["environment"]["POSTGRES_HOST"] == "postgres"
    assert mllp["container_name"] == "hios-mllp"


def test_monitoring_profile_is_opt_in() -> None:
    compose = _compose()
    for name in ("prometheus", "postgres-exporter"):
        assert compose["services"][name]["profiles"] == ["monitoring"]
    for name in ("postgres", "mllp", "api"):
        assert "profiles" not in compose["services"][name]


def test_monitoring_services_are_memory_bounded() -> None:
    compose = _compose()
    prom = compose["services"]["prometheus"]
    exporter = compose["services"]["postgres-exporter"]
    assert prom["mem_limit"] == "384m"
    assert exporter["mem_limit"] == "64m"
    assert "--storage.tsdb.retention.time=24h" in prom["command"]
    assert "--storage.tsdb.retention.size=256MB" in prom["command"]
    assert "promdata" in compose["volumes"]
    assert any(v.endswith(":ro") for v in prom["volumes"])
