# Filing status and household structure

In the public workbook, **Inputs → Scenario to view or edit** selects an assumption set. Each set starts with a married couple filing jointly and uses Single after the modeled first death. The number of wage earners controls the wage split. The state's tax policy follows the California or Florida choice for that scenario.

The guarded test workbook stores the **State tax jurisdiction** and **Household filing profile** with each scenario. California (`CA`) is the supported state. The profile accepts Joint or Single. The dated return rows record prior filings for Medicare and do not choose the opening household. Add a state or filing option only after the applicable policy, household inputs and financial outputs are verified.

## Decisions that stay separate

| Decision | Inputs and effect |
| --- | --- |
| People in the plan | The opening household and supported changes determine whose income, accounts, spending and coverage enter each year. A primary-only plan uses the person’s entered amounts from the opening year. A survivor of a joint plan uses the existing survivor assumptions. |
| Federal and state returns | The eligible filing status and facts for the year determine each return’s rates, deductions, credits, losses and tax. California generally follows the federal status. Cases that require a different federal and state status need their own model and tests. |
| Funding and reporting | Every candidate draw must recalculate the applicable return or returns before testing whether cash covers the year. Summary, the PDF, risk results and the independent comparison must agree on the assumptions and disclose excluded cases. |

Legacy workbooks keep their joint-to-survivor behavior and historical risk identity. Bind a new filing profile to the workbook schema, saved risk identity, and independent scenario reader before a selector becomes available. A valid change makes a mismatched prior batch stale. An unsupported or invalid selection suppresses current results and preserves the prior batch for inspection. A workbook must identify both its status and supported household facts before the runner starts.

## Sequence and exit evidence

