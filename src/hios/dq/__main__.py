"""CLI: `uv run python -m hios.dq` gates all pending staged rows and prints a summary."""

from __future__ import annotations

import json

from hios.config import Settings
from hios.db.session import build_engine, build_session_factory, session_scope
from hios.dq.gate import gate_pending


def main() -> None:
    settings = Settings()
    factory = build_session_factory(build_engine(settings))
    with session_scope(factory) as session:
        summary = gate_pending(session)
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
