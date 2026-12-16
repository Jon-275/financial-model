# Engine architecture for v1.8.0

**Design record for checkpoint CP1 (plan unit A-0) · Written December 15, 2026 · Revised the same day after the council review · For maintainers**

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
- Speed is budgeted by time, not by a count of quotes. This is the lead's proposal, reported to the owner. The final budget values remain the owner's.
- The base plan recalculates when the user presses Calculate. A banner shows when results are out of date.
- VBA and Python results must be exactly equal, bit for bit, on every compared field, when both run on the same host in the same job.

**Follows from spike S3, to be confirmed on the CI image**

- The VBA engine is checked in continuous integration (CI) by running the same source text in headless LibreOffice (decision A9). The spikes ran LibreOffice 26.8.3 on macOS. CI runs the Ubuntu 24.04 package, from the 24.2 series. Nothing has run there yet. Excel for Mac stays the authority for overflow errors and for speed.

**Measured in VBA and Python, on the fictional Texas Example plan**

- A hand port of the annual calculation to VBA gave results bit-identical to Python in LibreOffice and in Excel for Mac, each on the same Mac as the Python run.
- The VBA random generator reproduced the workbook's draws exactly in both hosts.
- The walk agreed with exhaustive enumeration on every year tested. In a year with a draw it priced a median of 5 quotes to select, against 51 for the v1.7 selection.
- In Excel for Mac the kernel priced a path in about 3 ms. That puts 2,033 paths at about 6 s against a 120 s target.

**Measured in Python only, on 24 harder fictional scenarios (spike S8)**

- The scenarios reached joint filers, account order 2, capped conversions, the no-conversion retry pass, the Marketplace credit and state tax in California, Kansas, Missouri and Oregon.
- The walk agreed with exhaustive enumeration on every case: 937 base years, 4,137 sampled market years and 2,550 forced tests. No year returned `Needs review`.
- Of the 2,550 forced tests, 1,363 ran under the law as loaded and 1,187 under a synthetic law. They were built from 88 base years.
- In two Oregon audit cases, and in one more form of the same defect, v1.7.0 gives the wrong answer. The walk and enumeration agree with each other there. One case moves from a first shortfall at age 66 to no shortfall.
- Quote counts vary with the number of jumps. Simple plans had a median of 4 to 10 quotes per draw year. The California exemption staircase had a median of 69 and a maximum of 128, more than v1.7.0's 51.

