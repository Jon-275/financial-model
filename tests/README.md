# Workbook checks for maintainers

Use this guide to build, test and release the workbook. For household inputs, follow the [first-use guide](../docs/getting-started.md).

## Set up a working copy

Run commands from the repository root with **Python 3.11 or later**. Install the dependencies and enable the privacy hook once per clone.

Use your GitHub noreply address for commits and merges. Keep personal workbooks outside the repo or in its ignored `private/` folder.

```sh
python3 -m pip install -r tools/requirements.txt
git config --local core.hooksPath .githooks
```

## Build the workbook

Rebuild after changing the source or template. The builder uses the fictional `workbook/build-template.xlsx` and LibreOffice Calc. Put `soffice` on your path or set `SOFFICE_BIN` to its executable.

```sh
mkdir -p scratch
build_dir=$(mktemp -d scratch/build.XXXXXXXX)
bash tools/build_model.sh --ordered-inputs-candidate workbook/build-template.xlsx "$build_dir/retirement-model.xlsm"
```

The ordered build produces an audited Florida Single example with 1,000 paired paths. Use `--state-filing-candidate` to reproduce the v1.3.0 layout. The second and third examples are California Joint. Use the runnable release candidate to compare all four choices in Calc.

```sh
PYTHONPATH=tools python3 tests/state_filing_preview_acceptance.py "$build_dir/retirement-model.xlsm" --runtime
```

The Texas annual preview is a calculation workbook without a macro. Use it to compare Joint and Single
plans in California, Florida and Texas and to inspect individual trials. Saved market results require
separate qualification. Build it and a matching CA/FL preview from the same fictional template.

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

Use `build_missouri_shared_age65_donor` with the macro-free five-state
receipt preflight after staging one literal Missouri scenario. Supply the
same dated owner and healthcare confirmations as the live builder. Keep
the raw source and donor together for the private mount and pass the
exact SHA-256 of the donor. The mount requires the original bytes of both files.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_shared_age65_donor
```

The generated binding lists the captured physical entries. Verify it
checks the opening year and scenario, and omits only the 2028 retirement
spending field from the fixed facts in the reviewed Joint transition.
Single has no editable spending exception. [Donor scope](../docs/development/model-contracts.md#missouri-shared-age-65-donor)

### Verify the Missouri 2029 senior continuation

Use `build_missouri_shared_2029_age65_donor` with the staged shared workbook,
the original 2027 and 2028 facts, and separate confirmed 2029 ages and
owner healthcare. Choose an explicit 2029 index from the published 2027
schedule and confirm the available access limit. An exact source and donor
pair is required for the 2029 mount.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_2029_age65
```

