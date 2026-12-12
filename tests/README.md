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
other changes run all 6 workbook jobs on the verified test merge.
A pull request into an `integration/<version>` branch runs only the four
core jobs: the current workbook builds, workbook structure and reports, the
published workbook calculations, and the active six-state workbook. Their result is named
`Integration workbook checks`, so a pull request retargeted to `main` has
no passing `Workbook checks` until a new run. The pull request that
merges the integration branch into `main` runs all 13.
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

The release and the ordered state catalog build produce an audited Texas Single plan with empty market results (owner rule R1). The other two scenarios are California Joint. To check a completed 1,000-pair run, run the market analysis on the build with the independent runner: `python3 tests/release_example_run.py "$build_dir/retirement-model.xlsm" "$build_dir/run.xlsx"`. Use the release candidate to compare all six state and filing combinations in Calc. The `--ordered-inputs-candidate` mode builds the CA/FL v1.4.0 layout, and `--state-filing-candidate` builds the v1.3.0 layout.

```sh
PYTHONPATH=tools python3 tests/state_filing_preview_acceptance.py "$build_dir/run.xlsx" --runtime
```

## Check owner brokerage calculations

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_owned_brokerage_annual` to exercise the next shared calculation step. A fictional federal-only, zero-liability Joint plan compares an exact account exhaustion point with the adjacent cents. It traces each owner's sale, cost basis, closing balance, and the household federal loss carry through the regular annual path and the same path with changed market returns. Missouri tax, owner-level Traditional withdrawals, and the workbook runner require separate verification.

The same check compares an 87-year ordinary and seeded market path to an independent exact balance calculation. It also checks both sides of an owner's final spendable cent after 43 years, including small signed returns. Repeating proportional cost basis and its effect on taxable gains still require separate proof before expanding coverage.

Run `PYTHONPATH=tools:tests python3 -m unittest test_risk_shared_missouri_owned_quote` for the private 2027 Missouri Single and Joint quote. It applies the forecast chart to confirmed ordinary income. Each brokerage sale recovers its cost basis, so the quoted tax stays fixed over the entire withdrawal range. The Joint case checks both adjacent cash cents and the second owner's sale. Both workbook views remain gated until the shared calculation also covers the required owner, gain and retirement cases.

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
uv tool install --force --python 3.12 'git+https://github.com/Jon-275/dev-loop@48e3ed7581be038dc700e461b5082390190a6666' # v0.15.0
devloop doctor --check
devloop changelog check
```

1. Work on one change per branch. For changes to financial calculations or saved market results, describe the expected behavior and how to verify it in the pull request.
2. For code, workbook, or workflow changes, add a short release note in `changes/<slug>.<section>.md`. The supported sections are `breaking`, `added`, `changed`, `fixed` and `security`. Run `devloop changelog check` and the relevant workbook checks before review.
3. After committing, run `devloop size --base origin/main`, or use the predecessor ref for a stacked pull request. The pilot uses an 800-line budget, and lines under `tests/` count half. Workbooks, the example PDF and the images in `docs/images/` are listed in `pr.exclude` and count as zero lines, so describe their changes and link the validation evidence in the pull request. Any other binary file counts its lines as text; list it in `pr.exclude` in `devloop.toml`.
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

After every case passes, prepare the public workbook and its tagged PDF as described in [Audit an updated workbook](#audit-an-updated-workbook) and [Prepare a tagged fictional example PDF](#prepare-a-tagged-fictional-example-pdf). Windows remains unverified.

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

Use a fresh workbook with fictional inputs. Set `workbook` to that file and inspect its inputs and file properties. The audit requires empty market results (owner rule R1). Verify the ordered state catalog runner and calculate the release checksum.

```sh
python3 -S -B tools/check_workbook_commit.py --state-catalog-candidate "$workbook"
PYTHONPATH=tools python3 - "$workbook" <<'PY'
import sys
from package_macro import verify_project

verify_project(sys.argv[1], state_catalog_preflight=True)
PY
```

Review the results, then record the release checksum and reviewed runner mode in `tools/release_workbook.py`. Stage the files and run `python3 -S -B tools/check_workbook_commit.py --tracked` to verify the staged workbook and template. [Workbook privacy check](../tools/check_workbook_commit.py) · [VBA verification](../tools/package_macro.py)

Print the sample PDF from a run of the same workbook. The check compares the plan content with the release and the market content with the independent run of the release, which must use the release's assumption record, pair count and seed. Run times and the preparation date are not compared. Include the license with shared workbooks. [Apache License 2.0](../LICENSE)

```sh
python3 -m pip install pypdf==6.21.4 pdfplumber==0.11.9
python3 tests/release_example_run.py "$workbook" "$scratch/release-run.xlsx"
python3 tests/example_pdf_acceptance.py "$workbook" docs/examples/retirement-plan-example.pdf --run "$scratch/release-run.xlsx"
```

### Prepare a tagged fictional example PDF

Use the independent run of the release workbook (`tests/release_example_run.py`) as `workbook` and the source checkout that produced it. The temporary print workbook keeps the saved preparation date with only **Summary** visible. For Calc, the projection verifies and encodes duplicate saved assumption records. It uses the cached chart values and sets sparse age labels on the temporary chart. LibreOffice exports the projection offline with tagged content. The final pass preserves the page streams, adds section bookmarks, headings, column headers and a chart description, and checks the printed values, age labels and vectors against the saved workbook.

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
