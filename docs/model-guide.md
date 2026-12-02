# Workbook guide

Follow the tabs from left to right. Enter your figures on the input sheet and read the plan on **Summary**. The tabs between **Summary** and **Appendix** let you review assumptions and compare choices. **Appendix** links to the calculation sheets.

[Try the example first](getting-started.md) · [Detailed input reference](input-reference.md) · [All documentation](README.md)

<a id="run-your-first-plan"></a>

## Start Here

Save a private copy in the workbook's original Excel format. Open it in desktop Excel for Mac and keep calculation set to **Automatic**. Choose **Open Plan Inputs**.

**Run market risk** needs macros in desktop Excel. You can review the base plan with macros off. Excel for the web can show saved results. Windows is unverified.

<a id="enter-income-spending-and-savings"></a>
<a id="enter-retirement-account-details"></a>
<a id="enter-healthcare-costs"></a>

## Inputs

<a id="plan-inputs-in-v140"></a>

### Plan Inputs

Select the scenario you want to edit on **Plan Inputs**. Enter values in its editable cells and check the active scenario before comparing results. Fields marked **Shared** apply to every scenario. Use **Section index** to find any group.

1. In **Household and plan dates**, set the opening year and ages. The forecast starts the year after the opening balances. In the selected scenario's column, open the **State tax jurisdiction** dropdown and choose `CA` for California, `FL` for Florida or `TX` for Texas. Use the state where everyone in the household lives for the full year. Set **Household filing profile** in the same column.
2. Work through **Pay and retirement income**, **Savings and contributions**, and **Spending and healthcare**. Use annual amounts at opening-year prices unless the field says otherwise.
3. At **Review your plan**, resolve any input message and open **Summary**. Confirm the state, opening filing status, and ages shown in the results.
4. Review advanced assumptions when they apply to your plan. Enter any **One-time expenses** in the final section.

For `Single`, enter one person's income, costs, benefits and accounts. For `Joint`, include both people and review the survivor settings. [Plan Inputs reference](input-reference.md#plan-inputs)

### Earlier v1.3.0 workbook

On **Inputs**, choose a scenario in **B4** and edit its blue cells. Column D holds the example, E shows later retirement and F shows 10% less retirement spending. Column B shows the active values. The opening year is in **B130**.