The tests check the live 2028 withdrawal and actual next owner balance,
the aged standard deduction, the expired federal enhancement, and 2029
tax and bill payments. [Continuation scope](../docs/development/model-contracts.md#missouri-2029-senior-continuation)

### Verify the Missouri aged forecast through 2031

Use `build_missouri_shared_aged_horizon_donor` with the exact shared
source and confirmed 2027 through 2029 facts. Add ordered 2030 and 2031
`MissouriAgedYearInputs` with a cumulative index from the published 2027
federal schedule, confirmed tax ages, owner healthcare, and the access
limit for each year.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_aged_horizon
```

Check that the owner balance from each close sets the next year's access.
Compare separate cash and obligations, the zero temporary deduction, and
the dated expenses. [Forecast scope](../docs/development/model-contracts.md#missouri-aged-forecast-through-2031)

### Verify the independent Missouri market path

Prepare the reviewed source case once with `prepare_missouri_market_case`.
Use its case identity and ordered `MissouriMarketYear` rows for 2027
through 2031. Pass that path to `price_missouri_market_path` and
compare each year’s pre-return cash settlement and post-return owner close.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_market_path
```

Set `PLANNER_MISSOURI_AGED_HORIZON_DONORS` to the directory with the
reviewed `joint-source.xlsx` to include the real shared Plan Inputs
source in the check. The cases cover a zero-rate comparison, a depletion
loss after funding, inflation, fixed access, and an out-of-scope path
refusal. [Bridge scope](../docs/development/model-contracts.md#independent-missouri-five-year-market-path)

### Verify the Missouri fixed trial 1 evidence compiler

Call `author_missouri_trial1` with the prepared market case, the exact
staged shared source, the aged donor, a recalculated fixed selector 1
calibration and a new output path. The calibration must retain the
source and dated donor digests and show five checked cash years.

```sh
PYTHONPATH=tools:tests python3 -m unittest test_risk_missouri_trial1_proof
```

The paired mount displays the ledger only after every formula and annual
amount agrees. [Evidence scope](../docs/development/model-contracts.md#independent-evidence-for-missouri-fixed-trial-1)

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

The v4 compatibility tests load the workbook from the pinned v1.2.0 release commit and check its hash. For a shallow clone, run `git fetch --no-tags --depth=1 origin a09b444cd62cff1906f77b86ec8584b6504ffb18` first.

GitHub recalculates sample plans in LibreOffice and compares them with expected results. A failure lists the command and case. Follow the separate annual review for tax changes. [Workbook checks workflow](../.github/workflows/workbook-checks.yml) · [Annual tax review](../docs/annual-tax-review.md)

Open a pull request into `main`. **Workbook checks**, **Greptile Review**, **Gemini Review** and **drift / Repository drift check** must pass on the latest commit. Address every open review thread before merging. [Branch rules](https://github.com/Jon-275/financial-model/rules)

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

Use a disposable explicit-policy workbook with a completed, independently reconciled run. Check the opening year, `CA`, `ca-individual-v1` and published California income and disability insurance table years on Summary, Annual Detail and Risk Results. Switch to baseline tables and confirm the caption shows `Baseline tax tables` and the previous run’s caption disappears from Risk Results. Rerun and verify the baseline caption there. Use a separate invalid fixture to check that changing the jurisdiction or policy version clears the valid scope and prompts a review of the inputs.

On each supported desktop platform, preview Summary in both dollar views on Letter and A4. Confirm the six pages and existing breaks, that the complete scope is readable on page one and that the separately printed Annual Detail shows its scope without clipping. Compare each export’s printed values and chart with the corresponding saved workbook. Distribution also requires the sample PDF acceptance command below and the matching fictional workbook and release checks.

### Verify the Single v3 desktop candidate

Use the fictional fixture and the independent comparison from the filing-status work. Run these commands from the repository root with a new scratch directory.

```sh
python3 tests/native_filing_desktop_candidate.py "$scratch"
python3 tools/native_bootstrap.py --test-filing-candidate "$scratch/comparison.xlsx" "$scratch/expected.json"
```

Use `--pairs 1000` on the first command for the release-size case through age 95.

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

## Share an updated workbook

Use a fresh workbook with fictional inputs. Set `workbook` to that file and inspect its inputs and file properties. Verify the combined state and filing runner and calculate both release checksums.

```sh
python3 -S -B tools/check_workbook_commit.py --state-filing-candidate "$workbook"
PYTHONPATH=tools python3 - "$workbook" <<'PY'
import sys
from package_macro import verify_project

verify_project(sys.argv[1], state_filing_preflight=True)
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

Save the desired **Dollar view** on **Summary** before preparing a Calc export. Calc export uses the saved chart values in that view. Use the **Annual Detail** and dollar-view override options for native Excel previews that can recalculate the chart.

```sh
scratch=$(mktemp -d)
profile=$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).as_uri())' "$scratch/calc")
python3 tests/prepare_report_print.py "$workbook" "$scratch/summary.xlsx" --fictional-footer --calc-export
soffice "-env:UserInstallation=$profile" --headless \
  --convert-to 'pdf:calc_pdf_Export:{"UseTaggedPDF":{"type":"boolean","value":"true"},"ExportBookmarks":{"type":"boolean","value":"true"}}' \
  --outdir "$scratch" "$scratch/summary.xlsx"
python3 tests/prepare_example_pdf.py "$workbook" "$scratch/summary.pdf" "$scratch/retirement-plan-example.pdf"
```

Inspect all six pages and the reading order. Use the verified PDF to generate the website previews. Keep the workbook and PDF hashes together in the release record. Verify native Excel display, printing and save and reopen separately. [Report preview commands](../docs/publishing.md#report-previews)

For the current release, add `--state-filing-candidate` to both Python print commands. For the Florida v4 sample, add `--florida-candidate`. For a California v2 candidate, use `--california-candidate` in the print and workbook audit commands and `state_policy_preflight=True` in the VBA verifier.

For the guarded Single report, set `workbook` to the [verified Single Mac save](../docs/development/filing-status-plan.md#mac-1000-pair-run). Add `--single-reference "$expected"` to both Python print commands, where `expected` is the matched independent JSON. The commands check both file hashes and the completed batch before using the saved report values.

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
