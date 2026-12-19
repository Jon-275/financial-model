# Workbook checks for maintainers

Use this guide to build, test and release the workbook. For household inputs, follow the [first-use guide](../docs/getting-started.md).

## Set up a working copy

Run commands from the repository root with **Python 3.11 or later**. Install the dependencies and enable the privacy hook once per clone.

Use your GitHub noreply address for commits and merges. Keep personal workbooks outside the repo or in its ignored `private/` folder.

```sh
python3 -m pip install --require-hashes -r tools/requirements-test.txt
git config --local core.hooksPath .githooks
python3 tools/preflight.py
```

Both dependency files are locks with hashes. `tools/requirements.txt` builds the workbook and
`tools/requirements-test.txt` adds the PDF checks. To change a version, edit the matching
`.in` file and compile both locks again:

```sh
for name in requirements requirements-test; do
  uv pip compile "tools/$name.in" --generate-hashes --universal --python-version 3.11 -o "tools/$name.txt"
done
```

`tools/preflight.py` reports the Python, any package that differs from the lock, the
LibreOffice Calc build, and the SHA-256 of the tracked template and workbook. It fails on a
Python or package mismatch. Without Calc it passes and says the Calc checks will be skipped.

## Check documentation changes

A pull request that only adds or edits the tested Markdown guides,
development notes, decision records in `docs/decisions/` and changelog
fragments in `changes/` runs the documentation tests under the required
result, on `main` and on `integration/<version>` branches. Local links, glossary terms, and the workbook
example are checked. The two development notes that law fixtures cite by line number
are the exception: a change to either runs the workbook jobs. The base
branch's copy of `tools/workbook_ci_scope.py` decides the route, so on an
integration branch the documentation route starts once that branch holds
this rule. Until then every pull request into it runs the six core jobs.
Workbook code, tests, workflows, release files, and
other changes run all 8 workbook jobs on the verified test merge. The
workflow has two more jobs, which run on every route: `scope` chooses the
route and `workbook` reports the required result.
Any other pull request into an `integration/<version>` branch runs only the six
core jobs: the current workbook builds (`fresh_workbooks`), workbook structure
and reports (`structure_and_reports`), the market risk tests on the current
builds (`risk_tests`), the published workbook calculations
(`published_workbook_calc`), the VBA facts against Python in Calc
(`engine_facts_calc`), and the active six-state workbook
(`release_workbook`). Their result is named
`Integration workbook checks`, so a pull request retargeted to `main` has
no passing `Workbook checks` until a new run. The pull request that
merges the integration branch into `main` runs all 8: the six core jobs,
`input_validation` and `inputs_and_healthcare`.
On a pull request `risk_tests` takes an estimated 24.2 minutes on a Mac
(the all-stages run less the stage-flag modules) and took 40m41s on
the hosted runner (run 50440617524), about 1.68 times as long. Release
qualification (`workflow_dispatch`) sets `RISK_ALL_STAGES=1`, which took
48.2 minutes on the same Mac, about 81 hosted minutes, so the job's limit
is 150 minutes then and 90 minutes on a pull request.
A checkout that fails to match the GitHub event fails the required
result before any of the full workbook jobs start.

The shared-state baseline test compares the released California, Florida,
Texas, Kansas, Oregon and Missouri annual figures with the baseline in
`tests/golden/shared_state_v170/`. It rebuilds the release source (the plain
six-state engine),
recalculates scenario slot 3 for each state and filing profile in Calc,
and names every cell that moved by more than the greater of $0.0000001
and 8 units in the last place. The baseline is a regression check, not
proof that the figures are right. To record a case again, delete its file
and update `MANIFEST` in `tests/test_shared_state_baseline.py` in the same
reviewed change, then run
`PYTHONPATH=tools:tests python3 tests/shared_state_baseline.py --write --commit <sha>`;
an existing file is never overwritten. The cases recalculate one at a time,
since several Calc processes exhaust a hosted runner's memory; set
`SHARED_STATE_BASELINE_WORKERS` to run more at once on a larger machine.
The same test then reads the recalculated Kansas, Oregon and Missouri
cases with the Python annual model, which must match every audited field
of every year, state taxable income, tax, AGI and credit included.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_docs_and_glossary test_workbook_ci_scope
```

## Check the shared editor before desktop qualification

```sh
PYTHONPATH=tools:tests python3 tests/shared_state_editable_layout.py path/to/candidate.xlsm
```

The check verifies the state and filing dropdowns in all three slots and traces both calculations to the same active scenario. It rejects the prepared Missouri worksheet banks. The v1.6.0 workbook is the negative control. Use the [shared calculation design](../docs/development/shared-state-calculation-design.md#verification-criteria) for the remaining financial and native checks.

## Check the workbook budget

`tests/workbook_budget.json` holds two sets of ceilings. `tracked` limits the released workbook
in the repository. `build` limits a workbook built from the current source, which CI measures
through `RISK_FRESH_WORKBOOK`; that test is skipped when the variable is not set. Both start at
the v1.7.0 values. The CI build stores 80 more bytes of worksheet XML than a Mac build of the
same source (153,736,317 against 153,736,237 at v1.7.0) with every formula figure equal.

Three build ceilings are higher than the released file's, because the Oregon units change the
formulas a build writes and the released file is not rebuilt until the release:

| Unit | Worksheet XML | Formula cells | Formula characters | What grew |
| --- | ---: | ---: | ---: | --- |
| OR-1 (merge `9d14e8ee`) | +46,519 | +4 | +41,844 | The indexing guard: each indexed amount adds the state's guard before rounding, and Tax_Tables gains the guard row. Funding_Calc +20,818 bytes, Trial_Funding_Calc +20,824, Tax_Tables +4,386, Targeting_Calc +491. |
| OR-2 (merge `743af017`) | +761,544 | +2,290 | +469,747 | Chart band rounding: nine band-rounding amounts per year row (1,125 cells in Funding_Calc and in Trial_Funding_Calc, 9 in Targeting_Calc), 10 cells that read them in each of those sheets, and the switch row on Tax_Tables. Funding_Calc +372,347 bytes, Trial_Funding_Calc +374,567, Targeting_Calc +13,950, Tax_Tables +680. |

A Mac build then measures 154,544,300 bytes of worksheet XML, 1,650,688 formula cells and
48,046,755 formula characters; the CI build measured 154,544,380 bytes. The build ceilings are
154,550,000 bytes (5,620 above the CI build), 1,650,688 formula cells and 48,046,755 formula
characters (both exact). The tracked ceilings stay at the v1.7.0 values.

The figures are file size, worksheet XML, formula cells, the longest formula, formulas over 500
characters, total formula characters, array and data-table formulas, formulas that call a
function Excel recalculates on every change, and the sheet count. A build is not held to file
size, because its compressed size depends on the machine that built it.

`test_workbook_budget` fails when a workbook exceeds a ceiling and names the longest formulas.
It also fails when a figure is more than 2% under its ceiling: lower the ceiling in the same
change, so the gain cannot be lost. Raise one only with a stated reason in the pull request.

```sh
python3 tools/workbook_budget.py workbook/retirement-model.xlsm
PYTHONPATH=tools:tests python3 -m unittest test_workbook_budget
```

The first command prints each sheet's size and formula counts. A formula cell is any cell with
a formula, including each cell that repeats a shared formula. A formula's length is its stored
text, counted once. Only cell formulas are counted: names, conditional formats and validations
show up in the byte figures alone. The measure stops with an error on a worksheet it cannot
read in full, because a missed formula would lower the figures and pass. The budget limits
size, not calculation time; the Mac stage profile measures that.

## Build the workbook

Rebuild after changing the source or template. The builder uses the fictional `workbook/build-template.xlsx` and LibreOffice Calc. Put `soffice` on your path or set `SOFFICE_BIN` to its executable.

```sh
mkdir -p scratch
build_dir=$(mktemp -d scratch/build.XXXXXXXX)
bash tools/build_model.sh --ordered-state-catalog-candidate workbook/build-template.xlsx "$build_dir/retirement-model.xlsm"
```

The release and the ordered state catalog build produce an audited Texas Single plan with empty market results (owner rule R1). The other two scenarios are California Joint. To check a completed 1,000-pair run, run the market analysis on the build with the independent runner: `python3 tests/release_example_run.py "$build_dir/retirement-model.xlsm" "$build_dir/run.xlsx"`. Use the release candidate to compare all six state and filing combinations in Calc. The `--ordered-inputs-candidate` mode builds the CA/FL v1.4.0 layout, and `--state-filing-candidate` builds the v1.3.0 layout.

```sh
PYTHONPATH=tools python3 tests/state_filing_preview_acceptance.py "$build_dir/run.xlsx" --runtime
```

## Check owner brokerage calculations

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_owned_brokerage_annual` to exercise the next shared calculation step. A fictional federal-only, zero-liability Joint plan compares an exact account exhaustion point with the adjacent cents. It traces each owner's sale, cost basis, closing balance, and the household federal loss carry through the regular annual path and the same path with changed market returns. Missouri tax, owner-level Traditional withdrawals, and the workbook runner require separate verification.

The same check compares an 87-year ordinary and seeded market path to an independent exact balance calculation. It also checks both sides of an owner's final spendable cent after 43 years, including small signed returns. Repeating proportional cost basis and its effect on taxable gains still require separate proof before expanding coverage.

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_shared_missouri_owned_quote` for the private 2027 Missouri Single and Joint quote. It applies the forecast chart to confirmed ordinary income. Each brokerage sale recovers its cost basis, so the quoted tax stays fixed over the entire withdrawal range. The Joint case checks both adjacent cash cents and the second owner's sale. Both workbook views remain gated until the shared calculation also covers the required owner, gain and retirement cases.

The earlier Texas annual preview is a calculation workbook without a macro. Use it to reproduce the annual and live-trial comparison against the earlier CA/FL preview. Build both from the same fictional template.

```sh
for mode in state-filing-preview texas-annual-preview; do
  python3 tools/model_plan.py "--test-$mode" workbook/build-template.xlsx "$build_dir/$mode.json"
  python3 tools/author_model.py "$build_dir/$mode.json" "$build_dir/$mode-authored.xlsx"
  python3 tools/package_model.py workbook/build-template.xlsx "$build_dir/$mode.json" \
    "$build_dir/$mode-authored.xlsx" "$build_dir/$mode.xlsx"
done
PYTHONPATH=tools python3 tests/texas_annual_preview_acceptance.py \
  "$build_dir/texas-annual-preview.xlsx" "$build_dir/state-filing-preview.xlsx"
