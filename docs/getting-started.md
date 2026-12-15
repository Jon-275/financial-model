# Try the example

Open the fictional Texas Single plan and see what changes when you retire five years later. Start with the base plan. The download has no market results: Summary shows **Market risk has not been run** until you run market risk. Run it if you want to compare simulated results.

[Download for Excel for Mac](https://github.com/Jon-275/financial-model/releases/latest/download/retirement-model.xlsm) · [View the example report](https://github.com/Jon-275/financial-model/releases/latest/download/retirement-plan-example.pdf)

## Start Here: save a copy

Open the workbook in desktop Excel for Mac and save a private copy in `.xlsm` format. Keep calculation set to **Automatic**. Windows is unverified.

On **Start Here**, choose **Open Plan Inputs** or use the **Plan Inputs** sheet tab.

## Plan Inputs and Summary

1. Confirm that **Scenario to view or edit (1–3)** shows **1** and **Example plan · `TX` · Single**. In **Household and plan dates**, confirm Texas (`TX`), `Single`, the opening year and the ages.
2. Keep the fictional figures in the next three sections. At **Review your plan**, choose **Open Summary** and record whether the base plan covers costs through the end age.
3. Return to **Household and plan dates**. Change only **Retirement age** from **60** to **65** in **Example plan**. [Compare the base results](model-guide.md#compare-one-choice) on **Summary**. If you want to compare market results, run market risk after the edit.
4. Restore the retirement age or close your practice copy. For a second one-input comparison, change one savings contribution. [Investing early lesson](investing-early.md)

Before entering your own figures, check the [state and filing choices](model-guide.md#state-choices). Every state uses the same inputs. Scenario 1 holds the example, so enter your own figures in any scenario and rename it. Fields marked **Shared** apply to all scenarios.

If a plan shows a shortfall, find the first unpaid cost and the age and year it occurs. [Read the first-shortfall example](model-guide.md#first-shortfall)

## Optional market risk

Review **Asset_Allocation**, then set **Paired market paths** to **100** on **Risk_Settings** for a practice run. Close other workbooks and choose **Run market risk** on **Summary**. Wait for **Risk results are current**. [Setup, macros and runtime](risk-analysis.md#run-the-analysis)

## Summary: save the report

On **Summary**, choose a **Dollar view**. Use **Today's dollars** to compare with your current budget. Use **Future dollars** to see amounts at each year's projected prices.

Select only the **Summary** sheet. Choose **File → Print → Active Sheets** and check that the preview has six pages before printing or saving a PDF.

For your own plan, save another private copy and review all inputs before relying on the results. Save a report before changing a plan. A new market run replaces the old results. [Workbook guide](model-guide.md)

## If something does not work

### Inputs need attention

Follow the message below the Summary result and check the scenario on your input sheet. If results are slow to update, confirm calculation is set to **Automatic**.

### Risk is out of date

Finish editing and start a fresh run if you want updated results. For a failed run, check the message in **Risk_Settings!A44**. If **Summary** blanks while the status bar shows progress, allow the run time to finish. [Market risk and recovery](risk-analysis.md#run-the-analysis)

### Printing

The [print guide](model-guide.md#print-your-plan) explains the sheet selection and page preview.

### Macros are blocked

With macros off, use the sheet tabs to open **Plan Inputs** and **Summary** for the Texas example. Run market risk in desktop Excel after enabling macros for a workbook you trust.

[Ask for help](https://github.com/Jon-275/financial-model/issues/new/choose) with the planner version or download date, Excel and macOS versions, steps and exact message. Use fictional figures and keep your personal workbook and report private.
