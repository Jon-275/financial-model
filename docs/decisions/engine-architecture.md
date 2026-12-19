# Engine architecture for v1.8.0

**Design record for checkpoint CP1 (plan unit A-0) · Written December 15, 2026 · Revised the same day after the council review, again for the owner decisions and the undo observation made later that day, and again for the follow-up test and fixture work, and again for the measurement of what a LibreOffice save keeps · For maintainers**

This record fixes the design that later engine work is reviewed against. It is the only part of CP1 that merges. The CP1 prototypes ("spikes" S1 to S8) were disposable and are not in the repository. Their measurements are copied here so that the record stands on its own. Every plan and household named here is fictional.

The record draws on three sources. Where they disagree, the first one listed wins.

1. Owner decisions and spike measurements of December 15, 2026.
2. The v1.8.0 implementation plan (a local planning document, architecture revision of December 15, 2026). This record calls it "the plan".
3. Earlier owner decisions on the two engines.

The plan was written before the spikes ran. Where a spike or an owner decision changed a rule, this record states the new rule and says which plan wording it replaces. [All replacements are listed in one table](#where-this-record-replaces-the-plan).

Three labels are used for evidence:

- **Measured** means a spike output file holds the figure.
- **Reported by the run; output not kept** means the spike printed the figure and its notes record it, but no output file survives. Such a figure cannot be rechecked without a new run.
- **Designed** means a rule that no spike has run.

Code references are to the repository at the time of writing. Line numbers will move.

## Summary

**Decided**

- There are two engines and only two. A VBA engine inside the workbook calculates the base plan, the market trials and the conversion comparison. A Python engine repeats the calculation from the same raw inputs as the independent check.
- The workbook needs macros. There is no formula model of the annual calculation and no single-year formula verifier sheet. Documentation and code comments explain the method.
- Each year's withdrawal is found by walking the intervals where the rules do not change, not by search. The chosen request is the smallest legal request that pays.
- Discretionary withdrawal requests are whole dollars. Account exhaustion points are also legal. So are the cents either side of a tax jump, counted as whole cents of the total draw.
- The quote is priced on the total draw. Edges are computed as `k / 100`, never as the mandatory amount plus a discretionary amount.
- A request pays when the cash margin of its full quote is at least `-1e-9`, the double literal, inclusive. Each case between `-1e-9` and zero is counted. There is no other tolerance on paying. The v1.7 rule that let a gap under one cent stay funded is withdrawn.
- When both conversion passes are unfunded, the pass with no conversion posts. A year whose conversion pass fails loses that year's conversion.
- Speed is budgeted by time, not by a count of quotes. The owner set the budget: 30 seconds for 1,000 pairs plus the stresses in Excel for Mac. It is measured again once state tax and the stresses are in the engine.
- The base plan recalculates when the user presses Calculate. A banner shows when results are out of date.
- VBA and Python results must be exactly equal, bit for bit, on every compared field, when both run on the same host in the same job.
- The shipped example values are written by the Python engine on the owner's Mac. They cover the base plan only. Market results ship empty, so release rule R1 is unchanged.
- A nightly full-parity run in CI, on the integration branch only, is approved. It is built as `.github/workflows/nightly-parity.yml` and first runs after the release merge puts that file on `main`.
- Excel for Mac is the tested platform, and the documentation will say so. No Windows machine is available. A trial participant will test v1.8 on Windows after release.

**Follows from spike S3, to be confirmed on the CI image**

- The VBA engine is checked in continuous integration (CI) by running the same source text in headless LibreOffice (decision A9). The spikes ran LibreOffice 26.8.3 on macOS. CI runs the Ubuntu 24.04 package, from the 24.2 series: LibreOffice 24.2.7.2 when installed in a local Ubuntu 24.04 container. Nothing has run there yet. Excel for Mac stays the authority for overflow errors and for speed.

**Measured in VBA and Python, on the fictional Texas Example plan**

- A hand port of the annual calculation to VBA gave results bit-identical to Python in LibreOffice and in Excel for Mac, each on the same Mac as the Python run.
- In Excel for Mac 16.115.3, a typed edit stayed undoable after the Calculate macro wrote the ledger on another sheet. The macro's own writes were not undoable. This was observed by hand, not on the Texas Example run.
- The VBA random generator reproduced the workbook's draws exactly in both hosts.
- The walk agreed with exhaustive enumeration on every year tested. In a year with a draw it priced a median of 5 quotes to select, against 51 for the v1.7 selection.
- In Excel for Mac the kernel priced a path in about 3 ms. That puts 2,033 paths at about 6 s against a budget of 30 s. The 6 s leaves out path generation, the stresses and the write.

**Measured in Python only, on 24 harder fictional scenarios (spike S8)**

- The scenarios reached joint filers, account order 2, capped conversions, the no-conversion retry pass, the Marketplace credit and state tax in California, Kansas, Missouri and Oregon.
- The walk agreed with exhaustive enumeration on every case: 937 base years, 4,137 sampled market years and 2,550 forced tests. No year returned `Needs review`.
- Of the 2,550 forced tests, 1,363 ran under the law as loaded and 1,187 under a synthetic law. They were built from 88 base years.
- In two Oregon audit cases, and in one more form of the same defect, v1.7.0 gives the wrong answer. The walk and enumeration agree with each other there. One case moves from a first shortfall at age 66 to no shortfall.
- Quote counts vary with the number of jumps. Simple plans had a median of 4 to 10 quotes per draw year. The California exemption staircase had a median of 69 and a maximum of 128, more than v1.7.0's 51.

[The S8 result is below](#harder-plans-spike-s8).

**Measured in LibreOffice 26.8.3.1, after the review**

- A LibreOffice save writes every number with at most 15 significant digits. A value that needs 16 or 17 digits does not survive the build. Whole dollars and cents do.
- So a number in a built workbook cell is exact to 15 significant digits, and both engines take it from the saved cell. Bit-exact transport is required only for files that LibreOffice never saves. [Parity rule 8 has the figures](#parity-contract).

**Measured by the parity harness in LibreOffice 26.8.3.1 on macOS**

- The four-integer transport carried 100,000 doubles through the VBA reader and writer with none changed, negative zero included. A stub in place of the kernel returned 362,745 values with 0 differing from Python. [The harness results are below](#harness-results).
- The stub holds no financial rule. The six engine modules now exist as a skeleton, and its kernel is a stub too. So these figures show the transport and the runner, not the engine.
- LibreOffice's VBA `Range.Value2` changed 2 of 2,001 doubles that the cells held exactly. [Parity rule 8 names them](#parity-contract).
- The transport and the stub have since run on the CI image, in the Calc job of pull request 471. The skeleton's own Calc tests have not run on Linux or on CI's LibreOffice 24.2 yet. In Excel for Mac the skeleton's run-state cases run through a driver. [The skeleton results have the receipt](#skeleton-results).

**Still open**

- Rules decided or written after S8 have not been run against enumeration: edges as cents of the total draw, the `-1e-9` rule for paying, the one-step move-down and next-request rules, and the ranking of the best failed request.
- No walked year, in any spike, had its answer on a jump cent or on an exhaustion point. Only forced tests did.
- The VBA walk has run on the Texas slice only. Hand-written VBA schedules for state tax and the Marketplace credit are unproven.
- The CI image, Windows, 32-bit Excel and Linux have not been tried. Windows waits for the trial after release.
- Which base-plan fields are free of the host's math library has not been listed. Only those fields of the shipped values can be compared exactly on Linux.
- How Excel writes and parses 17-digit text has not been measured. A value Excel saves on the owner's Mac may not match a LibreOffice-built file bit for bit.
- Undo after a macro write was observed in Excel for Mac with the typed edit and the macro write on different sheets. The same-sheet case and Windows Excel were not tested.
- The 30 s budget has no test, and no jump-heavy plan has been timed in VBA.
- The saved v1.7.0 workbook's Oregon table still prices the Legislative Revenue Office figures. Since unit OR-1 the table the source writes and the Python engine price the Department of Revenue figures; the two table differences close when the release rebuilds the workbook. A third is open as well: the saved workbook prices the joint chart's second base tax at 432.25, and the chart prints 432. Since unit OR-2 the source table and the Python engine price 432 (row 407); the difference closes with the same rebuild.
- Much of the engine was not ported in the spikes: state tax, Marketplace credit, stresses, policy indexing and path construction. [The full list is below](#not-yet-proven).

## Owner decisions

These are settled. Later units do not reopen them.

| ID | Decision | Decided |
| --- | --- | --- |
| A2 | Annual withdrawals are calculated directly by interval. Only documented, bounded exceptions use refinement. The winner is fully repriced before posting. | Earlier on December 15, 2026 |
| A7 | A VBA engine in the workbook computes the base plan, market trials and conversion comparison. A VBA port of the annual calculation is accepted. | Earlier |
| A12 | The workbook requires macros. Macro-free use is not a requirement. | Earlier |
| A13 | Two implementations: VBA and Python. No full formula model and no single-year formula verifier sheet. | Earlier |
| A14 | Explanation is provided by documentation and code comments, not by an explanation sheet. | Earlier |
| A8 | Discretionary withdrawal requests are whole dollars, plus exact exhaustion points and cutoff edges. Ledger arithmetic keeps full precision. | December 15, 2026 |
| A8, follow-up | A paying window that lies between two whole dollars and touches no cutoff holds no legal request. The year is unfunded. | Accepted December 15, 2026 |
| A8, cent grid | At a tax jump, the legal cutoff-edge amounts are whole cents of the total draw, not of the discretionary request. | December 15, 2026, after S8 |
| A8, paying | Paying means the full quote's cash margin is at least `-1e-9`: the double literal `1e-9`, inclusive. Each margin from `-1e-9` up to but not including zero is counted in the run. There is no other tolerance on paying. | December 15, 2026, after S8 |
| A10 | The shipped workbook holds example values written by the Python engine. Mac qualification proves that the VBA engine reproduces them. | December 15, 2026 |
| A10, host | The shipped example values are written on the owner's Mac. | December 15, 2026, after the review |
| A10, scope | The shipped example values cover the base plan only. Market results stay empty, so release rule R1 is unchanged. | December 15, 2026, after the review |
| A11 | The base plan recalculates from a Calculate button. A banner marks stale results. | December 15, 2026 |
| D2 | No interim errata for v1.7.0. Plan unit B-6 is dropped. | December 15, 2026 |
| A6, time budget | 1,000 pairs plus the stresses run in 30 seconds or less in Excel for Mac. The plan's value was 120 seconds. The time is measured again once state tax and the stresses are in the engine. | December 15, 2026, after the review |
| CI, nightly run | A scheduled nightly full-parity run is approved, on the integration branch only. | December 15, 2026, after the review |
| Windows | No Windows machine is available for testing. A trial participant will test v1.8 on Windows when it is released. The documentation says that Excel for Mac is the tested platform and that Windows is untested until that trial. | December 15, 2026, after the review |
| Integration branch | The branch `integration/1.8.0` is not renamed. | December 15, 2026 |
| Money-input cap | Both engines refuse any money input above 1e12 dollars in size, or not a number, with one named status, `InputAboveCap`. Exactly 1e12 is admitted. No plan in any population may move. The Python side reads it in `tools/risk_engine/money_cap.py`; the VBA side lands with K-4. | December 16, 2026, round 3 |

The decisions made after S8 are decided but not yet proven. S8's walk and its enumerator both put jump cents on the discretionary request, and both required a margin of exactly zero or more. Neither new rule has been run against enumeration. [Both are listed as gaps](#not-yet-proven).

**A9 is not decided yet.** Under the plan's rule for A9, the VBA engine is checked in CI in headless LibreOffice if spike S3 passes. S3 passed on LibreOffice 26.8.3 on macOS. CI runs a different LibreOffice on a different system. A9 therefore stands as "follows from S3, to be confirmed on the CI image". [The section on checking the VBA engine](#how-the-vba-engine-is-checked-decision-a9) says how it is confirmed and what replaces it if it fails.

**A10 is settled on both points that were open.** The owner's Mac writes the shipped values, and they cover the base plan only. [The parity contract](#parity-contract) says what this means for CI on Linux. [The run states](#run-states-and-invariants) say what ships as `current`.

**The time budget is the owner's.** The lead proposed to drop the plan's target of a median of 8 quotes or fewer and to budget by time. The owner then set the time budget at 30 seconds. The owner's decision names a time and no quote count. Quote counts stay in this record as evidence. [See the budgets](#revised-budgets).

**The nightly run is built and waits for `main`.** Its workflow has the schedule trigger, but GitHub starts a schedule only from the default branch's copy of the file. The lead ruled on December 17, 2026 that it ships with the release merge. [See what CI needs](#what-ci-needs-that-it-does-not-have).

Three rule decisions were made the same day. They belong to later fix units and are listed here only so they are on record: audit item C1 is settled as "shortfall" (the spike notes say no more than that), a Social Security claim age below 62 is rejected, and the benefit cell shows cash received.

Three inputs to later units were settled the same day, after the review. Each is recorded with the unit that needs it.

| Settled input | Needed by |
| --- | --- |
| The HSA contribution limit is an input. Its default is self-only coverage for a single filer and family coverage for a joint filer. | Plan units H4-1 to H4-5 (contribution limits) |
| The Medicare surcharge target assumes both the Part B and the Part D surcharge. | Plan unit H5 (Medicare surcharge) |
| Oregon's 2026 standard deduction and exemption credit use the Department of Revenue figures, 5,800 and 260 dollars. The Legislative Revenue Office's figures, 5,820 and 263, are not used. | The Oregon law table and its fixtures |

These settle the HSA and Medicare questions that an earlier revision of this record listed as open with the owner.

### Oregon indexing basis (unit OR-1)

On 2026-12-17 the owner set how the Department of Revenue figures are carried forward. The planner prices
every indexed Oregon amount from the Department of Revenue's estimated 2026 figure (OR-ESTIMATE 2026 p.3), not
from the statutory base amounts at an assumed CPI:

- The anchors are the deductions 2,900 Single and 5,800 Joint, the exemption credit 260, the Single chart floors
  4,550 and 11,400 (125,000 is not indexed), and the federal-tax subtraction caps 8,750, 7,000, 5,250, 3,500,
  1,750 and 0. Each later year's amount is the anchor times the plan's tax index.
- Deductions round down to 5 dollars, floors and caps down to 50, and the credit to the nearest dollar with a
  half rounding up. ORS 316.085(3)(b) names no tie rule; half up is the planner's choice. Floors never fall
  below 2026 and stop at 125,000 a filer.
- A guard of 1e-9 dollars is added before each rounding, so a typed rate gives the amount its decimal value
  means: 5,800 x 1.025 is 5,944.999999999999 in binary, and the guard makes it 5,945. With the guard, every
  amount for every typed rate from 0.00% to 10.00% in steps of 0.01% and every year to 2105 equals the exact
  decimal amount (790,790 amounts, `tests/test_oregon_dor_basis.py`).
- Drift from the statute is a named planning assumption: the statute indexes from its own base years by the
  CPI, so a future Department of Revenue figure may differ from the anchor times the plan's index. With H the
  year's tax index, the drift is bounded:
  - deduction: the Department's unrounded figure lies in [5,800, 5,805) Joint and [2,900, 2,905) Single, so
    the planner's deduction is low by under 5 x H (2.5 x H Single), and the tax is high by under 0.495 x H;
  - floors: the unrounded floors are 4,566.52 and 11,416.31, so the planner's floors are low by under
    16.53 x H + 50, and the tax is high by under 0.02 x (16.53 x H + 50) per floor per filer;
  - caps: the unrounded caps are 8,765.22 down to 1,753.04, so the caps are low by under 15.22 x H + 50
    (3.05 x H + 50 for the 1,750 cap), and the tax is high by under 0.099 x that when the cap binds;
  - credit: the Department's unrounded credit lies in [259.5, 260.5), so the credit is off by under 0.5 x H
    per filer, either way.

This supersedes the A8 example requests of 722 and 53 dollars: on this basis they are 733 and 64.

### Oregon chart bases (unit OR-2)

The Department of Revenue prints its rate charts with whole-dollar bases. Since unit OR-2 the planner does the
same: each band's tax on the year's floors is rounded to the nearest dollar, a half up after the 1e-9 guard, and
the base at a floor is the base below it plus that band's rounded tax. In 2026 this gives 216 / 678 / 10,618
Single and 432 / 1,357 / 21,237 Joint, the printed OR-ESTIMATE 2026 bases. The tax then steps at a floor by the
rounding of the band below it (at most half a dollar a band), and the band below owns the floor (the chart's "not
over"). `oregon_shared_quote.chart_bases` holds the rule; table row 407, "Chart band taxes rounded to the dollar on
the indexed floors", switches it on in the workbook for Oregon only.

The rule was read off the Department's own charts (step V0; sources in `tests/reference/law_verification.json`
rows 35 to 38, held by `tests/test_oregon_dor_chart.py`). It reproduces 20 of the 26 figures printed on the
OR-ESTIMATE 2024 and 2026 charts and the 2024 and 2025 OR-40 rate charts. No single rule fits all six charts, so
by the lead's ruling of 2026-12-17 it is the closest-fitting rule, kept as a named planning assumption. Its misfit
is counted and named: the six bases of the OR-ESTIMATE 2025 charts, which are printed to the nearest ten dollars
on estimated floors (11,050 and 22,100; the final floors are 11,100 and 22,200). The rule's bases on those floors
round to the printed tens. Rounding the exact cumulative tax once misses more: 18 figures half up, 15 half down,
16 half even.

Two named approximations of the return remain:

- Form OR-40 prices taxable income under 50,000 from tax tables in bands of 100 dollars: the chart at the band's
  midpoint, rounded to the dollar (every entry of the 2024 and 2025 tables, both columns, 502 rows each; printed
  by the V0 command in `tests/oregon_chart_v0.py`). The planner prices every income from the chart, so its tax
  differs from the table by at most half a band times the rate plus half a dollar, 50 x 8.75% + 0.50 = 4.875
  dollars.
- Form OR-40 restarts the 8.75% band at 50,000 with a whole-dollar tax there (4,073 Single in 2024). The planner
  reads the band from its floor, so above 50,000 its tax differs by that one rounding, at most 0.50 (the printed tax
  less the planner's: 2024 -0.375 Single and +0.25 Joint, 2025 +0.25 and +0.50; `tests/test_oregon_dor_chart.py`).

## What changes for users

This section lists what a user of v1.7.0 will see change, and why. Decision D2 means there is no errata for v1.7.0, so these changes first appear in v1.8.0.

### Differences from v1.7.0

| Change | Direction | What was measured |
| --- | --- | --- |
| Oregon years near the exemption-credit cutoff | Unfunded becomes funded | Audit case edge/oregon: the first shortfall age moves from 66 to none, in the base plan and in all 30 market paths. The base plan's real ending balance moves from 0 to 696.99. Market real ending balances rise by 415.73 to 1,223.71 dollars. Audit case other/oregon: the first shortfall age moves from 66 to 67, in the base plan and in all 30 market paths. Its ending balances stay at 0. |
| Years that v1.7.0 funded with a gap of a fraction of a cent | Funded becomes unfunded | v1.7.0 reports "Funded" on its grid path when the margin is above about minus one cent (`tools/risk_engine/funding.py:380`). Under this record such a year is unfunded unless the margin is at least `-1e-9`. In S8, 83 forced tests had a margin of about −0.004. No walked year did. |
| A conversion in a year whose conversion pass cannot pay | The conversion is dropped for that year | [The retry rule](#conversion-passes) is the v1.7 rule, but "cannot pay" is now stricter. A between-dollar paying window, or a gap of 0.004 dollars, fails the conversion pass. No walked year showed this. |
| Whole-dollar requests | Draws round up to the next dollar | Texas Example: the base plan's real ending balance moves from 1,957,047.44 to 1,957,047.35. Market real ending balances shift by −1.65 to +0.17 dollars. Success counts and failure ages do not change. In the S8 scenarios, the shift in a market path's real ending balance from rounding alone was within about 5 dollars. |

Success counts and failure ages under whole-dollar requests were measured on 1,000 pairs for the Texas Example only. The S8 scenarios ran 30 market paths each, under fixed spending, and showed no verdict change other than the Oregon cases above.

The Oregon figures in this table were measured on v1.7.0's Oregon amounts, the Legislative Revenue Office figures. The owner has since chosen the Department of Revenue figures, and the senior-deduction fix (audit item M1) moves the same years. The direction of the change stands. The amounts are not the v1.8.0 values. [The two bases are set out below](#where-v170-is-wrong).

### A year that is unfunded by less than a dollar

A year can be unfunded although a draw between two whole dollars would have paid it. This is the accepted consequence of whole-dollar requests.

- The year's status is `Unfunded`.
- The shortfall is shown. It is the gap at the best failed request, and it can be less than a dollar.
- The year counts toward the first-shortfall age.
- In a market trial, the year fails the trial.

### What the engine must report

The walk knows each piece's paying range in closed form. It can therefore tell when a paying range held no legal request.

- The engine counts every year in which a paying window held no legal request, in each pass. It names each such year in `Funding_Detail` and gives the count in the run summary.
- The engine counts every margin from `-1e-9` up to zero that counted as paying.
- The engine counts every year in which the no-conversion pass posted after the conversion pass failed.

None of these counts may be hidden or merged into another figure.

## Layers

| Layer | Sheets or code | What it holds | Who writes it |
| --- | --- | --- | --- |
| Entry | `Plan Inputs`, `Inputs`, `Asset_Allocation`, `Risk_Settings`, `Income_Targeting` settings | Household entries, validation, scenario resolution | The user. Validation and resolution stay as formulas. |
| Law | `Tax_Tables` | Published rates, thresholds, limits and indexing rules, each with its source, effective year and a published or projected label | Maintainers. Data only. |
| Engine | VBA modules in the workbook | Facts, policy indexing, tax quote, funding, settlement, market paths, run control | Code. It holds the method and never a rate or threshold. |
| Ledgers | `Projection`, `Cash_Flow`, `Healthcare`, `Roth_Access`, `Checks`, `Year_Policy`, `Funding_Detail`, `Conversion Detail`, `Risk_Data`, `Funding_Path_Data`, `Path_Ledger` | Values only | The engine, once per completed run |
| Reports | `Summary`, `Annual Detail`, `Risk Results`, charts, the PDF | Formulas and charts that read ledger values | Unchanged where the ledger field survives |
| Check | `tools/risk_engine` (Python) | The same calculation from the same raw inputs | CI and Mac qualification |

- Ledger columns keep their v1.7 meaning wherever the field survives. Old and new results can then be compared field by field.
- `Year_Policy` records the indexed policy amounts the engine used in each base-plan year. The engine indexes policy itself, because each market path carries its own inflation.
- `Funding_Detail` replaces `Funding_Calc`. It holds one row per year: method, the conversion pass that posted, intervals walked, binding rule, the chosen total draw, the chosen discretionary request, the legal request below it, margin, best failed margin, status, and a flag when a paying window held no legal request.
- `Path_Ledger` shows one market path on request. The base ledgers always hold the base plan.
- Removed at cutover: `Funding_Calc`, `Trial_Funding_Calc`, `Targeting_Calc`, the six other `Trial_*` sheets, `Random_Numbers`, and the generators that write them.
- The plan expected about 25 sheets and asked CP1 to confirm the count. The spikes did not build the workbook, so the count is not confirmed.

## Engine modules

VBA and Python each have these modules, with the same step names, so the two can be read side by side. Each is written by hand. Neither is generated from the other.

| Module | Responsibility | Runs in | What the spikes covered |
| --- | --- | --- | --- |
| Inputs | Read resolved inputs and law tables into typed arrays. Compute the fingerprint. | The sheet read is Excel only. The typed loader is shared. | A loader from an exact-number file and from one `Range.Value2` block. No fingerprint. |
| Facts | Per year and path: status, wages, lawful saving, benefits, spending, health costs, Roth access, forced distributions, opening tax payable. Nothing that depends on this year's draw. | Shared | Static per-year facts were imported from Python. Facts that depend on account state (Medicare surcharge tier, reduced Roth limit, Roth access) were ported. |
| Policy | Index published law to the year under the path's inflation, with the table's rounding rule. | Shared | Not ported. Indexed federal policy per year was imported from Python. |
| Quote | Price one transaction: income measures, federal tax, payroll, premium credit, state tax, cash margin. Return the value, the slope and the distance to the next rule change. | Shared | In VBA: federal tax for a state with no income tax, with no Marketplace credit and no state tax. In Python, S8 walked the real quote with state tax and the Marketplace credit. |
| Funding | Choose the withdrawal by the interval walk. | Shared | The walk for the Texas slice, in VBA and Python (S6). The walk with jumps, quadratic pieces and cent edges, in Python only (S8). |
| Settle | Post the chosen transaction, update balances, basis and payables, run the identities. | Shared | Ported for the slice. |
| Paths | Generate market paths with the existing generator and seeds. Apply stresses and the spending guardrail. | Shared | Generator ported (S4). Guardrail ported, and run on the Texas Example only. Return paths were imported. Stresses not ported. |
| Runner | Orchestrate base plan, trials and conversion comparison. Own the run states, cancellation and Excel settings. | Excel only | Not built in the spikes. [The skeleton](#the-engine-skeleton) now holds its run control over a stub kernel. |
| Writer | Write ledgers and results. | Excel only | One-assignment write of a 60-year ledger in a small spike workbook (S7). The skeleton now holds the all-or-nothing write. |

"Shared" modules are the kernel. The same source text runs in Excel and in headless LibreOffice, and CI runs it. "Excel only" code touches sheets, events or Excel settings. CI runs its control flow in headless LibreOffice on a fixture workbook, through the [run-state cases](#the-run-state-cases). What only Excel does is tested by an Excel for Mac run alone. [The list is below](#what-libreoffice-cannot-show).

The plan's ten design rules (its section 3.1) stand. The ones later reviews lean on most:

1. No financial formula in a cell. Simple sums and identity checks over values are allowed.
2. Law is data in `Tax_Tables`. Both engines read it there.
3. Each rule that depends on the draw is declared once as a schedule.
4. One direction per year: inputs, path and prior close, then facts and policy, then the withdrawal, the full quote, settlement and the next opening. The quote is a pure function. The winning transaction is posted once.
5. The kernel does not touch the worksheet. The runner reads once, the kernel computes on arrays, the writer writes once per sheet.
6. Results are all or nothing. Each result carries the fingerprint of the inputs, law version and engine version that produced it.

### Packaging and hosts

The packaging tools were built for one VBA module. The engine needs several. This is work the plan's skeleton unit (K-1) must include.

What exists today:

- `tools/package_macro.py` adds exactly one module, `MarketRiskRunner`.
- Its check `_audit_modules` rejects any other module, any form, and any code in a workbook or worksheet module.
- The module source is read as ASCII. The embedded text is compared with its source line by line. The runner source is patched as text for each workbook variant.
- `tools/vba_declarations.py` checks declarations with a tokenizer and normalises the casing that Excel rewrites (`desktop_vba`).

What follows for the engine:

- **No sheet or workbook code.** There is no `Worksheet_Change` handler and no `Workbook_Open` handler. Calculate is a button assigned to a macro in a standard module. The stale banner is a formula.
- **ASCII only,** including header comments.
- **A multi-module design is needed** for the packager, the verifier and the casing normaliser: a list of expected modules, each compared with its own source.
- **Shared and Excel-only modules are separate files.** The kernel modules hold no sheet access, so the same files install in LibreOffice. The Runner, the Writer and the sheet read live in Excel-only modules.
- **The CI harness is not packaged.** Its entry points exist only in CI.

None of this was built in the spikes. The tooling was built afterwards, and then the six engine modules as a skeleton:

- `tools/vba_modules.py` lists the engine modules and the harness modules, each with its file and where it may run: six skeleton modules and three harness modules at first, and since K-3 the facts modules `EngineFactFields` (the generated constants), `EnginePlan`, `EngineFacts` and `EnginePolicy` and the harness module `ParityFacts` too: ten engine modules and four harness modules. Every listed module has a source file, and none is marked as not written. Two harness modules, `ParityLoader` and `ParityFacts`, name the engine's kernel modules and are installed only beside them. The other two compile and run without the engine.
- `tools/package_macro.py` packages the engine list beside the runner when its caller passes `engine=True`, and `verify_project` then requires each module to equal its own source and to pass the port-rule lint. The default is unchanged: the runner alone. The flag is never read from the workbook, so a workbook that carries an engine module fails the default audit.
- The lint refuses a public name that two modules declare and an identifier spelled with two casings, since Excel keeps one casing per project. The old runner's five casing findings are counted and left out. Any other finding in the old runner is refused.
- The packaging tests use two sample modules. The skeleton tests package the six engine modules beside the runner into a fixture workbook (`tests/engine_fixture_workbook.py`). The product workbook holds no engine module, and `test_engine_skeleton` fails if one appears there. Excel for Mac opened and ran an earlier commit's fixture workbook. [The skeleton results say what has run](#skeleton-results).

## Run states and invariants

The base result and the market batch each have their own state.

| State | Meaning | Shown to the user |
| --- | --- | --- |
| `none` | No result has been written | "Calculate the plan" |
| `current` | The stored fingerprint equals the live fingerprint | Figures |
| `stale` | An input, law table or engine version changed since the result was written | Banner: "Results are out of date. Calculate." Figures are marked. |
| `running` | The engine is computing in memory | Progress in the status bar. The sheets still hold the prior result. |
| `failed` or `cancelled` | The run stopped before the write began | The prior result and its state are unchanged. A message says what happened. |
| Macros disabled | No engine code can run | The stored figures and the formula banner still work. Calculate does nothing. A fixed note beside the button says that Calculate needs macros, because no code can run to say so. |

Invariants. Each gets an end-state test written before the code.

1. A run that fails or is cancelled before the write begins changes no cell: no ledger cell, no status cell and no stored fingerprint.
2. The write is never left half done and shown as current. See [the write](#the-write-is-not-atomic).
3. `current` requires a stored fingerprint that matches the live inputs. The live inputs are the inputs as the sheet reader loads them: a number, a text, a logical value and a blank cell are four kinds of input, and two cells that read the same but are of different kinds are different inputs. The fingerprint therefore marks the kind of every driving input ([the context marks each kind of cell](#the-context-marks-each-kind-of-cell)). A completed engine run sets it. The release build may also set it for the shipped example values, and only for the base result: the values are written by the Python engine on the owner's Mac (decision A10). The shipped market batch is `none`. Nothing else can set `current`.
4. The market batch is `current` only if the base result is `current` with the same fingerprint.
5. Every year posts exactly one transaction. Opening balance plus flows equals closing balance and basis, for every account and owner.
6. If any required market path ends `Needs review`, the batch is incomplete. It is not counted as a failure, it is not dropped from the denominator, and it does not replace a prior valid batch.
7. Viewing a path writes only to `Path_Ledger`.
8. One run at a time. A request made while a run is in progress is refused as busy, and the running run finishes as it was requested. This rule was added with the skeleton: the table above names the `running` state, and the Runner needed a rule for a second request.

The spikes did not build or test the run states. The skeleton below builds them over a stub kernel and tests them on a fixture workbook.

### The engine skeleton

Six modules in `tools/vba/engine/`. They are packaged only into a fixture workbook that the tests build, never into the product workbook.

| Module | Runs in | What it holds |
| --- | --- | --- |
| `EngineTypes` | Kernel | Constants only: the engine version, the run kinds, the outcomes, the fault stages and the ledger order. |
| `EngineInputs` | Kernel | The typed input store. Each cell is a blank, a number, a text or a flag, and reading a cell as another type is an error. |
| `EngineKernel` | Kernel | A stub, marked as one. It holds no financial rule. Every value it returns is a whole number built from the loaded inputs, so a test knows every cell in advance. |
| `EngineSheetRead` | Excel only | Reads each named input block with one `Range.Value2` into the typed store. |
| `EngineRunner` | Excel only | The buttons (`CalculatePlan`, `CalculateMarket`, `ViewPath`, `CancelCalculate`), the claim of a request, cancel between market paths, the freshness check before the write, and Excel's settings saved and restored on every exit. |
| `EngineWriter` | Excel only | The only code that assigns a cell or names a stored context. It holds [the all-or-nothing write](#the-write-is-not-atomic) and sheet protection. |

The fixture workbook (`tests/engine_fixture_workbook.py`) has the parts those modules touch and nothing else: `Engine_Inputs`, `Engine_State` (the engine version, the live context, two stored contexts, two status formulas and the banner) and the eleven value-only ledger sheets. The live context joins one segment for each driving input, and [each segment marks the kind of its cell](#the-context-marks-each-kind-of-cell). Every sheet is protected. All its data is fictional. Two variants are faulty on purpose, each for one case: one whose status formula never shows `current`, and one with a formula inside a result range.

**The test seam.** `EngineTest_Run` runs with a fault at one stage and shows no dialog. Only it may pass a fault to the run, and no code calls it. The lint checks both, also through a module-qualified call, a one-line `If` and a name built at run time. The stages:

| Stage | What it does |
| --- | --- |
| `READ` | The run stops after the inputs were read. |
| `COMPUTE` | One path stops with an error. The base plan is path 0. |
| `CANCEL` | Cancel is requested before one path. |
| `REVIEW` | One path returns `Needs review`. |
| `WRITE` | The write stops after a number of sheets, and the prior results are restored. |
| `RESTORE` | The write stops, and the restore fails too. |
| `BUSY` | A second request arrives while the run is in progress. It must be refused as busy, and the run goes on. This is how invariant 8 is tested, because no driver clicks a button during a run. |
| `ABANDON` | The write stops and nothing is put back, as when Excel itself stops part way through a write. Only the emptied stored context then tells a half-written result from a current one. |

**The restore reads back.** After a failed write the Writer puts the prior values back, then the prior context, and then reads every cell. It says "restored" only when each cell holds what it held. A cell that was blank is cleared first, because a host may ignore an empty value in an assignment. This closed a defect the new cases found: a failed write over blank prior results had reported a restore that had not happened.

### The run-state cases

`tests/engine_state_cases.py` holds 18 cases. Each is a list of steps on a fresh copy of the fixture workbook and a check of what the steps left behind: the outcome and message of every run, and every cell and the protection of every sheet in every saved copy. Every case saves a copy before its first run. Each later copy is compared whole with an earlier one: every cell of every sheet except the cells the steps between them were meant to change, which the case lists by name, and each sheet's protection. What a listed cell must hold is checked beside it: a ledger cell against the stub's value, a state cell and the report total against the state, a typed input against its value, its kind and its context segment. The checker fails a case that saves a copy it does not compare this way. Two drivers perform the same cases: `tests/engine_state_calc.py` in headless LibreOffice on every pull request, and `tests/engine_state_mac.py` in Excel for Mac when a person runs it.

| Case | Invariant | What must hold |
| --- | --- | --- |
| `base-success` | 3 | The Calculate button's macro writes the eight base ledgers and the base result shows `current`. Nothing else changes. |
| `edit-turns-stale` | 3 | An edited input turns the result `stale` and shows the banner. A new run makes it `current`. |
| `logical-value-replaced-by-its-text-turns-stale` | 3 | The logical value `TRUE` in an input is replaced by the text `TRUE`. The cell reads the same, the result turns `stale`, and a new run gives the result for the text. |
| `market-success` | 3 and 4 | The market button's macro writes the two market ledgers, and the batch shows `current` under a `current` base. |
| `market-needs-current-base` | 4 | A market run with no base result is refused and changes no cell. |
| `base-rerun-leaves-market-stale` | 4 | After an edit and a new base run, the base is `current` and the old batch is `stale`. |
| `base-stops-before-write` | 1 | A stop after the read, an error in the base plan and a cancel each change no cell. |
| `market-stops-before-write` | 1 and 6 | A market run under a stale base, a stop after the read, an error on a path, a cancel and a path that needs review each leave the prior batch as it was. |
| `review-from-none` | 6 | With no prior batch, a path that needs review ends the run `incomplete` and the batch stays `none`. |
| `input-changes-during-run` | 1 and 3 | An input that changes while the run computes stops the run at its own freshness check, before the write. |
| `formula-in-a-result-range-is-refused` | 1 | The Writer refuses a result range that holds a formula before it changes anything. |
| `written-result-must-show-current` | 2 and 3 | When the workbook's own status formula does not show the written result as `current`, the write fails and the prior results are restored. |
| `write-fails-and-restores` | 2 | The write stops after 0, 1, half, all but one and all of the base sheets, and after 0, 1 and 2 market sheets. Each time every cell is back. |
| `restore-brings-back-blank-cells` | 2 | A failed write over no result, and a failed larger batch over a smaller one, leave the blank cells blank again. |
| `restore-fails-too` | 2 | When the restore fails as well, the stored context is empty and the result is not `current`. |
| `stopped-write-is-not-current` | 2 | A write that stops with nothing put back is not `current`, at the first sheet and at the last. |
| `second-request-is-busy` | 8 | A second request during a base run and during a market run is refused as busy. Each run finishes as requested. |
| `view-writes-only-the-path-ledger` | 7 | A path view changes only `Path_Ledger`, is refused without a batch, and a failed view never marks the batch. |

No case tests invariant 5: it belongs to the kernel, and a red test holds it until the kernel exists.

**The checker is shown to fail.** A case passes only when `judge` finds nothing wrong, so `test_engine_skeleton` feeds `judge` evidence written out by hand, with no host: once right, and once wrong for each thing it checks (an outcome, a message, protection, a status, the banner, a stored context, a cell, a typed input of the wrong kind, a wrong context segment, the report total, an outcome no check read, a missing copy, a copy no check compares whole). For every one of the 73 copies the 18 cases save, a cell changed on any of five sheets and a changed protection setting each fail the case, in that copy alone and in that copy and every later one.

**What no case shows.** 16 items, named in `UNTESTED` in `tests/engine_state_cases.py`, counted by a test and carried in the Mac receipt:

1. `cancel-by-a-click`: cancel and a second request reach the Runner only through the test seam. A real click during a run is not driven.
2. `excel-stops-mid-write`: the `ABANDON` stage stands in for Excel stopping a write. Excel is not killed.
3. `only-the-writer-sets-current`: held by a scan of the sources and by the cases that stop before the write.
4. `fault-only-from-the-test-entry`: a scan only, by the lint and the skeleton test.
5. `stub-holds-no-rule`: a scan only. The kernel is marked as a stub and its public names are pinned.
6. `a-clear-that-fails`: no case makes `ClearContents` fail, so that message is never produced.
7. `a-restore-that-silently-fails`: the Writer reads the restored cells back, but no case makes a host leave a cell unrestored without an error.
8. `protection-or-settings-not-restored`: no case makes `Protect` or an Excel setting fail to restore.
9. `detail-unreadable-in-excel`: no case makes Excel fail to read a sheet's detailed protection settings.
10. `write-to-a-protected-sheet`: LibreOffice lets a macro write to a protected sheet, so only the Excel run shows that the Writer must unprotect.
11. `excel-settings-in-libreoffice`: Excel's settings are compared before and after every run in Excel only. The cursor is not read at all.
12. `path-ledger-has-no-state`: see the open point below.
13. `two-runners-in-one-workbook`: the old runner has its own running flag, so it and the engine could nest. No case runs both.
14. `numbers-past-fifteen-digits`: the context holds 15 significant digits of a number. See the open point below.
15. `cell-kinds-in-excel`: only the logical value replaced by its text runs in Excel. The other kinds are compared with the reader in LibreOffice only.
16. `negative-zero`: LibreOffice shows negative zero in the context and its reader loads it as zero. What Excel shows and reads for it is not measured.

**Open: `Path_Ledger` has no state of its own.** A path view has no stored context. After a new batch, `Path_Ledger` still shows the path of the old batch, and nothing marks it. Whether it gets a state, is cleared by a new batch or is marked another way is a decision for the cutover unit (K-6). The same unit decides how the old runner and the engine share one workbook.

### The context marks each kind of cell

The sheet reader loads each input cell as one of four kinds (`ENGINE_CELL_BLANK`, `ENGINE_CELL_NUMBER`, `ENGINE_CELL_TEXT`, `ENGINE_CELL_FLAG`), by the type `Range.Value2` returns. A calculation error is refused. The kernel can give a different result for each kind: the stub adds one for a true flag and nothing for a text. So the context must change when a cell changes its kind, even when the cell reads the same.

A review found that the first context formula did not hold this. In Excel it gave the logical value `TRUE` and the text `TRUE` the same segment, so a result calculated for the flag still showed `current` after the flag was replaced by the text. It also gave a blank cell and an empty text one segment, and two texts in neighbouring cells could trade characters across the separator (`a|ta` then `a`, and `a` then `a|ta`). LibreOffice holds a logical value as a number, so there the flag shared its segment with the number one instead.

Each segment now starts with the marker of its kind, and the formula has one branch for each kind the reader loads:

| Kind | Worksheet test | Segment |
| --- | --- | --- |
| Blank | `ISBLANK` | `b` |
| Logical value | `ISLOGICAL` | `l1` or `l0` |
| Number | `ISNUMBER` | `n` and the number with 15 significant digits. A date is a number to the reader and to the formula. |
| Text | `ISTEXT` | `t`, the length of the text, a colon and the text. An empty text is `t0:`. |
| Calculation error | none of the four | The segment is an error, so the live context is an error, nothing shows `current`, and a run is refused. |

The logical test comes before the number test, because LibreOffice holds a logical value as a number. The length before a text means no text can pass for the end of its segment and the start of the next.

The engine's VBA builds no context of its own. It reads the live context that the formula built, compares it before and after the run, and stores it with the result. So the formula's branches and the reader's cases are the two things that must agree, and three tests hold them together:

- `test_engine_skeleton` reads the `ENGINE_CELL_*` constants, the cases of the reader's `LoadCell` and the formula in the fixture workbook. It fails when a kind has no branch, when two kinds share a marker, or when the formula in the workbook is not the one built from the branch list. It also checks, in a Python copy of the formula, that values that read the same as different kinds (`TRUE`, `FALSE`, `1`, `0`, `5` and nothing at all) never share a segment, alone or two cells in a row.
- `test_engine_state_calc` builds a workbook with a cell of every kind and compares, in LibreOffice, what the reader loads with what the workbook shows: each cell shows the marker of the kind it loads as, and the Python copy of the formula gives the same text.
- The case `logical-value-replaced-by-its-text-turns-stale` runs in both drivers. In Excel it is the only check of the markers. The Mac driver types the text as a user does, with an apostrophe first (`'TRUE`), because Excel reads a bare `TRUE` as the logical value. The case reads the saved cell back and fails unless it holds the text `TRUE` and the segment `t4:TRUE|`.

**For the cutover unit (K-6).** The product workbook's context formula must carry the same per-kind markers for every driving input the engine's reader loads, in the same order of tests, and a kind added to the reader needs a branch before it is used. The same three checks must run on the product workbook.

**Open: a number keeps 15 significant digits in the context.** Two numbers that differ only past the fifteenth digit share a segment, and the reader loads them as different numbers. Measured in LibreOffice: 62 and 61.99999999999999 give the same context, and the stub's result differs by one. A typed number has at most 15 digits in Excel, so this needs a formula in an input cell, as the case `input-changes-during-run` has. It is not fixed here, because no worksheet function shows the remaining digits in a way that was measured in both hosts. K-6 must close it or refuse an input that needs more than 15 digits.

**Open: negative zero.** LibreOffice shows negative zero in the context (`n-0.00000000000000E+00`) and its reader loads it as zero, so there the context tells apart two inputs the reader does not. That direction only turns a result `stale`. What Excel shows and reads for negative zero is not measured.

### The tests that stay red until the kernel exists

`test_engine_kernel_parity` holds four expected failures, and the test runner counts them:

- `test_red_until_the_kernel_base_plan_equals_python`
- `test_red_until_the_kernel_every_year_posts_one_transaction_and_balances_close`
- `test_red_until_the_kernel_a_path_that_cannot_post_returns_needs_review`
- `test_red_until_the_kernel_the_full_batch_equals_python`

They are red because the kernel is a stub and the harness refuses the modes `base`, `audit`, `paths` and `full` by name. Each test already holds the assertions it must pass, so a harness that only answers "done" stays red. Tests that need no LibreOffice show that those assertions pass only for the right files. A red test that starts to pass fails the run, so the marker cannot outlive the stub. A run that does not finish (a timeout, or no `soffice`) is never the expected failure. Plan unit K-5 builds the kernel and removes the markers.

The files each mode must write are provisional. K-5 must confirm them, and the path export of CP2 fixes the path files:

| Mode | What the harness must write |
| --- | --- |
| `base` | `actual_base.txt`, the base plan's ledger in the ledger transport. It must equal `expected_base.txt` bit for bit, over the plan's years times the fields of `parity_fields.FIELDS`. |
| `audit` | `audit.txt`, as `name count` lines: `years`, `transactions` (one a year), `balances_checked` (at least one a year) and `balances_open` (none). This is invariant 5. |
| `paths` | `paths.txt`, one `path <n> <outcome>` line per path. The path the manifest names as unable to post ends `review`, and every other path ends `posted`. This is the kernel part of invariant 6. |
| `full` | `batch.txt` saying `pairs 1000`, and `actual_full.txt` equal to `expected_full.txt` bit for bit. |

### Reuse the banner that ships today

The workbook already has a stale banner made of formulas, for the market run:

- `Risk_Data!Z1` is a formula that returns the status. It compares the context saved at the last run, in `Risk_Data!Z8`, with the live context in `Market_Paths!BB3` (`tools/native_results.py:97-100`).
- `Market_Paths!BB3` joins every driving input into one text, each number written with 15 significant digits (`tools/native_capture.py:138-154`).
- Excel for Mac qualification already checks that a changed input turns the result stale (`tests/shared_state_mac.py`).

The engine reuses this mechanism for the base result and the market batch. It does not invent a second one. Two limits carry over and must be stated wherever the banner is documented:

- Two inputs that differ only beyond 15 significant digits give the same text.
- The text comes from Excel's `TEXT` function. Its decimal separator may follow the user's locale. A result saved under one locale may then show as stale under another. This was not tested.

### What changes from today's runner

Today's runner writes the status cell before and after a run. It sets `Risk_Data!Z6` to "running" when it starts, and to "cancelled" or "failed" when it stops (`tools/vba/RunMarketRisk.bas:108` and `:247`). It needs this because the sheets do the computing.

The v1.8 engine computes in memory. Under invariant 1 it writes nothing until the run has succeeded. So:

- No "running" status is written to a cell. Progress goes to the status bar.
- A failed or cancelled run leaves `Z6` and the stored context alone. The user is told by a message.
- The `Z1` formula's "running", "cancelled" and "failed" branches lose their purpose. Whether they are removed is settled in the Runner unit.

### The write is not atomic

The Writer assigns values to 11 ledger sheets, one after another. Excel has no transaction, so a failure can land between two sheets. The rule:

1. Keep the prior values of every range to be written in memory, with the prior fingerprint. Today's runner already does this for the market batch.
2. Clear the stored fingerprint first. From this moment the result cannot show as `current`.
3. Write the ledgers.
4. Write the new fingerprint last.
5. If any step from 2 to 4 fails, restore the prior values and then the prior fingerprint. If the restore itself fails, the fingerprint stays cleared and the result shows as not current.

Cancel is disabled from step 2 to step 4, as it is today. Before step 2, Cancel is seen only between paths, where the Runner yields to Excel. A cancel is never seen inside a path.

### Sheet protection

Calculation sheets are protected (`tools/workbook_protection.py`). Today's runner unprotects the sheets it writes and restores their protection on every exit. The Writer must do the same for every ledger sheet, on success and on failure.

### Shipped values and decision A10

Decision A10 says the shipped workbook holds example values written by the Python engine. No VBA run produced them. Invariant 3 therefore lets the release build set `current`, and only for values whose fingerprint matches the shipped inputs. Mac qualification then proves that a VBA run reproduces them.

The owner settled the two points that were open (December 15, 2026, after the review):

- **Base plan only.** The example values cover the base plan. The release still ships with empty market results (`tools/release_workbook.py` calls this R1). R1 is unchanged. The shipped base result is `current` and the shipped market state is `none`.
- **Written on the owner's Mac.** The Python engine writes the values there. [The parity contract](#parity-contract) says which comparisons this allows on other hosts.

One consequence was measured afterwards ([parity rule 8](#parity-contract)). A LibreOffice save keeps 15 significant digits. A workbook that Excel saves on the owner's Mac may hold 17: that is documented behaviour and was not measured. A shipped value will therefore match a LibreOffice-built file bit for bit only if it needs 15 or fewer digits. Whole dollars and cents do. Each engine compares against the number in the saved cell of the file it was given.

### Where each invariant can be tested

| Invariant | Tested in |
| --- | --- |
| 1, 2, 3, 4, 7, 8 and the write | The control flow in CI, in headless LibreOffice on the fixture workbook, on every pull request. Excel for Mac for what only Excel shows, and Excel for Mac stays the authority. [What LibreOffice does not show](#what-libreoffice-cannot-show). |
| 5 | Python, and VBA in CI. It belongs to the kernel. |
| 6 | The kernel part (a path returns `Needs review`) in Python and in CI, once the kernel exists: a red test holds it today. The batch part in CI on the fixture workbook and in Excel for Mac. |

## Recalculation trigger (decision A11)

The base plan recalculates when the user presses **Calculate**. Editing an input does not start a run. A banner shows that results are stale.

What spike S7 reported, in a small spike workbook holding the Texas Example, in Excel for Mac. All figures in this table were reported by the run; the output was not kept.

| Step | Time |
| --- | ---: |
| Read the inputs in one `Range.Value2` | 0.1 ms |
| Load them into the kernel's arrays | 0.5 ms |
| Run the audited base plan (60 years) | 8.5 ms |
| Write the ledger in one assignment and recalculate 5,880 dependent formulas | 7.6 ms |
| **Base plan, button to finished** | **about 17 ms** |

- A `Worksheet_Change` handler that ran the same calculation took the same time (reported by the run; output not kept). The engine will not use such a handler. [Packaging forbids sheet code](#packaging-and-hosts).
- A handler that only set a stale cell took under 0.1 ms (reported by the run; output not kept).
- This run used the S2 kernel, which still selects by bisection.
- The workbook was small. The write into the full workbook, with its real dependent formulas, was not timed.

**Undo after Calculate was observed in Excel for Mac 16.115.3.** The plan says that any VBA write clears Excel's undo history. On that Excel it did not. The test was done by hand on December 15, 2026, on a copy of the S7 spike workbook. It is recorded in the spike notes; no output file was kept.

- A value was typed into a cell on a scratch sheet. The Edit menu offered to undo that typing.
- The Calculate macro then ran twice: once started by an Apple event and once from Tools > Macro. It read the inputs and wrote the 60-year ledger on another sheet in one assignment.
- After each run, the Edit menu still offered to undo the typed edit. So the typed edit stayed undoable.
- Cmd+Z then removed the typed edit and left the ledger values in place. After that the Edit menu offered no further undo, and offered to redo the typing.
- So the macro's own writes were not undoable.

Two limits:

- The typed edit and the macro write were on different sheets. An edit on the sheet the macro writes was not tested.
- Windows Excel was not tested. Microsoft documents that running a macro clears the undo history there.

What follows for the engine. In Excel for Mac a user can undo an input edit after Calculate, and the ledger then holds results for the edit that was undone. The stale banner is a formula on the inputs, so it is designed to show this. That was not tested. A document may describe undo after Calculate for Excel for Mac only, with the two limits. It may make no claim for Windows until the [Windows trial](#the-windows-trial) reports.

An earlier attempt in S7 could not show the effect. A scripted edit never reaches the undo stack: `Application.Undo` returned error 1004 (reported by the run; output not kept).

The decision itself (A11) is unchanged: Calculate is a button, and a banner marks stale results.

**The banner is a formula.** Edits run no VBA at all. [The banner that ships today is reused](#reuse-the-banner-that-ships-today). The spike did not build or test a banner.

## Schedule format

A schedule declares one rule that depends on the draw. Every such rule is declared once, and both engines evaluate it the same way.

A schedule has:

| Part | Meaning |
| --- | --- |
| Measure | The income or account amount the rule reads, for example federal AGI |
| Knots | The values of the measure where the rule changes, in ascending order. Two equal knots are allowed and give a zero-width piece. |
| Pieces | One more than the knots. On each piece the rule is `a + b × measure`. |
| Jumps | A jump is a knot where the pieces on either side give values that differ by more than `1e-6`. A jump can go down or up. |
| Inclusive side | For each knot, whether the value exactly at the knot belongs to the piece on its left or on its right |

Evaluating a schedule at a draw returns three things:

1. the value at the draw itself,
2. the piece that starts just after the draw: a slope, or a quadratic where a registered rule makes it so,
3. the distance, in draw space, to the next rule change. "No further change" is a valid answer.

Rules for evaluation, as proven in the prototypes:

- A knot is mapped into draw space only on the piece the walk is standing on, where every upstream rule is linear. This is why the engine walks and does not sort every boundary up front.
- A product of two draw-dependent amounts may reach degree two. Anything higher has no registered method and returns `Needs review`. Spike S1 tested this with a cubic.
- Every `min` and `max` of two draw-dependent amounts registers its own switch point. A knot then cannot be left out by forgetting to list it. Spike S6 built the real federal quote this way.
- Account segments, conversion caps, Roth layers and exhaustion points are schedules in the draw too.

What S8 added, on real state and Marketplace quotes:

- **Check the left limit at every piece end.** The engine compares the value just after the end of a piece with the piece's own prediction. A difference above `1e-6` is either a jump or a missed rule change. The engine then takes the value just before the end. If that matches the prediction, the knot is a jump and its cents become legal requests. If it does not, a rule change was missed and the year returns `Needs review`.
- **Jumps go both ways.** Most jumps lower the margin. Two kinds raise it. Entry to the Marketplace credit at 100% of the poverty line raised the margin by 9,104 to 10,558 dollars in the base years of the Texas Marketplace scenario, and by 23,114 to 25,513 dollars in the Missouri one. Missouri's chart tax, rounded at each bracket floor, jumps by −0.43 to +0.87 dollars. A failing piece does not end the walk; a later piece may pay.
- **A quadratic piece needs both roots.** The requests that pay on a quadratic piece can form two separate ranges. S8 solved the Marketplace pieces in closed form with both roots. It needed no bisection.
- **Some cases stay outside the walk.** Owned brokerage and Missouri at-par are not walked. The engine sends them to `Needs review`. (Superseded in P-5: they are walked with the registered constant-tax shape; see [the walk as built](#the-walk-as-built-p-5).)

**"Just before" and "just after" have a fixed size.** A value just after a point is read `1e-6` dollars of draw beyond it. A value just before is read `1e-6` dollars of draw short of it. This is the probe offset. It is the value S8 used. If two rule changes lie closer together than the probe offset, the year returns `Needs review`. The probe offset is a [search tolerance](#search-tolerances).

The exact data layout is set in plan unit P-3. S1 used exact fractions and a node graph. S6 used plain floating-point procedures that the VBA text mirrors line by line. Both met this contract.

**Hand-written schedules in VBA are unproven for most rules.** In S6 the Python quote with slope and distance (the "local quote") was written by hand for the federal slice, and the VBA text mirrored it. In S8 it was not written by hand. It was a trace of the real Python quote: the engine's own code ran on numbers that carry a value, a slope and a curvature, and every comparison recorded where it would next change. Three rules needed a hand-written hook even so: the California exemption-credit steps, Missouri's whole-percent owner share on a combined return, and the type checks in the Kansas and Missouri validators. VBA cannot trace. Its schedules for state tax, the Marketplace credit and conversions must be written by hand, and none has been. S8 shows which knots exist and that a walk over them is right. It does not show that a hand-written schedule lists them all. The midpoint probe is the check for that.

## Legal requests and the selection rule

Amounts are nominal dollars of the modeled year.

### The priced coordinate

The quote is priced on the **total draw**, written `d`. `M` is the year's mandatory amount, a required distribution for example. `C` is the discretionary capacity. The total draw runs from `M` to `M + C`.

Each engine computes amounts with these floating-point formulas and no others:

| Amount | Formula |
| --- | --- |
| Zero discretionary | `d = M` |
| Whole-dollar candidate | `d = n`, a whole number of dollars above `M` and at most `M + C` (owner ruling of December 16, 2026, round 3: whole dollars of the total draw; the earlier rule was `d = M + n`) |
| Cutoff edge | `d = k / 100`, for a whole number `k`. It is computed directly. It is never computed as `M` plus a discretionary amount. |
| Exhaustion point | The account amount as the engine computes it. It may carry cents. |
| Discretionary request, for reporting only | `d - M` |

- An edge must lie above `M` and at or below `M + C`. An edge outside that range is dropped.
- `Funding_Detail` records both the total draw and the discretionary request.
- Whole dollars apply to the total draw (owner ruling of December 16, 2026, round 3): the forced distribution is legal at its exact amount, then whole dollars of the total. This replaces the earlier rule that whole dollars apply to the discretionary request. In the Texas Example, 1,515 draw years have a mandatory amount with cents, so the two readings differ (reported by the run; output not kept).

Why edges are computed directly. In floating point, `M + (k / 100 - M)` is not always `k / 100`. A check of 200,000 random amounts found a difference in 4 to 5 percent of them. An edge that misses its cent by one bit can land on the wrong side of a jump. Oregon's cutoffs are whole-dollar limits on federal AGI, so a jump that falls exactly on a cent is normal there. A jump at an Oregon cutoff was worth 270 to 726 dollars of margin in the S8 base years.

S8 priced whole dollars as `M + n`, as this record requires. It built edges as `M` plus a whole number of cents, which this record forbids. [The gap is listed](#not-yet-proven).

### What is a legal request

| Legal request | Detail |
| --- | --- |
| Zero | The transaction with no discretionary draw. It already includes the mandatory amount. |
| A whole-dollar discretionary amount | Within capacity |
| Every account's exhaustion point | Exact, and may carry cents. This covers brokerage, traditional and Roth, not only total capacity. |
| A cutoff edge | At each jump, the two whole cents of the total draw that sit either side of the jump, when they lie above `M` and at or below `M + C`. |

Taxes, balances and the margin keep full precision. Only the request grid is restricted. The choice is confined to one function in each engine, `NextLegalRequest`, so a later change to the grid touches one place.

**Which two cents.** Let `j` be the draw at which the jump falls.

- If `j` is not within `1e-7` dollars of a whole cent, the edges are the cent just below `j` and the cent just above it.
- If `j` is within `1e-7` dollars of a whole cent, the jump counts as on that cent. The engine prices the full quote at that cent. If the value matches the left side of the jump, the cent belongs to the left piece, and the edges are that cent and the next one up. Otherwise the edges are the cent below and that cent.

The `1e-7` here is a [search tolerance](#search-tolerances). It decides where the engine looks. It never decides whether a request pays.

**Cutoff edges are cents of the total draw (owner decision of December 15, 2026, after S8).** The total draw is the mandatory amount plus the discretionary request. The edge amounts are whole cents of that total. The two grids differ only when the mandatory amount is not itself a whole number of cents.

- Why: v1.7.0's certified selection uses cents of the total draw. In nine synthetic S8 tests, a paying window about 0.004 dollars wide held a cent of the total draw but no cent of the discretionary request. On the discretionary grid the walk answered 7 to 19 dollars higher.
- What is proven: nothing yet for this rule. S8's walk and its enumerator both used discretionary cents, so their agreement does not test the choice. [It is listed as a gap](#not-yet-proven).

### What is chosen

"Pays" has one meaning throughout: [the full quote's margin is at least `-1e-9`](#margins-close-to-zero). The piece's prediction only proposes where to look.

1. **Zero first.** Price the zero-discretionary transaction. If it pays, finish.
2. **Walk.** Walk the intervals from `M`. On each piece the margin is known in closed form, so the first legal request predicted to pay on that piece is found without search. A piece that does not pay does not end the walk, because a later jump can raise the margin.
3. **Price the candidate.** Price the predicted request with the full quote. If it pays, go to step 5.
4. **Next legal request.** If the full quote does not pay, the request is not chosen. The walk takes the next legal request on that piece that is predicted to pay, and prices it. This may happen once on a piece. If a second predicted request on the same piece also fails its full quote, the year returns `Needs review`.
5. **Check the request below.** Price the legal request just below the chosen one with the full quote. If it does not pay, accept the chosen request. The year is **funded**.
6. **Move down, one step.** If the request below pays, and its margin is no more than `1e-6`, it becomes the chosen request and the move is counted. The engine then prices the legal request below the new choice. If that one does not pay, accept. In every other case the year returns `Needs review`: the request below pays by more than `1e-6`, or a second move would be needed. The `1e-6` is a check on the walk. It is a search tolerance, not a tolerance on paying.
7. **Unfunded.** If the walk reaches capacity and no legal request pays, the year is unfunded. The best failed request is the legal request with the largest margin. The candidates are zero, the first and last legal request on each piece, the legal requests at each piece end and, on a quadratic piece, the whole dollars either side of the turning point. They are ranked by their full-quote margins, never by the piece's predictions. Exactly equal margins go to the smaller request.
8. **Needs review.** If a check fails, or the shape is unknown, or the step budget runs out, the engine returns `Needs review` and names the year. It never retries silently.

Steps 4 and 6, and the ranking in step 7, are designed and have never fired. In S6, in S8's walked years and in S8's forced tests, no request was moved down and no predicted request failed its full quote. S8 ranked failed requests by predicted margins and repriced only the winner. A prediction and a full quote differ by about `1e-10`, which is enough to flip a tie. [These are listed as gaps](#not-yet-proven).

Consequences the owner has accepted or that follow from the rule:

- A paying window between two whole dollars, with no cutoff and no exhaustion point inside it, holds no legal request. The year is unfunded. [What the user sees is set out above](#a-year-that-is-unfunded-by-less-than-a-dollar).
- Cutoff edges are whole-cent amounts of the total draw. A paying window narrower than a cent can hold none. The oracle's cent sweep cannot see such a window either. [The reference enumerator states this limit](#the-reference-enumerator-as-built).

### Conversion passes

The rule is v1.7's rule (`tools/risk_engine/funding.py:345-349`) and the plan's (its section 4.3, step 6).

1. The first pass models the capped conversion the plan asks for. If it is funded, it posts.
2. If the first pass is proven unfunded, a second pass runs with no conversion. The second pass posts, whether it is funded or not. So when both passes are unfunded, the no-conversion pass is the one in the ledger.
3. The conversion comparison keeps its requested policy and never retries.
4. There is no retry after `Needs review`.

The consequence. "Proven unfunded" uses the same paying rule as everything else. A year whose conversion pass fails by any amount drops that year's whole conversion. That includes a paying window that lies between two dollars, and a gap of 0.004 dollars. The engine counts these years and `Funding_Detail` names the pass that posted.

What the spikes show about the retry:

- A retry that ends funded has never run on a real path. It ran in 8 forced tests, all on one scenario.
- The retry pass ran in 28 walked years of one constructed S8 scenario. All 28 ended unfunded in both passes.
- In S6 no year took a second pass. The retry code in the S6 kernel, in Python and in VBA, has never run.

### Margins close to zero

**The rule (owner decision of December 15, 2026, after S8).** A request pays when the cash margin of its full quote is at least `-1e-9`. The threshold is the double literal `1e-9`. The comparison is `margin >= -1e-9`, so a margin of exactly `-1e-9` pays. Each margin from `-1e-9` up to but not including zero is counted in the run. There is no other tolerance on paying.

- The decision that reaches the ledger is taken on the full quote alone.
- Both engines apply the same rule and report the same count per run.
- A test or an oracle that works in decimal arithmetic must use the exact value of the double `1e-9`. The decimal number 0.000000001 is a different number at the boundary.

What the S8 forced tests show about the rule:

| Cases | Margin | v1.7.0 | Strict zero (as S8 ran) | Under this rule |
| ---: | ---: | --- | --- | --- |
| 31 | −1.5e-11 to −4.5e-13, floating-point noise at an exhaustion point | Funded | Unfunded | Pays, and is counted |
| 83 | about −0.004 | Funded | Unfunded | Does not pay |

No walked year differed in S8. All 114 cases were forced tests: 60 under the law as loaded and 54 under the synthetic law that sets the alternative minimum tax exemption to zero.

What this replaces:

- **The plan's `1e-6` rule.** The plan (its section 4.5) treated a margin within `1e-6` of zero as zero. S1 showed that such a rule disagrees with a strict oracle by construction.
- **The v1.7 sub-cent reporting rule. It is withdrawn.** The plan (its section 4.5) kept v1.7's rule that, at an exhaustion point or a cutoff edge, a gap under one cent is shown but does not make the year unfunded. In the code this is `"Unfunded" if margin < -0.009999 else "Funded"` (`tools/risk_engine/funding.py:380`). It is a second tolerance on paying, and the owner's decision allows only one. Under this record the 83 cases at about −0.004 are unfunded.
- **An earlier draft of this record,** which moved the request up one legal step when the repriced margin was up to `1e-6` below zero and counted a near-tie. That rule is withdrawn.

What is proven: S6 and S8 ran strict zero in the walk and in the enumerator. The `-1e-9` rule has not been run in any spike. [It is listed as a gap](#not-yet-proven).

### Search tolerances

The walk uses five small numbers to decide where to look. They come from S8. None of them decides whether a request pays. The full quote alone decides that.

They are noise thresholds for the search: each sits between floating-point error, which is near `1e-10`, and the smallest real effect found, a jump of about 0.43 dollars. They are never a reporting precision: results are whole-dollar requests, and figures are shown to the cent.

| Tolerance | Value | What it does |
| --- | --- | --- |
| Piece end | the reprice threshold, as a distance of draw (`1e-6`, or 8 units in the last place of the year's scale when larger) | A legal request this close to the end of a piece is not predicted from the piece. It is priced with the full quote. |
| Predicted margin | `1e-6` dollars | A request whose predicted margin is at least `-1e-6` is a candidate. The full quote then decides. The same number bounds the move down in step 6. |
| On a cent | the reprice threshold, as a distance of draw | A jump this close to a whole cent of the total draw, inside the draw range, counts as on that cent (`cent_of`). The side is decided by pricing the full quote there. A cent above capacity or below the forced distribution is never priced. |
| Jump | `1e-6` dollars | A difference above this between the value after a piece end and the piece's prediction is a jump or a missed rule change. |
| Probe offset | `1e-6` dollars of draw | The distance used for "just before" and "just after" a point. |

Both engines use the same five values. A change to any of them is a change to this record.

### Run-time checks on every walk

| Check | Fails when | Largest value seen in S6 (57,858 pieces) | Largest value seen in S8's walked years (68,360 pieces) |
| --- | --- | ---: | ---: |
| Piece end, with the left limit | The value just before the end of a piece differs from the piece's prediction by more than `1e-6`. A difference only on the far side is a jump, not a failure. | 3.0e-11 | 1.5e-10 |
| Midpoint probe | It records the gap between the full quote at a piece's midpoint and the prediction. The spikes set no failure threshold. | 3.2e-11 | 1.4e-10 |
| Reprice | The repriced margin of a predicted request differs from the prediction by more than one cent | 4.4e-11 | 1.3e-10 |

A failed check means a rule change was missed. All three ran on every walk in S6, in S8's walked years and in S8's forced tests. All three are kept. S6 had no jumps, so its piece-end check needed no left limit. The midpoint probe costs one more full quote per piece. Its CI threshold, and whether production runs it on every walk, are set with the probe test (plan unit H3-2).

### The walk as built (P-5)

`tools/risk_engine/funding_direct.py` differs from the design above in these ways. Each is named in the P-5 pull request.

- **Whole dollars of the total draw**, per the owner ruling of December 16, 2026 (round 3). See [the priced coordinate](#the-priced-coordinate).
- **On a cent.** A jump is on a cent when its piece end lies within the reprice threshold (as a distance) of a whole cent `k / 100`, compared in exact fractions (`cent_of`, `edge_pair`): a knot the rules put on a cent can arrive a rounding error off it, and most cents have no double. The walk then prices the full quote at that cent and compares it with the piece's prediction there within the reprice threshold to decide which side owns the cent, so the two listed cents are the last cent before the jump and the first after it (invariant I13, fix of H3-2's W3: the Marketplace band step on $27,442.00 arrived at $27,442.000000000007, and the walk, reading it as between $27,442.00 and $27,442.01, passed the paying $27,441.99 and funded $27,683). A cent outside the draw range (above capacity or below the forced distribution) is no cent a knot sits on: it has no account split, so it is never priced and the knot is read between cents (`cent_of(at, near, low, high)`). A real jump at capacity owned by the right makes capacity itself a paying request the last piece does not predict; the walk funds capacity there instead of sending the year to review. 9 of 622 edges over the recorded years are on a cent, as before: no recorded knot lies a rounding error off a cent.
- **No left-limit probe; only real jumps list cents.** The walk reads where a jump may be from the schedules' declared rule changes, not from a probe just before the piece end. At such an end it lists the two cents only where the margin itself jumps: the value just after the end (the next piece's start, or the plain margin at capacity) differs from the ending piece's prediction by more than the reprice threshold (invariant I11, fix of H3-2's W2). A rule step that leaves the margin continuous, such as a cap that does not bind, lists nothing. Over the recorded years the walk meets 898 declared jumps: 622 jump, 219 are flat and 57 are never judged, because the walk funds inside the piece below the cents they could list. A rule change the schedules leave out is caught only where the walk reprices with the full quote (below).
- **Step 4 as built.** A failing candidate inside its piece is compared with the piece's prediction: more than the reprice threshold apart is `Needs review` (`MissedKnot`); within it is a near tie, counted, and the next legal request is priced. A failing prediction closes the piece's paying window only where the piece does not rise at the candidate; on a rising piece the candidate sits on the root and rounds below the paying line, so it is a near tie too (invariant I12, fix of H3-2's W1). There is no once-per-piece limit; the step budget (600 local quotes a pass) bounds the walk, and a next legal request that does not advance is `Needs review` (`NoProgress`). No recorded year had a near tie.
- **Step 5 and 6 as built.** A paying candidate inside its piece is compared with the prediction too. A request below that pays by at most the reprice threshold is a move down, once and counted; one that pays by more, or a second move, is `Needs review`. No recorded year moved down; constructed tests fire both.
- **Step 7 as built.** Every best-failed candidate inside its piece is compared with the piece's prediction, so a rule the schedules left out reaches review in an Unfunded pass as well.
- **The reprice threshold** is `max(1e-6, 8 units in the last place of the year's scale)`, the scale being the largest of capacity, cash income and required spending; one number for steps 4 to 7, the on-a-cent test and the real-jump test of I11. It defines a real jump: the test-side enumerator, the synthetic reference and K-5's port use this threshold (8 last places, not the 64 the adjacent-cent detection of the H3-1 inventory test uses). It is `1e-6` in every recorded year; at the $1e12 input cap (cash needs up to about $3e13) it keeps a correct walk out of review.
- **No staircase.** Each California exemption step is walked as its own jump (`staircase_runs` stays 0). Over every recorded year that draws or is Unfunded, California forecast years take a median of 6 quotes and at most 52 (x-ca-single-high-conv 2042), above v1.7's 51. The maxima by state are pinned in `test_risk_funding_direct.QUOTES_BY_STATE`.
- **`LegacyGrid`, `funding_requirements`, `tax_floor`, the states' `search_boundaries` and the S3 cent search** live in one transitional module, `tools/risk_engine/workbook_cent_requests.py`, which only `annual.reconcile` calls (to hold the workbook, see "Held to the cent run" below) and unit K-5 deletes. No shown result comes from it (an isolation test holds that); `tests/funding_s3.py` re-exports it for the stage engines.
- **Counters.** Each year's result carries each pass's counters, and a path adds them up (`PathResult.walk`). `test_risk_funding_direct.CounterTests` and `MarketPathTests` print them for the base plans, the 312 price paths and the 33 stress codes, and name each year paid inside the `-1e-9` allowance (one price-path year).

**What the walk can detect.** A rule the schedules do not describe is seen only where it changes the margin at a point the walk reprices with the full quote: a candidate, the request below it, a listed point (an exhaustion point or an edge cent), or a best-failed candidate inside its piece. On recorded years (`test_risk_funding_direct.InjectionTests`), a step down, a step up and a kink either way before the root of a Funded year are each sent to review, and so is a step that makes a dollar of an Unfunded year pay. Not detected: a bump over a few dollars before the root, which the walk never reprices (the answer is then wrong), and a rule that starts after the last repriced point of an Unfunded pass (the verdict stays right). The midpoint probe of plan unit H3-2 is the check for these.

### The oracle

Selection is proven by exhaustive enumeration of legal requests over the pure quote. Two rules for the oracle come from S1:

- The oracle builds its list of cutoff edges from the rule definitions, by hand or by separate code. It never takes edges from the walk. An oracle fed the walk's own edges cannot catch a missed jump.
- The oracle also sweeps every cent and reports paying windows that hold no legal request, so the cost of the whole-dollar grid stays visible.

Three more rules follow from the decisions after S8 and from the review:

- The oracle applies the same `-1e-9` rule for paying as the engines. An oracle that keeps strict zero must count the cases where the two rules differ and name them. It may not report them as disagreements, and it may not hide them.
- The oracle puts its cutoff edges on whole cents of the total draw, and sweeps cents of the total draw.
- The oracle builds its exhaustion points by its own code, not with the walk's expression.

How S8's oracle worked, and where it fell short of these rules:

- It found the jumps itself from the plain quote: third differences on the dollar grid, then cents, then bisection inside the cent. It enumerated whole discretionary dollars, account exhaustion points and the cents either side of each jump.
- A funded pass was enumerated from zero to 5,000 dollars past the larger of the walk's answer and v1.7.0's. An unfunded pass was enumerated to capacity.
- It used discretionary cents for edges and strict zero, so it has to change with the two decisions above.
- Its exhaustion points used the same expressions as the walk. On exhaustion points the edge list was not independent.
- Its cent sweep was bounded: from 2 dollars below the answer to 0.50 above it for a funded pass, and 5 dollars either side for an unfunded pass, or the whole range when capacity was 9,999 dollars or less.
- Before counting, it discarded any paying window that sat within a cent of a paying legal request off the cent grid, such as an exhaustion point.

Within those limits the sweep found no paying window without a legal request. That is a weaker statement than "none exists".

### The reference enumerator as built

`tests/reference/enumerator.py` is the repository's oracle. It was brought into line with this record after the record was first written. It uses the standard library only and never reads the walk.

- `pays` applies the `-1e-9` rule with the exact value of the double.
- `legal_draws(mandatory, capacity, exhaustion=(), jumps=())` returns a `LegalDraws`. It builds the legal set on the total draw: the mandatory amount plus whole dollars, capacity, each exhaustion point the caller supplies, and the two whole cents of the total draw either side of each jump the caller supplies. An edge is computed as `k / 100`. An edge outside the range is dropped and named. An exhaustion point outside the range is an error. `legal_requests(capacity)` is `legal_draws(0, capacity)`.
- `enumerate_requests(quote, legal)` prices every legal request and returns the smallest that pays, or the best failed one.
- `paying_runs(quote, legal, low=None, high=None)` sweeps whole cents of the total draw and returns every paying run. The bounds default to the whole range, from the mandatory amount to the mandatory amount plus capacity.
- `uncovered_windows(quote, legal, low=None, high=None)` makes the same sweep. It applies no filter: a paying run is reported unless a legal request inside it pays.
- `unlisted_jumps(quote, legal, low=None, high=None, slope_limit=Fraction(2))` reports a discontinuity that the sweep can see and that no jump of the legal set explains.
- `enumerate_requests`, `paying_runs`, `uncovered_windows` and `unlisted_jumps` accept only a legal set built by `legal_draws`. They read the mandatory amount, the capacity and the jumps from it, so a sweep cannot cover a different range from the selection.
- `non_contract_grid` and `enumerate_non_contract_domain` are outside the contract. They price any grid, for comparison only, and the result has `contract` False.
- The result's `allowance_count` counts every request in the domain whose margin is in the allowance, chosen or not, and `allowance_requests` names them. `by_allowance` says whether the chosen request is one of them. It is the figure to compare with the per-run count.

The unit made two choices that this record had left unstated.

1. **A jump on a cent comes with its side.** The caller passes `Jump(at, owner)`, where `owner` is `'left'` or `'right'`: the piece that owns the cent. A jump on a cent with no owner is an error. The oracle does not guess the side and does not price the quote to find it. The side comes from the rule definition.
2. **"Within `1e-7` of a cent" is inclusive.** A jump exactly `1e-7` dollars from a whole cent counts as on that cent. The test is made in exact arithmetic on the exact value of the double `1e-7`. The walk must read the rule the same way, or the two can differ at that boundary.

Limits, as the module states them:

- A paying window that holds no whole cent of the total draw is invisible to the sweep.
- `unlisted_jumps` sees a jump only when the margin changes by more than its slope limit times the gap between two sweep points. At the default limit of 2 dollars per dollar of draw, and a gap of one cent, a jump of 0.02 dollars or less is not seen.

A third limit applies to float amounts only. `M + n` and `k / 100` for the same cent can differ by one unit in the last place. A float sweep can then report a one-cent window that is not there. The error is on the safe side: a false window is reported, never a real one missed. Decimal and Fraction amounts are exact.

What this does not show: the enumerator has run on hand-priced cases only. No caller yet builds exhaustion points and jumps from the rule definitions of a real state or Marketplace quote, and no walk has been compared with it.

## Exception register

A rule that cannot be solved as a straight line on its piece is registered here with its method. An unregistered shape returns `Needs review`.

The forced-test counts in this table are totals. [Their split by law is below](#forced-tests-by-law).

| Shape on the current piece | Method | Status after CP1 |
| --- | --- | --- |
| Already funded, or no discretionary capacity | Price one transaction per pass | Exercised in S1, S6 and S8 |
| Straight-line margin | Solve for the root directly. A flat or falling piece cannot pay on its own, but the walk goes on. | Exercised in S1, on the real federal quote in S6, and on real state quotes in S8 (Python) |
| Quadratic margin (premium credit inside a band) | Solve the quadratic on the piece in closed form with both roots. The paying requests may form two ranges. Include the dollars either side of the turning point for the best failed margin. | Exercised in S1 on constructed cases and in S8 on the real Marketplace quote: 92 forced tests, Python only |
| Jump at a cutoff | Check the left limit. Record both sides. The cent edges are legal requests. | Exercised in S1 and, on real state and Marketplace quotes, in S8: 677 forced tests met a jump and 31 answers sat on a jump cent. No walked year had its answer on a jump cent. Python only, with discretionary cents. Not run with cents of the total draw. |
| Run of equal steps (California exemption credit) | Treat as one staircase and solve the first paying step as an arithmetic progression | The staircase method is not exercised. S8 walked each step as its own jump. That was correct but slow: 27 to 32 jumps a year, in the 16 base years that reached the staircase. |
| Smooth rule with no reliable inverse | Bounded bisection on legal-request indices, only after proving the piece is monotonic. Never across a jump. | Unused so far. No such rule is registered, and S8 needed none. |
| Owned brokerage, and Missouri at-par: the constant-tax shape | Rule: the quote is priced in exact decimals by owner and its tax does not move with the draw over the whole range, so the margin is `zero + d`, slope exactly 1. Domain: `0` to the pool's value. Proof, checked on every walk: the first account's exhaustion point and capacity each reprice to `zero + d` within the reprice threshold, and so must the paying candidate; otherwise `Needs review` (`ConstantTax`). Bound: at most 6 plain quotes a pass (zero, both ends, the candidate, one near tie, the request below and one move down). Tests: `test_risk_shared_missouri_owned_quote`, `test_risk_owned_brokerage_annual`. | Built in P-5 (`funding_direct._constant`). No recorded year reaches it (counter `constant_tax` 0 over all 2,169 recorded years and 312 price paths); only the hand tests do. |
| Unknown shape, missing schedule or step budget exhausted | `Needs review`, naming the rule, year, piece and pass | Exercised in S1 (a cubic). No S8 year returned it. In P-5 the schedules' own `NeedsReview` (an undeclared measure, a term above degree two, a missing schedule) becomes `UnknownShape`, and the run stops at that year holding the years before it (`test_risk_funding_direct.ReviewTests`). The owner decided on December 17, 2026 that the earlier years are shown and the later ones withheld with a message; the workbook's base-plan runner does that in unit K-6. Until then the Python risk run saves nothing from such a run, so a prior report stays as it was. |

### Jump sources

S8 found these jumps on the real Python quote. The files are in `tools/risk_engine/`. Each line was opened and read for this record. The inventory is completed in plan unit H3-1.

| Jurisdiction | Jump | Code reference | Notes |
| --- | --- | --- | --- |
| Federal | Marketplace eligibility cliffs at 100% and 400% of the poverty line | `tax.py:193` | The jump at 100% is upward. |
| Federal | First Marketplace contribution band | `tax.py:196` | The other bands are continuous only if the table's rates meet at each band edge. That depends on the table data, so the left-limit check must stay. |
| California | Exemption-credit steps | `state_plain.py:59-60` for the forecast credit (the plain state arithmetic, a test-side oracle since stage S3), `california_exemption.py:70-90` for the dated credit | AGI is rounded half up to a dollar first. Step `k` therefore starts at the threshold plus `k` times the interval plus 0.50 dollars. The value at that amount belongs to the higher step. The steps are not at round multiples of 2,500. The spike reached this rule through a hand-written hook and logged it at the state call, `tax.py:349`. |
| Missouri | Chart tax, rounded at each bracket floor | `missouri_shared_quote.py:70` | Jumps go both ways: −0.43 to +0.87 dollars in the S8 base years. |
| Missouri | Whole-percent owner share on a combined return | `missouri_tax.py:123` | 749 jumps in walked years, of −0.47 to −15.98 dollars in the base years. |
| Missouri | Federal-tax deduction tiers | `missouri_tax.py:147` | 69 jumps in walked years. |
| Oregon | Exemption-credit cutoff | `oregon_shared_quote.py:144` | A whole-dollar limit on federal AGI. The value at the limit belongs to the lower side. |
| Oregon | Cap tiers of the federal-tax subtraction | `oregon_shared_quote.py:137` | Whole-dollar limits on federal AGI, doubled on a joint return. |
| Oregon | Chart floors, since unit OR-2 | `oregon_shared_quote.py:141-143` | The chart's bases are whole dollars, so the tax steps at a floor by the rounding of the band below it, at most half a dollar. The value at the floor belongs to the lower band. In 2026: -0.25 and +0.25 at the joint 9,100 and 22,800 floors, -0.125 and -0.375 at the Single 4,550 and 11,400 floors, none at the top floor. |
| Kansas | None found | | This rests on 8 base years and the forced tests built from them. The Kansas cases ran no market paths. |
| Texas | None found in state tax. Florida was skipped as identical to Texas. | | |

Corrections to the spike's own list:

- **The net investment income tax is not a jump source.** The spike attributed 72 walked-year jumps to `tax.py:333`, all in the scenario x/or-joint-o2-conv. That line is continuous: the tax is a rate times an amount that is zero at the threshold. The jumps are Oregon cap-tier jumps. On a joint return the federal threshold of 250,000 dollars equals Oregon's first joint cap tier, 125,000 times 2. The two knots coincide. The schedule must record them as coincident knots, each with its own rule name.
- **Missouri's brackets are not a jump source.** The spike's notes labelled `missouri_tax.py:123` as the deduction tiers and `:147` as the brackets. Line 123 is the owner share and line 147 is the deduction tiers. The owner share was missing from the list.

The financial review also read the code for Kansas, the Medicare surcharge (which uses income from two years before), the Roth limit, the alternative minimum tax and Social Security, and found no further jump source. That is a reading of the code, not a run.

The step budget was 5,000 in S1, 200 in S6 and 600 in S8. Those are prototype values. The production value is set with the walk (plan unit P-5).

## Parity contract

VBA results must equal Python results exactly.

1. **Exact equality, on the same host.** "Bit-identical" in this record always means this: the Python engine and the VBA engine run on the same machine in the same job, and every compared field is equal bit for bit. On the slice the spikes ported, the largest difference was 0.0 across every comparison in both hosts. Each comparison was made on one Mac.
2. **It does not mean equal across machines.** `Log`, `Cos`, `Sin`, `Exp` and powers come from the host's math library. Their last bit can differ between hosts. A value computed on one machine is not a fair reference for another unless it is free of those functions.
3. **Committed reference values are limited.** A reference value stored in the repository may hold only fields that are free of log, cos, sin, exp and power. The 32-bit random words are such a field. For anything else, the return paths and the indexed policy travel in the exact transport, in fixture text files (rule 6). Both engines then start from the same numbers, and the math library is outside the compared calculation.
4. **Powers are written the same way in both engines.** VBA may not use `^` (port rule 7). Wherever that rule applies, Python uses the same repeated multiplication, in the same order. It does not use `**` or `math.pow` there.
5. **This replaces the plan's CP3 wording** of "requests equal exactly, other amounts within half a cent". A tolerance on any field is a new decision. It must name the field and the cause.
6. **Fixtures travel exactly.** A number is exchanged as four integers: sign, the high and low halves of the mantissa, and the exponent. The value is `(-1)^sign × (high × 2^26 + low) × 2^exponent`. Neither side parses or prints decimal text. This is the transport of the fixture text files. No LibreOffice save touches them, so rule 8 does not limit them.
7. **The exact cell writer is exact only until LibreOffice saves the file.** openpyxl writes numbers with 16 significant digits. Of 5,100 plan inputs in the spike, 797 needed 17. Until the cell XML was written with the shortest exact text, 1,046 of 5,880 ledger values differed, the largest by 7.5e-9 (both figures reported by the run; output not kept). The exact writer is `tools/xlsx_values.write_values`, which writes each number's shortest exact text. Any tool that puts fixture or example values into cells must use it. The rule 8 measurement agrees: `write_values` wrote 2,001 of 2,001 test doubles bit-identical, up to 17 digits and with negative zero kept, and openpyxl moved 765 of them. A workbook written this way holds exact values as long as it is not re-saved. Rule 8 says what a built workbook holds.
8. **Exact text does not survive the build.** Measured with LibreOffice 26.8.3.1: the re-save (`tools/workbook_recalc.py`) writes every number with at most 15 significant digits. Of 2,001 test doubles, all 1,639 that need 16 or 17 digits moved, by up to 64 units in the last place (relative error up to 4.84e-15), and negative zero became 0. Values needing 15 or fewer digits, including whole dollars and cents, were unchanged, and a second re-save changed nothing. So: (a) bit-exact transport is required only for files that never pass through a LibreOffice save, namely the fixture text files and workbooks written by `write_values` and not re-saved; (b) a number in a built workbook cell is exact to 15 significant digits, and both engines must take it from the saved cell text, never from the pre-build double and never by rounding in Python, because LibreOffice's 15-digit rounding differed from `'%.15g'` for 49 of the 2,001; (c) LibreOffice holds the exact double in memory, so a headless macro reading a `write_values` file before any save sees exact values (2,001 of 2,001); (d) formula comparisons in LibreOffice snap near-equal values and are not a bit test. The round-trip test must assert (a) to (c). How Excel writes and parses 17-digit text is unmeasured. The `.fods` and CSV exports also write 15 digits. Part (b) governs a value an engine reads from a built workbook cell. It does not govern the first pull request of CP2, which reads no such cell: [that pull request recomputes the facts](#saved-precision-in-the-v17-python-engine). The experiment's files are not in the repository. The round-trip tests are `tests/test_engine_status_formulas.py` for (a) and (b) and `tests/test_engine_state_calc.py` for (c). The second one refined (c), on the same 2,001 doubles in LibreOffice 26.8.3.1 on macOS: read through UNO, all 2,001 cells were exact, but one VBA `Range.Value2` over the block returned 2 of them changed. Negative zero came back as zero, and 1 + 2^-52 came back as 1. LibreOffice's VBA layer returns a number within a few units in the last place of a whole number as that whole number. The sheet reader takes its inputs through `Range.Value2`, so an input cell of that kind does not reach the kernel exactly in LibreOffice. The test names each changed value and fails on any other. What Excel's `Range.Value2` returns for the same cells is unmeasured.
9. **Random draws are gated on the 32-bit words,** not on the normal draws. The normal draws depend on the host's math library.
10. **Text is not evidence.** One of 16 generator dump files differed between Excel and Python only in how `CStr` printed a number. Compare numbers through the exact transport.
11. **Margins near zero are counted, not tolerated.** Both engines apply the `-1e-9` rule for paying and must report the same count of such cases. The enumeration oracle applies the same rule, or counts and names the cases where a strict oracle differs. No parity check may apply any other tolerance to a margin.
12. **No shipped or compared value is subnormal, with one named exception.** Excel for Mac holds a subnormal number (magnitude below 2.2250738585072014e-308) and negative zero as 0 in a cell ([measured](../development/excel-digits.md)). So no shipped value may be subnormal, and a comparison of the two engines fails on a subnormal value on either side (`engine_parity.compare_values`). The exception, by the lead ruling of 2026-12-18 (option (a)), is K-3's constructed edge household `constructed-signed-zero`, which exists to probe signed zero and tiny values: its subnormal facts are counted and named in every report, never refused silently. They are 84 of the 656,842 compared facts (`Year!exempt` 72, `Year!cash_income` 8, `Year!one_off` 2, `Opening!basis` 2), and `test_engine_facts_export` recounts them by field. A subnormal fact in any other household fails. The Python workbook writers assert the rule, the authoring writers included (`workbook_plan.write_plan` for the `model_plan.py` template constants, `author_model.py`, `package_model.py`) and the separate-returns diagnostic (`mfs_workbook.py`, whose `Decimal` amounts are compared exactly), and `annual.reconcile` refuses a subnormal value on each side it compares, naming the side and the cell (`tests/test_cell_numbers.py`). The VBA engine's writer (`EngineWriter_Commit`) does not yet; it is an open item of units K-5 and K-6.

**Decision A10 and the host.** A10 says the shipped workbook holds example values written by the Python engine, and that Mac qualification proves the VBA engine reproduces them. The owner settled the host and the scope on December 15, 2026, after the review:

- The Python engine writes the shipped values on the owner's Mac.
- They cover the base plan only. Market results ship empty (release rule R1), so no shipped field holds a random draw.

A shipped field that depends on log, cos, sin, exp or a power is specific to the host that wrote it. What follows:

- **On the owner's Mac.** Mac qualification runs the VBA engine on the Mac that wrote the values. Every shipped field is compared there for exact equality.
- **In CI on Linux.** A shipped field is compared for exact equality only if it is free of log, cos, sin, exp and power. Every other shipped field is compared on the Mac and not in CI. CI still compares VBA with Python on its own runner, on every field, under rule 1.
- **Counting.** The CI check names the shipped fields it leaves to the Mac and gives their count. It does not skip them silently.

Which base-plan fields are free of those functions has not been listed. Port rule 7 makes a power a repeated multiplication in VBA, and rule 4 above makes Python match it. Until the list exists, no CI test may compare a shipped value across hosts for exact equality. [The gap is listed](#not-yet-proven).

**Decision A10 and saved precision.** Rule 8 adds a second limit, separate from the math library.

- Values that Excel saves on the owner's Mac may hold 17 significant digits. That is documented behaviour and was not measured.
- A file built in CI is saved by LibreOffice and holds 15.
- So a shipped value matches a LibreOffice-built file bit for bit only if it needs 15 or fewer digits. Whole dollars and cents do. Any other field is compared within one file: the VBA engine and the Python engine both read the saved cells of the same workbook.
- A CI check that compares a shipped value with a LibreOffice-built value names each field it cannot compare for this reason and gives the count.

Exactness is proven only for the ported slice, on one machine. [See what is not yet proven](#not-yet-proven).

### Saved precision in the v1.7 Python engine

This finding comes from the verification design for checkpoint CP2. It was measured read-only. Its output is not in the repository.

- Every calculated cell that the v1.7 Python engine reads from the workbook is a 15-significant-digit number. About 25,000 values were checked.
- Design-time estimate, superseded by the measurement below: the v1.8 engine recomputes those facts from raw inputs, in full precision, which moves results in their last bits. The read-only estimate put the Texas Example's real ending balance at a value ending `084p+20` (from `0x1.ddcb771852090p+20`) and 1,986 of the 2,000 market ending balances moving by at most 3.2e-8 dollars, with no cent moving. No command in the repository prints those figures.
- Measured in the repository, each stage against the one before, printed by `PYTHONPATH=tools:tests python tests/precision_moves.py` from `tests/golden/precision_moves/MOVES.json`: of the 2,000 market ending balances, 1,975 move at stage S1a (largest 3.35e-8 dollars), 1,374 at S1b (largest 1.12e-8) and 1,891 at S1c (largest 2.24e-8), with no ending's displayed cent changing. In the base plans and the household price paths, amounts that sat exactly on half a cent or half a dollar do display a different cent or dollar, and some amounts within 0.000000012 dollars of zero cross zero or change sign; each is counted and named there. No status, first shortfall age, failing trial or outcomes digest moves.

What follows for CP2, which lands as three pull requests:

1. **No movement.** Plan units P-1, P-2, P-3, P-4 and P-7. The recomputed facts keep a named saved-precision rounding, so every result is bit-exact with v1.7. This does not conflict with rule 8(b). That rule governs values an engine reads from a built workbook cell, and this pull request reads none: it recomputes the facts and applies one named saved-precision function, so that it reproduces the numbers v1.7 read. The function must match the saved cell text for every fact in the frozen record. The shortest text of the double, rounded half up to 15 significant digits, matched 2,137 of 2,137 cells, and plain `'%.15g'` missed 7. A test compares the function with the saved cells.
2. **The precision commit and H2.** The second pull request removes the function. Removing the rounding is its own recorded movement. It also deletes `price_path`, the v1.7 way of pricing a market path, and prices each path from facts computed at the path's own prices. That moves market results in their last digits. The movement is counted and recorded in that pull request: how many of the recorded amounts move, the largest move, every displayed cent and dollar that flips, named, and that no failing trial moves. Until then no market figure moves.
3. **H3 and whole dollars,** with plan units P-5 and P-6.

### What the first pull request holds

The first pull request moves no figure. Each statement below is a test in the repository, and each count is printed by that test.

- **Base plans.** `tests/test_python_baseline.py` runs the engine on facts computed from entered inputs and compares every audited ledger number and every funding number of 46 fictional households with the frozen v1.7 record, by hex. Three of the households were added after review for shapes the first 43 did not reach: survivor years with detailed healthcare and Medicare surcharge tiers; an opening year after 2026 with its own healthcare inflation, a fixed mortgage payment and its payoff, a one-time expense and tax-exempt income; and a 72(t) early retiree whose spouse owns the health savings account and the pre-tax account, with a workplace Roth and a last age of 105.
- **Market paths.** Every market path is still priced by `price_path`, with v1.7's arithmetic, over the facts-built plan. The saved-precision rounding applies only where v1.7 read a saved cell: the plan at its entered inflation rate. The record's 2,000 market endings of the Example plan are recorded and compared on the release route, where the entered-rate plan is itself priced by `price_path`, as the v1.7 release run did. `tests/test_risk_price_routes.py` compares 276 household paths (46 households on six price paths) with the v1.7 engine, by hex, on every audited amount. `tests/test_risk_market.py` pins the 33 stress codes of the Example plan at their v1.7 values by hex and runs the v1.7 route on saved cells beside 30 of them.
- **Older workbooks.** A workbook without the dated Medicare return history still loads, and with detailed healthcare the v1.7 engine read the filing status of each lookback return from its saved cell `Healthcare!Z`. That status is a rule on entered values: blank when nobody has Medicare that year; otherwise Single for a one-person household or when the primary's age two years earlier is past the age at first death, and joint if not. The engine computes it (`irmaa_history.older_return_status`). `tests/test_risk_older_layout.py` compares three such plans, recorded by the v1.7 engine in `tests/golden/older_layout_v170/`, by hex: 2,635 ledger numbers and 858 funding numbers, and the status of 26 years with the saved cell. Review found this: the first version of this pull request loaded such a workbook and then failed to build its plan, and two Calc acceptance scripts on the full route would have failed. Two other older layouts are refused when they load, because their v1.7 figures do not follow from entered values: one without the Social Security price index when the entered inflation rate is negative, and one without a health savings account return when that account's mix differs from the Roth mix.
- **Other machines.** A value that passes through the host's power function, exponential, logarithm, sine or cosine is compared by hex only on the kind of machine that recorded it (`darwin-arm64`). Elsewhere the test skips with the count of values not compared, and the cent-level comparison still runs. The base-plan gate has no such value and runs by hex everywhere.
- **Who may write the record.** The frozen record and the price-route record are written only by the v1.7 engine: the recorders refuse `--write` unless the `tools` folder of the checkout is the tree the record names.
- **What the gate does not run.** `quote_local`, `schedule`, `schedule_rules` and `state_schedules` have no production caller yet, and the gate does not execute them or the market module. Their own tests hold them. No recorded household ends after age 105, and the years of stress codes 2203, 2204 and 2205 past a plan's last age have no LibreOffice result to compare with: the release receipt reports zero stress values compared and counts those years. Those three codes are checked on the Example plan only, by first shortfall age, ending balance and cut years.
- **Ledger coordinates.** `tests/ledger_coordinate_census.json` counts the hand-written sheet-and-column coordinates of each file under `tools` and `tests`. It is a ratchet: a file's count may fall, and a rise or a new file fails unless the file is listed with a count and a reason. The census began with 597 coordinates on the integration branch. This pull request adds 70 in four new files, the parity fixture test merged beside it has 5 and the engine test fixture has 1; each is listed with its reason, and none is rewritten.

Left for the second pull request, beside the items above: the price tape of a market run is fingerprinted from price factors computed with the host's power function, while the facts of the ledger use an exact power and then the saved-precision rounding. The two agree to the last digit only by test. One source is needed. An exact power by fractions is not the repeated multiplication that port rule 7 and parity rule 4 require, so the second pull request chooses the source and records the choice.

### H2: brokerage income on what a sale leaves invested

v1.7 taxes a year's brokerage interest and dividends on the account's whole opening value,
even when the year's sale takes part of it out. From stage S2 the engine taxes them on what
the sale leaves invested. For one year with opening value V, cost basis K and sale S
(`quote.pooled_sale` and `quote.pooled_closing`):

- what stays invested is R = max(0, V - S), and its share is s = R / V (1 for an empty account);
- interest is I0 x s and qualified dividends are D0 x s, where I0 and D0 are the year's
  income with no sale;
- the basis sold is min(K, S x K / V), or the whole basis K on a full sale; the gain is
  S x (1 - K / V);
- the account closes at (R + deposit) x (1 + return), and the basis closes at
  K' = max(0, K - basis sold) + deposit + D + I (0 when the account closes empty).

`solve_funding` returns the year's interest, dividends and basis sold
(`FundingResult.interest`, `dividends`, `brokerage_basis_sold`). Kansas US-obligation
interest, which the state exempts, scales with s in the same way.

The room for a Roth conversion under a bracket (the headroom) is still measured with the
interest and dividends of no sale. That is a planning proxy: the conversion is chosen before
the year's sale is known, and the proxy keeps the choice a function of the year's opening
values. Its effect is part of the S2 movement below and is not measured on its own.

Reconcile to the first sale (owner ruling A, 2026-12-16). The workbook's formulas keep the
v1.7 rule until the formula sheets are deleted, so the engine and the workbook part at the
first brokerage sale with a nonzero yield. `annual.reconcile` proves the engine equals the
saved rows in every year before that sale, read from the workbook's own sale column
(`Projection!V` with `AC` or `AF`), and refuses any difference there. It reports the later
years as known H2 differences, with their years, values and how many differ by more than a
cent, and never refuses or skips them. A plan with no yielding sale reconciles in full. The
engine's own first yielding sale is found by the same test on its own rows
(`first_yielding_sale`, which the movement counter also uses, with no tolerance). H2 changes
nothing in a year with no sale, so the two may disagree only where their taxable withdrawals
(`Projection!V`) agree within a cent at the earlier year (a draw straddling the tolerance,
or a sale of the whole account that leaves the engine no income); the years are then
compared up to the earlier one and both years are reported. Any other disagreement, such as
an engine that sells years before the workbook, is refused, naming both years
(`annual.compared_prefix`, which the Calc acceptance checks also use). With the rule before
H2 put back (`tests/h2_undone.py`) the shipped example reconciles in all 60 years with 0 of
5,760 values beyond a cent, and the audit replay holds every case to the same: the 22 cases
that change an input in Calc, and age/base, which reads the shipped workbook as saved and
runs without Calc. That is what backs the label "known H2 differences". On the shipped example,
24 of 60 years (2,304 values) reconcile and 36 years (3,456 values) from 2051 are reported,
551 of them beyond a cent (printed by `test_risk_reconcile_first_sale`). 18 of 52 recorded
base plans and 5 of the 23 audit cases sell with a yield in their first plan year and reconcile
no year; their line says that no year was compared (printed by the same test). The risk report
states the same line. The audit replay's engine leg follows the same rule: 15 of the 23 cases sell with a yield.
10 of them compare 179 years before the sale and 5 (age/all, age/excess, edge/pay, edge/liquidate and other/large) compare none, as they sell in
their first plan year; 695 years are left uncompared. 8 compare all 101 of theirs (printed by
`test_audit_cases`). What holds the uncompared years is the H2-undone leg above, the hex chain
of the recorded households (the S1c record with the S2 movement is the S2 record, and the
engine with H2 undone is the S1c record) and `tests/reference`, which reprices each recorded
year from the engine's own inputs and checks that each year opens at the last year's closing
value, basis and carried loss. VBA parity compares VBA with Python and does not judge Python.

Held to the cent run (lead ruling of 2026-12-17, transitional until unit K-5). The workbook's
formulas choose each draw to the cent and the engine walks whole dollars of total draw, so
the engine as it runs no longer equals the saved rows even before the first sale. Until K-5
deletes the formula sheets, `annual.reconcile` runs the plan a second time under the
workbook's own request rule, the cent search of stage S3 (`tools/risk_engine/workbook_cent_requests.py`,
"the walk undone"), and holds the saved rows to that run by the first-sale rule above,
unchanged. The run is refused exactly when the workbook disagrees with that run in the
compared years. The results shown always come from the walk, never from that run: it is made
on a copy of the model, `reconcile` returns counts only, and `reconcile` is its only caller
(`test_risk_reconcile_walk_undone.OnlyCallerTests`). The receipt and the line count what the
walk moves: the audited values of the results shown that differ from the cent run by more
than a cent, over every year, with the years, the first year and the largest difference and
its cell. They also name the age at which the workbook's rows and the results shown first show
a shortfall and the years whose shortfall state differs, because not every move is a matter
of cents: a draw the cent search funds a cent short of can be Unfunded for the walk. The run
passed to `reconcile` must be the plan's own run of the path (it is run again and compared),
so a run of another engine or another path is refused. When the cent rule cannot finish a
year (the search refuses, or ends in another status), the run is refused if that year must be
held to the workbook; if the year falls at or after the workbook's first yielding sale, the
years before it are held and the years from it are reported as held to nothing and not
measured. On the shipped example 335 of 5,760 values move, in 36 years from 2051, the largest
by 1.38 at `Projection!BD44`; 551 of the 3,456 later values differ between the workbook and
the cent run (H2) and 614 between the workbook and the results shown. Over the 52 recorded
households 20,895 of 210,164 values move, in 44 households; 8 move nothing. The first
shortfall age differs between workbook and results shown in 4 households, 2 of them by the
walk (audit-edge-oregon 66 against none, audit-other-oregon 66 against 67) and 2 by H2.
K-5 deletes the module, the second run and these counts together
(`test_risk_reconcile_walk_undone.OnlyCallerTests` prints the list).

Measured against stage S1c and printed by
`PYTHONPATH=tools:tests python tests/precision_moves.py` from `tests/golden/precision_moves/MOVES.json`:

- Base plans: 40,129 of 293,712 amounts move in 41 of 52 households, with 32,536 displayed
  cents and 32,165 displayed dollars flipping. 6,507 amounts are added (the three funding
  fields above). Two statuses and two first shortfall ages move, each later: audit-other-large
  (2027 becomes funded, first shortfall 36 to 37) and x-ca-single-high-conv (year 22 becomes
  funded, 84 to 85). Counting a move of half a cent or more, plan tax falls in 31 households,
  stays the same in 18 and rises in 3: audit-age-excess, x-tx-single-aca and
  x-fl-joint-sepp-spouse-owner. Each rise is named with its cause and each year it rose in the
  S2 section. Two of the 18 move by less than half a cent (audit-claim-claim45 and
  x-or-single-loss-late-open). Tax rises by half a cent or more in 434 years, each named with
  its cause, and by less in 59: float dust, counted by plan with no cause. The three older-layout plans move no amount and sell with no yield.
- The Example's 2,000 release endings: 1,836 move, the largest by 23,644.24 dollars (fixed:263).
  The failing trials do not change (fixed 154, 403, 734 and 849; flexible 403). The outcomes
  digest moves. The 33 stress codes: 19 endings move, the largest by 2,879.31 (2207), with no
  first shortfall age or cut year moving.
- The 312 household price paths: 143,625 of 1,261,296 amounts move in 43 households, and six
  first shortfall ages move, each a year later.
- Nothing moves in any year before a path's first sale with a yield (637 base-plan years: 611
  of the 52 households and all 26 of the 3 older-layout plans, which sell with no yield;
  48,000 release-ending years, 774 stress years and 3,503 price-path years), and no shortfall
  comes earlier. The writer refuses either.

`tests/golden/python_s2/` records the engine after stage S2.

### S3: one state form

From stage S3 the engine prices every state through the state schedules
(`tools/risk_engine/state_schedules.py`, `price_state`): the quote and the posted year read the
same composition, so a quote equals its posting bit for bit. The plain state arithmetic is kept
only as a test-side oracle, `tests/state_plain.py`; `tests/test_risk_state_gap.py` proves that
nothing under `tools/` imports it, that the state classes hold facts and no `price`, and that
stage S2 is the engine with the oracle put back.

States and invariants:

- **U1.** At every priced request the schedule's tax equals the same request priced with and
  without its detail, and equals `state_value` (the chart read alone), by hex.
- **U2.** At every priced request `|plain - schedule|` is at most 4 units in the last place of
  the year's largest request operand (federal AGI, taxable Social Security, the traditional
  draw, conversion, realized gain, federal capital income, and federal tax net of the premium
  credit). It is held on both sides of the switch: the requests the engine makes at S3, and
  those it makes at S2 with the plain classes put back, which differ where a funding search
  moved by float dust. A request above it stops the build (`tests/state_gap.py`).
- The schedules compose in the plain classes' order. Retained interest and dividends are the
  share kept times the amount, not the amount less the part sold; that change (owner ruling of
  2026-12-16) halved the worst gap.
- The Missouri owner share reads the owners' amounts as the return does (shortest decimal
  text, half up), so a half-percent tie takes the higher percent in both forms.
- At one point the schedules are the return's own arithmetic. A chart band is read from its
  floor, `base + rate * (amount - floor)`, never as an intercept plus a slope. Missouri reads
  its 2027 chart on taxable income divided by the year's scale, against the unscaled floors,
  times the scale, splits a joint return as taxable x percent / 100, and subtracts in the
  return's order. A California formula credit (the continuous phase-out and the forecast
  steps) is priced by the return's formula, so a forecast table off whole dollars still prices;
  only the staircase and the trace refuse it. California, Kansas and Missouri then equal the
  plain arithmetic by hex at every recorded request.
- Oregon is not made exact. Its return, the workbook's formula (`tools/oregon_shared_quote.py`)
  and the plain class (`oregon_shared_quote.py:141-143`, since unit OR-2 with each band's whole-dollar rounding added above its floor) price the chart as the lower rate times
  taxable income plus, for each higher band, the step times the amount above its edge. The
  schedule reads the same chart in the one form every state uses, `base + rate * (amount -
  floor)`, so Python Oregon now differs from the workbook's own formula by a few units in the
  last place (or-single's 3,529.75 was 3,529.7500000000005; on the Department of Revenue basis of
  OR-1 the same constructed point is 3,535.0625 against 3,535.0625000000005), within U2, and no displayed cent
  moves. The one form was kept because the VBA engine (K-4) ports a single chart form for
  every state; writing Oregon in the step-sum form would add a second form to the schedule.
  The lead accepts or reverses this choice before K-4 starts.
- The schedules refuse every request the plain classes refused, and more: any non-finite
  measure, and any negative draw, conversion or taxable Social Security, for every state that
  charges income tax. The plain California, Kansas shared, Oregon and Missouri arithmetic
  priced 22 of 42 constructed bad requests that the schedules refuse
  (`test_risk_state_schedules.NEW_REFUSALS`); no request of any population, on either side of
  the switch, is one.
- Owned brokerage with a state tax and the Missouri at-par quote stay outside the schedules,
  as before.

Measured gap, printed by `python tests/state_gap.py` and held by `test_risk_state_gap` on
every run: at S3, 2,164,301 priced requests on the households, older plans, price paths,
stress codes and release endings hold U1 and U2, worst share of the bound 0.0625, 0 over it;
116,874 of the 124,661 that charge state tax have no gap, and every one with a gap is an
Oregon request (1,124 base-plan and 6,663 price-path). At S2 the same populations make
2,164,301 requests, 124,661 charging state tax, 116,830 with no gap, worst share 0.0625, 0
over. The stress codes and release endings are the Example's, a Texas plan: none of their
requests charges state tax, so U2 holds there trivially.

Movement against S2, printed by `python tests/precision_moves.py`:

| Population | Amounts moved | Plans | Largest | Cent flips | Dollar flips |
|---|---|---|---|---|---|
| Base plans (52) | 132 of 300,219 | 6 | 2.9e-11 | 0 | 0 |
| Older plans (3) | 0 of 3,571 | 0 | 0 | 0 | 0 |
| Price paths (312) | 824 of 1,261,296 | 8 | 1.0e-09 | 0 | 0 |
| Release endings (2,000) | 0 | 0 | 0 | 0 | 0 |
| Stress codes (33) | 0 | 0 | 0 | 0 | 0 |

Every moved plan is an Oregon plan. No displayed cent or dollar, status, first shortfall age,
failing trial or outcome digest moves; or-joint's 2027 tax stays at the exact half cent,
1,049.125. Each funding request that moved is named with its size: none in the base plans,
and 16 price-path withdrawals in three plans, the largest 1.05e-09 dollars. A selection flip
is a request that moved by half a cent or more; there are none, so U3 holds every move: a
move is at most 4 units in the last place of the path's largest audited amount to date
times the years since its first moved year plus one (the largest amount to date carries the
balances' growth). Worst share of that bound: 0.0625 in the base plans (132 moves held) and
0.2 in the price paths (824 held); no move is exempt as a selection flip's effect. A move
above the bound refuses the stage. No amount moves in the 31 plans with no state income tax
(Texas, Florida). This scaled U3 bound replaces the design's fixed 1.75e-10 x (1 + r)^n
factor, following the lead's scaled U2 ruling; the lead rules on it with this stage.

Reconcile: S3 moves the base plan of three audit cases (edge/oregon, other/oregon,
control/smaller). `tests/test_risk_state_reconcile_calc.py` calculates each in Calc and
compares every field of the `annual.reconcile` receipt at S2 and at S3. Two fields move, both
`max_difference`, the largest difference from the workbook: edge/oregon from 4.5e-13 to
7.3e-12 dollars and other/oregon from 5.0e-12 to 7.3e-12; every year still reconciles within
the cent tolerance and no count moves. Every other plan with a workbook has the same base plan
at S2 and S3 by hex. All 23 audit cases reproduce in Calc (`tests/audit_cases.py`).

Not proven: U2 is measured on the request's operands, not on capacity, cash income or
required spending.

`tests/golden/python_s3/` records the engine after stage S3.

## VBA port rules

A reviewer can check engine code against this list. The rules keep the same source text exact in Excel VBA and runnable in LibreOffice Basic.

Each rule says how it is checked:

- **Token lint**: a check on the tokens of the source, like the declaration check in `tools/vba_declarations.py`.
- **Raw-text scan**: a check on the source text itself. The tokenizer in use drops comments and rewrites hex and suffixed literals, so it cannot see them.
- **Symbol table**: a check that needs the declared type of each operand. No such tool exists today. Until one does, these rules are checked by review and by the Mac fixture run.
- **Review**: a person reads the code.
- **Review list**: `tools/vba_lint.py --review-sites` prints each place the lint cannot decide, by module, line and rule, and counts them. A person still reads each one.

`tools/vba_lint.py` now holds the token lint and the raw-text scan. It lists 13 rules left to review in whole or in part: 2, 3, 5, 8, 9, 10, 12, 13, 14, 16, 17, 19 and 23. The header fields of rule 21 are also left to review, and the list does not name them (see [rule 21 headers](#rule-21-headers)). It runs on the ten engine modules and the four harness modules, 14 in all: 0 findings and 125 review sites (88 in the engine modules, 37 in the harness). Since K-3 the kernel-only rules have met financial code: the facts modules (`EnginePlan`, `EngineFacts`, `EnginePolicy`). The old runner is excluded: the rules would find 54 things there (rule 3: 5, rule 6: 1, rule 10: 3, rule 21: 40, casing: 5).

Rules marked "26.8 only" rest on behaviour seen in LibreOffice 26.8.3 on macOS. They have not been seen on the CI image.

| # | Rule | How it is checked |
| ---: | --- | --- |
| 1 | Start every module with `Option Explicit`. | Token lint |
| 2 | Kernel arithmetic uses `Double` and `Long` only. `Boolean` and `String` are allowed for flags and names. A `Variant` is allowed only where the host returns one, such as a `Range.Value2` block, and it is copied into typed arrays before any arithmetic. | Token lint in the kernel for a built-in type other than the four, a declaration with no type and a `Def` statement. Review list for each `Variant` and narrow type outside the kernel and each type name the lint does not know. The types of operands still need the symbol table. |
| 3 | No `WorksheetFunction` and no `Declare`. | Token lint, which also refuses any member of `Application` outside a short allowed list. Review list for each `Evaluate` and each bracket outside the kernel. Review for a worksheet function reached through a `With` block or a variable. |
| 4 | No `LongLong`. It does not compile in 32-bit Excel and LibreOffice does not have it. | Token lint |
| 5 | No integer arithmetic that can overflow. Never multiply a `Long` by a `Long`. Never add two `Long` values that can pass 2,147,483,647. Never multiply two whole-number literals such as `1000 * 60`, which VBA computes as 16-bit `Integer`. Excel raises error 6 on each. LibreOffice silently returns a `Double`, so CI cannot catch it (26.8 only). Convert one side first, as in `CDbl(half) * 65536#`. | Symbol table. Proven only by the Mac fixture run. |
| 6 | No `IIf`. It evaluates both branches. Use nested `If` wherever Python short-circuits, and place a comparison before any division it guards. | Token lint for `IIf`. Review for the rest. |
| 7 | No `Round` and no `^`. A power is a repeated multiplication, written in the same order in Python. | Token lint in VBA. Review in Python. |
| 8 | `Mod` and `\` only on `Long` operands. On a `Double` they convert to `Long` and overflow above 2,147,483,647. Take a `Double` remainder as `x - Int(x / p) * p`. | Symbol table |
| 9 | Match Python's rounding function exactly. `Int` rounds toward minus infinity, like Python's `math.floor`. `Fix` rounds toward zero, like Python's `int()`. A ceiling is `-Int(-x)`. `CLng` and `CInt` round halves to the even number: use them only on a value that is already whole. | Token lint refuses `CCur`, `CSng`, `CByte` and `CDec`. Review list for each `Int`, `Fix`, `CLng` and `CInt`. Review for a `Double` assigned to a `Long`. |
| 10 | A decimal literal must be exactly representable: a whole number, or a fraction such as `0.5` or `0.25`. Build every other constant once from variables, or read it from law data. LibreOffice folds constant expressions to 16 significant digits (26.8 only). | Raw-text scan for a literal that is not exact, a `Single` or `Currency` literal, and one literal divided by another. Review list for each `/` with a literal on one side. |
| 11 | No hex literals: `&HCA6B` is a negative 16-bit `Integer` in VBA. No literal with more than 15 significant digits: the VBA editor rewrites longer ones and changes their value. | Raw-text scan |
| 12 | Never produce infinity. LibreOffice raises Overflow (26.8 only). Use a large finite number for "no further change". | Review |
| 13 | Python's `sum()` of floats is a compensated sum: either write the same compensated sum in VBA or stop using `sum()` in Python. Python's `max` and `min` return the first argument on a tie: do the same. | Review |
| 14 | Hold a 32-bit word in a `Double` as a whole number from 0 to 4,294,967,295. Apply `Xor` only to 16-bit halves held in `Long`. Multiply by a large constant through 16-bit partial products. No intermediate may reach 2^53. | Symbol table and review |
| 15 | The kernel has no worksheet access. Excel-only modules read inputs with one `Range.Value2` and write results with one assignment per range. Use `.Value2`, never `.Value`. | Token lint |
| 16 | Exchange numbers through the exact integer transport. The kernel never turns a number into text or text into a number: no `CStr`, `Str`, `Format`, `Val` or `Print #` of a number. These follow the user's locale. | Token lint in the kernel for the named functions and the `Format` family. Review list for each `CDbl` and each `&` in the kernel. No kernel module exists yet, so this check has run only on test snippets. |
| 17 | Every harness entry point traps its own errors, writes a result file and a done-file, and shows no dialog. This applies to the CI harness, which is not packaged into the workbook. A compile error stops the run before any handler exists, so the harness also needs the timeout described under [how it runs](#how-the-vba-engine-is-checked-decision-a9). | Review, and a harness test with a failing module |
| 18 | Keep one source text for both hosts, in ASCII. The CI installer adds `Option VBASupport 1`; it is never in the Excel source (26.8 only). | Raw-text scan |
| 19 | Do not time a single call. `Timer` counts whole seconds in LibreOffice (26.8 only) and ticks every 1/256 s in Excel for Mac. | Review |
| 20 | Give every array explicit lower and upper bounds. No `Option Base`. | Token lint |
| 21 | Every procedure has a header comment directly before it: what it does, a `Rule:` line, a `Source:` line and, for a step, a `Python:` line. See [rule 21 headers](#rule-21-headers). | Raw-text scan for the comment line; review for the fields until plan unit D-2a adds their check |
| 22 | The engine opens no file and reads no environment variable: no `Environ`. Only the CI harness writes files. Excel for Mac confines file access to its own container folder. | Token lint for `Environ` and file statements in engine modules |
| 23 | Size arrays for one path, not for the whole batch, so the engine fits the address space of 32-bit Excel. Untested: no 32-bit run exists. | Review |

Rule 10 is wider than the spike notes. The S4 generator uses the literal `0.5`, which is exact, and it was bit-identical in both hosts.

Rules 15 and 16 after [parity rule 8](#parity-contract):

- Rule 16's exact integer transport is for fixture text files. No LibreOffice save touches them.
- Rule 15's `Range.Value2` read returns what the cell holds. In a built workbook that is a number of at most 15 significant digits. In a `write_values` file that has not been re-saved, a headless LibreOffice macro reads the exact double (2,001 of 2,001).
- The kernel does not round a number to 15 digits itself. The Python engine does not either: it takes the number from the saved cell text.
- A formula comparison in LibreOffice is not a bit test. Parity is compared outside the sheet.

### Rule 21 headers

Every `Sub`, `Function` and `Property` of the engine and harness modules is directly preceded by a comment block:

- one or more plain lines that say what it does;
- one `Rule:` line: the rule it applies, in plain words;
- one `Source:` line: one or more sources, separated by commas, each of a kind a test can resolve:
  - `law:<id>`, an id in `tests/reference/law.json`;
  - `table:<id>`, a `Tax_Tables` source-block id;
  - `record:<anchor>`, an anchor in this record;
  - `doc:<path>#<anchor>`, an anchor in a file under `docs/`.

  A plain URL is not a source. A law rule cites at least one `law:` or `table:` item. A method or plumbing procedure cites a `record:` or `doc:` item.
- for a step, one `Python:` line: the Python function or method the step ports, as `module:qualname` (for example `risk_engine.tax:TaxTables.for_year`). A step is a procedure named in the step register, `contracts/engine_steps.json`, which D-2a adds. Only a step has a `Python:` line.

The text is ASCII (rule 18). New code is written to this form from plan unit K-5 on. For example:

```vba
' Every plan year's facts at full precision, from the loaded plan and its law cells.
' Rule: both engines build the same facts by the same arithmetic, in the same order.
' Source: record:parity-contract
' Python: risk_engine.facts:plan_facts
Public Sub EngineFacts_Build(ByVal onSamples As Boolean)
```

What the lint checks today: `tools/vba_lint.py` finds a procedure whose line directly before it is not a comment-only line with text. A bare `'` line, code with a comment after it and a blank line each count as no header. It does not read the fields yet. Until plan unit D-2a gives rule 21 a field check, the fields are checked by review, and four gaps stay open:

- The lint's list of rules left to review does not name rule 21, although its fields are reviewed. The lint paragraph above says so.
- No `table:` id exists until plan unit L-2b adds the `Tax_Tables` source blocks, so no header can cite one yet.
- No step register exists until D-2a, so no test checks that a `Python:` line names a step or a function that exists.
- Older code predates the form: the 14 linted modules hold 192 procedures: 0 have a `Rule:` line, 0 a `Source:` line and 44 a `Python:` line, and those 44 name the Python counterpart in free text, not as `module:qualname`. Plan unit D-2b gives them full headers, and drops the `Python:` line of each one that is not a registered step.

The old runner, `RunMarketRisk.bas`, is not one of the 14 modules and is not held to this form: the lint finds 40 procedures there with no header comment, counts them and does not refuse them.

## How the VBA engine is checked (decision A9)

A9 follows from spike S3. It is to be confirmed on the CI image. It is not decided.

| Where | What runs | When |
| --- | --- | --- |
| Headless LibreOffice | Fixture parity: the base plan and a few dozen audited paths, VBA against Python on the same runner, every field | Every engine pull request |
| Headless LibreOffice | The full batch of 1,000 pairs | Nightly, on a schedule, on the integration branch only (approved by the owner, December 15, 2026). The runner (`tests/nightly_parity.py`) and the workflow are built with four suites: the codec and stub kernel, the facts, the run-state cases and the four red kernel tests. The full batch is one of seven suites listed as not built, each with its plan unit. |
| Excel for Mac | Overflow behaviour, speed, sheet reading and writing, events, the run states, the shipped workbook | A recorded fixture run with each engine pull request that needs one, and Mac qualification. See [the Mac's part](#what-the-mac-must-show). |

### The CI platform is not the spike platform

- CI installs `libreoffice-calc` from the Ubuntu 24.04 archive (`.github/scripts/install-calc.sh`). That package is from the 24.2 series. Ubuntu 24.04's archive package gave LibreOffice 24.2.7.2 (package `4:24.2.7-0ubuntu0.24.04.7`) when installed in a local arm64 Ubuntu 24.04 container on December 15, 2026. That is not a reading from GitHub's hosted image. The script prints the version on each CI run, and the hosted image's version is still to be read there.
- The spikes ran LibreOffice 26.8.3 on macOS.
- Nothing in CP1 ran on the CI image. Every port rule marked "26.8 only" is an observation from the spikes' version.
- The S6 kernel module is 53 KB of source. Whether the 24.2 series loads a module of that size was not tried.

**First step of the parity harness unit (K-2).** Before anything else, rerun S3, S4 and S6 on the CI image: the headless route, the generator's words against Python, and the walk kernel against Python. A9 is confirmed if all three pass.

**If they do not pass,** the fallbacks are taken in this order:

1. Pin a newer LibreOffice in CI, in place of the archive package, and rerun the three spikes on it.
2. If that fails too, use the Mac route: an automated Excel for Mac parity run attached to every engine pull request. This is the plan's alternative for A9.

### What CI needs that it does not have

- **A job.** The parity check needs a job with Calc installed. `structure_and_reports` has none. Either a new job hosts the check, or `published_workbook_calc` does. Built: `published_workbook_calc` runs the harness tests in Calc, and `structure_and_reports` runs the lint and the tests that need no LibreOffice.
- **A place in the core jobs.** The workflow has six workbook jobs, plus the `scope` job and the `workbook` job that reports the required result. Pull requests into an integration branch run only the four core jobs (`fresh_workbooks`, `structure_and_reports`, `published_workbook_calc`, `release_workbook`), unless they change documentation alone. The pull request that merges the integration branch into `main` runs all six. The job that hosts parity must be one of the four, or the list in `AGENTS.md` and `tests/README.md` must grow. Since K-3p the list has grown: the VBA facts in Calc run in a core job of their own, `engine_facts_calc`, because they no longer fit the time limit of `published_workbook_calc` (see [K-3p](#confirmed-payroll-results-k-3p)), and since PR 476 the market risk tests run in another, `risk_tests`, because they no longer fit the time limit of `structure_and_reports`. The workflow has eight workbook jobs, six of them core.
- **A route.** `tools/workbook_ci_scope.py` decides which jobs a change runs. It needs a route for engine changes. Its documentation route now covers Markdown in `docs/decisions/` and `changes/` as well as the tested guides and development notes, and applies on integration branches as well as on `main`. A pull request that only adds or edits such files, this record included, runs the documentation tests and none of the workbook jobs. The base branch's copy of the classifier decides.
- **A schedule.** The workflow starts only on a pull request or by hand. The owner approved a nightly full-parity run on the integration branch only. It needs a `schedule` trigger, which the workflow does not have today. The CI unit adds it. A scheduled workflow runs from the default branch's workflow file, so that unit must also make the run check out the integration branch. Built: `.github/workflows/nightly-parity.yml` starts on a schedule or by hand, checks out the highest `integration/<version>` branch by version order, and ends `incomplete` when that branch's runner writes another receipt schema version. It only reads the repository. It cannot start before the file is on `main`, so v1.8.0 gets no hosted night. Its Linux evidence is the same command run in an Ubuntu 24.04 x86-64 container with the archive LibreOffice; on an Apple silicon Mac that container is emulated, so its times are an upper bound and not a reading from GitHub's runner. Release qualification needs a green container receipt and a green Mac receipt on the exact tree that merges to `main` (lead ruling, December 17, 2026). From v1.8.1 a green hosted run on that tree replaces the container receipt.
- **Failure, not a skip.** In CI, a missing LibreOffice or a timeout fails the check. It is never skipped. The audit replay's `AUDIT_REQUIRE_CALC` setting is the pattern. Built: with `ENGINE_PARITY_REQUIRE_CALC=1` a missing `soffice` or a timeout fails the harness tests, and the Calc job sets it. Without it the tests are skipped and each skip names its reason.

### How it runs

Two routes ran VBA headless in LibreOffice 26.8.3:

- Route A installs the modules as the Standard Basic library of a throwaway profile and starts them with a `macro:///` URL. The S2 and S6 kernel runs used this route.
- Route B packs the modules into a real `.xlsm` and starts them from the document. It needs macro security set to its lowest level in the throwaway profile and an explicit quit. It took 2.5 s end to end (reported by the run; output not kept).

Plan unit K-2 picks the route. Either way the runner needs a hard time limit. An unhandled error hangs the process. A compile error hangs it before any error handler exists, so port rule 17 alone does not help. On a timeout the runner kills the whole process tree and the test fails.

### Harness results

K-2 picked Route A. The harness (`tests/engine_parity.py`, `tools/vba/harness/`) ran in LibreOffice 26.8.3.1, headless, on macOS, on December 15, 2026. The kernel it runs is a stub inside the harness that holds no financial rule: it echoes each number and returns its square root, logarithm, exponential and one ordered sum. So these figures show the transport and the runner, not the engine.

| What ran | Result | Evidence |
| --- | --- | --- |
| Doubles through the four-integer transport, in both directions: Python writes, the VBA reader decodes, the VBA writer encodes, Python reads | 100,000 sent, 0 changed, negative zero kept. The test on every pull request sends 10,000 and also requires the returned file to equal the sent file line for line. | `python tests/engine_parity.py --count 100000`; `test_ten_thousand_doubles_pass_the_vba_reader_and_writer_unchanged` |
| Time of that round trip | 18.7 s for 100,000 doubles after a 0.75 s start with no values: 0.180 s per 1,000 doubles. A run of 2,001 doubles gave 0.117 s per 1,000. One run each, on a machine doing other work. | The same command, with and without `--count 100000` |
| The stub on the same doubles, against Python | 362,745 values compared for 100,000 doubles, in 54.5 s: 0 differing, 0 missing, 0 extra, 0 repeated. The test on every pull request compares 7,260 values from 2,001 doubles (2,001 echoes, 2,001 square roots, 1,999 logarithms, 1,258 exponentials and 1 sum), all equal. | The same command; `test_the_stub_kernel_equals_python_bit_for_bit` |
| `Log` and `Exp` | Gated like every other field, because Python and VBA run on the same host in the same job ([parity rule 1](#parity-contract)). The JSON report names the gated fields (all five) and the not-gated fields (none). A field leaves the gate only by a decision recorded here that names it and its cause (parity rule 5). None has. On this Mac, 0 of 1,999 logarithms and 0 of 1,258 exponentials differed. | `test_every_field_gates_unless_a_decision_names_it`; the report written by `--report` |
| A comparison of no values | Never exact and never a pass. | `test_a_comparison_of_no_values_is_never_exact` |
| A stub that is wrong by one unit in the last place, and by the sign of zero | Both differences reported, with year, field and both values. | `test_a_wrong_stub_is_caught_to_the_last_bit` |
| Infinity and NaN | Refused on both sides. Python refuses and counts them. VBA reads the exponent bits from the number's bytes and refuses plus and minus infinity and a NaN of each sign (error 20701). The largest finite exponent is accepted. | `test_infinity_and_nan_are_refused_and_counted`; `test_infinity_and_nan_are_refused_by_their_exponent_bits` |
| A manifest whose field-list digest differs | The VBA side refuses it before it writes any value (error 20703): the same fields in another order, the list of another mode, and a manifest with no digest. The harness holds the digests as constants, and a test fails when they are not those of today's lists. | `test_a_manifest_for_another_field_list_is_refused_by_the_harness`; `test_the_harness_holds_the_digests_of_todays_field_lists` |
| A module with a compile error | LibreOffice hangs and the macro never starts. The macro's first act is to write a start file. The runner sees that no start file appears within the start limit (10 s in the test, 60 s by default), stops the process tree and reports a failure, not a timeout. No process is left. | `test_a_compile_error_in_any_module_is_failed_and_leaves_no_process` |
| An endless loop | A timeout at the run limit. No process is left. | `test_an_endless_loop_is_a_timeout_and_leaves_no_process` |

The figures above are from the Mac. The CI image (Linux, with the LibreOffice it installs) ran the same tests in the Calc job of pull request 471, where a missing `soffice` or a timeout is a failure, and they passed. No timing or count from that run is recorded here. The harness does not run in Excel. In Excel for Mac 16.118 `Line Input` ends a piece at LF and keeps a CR before it, and a CR alone ends no piece ([measured](../development/excel-digits.md)); the harness reads every file through `ParityCodec_ReadLines`, which splits whatever `Line Input` returns again at LF and drops a CR before it, so LF and CRLF files read alike. A line ended by CR alone is not split, a named limit: no writer of the files the harness reads ends a line that way (`test_the_line_reader_reads_lf_and_crlf_files_alike`, `test_no_harness_module_reads_a_file_by_line_input`). The first step named above, the rerun of S3, S4 and S6 on the CI image, has not been done: the harness's stub is not the S4 generator or the S6 kernel.

### Skeleton results

[The engine skeleton](#the-engine-skeleton) ran in LibreOffice 26.8.3.1, headless, on macOS, on December 16, 2026, one process at a time. Its kernel is a stub, so nothing here is a financial result.

| What ran | Result | Evidence |
| --- | --- | --- |
| The port-rule lint on all nine modules (six engine, three harness) | 0 findings. No module is marked as not written. Left to review: 13 rules, 76 listed sites (EngineInputs 14, EngineKernel 10, EngineSheetRead 3, EngineRunner 15, EngineWriter 9, ParityCodec 19, ParityHarness 4, ParityLoader 2, EngineTypes 0). The old runner is excluded: the rules would find 54 things there. | `python tools/vba_lint.py`, with `--review-sites` for the list |
| The 18 run-state cases on the fixture workbook | 18 passed. Every cell of every saved copy is compared, and every sheet must keep its protection. | `test_engine_state_calc` |
| A cell of every kind in the driving inputs | 10 cells (two logical values, the texts and numbers that read the same, a blank, an empty text and a date): each shows the marker of the kind the reader loads, and no two share a segment. | `test_every_kind_of_cell_shows_the_marker_of_the_kind_the_reader_loads` |
| The sheet reader on 2,001 doubles | Every cell loads as its own type. LibreOffice holds all 2,001 exactly, and one `Range.Value2` returns 2 changed: negative zero as zero, and the double next above one as one. Any other change fails the test. | `test_the_sheet_reader_loads_every_cell_as_its_own_type_and_every_number_exactly` |
| The typed input store, through the loader mode | 2,012 cells in 3 blocks (numbers, texts, blanks and both flags) came back with 0 lines changed. A text cell read as a number is an error, not a zero. | `test_every_block_passes_the_typed_store_unchanged`; `test_a_cell_read_as_another_type_is_an_error_not_a_zero` |
| The status formulas | `none`, `current` and `stale` for the base result; the market batch `current` only under a `current` base with the same context; the engine version is part of the live context. | `test_engine_status_formulas` |
| The four kernel modes `base`, `audit`, `paths` and `full` | Each fails, and only because the mode is not built. Four tests are expected failures until the kernel exists. | `test_engine_kernel_parity`, [the red tests](#the-tests-that-stay-red-until-the-kernel-exists) |

The skeleton's Calc tests have not run on Linux. This pull request's CI run is the first.

Excel for Mac is the authority for the Runner and the Writer. An earlier commit of the skeleton, with 11 of today's 18 cases, ran through the Mac driver in Excel 16.115 on December 15, 2026, and all 11 passed. That receipt does not verify for this code, because a receipt verifies only for its own commit and sources. The receipt for this code:

On commit `2df728a7` (the commit after it changes only this paragraph), Excel for Mac 16.115.26112915 on macOS 26.7.3 (arm64), started cold, passed 18 of 18 run-state cases: 16,568 cells compared with 0 differing; 6 settings and the protection of 13 sheets were the same after every run as before it; the cursor was not checked; Excel's own save changed 1 module, the old runner `MarketRiskRunner`, and no engine or harness module; the receipt verified against that commit. No parity run is in the receipt, because the kernel is a stub.

### Facts results (K-3)

Plan unit K-3 ports the facts to VBA: `EnginePlan` reads the eight input blocks of the typed store into typed arrays and refuses a block out of place, a label that differs or a number where none belongs; `EngineFacts` computes each year's facts, the opening position, the assumptions and the computed law cells; `EnginePolicy` computes the 54 federal policy values of a year, as `TaxTables.for_year` quotes them. Every procedure names the Python function it ports. The harness module `ParityFacts` runs them on each household of the facts fixture and writes every value through the exact transport, keyed as the expected file is: path, year, field. They ran in LibreOffice 26.8.3.1, headless, on macOS, on December 17, 2026, one process at a time.

| What ran | Result | Evidence |
| --- | --- | --- |
| The facts of every household of the fixture | 67 households (52 recorded, 3 older-layout, 12 constructed), 608,456 of 608,456 values compared, 0 differing, 0 missing, 0 extra, 0 repeated, and 29 refusal cases with 0 answered differently, in 99 s on a machine running other work, under the 300 s limit, in one LibreOffice process | `test_the_vba_facts_equal_python_for_every_value_of_every_household` |
| 31 seeded VBA mutants on 16 households | Each fails, by the fields it moves, in exactly the households named, with at least one for each rule class of the design (a year off by one, `Int` for `Fix`, negative zero, a swapped spouse row, a dropped Rules flag, a present flag ignored, a division regrouped, a `Long` for a `Double`, a constant of the wrong group, a sum in another order, a wrong code). Most are caught by one or two households of the whole fixture, so naming them makes each such household required. Eight are caught only by the households built for one rule: the early-withdrawal age test at exactly 60 and the window's five years, the asset mix summed in reverse, a surcharge tier times 12 regrouped, a rate step written `-(prior - rate)`, and three reads of the unpublished tables. About 24 s a mutant on that machine, 13 minutes in all | `test_a_port_wrong_by_one_seeded_change_fails_by_the_field_it_moves` |
| The port-rule lint on 14 modules | 0 findings; 117 review sites, 41 of them new: 29 in the facts modules (20 `ReDim` with explicit bounds, 18 of a module array and 2 of a local array; 7 divisions, 3 by one plus a rate that is refused earlier unless it is above -100%, 2 by the literal 2 (one halves a unit to build the largest double for the finite test of an inflation rate, once a run) and 2 by `MonthsInYear()`, which is 12; `Fix` in the whole-number rule and `CLng` on a value already whole), and 12 in the harness (two entry points under rule 17 and `ParityLoader_ReadBlocks`, a helper that traps no error and is called only under an entry point's trap; the line reader `ParityCodec_ReadLines` and `ParityCodec_PieceLines` under rule 17, with six `ReDim` of local or parameter arrays, one of them the answers to the refusal cases; one `CLng` of a whole year) | `python tools/vba_lint.py --review-sites` |
| The refusals both engines share | 29 cases ride in the fixture, each one file of blocks with one number put into it, and the harness answers them after the households. Python refuses 24 and builds facts for 5, and the VBA facts answer all 29 the same way: a Samples rate, or the entered rate, that is not finite or not above -100%; a coverage choice of -1, 2.5 or 5; an account owner of 0, -1, 3, 1.5 or NaN; an opening year of 2025; a Samples block one rate short or long; a blank or text in an Inputs row and a blank law cell. The reason is the same text for 21 of the 24. For the other three (a blank or text where a number belongs) the VBA engine names no row or cell, because port rule 16 keeps the kernel from turning a number into text, so the fixture holds the VBA wording. Four wrong ports of a refusal each change exactly the cases named. Before this unit Python read a choice of -1 as Marketplace and 2.5 as Other, an owner of 0 as the spouse and of -1 or 1.5 as the primary, and stopped on an owner of 3 with an index error and on an entered rate of -100% with a division by zero; no household of the fixture or the record holds such an input (owners: 63 primary and 4 spouse; entered rates from 0 to 5%), so no fact moved | `test_vba_refuses_what_python_refuses_with_the_same_reason`, `test_python_answers_each_refusal_case_as_pinned`, `test_no_household_holds_an_input_the_new_refusals_refuse`, `test_an_entered_rate_that_is_not_finite_or_not_above_minus_100_percent_is_refused`, `test_the_account_owner_must_be_the_primary_or_the_spouse` |
| Overflow on the fixture's extreme values | None can overflow, by bound: the money-input cap admits at most 10^12 dollars an entry and 8 x 10^12 for a year's one-time expenses, and refuses a plan above either before any fact is built. The extreme household holds exactly those bounds: the cap in Inputs rows 122 and 127 is only copied into the opening facts; the cap in rows 36 and 44 and the expense bound are multiplied by one index below 2 and at most one such amount enters a sum, so every fact stays below 10^14; the smallest double and negative zero only get smaller, and an underflow is no error in VBA. Before the cap this household held 10^300 and the largest double; the VBA side of the cap lands with K-4, so until then only Python refuses such a plan | `test_no_fact_of_the_extreme_household_can_overflow` |
| The Mac facts route, with LibreOffice in Excel's place | `tests/engine_facts_mac.py --calc` packages the test workbook, exports the fixture, runs `ParityFacts_RunIn` from the module text packaged in the workbook and compares: 67 households, 608,456 values, 0 differing, 29 refusal cases answered as Python answers them, in 150 s with the no-Calc suite running beside it; its receipt is refused only because its host is not Excel | `test_every_value_is_equal_and_only_the_host_is_refused` |

What the parity proves: for every value the fixture holds, the VBA facts and Python's are the same double, on two paths per household, through the same input blocks. The counts in this section are K-3's; [K-3p](#confirmed-payroll-results-k-3p) adds four households and the payroll values. The constructed households take the branches of `facts.py` no recorded household takes. The branch arms still untaken are named in the fixture's coverage test with their reason: the refusal of an older layout, `saved_rows`, the `end_age` override, an empty price path and a plan year at step 0. Two arms of the VBA port are for a plan year before 2027, which no household has: the premium contribution bands of row 204 in `EnginePolicy`, and the Roth phase-out rows 256 to 259 with rows 61 and 62 times the tax index in `EngineFacts` (`test_the_vba_arms_no_plan_year_reaches_are_named`). A wrong port on a branch no household takes would still pass.

Every seeded change is kept beside the test, in `tests/engine_facts_mutants.py`: 103 of them, each one text of one module replaced by another, with what each must end as. A review run takes them all over the whole fixture and fails for any that ends another way, by label (`python tests/engine_facts_mutants.py OUT_DIR`, then `--check OUT_DIR`; the same run is `test_every_seeded_mutant_ends_as_named_on_the_whole_fixture` with `ENGINE_FACTS_ALL_MUTANTS=1`). Its last run, on the 67 households: 80 fail by field, 1 by values written under other keys (a plan that starts in another year) and 1 by a refusal, 82 caught; 21 pass, 12 of them equivalent at the facts boundary (`EQUIVALENT`) and 9 gaps a wrong port could pass through (`GAPS`). The run before it took 81 changes over 62 households and left 11 gaps. Four of those are closed by the households built for them: the asset mix summed in reverse, a surcharge tier times 12 regrouped, a law rate step written `-(prior - rate)`, and the early-withdrawal age test at exactly 60. Seven remain, each named with the input that would catch it: `max(core - fixed, 0)` with its arguments swapped and four dropped `+ 0`, which differ only on a negative zero no fact produces; text compared without case; and an uncovered older single filer. Two are new and are the arms no plan year reaches: the premium bands and the Roth phase-out rows of a year before 2027. The run takes about 80 minutes of LibreOffice (131 runs), so pull requests run 31 of the 103; the whole run is made by hand after a change to the fixture or a facts module, and no CI job makes it.

What it does not prove:

- Excel. Excel not yet run on these modules: the facts have not run in Excel for Mac or on Windows as they stand, so how Excel computes them is unmeasured. Once a receipt of `tests/engine_facts_mac.py` verifies, it proves that Excel for Mac, at the build the receipt names, gives the same double as Python for every one of the 608,456 values (656,842 with K-3p's households), with no run-time error (an overflow included) in any household, and answers the 29 refusal cases as Python does; Windows stays unproven. Run since, for K-3p's 71 households: see [K-3p](#confirmed-payroll-results-k-3p).
- Linux. The figures are from the Mac. The CI image runs the same test in its own job, `engine_facts_calc` (60-minute limit; it ran in `published_workbook_calc` until K-3p), where a missing `soffice` or a timeout fails, but its time on the hosted runner is not yet recorded: no hosted run has been made since.
- The raw-sheet reader. The facts read the typed store, filled by the harness from text files. Filling it from the workbook's sheets, with the 15-digit and `Range.Value2` limits [rule 8](#parity-contract) names, is left for the cutover unit (K-6).
- The state policy. `EnginePolicy` ports the federal quote; the state tax is computed later by the kernel.
- Every refusal. The 29 cases are the refusals of the facts. Three differences between the engines are known and not closed: a money input above the cap is refused by Python alone until K-4 ports the cap; a blank divisor in the life-expectancy table is refused by both, by Python as "The distribution period" and by VBA with its law-cell reason; and a blank cell in a divisor row no year reads, or a blank direct Roth cell, stops Python with a `KeyError` and is not refused in VBA. No household holds any of them.
- The reader's own steps. The parity starts from a normalized Plan block: `plan_inputs.py` has already made row 55 the share times row 44, read an unused blank as 0, zeroed the dormant rows of the Single profile and row 128 outside California, defaulted row 132 to row 14, checked each range, and derived `dated_history` from row 138. None of that is ported or compared here, and `EnginePlan_Has` treats a row 130, 131 or 132 that is present and blank as absent where Python refuses it. These are verification criteria of the cutover unit (K-6).
- The Mac route's run. `tests/engine_facts_mac.py` is built: it packages the harness beside the engine modules into a test workbook, exports the fixture into Excel's container, calls `ParityFacts_RunIn` through the state cases' launcher (`facts` action) and writes a receipt whose `--verify` requires Excel for Mac, this commit, these files, 67 households, 608,456 values (71 and 656,842 with K-3p's) and none differing, missing, extra or repeated, no household error, and the 29 refusal cases answered as Python answers them, and recomputes the counts, differences, refusal answers, outcome, fixture digest, workbook digest and module text from the files saved beside the receipt. The host's name and build are the run's own statement: no saved file shows which host wrote the values. Every step but Excel itself is tested; the receipt does not exist until the owner runs it in Excel.
- The eight blocks in the product's sheet read. `EnginePlan_Load` takes the eight blocks in a fixed order, but `EngineSheetRead` and `tests/engine_fixture_workbook.py` still name four (`ENGINE_BLOCK_TOTAL` is 4: Plan, Market, View, Samples), so the store the product fills today would be refused. Only the harness fills the eight blocks; the Mac route fills them from the fixture files too, so it does not need the sheet read. Deferred to the cutover unit (K-6).

### Confirmed payroll results (K-3p)

Plan unit K-3p ports confirmed payroll, `annual_payroll.AnnualPay`, to the VBA facts before the funding kernel needs it. The Python engine takes a dated payroll receipt for every working year (`AnnualModel(..., confirmed_payroll=...)`) and binds each to the year's facts. The VBA engine reads the same receipts from an optional ninth input block, `Payroll`: one row for each confirmed year, 35 columns, every amount in whole cents. `EnginePlan` loads the block and refuses a row out of order or a block that names two states; `EngineFacts` makes Python's checks in Python's order with Python's reasons and computes the 14 payroll values of the year (the 11 fields of `AnnualPay`; the Roth deferral is two values and the fixed employer deposits a present flag and two amounts). The registry gains the group `payroll` (198 fields in all). A plan with no `Payroll` block has no payroll values, as before. The figures below are from LibreOffice 26.8.3.1, headless, on macOS, on December 17, 2026, after the merge with K-3's review fixes (67 households, 608,456 values and 103 seeded mutants before the payroll households).

| What ran | Result | Evidence |
| --- | --- | --- |
| The facts of every household of the fixture | 71 households (52 recorded, 3 older-layout, 12 constructed, 4 with confirmed payroll), 656,842 of 656,842 values compared, 924 of them payroll values of 33 confirmed years on two paths, 0 differing, 0 missing, 0 extra, 0 repeated, in 81.8 s, under the 300 s limit | `test_the_vba_facts_equal_python_for_every_value_of_every_household` |
| The block holds everything payroll depends on | Payroll values computed from the `Payroll` block and the facts alone equal the ones `AnnualModel` binds from the receipts, bit for bit, for the 4 payroll households on both paths; the confirmed years are the working years (24, 5, 1 and 3) | `test_the_block_alone_gives_every_payroll_value`, `test_payroll_values_exist_under_confirmed_years_only` |
| The wage rule | Python matches the receipt to projected wages rounded to cents half-up on the number's shortest text (`_cents`). VBA has no such text in the kernel, so `WageCents` finds the cents by comparing the double with the half-cent bounds. It gives Python's cents on 40,468 wages, the bounds and their neighbours among them; rounding the double's product by 100 differs on 656 of 20,234. One household's wage sits on such a bound (41,800.005). The rule holds below a trillion dollars, and both engines refuse a wage at or past it | `test_the_wage_rule_gives_the_cents_python_gives` |
| 13 seeded VBA mutants of the payroll values, on the 4 payroll households | Each fails, by the payroll values it moves, in exactly the payroll households named: a deduction left in a wage base, a tax or a charge dropped from a sum, the California add-back outside California, the spouse's amount stored as the primary's (Roth deferral, fixed deposit), the present flag never set, cents passed on as dollars, the match added to the deferral, and a sum that counts the primary only (health savings deposit, federal wages, California wages, traditional deferral). Every payroll value is moved by at least one. They are seeded in `tests/engine_facts_mutants.py` with K-3's (119 in all) and run after K-3's 31 pinned mutants; the whole module took 1,110 s | `test_a_port_wrong_by_one_seeded_change_fails_by_the_field_it_moves` |
| 4 seeded VBA mutants that break a check or read a blank | Each stops the households it breaks, by name, with the reason: the wage rounded from its double (the household on the half-cent bound), the spouse's cells read from the primary's columns (the three joint households), a spouse's blank California wages read as a number (the Californian couple), and K-3's price index one year short, which moves the projected wages of the three households with more than one working year. The facts mutant test runs that last change on the 16 households without payroll | `test_a_port_that_breaks_a_check_stops_the_household_by_name` |
| The Mac facts route, with LibreOffice in Excel's place | 71 households, 656,842 values, 0 differing, in 80.8 s, and the 29 refusal cases answered as Python answers them; its receipt is refused only because its host is not Excel | `test_every_value_is_equal_and_only_the_host_is_refused` |
| The Mac facts route in Excel for Mac (16.118.26121439, arm64, December 18, 2026, at commit 4373ad98) | 71 households, 656,842 of 656,842 values compared, 0 differing, 0 missing, 0 extra, 0 repeated, no household error, in 6.1 s; the 29 refusal cases, 0 answered differently from Python. The receipt's 15 module hashes and 5 source hashes equal those of every later commit of K-3p, whose changes are the workflow, the tests of the workflow and the records | `python tests/engine_facts_mac.py --verify RECEIPT` (receipt kept outside the repository, `private/v18-evidence/k3p-facts-mac-receipt-4373ad98.json`; `--verify` names one commit) |
| The refusals both engines share | Each of 22 changed receipts (another state, year, quote year or filing status; wages, ages, an owner, a plan flag or a fixed deposit that do not match; a year missing or added; pay of a trillion dollars for either owner) is refused by the VBA facts with the reason Python gives, and each of 2 changed blocks (rows that name two states, one year in two rows) with the reason of the Python block reader; the unchanged household is not refused. Seven of the receipts isolate one condition of a check: undone, the receipt is accepted | `test_python_refuses_each_case_with_its_reason`, `test_each_isolating_case_is_refused_by_one_condition_alone`, `test_vba_refuses_each_receipt_python_refuses_with_the_same_reason` |
| 9 wrong ports of a check | Each has one condition dropped or read from the other owner (the four conditions of the fixed-deposit posting, the spouse's committed additions, the primary's age, a row past the last working year, the spouse's wage limit, the one state of the block) and changes exactly the answers named: eight cases are no longer refused, and one is refused for another reason | `test_vba_refuses_each_receipt_python_refuses_with_the_same_reason` |
| The port-rule lint on 14 modules, again | 0 findings; 125 review sites, 8 of them from the payroll port: 5 `ReDim` of module arrays with explicit bounds (3 in `EnginePlan`, 2 in `EngineFacts`), 2 divisions (cents by the literal 100, and the half-cent bound by the literal 200) and the `Int` of the wage rule | `python tools/vba_lint.py --review-sites` |

Where the engines differ, by name:

- An empty mapping. Python tells `confirmed_payroll={}` from none; a block with no rows has no form, so the fixture writes no block for it. A plan with no working year needs no receipt in either engine.
- A money cell that is not whole cents below 10^15. Python's receipts hold integers of any size; a block cell is a double. The VBA engine refuses such a cell ('A payroll amount must be whole cents below 10^15.') and the exporter refuses to write one (2 cases, VBA only: half a cent, sixteen digits).

The state is the block's in both engines: Python's block reader and the VBA plan loader each refuse a block whose rows name different states ('The Payroll block must name one state.'). No VBA module holds the plan's own state, so the route that fills the block from the sheets (K-5d) must write the plan's state into every row.

What it does not prove:

- Excel on Windows. Excel for Mac has run the facts of the 71 households (above); Windows has not.
- The gaps of the review run. The review run was made in full at commit 4373ad98, on the 71 households, in a fresh folder: 119 of 119 seeded mutants run, 93 fail by field, 1 by values under other keys and 4 by a refusal (98 caught), 21 pass as named (12 equivalent, 9 gaps), 0 ended another way (`python tests/engine_facts_mutants.py --check OUT_DIR` prints these counts and exits 0). The 9 gaps are wrong ports it lets through, each named in `GAPS` with the input that would catch it; a port wrong in one of those ways would pass.
- The time on the hosted runner. Pull requests run the facts in Calc in `engine_facts_calc`, a job of their own with a 60-minute limit: about 21 minutes on a Mac (the export module's Calc tests about 1,087 s, the payroll module's about 120 s, and one test of the Mac route), about 32 minutes if the hosted runner is 1.5 times slower, as it was on the parity step, so a margin of about 28 minutes less the setup (Python and Calc installed), not yet measured there. They left `published_workbook_calc` (90-minute limit), whose last hosted run took 79.4 minutes without them (run 49994636277): with them it would have taken about 100 to 110.
- A route from the sheets. Payroll has no cell in the workbook; only the harness fills the `Payroll` block. Python's own route is the test interface too.
- The funding kernel's use of payroll. K-3p computes the year's payroll values and offers them to the kernel (`EnginePlan_PayrollTotal`, `EngineFacts_PayConfirmed`, `EngineFacts_Pay`). The opening state's `workplace_years` (Inputs rows 93 and 94 under confirmed payroll) is state, not a fact, and is left to K-5d.

### What LibreOffice cannot show

- **Overflow.** `Long * Long` becomes a `Double` without error. Excel raises error 6.
- **`LongLong`.** Not available.
- **Speed.** Excel VBA ran the kernel 22 to 28 times faster than headless LibreOffice.
- **Excel's own behaviour.** The editor's rewriting of long literals, events, undo and Excel's math functions.
- **What the run-state cases do not show in LibreOffice.** The cases run there on every pull request, and these still need Excel:
  - A write to a protected sheet. LibreOffice lets a macro write to one, so the cases pass there even if the Writer never unprotects.
  - The detailed protection settings. LibreOffice has no `Protection` object. The Writer reports that on every run there, and the cases require that note. In Excel the same note means the read failed.
  - An input cell that holds a calculation error. LibreOffice reads it as a number.
  - Excel's settings: calculation, events, screen updating, the status bar and the cancel key. Nothing compares them in LibreOffice.
  - What `Range.Value2` returns. In LibreOffice it changed 2 of 2,001 doubles ([parity rule 8](#parity-contract)).

LibreOffice is stricter than Excel in two ways, which is why port rules 10 and 12 exist: it folds constant expressions to 16 significant digits, and it raises Overflow on infinity.

Linux was not tried. All LibreOffice runs were on the Mac. Using LibreOffice for CI does not make it a supported way for users to calculate. That part of the plan's recommendation on support (A5) is unchanged and still to be confirmed. The owner settled the Windows part: [see the Windows trial](#the-windows-trial).

### What the Mac must show

"Excel for Mac is the authority" needs an action, or it is only a phrase. The action:

- Every engine pull request that touches integer arithmetic or the kernel includes a recorded Excel for Mac fixture run.
- The record names the Excel build and gives the counts: fields compared, fields that differ, and the paths run.
- The run uses the existing drivers: `tests/shared_state_mac.py`, which already records the Excel build, and `tests/mac_funding_proof_driver.py`. `tests/six_state_release_matrix.py` stays the release-time matrix.
- Today the owner runs these drivers by hand. Nothing in CI can run them.

For the Runner and the Writer the driver is `tests/engine_state_mac.py`. It builds the fixture workbook, takes the 18 run-state cases through Excel one workbook at a time, and writes `receipt.json`:

```sh
PYTHONPATH=tools:tests python3 tests/engine_state_mac.py OUT_DIR
PYTHONPATH=tools:tests python3 tests/engine_state_mac.py --verify OUT_DIR/receipt.json
```

The receipt holds:

- the commit, the Excel build, the macOS build and the architecture;
- the SHA-256 of every module source, of the four files that decide what a case is (the cases, the driver, its script and the fixture builder) and of each fixture workbook;
- for each case its id, its invariant, its result, the cells compared, the cells differing and any failure;
- whether Excel's settings and each sheet's protection were the same after every run: the six settings compared, the one not checked (the cursor, which the script cannot read) and every differing line with its value before and after;
- the name of every packaged module that Excel's own save changed;
- the 16 untested items;
- the parity counts, which are zero while the kernel is a stub.

`--verify` exits 0 only for a receipt of this commit and these files in which every case passed with cells compared and no failure listed, the settings and the protection of all 13 fixture sheets were compared and restored, Excel's save changed no module but the old runner (which it is known to re-case), and the parity counts are the stub's. `test_engine_state_mac` checks the driver and the verifier on any machine, against receipts written out by hand. It does not start Excel.

CI runs the same cases in LibreOffice. [What only the Mac run shows is listed above](#what-libreoffice-cannot-show). [See where each invariant can be tested](#where-each-invariant-can-be-tested).

### The Windows trial

Owner decision of December 15, 2026, after the review. No Windows machine is available, so nothing in v1.8 is tested on Windows before release. The documentation says that Excel for Mac is the tested platform and that Windows is untested. A trial participant will test v1.8 on Windows when it is released.

The trial must check three things, and report the Excel version, build and whether it is 32-bit or 64-bit:

1. **The parity self-check on the reference words.** The VBA generator must reproduce the committed 32-bit reference words exactly. Those words are free of the math library, so they are a fair reference on any host ([parity contract](#parity-contract), rules 3 and 9). The report gives the count of words compared and the count that differ.
2. **Undo behaviour.** Type an input, press Calculate, then undo. The report says what the Edit menu offers and what changes. Microsoft documents that a macro clears the undo history in Windows Excel; the trial shows what a user sees.
3. **A full Calculate.** The base plan, then 1,000 pairs and the stresses, to the end without an error. The report gives the states shown, the time, and any overflow or compile error.

What the trial cannot show: exact equality with the shipped values on fields that depend on the math library, because those values were written on a Mac. A difference there on Windows is expected to be possible and is not by itself a defect. The self-check and the trial's record format are not built.

## Spike measurements

Excel runs used Excel for Mac 16.115.3 (build 16.115.26112915) on macOS 26.7.3, Apple M5 Pro, 24 GB. LibreOffice runs used LibreOffice 26.8.3, headless, on the same machine. The machine was not idle during Excel timing: the load average was 2.6 to 4.4 (reported by the run; output not kept). The times are indicative. A hosted CI runner is slower than this machine, and no time was measured on one.

### S1 Walk, exact arithmetic

| Measure | Result |
| --- | --- |
| Named cases compared with the reference enumerator (verdict, request, margin, request below) | 39. 38 agree. The one that differs is the plan's `1e-6` rule, tested on purpose: the walk with that rule answers 75,000 where the strict enumerator answers 75,001. |
| Random piecewise margins agreeing | 2,000 of 2,000 |
| Walk quotes per year | 1 to 7, median 4. Largest in the random cases: 15. |
| v1.7 Python cent selector | 41 to 127 quotes, measured on 6 of the named cases |

The cases were small fictional years in exact fractions. They covered the plan's $60,000 examples, quadratic pieces, hand-priced Oregon cutoffs, loss sales, both account orders, capped conversions, Marketplace bands and two-cutoff pieces. The real tax engine and the audit cases were not tested in S1.

### S4 Generator

The generator is `xoshiro128**` 1.1. Each trial's four state words come from a seed counter, `(seed + (4 × (trial − 1) + word) × 0x9E3779B9) mod 2^32`, passed through the MurmurHash3 finalizer. A uniform is `(output + 0.5) / 2^32`. Normal draws come from Box-Muller pairs. One year uses 6 words. Trials 1,001 to 2,000 reuse streams 1 to 1,000. The full chain is 750,000 words.

| Host | Result |
| --- | --- |
| LibreOffice | Words and normals bit-identical to Python for seed 2026 over all 750,000 words. For six other seeds, 3,000 words each (4 trials). 0 differences against the real `Random_Numbers` formulas on 4 trials. |
| Excel for Mac | Six checksum lines pass. 15 of 16 dump files byte-identical to Python; the 16th differs only in `CStr` text. On a copy of the real workbook, trials 1, 2, 500 and 1,000: 0 words, 0 uniforms and 0 normals differ (reported by the run; output not kept). |
| Excel math functions | VBA `Log`, `Cos`, `Sin` and `Sqr` equal worksheet `LN`, `COS`, `SIN` and `SQRT` on 100,000 uniforms, with 0 differences (reported by the run; output not kept) |

One million words in Excel took 2.3 s in the portable form. A faster form that keeps the state in 16-bit halves took 0.49 s, and a `LongLong` form took 0.36 s (both reported by the run; output not kept). The `LongLong` form was not compared word by word and breaks port rule 4. In LibreOffice a word took 50 to 90 microseconds.

The shipped workbook holds no cached draws (`Risk_Trials!B3` is 0). Reference words for the generator must come from Python.

### S2 Kernel, v1.7 selection

A hand port of the annual calculation, the v1.7 grid-and-bisection selection, settlement and the federal tax charts. Texas Example, 60 years.

| Compared with Python | Values | Not bit-identical |
| --- | ---: | ---: |
| Base plan: 96 audited ledger fields × 60 years | 5,760 | 0 |
| 1,000 pairs: first failure age and real ending balance | 2,000 path runs | 0 |
| Audited market trials: 96 fields × 60 years × 48 runs | 276,480 | 0 |

In LibreOffice these three results were reported by the run; only the timing file of the full run was kept. In Excel for Mac the same comparisons were rerun with 0 differences ([S7](#s7-excel-for-mac)).

Both engines found the same failures: 4 under fixed spending and 1 under flexible spending.

| Speed | Per path | 2,033 paths |
| --- | ---: | ---: |
| Headless LibreOffice | 198 ms | about 403 s (2,000 runs took 396 s) |
| Excel for Mac | 8.6 to 8.8 ms | about 18 s |
| Python | 4.6 ms | not applicable |

The kernel priced 911 quotes per path. Years that needed bisection made about 1.6 million of the 1.82 million quotes.

### S6 Walk on real years

The walk in floating point on the real federal quote, Texas Example.

| Measure | Result |
| --- | --- |
| Years agreeing with whole-dollar enumeration | 7,360 of 7,360 sampled: the 60 base years, all 300 years of the 5 failing runs (26 unfunded), 6,000 random draw years and 1,000 random years of any kind. 393.7 million requests were priced. |
| Against the v1.7 selection, all 120,060 years | 88,392 both zero. 31,642 where the walk's draw is the mandatory amount plus the v1.7 discretionary amount rounded up to a dollar. 26 unfunded with the same request. 0 anything else. |
| Selection quotes in a draw year | Walk: median 5, 95th percentile 6, maximum 9. v1.7: 51, 51, 51. |
| Selection quotes per path | Walk 120.5. v1.7 850.7. Settlement adds one quote per year to each. |
| Years that took a second conversion pass | 0 |
| Requests moved down a step, and predicted requests that failed their full quote | 0 and 0 |
| VBA walk against Python walk | Bit-identical: 5,760 base values, 2,000 ages and balances, 276,480 audited values |

| Speed | Per path | 2,033 paths |
| --- | ---: | ---: |
| Headless LibreOffice | 85 ms, 2.3 times faster than S2 | about 173 s (2,000 runs took 171 s and 169 s) |
| Excel for Mac | 3.0 to 3.1 ms | about 6 s |

What a quote cost, on one benchmark year priced 100,000 times:

| Host | Plain quote | Quote with slope and distance |
| --- | ---: | ---: |
| Headless LibreOffice | 150 microseconds | 340 microseconds |
| Excel for Mac | 7.0 microseconds | 8.6 microseconds |

In LibreOffice the timer counts whole seconds, so the two LibreOffice figures are coarse. From them the run's log estimates that quotes were 38% of the run: 65.2 s of the 171 s for 2,000 runs, with 105.8 s for the rest of the kernel. That is an estimate from one benchmark year, not a measurement of the run.

Years with no draw price the plain quote twice, once to select and once to settle. That can be removed.

**Figures moved by whole-dollar requests,** Texas Example:

| Figure | v1.7 selection | Whole-dollar walk |
| --- | ---: | ---: |
| Base plan real ending balance | 1,957,047.44 | 1,957,047.35 |
| Fixed and flexible success counts (996 and 999 of 1,000) | unchanged | unchanged |
| Failing trials and first failure ages | unchanged | unchanged |
| Market real ending balances | | shift of −1.65 to +0.17 real dollars, median −0.11 |

S6 did not test jumps and cent edges, Marketplace quadratic pieces, state tax, conversions and the retry, account order 2, joint filers, a positive alternative minimum tax, or stresses. [S8 reached most of these in Python](#harder-plans-spike-s8). Stresses remain untested.

### S7 Excel for Mac

S7 repeated S4, S2 and S6 in Excel and ran the trigger test. The kernel was bit-identical to Python in Excel on 5,880 base values (96 fields plus the real balance and the shortfall, × 60 years), 2,000 ages and balances and 276,480 audited values, three runs each. The other S7 figures are in the sections above. Driving Excel from a script added about 0.19 s per macro call, which is not engine time (reported by the run; output not kept).

### Law fixtures

The law fixtures were checked against saved copies of official sources on December 15, 2026. The first check covered the 24 fixtures of that time: 24 matched and 0 differed, three of them with a stated qualification. The owner then decided that fixtures are confirmed from the documentation links. No person signs each one.

`tests/reference/law.json` now holds 31 fixtures. Each names its document, section, link, file hash and a short quote.

| Status | Fixtures | Meaning |
| --- | ---: | --- |
| `verified` | 23 | The value was read in the source for the stated year. |
| `confirmed_indirectly` | 6 | Official sources support the value, but it was not read as a final figure for the stated year. The fixture says how. |
| `verified_other_basis` | 2 | Read in the source, but the owner chose another publication. These are the Legislative Revenue Office's Oregon figures, 5,820 and 263, kept only to reproduce v1.7.0. |
| `repo_asserted` | 0 | Only repeats a line of the repository. None is left. |

- Seven quantities are named as not yet fixtured. Each entry says what rests on it.
  - The Social Security benefit base and adjusted base amounts for 2027. No 2027 document exists. `cash.py` E4 and E5 price 2027 with the 2026 fixtures.
  - The Oregon 2027 chart, standard deduction and exemption credit. No 2027 schedule was found. `cash.py` H3 and E8 price 2027 with the 2026 fixtures.
  - The Oregon Single chart's base tax at the third and fourth brackets. No reference equation rests on it: `cash.py` prices joint Oregon returns only.
  - The Oregon Single standard deduction, 2,900 at the Department of Revenue. The statement that the planner prices Single 10 too high rests on it.
  - The federal senior deduction of 6,000 and who is eligible for it. The audit value 3,980 for `edge/senior` rests on it.
  - The 2027 Medicare Part B and Part D income-related monthly amounts and the Single income tiers. The settled audit value 1,189.20 for `control/medicare` rests on them.
  - The 2027 health savings account contribution limits, 4,500 self-only and 9,000 family. The settled audit value 4,500 in `age/excess` and `other/health` rests on them.
- The three Social Security amounts 25,000, 34,000 and 44,000 now rest on Publication 915 (2026), as the joint base amount of 32,000 already did. The statute, 26 U.S.C. 86, is recorded as corroboration.
- The six indirect fixtures are the gain rates (for the 20% rate), the two employee payroll rates, Oregon's joint standard deduction and exemption credit on the Department of Revenue basis, and the first step of Oregon's federal-tax subtraction.
- `tests/reference/law_verification.json` is the committed copy of the check's record, 34 rows. Rows 1 to 28 come from the check. Rows 29 to 34 were added afterwards from a second reading of the saved files, and each says so in its `origin` field. It is the authority for the file hashes in `law.json`, and a test compares the two.
- Each fixture's qualification is part of the fixture. This record does not repeat them.

The fixtures and the workbook's `Tax_Tables` sheet differ in places. `tests/reference/table_differences.json` lists seven differences. The table's own rounding rule reconciles four. [The other three are expected and open](#not-yet-proven). Two are the Oregon standard deduction and exemption credit. The third is the Oregon joint chart's base tax: the planner prices 432.25 where the chart prints 432.

## Harder plans (spike S8)

S8 ran the walk on plans the Texas Example does not reach. It ran in Python only. Nothing in this section was run in VBA.

**Result: the walk agreed with enumeration on everything S8 reached.**

### What S8 did

- It loaded 24 fictional scenarios: 10 shared-state cases, 7 audit cases and 7 constructed cases.
- For each one it ran the base plan and up to 30 market paths with the walk in place of the v1.7.0 selection. It ran the v1.7.0 selection on the same opening facts for each year.
- The market paths used fixed spending only. The spending guardrail was not run on these plans.
- A plan that varies inflation ran no market paths. That is why the Kansas and Oregon shared cases have none. It leaves out a whole class of plans.
- It compared every base year, and a sample of market years, with exhaustive enumeration over whole discretionary dollars, account exhaustion points and the cents either side of each jump.
- Base plans rarely land on a jump. So S8 also ran forced tests: it took real base-plan years and changed only the year's required spending, so that the margin is zero at a chosen draw. The chosen draws were evenly spaced amounts, each exhaustion point and both sides of each jump.
- The walk's local quote was a trace of the real Python quote. [That limits what S8 proves for VBA](#schedule-format).

### Totals

| Measure | Result |
| --- | --- |
| Base years agreeing with enumeration | 937 of 937 |
| Sampled market years agreeing | 4,137 of 4,137, from 26,647 years walked. 439 million requests were priced. |
| Forced tests agreeing | 2,550 of 2,550, built from 88 base years |
| Walked years whose answer sat on a jump cent | 0 of 26,647 |
| Walked years whose answer was an exhaustion point | 0 of 26,647 |
| Walked years with a positive alternative minimum tax | 0 of 26,647 |
| Walked years that took the retry pass | 28, all in x/tx-single-retry, all unfunded in both passes |
| Requests moved down a step, and predicted requests that failed their full quote | 0 and 0, in walked years and in forced tests |
| Years returning `Needs review` | 0 |
| Paying windows without a legal request | 0 found, [within the limits of S8's sweep](#the-oracle) |
| Run-time checks, walked years | At most 1.5e-10 over 68,360 pieces |

### Forced tests by law

The forced tests ran under three laws. Two are synthetic. The first sets the alternative minimum tax exemption to zero, to make that tax positive. The second gives the California scenarios the dated 2026 California exemption credit, which v1.7.0 prices with its certified selection.

| Measure | Law as loaded | Synthetic: dated California exemption | Synthetic: AMT exemption zero | Total |
| --- | ---: | ---: | ---: | ---: |
| Forced tests | 1,363 | 313 | 874 | 2,550 |
| Met a jump | 394 | 225 | 58 | 677 |
| Answer on a jump cent | 24 | 7 | 0 | 31 |
| Answer on an exhaustion point | 189 | 7 | 152 | 348 |
| On a quadratic piece | 71 | 0 | 21 | 92 |
| Ended unfunded | 109 | 5 | 96 | 210 |
| Funded retry | 6 | 0 | 2 | 8 |
| Positive alternative minimum tax | 0 | 0 | 874 | 874 |
| v1.7.0 funded, the walk did not ([margins close to zero](#margins-close-to-zero)) | 60 | 0 | 54 | 114 |

- The tests come from only 88 base years: 4 a scenario in most, and fewer in four scenarios.
- All 8 funded retries are in one scenario, x/tx-single-aca.
- So 1,187 of the 2,550 tests ran under a law that no plan uses.

### Scenarios

"Years compared" counts the years set against enumeration, and every one agreed. Quotes are selection quotes per draw year in walked years: median, 95th percentile and maximum. Forced tests are not in this table. The features listed are the main ones the scenario reached in its base plan or its market paths.

| Scenario | State | Features reached | Base years compared | Market years walked | Market years compared | Quotes |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| shared/ca-joint | CA | Joint, mandatory amount, state tax, net investment income tax | 60 | 1,800 | 150 | 5 / 7 / 8 |
| shared/ca-single | CA | Mandatory amount, state tax, net investment income tax | 60 | 1,800 | 150 | 6 / 9 / 14 |
| shared/ks-joint | KS | Joint, state tax | 4 | 0 | 0 | 6 / 6 / 6 |
| shared/ks-single | KS | State tax | 4 | 0 | 0 | 8 / 9 / 9 |
| shared/mo-joint | MO | Joint, mandatory amount, state tax, net investment income tax | 60 | 1,800 | 150 | 5 / 5 / 6 |
| shared/mo-single | MO | Mandatory amount, state tax, net investment income tax, jumps in 7 market years | 60 | 1,800 | 157 | 5 / 6 / 8 |
| shared/or-joint | OR | Joint, mandatory amount, state tax | 36 | 0 | 0 | 4 / 4 / 4 |
| shared/or-single | OR | Mandatory amount, state tax | 36 | 0 | 0 | 4 / 4 / 4 |
| shared/tx-joint | TX | Joint, mandatory amount, net investment income tax | 60 | 1,800 | 150 | 4 / 5 / 6 |
| shared/tx-single | TX | Mandatory amount, net investment income tax | 60 | 1,800 | 150 | 5 / 6 / 7 |
| audit/edge/oregon | OR | Joint, state tax | 5 | 150 | 150 | 6 / 6 / 6 |
| audit/other/oregon | OR | Joint, state tax, unfunded years | 5 | 150 | 103 | 5 / 5 / 5 |
| audit/control/smaller | OR | Joint, state tax, unfunded years | 5 | 150 | 108 | 5 / 5 / 5 |
| audit/other/large | TX | Every year unfunded | 60 | 1,800 | 90 | 3 / 3 / 3 |
| audit/age/early | TX | Mandatory amount, net investment income tax, unfunded years | 60 | 1,800 | 210 | 10 / 15 / 15 |
| audit/age/45 | TX | Unfunded years | 60 | 1,800 | 210 | 5 / 12 / 15 |
| audit/age/cpi | TX | Mandatory amount, net investment income tax, unfunded years | 60 | 1,800 | 210 | 6 / 12 / 14 |
| x/or-joint-o2-conv | OR | Joint, order 2, capped conversion, state tax, cutoff and cap-tier jumps, unfunded years | 33 | 990 | 366 | 15 / 26 / 29 |
| x/or-single-o2-conv | OR | Order 2, conversion capped to zero, state tax, cutoff and cap-tier jumps, unfunded years | 32 | 960 | 362 | 18 / 37 / 39 |
| x/mo-joint-o2-conv-aca | MO | Joint, order 2, capped conversion, state tax, Marketplace credit and cliffs, quadratic pieces, Missouri steps, unfunded years | 37 | 1,110 | 360 | 13 / 47 / 49 |
| x/ca-single-high-conv | CA | Order 2, conversion capped to zero, state tax, exemption staircase, unfunded years | 33 | 990 | 360 | 69 / 92 / 128 |
| x/tx-single-aca | TX | Conversion made, Marketplace credit and cliffs, quadratic pieces | 39 | 1,170 | 360 | 11 / 26 / 26 |
| x/or-joint-retry | OR | Joint, conversion, state tax, unfunded years | 33 | 990 | 190 | 8 / 16 / 16 |
| x/tx-single-retry | TX | Order 2, conversion capped to zero, the no-conversion retry pass, unfunded years | 35 | 1,050 | 151 | 9 / 19 / 19 |
| **Total** | | | **937** | **25,710** | **4,137** | |

Notes on the table:

- The 26,647 years walked are the 937 base years plus the 25,710 market years.
- Florida was skipped as identical to Texas. The Kansas cases have 4 base years each.
- v1.7.0 priced 51 quotes in most draw years, and up to 65 in the two Marketplace scenarios. It priced 2 in a draw year it reports as unfunded.

### Where v1.7.0 is wrong

Across the 26,647 years walked, the walk's answer compared with v1.7.0's as follows:

| Comparison with v1.7.0 | Years |
| --- | ---: |
| Both zero | 10,463 |
| The walk's request is the next whole dollar at or above v1.7.0's | 8,188 |
| Both unfunded, with the same request | 7,898 |
| The verdict or the conversion pass differs | 90 |
| Other | 8 |

The last two rows are defects in v1.7.0. In each, the walk and the enumerator agree with each other.

- **Audit case edge/oregon, 2027.** The walk funds the year with a request of 53 dollars and a margin of 0.2025. v1.7.0 reports a request of 760 and "Unfunded". This case holds 59 of the 90 years.
- **Audit case other/oregon.** The walk funds the year with a request of 722 dollars and a margin of 0.485. v1.7.0 reports 760 and "Unfunded". This case holds the other 31 years.
- **The "later root" form.** v1.7.0's answer sits past a cutoff jump, where the margin crosses zero a second time. A smaller request before the jump already pays. One market year of x/or-joint-o2-conv: v1.7.0 chose 191,560.50 and the walk chose 190,944. The 8 "other" years are of this kind, 6 in x/or-joint-o2-conv and 2 in x/or-single-o2-conv.

The requests of 53 and 722 dollars (733 and 64 on the Department of Revenue basis, which the engine prices since unit OR-1) are computed on v1.7.0's rules and on v1.7.0's Oregon basis: the Legislative Revenue Office's 2026 figures, a joint standard deduction of 5,820 dollars and an exemption credit of 263, used for 2027. The two figures show the defect. They are not the v1.8.0 answers, for two reasons.

- **The Oregon basis changed.** The owner chose the Department of Revenue figures, 5,800 and 260. `tests/reference/cash.py` prices both cases by hand on both bases, with the arithmetic in its docstrings.
- **The senior deduction is not in these figures.** The audit register says a later fix (audit item M1) also moves those cells, and records no value after it. The hand arithmetic in `cash.py` uses a federal deduction of 36,600 dollars, the standard deduction plus the two age-65 additions. It does not include M1, on either basis.

| Case | Spending | Smallest paying whole-dollar draw, v1.7.0 basis | The same, Department of Revenue basis |
| --- | ---: | ---: | ---: |
| audit/other/oregon | 160,063 | 722, margin 0.485 | 733, margin 0.3525 |
| audit/edge/oregon | 159,600 | 53, margin 0.2025 | 64, margin 0.07 |

The Department of Revenue figures, 733 and 64, are hand-priced and checked by the reference enumerator. They are before M1. They are not the final v1.8.0 expected values, and no test may record them as such.

Forced tests show the same defects. Two counters, neither checked case by case:

- In 71 forced tests the walk's answer is more than a dollar below v1.7.0's: 44 in x/or-single-o2-conv, 16 in x/ca-single-high-conv and 11 in x/or-joint-o2-conv. This is a counter, not a verified classification as "later root".
- In 28 forced tests the walk funds the year and v1.7.0 does not: 14 each in the two Oregon audit cases.

**The effect on a plan.**

| Case | First shortfall age, base plan and all 30 market paths | Base plan real ending balance | Market real ending balances |
| --- | --- | --- | --- |
| audit/edge/oregon | 66 becomes none | 0 becomes 696.99 | Higher by 415.73 to 1,223.71 |
| audit/other/oregon | 66 becomes 67 | 0, unchanged | 0, unchanged |
| x/or-joint-o2-conv | 87, unchanged | 0, unchanged | Changed by −5.12 to +744.04 |

Every other difference from v1.7.0 is whole-dollar rounding, with the real ending balance within about 5 dollars.

### Quote counts on jump-heavy plans

Quotes per draw year. A draw year is any year that needs a draw, funded or not.

| Scenario | Median | 95th percentile | Maximum, walked years | Maximum, forced tests |
| --- | ---: | ---: | ---: | ---: |
| Shared-state and audit scenarios (17) | 4 to 10, and 3 where every year is unfunded | | 15 | 59 (shared/ca-joint). Also 22 in shared/ks-single and 20 in audit/age/early. |
| x/tx-single-aca | 11 | 26 | 26 | 60 |
| x/mo-joint-o2-conv-aca | 13 | 47 | 49 | 24 |
| x/or-joint-o2-conv | 15 | 26 | 29 | 28 |
| x/or-single-o2-conv | 18 | 37 | 39 | 44 |
| x/ca-single-high-conv | 69 | 92 | 128 | 70 |
| x/or-joint-retry | 8 | 16 | 16 | 67 |
| x/tx-single-retry | 9 | 19 | 19 | 58 |

- The forced tests reach higher maximums than the walked years in several scenarios. A maximum from walked years alone understates the worst case.
- The walk priced more quotes than v1.7.0 in 1,003 draw years: 555 of the 752 draw years on the California staircase, and 448 elsewhere. The 448 include unfunded years, where v1.7.0 prices only 2 quotes.
- A California staircase year crosses 27 to 32 exemption-credit jumps. That range comes from 16 base years. Each jump costs a right-limit quote, a left-limit quote and up to two cent quotes.
- The plan's target of a median of 8 quotes or fewer is not met on these plans. [The budgets section says what replaces it](#revised-budgets).

### What S8 did not reach

- VBA. Every S8 figure is from Python.
- An answer on a jump cent or on an exhaustion point in a walked year. Only forced tests had one.
- A positive alternative minimum tax on a real scenario. The 874 forced tests used a synthetic law.
- A funded retry on a real path. The 8 funded retries were forced tests.
- The spending guardrail. Market paths used fixed spending.
- Market paths for plans that vary inflation.
- Owned brokerage and Missouri at-par. The walk sends them to `Needs review`.
- Married filing separately, and dependents. No scenario had either.
- Market years outside the sample.
- Cent sweeps wider than S8's bounds.
- Stresses.

### Rules S8 left open, now decided

S8 raised two questions about the rules. The owner decided both on December 15, 2026.

1. **The cent grid at a jump.** S8 used cents of the discretionary request. The decision is cents of the total draw. [See the legal-request rule](#what-is-a-legal-request).
2. **Tolerance at zero.** S8 required a margin of zero or more. The decision is a margin of at least `-1e-9`, counted. [See margins close to zero](#margins-close-to-zero).

S8's agreement with enumeration holds for the rules it ran. It does not prove either decision.

## Revised budgets

The budget values are the owner's decision (A6). The owner set one on December 15, 2026, after the review: 1,000 pairs plus the stresses in 30 seconds or less in Excel for Mac. The plan's value was 120 seconds. The time is measured again once state tax and the stresses are in the engine. This record tightens no other budget. The table shows which values are now backed by a measurement.

### What the budget test enforces today

`tests/test_workbook_budget.py` reads its ceilings from `tests/workbook_budget.json`. That file has two profiles:

- `tracked` holds the released workbook to its measured size and formula figures.
- `build` holds a fresh build to its own figures.

The ceilings ratchet. The test fails when a figure is over its ceiling. It also fails when a figure is more than 2% under its ceiling, so a change that shrinks the workbook must lower the ceiling in the same pull request. In practice the `build` ceilings drop in each pull request that removes sheets or formulas, and the `tracked` ceilings change at a release.

The plan's targets in the table below are gates for the end of CP3. They are not the values in that file.

Two things are not enforced anywhere today: no test holds a time budget, the 30-second budget included, and the size of the VBA project is not measured.

### Budget by time, not by quote count

**Budgeting by time was the lead's proposal. The owner then set the time budget at 30 seconds (decision A6). The owner's decision names a time and no quote count.**

The plan set a target of a median of 8 full quotes or fewer per funded year. It is not a target in this record. Quote counts stay in the record as evidence, and each run still reports them. Speed is gated by the time budgets in the table below.

Why. The count of quotes follows the number of jumps a year crosses, not the quality of the method:

| Plans | Selection quotes per draw year, walked years | Source |
| --- | --- | --- |
| Texas Example | Median 5, maximum 9 | S6 |
| Simple plans: the shared-state and audit scenarios | Median 4 to 10, maximum 15. One audit case where every year is unfunded had a median of 3. | S8 |
| Jump-heavy plans | Medians of 11 to 18 on the Oregon, Missouri and Marketplace scenarios, with maximums of 26 to 49 | S8 |
| California exemption staircase | Median 69, maximum 128 | S8 |
| v1.7.0 selection | 51 in most draw years | S6 and S8 |

Forced tests reached up to 70 quotes, and up to 67 on a plan with no jump-heavy feature. [The full table is above](#quote-counts-on-jump-heavy-plans).

The California staircase prices more quotes than v1.7.0, and the walk is still correct there. A count target would fail that plan for the wrong reason.

What a quote costs, as measured:

| Host | Figure | Source |
| --- | --- | --- |
| Excel for Mac | 7.0 microseconds for a plain quote and 8.6 for a quote with slope and distance, on one benchmark year | S7 |
| Excel for Mac | 1,000 pairs (2,000 path runs) in about 6 s with the walk, at 3.0 to 3.1 ms per path. Texas Example. | S7 |
| Headless LibreOffice 26.8.3, on the Mac | 150 microseconds for a plain quote and 340 for a quote with slope and distance, on one benchmark year with a whole-second timer | S6 |
| Headless LibreOffice 26.8.3, on the Mac | 2,000 path runs in 171 s and 169 s with the walk, at 85 ms per path. Texas Example. | S6 |

Limits of this evidence:

- Every time above is for the Texas Example. No jump-heavy plan has been timed in VBA, because S8 ran in Python only.
- Each quote time comes from one benchmark year.
- No time was measured on the CI image or on a hosted runner.
- The staircase method in the exception register would cut the California count. It has not been built.

| Measure | v1.7.0 | Plan target after CP3 | CP1 evidence | Status |
| --- | ---: | ---: | --- | --- |
| Compressed file | 11.55 MB | ≤ 3 MB | None | Provisional |
| Formula cells | about 1.65 M | ≤ 150,000 | None | Provisional |
| Longest formula | 6,393 | ≤ 800 | None | Provisional. The v1.7.0 figure is the measured one in `tests/workbook_budget.json`. The plan said 6,615. |
| Sheets | 34 | about 25 | None | Provisional |
| Full quotes per draw year, median | about 52 | ≤ 8 in the plan. Proposed: no target, recorded only. | Selection quotes, plus 1 to settle: median 5 on the Texas Example (S6), 4 to 10 on simple plans and up to 69 on the California staircase (S8) | Evidence, not a gate. S6 in Python and VBA; S8 in Python only. |
| Full quotes per draw year, maximum | up to 124 | recorded | Selection quotes, plus 1 to settle. Walked years: 9 on the Texas Example (S6), 15 on simple plans and up to 128 on the California staircase (S8). Forced tests: up to 70. | Evidence, not a gate |
| Base plan calculation on the Mac | live formulas | ≤ 2 s | About 17 ms | Reported by the run; output not kept. S7, Excel for Mac, Texas Example, S2 kernel, small spike workbook. Provisional for the full workbook. |
| Texas Single, 1,000 pairs + 33 stresses | 1,071 s | ≤ 120 s in the plan. Set by the owner: ≤ 30 s in Excel for Mac. | About 6 s for 2,033 paths | Measured in part: S7, Excel for Mac, S6 kernel only, scaled from 2,000 path runs. Excludes path generation, stresses and the write. To be measured again once state tax and the stresses are in. |
| Slowest of the twelve cases | not re-measured | ≤ 180 s | None | Provisional. This is the plan's value. The owner's 30 s decision did not name this row. |
| CI fixture parity per pull request | not applicable | none set | About 30 s for the base plan plus a few dozen audited paths | Estimate from S2 timings in LibreOffice 26.8.3 on the Mac. Not measured on the CI image. |
| CI full 1,000 pairs | not applicable | none set | 2,000 runs took 396 s with the bisection kernel and 171 s with the walk. Generating the draws is not included and adds about a minute. | Measured in LibreOffice 26.8.3 on the Mac. Not measured on the CI image. |
| Nightly parity run | not applicable | Each shard within its own limit, 90 minutes at most; at most 10 shard jobs at once; a suite above 80% of its limit is listed as near its limit | The receipts record the seconds of each suite | Each suite's limit is in the registry of `tests/nightly_parity.py`. A suite over its limit is split into more shards. Pairs, seeds and stresses are never cut. |

Notes on reading the table:

- The plan's quote rows say "per funded year". The spikes counted per draw year, which includes unfunded years. The rows above use the spikes' unit.
- The 30 s budget applies to Excel for Mac. Headless LibreOffice does not meet it, or the plan's 120 s (about 173 s with the walk), and does not need to.
- The 30 s budget is not yet shown to be met. The measured 6 s is the Texas Example's kernel alone. No jump-heavy plan, no state tax and no stress has been timed in VBA.
- Generating the draws is not in the 6 s. At the measured 2.3 s per million words in Excel, the Texas Example's draws are an estimated extra second or less. That is an estimate, not a measurement.
- In LibreOffice a word took 50 to 90 microseconds, so the 750,000 words of a full batch take about 40 to 70 s.
- The limits that are not negotiable carry over from the plan: zero bisection steps in direct cases, zero unexplained figure differences, zero unregistered rule changes, and no unsupported case reported as funded or unfunded.

## Not yet proven

Each item is a gap a spike or the review named. None may be assumed closed.

| Gap | What is known | What is missing |
| --- | --- | --- |
| The CI image | CI installs the Ubuntu 24.04 LibreOffice package, 24.2 series. The archive package gave 24.2.7.2 in a local arm64 Ubuntu 24.04 container. The spikes ran 26.8.3 on macOS. | S3, S4 and S6 rerun on the CI image. The version on GitHub's hosted image. Whether a 53 KB module loads. Any timing. |
| The nightly parity run | Built, with four suites. Each pull request that registers a suite records a Mac receipt and an Ubuntu 24.04 x86-64 container receipt. | A run on a hosted runner, and its time there. The seven suites that later units register. |
| Port rules seen on 26.8 only | Silent `Long` overflow, constant folding, Overflow on infinity, `Option VBASupport 1`, the whole-second `Timer` | The same behaviour on the CI image |
| Windows and 32-bit Excel | Nothing was run there, and no Windows machine is available. `LongLong` will not compile on 32-bit Excel. The documentation will say Excel for Mac is the tested platform. | [The Windows trial](#the-windows-trial) after release: the parity self-check on the reference words, undo behaviour and a full Calculate. The last bits of floating-point results on 32-bit Excel. Memory use. The self-check itself is not built. |
| Another math library | `Log`, `Cos`, `Sin` and `Sqr` match Python and the worksheet on one Mac | Normal draws on any other host or processor. This is why draws are gated on the 32-bit words. |
| Linux LibreOffice | All headless runs were on the Mac, [the parity harness](#harness-results) included | The CI platform itself. The harness's first run on the CI image is the CI run of the pull request that adds it. |
| Shipped base-plan fields that depend on the math library (A10) | Decided: the Python engine writes the shipped values on the owner's Mac, base plan only. Market results ship empty (R1 unchanged). | The list of base-plan fields free of log, cos, sin, exp and power. Only those can be compared exactly in CI on Linux. The CI check that names and counts the rest. |
| Cell values through the build | Measured with LibreOffice 26.8.3.1 on 2,001 test doubles: `tools/xlsx_values.write_values` writes exact text, and the LibreOffice re-save keeps 15 significant digits ([parity rule 8](#parity-contract)). | The same measurement on the CI image's LibreOffice. How Excel, on the Mac or on Windows, writes and parses 17-digit text. What Excel's `Range.Value2` returns for negative zero and for a number one unit in the last place from a whole number: LibreOffice's VBA layer changed both (2 of 2,001 doubles). |
| Shipped values against a LibreOffice-built file (A10) | A value Excel saves on the owner's Mac may hold 17 digits (documentation, unmeasured). A LibreOffice-built file holds 15. Whole dollars and cents need 15 or fewer and match. | A measurement of what Excel for Mac saves. The list of shipped fields that need more than 15 digits, with its count. |
| Saved-precision rounding in CP2 | Every calculated cell the v1.7 Python engine reads is a 15-digit number (about 25,000 checked). Recomputing facts moves last bits only. The design-time estimate (1,986 of 2,000 market ending balances by at most 3.2e-8 dollars, measured read-only, output not in the repository) is superseded by the measured stages in `tests/golden/precision_moves/MOVES.json`, printed by `python tests/precision_moves.py`: 1,975, 1,374 and 1,891 endings move at S1a, S1b and S1c, the largest by 3.35e-8 dollars. Displayed cents and dollars do flip in the base plans and price paths, each named; no failing trial or outcomes digest moves. | The named rounding in CP2's first pull request, with a test that it is bit-exact with v1.7. The recorded movement when the second pull request removes it. |
| Policy indexing in VBA | Indexed policy was imported from Python | The port and its parity |
| Path generation in VBA | The generator and Box-Muller are exact. Return paths were imported. | `Exp` and the construction of return paths from the draws, against Python |
| Plans at the money-input cap | Admitted at 1e12 by design. On the Example, with one money row at 1e12 at a time, the base plan runs to its end for 32 of 40 money rows; rows 12, 25, 26, 27, 33, 46 and 52 stop with the funding search's error "Funding search did not converge", and row 30 is refused as an input error (printed by `tests/test_risk_input_cap.py`). Of the 32 that run, 13 move the result (rows 31, 32, 34 to 38, 42, 43, 44, 47, 51 and 127), row 49 moves only the audited workings, and 18 leave the run unchanged because the Example does not use them (rows 59, 62, 106 to 115, 118, 119, 120, 122, 123 and 128), so only 13 rows are shown priced at the cap. The same test walks every number of the 32 runs, audited workings included, and finds none that is NaN or infinite. Each stop has one cause, checked by the same test: the released search brackets the draw between 0 and the year's full capacity and halves it at most 49 times, which closes a bracket to its 0.005-dollar test only when it starts below 0.005 x 2^49 (2.815e12 dollars); the stopping years start from 2.913e12 to 3.445e14 dollars. | A bound on grown amounts (K-4 invariant I5), and whether the funding walk (CP2 PR D) converges at the cap |
| The walk on harder plans | [S8 agreed with enumeration](#harder-plans-spike-s8) on joint filers, order 2, capped conversions, the retry pass, state tax and the Marketplace credit, in Python | The same in VBA. A positive alternative minimum tax on a real scenario. Market years outside the sample. |
| An answer on a jump cent or an exhaustion point, on a real path | 0 of 26,647 walked years in S8, and none in S6. Only forced tests: 31 and 348. | A walked year that lands there, checked against an independent enumerator |
| Jump cents on the total draw | Decided by the owner after S8. S8's walk and its enumerator both used cents of the discretionary request. The choice rests on nine synthetic tests: a paying window about 0.004 dollars wide held a cent of the total draw but no discretionary cent, and the walk answered 7 to 19 dollars higher. v1.7.0's certified selection uses cents of the total draw. | A walk and an independent enumerator that both use cents of the total draw, compared on real state and Marketplace quotes |
| Edges computed as `k / 100` | Designed. S8 built edges as the mandatory amount plus whole cents. The reference enumerator now computes edges directly and is tested on constructed cases. | A run of a walk with edges computed directly, including jumps that fall exactly on a cent |
| The `-1e-9` rule for paying | Decided by the owner after S8. S6 and S8 ran strict zero. In S8's forced tests, 31 cases had a margin of −1.5e-11 to −4.5e-13 and 83 had about −0.004. No walked year differed. | A run of the walk with the rule, and the count it reports. The reference enumerator applies the rule and has tests at exactly `-1e-9` and just beyond; no engine does yet. |
| Withdrawal of the v1.7 sub-cent rule | Decided here. 83 forced tests would move from funded to unfunded. | A run on real paths that counts the years that move |
| The move-down rule | Designed: one step, bounded by `1e-6`, else `Needs review`. It never fired: 0 moves in S6, in S8's walked years and in S8's forced tests. S8's code allowed up to 8 steps. Built in Python in P-5 and fired by constructed tests; 0 moves over every recorded year and price path. | A real year that fires it. The same in VBA. |
| The next-legal-request rule | Designed: once on a piece, else `Needs review`. It never fired: no predicted request failed its full quote in any spike. | A case that fires it, in both engines |
| The best failed request, ranked by full quotes | Designed. S8 ranked by predicted margins and repriced the winner. | A run that ranks by full-quote margins, and a tie that the two rankings break differently |
| The probe offset rule | Designed: `1e-6` dollars of draw, and `Needs review` when two rule changes are closer than that. S8 used the same offset. No S8 year had two changes that close. | A case with two rule changes closer than the offset |
| The retry | The rule is v1.7's. A funded retry ran only in 8 forced tests on one scenario. The retry pass ran in 28 walked years, all unfunded. S6 never took it, so the VBA retry code has never run. | A funded retry on a real path, in both engines. A count of conversions dropped on real plans. |
| The count of paying windows with no legal request | Built in Python in P-5 (`between_dollars`), with a test of a known window; 0 over every recorded year and price path | Naming each such year in `Funding_Detail` and the run summary (CP3) |
| The spending guardrail on harder plans | Ported and run on the Texas Example. S8's market paths used fixed spending. | The guardrail on the S8 scenarios |
| Plans that vary inflation | S8 ran no market paths for them. The Kansas and Oregon shared cases are of this kind. | Market paths for those plans. Kansas "no jumps found" rests on 8 base years and forced tests. |
| Married filing separately, and dependents | No spike scenario had either | A scenario of each kind |
| Hand-written schedules in VBA | S6 mirrored a hand-written federal schedule in VBA. S8's local quote was a trace of the real Python quote, which VBA cannot do. | Hand-written schedules for state tax, the Marketplace credit and conversions, and a probe that shows each lists every knot |
| Coincident knots | The joint net investment income tax threshold and Oregon's first joint cap tier fall on the same AGI. S8 logged the jump under the wrong rule. | A schedule that keeps both rule names at one knot |
| Jumps and cent edges on a real quote | Exercised in S8 in Python: 677 forced tests met a jump and 31 answers sat on a jump cent. 283 of the 677 and 7 of the 31 were under a synthetic law. | The same in VBA, and with cents of the total draw |
| Quadratic pieces on a real quote | Exercised in S8 in Python on the real Marketplace credit: 92 forced tests, 21 of them under a synthetic law | The same in VBA |
| Staircase exception | Designed in the plan. S8 walked each California step as its own jump, at up to 128 quotes in a year. P-5 does the same: at most 52 quotes in a recorded California year, against v1.7's 51. | A build of the staircase method, and its time, or a decision to keep one jump per step |
| Bounded-bisection exception | Designed in the plan. Unused so far. | A rule that needs it, or a decision to remove it |
| Owned brokerage and Missouri at-par | Walked in P-5 with the registered constant-tax shape, proved on every walk by repricing both ends | A recorded plan that reaches it; the same in VBA |
| The oracle's independence | S8's oracle found jumps itself, but took exhaustion points from the walk's expression. Its sweep discarded windows within a cent of a paying legal request. | The reference enumerator now takes exhaustion points and jumps from its caller and its sweep discards nothing. Still missing: a caller that builds those lists from the rule definitions of a real quote, and a walk compared with it. |
| Speed on jump-heavy plans, and the 30 s budget | Quote counts from S8 in Python. Excel times for the Texas Example only: about 6 s for the kernel on 2,033 paths. | A timed VBA run of a jump-heavy plan. A run with state tax, the stresses, path generation and the write, against the 30 s budget. A test that holds the budget. |
| Cent sweeps | Bounded in S8: 2 dollars below the answer to 0.50 above it when funded, 5 dollars either side when unfunded. The reference enumerator sweeps cents of the total draw, up to 1,000,000 points a call. | A wider sweep on real quotes. A window that holds no whole cent stays invisible. |
| Stresses | Not ported | The 33 stresses in VBA, and their time |
| Rest of the engine in VBA | Federal slice only | State tax, Marketplace, detailed health, owned brokerage, variable prices, the conversion comparison. Confirmed payroll is ported as facts (K-3p); its use in funding is not (K-5d) |
| Packaging several modules | Built and tested with two sample modules: `tools/package_macro.py` packages the listed engine modules when its caller asks, and the verifier compares each with its own source and with the port rules ([packaging and hosts](#packaging-and-hosts)). | The skeleton's six modules are packaged into a fixture workbook by the tests. Still missing: the real kernel, and the product workbook packaged with the engine (the cutover unit). |
| Port-rule checks | `tools/vba_lint.py` holds the token lint and the raw-text scan and prints a counted review list for 13 rules. It runs on the ten engine modules and the four harness modules: 0 findings, 125 review sites. The facts modules are the first kernel modules with financial code. | A symbol-table check: rules 5, 8 and 14 and the operand types of rule 2 rest on review and the Mac fixture run. The lint on the funding kernel (K-5). |
| Run states, fingerprint, cancel | Built as a skeleton over a stub kernel and tested by [18 cases](#the-run-state-cases) on a fixture workbook, in LibreOffice on every pull request and in Excel for Mac by a driver. | The 16 items no case shows, a real click on Cancel among them. A context that holds more than 15 digits of a number, and the per-kind markers in the product workbook's context formula (K-6). The same in the product workbook. A state for `Path_Ledger` (K-6). |
| The write across 11 sheets | Built in the skeleton and tested on the fixture workbook: the write is stopped after each count of sheets, the restore is read back, and a failed restore and an abandoned write are not `current`. | The write into the real workbook with its real dependents. A clear that fails, and a restore that fails without an error. |
| The banner's signature | The formula banner ships today for the market run. Its text has 15 significant digits and may follow the locale. | A base-result banner. A test under another locale. |
| The recorded Mac fixture run | The drivers exist and the owner runs them by hand. For the run states, `tests/engine_state_mac.py` writes a receipt and verifies it ([what the Mac must show](#what-the-mac-must-show)). | The fixture run for the kernel: its parity counts are zero while the kernel is a stub. The facts fixture run in Excel: `tests/engine_facts_mac.py` is built and tested up to Excel, and its receipt is not yet recorded. |
| The eight input blocks from the sheets | The harness fills the eight blocks `EnginePlan_Load` reads (K-3). | `EngineSheetRead` and the fixture workbook still name four blocks; the product's sheet read of all eight (K-6). |
| The ledger write into the full workbook | 7.6 ms into a spike workbook with 5,880 dependents (reported by the run; output not kept) | The real workbook with its real dependents |
| Undo, the two limits | Observed in Excel for Mac 16.115.3: a typed edit stayed undoable after the Calculate macro wrote the ledger on another sheet, and the macro's writes were not undoable | A typed edit on the same sheet as the macro write. Windows Excel, where Microsoft documents that a macro clears the undo history. |
| Trigger timing from a keystroke, and on an idle machine | Timed through scripted calls on a busy machine | Both |
| The fast and `LongLong` generator forms | Timed (reported by the run; output not kept) | A word-by-word comparison of the `LongLong` form |
| Workbook size and sheet count | Not measured | A build |
| Oregon table differences | The owner chose the Department of Revenue figures. `Tax_Tables` still prices the Legislative Revenue Office figures: a joint standard deduction of 5,820 against 5,800, and an exemption credit of 263 against 260. `tests/reference/table_differences.json` lists both as expected and open. The Single standard deduction differs the same way, 2,910 against 2,900, and has no fixture. | The Oregon fix unit, which makes the table and the Oregon forecast price the Department of Revenue figures and then removes both entries. A fixture for the Single deduction. |
| Oregon joint chart base tax | The saved workbook derives the second joint base tax as 9,100 x 4.75% = 432.25. The Department of Revenue chart and the fixture say 432. Its Oregon tax is 0.25 too high for joint taxable income over 9,100 and not over 22,800. `tests/reference/table_differences.json` lists it as expected and open, the third such entry. Since unit OR-2 the source table rounds each band's tax to the dollar (row 407) and prices 432; the comparison models row 407. | The release rebuild of the workbook, which then removes the entry. |
| Oregon Single chart | The two publications differ by one dollar in the base tax at the third and fourth brackets: the Department of Revenue prints 678 and 10,618, the Legislative Revenue Office 679 and 10,619. The repository holds both pairs. The joint chart is the same in both. | A verification row and a fixture for the Department of Revenue pair, and one pair in the code |
| Law with no 2027 document | The Social Security benefit amounts and the Oregon amounts are 2026 figures used for 2027. No 2027 document was found on December 15, 2026. | The 2027 documents, when published |
| Oregon figures after both fixes | Hand-priced on the Department of Revenue basis, before M1: draws of 733 and 64 dollars | The values with the senior deduction in the quote, from the engine |

## Changes this record requires in existing tests

This record changes rules that existing tests encode. The first version of this record named the changes and made none. The follow-up units of December 15, 2026 made items 1 to 6. Each item says what was done and what remains.

1. **`tests/reference/enumerator.py`, the paying test. Done.** The enumerator tested `margin >= 0`. `pays` now applies the `-1e-9` rule, inclusive, with the exact value of the double `1e-9` in decimal and fraction arithmetic. Each request that pays only because of the allowance is counted and named.
2. **`tests/reference/enumerator.py`, the cent sweep. Done.** `uncovered_windows` swept cents of the request. It reads the mandatory amount from the legal set and sweeps cents of the total draw, computed as `k / 100`. A paying run is reported unless a legal request inside it pays. `paying_runs` returns every run of the same sweep.
3. **`tests/reference/enumerator.py`, the domain. Done, with the lists left to the caller.** `legal_draws(mandatory, capacity, exhaustion=(), jumps=())` builds the legal set from the mandatory amount, the capacity, the supplied exhaustion points and the supplied jumps, each a `Jump(at, owner)`. An edge outside the range is dropped and named. `legal_requests(capacity)` is `legal_draws(0, capacity)` and takes no step or extra amounts. `enumerate_requests`, `paying_runs`, `uncovered_windows` and `unlisted_jumps` accept only a legal set built by `legal_draws`. `unlisted_jumps` reports a jump the sweep can see that the legal set's jumps do not explain. A grid outside the contract is priced only by `non_contract_grid` and `enumerate_non_contract_domain`, whose result has `contract` False. What remains: code that builds the exhaustion points and the jumps of a real quote from the rule definitions. [The choices and limits are set out above](#the-reference-enumerator-as-built).
4. **`tests/reference/test_enumerator.py`, the boundary tests. Done.** The `-1e-7` test stays and now says why the year is unfunded. New tests cover a margin of exactly `-1e-9`, which pays and is counted, a margin just beyond it, which does not pay, and the difference between the double `1e-9` and the decimal number.
5. **`tests/audit/v170_cases.json`, the decisions. Done.** The record is now schema 2. No check has the basis `needs_decision`. Of the 16 checks that waited for a decision, 7 are `decided` and carry a target value, and 9 are `decided_rule`: the rule is settled, no number is recorded, and `computed_by` names the plan unit that will compute it. The six Oregon checks that called A8 open are among the 9.
6. **`tests/test_audit_cases.py`, the pinned count. Done.** The test pinned 16 checks that needed a decision. It now pins the count of each basis: 160 with no correct value, 8 recorded, 6 derived, 7 `decided` and 9 `decided_rule`. The replay in `tests/audit_cases.py` also identifies its workbook now. A file whose hash equals the recorded v1.7.0 hash is the baseline. A later workbook must be named with `--current`. A file with another hash is refused as the baseline, the baseline is refused as `--current`, and the replay prints which one it read.
7. **The Oregon audit values. Still open.** The draws of 53 and 722 dollars are on v1.7.0's Oregon basis. On the Department of Revenue basis the hand-priced draws are 64 and 733 dollars. All four predate the fix for audit item M1, which the register says moves the same cells. No expected value may be recorded from this record's figures. The decision text of the Oregon checks gives both pairs and says so.
8. **`tests/test_workbook_budget.py` and `tests/workbook_budget.json`.** No change is required by this record. The owner's 30-second time budget has no test today.
9. **The audit replay and a rebuilt workbook. Still open.** The replay has no working path for a rebuilt `workbook/retirement-model.xlsm` yet. The first pull request that rebuilds that file must do two things: run the baseline replay against the v1.7.0 file, and pass `--current` for the rebuilt workbook. The v1.7.0 file is the blob at the `v1.7.0` tag, sha256 `046192e0e7a4588b45033f08ae8094f4ab03b68bd5fdc6f761c8df63b9842495`. Today the tracked file is that blob. What breaks when it is not:
   - `tests/audit_cases.py` reads the baseline only from the tracked path. `identify` refuses a file whose hash is not the recorded one unless it is named as current, so `run` with its defaults raises before any case runs. The command line has `--current` and no option that names a baseline file.
   - `tests/test_audit_cases.py` calls `audit.run` and `audit.identify` with the tracked path as the baseline: the base case, the 22 recalculated cases and the identity tests. They fail on a rebuilt file. CI runs this test file in `structure_and_reports` and in `published_workbook_calc`.
   - No test replays a real later workbook. The only `--current` runs use a copy of the tracked file with one byte added.
   - `judge` holds the engine to the record on both paths. `run_case` runs the current `tools/risk_engine` on the calculated workbook. The first shortfall age, the count of years and the count of values compared must equal the recorded ones, and the engine must reconcile with the sheets to under one cent. So the baseline replay passes only while the current `tools/risk_engine` still reads the v1.7.0 workbook and reconciles with it. An engine change that ends that breaks the baseline replay. How the replay runs after such a change is not designed.

## Where this record replaces the plan

| Plan wording | Rule in this record | Source |
| --- | --- | --- |
| 4.2: a cutoff edge is legal "when no whole dollar lies inside the paying window", and is "the last amount on the paying side" | Cutoff edges are legal whenever they lie above the mandatory amount and at or below capacity. They are the two whole cents of the total draw either side of the jump, computed as `k / 100`. | S1 for dropping the condition. Owner, December 15, 2026, after S8, for cents of the total draw. |
| 4.2 and 4.3: two different statements of what is chosen | The smallest legal request that pays. The "last amount on the paying side" wording is deleted. | S1 |
| 4.3 step 3: the walk runs in a request `x` that starts at zero | The priced coordinate is the total draw, from the mandatory amount to the mandatory amount plus capacity. The discretionary request is the draw less the mandatory amount, for reporting. | Owner, December 15, 2026, after the review |
| 4.3 step 4: best failed request over "every piece end, cutoff side and quadratic turning point visited" | Best failed request over legal requests only: the first and last legal request on each piece, those at piece ends, and the dollars either side of a turning point. Ranked by full-quote margins. Equal margins go to the smaller request. | S1. Owner, after the review, for the ranking. |
| 4.3 step 5: "the first legal request at or above the root", repriced | The same, with two bounded rules: one step to the next legal request when the full quote does not pay, and one step down when the request below pays by no more than `1e-6`. Anything else is `Needs review`. | Owner, after the review |
| 4.3 step 6: the no-conversion retry | Unchanged, and made explicit: when both passes are unfunded the no-conversion pass posts. A year whose conversion pass fails drops that year's conversion. | Owner, after the review |
| 4.4: on a quadratic piece, "take the smaller in-range root" | Solve with both roots. The paying requests may form two ranges, and the smallest legal request in either is chosen. | S8 |
| 4.2: "an exact account-exhaustion amount" (unclear whether one or all) | Every account's exhaustion point is legal, not only total capacity | S1 |
| 4.2: "a whole-dollar amount within capacity" | Confirmed and made explicit: whole dollars apply to the discretionary request, the draw less the mandatory amount. The total draw may carry cents. Cutoff edges alone are counted on the total draw. | S6. Owner, after S8, for the cutoff edges. |
| Not covered | A paying window between two dollars with no cutoff is unfunded. The engine counts and names such years. | Owner, December 15, 2026 |
| 4.5: a margin within `1e-6` of zero is treated as zero | Paying means a full-quote margin of at least `-1e-9`, the double literal, inclusive. Each margin from `-1e-9` up to zero is counted. No other tolerance on paying. This also withdraws an earlier draft of this record, which moved a near-tie up one legal step. | Owner, December 15, 2026, after S8 |
| 4.5: "keep v1.7's reporting rule: a gap under one cent is shown but does not make the year unfunded" | Withdrawn. A gap under one cent makes the year unfunded unless the margin is at least `-1e-9`. | Owner, December 15, 2026: no other tolerance on paying |
| Quote budget: a median of 8 full quotes or fewer per funded year | Not a target. Quote counts are recorded as evidence, per draw year, and speed is budgeted by time. | Lead's proposal after S8. Owner, December 15, 2026, after the review, for the time budget. |
| Section 6: Texas Single, 1,000 pairs plus 33 stresses, in 120 s or less | 30 s or less in Excel for Mac, measured again once state tax and the stresses are in | Owner, December 15, 2026, after the review |
| A5: "Windows remains unverified" | The same, with a date: no Windows machine is available, a trial participant tests v1.8 after release, and the documentation says Excel for Mac is the tested platform | Owner, December 15, 2026, after the review |
| Section 6: longest formula in v1.7.0 is 6,615 | 6,393, as measured in `tests/workbook_budget.json` | The budget file |
| Section 5: enumeration over the pure quote | The oracle needs an edge list and exhaustion points that do not come from the walk, plus a cent sweep on the total draw. It applies the same `-1e-9` rule, or counts the cases. | S1. Owner, after S8, for the `-1e-9` rule. The review, for exhaustion points. |
| CP3 gate: "other amounts within half a cent" | Exact equality on every compared field, on the same host in the same job | S2, S6, S7 |
| Section 5 known gap: "CI cannot run Excel VBA" | The same VBA text ran in headless LibreOffice 26.8.3 on macOS, within stated limits. Whether CI can run it is to be confirmed on the CI image. | S3 |
| A9: "use LibreOffice's VBA compatibility mode if spike S3 passes" | Follows from S3, to be confirmed on the CI image. Not decided. | The review |
| 3.2: a failed or cancelled run leaves the prior result | The same, and stricter than today's runner: no status cell is written before the run succeeds. The write clears the fingerprint first and writes it last, and restores on failure. | The review |
| S5 note: "any VBA write clears Excel's undo history" | Not so in Excel for Mac 16.115.3: a typed edit on another sheet stayed undoable after the macro wrote the ledger, and the macro's own writes were not undoable. The same-sheet case and Windows Excel were not tested. | Observed by hand, December 15, 2026 |
| A10 "to confirm", A8 "to confirm", A11 "to confirm", D2 "decide explicitly" | Decided as listed under Owner decisions. For A10: the Python engine writes the values on the owner's Mac, base plan only, and market results ship empty. | Owner, December 15, 2026 |