```

For the archived California v2 format, use `--california-candidate`. The tracked-workbook audit uses the approved package and saved risk checksums.

To build a Florida v4 candidate, follow the [state-policy build and comparison](../docs/development/model-contracts.md#florida-native-qualification). Use the full Florida fictional inputs for the release example.

## Check a change against v1.7.0

Seven records freeze what v1.7.0 does, so a later change can show exactly what it moved.

- `tests/audit/v170_cases.json` holds the 23 audit cases: inputs, the v1.7.0 value of each
  checked cell, and the correct value where the audit records one or arithmetic gives one. A check marked `open` must still
  show the v1.7.0 value. A check marked `fixed` must show the correct value and be listed in a
  move file. An owner decision that settles a value is recorded as `decided` with its date. A
  decision that settles the rule but not the value is `decided_rule`: no number, and
  `computed_by` names the plan unit that will compute it, and must name a known one.
  `tests/test_audit_record_figures.py` prices each Oregon figure the record quotes and finds it in
  the record's text. The replay reads the v1.7.0 workbook,
  where every check must show its v1.7.0 value, or a later workbook named with `--current`,
  where a fixed check must show its correct value. It prints which one it read. The engine
  leg reconciles each case only up to its first brokerage sale with a yield (see
  reconcile-to-first-sale below): `audit_cases.H2_PREFIX` pins each case's sale year and the
  years compared and not compared, and `test_audit_cases` derives the pins from the v1.7.0
  records. 15 cases sell with a yield: 10 compare 179 years before the sale and 5 (age/all, age/excess, edge/pay, edge/liquidate and other/large)
  compare none, as they sell in their first plan year, leaving 695 years uncompared; 8 compare
  all 101 of theirs (printed by `EngineLegTests`). Each case also runs with H2 undone
  (`tests/h2_undone.py`) and must reconcile in every year with 0 values beyond a cent, so its
  later years differ by H2 alone. VBA parity does not hold those years: it compares VBA with
  Python. The six H2 checks with a correct value stay
  open in the workbook and must show that value in the engine. Each case's output names the
  years its engine leg compared.
  `PYTHONPATH=tools python tests/audit_cases.py [--current workbook.xlsm]` replays the cases in LibreOffice
  Calc (about 15 minutes) and prints `reproduced / fixed / failed / skipped`. Each Calc process
  needs about 5 GB of memory, so CI runs two at a time.
- `tests/golden/shared_state_v170/` holds twelve state cases and `confirmation.json`, the
  receipt that they match the v1.7.0 tag. `tests/golden/texas_example_v170.json` records the
  Example plan's market result. `tests/baseline_diff.py` lists every figure that moved by case,
  path, year and field. A move must be listed in `tests/golden/expected_moves/<unit>.json`, and a
  listed move must happen.
- `tests/golden/python_v170/` holds what the v1.7.0 Python engine computes for 52 fictional
  households: the twelve state cases, the Example plan, the 23 audit cases and sixteen
  constructed cases. Seven add the second withdrawal order, capped conversions and the
  Marketplace credit. Three add survivor years with detailed healthcare and Medicare
  surcharge tiers; an opening year after 2026 with a mortgage payoff, a one-time expense and
  tax-exempt income; and a 72(t) plan to age 105 whose spouse owns the health savings
  account. Six add brokerage and healthcare shapes: a sale with no cost basis beside
  tax-exempt interest; a basis above the account's value with a carried federal loss and an
  opening year of 2030; the same in California with a carried California loss; saving years
  followed by sale years, with COBRA cover; sales in survivor years; and a health savings
  account whose owner works past the Medicare age, with Marketplace cover for the spouse
  alone. The v1.7.0 generator writes one wage-growth label, one benefit-index header and
  one basis header, so no v1.7.0 workbook holds another value of the three `Conventions`
  flags; no household has one. Each file keeps the calculated cells the engine read, the audited
  ledger and every number of every year's funding result, as hex floats. `MANIFEST.json`
  names the engine commit, the engine's `tools` tree, each file's hash and the counts.
  `tests/test_python_baseline.py` is the gate. The engine computes its facts at full
  precision, and a v1.7.0 workbook saved 15 digits, so the gate has two halves, both by hex
  and neither with a tolerance. With the v1.7.0 arithmetic put back by the test-side oracle
  `tests/v170_precision.py`, every number is bit-identical to the record. As the engine is,
  every number is the record's with the counted moves of `tests/golden/precision_moves/`
  applied. It needs no LibreOffice. The Example plan's 2,000 market endings are recorded on
  the v1.7.0 release route (every path priced by `price_path`, the entered rate included) and
  compared only on the kind of machine that recorded them; the test says so when it skips them.
  `tests/golden/precision_moves/` holds one section per stage of the precision work, each
  measured against the stage before: `S1a` is the removal of the saved rounding, and `S1b`
  is one rule for each operation of the facts (`facts.compound(base, n)` multiplies n times
  from 1.0 in place of the exact power, and a total is added left to right in place of
  Python's compensated `sum`). From `S1b` the facts interface is frozen for the VBA engine;
  `test_risk_cp2_interfaces` holds its names, fields and signatures. `S1c` deletes
  `price_path`: each market path is priced from facts computed at its own prices
  (`market.priced_model`), and a run's inflation tape holds the price factor its ledger
  ran on, so both come from `compound`. The v1.7.0 route survives only in the test-side
  copy `tests/v170_price_path.py`, which the oracle puts back for the earlier stages and
  which nothing under `tools/` imports. A stage
  file names every moved amount of the 52 households and the three older-layout plans and
  how many doubles it moved by. Every stage also names every moved number of the market:
  the Example's 2,000 release-route endings and 33 stress codes, and the 52 households on
  the six price paths of `tests/price_routes.py` (312 paths, every audited amount). `S1c`
  files these in its stage file; `S1a` and `S1b`, whose stage files were frozen first, in
  `S1a.market.json.gz` and `S1b.market.json.gz`. From `S1a` a price path's returns start
  from account returns computed at full precision, so a path's return digest may move in its
  last digits: each moved digest is named in `path_returns_moved`, as an input, not an
  outcome. A market population's earlier stage is the engine with the later changes put back, so it is
  measured only on the machine that recorded the market; `MOVES.json` holds the counts: amounts moved, the largest
  move, every displayed cent and dollar that flips, every amount that crosses zero or
  changes sign, and each move's share of the bound 5e-15 x (plan year + 1) x the plan's
  largest amount to date. A moved status, first shortfall age, failing trial or outcome
  digest is a defect in a precision stage and the writer refuses it. `tests/test_risk_precision_moves.py`
  recounts every figure from the files and runs the engine at each stage; on any machine it
  recounts each market section's moved numbers and plans from its file.
  `python tests/precision_moves.py` prints the counts, `--write STAGE` writes a stage once
  and never over an existing one, and `--write-market STAGE` writes the market file of
  `S1a` or `S1b` once in the same way.
  `tests/golden/python_s1b/` is the frozen record of the engine after stage `S1b`: the
  ledger and funding numbers of the 52 households and the three older-layout plans, as hex.
  Its market part is not recorded there, and its manifest says so: market paths were still
  priced by `price_path`. The record is
  committed after the code it records, so it names that code commit and the commit's `tools`
  tree, and `tests/precision_record.py --write` compares trees: it refuses unless the
  `tools` folder of `HEAD` and of the named commit are that tree, the working tree is
  clean and the record's folder is empty. `tests/test_risk_precision_record.py` pins the
  manifest's hash, requires the v1.7.0 records with the movement sections applied to equal
  the record by hex, and holds the engine to the record.
  `tests/golden/python_s1c/` extends that record with the market part, after stage `S1c`
  priced every path from facts at its own prices: the Example's 2,000 release-run endings and
  33 stress codes by hex, the 52 households on the six price paths of `tests/price_routes.py`
  (312 paths, each with its first shortfall age, ending, and the count and digest of its
  audited amounts) and the release run's return and inflation tape fingerprints. Its base
  plans are those of `python_s1b`, because stage `S1c` moves none. `tests/market_record.py
  --write` follows the same rule and also refuses on a machine other than the one the market
  was recorded on. `tests/test_risk_market_record.py` pins the manifest, requires the engine
  at stage `S1b` with the `S1c` movement applied to equal the record by hex, and holds the
  engine to it (by hex on the recording machine, endings to the cent elsewhere).
  `S2` is the first rule stage: H2, brokerage interest and dividends taxed on what a sale
  leaves invested (docs/decisions/engine-architecture.md). It is measured against `S1c` with
  the same counting code, and the test-side oracle `tests/h2_undone.py` puts the earlier rule
  back for the stages before it. A rule stage has no bound. Statuses, first shortfall ages,
  failing trials and digests may move, but every one that moves is named. Every amount H2 adds
  (the funding fields `brokerage_basis_sold`, `dividends` and `interest`) is counted as an
  addition, not a move. Two things are refused: any move in a year before a path's first
  brokerage sale with a yield, and any first shortfall that comes earlier. The section also
  records each household's plan tax as lower, same or higher, and names the cause of each
  higher one. A named list over 100 entries keeps its count only;
  `python tests/precision_moves.py --name S2` prints it in full.
  `tests/golden/python_s2/` is the record of the engine after stage `S2`: the base plans and
  the market, as hex, under the recorder rule above (`tests/s2_record.py --write`).
  `tests/test_risk_s2_record.py` requires the `S1c` record with the `S2` movement applied to
  equal it, and holds the engine to it.
  `S3` is one state form: every state is priced through the state schedules, and the plain
  state arithmetic lives on only as the test-side oracle `tests/state_plain.py`
  (`state_plain.undone()` puts it back for the stages before). `tests/test_risk_state_gap.py`
  holds every priced request of all five populations, at S3 and at S2 (the requests the
  engine makes with the oracle put back), to U1 (the schedule's tax equals `state_value` by
  hex) and U2 (`|plain - schedule|` at most 4 units in the last place of the year's largest
  request operand), and proves nothing under `tools/` imports the oracle or a state law's own
  pricing function by any name; `python tests/state_gap.py` prints the measure. The `S3`
  section names every cent and dollar flip, status, first shortfall age, failing trial,
  outcome digest, moved funding request (with its size) and selection flip (a request that
  moved by half a cent or more), holds every move before its path's first selection flip to
  the U3 bound (4 units in the last place of the largest amount to date, times the years since
  the first move plus one), and refuses a move above it or any move in a plan with no state
  income tax. `tests/test_risk_state_reconcile_calc.py` (Calc) compares the `annual.reconcile`
  receipts at S2 and S3 of the audit cases S3 moves.
  `tests/golden/python_s3/` is the record of the engine after stage `S3`, written under the
  recorder rule (`tests/s3_record.py --write`); `tests/test_risk_s3_record.py` requires the
  `S2` record with the `S3` movement applied to equal it, and holds the engine to it.
  `S4` is the funding walk (P-5): `tools/risk_engine/funding_direct.py` walks the pieces of a
  year's cash margin and takes the first legal request that pays (the forced distribution at
  its exact amount, whole dollars of the total draw, both cents beside each jump it meets and
  every exhaustion point, paying at a margin of at least -1e-9), or the earliest best failed
  one; nothing bisects or searches cents. A year the walk cannot prove stops the run at that
  year (`annual.YearNeedsReview`, holding the years before it; `run_risk` saves nothing; unit K-6,
  not yet built, will show the earlier years in the workbook); a year past 2**53 cents is
  refused with `DrawAboveCentLimit`; an `Unfunded` year short by less than a cent now sets the
  shortfall age. The released grid search and the certified cent search live on only in the
  transitional module `tools/risk_engine/workbook_cent_requests.py`, which `annual.reconcile`
  alone calls and unit K-5 deletes; `tests/funding_s3.py` re-exports it (`funding_s3.undone()`
  puts the search back, with the released shortfall age, for every stage before). The movement has three sections, each against the
  one before: `S4a` the cent oracle against S3, `S4b` the whole-dollar enumerator against
  `S4a` (with the new shortfall age), `S4c` the walk against `S4b`, which must move nothing
  (`tests/funding_stages.py`). `tests/test_risk_funding_direct.py` holds the walk to its
  invariants by hand, on synthetic margins against the test-side legal set, on every recorded
  and constructed year against the enumerator, on five end-state households with their quote
  counts pinned, and against planted defects. `tests/golden/python_s4/` is the record of the
  engine after stage `S4` (`tests/s4_record.py --write`); `tests/test_risk_s4_record.py`
  requires the `S3` record with `S4a`, `S4b` and `S4c` applied in order to equal it.
  Stage `OR1` (unit OR-1) prices Oregon from the Department of Revenue's estimated 2026
  figures, indexed by the plan's tax index with a guard of 1e-9 before each rounding
  (`oregon_shared_quote.amounts`); `tests/or1_undone.py` puts the v1.7.0 Legislative Revenue
  Office amounts back for every earlier stage's engine. Only the nine Oregon households may
  move, and a move anywhere else refuses the stage (`moved_outside_oregon`). The tracked
  v1.7.0 workbook keeps the old amounts until the release rebuild, so the audit replay runs the
  engine on them for a workbook whose tax table has no guard row
  (`audit_cases.workbook_oregon_amounts`).
  `tests/golden/python_or1/` is the record after it (`tests/or1_record.py --write`);
  `tests/test_risk_or1_record.py` requires the `S4` record with `OR1` applied to equal it.
  `tests/test_oregon_dor_basis.py` holds the basis without LibreOffice: the 2026 anchors, the
  rounding order, the credit's half-up tie, the guard against the exact decimal amount for
  every typed rate from 0.00% to 10.00% and year to 2105, and the Department of Revenue
  reference at index 1.
  Stage `OR2` (unit OR-2) prints the Oregon chart's bases as whole dollars, each band's tax
  on the year's floors rounded to the dollar (`oregon_shared_quote.chart_bases`, table row
  407); `tests/or2_undone.py` puts OR-1's exact bases back, and stage `OR1`'s engine is the
  current one with it applied. `tests/test_oregon_dor_chart.py` holds the chart without
  LibreOffice: the rule against every chart the Department printed for 2024 to 2026 (20 of 26
  figures; the 2025 estimate's six, printed to tens, are the named misfit), the exact DoR
  reference (`OregonDorIndexedForecast`) for every typed rate and year to 2105, the formulas
  as text, and the steps at the floors pinned per year. `tests/oregon_chart_v0.py` reruns step
  V0 on the saved documents, read as text.
  `tests/golden/python_or2/` is the record after it (`tests/or2_record.py --write`);
  `tests/test_risk_or2_record.py` requires the `OR1` record with `OR2` applied to equal it.
  Reconcile-to-first-sale (owner ruling of 2026-12-16): the workbook's formulas still tax
  brokerage income on the whole opening value, so `annual.reconcile` proves the engine equals
  the saved rows in every year before the first brokerage sale with a yield, read from the
  workbook's own sale column (`Projection!V` with `AC` or `AF`). It reports the later years as
  known H2 differences, with their years, values and how many differ by more than a cent, and
  it never refuses them or skips them silently. A plan with no yielding sale reconciles every year.
  The engine's first yielding sale is read from its own rows by the same test
  (`first_yielding_sale`); when it falls in another year the years are compared up to the
  earlier one and both are reported only when the two taxable withdrawals agree within a cent
  there (`annual.compared_prefix`); any other disagreement is refused, naming both years. With H2 undone the shipped example
  reconciles all 60 years, 0 of 5,760 values beyond a cent (printed by the same test), which
  backs the label "known H2 differences". The run's progress line
  and the filing receipt carry the counts. On the shipped example, 24 of 60 years (2,304 values)
  reconcile and 36 years (3,456 values) from 2051 are reported, 551 of them beyond a cent
  (printed by `test_risk_reconcile_first_sale`).
  18 of 52 recorded base plans and 5 of the 23 audit cases sell with a yield in their first
  plan year, so they reconcile no year; their line says that no year was compared, not that the
  reconciliation passed (printed by `test_risk_reconcile_first_sale`). The risk report states
  the same line (`statement` in its reconciliation, printed by `tools/render_risk.mjs`, whose row
  height follows the statement's length).
  Held to the cent run (lead ruling of 2026-12-17, until unit K-5): the workbook's formulas
  choose draws to the cent and the engine walks whole dollars, so `annual.reconcile` holds the
  saved rows to a second run of the plan under the workbook's own request rule
  (`workbook_cent_requests.run`, on a copy of the model) by the same first-sale rule, and
  counts what the walk moves: the values of the results shown that differ from that run by
  more than a cent, with years and the largest, and the first shortfall age on both sides.
  `tests/test_risk_reconcile_walk_undone.py` pins this for the 52 recorded households (20,895
  of 210,164 values move, in 44 households), the refusals, a cent rule that cannot finish, the
  only caller of the module, and the census of every script that holds workbook cells to an
  engine run. The trial-sheet checks (`native_model_acceptance.validate_trial`,
  `single_native_profile_acceptance`, `native_capture_acceptance`) hold the sheets to the
  engine under `funding_s3.undone()` and print the walk's moves beside it. The Mac Excel
  captures compare the Excel runner (cent requests) with the walk and wait for K-5.
  Money-input cap (owner ruling of 2026-12-16, round 3): the Python engine refuses any money
  input above 1e12 dollars in size, or not a number, with the status `InputAboveCap`, which
  names the cell or field, the value and the cap; exactly 1e12 is admitted
  (`tools/risk_engine/money_cap.py`). Seven sites check it: `read_plan_inputs`, the four scenario
  readers (before any other check) and the `PlanInputs` and `Scenario` constructors.
  `tests/test_risk_input_cap.py` classifies every field of both shapes from their annotations
  (6 money fields of 31, 40 money rows), tests each site, and shows that `run_risk` stops with
  "Risk analysis stopped. InputAboveCap: ...". The cap adds no record: `test_risk_s2_record`
  runs every population once, counts the refusals (0 in each of the 23 audit cases, the other
  29 households, the 3 older plans, the 2,000 endings, the 33 stress codes and the 312 price
  paths) and holds those runs to the stage `S2` record by hex. The workbook's macro shows the
  status once K-4 ports the cap.
  H3-1 (CP2 part 3, tests only; no engine output changes) prepares the direct funding search.
  `tests/jump_inventory.py` lists, for each of the six state quotes (no tax, California dated
  or forecast, Kansas, Kansas shared, Oregon, Missouri) and the Marketplace credit, every knot
  of every jump rule with its owner, whether it sits on a whole cent, whether the value steps
  there, and the law it comes from. `test_risk_h3_jump_inventory` holds it to the schedules by
  hex, to the schedule probe both ways (a declared jump is on an inventory knot; no knot is
  crossed inside a piece) and to the quote at adjacent cents both ways. No recorded year is on
  the dated California steps, so a widened California dated year (a $600,000 traditional
  account) crosses all 82 of its dated knots, and a widened Kansas year shows none. The 1,820
  declared jumps with no step that `test_risk_schedule_probe` prints are the 1,811 that
  `test_risk_h3_jump_inventory` pins by rule and household (and by a digest of the full list)
  plus 9 owner-share ends where the return's AGI is within a dollar of zero, each named (1,812
  and 8 at stage S2, 1,813 and 7 at stage S3, which moves three Missouri owner-share ends
  between the two lists; stage S4's whole-dollar draws move mo-joint ends again). The
  council design's 1,771 is not reproduced: the probe prints 1,820 both at the stage S2 engine
  (commit 2d4086fc) and at the merged H2 engine (commit 44f5857d), so the printed figure replaces it.
  Each stepped end's oracle cutoff fences the cent where the quote jumps; dropping the state
  cutoffs, flipping an owner or misreading a measure is caught.
  `tests/reference/legal_requests.py` builds the legal set of the round-3 rulings (the forced
  distribution at its exact amount, whole dollars of the total draw, both edge cents at each
  jump, every exhaustion point including each Roth access layer, capacity) from the account
  facts with its own code, and `is_legal` judges a request from the quote alone. A jump is on a
  cent only at the double `k / 100` itself, and its pair of edge cents takes the owner on the
  draw's side (a rule's measure-side owner is turned round where the measure falls as the draw
  rises).
  `tests/reference/cent_oracle.py` is the cent search restated for the tests, held equal to the
  engine's by `test_risk_h3_cent_oracle` with the engine's module out of reach; fed the
  inventory's jumps it searches whole cents plus the year's exhaustion points (each Roth access
  layer included) and answers every recorded year without the released grid search. Like the
  engine's search it pays at a margin of at least 0, while the legal set pays at least -1e-9;
  the sweeps count and name every margin they price in [-1e-9, 0) (none on the recorded years).
  With `RISK_ALL_STAGES=1` the test also sweeps every whole dollar and exhaustion point before each
  answer, and over each pass searched and found unpaid, naming the years it skips as too large.
  The cent oracle's moves against the stage S3 engine are movement `S4a` (the H3-1 record
  `s3a_moves` that came before it is retired).
  Only the v1.7.0 engine may write the v1.7.0 record. The recorder refuses `--write` unless the
  `tools` folder of the checkout is the tree the manifest names, so record in a scratch
  checkout of the manifest's `engine_commit`: `git worktree add --detach <folder> <engine_commit>`,
  copy `tests/python_baseline.py` and `tests/golden/python_v170/` into it, delete the file
  of the household to record again (a file is never overwritten), run
  `PYTHONPATH=tools:tests python3 tests/python_baseline.py --write` there with LibreOffice
  Calc (one process at a time), copy the files back and update `MANIFEST` in the test in the
  same reviewed change. Never change this checkout's `tools` to make the recorder run.
  The gate does not execute `quote_local`, `schedule`, `schedule_rules`, `state_schedules`
  or `market`: no production code calls the first four yet, and their own tests
  (`test_risk_quote_pure`, `test_risk_schedule_*`, `test_risk_state_schedules`,
  `test_risk_market`) are all that holds them. Shapes the 52 households still do not cover:
  Marketplace coverage at age 65 or later (0 years), coverage of the "Other" kind (0 years),
  more than one one-time expense in a plan (0 plans), and a funding year that selects
  through the cent search (0 years under the v1.7.0 arithmetic; `test_risk_funding_quote_count` counts them).
- `tests/golden/older_layout_v170/` holds what the v1.7.0 engine computes for three fictional
  plans with detailed healthcare on workbook layouts older than the dated Medicare return
  history: a couple with survivor years, a couple both living, and a one-person plan on the
  `--test-single-filing-profile` layout. The v1.7.0 engine read the filing status of each
  lookback return from a saved cell (ledger field `healthcare.irmaa_lookback_filing_status`); the
  engine now computes it from entered inputs (`irmaa_history.older_return_status`). `tests/test_risk_older_layout.py` requires
  every ledger and funding number by hex, the computed status of all 26 years to equal the
  saved cell, and each year's status to decide a recorded figure. It needs no LibreOffice.
  `tests/older_layout_baseline.py` records under the rule above: copy it and
  `tests/python_baseline.py` into a scratch checkout of the v1.7.0 engine and run it with
  `--write` there. `tests/single_profile_acceptance.py` and
  `tests/single_native_profile_acceptance.py` run the engine on such workbooks in Calc.
- `tests/golden/price_routes_v170.json` holds what the v1.7.0 price route gives the same 52
  households on six price paths each (the entered rate, 4%, 5%, two medical reserves and one
  drawn inflation path): 312 paths, each with its first shortfall age, its real ending
  balance and a digest of every audited yearly amount. `tests/test_risk_price_routes.py`
  requires the engine, with the v1.7.0 arithmetic and route put back
  (`v170_precision.reapplied`), to reproduce each one with no difference, by hex on the
  recording machine and to half a cent on the ending balance elsewhere. The engine as it is
  moves these paths in their last digits; each stage section of
  `tests/golden/precision_moves/` counts and names those moves. The record's hash is pinned
  in the test, and `tests/price_routes.py --write` follows the same rule as the recorder above.
- `tests/golden/market_draws_v170.json` holds the market draws of v1.7.0: integer words for
  seven seeds, a digest of the Example plan's whole stream, and normal shocks.
  `tests/test_risk_market_draws.py` requires the integer words exactly and reports how many
  normal shocks match on the machine it runs on.
- `tests/golden/facts_reconciliation.json` pins the comparison of every fact computed from
  entered inputs with the cell a recalculated v1.7.0 workbook saved, by field, for the 52
  households. `tests/test_risk_facts.py` requires no mismatch and the pinned counts, and
  names the validation results it does not compute.

Three checks keep the engine on entered inputs and named fields.

- `contracts/ledger_fields.json` is the registry of the annual sheets' columns.
  `PYTHONPATH=tools python3 tools/ledger_fields.py` writes `tools/risk_engine/ledger.py`
  from it, `--check` fails when that file is stale, `--names` and `--vba` print the names,
  and `--census` prints the coordinate census and fails when it is broken. It writes nothing.
- `tests/ledger_coordinate_census.json` is the census of hand-written sheet-and-column
  coordinates under `tools` and `tests`. It is a ratchet: a file's count may fall; a rise or
  a new file fails unless the file is listed under `raised` with a count and a reason. Lower
  a count in the file by hand when you remove coordinates. `tests/test_risk_ledger_fields.py`
  holds it.
- `tests/test_risk_no_calculated_reads.py` is the guard on saved-workbook reads. Its source
  check walks every Python file under `tools` and allows a saved yearly cell to be read in
  six functions (the loader's four, `reconcile` and its comparison `held_to_workbook`); six more
  entries are listed because they read computed amounts by column letter or the years of the
  engine's own runs. It is a lint on names and says what it cannot see. Its
  run check is the real guard: it poisons every calculated cell of a loaded plan and
  requires the base plan of five households, one priced market path and a whole run's
  capture to be unchanged.

A value that passes through the host's power function, exponential, logarithm, sine or
cosine is compared by hex only on the kind of machine that recorded it (`darwin-arm64`).
On another machine those tests skip, name what they skipped with its count, and the
cent-level comparison still runs.
- `tests/reference/` prices law fixtures and cash equations by hand and enumerates funding
  requests, using only the standard library. It never imports `tools/`. The owner decided on
  December 15, 2026 that law fixtures are confirmed from their documentation links, so no person
  signs each one. Each of the 31 fixtures in `law.json` names its document, section, link, file
  hash and a short quote: 23 are `verified` (read in the source for the stated year), 6 are
  `confirmed_indirectly` and say how, 2 are `verified_other_basis` (the Oregon Legislative
  Revenue Office figures, kept only to reproduce v1.7.0) and none is `repo_asserted`. Seven
  quantities are named as not yet fixtured, each with what rests on it: the Social Security
  benefit amounts for 2027, the Oregon 2027 amounts, the Oregon Single chart's base tax, the
  Oregon Single standard deduction, the federal senior deduction, the 2027 Medicare
  income-related amounts and tiers, and the 2027 health savings account limits.
  `law_verification.json` is the committed record of
  the check, 34 rows, and the authority for the file hashes. Rows 29 to 34 were added from a
  second reading of the saved files and say so in `origin`. The test compares each fixture's hash with
  that record. It does not hash the source files: the saved downloads are not in the
  repository, so a test run cannot show that a hash matches its document. `tests/test_reference_tables.py` lists each
  difference between the fixtures and `Tax_Tables`: seven, of which the table's own rule
  reconciles four. Three are expected and open. Two wait for the release rebuild of the
  saved workbook: its table still prices the Legislative Revenue Office's deduction and
  exemption credit, and the owner chose the Department of Revenue's, which the table the
  source writes holds since unit OR-1 (`tests/test_oregon_dor_basis.py` compares it with the
  fixtures). The third is the Oregon joint chart's base tax: the saved workbook
  prices 432.25 where the chart prints 432; since unit OR-2 the source table prices 432
  (row 407, modelled by the comparison), and the entry also closes with the rebuild.

The public example PDF is unchanged since v1.7.0: `docs/examples/retirement-plan-example.pdf`
has the SHA-256 it had at the v1.7.0 tag
(`770a27671b7c912428167d0b2a302165274fcbabef11a831ee501afb3cc0d453`), has six pages, and is
checked against a fresh run by `tests/example_pdf_acceptance.py` in the `release_workbook` job.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_audit_cases test_audit_record_figures test_baseline_diff test_python_baseline test_reference_tables
PYTHONPATH=tools:tests python3 -m unittest test_risk_price_routes test_risk_market_draws test_risk_facts test_risk_ledger_fields test_risk_no_calculated_reads
env -u PYTHONPATH python3 -I -m unittest discover -s tests/reference -p 'test_*.py'
```

