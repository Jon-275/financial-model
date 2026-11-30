# Oregon annual preview verification

Excel for Mac 16.115.2 (16.115.26112215) on macOS 26.7.3 verified the fictional workbook on November 29, 2026. The macro-free preview before adding fixture inputs had SHA-256 `d9d32392e14d80e09214c5e8a7686002ba23eef1e25272c7b8617f5329ae4c91`. [Source commit `1254143`](https://github.com/Jon-275/financial-model/commit/12541438b9454c0e4599ca7e93ca62297f5d6e33) · [Workbook PR #140](https://github.com/Jon-275/financial-model/pull/140)

## What the preview covers

Use the state dropdown in the active scenario column on **Inputs** row 136. Pick **OR**, then choose **Single** or **Joint** in row 137. Enter transit wages and assessable hours for each working person in rows 143–146. Row 147 explains when the scenario is outside the preview.

The preview has a 2026 opening balance and one 2027 cash year. It uses the February 2026 Oregon Legislative Revenue Office income schedule as a nominal forecast for 2027 and uses dated 2027 employee payroll rates. The funding calculation tests whole-cent withdrawals and retains full precision for tax and cash settlement. The usual retirement account access rules apply. Use zero wage growth and inflation, ordinary wages and eligible withdrawals, zero investment income, and brokerage at cost basis. Later years, Roth conversions, gains and loss carryforward, survivor years, Oregon trial inspection, saved market results and release qualification remain open. Windows remains unverified. [Oregon legislative schedule](https://www.oregonlegislature.gov/lro/Documents/Basic%20Facts%202026.pdf) · [Paid Leave](https://www.oregon.gov/employ/Businesses/Pages/Current-Tax-Rate.aspx) · [Statewide Transit Tax](https://www.oregon.gov/dor/programs/businesses/pages/statewide-transit-tax.aspx) · [Hourly assessment](https://www.oregon.gov/DCBS/reports/cost/Documents/3256-WCD-DO-rate-postcard-notice-2027.pdf)

## Excel results

Each case started in Florida. Selecting Oregon changed the effective state, and the workbook recalculated, saved and retained both dropdown lists. The fixture checker compared the annual state, filing status, federal and Oregon tax, employee payroll, draw, cash payment, credit, closing balance, shortfall and report captions to independent values. The table shows nominal amounts.

| Case | Oregon income tax | Oregon employee payroll | Traditional withdrawal | Marketplace credit |
| --- | ---: | ---: | ---: | ---: |
| Single, retired | $3,878.21967 | $0 | $58,670.71 | $0 |
| Joint, retired | $4,878.63079 | $0 | $79,980.27 | $0 |
| Single, one worker | $3,980.575 | $444 | $0 | $0 |
| Joint, two workers | $4,880.15 | $608 | $0 | $0 |
| Joint, Marketplace | $5,835.6164609 | $0 | $86,551.32 | $5,154.455096 |
| Single, working at Medicare start | $3,897.625 | $444 | $0 | $0 |
| Single, Marketplace at 400% of the poverty guideline | $4,749.875 | $0 | $63,840 | $7,475.552 |

The working cases reduced spendable wages by the Oregon payroll charge once. The Medicare case kept the full transit wage base when the requested payroll HSA contribution was ineligible. The Joint Marketplace case retained the allowable credit just below its eligibility limit. That same credit reduced the federal tax subtraction used to determine Oregon income tax. [Oregon federal tax subtraction instructions](https://www.oregon.gov/dor/forms/FormsPubs/publication-or-17_101-431_2025.pdf#page=71)

The cutoff case sold another $10,000.07 from brokerage at its cost basis. The $73,840.07 combined draw left income at exactly $63,840 and retained the credit through the Oregon quote, healthcare, cash ledger and report. One cent less would leave spending unpaid. The saved workbook reopened with the same income, credit and funding decision. Selecting trial 1 left the trial horizon at zero and withheld its healthcare results and all 14 base quote links from the trial funding sheet. The saved cutoff fixture had SHA-256 `867e7987db10f5a9c41369230cd3b946f5a865d47f73d7f74e571d8c55472821`.

Both retired workbooks reopened with the same selected state, filing profile, draw and tax payment. In the first preview build, an unsupported two-year Oregon scenario showed the one-year requirement and withheld the projection and report values. The preview withheld saved market results in all cases. [First preview commit `b1f0c49`](https://github.com/Jon-275/financial-model/commit/b1f0c49e65a0ad262239c7cc714a362cde68caa6)

Calc 26.8.0.0.alpha0 matched all seven full-workbook fixtures and nine isolated funding cases. The isolated cases include the exemption, chart and federal subtraction boundaries, ACA credit changes and the best draw when the available accounts cannot cover the bill. The author plans for the earlier CA/FL runtime, Texas preview and Texas runtime were byte-for-byte identical to their pre-Oregon plans. The independent unrounded annual comparison is in [PR #141](https://github.com/Jon-275/financial-model/pull/141).

## Repeat the checks

From the repository root, build the macro-free preview and generate the fictional cases.

```sh
mkdir -p scratch
preview=$(mktemp -d scratch/oregon-preview.XXXXXXXX)
python3 tools/model_plan.py --test-oregon-annual-preview workbook/build-template.xlsx "$preview/plan.json"
python3 tools/author_model.py "$preview/plan.json" "$preview/authored.xlsx"
python3 tools/package_model.py workbook/build-template.xlsx "$preview/plan.json" "$preview/authored.xlsx" "$preview/oregon-preview.xlsx"
PYTHONPATH=tools python3 tests/oregon_annual_preview_acceptance.py prepare "$preview/oregon-preview.xlsx" "$preview"
```

Open each copy in Excel, select **OR** in **Inputs** D136, and save. Run the checker on each matching case. Reopen the retired Single and Joint workbooks and the Single Marketplace cutoff workbook to confirm the same figures.

```sh
for case in single joint single-wages joint-wages joint-aca single-medicare-wages single-aca-cutoff; do
  PYTHONPATH=tools python3 tests/oregon_annual_preview_acceptance.py verify "$preview/mac-oregon-$case.xlsx" "$case"
done
PYTHONPATH=tools python3 -m unittest discover -s tests -p 'test_risk_oregon_workbook_funding.py'
PYTHONPATH=tools python3 tests/oregon_annual_preview_acceptance.py verify-calc "$preview/oregon-preview.xlsx"
```
