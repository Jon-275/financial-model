# Try the example

Open the fictional plan for one person in Texas. Save the first result, then see how a later retirement age changes the plan. You can compare the base results before running market risk.

[Download v1.5.0 for Excel for Mac](https://github.com/Jon-275/financial-model/releases/download/v1.5.0/retirement-model.xlsm) · [View the v1.5.0 example report](https://github.com/Jon-275/financial-model/releases/download/v1.5.0/retirement-plan-example.pdf)

## Start Here: save a copy

Open the workbook in desktop Excel for Mac and save a private copy in `.xlsm` format. Keep calculation set to **Automatic**. Windows is unverified.

On **Start Here**, choose **Open Plan Inputs**.

## Plan Inputs and Summary

1. Enter **1** in **Scenario to view or edit (1–3)** and confirm **Example plan**. In **Household and plan dates**, confirm Texas (`TX`), `Single`, the opening year and the ages.
2. Read **Pay and retirement income**, **Savings and contributions**, and **Spending and healthcare**. Keep the fictional figures. At **Review your plan**, choose **Open Summary** and save the first result.
3. Return to **Household and plan dates**. Change only **Retirement age** from **60** to **65** in **Example plan**. Compare the base results on **Summary**. If you want to compare market results, run market risk again after the edit.
4. Restore the retirement age or close your practice copy. For a second one-input comparison, change one savings contribution. [Investing early lesson](investing-early.md)

Scenarios **2** and **3** use a California couple filing jointly. To try another state, choose a scenario and open the **State tax jurisdiction** dropdown in its column. The choices are California (`CA`), Florida (`FL`) and Texas (`TX`). Set **Household filing profile** in the same column. Fields marked **Shared**, including one-time expenses, apply to every scenario.

If a plan shows a shortfall, find the first unpaid cost and the age and year it occurs. [Read the first-shortfall example](model-guide.md#first-shortfall)

## Asset_Allocation and Risk_Settings: review and run

When you want to test market outcomes, review the investment mix on **Asset_Allocation**. On **Risk_Settings**, enter **100** in **Paired market paths** (**B29**) for exploration. For comparisons, keep the seed, pair count, return convention and inflation settings consistent across plans.

Close other workbooks. If Excel asks, enable macros for this workbook only if you trust the file. On **Summary**, choose **Run market risk**. Watch Excel's status bar and wait for **Risk results are current**. [Settings and result definitions](risk-analysis.md)

Use 1,000 pairs for a final report. Runtime depends on your Mac and plan. [Measured runtimes](risk-analysis.md#measured-runtime)

## Summary: save the report

On **Summary**, choose **Dollar view**. **Today's dollars** use opening-year prices. **Future dollars** use projected prices in each year. To include market results, confirm **Risk results are current**. You can still share the base projection while market results need updating.

Select only the **Summary** sheet. Choose **File → Print → Active Sheets** and check that the preview has six pages before printing or saving a PDF.

For your own plan, save another private copy and review all inputs before relying on the results. Save a report before changing a plan. A new market run replaces the old results. [Workbook guide](model-guide.md)

## If something does not work

### Inputs need attention

Follow the message below the Summary result and check the scenario on your input sheet. If results are slow to update, confirm calculation is set to **Automatic**.

### Risk is out of date

Finish editing and start a fresh run if you want updated results. For a failed run, check the message in **Risk_Settings!A44**. If **Summary** blanks while the status bar shows progress, allow the run time to finish. [Market risk and recovery](risk-analysis.md#run-the-analysis)

### Printing

If you see more or fewer than six pages, select only **Summary** and check **Active Sheets** in the print dialog. [Print your plan](model-guide.md#print-your-plan)

### Macros are blocked

With macros off, use **Plan Inputs** and **Summary** for the base projection. Excel for the web can show saved results. Running market risk requires macros in desktop Excel.

[Ask for help](https://github.com/Jon-275/financial-model/issues/new/choose) with the planner version or download date, Excel and macOS versions, steps and exact message. Use fictional figures. Do not attach a personal workbook or report.
