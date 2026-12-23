# Data-quality rules

Nine rules, each tagged with a DAMA-DMBOK dimension. The gate runs over staged observations after ingest and before promotion. **Quarantine, never drop:** a failing row keeps its staged data and gains findings; nothing is deleted.

| Code | Title | Dimension | Severity | Field |
| --- | --- | --- | --- | --- |
| DQ-01 | Patient identifier present | completeness | error | patient_identifier |
| DQ-02 | Filler order id present | completeness | error | filler_order_id |
| DQ-03 | Observation time present | validity | error | observed_at |
| DQ-04 | Result value present | validity | error | value_numeric / value_text |
| DQ-05 | Test code system is LOINC | consistency | error | test_code_system |
| DQ-06 | Abnormal flag agrees with value vs range | accuracy | warning | abnormal_flag |
| DQ-07 | Issue time is not earlier than observation time | consistency | error | issued_at |
| DQ-08 | Numeric (NM) observation parsed as a number | validity | warning | value_text |
| DQ-09 | Numeric result carries a unit and a reference range | completeness | warning | unit_code / reference_range_text |

DQ-06 accepts critical flags: OBX-7 carries only the normal range, so a below-normal value is consistent with both `L` and `LL` (above-normal with `H` and `HH`). A warning fires only when the declared flag is on the wrong side of the range.

## Semantics

- Any **error** finding quarantines the row (`stg.lab_result.dqa_disposition = 'quarantined'`); promotion refuses quarantined rows.
- **Warning**-only findings pass: the row remains promotion-eligible and carries its findings for review.
- Findings are a **recomputed verdict**, not an append-only log: re-gating replaces that row's findings within the same transaction. Raw and staged rows remain immutable.
- The gate never commits; the caller (CLI, or later a Dagster asset) owns the transaction boundary.
- `python -m hios.dq --all` (or `make gate-all`) re-gates decided rows, replacing their findings with the recomputed verdict - how rule changes reach live data without touching raw/stg rows.

## Why these nine

They are the minimum set that makes the medallion honest: identity and order keys (completeness), time and value (validity), vocabulary and temporal order (consistency), and internal agreement between a declared flag and the value it describes (accuracy). DQ-06 is deliberately a warning: a disagreeing flag is a data-quality signal worth surfacing, not a reason to discard an otherwise usable observation. DQ-07 is an error: a result issued before it was observed is a hard contradiction, so the row is quarantined rather than promoted. DQ-08 is a warning: an `NM` value that failed to parse is kept as text so the observation is not lost, but the unmet numeric contract is surfaced for review. DQ-09 is a warning: a numeric result missing its unit or reference range is kept, but the missing context needed to interpret and flag-check it is surfaced.
