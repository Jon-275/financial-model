# Texas, Kansas, Missouri and Oregon expansion

Add four full-year resident state options alongside California and Florida. Keep the opening household choices **Joint** and **Single** and the existing survivor calculation. A scenario uses one state for everyone in the household. State rules affect the displayed estimate and the cash available to fund the plan.

## Published workbook and pilot

The public workbook offers California, Florida and Texas for Single and Joint households. Choose the state in **Household and plan dates** on **Plan Inputs**. Windows remains unverified. [Current release](https://github.com/Jon-275/financial-model/releases/tag/v1.5.0)

| State | What has been tested | What is still needed |
| --- | --- | --- |
| Texas | **Released in v1.5.0.** The workbook, tagged report, website and guides cover Single and Joint. Mac Excel reconciled a 1,000-pair Single run and a 25-pair Joint run. Calc matched both profiles. [Desktop evidence](desktop-verification.md#texas-ordered-inputs-qualification) | Review source years alongside the published states. [Annual review](../annual-tax-review.md) |
| Oregon | The shared private workbook matched 1,000 pairs and all 33 stresses for each profile in Mac Excel with dated Marketplace coverage. [Mac results](#shared-oregon-marketplace-native-verification) | Price the retirement-income credit in eligible cases, extend the supported tax inputs, and qualify the public workbook and report. [Credit reference](https://github.com/Jon-275/financial-model/pull/192) |
| Kansas | The separate private workbook matched 1,000 pairs and all 33 stresses for each profile in Mac Excel. [Native evidence](https://github.com/Jon-275/financial-model/pull/187) | Integrate the dated cash and risk checks into the shared workbook and qualify the report. |
| Missouri | The 2026 estimate uses owner-classified income. The 2027 proposed-draw worksheet matched Mac Excel against independent funding and showed each owner's 2028 opening. [Worksheet evidence](https://github.com/Jon-275/financial-model/pull/188) | Complete the supported tax forecast, multi-year settlement and shared workbook qualification. |

## State rules and source checks

| State | Model work | Primary sources |
| --- | --- | --- |
| Texas | Use the federal income and payroll rules with zero Texas individual income and employee unemployment tax. Give Texas its own policy version. The Texas and Florida estimates can match while their saved run identities differ. | [Texas Comptroller tax guide](https://comptroller.texas.gov/transparency/revenue/docs/96-1774.pdf) · [Texas Workforce Commission](https://apps.twc.texas.gov/UBS/afbfaq.do) |
| Kansas | Apply the resident rate table, standard deduction, senior adjustment and exemptions for the selected filing status. Remove federally taxable Social Security and apply pension treatment by income type. Review Kansas modifications and rate notices by year. | [2026 K-40ES](https://www.ksrevenue.gov/pdf/k-40es26.pdf) · [Kansas income questions](https://www.ksrevenue.gov/faqs-taxii.html) · [Rate and policy notices](https://www.ksrevenue.gov/prnewtaxnotices.html) |
| Missouri | Start from federal AGI and apply state additions, deductions and subtractions. Include the applicable capital-gain, Social Security and pension adjustments and the federal tax deduction. For a married combined return, attribute Missouri AGI to each spouse and calculate tax separately on each spouse’s taxable share. | [2026 MO-1040ES](https://dor.mo.gov/forms/MO-1040ES_2026.pdf) · [Combined return statute](https://revisor.mo.gov/main/OneSection.aspx?section=143.031) · [Missouri AGI statute](https://revisor.mo.gov/main/OneSection.aspx?section=143.121) |
| Oregon | Apply the resident rate table, deductions, exemptions, taxable Social Security subtraction and the applicable federal tax subtraction. Compute the federal subtraction using the allowable premium tax credit for each funding candidate. Calculate Statewide Transit Tax and Paid Leave on their own wage bases. Include the employee share of the hours-based assessment when the plan contains applicable work hours and the rate for that year. | [2026 OR-ESTIMATE](https://www.oregon.gov/dor/forms/FormsPubs/publication-or-estimate_101-026_2026.pdf) · [Oregon subtractions](https://www.oregon.gov/dor/programs/individuals/pages/subtractions.aspx) · [Transit tax](https://www.oregon.gov/dor/programs/businesses/pages/statewide-transit-tax.aspx) · [Paid Leave](https://paidleave.oregon.gov/employees/overview.html/) · [Oregon payroll rates by year](https://www.oregon.gov/employ/Businesses/Pages/Current-Tax-Rate.aspx) · [Workers' Benefit Fund](https://www.oregon.gov/dcbs/wbf/pages/index.aspx) |

Treat annual liability and employee payroll charges separately. Record the source and applicable year for each rate, cap, adjustment and credit. Use the published amount for its stated year and label any later forecast assumption. Model ordinary wages, benefits, taxable investments and retirement withdrawals within the supported scope. Identify when a pension needs an income type or another fact. Add municipal tax or cross-border income only after the corresponding residency and income-source rules can be verified. Show the relevant scope limits near the state inputs and in the report. [Kansas City earnings tax](https://www.kcmo.gov/city-hall/departments/finance/tax-home/tax-faqs) · [St. Louis earnings tax](https://www.stlouis-mo.gov/government/departments/collector/earnings-tax/individual-earnings-tax-info.cfm) · [Portland-area personal taxes](https://www.portland.gov/revenue/personal-tax)

## T3 delivery landmarks

The fictional release starts with 2026 opening balances and first models cash flows in 2027. Each additional state needs rules for that first cash year and the later projection years.

| Landmark | Evidence | Remaining release work |
| --- | --- | --- |
| Texas tax policy | The independent Joint and Single checks verified zero modeled Texas individual income and employee unemployment tax. [PR #120](https://github.com/Jon-275/financial-model/pull/120) · `ea189b2` | See the annual workbook preview below. |
| Missouri 2026 income tax quote | The independent quote covers 2026 Single and married combined returns. A separate check matches each owner’s income and share of Social Security to the same federal calculation. [PR #121](https://github.com/Jon-275/financial-model/pull/121) · [PR #132](https://github.com/Jon-275/financial-model/pull/132) | Verify the 2027 rules for the first cash year and define how the plan projects later years. Carry owner balances and income through annual funding and trials. |
| Missouri bracket forecast | The bracket calculation reproduces the published 2024 through 2026 charts. A separate 2027 forecast uses an explicit missing-month CPI assumption and holds the 2026 rates. [PR #137](https://github.com/Jon-275/financial-model/pull/137) | Verify the official 2027 rates, deductions and adjustments before admitting a full return. |
| Oregon income and payroll estimates | Separate 2026 tax schedules preserve the department’s estimate and the newer legislative figures. The first 2027 income candidate carries forward the legislative figures as a forecast. Employee payroll uses published 2027 rates. [PR #122](https://github.com/Jon-275/financial-model/pull/122) · `b41a39a` | Verify later rule years and forecast assumptions. |
| Kansas 2026 and 2027 income tax quote | The independent Single and Joint estimates use year-specific rules, including published rules for the first cash year in 2027. [PR #123](https://github.com/Jon-275/financial-model/pull/123) · `cd68170` | Connect the estimates and forecast to the full workbook and trials. |
| Texas annual and live-trial preview | The guarded workbook offers CA, FL and TX. Calc matched Texas and Florida under the same assumptions for Joint and Single, matched the California v5 results, and checked Roth conversion funding. [PR #124](https://github.com/Jon-275/financial-model/pull/124) · `0e10cd2` | Qualify saved market runs and the exact release workbook, report and guides. |
| Texas saved market tests | Mac Excel reconciled both 25-pair profiles and the 1,000-pair Single fixture with all 33 stresses. The full save reopened with the same run stamp. The native PDFs, tagged Summary and three previews matched the candidate. Switching to Florida hid the old results and preserved the saved trial and funding cells. [PR #125](https://github.com/Jon-275/financial-model/pull/125) · [PR #127](https://github.com/Jon-275/financial-model/pull/127) · [PR #138](https://github.com/Jon-275/financial-model/pull/138) | Verify the versioned public workbook, report and site package through the release workflow. |
| Kansas funding candidate | The 2027 income quote feeds the proposed withdrawal and final amount due. Calc matched four Single and Joint funding cases to Python and rejected five invalid inputs. [PR #126](https://github.com/Jon-275/financial-model/pull/126) · [PR #130](https://github.com/Jon-275/financial-model/pull/130) | Match the full annual worksheet and native runs, including the later-year forecast. |
| Kansas planning years | Independent pricing distinguishes published 2026 and 2027 figures from the nominal 2027 state amounts used in later projections. Federal indexing continues independently. [PR #133](https://github.com/Jon-275/financial-model/pull/133) | Carry the state source year into the annual worksheet, trial context and report. |
| Oregon wage cash and funding candidate | The 2027 candidate separates transit, Paid Leave and federal payroll wages. Python prices the proposed draw’s federal tax, calculates its allowable ACA credit and uses that credit for Oregon income tax. [PR #128](https://github.com/Jon-275/financial-model/pull/128) · [PR #136](https://github.com/Jon-275/financial-model/pull/136) | Check the earliest feasible draw around Oregon and ACA thresholds, then match the worksheet and desktop paths. |
| Oregon funding thresholds | The independent whole-cent tests recover the first funded draw when an Oregon tax cliff makes a larger draw fail. The tests also cover ACA boundaries, including cases where a credit change makes taxable income cross the same Oregon bracket twice. [PR #129](https://github.com/Jon-275/financial-model/pull/129) · [PR #139](https://github.com/Jon-275/financial-model/pull/139) | Extend the search proof to full-precision balances, investment income and conversions. Transfer the same cases to the worksheet. |
| Oregon income forecast | The independent calculator derives a labeled forecast from an explicit CPI-U assumption, preserves fixed thresholds and reproduces the published 2026 legislative schedule. BLS did not publish October 2025 CPI-U, so two 2027 test assumptions are kept distinct. [PR #131](https://github.com/Jon-275/financial-model/pull/131) · [BLS source note](https://www.bls.gov/cpi/additional-resources/2025-federal-government-shutdown-impact-cpi-faq.htm) | Use a dated forecast or a published table for each year and link that basis to the saved results. |
| Oregon payroll forecast | Future payroll estimates use the same year’s federal Social Security wage cap and state the Paid Leave and hourly rates used. A mismatch in year is rejected. [PR #134](https://github.com/Jon-275/financial-model/pull/134) | Carry hours and wage bases into annual and trial wage cash. |
| Oregon worksheet quote | Calc matched 124 valid candidates to Python across both named Oregon income bases and both filing profiles. The checks include ACA and Oregon thresholds. The worksheet withheld the quote in 24 invalid cases. [PR #135](https://github.com/Jon-275/financial-model/pull/135) | Connect the quote to the full-precision withdrawal search and reconcile annual payment and carryover. |
| Oregon annual workbook preview | The dropdown, income and payroll taxes, withdrawal and cash settlement passed seven cases in Mac Excel and Calc. The Single, Joint and exact Marketplace cutoff saves reopened with the same results. Unsupported scenarios withheld the projection. [Workbook PR #140](https://github.com/Jon-275/financial-model/pull/140) · [Exact checks and fixtures](oregon-preview-evidence.md) | Extend the rules and forecasts beyond the guarded 2027 cash year. Reconcile the broader workbook inputs, conversion comparisons, market trials and release artifacts. Windows remains unverified. |
| Oregon multi-year reference | The independent model follows dated tax and payroll rules through annual settlement and market repricing. Fictional Single and Joint fixtures each completed 1,000 market pairs and the 33 standard stresses, including coverage through age 105. [Calendar PR #143](https://github.com/Jon-275/financial-model/pull/143) · [Withdrawals PR #144](https://github.com/Jon-275/financial-model/pull/144) · [Reference PR #146](https://github.com/Jon-275/financial-model/pull/146) | Use the independent model to verify the next workbook tax cases. |
| Oregon dated workbook settlement | Mac Excel saved and reopened the guarded two-year Single and Joint trials with the same results. Calc matched the longer dated projection, including required minimum distributions and longevity stress through age 105. [Two-year settlement PR #147](https://github.com/Jon-275/financial-model/pull/147) · [Full-horizon preview PR #150](https://github.com/Jon-275/financial-model/pull/150) | Carry the dated settlement through the additional tax cases. |
| Oregon native market preflight | **Mac verified.** Single and Joint each completed 1,000 pairs and all 33 standard stresses. Both saved and reopened with 2,033 outcomes and a matching policy receipt. Each matched the independent annual calculation and all three ranked funding histories. [Native candidate PR #151](https://github.com/Jon-275/financial-model/pull/151) · [Exact Mac evidence](oregon-native-market-evidence.md) | Qualify the public workbook, PDF, and guides after broader tax coverage passes. Windows remains unverified. |
| Oregon Marketplace credit | The dated candidate uses each year's confirmed coverage, premiums and federal guideline to price withdrawals. Calc verified the Single cutoff and fixed 4% inflation. Calc and Mac Excel matched the Joint member and Medicare cases. [Independent candidate](https://github.com/Jon-275/financial-model/pull/154) · [Joint worksheet evidence](#joint-oregon-marketplace-worksheet-verification) | Carry the correct credit through saved native runs. Expand coverage for investment income, benefits, conversions and survivor filing. |

### Shared Oregon Marketplace preflight

Mac Excel 16.115.26112215 recalculated, saved and reopened seven fictional files on November 30, 2026. The selected state, filing profile, calculation gates and receipt status agreed before and after reopen. The macro-free build keeps saved market results disabled. Use the [fixture tests](../../tests/README.md#inspect-the-shared-oregon-marketplace-paths) to reproduce the calculation checks.

| Case | Independent check | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- | --- |
| Single, 2027 cutoff and 4% stress | Matched credit, tax, cash and 8,190 receipt fields | `39ee71ac93e31ea6446ee2ee599e6343d4f3d1b941ad5f595d56a19a498a7b13` | `02aa72bbc9ba6ee8d1a6d3f9d334df6d416fc6e4d9e17f19f62f28afb13b1e19` |
| Single, variable inflation and returns | Matched the independently priced path and 8,190 receipt fields | `8634a61a652f02c1a9ed7c08e8b4b923458fbd53b01b389b91ac85ed24422211` | `c9f4cdd38ba6a27068d93efd908779b160e094709af7fad9429881430fe1ec41` |
| Joint, one-year base and age-105 stress | Matched the independently priced stress and 8,190 receipt fields | `c132d5fe5c7c90e6c8c4c410beff30e787336ccafb1e07ae767a6cb45bcccd80` | `b7610e46d05ac5a1a4819ea7a0214bb4fb0a99e02c52a234b928f71c1a137b79` |
| Joint, 43-year base and age-105 stress | Matched 4,214 annual values, the stress and 8,190 receipt fields | `8bc7dcb1d25909644af0b72a2e08dfd3a3c118a08178ab45a8088a2aa0764636` | `4c0a604c29034390a822ca298841f2ac2fb358f2c96157f779fbcf789fde68c6` |
| Joint, missing spouse stress eligibility | Withheld the base and selected trial | `1d2e6b1c81156cf4f895f0bebffb5c9782c555aa3cf449ac176aaad60c0e6579` | `35b62abb994c58106a2a93f428b9428e56a85b326e7f52ecac30f1d53ed3eaf1` |
| Joint, coverage beyond 2028 | Withheld the base and selected trial | `a363353c7d542d98756d97e1307ea9a637009cc2910ec2acd5f3a13d9f1a22cb` | `37aa98dc888b0daf0c1a2c5e4ba1ee3115b1968c1771021afe28d8b32e4f4248` |
| Joint, missing stress-year Medicare cost | Withheld the base and selected trial | `ee08a67a600c7e98935cb9405aa49748bcbd561d2aa56a0f70710d289f5aa153` | `7d1a24a8e3c93c8b4584f2d063ad90e773cae878e559efc70031f92eb9fd635a` |

### Shared Oregon Marketplace native verification

Mac Excel 16.115.26112215 ran and reopened four fictional workbooks on November 30, 2026. Each full run used seed 2026 and recorded 2,033 outcomes, including all 33 stresses. The independent reference matched 579,405 capture values, 14,376 ranked funding values and 16,380 saved receipt fields per full run. The receipt stayed matching after reopen. The 2027 and 2028 eligibility inputs and the age-105 companion were held fixed across pair counts.

| Profile and pairs | VBA elapsed | Source SHA-256 | Reopened workbook SHA-256 |
| --- | ---: | --- | --- |
| Single, 5 | 5.709 s | `0048eec0b0a9132766bb55c93a7bf7e6952a129ef4e79ea38ff6bbee25588290` | `a831203c707c019d65afbdd893b9363fb078b37c46780636056e8ddc66939c12` |
| Joint, 5 | 6.277 s | `f774df4a5eae0b3dfe8bf17e4cd4719acbfd74fd7369ed38162a611371fb950b` | `0fee5c26b591249c34737bfb86a5ea811f09c41a686a14cf0d7e85a3e956ec5a` |
| Single, 1,000 | 137.089 s | `ce27e456b95d6a0a29b67d552bf4bc5bdb0021d9ce152608acb35cb03a8a2798` | `a85f978a0f475f4d123a7dec3553d6a3b30590abe0a3fd356b009a8909fbdade` |
| Joint, 1,000 | 121.428 s | `3c82b3ee9f048f777201570e663d3e59debac634eecf9ccc3a5c6c9a4e93059a` | `44504418a2603da4f6d804fd181e25761db9c6d4b0a9c65cea0ed48b0431dda0` |

The fictional plans use the supported ordinary-income and Marketplace scope. Broader public qualification still needs the eligible retirement-credit cases, the shared release package, and matching print and guides. Windows remains unverified.

### Oregon retirement-income credit guard

On November 30, 2026, Mac Excel 16.115.26112215 recalculated, saved and reopened four fictional cases. The guard checks possible year-end eligibility through 2031. The worksheet withholds Oregon calculations if a qualifying taxable pension could arise and the credit is absent from funding. Windows remains unverified.

| Case | Confirmed result | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- | --- |
| Oregon with no eligible payout | Base and trial matched the independent receipt | `4c5a0afef6f1cc60a3e3a60755ac118f9ef5ea506ab84ecb439d7bd3c205e3a4` | `3ff3865859c04c5648ea5832a28d12a2cf0c4955e3d26df583b4538a245587ca` |
| Oregon, possible eligibility only in a later stress year | Withheld both base and trial | `c78185bc95d9bf36fe8a2d866b2f1ba69f1a8187266d5928eaae3b62628b3d2e` | `580bbfe48c821b0c03702b7acbc2474a72ef022135da53eccd6f430925497b65` |
| Florida with dormant Oregon inputs | Base and trial admitted with Oregon scope inactive | `a907b0ec60866a9bbc090165e2a6517856ab09487d4728bbd27fdb53c793048d` | `712f9bd5b928e7a3613b3739cc718bf8e526520a9b5f80ed0f8733878ba5dafc` |
| Texas with dormant Oregon inputs | Base and trial admitted with Oregon scope inactive | `236a81dc5bf2714a5b2f82529ab58268cf4b6a9aff36f9ecb425a29ba1821186` | `e7285cadef1881deab0ba0842a439743544568db5fa8741cae2eec0d1119be5d` |

### Oregon IRA credit in annual and trial funding

Mac Excel 16.115.26112215 saved and reopened four fictional credit-aware worksheets on November 30, 2026. The independent pricing matched the annual and selected trial income tax, credit, funding, balances and unpaid cash. The chart witnesses select the earlier draw because Oregon tax rises to $250.999975 at $2,000.01. Combined Marketplace eligibility remains withheld in this preview. Windows remains unverified.

| Case | Selected withdrawal | Oregon income tax | Unpaid spending | Source SHA-256 | Reopened workbook SHA-256 |
| --- | ---: | ---: | ---: | --- | --- |
| Single | $17,774.02 | $266.615875 | $0 | `11b667232b4f7a7b1a227d0bca0b91a1c3d9fd4e004d799c8060a02377617451` | `d41cd0b98220ab636f3b0a97cbd6abf3c0f9010be00ecabbd9b8671e581acfdb` |
| Joint, spouse owns IRA | $35,810.99 | $572.38581250 | $0 | `e25741a3d4df0110c044fb2ed33f56a74abbf723ad65097e5097d3c6b30f5e90` | `7771d8683f1ae7d1f57d5043665c6ca85c8c81410ed7fef73499fafa9a4cf37f` |
| 2028 tax jump, first funded cent | $2,000 | $250.25 | $0 | `1ac869f28c1b43d51881c42a7d23db5ea8246c5af9cf5870013e722bb7aedf23` | `82fe2aebeb0bf5c2c1e018069471468f3bd8b9775e614778fdd5f95161d53416` |
| 2028 tax jump, best shortfall | $2,000 | $250.25 | $0.01 | `f9d0d72a35405c4839a3d76e1385c7ab30d56990fc65739ada2cab85842d581c` | `bc2024d8921ff2e744423f801450b8dad0e99bc2362f556ee907b66c37203bda` |

A local integration rehearsal combined the planned tax, worksheet, runner and report changes. The combined set passed 267 risk tests, 175 native tests, the report and documentation checks, and the Kansas, Oregon and separate-return Calc fixtures. The Texas Calc comparison also matched Florida and legacy California and exercised two Roth conversion amounts.

## Build in this order

1. **State contract and Texas.** Define a new version for the expanded policy catalog. Resolve exact scenario codes to approved policies. Carry the selected code, policy version and filing profile through annual funding, the independent calculation, trial controls, saved results and reporting. Preserve the v1–v5 readers and runtime rules. Verify Texas against Florida with identical assumptions and prove the state change makes the previous market run stale.
2. **Kansas and Oregon.** Implement the income adjustment and payroll components in separate PRs. Supply only the additional scenario facts each state needs. Reconcile bracket and deduction boundaries, Social Security and pension treatment, Roth conversions and investment income. Verify Oregon’s per-worker wage bases and any hours-based employee assessment around the calendar-year boundary.
3. **Missouri.** Add owner amounts where the source of income matters. Allocate each spouse’s Missouri AGI from wages, benefits, accounts, gains and adjustments before dividing taxable income. Preserve the surviving spouse’s income and balances after the modeled transition. Check one-earner and asymmetric two-earner households, owner withdrawals, capital gains and losses, and the survivor year. Require an actual owner amount where the result depends on it.
4. **Workbook and reports.** Extend the dropdown in the shaded scenario cells at row **136** to **CA**, **FL**, **KS**, **MO**, **OR** and **TX** as policies qualify. Leave the household profile in row **137**. Show the selected state name and opening filing status on the results and identify the state policy year. Explain the Missouri combined return in the guide and show local and cross-border limits where relevant. Keep the fictional workbook, tagged PDF, previews, and guides on the same release.
5. **Verify and publish.** Reconcile the base plan and a live market trial for every state and household combination in the release. The full six-state roadmap covers 12 combinations. Verify year boundaries, stale results after a selection change, retained history and rejection of unsupported codes. Open and save the exact public candidate in Mac Excel, run 1,000 pairs and 33 stresses, and compare the native PDF and tagged report with the saved values. Publish only after the protected PR checks pass. Record each policy, source, fixture and release in T3. Windows remains unverified.

### Oregon integration order

Repeat the independent market check with `PYTHONPATH=tools python3 tests/oregon_market_reference_acceptance.py Single`, then run the same command with `Joint`. Each run uses seed 2026, 1,000 pairs, 33 stresses, and three ranked funding paths. Pass `--pairs 100` for a shorter run.

1. Use a published schedule or an explicit forecast for each year. Preserve the source year, CPI assumption, Paid Leave rate, hourly rate and worker wage inputs in the scenario record. Derive the Paid Leave cap from that year’s federal schedule.
2. Calculate each worker’s spendable pay before funding. The cash ledger subtracts Oregon payroll charges from wages. When a proposed draw changes federal AGI, calculate its allowable ACA credit before the Oregon subtraction. The year’s tax amount then goes into the same settlement as the federal liability.
3. Match the full-precision worksheet and Python search around Oregon’s federal AGI thresholds, its taxable-income brackets and the ACA boundaries. Keep the first funded draw when there are two funded intervals. For an unfunded year, verify the best cash margin and closing unpaid amount. Include the whole-cent example as a separate reference and test fractional balances, signed capital gains, Roth conversions and a working-to-retired transition.
4. Carry the same calculations through annual detail, withdrawal comparisons, market trials and the saved result checks. Add Oregon to the public dropdown after the worksheet and desktop results agree and the workbook, PDF, website, and guides describe the same scope.

## Results that must hold

- Changing the selected state or household profile makes the saved market run stale. The old history stays available for audit, and a completed rerun restores figures under the new selection.
- Older workbooks keep their existing financial results and format-specific rules. A migration preserves the user’s inputs and recalculates the market run under the new identity.
- For the same supported facts and year, workbook formulas and the independent calculation agree on taxes, funding and any shortfall. Scope warnings identify missing state-specific facts before a run.

## Ordered Oregon Market preflight

On November 30, 2026, Excel for Mac 16.115.26112215 recalculated, saved and reopened three macro-free workbooks built from `03029d4ee58c66f63e4b26f7d3b2315d52ab78b4`. The independent comparison checked that the Joint base stopping in 2027 still needed hours for a 2028 stress, that a Single plan used the scenario 2 column and that an employed spouse with missing hours blocked calculation. Calc matched the same scope and results. The preflight does not save market batches. Windows remains unverified.

| Fictional copy | Mac save SHA-256 |
| --- | --- |
| Joint with stress-year spouse hours | `99cef9ee34918cbe13559a674ccd9c312450893ce895b7d6e0299f8d3f7c9dfc` |
| Single in scenario 2 | `f6fff46f1c8eec5874e4181364136589146abe936a36698d586cf94096f0c3f7` |
| Missing hours for a working spouse | `2eb7b0f54c26d416e8771b5d1d9b5fd6365d89c3adccf32c71b0223cb6da4311` |

## Ordered Oregon native market smoke

On November 30, 2026, Excel for Mac 16.115.26112215 ran five pairs and all 33 standard stresses per filing choice using the Oregon-only ordered candidate `bcb098111772238383c1afa271e509ad8941b16f`. Each workbook reopened with 43 outcomes, a matching receipt and current results. The independent verifier matched 12,255 trial values, 14,376 ranked funding values and 16,380 live and saved receipt fields per workbook. The Single annual comparison covered 784 values. The Joint base ended in 2027, and its age-105 stress source independently covered the additional years.

| Fictional copy | Source SHA-256 | Mac save SHA-256 |
| --- | --- | --- |
| Single | `fe496a93f4964a2adfe803b6a421a3145c8fd68fdd83da2aa5311ec996fd4b15` | `653be6cdb036155c04005ddb0aa8ee6b533a684c91f65f3788d1001252c23aa3` |
| Joint | `06b85eb9b2608ce4c04c390be8eecf5f0718c0cb38d824cbdf088fce0c5d7c05` | `41faf2deb4cdb12922ebcb95d8bc841a72afedc2ed3005088c0b5b3e2dea15ee` |

With missing hours for a working spouse, the runner stopped before starting and preserved the results status, outcome count, selector and receipt status. The verifier compares the saved VBA source, including Excel's changes to the casing of two member names. The [reproduction steps](../../tests/README.md#verify-the-ordered-oregon-candidate) use ordinary income and brokerage cash held at cost. They exclude Marketplace credits, conversions and survivor filing. Integrating Oregon into the shared public workbook and qualifying that package remain open. Windows remains unverified.

## Shared four-state workbook preview

The macro-free workbook at `43261f513dd58353d256dd91e5de93d134da5b81` combines California, Florida, Texas and guarded Oregon on **Plan Inputs**. Calc matched all six already released state and filing combinations to the v6 workbook and checked Oregon Single and Joint. An inactive Oregon calendar neither changes another state's results nor populates its Oregon receipt.

On November 30, 2026, Excel for Mac 16.115.26112215 saved and reopened five pinned copies. California Joint and Texas Single each matched 2,074 base and live trial values to v6. Independent Oregon wage cash matched both profiles for the 2028 stress year. The stress reached age 105 in 2069. A duplicate Oregon fiscal year withheld both ledgers. All copies kept saved market batches unavailable.

| Fictional copy | Source SHA-256 | Mac save SHA-256 |
| --- | --- | --- |
| Oregon Single | `98f53df642442c1b73bb6964742e5cf07805bb9f708905cc86df54f3953bbf2b` | `5e0629c999787a830a4dfd7d1e6249d06ed2d8504014dd5265bce2f2c3de838c` |
| Oregon Joint | `16f0c9154f24bfe39fc7141b23017afea56a69f4e3428442e1bbaa4355173505` | `f2b3c110b18d9df29e190292bd3a28009948967096a4e3bb072c7134e4a1f5a8` |
| Duplicate Oregon fiscal year | `856949b3c80cb7e2d00fd45de1e637c68a8813a8ecece1d3fe92aa36991cebd4` | `836c90a42f7d8a30824fc061efdddf429c9dc7632772139797028605ecd5706f` |
| California Joint | `7efce2936d4df956680edbe886dda55986ed9aaf3c9204ea087766e2308b386c` | `5e2986d06c7254567e4d527056a8594eb10c21854c614fb189fbfc0eae3f6f48` |
| Texas Single | `bbf057d509cb577b87cb7f04bdcbf2b148d0ba08ed420967c3e34d6c5ffc99d4` | `aa680c198ed044bded5d7bf2d0063c844d661b737243ec0f9cee6b8125eb8100` |

The enlarged workbook moves some common cash inputs outside the v6 runner's refresh range. The next native version needs to cover the expanded dependencies and bind the selected state's rules to the batch. This is a development preview. Windows remains unverified.

### Shared native runner candidate

Source `eb60678b8d59ec6786eae16a654c237ca60ab479` builds a private macro-enabled candidate with a new run identity. It recalculates the full shared workbook before each capture and uses the typed Oregon receipt only for an Oregon plan. Calc verified five valid state and filing examples and refused an Oregon plan with missing spouse hours. The independent Oregon comparison matched the annual calculation and the base and stress receipt fields for both filing choices.

On November 30, 2026, Excel for Mac 16.115.26112215 completed, saved and reopened 1,000 pairs and 33 stresses for each Oregon filing choice. Both had 2,033 current outcomes and a matching receipt. The independent comparison matched 579,405 trial values, 14,376 ranked funding values and 16,380 typed receipt fields for each save. Run time before saving was about 185 seconds for Single and 143 seconds for Joint.

| Filing choice | Fictional source SHA-256 | Mac save SHA-256 |
| --- | --- | --- |
| Single | `8cc7569f98a218a20fd52c941e7c416d7bac231251e5838a2667195f1e54a0fe` | `bc5bc74f407adfd847841daf1b46b8f09d374adf6cad4bbab79ea21ad75332d4` |
| Joint | `fe038697b08cf7e0e7072211249185ffde964adbcd2256ffe474870c45b52e1c` | `f0a8e0bbdb4e25fc180de15014fafb3759ab9ec970d1f3212055281d4112a444` |

Mac Excel also matched independent five-pair runs for California Joint, Florida Single and Texas Single. Editing the selected Oregon plan to Florida hid the old results and retained 604,004 result and receipt positions. The successful Florida rerun left 8,190 dormant Oregon receipt positions intact.

This candidate covers ordinary Oregon income, worker hours and cash brokerage held at cost. The Marketplace, investment income, conversion and survivor cases still need release qualification. Windows remains unverified.

## Joint Oregon Marketplace worksheet verification

The dated diagnostic accepts separate Marketplace eligibility for each adult in 2027 and projected 2028. The poverty guideline comes from the tax household, and the benchmark premium comes from the adults covered in that year. Calc passed 12 cases. Excel for Mac 16.115.26112215 saved and reopened three Joint cases on November 30, 2026. The independent calculation checked draw, credit, Oregon tax, total tax, closing balances and cash.

| Mac case | What passed | Saved SHA-256 |
| --- | --- | --- |
| Primary enrolled, spouse on Medicare | At exactly 400% of the two-person guideline, the credit priced the lowest funded withdrawal. The fixed 4% inflation case passed too. | `303d4b614d8d9b6045fa751d38dbd9914513b85871f58baada840d6b1affe7ef` |
| Covered adults changed | The worksheet used spouse-only benchmark costs in 2027 and both adults in 2028. The small brokerage balance carried across years. | `22db3ebb63157ea6762e185559bcb4481b4c4d3644395cba5c99e95f107a25c4` |
| Ineligible Medicare spouse | Both the base and trial ledgers withheld the projection. | `a1a9902f29e7c7ee0f0ae42f69d22e0901555636ff37ab17b633b54953234b6b` |

This worksheet is a development preview with saved market batches disabled. Windows remains unverified. [Build and verify the Oregon worksheet](../../tests/README.md#verify-the-oregon-candidate-worksheet)

### Ordered Oregon Marketplace preview

The ordered version places dated eligibility by adult and worker hours on **State Details**. Open it from the section index on **Plan Inputs** and use the same scenario column on both sheets. The independent reader checks each entry and its year and adult before comparing saved results.

Calc verified the Joint projection and fixed 4% inflation trial. Excel for Mac 16.115.26112215 saved and reopened the ordered Joint case and the ineligible Medicare spouse case, then both matched the independent check. The Joint save had SHA-256 `b7f0c6bce0c9452dd40868efaf240fd57c2bffea89ed3ee353f17c1929449794`. The refusal save had SHA-256 `c0bdc6f0d0e617494e1552ce4ce4d9b963e2fa6f61e1d0ee0108f7c4ec01d87a`.

This worksheet is a development preview with saved market batches disabled. Windows remains unverified.
