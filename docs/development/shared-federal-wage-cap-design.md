# Federal Social Security wage cap by year

Use one dated federal wage cap in the shared calculation. Federal Social Security payroll tax and Oregon Paid Leave both use the cap for the active cash year. Each charge retains its own definition of subject wages and its own rate. [Shared dated policy design](shared-state-policy-design.md) · [Oregon Paid Leave law](https://www.oregonlegislature.gov/bills_laws/ors/ors657b.html#657B.150)

The current private Kansas replay uses $192,300 for 2027 in both paths. For the same 2028 cash year it produces $196,146 in the 2% inflation path and $199,992 in the 4% path. The cap is coming from the market price path. Both paths need the same dated wage-cap assumption.

## Source and calculation

1. Use the final published amount when available. As of December 5, 2026, the final caps are $184,500 for 2026 and $192,300 for 2027. Use the final amount even when the Trustees report had an earlier estimate for that year. [Published cap and derivation](https://www.ssa.gov/oact/COLA/cbbdet.html)
2. Use the final national average wage index (AWI) for an observed year. For a later year through 2100, divide the intermediate AWI level in the 2026 Trustees annual table by the report's level for the latest observed year. Multiply that ratio by the final observed AWI. For this release, the 2025 observed amount is $72,800.33 and the Trustees baseline is $72,025.07. The forecast uses the published intermediate changes and a common actual starting point. Keep the unrounded index for the cap calculation. Extend the 2100 index at the Trustees' 3.6% intermediate wage growth assumption through 2111. [Trustees annual table](https://www.ssa.gov/oact/tr/2026/lr6g1.html) · [Long-term assumptions](https://www.ssa.gov/OACT/tr/2026/VI_G_EstDollars.html)
3. For a forecast year with an effective cost-of-living increase in the preceding December, multiply $60,600 by the index from two years earlier divided by the 1992 index of $22,935.42. Round to the nearest $300, with a halfway result rounded up. Keep the preceding cap if it is higher or if the preceding December has no effective increase. Use the final or estimated federal increase in the dated policy. Keep benefit amounts and benefit payment timing in their own rule. [42 U.S.C. § 430](https://uscode.house.gov/us/usc/119-118/t42/s430/) · [Trustees increase assumptions](https://www.ssa.gov/OACT/TR/TRassum.html)

Store the federal cap and its year, final or estimated status, source revision, AWI year and cost-of-living decision in one dated policy record. The shared workbook and the independent model read the same reviewed source inputs. The workbook applies the cap separately to each worker. A change to the market tape leaves the dated cap in place. A missing year or mismatched policy identity withholds the affected calculation. Keep the current archived examples tied to their source and exercise the new record in a private candidate first.

## Acceptance

| Check | Expected result |
|---|---|
| Published amounts and earlier estimate | 2026 and 2027 use $184,500 and $192,300. Final amounts take precedence over report estimates. |
| Rebased forecast | 2028–2031 use $201,000, $209,100, $217,800 and $227,100. Compare each with independent rational arithmetic before rounding. |
| Last source year and extension | 2102 uses the rebased AWI projection for 2100. 2103 uses the first extrapolated AWI. The 2113 cap uses AWI for 2111. |
| Rounding, no increase and no decrease | Check an exact half multiple and its adjacent amounts, a December with no effective increase, and a wage index calculation below the preceding cap. |
| Same year in all engines and states | Use one 2028 cap in the independent, base and selected-trial calculations at 2% and 4% inflation. Verify federal FICA and Oregon Paid Leave below, at and above the cap for two workers. |
| Changed policy record | A new final published year takes precedence. A missing source year or a stale policy identity withholds the affected result. |