Without Calc the audit replay is skipped; set `AUDIT_REQUIRE_CALC=1` to make that a failure.

## Check the VBA port rules, packaging, parity harness and engine skeleton

The v1.8.0 engine starts as a skeleton: run control, an all-or-nothing writer, a sheet reader,
typed inputs and a stub kernel that holds no financial rule (`tools/vba/engine/`). The tests
package it only into a fictional fixture workbook that they build. It is not in the product
workbook, and `test_engine_skeleton` fails if it appears there. The released workbook, its macro
and every workbook figure are unchanged.
[The engine record](../docs/decisions/engine-architecture.md#the-engine-skeleton) has the design,
and [its results sections](../docs/decisions/engine-architecture.md#harness-results) have what was measured.

**Packaging.** `package_macro` and `verify_project` in `tools/package_macro.py` take `engine=True`.
The default is off and packages the runner alone, as before. With the flag, each engine module is
added beside the runner as its own text, compared with its own source, and held to the port rules.
The caller sets the flag. It is never read from the workbook, so a workbook that carries an engine
module fails the default audit. There is no command-line option. Only the fixture builder
(`tests/engine_fixture_workbook.py`) and the packaging tests pass the flag.

**The port-rule lint.** `tools/vba_lint.py` reads the VBA text and needs neither Excel nor LibreOffice.
It fails on any finding: a broken port rule that tokens or raw text can decide, a public name that
two modules declare, an identifier spelled with two casings, a fault passed to the run from anywhere
but the test entry, or a listed module with no file that is not marked as not written. A comment
cannot suppress a finding. What it leaves out is counted and named:

- **Left to review: 13 rules** (2, 3, 5, 8, 9, 10, 12, 13, 14, 16, 17, 19, 23). `--review-sites`
  lists each place a reviewer must read: 125 sites in the 14 modules today (88 in the ten engine
  modules, 37 in the four harness modules).
- **Not in that list: the header fields of rule 21.** The lint checks only that a comment line
  with text comes directly before each procedure. The `Rule:`, `Source:` and `Python:` fields are
  checked by review until plan unit D-2a adds their check (see the record's
  [rule 21 headers](../docs/decisions/engine-architecture.md#rule-21-headers)).
- **Not written yet: 0 modules.** All ten engine modules and all four harness modules have a file.
- **Excluded: the old runner,** `MarketRiskRunner` (`RunMarketRisk.bas`). The rules would find 54
  things there: 5 under rule 3, 1 under rule 6, 3 under rule 10, 40 under rule 21 and 5 casings.
  It is still part of the project checks, and only its 5 casing findings are left out there.

**The exact transport and the parity harness.** `tests/engine_fixture.py` writes each number as four
integers, so no decimal text is parsed or printed. `tests/engine_parity.py` installs the harness
modules (`tools/vba/harness/`) in a throwaway LibreOffice profile, runs them headless and compares
each value with Python bit for bit. `ParityCodec` and `ParityHarness` name nothing of the engine,
so the `codec` and `transform` modes run without it. The `loader` mode sends input blocks through
the engine's typed store. It lives in `ParityLoader`, which is installed only beside the engine's
kernel modules and starts at its own entry point.

**The run states.** `tests/engine_state_cases.py` holds 18 cases. Each runs the engine's macros on
a fresh copy of the fixture workbook and then compares every cell of every saved copy. A case saves
a copy before its first run and compares each later copy whole with an earlier one: every cell of
every sheet but the cells its steps were meant to change, which the case lists, and each sheet's
protection. The checker fails a case that saves a copy it does not compare this way. The same
cases run in headless LibreOffice on every pull request and in Excel for Mac when a person runs
[the Mac driver](#record-the-excel-for-mac-receipt).

| Module | What it proves | Needs |
| --- | --- | --- |
| `test_vba_lint` | Each rule passes its good snippet and fails its bad one. A comment cannot suppress a finding. The old runner is excluded and its findings are counted by rule. A name that no installed module declares is found. The modules that exist are clean. | Python |
| `test_engine_packaging` | The default package is the runner alone, with the same text. The engine set is added only when the caller asks. A module that breaks a port rule, repeats a public name, splits a casing or is not in the list is refused, and so is a new finding in the old runner. Every listed module has a file. | Python |
| `test_engine_fixture` | Every sample double round-trips through the four integers bit for bit, negative zero included. Infinity and NaN are refused and counted. A stale field list is refused. Fixture files are refused inside the repository. The eight input blocks of the facts fixture keep their order and sizes and give the same plan inputs back bit for bit, negative zero and the extreme magnitudes included; an absent row and a `None` row are both blank and only the `dated_history` rule tells them apart; one-time expenses are sorted and a year given twice is refused; each kind of fact (number, whole number, flag, code, tuple, optional tuple) round-trips and refuses a value of another type. | Python |
| `test_engine_parity` | With a stand-in process (41 tests): the time limits, the fail-not-skip rule, the difference report, that the harness holds the digests of today's three field lists, the `facts` comparison against Python's own output (exact passes against the pinned total; one unit in the last place, the sign of a zero, and a missing, extra or repeated value each fail by household, path, year and field; no process starts until the facts modules are listed), and that every name a harness module uses is declared in the modules installed with it, with and without the engine. In Calc (13 tests): 10,000 doubles unchanged; the line reader reads LF and CRLF files alike, and a manifest and values file with CRLF line ends pass unchanged; the stub equal to Python on 7,260 values; a wrong stub caught to the last bit; a manifest for another field list refused by the VBA side; infinity and NaN refused; a negative count, a run-time error, an unbuilt mode, the loader mode without the engine, a compile error and an endless loop each reported, with no process left. | Python; Calc for 13 |
| `test_engine_skeleton` | Only the Writer changes a sheet or names the stored contexts. The write clears the stored context first and stores the new one last. A fault reaches the run only from the test entry. The kernel is marked as a stub. The product workbook holds no engine module. Each kind of cell the sheet reader loads has its own branch and marker in the context formula. The checker of the state cases fails for each wrong outcome, message, protection, status, banner, context, cell, input kind, context segment and report total, for a cell or a protection setting changed in any copy of any case, and for a copy that no check compares whole (34 tests). | Python |
| `test_engine_state_mac` | The Mac driver sends each case's steps in order and closes the workbook on every exit. A receipt verifies only for this commit, these sources and every case passed. Excel is not started (15 tests). | Python |
| `test_engine_state_calc` | The 18 run-state cases on the fixture workbook. The sheet reader loads each cell as its own type. A cell of every kind shows the context marker of the kind the reader loads. A workbook from another engine version is refused. Every ledger is written by some case (22 tests). | Calc |
| `test_engine_status_formulas` | The `none`, `current` and `stale` status formulas, and the market batch following the base. What a LibreOffice save does to exact numbers (3 tests). | Calc |
| `test_engine_facts_export` | The registry `contracts/engine_facts.json` lists every field of the engine's facts in order with its kind, and the two generated files of constants are fresh. The facts fixture: its 71 households (52 recorded, 3 older-layout, 12 constructed, 4 with confirmed payroll) and every count, computed by the exporter and pinned; every household reloaded from its files gives the same inputs and recomputes the same facts bit for bit; every exported field varies or is named as constant with its reason; each federal policy value is read from the year's quote; the constructed households change only the rows they name and hold negative zero, subnormal values, the smallest double, the largest amounts the money-input cap admits, every household and filing code and every entered coverage choice for each person; only the constructed edge household holds subnormal facts, 84 counted by field as the record states, and the comparison allows them there alone (lead ruling of 2026-12-18); the households built for one rule each hold what the rule needs (an asset mix that rounds differently in reverse order, surcharges that depend on their grouping, a rate step that is a tie, an owner at each bound of the early-withdrawal window, the unpublished tax tables for a single and a joint filer); Python's answer to each of the 29 refusal cases is pinned, 24 of them refusals, and no household holds an input the new refusals refuse; all 119 seeded VBA mutants are defined against the modules as written and named to end as caught by field (93), by values written under other keys (1) or by a refusal (4), equivalent (12) or a gap (9), and the review's verdict fails for each one that ends another way; the lines and branch arms of `facts.py` and `plan_inputs.py` that neither a household nor a refusal case runs are named by rule. In Calc, the VBA facts modules (`EnginePlan`, `EngineFacts`, `EnginePolicy`, with the harness module `ParityFacts`) run every household, and all 656,842 values equal Python's bit for bit, none missing, extra or repeated, within the 300-second limit, and the 29 refusal cases are answered as Python answers them; 31 seeded VBA mutants, at least one for each rule class, each fail by the fields they move in exactly the households named, and 13 payroll mutants, at least one for each payroll amount, do the same on the 4 payroll households, so a household that alone catches a mutant cannot leave the fixture unnoticed; the VBA facts answer every refusal case as Python does (a rate or an entered rate that is not finite or not above -100%, a coverage choice that is not a whole number from 0 to 4, an account owner that is not 1 or 2, an opening year before 2026, a price path of the wrong length, a blank or text where a number belongs), and four wrong ports of a refusal each change exactly the cases named; with `ENGINE_FACTS_ALL_MUTANTS=1` the review run takes all 119 mutants over the whole fixture (about an hour; skipped by name otherwise). A stand-in host shows that only that result passes. No value of the extreme household can overflow: the money-input cap bounds an entry at 10^12 and a year's one-time expenses at 8 x 10^12, every such amount meets one index below 2, and each result stays below 10^14 (Excel's VBA stops on an overflow where Python and LibreOffice give infinity). The block order of `EnginePlan` is the generated one (4 tests in Calc; 35 tests that need no Calc). | Python; Calc for 4 |
| `test_engine_payroll_facts` | Confirmed payroll in the VBA facts (K-3p). The `Payroll` block holds everything a payroll value depends on: values computed from the block and the facts alone equal the ones `AnnualModel` binds from the receipts, bit for bit. Payroll values exist under a confirmed year only, 14 a year and path, and the confirmed years are the working years. A money cell is whole cents below 10^15, and the exporter refuses any other amount. The wage rule the VBA engine uses gives the cents of `annual_payroll._cents` on 40,468 wages, the half-cent bounds and their neighbours among them, where rounding the double's product by 100 differs on 656 of 20,234; both engines refuse a wage of a trillion dollars or more. Each of 22 changed receipts is refused by Python with its one reason, and 2 changed blocks by the Python reader; the cases that isolate one condition of a check are accepted once that condition is undone. In Calc, the VBA facts refuse the same 22 and the same 2 with the same reason, refuse 2 amounts only VBA can meet (half a cent, sixteen digits) and do not refuse the unchanged household; 9 wrong ports of a check, each with one condition dropped or read from the other owner, change exactly the answers named; 4 seeded VBA mutants that break a check or read a blank each stop the households they break, by name (2 tests in Calc; 7 tests that need no Calc). | Python; Calc for 2 |
| `test_engine_facts_mac` | The Mac facts route up to Excel itself: the packaged workbook holds every engine and harness module as written; the fixture has the pinned 71 households, 656,842 values and 29 refusal cases, and its digest changes with one byte of any file, a refusal file included; on a stand-in host that writes the expected values the receipt passes `--verify`, while one bit changed counts as differing and a dropped line as missing; `--verify` refuses a receipt from another host, of another commit, with a value differing, a count short, a module changed since, a household that stopped with an error, or a refusal case answered differently from Python or not at all, and recomputes the refusal answers from the saved files; the Excel host opens the exact file, runs the facts mode and always closes the workbook. In Calc, the whole route with LibreOffice in Excel's place: every value equal and only the host refused; a household that stops with an error is named and the others still compare, and the refusal cases are still answered (17 tests that need no Calc; 2 in Calc). | Python; Calc for 2 |
| `test_engine_kernel_parity` | Every input block passes the typed store unchanged. A cell read as another type is an error. The four kernel modes fail only because the kernel is not built (9 tests in Calc, 4 of them expected failures). The assertions of the four red tests pass only for the right files (6 tests that need no Calc). | Calc for 9 |
| `test_excel_digits` | The 17-digit measurement up to the host: the 136,001 fictional test doubles are pinned by class and digest; the five line-end files hold their stated bytes; the test workbook holds the shortest exact text of every double and both modules, and values are written last; on a stand-in host an exact run passes `--verify` on every channel and class; a moved bit, a dropped, repeated or extra line, a refused value and a lost negative zero are each counted in their channel and class; cent and dollar flips are counted; `verify` refuses a gated channel that moved, recomputes every count from the saved files, takes the phases and their budgets from the host's table and not from the receipt, and for Excel requires both macros to have read precision as displayed as off; a file that ends a line with CR alone and is not split is a named limit, not a gate; a receipt of an earlier commit verifies only when the host ran the files of this one; the summary counts every moved value by kind; `ParityCodec.bas`, the decision record and the parity tests say what the measurement found: `Line Input` ends a piece at LF and keeps a CR before it (21 tests). | Python |
| `test_excel_digits_mac` | The two hosts of the measurement. Behind a fake launcher, the Excel host sends its steps in order, each under its limit, and closes the workbook after a failure; a second Excel process, an open workbook, an evidence folder that exists or lies in the repository, and a changed Excel process, also at the last close, are refused; a run started while Excel is already open verifies; a timeout in any phase writes `timeout.json`, closes and removes nothing, and blocks the next run until `--clear-stale`; `tests/ExcelDigits.bas` passes the port-rule lint and the script never quits Excel; the workbook code name LibreOffice's save drops is written back with no cell changed (14 tests that need no Calc). With `EXCEL_DIGITS_CALC=1`, the workbook's own module runs in headless LibreOffice: the whole route on 2,001 doubles with the figures of LibreOffice 26.8.3 pinned, and the macro's refusal of precision as displayed (2 tests, skipped by name otherwise). Excel is not started. | Python; Calc for 2, opt-in |
| `test_excel_digits_record` | `docs/development/excel-digits.md` equals its evidence figure for figure, names or counts every moved value and states one consequence for each measured channel; the figures of the run in Excel for Mac 16.118 are pinned, the line-end gate and its named limit are stated, the record is stale by test once a file the host ran or the scoring changes; it says plainly that the run failed the designed M6 gate and that the gate was narrowed after it, names the design amendment and the two cell rules, cites the kept receipt with its SHA-256 and pins the evidence's; `--verify` runs on the kept receipt when this machine has it (in `private/`, or the main checkout's `private/` from a worktree) and the record must say whether it verifies here (9 tests; 4 are skipped by name for a record that says "not measured", and the receipt test is skipped by name where the kept receipt is absent). | Python |
| `test_cell_numbers` | The two cell rules of the lead ruling of 2026-12-17 (Excel holds -0 and every subnormal number as 0): the workbook writers (`xlsx_values.write_values`, the risk snapshot, `cache_model.py`) write -0 as 0 and count and name each such cell, and refuse a subnormal value by cell before any file is written; only the Excel measurement writes them as they are; the engine comparison counts, names and fails a subnormal value on either side, and only the transport's stub and K-3's constructed edge household `constructed-signed-zero` (counted and named) may compare them (12 tests). | Python |

```sh
python3 tools/vba_lint.py
PYTHONPATH=tools:tests python3 -m unittest test_vba_lint test_engine_packaging test_engine_fixture test_engine_parity test_engine_skeleton test_engine_state_mac
PYTHONPATH=tools:tests python3 -m unittest test_engine_facts_export test_engine_payroll_facts test_engine_facts_mac
ENGINE_PARITY_REQUIRE_CALC=1 PYTHONPATH=tools:tests python3 -m unittest test_engine_parity test_engine_state_calc test_engine_status_formulas test_engine_kernel_parity
PYTHONPATH=tools:tests python3 tests/engine_parity.py --count 100000
python3 tools/engine_fields.py --check
python3 tests/parity_fields.py
```

The first two lines need no LibreOffice, and the `structure_and_reports` job runs them: 176 tests. The third line
needs LibreOffice for 8 of its 66 tests. `structure_and_reports` runs it without LibreOffice, where the 8 are
skipped by name, and `engine_facts_calc`, a job of its own, runs 3 of the 4 of `test_engine_facts_export` with
`ENGINE_PARITY_REQUIRE_CALC=1` (`-k FactsInLibreOffice`; the fourth is the review run of every seeded
mutant, which needs `ENGINE_FACTS_ALL_MUTANTS=1`; no CI job sets it, and it is run by hand after a change
to the fixture or a facts module), the 2 of `test_engine_payroll_facts` (`-k PayrollInLibreOffice`),
and the household that stops in
`test_engine_facts_mac` (`-k test_a_household_that_stops`). The whole Mac route in LibreOffice repeats the
facts parity, so CI leaves it to a local run. The facts parity prints its count and its time: on a Mac
running other work the 71 households took 81.8 seconds, the whole module, with its 31 mutants on 16
households and its 13 payroll mutants on 4, 1,110 seconds, and the facts run of the whole route in
LibreOffice 80.8 seconds. The three take about 21 minutes in Calc on a Mac, so they have their own job
(60-minute limit): `published_workbook_calc` took 79.4 of its 90 minutes on the hosted runner without
them (run 49994636277). On a quiet Mac the 62
households of the fixture before took 61 seconds and its 23 mutants on 10 households about 9 seconds each.
Without `soffice` the 13 Calc tests of `test_engine_parity` are skipped and each skip names its
reason. One test of `test_engine_fixture` is also skipped on a file system that tells casings apart,
such as the CI runner's. The fourth line is a step of `published_workbook_calc`: 94 tests, 4 of them
expected failures. `ENGINE_PARITY_REQUIRE_CALC=1` makes a missing `soffice` or a timeout a failure.
It took about 70 seconds on a Mac. The fifth line prints the timings and the comparison for a larger
sample. Run one LibreOffice process at a time.

The VBA harness holds a digest of each ordered field list and refuses a manifest that carries
another. After a change to `tests/parity_fields.py` or to the facts registry, the last line prints the three
constant lines, and `python3 tests/parity_fields.py --write` puts them into
`tools/vba/harness/ParityHarness.bas`. `test_engine_parity` fails until they match. After a change to
`contracts/engine_facts.json`, `python3 tools/engine_fields.py` writes `tools/risk_engine/fact_fields.py`
and `tools/vba/engine/EngineFactFields.bas`; the line before the last fails while either is stale.

### The run-state cases and their invariants

A result is `none` (no stored context), `current` (the stored context equals the live context) or
`stale` (they differ). The base result and the market batch each have their own state. The eight
invariants, as [the engine record](../docs/decisions/engine-architecture.md#run-states-and-invariants)
numbers them:

1. A run that fails or is cancelled before the write begins changes no cell, and each sheet keeps
   its protection.
2. The write is never left half done and shown as current. After a failed write the prior values
   and the prior context are back, or the stored context is empty.
3. `current` needs a stored context equal to the live inputs, and only a completed run sets it.
   The inputs are what the sheet reader loads, so a cell that reads the same and changes its kind
   (a logical value replaced by its text) is an edited input. The context marks each kind of cell.
4. The market batch is `current` only while the base result is `current` with the same context.
5. Every year posts exactly one transaction and the balances close. This belongs to the kernel, so
   no state case tests it. A red test holds it.
6. A batch with a path that needs review is incomplete. It does not replace the prior batch.
7. Viewing a path writes only to `Path_Ledger`.
8. One run at a time. A request made while a run is in progress is refused as busy, and the running
   run finishes as it was requested.

| Case | Invariant |
| --- | --- |
| `base-success` | 3 |
| `edit-turns-stale` | 3 |
| `logical-value-replaced-by-its-text-turns-stale` | 3 |
| `market-success` | 3 and 4 |
| `market-needs-current-base` | 4 |
| `base-rerun-leaves-market-stale` | 4 |
| `base-stops-before-write` | 1 |
| `market-stops-before-write` | 1 and 6 |
| `review-from-none` | 6 |
| `input-changes-during-run` | 1 and 3 |
| `formula-in-a-result-range-is-refused` | 1 |
| `written-result-must-show-current` | 2 and 3 |
| `write-fails-and-restores` | 2 |
| `restore-brings-back-blank-cells` | 2 |
| `restore-fails-too` | 2 |
| `stopped-write-is-not-current` | 2 |
| `second-request-is-busy` | 8 |
| `view-writes-only-the-path-ledger` | 7 |

[The record says what each case must hold](../docs/decisions/engine-architecture.md#the-run-state-cases).

The cases reach a failure through the test entry `EngineTest_Run`, which runs with a fault at one
stage and shows no dialog. Two stages stand in for what no driver can do. `BUSY` sends a second
request while a run is in progress (invariant 8). `ABANDON` stops the write and puts nothing back,
as when Excel itself stops part way through a write. After a failed write the Writer reads the
restored cells back, and says "restored" only when every cell holds what it held.

**What no case shows.** 16 items, named in `UNTESTED` in `tests/engine_state_cases.py` and carried
in the Mac receipt. Check them by hand in Excel, or say in the pull request that they were not checked:

1. `cancel-by-a-click`: a real click on Cancel, or a second button press, during a run.
2. `excel-stops-mid-write`: Excel itself stopping a write. The `ABANDON` stage stands in for it.
3. `only-the-writer-sets-current`: held by a scan of the sources, not by a run.
4. `fault-only-from-the-test-entry`: a scan only.
5. `stub-holds-no-rule`: a scan only.
6. `a-clear-that-fails`: no case makes `ClearContents` fail.
7. `a-restore-that-silently-fails`: no case makes a host leave a cell unrestored without an error.
8. `protection-or-settings-not-restored`: no case makes `Protect` or an Excel setting fail to restore.
9. `detail-unreadable-in-excel`: no case makes Excel fail to read a sheet's detailed protection.
10. `write-to-a-protected-sheet`: only the Excel run shows that the Writer must unprotect.
11. `excel-settings-in-libreoffice`: Excel's settings are compared in Excel only, and the cursor
    is not read at all.
12. `path-ledger-has-no-state`: after a new batch, `Path_Ledger` shows the old path unmarked. It
    has no state of its own. This is an open decision for the cutover unit (K-6), not a tested behaviour.
13. `two-runners-in-one-workbook`: the old runner and the engine could nest. No case runs both.
14. `numbers-past-fifteen-digits`: the context holds 15 significant digits of a number, so two
    numbers that differ only past them share a context. Measured in LibreOffice with 62 and
    61.99999999999999. A typed number has at most 15 digits; a formula in an input can hold more.
    Open for the cutover unit (K-6).
15. `cell-kinds-in-excel`: only the logical value replaced by its text runs in Excel. A blank and
    an empty text, a number and its text, and a date are compared with the reader in LibreOffice only.
16. `negative-zero`: LibreOffice shows negative zero in the context and its reader loads it as
    zero. What Excel shows and reads for it is not measured.

**What LibreOffice does not show.** The cases pass in LibreOffice even if the Writer never
unprotects a sheet, because LibreOffice lets a macro write to a protected sheet. It has no detailed
protection settings: the Writer reports that on every run there, and the cases require that note.
It reads an input cell that holds a calculation error as a number. Nothing there compares Excel's
settings. Its `Range.Value2` returns 2 of 2,001 sample doubles changed, and the test names both.
It holds a logical value as a number, so there the result already turned stale when a logical
value was replaced by its text, before each kind of cell had its own context marker; the logical
value shared its segment with the number one instead. Without the markers, the case's check of
the context segment and the test of the cell kinds fail there. Only Excel shows the status itself
stay `current`.
Excel for Mac is the authority for all of these.

### The facts parity

The VBA facts are compared with Python's on every value of the facts fixture: each household's
facts on the entered inflation rate and on its price path, the 54 federal policy values of each
year, and the opening, assumption and law values. The comparison is exact to the last bit, so a
negative zero written as zero fails. The fixture is exported once by `tests/engine_fixture.py` and
is the same for both sides. Six of the twelve constructed households take facts branches no recorded
household takes (a seventh runs under other tax figures, with surcharges that depend on their grouping
and one rate step that is a tie; five more are built for one rule each: an owner who retires at exactly
60 and one at 57 with early withdrawals elected, the unpublished tax tables for a single and a joint
filer, and an asset mix whose sums round differently in reverse order): rows 130 to 132 absent, Marketplace
cover past 65 with Medicare never started, a zero benchmark, a guideline year after which some plan
years fall, a Medicare owner who dies while the budget is detailed, early withdrawals planned from
age 62, a constant price path off the entered rate, signed zeros, the smallest double and the largest amounts
the money-input cap admits, and
long-term care on the detailed budget with a fixed expense that ends part way through a year. The branch arms of `facts.py` that still no household
takes are named in `NOT_TAKEN` with their reason: the refusal of an older layout, `saved_rows`, the
`end_age` override, an empty price path and a plan year at step 0. Two arms of the VBA port are for a
plan year before 2027, which no household has: the premium bands of row 204 and the Roth phase-out rows
256 to 259. Each has a seeded mutant that is named as a gap.

The refusal cases ride in the same fixture (`refusals/`): 29 inputs, each one file of blocks with one
number put into it, and Python's answer to each. The harness answers them after the households and the
comparison names each answer that differs. The VBA engine names no row or cell in a reason (port rule
16), so three reasons are worded differently and the fixture holds the VBA wording for them.

Every seeded mutant is in `tests/engine_facts_mutants.py` with what it must end as. The review run
takes them all, first on the 16 households the pinned mutants need and then, for each one that passes
there, on the whole fixture:

```sh
PYTHONPATH=tools:tests python3 tests/engine_facts_mutants.py scratch/facts-mutants
PYTHONPATH=tools:tests python3 tests/engine_facts_mutants.py --check scratch/facts-mutants
```

The first command resumes from `results.jsonl` in that folder; both print the counts and exit 1 when a
mutant ends another way than the module names (a gap that is now caught, or a caught one that passes).
The whole run is about 80 minutes of LibreOffice on a Mac, in 131 runs: 24 seconds a mutant on the 16
households, and 79 seconds on the whole fixture for the modules as written and each of the 27 mutants
that pass the first stage (21 pass there too; 6 are caught there).

The seeded mutants show what the comparison catches: `Int` in place of `Fix`, `max` keeping its
second argument on a tie, the spouse's dental premium priced for the primary, the spouse dropped
from the legacy Medicare count, and a price index one year short. The first two are caught only by
the signed-zero household.

Four households have confirmed payroll, which the Python engine takes as a dated receipt for every
working year. The fixture writes the receipts as an optional ninth input block, `Payroll`, in whole
cents, and each confirmed year holds 14 payroll values. Thirteen of the seeded mutants change one
payroll amount each and fail by the payroll values they move, on the four payroll households
alone. A change that breaks a check or reads a blank cell, the short price index among them, stops
a payroll household with a reason instead, so the payroll households are not among the 16 the
other pinned mutants run on; those four changes, the refusal cases and the nine wrong ports of a
check are in `test_engine_payroll_facts`. The review run takes a payroll mutant past the 16
households, where it passes, to the whole fixture.

### The tests that stay red until the kernel exists

Four tests in `test_engine_kernel_parity` are expected failures, and the test runner counts them:

- `test_red_until_the_kernel_base_plan_equals_python`
- `test_red_until_the_kernel_every_year_posts_one_transaction_and_balances_close`
- `test_red_until_the_kernel_a_path_that_cannot_post_returns_needs_review`
- `test_red_until_the_kernel_the_full_batch_equals_python`

They are red because the kernel is a stub: the harness refuses the modes `base`, `audit`, `paths`
and `full` by name. Each test already holds the assertions it must pass, so a harness that only
answers "done" stays red. They turn green when plan unit K-5 builds the kernel. That unit removes
the markers: a marked test that starts to pass fails the run. A run that does not finish is never
the expected failure. It is skipped, or failed with `ENGINE_PARITY_REQUIRE_CALC=1`.

The output files the `audit`, `paths` and `full` modes must write (`audit.txt`, `paths.txt`,
`batch.txt` and `actual_full.txt`) are provisional, and so is `actual_base.txt`. K-5 must confirm them.
[The record lists them](../docs/decisions/engine-architecture.md#the-tests-that-stay-red-until-the-kernel-exists).

### The nightly parity run

`tests/nightly_parity.py` runs every comparison of VBA with Python that is too slow for a pull
request. Each suite makes its expected values in Python and its actual values in headless
LibreOffice on the same host, and writes a receipt. The states and invariants are at the top of
that file, and `test_nightly_parity_workflow` checks them.

Four suites are built: `codec` (100,000 doubles through the transport and the stub kernel), `facts`
(every value of every fixture household, and the refusal cases), `run-states` (the run-state cases, and the sample numbers
read through the sheet) and `kernel-red` (the four tests above, each pinned with the reason it
fails). Seven are listed as not built, each with the plan unit that builds it. A suite that is not
built is counted in the summary and is never a pass.

```sh
PYTHONPATH=tools:tests python tests/nightly_parity.py --all --out ../nightly-receipts
PYTHONPATH=tools:tests python tests/nightly_parity.py --verify ../nightly-receipts
```

`--all` runs every built shard in turn, one LibreOffice process at a time, then judges the receipts
and prints the summary. The folder must hold no receipts yet. Keep it outside the working copy: a
receipt records the commit and the tree, and a tree with uncommitted or untracked files cannot be
green. `--suite NAME` runs part of the registry, and that run ends `incomplete`.

A run is `green` only when every built shard passes, every pinned count and list is met, and
every receipt names the same commit, tree, registry and schema version. `red` means a value, a
count, a refusal, a known failure or an input read through the sheet differs, or a shard stopped,
timed out or found no LibreOffice. `incomplete` means a receipt is absent or from another tree.
Without LibreOffice a shard is skipped by name and the run is `red`; `NIGHTLY_REQUIRE=1` makes the
command fail as well. Nothing is retried.

**Reading a receipt.** `receipt-SUITE-I-N.json` holds the state and its reasons, every count, the
differences by field and by what a household would see (a status or request, the shortfall age or a
failing trial, a value that is not a dollar amount, a displayed dollar, a displayed cent, less than
a cent), the first 20 differences, highest class first, with both values in hexadecimal, the seconds
against the limit, and the LibreOffice version, system and Python that ran it. Only a money field is
classed by its displayed dollar and cent. A rate, index, divisor, share, age, year, count, flag or
code, by the facts contract's unit, or a field with no known unit, is classed as not a dollar amount:
it feeds every later figure, whatever its size. A refusal case of the facts that VBA answers
otherwise than Python is a failure no pin allows. A suite prints a measure it does not fill (near-zero
years, refusals by code, years between two dollars) as not measured, never as zero.
`differences-SUITE-I-N.txt` lists the same differences as text. Every summary says that it covers
LibreOffice only: the Excel for Mac receipts are separate.

**The Linux container.** CI runs Ubuntu 24.04 on x86-64. From a full clone (not a linked worktree),
with a container runtime, this runs the same shards on the same Ubuntu release and LibreOffice
package. On an Apple silicon Mac the container is emulated, so its times are an upper bound:

```sh
docker run --rm --platform linux/amd64 -v "$PWD":/src:ro -v "$PWD/../nightly-receipts":/out ubuntu:24.04 bash -ec '
  apt-get update
  apt-get install -y --no-install-recommends sudo git ca-certificates procps python3 python3-venv
  git config --global --add safe.directory "*"
  git clone -q /src /work
  cd /work
  bash .github/scripts/install-calc.sh
  python3 -m venv /venv
  /venv/bin/python -m pip install --require-hashes -r tools/requirements-test.txt
  export PYTHONPATH=tools:tests ENGINE_PARITY_REQUIRE_CALC=1 NIGHTLY_REQUIRE=1
  export NIGHTLY_IMAGE="ubuntu:24.04 linux/amd64 container"
  /venv/bin/python -m unittest test_nightly_parity_workflow
  /venv/bin/python tests/nightly_parity.py --all --out /out'
```

**The workflow.** `.github/workflows/nightly-parity.yml` runs the same shards on GitHub's Ubuntu
24.04 runners, at 09:41 UTC or by hand, against the highest `integration/<version>` branch (or the
branch given when starting it by hand). GitHub starts a schedule or a manual run only from the copy
of the file on `main`, so the workflow does nothing until the release merge puts it there. Until
then the evidence is a green container receipt and a green Mac receipt, and release qualification
needs both on the exact tree that merges to `main`. The workflow only reads the repository. It
opens no issue: GitHub mails a failed scheduled run to the last person who edited the schedule.
GitHub turns a schedule off after 60 days without activity in a public repository; turn it on again
with `gh workflow enable nightly-parity.yml`.

**A failing seed.** No built suite draws seeded cases yet. When one does, the failing seed is in
its receipt, and a person adds it to the kept seeds by hand, because CI writes nothing.

### Record the Excel for Mac receipt

Excel for Mac is the authority for the Runner and the Writer. Close every workbook in Excel, set
calculation to Automatic, and name a folder that does not exist yet:

```sh
PYTHONPATH=tools:tests python3 tests/engine_state_mac.py scratch/engine-mac-receipt
PYTHONPATH=tools:tests python3 tests/engine_state_mac.py --verify scratch/engine-mac-receipt/receipt.json
```

The first command builds the fixture workbook, runs the 18 cases in Excel, one workbook and one
Excel process at a time, and writes `receipt.json`. The second checks the receipt against the
current commit and prints the table for the pull request. The receipt holds:

- the commit, the Excel build, the macOS build and the architecture;
- the SHA-256 of every module source, of the cases, the driver, its script and the fixture builder,
  and of each fixture workbook;
- for each case its id, invariant, result, cells compared, cells differing and failures;
- the six Excel settings compared before and after every run, the one not checked (the cursor),
  every differing line with its value before and after, and the count of sheets whose protection
  was compared;
- the name of every packaged module that Excel's own save changed;
- the 16 untested items;
- the parity counts, which are zero while the kernel is a stub.

`--verify` exits 0 only for a receipt of this commit and these files in which every case passed
with cells compared and no failure listed, the settings and the protection of all 13 fixture sheets
were compared and restored, Excel's save changed no module but the old runner, and the parity counts
are the stub's. A commit after the run makes the receipt fail to verify, so run the driver on the
commit the pull request holds.

The latest receipt:

On commit `2df728a7` (the commit after it changes only this paragraph), Excel for Mac 16.115.26112915 on macOS 26.7.3 (arm64), started cold, passed 18 of 18 run-state cases: 16,568 cells compared with 0 differing; 6 settings and the protection of 13 sheets were the same after every run as before it; the cursor was not checked; Excel's own save changed 1 module, the old runner `MarketRiskRunner`, and no engine or harness module; the receipt verified against that commit. No parity run is in the receipt, because the kernel is a stub.

### Record the Excel for Mac facts receipt

LibreOffice runs the VBA facts on every pull request; this run shows them in Excel, where a
`Double` that overflows stops the macro with error 6 instead of giving infinity. Close every
workbook in Excel, set calculation to Automatic, and name a folder that does not exist yet:

```sh
PYTHONPATH=tools:tests python3 tests/engine_facts_mac.py scratch/engine-facts-mac
PYTHONPATH=tools:tests python3 tests/engine_facts_mac.py --verify scratch/engine-facts-mac/receipt.json
```

The first command packages a test workbook (the fixture workbook with every engine module and the
four harness modules), exports the facts fixture of all 71 households (about 22 MB) into a new
folder inside Excel's container, opens the workbook in Excel, calls `ParityFacts_RunIn` on that
folder, closes the workbook without saving, compares every value with Python's and writes
`receipt.json`. The facts read the fixture files through the typed store, as in LibreOffice; the
workbook's sheets are not read. The receipt holds the commit, Excel's build, macOS's build and the
architecture; the SHA-256 of every module source, of the driver, its script, the exporter, the
comparison and the fixture builder, of the workbook and of the fixture files; the households; the
values expected, compared, differing, missing, extra and repeated; the refusal cases and each one
answered differently from Python; the first differences by
household, path, year and field; each household that stopped with a run-time error, an overflow
included, by household and path (a path's facts are built for every year at once, so an error
names no year or field); and the time. `--verify` exits 0 only for a receipt from Excel for Mac of
this commit and these files, with the run done, no household error, 71 households and 656,842
values compared, none differing, missing, extra or repeated, and the 29 refusal cases answered as
Python answers them. With `--calc` in place of Excel
the same route runs in headless LibreOffice; its receipt is refused only for its host.

### Record the Excel for Mac 17-digit measurement

This run shows which doubles Excel's cells, its saved text and its reopening keep, and that the exact
transport holds there. Have at most one Excel process with no workbook open, calculation Automatic and
"Set precision as displayed" off, and name a folder outside the repository that does not exist yet:

```sh
PYTHONPATH=tools:tests python3 tests/excel_digits_mac.py OUT_DIR
PYTHONPATH=tools:tests python3 tests/excel_digits_mac.py --verify OUT_DIR/receipt.json
PYTHONPATH=tools:tests python3 tests/excel_digits_mac.py --summary OUT_DIR/receipt.json > evidence.json
PYTHONPATH=tools:tests python3 tests/excel_digits_record.py evidence.json
```

The driver works in a new `session-*` folder inside Excel's container, opens three files in turn (the
edge doubles alone, the test workbook, and the copy Excel saved), closes only the workbook it opened and
never quits Excel. The last command writes `docs/development/excel-digits.md` and its evidence. A receipt
of an earlier commit can be verified and summarised again after a change to the scoring
(`tests/excel_digits.py`) alone; a change to a file the host ran needs a new run. After a
`timed-out` run, quit Excel, run `--clear-stale OUT_DIR` and start again with a new folder. The same
route runs in headless LibreOffice with `--calc --classes edge,sample`.

## Verify ordered inputs

Build the release workbook, without its macros, from the fictional template to
test the Plan Inputs layout and base projection. Use the
[ordered workbook build](#build-the-workbook) for native runner checks.

```sh
mkdir -p scratch
build_dir=$(mktemp -d scratch/ordered-inputs.XXXXXXXX)
python3 tools/model_plan.py --test-ordered-state-catalog-runtime workbook/build-template.xlsx "$build_dir/plan.json"
python3 tools/author_model.py "$build_dir/plan.json" "$build_dir/authored.xlsx"
python3 tools/package_model.py workbook/build-template.xlsx "$build_dir/plan.json" "$build_dir/authored.xlsx" "$build_dir/ordered.xlsx"
PYTHONPATH=tools python3 tests/ordered_inputs_acceptance.py "$build_dir/ordered.xlsx"
```

In Mac Excel, use **Start Here** to open **Plan Inputs**. Confirm the shared
opening year, state and filing dropdowns and ages. Add the worked expense,
switch scenarios, save a disposable copy, and inspect the result in Summary
and the 2032 projection row.

## Check a change

Set `workbook` to the tracked file or the new build you want to check.

```sh
workbook=workbook/retirement-model.xlsm
python3 tests/model_acceptance.py --release "$workbook"
RISK_TEST_WORKBOOK="$workbook" PYTHONPATH=tools python3 -m unittest discover -s tests -p 'test_*.py'
```

Standalone Python risk tests read a workbook built from the current source. They build it once per run with `tools/build_model.sh`, which needs LibreOffice, or use the build named by `RISK_FRESH_WORKBOOK`. The workbook CI separately runs the active six-state editor and checks its saved Excel results.

GitHub recalculates sample plans in LibreOffice and compares them with expected results. A failure lists the command and case. Follow the separate annual review for tax changes. [Workbook checks workflow](../.github/workflows/workbook-checks.yml) · [Annual tax review](../docs/annual-tax-review.md)

Open a pull request into `main`. **Workbook checks**, **Greptile Review**, **Gemini Review** and **drift / Repository drift check** must pass on the latest commit. Address every open review thread before merging. [Branch rules](https://github.com/Jon-275/financial-model/rules)

Keep the PR up to date with `main` and check the tested commit and tree
in the workbook run summary. Submit one full workbook run at a time.
Reuse a passing result while GitHub accepts it for the same candidate.
If that candidate encounters a transient runner failure, retry just the
failed jobs with `gh run rerun RUN_ID --failed`. Use
`python3 tools/workbook_ci_receipt.py RUN_ID` to report runner-minutes
for each attempt. Queue time is separate.

Pushes to `main` run the guides, tracked workbook and published example
smoke tests. Run the full suite for publication using the
[release qualification steps](../docs/publishing.md#qualify-the-reviewed-release-source).

## Use dev-loop during development

Install the pinned dev-loop revision with `uv`. It uses Python 3.12 or later.

```sh
uv tool install --force --python 3.12 'git+https://github.com/Jon-275/dev-loop@48e3ed7581be038dc700e461b5082390190a6666' # v0.15.0
devloop doctor --check
devloop changelog check
```

1. Work on one change per branch. For changes to financial calculations or saved market results, describe the expected behavior and how to verify it in the pull request.
2. For code, workbook, or workflow changes, add a short release note in `changes/<slug>.<section>.md`. The supported sections are `breaking`, `added`, `changed`, `fixed` and `security`. Run `devloop changelog check` and the relevant workbook checks before review.
3. After committing, run `devloop size --base origin/main`, or use the predecessor ref for a stacked pull request. The pilot uses an 800-line budget, and lines under `tests/` count half. Workbooks, the example PDF and the images in `docs/images/` are listed in `pr.exclude` and count as zero lines, so describe their changes and link the validation evidence in the pull request. Any other binary file counts its lines as text; list it in `pr.exclude` in `devloop.toml`.
4. Wait for reviewers on the current commit. Reply to findings with `accepted:` or `rejected:` and explain the fix or decision. Batch fixes into one push per review round.

The separate [repository drift check](../.github/workflows/drift-check.yml) is required. The [hygiene workflow](../.github/workflows/devloop.yml) reports drift, PR size and changelog validation. Use `devloop sync` after editing `devloop.toml` or a project skill, then commit the generated updates with the source change. Keep `.githooks` enabled for the workbook privacy check; the hook runs it with the checkout's `.venv`, then the main checkout's, then `python3`. Before preparing a release, use `devloop changelog build --dry-run` to preview the notes.

Use the normal repository identity for commits. Keep coding-tool attribution out of commit metadata, messages and pull request descriptions. The repository setting disables automatic commit trailers.

## Verify a changed workbook in Excel

1. Open a test copy in **desktop Excel for Mac** without a repair prompt. Go from **Start Here** to **Plan Inputs**. Change an input and **Plan through age**. Check that **Summary** updates, **Annual Detail** ends at that age and old market results become out of date.
2. Review **Asset_Allocation** and **Risk_Settings**, then choose **Run market risk** on **Summary**. Test **Cancel**, rerun and save when the status says **Risk results are current**. If market calculations changed, compare saved results with an independent reference using the same fictional inputs and seed. [Market result comparison](native_excel_acceptance.py)
3. Switch dollar views on **Summary**. Preview all six pages on Letter and A4, including both decision records. Record the Excel version, checks performed and checks still open in the pull request. [Print instructions](../docs/model-guide.md#print-your-plan)

### Verify the California v2 report candidate

Use a disposable explicit-policy workbook with a completed, independently reconciled run. Check the opening year, `CA`, `ca-individual-v2` and published California income and disability insurance table years on Summary, Annual Detail and Risk Results. Switch to baseline tables and confirm the caption shows `Baseline tax tables` and the previous run’s caption disappears from Risk Results. Rerun and verify the baseline caption there. Use a separate invalid fixture to check that changing the jurisdiction or policy version clears the valid scope and prompts a review of the inputs.

On each supported desktop platform, preview Summary in both dollar views on Letter and A4. Confirm the six pages and existing breaks, that the complete scope is readable on page one and that the separately printed Annual Detail shows its scope without clipping. Compare each export’s printed values and chart with the corresponding saved workbook. Distribution also requires the sample PDF acceptance command below and the matching fictional workbook and release checks.

### Verify the Single v3 desktop candidate

Use the fictional fixture and the independent comparison from the filing-status work. Run these commands from the repository root with a new scratch directory.

```sh
python3 tests/native_filing_desktop_candidate.py "$scratch"
python3 tools/native_bootstrap.py --test-filing-candidate "$scratch/comparison.xlsx" "$scratch/expected.json"
```

Use `--pairs 1000` on the first command for the release-size case through age 95.

The JSON records the number of reconciled base years and two fingerprints for the independent trial inputs. Each fingerprint covers the dated values priced in all fixed, flexible, and stress outcomes. The return tape contains four account returns per year. The inflation tape contains the cumulative price index used in the annual cash calculation.

Open only `single-v3-qualification.xlsm` in desktop Excel for Mac. Run market risk, save, and reopen the same workbook. Compare the saved result with the independent reference.

```sh
python3 tests/native_filing_desktop_acceptance.py "$scratch/expected.json" "$scratch/single-v3-qualification.xlsm"
```

Keep the first save as a reference. In a disposable copy, change the active 2026 filing status to `MFJ` and confirm that the result becomes stale. Change the year on that record to 2025 and try another run. Confirm that the workbook blocks the run and keeps the prior batch. Compare each saved edit with the first save using `--retained`.

For recovery, pick one of the three ranked trial IDs on **Funding_Paths** and select it on **Risk_Trials**. Record calculation, events, screen updating, status bar, cancellation setting and worksheet protection in the isolated Excel session. Start a new run with the same inputs and use **Cancel** while it is running. Verify the settings and protection are restored. Save the cancelled copy, then retry with the same inputs and save again. Keep each state as a separate file.

```sh
python3 tests/native_filing_desktop_acceptance.py "$scratch/expected.json" "$scratch/retry.xlsm" \
  --recovery "$scratch/before.xlsm" "$scratch/cancelled.xlsm"
```

The comparison checks the cancellation message, suppressed report figures, retained batch and inspection, and the newly completed retry. It compares the retry’s displayed trial and funding figures with the same independently verified captures. Excel for Windows remains unverified.

## Share an updated workbook

### Qualify the six-state Mac release

The release is qualified by 12 [shared ordinary plans](../docs/development/shared-state-fixture-design.md), Single and Joint for each state, run in Excel for Mac with 1,000 pairs and 33 stresses. Write the spec for the exact release workbook, then stage one input per case. Staging checks the shared editor, including that every scenario's state dropdown lists the state table header `Tax_Tables!$B$282:$G$282`, and that each profile's household matches across states.

```sh
cd tests
export PYTHONPATH=../tools:.
python3 six_state_release_matrix.py spec ../workbook/retirement-model.xlsm "$spec"
python3 six_state_release_matrix.py stage ../workbook/retirement-model.xlsm "$spec" "$bundle"
```

Run each case in an Excel session with no open workbooks, one case at a time. The [Mac session command](shared_state_mac.py) first runs the case with the selected scenario's retirement spending raised by 1,000 and saves `first.xlsm`. It restores the staged amount, requires Excel to mark that result stale, and saves `stale.xlsm`. It then reruns, saves, closes and reopens `reopened.xlsm` and records `before.txt`, `reopened.txt` and `native.json`.

The audit checks the saved files and runs the case's verifier, [shared_state_verify.py](shared_state_verify.py). The verifier builds an independent reference from the staged input in LibreOffice, then compares the saved base projection, every outcome and the three ranked funding histories with it. Its last line reports `outcomes`, `ranked_histories`, `compared_fields`, `base_years` (43), `base_compared_fields` and the two market tape hashes, which must agree across states within each profile. The Python annual model prices all six states, so the verifier checks every case.

```sh
for case in ca-single ca-joint fl-single fl-joint tx-single tx-joint \
            ks-single ks-joint or-single or-joint mo-single mo-joint; do
  python3 shared_state_mac.py "$bundle" "$case" &&
  python3 six_state_release_matrix.py audit "$bundle" "$case" || break
done
python3 six_state_release_matrix.py verify-matrix "$bundle"
```

After every case passes, prepare the public workbook and its tagged PDF as described in [Audit an updated workbook](#audit-an-updated-workbook) and [Prepare a tagged fictional example PDF](#prepare-a-tagged-fictional-example-pdf). Windows remains unverified.

### Audit an updated workbook

Use a fresh workbook with fictional inputs. Set `workbook` to that file and inspect its inputs and file properties. The audit requires empty market results (owner rule R1). Verify the ordered state catalog runner and calculate the release checksum.

```sh
python3 -S -B tools/check_workbook_commit.py --state-catalog-candidate "$workbook"
PYTHONPATH=tools python3 - "$workbook" <<'PY'
import sys
from package_macro import verify_project

verify_project(sys.argv[1], state_catalog_preflight=True)
PY
```

Review the results, then record the release checksum and reviewed runner mode in `tools/release_workbook.py`. Stage the files and run `python3 -S -B tools/check_workbook_commit.py --tracked` to verify the staged workbook and template. [Workbook privacy check](../tools/check_workbook_commit.py) · [VBA verification](../tools/package_macro.py)

Print the sample PDF from a run of the same workbook. The check compares the plan content with the release and the market content with the independent run of the release with H2 undone (`--h2-undone`), which is what the workbook computes until its VBA engine carries H2 (owner ruling A). It names every market figure where the run with H2 differs. Both runs must use the release's assumption record, pair count and seed. Run times and the preparation date are not compared. Include the license with shared workbooks. [Apache License 2.0](../LICENSE)

```sh
python3 -m pip install --require-hashes -r tools/requirements-test.txt
python3 tests/release_example_run.py "$workbook" "$scratch/release-run.xlsx"
python3 tests/release_example_run.py "$workbook" "$scratch/release-run-h2-undone.xlsx" --h2-undone
python3 tests/example_pdf_acceptance.py "$workbook" docs/examples/retirement-plan-example.pdf --run "$scratch/release-run.xlsx" \
  --run-h2-undone "$scratch/release-run-h2-undone.xlsx"
```

### Prepare a tagged fictional example PDF

Use the independent run of the release workbook (`tests/release_example_run.py`) as `workbook` and the source checkout that produced it. The temporary print workbook keeps the saved preparation date with only **Summary** visible. For Calc, the projection verifies and encodes duplicate saved assumption records. It uses the cached chart values and sets sparse age labels on the temporary chart. LibreOffice exports the projection offline with tagged content. The final pass preserves the page streams, adds section bookmarks, headings, column headers and a chart description, and checks the printed values, age labels and vectors against the saved workbook.

Save the desired **Dollar view** on **Summary** before preparing a Calc export. Calc export uses the saved chart values in that view. For the Texas example, set `mac_capture` to the separate, reconciled 1,000-pair Texas Single workbook saved by Mac Excel. Use the **Annual Detail** and dollar-view override options for native Excel previews that can recalculate the chart.

```sh
scratch=$(mktemp -d)
profile=$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).as_uri())' "$scratch/calc")
python3 tests/prepare_report_print.py "$workbook" "$scratch/summary.xlsx" \
  --fictional-footer --calc-export --state-catalog-desktop "$mac_capture"
soffice "-env:UserInstallation=$profile" --headless \
  --convert-to 'pdf:calc_pdf_Export:{"UseTaggedPDF":{"type":"boolean","value":"true"},"ExportBookmarks":{"type":"boolean","value":"true"}}' \
  --outdir "$scratch" "$scratch/summary.xlsx"
python3 tests/prepare_example_pdf.py "$workbook" "$scratch/summary.pdf" "$scratch/retirement-plan-example.pdf" \
  --state-catalog-desktop "$mac_capture"
```

Inspect all six pages and the reading order. Use the verified PDF to generate the website previews. Keep the workbook and PDF hashes together in the release record. Verify native Excel display, printing and save and reopen separately. [Report preview commands](../docs/publishing.md#report-previews)

Use one matching candidate option for each file. For the v1.4.0 report, the print and workbook audit option is `--state-filing-candidate` and the VBA option is `state_filing_preflight=True`. For the Florida v4 report the print option is `--florida-candidate`. For a California v2 candidate, use `--california-candidate` in the print and workbook audit commands and `state_policy_preflight=True` in the VBA verifier.

For the guarded Single report, set `workbook` to the [verified Single Mac save](../docs/development/filing-status-plan.md#mac-1000-pair-run). Use `--single-reference "$expected"` as the candidate option in both Python print commands. Set `expected` to the matched independent JSON. The commands check both file hashes and the completed batch before using the saved report values.

## Verify the one-year separate-return case

Run the fictional 2026 California case from the repository root.

```sh
python3 tools/mfs_synthetic_manifest.py tests/fixtures/mfs_funding_2026.json
```

The command reads the source file unchanged and writes JSON to the terminal. The example draws $25,001 and leaves $0.0572 after spending and both returns. To test the funding limit, copy the fixture and set `max_draw` to `25000`. It should leave a $0.718 shortfall. Use fictional codes and dollar strings with up to two decimal places. Unsupported cases return an explanation and no result.

Build a protected workbook snapshot to review the calculation.

```sh
scratch=$(mktemp -d)
python3 tools/mfs_workbook.py tests/fixtures/mfs_funding_2026.json "$scratch/separate-returns.xlsx"
```

The command prints how many amounts it wrote as 0 because they were negative zero, and names each cell. It refuses an amount too small for a cell to hold, naming the cell. Open **MFS Diagnostic** for the cash decision, **MFS Returns** for each owner’s obligations, and **MFS Audit** for the funding checks. Compare the formulas with the independent quote after recalculation and reopen. Build a new workbook after changing the input file. The Retirement Planner runner and release checks reject this snapshot.

## Maintainer references

- [Review annual tax data](../docs/annual-tax-review.md)
- [Understand the VBA runner](../docs/macro-runner.md)
- [Maintain the website and downloads](../docs/publishing.md)
- [Model contracts](../docs/development/model-contracts.md)
- [Implement and track planner enhancements](../docs/development/enhancement-plan.md)
