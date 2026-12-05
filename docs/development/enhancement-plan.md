# Retirement Planner enhancement plan

Status on November 30, 2026. The delivery ledger tracks implementation and release evidence against these contracts.

## Baseline and intended outcome

Use the published `v1.0.0` workbook and source commit `6573e1e` as the comparison point. The release records Excel for Mac 16.115 and a reconciled 1,000-pair run with 33 stresses. It already includes a native runner, guidance for 100 and 1,000 pairs, a fictional walkthrough, a six-page report, and federal and California calculations. The reconciled Mac timing matrix is the basis for the public runtime guidance. D1 established the 100-pair Mac baseline. [Measured runtimes](../risk-analysis.md#measured-runtime) · [Baseline release](https://github.com/Jon-275/financial-model/releases/tag/v1.0.0) · [D1 baseline](desktop-verification.md#november-24-2026-baseline)

The target is a faster, easier-to-use local planner with reproducible financial results. Desktop verification covers licensed Excel for Mac. Excel for Windows remains unverified. Keep the ledgers open to inspection, use fictional release fixtures, and keep household data offline. Verify each tax jurisdiction before adding it to release claims. The six-state qualification is recorded for [v1.6.0](../releases/v1.6.0.md).

## Delivery ledger

Each open row is a branch or a short stack. The owner column names an accountable role. Assign a maintainer and independent reviewer in the PR before starting implementation. Estimates are focused engineering days for one Python/Excel engineer with part-time reviewers. Provisioning and review wait time sit outside those estimates.

| ID | Change and dependencies | Accountable role | Exit evidence | Status and evidence |
| --- | --- | --- | --- | --- |
| D0 | Pinned dev-loop pilot and shared repository instructions | Maintainer | Existing gates green, all review threads closed, hygiene checks green on the same head | **Complete**. [Pilot merged in PR #31](https://github.com/Jon-275/financial-model/pull/31). [Commit policy updated in PR #35](https://github.com/Jon-275/financial-model/pull/35). |
| P0 | Implementation contracts, compatibility protocol and study materials | Product/engineering lead | Every workstream has dependencies, fixtures, a release gate and an owner role | **Complete**. [Merged in PR #32](https://github.com/Jon-275/financial-model/pull/32). |
| D1 | Desktop fixture builder, versioned evidence checker and runbook, after P0 | Excel engineer | Verified input hash, fixture replay, rejected partial or wrong-candidate evidence, first reconciled Mac run | **Complete**. [Merged in PR #33](https://github.com/Jon-275/financial-model/pull/33). [Mac baseline verified](desktop-verification.md#november-24-2026-baseline). |
| D2 | Five-person fictional baseline study | UX research lead | Staff preparation archived | **Canceled**. No participant sessions remain planned. [Staff preparation](first-use-and-web.md#staff-preparation) and [frozen v1.0.0 acquisition route](first-use-and-web.md#freeze-the-acquisition-route). |
| D3 | Verify the exact release artifact in Excel for Mac, after D1 | Excel engineer | Reconciled results, save and reopen, and Letter and A4 print evidence | **Complete**. [v1.0.1 verified in Excel for Mac 16.115.2](first-use-report-evidence.md#saved-native-risk-run). Reuse this checklist for each new candidate. |
| D4 | Required drift check and workflow-event rehearsal | Repository maintainer | A drifted head blocks merging, labels cannot bypass it, existing gates still required | **Complete**. The reusable workflow reports **drift / Repository drift check**. GitHub Actions [detected a deliberate change](https://github.com/Jon-275/financial-model/actions/runs/46058858980), kept the failure through both label events, and [passed after restoration](https://github.com/Jon-275/financial-model/actions/runs/46059154247). See [rollout evidence](https://github.com/Jon-275/financial-model/pull/80) and [active branch rules](https://github.com/Jon-275/financial-model/rules). |
| R1 | Time and count native runner stages, after D1. 2–4 days | VBA engineer | Instrumentation parity and a cold/warm Mac baseline | **Complete**. [24/24 Mac release timings verified](desktop-verification.md#november-25-2026-mac-matrix). [Four standard Mac stage profiles verified](desktop-verification.md#november-25-2026-mac-stage-profiles) on diagnostic source `042d6a7`. [PR #37](https://github.com/Jon-275/financial-model/pull/37). |
| R2 | Fix measured performance bottlenecks, one cause per PR, after the R1 Mac baseline. 4–10 days for first candidate | VBA engineer and quant reviewer | Matched Mac timing and independent reconciliation of financial results | **Open**. [Matched 1,000-pair Mac proof comparison](desktop-verification.md#replicated-1000-pair-mac-funding-proof-comparison) reconciled all eight captures. The proof warm median was 22.97% lower and missed the 25% target. Production qualification remains open for stale funding, tax and benefit boundaries, conversion policies and unfunded years. |
| U1 | Improve the first-use flow, Explore/Final controls and reporting. 3–6 days | UX designer and Excel engineer | Maintainer walkthrough and accessibility checks pass. Report and native run remain equivalent. | **Complete in v1.4.0**. The ordered form, workbook lessons, native market runs and matching reports passed release qualification. [Input redesign PR #162](https://github.com/Jon-275/financial-model/pull/162) · [Mac and release evidence](#ordered-inputs-native-qualification) · [Release](https://github.com/Jon-275/financial-model/releases/tag/v1.4.0) |
| T1 | Introduce a versioned state policy contract with California as the only exposed state, after P0. 3–5 days | Financial engineer | Exact legacy behavior, validated state identity through every consumer, and published matching workbook and report | **Complete**. [v1.1.0](https://github.com/Jon-275/financial-model/releases/tag/v1.1.0) published after Mac and Calc qualification. The workbook, tagged PDF, website previews and download checksums match. [Production evidence](model-contracts.md#california-production-candidate) · [Release PR](https://github.com/Jon-275/financial-model/pull/107) |
| T2 | Add Florida as the pilot and release it with independently verified documentation, after T1. 3–6 days | Tax owner and financial engineer | Official sources, state/federal golden fixtures, annual refresh owner, full workbook and report evidence | **Complete in v1.2.0**. Calc reconciled 4,032 annual and trial values and 124 conversion checks. Excel for Mac reconciled 1,000 pairs, 33 stresses and three ranked funding histories. Save, reopen, six native prints and the matching tagged PDF passed. [Tax engine](https://github.com/Jon-275/financial-model/pull/108) · [Workbook and Calc](https://github.com/Jon-275/financial-model/pull/109) · [Desktop and report evidence](model-contracts.md#florida-desktop-qualification) · [Release](https://github.com/Jon-275/financial-model/releases/tag/v1.2.0) |
| T3 | Add Texas, Kansas, Missouri and Oregon in separate policy PRs | Tax owner and state policy reviewers | Annual source records, independent state and profile checks, and matched public workbook, report and guides | **Complete in v1.6.0**. Texas, Kansas and Oregon support editable Single and Joint plans. Missouri has two prepared market examples. [State-by-state progress](state-expansion-plan.md#published-workbook-and-pilot) |
| T4 | Add editable Missouri Single and Joint plans in the shared workbook | Tax owner, workbook engineer and independent reviewer | Independently reconcile the base plan and full Mac Excel market batch for both profiles after editing Plan Inputs. Verify the public workbook, example PDF and guides together. | **In progress**. Mac Excel reconciled the editable Single and Joint base plans and diagnostic market batches. Full qualification is open. [Plan](#editable-missouri-qualification) · [Evidence](missouri-editable-evidence.md) |
| E1a | Enterprise test publisher and signing lane | Release engineering and desktop IT | — | **Canceled**. |
| E1b | Enterprise managed distribution and signed-artifact qualification | Release and support owners | — | **Canceled**. |
| E2 | Evaluation of review labels, health reporting and reviewer migration | Repository maintainer | — | **Canceled**. Existing review gates remain required. |
| W1 | Fictional read-only web companion | Product and engineering leads | — | **Canceled**. |
| W2 | Private offline web calculator | Web engineering and privacy owners | — | **Canceled**. |

### Editable Missouri qualification

1. Add a dated Missouri policy for full-year residents using the standard deduction. Apply the federal filing profile to federal tax. For a Missouri combined return, classify income by owner, allocate Missouri taxable income by the required whole-percent shares, then apply the state chart to each owner. Record the state chart source and forecast separately from the federal schedule.
2. Apply that policy at every withdrawal amount considered by the shared base and trial funding calculations. Account for Missouri's federal-tax deduction tiers, retirement deductions and combined-return allocation breaks alongside the existing account and health insurance thresholds. Verify the selected draw and the closing balances, including taxes and unpaid spending carried forward.
3. Offer **MO** in **Plan Inputs**. Use the same assumptions for **Summary**, the base projection and **Run market risk**. Each result must identify its active scenario, filing profile and inputs. Editing an active assumption makes the old batch stale. Only a complete matching batch can become current.
4. Compare fictional Single and Joint plans entered in **Plan Inputs** with the independent model. Run 1,000 pairs and 33 stresses for each profile in Excel for Mac. After changing an assumption, check that the batch becomes stale, rerun and save and reopen the workbook. Verify the matching print and example PDF and check that the five existing editable states still work. Windows remains unverified.
5. Update the workbook instructions, guides and website with the checked scope. Publish the matching workbook and PDF through the protected release workflow and verify the live files and guide links.

### Ordered Inputs preview

The **Plan Inputs** sheet puts household and dates, income, savings, and
spending first. Summary follows the common sections. One-time expenses are
last. The roof example is in the notes and the entry rows start blank. All
household entries have one editable location. The protected model grid uses
versioned links. The course and reference use the same section names.
[Workbook lessons](../README.md#learn-by-doing)

Excel for Mac 16.115.2 opened the preview and displayed the first-use flow on
the built-in screen. The relocated state and filing dropdowns and the
scenario switch worked. A $12,000 roof replacement in 2032 flowed through
both the Florida Single and California Joint cases. The saved Joint case
reconciled 5,760 values against the independent calculation. The roof cost
was $13,916.32 in projected dollars. Calc reconciled 23,040 values across
Florida Single and California Joint, each with and without the roof expense.
Both blank-expense cases reproduced the baseline. Invalid pasted state and
expense values blocked the projection. Windows remains unverified.

The production workbook uses this layout. [Build and verify the workbook](../../tests/README.md#verify-ordered-inputs)

### Ordered Inputs native qualification

On November 30, 2026, desktop Excel for Mac 16.115.26112215 on Apple M5 Pro
and macOS 26.7.3 (25G342) recalculated the four fictional state and household
cases. Each matched the independent calculation for the base plan, fixed and
flexible paths, all 33 stresses, and three ranked funding histories. The
1,000-pair case started from the packaged benchmark workbook. Timings cover
the native run before save and apply to these cases.

| State | Household filing profile | Pairs | Outcomes | Annual fields checked | Native time |
| --- | --- | ---: | ---: | ---: | ---: |
| FL | Single | 1,000 | 2,033 | 5,760 | 955.73 s |
| CA | Single | 25 | 83 | 5,760 | 56.52 s |
| CA | Joint | 25 | 83 | 5,760 | 54.37 s |
| FL | Joint | 25 | 83 | 5,760 | 46.18 s |

The previous release recorded 595 seconds for its 1,000-pair example in a
separate session. In a same-session 25-pair comparison, the earlier layout
took 55.58 and 65.24 seconds. The ordered layout took 48.55 and 51.58
seconds. A matched full-size comparison remains part of R2.
[Earlier release timing](filing-status-plan.md#combined-workbook-release-evidence)

The full run reconciled 573,306 trial fields, 378 funding balance fields,
three ranked path IDs and 14,367 funding ledger fields. The save reopened
with the same current result, completion record, and file hash. Changing the
state or filing profile on **Plan Inputs** marked prior results stale and
hid them from the reports. Each edit preserved 595,814 stored trial and
funding fields. The Calc checks also covered all four state and filing
combinations, the roof expense, and blank and invalid inputs. Mac Excel
blocked the projection and market run when the Joint spouse age was blank.
Single accepted a blank spouse age, and Joint accepted an explicit zero.

After the native runs, seven active-value display formulas were refined.
Mac Excel verified that blank cells and empty text display as blank
and that an explicit zero stays visible. The release workbook uses the
same financial formulas and VBA as the benchmark workbook. Its
1,000-pair reference matched the saved native benchmark results.

Four Mac Summary PDFs passed in Letter and A4, each in today's and
future dollars. Both Annual Detail exports showed the opening year and 60
projection years and matched 549 saved cells each. The largest native chart
difference was 0.829 PDF points. The six-page tagged example matched 324 Summary cells and
244 chart values and includes six bookmarks. The website previews came
from pages 1, 3 and 5 of that PDF. Excel for Windows remains unverified.

| Native Mac export | Paper | View | Pages | Cells checked | SHA-256 |
| --- | --- | --- | ---: | ---: | --- |
| Summary | Letter | Today's dollars | 6 | 324 | `9505eaead77ec3beb9bcdba830144b020f1a2e1b67b1de8a0e1dd89fc6b40fe3` |
| Summary | A4 | Today's dollars | 6 | 324 | `a6ba35482862befbff3bc1aca5d5f9d2911e5f2bf6edceae184aadd87c0ede47` |
| Summary | Letter | Future dollars | 6 | 324 | `3c1fa05139cfcf7b03dff2b1a0c06e056a8c77d9b16a9036e23ad7ab83adfdf5` |
| Summary | A4 | Future dollars | 6 | 324 | `ab90ba3aa93a9d894baa5ce37a403df95cc5067fb44a4017537061674f7b631a` |
| Annual Detail | Letter | Today's dollars | 2 | 549 | `0b7a8f4de80e74f9b9c012979ba0c32f814f0e291dd9ebc55c28fbcd6bfb130f` |
| Annual Detail | A4 | Today's dollars | 2 | 549 | `fe2693b4ee2fe41c1b1959c47367a6e265b022d932e482693e0e4ddf88d8c93a` |

| Artifact | SHA-256 |
| --- | --- |
| Released workbook | `83652a129df9b12712c59ad5e855ab6b73fbd7711c0bbe52d46fee3aa54dd5ea` |
| Release 1,000-pair reference | `e2f09490c17de01bf5ce4a596eec4c586ff48aa71c60fdf7a9d4546bf7f65f0e` |
| Native benchmark workbook | `159db39f454cdb269dc6a4d5a8c2c717d4acfe720efe21ff956b957acef6bd0d` |
| Reopened Mac save | `5b1cc0db3b1510ab4877484955f60d8666b916e27b3b48d77407f6004eacde64` |
| Independent benchmark reference | `e8e10b868a9bb1eeb73332ac04d0714fa004899a3bb4bf9f45963c6ae0aee786` |
| Tagged example PDF | `3da6babfb617533b2163330edc775fec48f6e252e15abe4a678f68857750bd6c` |

## Financial model audit

The [audit remediation ledger](audit-remediation.md) tracks the v1.6.0 findings, implementation order, and evidence required to close each item.

## Next work

1. Rehearse the California and Florida annual tax review before adding more states. Record effective years, agency sources, the checks that changed, and the maintainer who reviewed them. [Annual tax review](../annual-tax-review.md)
2. Continue separate returns in a separate change by carrying owner data across years and integrating coverage, funding and risk. Extend the bounded dependent-household scenarios through filing transitions, coverage and asset funding.
3. Keep R2 separate from tax releases. Verify the production stale-funding repair and selected draw against independent cases for tax and benefit boundaries, conversion policies and unfunded years. Then run matched 1,000-pair warm full-range benchmarks on Mac. Target at least a 25% reduction in warm median runtime, with no more than 10% regression on any other required fixture.

Use the published state maintenance cycle for the released state choices. Keep tax and native-runner changes in separate worktrees until release integration.

At the end of each PR, update the ledger entry with the PR, exact candidate commit, evidence link and any remaining blocker. Use **Open**, **Complete**, or **Canceled** for the status. Revisit the ledger at each release and transfer ongoing tax and platform ownership to named maintainers.

## Filing status work

The Python calculation requires an exact supported filing code and keeps filing status separate from the survivor’s spending, benefits, accounts and coverage. In v1.6.0, scenario 3 can start with Joint or Single in California, Florida, Texas, Kansas or Oregon. The prepared Missouri examples use Single in scenario 1 and Joint in scenario 2. [Filing status plan](filing-status-plan.md) · [Reference cases](filing-policy-evidence.md)

| Filing option | Progress | Release gate |
| --- | --- | --- |
| Single from the opening year | **Complete in v1.3.0**. Calc reconciled all four combinations. The Florida Single Mac run reconciled 1,000 pairs and 33 stresses, saved and reopened. Letter and A4 exports passed. [Release evidence](filing-status-plan.md#combined-workbook-release-evidence) | The workbook, tagged PDF, guides and previews ship together. [Release PR](https://github.com/Jon-275/financial-model/pull/118) |
| Married filing separately | A fictional one-year workbook reconciles two 2026 California returns to one household cash decision. The covered draw and capped shortfall passed save and reopen in Calc and Excel for Mac. [Desktop evidence](filing-status-plan.md#one-year-separate-returns-on-mac) · [Workbook](https://github.com/Jon-275/financial-model/pull/101) | Add multi-year owner balances, coverage, funding and risk integration before adding a public filing option. |
| Head of household and qualifying surviving spouse | A one-year California wage case verifies eligibility, income tax, employee payroll and cash after dependent and health costs. [Eligibility examples](https://github.com/Jon-275/financial-model/pull/91) · [Income tax quote](https://github.com/Jon-275/financial-model/pull/99) · [Cash evidence](filing-policy-evidence.md#cash-from-2026-wages) | Qualify transitions between years, additional sources of income, coverage, asset funding and workbook outputs before adding the public elections. |

## How the modules fit together

| Stage | Existing seam | Contract for the enhancement |
| --- | --- | --- |
| Scenario capture | `Inputs`, `model_plan.py`, `risk_engine/scenario.py` | Validate active scenario and supported scope. Convert explicit scenario inputs, policy IDs and effective years into a versioned immutable run input. Preserve legacy schema handling and separate display preferences. |
| Policy and annual funding | `tax_policy.py`, `published_tax.py`, `funding_search.py`, `targeting.py`, `healthcare.py` | Resolve federal and state policy before evaluating each withdrawal candidate. Find the feasible draw using tax, healthcare and account access rules. Commit closing state once per modeled year. |
| Workbook and independent reference | `author_model.py`, `package_model.py`, `native_risk.py`, `risk_engine/annual.py`, `risk_engine/tax.py` | Build base and trial worksheets from the same formula sources. Keep the Python implementation independent so it can detect financial errors, with matching policy data and output semantics. |
| Path generation and execution | `native_random.py`, `risk_engine/native_paths.py`, `RunMarketRisk.bas` | Derive market paths by seed and trial ID. Run fixed and flexible policies against the same draws. Retain verified fallback and recovery while optimizing the measured bottleneck. |
| Capture, report and export | `native_capture.py`, `native_results.py`, `plan_report.py`, `dashboard_package.py` | Validate and publish one complete batch. Derive the report and PDF from the saved batch, showing its scope, status and run parameters. Preserve the ability to inspect individual trial ledgers. |
| Release | `build_model.sh`, `native_bootstrap.py`, `package_macro.py`, `check_workbook_commit.py`, `build_site.py` | Reconcile from fictional fixtures and audit the packaged VBA and workbook content. Bind the exact tested downloadable workbook, PDF and checksums to a reviewed release. |

Use the [model contracts](model-contracts.md) for calculation and interface details, [desktop verification](desktop-verification.md) for evidence and performance, and the [workbook experience plan](first-use-and-web.md) for first-use changes and archived study materials.

## Development and review

1. Use a worktree and topic branch per concern. Start with a short PR description covering the proposed behavior, inputs and outputs, invariants, prior-release behavior, fixtures, and rollback. Make each stack commit buildable and keep individual PRs within the dev-loop size budget. Review generated XLSM and PDF artifacts with their source and evidence even though binary files count as zero lines.
2. Build the failing boundary or regression case before behavior changes. Verify formula, independent Python, saved workbook and presentation at the layers affected. For execution-state changes, test selection, error handling, protection restoration and stale results. Keep performance measurement independent of financial output and exclude personal data from review artifacts.
3. Run `devloop doctor --check`, changelog and size checks when available, then the relevant workbook and site checks. Keep `Workbook checks`, `Greptile Review`, `Gemini Review` and thread resolution required. On the latest PR head, wait for reviewers, answer every finding with its disposition and evidence, and push the fixes together. Merge through PRs after the checks pass. Use merge commits for stacks and retarget the dependent PR before deleting its base branch. [Maintainer checks](../../tests/README.md) · [Branch rules](https://github.com/Jon-275/financial-model/rules/27295551)
4. Keep D4’s required drift check and the existing branch gates. The hosted rehearsal recorded a same-head failure through two label changes and a pass after repair. The advisory hygiene workflow handles label events.

## Desktop release and rollback

- Assign a release owner, independent financial reviewer, desktop publisher and support owner. Record the Excel for Mac edition, build and locale used for verification. Keep fork CI on isolated workers without release or desktop credentials.
- Build an immutable release candidate once. Its evidence binds source, dependency and tax-data revisions, the fixture set, workbook/PDF hashes and exact validation results. Financial outputs must be reproducible under pinned inputs. Build timestamps can change bytes, so promote the exact candidate that was tested. Tag and verify the workbook, example PDF, license and checksum set, then make the site use those approved artifacts. [Publishing process](../publishing.md)
- Keep release permissions and credentials isolated from PR workflows. Pin automation dependencies, make workflow edits independently reviewable, use least-privilege tokens and retain promotion evidence. Store only synthetic test artifacts, aggregate study results and release metadata. Keep personal XLSM files, PDFs, values and assumption fingerprints out of model reviews, CI, issue reports and telemetry.
- Restore the prior verified workbook and matching site links if a release needs rollback. Preserve users' files and rerun privacy, checksum and compatibility smoke tests. For a suspected financial error, stop distributing the affected version, reproduce it with fictional data, record affected versions and publish the correction after independent reconciliation. Publish release notes with supported platforms, state/year scope, tested limits and recovery instructions.
