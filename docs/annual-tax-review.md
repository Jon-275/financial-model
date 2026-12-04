# Annual tax data review

For maintainers. [Documentation index](README.md) · [Tax assumptions](model-methods.md#tax-rates-and-healthcare-credits)

The repository maintainer owns this review. Check tax and benefit figures before each tax year's first release and when an agency changes a value used by the model. Record the reviewer, review date, source and effective year, even if nothing changes.

## Check the published figures

On **Tax_Tables**, use **Find a rate or limit**. Match each value and its tax, payroll or coverage year to the agency release. Read the sheet notes for sources and future-year estimates.

| Check | Where to verify |
| --- | --- |
| Federal income tax brackets, deductions, capital gains rates and alternative minimum tax | [IRS Internal Revenue Bulletin](https://www.irs.gov/irb) |
| Social Security wage limit | [Social Security taxable wage limits by year](https://www.ssa.gov/oact/cola/cbb.html) |
| California brackets, deductions, credits and disability insurance | [Franchise Tax Board](https://www.ftb.ca.gov/file/personal/tax-calculator-tables-rates.asp) · [Employment Development Department](https://edd.ca.gov/en/payroll_taxes/rates_and_withholding) |
| Florida individual income tax and who pays reemployment tax | [Florida Department of Revenue: individual income tax](https://floridarevenue.com/faq/Pages/FAQDetails.aspx?FAQID=1466) · [Florida reemployment tax](https://floridarevenue.com/taxes/taxesfees/pages/reemployment.aspx) |
| Texas individual income tax and unemployment tax | [Texas Comptroller tax guide](https://comptroller.texas.gov/transparency/revenue/docs/96-1774.pdf) · [Texas Workforce Commission](https://apps.twc.texas.gov/UBS/afbfaq.do) |
| IRA contribution and income limits, and required withdrawals | [IRS retirement contribution guidance](https://www.irs.gov/retirement-plans/plan-participant-employee/retirement-topics-contributions) · [IRS distribution guidance](https://www.irs.gov/publications/p590b) |
| Marketplace credit percentages and the poverty guidelines used for the coverage year | [IRS Internal Revenue Bulletin](https://www.irs.gov/irb) · [HHS poverty guidelines](https://aspe.hhs.gov/topics/poverty-economic-mobility/poverty-guidelines) |
| Medicare income surcharges and income thresholds | [How Social Security uses income](https://www.ssa.gov/OP_Home/handbook/handbook.25/handbook-2504.html) · [2026 Medicare premium tables](https://www.cms.gov/newsroom/fact-sheets/2026-medicare-parts-b-premiums-deductibles) · [2027 Medicare premium tables](https://www.cms.gov/newsroom/fact-sheets/2027-medicare-parts-b-premiums-deductibles) |

Use the table for the year under review. Label unpublished values as estimates and explain how they are calculated.

## Update the workbook source

- Update federal, state and payroll source values. Check the formulas if the change affects how or when tax applies. [Published tax data](../tools/published_tax.py) · [State rules](../tools/state_policy.py) · [Tax formulas](../tools/tax_policy.py)
- Update IRA limits in the contribution calculations. Update Marketplace figures and coverage years in the healthcare calculations. [Roth contributions](../tools/roth_contributions.py) · [Healthcare](../tools/healthcare.py)
- Check the Medicare surcharge and required withdrawal tables in `workbook/build-template.xlsx`. If the template changes, run the content and privacy checks before approving its checksum. [Workbook privacy checks](../tests/README.md#share-an-updated-workbook)
- Match the effective years in the independent risk calculation. If a value moves on **Tax_Tables**, update the workbook reader and its tests. [Independent tax calculation](../tools/risk_engine/tax.py) · [Workbook reader](../tools/risk_engine/scenario.py)

## Verify and record the release

1. Build the updated workbook from the fictional template. [Build instructions](../tests/README.md#build-the-workbook)
2. In LibreOffice Calc, test cases before and after each change takes effect. Compare them with the published values and independent calculation. Compare the base plan and a market trial for California, Florida, Texas, Kansas and Oregon. Compare the prepared market paths for Missouri. After a state or filing rule change, check both Single and Joint for the affected states. Repeat all six states when shared rules change. Verify the federal and selected state tables, the Joint-to-survivor transition and any applicable dated Medicare returns. [Financial and market checks](../tests/README.md#check-a-change)
3. Verify the updated workbook in desktop Excel for Mac. Submit the source, updated test cases and rebuilt fictional workbook in one pull request. [Excel checks](../tests/README.md#verify-a-changed-workbook-in-excel)
4. Record the date, effective years, agency links, estimates and test results. Link the merged pull request if the workbook changed.

To restore a release, restore its source, test data and workbook together through a pull request. Run the release checks before publishing.
