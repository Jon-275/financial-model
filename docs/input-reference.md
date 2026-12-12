# Inputs reference

Find your input by the section title in [Plan Inputs](#plan-inputs) or by the [v1.3.0 row numbers](#earlier-v130-workbook). Use opening-year prices unless a cell says otherwise.

[Workbook guide](model-guide.md#inputs) · [Calculation rules](model-methods.md)

<a id="plan-inputs-in-v140"></a>

## Plan Inputs

Choose the scenario before entering figures. Check the active values as you work. Fields marked **Shared** apply to every scenario.

| Section | What to enter or review |
| --- | --- |
| Household and plan dates | Set the opening year, current age, retirement age and **Plan through age**. Enter a spouse's age for **Joint**. In each scenario, use the **State tax jurisdiction** and **Household filing profile** dropdowns. [Available states and prepared Missouri examples](model-guide.md#state-choices). |
| Pay and retirement income | Enter wages before taxes and deductions. Set the number of earners for a Joint plan. Enter estimated Social Security at the selected claim age. For a plan that starts in retirement, leave pay blank. Use one earner for a Single plan and enter spouse information for Joint. |
| Savings and contributions | Enter account balances at the start of the plan. Enter annual contributions and any employer match separately. |
| Spending and healthcare | Include healthcare in working-year spending. Enter retirement living costs and retirement healthcare budgets separately. Use **0** for a period you model with no spending. |
| Review your plan | Resolve any input messages and open **Summary** for the base result. |
| Investment and cost assumptions | Review working-year and retirement investment profiles, growth, inflation, fees and the withdrawal rate used for the spending benchmark. |
| Other income and housing details | Enter other taxable income, tax-exempt interest and the portion paid in cash. For mortgage principal and interest already included in spending, enter the payment, final calendar year and months paid in that year. |
| Account access, withdrawals and taxes | Enter ownership, Roth access, brokerage cost basis, planned Roth conversions, withdrawal order, and relevant loss carryforwards. |
| Detailed healthcare | Enter coverage, Medicare dates, premiums, out-of-pocket costs, applicable Marketplace details and past-return information used for Medicare. |
| Survivor and long-term care | Review survivor assumptions for `Joint` and enter any care costs. Use the notes beside each field for how to leave these assumptions out. |
| One-time expenses | Enter an expense, calendar year and cost in the final section. A cost applies to every scenario that includes that year. |

### Account access, withdrawals and taxes

Choose the opening Roth account type and identify who owns the balances. Enter the first contribution tax year and any amounts already available for withdrawal. For a workplace plan, enter its confirmed withdrawal age. Use **126** for unconfirmed access. For `Single`, assign the traditional account and health savings account to yourself.

### Detailed healthcare and Medicare returns

Use the annual retirement healthcare budgets for an estimate before and after Medicare. This mode also includes a simplified Medicare income surcharge when applicable. For coverage and costs by person, use **Detailed healthcare** and resolve any missing coverage or return information.

For the detailed Medicare surcharge, enter the filing status, tax year and income for each past return requested. Use the status on each return. The household filing profile applies to the opening year of the plan.

### One-time expense example

| Expense | Year | Cost in opening-year dollars |
| --- | ---: | ---: |
| Roof replacement | 2032 | $12,000 |

Enter each expense once. The planner adds costs in the same year and adjusts them for inflation. Use the annual budget for ongoing home expenses.

## Earlier v1.3.0 workbook

On **Inputs**, choose a scenario in **B4**, then edit its shaded cells. Column B shows the active values. The sections below follow the rows in v1.3.0.

### Ages, pay and assumptions

**Rows 7–16.**

Name the scenario, enter your age and choose your retirement age. For `Joint`, also enter your spouse’s age. Enter wages before taxes and deductions. Annual wage growth includes inflation: 5% takes $80,000 to $84,000 in the next projected year.

Choose investment profiles for working years and retirement in rows 15–16. Review each profile on **Asset_Allocation**.

### Accounts and savings

**Rows 25–35.**

Enter opening account balances and annual savings. Include each owner's first Roth IRA tax year and the Roth IRA contributions and conversions already available to withdraw.

Choose one type for the opening Roth balance: **1 = Roth IRA**, **2 = workplace Roth**. Use a separate estimate for a mix of both types or inherited accounts. Rows 90–98 set ownership and access details.

Enter the annual Roth IRA savings target for the people in the plan. It rises with inflation, but available cash, wages, contribution limits and income rules can reduce the amount saved. The model assumes these are the only IRA contributions. Estimate backdoor Roth contributions and tax separately.

### Spending and healthcare budgets

**Rows 36–43.**

| Input | What to include |
| --- | --- |
| Current spending | Working-year living costs, including healthcare. |
| Retirement spending | Living costs. Enter retirement healthcare separately. |
| Mortgage principal and interest | Include it in spending and enter the same payment in row 38. Enter its final year and months paid in rows 39–40. This keeps that payment fixed until it ends. Keep property tax and insurance in ongoing spending. |
| Withdrawal rate | Used for the spending benchmark on Planning Metrics. It does not establish whether each year's bills are covered. |
| Healthcare before and after Medicare | Annual budgets used when detailed healthcare is off. For `Joint`, the model splits each budget evenly and switches each person's share at 65. For `Single`, enter the full budget for one person. |

Leave pay and current spending blank if the plan starts in retirement. Leave retirement spending blank if the plan ends before retirement. Enter **0** for an included period with no spending. Tests through age 100 or 105 still need retirement spending if they reach retirement.

### Benefits, conversions and end age

**Rows 44–53.**

Enter Social Security for the people in the plan, claim age, outside tax-exempt interest, planned Roth conversions, withdrawal order and the taxable income ceiling. Enter the brokerage cost basis from your records and any other taxable income. Choose an end age up to **125**.

Rows 86–89 set how much outside income is available as cash and when other taxable income starts and stops. Count tax-exempt interest once across investment returns and outside income.

**Income_Targeting** compares a conversion in one year. Enter a planned conversion here to see its effect over the full plan. [Withdrawal and conversion rules](model-methods.md#withdrawals-and-taxes)

### Survivor, care and withdrawal settings

**Rows 54–69.**

- **Survivor (Joint only).** Enter your age at the first death in row 54, or **999** to keep a two-person plan. Survivor assumptions start the following year. Set shares of combined Social Security, spending and healthcare in rows 55–57. Column B shows the resulting annual Social Security amount.
- **Long-term care:** enter start age, annual cost and duration in rows 58–60. Use **999** as the start age to leave it out. The model adds one period of care and adjusts its cost for inflation.
- **Traditional account tax estimate:** row 61 sets the rate used for after-tax net worth.
- **Required withdrawals:** row 67 sets the start age.
- **Fixed early withdrawals:** rows 68–69 set the 72(t)/SEPP option and rate. Review the [model's withdrawal rules](model-methods.md#withdrawals-and-taxes) before using it.

### One-time expenses

**Rows 75–82.**

Enter a description, calendar year and cost in today's dollars. These entries apply to all scenarios. Bills in the same year are added together and adjusted for inflation until due. Flexible spending cuts do not reduce them.

### Cash and account access

**Rows 86–98.**

| Rows | What to enter |
| --- | --- |
| 86–88 | The cash share of other taxable income and its start and end ages. The full income counts as taxable during those years. Use start age **0** for the first projected year, or the same start and end age for a one-time payment. |
| 89 | The cash share of outside tax-exempt interest. |
| 90–92 | Your share of the opening Roth balance, your share of Roth IRA savings and your spouse's first Roth IRA tax year. The remaining shares belong to your spouse. |
| 93–96 | Each owner's first workplace Roth tax year and confirmed withdrawal age. Use tax year **0** if unknown. Age **126** means **Access unconfirmed**; replace it with the confirmed plan age. |
| 97 | The owner of the combined pre-tax IRA and 401(k) balance. This owner determines withdrawal rules, required distributions and the last conversion age. Conversions go to that owner's Roth IRA. |
| 98 | **1** to include eligible Roth IRA savings, **0** to leave them out. |

The opening Roth balance and its currently available amount use the same owner shares. The model projects whole years and uses age **60** for the age-59½ rule. [Account-access rules and limits](model-methods.md#when-roth-savings-become-available)

### Healthcare by person

**Rows 101–124 and 72.**

Keep row 101 at **0** to use household budgets in rows 42–43. Set it to **1** to enter costs for each person. Use annual costs at opening-year prices.

| Rows | What to enter |
| --- | --- |
| 102–103 | Pre-Medicare coverage code from the table below. |
| 104–105 | Confirmed Medicare start age. Use **126** for someone who will not enroll in the model. |
| 106–107 | Premiums before credits, including each person's share of a joint policy. |
| 108–111 | Basic Medicare or Medicare Advantage premiums, then Medigap and other supplemental premiums. Income surcharges are calculated separately. |
| 112–115 | Out-of-pocket costs after insurance, split into costs eligible for HSA reimbursement and other costs. Keep premiums in the premium rows. |
| 116–117 | **1** after confirming Marketplace-credit eligibility, **0** otherwise. Check employer and government coverage, including Medicaid and Medicare. |
| 118–120 | Annual second-lowest-cost silver-plan quotes for both eligible people, you only and your spouse only. |
| 121 | The HSA owner. |
| 122–123 | Federal adjusted gross income plus tax-exempt interest for the year before the opening year, then the opening year. Use **-1** if unknown or **0** if it was zero. |
| 124 | The share of long-term care costs confirmed eligible for HSA reimbursement. Use **0%** if unsure. |
| 72 | Your spouse's age in the first year their Marketplace credit applies, for example after employer coverage ends. Leave blank or **0** to start it at retirement. Row 117 must still be **1**. |

| Coverage code | Meaning |
| --- | --- |
| 0 | No coverage entered |
| 1 | Marketplace |
| 2 | Other coverage |
| 3 | COBRA |
| 4 | Marketplace with confirmed Medicare ineligibility after 65 |

For `Single`, use only your coverage and costs. Assign the HSA to yourself in row **121**. Open **Healthcare** and resolve missing coverage or income inputs before running market risk.

### Tax, filing and shared settings

**Rows 126–142.**

| Row | What to enter |
| --- | --- |
| 126 | Your share of combined wages for `Joint`, used for payroll taxes by earner. |
| 127–128 | Unused federal and California capital losses from prior returns, as positive amounts. The California loss applies only to a `CA` scenario. |
| B130 | The year your starting ages and balances apply to. The forecast begins the following year. |
| B131 | Annual investment fee. Use **0** if the returns already include it. The fee is applied after investment growth and affects all scenarios. |
| B132 | Medical inflation, or blank to use general inflation. |
| 136 | State tax jurisdiction. In the highlighted scenario column, choose `CA` for California or `FL` for Florida. The household must live there all year. Column B shows the active choice. |
| 137 | Household filing profile. In the same shaded column, choose `Joint` for Married Filing Jointly or `Single` for one person. Column B shows the active choice. |
| 138–139 | Filing statuses used on the two past returns for detailed Medicare. Choose `MFJ` or `Single` as actually filed. |
| 140–141 | Tax years of those returns, in the same order as rows 138–139 and the income amounts in rows 122–123. |
| B142 | Medicare return history check. Follow the message if a past return needed by the plan is missing or invalid. |

For `Single`, enter one person’s wages, benefits, spending and account balances. Set wage earners to **1** in row **11**. Choose yourself as the traditional account owner in row **97** and HSA owner in row **121**. Spouse and survivor assumptions apply to `Joint` plans.

**Summary** shows the opening filing status, state and tax rules version. Run market risk again after changing the filing profile or state. Past-return entries apply only to the detailed Medicare estimate.

Check the status messages on Inputs before returning to **Summary**.
