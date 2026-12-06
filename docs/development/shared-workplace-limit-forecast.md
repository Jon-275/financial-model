# Dated workplace contribution limits

Use one calendar for the conventional workplace contribution limits in the [shared state design](shared-state-policy-design.md). The independent quote currently accepts the published 2026 and 2027 rows. The ordinary plans still work in 2028–2030. Use the same dated limits in the base plan and every market trial. The active price path determines the nominal value of each owner’s contribution election. Gross pay, eligibility, employer contributions and tax treatment remain separate.

## Published values and estimates

An IRS notice sets the values for its effective contribution year. Record published values directly. For later estimates, compare the previous calendar year's July–September arithmetic average with the rule's original base-quarter average. Use national, unadjusted CPI-U for all items, series CUUR0000SA0. Freeze the source observations before forecasting. The 2025 and 2026 averages also reproduce the IRS's 1.0350 adjustment factor in the 2027 notice. [Treasury regulation](https://www.govinfo.gov/content/pkg/CFR-2024-title26-vol7/xhtml/CFR-2024-title26-vol7-sec1-415d-1.html) · [IRS 2027 notice](https://www.irs.gov/pub/irs-drop/n-26-66.pdf) · [BLS base periods](https://www.bls.gov/regions/northeast/data/consumerpriceindex_us_table.htm)

For each rule, multiply the statutory base amount by the increase in the index ratio above one. Round the increase down to the specified step and add it to the statutory base. Keep the original base and the unrounded forecast index through every calculation. For an estimated row, keep a result at least as high as the last published limit. A subsequent published amount takes precedence and updates the forecast evidence.

| Limit | Statutory base | Base Q3 | Step |
| --- | ---: | ---: | ---: |
| Regular employee deferral | $15,000 | 2005 | $500 |
| Annual additions | $40,000 | 2001 | $1,000 |
| Eligible compensation for match | $200,000 | 2001 | $5,000 |
| Standard catch-up | $5,000 | 2005 | $500 |
| Ages 60–63 catch-up | $11,250 | 2024 | $500 |
| Prior sponsor-pay threshold for required Roth catch-up | $145,000 | 2023 | $5,000 |

Age is the owner's age at year-end. The ages 60–63 catch-up starts from 150% of the $7,500 standard catch-up in 2024. Apply the threshold assigned to the contribution year to the owner's applicable prior calendar-year Social Security wages from the plan sponsor, normally Form W-2 box 3 for a single sponsor. Require Roth treatment when those wages exceed the threshold. Confirm employer eligibility and catch-up terms where needed. Preserve the existing order of regular deferrals, limits and catch-up. This calendar covers conventional 401(k) rules. HSA, IRA savings limits and other employer plans use their own sources and calculations. [Section 402](https://uscode.house.gov/us/usc/119-124/t26/s402/) · [Section 415](https://uscode.house.gov/us/usc/119-118/t26/s415/) · [Section 401](https://uscode.house.gov/us/usc/119-118/t26/s401/) · [Section 414](https://uscode.house.gov/us/usc/119-118/t26/s414/) · [2024 catch-up amount](https://www.irs.gov/pub/irs-drop/n-23-75.pdf) · [Roth catch-up rules](https://www.irs.gov/irb/2025-40_IRB)

When a plan has already accepted designated Roth deferrals, verify their timing and whether they satisfy part of the required Roth catch-up before changing the owner's remaining elections. The ordinary plans use traditional workplace elections and stay below the regular cap.

## Price series and acceptance

Start with the observed Q3 2026 CPI-U average of the July, August and September indices (333.918, 334.980 and 336.940). Apply the Philadelphia Fed's November 2026 survey's median annualized headline CPI rates as quarterly factors, using the fourth root of each annual factor. Use 4.0% for Q4 2026, then 2.6%, 2.4%, 2.4%, and 2.4% for Q1 through Q4 2027. From Q1 2028 use 2.3% at an annual rate, applied evenly across quarters. This uses the survey's 2028 annual median and its 2031–2035 median as the long-run planning assumption. Q3 indices for 2027, 2028 and 2029 are approximately 344.827535007, 352.844743614 and 360.960172717. Extend the result through Q3 2112 for the latest contribution year, 2113. Treat every such amount as an estimate. Keep this policy forecast separate from the simulated price paths. [BLS observations](https://www.bls.gov/regions/mid-atlantic/data/consumerpriceindexhistorical_us_table.htm) · [Philadelphia Fed survey, summary and Table Eight](https://www.philadelphiafed.org/-/media/FRBP/Assets/Surveys-And-Data/survey-of-professional-forecasters/2026/spfQ426.pdf)

| Contribution year | Regular deferral | Annual additions | Match compensation | Standard catch-up | Ages 60–63 | Prior pay threshold |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2027 published | $25,500 | $75,000 | $375,000 | $8,500 | $11,750 | $155,000 |
| 2028 estimate | $26,000 | $77,000 | $385,000 | $8,500 | $12,250 | $160,000 |
| 2029 estimate | $26,500 | $79,000 | $395,000 | $8,500 | $12,250 | $165,000 |
| 2030 estimate | $27,500 | $81,000 | $405,000 | $9,000 | $12,750 | $170,000 |
| 2113 estimate | $181,500 | $536,000 | $2,680,000 | $60,500 | $84,750 | $1,125,000 |

- Reproduce all six published figures for 2026 and 2027 as a source and rounding control. Verify 2028, 2029, 2030 and the last horizon independently. Check one cent below, at and above an elective or additions limit, a legally capped employee election with an employer deposit, ages 59, 60, 63 and 64, and prior sponsor pay at and above the Roth threshold.
- In 2028, 2% annual plan inflation in both cash years gives the primary owner a $6,242.40 deferral and $2,080.80 employer deposit. The Joint spouse adds $3,121.20 and $1,248.48. With 4% in both years the corresponding amounts are $6,489.60, $2,163.20, $3,244.80 and $1,297.92. Nominal 2028 earnings remain $101,846.40 Single or $95,481 and $63,654 Joint on both paths. Verify the statutory limits stay constant across those paths. Reconcile gross pay minus accepted employee deferrals before tax and post the accepted employee and employer deposits at year-end in the common ledger.
- Confirm the 2029 common path can quote both owners at a 2% annual price factor in all three years. Its cumulative factor is 1.061208. The private Kansas basis-point proof cannot accept that factor. Test the common quote against the reviewed shared price representation before widening worksheet or market admission.
- Save the rule calendar version and facts with each run. Withhold results when a needed date, source or fact is missing. Keep the approved limits in the independent calculator and verify base and trial cash by owner before the Mac matrix.
