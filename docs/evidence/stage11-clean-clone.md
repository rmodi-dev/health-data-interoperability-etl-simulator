# Stage 11 — clean clone and wheel verification

- **Date:** 2026-12-14 (UTC)
- **Commit under test:** `7982b75`
- **Host:** `hios-u2604-a01`, Ubuntu 26.04 on Hyper-V, Python 3.12.16 via uv
- **Result:** passed — a fresh clone reproduces the Windows result exactly, and the built wheel carries the console's templates and scripts

The clone runs outside the working repository, so nothing left over in a working directory can contribute. Integration tests skip because the clone has no `.env`; that is the expected shape, and the unit count matching Windows is the point of the exercise.

## Transcript

```text
hios@hios-u2604-a01:~$ rm -rf /tmp/hios-clean
hios@hios-u2604-a01:~$ git clone https://github.com/rmodi-dev/health-data-interoperability-etl-simulator.git /tmp/hios-clean
Cloning into '/tmp/hios-clean'...
Receiving objects: 100% (1221/1221), 532.13 KiB | 254.00 KiB/s, done.
Resolving deltas: 100% (720/720), done.
hios@hios-u2604-a01:~$ cd /tmp/hios-clean
hios@hios-u2604-a01:/tmp/hios-clean$ git rev-parse --short HEAD
7982b75
hios@hios-u2604-a01:/tmp/hios-clean$ uv sync
Using CPython 3.12.16
Creating virtual environment at: .venv
Resolved 135 packages in 1ms
      Built health-data-interoperability-etl-simulator @ file:///tmp/hios-clean
Installed 130 packages in 2.66s
(package list collapsed)
hios@hios-u2604-a01:/tmp/hios-clean$ uv run pytest -q
222 passed, 121 skipped in 4.91s
hios@hios-u2604-a01:/tmp/hios-clean$ uv run ruff check .
All checks passed!
hios@hios-u2604-a01:/tmp/hios-clean$ uv run pyright
0 errors, 0 warnings, 0 informations
hios@hios-u2604-a01:/tmp/hios-clean$ uv build
Building source distribution...
Building wheel from source distribution...
Successfully built dist/health_data_interoperability_etl_simulator-0.1.0.tar.gz
Successfully built dist/health_data_interoperability_etl_simulator-0.1.0-py3-none-any.whl
hios@hios-u2604-a01:/tmp/hios-clean$ uv run python -m hios.dist_check
health_data_interoperability_etl_simulator-0.1.0-py3-none-any.whl: 96 members; all 10 required present
hios@hios-u2604-a01:/tmp/hios-clean$ uv venv /tmp/hios-wheel-venv
Using CPython 3.12.16
hios@hios-u2604-a01:/tmp/hios-clean$ uv pip install --python /tmp/hios-wheel-venv/bin/python dist/*.whl
Resolved 76 packages in 14.51s
Installed 76 packages in 104ms
(package list collapsed)
hios@hios-u2604-a01:/tmp/hios-clean$ /tmp/hios-wheel-venv/bin/python - <<'PY'
import pathlib
import hios
from jinja2 import Environment, FileSystemLoader

root = pathlib.Path(hios.__file__).parent / "web" / "templates"
env = Environment(loader=FileSystemLoader(str(root)))
html = env.get_template("base.html").render(
    user=None, csrf="t", active_nav="", dagster_ui_url="",
    dagster_is_loopback=False, oidc_providers=[],
)
assert "HIOS" in html
print("wheel-templates-ok", hios.__version__)
PY
wheel-templates-ok 0.1.0
```

The two long package lists are collapsed; nothing else is altered. The hardlink warning uv emitted is a cache-filesystem notice, not a failure.

## What this demonstrates

- A fresh clone at `7982b75` yields **222 passed, 121 skipped** — identical to the Windows result on the same commit, so no working-tree state is load-bearing.
- Ruff and pyright are clean on the clone, not just on the development machine.
- The wheel carries all ten required members, and a template renders from the **installed package** in a separate environment — which is what proves the assets travelled with it rather than being read from the source tree.

## The version drift is expected

The wheel environment resolved newer patches than the lockfile: dagster 1.13.33 against 1.13.32, fastapi 0.165.2 against 0.165.0, sqlalchemy 2.0.59 against 2.0.58. `uv pip install dist/*.whl` resolves from the ranges declared in `pyproject.toml`, not from `uv.lock`; the lockfile governs the repository and CI. The drift is therefore correct behaviour, and it incidentally shows the declared ranges work beyond the pinned versions. The wheel environment installed 76 packages against the development sync's 130, confirming the runtime closure excludes development tooling.

## Not claimed

No build time, install time or throughput figure is asserted. This is one clone on one lab VM.
