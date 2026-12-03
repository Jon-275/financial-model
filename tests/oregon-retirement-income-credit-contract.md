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

### Mac Excel checks for automatic combined funding

Mac Excel 16.115.26112215 recalculated, saved and reopened seven fictional cases on November 30, 2026. The independent calculation matched both directions of the Oregon chart jump and the first funded and earliest best-shortfall draws. It also matched the exact fractional withdrawal at the 2028 Marketplace cutoff and confirmed the near-zero cash case is withheld. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| joint-chart-funded | `ab9868bf7fcf4d9e59132e855ec268f556bc5e1fd9256c3406540d57cc0e78d3` | `6802e544a531189d29d506dc18c9d0f229876838c27f9d292da9afd29f8617f2` |
| joint-chart-shortfall | `2b840be46519ae72a623b33a4cf9d383a94b0337b5bcb01a18ca05bace489f80` | `6b3aa60c09ca70da8b4fcd016f63939c69d1f1f481ff85a34764760415d79417` |
| joint-chart-drop-funds | `3e20424e6530f4610247eada446b59b4d8775ac7c3e75fb3652eb11fe103b42e` | `30d7c6133c2dca670faa574b8a41e84615eec042672ee25ba2135614d69cf776` |
| joint-fractional-cutoff | `d39fdd7748f64d0e0a65098d27ad6a8e532e2fa7881df47187bc3de3a045fc70` | `e981ccd1c82571d6ed3620e835dfdb16d4475b59723520e1c941bbeeb6803132` |
| joint-fractional-shortfall | `07cc88f33b9f370e9809e20f9c5187f6ef0b39ce550fb98d28ab0eb3ec290c16` | `3c9c06027941499e4ee6fce2a75e80c1b91662f9be3dcd498677e98c5bb9b9d8` |
| single-cutoff-funded | `aa6a425001daab78b23e735372e18e6e44474c730266278036ff64905318a15f` | `507bb9f2401638d96249cc4f6f0169e8d006165998b38053006638533a851eab` |
| uncertain-sign | `ec36668172184c2f2690ef5db32f88f8e5042d6a2340f2ad96b8fe3d3e5da606` | `6bd4dbdaf972139a13e57501ca4d9f36472ed1c1120bb64c2ede50b473c38ba0` |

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
The witness carries values representable in that input domain. Enter the carried amounts in the next year’s workbook.

### Mac Excel annual settlement checks

Mac Excel 16.115.26112215 recalculated, saved and reopened four fictional cases on November 30, 2026. The independent replay matched the 2027 closing obligations and the 2028 opening facts, tax-first payment, the fractional brokerage basis, and the inaccessible IRA balance. An opening IRA amount above the owned balance withheld all settlement values. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| 2027-spending-carry | `4062acffa2e0ad1259534e3cfc915a9ec42a0bdc1edca50bca8529a44926518a` | `49b960703d5b073aab4b1f467b8255ff2bbc15793b4d05a07405c4cd140baa31` |
| 2028-opening-rollover | `1afc1c64829d9aed412c33e98d464a5ed1722834ac5ef3db114d232f5a58e169` | `2ec6e649dbc9c6d6d5e28b17b2a57a920009502f29c346d3eee3d0f748975af6` |
| 2028-tax-limited | `59e61bc214791d50dea721a592e8271cb9a579289eb2d9c7d44e5a2be34747ba` | `6780950dcf4606010707da6b8dab2887ac7629dda9fc9b93b76328706faaeb9e` |
| opening-ira-refusal | `caed381b2191b21f6de963b3820b8f5dbc06db2db5ab09ede95bee27ab0f7fa9` | `7e3293a2db7ef98fdc5f826bb2163586bb447b494e9b4693b28349b77e52e8a8` |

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
uncertainty in that fractional balance. When 2027 income proves that both
income tax and Marketplace credit are zero, the ledger can reconstruct the
closing brokerage from its exact cash inputs. The next year can then price
whole-cent endpoints and cutoff crossings directly. Invalid years and
unproved comparisons withhold the affected settlement and its carry.

### Mac Excel checks for linked settlements

Mac Excel 16.115.26112215 recalculated, saved and reopened five fictional workbooks on November 30, 2026. The independent replay matched the brokerage deposit, the Joint unpaid tax, and the exact cash carried into the next year near a Marketplace cutoff. Excel withheld 2028 if 2027 had not settled or the opening carry was too close to a funding boundary. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| single-brokerage | `98a6d480551624ef24724ad6b04e5833fd84e3815a4eb084b57189cd9eeefddb` | `f995bc51b6bcbaf61139b3cac4c1351623feb5f965188f3aa6ca23d382da9875` |
| joint-arrears | `b4739963c8cec857c5b4feeb850bb5f7becf0e0ba71372b5c712013b19534051` | `61865a51c6160b211128d198ea8f9938a5c5a435ecd298259515f421946bb079` |
| single-cutoff | `7eb97d701e2d897fecd12a0bf969cdbd393bbef5da8de557e977606c20f30d88` | `94589304237c62267b666d9b7a89cb0f3701603aad2ce793b851bc0baf0e404c` |
| invalid-prior | `59c59be660562aaca591224c27c77890ab5daa74794136f258da31d3ae9c65a8` | `fdc479554d50c3408bf5765121435840687baa0adedb1c88a25d6ff9f335cd62` |
| ambiguous-cutoff | `6ef5eb2441979b7df6a5e4088791a2befe2a7b51a48aec6c7365cc46c714c2ba` | `8141227a95eb7b4a20d3e0520c8c2ea550263e349003840fa318c7f7d9661189` |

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
when that field is blank. Enter one-time expenses in opening-year dollars.
The model adjusts each amount for general inflation in the year you select.
The adapter requires exact amounts in the destination's
four-decimal input domain. The 2028 opening facts come from the prior year's
settlement. The adapter keeps those formulas in place.

### Verify a live retirement-spending change

Let `d` be the selected whole-dollar change from confirmed retirement
spending and `n` be 10,000 plus inflation in basis points. Add `d * n`
to the verified 2027 expense units. For 2028, divide `n * n` by 10,000
into a quotient and remainder. Add `d` times the quotient plus `d`
times the remainder divided by 10,000 to the confirmed 2028 units.
One unit is $0.0001. The products remain below Excel's exact integer
limit. A fractional 2028 remainder or an out-of-range expense withholds
both years before the original funding proof runs.
