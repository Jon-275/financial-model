# Dated payroll workbook preview

Build the private macro-free preview by passing `--test-dated-payroll-one-year` to `tools/model_plan.py`, then use the usual authoring and packaging steps in the [maintainer guide](../../tests/README.md). Use fictional inputs for qualification.

1. On Inputs, select a scenario. Enter 2025 or 2026 as the opening year, and set the last age to the opening age plus one. Select California, Florida or Texas and Single or Joint. Use a healthcare budget estimate.
2. On Payroll Quote, confirm the matching tax year, state and filing profile. Enter each earner’s wages and contribution records in cents. For Joint, enter both owners’ records. Record each owner’s HSA eligibility on HSA Months.
3. Review the projection status on Payroll Quote. Projection and Cash Flow display one annual result after the quote matches the selected assumptions. If the year, state, filing profile, wages or ages change, check the status and confirm the matching records.

The base funding calculation uses wages after accepted deferrals and cash HSA contributions. Employer match and employer HSA funding go to the accounts. Federal payroll and California SDI enter current taxes once. Federal and California wage bases feed the tax quote for each proposed draw.

Market risk and conversion comparisons are unavailable in this preview. Later years need an explicit contribution forecast. The public workbook keeps its existing contribution inputs until the new route passes desktop and release qualification.

Run `PYTHONPATH=tools:tests python -m unittest test_risk_payroll_annual_workbook` with LibreOffice installed. The test builds the workbook through the same packaging entry points, runs headless Calc and compares the saved output with the Python payroll receipt.
