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

The worksheet withholds Oregon funding and risk results. A funding search
must establish the Oregon taxable-income chart crossing in every reachable
Marketplace regime before it can publish a selected withdrawal. That search
will also need exact transition handling when the index or account balances
carry more precision than this candidate sheet allows.

### Mac Excel check for the combined quote

Mac Excel 16.115.26112215 recalculated, saved and reopened six fictional workbooks on November 30, 2026. The independent calculation matched five quotes and confirmed that missing coverage withholds all results. The Joint 2028 fractional-income case kept its $3,044.7568864 Marketplace credit at $87,624.688 of income. The simultaneous-credit Joint case matched $10,666.8139610743 for Marketplace and $1,126.75 for the Oregon IRA credit. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| single-2027-cutoff | `beccacdca19de09690d93976cef71414b7b410eaeeb793914285a90154804f7d` | `1a1b1f083597bbc1463b6cfe28b3336c57e6d8e6a780263d7cc11d3d9cdbfa06` |
| joint-2027-cutoff | `988bacfb574cf7bff53b4fd693c09a9e8f753b040f6622541a9079c4041faa6d` | `4f4e185ae3054fdeef537ef2642b19c403fbae7cff42a2b0fa7f6c9ea5e5a5e0` |
| single-2028-cutoff | `81e17b28d72b318b25b6f16b6236378df7463b1d7d5f72da574e38feea2f7bb7` | `d22c2aa53c76d2ef836c865891f8e3d5473253b594f0e1338d431d39fe0ba138` |
| joint-2028-fractional | `f683fd1d5cd0c460b88a127e776883529fe0ab99517cc37b0657014f3a9ad0f5` | `ecc15652588d08fb9061cd090efd9ff556e977198bbe711185990665a6cadcbe` |
| joint-both-credits | `837ec2fca6b302ea0ccf9ea28e2966b6ad879df14c5c1e0e53cbbe35e26669e3` | `424b2717507d0a7393da83ec059f659a0edf7bdaa421cfa9f1fbb9c8c286cf82` |
| joint-missing-coverage | `bd83093701f544e59b9607742633bc890d6f7ca1b02c42b544b3149c636f47ad` | `38b107d8efe6b036ee5744a88bec1b0515c9ef405baba50d893eadfc9c159104` |
