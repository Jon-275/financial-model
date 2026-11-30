# Try the example

Open the fictional plan for one person in Florida. Save the first result, then see how a later retirement age changes the plan. You can compare the base results before running market risk.

[Download v1.3.0 for Excel for Mac](https://github.com/Jon-275/financial-model/releases/download/v1.3.0/retirement-model.xlsm) · [View the v1.3.0 example report](https://github.com/Jon-275/financial-model/releases/download/v1.3.0/retirement-plan-example.pdf)

The steps below use the published workbook. If your workbook has a **Plan Inputs** tab, use its base projection and follow the [candidate walkthrough](#try-the-plan-inputs-candidate).

## Start Here: save a copy

Open the workbook in desktop Excel for Mac and save a private copy in `.xlsm` format. Keep calculation set to **Automatic**. Windows is unverified.

On **Start Here**, choose **Open Inputs**. You can also select the **Inputs** sheet tab directly.

## Inputs: choose a scenario

In **Scenario to view or edit (1–3)** at **B4**, select **1** and confirm **Example plan**. Under **Jump to**, choose **Tax and shared settings**. In column B, confirm **State tax jurisdiction** shows `FL` in row **136** and **Household filing profile** shows `Single` in row **137**. The shaded scenario cells **D136** and **D137** contain the choices. Keep the fictional figures and open **Summary**.

## Summary: read and compare

1. On **Summary**, find the opening filing status, state, retirement age, end age and base result. Save the first report using the print steps below.
2. Return to **Inputs** and keep **Example plan** selected. Change **D10**, the retirement age, from **60** to **65**. Open **Summary** and compare the base results.
3. Check the risk status. **Choose Run market risk to update the results** means the previous market run is out of date. The base result has already updated.

Scenarios **2** and **3** use a California couple filing jointly and have their own assumptions. You can explore those scenarios after trying the one-input comparison.

If a plan shows a shortfall, read the first unpaid cost and the age and year it occurs. A positive ending balance can coexist with an earlier unpaid bill. [Read the first-shortfall example](model-guide.md#first-shortfall)

For another one-input comparison, see how a change in annual savings affects the plan. [Investing early lesson](investing-early.md)

## Asset_Allocation and Risk_Settings: review and run

When you want to test market outcomes, review the investment mix on **Asset_Allocation**. On **Risk_Settings**, enter **100** in **Paired market paths** (**B29**) for exploration. For comparisons, keep the seed, pair count, return convention and inflation settings consistent across plans.

If your organization permits macros, close other workbooks, return to **Summary** and choose **Run market risk**. Watch Excel's status bar and wait for **Risk results are current**. [Settings and result definitions](risk-analysis.md)

Use 1,000 pairs for a final report. Runtime depends on your Mac and plan. [Measured runtimes](risk-analysis.md#measured-runtime)

## Summary: save the report

On **Summary**, choose **Dollar view**. **Today's dollars** use opening-year prices. **Future dollars** use projected prices in each year. To include market results, confirm **Risk results are current**. You can still share the base projection while market results need updating.

Select only the **Summary** sheet. Choose **File → Print → Active Sheets** and check that the preview has six pages before printing or saving a PDF.

For your own plan, save another private copy and review all inputs before relying on the results. Save a report before changing a plan. A new market run replaces the old results. [Workbook guide](model-guide.md)

## Try the Plan Inputs candidate

1. Open the fictional workbook in desktop Excel for Mac. Save a private copy in its original Excel format and keep calculation set to **Automatic**.
2. Choose **Open Plan Inputs**, enter **1** in **Scenario to view or edit (1–3)** and confirm **Example plan**. In **Household and plan dates**, confirm the opening year, `FL`, `Single`, and the ages. The opening year applies to all scenarios.
3. Read **Pay and retirement income**, **Savings and contributions**, and **Spending and healthcare**. Keep the fictional values for this first read.
4. At **Review your plan**, resolve any input message. Open **Summary** and note the opening filing status, state, and base result.
5. Return to **Household and plan dates** and change only **Retirement age** from **60** to **65** in the same scenario. Compare the base result on **Summary**, then restore the original age or close your practice copy.

Continue with a second one-input comparison. [Investing early lesson](investing-early.md)

## If something does not work

### Inputs need attention

Follow the message below the Summary result and check the scenario on your input sheet. If results are slow to update, confirm calculation is set to **Automatic**.

### Risk is out of date

Finish editing and start a fresh run if you want updated results. For a failed run, check the message in **Risk_Settings!A44**. If **Summary** blanks while the status bar shows progress, allow the run time to finish. [Market risk and recovery](risk-analysis.md#run-the-analysis)

### Printing

If you see more or fewer than six pages, select only **Summary** and check **Active Sheets** in the print dialog. [Print your plan](model-guide.md#print-your-plan)

### Macros are blocked

Keep your existing macro policy. Use the input sheet and **Summary** for the base projection. Excel for the web can show saved results. Running market risk requires desktop Excel with macros permitted.

[Ask for help](https://github.com/Jon-275/financial-model/issues/new/choose) with the planner version or download date, Excel and macOS versions, steps and exact message. Use fictional figures. Do not attach a personal workbook or report.
