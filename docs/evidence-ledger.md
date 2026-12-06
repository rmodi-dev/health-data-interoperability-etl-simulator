# Evidence Ledger: Red → Green Journey

This document tracks the CI pipeline's evolution from the first failure to stable green, documenting root causes and fixes for transparency.

## Timeline

| CI Run | Commit | Status | Root Cause / Context | Fix |
|--------|--------|--------|----------------------|-----|
| #7 | `90227b1` | ❌ Red | Initial simulator feed integration introduced test/env mismatches | Iterative fixes in subsequent commits |
| #15 | `8715350` | ❌ Red | DQ rules and staging logic mismatches | Refined DQ gate and staging repository |
| #19 | `242a7f7` | ❌ Red | Core promotion layer idempotency and mapping issues | Fixed idempotent identity upserts in core layer |
| #23 | `2a22c26` | ❌ Red | Dagster `config_schema` resolution errors | Used Dagster `Field` objects for op config |
| #24 | `f45007d` | ❌ Red | Dagster materialization only ran leaf asset, skipping dependencies | Materialized full asset chain (`gated` → `curated` → `fhir_resources`) |
| #25 | `9fa9b2f` | ❌ Red | Test session isolation: test queried uncommitted changes | Queried from a fresh session after Dagster materialize |
| #32 | `a9dce66` | ❌ Red | Incomplete Stage 8c-a commit (missing `hios/web/*` modules caused import errors) | Completed file set in commit `416cdd5` |
| #33 | `416cdd5` | ✅ Green | — | Complete Stage 8c-a file set |
| #34 | `5da65fb` | ✅ Green | — | Vendored htmx pristine; excluded from normalization/EOL conversion |
| #35 | `8ec0260` | ✅ Green | — | OIDC routes with SessionMiddleware and per-provider credentials |
| #36 | `6b7019b` | ✅ Green | — | Console pages + compose api service |
| #37 | `5292e81` | ❌ Red | Console tests missing `pytestmark = pytest.mark.integration` (auth tables not truncated between tests) | Added marker in commit `e7b0a31` |
| #38 | `e7b0a31` | ✅ Green | — | Console tests marked as integration |
| #39 | `f6b0825` | ✅ Green | — | Backup/restore drill targets |

## Key Learnings

1. **Incomplete Commits Break CI:** Committing partial file sets causes import errors. Always verify all referenced files exist before committing.
2. **Test Isolation Requires Explicit Markers:** Tests sharing database state fail when run in sequence. Mark integration tests so the autouse fixture truncates tables.
3. **Vendored Assets Must Be Byte-identical:** Normalization tools modified vendored htmx.js. Excluded via `scripts/tidy.py`, `.pre-commit-config.yaml`, and `.gitattributes`.
4. **Session Middleware Requires Explicit Dependencies:** `SessionMiddleware` imports `itsdangerous` as an optional extra. Declared in `pyproject.toml`.
5. **Shell Variable Expansion in Makefiles:** Referencing `$${POSTGRES_USER}` outside `sh -c` causes the host shell to expand it (empty on the host). Fixed by using `sh -c '... $$POSTGRES_USER ...'`.
