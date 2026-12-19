# Expected moves

Each change that moves a recorded v1.7.0 figure lists every move here, in one file named
after its unit (`<slug>.json`). `tests/baseline_diff.py` compares a run with the baseline
and `check` fails unless the observed moves and the listed moves are the same set.
At CP0 there were no files. `h2-brokerage-income.json` (unit H2-1) lists the two Example
plan figures that H2 moves: its real ending and its outcomes digest.
`p5-whole-dollar-requests.json` (unit P-5, stage S4) follows it and moves the same two again,
from the values after H2 to the values after S4.
`oregon-dor-basis.json` (unit OR-1) lists the 750 figures the Oregon Department of Revenue
basis moves in the two Oregon baselines, 375 each in `or-joint` and `or-single`; no other
case moves.
`oregon-dor-chart.json` (unit OR-2) follows it: the whole-dollar chart bases move 666 of
those figures again (329 in `or-joint`, 337 in `or-single`), from the values after OR-1 to
the values after OR-2; the other 84 keep OR-1's values, and no other figure moves.

## Format

```json
{
  "unit": "H4-1",
  "base": "v1.7.0",
  "follows": "optional: the earlier unit's file whose moves this one continues",
  "reviewer": "who reviewed the figures",
  "reason": "why the figures move",
  "moves": [
    {"case": "tx-single", "path": "base", "years": [2027, 2028], "field": "projection.deferrals_401k",
     "old": ["0x1.e078000000000p+14", "0x1.ec7b000000000p+14"],
     "new": ["0x1.8e70000000000p+14", "0x1.9866000000000p+14"],
     "derivation": "optional: the arithmetic behind the new values"}
  ],
  "counts": {"tx-single": 2},
  "audit_checks": ["edge/pay:Projection!J6"]
}
```

- `case` is a baseline file stem (`tx-single`) or `texas-example`.
- `path` is `base`, or `fixed:<trial>` / `flexible:<trial>` for a Texas market trial that
  fails (field `failed`; `old` or `new` is `null` when the trial fails on one side only).
- `years` holds calendar years, read from the row's year column, not row numbers. Write each
  year out: no ranges, no wildcards. A cell outside the year rows uses `[null]` and its full
  address as the field (`Projection!A1`).
- `field` on a year row is the field's registered name in `contracts/ledger_fields.json`
  (`projection.deferrals_401k`); the comparison reads it at the field's v1.7.0 column, and a
  name that is not a v1.7.0 field fails. Hand-written column letters are not used, so the
  ledger coordinate census (`tests/test_risk_ledger_fields.py`) does not grow. Texas plan
  figures use the record's names (`real_end`, `fixed_successes`, `flexible_successes`,
  `outcomes_sha256`, `seed`, `pairs`).
- `old` and `new` hold one value for each year: numbers as hex floats (`float.hex()`), text
  as text, `null` for a figure that is added or removed.
- `counts` gives the number of listed moves for each case.
- `audit_checks` names the audit checks this unit fixes, for `tests/audit_cases.py`.

## Rules

- A move that no file lists fails. A listed move that did not happen fails.
- `old` must equal the baseline and `new` must equal the run, within the baseline's own
  tolerance (`tests/shared_state_baseline.py`). NaN and error text equal nothing.
- A move listed twice, in one file or in two, fails. So does a name repeated in one JSON object.
- The one exception is a chain of units: a later unit's file names the earlier file in
  `follows` and lists the same key with `old` equal to the earlier file's `new`. The first
  file's `old` must be the baseline and the last file's `new` the run, so each unit's file
  keeps its own values.
- `counts` must match the listed moves.
- A file whose moves match nothing observed fails, so a stale file cannot stay. A file may
  list no moves only when it names audit checks.
- The compared case sets must match exactly; a missing case is an error.

## Which comparison checks an entry

Two comparisons read these files, and each entry is checked by exactly one of them:

- `texas-example` entries by `texas_problems` (Python, no Calc; `tests/test_baseline_diff.py`).
- Every other entry, a misspelt case included, by `state_problems`, which recalculates the
  twelve state cases in LibreOffice (`tests/test_shared_state_baseline.py`). Where LibreOffice
  is absent that test is skipped and these entries are not checked.

Each comparison ignores the other's entries and counts. A file fails as stale only in a
comparison that owns all of its entries.

## Booleans

The stored cases keep numbers and text and drop TRUE/FALSE cells
(`tests/shared_state_baseline.py`), so a move in a boolean cell would not be seen. A fresh
recalculation of the twelve cases on 2026-12-15 held no boolean cell on any of the four
recorded sheets, so nothing is dropped today.
