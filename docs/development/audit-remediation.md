# Financial model audit remediation

Started December 4, 2026. Use the published [v1.6.0 release](../releases/v1.6.0.md) as the audit baseline. The workbook SHA-256 is `e474699f1b745fc4a56700aeaa5984b5e5e2001101abe2c8e82ef8fbe71fdd00`. The [Mac evidence](state-expansion-plan.md#recovery-candidate-mac-qualification) covers the tested scenarios and their saved results.

## Scope and assumptions

Oregon's ordinary and dated Marketplace-to-Medicare routes have different limits. Kansas's restricted coverage and nominal state forecast are separate issues. Missouri v1.6.0 has prepared market examples. [Editable Missouri](enhancement-plan.md) remains a separate qualification. Apply the published federal payroll treatment for eligible HSA contributions and preserve the applicable California treatment. Budget healthcare estimates and deterministic horizons need visible labels. Detailed healthcare already checks the applicable historical returns.

## Work and exit evidence

| Change | Accountable role | Evidence required to close | Status |
| --- | --- | --- | --- |
| Explain the state and filing coverage in public guides | Workbook documentation | README, website and guide agree on base, market and the main Oregon and Kansas limits. Missouri matches the published artifact. | In progress |
| Fix the Texas Single example and show result readiness | Workbook UX | One displayed earner. Spouse assumptions are inapplicable in Single and survive switching back to Joint. Plan Inputs and Summary explain withheld or stale results. Compare example results and rebuild the matching PDF and previews. | In progress |
| Make the local checks reproducible | Build maintainer | Shared dependency pins, clean Python setup, quick and Calc checks, explicit missing Calc result, and reproducible report and release commands. Historical results remain available through linked records. | In progress |
| Audit an exact released workbook without running Excel | Independent reviewer | Read-only validation of candidate, inputs, route, native save and comparison evidence. Work from a clean checkout and fail on wrong version, stale results, or altered captures. | In progress |
| Add elective early distribution access | Funding engineer | Date and account-eligibility checks, federal and applicable state additional tax in the search, and the age-45, age-59½, workplace-access and depletion fixtures. Tell users when savings exist but cannot pay this year's bills. | In progress |
| Qualify substantially equal periodic payments | Tax reviewer | Confirmed payment schedule first. Separate reviewed IRS methods, applicable period, permitted changes and recapture. Check a completed and an altered schedule. | In progress |
| Enforce 401(k), HSA and payroll rules | Payroll and tax reviewer | Dated limits by owner, compensation, coverage and eligibility. Preserve IRA checks. Reconcile requested and accepted amounts, employer funding, catch-ups, wage ceilings and federal and California payroll tax. | In progress |
| Correct California credit steps and review dated tables | Tax reviewer | Official Form 540 step and floor tests, plus withdrawals on both sides of reachable tax cliffs. Verify published tax and Social Security years. Use a separate wage-index forecast and review Kansas certified changes. | In progress |
| Agree on brokerage flow timing | Funding engineer | Begin-year draws and end-year deposits, consistent taxable income and basis, gain and loss checks, and annual and trial parity on full and partial liquidation. | In progress |
| Distinguish unpaid bills and financing | Funding engineer | Reconcile tax payable, arrears and optional borrowing with explicit interest and repayment. Verify a crash, depletion, recovery and repayment. | In progress |
| Model each adult and either survivor | Household policy reviewer | Separate work and claim dates, account ownership, Roth IRA and workplace assets, required distributions, and death-year and later filing. Verify either survivor and the applicable own, spousal and survivor benefits. | Planned |
| Improve Medicare, Marketplace and long-term care | Healthcare reviewer | Budget estimates are labeled. Detailed coverage uses dated return income and status and rejects a missing applicable lookback. Verify staggered enrollment, conversions, coverage transitions and long-term care for either person. | Planned |
| Extend Oregon and Kansas scope | State policy reviewers | Qualify each additional account, income, saving and coverage combination in both base and market. Preserve checks for remaining unsupported inputs. | Planned |
| Share inflation paths across runtimes | Model engineer | Match fixed and variable paths in Excel, VBA and Python for cash, taxes, medical prices and purchasing power. Include deflation and distinct state indexing. | Planned |
| Calibrate market risk displays and defaults | Model risk reviewer | Report conditional horizons at 95, 100 and 105 and guardrail usage. Compare fixed and variable inflation, sequence stresses and one sourced return model alternative before changing defaults. | Planned |
| Migrate formula and VBA generation | Workbook engineer | Versioned input, policy and output contracts. Move one module at a time to explicit generation and replay formulas, run states and financial results. Preserve source fingerprints and independent calculations. | Planned |
| Check formula errors and supported Excel versions | Workbook engineer | Verify first chronological shortfall without relying on MINIFS. Preserve exact BITXOR seed results. Classify formula checks and expose errors that would otherwise appear as valid zeros or blanks. Record supported Mac builds. | In progress |
| Reduce workbook size and Mac runtime | VBA engineer | Measure funding XML, duplicated conditions, full, scoped and rebuild calculation counts, and cold and warm timings. Test a delayed and a hung calculation separately and retain the prior inspected batch. Continue [R2](enhancement-plan.md#delivery-ledger). | Planned |

## Order and release

Correct disclosure and establish the reproducible baseline first. Deliver early access, contribution and payroll limits, dated taxes, and brokerage timing as focused financial changes. Qualify household transitions and state expansion after their shared rules. Migrate the compiler and optimize the runner against the reconciled baseline. Use separate PRs for financial calculations, runtime changes, and release claims.

Use fictional inputs and official effective-year sources. Each financial PR requires a regression that fails on the old behavior and a matching independent result. For release, keep the existing protected checks. Use licensed Excel for Mac for the affected Single and Joint cases. When market results change, verify the matched 1,000 pairs and 33 stresses, save and reopen, and check stale results. Publish only the matching workbook, PDF, previews, and guides. Windows remains unverified.

## First implementation batch

| Work | Evidence | Remaining before closure |
| --- | --- | --- |
| Current release scope | [PR #340](https://github.com/Jon-275/financial-model/pull/340) aligns the public guide and site with the v1.6.0 workbook. The local build and link checks passed. | Verify the deployed guides and live downloads. |
| Local checks | [PR #341](https://github.com/Jon-275/financial-model/pull/341) uses shared pinned PDF dependencies. The fresh environment checked six pages, 324 Summary cells, 244 chart values, and the registered workbook. | Complete the protected checks. |
| Read-only audit | [PR #342](https://github.com/Jon-275/financial-model/pull/342) checks the exact registered workbook and all 2,033 saved outcomes. Archived results reconciled for all 12 state and filing combinations in local replay. | Deliver the portable archive and confirm a clean replay from downloaded bytes. |
| Texas example | [PR #344](https://github.com/Jon-275/financial-model/pull/344) clears the spouse age and sets one earner. The rebuilt source passed its input checks. | Check the new workbook, Summary and PDF in Mac Excel. |
| California credit | [PR #343](https://github.com/Jon-275/financial-model/pull/343) adds the published 2025 and 2026 credit steps. [PR #345](https://github.com/Jon-275/financial-model/pull/345) compares legal withdrawal amounts on both sides of reachable credit thresholds. | Connect the worksheet and market paths with an explicit forecast for unpublished years. |
| First shortfall | [PR #346](https://github.com/Jon-275/financial-model/pull/346) finds the first year with a shortfall of at least one cent. Calc preserved pending and error states. | Verify the rebuilt workbook on Mac and review the remaining formula error paths. |
| Contribution safeguards | [PR #347](https://github.com/Jon-275/financial-model/pull/347) tests 2026 and 2027 contribution limits by owner. The payroll calculation checks eligible HSA amounts against separate federal and California wage bases. | Connect accepted amounts to the worksheet and market ledgers, then verify the combined results. |
| Account access | Independent cases check the exact age boundary, an age-45 taxable IRA draw, and separate federal and California additional tax. The reviewed SEPP inputs reproduce the IRS payment examples and identify a changed payment schedule. | Collect the owner and account facts in Plan Inputs and qualify the worksheet and market paths. |
| Brokerage and financing | The independent brokerage quote prices the sale, retained income and basis from the same draw. Financing reconciles the loan and unpaid bills through depletion and recovery. | Prove the brokerage search across tax and premium credit changes. Compare both annual ledgers and saved market results in Excel. |
| Missouri qualification | The editable Single diagnostic saved 2,033 results in Mac Excel. Independent replay matched 4,018 base fields across 41 years and 593,784 market fields, including three ranked histories. The corrected candidate completed 10 pairs and 33 stresses, saved the exact VBA, and reopened with its results current. | The full corrected candidate still requires Single and Joint edit, rerun, and save-and-reopen evidence, plus the other state and filing checks. |

These changes are being verified against v1.6.0. The published workbook and PDF remain the starting point for the release checks.