Choose **Jump to → Tax and shared settings**. In your scenario column, select `CA` or `FL` under **State tax jurisdiction** in row **136**. Choose `Joint` for a couple filing jointly or `Single` for one person under **Household filing profile** in row **137**. Check the active values in column B. [v1.3.0 input reference](input-reference.md#earlier-v130-workbook)

### Compare one choice

Save the first **Summary** and change one input in the same scenario. Compare retirement age, spending or savings. For market comparisons, run market risk for each set of inputs when your workbook supports it. **View input decisions** opens the account and spending assumptions used in the report.

<a id="read-the-results"></a>

## Summary

Read the report in page order:

| Page | What to review |
| --- | --- |
| 1. Retirement outlook | Does the base plan cover spending and taxes through the end age? If not, when is the first shortfall? Then review the market success rate and balance range. |
| 2. Retirement cash flow | Which income and savings pay the bills around retirement? Are those accounts available when needed? |
| 3. Risk and decisions | Compare low, median and high market paths, spending cuts and early stock losses. Note the next change you want to test. |
| 4. Inflation and longevity | Review the separate inflation, longer-retirement and medical-budget tests. |
| 5. Input decisions | Check the ages, income, savings and account-access assumptions used in the report. |
| 6. Spending decisions | Check the spending, healthcare and account choices recorded with the plan. |

Market results are separate from the base projection. Read them only when the status says **Risk results are current**. See [what the market results mean](risk-analysis.md#read-the-summary).

### First shortfall

A **shortfall** means at least one cent of spending or tax was unpaid when due. Read the first shortfall age and year on Summary, then open **Annual Detail** to compare income, savings used and unpaid costs in that year. Summary also lists workplace Roth savings that remain unavailable at the end.

In a separate fictional test, $100 of spending first goes unpaid at age 55 in 2027. Later cash repays it, and the plan ends with $1,300. The first shortfall records when a cost went unpaid. The ending portfolio records what was left at the end of the plan.

### Print your plan

Choose a **Dollar view** on Summary:

- **Today's dollars:** amounts at opening-year prices, for comparison with your current budget.
- **Future dollars:** amounts at each projected year's prices.

Check the scenario, opening year, dollar view and risk status. For a report with simulation results, wait for **Risk results are current**. You can print the base projection while market results need updating. The report will show the risk status.

Select only **Summary**, then choose **File → Print → Active Sheets**. Check all six pages before printing or saving a PDF. Print **Annual Detail** separately for the full timeline. The input decision pages keep their original opening-year amounts in either dollar view.

To compare plans, save a report before changing an input. Run market risk for each scenario if you want to compare simulated results. Each completed run replaces the previous one.

## Planning Metrics

Use this sheet for more detail on the result: savings benchmarks, balances available at retirement, funding, taxes, healthcare and scenario comparisons.

**Spending benchmark before income** divides living and healthcare costs by the withdrawal rate. Use the funding result to check whether the plan can pay each year's bills. It includes income timing, taxes and account access.

## Asset_Allocation

Review the investment profiles from **Investment and cost assumptions** on **Plan Inputs** or **Inputs** rows **15–16** in v1.3.0. On **Asset_Allocation**, edit the blue cells for each account's mix of stocks, bonds, cash and real assets. Each account column must total **100%**.

Use **On this sheet** to jump between returns, account mixes, profile checks and the returns used by the plan. The same index on the other working tabs links to their main sections and back to Summary.

Check the expected returns, annual fee, volatility and correlations. Volatility sets how much returns vary; correlations set how closely assets move together. The table at the bottom shows expected returns after fees and before inflation.

<a id="compare-roth-conversions-and-market-risk"></a>

## Income_Targeting

Use this sheet to compare a Roth conversion in one retirement year.

1. Choose the retirement age to compare. Enter **0** for the first retirement year.
2. Compare a zero conversion with the **Conversion to test**, entered in that year's dollars.
3. Review funded costs, withdrawals, taxes and healthcare together. Choose **Open conversion detail** to see the range of tested amounts.
4. Enter a planned conversion on the input sheet to see its effect over the full plan, including later Medicare costs.

The display limit controls the range shown in Conversion Detail and the charts below the comparison. Choose **View conversion charts** to see them.

## Risk_Settings

Review the spending-cut rule, number of paired paths, seed and inflation settings. Use **100 pairs** while comparing changes or **1,000 pairs** for a final report. Keep the seed unchanged when comparing plans.

Finish reviewing the assumptions, including **Tax_Tables**, then close other workbooks and return to **Summary**. Choose **Run market risk**. Progress appears in Excel's status bar. Wait for **Risk results are current** before reading or printing simulated results. [Market risk and recovery](risk-analysis.md#run-the-analysis)

The runner recalculates all open workbooks. Keeping only your plan open avoids extra work during each trial.

Runtime depends on your Mac and plan. [Measured runtimes](risk-analysis.md#measured-runtime)

## Tax_Tables

Review the years and values used for federal, state, payroll, retirement-account and healthcare calculations. **Summary** and **Annual Detail** record the opening filing status, state and state tax rules version. In Florida and Texas scenarios, federal taxes apply and the estimate has zero state individual income tax and employee state payroll tax. Use **Find a rate or limit** to reach a table.

Future values may be estimates. Check the year and source before changing a value. Maintainers should follow the [annual tax review](annual-tax-review.md).

## Appendix

Use this divider to open the supporting sheets in workbook order. Start with **Annual Detail** for the yearly plan or **Risk Results** for market outcomes. Use **Cash_Flow** to investigate a shortfall and **Checks** to investigate a calculation message.

The [calculation-sheet guide](workbook-schedules.md) explains every tab after Appendix and links to the calculation rules, including [how the Monte Carlo simulation works](model-methods.md#how-the-monte-carlo-simulation-works). Select a formula cell to read its calculation. To change a formula in your own copy, choose **Review → Unprotect Sheet**; no password is needed.

<a id="how-the-model-works"></a>
<a id="withdrawals-and-taxes"></a>
<a id="when-roth-savings-become-available"></a>
<a id="how-income-affects-social-security-taxes"></a>
<a id="tax-rates-and-healthcare-credits"></a>
<a id="investment-mix-and-account-values"></a>

## Calculation rules

See [how the model calculates the plan](model-methods.md) for withdrawal order, Roth access, taxes, account values and market assumptions.

## Items to estimate separately

The workbook leaves the following items for you to estimate separately.

- **Survivor planning.** Life insurance, pension survivor choices, the joint tax return for the year of death, changes to cost basis at death and the transfer of a health savings account after its owner dies.
- **Other filing statuses.** Married Filing Separately, Head of Household and Qualifying Surviving Spouse require calculations outside this workbook.
- **Federal taxes.** Qualified charitable distributions, medical-expense deductions and the temporary enhanced senior deduction.
- **State taxes.** Other states, moves between states, part-year residency, local and property taxes, sales taxes, changes in state law, California tax on HSA earnings and California’s treatment of certain municipal interest.

Also make separate estimates for mixed opening Roth IRA and workplace Roth balances, inherited accounts, backdoor Roth contributions, rollovers, the age-55 separation exception and early nonqualified workplace Roth withdrawals. [Account details](input-reference.md#account-access-withdrawals-and-taxes)

For the calculation rules and tax assumptions, see [how the model works](model-methods.md). When sharing the workbook, use a fresh copy with fictional figures and include the [license](../LICENSE). Your working file contains all three scenarios and saved market results.
