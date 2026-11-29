# Filing status and household structure

In the public workbook, **Inputs → Scenario to view or edit** selects an assumption set. Use the active scenario column in **Tax and shared settings**. Row 136 chooses California or Florida. Row 137 chooses **Joint** or **Single**. Column B confirms the choices in use. Joint starts with married filing jointly and uses single-filer rules after the modeled first death. Single models one person's income, spending, accounts and coverage from the start.

The dated return rows record the prior filings and Medicare income used for the applicable lookback. Add another filing option only after its tax, household, funding and risk results have been verified. [Input reference](../input-reference.md)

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

Calc and the independent calculation reconciled the base plan and a live trial
for both profiles in both states. The guarded preview also rejects invalid
selections and unmatched Medicare tax years. The runnable workbook binds the
selected state, filing profile and dated return facts to the saved batch.
[Annual rules and controls](https://github.com/Jon-275/financial-model/pull/116) ·
[Market runner and saved results](https://github.com/Jon-275/financial-model/pull/117)

### Combined workbook release evidence

On November 29, 2026, Excel for Mac 16.115.2 (16.115.26112215) on an Apple M5 Pro
running macOS 26.7.3 (25G342) ran the fictional Florida Single workbook with
1,000 paired paths, seed 2026 and 33 stresses in 9 minutes 55 seconds.
It reconciled 5,760 base values, 2,033 trial outcomes, 573,306 trial fields,
378 funding balance fields, three ranked path IDs and 14,367 funding ledger
fields. All 519 reused flexible paths stayed within the verified no-cut
condition. The saved workbook reopened with the same run stamp, 1,000 pairs,
Single and Florida selected, and 996 of 1,000 fixed-spending paths paying modeled
costs on time.

Three smaller Mac cases completed the state and profile matrix. California
Single reconciled 100 pairs, 33 stresses and 65,706 trial fields. California
Joint and Florida Joint each reconciled 25 pairs, 33 stresses and 23,406
trial fields. Each case reconciled all three ranked funding histories.

Changing only the state or only the household profile in
separate Mac copies marked the previous run stale, cleared its report values
and preserved all 595,814 checked trial and funding cells in each copy.

Excel exported six native PDFs from copies that preserved the saved sheet data.
Each Summary print matched 324 cells and 227 or 228 chart points. The largest
chart difference was 0.830 PDF points. Both Annual Detail prints showed all 61
ages, 35 through 95, and matched 549 cells. The printed scope included Single
and Florida. The separate tagged release PDF matched six pages, 324 Summary
cells and 244 chart values. Its largest chart difference was 0.037 PDF points.
The three website report previews come from that tagged PDF. Excel for Windows
remains unverified.

| Artifact | SHA-256 |
| --- | --- |
| Release workbook and Mac run input | `f6d4d57d35a1a5c2ce8c4f125b589b11720194d96b962dea3ae947e3da016664` |
| Independent reference | `ebc95a7cc9778975b64667ecec7ffec5707cdc9dc25159b813f52980ad257ae7` |
| Mac save in today’s dollars, reopened | `65d436a5cfe181f0a8ffc6aca64aeb4cc37ddd01869c9877789c684bcea26ce0` |
| Mac save in future dollars | `c8f2ecd604d05c9ea73eac699781858994805e9bfabcf20c18521b4cf168bcb8` |
| Tagged release PDF | `ba869609e68df361d327a88b7d448956fca44abd2667af73a08960be897002cc` |

| Native Excel PDF | Pages | SHA-256 |
| --- | --- | --- |
| Summary in today’s dollars, Letter | 6 | `05c4a2a715a5daebc82f549063e6c9e5ba29ffa5604863ddf1d5c0e85023ab6f` |
| Summary in today’s dollars, A4 | 6 | `eb1b541731e8b02900e4bbb3cf60415bdd726309e105e1fefdc6899555c3a669` |
| Summary in future dollars, Letter | 6 | `266e61d5d220244bcf7315f7800a65f7a395389cf143483e4b796b98e1369530` |
| Summary in future dollars, A4 | 6 | `e3baebba5bd2717d47f82b2da28b7f8b67435fbf03f5c972a12a71f72e078d22` |
| Annual Detail, Letter | 2 | `9253338c468f072d9a5679513fcbd2ed8b20400b9c23b352e5ce508a4edcd6c3` |
| Annual Detail, A4 | 2 | `525196500d32855e20bf8504be3698d9af9bbb7e3b5ec6ae6c536fdb2c8f2fc3` |

[Build and verification instructions](../../tests/README.md) ·
[Release PR](https://github.com/Jon-275/financial-model/pull/118) ·
[Release downloads](https://github.com/Jon-275/financial-model/releases/tag/v1.3.0)

## Primary sources

- Medicare looks at the filed status and income for the applicable past tax year. The dated-history diagnostic verifies those two facts when covered people need them. It also checks an extended market trial, where the additional year can make a past return relevant. [SSA Medicare lookback](https://secure.ssa.gov/poms.nsf/lnx/0601101010) · [SSA filing status and tiers](https://secure.ssa.gov/poms.nsf/lnx/0601101020)

- Federal status eligibility and 2026 amounts. [IRS filing status](https://www.irs.gov/filing/filing-status) · [IRS Revenue Procedure 2025-32](https://www.irs.gov/irb/2025-45_IRB)
- Separate returns and community income. [IRS Publication 555](https://www.irs.gov/publications/p555) · [California separate-filing guidance](https://www.ftb.ca.gov/file/personal/filing-status/married-rdp-filing-separately.html)
- California filing rules and rate schedules. [California filing status](https://www.ftb.ca.gov/file/personal/filing-status/) · [2026 California rate schedules](https://www.ftb.ca.gov/forms/2026/2026-540-tax-rate-schedules.pdf)
