"""Audit the production (no-dev) dependency closure for the web runtime.

Run: `uv run python -m hios.deps_audit` (Windows and VM alike), or `make deps-audit`.
Exits 1 if a required runtime package is absent from the no-dev export — which is
exactly what the Docker image installs via `uv sync --frozen --no-dev`.
"""

from __future__ import annotations

import subprocess
import sys

RUNTIME_REQUIRED = frozenset(
    {
        "fastapi",
        "uvicorn",
        "jinja2",
        "python-multipart",
        "itsdangerous",
        "httpx2",
        "authlib",
        "argon2-cffi",
        "sqlalchemy",
        "psycopg",
        "pydantic",
        "pydantic-settings",
    }
)


def missing_runtime_packages(export_text: str) -> list[str]:
    """Names required at runtime but absent from a `uv export` listing."""
    have: set[str] = set()
    for raw in export_text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "==" not in line:
            continue
        have.add(line.split("==", 1)[0].strip())
    return sorted(RUNTIME_REQUIRED - have)


def main() -> int:
    result = subprocess.run(
        ["uv", "export", "--frozen", "--no-dev", "--no-hashes"],
        capture_output=True,
        text=True,
        check=True,
    )
    missing = missing_runtime_packages(result.stdout)
    print("missing:", ", ".join(missing) if missing else "none")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
