# Dated payroll worksheet

The [worksheet compiler](../../tools/payroll_worksheet.py) builds a separate quote for confirmed 2026 or 2027 wages and contribution records. The plan uses one owner for Single and two for Joint. All worksheet monetary values are whole cents.

## Read the quote

Confirm each owner’s compensation, eligible payroll, workplace rules, contribution requests, and monthly HSA coverage. A month’s HSA tier reflects coverage and eligibility already confirmed for that person, including any applicable Medicare enrollment. A blank required fact leaves the quote unavailable. A confirmed zero remains usable. Single leaves any spouse inputs dormant.

The calculations keep the two HSA catch-ups separate and use one household family limit in shared months. They combine the owner’s prorated amounts before rounding to a whole cent. Section 125 HSA contributions reserve available pay before workplace deferrals. The annual elective and combined limits, sponsor wage test for Roth catch-up, and employer match use the selected year. California payroll keeps eligible HSA salary reductions in state wages and adds the employer-paid HSA amount, while qualifying Section 125 reductions lower federal payroll wages.

Review the reason shown in **Input status** before reading the quote. Use only published 2026 and 2027 values. Later projections need an explicit dated forecast policy. Keep the same owner and tax-year facts when comparing the worksheet to the annual posting.

## Reconcile in headless Calc

Run `PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_payroll_worksheet.py'`. Set `SOFFICE_BIN` when the Calc executable is outside the command path. The test creates disposable files with uncached formulas, recalculates them in an isolated profile, scans for formula errors, and compares the owner and return results to the Python quote. It covers Single and Joint in both years, changed elective pay, 150% employer matching, a shared HSA allowance, and missing source facts. No workbook cells change in the released model.

Before enabling a native mode, add the confirmed input source and exact annual account posting, verify payroll across the base workbook and market paths, and include effective tax years, policy settings, and owner facts in saved-result freshness.

The rate sheet identifies the published tax-year notices, federal wage guidance, and California wage and rate sources. [2026 retirement limits](https://www.irs.gov/pub/irs-drop/n-25-67.pdf) · [2027 retirement limits](https://www.irs.gov/pub/irs-drop/n-26-66.pdf) · [2026 HSA limits](https://www.irs.gov/pub/irs-drop/rp-25-19.pdf) · [2027 HSA limits](https://www.irs.gov/pub/irs-drop/rp-26-24.pdf) · [Federal payroll](https://www.irs.gov/publications/p15) · [SSA wage ceilings](https://www.ssa.gov/oact/cola/cbb.html) · [California payroll rates](https://edd.ca.gov/en/Payroll_Taxes/Rates_and_Withholding/) · [California wage classifications](https://edd.ca.gov/siteassets/files/pdf_pub_ctr/de231eb.pdf#page=3)