1. **California policy qualification.** The [production candidate](model-contracts.md#california-production-candidate) passed the Mac run, save and reopen, invalid-input and print checks. Bind that verified workbook and tagged report to the release files and confirm the legacy migration before enabling the format in public downloads.
2. **Single from the opening year.** Model one full-year California resident with that person’s own wages, spending, benefits and accounts. Use one filing unit and one set of applicable coverage and Medicare lookback facts. Exercise base, targeting, fixed and flexible paths, stresses, and print in the same workbook. Verify that an unchanged joint or survivor scenario produces the prior results. Check shortfall timing, both loss carryforwards and owner-level balances against independent expectations.
3. **Married filing separately.** Start with two spouses domiciled in California for the full year and eligible for the standard deduction. Use two return ledgers and reconcile them to one household cash ledger. Represent community versus separate income and deductions by owner. Determine how each candidate transaction affects both returns, including savings, payroll, Social Security, losses, Roth eligibility, AMT, investment income tax, Marketplace credits and Medicare surcharges. Require explicit facts for applicable living arrangements. Treat spouse itemizing, special community-property exceptions, and differing state and federal status as unsupported until covered by their own rules and tests.
4. **Head of household and qualifying surviving spouse.** Verify eligibility from modeled household facts and the applicable tax year. Keep surviving-spouse eligibility separate from the existing survivor cash-flow assumptions. Qualify deductions, credits and health calculations as well as ordinary tax. Handle unsupported facts with a named input review rather than selecting a nearby status.

For each supported profile, pin the effective year and published inputs. Establish independent expected cases at bracket and eligibility boundaries, including changes in filing status and stale saved results. Verify the workbook template, native risk capture, Python calculation and printed output before publishing the option. Excel for Windows remains unverified.

### Separate returns workbook path

Start with a fictional one-year case for two full-year California residents who elect married filing separately in both jurisdictions. Require actual covered wages, explicit account ownership, separate tax bases and opening losses, and a draw limit inside the supported tax range. The case requires qualifying coverage all year, no Marketplace credit or advance, and health premiums included in household spending. Each positive federal opening loss must come from an investment subject to net investment income tax.

| Step | Evidence before advancing |
| --- | --- |
| Read and validate one year | A versioned input file names the filing facts and California policy. Unknown fields, missing facts and unsupported elections stop with a corrective message. |
| Reconcile the separate returns | Two owner records show actual payroll wages, allocated income, taxes and closing losses. The household sheet counts spending, gross wages, the brokerage draw and both owners’ obligations once. The $25,001 benchmark shows $0.0572 left. A $25,000 draw leaves $0.718 unpaid. |
| Connect consecutive years | Carry balances, bases and owned losses forward. Model other withdrawals, coverage, and changes in status before using the filing option in targeting or market trials. Recheck the draw search when a new tax or benefit rule adds a discontinuity. |
| Qualify a release candidate | Bind the current filing facts and policy to the saved risk result. Reconcile base and market results and verify the matching report. The one-year diagnostic is outside the production model and native workbook runner. |

The fictional snapshot reconciled all 14 audit lines after Calc recalculated and saved both cases. Its Letter export had four pages and showed the draw, both owners’ tax obligations, and the smaller draw’s shortfall. The checked workbook SHA-256 is `d7fbb54aa4ae74de4db29b0b417804a51117a1e58a1f040eba250c9cf0cb7a51`. The PDF SHA-256 is `69e2112a740c4f03baa00a0d2dae1716c3be2d4d7d6296e5a23b1d433fb29284`. [Rebuild the fictional example](../../tests/README.md#verify-the-one-year-separate-return-case)

#### One-year separate returns on Mac

On November 28, 2026, Excel for Mac 16.115.2 recalculated and saved both
2026 California cases. Reopened copies showed the same funding decision.
Both owner ledgers, the household cash decision and all 14 audit lines
matched the independent calculation for each case.

| Case | Brokerage draw | Cash after obligations | Excel save SHA-256 |
| --- | --- | --- | --- |
| Covered | $25,001 | $0.0572 left | `d76dfeba74d072d985e90afc5361194c5705458e9f4f4c6c60b13d0d7fe61356` |
| Draw capped at $25,000 | $25,000 | $0.718 unpaid | `2230288c6145476f3538550465b661ebefdad9ce8ac59bc67adeda2c0aed13cb` |

The bounded 2026 Head of Household and Qualifying Surviving Spouse cases include a [household cash ledger](filing-policy-evidence.md#cash-from-2026-wages). Qualify annual coverage, dependent costs and funding before enabling these elections in an annual plan. Test the death-year election, both potential surviving-spouse years, expiration, and any separately eligible Head of Household election. A joint tax rate schedule does not determine household structure.

## Single base projection diagnostic

`tools/model_plan.py --test-single-filing-profile` creates a disposable one-person or joint workbook. The normal build keeps the current joint-to-survivor behavior. The diagnostic validates the active profile in `Inputs` row 137 and checks annual household identity separately from the filing code. Single uses the entered amounts for that person and requires primary ownership of the modeled traditional account and HSA. Spouse and survivor assumptions stay in the file for Joint scenarios and have no effect on Single calculations or printed assumptions. The diagnostic assumes Single filing in both Medicare lookback years. The guarded v3 candidate checks the applicable prior return facts.

Run `PYTHONPATH=tools python tests/single_profile_acceptance.py` to rebuild and compare the Single and survivor annual ledgers in Calc and Python. The native workbook and ordinary risk entry point reject the diagnostic until the versioned market context and both engine paths are qualified. The workbook, PDF, and public guides stay on the released scope until then.

## Annual trial verification

The opt-in live trial diagnostic uses the same annual formulas as the base workbook. Single and survivor cases exercise fixed and flexible spending, early losses, inflation and a medical reserve. Calc and Excel for Mac 16.115.2 each reconciled 2,304 annual values across six valid cases and blocked an invalid profile. This early diagnostic covered live annual trials. The guarded v3 candidate adds saved risk identity and dated Medicare return facts. [Desktop evidence](https://github.com/Jon-275/financial-model/pull/89)

The authoring-only `--test-single-native-identity` diagnostic adds explicit California and dated Medicare return facts to the v3 worksheet record. The live trial checks its selected end age. The separate desktop fixture checks the longest batch horizon before the run starts. An opening-year return needed only by a stress can block the batch while a shorter inspection stays ready.

On November 28, 2026, the first disposable Single v3 run in Excel for Mac 16.115.2 matched the independent comparison on 233 outcomes, 10,825 filled fields, and three ranked funding paths. The fresh workbook SHA-256 was `1656c7108f51ae5e4533fbefa860d844176930ebb344fceed6880d99425c9ef3`. The completed native save SHA-256 was `5c07f0f6c43ed65dd358e9f5f3c7eb513b5066d7397703b58b2e05377c63d41d`. The independent reference SHA-256 was `c98dcd7ed5907d038b9fe8c4ed541ef4173e06ab2c94763539ba394d8f43b544`. [Desktop check instructions](../../tests/README.md#verify-the-single-v3-desktop-candidate)

The native save reopened with the same bytes and complete results. Changing the active filing history made the result stale. Entering the wrong opening-year return date made it invalid and the runner gave a corrective message. After each save, all 595,814 prior trial and funding fields matched the completed batch. The stale and invalid save hashes are `ca65eefb606bf3b1f5c4ef9ea2c77bfee4a1ae7748397b8213a91e2ba9687965` and `c646ad365f47bf2ebf0b2d82c774862ad483d79288de7d403f651ec13406fe16`. Excel for Windows remains unverified.

Letter and A4 prints from the same save passed in today’s dollars. Each six-page Summary matched 259 saved cells and 57 chart coordinates, including the visible Single filer label. The largest chart difference was 0.957 PDF points. Both Annual Detail prints showed the five ages, 62 through 66, on one page. The temporary print copies preserved the saved data on every worksheet.

| Native PDF | SHA-256 |
| --- | --- |
| Summary, Letter | `63c19c38fc2ef9eb7984d79de8e7adaea21e39c9c6bc881ce4111d1dbb27cf6e` |
| Summary, A4 | `9e2d29286c9c482a97d6757911fb0d59971cfb243736c7c172e13c4923c79830` |
| Annual Detail, Letter | `e30104c1e02faf8ca087b0c6ef1c26052d8cf035fd184b32ba278fe2ea308e51` |
| Annual Detail, A4 | `ec8e50e42c691407bba8453033cd1b3e4f55abaab4a467872abdffbb58d1884b` |

The release-size fixture uses 1,000 pairs with seed 2026, a plan through age 95, and stresses through age 105. The independent calculation, after checking the Calc results, produced 2,033 expected outcomes and 209,271 stored trial and funding values. The desktop fixture SHA-256 is `ebc140af1793f3f7b70114c75999c88ea5ab4f94f0e72876abb6ac22063e85a2`. The independent reference SHA-256 is `a028a1c563da37680e93e15498484869860c140902d3339f053e57684569beba`.

### Mac 1,000-pair run

On November 28, 2026, Excel for Mac 16.115.2 ran the exact release-size fixture on Apple Silicon. All 2,033 outcomes, 209,271 trial and funding values, and three ranked funding paths matched the independent calculation. The native command took 89.49 seconds before the file save. This fictional case goes short of cash early. All 1,013 eligible flexible paths and stresses reused their verified fixed results. The timing applies to this case. The full-range timing comparison is tracked separately. [Matched performance benchmark](desktop-verification.md#replicated-1000-pair-mac-funding-proof-comparison)

Excel reopened the saved workbook with current results and identical bytes. Calculation, events, screen updating, status bar, cancellation mode, automation security, and sheet content and shape protection matched their starting values after the run. The saved workbook SHA-256 is `761dc508a40d5d1dca4ec308403c037f07bbc88a8795f28b00ba63a4be6b3a2a`. Excel for Windows remains unverified.

### Single report and Joint regressions on Mac

On November 28, 2026, Excel for Mac 16.115.2 on Apple Silicon and macOS
26.7.3 loaded the exact saved 1,000-pair Single run. The live Summary and
Annual Detail matched 315 and 317 populated cells, including the Single
filing label and the calculation through age 95. Calc produced the matching
six-page tagged PDF from that save. The PDF matched 315 Summary cells and
136 chart values, with a largest chart difference of 0.015 PDF points.
The PDF SHA-256 is `fc84dd77765d9dac132c87eb25b502fe26d975b3e1b9b2fa6cb720fa731a73db`.
[Reproduce the tagged report](../../tests/README.md#prepare-a-tagged-fictional-example-pdf)

Two four-year scenarios used matching inputs in the guarded workbook and
the archived California v1.1.0 workbook. One kept a one-earner household
filing jointly through age 66. The other used the same assumptions with the
first death at age 63. In that case the full survivor year at age 64 used
Single rules and the survivor spending, benefit and healthcare inputs.
Each scenario matched 384 annual fields in both workbooks and the independent
calculation. The largest difference against the independent calculation was
less than one millionth of a dollar. This check covers the annual Joint and
survivor projections. The guarded v3 market run covers Single.

| Guarded workbook Excel save | SHA-256 |
| --- | --- |
| One-earner Joint | `b2083bdaa1528b54729b80f60bf929294bdeba3633a9cb1271a075f1f5dff7de` |
| Joint to survivor | `bb47bc838ffdf8bac03618d9c6de0ee71c8cae46eec96144101e1b96edf0ae96` |

## California and Florida integration

The combined workbook uses one state selector and one household filing
profile per scenario. Joint and Single both use the state selected for that
scenario. Florida keeps any entered California loss available for a later
state change. Applicable dated return facts remain part of Medicare lookback.

The guarded preview passed independent annual reconciliation in all four
state and profile combinations in Calc. The preview can inspect a trial.
The native and public release checks follow separately.

## Primary sources

- Medicare looks at the filed status and income for the applicable past tax year. The dated-history diagnostic verifies those two facts when covered people need them. It also checks an extended market trial, where the additional year can make a past return relevant. [SSA Medicare lookback](https://secure.ssa.gov/poms.nsf/lnx/0601101010) · [SSA filing status and tiers](https://secure.ssa.gov/poms.nsf/lnx/0601101020)

- Federal status eligibility and 2026 amounts. [IRS filing status](https://www.irs.gov/filing/filing-status) · [IRS Revenue Procedure 2025-32](https://www.irs.gov/irb/2025-45_IRB)
- Separate returns and community income. [IRS Publication 555](https://www.irs.gov/publications/p555) · [California separate-filing guidance](https://www.ftb.ca.gov/file/personal/filing-status/married-rdp-filing-separately.html)
- California filing rules and rate schedules. [California filing status](https://www.ftb.ca.gov/file/personal/filing-status/) · [2026 California rate schedules](https://www.ftb.ca.gov/forms/2026/2026-540-tax-rate-schedules.pdf)
