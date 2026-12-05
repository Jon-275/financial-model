# Market risk

Use market risk to test whether the plan pays its bills when returns change. Check the [coverage for your state](model-guide.md#state-choices), then complete **Plan Inputs** in scenario **3** and read the base result on **Summary**. The prepared Missouri examples show market paths only and use the supplied figures.

[Workbook guide](model-guide.md) · [How the Monte Carlo simulation works](model-methods.md#how-the-monte-carlo-simulation-works) · [Return assumptions](model-methods.md#market-returns-and-inflation)

<a id="returns-and-annual-prices"></a>

## Risk_Settings

Review the investment mix on **Asset_Allocation**, then set the following on **Risk_Settings**:

| Setting | What it does |
| --- | --- |
| Spending-cut trigger, B6 | Compares the year's opening portfolio with the base plan's opening balance for that year. |
| Cut, B7, and flexible share, B8 | Set how much of non-mortgage living costs can be cut. B10 shows the combined effect. |
| Paired market paths, B29 | Use **100** for comparisons or **1,000** for a final report. Each pair uses the same markets for fixed and flexible spending. |
| Seed, B30 | Keep it unchanged when comparing plans under the same sampled markets. Keep the pair count, return convention and inflation settings consistent too. |
| Return and inflation settings | Review the return convention and whether inflation varies by year. [How these assumptions work](model-methods.md#market-returns-and-inflation) |

You can choose 1–1,000 pairs. Each run also includes 33 stress outcomes: 100 pairs give 233 outcomes; 1,000 give 2,033.

### Spending flexibility

A 15% cut to a 30% flexible share reduces eligible living costs by **4.5%** when the rule applies. Mortgage payments, healthcare and one-time bills remain due. The rule is checked each year, so cuts can recur.

Use a cut you could sustain. Read the number of paths and years needing cuts alongside the success rate. The median number of years includes paths with no cuts.

## Run the analysis

1. Keep Excel calculation set to **Automatic**. In scenario **3**, resolve any input and calculation messages.
2. Use desktop Excel for Mac and close other workbooks. Enable macros if you trust the workbook. On **Summary**, choose **Run market risk**.
3. Watch the status bar. Wait for **Risk results are current** before reading or printing the results.

On Excel for Mac 16.115.2, **Summary** can go blank while a run is active. Watch the status bar and let the run finish.

If a run fails, read **Risk_Settings A44**, correct the issue and rerun. Editing plan assumptions makes old results out of date. A failed, cancelled or incomplete run does not provide current results. Changing the dollar view does not require a new run.

## Measured runtime

The v1.6.0 Texas Single example took 19 min 56 sec for its 1,000-pair qualification run in Excel for Mac. This measurement ends before saving. [v1.6.0 Mac verification](development/state-expansion-plan.md#recovery-candidate-mac-qualification)

The v1.5.0 Texas Single example took 17 min 30 sec for its 1,000-pair qualification run in Excel for Mac. This measurement ends before saving. [v1.5.0 Mac verification](development/desktop-verification.md#texas-ordered-inputs-qualification)

These are the median times from three warm repeats on the released v1.0.0 workbook. The November 25, 2026 tests used a MacBook Pro with an M5 Pro chip, 24 GB RAM, macOS 26.7.3 and desktop Excel for Mac 16.115.2. Runtime depends on your Mac, plan and number of pairs. [Desktop timing evidence](development/desktop-verification.md#november-25-2026-mac-matrix)

| Fictional test plan | Pairs | Median time |
| --- | ---: | ---: |
| Guided example through age 95 | 100 | 2 min 15 sec |
| Guided example through age 95 | 1,000 | 18 min 29 sec |
| Full-range test from age 0 through 125 | 1,000 | 41 min 49 sec |

## Read the Summary

Start with the base result on page 1 if your plan has one. When the saved run is current, read market results on pages 1, 3 and 4 together.

| Result | Meaning |
| --- | --- |
| Success rate | Read the count with the percentage. The fictional example shows 1,000 of 1,000 random fixed-spending paths paying every bill and tax on time through age 95 under the example assumptions. Even one cent unpaid counts as a shortfall. Flexible spending and the separate stresses have their own results. |
| Middle 80% of balances | At each age, about 10% of balances fall below the chart band and 10% above it. Different paths can set its edges at different ages. The solid line is the simulated median. The dashed line is the base projection. Balances are before estimated tax on traditional savings. |
| Low, median and high paths | Three complete fixed-spending paths near the 10th, 50th and 90th percentiles of ending balances in today's dollars. Their identities stay the same in either dollar view. |
| First shortfall | The age and unpaid amount in the first year bills or taxes were not paid on time. A positive ending portfolio can still have an earlier shortfall. |
| Fixed and flexible spending | Results under the same markets, with and without the spending-cut rule. In the fictional example, 487 of 1,000 flexible paths needed cuts. Across all 1,000 paths, the median was zero years because most paths needed no cuts. |

The fictional chart shows a simulated median of **$3,182,071** at age 95. The representative middle path on page 3 ends at **$3,182,469**. The chart takes the median across paths at a given age. Page 3 follows one complete path selected by its ending balance. For chart values by age in your workbook, open **Risk Results** and find **Fixed-spending balances by age**.

More paths reduce sampling variation. The results still depend on the plan's assumptions. To repeat a run, keep the workbook version, inputs, settings, path count and seed the same.

## Inflation, longevity and medical tests

Page 4 shows separate tests, each starting from the base plan:

| Test | Change |
| --- | --- |
| Inflation at 4% or 5% | Use that annual inflation rate and the model's linked price adjustments. |
| Plan through age 100 or 105 | Extend the selected end age to at least that age. These tests keep spending fixed. |
| Higher inflation and weaker returns | Use 5% inflation, returns two percentage points lower and an end age of at least 105. |
| Medical budget of $18,000 or $25,000 | Add a reserve when the household's annual retirement medical costs fall below that amount at opening-year prices. |

Medical tests use the entered survivor share. Long-term care is outside the medical minimum. The extra reserve cannot be paid from the HSA in the model.

Early-loss tests apply the listed stock return for the selected years from retirement. Other assets and later years keep the plan's assumptions. These tests do not assign probabilities to inflation, medical costs or lifespan. The end age is a planning horizon.

## Risk Results

This is the second tab after **Appendix**. Use it for funding outcomes, early stock losses and balances by age. For a shortfall, check income, HSA payments, available withdrawals and unpaid tax and spending in that year.

<a id="repeat-and-inspect-a-run"></a>

## Funding_Paths

Follow the low, median and high paths year by year. **Funding_Path_Data** holds their saved source values in each year's dollars.

Summary's dollar view also applies to **Risk Results**, **Annual Detail** and **Funding_Paths**. Input decision records keep opening-year amounts. [Print the report](model-guide.md#print-your-plan)

To inspect an individual trial or check saved data, use the [trial-sheet guide](workbook-schedules.md#market-trial-calculations) and [runner reference](macro-runner.md#inspect-a-trial).
