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
tax. Its scope covers at-cost brokerage cash. It refuses Social Security
and Tier 1 benefits, other pension types, HSA or Roth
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

## Verify both credits in the same annual quote

Pass `marketplace_coverage` to opt into the dated combined reference. Supply
confirmed full-year eligibility for the covered adults and matching actual
eligible premiums and benchmark premiums. Include incurred premiums in
required spending. For 2028 only, also supply
`first_year_inflation`. The 2028 forecast applies that inflation to the
published guideline from the preceding coverage year and carries forward
the published 2027 contribution table. The inputs must agree with the
tax year, filing status, and covered adults. [IRS Rev. Proc. 2026-26](https://www.irs.gov/pub/irs-drop/rp-26-26.pdf)
· [2026 HHS poverty guidelines](https://www.federalregister.gov/d/2026-00755)

For each draw the reference prices the Marketplace credit first. That
amount enters cash and reduces the federal liability eligible for Oregon's
federal tax subtraction. The retirement-income credit then reduces the
remaining current Oregon tax up to that liability. The upper Marketplace
cutoff is inclusive. The reference calculates eligibility and the income
band from decimal income, drawing amounts and poverty guidelines before
converting the tax quote to the reference engine's numeric representation.
[Oregon DOR federal tax subtraction worksheet](https://www.oregon.gov/obtp/Documents/2025%20OR%2017.pdf#page=71)

The verified federal ordinary and AMT slope plus the Marketplace contribution
slope and maximum retirement-credit loss must stay at or below 0.89. At
the highest Oregon rate of 0.099, each additional cash dollar still increases
margin by at least 0.011 between jumps. The search checks both sides of the
Marketplace cutoffs and the Oregon chart, exemption and subtraction jumps.
It also checks actual account endpoints with fractional cents. The two
retirement-income phaseout limits are continuous under the guarded facts.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_combined_credit_funding
```

The combined reference qualifies annual Single and Joint quotes only. It
leaves all existing worksheets, native batches and public artifacts intact.

The macro-free candidate worksheet qualifies a supplied withdrawal. It
converts ordinary income, withdrawals and the projected poverty guideline to
integers in $0.0001 units before applying the Marketplace income cutoffs.
For the upper limit, income must be at or below four times the guideline.
For band transitions, income multiplied by 100 is compared with the
guideline multiplied by each integer percentage. The maximum supported
income of $10 million puts those comparisons below the exact binary64
integer limit. Tax calculations after band selection use the unrounded
worksheet estimates and the dated federal and Oregon schedules.

The separate annual funding worksheet certifies the two lower Oregon chart
crossings by comparing the taxable thresholds plus the state deduction
against the lowest federal deduction and AMT exemption. Federal tax is zero
through those crossings. At higher income it rises at less than the rate of
income, so even the loss of the entire Marketplace credit cannot take state
taxable income back below either already-crossed threshold. The upper chart
crossing lies above the inclusive Marketplace range and can be found by
bisection. The workbook checks these inequalities before searching.

The search compares the cents on both sides of the Oregon charts, exemption
and federal subtraction thresholds, and the Marketplace contribution and
eligibility boundaries. It checks the exact account endpoints separately.
Cash increases between jumps because federal, Oregon and lost credits together
consume less than a dollar of each additional draw. The ordinary and AMT
bound is 0.42. The Marketplace contribution, Oregon retirement-credit loss
and Oregon income tax add at most 0.1958, 0.09 and 0.099 per dollar. Thus one
additional cent improves cash by at least $0.001952 between jumps. A margin or an uncapped
upper-chart comparison within $0.00001 of its boundary is withheld unless
the applicable integer comparison settles it. The worksheet also withholds
distinct draws whose best shortfall cannot be ordered within the quote
precision. The Oregon full plan, trial and native runner remain separate.

## Settle a certified Oregon year

The annual settlement pays combined current and carried tax first, followed
by older unpaid expenses and current expenses. Eligible premium payments
belong in current expenses. The Marketplace credit enters cash once and the
Oregon retirement-income credit reduces state tax once. Residual cash is
deposited into the at-cost brokerage account. Closing basis equals the
remaining opening basis plus that deposit, and closing IRA includes any
balance that was unavailable to withdraw. The worksheet reconciles unpaid
amounts and residual cash with the certified funding margin.

The 2027 view uses the published federal figures and Marketplace rules and
the Oregon nominal estimate based on the February 2026 Legislative Revenue
Office schedule. The 2028 view projects federal thresholds using the entered
inflation, carries forward the 2027 contribution rates and uses the indexed
Oregon schedule with a CPI-U assumption of 330.
[IRS federal amounts](https://www.irs.gov/pub/irs-drop/rp-26-35.pdf)
· [IRS contribution rates](https://www.irs.gov/pub/irs-drop/rp-26-26.pdf)
· [HHS guideline](https://www.federalregister.gov/d/2026-00755)
· [Oregon Legislative Revenue Office](https://www.oregonlegislature.gov/lro/Documents/Basic%20Facts%202026.pdf#page=21)

Closing amounts retain the calculation's precision. The next year's
input form still requires literal amounts with up to four decimal places.
The witness carries values representable in that input domain. The preview
does not automate transfers between years.

## Link the two dated settlements

The separate two-year mode links the prior closing unpaid tax, unpaid
expenses, brokerage basis, and full IRA balance into the next opening.
The second year consumes unrounded cash balances and obligations. The
opening IRA uses exact $0.0001 units from the first year's certified
draw. The next IRA access limit is capped at that opening holding. The
2028 tax quote uses the selected income from the same funding calculation.

When the first year has an unrounded brokerage deposit, the second year
checks that the corresponding account endpoints and reachable tax cuts
are comfortably away from whole-cent request ranks. This protects the
first funded cent, the best shortfall and the inclusive ACA cutoff against
uncertainty in that fractional balance. A known exact-account endpoint is
still quoted independently. Invalid years and unproved comparisons withhold
the affected settlement and its carry.

## Admit a shared ordered workbook

The combined intake reads the selected physical **Plan Inputs** and **State
Details** cells from its versioned macro-free workbook. It verifies the
field links and dates, the federal and Oregon schedules, owner and ages,
and the selected investment assumptions. Its two years cover already-retired
households before Medicare. The tax confirmation covers full-year Oregon
residency and standard deductions in both years. The path excludes payroll, Social Security, loss carryover,
conversions, HSA or Roth. Both years need a confirmed Marketplace adult.
Gross healthcare includes enrolled premiums and out-of-pocket amounts.
Only confirmed members contribute to the credit and determine the benchmark.

Recurring ordinary cash and retirement spending follow general inflation.
Healthcare follows its separate inflation field or uses general inflation
when that field is blank. Dated one-time expenses enter their own year in
nominal dollars. The adapter requires exact amounts in the destination's
four-decimal input domain. The 2028 opening facts come from the prior year's
settlement. The adapter keeps those formulas in place.
