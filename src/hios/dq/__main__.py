"""CLI: `uv run python -m hios.dq [--all]` gates staged rows and prints a summary.

Default gates pending rows only. --all re-gates decided rows too, replacing
their findings with the recomputed verdict (rule changes applied to live data).
"""

from __future__ import annotations

import argparse
import json

from hios.config import Settings
from hios.db.session import build_engine, build_session_factory, session_scope
from hios.dq.gate import gate_pending


def main() -> None:
    parser = argparse.ArgumentParser(prog="hios.dq", description=__doc__)
    parser.add_argument(
        "--all",
        action="store_true",
        help="re-gate decided rows as well (recomputed verdict)",
    )
    args = parser.parse_args()
    settings = Settings()
    factory = build_session_factory(build_engine(settings))
    with session_scope(factory) as session:
        summary = gate_pending(session, include_decided=args.all)
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
