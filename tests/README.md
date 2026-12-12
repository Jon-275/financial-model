# Workbook checks for maintainers

Use this guide to build, test and release the workbook. For household inputs, follow the [first-use guide](../docs/getting-started.md).

## Set up a working copy

Run commands from the repository root with **Python 3.11 or later**. Install the dependencies and enable the privacy hook once per clone.

Use your GitHub noreply address for commits and merges. Keep personal workbooks outside the repo or in its ignored `private/` folder.

```sh
python3 -m pip install -r tools/requirements.txt
git config --local core.hooksPath .githooks
```

## Check documentation changes

A pull request that only adds or edits the tested Markdown guides and
development notes runs the documentation tests under the required
`Workbook checks` result. Local links, glossary terms, and the workbook
example are checked. Workbook code, tests, workflows, release files, and
other changes run all 24 workbook jobs on the verified test merge.
A pull request into an `integration/<version>` branch runs only the four
core jobs: the current workbook builds, workbook structure and reports, the
published workbook calculations, and the active six-state workbook. Their result is named
`Integration workbook checks`, so a pull request retargeted to `main` has
no passing `Workbook checks` until a new run. The pull request that
merges the integration branch into `main` runs all 24.
A checkout that fails to match the GitHub event fails the required
result before any of the full workbook jobs start.

The shared-state baseline test compares the released California, Florida,
Texas, Kansas, Oregon and Missouri annual figures with the baseline in
`tests/golden/shared_state_v170/`. It rebuilds the release source (the plain
six-state engine),
recalculates scenario slot 3 for each state and filing profile in Calc,
and names every cell that moved by more than the greater of $0.0000001
and 8 units in the last place. The baseline is a regression check, not
proof that the figures are right. To record a case again, delete its file
and update `MANIFEST` in `tests/test_shared_state_baseline.py` in the same
reviewed change, then run
`PYTHONPATH=tools:tests python3 tests/shared_state_baseline.py --write --commit <sha>`;
an existing file is never overwritten. The cases recalculate one at a time,
since several Calc processes exhaust a hosted runner's memory; set
`SHARED_STATE_BASELINE_WORKERS` to run more at once on a larger machine.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_docs_and_glossary test_workbook_ci_scope
```

## Audit the released workbook

Use the read-only audit for the published v1.6.0 workbook with the Texas Single example. It checks the workbook and VBA fingerprints, verifies that all saved trials are current, recomputes the three fixed-path ranks, and checks paired spending cuts against the saved paths.

```sh
PYTHONPATH=tools:tests python3 tests/audit_released_workbook.py workbook/retirement-model.xlsm
```

The JSON includes checks performed on the workbook and a separate reference to the recorded Mac comparison. The command does not open Excel, change the workbook, or replay the archived financial calculations. It returns exit code 1 for a failed audit and 2 for a registered workbook outside this audit's scope. To audit a v1.6.0 copy after another release becomes active, pass the path to the original published file.

## Check the shared editor before desktop qualification

```sh
PYTHONPATH=tools:tests python3 tests/shared_state_editable_layout.py path/to/candidate.xlsm
```

The check verifies the state and filing dropdowns in all three slots and traces both calculations to the same active scenario. It rejects the prepared Missouri worksheet banks. The v1.6.0 workbook is the negative control. Use the [shared calculation design](../docs/development/shared-state-calculation-design.md#verification-criteria) for the remaining financial and native checks.

## Build the workbook

Rebuild after changing the source or template. The builder uses the fictional `workbook/build-template.xlsx` and LibreOffice Calc. Put `soffice` on your path or set `SOFFICE_BIN` to its executable.

```sh
mkdir -p scratch
build_dir=$(mktemp -d scratch/build.XXXXXXXX)
bash tools/build_model.sh --ordered-state-catalog-candidate workbook/build-template.xlsx "$build_dir/retirement-model.xlsm"
```

The ordered state catalog build produces an audited Texas Single example with 1,000 paired paths. The other two examples are California Joint. Use the release candidate to compare all six state and filing combinations in Calc. The `--ordered-inputs-candidate` mode builds the CA/FL v1.4.0 layout, and `--state-filing-candidate` builds the v1.3.0 layout.

```sh
PYTHONPATH=tools python3 tests/state_filing_preview_acceptance.py "$build_dir/retirement-model.xlsm" --runtime
```

## Check Missouri brokerage inputs

Build the private intake workbook with the shared editor.

```sh
workbook_dir=$(mktemp -d)
python3 tools/model_plan.py --test-shared-missouri-brokerage-intake workbook/build-template.xlsx "$workbook_dir/plan.json"
python3 tools/author_model.py "$workbook_dir/plan.json" "$workbook_dir/draft.xlsx"
python3 tools/package_model.py workbook/build-template.xlsx "$workbook_dir/plan.json" "$workbook_dir/draft.xlsx" "$workbook_dir/intake.xlsx"
```

On Plan Inputs, select MO and Single or Joint in any scenario. Enter the owner brokerage values and cost bases on State Details in the same scenario column. Save the workbook and run `python3 tools/missouri_brokerage_intake.py "$workbook_dir/intake.xlsx"`. The command checks the amounts against Plan Inputs and identifies the entry to correct. This preview holds the Missouri base projection and market risk until the shared model can price each owner's transactions.

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_owned_brokerage_annual` to exercise the next shared calculation step. A fictional federal-only, zero-liability Joint plan compares an exact account exhaustion point with the adjacent cents. It traces each owner's sale, cost basis, closing balance, and the household federal loss carry through the regular annual path and the same path with changed market returns. Missouri tax, owner-level Traditional withdrawals, and the workbook runner require separate verification.

The same check compares an 87-year ordinary and seeded market path to an independent exact balance calculation. It also checks both sides of an owner's final spendable cent after 43 years, including small signed returns. Repeating proportional cost basis and its effect on taxable gains still require separate proof before expanding coverage.

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_shared_missouri_owned_quote` for the private 2027 Missouri Single and Joint quote. It applies the forecast chart to confirmed ordinary income. Each brokerage sale recovers its cost basis, so the quoted tax stays fixed over the entire withdrawal range. The Joint case checks both adjacent cash cents and the second owner's sale. Both workbook views remain gated until the shared calculation also covers the required owner, gain and retirement cases.

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_signed_quote`
to check a single proposed 2027 sale for retired Missouri Single and Joint
filers under 65. The fixtures cover eligible long-term holdings, exact
owner basis, the two federal tax calculations, Missouri's gain exclusion,
and an unused Single loss. The tests price named candidates and exact
liquidation points.

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_signed_intervals`
to verify the exact selection step. The private checker covers each whole
cent and the actual fractional liquidation requests. It verifies the federal
and Missouri tax curves against the point quotes before using the common
withdrawal selector. An independent cent sweep covers the Missouri chart
jump. The checker returns the priced sale and cash margin.

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_signed_posting`
to verify one private 2027 posting. The check reprices the selected sale,
applies the market return to the retained securities, and credits any
surplus to the confirmed owner as separate year-end cash. It records the
remaining federal long-term loss and any cash shortfall.

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_signed_annual`
to verify the same private sale in the common annual cash ledger and
selected trial. Checks include both Joint owner orders, a falling market,
an exact Single liquidation, and refusal when the dated facts no longer
match. The editable workbook and installed market runner need separate
qualification for these sales.

The earlier Texas annual preview is a calculation workbook without a macro. Use it to reproduce the annual and live-trial comparison against the earlier CA/FL preview. Build both from the same fictional template.

```sh
for mode in state-filing-preview texas-annual-preview; do
  python3 tools/model_plan.py "--test-$mode" workbook/build-template.xlsx "$build_dir/$mode.json"
  python3 tools/author_model.py "$build_dir/$mode.json" "$build_dir/$mode-authored.xlsx"
  python3 tools/package_model.py workbook/build-template.xlsx "$build_dir/$mode.json" \
    "$build_dir/$mode-authored.xlsx" "$build_dir/$mode.xlsx"
done
PYTHONPATH=tools python3 tests/texas_annual_preview_acceptance.py \
  "$build_dir/texas-annual-preview.xlsx" "$build_dir/state-filing-preview.xlsx"
```

For the archived California v2 format, use `--california-candidate`. The tracked-workbook audit uses the approved package and saved risk checksums.

To build a Florida v4 candidate, follow the [state-policy build and comparison](../docs/development/model-contracts.md#florida-native-qualification). Use the full Florida fictional inputs for the release example.

## Verify dated Kansas annual settlement

Use `--test-kansas-dated-settlement` with `model_plan.py` for the macro-free workbook. It starts with opening balances in 2026 and two cash years. For 2027, it uses the published state amounts. For 2028, it holds the 2027 Kansas amounts and rates. Federal amounts continue to follow the workbook’s inflation assumptions.

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_dated_settlement.py'
```

