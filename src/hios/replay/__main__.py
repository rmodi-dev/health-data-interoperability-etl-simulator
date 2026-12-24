"""One-command golden replay: `python -m hios.replay` (or `make replay`).

Replays the committed corpus through the real ingest path against the configured
database and prints observed versus expected. Exits 1 on any mismatch, so it is
usable as a gate. Landing is idempotent, so re-running is safe.
"""

from __future__ import annotations

import sys

from hios.config import Settings
from hios.db.session import build_engine, build_session_factory, session_scope
from hios.replay import CASES, run_replay


def main() -> int:
    factory = build_session_factory(build_engine(Settings()))
    failures = 0
    with session_scope(factory) as session:
        for case, outcome, issues in run_replay(session):
            flag = "OK  " if not issues else "FAIL"
            rules = ",".join(outcome.rules) or "-"
            print(
                f"{flag} {case.name:24} {outcome.disposition:12} "
                f"rules={rules:8} fhir={outcome.fhir_resources}"
            )
            for issue in issues:
                print(f"     {issue}")
                failures += 1
    print(f"{len(CASES)} case(s), {failures} problem(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
