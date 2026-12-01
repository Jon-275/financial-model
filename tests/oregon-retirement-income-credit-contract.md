# Oregon retirement-income credit

The independent quote implements the full-year credit for Single and Joint
returns using each owner's net Oregon taxable qualifying pension, age at
year end, the statute's adjusted household income and gross household
Social Security and Tier 1 Railroad Retirement Board benefits. The nominal
limits apply through 2031 under current law. The credit expires for tax
years beginning January 1, 2032 unless the legislature extends it.
[ORS 316.157](https://www.oregonlegislature.gov/bills_laws/ors/ors316.html)
· [2026 Oregon Laws chapter 142, section 40](https://apps.oregonlegislature.gov/liz/2026R1/Downloads/MeasureDocument/SB1507/Enrolled#page=21)
· [Oregon DOR credit worksheet, OR-17 page 107](https://www.oregon.gov/obtp/Documents/2025%20OR%2017.pdf#page=107)

## Guard an Oregon production workbook

Before admitting a baseline or market case, establish one of these facts
for every tax year through 2031 that the base plan or any stress can reach.

- No owner age 62 or older can receive a qualifying pension. Include existing
  balances, new traditional contributions, mandatory withdrawals, elective
  withdrawals and any separately entered pension receipts in this check.
- The minimum adjusted household income plus gross benefits across all
  available withdrawals is at least $22,500 Single or $45,000 Joint. A
  gross-benefits floor at $7,500 Single or $15,000 Joint also rules out the
  credit. Require a proved floor under every permitted path before admitting
  the scenario.

Withhold the base and saved market results when the workbook cannot establish
one of those facts and still omits the credit. The selected draw is too late
for that check because the credit can change which draw funds the plan. Use
the owner and dates from the selected scenario even if the base ends earlier
than a stress. A user-entered AGI or a projection's ending preference is
insufficient to prove the required bound.

To support these households, calculate the qualifying amount at every
candidate draw. Add the phase-in, loss of credit, benefit and tax-liability
limits to the funding search proof. Verify the first funded cent, cash
shortfall, Oregon tax and unused balances across both sides of the
thresholds. A 2027 Single witness with $18,000 of age-64 taxable IRA
withdrawals and no Social Security has an estimated Oregon liability of
$316.375 after applying a $405 credit to $721.375.

The private v9 workbook and its evidence use their original ordinary-income
and Marketplace estimate. The independent credit component does not change
that artifact.

## Verify the independent IRA funding path

Use `solve_oregon_ira_credit_funding` with one confirmed owner of a fully
taxable qualifying IRA and each adult's December 31 age. Supply fully
taxable nonpension household income before the draw. The solver applies the
credit to current Oregon liability only and preserves any opening unpaid
tax. Its scope covers at-cost brokerage cash. It refuses ACA coverage,
Social Security and Tier 1 benefits, other pension types, HSA or Roth
flows, capital gains or losses, and other income adjustments.

The solver prices the actual IRA payout, including mandatory funds. The
statutory credit is continuous within each existing Oregon tax regime. Its
loss adds at most nine cents of current state liability per additional
dollar. The rate gate reserves those nine cents before the cent search.
The Oregon taxable-income chart, exemption and federal subtraction
boundaries still check both sides of every tax jump.

Run the separate decimal cent sweeps with the following command.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_ira_credit_funding
```

The fixtures verify both filings immediately below and above both phaseout
boundaries. They also check two rounded Oregon chart transitions, a
fractional account endpoint, the actual owner and year-end age, the statutory
sunset, and the cap at current Oregon liability. In the 2028 upward
tax-jump case, Oregon liability after credit is $250.25 at a $2,000 draw
and $250.999975 at $2,000.01. The smaller draw can fund the plan or give
the best remaining shortfall even though a larger draw is available.

Worksheet and native verification for the credit-aware cash path remain
separate. The guarded worksheet continues to withhold cases that may need
the credit.