Calc and Mac Excel matched the withdrawals, tax, closing balances and unpaid spending to the independent calculation for Single and Joint. The preview covers full-year residency, ordinary wages, cash retirement income and brokerage held at cost with no income. It keeps trial inspection and saved market results unavailable. Windows remains unverified. [Mac saves](../docs/development/state-expansion-plan.md#dated-kansas-annual-workbook-verification)

The Single example carried $16,967.31 of unpaid spending from 2027 into 2028. Its 2028 traditional withdrawal of $36,457.53 covered the carried amount and current bills. In the Joint example, the spouse reached 65 in 2028. The model applied the second age-based deduction, calculated $1,904.16 of Kansas tax, and drew $2,154.55 from the traditional account.

## Verify the Kansas full horizon

Build with `--test-kansas-full-horizon` to use a continuous plan with 2026 opening balances. The preview holds Kansas 2027 amounts and rates for all later years. **Projection** shows each cash year’s basis and its source year. The plan uses the existing required distribution rules for the owner of the traditional account. It keeps both filers within age 105 and withholds trial inspection and market runs.

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_full_horizon.py'
```

Calc and Mac Excel matched 43 Single and 37 Joint cash years to the independent calculation. The Joint fixture places the traditional account under the spouse. In that plan, required distributions start when the spouse reaches 73. The worksheets withheld results for a plan ending at 106. Windows remains unverified. [Mac saves](../docs/development/state-expansion-plan.md#dated-kansas-annual-workbook-verification)

## Verify Kansas live trials

Build the macro-free preview with `--test-kansas-live-trial`. Set market variation to `0` and turn off variable inflation on `Risk_Settings`. Enter `1` for expected returns, `2201` for 4% annual inflation, or `2204` for a horizon through age 105 in `Risk_Trials!B3`. Inspect `Trial_Projection` for the tax and source year and `Trial_Cash_Flow` for the settlement.

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_live_trial.py'
```

Calc and Mac Excel matched the base plan and the three admitted trials to the independent calculation. The preview withholds trials outside the supported selection, settings or brokerage facts. Saved market runs stay unavailable. Windows remains unverified.

## Verify the Kansas policy receipt

Use `--test-kansas-market-receipt` for the macro-free diagnostic. `Kansas_Market_Receipt` records the protected Kansas tax figures, selected residence, total and exempt pension amounts, and pension start and end ages. It records the spouse’s age for Joint plans. It also checks base and inspected trial years against the fiscal calendar through the longest eligible stress.

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_market_receipt.py'
```

The Calc test copies the current receipt into a disposable workbook. Edits to an inactive scenario or the unused spouse age on a Single plan leave the receipt current. Joint spouse age and each pension fact make it stale when changed. A copy missing the new household row is stale. Altering a protected tax figure invalidates the receipt and withholds annual and trial results. Saved market batches remain unavailable.

On November 30, 2026, Excel for Mac 16.115.26112215 saved and reopened three fictional copies from source `97daec109f7e5c52a0d8a5262fc62165190187f6`. The independent comparison checked annual and trial tax, required distributions and policy years through 2030. A separate Calc save matched each result. Windows remains unverified.

| Receipt | Source workbook SHA-256 | Mac save SHA-256 |
| --- | --- | --- |
| Matching | `c47a8076575a67ffd9a207bb86ccaa934aa7d95cf47d79bb70387a0779d5c2a1` | `e7934c9e2a391c5cb60833e096781e014a5487b080ac619e0dc848317a48792c` |
| Stale after active pension edit | `d33ef5c10d48194daf2b1387cf1da9701efd7c60212b69b86660fe53e37a86e4` | `ef904f4ab6cd8aa827f30049c267d9087c1f3522106c1e520a2c81f150623cc0` |
| Invalid after a tax figure edit | `c12ea2bd640a493fec347c151e6fd70ef8ab8b04441675c90806969698a9fa68` | `593f6bd2f71e4933c473aa76974847510d8404de6802897a23e47c32bbdbc0c6` |

## Verify Kansas market stresses

Build with `--test-kansas-standard-stresses` for the macro-free preview. Choose a paired trial or a standard stress in **Risk_Trials**. The taxable brokerage stays at cost in every scenario. Traditional, Roth and HSA returns use the regular market assumptions. Keep **Vary annual inflation?** at `0` for paired paths. Named inflation stresses still use 4% or 5%.

```sh
KANSAS_STRESS_MATRIX=all PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_standard_stresses.py'
```

The comparison checks the 33 standard stresses, paired paths and the Kansas fiscal-year receipt against independent market and tax calculations. Omit `KANSAS_STRESS_MATRIX=all` for the representative checks used by CI. Calc matched 131 active cash years across all 33 standard stresses, one paired path and an additional Joint case. Five invalid setups withheld their trials. Saved batches remain unavailable in the preview. Windows remains unverified.

On November 30, 2026, Excel for Mac 16.115.26112215 recalculated, saved and reopened five full-size fictional copies from `b4e28a2767403b0ebcf46e0a2b751757e22b2d7a`. The independent comparison verified the 3-year seeded market draw, 3-year flexible equity stress, 10-year Joint stress through age 105, 3-year medical-reserve stress and refusal of variable inflation. Both Excel and Calc kept saved batches disabled.

| Fictional copy | Source workbook SHA-256 | Mac save SHA-256 |
| --- | --- | --- |
| Seeded market draw | `df37a9fbfc7ef88d92290f0c5a48b1fc3644ef307772395c6d9a7f30674e3990` | `e45c5a2e71ce01672307fbfb78f432708646a775675b78f0e11b6bce54b10cac` |
| Flexible equity stress | `0ae66806291ce739b2c9b7c01f113c803b3334d49f116da4349a9ececb0a28dc` | `3dd42b0c058cad9719b6607ca07710291a172caebb580f1801685796855c2da2` |
| Joint combined stress | `cb38c18c14dd71a3c3f8c72eb9c1b3b08b2e32f83bda86289f15e31db781b3c3` | `db8b49b70b9329ce70759c68cd66087e9fc7b1f9ada1c61d1dfd8ad08163e8f9` |
| Medical reserve stress | `5ffd2aeb4976a67ba6f056c9aa171e724ea3fab4f9788c9d5ac80f58ba2e516b` | `bdedb345e60f53baa2ea1bc1b068ff8e981fa75d38bd03d66a995e9885a2289d` |
| Variable inflation withheld | `a3da6247cbe1090d40569e3eb7f5d71c2f62795879166c26864d0efb8f17eb33` | `4d0aff2c5ba595ad89cf6cd3758d0a70391bc0aa6845f0282dd45af724764fb8` |

## Verify Kansas variable inflation

Build with `--test-kansas-variable-cpi` to inspect paired returns and annual inflation in a macro-free workbook. Set **Vary annual inflation?** to `1` on **Risk_Settings**, then choose a paired trial. Each tax year uses the previous year’s index multiplied by one plus that year’s inflation rate. The federal table starts from the path’s first annual rate. After 2027, Kansas holds its published amounts and rates in nominal dollars.

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_variable_cpi.py'
```

Calc matched 19 active cash years across variable Single and Joint paths, an ordinary fixed-inflation pair, and a named fixed stress through age 105. Changing a linked index without changing the annual rate withholds the affected settlement and invalidates the trial receipt. The preview keeps saved market batches unavailable. Windows remains unverified.

## Verify Kansas retirement benefits

Build with `--test-kansas-social-security` for the macro-free preview. Enter the annual retirement benefit before Medicare premiums or tax withholding and the primary person’s age in the first full benefit year. The model admits a new claim at ages 62–70 after retirement and after opening. Joint uses one combined benefit and one start year, when both filers are at least 62. [Social Security Administration retirement guidance](https://www.ssa.gov/retirement/plan-for-retirement)

The cash plan receives the whole modeled benefit after the start age. Federal inclusion uses that year’s income and withdrawals. Kansas subtracts the part included in federal adjusted gross income. The preview uses the existing published 2027 Kansas tax figures and nominal forecast for later years. [IRS Publication 915, Worksheet 1](https://www.irs.gov/publications/p915) · [Kansas Schedule S, line A10](https://www.ksrevenue.gov/incomebook25.html) · [Kansas 2024 Senate Bill 1, section 18](https://kslegislature.gov/li_2024s/b2023_24/measures/documents/sb1_enrolled.pdf)

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_social_security.py'
```

Calc matched 24 cash years across the annual plans and paired trials for Single and Joint. Both variable trial cases include traditional withdrawals after the benefit begins. The check also covers a fixed-inflation case with benefits below the federal inclusion threshold and rejected claim ages. The preview keeps saved market batches unavailable. Windows remains unverified.

### Kansas Social Security Mac checks

Mac Excel 16.115.26112215 recalculated, saved and reopened four fictional cases on November 30, 2026. The independent comparison matched annual and trial cash and confirmed that Kansas excludes federally taxable Social Security. An under-age Joint claim withheld the base and trial. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single with taxable benefits and traditional withdrawals | `39cdd2cc528b88df76efd2dc6c655e37700a077fbfacf8e5417fafea0b5c4065` | `ff0cc562935535093e1e390ecd7d9f5b7ebaf16dae69b5a5a82b3eea2a031064` |
| Joint with taxable benefits and flexible spending | `d3e4a92ef31f99a6a564d9315653d15566c65dc959a6f816e4fbe3ece1c4e3c6` | `60cef8bb72960222e1507f0b5763eba7b7c4034c5ff9b28adfd7ee93a7ef28a7` |
| Single with cash benefits below federal thresholds | `5a5c7c4896d06c899561507e7d7c62108f953bda2c18fdee15285ce40fad46fd` | `14d04111ea392d343c1c2d6f5e617d8b1d4b7fc9f3842de2ad486a1ccb71de5b` |
| Joint younger than the supported claim age, results withheld | `ba3d7cd96b4057c93e9e43fec6f83534874bf7088921e073b80c5cf61f4dab3c` | `ea856374465763985afb3a6aa6377a9e21cacfc1b32df31db37d5a3d49e09446` |

## Verify Kansas brokerage income

Build with `--test-kansas-positive-brokerage` and open the macro-free workbook. In **Inputs**, confirm the brokerage tax facts for the selected scenario. The preview uses one federal and Kansas basis. It covers long-term sales, fully taxable interest and qualified dividends. Kansas starts from federal adjusted gross income and applies the modeled Kansas pension subtraction. [Kansas K-40](https://www.ksrevenue.gov/pdf/k-4025.pdf#page=2) · [Kansas Schedule S](https://www.ksrevenue.gov/incomebook25.html)

The plan allocates the existing portfolio basis in proportion to each sale. Use this approximation for eligible long-term holdings. Check tax lots against brokerage records when filing. The preview adds reinvested yields on the retained portfolio and new deposits to basis. Each active phase uses at-par cash with no yields, or a net return above the two reinvested yields. The plan withholds cases with an opening loss or unconfirmed tax facts. Kansas uses published 2027 figures and holds them constant for later years. The preview supports the annual projection and keeps trial inspection and saved batches unavailable. [IRS Publication 550](https://www.irs.gov/publications/p550) · [IRS Publication 551](https://www.irs.gov/publications/p551)

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_positive_brokerage.py'
```

### Kansas brokerage Mac checks

Mac Excel 16.115.26112215 recalculated, saved and reopened four fictional cases on November 30, 2026. The independent annual calculations matched eight active Kansas cash years. The opening-loss and pasted classification cases withheld annual outputs. The separate native runner still uses its narrower supported brokerage scope. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single brokerage sales, yields and closing basis | `37fd2037beca8f3dbd2d255890dc1546e5843f58220b4a06963bdc3839efca02` | `137cbaf3ebff374a22d5879a1ef2de9f6fb0956157ea8ae2756b989ca7e72659` |
| Joint brokerage contribution, reinvested yields and closing basis | `c3e2abdd4cfa33e7f1409b7a55bf3dc3e2b1d9605f5c7a8ea03f0d81c33853f7` | `c8d2f2601c5fe788f8e161cc9c3c8493e059989c20259b6e8827b63eb6ffab8a` |
| Opening position with a loss, annual calculation withheld | `e71df04595bea1690bce96cff6d54e8a3d27df49051e16acaede44a19142c099` | `cadd55b67ebcce95b00653ae23ab3807be1f5455a08ca63da867f70f246d81ff` |
| Pasted classification formula, annual calculation withheld | `fe9b0c971ccef4c567c0da0b32fbd767cb2d6e1ecf965efe6171d997737d3e55` | `379625f47e9207ca9eea98ccf5d57f70d1eac22fcb16b377c528f7512a1490b0` |

## Verify Kansas brokerage losses and carryover

Build with `--test-kansas-signed-brokerage` for the separate annual preview. Confirm long-term brokerage sales and losses, taxable yields, and matching federal and Kansas basis and loss history. Enter the unused long-term loss from the previous return in the federal carryover input. Use zero if there is no carryover and keep the California carryover at zero. The preview uses proportional portfolio basis and assumes no wash sales, short-term lots, or separate Kansas adjustments for these investments. [K.S.A. 79-32,117 as amended by 2026 SB 300, section 2](https://www.sos.ks.gov/publications/sessionlaws/2026/Chapter-154-SB-300.html) · [Kansas Schedule S](https://www.ksrevenue.gov/pdf/schs25.pdf)

The worksheet preserves adjusted basis through price changes. Only a sale releases basis and records a gain or loss. It uses the federal Schedule D deduction and carryover in each tax year. Kansas starts with that year’s federal adjusted gross income. A prior-year loss can offset a later gain, and an unused amount carries forward. The preview requires a net return above −100% so it can distinguish a priced holding from a worthless security. Trial inspection and saved batches are unavailable in this preview. [IRS Schedule D instructions and carryover worksheet](https://www.irs.gov/instructions/i1040sd) · [IRS Publication 550](https://www.irs.gov/publications/p550)

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_signed_brokerage.py'
```

Calc matched 12 cash years. The Single case realized a $4,421.58 loss in 2027 and carried $2,671.58 into 2028. The Joint case used $818 of its 2027 loss for federal carryover purposes. Its 2029 gain used the remaining $1,957.98 carry. In a separate case, the 2027 balance fell below basis without a sale and created no tax loss. A broken carryover stopped the later settlements and made the report ask for a funding check.

### Kansas brokerage loss Mac checks

Mac Excel 16.115.26112215 recalculated, saved and reopened three fictional workbooks on November 30, 2026. The independent calculation matched each of the six settled years. Excel withheld the case with different state and federal basis. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single with loss carryover used in 2028 | `9ae7a26bbf712a4ba1692402e6dcc1865f8e644b9ebfe63edebaf4534b0f527f` | `bccb1d1e7857765ef03b6df0824519f2488ff300ffecc5f64f8bb37a4eaec9ea` |
| Joint with loss carryover used through 2029 | `d8d8df46654ffb1dd197482fadacad715a7139715351a9a300dacc6ca4737f8e` | `3458d0ee49b74b8394cda83f31e297c22fd67c5fdbc7f44e3cd496ec19b10335` |
| Different Kansas and federal basis, results withheld | `6e08e6a492caf512b0f418c1fe9febe5a2aafbb803fc3b5120fbfeccbb82b716` | `4a148be65aa81e20bbda84836f5599af351826787992d452f2543a3e432a1fc1` |

## Verify Kansas invested brokerage trial inspection

Build the macro-free workbook with `--test-kansas-invested-live-trial`. Confirm the brokerage tax facts in **Inputs**. On **Risk_Trials**, choose a seeded fixed-spending trial from 1 to the paired path count. Add 1,000 to inspect its flexible-spending pair. The pair shares market returns and uses the inflation setting on **Risk_Settings**. Check row 7 for the settlement and open **Trial_Projection** to see the signed gain or loss and remaining federal carry.

The trial matches opening values and each year’s loss carry to the funding settlement. Returns and fiscal dates must qualify for every active year. A failed year stops that settlement and later ones. The trial summary withholds its results until the entire selected path passes. This standalone preview covers seeded pairs with fixed or variable inflation. Standard stresses and saved batches use separate qualification.

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_invested_live_trial.py'
```

Calc matched nine trial years and the companion base plans. The seeded brokerage fell 10.57% in 2027 and recovered 42.80% in 2028. The Single trial realized a $5,082.18 gain in 2029 and used losses from earlier years. A mismatched opening basis, wrong market date, invalid return, altered price index or stale carry withheld the affected trial results.

### Mac Excel for invested Kansas trial inspection

Mac Excel 16.115.26112215 recalculated, saved and reopened three fictional workbooks on November 30, 2026. The independent reference verified six cash years for both pairs across fixed and flexible spending. An altered numeric carry withheld the following settlements and the trial summary. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| single-variable | `19f5efea0b03eeb34144dbe74757878110546b19f3ba9c543c485a85eeb38369` | `b548db8ed0fe92e0f965a0c5b3314d06b57d839ed313c0072bf0756b2765f996` |
| joint-flexible | `9fcbfd92e7065907a567d3563a90c2dfd0cd24e7c985744be1f5d71c60429d23` | `e4cd309f42c51e967e2090845030e700cac77f840f8fa31b71f51be95054aed4` |
| bad-carry | `55e105a138ab525c32c7dd8b5365b4a86721dd34b4b748ae400e31c2ed3c7518` | `17db98b44ef7b8088767b883907e79e39def8595ce8b3dfb074485fdca0a64ef` |

## Verify Kansas invested brokerage stresses

Build the macro-free workbook with `--test-kansas-invested-stresses`. Confirm the brokerage tax facts on **Inputs**. On **Risk_Trials**, select an early-loss pair or named stress. Codes 2001–2013 keep fixed spending. Codes 2101–2113 use the same returns and allow spending cuts. Codes 2201–2207 cover inflation, longevity, a combined stress and two medical spending floors. The seeded pairs still use the inflation setting from **Risk_Settings**. Named stresses use their own fixed inflation assumption.

The trial keeps the same signed basis, loss carry and owner-specific withdrawal rules as the base plan. Review the selected year, tax, brokerage, carry and spending cut on **Trial_Projection**. The summary requires a complete path, including any extension through age 105. A taxable brokerage return of −100% requires separate worthless-security treatment and withholds the trial. This preview supports inspection of one path at a time. Saved market batches require separate qualification.

```sh
KANSAS_INVESTED_STRESS_MATRIX=all PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_invested_stresses.py'
```

Omit `KANSAS_INVESTED_STRESS_MATRIX=all` to use the representative CI cases.

Calc matched 230 cash years across all 33 stresses for each household profile. The checks cover the account owner’s required distributions, loss carry, price index, spending cuts and medical costs. The separate Single longevity case matched 41 cash years through age 105, including the first Medicare surcharge from the two-year income lookback. A −100% brokerage return, an unsupported spouse age at the extended horizon and an unlisted stress each withheld the trial.

### Mac Excel checks for invested Kansas stresses

Mac Excel 16.115.26112215 recalculated, saved and reopened the five fictional cases on November 30, 2026. The independent reference confirmed the taxes, brokerage basis, signed losses and account-owner distributions in 60 cash years. The 41-year Single case also matched the first income-related Medicare surcharge through age 105. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| single-2001 | `69be8da11839059b1c825b782dcb0d18fbb0b39ff9e4eaeb8c30eaecdc1b86ad` | `8b4d8060e1047ba00a31bb0d808a259cfa61ca776bd24ecf787c7c5c0b170fd2` |
| single-2101 | `2f72bad4cfd714eb1fc71c4916e670bcca897e9ccdc36b9229ac1ecc29fd37c4` | `d591f05c0b5cf2162f1876a659b79013ce3ff2f99feaddf32421f5dd6417198f` |
| joint-2205 | `f67a777686d03f3d8d560aaa2e6f4995fd9660111fce2906ed552cce266f6865` | `4cf983778b5f33f3eeea07961c2eeec1ecdb134f037a5cf9c480fbc1c31567c1` |
| joint-2207 | `729c82d89b70731fb78b17d9ee93da89737abfe1c831b12b1c3b4233ea175a8e` | `0d63fc48a9ee847a2e62a00bc36326908bec635886272b34a4323c44151f789e` |
| single-full-horizon-2204 | `b94557bc4ab922d84aecd42e0702fa21262f53410af4e409c23f8bee6f88a042` | `288705466489a32b4ca9a600524c68b2c80a453cbcad6f534ddd9ab9e0788660` |

## Verify Kansas Social Security and invested brokerage together

Build the private annual workbook with `--test-kansas-invested-social-security`. In **Inputs**, confirm the brokerage tax facts and enter the full annual retirement benefit and claim age. This preview uses one start year for a Joint household. A claim starts after retirement at a whole age from 62 to 70. Both Joint filers must reach 62 by that first benefit year.

**Projection** shows the realized gain or loss, federal loss carryover, taxable benefit and Kansas income tax. A taxable sale can change how much of the benefit enters federal adjusted gross income. The Kansas calculation subtracts that included amount, while **Cash_Flow** uses the full benefit to pay bills. [IRS Publication 915, Worksheet 1](https://www.irs.gov/publications/p915) · [IRS Schedule D instructions](https://www.irs.gov/instructions/i1040sd) · [K.S.A. 79-32,117 as amended by 2026 SB 300, section 2](https://www.sos.ks.gov/publications/sessionlaws/2026/Chapter-154-SB-300.html)

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_invested_social_security.py'
PYTHONPATH=tools:tests python3 tests/test_risk_kansas_invested_social_security.py single /path/to/single.xlsx --stage /path/to/combined.xlsx
PYTHONPATH=tools:tests python3 tests/test_risk_kansas_invested_social_security.py single /path/to/single-save.xlsx
```

Use `joint` for the Joint fixture or `before-retirement` to check a withheld settlement. The fixtures are fictional. The checker follows each cash year from the loss through a later gain, then checks the federal inclusion, Kansas subtraction and annual cash against independent calculations. Trial inspection and saved markets use separate workbook qualification.

Calc matched eight cash years. At age 67, the Single sale moved provisional income from $20,016.43 to $26,391.88, putting $695.94 of the benefit into federal income. The Joint sale moved provisional income from $42,209.31 to $45,392.40 and brought the federally taxable benefit to $7,183.54. Kansas subtracted the full federal inclusion in both cases. Unsupported claim ages or mismatched federal and Kansas basis withheld the annual settlement.

Mac Excel 16.115.26112215 recalculated, saved and reopened the two profiles and the early-claim case on November 30, 2026. The independent reference matched eight cash years, including the federal benefit inclusion, Kansas subtraction, brokerage basis and signed loss carryover. Excel withheld settlement when benefits were scheduled before retirement. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| single | `e23688eeac338542d7e1ba9fb8a3dc6d9ef7161e26c17ecdccd8d68b9cfe8028` | `9308001c3af1bc42b47fd6deb7c1a3a6815349c106d8366a2c77d74b2b77bf71` |
| joint | `c55032404019022226f208a6b2a7af0520ce64c37e03a552594542c446c3cd2d` | `f96fe3429e89403132d2d998dd0ebe54f08f84ac928f93e37ecaebbe42738c7a` |
| before-retirement | `db18b76fc87ec5d713dcafe8cdb2b6d2ce586f8190bff3a814103e1cf13011e5` | `54af7c4cc71431cb0290f60d81dfb2a3e9a93f00aa396c8a0f2d246aec83921c` |

## Verify Kansas invested benefit trials

Build with `--test-kansas-invested-benefit-trials`. Confirm the brokerage tax facts, benefit amount and first full benefit age for the active household. On **Risk_Trials**, enter a seeded fixed or flexible pair or one of the 33 standard stresses. The early-loss codes are 2001–2013 for fixed spending and 2101–2113 for flexible spending. Codes 2201–2207 cover inflation, longer lives, combined shocks and medical spending. Row 7 shows the settlement status. **Trial_Projection** shows the selected brokerage sale, loss carry, federal benefit inclusion and Kansas state tax.

The selected path uses its own price index to start the benefit and retains the highest benefit price index reached since the claim. The worksheet checks that each trial keeps the admitted benefit and claim age and uses the preceding year's settled loss. An incorrect price, benefit or carry withholds that year and later results. This private workbook inspects one live path at a time.

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_invested_benefit_trials.py'
KANSAS_INVESTED_BENEFIT_STRESS_MATRIX=all PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_kansas_invested_benefit_trials.py'
PYTHONPATH=tools:tests python3 tests/test_risk_kansas_invested_benefit_trials.py joint-seeded /path/to/joint.xlsx --stage /path/to/authored.xlsx
PYTHONPATH=tools:tests python3 tests/test_risk_kansas_invested_benefit_trials.py joint-seeded /path/to/joint-save.xlsx
```

Calc matched all 33 standard stresses for both profiles and the separate seeded and long-horizon cases. It compared 586 trial cash years against the independent reference. At age 69 the Single longevity case applied a $1,267.93 Medicare surcharge using the age-67 return, then took its first required distribution at age 73. The combined Joint stress applied its first surcharge at primary age 71 and took the first required distribution from the spouse at age 73, when the primary filer was 75. Both paths retained benefits through age 105.

In the seeded Single case a $19,623.61 gain used $2,425.08 of carried loss, and $11,180.21 of the benefit entered federal income. In the seeded Joint case the corresponding amounts were $8,079.99, $679.10 and $11,890.64. Kansas subtracted the federal benefit inclusion in both cases. In the deflation case the gross benefit stayed at $13,833.38 after the price index fell. Eight cases withheld results for invalid selectors, age or claim facts, a worthless security, or a changed benefit link, index or loss carry.

In the first live preview, Mac Excel 16.115.26112215 saved and reopened both seeded profiles, the
deflation case and the altered benefit index on November 30, 2026. The
independent comparison matched the federal benefit inclusion, Kansas tax,
brokerage basis and loss carry. Excel withheld the affected trial year
when the benefit index did not match. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single seeded | `e3c57ac01a1ee15dd4f432a7966ad413500544e3aa8a0c8c19cb0848cbd753c2` | `dcc4d0b25651e07b60d93fe5252274821a4065a5016f7b04e0ba86f96522f3a8` |
| Joint seeded flexible | `215a5338b539b10034b82010d72cd62451d4829e21e95137387c0829da27bdd1` | `43a4e6a07d04c29dc97e7a258e35bd742a772fe602df3c0a745ab54210583256` |
| Single deflation | `3d0fb57a7a929e8bcec10f02397e46eb231530412968e51016461d38d4a11ed9` | `cf515eaccb8c1974e5cf1476c640e9bd9dad0f12886fc8b9c3a2d382ea7f2fcc` |
| Altered benefit index | `2b720dc05355b0e7a7d69580dbe8005e6380e9f35f2c94e01451b782688d5066` | `0bb675f723c3d5a10eb843224b8146e83ad6acce35fb7cac923e73c492242aac` |

Mac Excel 16.115.26112215 also saved and reopened four standard-stress
fixtures. The independent calculation matched 41 cash years for Single
and 41 for Joint, including the benefits, Medicare surcharges and owner
distributions through age 105. An out-of-range spouse age and a worthless
brokerage investment withheld their trial results. Windows remains
unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single longevity and Medicare | `53a3c0e46718cf7c615c418d666cd5216e2f69eabd74abc327e8fb3c084aa7fe` | `e10d386f1e8fe8c7e78d8f73dde0887d6c73c0302293b975e1f4c53ad55b2e20` |
| Joint long combined stress | `bc870aae3904af902d03abd4fe615798fd3ee171e10ae7ca6416dc6dbb2cdea3` | `6eff1d292bc4022447fa3c7e03aafcc098977c56d2b3668ddbea5016bcf600e9` |
| Spouse age outside stress scope | `a60cc41b1f4f463a6a78ce572f1a8d77590eab9ee80955590338c17acc572c4c` | `2865378a4f682326c83c3b59b3c6e42ed8c6aff6db6b73feed633fd1f453a86a` |
| Worthless brokerage investment | `086aac85e29096a65795d4c9ae232259b0b4cb3baf999b254e228cb3cecaaa29` | `1c1398ae88cd74861ba15b0bb7920dd0ba89e4a8d08c205ec1c12a8f425d62d5` |

## Qualify the private Kansas invested native workbook

Build with `--test-kansas-invested-native` and use `--kansas-invested-preflight` with `package_macro.py`. The revised receipt records the selected literal brokerage classification, opening market value, adjusted basis and federal carryover. Each capture must match its fiscal years, closing brokerage balance, released and reinvested basis, realized gain or loss and selected federal carryover.

Use the fictional fixtures for Single and Joint and stage both pair counts for each profile. Open a disposable copy, run market risk, save it separately and reopen the save before comparing. The checker reads the restored inspection, every captured path, the three ranked funding ledgers and the saved typed fiscal receipt.

```sh
PYTHONPATH=tools:tests python tests/kansas_invested_native_acceptance.py single /path/to/single-5.xlsm --pairs 5 --stage /path/to/authored.xlsx
PYTHONPATH=tools:tests python tests/kansas_invested_native_acceptance.py single /path/to/single-5-save.xlsm --pairs 5
PYTHONPATH=tools:tests python tests/kansas_invested_native_acceptance.py joint /path/to/joint-1000-save.xlsm --pairs 1000
```

The runner shares the reviewed Kansas receipt transaction. Its receipt also checks the spouse's age for Joint filing and the pension amount and dates. Use a new save from the current build to verify these fields. This workbook remains a private qualification candidate.

### Mac Excel invested-batch checks

Mac Excel 16.115.26112215 ran 5 and 1,000 pairs and all 33 stresses for both profiles on the November 30, 2026 build. These workbooks predate the additional household receipt fields. All four saves reopened with a current batch and matching signed fiscal receipt. The independent verifier matched 1,395 Single fields and 1,294 Joint fields in the 5-pair runs, and 53,135 Single fields and 53,034 Joint fields in the 1,000-pair runs. It matched all three ranked histories in each file. VBA took 203.411 seconds for the full Single run and 193.618 seconds for Joint. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| single-5 | `48e5e862ef24c16d8be66bdb6d5a6bb1a2413ccac2e64bd703b7f2a8edc71648` | `0d574f1a91e67ec5737314147c349b033c353a7eed3f7198b274b51b15805288` |
| joint-5 | `a2e432d3b3c8e070f269aadbbf135bfaaab5fa1537d8812dcff5557aadf30fa4` | `c2350e518cdc1ae01d4307156f398bf3f837852c10f164780bd207f6fe87590e` |
| single-1000 | `d8381cd4a68f0bf37a9e7ef027fa727bff62060b4006d01dd0aeccc411ddc31f` | `2123e255b5ec352b018f8ad837db4802b28aef11b7cfb98c7ea42d01a16e90b8` |
| joint-1000 | `af9128c8185492d45995d5b0c0f3e005cb94655e995f88dd1f3d131f570d9441` | `f7261e381ccc87180117d270ae8b941475cfba8f94f5d36e449f4d3cd69ba81a` |

## Qualify Kansas native market batches

Build the separate development workbook with `model_plan.py --test-kansas-native-market` and the normal author and package tools. Install the source runner with `package_macro.py --kansas-market-preflight`. The workbook checks the complete age-105 stress scope before running a batch. Each capture checks the dated Kansas policy and the financial assumptions. The report requires a complete matching batch. Brokerage stays at cost and paired paths use fixed inflation.

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_native_kansas_market.py'
PYTHONPATH=tools:tests python3 tests/kansas_native_acceptance.py single /path/to/fictional-mac-save.xlsm
PYTHONPATH=tools:tests python3 tests/kansas_native_acceptance.py joint /path/to/fictional-mac-save.xlsm --pairs 1000
```

Use the fictional inputs in `tests/kansas_native_acceptance.py`. The comparator covers both members of each pair, all 33 stresses, the ranked funding records, the typed receipt and the retained state after a valid pension revision or a failed publication. The Calc rehearsal matched 1,106 fields across 37 captures and three ranked paths, then confirmed that a pension edit made the report stale while retaining the saved values.

Excel for Mac 16.115.26112215 saved and reopened both two-pair workbooks. Each matched 37 captures, three ranked paths and 1,106 independent fields. The full benchmark changes the pair count to 1,000 and uses the same household facts, seed and market assumptions. Both 1,000-pair saves matched 2,033 captures, 53,002 independent fields and all three ranked ledgers. The receipt remained matching after reopening each workbook. Windows remains unverified.

| Profile and pairs | VBA elapsed | Source SHA-256 | Mac save SHA-256 |
| --- | ---: | --- | --- |
| Single, 2 | 6.359 s | `a931a678f5b3c9d0b6e37eb0330b9558f0f1221169fb5632a753b19580f90eca` | `590cde397678947fc00114c54ceaac3457b3876ef483cac7104c74462e6f9612` |
| Joint, 2 | 4.876 s | `d2cef87a228b34231568c9f087803b952a522a4e4a06ede53af5d4ec37bb1e8f` | `90a1f361beff6541d5f9984b5432d1a489e78d19dd194fd0cc69d5f2075c3e35` |
| Single, 1,000 | 169.609 s | `38c928b34e406ffe2a64ef8c6b0cb7524e34ec60ac0a10bb377cf54aae47c474` | `2f4589b84d79c96e4aad0e3c155466bf3a495bfb922f0139abeee2722259310f` |
| Joint, 1,000 | 180.046 s | `28d17b42e1986de00de8378c8b1601b3bee7e5f49e03ebb500eb65879fbdda95` | `d0bf97dd11d3c0cd843d0bc3b9c019056487c3b71c2199c454156168a7a2ac72` |

### Kansas variable-inflation Mac checks

Mac Excel 16.115.26112215 recalculated, saved and reopened four fictional scenarios on November 30, 2026. The checked formulas follow each year of the selected path. Saved market output is disabled in this preview. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single variable market path, matched annual prices and Kansas tax | `801a157b1788ad5583d1db135e837ec8f2dc3a08c1bd8490f33d3a0598be7da2` | `cfb86da27edc2b3010a157a8bff7ffe897a700bf771439b991a7ef8d34e96d2d` |
| Joint variable path, matched flexible spending and funding | `6a977e52b81bc27aab6fa03cb160cd294eb1d12f098b98f688c937690adbc324` | `f71e185eb1235b9e00c6d68e8d825c5a0bc0132ecec91382fc5c3e0334f220e0` |
| Joint named stress, held fixed inflation | `9d82e3631ff5f15ee8e3fc598fe92914ab3cc969bee1d575687a3b43e30fb2ef` | `ee74367c58edb6e45b8cfc6538c7dceb0c2598c8da82f0a0364d4b2fcfd618f4` |
| Inconsistent index, withheld tax and cash for that year | `f593ba8ce90fc89344b08b2ca3866624a4f30edc861a875c6eeebae0c082f03e` | `d82d8a0a73c814e3cf79f55ef2b1f759e6e1de64e778bde542485613189302f4` |

## Qualify Kansas variable-inflation native batches

Build with `--test-kansas-native-variable-cpi` and package with `--kansas-variable-cpi-preflight`. This candidate has its own workbook and runner identifiers. Its policy receipt records the CPI setting, deviation, persistence and bounds. Every captured year must pass the dated funding check before the runner can publish the batch.

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_native_kansas_variable_cpi.py'
PYTHONPATH=tools:tests python3 tests/kansas_native_acceptance.py single /path/to/fictional-save.xlsm --pairs 5 --variable-cpi
```

Use `joint` for the matching Joint fixture. Calc verified the active variable Single and Joint settlements and withheld the cash result and capture after a linked index was corrupted. Packaging rejected both a changed market index and a substituted funding check. A change to the CPI deviation made the typed receipt stale while preserving the saved values. Mac Excel 16.115.26112215 saved and reopened both variable-inflation batches on November 30, 2026. Each matched 43 captures, all 33 stresses, three ranked ledgers and 1,262 independently priced fields. The receipt remained matching. Windows remains unverified.

| Profile | VBA elapsed | Source SHA-256 | Reopened workbook SHA-256 |
| --- | ---: | --- | --- |
| Single | 5.782 s | `d1200b82e158575e12a6ebddaa74e03d196657f8e04855991a8d22855cf1e7a9` | `6299d79cd083c5ca14af24f03623c9502574b9ad385ee7de0c9d6e5270f740c0` |
| Joint | 5.948 s | `6c2c9a2a6f89d32adb2d5ec09a84e1de31fa570750263c84ec1914f5efcbff2a` | `f2ac2c620bddf612e97d338f0856b7be0b759760de58accac70c710e8e7afd31` |

On December 1, Mac Excel reran both filing profiles with the added household receipt fields for spouse age and pension. Each 1,000-pair run saved and reopened with all 33 stresses, 2,033 total outcomes, three ranked funding ledgers and 53,002 independently priced values. The reopened receipt matched. Removing the final household link caused the package check to refuse the workbook.

| Profile and pairs | VBA elapsed | Source SHA-256 | Reopened workbook SHA-256 |
| --- | ---: | --- | --- |
| Single, 1,000 | 216.646 s | `407d367c09e0cd3a4d050672c10448531d98a5e6d2af3d9fe9d00da81dbaec4e` | `b28c7c6f87ac8c4ffbece43e339eb14cf95eb55106f0cbaa4e8f8cc53f56e613` |
| Joint, 1,000 | 234.816 s | `606c07537506e5f465c003170406df1e9d2cdb12a63caa7f11e17f2698180244` | `1f796df56a1f093a83b59a44549e665e7683ab053ef2baec758d8f23f88bcd98` |

## Verify ordered inputs

Build the macro-free preview from the fictional template to test the layout and
base projection. Use the [ordered workbook build](#build-the-workbook) for
native runner checks.

```sh
mkdir -p scratch
build_dir=$(mktemp -d scratch/ordered-inputs.XXXXXXXX)
python3 tools/model_plan.py --test-ordered-inputs workbook/build-template.xlsx "$build_dir/plan.json"
python3 tools/author_model.py "$build_dir/plan.json" "$build_dir/authored.xlsx"
python3 tools/package_model.py workbook/build-template.xlsx "$build_dir/plan.json" "$build_dir/authored.xlsx" "$build_dir/ordered.xlsx"
PYTHONPATH=tools python3 tests/ordered_inputs_acceptance.py "$build_dir/ordered.xlsx"
```

In Mac Excel, use **Start Here** to open **Plan Inputs**. Confirm the shared
opening year, state and filing dropdowns and ages. Add the worked expense,
switch scenarios, save a disposable copy, and inspect the result in Summary
and the 2032 projection row.

## Verify the Missouri proposed-draw worksheet

Build a disposable macro-free worksheet with an explicit assumption for the missing October 2025 CPI-U. Open **Missouri 2027** to enter a fictional Single or Joint case and a proposed withdrawal. Keep the opening state, amounts and ages in scope. Read **Input check**, then **Cash direction** and the dated closing balances. The **MO Calculation** sheet contains the forecast chart and the tax and payment formulas.

```sh
mkdir -p scratch
python3 tools/missouri_worksheet.py scratch/missouri-2027.xlsx --october-2025-cpi 324.800
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_missouri_worksheet.py'
```

The worksheet prices an entered draw. Use the independent Python search to select a draw. The Calc check reconciles tax, owner allocations, cash direction and the 2028 opening, including exact payment and fractional carry. Directly entering 2028 or a formula in an input withholds the quote. [Scope and sources](../docs/development/model-contracts.md#missouri-proposed-draw-worksheet)

### Verify automatic Missouri draws

Pass `--automatic-draw` to build the internal mode for up to $25 of combined accessible balances. Enter the actual balances and first draw owner on **Missouri 2027**. Read **Selected draw**, **Cash direction**, and **Draw selection**. **MO Draw Search** shows the tested cents and their margins.

```sh
python3 tools/missouri_worksheet.py scratch/missouri-automatic.xlsx --october-2025-cpi 324.800 --automatic-draw
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_missouri_worksheet.py'
```

The Calc check compares the selected draw and dated opening with the independent exhaustive search. It exercises the first funded result, the least unpaid result, both draw orders, the final cent at the scope limit, and a draw formula overwritten by hand. [Selection rules and follow-up](../docs/development/model-contracts.md#missouri-automatic-workbook-draws)

### Verify prepared Missouri draws at larger balances

Use the scoped Python interval search to prepare a portable workbook at larger accessible balances. Save these fictional inputs as `scratch/missouri-interval-case.json` from the repository root. The example puts $20,000 of accessible retirement savings behind a Single case with a federal deduction cliff. [Worksheet input labels](#verify-the-missouri-proposed-draw-worksheet)

```json
{"B11": 49999.98, "B12": 35000, "B13": 20000, "B16": 0, "B17": 0, "B18": 0, "B19": 0, "B20": 44908.93}
```

```sh
mkdir -p scratch
python3 tools/missouri_interval_worksheet.py scratch/missouri-interval.xlsx \
  --case-json scratch/missouri-interval-case.json \
  --federal-workbook workbook/retirement-model.xlsm --october-2025-cpi 324.800
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_missouri_interval_worksheet.py'
```

Read **Prepared owner draw**, **Cash direction** and the 2028 opening on **Missouri 2027**. **MO Interval Receipt** records the input snapshot, the margins of the visited intervals, and the preceding cent where applicable. Rebuild from the case JSON after an edit. The Calc check reprices the prepared draw and withholds results if the facts or owner or tax closing do not reconcile. [Limits and evidence](../docs/development/model-contracts.md#missouri-prepared-interval-workbook)

### Verify the two-year Missouri workbook

Save this fictional case as `scratch/missouri-two-year-case.json`. The first
year supplies the opening facts. The second supplies current wages, bills,
scope confirmation, each owning account's accessible balance, payroll tax, and
first draw owner.

```json
{
  "2027": {
    "B4": 2027, "B5": "Joint", "B6": 1, "B7": 1, "B10": 61, "C10": 61,
    "B11": 10000, "C11": 5000, "B12": 1000, "C12": 2000,
    "B13": 100, "C13": 50, "B16": 500, "B17": 0, "B18": 0, "B19": 0, "B20": 20000
  },
  "2028": {
    "B6": 1, "B7": 1, "B11": 22000, "C11": 12000,
    "B13": 900, "C13": 1950, "B16": 700, "B20": 30000
  }
}
```

```sh
mkdir -p scratch
python3 tools/missouri_two_year_worksheet.py scratch/missouri-two-year.xlsx \
  --case-json scratch/missouri-two-year-case.json --federal-workbook workbook/retirement-model.xlsm \
  --october-2025-cpi 324.800 --2028-federal-index 1.024
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_two_year_worksheet
```

Check **Input check** on each year and open **Prepared Evidence**. The Joint
case carries $5,350 of bills from 2027. In 2028, it draws $900 and $1,378.37
from the two accounts, pays the old bills, and records $571.63 in the second
account at the 2029 opening. Rebuild from the source JSON to edit the case.
The 2028 closing is the last calculated year. [Scope and verification](../docs/development/model-contracts.md#missouri-two-year-prepared-workbook)

Run the separate Python age-65 settlement and phaseout tests with `PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_senior_owner`. [Senior scope and sources](../docs/development/model-contracts.md#missouri-senior-owner-settlement)

### Verify the ordered Missouri age-65 transition

Run the age-65 adapter against ordered fictional Single and Joint inputs.
Each owner has a separate confirmed 2028 healthcare cash amount and a
confirmed federal senior deduction status. The test checks the exact 2027
close, dated 2028 taxes and selected draw, and the 2029 opening.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_ordered_age65
```

The adapter uses the provided healthcare cash amounts. Medicare coverage,
premiums and income-related surcharges need separate qualification.
[Scope and sources](../docs/development/model-contracts.md#missouri-ordered-age-65-transition)

### Verify the prepared Missouri age-65 worksheet

Run the Calc reconciliation with the same ordered, fictional confirmed facts.
The Python builder is `build_missouri_age65_worksheet` in
`tools/missouri_age65_worksheet.py`. It writes a separate macro-free workbook
from the prepared transition and leaves the source intact.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_age65_worksheet
```

Check the 2027 closing and linked 2028 opening. On **Missouri 2028**, verify
the separate owner healthcare costs, the ordinary aged standard deduction
and the federal senior deduction. **Prepared Evidence** compares the
formula results with the independent settlement. A changed formula or
eligibility confirmation should withhold the case.
[Scope and evidence](../docs/development/model-contracts.md#missouri-prepared-age-65-worksheet)

Mac Excel 16.115.26112215 recalculated, saved and reopened four
fictional workbooks on November 30, 2026. Working Single and retiring
Joint matched both cash years, the separate senior deduction,
healthcare spending and the confirmed owner draws. A missing
healthcare amount and a changed eligibility fact each withheld both
years after reopening. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Working Single | `b64b20a2063d5959922fe1bdd19e3d2e84e7811733bfc80cb4c57d9ed1048e73` | `1c7f12fba785db8e1770e5aee44def47e0b9f77035e9c8e8cde0358a2a01890e` |
| Retiring Joint | `59385d5a4bc86573d69e370460365c5ed0697f0b528b6ddbf52ad500419d5a43` | `10ba84a5a1349ad0659ece353726468063eaac70f24ef15925c94daabf711741` |
| Omitted healthcare | `3a63bd81ae8e9a7636c4539187b2b172f2437828a0b0a3451ef261a7b18ae0ef` | `511d89c08f4e478002f3efcea0d74efccb0b7a4881cef7804b05f53a2ebefd7c` |
| Changed eligibility | `64ab48992185e4bbc6383833c5395f9b046930b603aa404ab2f1f5e7403962ce` | `5bc5c7143086c6b06f6e0251f994823bd8c9aa1bd4779983b1bd60b03d6169df` |

### Verify the Missouri age-65 draw certificate

Use the private `prepare_missouri_age65_draw_certificate` reader with the
confirmed 2027 and 2028 facts. Call the certificate’s `settle` method with
2028 spending outside the separately confirmed owner healthcare costs.
The same certificate reprices different spending without rereading the
workbook or changing the opening.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_age65_intervals
```

The tests check the first funded and least unpaid cents around $50,000,
and refuse unconfirmed eligibility, a different policy year, unsupported
Single retirement or amounts outside the cash limit.
[Scope and evidence](../docs/development/model-contracts.md#missouri-2028-age-65-draw-certificate)

### Verify the live Missouri age-65 worksheet

Call `build_missouri_age65_live_worksheet` with the same source, forecast,
2027 and 2028 owner confirmations, and access limit as the prepared
builder. The private workbook takes spending edits in **Missouri 2028**
under **Other current bills** (`B41`). Confirmed healthcare stays in
`B39:C39`. The sheet withholds results if eligibility, healthcare or
the checked links change.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_age65_live_worksheet
```

With the fictional Joint fixture, change **Other current bills** from
$46,699.77 to $46,699.78. The selected spouse draw (`C14`) rises from
$49,999.99 to $50,004.55. Check the selection message in `B45`, then
compare taxes paid, bills paid, both unpaid amounts, and the closing
owner balances with the independent annual settlement. The tests also
check the case with access ending at $50,000.01.
[Scope and evidence](../docs/development/model-contracts.md#missouri-2028-live-age-65-worksheet)

### Verify the shared Missouri age-65 donor

Build from a staged, macro-free five-state receipt workbook. Keep the original source and donor with the exact donor SHA-256 for mounting. Joint can edit confirmed retirement spending. Single keeps its captured budget.

### Verify the Missouri 2029 senior continuation

Provide the original 2027–28 facts, confirmed 2029 ages and healthcare, a whole-cent indexed 2027 federal schedule and the 2029 access limit. The Calc tests check both donors, the linked 2028 close and refusal of altered evidence. [Continuation scope](../docs/development/model-contracts.md#missouri-2029-senior-continuation)

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_shared_age65_donor test_risk_missouri_2029_age65
```

### Verify the Missouri aged forecast through 2031

Use `build_missouri_shared_aged_horizon_donor` with the exact shared
source and confirmed 2027 through 2029 facts. Add ordered 2030 and 2031
`MissouriAgedYearInputs` with a cumulative index from the published 2027
federal schedule, confirmed tax ages, owner healthcare, and the access
limit for each year.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_aged_horizon
```

The shared donor Calc check also reconciles Single and Joint through the
2032 opening. It checks the selected draw, tax and bills each year and withholds
the affected cash years after a changed balance, detached link or missing receipt.

Check that the owner balance from each close sets the next year's access.
Compare separate cash and obligations, the zero temporary deduction, and
the dated expenses. [Forecast scope](../docs/development/model-contracts.md#missouri-aged-forecast-through-2031)

### Verify the independent Missouri market path

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_market_path`. Set `PLANNER_MISSOURI_AGED_HORIZON_DONORS` to the folder with the reviewed `joint-source.xlsx` to include the real shared inputs.

Use `prepare_missouri_market_case` and pass its identity and ordered 2027–2031 `MissouriMarketYear` rows to `price_missouri_market_path`. Compare the cash settlement before returns and the owner balance after returns for every year. [Path scope and cases](../docs/development/model-contracts.md#independent-missouri-five-year-market-path)

### Verify the Missouri fixed trial 1 evidence compiler

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_trial1_proof test_risk_missouri_trial1_inspection`.

Call `author_missouri_trial1` with the prepared case, exact staged source, aged donor, recalculated fixed selector 1 calibration, and a new output path. The author checks the original market and random-draw formulas, independently regenerates the selected rates and draws, and seals the donor only when the calibration agrees.

Set `PLANNER_MISSOURI_FIXED_CALIBRATION` to the retained recalculated selector 1 calibration and `PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS` to its matching fictional source directory to include the real authoring check in `test_risk_missouri_fixed_batch`.

With the four SHA-256 values from the approved build record, mount the donor into the same saved Calc calibration.

```sh
python3 tools/missouri_trial1_inspection.py calibration.xlsx trial-donor.xlsx inspection.xlsx \
  --calibration-sha256 "$CALIBRATION_SHA256" --trial-sha256 "$TRIAL_DONOR_SHA256" \
  --source-sha256 "$SHARED_SOURCE_SHA256" --aged-sha256 "$AGED_DONOR_SHA256"
```

Open and recalculate `inspection.xlsx` in Calc. **Missouri Fixed Trial 1** shows 2027–2031 once all five market and cash checks pass. Changed source controls, market expressions or annual amounts withhold every row. [Evidence scope](../docs/development/model-contracts.md#independent-evidence-for-missouri-fixed-trial-1)

### Verify the private Missouri 2032 Joint continuation

Set `PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS` to the retained fictional source directory containing `zero-source.xlsx`. The check verifies the unshocked 2027–2031 history, owner-specific 2032 healthcare, the 2030 income lookback, partial payments, an independently priced taxable withdrawal, and refusal of changes outside scope.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_2032_joint
```

[Model contract](../docs/development/model-contracts.md#private-missouri-2032-joint-continuation)

### Verify the private Missouri 2033 Joint continuation

Use the same `zero-source.xlsx` fixture as the private 2032 check. This replay continues the unshocked owner balance and verifies 2033 tax, dated costs, Medicare lookback and the source's required withdrawal age.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_2033_joint
```

### Verify the later private Missouri Joint IRA path

Use the retained fictional workbook source from the 2033 check. The test settles 2034 through 2069 and checks the first required withdrawal, the second annual divisor, after-withdrawal investment returns, and the cash ledger through depletion.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_later_ira test_risk_missouri_required_distribution
```

### Verify the Missouri ordered reader

The Python tests use disposable copies of the tracked ordered workbook. The
fixtures include the literal Missouri label, an explicit 2027 forecast and
reviewed owner-specific facts. They verify the chosen scenario's spending,
payroll, wage shares and sole traditional account owner. The independent
settlement covers the first cash year before investment returns. [Scope and inputs](../docs/development/model-contracts.md#missouri-ordered-workbook-reader)

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_ordered_inputs
```

### Verify the ordered Missouri review

Use a disposable ordered `mo-source.xlsm` fixture with the literal Missouri
scenario. Save the matching confirmed facts as JSON. A fictional Single
example uses `year_end_ages: [62]`, `accessible_traditional: "1000"` and
sets `full_year_missouri_resident`, `standard_deduction` and
`cash_and_tax_scope_confirmed` to `true`. The test fixture supplies an
opening pre-tax balance of $5,000 and $525 of bills for 2027.

```sh
python3 tools/missouri_ordered_review.py scratch/mo-source.xlsm scratch/mo-review.xlsx \
  --confirmed-facts scratch/mo-facts.json --october-2025-cpi 324.800
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_ordered_review
```

Read **Input check** on **Missouri 2027**. On **Plan Inputs**, change **State
tax jurisdiction** in the selected scenario to **FL**. Both tabs should show
the action to select **MO**, and the cash results should clear. Restore **MO**
and check the recorded owner balances and cash. **Prepared Evidence** shows
the source workbook checksum and closing comparison. Rebuild from the source
when the case changes. [Scope and evidence](../docs/development/model-contracts.md#missouri-ordered-workbook-review)

### Verify the live two-year Missouri review

Use a disposable ordered source with the 2027 and 2028 cash years in scope.
Keep the same confirmed facts file format. Both access limits must be at or
below $25. The 2028 index must keep the federal chart thresholds in cents.

```sh
python3 tools/missouri_ordered_two_years.py scratch/mo-source.xlsm scratch/mo-two-year.xlsx \
  --confirmed-facts scratch/mo-facts.json --october-2025-cpi 324.800 \
  --2028-federal-index 1.024 --2028-access-limit 25
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_ordered_two_years
```

In the Single test, the source has $20 in the opening pre-tax account, $10 of
2027 access, $10 of annual retirement spending and a $5 one-time expense in
2027. Change retirement spending to $7 on **Plan Inputs**. Check that the
2027 closing carries $2 of unpaid bills into 2028. The 2028 draw should be $9
and leave $1 in the account. Check the dated inputs on **State Details**,
then select **FL** and **MO** and verify that both years clear and return.

### Verify the larger live Missouri range

Use the same builder with `--large-range` for certified live withdrawals up
to $75,000 in the guarded case. Set the confirmed access for both years and
keep the total cash and obligations within $75,000 per year. **State Details**
records the tax basis and the fixed inputs used to prepare the intervals.

```sh
python3 tools/missouri_ordered_two_years.py scratch/mo-source.xlsm scratch/mo-large.xlsx \
  --confirmed-facts scratch/mo-facts.json --october-2025-cpi 324.800 \
  --2028-federal-index 1.024 --2028-access-limit 70000 --large-range
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_ordered_large_range
```

The Single test uses a $70,000 pre-tax balance and $44,908.92 of retirement
spending. The first draw is $50,000. Raise spending to $44,908.93 and check
that the first draw changes to $50,021.16 and the 2028 access drops to
$19,978.84. Both years use the same active retirement budget.

### Verify the third Missouri cash year

Use an ordered source whose plan covers 2029 and keeps both owners in the
reviewed age range. Name both the federal index and the confirmed access for
2029. The third year uses certified withdrawal intervals.

```sh
python3 tools/missouri_ordered_two_years.py scratch/mo-source.xlsm scratch/mo-three-year.xlsx \
  --confirmed-facts scratch/mo-facts.json --october-2025-cpi 324.800 \
  --2028-federal-index 1.024 --2028-access-limit 70000 \
  --2029-federal-index 1.050 --2029-access-limit 70000
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_ordered_third_year
```

In **Missouri 2029**, check that the opening figures match the 2028 closing.
For the working Joint test, the $40,000 wage produces $514 of federal income
tax after applying the $34,860 forecast standard deduction. Read the 2029
index in **State Details** and verify the live spending and state switches.

### Verify the private Missouri forecast calendar

Run the Single and Joint ordered-reader checks for 2027 through 2031. The
fictional cases name the 2027 federal source year, cumulative indices for
2028 through 2031, the held Missouri chart assumption and each year's access
limit. The tests check owner-specific draw and balance, dating of one-time
expenses, cash, tax and bill obligations, and the 2032 opening.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_ordered_horizon
```

The cases exercise the private Python adapter that supplies dated controls
and independent results to the live workbook compiler. [Fictional calendar and expected values](fixtures/missouri_ordered_horizon.json) · [Scope and evidence](../docs/development/model-contracts.md#missouri-private-ordered-forecast-calendar)

### Verify the private live Missouri workbook

Use a disposable ordered source and the confirmed owner facts. Pass the
fictional forecast calendar for 2028 through 2031. Limit the source to the
reviewed Single or Joint case with owner ages 60 to 64 in every cash year.

```sh
python3 tools/missouri_ordered_horizon_workbook.py scratch/mo-source.xlsm scratch/mo-private-live.xlsx \
  --confirmed-facts scratch/mo-facts.json --forecast-calendar tests/fixtures/missouri_ordered_horizon.json
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_ordered_horizon_workbook
```

On **Plan Inputs**, change the active spending budget and check the annual
tabs in sequence. In **Missouri 2031**, verify the opening against the 2030
closing and compare the selected draw, tax and 2032 opening with the fixture.
**State Details** shows the confirmed access limit and the dated federal
index. Setting **State tax jurisdiction** to FL withholds the results.
[Private scope and evidence](../docs/development/model-contracts.md#missouri-private-live-forecast-workbook)

Mac Excel 16.115.26112215 recalculated, saved and reopened four fictional
workbooks on November 30, 2026. The independent comparison matched all
20 cash years, including the dated tax index, exact owner draws and
balances, and carried cash and unpaid bills. The no-access case withheld
the 2030 withdrawal and carried the outstanding bills into 2031. Windows
remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single | `b7c8481d948fe99d3ee34b094c0c4eeff74a4df2ee964600d09edbad2e2485aa` | `ae2393860a57c54b609872b55bd341391b2a4e9f91c96126e6ebc5f766a4d599` |
| Joint | `40d4fd65366d234abd69f8568fe95b7c982d34865b019b278d38d8b0d8b91649` | `ddfba7ef767947b8f00a43033be5b78a6e7368e532fee2c77d688a9dbdb90e9c` |
| Single with no 2030 IRA access | `4549f915dd16ef067df787ef8530e7fc5f40e2cddd3601544b2b18e7cb2a8f93` | `5ff2c1092073e9c711711a92b657e0797be18731cff072d9d8a346ea79cea979` |
| Joint working through 2031 | `1732bebcff3ea50d88061576d88564a4622bc281cf0ec62ccfcc66f61f1e1608` | `9d8ce04b074ecc1b3c01b1974d1f0811fa87dd6bc9f43eb7168e015628259327` |

The linked-input check compares the formula result with the reviewed
calculation. Mac Excel kept the original $16,100 draw and $10,300 in
2031 unpaid bills after reopening the corrected Single workbook. A
separate copy with the 2030 spending formula set to zero withheld the
2030 and 2031 settlements and left 2029 ready. Calc matched both cases.

| Linked-spending check | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Reviewed spending | `c0349740af7935f3934add824a18e5a82d35729b8e8a839d1caee6a223a20b31` | `d400c46946d8c6df1ac1a56aef0a4c816db0d9771959a27f17567b3467e6bcb0` |
| Replaced 2030 spending formula | `a28c31e9538262f3d70a221ed64b361eac4f10695df3ebaa1c709b1e2b60cc69` | `9b11406c8ef910207d9316191e43f55d586485b47f3c0782aa68e2743b80caf4` |

## Check a change

Set `workbook` to the tracked file or the new build you want to check.

```sh
workbook=workbook/retirement-model.xlsm
python3 tests/model_acceptance.py --release "$workbook"
RISK_TEST_WORKBOOK="$workbook" PYTHONPATH=tools python3 -m unittest discover -s tests -p 'test_*.py'
```

Standalone Python risk tests read a workbook built from the current source. They build it once per run with `tools/build_model.sh`, which needs LibreOffice, or use the build named by `RISK_FRESH_WORKBOOK`. The workbook CI separately runs the active six-state editor and checks its saved Excel results.

GitHub recalculates sample plans in LibreOffice and compares them with expected results. A failure lists the command and case. Follow the separate annual review for tax changes. [Workbook checks workflow](../.github/workflows/workbook-checks.yml) · [Annual tax review](../docs/annual-tax-review.md)

Open a pull request into `main`. **Workbook checks**, **Greptile Review**, **Gemini Review** and **drift / Repository drift check** must pass on the latest commit. Address every open review thread before merging. [Branch rules](https://github.com/Jon-275/financial-model/rules)

Keep the PR up to date with `main` and check the tested commit and tree
in the workbook run summary. Submit one full workbook run at a time.
Reuse a passing result while GitHub accepts it for the same candidate.
If that candidate encounters a transient runner failure, retry just the
failed jobs with `gh run rerun RUN_ID --failed`. Use
`python3 tools/workbook_ci_receipt.py RUN_ID` to report runner-minutes
for each attempt. Queue time is separate.

Pushes to `main` run the guides, tracked workbook and published example
smoke tests. Run the full suite for publication using the
[release qualification steps](../docs/publishing.md#qualify-the-reviewed-release-source).

## Use dev-loop during development

Install the pinned dev-loop revision with `uv`. It uses Python 3.12 or later.

```sh
uv tool install --python 3.12 'git+https://github.com/Jon-275/dev-loop@017bc7c1e3bee10ee79461345dd20d30f9495f30'
devloop doctor --check
devloop changelog check
```

1. Work on one change per branch. For changes to financial calculations or saved market results, describe the expected behavior and how to verify it in the pull request.
2. For code, workbook, or workflow changes, add a short release note in `changes/<slug>.<section>.md`. The supported sections are `breaking`, `added`, `changed`, `fixed` and `security`. Run `devloop changelog check` and the relevant workbook checks before review.
3. After committing, run `devloop size --base origin/main`, or use the predecessor ref for a stacked pull request. The pilot uses an 800-line budget. A workbook or PDF is binary and counts as zero lines, so describe the changes and link the validation evidence in the pull request.
4. Wait for reviewers on the current commit. Reply to findings with `accepted:` or `rejected:` and explain the fix or decision. Batch fixes into one push per review round.

The separate [repository drift check](../.github/workflows/drift-check.yml) is required. The [hygiene workflow](../.github/workflows/devloop.yml) reports drift, PR size and changelog validation. Use `devloop sync` after editing `devloop.toml` or a project skill, then commit the generated updates with the source change. Keep `.githooks` enabled for the workbook privacy check. Before preparing a release, use `devloop changelog build --dry-run` to preview the notes.

Use the normal repository identity for commits. Keep coding-tool attribution out of commit metadata, messages and pull request descriptions. The repository setting disables automatic commit trailers.

## Verify a changed workbook in Excel

1. Open a test copy in **desktop Excel for Mac** without a repair prompt. Go from **Start Here** to **Plan Inputs**. Change an input and **Plan through age**. Check that **Summary** updates, **Annual Detail** ends at that age and old market results become out of date.
2. Review **Asset_Allocation** and **Risk_Settings**, then choose **Run market risk** on **Summary**. Test **Cancel**, rerun and save when the status says **Risk results are current**. If market calculations changed, compare saved results with an independent reference using the same fictional inputs and seed. [Market result comparison](native_excel_acceptance.py)
3. Switch dollar views on **Summary**. Preview all six pages on Letter and A4, including both decision records. Record the Excel version, checks performed and checks still open in the pull request. [Print instructions](../docs/model-guide.md#print-your-plan)

### Verify the California v2 report candidate

Use a disposable explicit-policy workbook with a completed, independently reconciled run. Check the opening year, `CA`, `ca-individual-v2` and published California income and disability insurance table years on Summary, Annual Detail and Risk Results. Switch to baseline tables and confirm the caption shows `Baseline tax tables` and the previous run’s caption disappears from Risk Results. Rerun and verify the baseline caption there. Use a separate invalid fixture to check that changing the jurisdiction or policy version clears the valid scope and prompts a review of the inputs.

On each supported desktop platform, preview Summary in both dollar views on Letter and A4. Confirm the six pages and existing breaks, that the complete scope is readable on page one and that the separately printed Annual Detail shows its scope without clipping. Compare each export’s printed values and chart with the corresponding saved workbook. Distribution also requires the sample PDF acceptance command below and the matching fictional workbook and release checks.

### Verify the Single v3 desktop candidate

Use the fictional fixture and the independent comparison from the filing-status work. Run these commands from the repository root with a new scratch directory.

```sh
python3 tests/native_filing_desktop_candidate.py "$scratch"
python3 tools/native_bootstrap.py --test-filing-candidate "$scratch/comparison.xlsx" "$scratch/expected.json"
```

Use `--pairs 1000` on the first command for the release-size case through age 95.

The JSON records the number of reconciled base years and two fingerprints for the independent trial inputs. Each fingerprint covers the dated values priced in all fixed, flexible, and stress outcomes. The return tape contains four account returns per year. The inflation tape contains the cumulative price index used in the annual cash calculation.

Open only `single-v3-qualification.xlsm` in desktop Excel for Mac. Run market risk, save, and reopen the same workbook. Compare the saved result with the independent reference.

```sh
python3 tests/native_filing_desktop_acceptance.py "$scratch/expected.json" "$scratch/single-v3-qualification.xlsm"
```

Keep the first save as a reference. In a disposable copy, change the active 2026 filing status to `MFJ` and confirm that the result becomes stale. Change the year on that record to 2025 and try another run. Confirm that the workbook blocks the run and keeps the prior batch. Compare each saved edit with the first save using `--retained`.

For recovery, pick one of the three ranked trial IDs on **Funding_Paths** and select it on **Risk_Trials**. Record calculation, events, screen updating, status bar, cancellation setting and worksheet protection in the isolated Excel session. Start a new run with the same inputs and use **Cancel** while it is running. Verify the settings and protection are restored. Save the cancelled copy, then retry with the same inputs and save again. Keep each state as a separate file.

```sh
python3 tests/native_filing_desktop_acceptance.py "$scratch/expected.json" "$scratch/retry.xlsm" \
  --recovery "$scratch/before.xlsm" "$scratch/cancelled.xlsm"
```

The comparison checks the cancellation message, suppressed report figures, retained batch and inspection, and the newly completed retry. It compares the retry’s displayed trial and funding figures with the same independently verified captures. Excel for Windows remains unverified.

## Verify the Oregon candidate worksheet

For the Oregon 2027 candidate worksheet, run the fictional tax and ACA comparison with Calc.
The check covers the nominal legislative basis and a named CPI-U forecast. The worksheet calculates
tax due for supplied candidate inputs. Withdrawal selection and release qualification are separate.

```sh
PYTHONPATH=tools python3 -m unittest discover -s tests -p 'test_risk_oregon_candidate_worksheet.py'
```

For dated Oregon quotes, replace the annual preview option with
`--test-oregon-dated-context` when authoring the plan. Package it as an
`.xlsx` with the same tools. The quote sheets use the qualified 2027
schedule and a fictional 2028 CPI-U assumption of 330. The annual preview
still owns the base plan. Oregon trial and saved market results remain
disabled. Run the isolated base and trial comparison with Calc.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_year_context
```

For the guarded 2027–2028 settlement preview, author the plan with
`--test-oregon-dated-settlement`. Trial 1 uses zero market variation for
base-plan parity, and trial 2201 keeps its existing 4% inflation test.
The preview uses ordinary wages, at-par cash brokerage, taxable-first draws,
and no Marketplace credit, payroll HSA, Roth balances or conversions. Use the
checks on Inputs to review eligibility. Saved market results remain disabled.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_dated_settlement
```

Use `--test-oregon-dated-marketplace` to compare Single and Joint Oregon
plans with confirmed Marketplace eligibility in 2027 or 2028. Choose detailed
healthcare and enter each gross annual enrollment premium and the benchmark
for the adults receiving the credit. Use Inputs rows 148–149 for the primary
filer and rows 150–151 for the spouse. Enter 0 or 1 for each active year.
Single filers can leave spouse rows empty. Enter 1 only for a retired adult
under 65 with confirmed full-year eligibility across the modeled income range.
Confirm Oregon public coverage, Medicare and employer coverage before entering
1. The poverty guideline follows the tax household, including an uncovered
spouse on a Joint return.

The 2027 calculation uses the 2026 HHS guideline and 2027 federal contribution
rates. The 2028 estimate indexes the guideline by the path's 2027 inflation and
carries the contribution rates forward. Trial 1 and the fixed 4% inflation
trial 2201 are available for inspection. Saved market batches are disabled in
this mode.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_dated_marketplace
```

Use `--test-oregon-ordered-marketplace` to build the same dated diagnostic
with the ordered Plan Inputs form. Follow **Oregon state details** in the
section index. Enter each active year’s eligibility by adult and the Oregon
assessable hours for any worker with wages. Use the same scenario column on
both sheets. The existing Plan Inputs form still ends with one-time expenses.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_ordered_marketplace
```

The independent reader `oregon_ordered_reader.read_details` checks the written
entries, dates and adult labels and reconciles them with the saved calculation.
This preview is macro-free. Native saved market batches are disabled.

To replay the Mac check from the repository root, build a disposable package and
generate the two fictional fixtures.

```sh
scratch=$(mktemp -d)
python3 tools/model_plan.py --test-oregon-dated-settlement workbook/build-template.xlsx "$scratch/plan.json"
python3 tools/author_model.py "$scratch/plan.json" "$scratch/authored.xlsx"
python3 tools/package_model.py workbook/build-template.xlsx "$scratch/plan.json" "$scratch/authored.xlsx" "$scratch/preview.xlsx"
PYTHONPATH=tools:tests python3 - "$scratch" <<'PY'
from pathlib import Path
from sys import argv
from test_risk_oregon_dated_settlement import prepare_example

scratch = Path(argv[1])
for case in ('single', 'joint'):
    prepare_example(scratch / 'preview.xlsx', scratch / f'{case}.xlsx', case)
PY
```

Open one fixture at a time in Mac Excel, recalculate, save and reopen it. Excel
16.115.2 (16.115.26112215) on macOS 26.7.3 matched the live and reopened values
for source `afd819bca9f099de117497d22e30a0de52c2df06`.

- Single trial 1 carried $66.575 of unpaid 2027 spending into 2028. Both ledgers
  chose a $58,718.36 traditional draw and the base ledger showed $3,853.57622 in
  2028 Oregon income tax.
- Joint trial 2201 applied 4% inflation. The base ledger showed $25,569.515 in
  2028 Oregon income tax. The 2028 wages after Oregon payroll charges were
  $297,879.924 in the base ledger and $297,856.848 in the trial ledger.

Both fixtures showed `OK` for the selected trial at `Market_Paths!AL4`. The
saved batch remained unavailable at `Market_Paths!AL3` and invalid at
`Risk_Data!Z1`. These checks cover individual trial inspection. Full market
batches remain disabled for this preview.

The saved Mac fixture SHA-256 values were
`41d4e3aeca9debe24d32ece98689b561bdc05699bd75e257fd57f99125c62514` (Single)
and `672b7d588857517f80dfe3288be91cadf742009b76bdc4ace8eaabb12c090bef` (Joint).

Use `--test-oregon-full-horizon` for the separate workbook preview through
age 105. It supports the listed market trials and required minimum distributions.
All paths hold taxable brokerage cash at cost, while traditional balances and
inflation follow each market path. Enter assessable work hours for 2027 and
2028 where needed. Work must finish by the 2029 cash year. The workbook shows
each year's income forecast and payroll basis on Oregon_Dated_Schedule. The
full-horizon preview keeps saved market batches disabled.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_full_horizon
```

Use `--test-oregon-ordered-market-preflight` to inspect that ordinary-income
full horizon with Plan Inputs and State Details. Select a scenario on Plan
Inputs and enter hours by worker and year in the matching column on State
Details. Enter 2028 hours if the household still has employee wages that year,
even when the base plan ends in 2027. A stress trial can extend to age 105.
The inspection uses taxable brokerage cash held at cost and the dated Oregon
fiscal calendar. Marketplace credits and saved market batches are disabled.

`oregon_ordered_reader.read_market_preflight` checks the saved calculation
against the worker entries and published and forecast calendar rows. The Calc
test includes an omitted spouse's hours, a changed adult label and a repeated
fiscal year.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_ordered_preflight
```

Use `--test-ordered-state-catalog-preflight` for the macro-free workbook that
combines CA, FL, TX and OR on Plan Inputs. Check the selected state and filing,
then inspect the base plan and an individual trial. In Oregon, use State Details
for the worker hours and restrict the plan to the ordinary-income scope above.
The Oregon fiscal receipt follows the selected Oregon scenario and stays inactive
in the other states. Saved market results are unavailable.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_ordered_state_catalog_preflight
```

See the [four-state preview evidence](../docs/development/state-expansion-plan.md#shared-four-state-workbook-preview) for the matched Calc matrix and pinned Mac saves. The shared preview still needs native runner qualification.

Use the [shared refresh contract](shared-refresh-contract.md) when checking
dependencies for the private four-state runner. It pins the first and later
funding source banks and verifies both state branches in the authored workbook.

## Verify the Oregon native market candidate

Build the dedicated Oregon preflight into a scratch directory. The fixtures
use seed 2026, variable returns and inflation, and a base projection from age
62 through 70. The companion workbook extends only the end age to 105 so the
independent comparison can cover the longest stress.

```sh
scratch=$(mktemp -d)
python3 tools/model_plan.py --test-oregon-native-market workbook/build-template.xlsx "$scratch/plan.json"
python3 tools/author_model.py "$scratch/plan.json" "$scratch/authored.xlsx"
python3 tools/package_model.py workbook/build-template.xlsx "$scratch/plan.json" "$scratch/authored.xlsx" "$scratch/draft.xlsx"
for filing in single joint; do
  for pairs in 5 1000; do
    PYTHONPATH=tools:tests python3 tests/oregon_native_market_fixtures.py "$scratch/draft.xlsx" "$scratch" "$filing" "$pairs"
  done
done
```

Run **Run market risk** on Summary in each `.xlsm` file on desktop Excel.
Check that `Risk_Data!Z1` reads `current`, the result count in `Risk_Data!AB3`
equals twice the pair count plus 33, and `Oregon_Market_Receipt!B3` reads
`matching`. Save and reopen the file. Check the same status, count, seed,
timestamp, three ranked histories and receipt. The qualification uses a
fictional Oregon household with brokerage cash held at cost, no Marketplace
credit or conversions, and no survivor year. Windows remains unverified.

Run the [independent acceptance checker](../docs/development/oregon-native-market-evidence.md#reopen-and-reconcile)
against each saved workbook and its matching age-105 source before recording
results in the delivery ledger.

### Verify the ordered Oregon candidate

Build with `--test-oregon-ordered-native-market` and add
`--ordered` to the fixture command above. The packager selects the matching
runner from the versioned workbook. Use the same standalone acceptance command
with the ordered fixture and its recalculated age-105 companion.

The Joint fixture ends the base in 2027 and still requires hours for both
workers in 2028, because a stress reaches that year. The Single fixture
selects scenario 2 and leaves spouse hours blank. Enter hours on State Details
in the same scenario column as Plan Inputs. The receipt preserves an empty
hours entry and a numeric zero as distinct facts.

The five-pair Single and Joint saves passed the [Mac evidence checks](../docs/development/state-expansion-plan.md#ordered-oregon-native-market-smoke).
This candidate uses the ordinary-income and cash-brokerage scope of the
existing Oregon native build. The shared state catalog and full release
qualification are still in development.

## Verify the shared invested Kansas annual preview

Build with `--test-ordered-five-state-invested-annual` and keep the file as an `.xlsx`. On **Plan Inputs**, choose Kansas, then use the same scenario column on **State Details** to confirm full-year residence, exempt retirement income and brokerage tax facts. The brokerage confirmation covers long-term gains and losses, fully taxable yields, and matching federal and Kansas tax basis and loss history. Enter the annual Social Security benefit and its first full year if applicable.

**Projection** shows the brokerage sale, signed gain or loss, remaining federal loss, federal benefit inclusion and Kansas tax. **Cash_Flow** shows the separate tax and cash settlement. Kansas uses the published 2027 tax figures and holds them in nominal dollars for later years. This preview covers the Kansas annual plan and preserves the existing annual and inspected paths for California, Florida, Texas and Oregon.

Each Kansas cash year checks that the brokerage value and adjusted basis rolled forward from the selected sale and that the federal loss matches the selected prior funding calculation. A broken opening stops that year and later settlements. The package checks the length of authored formulas against Excel's limit. [Excel specifications and limits](https://support.microsoft.com/en-us/excel/excel-specifications-and-limits)

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_shared_kansas_invested_annual.py'
PYTHONPATH=tools:tests python3 tests/test_risk_shared_kansas_invested_annual.py single /path/to/single.xlsx --stage /path/to/authored.xlsx
PYTHONPATH=tools:tests python3 tests/test_risk_shared_kansas_invested_annual.py single /path/to/single-save.xlsx
```

The Kansas scope check sits in a separate formula so the existing tax checks stay within Excel's limit.

Calc matched eight annual Kansas years. At age 67 the brokerage sales increased the federally taxable benefit to $695.94 for Single and $7,183.54 for Joint. Kansas subtracted those amounts and calculated $278.12 and $409.84 of state tax, respectively. A changed retained basis or loss carry withheld the affected year and the years that followed. California, Florida, Texas and Oregon kept the same annual and inspected cash values with the Kansas confirmation set to No.

An earlier development build was checked in Excel for Mac on November 30, 2026. Both fictional filing profiles matched the independent annual comparison. A literal No to the brokerage confirmation withheld the Kansas annual and inspected results.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single | `21720fb4d9c08c7b1b2f2bf642c690fd1186a51788cd6ccb278043563b5f4671` | `57e067302ad7b68decb546b8feaa2331288346f409478758832c2ef3dad199aa` |
| Joint | `45cd554d323c3039047fc7668ff316d419f67f5768634a5ae2db41cf0fe7c9aa` | `ad019f054cf252350a65a4de23ac255f7ab446aca9a7547d9ac6620ef4fa45ed` |
| Unconfirmed brokerage basis | `733d5100fead378a465377c796fe5784d35164cf63f9416db9082a0a3aa26a48` | `053251f22cddac1846a36be77f2442951ad839779417795b3b167a67ae364cea` |

## Inspect a shared invested Kansas trial

Build with `--test-ordered-five-state-invested-trial` and keep the workbook as an `.xlsx`. Use the same Kansas annual confirmations and select a seeded fixed or flexible pair on **Risk_Trials**. Both fixed and variable inflation are available. The inspected cash ledger uses that path's brokerage return and benefit price index. Each later year checks its opening basis and loss against the prior settlement before running the cash and tax calculations.

At age 67, the fictional Single and Joint pairs carried forward $2,425.08 and $679.10 of federal loss before realizing the next gain. Calc and the independent comparison matched taxable benefits of $11,180.21 and $11,890.64 and Kansas tax of $1,077.23 and $691.14. The package check keeps formulas within Excel's length limit. One local funding check per year preserves the shared formula groups.

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_shared_kansas_invested_trial.py'
PYTHONPATH=tools:tests python3 tests/test_risk_shared_kansas_invested_trial.py single /path/to/single.xlsx --stage /path/to/authored.xlsx
PYTHONPATH=tools:tests python3 tests/test_risk_shared_kansas_invested_trial.py single /path/to/single-save.xlsx
```

The checker also accepts `joint`, `flexible`, `fixed-cpi` and `bad-carry`. Standard stress selectors and saved batches remain unavailable in this private Kansas mode.

The first edited-carry fixture exposed errors because annual cash formulas still ran after the affected trial year lost its settled opening. The opening check now stops the affected year and later dependent work. The checker verifies the prior annual plan still calculates and scans the detailed trial sheets for spreadsheet errors.

Excel for Mac opened, recalculated, saved and reopened all three fixtures from an earlier development build on November 30, 2026. Both selected trials matched the independent calculation. The edited carry withheld trial tax and closing balance with no errors in the seven trial calculation sheets.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single, pair 2 | `953d27dfb555618e93f78c68295a0399305df09f716ff350d37d627a0cb5bcc9` | `0a5cf97227c620ca17635d2ff23dd529c0c576fbb2ca9e964ef22ad267cd92ca` |
| Joint, pair 1002 | `3f68e5cd99fcdb2d37eba159d70a9c37a84d79b33fbc4cd8159db0d30cbce594` | `8d710decbcf3f99934d421fdf3bdb21db16546297d5edf316536844deb1acc5f` |
| Edited loss carry | `e69cbc7cc03c4888a56038a21786fae154e46a044dc072b9b5fd8b115dd0f78e` | `a73ad32f866e51b2202769cc7526bf8379ebdf7814be14a8083122d8f7a14f82` |

## Inspect the shared invested Kansas stress cases

Build a private `.xlsx` with `--test-ordered-five-state-invested-stresses`. Use the same Kansas household and brokerage confirmations, then choose a listed pair or stress on **Risk_Trials**. This mode uses the same cash and tax checks as the seeded preview and adds the standard early market loss, inflation, longevity, lower return and medical reserve cases. Saved market batches stay unavailable.

Use `--test-ordered-five-state-invested-settlement` to check the selected Kansas cash and tax before the trial can be captured. It checks the selected candidate, the benefit included in federal income, the released and retained brokerage basis, and the signed loss carried forward. The last year must pass the same checks as every earlier year. A failed year withholds the inspected result. This mode still uses a macro-free workbook.

Use `--test-ordered-five-state-invested-native` to author the disposable native qualification workbook, then package it with `--ordered-five-state-invested-preflight`. Only this pairing admits the protected Kansas confirmation, typed household receipt and saved ranked-path tax evidence. A changed formula in the selected annual cash and tax check prevents packaging. The four-state native and dated Marketplace build commands still use their existing runners.

To independently compare saved results from the protected private Kansas workbook, use the fictional fixture inputs in `shared_kansas_invested_acceptance.py` and run either filing profile with the number of pairs captured.

```sh
PYTHONPATH=tools:tests python3 tests/shared_kansas_invested_acceptance.py single /path/to/fictional-mac-save.xlsm --pairs 1000
```

The checker verifies the installed writer and exact receipt formulas before comparing the paired trials, all 33 stresses, and the ranked funding and tax histories. Earlier development saves were verified with the receipt rules at `a42d0ff546a4b1fda33c62c33f8cf3b4589993a7`. The current checker requires the strengthened receipt formula, including the pension amount and timing and Joint age checks.

The independent comparison uses fictional Single and Joint households and checks each active year. The two extended fixtures reach age 105. In the Single fixture the first required distribution and Medicare income surcharge occur at ages 73 and 69. In the Joint fixture the traditional account belongs to the spouse, so the first required distribution occurs when the primary filer is 75. The first Medicare income surcharge occurs when the primary filer is 71.

```sh
PYTHONPATH=tools:tests SHARED_KANSAS_STRESS_MATRIX=all python3 -m unittest discover -s tests -p 'test_risk_shared_kansas_invested_stresses.py'
PYTHONPATH=tools:tests python3 tests/test_risk_shared_kansas_invested_stresses.py long-single-2204 /path/to/single.xlsx --stage /path/to/authored.xlsx
PYTHONPATH=tools:tests python3 tests/test_risk_shared_kansas_invested_stresses.py long-single-2204 /path/to/single-save.xlsx
```

Use `long-joint-2205` for the Joint check and `wrong-stress-carry` to verify that an edited carry stops the affected year and the rest of the trial without spreadsheet errors.

Calc matched all 33 selectors for each profile and both extended fixtures, covering 558 trial years. The four rejected cases and the California, Florida, Texas and Oregon regression comparisons also passed.

Excel for Mac recalculated, saved and reopened three cases from an earlier development build on November 30, 2026. Both active cases matched the independent comparison in all 41 years. The changed carry withheld every later trial result with no formula errors across the seven trial calculation sheets.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single lifespan to 105 | `1195ae669714355b97658143c0a41f13214fd4438d1cea7bc8f6a9d0578616df` | `1e1178471f6e86bc29c1df3355d09bd061286b9a7007d8a1f2f945bec7709c42` |
| Joint lower return and higher inflation to 105 | `acc1b277252bb0150a9cc5a75ce3528d0b0e054f6133a0bb08c53b16cbf78fdb` | `d86ed9635d91c2e91903270137b3d9e7c325a55c1510b14cb13da2cb089ea4aa` |
| Edited loss carry | `e6cd791d0f9c6c102283746dccd28b7123d598a218265c5b84e487bc96fab0d4` | `dbb80fde77fd119bbd46c9f4a45828411bed9a9d68a6b278ee7d9f638ff04111` |

## Review Oregon and Kansas in one private workbook

Build with `--test-ordered-oregon-kansas-cash-settlement` and confirm the selected household on **State Details**. Oregon can inspect a supported two-year path or review the confirmed third Medicare year. Kansas can inspect a selected path after its annual settlement and fiscal receipt verify. The private workbook remains macro-free.

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_shared_cash_kansas_settlement.py'
```

## Verify the unmounted private native source

Author with `--test-ordered-six-state-native-source` and keep the output as `.xlsx`. The source check verifies the state controls, assumption record, policy receipts and capture formulas. It requires blank saved targets and a workbook without a writer or run controls.

```sh
PYTHONPATH=tools:tests python3 -m unittest discover -s tests -p 'test_risk_shared_cash_native_source.py'
```

## Build the private shared native candidate

Build into a scratch directory and keep the generated package out of the public download.

```sh
scratch=$(mktemp -d)
python3 tools/model_plan.py --test-ordered-state-catalog-native workbook/build-template.xlsx "$scratch/plan.json"
python3 tools/author_model.py "$scratch/plan.json" "$scratch/authored.xlsx"
python3 tools/package_model.py workbook/build-template.xlsx "$scratch/plan.json" "$scratch/authored.xlsx" "$scratch/draft.xlsx"
python3 tools/package_macro.py --ordered-catalog-preflight "$scratch/draft.xlsx" "$scratch/private.xlsm"
PYTHONPATH=tools:tests python3 -m unittest test_native_shared_catalog_runner
```

Use the [shared refresh contract](shared-refresh-contract.md) to verify the full calculation schedule. Test California, Florida, Texas and both Oregon filing profiles with the same independent annual and market checks as their prior candidates. Use `--ordered-catalog` with the Oregon saved-batch checker and a recalculated age-105 companion. Verify that runs for other states leave Oregon's saved receipt untouched and that invalid Oregon worker hours leave the prior batch intact. Record Mac save and reopen evidence before release qualification. Windows remains unverified.

### Inspect the shared Oregon Marketplace paths

Use `--test-ordered-state-catalog-marketplace-preflight` in the shared build
commands above. Keep the output as an `.xlsx` and omit the macro packager.
Enter each adult's eligibility for 2027 and 2028 on **State Details**, even when
the base plan ends before 2028. This diagnostic models households whose
Marketplace eligibility has ended by 2029. If Medicare starts in a stress
year, enter those costs on **Plan Inputs**. Other states keep their existing
calculation and have no live Oregon receipt.

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_shared_oregon_marketplace`
to check the independently priced cutoff, inflation and market paths, age-105
stress years, and unsupported facts. Saved risk is unavailable in this build.
The [Mac save-and-reopen evidence](../docs/development/state-expansion-plan.md#shared-oregon-marketplace-preflight) records seven desktop cases.
Qualify native publication against the matching dated coverage receipt before release.
Windows remains unverified.

### Check the Oregon retirement-income credit guard

Use `--test-ordered-state-catalog-retirement-credit-guard` in the shared build
commands and keep the output as an `.xlsx`. This diagnostic checks every
required cash year through 2031. It uses the selected traditional account
owner, both possible opening and future pension balances, and a conservative
minimum taxable wage calculation. It withholds base and stress results when
the retirement-income credit could apply.

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_retirement_credit_worksheet`
for the refusal and matched calculation cases. The [retirement-income credit
contract](oregon-retirement-income-credit-contract.md) records the authority
and the remaining funding integration required for an expanded release.

### Inspect an Oregon IRA retirement-income credit

Use `--test-ordered-state-catalog-ira-credit-preview` in the shared build
commands. Keep the workbook as an `.xlsx`. On **State Details**, confirm
that all modeled traditional withdrawals are fully taxable qualifying IRA
distributions for the selected owner. Enter each participating adult’s
December 31, 2027 age. The worksheet verifies those ages against the
modeled tax ages and advances them by one for each later tax year.

For separately entered other income, confirm that it is fully taxable
nonpension cash. This preview requires the entire taxable amount to be
received as cash. Use the existing Marketplace preview for ACA work.
The credit appears in the funding worksheet and reduces the selected
Oregon liability once.

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_ira_credit_worksheet`
to verify the independently priced Single, Joint, and Oregon bracket
boundary results. See the [retirement-income credit contract](oregon-retirement-income-credit-contract.md)
for the funding proof and remaining native work.

### Quote both Oregon credits on a proposed withdrawal

Use `--test-oregon-combined-credit-quote` in the usual three build commands
and keep the output as an `.xlsx`. Open **Oregon Credit Quote**, enter a
fictional Single or Joint household and the actual IRA withdrawal, and
confirm which adults qualify for full-year Marketplace coverage. A Joint
case needs both ages and a coverage answer for each adult. Enter 2028
inflation in whole basis points. For example, 250 means 2.50%. Enter money
with up to four decimal places.

The worksheet shows the credits and income taxes for that withdrawal.
Oregon plan and trial results are withheld in this mode. Use the independent
annual reference to check each quote. [Oregon retirement-income credit contract](oregon-retirement-income-credit-contract.md)

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_combined_credit_quote
```

### Verify automatic funding with both Oregon credits

Build with `--test-oregon-combined-credit-funding`. On **Oregon Credit Quote**,
enter the household and coverage facts. On **Oregon Funding Search**, enter
cash income, spending including premiums, opening unpaid tax, brokerage held
at cost, available qualifying IRA balance, and required IRA distributions.
The selected withdrawal appears in the quote so its tax and credits can be
reconciled. The workbook checks one year and withholds the full Oregon plan
and trial.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_combined_credit_search
```

### Settle the Oregon year and review closing amounts

Build with `--test-oregon-combined-credit-settlement` for the same 2027 and
projected 2028 scope. On **Oregon Funding Search**, enter current expenses
including the eligible premiums, opening unpaid expenses, and the full
opening IRA balance as well as the available portion. Use **Oregon Annual
Settlement** to inspect the tax and expenses paid, closing unpaid amounts,
and the next opening brokerage balance, tax basis and IRA balance.

The fixture replays both years and checks the 2027 closing amounts against
the 2028 opening facts. The Oregon base projection and market trial remain
inactive in this private workbook.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_combined_credit_settlement
```

### Link Oregon's 2027 settlement to projected 2028

Build with `--test-oregon-combined-credit-path`. Enter the household in the
2027 quote. Enter the new year's income, expenses, coverage, inflation,
and IRA access limit in the dated 2028 sheets. The second year uses the
same filing and IRA owner, advances each age by one, and links unpaid tax,
unpaid expenses, brokerage basis, and IRA directly from the 2027 close.
The settlement labels identify the policy basis for each year.

Review both settlements. The 2028 result is withheld when the 2027 inputs
are invalid or the carried brokerage value is too close to a cent or tax
boundary to certify the selection. The normal Oregon projection and native
market runner are outside this path.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_combined_credit_path
```

### Verify Oregon’s ordered intake for the two-year credit path

Build with `--test-ordered-state-catalog-combined-credit-intake`. Use **Plan
Inputs** for the selected scenario, opening balances and recurring costs.
Use **State Details** for the two Marketplace years, qualifying IRA, and
owner ages. `oregon_combined_ordered_intake.read_intake` validates these
physical inputs. Its `path_overrides()` maps the accepted facts to the
private two-year workbook and leaves the 2028 opening links in place.

The intake covers 2027 and projected 2028 under the retired, ordinary-income,
at-cost brokerage and qualifying IRA assumptions in the financial contract.
The disposable source workbook keeps the ordinary Oregon projection withheld.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_oregon_combined_ordered_intake
```

Mac Excel 16.115.26112215 recalculated, saved and reopened three fictional
mapped workbooks on November 30, 2026. The independent comparison matched
both credit calculations, the selected draw, and the linked settlement in
2027 and 2028. The second Single case and the Joint case used positive
Oregon IRA and federal Marketplace credits in both years. Windows remains
unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single | `c9d5bcfebb5e0083cef8e72d022d5fe05d2d80f99ead4da3a0e8fd70efbc5c6e` | `177c82fbf83bd85d3bf974a066ce2e5779e854dab614588278fb8039206e04e2` |
| Single with an IRA credit | `491001f0e6fc4f7bffb1c4f22243b99c81068c0c7b2ccbca9356bb025fdad472` | `eaea804d8c74e7180092629af8d1f83d8d6672599461175349404f47c71211f6` |
| Joint | `e96edc98b8eb6c59ebfab0ce945129013f4224ace7e96a75bfef1a5974065f5d` | `6264445b89035161603d101608938bdb684ee91130aae3e95066139598f70a11` |

### Refresh a bound Oregon combined-credit workbook

Build with `--test-ordered-state-catalog-combined-credit-bound` and save
the fictional inputs in **Plan Inputs** and **State Details**. The ordered
intake checks the selected scenario and the shared assumptions. The refresh
writes an independent copy with the existing two-year settlement and an
assumption record. Open the new file and use **Oregon Annual Settlement**
and **Oregon Annual Settlement 2028**.

```sh
python tools/oregon_combined_credit_bound.py entered.xlsx refreshed.xlsx
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_combined_credit_bound
```

After a scoped input changes, recalculation withholds both settlements until
the next successful refresh. Edits to a different scenario's Plan Inputs or
State Details leave the selected case current. The record also covers shared
one-time expenses, asset inputs and published policy assumptions. The
workbook uses the same limited two-year, retired-household scope and remains
macro-free. The refreshed file uses automatic recalculation.

Mac Excel 16.115.26112215 recalculated, saved and reopened three fictional
files on November 30, 2026. The independent checker matched both annual
settlements for Single and Joint, including positive federal Marketplace
and Oregon IRA credits in each year. Changing 2028 coverage withheld both
settlements and showed **Refresh Oregon credit inputs** after reopening.
Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single | `abfd4e689ceecf0ba96aad55ab4c292cc66736523c1e5e16b6fd925ea25127b2` | `c754a75f0b4f5fe089fb93698d9d28592aaa5354640b8cc440b328e8c8b8c004` |
| Joint | `acad5446173fa89f7d693f5cc52bbde369bd12391572dbf80c7c99fefb13e978` | `9ef076787bf59ac7b579aacc6587740dcfe2e1fc797a301536aa999bf167e913` |
| Changed coverage | `c0dd7ad54e5e5f2b894e9abacb6f2537ceffba603b4dcd03d5f2d3404ae5e6f3` | `e4777cc3a6400355e1a4a568523fbebbfe9a62b6366826acabd82385e31dddf4` |

### Recalculate Oregon retirement spending from Plan Inputs

Build with `--test-ordered-state-catalog-combined-credit-live-spending`
and refresh the first confirmed workbook using the command above. Edit
**Retirement spending** in the selected Plan Inputs scenario. The two
settlements reprice from the whole-dollar change. Opening balances, other
income, owner, dates, coverage and all other scoped facts still use the
verified assumption record.

The 2027 and 2028 expenses must each fit $0.0001 units and remain within
the $10 million annual quote range. For example, with 1% inflation, a
$1 increase adds $1.01 in 2027 and $1.0201 in 2028. With 2.5% inflation,
a $1 change would add $1.050625 in 2028 and the workbook withholds both
years. The existing funding and settlement checks still apply to the
revised cash flows.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_combined_credit_live_spending
```

Mac Excel 16.115.26112215 edited the selected **Retirement spending**
cell in three fictional workbooks on November 30, 2026. The Single
$7 increase and Joint $11 decrease repriced their two settlements
without a refresh and reconciled after saving and reopening. A $1
increase at 2.5% inflation withheld both years after reopening.
Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single live edit | `364b83b3ad577770b82316dabc035022f52e0ac3edcb7b661a8cfd0691b8927e` | `5df9f88e7181912025b59b4fcaff109c9a6937a1660aa356995dd7a52dedea5a` |
| Joint live edit | `92914ce690b0d2e482041f5b5d513d3adff684757949e90c74c91d1a9834ef54` | `e555d21ac4f78e86d16a6738e3a43e14fe7227c8bb71b331c53ffbbcc3b6dc70` |
| Precision refusal | `c6eb90eb971f59079dd3c37ce07155ba9f8f53c492026c040372896c049a2476` | `f5d77fa0d47d3220a9a3978592f4f3cecea01f2fb5361325c3963bdfbb224a7b` |

### Verify combined credits in the shared annual engine

The independent annual engine accepts `OregonProjectionYear.ira_facts`
for both 2027 and projected 2028. This route checks dated Marketplace
coverage and qualified IRA ownership before pricing both credits at each
candidate withdrawal. It settles the chosen draw through the common annual
cash ledger. The cases cover both filing choices and unpaid spending carry
after account exhaustion.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_shared_oregon_combined_annual
```

### Compare shared Oregon candidate quotes and cutoff probes

Run the following Calc test to check the shared funding grid's cutoff
neighbors and each supplied combined quote against the independent
reference. The quote accepts confirmed ordinary income and the actual
IRA payout in $0.0001 units. Fractional carry retains its full value.
The quote withholds uncertain statutory comparisons near discontinuities.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_shared_candidate_quote
```

This test covers an individual probe and its account allocation. A shared
funding search must use the validated quote for every evaluated request
and independently reconcile the selected draw and unpaid amounts.

The candidate binding test uses the common account formulas and matches
each candidate's dated year, filing, owner, coverage and ordinary income
to the verified facts. It checks the inclusive cutoff and its neighboring
requests, exact account endpoints, and fractional brokerage carried from
an earlier year. A separate check blocks a region when any required quote
or its reachability proof is unresolved.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_shared_probe_binding
```

The bounded Oregon withdrawal check fits the complete request domain into
the shared 72-row grid. It checks zero and the three account endpoints,
then every interior whole cent above mandatory withdrawals. Requests
below mandatory have the same payout and tax as zero. Only a fully verified
domain can return the earliest funded request or the best verified shortfall.
The check withholds a larger domain, a reachable unready quote, or a margin
whose sign or ordering remains ambiguous.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_shared_exhaustive_search
```

Excel for Mac 16.115.26112215 recalculated, saved and reopened the 13-case fictional worksheet on December 1, 2026. Eight selections and five refusals matched the independent calculation, including the exact fractional endpoint. The source SHA-256 was `bfe82a3a771a0c7852601287584ffaa1e53e4a338f3f7d50e10c8241f5c3a1c5`. The reopened save SHA-256 was `65404d2a378e64cd410a19a3b62fd84fea7305d29379cf3df598e14794c1c7c2`. Windows remains unverified.

The wide Oregon prefix checks a continuous funding region beyond the small
exhaustive grid. It proves the ordinary-income cash margin increases between
the matched ACA, federal AGI and Oregon taxable-income cutoffs. An exact
integer-cent search and adjacent quote find the first funded request, with
separate checks for fractional account endpoints. A funded result can stop
within the verified prefix. A shortfall needs proof across the entire
available account range.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_shared_wide_prefix
```

Excel for Mac 16.115.26112215 saved and reopened the 19-case wide-prefix fixture on December 1, 2026. Nine results matched the independent calculation, including the linked 2027 and 2028 withdrawals of $2,319.90 and $2,673.72. Ten unresolved cases withheld cash and tax figures. The source SHA-256 was `0c60c84836e4fb2494d5dac26f65a88d3ef78cadbf1243fe94ffae4d1b6a246a`. The reopened save SHA-256 was `dc3bcc95a575e56c285460ef7c8f9d711352a7ad95270c5c7a98c74f8d3b7b34`. Windows remains unverified.

The private `--test-ordered-state-catalog-shared-combined-credit` workbook
uses the certified selection in `Funding_Calc`, `Projection`, `Cash_Flow`
and `Healthcare`. Enter a fictional retired Single or Joint household for
2027 and 2028 on Plan Inputs and State Details. Use the ordered refresh
command to write a separate confirmed workbook. Recalculate and read both
cash years. The second year uses the previous year's unrounded brokerage
balance and labels policy figures as forecasts.

```sh
python tools/oregon_combined_credit_bound.py entered.xlsx confirmed.xlsx
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_shared_combined_route
```

The shared route currently needs one verified funding region per year.
Stale facts or unresolved cutoffs withhold the corresponding cash results
and the combined report. The existing ordinary Oregon path is available
when the selected inputs establish no opening IRA or contributions and
satisfy its usual checks. This private mode is macro-free and keeps trial
inspection disabled for combined scenarios. Windows is unverified.

Excel for Mac 16.115.26112215 saved and reopened four fictional cases on December 1, 2026. Both filing choices matched the independent two-year funding, tax, retirement credit, and premium credit checks. The stale owner and unverified cutoff withheld both years.

| Case | Source SHA-256 | Reopened SHA-256 |
| --- | --- | --- |
| single | `4b75963a4482c5ff36f338b67e7ebd07de4950bdd61f1b126c53f58f28b03826` | `491339e48a8624c3633ea60aff050845d703ee95d857b7f69534abedaf4f3fd1` |
| joint | `cd78458d8ca6762444aac9e6922b94a2106c466867777db8274d08fdcc0c86a4` | `6f22c9f0394b87be0337ef5b9ea4b08d29ee91707361547cafc1ff852a3d2ca6` |
| stale-owner | `3d869df5273bc982feb416e0bc59564df77bf791de455a445f76d32b35f32155` | `4a55db3f65e7eea9601de1cfeb13718655c41fb418d12108f3f1c8d77cab252f` |
| crosses-cutoff | `dfde8f14a7f1052852c0eddcb9e4b49d6f9e6e7f2477457857781c9bbd9b59a6` | `4953aee34cdb9485d74dc93906fdecfa67a4c72d1cfb04550e58dea3bd621a15` |

Use `--test-ordered-state-catalog-shared-combined-credit-133` to exercise two
verified intervals when income crosses the 133% Marketplace threshold. The
first cent on or above that amount uses the higher contribution rate.
Other unresolved cutoffs still withhold the result. The Calc check covers a
funded request on each side, a full shortfall and carry, and exact fractional
capacity when there is no whole cent on the right.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_shared_marketplace_cutoff
```

Excel for Mac 16.115.26112215 saved and reopened three fictional shared cases on December 1, 2026. The independent check matched funding before and after the cutoff. The full shortfall carried the remaining unpaid expenses into 2028. Windows remains unverified.

| Case | Source SHA-256 | Reopened SHA-256 |
| --- | --- | --- |
| funded-left | `35cfd144680cf264ee087900c7f13c9db14e80cc21f7993db03ee23cb8de32cf` | `f700e00d5355431b0353bca874d61ebf62713de1d1fece86f92a0f0e3ff14e81` |
| funded-right | `223a68f23a349310f78a8f7969fab40cededfec0480773ccef7f3f8b8a1147d9` | `e5fbeac00f21ec17614e5308a552f0c59a5adf4e897af6b880d7ae45f90afb37` |
| full-shortfall | `d9d1fd9e6668488fb2521f434dbcffee77793939088dd82b82714e74135a0101` | `b78ef3c8580020f63e02af7d705e50b01b4bbea56232a3096f88d5b666d053a4` |

The private `--test-ordered-state-catalog-shared-combined-credit-trial`
workbook lets you inspect both confirmed Oregon years on **Oregon Trial
Detail**. Refresh the ordered facts first. On **Risk_Settings**, set market
variation and variable inflation to zero. Enter 1 for the base path,
2201 for 4% inflation with matching starting medical and general rates,
or 2001 for a first-year equity loss. The latter uses a one-year loss
and an equity-only traditional account. Both adverse paths require the
dated prices and first-year IRA closing balance to fit the model's precision.
The workbook shows both years only after the selected trial reconciles.
Saved batches are unavailable. Windows is unverified.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_shared_market_trial
```

Use `--test-ordered-state-catalog-shared-combined-credit-upper` to check the
400% Marketplace cutoff in the shared annual and trial ledgers. When
income at the zero request already reaches 133%, a crossing at 400% can
use two verified funding intervals. Income at exactly 400% remains
eligible, and a request above it uses the next interval. Additional
unresolved cutoffs still withhold the corresponding report. The separate
trial inspection rules and saved-batch limits apply.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_shared_marketplace_upper
```

Use `--test-ordered-oregon-kansas-live-annual` for a private annual preview
with the existing Kansas invested cash calculations. Enter Kansas residency,
exempt retirement income and brokerage confirmation on State Details rows
17–19. Enter the Oregon IRA and owner-age confirmations on rows 22–25.
Oregon reads the selected Plan Inputs and separate 2027 and 2028 coverage
confirmations each time it calculates.

The Oregon preview covers retired Single and Joint households with one
traditional IRA, cash held at cost, zero returns and yield, matching
general and medical inflation, and no one-time costs. It withholds an
annual result when the withdrawal falls outside the verified funding
intervals. The 2028 policy values are forecasts. Saved market runs are
unavailable in this preview.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_live_annual
```

Use `--test-ordered-oregon-kansas-live-trial` to inspect two years of Oregon
trial cash from the same editor. Confirm both Oregon years. On Risk Settings,
set market and inflation variation to zero. On Risk Trials, choose 1 for the
base path, 2201 for 4% inflation, or 2001 for a first-year equity loss in an
equity-only traditional account. Open Oregon Trial Detail to see the draw,
cash costs, taxes and credits in each trial year's dollars.

Both years appear only after the inputs, cash and closing IRA balance
reconcile. This workbook does not save market batches.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_live_trial
```

Use `--test-ordered-oregon-kansas-live-medicare` for a private Single
projection that opens at age 62 and reaches age 65 in 2029. Confirm full
Medicare coverage on State Details and enter the Medicare costs on Plan
Inputs. The 2029 projection carries forward the earlier cash, IRA balance
and unpaid costs. It requires no Marketplace coverage or Medicare surcharge
in that year. This is a macro-free annual preview.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_live_medicare_2029
```

Use `--test-ordered-oregon-sampled-cpi-comparison` to check two proposed
withdrawals in whole cents against the selected two-year inflation path.
Use `--test-ordered-oregon-sampled-cpi-automatic` to find the first funded
request within the verified range. Both private modes require zero market
variation and separate observed inflation for both Marketplace years.
The existing annual results remain separate from the sampled figures.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_sampled_cpi_comparison test_risk_oregon_sampled_cpi_automatic
```

### Build the native Oregon Marketplace candidate

For a private native smoke test, use
`--test-ordered-state-catalog-marketplace-native` to author the workbook and
`--ordered-catalog-marketplace` to install its matching VBA project. The
native writer snapshots the literal 2027 and 2028 eligibility for each adult
before it changes the workbook. It writes the coverage and forecast basis
with the completed batch. Other states leave any Oregon receipt untouched.

Use fictional Single and Joint plans with five pairs and seed 2026. Use the
same facts in a separate macro-free companion extended to age 105 and
recalculated in Calc. After Mac Excel saves and reopens the candidate, run
the following command from the repository root.

```sh
PYTHONPATH=tools:tests python3 tests/oregon_native_acceptance.py "$saved" \
  --ordered-catalog-marketplace --pairs 5 --stress-source "$age105"
```

Require 43 outcomes for five pairs or 2,033 outcomes for 1,000 pairs, all
three ranked histories, and an exact matching receipt. Verify that missing
eligibility for a spouse in 2028 refuses the run even when the base ends in
2027. The [Mac evidence](../docs/development/state-expansion-plan.md#shared-oregon-marketplace-native-verification)
records both pair counts for Single and Joint. The candidate remains private
pending broader release verification. Windows remains unverified.

## Share an updated workbook

### Qualify the six-state Mac release

Use the [historical replay](../docs/development/six-state-mac-release-replay.md) for the December 2 candidate. Use the [corrected replay](../docs/development/six-state-mac-release-corrected-replay.md) to stage the later candidate from the same portable inputs and an explicit candidate SHA-256.

Use one exact, reviewed `.xlsm` with fictional inputs for all 12 state and filing cases. Supply its SHA-256, the common seed and a spec with the cases `ca-single` through `mo-joint`. Each case needs a scenario `slot` from 1 to 3, a `verify` command array and any case-specific literal editor `overrides`. The tool replaces the `{saved}`, `{input}` and `{bundle}` arguments with the audited paths. Use a reviewed independent verifier that reports its actual comparison counts as the last line of JSON with keys `outcomes`, `ranked_histories` and `compared_fields`.

For the [shared ordinary plans](../docs/development/shared-state-fixture-design.md), set `fixture_mode` to `shared-state-v1`. Stage values only in editable controls. The stager checks the shared editor and compares the selected household inputs within each profile, even when the slots differ. Both profiles use the same asset and market settings. The verifier must report `base_years` and `base_compared_fields` for all 43 cash years. Record `return_tape_sha256` and `inflation_tape_sha256` from the typed tapes used for the market comparison. They must agree across states within each profile. Keep the archived release specs in their original format.

```sh
PYTHONPATH=tools:tests python3 tests/six_state_release_matrix.py stage "$candidate" "$spec" "$bundle"
PYTHONPATH=tools:tests python3 tests/six_state_release_matrix.py ready "$bundle" tx-single
```

For every case, open its pinned disposable input in isolated Mac Excel, run 1,000 pairs and all 33 stresses, save, close and reopen. Record the selected scenario, state, filing, pair count, seed, current and complete status, outcome count and three ranked IDs as one value per line in `before.txt` and `reopened.txt`. Save the reopened copy as `reopened.xlsm` and record the exact input and saved SHA-256, Excel build and elapsed macro seconds as `input_sha256`, `saved_sha256`, `excel_build` and `seconds` in `native.json`. The audit checks the staged build, reopened values, trial IDs, VBA source, rankings, and independent financial comparison.

For a staged shared-state bundle, the Mac session command performs the run, save and reopen and records those files. Choose a case such as `tx-single` and start with an isolated Excel session with no open workbooks. Run the independent audit as the next step. [Mac session command](shared_state_mac.py)

```sh
python3 tests/shared_state_mac.py "$bundle" tx-single
```

```sh
PYTHONPATH=tools:tests python3 tests/six_state_release_matrix.py audit "$bundle" tx-single
PYTHONPATH=tools:tests python3 tests/six_state_release_matrix.py verify-matrix "$bundle"
```

After every case passes, use a qualified example to create the public workbook. The cleanup checks the saved workbook against the reviewed VBA, restores the approved VBA project, and verifies that the saved report and editing controls are intact. Prepare and inspect the native Summary print and the tagged PDF from that same workbook. For a tagged Calc export, use the example and bundle with both existing print commands. The print projection uses the verified saved Summary and chart data. Compare all six pages with the matched workbook and inspect the pages visually before publishing.

```sh
PYTHONPATH=tools:tests python3 tests/six_state_release_matrix.py report-workbook "$bundle" tx-single "$workbook"
python3 tests/prepare_report_print.py "$workbook" "$scratch/summary.xlsx" \
  --fictional-footer --calc-export --six-state-evidence "$bundle" tx-single
# Export the tagged Calc PDF with the options described below.
python3 tests/prepare_example_pdf.py "$workbook" "$scratch/summary.pdf" "$pdf" \
  --six-state-evidence "$bundle" tx-single
PYTHONPATH=tools:tests python3 tests/six_state_release_matrix.py assemble "$bundle" "$workbook" "$pdf" --example tx-single
```

Use the SHA-256 values in `release-evidence.json` for the exact artifact pair in the [release workflow](../docs/publishing.md#workbook-releases). Windows remains unverified.

### Verify editable Missouri in Excel for Mac

Use a review build whose **Plan Inputs** dropdowns already offer Missouri and
both filing profiles in scenario 3. Create a JSON spec with the workbook's
`candidate_sha256`, a common `seed` and `cases` for `Single` and `Joint`.
Each case supplies fictional `overrides`, a different starting retirement
budget in scenario 3 (`Inputs!F37` or its **Plan Inputs** location), a
different `edited_budget` and a reviewed `verify` command array. The command
takes `{base}`, `{first}`, `{stale}`, and `{saved}` as separate arguments.
It can also take `{fixture}` for the staged workbook.

Run both cases in desktop Excel with an empty session and automatic
calculation. The driver opens only the disposable copy with the current
macro settings. It selects Missouri and the filing profile, saves the base
plan, runs 1,000 pairs and 33 stresses, edits the retirement budget, saves
the stale batch, reruns, and verifies the same report after reopening.
The driver saves the live controls, outcome count and path IDs in
`before.txt` and `reopened.txt` using the six-state matrix format. The
edited market run starts from the actual `stale.xlsm` workbook.

```sh
PYTHONPATH=tools:tests python3 tests/missouri_editable_mac.py stage "$candidate" "$spec" "$bundle"
PYTHONPATH=tools:tests python3 tests/missouri_editable_mac.py run "$bundle" Single
PYTHONPATH=tools:tests python3 tests/missouri_editable_mac.py audit "$bundle" Single
PYTHONPATH=tools:tests python3 tests/missouri_editable_mac.py run "$bundle" Joint
PYTHONPATH=tools:tests python3 tests/missouri_editable_mac.py audit "$bundle" Joint
```

The independent verifier reads the fictional assumptions and calculates both
versions of the annual plan, every outcome and the three ranked funding
histories in each batch. Its last output line is a JSON object with
`base` and `edited_base` objects containing `years` and `compared_fields`
and `first_batch` and `rerun` objects containing `outcomes`,
`ranked_histories` and `compared_fields`. An audit records the exact hashes,
Excel build, timings and comparison counts only after the saved results match.
Keep personal workbooks outside the bundle. Use the matching tagged PDF and
release checks before publishing.

### Audit an updated workbook

Use a fresh workbook with fictional inputs. Set `workbook` to that file and inspect its inputs and file properties. Verify the ordered state catalog runner and calculate both release checksums.

```sh
python3 -S -B tools/check_workbook_commit.py --state-catalog-candidate "$workbook"
PYTHONPATH=tools python3 - "$workbook" <<'PY'
import sys
from package_macro import verify_project

verify_project(sys.argv[1], state_catalog_preflight=True)
PY
```

Review the results, then record the matching values and reviewed runner mode in `tools/release_workbook.py`. Stage the files and run `python3 -S -B tools/check_workbook_commit.py --tracked` to verify the staged workbook and template. [Workbook privacy check](../tools/check_workbook_commit.py) · [VBA verification](../tools/package_macro.py)

Print the sample PDF from the same workbook and compare it with the saved Summary. Include the license with shared workbooks. [Apache License 2.0](../LICENSE)

```sh
python3 -m pip install pypdf==6.21.4 pdfplumber==0.11.9
python3 tests/example_pdf_acceptance.py "$workbook" docs/examples/retirement-plan-example.pdf
```

### Prepare a tagged fictional example PDF

Use the completed fictional workbook as `workbook` and the source checkout that produced it. The temporary print workbook keeps the saved preparation date with only **Summary** visible. For Calc, the projection verifies and encodes duplicate saved assumption records. It uses the cached chart values and sets sparse age labels on the temporary chart. LibreOffice exports the projection offline with tagged content. The final pass preserves the page streams, adds section bookmarks, headings, column headers and a chart description, and checks the printed values, age labels and vectors against the saved workbook.

Save the desired **Dollar view** on **Summary** before preparing a Calc export. Calc export uses the saved chart values in that view. For the Texas example, set `mac_capture` to the separate, reconciled 1,000-pair Texas Single workbook saved by Mac Excel. Use the **Annual Detail** and dollar-view override options for native Excel previews that can recalculate the chart.

```sh
scratch=$(mktemp -d)
profile=$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).as_uri())' "$scratch/calc")
python3 tests/prepare_report_print.py "$workbook" "$scratch/summary.xlsx" \
  --fictional-footer --calc-export --state-catalog-desktop "$mac_capture"
soffice "-env:UserInstallation=$profile" --headless \
  --convert-to 'pdf:calc_pdf_Export:{"UseTaggedPDF":{"type":"boolean","value":"true"},"ExportBookmarks":{"type":"boolean","value":"true"}}' \
  --outdir "$scratch" "$scratch/summary.xlsx"
python3 tests/prepare_example_pdf.py "$workbook" "$scratch/summary.pdf" "$scratch/retirement-plan-example.pdf" \
  --state-catalog-desktop "$mac_capture"
```

Inspect all six pages and the reading order. Use the verified PDF to generate the website previews. Keep the workbook and PDF hashes together in the release record. Verify native Excel display, printing and save and reopen separately. [Report preview commands](../docs/publishing.md#report-previews)

Use one matching candidate option for each file. For the v1.4.0 report, the print and workbook audit option is `--state-filing-candidate` and the VBA option is `state_filing_preflight=True`. For the Florida v4 report the print option is `--florida-candidate`. For a California v2 candidate, use `--california-candidate` in the print and workbook audit commands and `state_policy_preflight=True` in the VBA verifier.

For the guarded Single report, set `workbook` to the [verified Single Mac save](../docs/development/filing-status-plan.md#mac-1000-pair-run). Use `--single-reference "$expected"` as the candidate option in both Python print commands. Set `expected` to the matched independent JSON. The commands check both file hashes and the completed batch before using the saved report values.

## Verify the one-year separate-return case

Run the fictional 2026 California case from the repository root.

```sh
python3 tools/mfs_synthetic_manifest.py tests/fixtures/mfs_funding_2026.json
```

The command reads the source file unchanged and writes JSON to the terminal. The example draws $25,001 and leaves $0.0572 after spending and both returns. To test the funding limit, copy the fixture and set `max_draw` to `25000`. It should leave a $0.718 shortfall. Use fictional codes and dollar strings with up to two decimal places. Unsupported cases return an explanation and no result.

Build a protected workbook snapshot to review the calculation.

```sh
scratch=$(mktemp -d)
python3 tools/mfs_workbook.py tests/fixtures/mfs_funding_2026.json "$scratch/separate-returns.xlsx"
```

Open **MFS Diagnostic** for the cash decision, **MFS Returns** for each owner’s obligations, and **MFS Audit** for the funding checks. Compare the formulas with the independent quote after recalculation and reopen. Build a new workbook after changing the input file. The Retirement Planner runner and release checks reject this snapshot.

## Maintainer references

- [Review annual tax data](../docs/annual-tax-review.md)
- [Understand the VBA runner](../docs/macro-runner.md)
- [Maintain the website and downloads](../docs/publishing.md)
- [Model contracts](../docs/development/model-contracts.md)
- [Implement and track planner enhancements](../docs/development/enhancement-plan.md)

#### Prepared Missouri filing sources

`PYTHONPATH=tools:tests python -m unittest test_risk_missouri_dual_profile`
checks typed workbook input and source approval guards. Set
`MISSOURI_MOUNT_FIXTURES` to a directory with the retained fictional files
`closed-dual-ready.xlsx`, `closed-dual-assembled.xlsx`, `single-raw.xlsx`,
and `joint-raw.xlsx` to also replay the exact 442 workbook parts and mount
both approved donors into a fresh protected compiler output. The test pins
all four original workbook hashes. It checks the prepared slots, annual
worksheet protections, independent receipt identities, and empty saved
result cells. The mounted source leaves the native batch gate in place.

`PYTHONPATH=tools:tests python -m unittest test_risk_missouri_shared_capture`
checks the cash and valuation links. The same optional retained fixture
directory exercises all six authored worksheets and verifies the exact
fallback branches used by the other states. Those checks run before a
native writer is attached.
With Calc, the test reconciles both filing profiles through age 105.
The shared VBA foundation handles California, Florida, Texas and Kansas.
The separate retirement installer adds the protected Oregon and Missouri routes.

For the combined retirement source, author with
`--test-ordered-six-state-retirement-native-source`. Use
`mount_missouri_filing_pair(..., retirement=True)` with the two approved
donor digests and the exact macro-free source digest. The final packaging
command uses the digest of the mounted workbook.

```sh
python tools/package_macro.py "$mounted" "$candidate" --retirement-source-sha256 "$mounted_sha256" --retirement-receipt-recovery
PYTHONPATH=tools:tests python -m unittest test_native_shared_retirement_writer
```

Use `MISSOURI_MOUNT_FIXTURES` for a full retained-source replay and
`SIX_STATE_QUALIFIED_WORKBOOK` to verify the initial writer in a raw Mac Excel save.
To check the staged workbook produced by [release assembly](#qualify-the-six-state-mac-release),
pass the mounted source digest and the example used to save its results:

```sh
PYTHONPATH=tools python tests/six_state_workbook_acceptance.py "$workbook" \
  --source-sha256 "$mounted_sha256" --case tx-single
```

For a registered six-state workbook, the command reads the source digest and
example from the release registry when those options are omitted.
