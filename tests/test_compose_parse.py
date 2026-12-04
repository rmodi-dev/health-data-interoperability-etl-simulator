"""Static checks for compose.yaml (no Docker runtime required)."""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_compose_parses_and_names_services() -> None:
    compose = yaml.safe_load((REPO_ROOT / "compose.yaml").read_text(encoding="utf-8"))
    assert compose["name"] == "hios"
    assert "postgres" in compose["services"]
    assert compose["services"]["postgres"]["container_name"] == "hios-postgres"


def test_postgres_has_healthcheck_and_volume() -> None:
    compose = yaml.safe_load((REPO_ROOT / "compose.yaml").read_text(encoding="utf-8"))
    svc = compose["services"]["postgres"]
    assert "healthcheck" in svc
    assert "pgdata" in svc["volumes"][0]
    assert "pgdata" in compose["volumes"]


def test_all_published_ports_are_loopback_only() -> None:
    compose = yaml.safe_load((REPO_ROOT / "compose.yaml").read_text(encoding="utf-8"))
    ports: list[str] = []
    for svc in compose["services"].values():
        ports.extend(svc.get("ports", []))
    assert ports, "expected at least one published port"
    assert all(str(p).startswith("127.0.0.1:") for p in ports), f"non-loopback port: {ports}"
    assert "127.0.0.1:5432:5432" in ports


def test_password_is_required_not_defaulted() -> None:
    compose = yaml.safe_load((REPO_ROOT / "compose.yaml").read_text(encoding="utf-8"))
    env = compose["services"]["postgres"]["environment"]
    assert "${POSTGRES_PASSWORD:?" in env["POSTGRES_PASSWORD"]
