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


def test_monitoring_starts_with_the_stack() -> None:
    compose = _compose()
    for name in ("prometheus", "postgres-exporter"):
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


def test_astm_service_reuses_the_image_and_waits_for_postgres() -> None:
    compose = _compose()
    astm = compose["services"]["astm"]
    assert astm["image"] == "hios-mllp"
    assert astm["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert astm["environment"]["POSTGRES_HOST"] == "postgres"
    assert astm["environment"]["ASTM_PORT"] == 2576
    assert "127.0.0.1:2576:2576" in astm["ports"]
    assert astm["mem_limit"] == "256m"
    assert "hios.ingest.astm_server" in astm["command"]


def test_astm_listener_entrypoint_is_importable() -> None:
    """The compose command names a real entry point, not a hoped-for one."""
    from hios.ingest.astm_server import main

    assert callable(main)


def test_postgres_major_is_pinned_to_the_volume_format() -> None:
    """The pgdata volume holds a 17-format data directory.

    Postgres 18+ images expect major-version-specific subdirectories and refuse
    to start on this layout, which takes the whole stack down through the
    service_healthy dependency. Moving the major is a dump/restore migration, so
    it must be a deliberate edit here rather than an automated bump.
    """
    compose = _compose()
    assert compose["services"]["postgres"]["image"] == "postgres:17-alpine"
