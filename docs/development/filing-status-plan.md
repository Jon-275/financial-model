# Filing status and household structure

The current planner starts with a married couple filing jointly. The existing Single tax calculation applies after the modeled first death. The number of wage earners controls the wage split. A one-earner couple still files jointly in the current model.

## Decisions that stay separate

| Decision | Inputs and effect |
| --- | --- |
| People in the plan | The opening household and supported changes determine whose income, accounts, spending and coverage enter each year. A primary-only plan uses the person’s entered amounts from the opening year. A survivor of a joint plan uses the existing survivor assumptions. |
| Federal and state returns | The eligible filing status and facts for the year determine each return’s rates, deductions, credits, losses and tax. California generally follows the federal status. Cases that require a different federal and state status need their own model and tests. |
| Funding and reporting | Every candidate draw must recalculate the applicable return or returns before testing whether cash covers the year. Summary, the PDF, risk results and the independent comparison must agree on the assumptions and disclose excluded cases. |

Legacy workbooks keep their joint-to-survivor behavior and historical risk identity. Bind a new filing profile to the workbook schema, saved risk identity, and independent scenario reader before a selector becomes available. A valid change makes a mismatched prior batch stale. An unsupported or invalid selection suppresses current results and preserves the prior batch for inspection. A workbook must identify both its status and supported household facts before the runner starts.

## Sequence and exit evidence

1. **California policy qualification.** Finish the exact macro-enabled diagnostic run, save and reopen, and Letter and A4 print checks. Qualify a separate production candidate with its reviewed runner and report before enabling the new format in public downloads. Keep the California policy identity and verify the legacy migration behavior.
2. **Single from the opening year.** Model one full-year California resident with that person’s own wages, spending, benefits and accounts. Use one filing unit and one set of applicable coverage and Medicare lookback facts. Exercise base, targeting, fixed and flexible paths, stresses, and print in the same workbook. Verify that an unchanged joint or survivor scenario produces the prior results. Check shortfall timing, both loss carryforwards and owner-level balances against independent expectations.
3. **Married filing separately.** Start with two spouses domiciled in California for the full year and eligible for the standard deduction. Use two return ledgers and reconcile them to one household cash ledger. Represent community versus separate income and deductions by owner. Determine how each candidate transaction affects both returns, including savings, payroll, Social Security, losses, Roth eligibility, AMT, investment income tax, Marketplace credits and Medicare surcharges. Require explicit facts for applicable living arrangements. Treat spouse itemizing, special community-property exceptions, and differing state and federal status as unsupported until covered by their own rules and tests.
4. **Head of household and qualifying surviving spouse.** Verify eligibility from modeled household facts and the applicable tax year. Keep surviving-spouse eligibility separate from the existing survivor cash-flow assumptions. Qualify deductions, credits and health calculations as well as ordinary tax. Handle unsupported facts with a named input review rather than selecting a nearby status.

For each supported profile, pin the effective year and published inputs. Establish independent expected cases at bracket and eligibility boundaries, including changes in filing status and stale saved results. Verify the workbook template, native risk capture, Python calculation and printed output before publishing the option. Excel for Windows remains unverified.

## Single base projection diagnostic

`tools/model_plan.py --test-single-filing-profile` creates a disposable one-person or joint workbook. The normal build keeps the current joint-to-survivor behavior. The diagnostic validates the active profile in `Inputs` row 137 and checks annual household identity separately from the filing code. Single uses the entered amounts for that person and requires primary ownership of the modeled traditional account and HSA. Spouse and survivor assumptions stay in the file for Joint scenarios and have no effect on Single calculations or printed assumptions. The diagnostic assumes Single filing in both Medicare lookback years. The release profile will require the applicable prior return facts.

Run `PYTHONPATH=tools python tests/single_profile_acceptance.py` to rebuild and compare the Single and survivor annual ledgers in Calc and Python. The native workbook and ordinary risk entry point reject the diagnostic until the versioned market context and both engine paths are qualified. The workbook, PDF, and public guides stay on the released scope until then.

## Annual trial verification

The opt-in live trial diagnostic uses the same annual formulas as the base workbook. Single and survivor cases exercise fixed and flexible spending, early losses, inflation and a medical reserve. Calc and Excel for Mac 16.115.2 each reconciled 2,304 annual values across six valid cases and blocked an invalid profile. Batch runs and publication remain disabled while saved risk identity and prior-year Medicare filing facts are qualified. [Desktop evidence](https://github.com/Jon-275/financial-model/pull/89)

The authoring-only `--test-single-native-identity` diagnostic adds explicit California and dated Medicare return facts to the v3 worksheet record. The live trial uses the validation for its selected end age. Before enabling saved batches, add a separate preflight for the longest batch horizon, which can extend to age 105. Check it before the runner changes the output areas so a missing return needed only by a stress case blocks the run.

## Primary sources

- Medicare looks at the filed status and income for the applicable past tax year. The dated-history diagnostic verifies those two facts when covered people need them. It also checks an extended market trial, where the additional year can make a past return relevant. [SSA Medicare lookback](https://secure.ssa.gov/poms.nsf/lnx/0601101010) · [SSA filing status and tiers](https://secure.ssa.gov/poms.nsf/lnx/0601101020)

- Federal status eligibility and 2026 amounts. [IRS filing status](https://www.irs.gov/filing/filing-status) · [IRS Revenue Procedure 2025-32](https://www.irs.gov/irb/2025-45_IRB)
- Separate returns and community income. [IRS Publication 555](https://www.irs.gov/publications/p555) · [California separate-filing guidance](https://www.ftb.ca.gov/file/personal/filing-status/married-rdp-filing-separately.html)
- California filing rules and rate schedules. [California filing status](https://www.ftb.ca.gov/file/personal/filing-status/) · [2026 California rate schedules](https://www.ftb.ca.gov/forms/2026/2026-540-tax-rate-schedules.pdf)
