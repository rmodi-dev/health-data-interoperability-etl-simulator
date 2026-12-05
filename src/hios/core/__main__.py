"""CLI: `uv run python -m hios.core` promotes all passed staged rows; prints a summary."""

from __future__ import annotations

import json

from hios.config import Settings
from hios.core.promote import promote_passed
from hios.db.session import build_engine, build_session_factory, session_scope


def main() -> None:
    settings = Settings()
    factory = build_session_factory(build_engine(settings))
    with session_scope(factory) as session:
        summary = promote_passed(session)
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