[The S8 result is below](#harder-plans-spike-s8).

**Still open**

- Rules decided or written after S8 have not been run against enumeration: edges as cents of the total draw, the `-1e-9` rule for paying, the one-step move-down and next-request rules, and the ranking of the best failed request.
- No walked year, in any spike, had its answer on a jump cent or on an exhaustion point. Only forced tests did.
- The VBA walk has run on the Texas slice only. Hand-written VBA schedules for state tax and the Marketplace credit are unproven.
- The CI image, Windows, 32-bit Excel and Linux have not been tried.
- Which host writes the shipped example values (decision A10) is open, and so is whether the release still ships with empty market results.
- Excel's undo behaviour after a Calculate run was not observed.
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
| A11 | The base plan recalculates from a Calculate button. A banner marks stale results. | December 15, 2026 |
| D2 | No interim errata for v1.7.0. Plan unit B-6 is dropped. | December 15, 2026 |

The decisions made after S8 are decided but not yet proven. S8's walk and its enumerator both put jump cents on the discretionary request, and both required a margin of exactly zero or more. Neither new rule has been run against enumeration. [Both are listed as gaps](#not-yet-proven).

**A9 is not decided yet.** Under the plan's rule for A9, the VBA engine is checked in CI in headless LibreOffice if spike S3 passes. S3 passed on LibreOffice 26.8.3 on macOS. CI runs a different LibreOffice on a different system. A9 therefore stands as "follows from S3, to be confirmed on the CI image". [The section on checking the VBA engine](#how-the-vba-engine-is-checked-decision-a9) says how it is confirmed and what replaces it if it fails.

**A10 has two open points.** Which host writes the shipped values is not settled. Whether the release still ships with empty market results is not settled either. [The parity contract](#parity-contract) and [the run states](#run-states-and-invariants) say why each matters.

One more matter is not an owner decision yet. The lead proposes to drop the plan's target of a median of 8 quotes or fewer and to budget by time. This was reported to the owner. The final budget values remain the owner's (decision A6). [See the budgets](#revised-budgets).

Three rule decisions were made the same day. They belong to later fix units and are listed here only so they are on record: audit item C1 is settled as "shortfall" (the spike notes say no more than that), a Social Security claim age below 62 is rejected, and the benefit cell shows cash received.

Two questions are open with the owner and block only their own units: the HSA coverage type, and Medicare Parts B and D.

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
| Runner | Orchestrate base plan, trials and conversion comparison. Own the run states, cancellation and Excel settings. | Excel only | Not built. |
| Writer | Write ledgers and results. | Excel only | One-assignment write of a 60-year ledger in a small spike workbook (S7). |

"Shared" modules are the kernel. The same source text runs in Excel and in headless LibreOffice, and CI runs it. "Excel only" code touches sheets, events or Excel settings. CI never runs it. Only an Excel for Mac run can test it.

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

None of this was built in the spikes.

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
3. `current` requires a stored fingerprint that matches the live inputs. A completed engine run sets it. The release build may also set it for the shipped example values (decision A10). Nothing else can.
4. The market batch is `current` only if the base result is `current` with the same fingerprint.
5. Every year posts exactly one transaction. Opening balance plus flows equals closing balance and basis, for every account and owner.
6. If any required market path ends `Needs review`, the batch is incomplete. It is not counted as a failure, it is not dropped from the denominator, and it does not replace a prior valid batch.
7. Viewing a path writes only to `Path_Ledger`.

The spikes did not build or test the run states. They are a design, not a measurement.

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

Two points are open with the owner:

- **Empty market results.** Today the release ships with empty market results (`tools/release_workbook.py` calls this R1). The record does not know whether A10's example values include a market batch or only the base plan. Until this is settled, R1 stands and the shipped market state is `none`.
- **Which host writes the values.** See [the parity contract](#parity-contract).

### Where each invariant can be tested

| Invariant | Tested in |
| --- | --- |
| 1, 2, 3, 4, 7 and the write | Excel for Mac only. They belong to the Runner and the Writer, which CI never runs. |
| 5 | Python, and VBA in CI. It belongs to the kernel. |
| 6 | The kernel part (a path returns `Needs review`) in Python and in CI. The batch part in Excel for Mac only. |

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

**Undo was not observed.** The plan says that any VBA write clears Excel's undo history. The spike did not confirm or refute this. A scripted edit never reaches the undo stack: `Application.Undo` returned error 1004 (reported by the run; output not kept). So it could not show the effect. The test with a typed edit was interrupted and not retried. Until it is observed, no document may tell users how undo behaves after Calculate.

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
- **Some cases stay outside the walk.** Owned brokerage and Missouri at-par are not walked. The engine sends them to `Needs review`.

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
| Whole-dollar candidate | `d = M + n`, for a whole number `n` of 1 or more, while `d` is at most `M + C` |
| Cutoff edge | `d = k / 100`, for a whole number `k`. It is computed directly. It is never computed as `M` plus a discretionary amount. |
| Exhaustion point | The account amount as the engine computes it. It may carry cents. |
| Discretionary request, for reporting only | `d - M` |

- An edge must lie above `M` and at or below `M + C`. An edge outside that range is dropped.
- `Funding_Detail` records both the total draw and the discretionary request.
- Whole dollars apply to the discretionary request, not to the total draw. In the Texas Example, 1,515 draw years have a mandatory amount with cents, so the two readings differ (reported by the run; output not kept).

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
- Cutoff edges are whole-cent amounts of the total draw. A paying window narrower than a cent can hold none. The oracle's cent sweep cannot see such a window either.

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

| Tolerance | Value | What it does |
| --- | --- | --- |
| Piece end | `1e-7` dollars of draw | A legal request this close to the end of a piece is not predicted from the piece. It is priced with the full quote. |
| Predicted margin | `1e-6` dollars | A request whose predicted margin is at least `-1e-6` is a candidate. The full quote then decides. The same number bounds the move down in step 6. |
| On a cent | `1e-7` dollars of draw | A jump this close to a whole cent of the total draw counts as on that cent. The side is decided by pricing the full quote there. |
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
| Owned brokerage, and Missouri at-par | Outside the walk. `Needs review`. | Not walked in any spike. S8 sent them to `Needs review` before walking. |
| Unknown shape, missing schedule or step budget exhausted | `Needs review`, naming the rule, year, piece and pass | Exercised in S1 (a cubic). No S8 year returned it. |

### Jump sources

S8 found these jumps on the real Python quote. The files are in `tools/risk_engine/`. Each line was opened and read for this record. The inventory is completed in plan unit H3-1.

| Jurisdiction | Jump | Code reference | Notes |
| --- | --- | --- | --- |
| Federal | Marketplace eligibility cliffs at 100% and 400% of the poverty line | `tax.py:193` | The jump at 100% is upward. |
| Federal | First Marketplace contribution band | `tax.py:196` | The other bands are continuous only if the table's rates meet at each band edge. That depends on the table data, so the left-limit check must stay. |
| California | Exemption-credit steps | `state_quote.py:238-239` for the forecast credit, `california_exemption.py:70-90` for the dated credit | AGI is rounded half up to a dollar first. Step `k` therefore starts at the threshold plus `k` times the interval plus 0.50 dollars. The value at that amount belongs to the higher step. The steps are not at round multiples of 2,500. The spike reached this rule through a hand-written hook and logged it at the state call, `tax.py:349`. |
| Missouri | Chart tax, rounded at each bracket floor | `missouri_shared_quote.py:70` | Jumps go both ways: −0.43 to +0.87 dollars in the S8 base years. |
| Missouri | Whole-percent owner share on a combined return | `missouri_tax.py:123` | 749 jumps in walked years, of −0.47 to −15.98 dollars in the base years. |
| Missouri | Federal-tax deduction tiers | `missouri_tax.py:147` | 69 jumps in walked years. |
| Oregon | Exemption-credit cutoff | `oregon_shared_quote.py:96` | A whole-dollar limit on federal AGI. The value at the limit belongs to the lower side. |
| Oregon | Cap tiers of the federal-tax subtraction | `oregon_shared_quote.py:89` | Whole-dollar limits on federal AGI, doubled on a joint return. |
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
3. **Committed reference values are limited.** A reference value stored in the repository may hold only fields that are free of log, cos, sin, exp and power. The 32-bit random words are such a field. For anything else, the return paths and the indexed policy travel in the exact transport. Both engines then start from the same numbers, and the math library is outside the compared calculation.
4. **Powers are written the same way in both engines.** VBA may not use `^` (port rule 7). Wherever that rule applies, Python uses the same repeated multiplication, in the same order. It does not use `**` or `math.pow` there.
5. **This replaces the plan's CP3 wording** of "requests equal exactly, other amounts within half a cent". A tolerance on any field is a new decision. It must name the field and the cause.
6. **Fixtures travel exactly.** A number is exchanged as four integers: sign, the high and low halves of the mantissa, and the exponent. The value is `(-1)^sign × (high × 2^26 + low) × 2^exponent`. Neither side parses or prints decimal text.
7. **Cells must hold exact values too.** openpyxl writes numbers with 16 significant digits. Of 5,100 plan inputs in the spike, 797 needed 17. Until the cell XML was written with the shortest exact text, 1,046 of 5,880 ledger values differed, the largest by 7.5e-9 (both figures reported by the run; output not kept). The exact writer is `tools/xlsx_values.write_values`, which writes each number's shortest exact text. Any tool that puts fixture or example values into cells must use it.
8. **The exact text must survive the build.** The build re-saves the workbook through LibreOffice (`tools/workbook_recalc.py`). Whether 17-digit text survives that re-save is unproven. How Excel for Windows parses it is unproven too. A round-trip test is required: write values with `write_values`, re-save through LibreOffice, read them back, and compare bit for bit.
9. **Random draws are gated on the 32-bit words,** not on the normal draws. The normal draws depend on the host's math library.
10. **Text is not evidence.** One of 16 generator dump files differed between Excel and Python only in how `CStr` printed a number. Compare numbers through the exact transport.
11. **Margins near zero are counted, not tolerated.** Both engines apply the `-1e-9` rule for paying and must report the same count of such cases. The enumeration oracle applies the same rule, or counts and names the cases where a strict oracle differs. No parity check may apply any other tolerance to a margin.

**Decision A10 and the host.** A10 says the shipped workbook holds example values written by the Python engine, and that Mac qualification proves the VBA engine reproduces them. Market results depend on log, cos, sin and exp. If any shipped field depends on the math library, the shipped values are specific to the host that wrote them. A VBA run on the qualification Mac can then match them exactly only if Python wrote them on that same Mac. Which host writes the shipped values is open with the owner. Until it is settled, no test may compare shipped values across hosts for exact equality on a field that depends on the math library.

Exactness is proven only for the ported slice, on one machine. [See what is not yet proven](#not-yet-proven).

## VBA port rules

A reviewer can check engine code against this list. The rules keep the same source text exact in Excel VBA and runnable in LibreOffice Basic.

Each rule says how it is checked:

- **Token lint**: a check on the tokens of the source, like the declaration check in `tools/vba_declarations.py`.
- **Raw-text scan**: a check on the source text itself. The tokenizer in use drops comments and rewrites hex and suffixed literals, so it cannot see them.
- **Symbol table**: a check that needs the declared type of each operand. No such tool exists today. Until one does, these rules are checked by review and by the Mac fixture run.
- **Review**: a person reads the code.

Rules marked "26.8 only" rest on behaviour seen in LibreOffice 26.8.3 on macOS. They have not been seen on the CI image.

| # | Rule | How it is checked |
| ---: | --- | --- |
| 1 | Start every module with `Option Explicit`. | Token lint |
| 2 | Kernel arithmetic uses `Double` and `Long` only. `Boolean` and `String` are allowed for flags and names. A `Variant` is allowed only where the host returns one, such as a `Range.Value2` block, and it is copied into typed arrays before any arithmetic. | Symbol table |
| 3 | No `WorksheetFunction` and no `Declare`. | Token lint |
| 4 | No `LongLong`. It does not compile in 32-bit Excel and LibreOffice does not have it. | Token lint |
| 5 | No integer arithmetic that can overflow. Never multiply a `Long` by a `Long`. Never add two `Long` values that can pass 2,147,483,647. Never multiply two whole-number literals such as `1000 * 60`, which VBA computes as 16-bit `Integer`. Excel raises error 6 on each. LibreOffice silently returns a `Double`, so CI cannot catch it (26.8 only). Convert one side first, as in `CDbl(half) * 65536#`. | Symbol table. Proven only by the Mac fixture run. |
| 6 | No `IIf`. It evaluates both branches. Use nested `If` wherever Python short-circuits, and place a comparison before any division it guards. | Token lint for `IIf`. Review for the rest. |
| 7 | No `Round` and no `^`. A power is a repeated multiplication, written in the same order in Python. | Token lint in VBA. Review in Python. |
| 8 | `Mod` and `\` only on `Long` operands. On a `Double` they convert to `Long` and overflow above 2,147,483,647. Take a `Double` remainder as `x - Int(x / p) * p`. | Symbol table |
| 9 | Match Python's rounding function exactly. `Int` rounds toward minus infinity, like Python's `math.floor`. `Fix` rounds toward zero, like Python's `int()`. A ceiling is `-Int(-x)`. `CLng` and `CInt` round halves to the even number: use them only on a value that is already whole. | Review |
| 10 | A decimal literal must be exactly representable: a whole number, or a fraction such as `0.5` or `0.25`. Build every other constant once from variables, or read it from law data. LibreOffice folds constant expressions to 16 significant digits (26.8 only). | Raw-text scan |
| 11 | No hex literals: `&HCA6B` is a negative 16-bit `Integer` in VBA. No literal with more than 15 significant digits: the VBA editor rewrites longer ones and changes their value. | Raw-text scan |
| 12 | Never produce infinity. LibreOffice raises Overflow (26.8 only). Use a large finite number for "no further change". | Review |
| 13 | Python's `sum()` of floats is a compensated sum: either write the same compensated sum in VBA or stop using `sum()` in Python. Python's `max` and `min` return the first argument on a tie: do the same. | Review |
| 14 | Hold a 32-bit word in a `Double` as a whole number from 0 to 4,294,967,295. Apply `Xor` only to 16-bit halves held in `Long`. Multiply by a large constant through 16-bit partial products. No intermediate may reach 2^53. | Symbol table and review |
| 15 | The kernel has no worksheet access. Excel-only modules read inputs with one `Range.Value2` and write results with one assignment per range. Use `.Value2`, never `.Value`. | Token lint |
| 16 | Exchange numbers through the exact integer transport. The kernel never turns a number into text or text into a number: no `CStr`, `Str`, `Format`, `Val` or `Print #` of a number. These follow the user's locale. | Token lint |
| 17 | Every harness entry point traps its own errors, writes a result file and a done-file, and shows no dialog. This applies to the CI harness, which is not packaged into the workbook. A compile error stops the run before any handler exists, so the harness also needs the timeout described under [how it runs](#how-the-vba-engine-is-checked-decision-a9). | Review, and a harness test with a failing module |
| 18 | Keep one source text for both hosts, in ASCII. The CI installer adds `Option VBASupport 1`; it is never in the Excel source (26.8 only). | Raw-text scan |
| 19 | Do not time a single call. `Timer` counts whole seconds in LibreOffice (26.8 only) and ticks every 1/256 s in Excel for Mac. | Review |
| 20 | Give every array explicit lower and upper bounds. No `Option Base`. | Token lint |
| 21 | Every procedure has a header comment that says what it does. | Raw-text scan |
| 22 | The engine opens no file and reads no environment variable: no `Environ`. Only the CI harness writes files. Excel for Mac confines file access to its own container folder. | Token lint for `Environ` and file statements in engine modules |
| 23 | Size arrays for one path, not for the whole batch, so the engine fits the address space of 32-bit Excel. Untested: no 32-bit run exists. | Review |

Rule 10 is wider than the spike notes. The S4 generator uses the literal `0.5`, which is exact, and it was bit-identical in both hosts.

## How the VBA engine is checked (decision A9)

A9 follows from spike S3. It is to be confirmed on the CI image. It is not decided.

| Where | What runs | When |
| --- | --- | --- |
| Headless LibreOffice | Fixture parity: the base plan and a few dozen audited paths, VBA against Python on the same runner, every field | Every engine pull request |
| Headless LibreOffice | The full batch of 1,000 pairs | Less often, for example nightly |
| Excel for Mac | Overflow behaviour, speed, sheet reading and writing, events, the run states, the shipped workbook | A recorded fixture run with each engine pull request that needs one, and Mac qualification. See [the Mac's part](#what-the-mac-must-show). |

### The CI platform is not the spike platform

- CI installs `libreoffice-calc` from the Ubuntu 24.04 archive (`.github/scripts/install-calc.sh`). That package is from the 24.2 series. The exact version is to be read from the CI image; the script prints it.
- The spikes ran LibreOffice 26.8.3 on macOS.
- Nothing in CP1 ran on the CI image. Every port rule marked "26.8 only" is an observation from the spikes' version.
- The S6 kernel module is 53 KB of source. Whether the 24.2 series loads a module of that size was not tried.

**First step of the parity harness unit (K-2).** Before anything else, rerun S3, S4 and S6 on the CI image: the headless route, the generator's words against Python, and the walk kernel against Python. A9 is confirmed if all three pass.

**If they do not pass,** the fallbacks are taken in this order:

1. Pin a newer LibreOffice in CI, in place of the archive package, and rerun the three spikes on it.
2. If that fails too, use the Mac route: an automated Excel for Mac parity run attached to every engine pull request. This is the plan's alternative for A9.

### What CI needs that it does not have

- **A job.** The parity check needs a job with Calc installed. `structure_and_reports` has none. Either a new job hosts the check, or `published_workbook_calc` does.
- **A place in the core jobs.** Pull requests into an integration branch run only the four core jobs. The job that hosts parity must be one of them, or the list in `AGENTS.md` and `tests/README.md` must grow.
- **A route.** `tools/workbook_ci_scope.py` decides which jobs a change runs. It needs a route for engine changes.
- **A schedule.** The workflow starts only on a pull request or by hand. A nightly run needs a `schedule` trigger, which the workflow does not have today.
- **Failure, not a skip.** In CI, a missing LibreOffice or a timeout fails the check. It is never skipped. The audit replay's `AUDIT_REQUIRE_CALC` setting is the pattern.

### How it runs

Two routes ran VBA headless in LibreOffice 26.8.3:

- Route A installs the modules as the Standard Basic library of a throwaway profile and starts them with a `macro:///` URL. The S2 and S6 kernel runs used this route.
- Route B packs the modules into a real `.xlsm` and starts them from the document. It needs macro security set to its lowest level in the throwaway profile and an explicit quit. It took 2.5 s end to end (reported by the run; output not kept).

Plan unit K-2 picks the route. Either way the runner needs a hard time limit. An unhandled error hangs the process. A compile error hangs it before any error handler exists, so port rule 17 alone does not help. On a timeout the runner kills the whole process tree and the test fails.

### What LibreOffice cannot show

- **Overflow.** `Long * Long` becomes a `Double` without error. Excel raises error 6.
- **`LongLong`.** Not available.
- **Speed.** Excel VBA ran the kernel 22 to 28 times faster than headless LibreOffice.
- **Excel's own behaviour.** The editor's rewriting of long literals, sheet reads and writes, events, undo, sheet protection, the run states and Excel's math functions.

LibreOffice is stricter than Excel in two ways, which is why port rules 10 and 12 exist: it folds constant expressions to 16 significant digits, and it raises Overflow on infinity.

Linux was not tried. All LibreOffice runs were on the Mac. Using LibreOffice for CI does not make it a supported way for users to calculate; the plan's recommendation on support (A5) is unchanged and still to be confirmed.

### What the Mac must show

"Excel for Mac is the authority" needs an action, or it is only a phrase. The action:

- Every engine pull request that touches integer arithmetic or the kernel includes a recorded Excel for Mac fixture run.
- The record names the Excel build and gives the counts: fields compared, fields that differ, and the paths run.
- The run uses the existing drivers: `tests/shared_state_mac.py`, which already records the Excel build, and `tests/mac_funding_proof_driver.py`. `tests/six_state_release_matrix.py` stays the release-time matrix.
- Today the owner runs these drivers by hand. Nothing in CI can run them.

The Runner and Writer invariants can be tested nowhere else. [See where each invariant can be tested](#where-each-invariant-can-be-tested).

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

The law fixtures were checked against primary sources during CP1: 24 match and 0 differ. The check's result file carries qualifications that this record does not repeat.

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

The requests of 53 and 722 dollars are computed on v1.7.0's rules. The audit register says a later fix (audit item M1, the senior deduction) also moves those cells, and records no value after it. The two figures show the defect. They are not the v1.8.0 answers.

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

This record does not tighten any budget; the values are the owner's decision (A6). The table shows which are now backed by a measurement.

### What the budget test enforces today

`tests/test_workbook_budget.py` reads its ceilings from `tests/workbook_budget.json`. That file has two profiles:

- `tracked` holds the released workbook to its measured size and formula figures.
- `build` holds a fresh build to its own figures.

The ceilings ratchet. The test fails when a figure is over its ceiling. It also fails when a figure is more than 2% under its ceiling, so a change that shrinks the workbook must lower the ceiling in the same pull request. In practice the `build` ceilings drop in each pull request that removes sheets or formulas, and the `tracked` ceilings change at a release.

The plan's targets in the table below are gates for the end of CP3. They are not the values in that file.

Two things are not enforced anywhere today: no test holds a time budget, and the size of the VBA project is not measured.

### Budget by time, not by quote count

**This is the lead's proposal. It was reported to the owner. The final budget values remain the owner's (decision A6).**

The plan set a target of a median of 8 full quotes or fewer per funded year. The proposal removes it as a target. Quote counts stay in the record as evidence, and each run still reports them. Speed is gated by the time budgets in the table below.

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
| Texas Single, 1,000 pairs + 33 stresses | 1,071 s | ≤ 120 s | About 6 s for 2,033 paths | Measured in part: S7, Excel for Mac, S6 kernel only, scaled from 2,000 path runs. Excludes path generation, stresses and the write. |
| Slowest of the twelve cases | not re-measured | ≤ 180 s | None | Provisional |
| CI fixture parity per pull request | not applicable | none set | About 30 s for the base plan plus a few dozen audited paths | Estimate from S2 timings in LibreOffice 26.8.3 on the Mac. Not measured on the CI image. |
| CI full 1,000 pairs | not applicable | none set | 2,000 runs took 396 s with the bisection kernel and 171 s with the walk. Generating the draws is not included and adds about a minute. | Measured in LibreOffice 26.8.3 on the Mac. Not measured on the CI image. |

Notes on reading the table:

- The plan's quote rows say "per funded year". The spikes counted per draw year, which includes unfunded years. The rows above use the spikes' unit.
- The 120 s target applies to Excel for Mac. Headless LibreOffice does not meet it (about 173 s with the walk) and does not need to.
- Generating the draws is not in the 6 s. At the measured 2.3 s per million words in Excel, the Texas Example's draws are an estimated extra second or less. That is an estimate, not a measurement.
- In LibreOffice a word took 50 to 90 microseconds, so the 750,000 words of a full batch take about 40 to 70 s.
- The limits that are not negotiable carry over from the plan: zero bisection steps in direct cases, zero unexplained figure differences, zero unregistered rule changes, and no unsupported case reported as funded or unfunded.

## Not yet proven

Each item is a gap a spike or the review named. None may be assumed closed.

| Gap | What is known | What is missing |
| --- | --- | --- |
| The CI image | CI installs the Ubuntu 24.04 LibreOffice package, 24.2 series. The spikes ran 26.8.3 on macOS. | S3, S4 and S6 rerun on the CI image. The exact version. Whether a 53 KB module loads. Any timing. |
| Port rules seen on 26.8 only | Silent `Long` overflow, constant folding, Overflow on infinity, `Option VBASupport 1`, the whole-second `Timer` | The same behaviour on the CI image |
| Windows and 32-bit Excel | Nothing was run there. `LongLong` will not compile on 32-bit Excel. | Any run. The last bits of floating-point results on 32-bit Excel. Memory use. |
| Another math library | `Log`, `Cos`, `Sin` and `Sqr` match Python and the worksheet on one Mac | Normal draws on any other host or processor. This is why draws are gated on the 32-bit words. |
| Linux LibreOffice | All headless runs were on the Mac | The CI platform itself |
| Which host writes the shipped values (A10) | Open with the owner | The decision, and whether any shipped field depends on the math library |
| Empty market results at release (R1) | The release ships with empty market results today | Whether A10's example values include a market batch |
| The exact cell writer through the build | `tools/xlsx_values.write_values` writes exact text | A round-trip test through the LibreOffice re-save. How Excel for Windows parses 17-digit text. |
| Policy indexing in VBA | Indexed policy was imported from Python | The port and its parity |
| Path generation in VBA | The generator and Box-Muller are exact. Return paths were imported. | `Exp` and the construction of return paths from the draws, against Python |
| The walk on harder plans | [S8 agreed with enumeration](#harder-plans-spike-s8) on joint filers, order 2, capped conversions, the retry pass, state tax and the Marketplace credit, in Python | The same in VBA. A positive alternative minimum tax on a real scenario. Market years outside the sample. |
| An answer on a jump cent or an exhaustion point, on a real path | 0 of 26,647 walked years in S8, and none in S6. Only forced tests: 31 and 348. | A walked year that lands there, checked against an independent enumerator |
| Jump cents on the total draw | Decided by the owner after S8. S8's walk and its enumerator both used cents of the discretionary request. The choice rests on nine synthetic tests: a paying window about 0.004 dollars wide held a cent of the total draw but no discretionary cent, and the walk answered 7 to 19 dollars higher. v1.7.0's certified selection uses cents of the total draw. | A walk and an independent enumerator that both use cents of the total draw, compared on real state and Marketplace quotes |
| Edges computed as `k / 100` | Designed. S8 built edges as the mandatory amount plus whole cents. | A run with edges computed directly, including jumps that fall exactly on a cent |
| The `-1e-9` rule for paying | Decided by the owner after S8. S6 and S8 ran strict zero. In S8's forced tests, 31 cases had a margin of −1.5e-11 to −4.5e-13 and 83 had about −0.004. No walked year differed. | A run of the walk and the oracle with the rule, the count it reports, and tests at exactly `-1e-9` and just beyond |
| Withdrawal of the v1.7 sub-cent rule | Decided here. 83 forced tests would move from funded to unfunded. | A run on real paths that counts the years that move |
| The move-down rule | Designed: one step, bounded by `1e-6`, else `Needs review`. It never fired: 0 moves in S6, in S8's walked years and in S8's forced tests. S8's code allowed up to 8 steps. | A case that fires it, in both engines |
| The next-legal-request rule | Designed: once on a piece, else `Needs review`. It never fired: no predicted request failed its full quote in any spike. | A case that fires it, in both engines |
| The best failed request, ranked by full quotes | Designed. S8 ranked by predicted margins and repriced the winner. | A run that ranks by full-quote margins, and a tie that the two rankings break differently |
| The probe offset rule | Designed: `1e-6` dollars of draw, and `Needs review` when two rule changes are closer than that. S8 used the same offset. No S8 year had two changes that close. | A case with two rule changes closer than the offset |
| The retry | The rule is v1.7's. A funded retry ran only in 8 forced tests on one scenario. The retry pass ran in 28 walked years, all unfunded. S6 never took it, so the VBA retry code has never run. | A funded retry on a real path, in both engines. A count of conversions dropped on real plans. |
| The count of paying windows with no legal request | Designed | The engine code that counts and names them, and a test with a known window |
| The spending guardrail on harder plans | Ported and run on the Texas Example. S8's market paths used fixed spending. | The guardrail on the S8 scenarios |
| Plans that vary inflation | S8 ran no market paths for them. The Kansas and Oregon shared cases are of this kind. | Market paths for those plans. Kansas "no jumps found" rests on 8 base years and forced tests. |
| Married filing separately, and dependents | No spike scenario had either | A scenario of each kind |
| Hand-written schedules in VBA | S6 mirrored a hand-written federal schedule in VBA. S8's local quote was a trace of the real Python quote, which VBA cannot do. | Hand-written schedules for state tax, the Marketplace credit and conversions, and a probe that shows each lists every knot |
| Coincident knots | The joint net investment income tax threshold and Oregon's first joint cap tier fall on the same AGI. S8 logged the jump under the wrong rule. | A schedule that keeps both rule names at one knot |
| Jumps and cent edges on a real quote | Exercised in S8 in Python: 677 forced tests met a jump and 31 answers sat on a jump cent. 283 of the 677 and 7 of the 31 were under a synthetic law. | The same in VBA, and with cents of the total draw |
| Quadratic pieces on a real quote | Exercised in S8 in Python on the real Marketplace credit: 92 forced tests, 21 of them under a synthetic law | The same in VBA |
| Staircase exception | Designed in the plan. S8 walked each California step as its own jump, at up to 128 quotes in a year. | A build of the staircase method, and its time |
| Bounded-bisection exception | Designed in the plan. Unused so far. | A rule that needs it, or a decision to remove it |
| Owned brokerage and Missouri at-par | Outside the walk. S8 sent them to `Needs review`. | A method for them, or a decision that they stay `Needs review` |
| The oracle's independence | S8's oracle found jumps itself, but took exhaustion points from the walk's expression. Its sweep discarded windows within a cent of a paying legal request. | An oracle with its own exhaustion points and an unfiltered sweep |
| Speed on jump-heavy plans | Quote counts from S8 in Python. Excel times for the Texas Example only. | A timed VBA run of a jump-heavy plan |
| Cent sweeps | Bounded in S8: 2 dollars below the answer to 0.50 above it when funded, 5 dollars either side when unfunded | A wider sweep, on cents of the total draw |
| Stresses | Not ported | The 33 stresses in VBA, and their time |
| Rest of the engine in VBA | Federal slice only | State tax, Marketplace, detailed health, owned brokerage, confirmed payroll, variable prices, the conversion comparison |
| Packaging several modules | The packager, its verifier and the casing normaliser handle one module | A multi-module design and its tests |
| Port-rule checks | The token lint exists for declarations. No raw-text scan and no symbol-table check exists. | The checks named in the port rules |
| Run states, fingerprint, cancel | Designed | Any build or test. These can be tested in Excel for Mac only. |
| The write across 11 sheets | Designed: clear the fingerprint, write, restore on failure | A build, and a test that fails the write part way |
| The banner's signature | The formula banner ships today for the market run. Its text has 15 significant digits and may follow the locale. | A base-result banner. A test under another locale. |
| The recorded Mac fixture run | The drivers exist and the owner runs them by hand | The fixture run for the engine, and its record format |
| The ledger write into the full workbook | 7.6 ms into a spike workbook with 5,880 dependents (reported by the run; output not kept) | The real workbook with its real dependents |
| Undo | A scripted edit is not on the undo stack | What a user sees after a typed edit and a Calculate run |
| Trigger timing from a keystroke, and on an idle machine | Timed through scripted calls on a busy machine | Both |
| The fast and `LongLong` generator forms | Timed (reported by the run; output not kept) | A word-by-word comparison of the `LongLong` form |
| Workbook size and sheet count | Not measured | A build |

## Changes this record requires in existing tests

This record changes rules that existing tests encode. The changes below are named here and made in later units. None is made by this record.

1. **`tests/reference/enumerator.py`, the paying test.** Lines 98 and 145 test `margin >= 0`. Line 105 requires the request below to have a margin under zero. All three change to the `-1e-9` rule, or the enumerator counts the cases where strict zero and the rule differ. The enumerator works in decimal arithmetic, so the threshold must be the exact value of the double `1e-9`, inclusive.
2. **`tests/reference/enumerator.py`, the cent sweep.** `uncovered_windows` sweeps cents of the request. It must sweep cents of the total draw, which needs the mandatory amount as an offset.
3. **`tests/reference/enumerator.py`, the domain.** `legal_requests` adds only total capacity. Each account's exhaustion point and the total-draw cent edges must be passed as extras. They must be limited to the range from zero to capacity first, because the function raises an error on an extra outside it.
4. **`tests/reference/test_enumerator.py`, lines 54 to 57.** The test uses a margin of `-1e-7` and still passes under the new rule. New tests are needed at exactly `-1e-9`, which pays and is counted, and just beyond it, which does not pay.
5. **`tests/audit/v170_cases.json`, lines 72, 76, 116, 120, 208 and 212.** These entries still call A8 an open owner decision. A8 is decided.
6. **`tests/test_audit_cases.py`, line 97.** The test pins the count of checks that need a decision at 16. The count falls when the entries above are updated.
7. **The Oregon audit values.** The draws of 53 and 722 dollars predate the fix for audit item M1, which the register says moves the same cells. No expected value may be recorded from this record's figures.
8. **`tests/test_workbook_budget.py` and `tests/workbook_budget.json`.** No change is required by this record. A time budget, if the owner sets one, has no test today.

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
| Quote budget: a median of 8 full quotes or fewer per funded year | Not a target. Quote counts are recorded as evidence, per draw year, and speed is budgeted by time. | Lead's proposal after S8, reported to the owner. Budget values remain the owner's (A6). |
| Section 6: longest formula in v1.7.0 is 6,615 | 6,393, as measured in `tests/workbook_budget.json` | The budget file |
| Section 5: enumeration over the pure quote | The oracle needs an edge list and exhaustion points that do not come from the walk, plus a cent sweep on the total draw. It applies the same `-1e-9` rule, or counts the cases. | S1. Owner, after S8, for the `-1e-9` rule. The review, for exhaustion points. |
| CP3 gate: "other amounts within half a cent" | Exact equality on every compared field, on the same host in the same job | S2, S6, S7 |
| Section 5 known gap: "CI cannot run Excel VBA" | The same VBA text ran in headless LibreOffice 26.8.3 on macOS, within stated limits. Whether CI can run it is to be confirmed on the CI image. | S3 |
| A9: "use LibreOffice's VBA compatibility mode if spike S3 passes" | Follows from S3, to be confirmed on the CI image. Not decided. | The review |
| 3.2: a failed or cancelled run leaves the prior result | The same, and stricter than today's runner: no status cell is written before the run succeeds. The write clears the fingerprint first and writes it last, and restores on failure. | The review |
| S5 note: "any VBA write clears Excel's undo history" | Not observed. No claim is made until it is. | S7 |
| A10 "to confirm", A8 "to confirm", A11 "to confirm", D2 "decide explicitly" | Decided as listed under Owner decisions. Two points of A10 stay open: which host writes the values, and whether market results ship. | Owner, December 15, 2026 |
