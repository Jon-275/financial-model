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

Build the base-plan preview from the fictional template. The published
workbook and native runner keep their current layout until release
qualification.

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

## Check a change

Set `workbook` to the tracked file or the new build you want to check.

```sh
workbook=workbook/retirement-model.xlsm
python3 tests/model_acceptance.py --release "$workbook"
RISK_TEST_WORKBOOK="$workbook" PYTHONPATH=tools python3 -m unittest discover -s tests -p 'test_*.py'
```

The v4 compatibility tests load the workbook from the pinned v1.2.0 release commit and check its hash. For a shallow clone, run `git fetch --no-tags --depth=1 origin a09b444cd62cff1906f77b86ec8584b6504ffb18` first.

GitHub recalculates sample plans in LibreOffice and compares them with expected results. A failure lists the command and case. Follow the separate annual review for tax changes. [Workbook checks workflow](../.github/workflows/workbook-checks.yml) · [Annual tax review](../docs/annual-tax-review.md)

Open a pull request into `main`. **Workbook checks**, **Greptile Review** and **Gemini Review** must pass on the latest commit. Address every open review thread before merging. [Branch rules](https://github.com/Jon-275/financial-model/rules/27295551)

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

The [pilot workflow](../.github/workflows/devloop.yml) reports instruction drift, PR size and changelog validation. Treat its results as advisory during the pilot. Use `devloop sync` after editing `devloop.toml` or a project skill, then commit the generated updates with the source change. Keep `.githooks` enabled for the workbook privacy check. Before preparing a release, use `devloop changelog build --dry-run` to preview the notes.

Use the normal repository identity for commits. Keep coding-tool attribution out of commit metadata, messages and pull request descriptions. The repository setting disables automatic commit trailers.

## Verify a changed workbook in Excel

1. Open a test copy in **desktop Excel for Mac** without a repair prompt. Go from **Start Here** to **Inputs**. Change an input and the end age. Check that **Summary** updates, **Annual Detail** ends at that age and old market results become out of date.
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
