"""Build-artifact checks: the wheel must carry the console assets and replay corpus.

Hatchling copies package data by default, so a missing template or script is not
visible in the source tree; it appears only when an installed wheel renders its
first page. This check inspects the built artifact instead. The helpers are pure
so the rules are unit-testable without running a build.

Usage: uv run python -m hios.dist_check [directory]
"""

from __future__ import annotations

import sys
import zipfile
from collections.abc import Iterable, Sequence
from pathlib import Path

REQUIRED_MEMBERS: tuple[str, ...] = (
    "hios/__init__.py",
    "hios/py.typed",
    "hios/web/app.py",
    "hios/web/templates/base.html",
    "hios/web/templates/console/dashboard.html",
    "hios/web/templates/console/health.html",
    "hios/web/static/app.css",
    "hios/web/static/htmx.min.js",
    "hios/web/static/theme.js",
    "hios/web/static/session.js",
    # The golden corpus: `make replay` and the upload samples read these at runtime.
    "hios/replay/fixtures/hl7_valid.hl7",
    "hios/replay/fixtures/hl7_inverted.hl7",
    "hios/replay/fixtures/hl7_unmapped.hl7",
    "hios/replay/fixtures/astm_valid.astm",
)

USAGE = "usage: python -m hios.dist_check [directory]"


def missing_members(names: Iterable[str], required: Sequence[str] = REQUIRED_MEMBERS) -> list[str]:
    """Required wheel members absent from names, in declaration order."""
    present = set(names)
    return [name for name in required if name not in present]


def latest_wheel(directory: Path) -> Path | None:
    """Most recently modified wheel in a directory, or None when there is none."""
    wheels = list(directory.glob("*.whl"))
    if not wheels:
        return None
    return max(wheels, key=lambda path: path.stat().st_mtime)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) > 1:
        print(USAGE)
        return 2
    directory = Path(args[0]) if args else Path("dist")
    wheel = latest_wheel(directory)
    if wheel is None:
        print(f"no wheel in {directory}/ - run: make build")
        return 1
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
    missing = missing_members(names)
    if missing:
        print(f"{wheel.name}: missing {len(missing)} required member(s):")
        for name in missing:
            print(f"  {name}")
        return 1
    print(f"{wheel.name}: {len(names)} members; all {len(REQUIRED_MEMBERS)} required present")
    return 0


if __name__ == "__main__":
    sys.exit(main())
