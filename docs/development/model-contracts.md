# Financial model, state policy and risk contracts

These contracts define the behavior shared by the workbook, independent reference and any future interface. Preserve the current Excel formulas and Python reference as separately testable implementations. Share versioned parameters and fixture semantics between them. [Current model methods](../model-methods.md)

## Scenario, annual state and validation

Define these boundary records when the first consumer needs them. `ScenarioSnapshot/v1` contains the active scenario, opening year and balances, horizon, household and account inputs, state and effective policy versions, healthcare assumptions, and market configuration. `RunSpec/v1` adds the scenario identity, generator version, seed, pair count and stress suite version. `RunResult/v1` identifies its run and status, trial and stress outcomes, annual bands, ranked funding ledgers, and computation provenance. Validate types, units, ranges and supported versions at the boundary. Define how blank differs from zero and use stable year, account, scenario and trial IDs. A new incompatible schema gets an explicit version and a tested migration or a clear error.

Use the native typed assumptions signature in `native_capture._context` and a Python run identity composed from `risk_engine/scenario._digest` plus the full validated `RunSpec`. Their encodings may differ. Test that they agree on which edits invalidate a result. Keep currency view, selection of an inspection trial and timing diagnostics outside financial identity. A state or effective policy change invalidates a run. A change to an inactive scenario leaves the active run eligible if every active input still matches. Keep household digests, scenario keys, plans and reports local.

For each modeled year, use the following order in the base projection, conversion analysis and market paths.

```text
opening state + prices + household events + effective policy
  → lawful income and account access for that year
  → candidate draws in the configured funding order
  → candidate taxable income, basis, federal/state tax and payroll
  → healthcare credits, total cash due and feasible draw interval
  → select the earliest feasible candidate under the elected conversion policy
  → commit the selected draws, payments, contributions and returns once
  → reconcile closing state and carry it forward
```

Calculate actual tax and cash results for each candidate, including discontinuities such as Marketplace credit cliffs. The normal projection retries with no conversion only when the requested conversion is infeasible. Roth targeting preserves the requested policy. With no feasible draw, select the best modeled cash margin and use the smallest draw on ties. Carry its unpaid taxes and spending under the existing priority rules. Report the first year with at least one cent unpaid even if a later year pays the balance. Preserve restrictions and owner-level basis, loss and withdrawal ledgers. Reconcile opening and closing quantities, value dates and nominal versus opening-year purchasing power per field. Check exact statuses, identities and first-shortfall dates. Apply the existing numeric comparators to continuous fields and exercise the one-cent boundary separately. [Shared funding formulas](../../tools/funding_search.py) · [Independent funding solver](../../tools/risk_engine/funding.py) · [Annual roll-forward](../../tools/risk_engine/annual.py)

## State policy implementation

### T1. Introduce the contract with California parity

The approved California v2 workbook and matching tagged report are public in
[v1.1.0](https://github.com/Jon-275/financial-model/releases/tag/v1.1.0). The
release tag, site downloads and previews match the pinned artifacts from
[`7ea4028`](https://github.com/Jon-275/financial-model/commit/7ea402802760b1b4f146b47a5f061a225e064a16).
[Successful Pages deployment](https://github.com/Jon-275/financial-model/actions/runs/46186387802)

The first source-only change records `state_jurisdiction` and `state_policy_version` in Python risk JSON provenance. The rules version identifies the California policy family. The scenario input digest binds the workbook's tax-table values and data-mode settings. The legacy reader verifies both California loss-ledger identifiers before resolving the policy.

The reader reserves `Inputs` row 136 for the selected and per-scenario jurisdiction, and `Tax_Tables!B266:B267` for the workbook state schema and California policy version. Explicit workbooks use `risk-scenario-v2` identity. The `--test-california-policy` option authors these cells and binds the policy to the v2 native schema and assumption record. Use `tools/build_model.sh --california-candidate` to build this format.

Use `python tools/package_macro.py --state-policy-preflight DRAFT.xlsx NEW_TEST.xlsm` to package a fictional candidate after `native_bootstrap.py` prepares its results. Verify it with `verify_project(path, state_policy_preflight=True)`. Bootstrap and candidate packaging require matching raw policy markers and native formats. The runner checks the raw schema and selected scenario field, recalculates `Inputs!B136`, and checks the policy in the assumption record before changing the inspection selector or marking a run as running. It checks the policy again after restoring inspection and before replacing results. Confirm the prior batch survives rejected input in desktop Excel, then verify a fresh batch against the independent annual model. [Native preflight tests](../../tests/test_native_policy_preflight.py) · [Restoration acceptance](../../tests/native_excel_acceptance.py)

#### California desktop preflight on Mac

On November 26, 2026 Excel for Mac 16.115.26112215 on macOS 26.7.3 ran the fictional v2 workbook built at `16b7eb9484e8386c9beb01112ebe5d610f5221be`. The exact `CA` selection produced a fresh current batch. Its saved assumption record exactly matched the live California schema and policy record. The independent reference reconciled all 233 outcomes from 100 paired paths and 33 stresses across 80,454 fields, including all three ranked funding histories. The runner verified 46 flexible-path reuses.

In a separate copy the selected scenario contained lowercase `ca` alongside the prior completed batch. The native runner displayed `Run stopped: Enter the literal state tax jurisdiction CA in the selected scenario.` The report became `invalid`, and both the input and market preflight checks requested a valid jurisdiction. The prior batch metadata, idle inspection and all 595,814 stored trial and funding fields were preserved. Both saved VBA projects matched the audited test overlay. Windows remains unverified.

#### California active-inspection recovery on Mac

On November 26, 2026, Excel for Mac 16.115.26112215 saved the prior California v2 batch with stress trial 2205 selected through age 105. The disposable runner cancelled at its second progress yield. It restored the prior inspection and Excel application settings, returned the workbook to its prior protection state, and displayed `cancelled`. The saved workbook reopened in that state. The independent restoration check verified the policy-bound prior batch, inactive funding detail and 595,814 stored fields.

An unarmed retry kept trial 2205 selected, restored application settings and protection, and published a fresh California v2 batch at 100 pairs and seed 2026. Its 233 outcomes and 80,454 fields independently reconciled, including 46 verified flexible reuses and all three ranked ledgers. All three captures matched the audited VBA overlay. Windows remains unverified.

| Saved checkpoint | SHA-256 |
| --- | --- |
| Before interruption | `8b25b06fab9ae3cbb79a93c9c5df304ef1ec3e22a11ea563d8c18451b27a867b` |
| Cancelled and reopened | `6f5dad7f233db4eba82f6a801ac3fae2b1e4c0be7a659f1cdeec8f6e9e964cb6` |
| Retried with inspection active | `1a000d1fc8b15f19c57a5c8ea68d9643f9f79db27615ccb49f392d184304baf6` |

| Test | Prepared workbook SHA-256 | Saved capture SHA-256 |
| --- | --- | --- |
| Valid `CA` | `e35ff68e7d8aaf3f516a4a751f70cdb8dc1b9198958e307400647b9607875c16` | `6428c1496dbdf4f7cc60141084fb64e8d48875e663793e7204013b13365a9f00` |
| Lowercase `ca` | `cd501d9450e52d82f38f5c593a407e069877fbe0b77dfecc75d328195c3eda2f` | `e98d77e7011a8eaf581ec2340d6e866b54c4e5c8dfdd0a83fa8d4075a04cefff` |

The independent reference SHA-256 is `48bad0ced1adbc062f05cdf01bf07e11d46c619bceb6c7e42c0b81601993dc36`. The fictional workbooks remain local.

#### California saved report data parity on Mac

The read-only comparison used the native retry capture `1a000d1fc8b15f19c57a5c8ea68d9643f9f79db27615ccb49f392d184304baf6` and independent v2 reference `48bad0ced1adbc062f05cdf01bf07e11d46c619bceb6c7e42c0b81601993dc36`. All 1,021 populated `Report_Data` cells and 360 of 363 populated **Summary** cells matched within the existing comparison tolerance. The three expected differences were `Summary!B6`, with the preparation date changing from November 25 to 26, 2026, and `Summary!B31` and `Summary!K24`, with the saved run time changing from `2026-11-25 22:19` to `2026-11-26 09:47`. Neither sheet had cached Excel errors. The retry shows the plan funded through age 95, a projected $2,378,480.92 ending portfolio in opening-year dollars and all 100 fixed-spending paths paying their required costs.

The selected jurisdiction `CA`, the `ca-individual-v1` rules version and the complete policy-bound risk signature matched the reference. **Tax_Tables** retained published mode, the 2026 California income-tax table and the 2027 disability insurance rate. This retry capture predates the explicit caption in **Summary**, **Risk Results** and **Annual Detail**. Summary retains its `$B$2:$I$189` print area, manual breaks after rows 32, 64, 96, 128 and 160, and the generic California footer.

#### California report caption state checks

On November 26, 2026, two independently bootstrapped fictional workbooks from the caption candidate `1a6ce61b873bd361ace7fc722a3efc823c90fe23` verified the cached report scope in `Summary!B7`, `'Annual Detail'!B3` and `'Risk Results'!B9`. Both current captions began with `Opening year 2026 • State tax CA • ca-individual-v1 •` and ended with `Published tables (2026 income / 2027 SDI)` or `Baseline tax tables`. Annual Detail added ` • Scenario: Example plan`. Both runs were `current` and `complete` with 100 pairs, seed 2026 and 233 outcomes.

Calc recalculated two disposable copies of the published reference from cleared formula caches. Setting `Tax_Tables!B219` to `0` showed baseline scope on Summary and Annual Detail, cleared the Risk Results caption and marked risk `stale`. Setting `Inputs!D136` to lowercase `ca` showed `Review tax and opening year on Inputs.` on Summary, with the scenario suffix on Annual Detail, cleared the Risk Results caption and marked risk `invalid`. Both preserved the prior `complete` batch signature, counts, all 233 trial IDs and three ranked funding IDs with their valid flags. Calc rounded the saved run timestamp by less than one microsecond.

| Fictional workbook evidence | SHA-256 |
| --- | --- |
| Published current reference | `d23afd95be8dcaea86a1f7e3442481f99dee9369162361df46048927a9309cab` |
| Baseline current reference | `83b9e0bac45206ad74c331acc4edb7c206db4a2ec12b71e8227a853e051f5800` |
| Published-to-baseline Calc input | `8719ce5d667bc8ac6d2dd28657d56652cffd7c34940a5697d41045f4f983d7d0` |
| Baseline with retained stale run after Calc | `a11982ebabfb13be5f74b0a3b5ec7011abcd44d6eb3750a08751820c761f01cd` |
| Invalid-jurisdiction Calc input | `9d94056a2c6d21bf4f48444154a65b6a44902f73c4803e0760d30c4469972ac6` |
| Invalid jurisdiction after Calc | `a6649664184c9421774014d8c6c0ce254ed30c23a3e391fce54380e50a15db42` |

The packaged draft, both references and both prepared Calc inputs preserve the Summary print area and five manual breaks, the dynamic Annual Detail print area and its repeated row 5, and the original page settings and margins. The Calc outputs retain the print areas, titles and breaks. Calc changes the header margin from 0.18 to 0.511811 inches on both sheets.

Desktop Excel for Mac 16.115.26112215 opened the two checksum-verified macro-free copies through the macOS file-open API. Excel recalculated and returned the expected current published and baseline captions, retained published scope and current risk in future dollars, and hid the risk caption in the stale and invalid states. Each live read verified 233 trial IDs and three ranked IDs. The published batch identity stayed constant through the dollar-view, stale and invalid exercises. The display was locked before and after each observation. The live receipt SHA-256 is `da3e5e5f95992cb0255405c541c69dab984a453d1b962c656ba6d620f1de06f8`.

The locked review did not produce a save or PDF. The later native run completed on the exact macro-enabled caption fixture. Distribution requires a separately qualified release build. [Mac report evidence](#california-macro-enabled-report-qualification) · [Desktop report checks](../../tests/README.md#verify-the-california-v2-report-candidate)

#### California macro-enabled report qualification

November 28, 2026. Excel for Mac 16.115.2 on Apple Silicon opened the exact fictional macro-enabled report fixture from source `1a6ce61b873bd361ace7fc722a3efc823c90fe23`. The qualification used the existing Excel macro policy. The valid fixture SHA-256 was `8ed876dbe970e78e2c979325934ad000cab20921174710a91a83da45edaa1d9f`. The invalid-jurisdiction fixture SHA-256 was `dfb80398639af35797e2db333e50bd500aa2837104fdedae9ba7e571d8e59e00`.

- The published and baseline table modes each ran 100 pairs with seed 2026. Each saved run reconciled 233 outcomes and 80,454 fields against its independent reference, including the three ranked funding paths. Both captures reopened with complete, current risk results and the corresponding caption on Summary, Annual Detail, and Risk Results.
- Switching to future dollars kept the published run current. Switching table mode kept the prior batch complete for inspection and made Risk Results stale, so its policy caption disappeared. Rerunning under baseline tables restored the baseline caption. The invalid jurisdiction was rejected before publication. The before and after saves matched on 595,814 prior trial and funding fields.
- All four native Summary exports covered six portrait pages on Letter and A4 in both dollar views. Each matched 336 saved Summary cells and at least 228 chart coordinates. The maximum chart difference was 0.908 PDF points. Both Annual Detail exports showed the complete caption and all 61 ages from 35 through 95 on two pages.

| Saved workbook | SHA-256 |
| --- | --- |
| Published mode, today’s dollars | `257f56523a58f5f08943ccc8f676cc3bb00fb0d53948d9816db7d294b0f6135e` |
| Published mode, future dollars | `a8d995057f0ad2e4010ce924376ebfbdd6e72225b4215ecea0539fd477acedcc` |
| Baseline mode before retry | `1eb789ad023da330ee506a57b19bc1e9361396fa5c983a33a4e981b043ee1654` |
| Baseline mode after retry | `926cc4589865f84bbd592fab1a1e11972d67caf365ace6b7b2d2ba66c5f0711b` |

| Native PDF | Matching published workbook view | SHA-256 |
| --- | --- | --- |
| Summary, Letter | Today’s dollars | `77ced7d6485f678e20909683c7315edab71d0811f4ba8ac62d5e773b8f8a8eac` |
| Summary, A4 | Today’s dollars | `18a724dda03a5f58ebe3e36aa1c0de120e1841786a6c2c388801a79468d9a7e6` |
| Summary, Letter | Future dollars | `cf2cd46ed532ecc5c9e6cbbaed8f1c676298e96eccc396d70d7a4da9a01aacae` |
| Summary, A4 | Future dollars | `56f76681927e7f854d38c9b1f2a6de0c412b6c102e23a2addd093b58d76beea4` |
| Annual Detail, Letter | Today’s dollars | `768562bbafff3c817b8735890d6d387fdd38521ac1f559fd4d4c746d5d0784c1` |
| Annual Detail, A4 | Today’s dollars | `8829889398073601133d5796aac6b0b870b55012a890476c12322d0a37a9f03a` |

The test fixture used a diagnostic runner. The production candidate has a separate receipt. Excel for Windows remains unverified. [Production qualification](#california-production-candidate)

#### California production candidate

November 28, 2026. Excel for Mac 16.115.2 on Apple Silicon opened the exact fictional candidate with the production preflight runner. The workbook started in the published-table mode with 1,000 pairs and seed 2026. It completed and saved with current risk results, then reopened with the same policy captions and saved bytes. [Reviewed runner](https://github.com/Jon-275/financial-model/pull/85)

The staged workbook used formula source `2f13379730018240e6b6675721b24e27ee34885f` and macro packaging source `b0c8c716eaa744d6175827a9f472032f7c0446db`. Use separate checkouts of those revisions. Set `formulas` and `runner` to their absolute paths and `out` to a new scratch directory. Use the dependencies in `tools/requirements.txt` and the installed Calc executable. [Formula source](https://github.com/Jon-275/financial-model/commit/2f13379730018240e6b6675721b24e27ee34885f) · [Packaging source](https://github.com/Jon-275/financial-model/commit/b0c8c716eaa744d6175827a9f472032f7c0446db)

```sh
mkdir -p "$out/draft"
base="$formulas/workbook/build-template.xlsx"
python3 "$formulas/tools/model_plan.py" --test-california-policy "$base" "$out/plan.json"
python3 "$formulas/tools/author_model.py" "$out/plan.json" "$out/authored.xlsx"
python3 "$formulas/tools/package_model.py" "$base" "$out/plan.json" "$out/authored.xlsx" "$out/draft/retirement-model.xlsx"
python3 "$formulas/tools/native_bootstrap.py" "$out/draft/retirement-model.xlsx" "$out/retirement-model.xlsx" --soffice "$(command -v soffice)"
python3 "$runner/tools/package_macro.py" --state-policy-preflight "$out/retirement-model.xlsx" "$out/retirement-model.xlsm"
```

- The native run matched the independent reference on 2,033 outcomes and 588,054 fields. The comparison covered trial outcomes, annual balances and the three full ranked funding paths.
- The native runner reported 515 reused flexible paths. The receipt verifies all 515 stayed within the no-cut condition.
- On the saved candidate, lowercase `ca` made the report invalid before publication. The previous batch remained complete, and all 595,814 stored trial and funding fields matched the prior save.
- The four native Summary prints kept six pages in today’s and future dollars on Letter and A4. Each matched 336 saved cells and 227 or 228 chart coordinates. The largest chart difference was 0.847 PDF points. Both native Annual Detail prints had two pages, with the full policy caption and all 61 ages from 35 through 95. The print copies preserve the saved data on every worksheet.
- The tagged Letter PDF made from the same staged workbook matched six pages, 336 Summary cells and 244 chart values. The largest chart difference was 0.033 PDF points.
- A separate run of `bash tools/build_model.sh --california-candidate workbook/build-template.xlsx "$out/retirement-model.xlsm"` at `e856108c2c14d74b74dc38b2569fd090bb6d7b84` reproduced every saved trial and funding field. Its two differing report cells were the run timestamp and its display label. Use the pinned workbook below for distribution. [Candidate build PR](https://github.com/Jon-275/financial-model/pull/87)

| File | SHA-256 |
| --- | --- |
| Audited production workbook | `6585e196fd7fbd007068852e6bfbbe8a7edf8d8d55b4e693abe5fe1490bf59d2` |
| Embedded VBA project | `a9163c9f66c5771a7067b43887492ea26a37e6655956fbc2fcfa303218ea9d2c` |
| Saved and reopened native workbook | `2e823780f371283b37b1ea68452d4fbf3918d323cc122b615a9c8d43dfa1843e` |
| Audited workbook risk snapshot | `2608c01993ece31428b068096143bf954f9bb4923f7d773ab7666d08207d6bec` |
| Tagged PDF | `44cd9af76434b8f2bb1be91b15ff6c4fa5773cf7d20d1fe9c9ba5a5645f71379` |
| Reopened and saved in future dollars | `8803e4e2c589e5803fb1498cba10b0d7232431d5dc491b2921737e46b823a849` |
| Saved after invalid-state rejection | `fd22b3ff36cea8b680c68e39d5ed67ff999a450a519a95a5acee48d8a65bdaae` |

| Native PDF | SHA-256 |
| --- | --- |
| Summary, Letter, today’s dollars | `eeea4a7c6ddeef80e6bd80e9906d00037b18935c4f312f38caa95ba31a6bd520` |
| Summary, A4, today’s dollars | `8cd6d32934920d5d784e5ef94f9c41e6a1ae3411743a5ba90e158fce6918a17f` |
| Summary, Letter, future dollars | `f841e10603feca0b22d8890b8b752c3c973414617d51ee55ed6e342debe99388` |
| Summary, A4, future dollars | `7e8fc4f5e4ca9d44e0a7cfc8b8e15e9a319192fd98a683180f982b7486f364fd` |
| Annual Detail, Letter | `d8ef46aee87ba9be3a9aafbcbeb4fcb8b7f7d9da07578d40c59184ffe66b0544` |
| Annual Detail, A4 | `dbf402a770bde4b1e7b50e3205f42c6b43a79ad6035587ba3a83c321c988b834` |

The desktop save is qualification evidence. The audited staging workbook and its matching tagged PDF became the public v1.1.0 files. Excel for Windows remains unverified. [Build and report checks](../../tests/README.md)

#### California tax scenario parity

Run `python tests/california_policy_parity.py DRAFT.xlsx` on the independently bootstrapped v2 draft. Add `--case california_published_surtax_at_threshold` to run just the threshold case with the 4% inflation stress. Each fixture recalculates a disposable copy in LibreOffice, checks the hand-calculated base results, and reconciles the base and inspected trial annual ledgers against Python. The matrix covers both table modes, joint and single payroll, federal and California loss carryforwards, the published SDI rate, three points around the modeled exemption-credit and surtax thresholds, and one inflation stress. The release report has its own acceptance checks. [Parity runner](../../tests/california_policy_parity.py)

On November 26, 2026 all 13 cases passed in Calc using the independent v2 reference above. The suite reconciled 1,344 base-plan values and 1,344 inspected-trial values, including the 4% inflation stress. The largest absolute difference was below $0.00000001.

#### California exemption-credit steps

The standalone exemption calculation prices 2025 and 2026 Form 540 credits
from confirmed exemption counts and federal AGI rounded to whole dollars.
For each $2,500 of excess AGI or fraction thereof, reduce the credit by $6
per exemption. Use $1,250 for Married Filing Separately. Floor the personal,
blind, and senior credits as one group and the dependent credits separately.
The 2026 thresholds apply the announced 3.4% California index to the 2025
thresholds, rounded to the nearest dollar.
[Form 540 line 32](https://www.ftb.ca.gov/forms/2025/2025-540-booklet.html#line32) ·
[2026 FTB indexing notice](https://www.ftb.ca.gov/about-ftb/newsroom/tax-news/2026/10.html)

The independent funding candidate accepts the dated policy on an explicitly
matched year and filing status. It divides available draws at changes in
account access, gains, conversions and credit eligibility. In each interval,
the largest available cash, lowest tax and highest premium credit bound the
cash result even if the margin changes direction. The search chooses the
first funded cent or the earliest draw at the best cash margin. It can use a
fractional balance only as the final available draw. A normal plan skips the
conversion if it cannot fund the year with it. A conversion comparison keeps
the requested policy.

The macro-free worksheet comparison uses the common account draws, conversion
caps, tax quote and Marketplace formula. It copies only numbered tax-table
assumptions from the supplied workbook and withholds the quote if the table,
California policy, year or filing status changes. The comparison prices every
cent within a declared opening of up to $25 and any final fractional balance.
It reads the selected withdrawal, tax and margin from the same priced row.
Run the worksheet comparison with the regular tests, or pass a published
workbook, a fictional case JSON and a new output path to
[the comparison builder](../../tools/california_funding_worksheet.py).

The [interval worksheet](../../tools/california_interval_worksheet.py) prices
coverage endpoints on the same quote formulas. Each region has one account
allocation direction. Cash received rises, tax is monotone, and the maximum
Marketplace credit comes from the lowest eligible MAGI between the endpoint
quotes. The sum of those separate bounds can rule out a region even when its
net cash changes direction. Each split stores the deferred right region and
finishes the left one first. A pass returns a live quote after finding the
first funded cent or proving the best shortfall, including the exact final
balance if fractional. The comparison allows up to $10 million of available
draws. It defaults to 192 instructions per conversion pass and withholds
results if the budget runs out or a priced endpoint is missing.

The base plan and market worksheets still use the continuous estimate.
To activate the dated search, mount its control and quote ranges beside the
common funding block and bind the selected quote to the existing final result
cells. **Funding_Calc** uses the ordinary conversion fallback. **Conversion
Detail** already calls the common compiler through **Targeting_Calc** with a
fixed request and needs the same binding with fallback disabled. The annual
clone must give **Trial_Funding_Calc** its own trial control and quote ranges,
rename source references and calculate the ranges before reading the current
result. Keep the existing native row bands and inactive-range checks.

The first cash year in the released workbook is 2027. The dated comparison
only covers 2025 and 2026. Activating it for the release requires reviewed
2027 Form 540 exemption thresholds and credit amounts or a separately
identified, approved forecast method. The policy identity and dated table
provenance must invalidate saved results when either changes. Reconcile
withdrawals, taxes, unpaid bills and closing balances across the base plan,
conversion comparison and inspected trial. Save, reopen and recheck Mac Excel
market batches before publishing.

#### California release validation

1. Pin California golden outputs before changing formulas. Include legacy tables, current tables, joint years, a single survivor, gains and losses, HSA add-back, the exemption-credit phaseout, the surcharge and working-year employee SDI. Add edge cases immediately below, at and above relevant thresholds. Compare to the pinned workbook and Python fixtures. [Tax engineering tests](../../tests/test_risk_tax_funding.py) · [Annual tax review](../annual-tax-review.md)
2. Define `StatePolicy` as jurisdiction ID, supported residency and sourcing scope, effective years, policy version, published-source links, reviewed date, forecast assumptions, rounding rules and output semantics. Keep reference values local in the release. Version the publisher's effective values apart from the engine. A missing effective rule blocks the calculation or displays a documented forecast assumption when that forecast is intentionally supported.
3. Add a per-scenario jurisdiction input and thread it through workbook validation, replay and migration, the independent scenario reader and workbook protection. Use the existing input-section conventions. Confirm the chosen cell is included by the trial input clone, ordered fallback (`Trial_Inputs!B4:C133` today), risk assumptions signature, fixtures and published reports. Treat an unknown, invalid or blank state in the new schema as an input error. Only a positively identified legacy California workbook may inherit CA semantics. Keep legacy workbook bytes usable and make migration explicit in the new format.
4. Resolve jurisdiction before evaluating any candidate tax. In workbook code, `tax_policy.candidate_formulas`, payroll formulas, and `published_tax.py` feed `funding_search.py` and `targeting.py`. `native_risk.py` consumes the same compiled annual rule set. The independent Python scenario carries the selected jurisdiction into both `AnnualModel._period` and `native_annual.price_path`. Both request the year's policy from `TaxTables.for_year`. Repricing for market and inflation stresses must preserve the selected jurisdiction when it rebuilds the annual tax and payroll evaluator. Test both tax entry points and compare variable-inflation and stress cases for each state. Use the established funding thresholds, healthcare eligibility and federal FICA rules. Keep currency, rate and year semantics aligned with the current ledgers. [Tax formulas](../../tools/tax_policy.py) · [Native clone](../../tools/native_risk.py) · [Independent market repricing](../../tools/risk_engine/native_annual.py)
5. Propagate state, opening year, published effective years and policy version to **Tax_Tables**, **Summary**, relevant schedules, the PDF and audit records. Keep stable internal identifiers where practical, while identifying California-specific fields as such. Test report freshness after changing the state or policy data, and ensure workbook and Python reject invalid state data consistently. California remains the only exposed jurisdiction at the T1 merge.

### T2. Pilot full-year Florida

The pilot covers full-year Florida residents with individual income and Florida
wages within the workbook's existing scope. It excludes moves, mixed
residency, income taxed by another state, credits for taxes paid elsewhere,
business taxes, and local, property and sales taxes. Florida has no individual
income tax, and employers pay Florida reemployment tax. Federal taxes still
apply. The model uses the healthcare and Marketplace assumptions on **Inputs**.
[Florida individual income tax](https://floridarevenue.com/faq/Pages/FAQDetails.aspx?FAQID=1466) ·
[Florida reemployment tax](https://floridarevenue.com/taxes/taxesfees/pages/reemployment.aspx)

1. **Annual calculations.** Use the state selected for the active scenario on
   **Inputs** to price each candidate draw, conversion and carryforward in the
   base plan, Roth targeting and live trials. Verify wages, retirement income,
   survivor years and carryforwards. Hold transactions and filing status fixed
   to compare federal tax, FICA and federal losses for CA and FL. Changing the
   chosen draw can also change federal taxes, healthcare credits and cash.
2. **Saved market runs.** Bind the active state, policy versions and assumptions
   to each saved result. Check again before replacing the saved batch. Show
   results only when current assumptions match. Verify CA → FL → CA,
   invalid states and inactive scenario edits with a prior saved batch. Keep
   California inputs available when switching back and admit the released
   California workbook under its own format.
3. **Desktop and release.** Reconcile matched California and Florida base
   plans, seeded fixed and flexible paths and stresses in Calc and Excel for
   Mac. In Excel, run the full 1,000-pair Florida case, save and reopen it, and
   verify the tagged PDF and the Letter and A4 prints against the saved
   workbook. Publish matching workbook, report, previews and guides after
   California. [Publishing steps](../publishing.md)

The project maintainer owns the annual state policy review. Record the financial
reviewer, sources, effective years, scope and evidence in each affected release.
[Annual tax review](../annual-tax-review.md)

To build the disposable annual pilot, follow the California drafting commands
above with `--test-florida-policy` in place of `--test-california-policy` and stop
after `package_model.py`. The pilot supports live trial inspection. Saving
market runs is disabled. To verify the draft, run:

```sh
PYTHONPATH=tools:tests python3 tests/florida_policy_parity.py PATH_TO_DRAFT.xlsx
```

On November 28, 2026 LibreOffice Calc 26.8.0.0.alpha0 recalculated a fictional
CA → FL → CA switch. The base plans and live trials matched 4,032 independent
annual values across the three states of the workbook, including the 4%
inflation stress in Florida. The largest absolute difference was below
$0.00000001. Florida left the $12,000 California loss input available for a
switch back and applied zero to the modeled state tax and California loss
ledger. Lowercase `fl` stopped projection and trial inspection. The new state
captions and print footers passed the draft checks.

The same draft passed 124 independent conversion checks in Florida and after
returning to California. The cases priced a $0 and a funded $30,000 request,
including brokerage draws, federal and state tax, and Marketplace credits.
Disabling Florida policy in targeting caused the expected failure in
**Conversion Detail**, where the comparison charged $697.60 instead of $0.

Draft SHA-256
`f0acd32fd151a4e1859de135875596e862fffc0b9e1e3b44fe924b05b622446d`.
See the native and report qualification below for the release workbook.

#### Florida native qualification

The runnable draft uses the same state selection and annual calculations. It
adds a v4 assumption record with the scenario, active jurisdiction and both
policy versions. A Florida run uses the effective California loss of zero.
Editing an inactive scenario or its dormant assumptions leaves the active run
current. A state change hides prior results. The runner confirms the selected
state and the full record again before replacing the saved batch.

Build a fresh fictional draft as above with `--test-multi-state-runtime`.
For each state, set the selected scenario's state and the desired pair count
before generating the independent reference. Use a new destination for each
build and preserve the reference before opening the Mac copy.

```sh
python3 tools/native_bootstrap.py --test-multi-state-runtime draft.xlsx reference.xlsx
python3 tools/package_macro.py --multi-state-preflight reference.xlsx mac-copy.xlsm
PYTHONPATH=tools python3 tests/multi_state_native_acceptance.py reference.xlsx mac-copy.xlsm --state FL --pairs 1000
```

Run and save the Mac copy before comparing it. For the state-switch check,
save a separate copy after changing to the other state without rerunning risk.
Pass that copy to the same command with `--stale-pair`. The check compares
every saved outcome and all three ranked funding paths with Python and verifies
the old batch remains intact while hidden.

#### Florida tagged report

On November 28, 2026, the fictional 1,000-pair v4 reference passed the Florida
workbook audit. Its tagged Letter PDF matched six pages, 336 saved Summary
values and 244 chart points. The largest chart difference was 0.040 PDF points.
All six pages showed the Florida tax scope in the footer.
The revised runner calculates the trial jurisdiction before the other trial
inputs and refreshes the expanded funding source bank. The full order audit
verified 126 positions, 34,395 annual formulas and 125 funding groups.
Rechecking the report reproduced the same tagged PDF bytes. The print copy
retained all 51 workbook parts byte for byte.

| Qualification file | SHA-256 |
| --- | --- |
| Independently bootstrapped Florida workbook | `ea55c1c59b7e5bfb89510078af0802f29838fb4cabf44a03dacb936cc5c0208d` |
| Matched tagged report | `327558d8f0449bfd4d15f79b719c755f5467b26d5a29d92f7c0fe05c2da2cc95` |

To repeat this check, use `--florida-candidate` on both steps in the
[tagged PDF preparation](../../tests/README.md#prepare-a-tagged-fictional-example-pdf).
The option requires the original fictional inputs, a current Florida v4 run
and matching report captions.

#### Florida desktop qualification

On November 28, 2026, licensed Excel for Mac 16.115.2
(`16.115.26112215`) on Apple M5 Pro and macOS 26.7.3 (`25G342`) ran the
exact Florida workbook listed above with seed 2026 and 1,000 paired paths.
Excel produced 2,033 outcomes, including 33 stresses. The saved run matched
5,760 annual values, 588,054 capture fields and all three ranked funding
histories against the independent calculation. Excel verified 512 eligible
flexible-path reuses. The saved workbook reopened with the same bytes.
In Excel, switching from Florida to California marked the prior batch stale,
kept its completion time and hid results on Summary, Risk Results and
Funding_Paths. A separate Calc save of the same state-only edit also hid
those results. Across all 595,814 trial and funding positions, the only
differences were smaller than one unit at Calc's 15-digit storage precision.

All four native Summary prints, in today's and future dollars on Letter
and A4, retained six pages. Each matched 336 saved values and 227 chart
points. The largest chart difference was 0.721 PDF points. Each Annual
Detail print retained two pages and matched 549 values across all 61 rows.
The full Florida scope appeared on every footer. All six layouts were
inspected for clipped content. Excel for Windows remains unverified.

| Qualification file | SHA-256 |
| --- | --- |
| Saved and reopened in today's dollars | `ecf1d855f13e7b059116a4ed4a0b1d00aa22aa589f686f151749fcedb2bc396d` |
| Saved in future dollars | `c2b7825b48bf606fc57db4c765b54de91e3581ccf7d5b559db04adc7c670b778` |
| Native print verification record | `89834969596247f0bd918ff19ada987b6f32c872f2c608647653c05be35168ba` |
| Calc save after switching to California | `0d1eea9ac842932b300d5ef733df81e15b3ac840a80d8acafd883fbd329931a6` |

### T3. Expand with repeatable maintenance

The v1.6.0 catalog includes editable California, Florida, Texas, Kansas and Oregon plans. Missouri uses two prepared market examples. Qualify each policy against official sources, record which years it covers, and use separate PRs for staged implementation. Partition the funding search at each new tax threshold that can make a larger draw leave less cash. Prove the earliest feasible interval with cases on both sides of each threshold. Preserve the results for the released states. For each annual refresh, check both sides of the year boundary, reconcile the worksheet and Python results, and update the source record. [State expansion ledger](state-expansion-plan.md) · [Tax maintenance procedure](../annual-tax-review.md)

#### Missouri bracket forecast

The current Missouri quote uses the published 2026 chart. The 2027 bracket forecast holds the published 2026 rates, including the 4.7% top rate. It applies the statutory September–August CPI-U ratio and the whole-dollar chart convention verified against the 2024–2026 charts. A confirmed rate change or a published 2027 chart requires a separate policy update. [Missouri indexing and rate rules](https://revisor.mo.gov/main/OneSection.aspx?section=143.011) · [2024 chart](https://dor.mo.gov/forms/2024%20Tax%20Chart_2024.pdf) · [2025 chart](https://dor.mo.gov/forms/2025%20Tax%20Chart_2025.pdf) · [2026 chart](https://dor.mo.gov/forms/MO-1040ES_2026.pdf)

The 2027 CPI window starts in September 2025 and ends in August 2026. BLS did not publish October 2025 all-items CPI-U, so the caller supplies that month as a named planning assumption. Using the September CPI-U of 324.800 as that assumption gives a $1,391 bracket step and a $9,737 top-bracket threshold. A 324.000 assumption gives a $1,390 step and a $9,730 threshold. The forecast prices one owner's already computed Missouri taxable income. The full 2027 return still requires verified deductions and state adjustments. [BLS CPI-U observations](https://www.bls.gov/regions/northeast/data/consumerpriceindex_us_table.htm) · [Missing October release](https://www.bls.gov/bls/2025-lapse-revised-release-dates.htm)

#### Missouri 2027 resident diagnostic

The independent 2027 quote requires the explicit bracket forecast, classified owner income and eligible federal income tax after applicable Missouri return adjustments. It covers full-year Single and combined Joint standard-deduction cases with zero public pension and no additional state adjustments. The published federal standard deduction is $16,600 for Single and $33,200 for Joint. Add $2,100 for each age or blindness qualification on a Single return and $1,700 for each qualification on a Joint return. Missouri uses the allowable federal standard deduction. [IRS Rev. Proc. 2026-35 §3.15](https://www.irs.gov/pub/irs-drop/rp-26-35.pdf) · [Missouri standard deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.131)

The quote records the published 2027 deduction source and the 2026 basis held for the state’s remaining modeled limits. This is a forecast. The combined return allocates taxable income by each owner’s share of Missouri adjusted gross income and prices each share. Both the federal tax deduction tiers and rounded owner shares can change cash due at a threshold. Before integrating Missouri with withdrawals, reconcile both sides of these thresholds and the private pension limits. Workbook selection, multi-year settlement and native trials require their own validation. [Combined return](https://revisor.mo.gov/main/OneSection.aspx?section=143.031) · [2026 worksheet basis](https://dor.mo.gov/forms/MO-1040ES_2026.pdf) · [Private pension statute](https://revisor.mo.gov/main/OneSection.aspx?section=143.124) · [Forecast quote](../../tools/risk_engine/missouri_tax_forecast.py)

#### Missouri proposed owner withdrawals

The 2027 diagnostic prices one proposed set of fully taxable, penalty-free private retirement withdrawals. Owner 1 is the Single or primary filer. The Joint case also requires owner 2. Supply each owner's classified pre-draw income, opening balance, accessible balance and proposed withdrawal in nominal 2027 dollars. The federal and Missouri calculations use the same draws and preserve the owner of each amount. The closing balances represent private assets after the withdrawals and before contributions, transfers or returns. [Owner funding quote](../../tools/risk_engine/missouri_funding.py)

Use the published federal table values and a named Missouri forecast. This case requires full-year residency, the standard deduction, zero capital sales or loss carryforwards and zero tax-exempt interest. The source facts exclude public pensions, additional adjustments, credits, local and cross-border taxes and penalties. The dedicated senior case below requires separate confirmation. Eligible federal income tax for the Missouri deduction excludes federal payroll and net investment income taxes in the quoted case. [Missouri federal tax deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.171) · [Missouri combined-return instructions](https://dor.mo.gov/forms/MO-1040%20Instructions_2025.pdf)

#### Missouri cash search reference

The 2027 reference prices one cash year with up to $100 total in accessible whole cents. It preserves each owner's actual opening and accessible balances, and any accessible fraction of a cent stays with its owner. The caller chooses the first owner and supplies cash before the draw and all modeled tax, plus bills excluding that same tax. The reference tries each cent from zero in ascending order. The first owner supplies the draw up to their accessible whole cents, then the second owner supplies the rest. [Cash search reference](../../tools/risk_engine/missouri_cash_oracle.py)

The first funded draw has a cash margin of zero or more after federal and state tax and bills. The comparison adds each quoted tax component in decimal and keeps fractional cents. For example, $0.20 of federal income tax and $0.10 of payroll tax are exactly covered by $0.30 of cash. If every draw falls short, the reference returns the one with the smallest unpaid amount. A tie goes to the smaller draw. The result includes both owner balances, both tax quotes, the unrounded margin and the number of candidates checked. An unfunded final candidate can follow an earlier funded draw, so prices at the ends of the search cannot establish feasibility.

The tests use the published 2027 federal schedule and a Missouri bracket forecast with the October 2025 CPI-U assumption set to 324.800. The state deduction tiers and other limits retain the 2026 basis. The owner-share rounding uses the combined-return statute and the latest return instruction available for this check, the 2025 form. The model uses full-precision quotes, so a test step can cross a tax threshold between whole dollars. [Federal schedule](https://www.irs.gov/pub/irs-drop/rp-26-35.pdf) · [Federal tax deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.171) · [Combined return statute](https://revisor.mo.gov/main/OneSection.aspx?section=143.031) · [MO-1040 instructions, lines 7 and 12](https://dor.mo.gov/forms/MO-1040%20Instructions_2025.pdf)

| Fictional case with $10,000 of cash before tax | Bills | Accessible whole cents | Selected draw |
| --- | ---: | ---: | --- |
| Single with $49,999.98 of ordinary income | $4,908.94 | 6 | Owner 1 draws $0.02, leaving $0.005. The next cent lowers the Missouri federal tax deduction and makes the case unfunded. |
| Same Single case | $4,908.95 | 6 | Owner 1 draws $0.02. The smallest unpaid amount is $0.005. |
| Same Single case with more accessible savings | $4,908.95 | 2,200 | Owner 1 draws $21.18, the first funded cent after the deduction drops. |
| Joint with owner incomes of $33,879.98 and $22,120 | $7,035.66 | 70 and 20 | Owner 1 draws $0.01. At $0.02, that owner's rounded taxable share rises from 60% to 61% and cash falls below the bills. |
| Same Joint case | $7,035.67 | 70 and 20 | The first funded draw is $0.55 from owner 1 if owner 1 goes first, or $0.03 from owner 2 if owner 2 goes first. |

Use this reference to check a later worksheet search. Larger balances, alternative draw orders chosen by the model, tax and bill payment order, cash carryover, multi-year projections and market trials require separate work. Prove both sides of each applicable breakpoint, including state and federal brackets, tax deductions, taxable Social Security, private pension phaseouts, rounded owner shares and access limits. [Boundary and settlement tests](../../tests/test_risk_missouri_2027_funding.py)

#### Missouri Single cash intervals

The interval search handles one nominal 2027 cash year for Single owner 1, with no blindness or disability claim. The base proof covers ages 60 to 64. The confirmed senior case below extends it through age 66 under narrower inputs. Whole-cent ordinary income and accessible draws may total up to $200,000. Cash before taxes and bills excluding those taxes may each be up to $1 million. The caller may supply fixed federal payroll tax. Opening pension, Social Security, gains, investment income, credits, and other adjustments are outside this case. The tested draws are fully taxable, accessible, and penalty-free. Each candidate uses the published federal schedules and the same explicit Missouri bracket forecast as the exhaustive reference. [Interval search](../../tools/risk_engine/missouri_single_cash.py) · [Federal schedule](https://www.irs.gov/pub/irs-drop/rp-26-35.pdf) · [Missouri tax chart statute](https://revisor.mo.gov/main/OneSection.aspx?section=143.011) · [Private pension statute](https://revisor.mo.gov/main/OneSection.aspx?section=143.124)

1. Split the whole-cent grid at each Missouri federal-deduction tier and at the private pension cap, start of phaseout, and end of phaseout. Use the same floating-point AGI addition as the quote to locate inclusive tier ends. In each span, the private pension subtraction either grows dollar for dollar with the draw, stays constant, or falls dollar for dollar.
2. Find all chart-band changes in each span using the actual quoted state taxable amount and the chart's inclusive upper bounds. Within one federal deduction tier, the deduction grows at most 12.95 cents per additional dollar because 35% times the maximum federal marginal rate of 37% equals 12.95%. Where the pension subtraction is flat or falling, the raw state taxable amount consequently rises by at least $0.008705 per cent drawn. Where the pension subtraction grows dollar for dollar, AGI is at most $25,000. Near every positive chart edge in that span, federal ordinary tax rises at 10% and the 35% deduction makes the state taxable amount fall by $0.00035 per cent drawn. These changes exceed roundoff at the permitted amounts. The zero floor cannot cross any positive chart edge.
3. Search for funding within one chart band at a time. Federal tax is continuous on this income range. The AMT exemption does not phase out here, and the regular and AMT schedules each have a maximum slope below or equal to 37%. State taxable income moves by at most two dollars per additional dollar drawn, so the state's maximum tax increase inside a band is 9.4 cents per dollar. Combined with federal tax, the cash margin increases by at least 53.6 cents per additional dollar drawn. Fixed payroll does not affect that slope. This leaves more than half a cent of margin movement at each step, above float error in the bounded income and tax calculations. A state chart base may jump at a band change because the bases are rounded to whole dollars.
4. Visit the spans in draw order. A negative final margin rules out only that span. In the first span with enough cash at its end, find the first funded cent. If all spans fall short, compare their final margins to find the least unpaid amount and choose the smallest draw on a tie. This visits every possible region without using monotonicity across their boundaries.

The tests compare exact selected cents, closing balances, and margins with the exhaustive reference under two CPI assumptions. They check all modeled federal-deduction tiers and state bracket crossings in both directions. A Single case with $200,000 of accessible assets requires $150,642.59 to cover $120,000 of bills and tax. The preceding cent leaves a shortfall. The interval search prices 160 points out of 20,000,001 candidates in that case. [Interval tests](../../tests/test_risk_missouri_2027_funding.py)

#### Missouri Joint cash intervals

The Joint diagnostic applies the same household limits. The base proof covers ages 60 to 64. The confirmed senior case below extends it through age 66 under narrower inputs. Each owner supplies their own whole-cent ordinary income and accessible balances with a combined standard deduction and the same income exclusions as the Single diagnostic. The caller chooses which owner draws first. The search uses that owner's accessible whole cents before drawing from the other owner. Wage amounts must sum exactly to federal ordinary income. [Joint search](../../tools/risk_engine/missouri_joint_cash.py)

1. Separate the first and second owner's draw regions at the first owner's access limit. Within either region, only one owner's AGI rises. The primary owner's share therefore moves in one direction. Locate each half-percent rounding change using the same calculation as the quote. The primary share rounds half up and the other share is its complement. A rounded 0% or 100% allocates exactly zero to one owner. Zero household AGI begins in its own span. [Missouri combined return](https://revisor.mo.gov/main/OneSection.aspx?section=143.031) · [MO-1040 instructions, line 7](https://dor.mo.gov/forms/MO-1040%20Instructions_2025.pdf)
2. Isolate the federal-deduction tiers, the $6,000 private pension cap per owner and the $32,000 Joint phaseout start. With combined AGI at or below $32,000, the $33,200 standard deduction keeps taxable income at zero. Above $32,000, the remaining pension subtraction is constant or falls as AGI rises. Within one federal-deduction tier, positive combined taxable income rises by at least $0.008705 per draw cent. Each positive fixed rounded share is at least 1%, so each owner's change near a state bracket is at least $0.00008705 per cent. This exceeds roundoff in the admitted amounts. The search locates both owners' state bracket changes from their actual quoted taxable amounts.
3. With both rates and the rounded percentage fixed, the household weighted state rate is at most 4.7%. Combined state taxable income can rise by at most two dollars per dollar drawn. The same federal bound as Single therefore leaves at least $0.00536 of additional cash margin per cent inside one span. The search checks spans in order and uses their endpoints to find the first funded cent or the least unpaid amount. An equal unpaid amount selects the earlier draw.

The exhaustive oracle agrees on both sides of 39.5% and 60.5%, and on rounded 0% and 100% at the 0.5% and 99.5% ties. In one fixture, moving the primary share from 60% to 61% made a one-cent larger draw leave over $0.44 less cash. The reverse direction from 40% to 39% also reduced cash. At a $150,000 access limit split between two owners, both starting orders funded $110,000 of bills at a $140,784.89 household draw. Testing the preceding cent found a shortfall. The chosen order determined the owners' draws and both closing balances. Each search priced fewer than 1,400 points out of 15,000,001 candidates. The forecast remains limited to ordinary income and an explicit owner order. Additional income, owner-order optimization, multi-year cash carryover and worksheet or trial admission require separate work. [Joint tests](../../tests/test_risk_missouri_2027_funding.py)

#### Missouri annual settlement and dated opening

On November 30, 2026, the latest Missouri estimated-tax chart verified for this work was the 2026 MO-1040ES. The 2027 federal brackets and standard deductions are published. Missouri uses the federal standard deduction, requires an owner share for a combined return, and applies the income-based federal-tax deduction. The DOR's guidance confirms the private pension cap and phaseout. For the 2027 state chart, keep the explicit missing October 2025 CPI-U assumption and the published 2026 rate basis. Replace the forecast when the 2027 state schedule is confirmed. [2026 Missouri chart](https://dor.mo.gov/forms/MO-1040ES_2026.pdf) · [2027 IRS schedule](https://www.irs.gov/irb/2026-48_IRB) · [Missouri bracket indexing](https://revisor.mo.gov/main/OneSection.aspx?section=143.011) · [Federal deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.171) · [Standard deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.131) · [Combined owner allocation](https://revisor.mo.gov/main/OneSection.aspx?section=143.031) · [Private pension guidance](https://dor.mo.gov/faq/taxation/individual/pension.html) · [BLS source gap](https://www.bls.gov/cpi/additional-resources/2025-federal-government-shutdown-impact-cpi-faq.htm)

The annual diagnostic opens a Single or Joint 2027 cash ledger with each owner's account balance and age at the end of 2026. It matches them to the current owner's age, balance and verified accessible portion. Current ordinary income arrives as cash before all modeled taxes. Current bills are entered in whole cents. Opening cash and unpaid amounts stay in decimals throughout funding and payment. The interval search receives opening cash net of taxes and bills carried from 2026, so a fractional cent can affect which cent of withdrawal funds the case. [Annual settlement](../../tools/risk_engine/missouri_annual.py)

The ledger pays prior tax, current tax, prior bills, then current bills. It closes each private account by subtracting that owner's own draw. The resulting 2028 opening carries both account balances, both ages, remaining cash, unpaid taxes and unpaid bills. The standalone routine prices 2027. The two-year forecast below uses its actual 2028 opening to settle the second year. Investment returns, deposits, penalties, changes of filing status and broader sources of income remain outside this diagnostic.

The tests reconcile whole-household cash, both obligation balances and each owner's account independently. One Joint case kept a $0.001 bill shortage through the 2028 handoff. A larger Joint case drew $70,000 and $70,784.89 from the two owners and closed their accounts at $55,000 and $64,215.11. A second case checked that $0.001 of prior Single tax can require the first cent of draw. [Annual and handoff tests](../../tests/test_risk_missouri_annual.py)

#### Missouri two-year forecast

The Python diagnostic settles 2027 and 2028 for the same Single owner or Joint owners. Supply the initial 2027 opening and each year's classified ordinary income, bills, penalty-free access by owner, and draw order. The 2027 closing directly supplies the 2028 opening. Owner IDs and ages must match, and each year's access must fit that owner's actual remaining balance. The 2028 closing records the 2029 opening, with pricing through 2028. Both years retain the ordinary-income scope, standard deduction and $200,000 cap on combined income plus accessible draws. The age range starts at 60, with the separate senior checks below for ages 65 and 66. The case excludes investment returns or income, pensions already in payment, Social Security, credits, transfers and a change of filing status. [Two-year settlement](../../tools/risk_engine/missouri_two_years.py)

The 2027 year uses the published federal tables and the explicitly chosen Missouri bracket forecast. The 2028 planning year holds that forecast chart and the modeled 2026 state limits in nominal dollars. For 2028, supply a decimal index from 1.00 through 1.10. This scales the published 2027 federal deduction, tax bracket thresholds and applicable AMT thresholds. The Missouri standard deduction follows the forecast federal amount. The quote records the year priced and the state and federal source years. Missouri's last confirmed chart for this work remains the 2026 MO-1040ES. [2026 Missouri chart](https://dor.mo.gov/forms/MO-1040ES_2026.pdf) · [Missouri bracket indexing](https://revisor.mo.gov/main/OneSection.aspx?section=143.011) · [Missouri standard deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.131) · [2027 IRS schedule](https://www.irs.gov/irb/2026-48_IRB)

The existing interval proof still applies. The federal index keeps the Joint standard deduction above the nominal state private-pension phaseout start. Below the Single phaseout start, the first federal bracket still bounds the regular tax slope wherever Single state taxable income is positive. The federal rates, state thresholds and rounded Joint share boundaries retain their earlier limits. The search locates state chart changes from the dated quotes and tests every resulting span. [Forecast policy](../../tools/risk_engine/missouri_tax_forecast.py)

In a hand-calculated Joint case, $5,350 of 2027 bills passes into 2028. A 1.025 federal index gives a $34,030 Joint deduction. The plan draws $900 and $1,374.45 from the two owners, pays the overdue and current bills, and closes with $575.55 in the second owner's account. The checks also carry a $0.001 cash surplus and a separate $0.001 tax balance, and they match the Single and both Joint draw orders against every cent near selected thresholds at both federal index limits. [Cash and owner continuity tests](../../tests/test_risk_missouri_two_years.py)

#### Missouri senior owner settlement

The 2027 and 2028 Python quotes and cash searches admit Single or Joint ordinary-income cases with year-end ages 60 to 66. For every owner aged 65 or 66, explicitly confirm the age and Social Security number eligibility for the temporary federal deduction. Supply only the qualifying owner numbers in `confirmed_senior_owners`. Use actual ages at the end of the cash year. Cases that reach 65 under the January 1 tax-age convention fall outside this diagnostic. The remaining limits cover full-year Missouri residents using the standard deduction and their own fully taxable, penalty-free private retirement withdrawals. Opening pensions, Social Security, disability, blindness, foreign income and credits remain outside the senior case. [Federal eligibility](https://uscode.house.gov/us/usc/t26/s151/) · [IRS Tax Guide for Seniors](https://www.irs.gov/publications/p554)

The federal deduction is $6,000 per qualifying owner through the 2028 tax year. Reduce each owner's amount by 6% of household income above $75,000 Single or $150,000 Joint, with a floor of zero. Modified AGI equals federal AGI in this case, including each proposed draw. The temporary deduction reduces regular federal taxable income. Form 6251 adds it back for AMT. Missouri uses federal Form 1040 line 12e, which includes the aged standard-deduction increment. The separate Schedule 1-A amount reaches Missouri through the eligible federal income tax deduction. The Missouri rate chart retains its existing forecast label. [Federal deduction and phaseout](https://uscode.house.gov/us/usc/t26/s151/) · [Federal AMT form](https://www.irs.gov/pub/irs-prior/f6251--2025.pdf) · [Missouri standard deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.131) · [Missouri return lines 12–14](https://dor.mo.gov/forms/MO-1040%20Instructions_2025.pdf)

For Single seniors, require at least $25,000 of ordinary income before a draw. This keeps the search outside the growing private pension deduction range, where a positive state taxable amount can stay flat while federal tax is zero. In Joint, the aged standard deduction still keeps state taxable income at zero through the $32,000 private pension phaseout start. In the remaining intervals, the maximum regular federal marginal increase is 37% multiplied by 1.12, or 41.44%, including phaseout for two owners. The eligible federal deduction can increase by at most 14.504 cents per dollar in a fixed Missouri deduction tier. Within a state tax band and rounded owner share, state taxable income still rises when pension deductions stay flat or fall. State tax increases by at most 9.4 cents per dollar, so available cash increases by at least 49.16 cents per dollar within each interval. The existing splits still capture state bracket jumps, changes in owner shares and changes in the federal-tax deduction tier. [Funding quote](../../tools/risk_engine/missouri_funding.py)

Hand calculations cover Single regular tax, the AMT add-back and Joint cases with one and two eligible owners. The interval tests compare every cent around the Single phaseout start and end and the Joint start in both owner orders. One Single case checks that $100,000 of draws leaves a $0.001 shortage and the next cent covers the bills. In the two-year case, $279.275 of bills carries into the owner's first year at age 65 and the first funded draw is $172.70. The prepared workbook retains ages 60 to 64. Senior worksheet and market-run verification remain open. [Senior cash and tax checks](../../tests/test_risk_missouri_senior_owner.py)

#### Missouri ordered age-65 transition

The private Python adapter reads one prepared **Plan Inputs** case and carries the actual 2027 closing balances, cash, unpaid tax and bills into 2028. Confirm that each owner’s calendar year-end age also applies for federal tax, and confirm eligibility for exactly the owners turning 65 in 2028. The Single case requires $25,000 or more of ordinary wages before any draw. The Joint case can retire and draw from its identified traditional owner, up to the confirmed access limit and actual balance. Working years use zero withdrawals. The 2028 policy indexes the 2027 federal brackets and regular aged standard deduction. The separate federal $6,000 deduction and its phaseout thresholds stay in nominal dollars through 2028. Missouri retains the existing forecast and uses the allowable federal standard deduction. [Federal senior deduction](https://uscode.house.gov/us/usc/t26/s151/) · [2027 federal schedule](https://www.irs.gov/irb/2026-48_irb) · [Missouri standard deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.131)

Supply each owner’s complete 2028 healthcare cash cost in whole cents and confirm that it is separate from the active spending budget and one-time bills. An explicitly confirmed zero is valid. The adapter adds the confirmed amounts to 2028 bills before selecting a draw. Medicare coverage timing and the income-related surcharge depend on facts beyond age, including the start of coverage and the prior tax return. Enrollment, premium and surcharge calculations, detailed healthcare, required distributions, lower-income retired Single, and post-2028 senior pricing remain outside this review. [Medicare coverage timing](https://www.medicare.gov/basics/get-started-with-medicare/sign-up/when-does-medicare-coverage-start) · [Medicare costs and income adjustment](https://www.medicare.gov/publications/11579-medicare-costs.pdf) · [IRS required distributions](https://www.irs.gov/retirement-plans/plan-participant-employee/retirement-topics-required-minimum-distributions-rmds)

In the working Single case, $74.275 of prior bills carries into 2028. The $1,200 of separate healthcare leads to $372.06224 in unpaid 2028 bills. With confirmed zero cost, the same case closes with $827.93776 in cash. The Joint case carries $0.005 of cash and requires a $35,000 spouse-only draw to fund $33,000 of spending and $2,000 of confirmed owner healthcare. When both Joint owners turn 65, the separate federal deduction is $12,000. The 2029 opening records each owner and both obligations. The adapter leaves the source intact. All existing age-60–64 workbook modes produced identical package contents when rebuilt with the same inputs. [Ordered transition tests](../../tests/test_risk_missouri_ordered_age65.py)

#### Missouri prepared age-65 worksheet

The private macro-free worksheet reprices the two selected draws from the ordered transition. It checks the calculated 2027 close against the 2028 opening and adds each confirmed 2028 healthcare amount once to the other current bills. **Missouri 2028** shows the confirmed costs and senior eligibility by owner, the regular standard deduction with its indexed age amount, and the separate federal deduction. The prepared receipt checks both years and the three displayed deduction and AMT amounts against the independent settlement. Both indexed age amounts must fit whole cents. [Build and verify](../../tests/README.md#verify-the-prepared-missouri-age-65-worksheet)

Missouri uses the indexed regular federal standard deduction. The separate $6,000 per eligible owner reduces regular federal taxable income. The AMT calculation starts from ordinary AGI before either deduction and then applies the indexed exemption. The $75,000 cash limit keeps the prepared case at or below the first federal senior phaseout threshold. The 2028 Missouri chart remains a forecast. [2027 federal source](https://www.irs.gov/irb/2026-48_irb) · [Federal senior deduction](https://uscode.house.gov/us/usc/t26/s151/) · [Federal AMT form lines 1a–2a](https://www.irs.gov/pub/irs-prior/f6251--2025.pdf) · [Missouri standard deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.131)

Calc reconciled five prepared cases, including the working Single and retiring Joint fixtures, both Joint owners turning 65, the Single $75,000 phaseout boundary, and six-decimal payroll. It withheld tax, balances and obligations after seven changes to eligibility, healthcare, linked bills, prior bills or the forecast basis. The Joint fixture includes $0.005 of carried cash and $2,000 of confirmed owner healthcare in its $35,000 selected draw. The prior 2027, two-year, three-year and five-year workbook builds retained identical package contents. [Worksheet checks](../../tests/test_risk_missouri_age65_worksheet.py)

Mac Excel saved and reopened the working Single, retiring Joint and two edited fixtures with the same results. For edits to other current bills, use the separate live worksheet below. Modeling Medicare itself requires dated enrollment, an applicable premium schedule and the earlier return used for the income-related adjustment. Lower-income retired Single, required distributions, later senior years, markets and release qualification remain open. Windows remains unverified. [Mac saves](../../tests/README.md#verify-the-prepared-missouri-age-65-worksheet)

#### Missouri 2028 age-65 draw certificate

The private Python certificate fixes the actual 2027 close, the explicit 2028 forecast, each owner’s eligibility and healthcare cost, and the authorized balance. Changing 2028 bills outside healthcare reselects the earliest funded cent or the smallest draw with the least unpaid amount. A retiring Joint case draws from one named owner and has zero wages. Working cases, including the qualified Single case, use zero draws. The complete authorized range and carried cash must fit $75,000. All prior obligations, current bills and current tax must also fit $75,000 at every candidate. [Reproduce the checks](../../tests/README.md#verify-the-missouri-age-65-draw-certificate)

The $75,000 limit keeps the temporary federal deduction fixed during the search and stays below the indexed AMT exemption. Missouri taxable income stays at zero through the $32,000 Joint private-pension phaseout start because the indexed regular standard deduction is already higher. Above that point, the pension subtraction stays flat or falls by at most one dollar per additional dollar of draw. Within each fixed Missouri deduction tier and state tax band, federal tax rises by at most 37 cents per dollar and Missouri tax by at most 9.4 cents. Cash therefore rises by at least 53.6 cents within the interval. The certificate reuses the existing cuts for deduction tiers, pension limits, owner allocation and state tax brackets, with adjacent cents isolated at each cut. [Federal schedule](https://www.irs.gov/irb/2026-48_irb) · [Temporary federal deduction](https://uscode.house.gov/us/usc/t26/s151/) · [Missouri federal-tax deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.171) · [Missouri pension thresholds](https://dor.mo.gov/faq/taxation/individual/pension.html)

The fictional Joint case keeps $2,000 of confirmed healthcare and $0.005 of opening cash. Raising other spending by $0.01 moves its spouse-only draw from $49,999.99 to $50,004.55. When access ends at $50,000.01, it chooses $50,000 and leaves $0.00048 unpaid. Hand-priced cents and the independent ordered settlement agree. At the $50,000 candidate, the reviewed age-65 quote is $826.24 of federal tax. [Certificate and refusal tests](../../tests/test_risk_missouri_age65_intervals.py)

#### Missouri 2028 live age-65 worksheet

In this private macro-free workbook, edit **Other current bills** on **Missouri 2028**. Enter nonnegative dollars and cents outside the confirmed healthcare costs. The sheet uses the actual 2027 closing balances, cash and obligations and adds the confirmed 2028 healthcare costs once. It validates the full authorized range before selecting a draw. Each candidate uses the ordinary aged deduction and the separate federal senior deduction. The final row also checks current taxes and the cash left after both tax and bills against the chosen candidate. [Build and verify](../../tests/README.md#verify-the-live-missouri-age-65-worksheet) · [Federal senior deduction](https://uscode.house.gov/us/usc/t26/s151/) · [Missouri federal-tax deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.171)

Calc reconciled the first funded draw on both sides of the $50,000 cliff and the least unpaid case when access ended one cent above it. It also matched a working Single case and a retiring Joint case with two newly eligible owners. Results were withheld for changed eligibility or healthcare, a changed interval boundary, detached cash or healthcare links, malformed spending, and changed selected tax or draw. [Live worksheet tests](../../tests/test_risk_missouri_age65_live_worksheet.py)

Mac Excel saved and reopened four fictional live age-65 worksheets. Three checks matched the spouse draw and 2029 opening. The omitted healthcare case withheld the 2028 results. [Mac evidence](state-expansion-plan.md#missouri-live-age-65-mac-evidence)

The shared workbook still needs a dated age-65 continuation and state-switch checks. Medicare calculations, lower-income retired Single, later senior years, market trials and public release remain open. Windows remains unverified.

#### Missouri shared age-65 donor

The age-65 compiler can prepare a separate two-year calculation package from a staged macro-free shared workbook. It verifies the original five-state preview and each Plan Inputs relay. The selected scenario must use literal Missouri and Single or Joint. The donor records the exact source digest and validates the captured dates and scenario entries. Use the matching shared mount to see the worksheet results.

The 2027 close uses fixed working-year spending. A Joint case that enters retirement in 2028 can edit its retirement spending on **Plan Inputs**. The second year adds captured one-time expenses dated 2028 once before adding separately confirmed healthcare. Working Single keeps the same captured budget in both years. The sheets end in 2028. [Donor checks](../../tests/README.md#verify-the-shared-missouri-age-65-donor)

#### Missouri 2029 senior continuation

The separate 2029 forecast carries the cleared 2028 cash, unpaid tax and bills, and each named retirement balance. A Joint spending edit reselects 2028 and then uses the resulting balance to cap 2029 access. The same retirement budget applies to both years. Each year adds only its dated one-time expenses and confirmed owner healthcare. Working Single uses fixed wages and spending and has zero withdrawals.

The temporary federal senior deduction applies through 2028 under current law. The 2029 forecast retains the indexed ordinary aged standard deduction for eligible owners and sets the separate temporary deduction to zero. Missouri uses the allowable federal standard deduction. The 2029 forecast uses a separate cumulative index from the published 2027 federal schedule and the named Missouri forecast, which uses 2026 rates and modeled limits. The Missouri Department of Revenue lists 2026 as its latest estimated income tax schedule. [Federal temporary deduction](https://uscode.house.gov/us/usc/t26/s151/) · [Federal ordinary age deduction](https://uscode.house.gov/us/usc/t26/s63/) · [Missouri standard deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.131) · [Estimated tax forms](https://dor.mo.gov/forms/index.php?formName=MO1040ES)

The independent tests carry 2028 fractional cash and bills into 2029, reprice the first funded cent after the $50,000 cliff, and check the named balance when it limits access. The separate donor requires confirmed 2029 tax ages, explicit current owner healthcare, the exact source digest, and agreement between the original 2028 close and independently calculated cash, arrears and owner balances. Missing or changed evidence withholds the affected calculation. [Continuation tests](../../tests/test_risk_missouri_2029_age65.py)

Each later year needs its own effective-date policy check, verified index and state basis, owner ages and healthcare, and a new certified draw range from the verified preceding close. Confirm the active Plan Inputs horizon, date-specific expenses and the refusal of unsupported withdrawals before extending the worksheet. Mac Excel, Medicare calculations, required distributions, native trials and public qualification remain open. Windows remains unverified.

#### Missouri aged forecast through 2031

The separate five-year forecast adds explicit 2030 and 2031 cumulative federal indices against the published 2027 federal schedule. It keeps the same nominal Missouri forecast and modeled 2026 limits. Each year requires confirmed owner tax ages through 68, exact owner healthcare and account access. In the reviewed Joint transition, the retirement budget applies to each retired cash year. Each year adds only its own captured one-time expenses and healthcare. Working Single keeps the reviewed wages and budget with zero draws. [Independent checks](../../tests/test_risk_missouri_aged_horizon.py) · [Federal ordinary age deduction](https://uscode.house.gov/us/usc/t26/s63/) · [Missouri estimate basis](https://dor.mo.gov/forms/index.php?formName=MO1040ES)

Each new annual search clips certified access to the named owner’s actual preceding balance. It preserves fractional cash and carries unpaid tax and bills separately. The dated receipt checks the preceding balance, cash and liabilities against the selected draw, current tax and payment order. A failed receipt withholds the current and dependent years. The ordinary aged federal and Missouri deductions continue and the separate federal enhancement remains zero under current law. The final 2032 opening carries balances and liabilities. [Temporary federal deduction](https://uscode.house.gov/us/usc/t26/s151/) · [Missouri standard deduction](https://revisor.mo.gov/main/OneSection.aspx?section=143.131)

Before native trial admission, freeze the scenario and dated policy receipts at the start of the batch. For each path and cash year, apply matched returns and inflation to the correct owners and spending, then certify the reachable owner draw range and settle each liability in order. A market path must preserve the approved medical and income scope or withhold its batch. Compare a zero-shock path with the independent annual settlement. Reconcile matched trial and stress receipts, cutoffs and shortfall dates against independent paths. Use verified batch state transitions for staging, publication, invalidation and saved inspection. Confirm Mac Excel on the exact native package. The deterministic workbook leaves these gates open. Windows remains unverified.

#### Independent Missouri five-year market path

The private Python bridge binds the exact Plan Inputs source, selected scenario, filing profile, named traditional IRA and confirmed dated cash and tax facts. It supports the reviewed retiring Joint and working Single arrangements from 2027 through 2031. The source must end in 2031. A path supplies net simple returns for that IRA and household inflation by year. Rates use Decimal values with up to 12 decimal places, from −100% to +100%, and inflation must exceed −100%. Original policy receipts and owner eligibility apply throughout the path. [Path implementation](../../tools/missouri_market_path.py)

In each year, compound the annual inflation rate before funding. Apply the resulting price index once to the base spending and dated one-time expenses, and round each resulting amount to cents. Keep confirmed healthcare, wages, tax tables and prior obligations in their reviewed nominal dollars. Settle taxes and bills from actual opening cash and the accessible portion of the named IRA. Then apply the net portfolio return to the remaining IRA, round its closing balance to cents and carry it forward. Preserve fractional cash, unpaid tax and unpaid bills separately. This matches the common model's draw-before-return order. [Common annual calculation](../../tools/risk_engine/annual.py)

The bridge retains the $75,000 eligible cash and obligation limits and the $1 million IRA balance limit. When a later year exceeds scope, the whole path is withheld. Zero rates reproduce every economic field of the independent base. A hand-priced loss in 2028 pays that year's bills before exhausting the IRA, then starts the 2029 funding year with no IRA access and $0.005 of cash. [Path checks](../../tests/test_risk_missouri_market_path.py)

The next workbook gate is to bind the actual selected shared trial to a dated path receipt, reconcile its rate units and cent rounding, and verify its year-by-year nonzero result in Excel. Keep Missouri common market results and saved batches unavailable during that work. Native qualification requires independent matched paths and stresses, a verified atomic batch and stale-result handling, and Mac Excel verification. Windows remains unverified.

#### Independent evidence for Missouri fixed trial 1

Use the exact approved shared source and the matching aged donor. A separate recalculated calibration supplies years, annual inflation and traditional IRA returns from **Market_Paths** columns A, F and AB, rows 7–11. Fixed selector 1 must be active. The opening-year row is outside the cash calculation. The independent compiler normalizes rates to 12 decimal places and prices the five years using the Missouri path bridge. [Path evidence compiler](../../tools/missouri_trial1_proof.py)

The compiler writes a sealed donor. Mount it into the same recalculated private calibration to see **Missouri Fixed Trial 1** after recalculation. The mount checks the approved calibration and donor hashes and verifies that both files identify the same shared source and aged donor. The inspection uses the calibration's existing market formulas and leaves the shared market runner disabled. [Mount and verify](../../tests/README.md#verify-the-missouri-fixed-trial-1-evidence-compiler)

The worksheet evidence compares the original common market expressions and actual rate values. Excel may display an implicit intersection marker on the scalar `INDEX` lookups in the IRA return formula. The structural check normalizes that spelling only in column AB. It still requires the original lookups and all other operations. The formulas reprice each independently selected owner draw and check all five years' dated amounts, ages, owner access, taxes, spending and separate cash and liability balances. Post-return IRA balances feed the next year's opening. One failed check withholds the whole inspection ledger. Rebuild the review for changed inputs. Mac Excel and native market qualification remain open. Windows remains unverified.

#### Private Missouri 2032 Joint continuation

The independent 2032 check replays the approved 2027–2031 Joint example with zero investment returns and inflation. It carries the actual 2031 closing IRA balances, cash, unpaid taxes and unpaid bills. Both owners remain retired and reach ages 68 and 69. It requires the original workbook, filing profile, named IRA owner and dated facts. The forecast indexes the named 2027 federal schedule and retains the reviewed nominal Missouri chart. [Annual continuation](../../tools/missouri_2032_joint.py)

The modeled 2030 Joint income must agree with the supplied Medicare lookback. Each owner has separate 2032 premium, surcharge and other medical amounts. The check adds a dated 2032 expense once, prices available withdrawals from the spent-down IRA, and carries exact cash and liabilities into the next year. Its existing $75,000 scope and exclusions for required distributions and a survivor change still apply. [Run the checks](../../tests/README.md#verify-the-private-missouri-2032-joint-continuation)

#### Private Missouri 2033 Joint continuation

The independent retained-IRA path starts from the actual 2032 Joint closing cash, debts and owned IRA. Both owners remain retired and reach ages 69 and 70. The forecast keeps the same state chart, uses the modeled 2031 Joint income for the verified zero-surcharge Medicare band, and admits only the checked owned IRA before its required distributions start. Independent tests price the first funded withdrawal to the cent and check its predecessor. [2033 cash continuation](../../tools/missouri_2033_joint.py)

#### Checked Missouri owned IRA withdrawals

The required withdrawal check binds the chosen owner's birth year, filing, source workbook and literal Uniform Lifetime Table to the dated cash path. The owner’s actual prior nominal closing IRA balance determines the minimum. Round up to the first whole cent that covers it. The cash search starts at that cent and withholds a result if actual access is insufficient. The approved scope covers an owned IRA using the Uniform Lifetime Table. [Withdrawal checks](../../tests/test_risk_missouri_required_distribution.py)

#### Later Missouri Joint IRA and cash carry

The fixed-spending path starts from the verified 2033 Joint close and checks the exact source and preceding ledger before it advances. Each year reprices the available IRA withdrawal, applies the required minimum to the same owner’s prior nominal balance, and applies that year’s investment return after the draw. The path uses each year's own dated tax index, medical costs and two-year income lookback. After the IRA is depleted, it still pays bills from remaining cash and carries unpaid tax and unpaid bills separately through primary age 105. [Later cash path](../../tools/missouri_later_ira.py)

#### Linked Missouri 2032 and 2033 cash worksheets

The private two-year workbook reprices the reviewed Joint case in connected worksheets. The 2033 opening IRA, cash and unpaid amounts come from the guarded 2032 closing cells. If the audited 2032 inputs or tax evidence change, the 2033 sheet withholds the draw and closing balance. The workbook ties both years to the same fictional source and tax tables. [Worksheet checks](../../tests/test_risk_missouri_2033_cash_workbook.py)

#### Linked Missouri required withdrawals

The private worksheet extends the retained Joint IRA from the verified 2033 close through the first two required withdrawals. The required draw formula uses the previous worksheet’s actual closing owner balance in cents and the checked divisor in tenths. Editing a prior-year input or replacing the required draw formula with a number withholds that year and every dependent close. The linked price carries the reviewed annual inflation. The cash calculation uses the exact-cent living and one-time costs priced from that forecast. Changing the price formula, the recorded costs, or how the worksheet adds them withholds the affected close. The same split-cash worksheet can continue after depletion. The dated tax search retains its narrower certified range, while the unpaid cash ledger uses the wider split amounts. [Worksheet checks](../../tests/test_risk_missouri_later_cash_workbook.py)

#### Missouri named market donor

The macro-free donor verifies the source, dated facts and active filing before it authors the cash worksheets. It binds the selected market and random-number rows to the common input selector and preserves the original formulas. The fiscal sheets reselect withdrawals from the preceding year’s actual owner balance. The same donor structure supports all 1,000 selected fixed trial positions; it can withhold the whole inspection when a date, formula or cash row fails. [Donor authoring checks](../../tests/test_risk_missouri_reusable_trial.py)

The private named worksheet checks each year’s price from the prior price and current inflation, starting at 1. It also checks the authored price formula. Replacing the price with a saved value or a different formula withholds the ledger.

#### Authenticated Missouri fixed market inputs

The fixed market provider binds the workbook and aged donor, active state and filing, selected owner, seed, and the original market formulas before pricing a named path. A saved reusable inspection must report the same rates and random words as the independently sampled tape. The focused receipt accepts up to 25 named checks. The verified sampler covers all 1,000 enabled selector positions used by the larger paired analysis. [Fixed input checks](../../tests/test_risk_missouri_fixed_batch.py)

#### Missouri paired inputs through age 105

The paired market provider uses the same authenticated rates and random words on each fixed and flexible pair. It binds the spending rule, chosen stress IDs and reviewed gross medical costs to that request. All 33 standard stresses have a separately typed retirement tape. The tests regenerate all 1,000 random streams through primary age 105 and verify that each checked extension retains its original market rows. [Paired market checks](../../tests/test_risk_missouri_market_trials.py)

#### Missouri two-year prepared workbook

The macro-free workbook reprices the prepared Single or Joint draws independently. Open **Missouri 2027** for the first settlement, then **Missouri 2028** for the opening and second settlement. The 2028 sheet links the year, filing profile, owner ages, both private balances, cash, unpaid tax and unpaid bills to the 2027 calculation. The linked cash and obligations retain the settlement's $0.00000000001 units. The final closing records the 2029 opening. [Rebuild and verify](../../tests/README.md#verify-the-two-year-missouri-workbook)

The 2028 federal formulas scale the displayed 2027 source values by the recorded index. The workbook supports up to three index decimals and requires all resulting federal dollar amounts to land on whole cents. For the current source table, 1.024 fits and 1.025 creates half-cent Single thresholds. The worksheet also keeps the existing $75,000 cash and obligation boundaries. **Prepared Evidence** compares the literal and linked inputs, tax tables, owner draws and closing balances with the independent case. Changed facts or a different calculation withhold the dated results. Update the source JSON and rebuild to use different facts.

Calc checks four fictional cases. Joint carried $5,350 into 2028, drew $900 and $1,378.37, paid $0.20908745 of Missouri tax and closed the second account at $571.63. A Single case carried $0.005 of unpaid 2027 bills and selected a $0.02 2028 draw with $0.017136 left unpaid. The exact-payment case used the $0.001 cash from 2027 and drew nothing in 2028. The last case carried $0.001 of unpaid tax and settled it with a $0.01 draw in 2028. The saved copies also withheld results in both years across eight edits to facts, date, balance, draw, index or chart. Mac Excel verification, wider tax and workbook coverage, longer projections, market trials and public release remain open. Windows remains unverified. [Worksheet checks](../../tests/test_risk_missouri_two_year_worksheet.py)

#### Missouri ordered workbook reader

The first cash year can now read the shared **Plan Inputs** on a disposable ordered workbook. The Python adapter requires a literal `MO` in the selected scenario, 2026 opening year, Single or Joint and an explicit 2027 Missouri forecast. It reads the selected literals through the verified editor links. It derives federal rate increments from the reviewed tax table formulas and their source literals. The workbook digest identifies the exact bytes read. Public state selection, calculation and market admission use their existing contracts. [Ordered reader](../../tools/risk_engine/missouri_ordered_inputs.py)

The opening pre-tax balance belongs to the person named in **Traditional account owner**. The caller confirms the amount of that account accessible without penalty. The 2027 working phase follows the workbook's retirement age, and voluntary draws require the retired phase. Working Single wages belong to the primary person. Working Joint uses the workbook's convention of primary wages for one earner or the literal primary wage share for two earners. Each wage share must give exact cents. The adapter prices federal payroll using each owner's wages and the published SSA cap. The cash year uses the spending budget for its phase and all literal 2027 one-time expenses. [Social Security cap](https://www.ssa.gov/oact/cola/cbb.html) · [Federal payroll rates](https://www.irs.gov/taxtopics/tc751) · [Additional Medicare tax](https://www.irs.gov/taxtopics/tc560)

Confirm actual 2027 year-end ages, full-year Missouri residence and the standard deduction. The year-end ages must agree with the selected plan's first-year ages. The reviewed case uses covered employee wages, confirmed fully taxable personal retirement withdrawals, zero opening liquid cash and arrears, and the senior eligibility rules above when applicable. Confirm these facts through `cash_and_tax_scope_confirmed`, including absence of unpriced tax adjustments, credits, exempt wages or other commitments. The adapter requires zero wage growth and inflation, balances outside the one pre-tax account, healthcare charges outside the active spending budget, other income, contributions, housing adjustments, care, conversions, required or scheduled distributions, and loss carryforwards. Joint survivorship stays off. The receipt records the 2027 settlement before investment returns. A complete 2028 opening, additional owner accounts and a workbook calculation remain separate work.

The tests read disposable copies of the actual ordered package. They check Single spending plus a dated expense, Joint wage attribution and payroll, and a retired Joint draw from the spouse's account. The rejected cases include missing owner or wage share, a fractional-cent split, changes to the workbook links or federal table, date mismatches and unsupported inputs. [Verify the ordered reader](../../tests/README.md#verify-the-missouri-ordered-reader)

#### Missouri ordered workbook review

The macro-free review copies the ordered **Plan Inputs** positions from a disposable source and reprices the selected 2027 draw on **Missouri 2027**. Use the prepared scenario and select **MO** on **Plan Inputs**. Both tabs show the current review status. Choosing another state or scenario withholds the financial results. Returning to the prepared selection restores the result when the captured facts and the worksheet calculation match. Rebuild from the source plan after changing a reviewed assumption. [Rebuild and verify](../../tests/README.md#verify-the-ordered-missouri-review)

The review reads wages, spending and the opening pre-tax account from the captured ordered cells. It allocates wages and the opening balance to the relevant owners. The workbook calculates federal payroll from those wages, carries six decimal places in dollars and independently applies the forecast Missouri chart and published federal income schedule. **Prepared Evidence** records the source workbook SHA-256, source layout and scenario, assumptions and independent closing comparisons. The portable workbook covers ages 60 to 64 and the existing $75,000 cash and obligation limits. The outcome closes the 2027 cash year before account returns. [Review builder](../../tools/missouri_ordered_review.py)

Calc verified four cases from the ordered workbook, including a Single $525 draw, working Joint payroll of $3,060, a $1,000 draw from a spouse-owned account, and $1,270.053765 of federal payroll. It withheld results across nine state, selector, assumption, chart and selected-draw edits, including text pasted into wages. Restoring MO restored the saved result. The native release workflow and multi-year trials require separate qualification. Windows remains unverified. [Calc cases](../../tests/test_risk_missouri_ordered_review.py)

#### Missouri live ordered two-year review

The separate macro-free review recalculates the 2027 and 2028 Single or Joint cash years from **Plan Inputs**. Select **MO** in the prepared scenario. The active spending budgets can change in the workbook. The captured wage, owner, policy and other facts require a rebuild after a change. One-time expenses retain their reviewed dates. **State Details** shows which schedules are published or forecast, the source checksum, the 2028 federal index and the confirmed access limits. [Build and check](../../tests/README.md#verify-the-live-two-year-missouri-review)

Each year checks every cent up to $25 of available retirement funds. The 2028 opening takes the 2027 calculated owner ages, balances, cash, unpaid tax and unpaid bills without rounding that carry. The second year can draw up to the smaller of the confirmed limit and the same owner's remaining balance. Both years require ages 60 to 64, ordinary income, and the existing $75,000 cash and obligation limits. They use zero inflation for wages and bills and show the accounts before investment returns. [Review builder](../../tools/missouri_ordered_two_years.py)

The 2027 federal income schedule is published. Missouri uses its explicit 2027 chart forecast based on 2026 rates and the October 2025 CPI-U assumption. The 2028 forecast holds the state chart nominally and applies the recorded federal index to the published 2027 federal amounts. The worksheet requires whole-cent indexed thresholds. Federal employee payroll rates carry into 2028. The $75,000 cash limit keeps wages below the 2027 Social Security wage cap. [Federal schedule](https://www.irs.gov/irb/2026-48_IRB) · [Missouri chart basis](https://dor.mo.gov/forms/MO-1040ES_2026.pdf) · [SSA wage cap](https://www.ssa.gov/oact/cola/cbb.html)

Calc matched three starting cases to the independent model. In Single, changing the retirement budget from $10 to $7 lowered unpaid 2027 bills from $5 to $2. The 2028 draw fell from $10 to $9 and left $1 in that account. The retiring Joint case carried $0.005 cash and withdrew $15 only from the spouse's account. The working Joint case exercised the 2028 indexed federal income schedule. Calc also withheld both years for a state switch or an invalid owner, budget or forecast edit. Windows remains unverified. [Calc evidence](../../tests/test_risk_missouri_ordered_two_years.py)

#### Missouri live ordered withdrawals at larger balances

The `--large-range` review uses the same two dated settlements, active budget edits and account carry. It supports confirmed withdrawals up to $75,000 while keeping the same cash, income, obligation and ordinary-income limits. A working year has zero access. A retired year uses one confirmed traditional account owner. The 2028 search also limits access to that owner's actual remaining 2027 balance. The original $25 exhaustive review remains available. [Build and verify](../../tests/README.md#verify-the-larger-live-missouri-range)

The independent search supplies the tax intervals for each year's entire authorized range. Spending and carried cash change the margin by a fixed amount within each interval. This preserves the interval proof and leaves the tax thresholds fixed. The review isolates one cent on either side of a boundary. The smallest tax or income change needed to reach the next interior cent exceeds floating-point error at the admitted balances. For positive draws, all income belongs to the one retirement account owner. [Certificate and search](../../tools/missouri_ordered_intervals.py)

The worksheet quotes the eligible endpoint of each interval after applying the current account limit. Within an interval, cash rises with the draw. The combined quoted tax also stays flat or rises. In the growing private-retirement deduction range, any decrease in Missouri tax is smaller than the increase in federal tax. This lets the endpoint check bound tax due across the interval. The worksheet bisects the earliest interval that covers the bills. When every endpoint is short, it selects the earliest endpoint with the smallest unpaid amount. Changes to the forecast, owner or captured interval bounds withhold results.

Calc verified an exact $50,000 Single draw followed by a drop in the cash margin at the next cent. Raising spending by $0.01 selected $50,021.16 and left $19,978.84 accessible to the next year. With the first-year amount capped just beyond the threshold, the review selected $50,000 as the least unpaid draw. It also repriced an edited Joint budget with a spouse-only withdrawal above $35,000. The $70,000 Single fixture uses 59 worksheet tax quote rows per year for a range with up to 7,000,001 possible draws. The larger search matched the exhaustive worksheet at small balances after a live edit. [Calc and independent cash comparisons](../../tests/test_risk_missouri_ordered_large_range.py)

#### Missouri live ordered third cash year

The separate third-year review requires a named 2028 policy, a 2029 federal index and a confirmed 2029 access limit. Each federal index applies directly to the published 2027 dollar amounts. The 2029 index must be at least the 2028 index and at most 1.10. Both must leave the worksheet's federal thresholds in cents. Missouri holds the named forecast chart and its modeled limits in nominal dollars through 2029. Confirmed future Missouri tables, projections after 2029 and older ages require their own qualification. [Federal source](https://www.irs.gov/irb/2026-48_irb) · [Missouri chart basis](https://dor.mo.gov/forms/MO-1040ES_2026.pdf) · [Missouri indexing statute](https://revisor.mo.gov/main/OneSection.aspx?section=143.011)

The third year starts with the actual 2028 closing account owner and balance, cash, unpaid tax and unpaid bills. Each owner's age must stay from 60 to 64 across all three years. The 2029 search uses the same confirmed sole account owner and caps access at that person's remaining balance. The three searches keep the existing $75,000 cash and obligation limits. Active budget edits trigger reselection across the complete chain and each one-time expense stays in its own year. **State Details** labels the published and forecast values for all three years. The final close records a 2030 opening. [Build and verify](../../tests/README.md#verify-the-third-missouri-cash-year)

Calc matched four starting cases and a live spending edit. A 2029 Single one-time cost produced $16,300 of bills and a $21,700 closing account. Joint cases verified the spouse-owned draw after two working years and $514 of 2029 federal tax on $40,000 of wages at index 1.050. The checks also cover arrears, ineligible ages, state changes, edited policy and a replaced opening formula. Both existing two-year modes produced identical workbook package parts when rebuilt from the same inputs. [Third-year checks](../../tests/test_risk_missouri_ordered_third_year.py)

#### Missouri private ordered forecast calendar

The private compiler adapter reads a fictional ordered workbook, the confirmed 2027 owner facts and a calendar starting in 2028. Each consecutive cash year needs an explicit federal source year of 2027, a cumulative index and a separate confirmed access limit. Apply each index directly to the published 2027 federal schedule. Indices must stay level or rise and remain from 1.000 through 1.100, with a maximum of three decimal places and federal thresholds at whole cents. Missouri holds the same explicit 2027 bracket forecast and the modeled 2026 state limits in nominal dollars across the calendar. The forecast uses the named October 2025 CPI-U assumption and the 2026 rate basis. [Published 2027 federal schedule](https://www.irs.gov/irb/2026-48_irb) · [2026 Missouri rate basis](https://dor.mo.gov/forms/MO-1040ES_2026.pdf) · [Missouri indexing and rate statute](https://revisor.mo.gov/main/OneSection.aspx?section=143.011)

The adapter keeps the ordered reader's ordinary-income Single and Joint limits. Both owners must be 60 to 64 in every cash year. The earlier one-owner retirement rule and $75,000 cash and obligation limits still apply. Each year starts from the actual prior close, with the same owners and separate balances, cash, unpaid tax and unpaid bills. In retirement, eligible access is the lesser of the confirmed limit and that owner's remaining balance. Each one-time expense stays in its assigned year.

The adapter binds its records to the source file hash, workbook layout version and scenario number. The compiler can use the captured physical input values, annual budget cell, tax source years, and certified draw intervals through the original owner's authorized balance. A live calculation must clip those intervals at the actual balance carried into each year. The independent settlement supplies a comparison for every year. [Adapter](../../tools/missouri_ordered_horizon.py)

The five-year Single fixture reaches $10,300 in unpaid bills after its account is depleted in 2031. Removing 2030 access carries $16,100 of unpaid bills into 2031. The larger draw in 2031 adds $374 of federal income tax, so unpaid bills rise to $10,674. The Joint fixture carries working cash through 2029 and takes both retirement draws only from the confirmed spouse's account. Its 2031 close has $7,693.041425 in unpaid bills and no tax payable. A Joint case that works throughout verifies $427.68 and $348 of federal tax in 2030 and 2031, respectively. The fixtures verify the 2032 opening and include separate refusal checks for changed sources, missing dates or limits, invalid indices and unsupported facts. [Fictional fixtures](../../tests/fixtures/missouri_ordered_horizon.json) · [Reproduce the checks](../../tests/README.md#verify-the-private-missouri-forecast-calendar)

#### Missouri private live forecast workbook

The separate macro-free compiler builds one settlement tab per confirmed cash year from the calendar. **Plan Inputs** allows edits to the active spending budgets. Each year selects the earliest funded draw, or the smallest draw with the least unpaid amount, using certified intervals clipped to the actual opening owner balance. The opening includes prior cash, tax and bills separately. Use **State Details** to check each federal index, annual access limit and the held Missouri forecast. The visible scope remains Single or Joint, ages 60–64, wages and one confirmed traditional account. [Build and verify](../../tests/README.md#verify-the-private-live-missouri-workbook)

Calc repriced all five cash years in four fictional cases. Owner age, draw cents, access, and closing balances match the independent settlement exactly. Taxes, payments and carried cash and debts match within $0.00000001. Changing the Single retirement budget from $16,000 to $15,800 recomputed all five years and lowered its 2031 unpaid bills to $9,300. Changing the state, filing profile, 2030 access, 2031 year or index, or entering a fraction of a cent in a budget withholds results. An overwritten 2030 opening formula withholds 2030 and 2031. Restoring Missouri after switching to Florida restores the matching results. [Calc comparison](../../tests/test_risk_missouri_ordered_horizon_workbook.py)

The two prior two-year modes and the third-year mode produced the same workbook package contents on matched inputs. Mac Excel saved and reopened four fictional private live workbooks and verified all 20 cash years. Broader ages and income, official state updates, market runs and public release require their own verification. Windows remains unverified. [Saved Mac checks](../../tests/README.md#verify-the-private-live-missouri-workbook)

#### Missouri proposed-draw worksheet

The macro-free developer worksheet accepts literal 2027 inputs for the guarded ordinary-income Single and Joint cases. Each participating owner is 60 to 64 in the cash year. Enter their opening balance, penalty-free access and proposed draw. If the second owner draws, the first owner must use their full accessible amount. The entry check also requires a full-year resident confirmation and the standard-deduction scope. The worksheet applies the sourced federal schedule and an explicitly supplied Missouri chart forecast. [Build and check the worksheet](../../tests/README.md#verify-the-missouri-proposed-draw-worksheet)

Money calculations use values in cents, mills, and finer integer units through $0.00000000001. The current available cash, combined taxes due and combined bills due each have a $75,000 limit to stay within spreadsheet integer precision. Payables and cash carry inputs allow three decimal places. Proposed draws and opening private balances use whole cents. The worksheet reports the signed cash result as **Cash left**, **Exactly covered**, or **Shortfall**, and shows unpaid tax and bills separately. The 2028 opening carries each owner's age and balance, cash and debts. It does not price 2028 tax.

Calc reconciled 15 valid fictional inputs, including adjacent cents at the federal-deduction, state chart and Joint allocation boundaries. The checks cover first-owner access, 0% and 100% shares, exact payment and genuine margins of $0.001. At the independently selected draws, it matched both owner balances and ages in the 2028 opening. It withheld the case sheet's financial outputs for nine invalid input edits. Further tax coverage, Mac Excel and release qualification remain open. [Worksheet and handoff checks](../../tests/test_risk_missouri_worksheet.py)

#### Missouri automatic workbook draws

The automatic developer worksheet verifies the same 2027 ordinary-income inputs for Single or Joint. It checks every cent from zero through the accessible total, up to $25. The first owner draws first and the second draws only after the first owner's accessible balance is exhausted. Quotes and the final payment ledger use the same forecast chart and integer currency units as the proposed-draw worksheet. The total cash and all obligations at every eligible candidate must each be within $75,000.

The worksheet selects the smallest funded draw when a quoted margin is zero or higher. If every candidate is short, it chooses the smallest draw with the best margin. This preserves cases where a later draw has less available cash. The dated opening uses the selected owner amounts directly. The input check calls out a selected draw formula that is missing or displays a value different from the selected amount.

Calc matched the independent first funded or least unpaid result in nine cases. Single recovered at $21.18 after a federal deduction cliff. The same case with just $0.06 accessible selected $0.02 as its smallest shortfall. A Joint case selected $0.55 when the primary owner drew first and $0.03 when the spouse drew first. The $25 cases checked the 2,501st candidate. The worksheet withheld closure in four refused cases. [Reproduce the checks](../../tests/README.md#verify-automatic-missouri-draws)

Before public workbook qualification, reconcile the official 2027 Missouri rate chart and limits when available. Extend the explicit 2028 planning basis to the later projection years and identify the effective dates, inflation assumptions and source years. Extend live formula selection to practical account balances and verify each active breakpoint. Carry the owner identity through the changing ages, pension and Social Security rules, signed investment income, distributions and any survivor year. Then verify the worksheet and Python results on the complete multi-year workbook, the saved market batch and the matching report. Windows remains unverified.

#### Missouri prepared interval workbook

The Python interval search selects the first funded or least unpaid draw from each owner's accessible cents using the chosen order. It can prepare a macro-free workbook for Single and Joint ordinary-income cases when ordinary income plus all accessible draws fits the $200,000 scope. The selected draw must also fit the worksheet's $75,000 limits for available cash, due tax and due bills. The file keeps the earlier explicit 2027 Missouri chart forecast and the published federal schedule. [Rebuild and verify](../../tests/README.md#verify-prepared-missouri-draws-at-larger-balances)

The worksheet compares every case input and the displayed forecast basis with the prepared facts. It independently reprices the selected cents from the recorded owner balances. It checks owner draw cents, cash direction, opening year, ages and account balances exactly. Taxes, both owners' taxable income and the closing cash and obligations reconcile within $0.00000001 to allow for numeric representation between engines. This comparison leaves the integer cash test and the Python selection precision intact. A fact or quote mismatch withholds the displayed results. Changing facts requires preparing a fresh workbook.

The receipt shows the ranges visited by the interval search, their two endpoint margins, the selected margins and the preceding cent when one exists. For $20,000 of accessible Single savings, the margin drops from −$0.005 at a $0.02 draw to below −$17.63 at $0.03. The first funded draw is $21.18. Calc also reconciled both $16,000-access Joint orders. They chose the same $13,079.95 household draw with different owner balances. A $10,000-access unfunded case verified the least unpaid result after the entire domain. Tests withheld results after changes to the owner wages, owner order, entered draw, forecast label or a tax chart base. [Receipt checks](../../tests/test_risk_missouri_interval_worksheet.py)

The prepared workbook supports practical balances in the guarded 2027 case. The separate two-year prepared workbook extends repricing through 2028. Formula-only reselection at larger balances, added income and ages, official 2027 state table validation, later projection years, and native workbook qualification remain open.

## Market paths, execution and publication

1. Hold the validated scenario and risk settings fixed for a run. Derive random draws by the existing `xoshiro128**` and Box–Muller stream with stable trial IDs. Apply the correlation factor, chosen return convention, optional inflation dynamics and each account mix. Preserve stable first-100 IDs and return sequences when moving from 100 to 1,000 pairs with otherwise identical inputs. Fixed and flexible members of a pair receive identical markets and prices. Reuse a fixed result only after the existing proof excludes a possible flexible cut for the whole path. Run all 33 named stresses and keep them out of the random success-rate denominator. [Random formulas](../../tools/native_random.py) · [Independent market paths](../../tools/risk_engine/native_paths.py)
2. At start, snapshot the verified active assumptions, relevant Excel settings, protection, inspection selection and last complete batch. Reject re-entry. Stage outcomes under the run identity and provide progress at safe yield points. Verify trial IDs, counts, current assumptions, annual closings, representative path identities and report values before committing the complete set. Rank the fixed random trials by ending real balance ascending, first shortfall age ascending with missing last, largest unpaid balance descending, and trial ID ascending. Use the existing nearest-rank positions near the 10th, 50th and 90th percentiles. Compute annual percentile bands across paths and present representative ledgers as complete individual paths. [Runner](../../tools/vba/RunMarketRisk.bas) · [Capture schema](../../tools/native_capture.py)
3. Derive visibility from the outcome and signature. New or edited inputs yield missing or stale results. Invalid inputs direct users to their settings. An incomplete saved batch directs users to rerun. During a run, show progress in place of a current batch. On success, expose only a complete and matching batch. On cancel or error, restore workbook state and Excel settings, retain the prior batch for inspection, and mark the attempted run cancelled or failed. Retry starts from a fresh snapshot. A previously complete batch can be current again when matching inputs are restored and no blocking execution state remains. [Result status](../../tools/native_results.py) · [Restoration acceptance](../../tests/native_excel_acceptance.py)
4. Keep Explore at 100 pairs, Final at 1,000, and retain the current custom range. Use a single validated count and seed, complete all stresses in each mode, and label completed mode/count in Summary and PDF. Keep default and stress results auditable when changing view. Users can continue to inspect and refresh saved workbooks in their original version. [Risk guide](../risk-analysis.md)

#### Mac Excel review workbook evidence

Mac Excel 16.115.26112215 recalculated, saved and reopened four fictional cases on November 30, 2026. It matched the Single withdrawal and remaining balance, working Joint payroll and closing tax reserve, the spouse-only retirement withdrawal, and fractional payroll. Selecting FL in the Single workbook withheld the calculated result and showed “Choose MO on Plan Inputs.” Restoring MO recovered the same result. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| mo-single | `c1805981cbb6f9496e590a88bed3160f160afe8350477b9ae91cbe7705f70abd` | `3323b7e8da87c55eaf8e8b21ab17f56fcf0b052c0fa6f237ab5dc4bd3f43eca1` |
| mo-working-joint | `3536f4a7928d3432d5b22e52dfe0931a9c2ed18a9f36e3c672e65b82f561813d` | `6add23c1880ea179453b1b5826f250554e6c8230489706b7d5d163801cff0257` |
| mo-spouse-owner | `a3095979cebf50203fef0394ef001e1311391b03e8719b277e20fa759fd1269e` | `997bbcd5ff9f700e5f3ee6507f9ab5212c348a6404f148c369ec6d8220a8376f` |
| mo-fractional-payroll | `2b825933b7348551035833401af7459dda6eecee813ceed0eba637914abebfb9` | `30a5ae9b2f272623be3635987cea21e544a5dd27bca7aa4338f033f8cbbfef12` |

#### Mac Excel live two-year evidence

Mac Excel 16.115.26112215 recalculated, saved and reopened the three fictional cases and one spending edit on November 30, 2026. The Single budget change from $10 to $7 reduced the 2027 unpaid bills from $5 to $2. The 2028 draw changed from $10 to $9 and left $1 in the same account. The retiring Joint case carried $0.005 and used $15 from the spouse’s account. The working Joint case matched the $3,731.2708 indexed federal charge. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| mo-single-live | `81a261048847734dde0c25e38026da3d9555e68901003a6c045013d0be2c4aed` | `d51c723cfa1e6f6242e44e9c311f40551bddbd1f4ed6a8c2398190a7e2d4aa6b` |
| mo-retiring-joint | `ff2ce5bf489d16753b3ab537eade5d4be9dc2ab55e1c334f94515b8bc454be4b` | `bf79589a5ab79e9830c21f399d22f1c48ad2cb28c6b860d8a3d82636c5cee3a0` |
| mo-working-joint | `c45f9a65d22d1e9b814f35962948cd74151308b74a3b4d737172eabd9666af13` | `e8f64325d1aac261f0e0405220f332224d2db2a1bbac3af15947c2c41e818f1a` |
| mo-single-spending-edit | `81a261048847734dde0c25e38026da3d9555e68901003a6c045013d0be2c4aed` | `2ddcf12594ce14d782884ab5973fccc0e7b869a696f3c9d21df64b312c27b0e0` |

#### Mac Excel checks for larger live withdrawals

Mac Excel 16.115.26112215 recalculated, saved and reopened three fictional cases and one spending edit on November 30, 2026. A one-cent rise in the Single budget changed the selected 2027 draw from $50,000 to $50,021.16 and reduced the 2028 opening account to $19,978.84. The capped case retained $0.005 unpaid. In the Joint case, the spouse drew $35,111.47 and kept $34,888.53. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| mo-large-single | `96ab7ebdfeb6140e9128e206c79f22c265b4820e6636442e7a74b810036a97fc` | `a3a197f8f9cd8ce92afc8e4701313ce60f079ac545c5419649d4d86c48434e0e` |
| mo-large-joint | `0fd0c373a1b3bbaa540a79887d8554e4073470ec8de2aa3b4dba0a058e64f84c` | `6e84d038a93c0d4cda7547ce422623402b0da82969a24f32c17e2c58dd8e0d56` |
| mo-large-least-unpaid | `56b9e26907b25599391ed634ae70fc0d09fb4b251a88f6a84bd7515cf3c4773d` | `78b2cf9c75b771e1823cee4037f0842ceb8c583f9273755c56cde77ea2edfb66` |
| mo-large-single-cliff | `96ab7ebdfeb6140e9128e206c79f22c265b4820e6636442e7a74b810036a97fc` | `2cc102bd58bedc5b300277d9556c68cfe5ad6fd654ef8ed1adf6731d3912685e` |

#### Mac Excel checks for the third cash year

Mac Excel 16.115.26112215 recalculated, saved and reopened all four fictional cases on November 30, 2026. The 2029 Single example drew $16,300 and carried $21,700. The retiring Joint case carried $101.0542 cash and drew $34,903.28 from the spouse’s account. The working Joint case matched the $514 indexed federal income tax. The carried-bills case reopened with $15,052.4545335 entering 2029 and $55,352.4545335 unpaid at year end. Windows remains unverified.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| mo-third-single | `6a19ba3fcbe788f9d0f4aad9f821887c2fe8d2e42f272a1f68d4cc33c7c316af` | `165f3b21c8045180f44bc5e61acc09bf25070170322a2d7b033e5bb6f485578e` |
| mo-third-retiring-joint | `af3a5083af39567ef8fe477b1c15e5b8d4bc1236f73264efcb6d80f547baa355` | `f73255c008c88bdd248a12943f039efade8cb193bc1b1db0ab483ea0eb579776` |
| mo-third-working-joint | `5d984e01fe3c4f9a48006130ce2005ea362b24330464772a4fea4c4bb9cdf87a` | `9e5a2c25c51d7f573bcf1e4427f8e38a23f3f44be7b3d91d1c77af95ffb7fe42` |
| mo-third-carry-bills | `f8e0df790d5ef799343333e7250d00f23309387a43c59d04ade4d215047bb9d2` | `082d62431812eca18ad0a9d551b96096749980e172c11cd32e8ecfd55114ff77` |

### Quantitative test strategy

- For a performance-only change, require exact RNG vectors, paired identities, stress selection, publication counts, success classification, shortfall dates and rank keys. If the optimization changes reuse decisions, compare eligible cases to independently calculated uncached trials and record the proof. Reconcile numerical columns with existing tolerances, including both real and nominal series and all closing accounts. Exercise zero shocks, withdrawal-cliff cases, first/last trial ID, ties, irregular return/price paths, cuts and no cuts, and long-to-short horizon changes. Test trial ID partitions and reorderings against the serial reference. [Native RNG tests](../../tests/test_native_random.py) · [Calculation order acceptance](../../tests/native_order_acceptance.py)
- For a deliberate statistical model change, version the methodology and pre-register deterministic vectors, fixed seed sweeps and sufficiently large offline fixture tests. Check moments for the modeled return convention, cross-asset correlations including positive-semidefinite edge cases, and inflation behavior including caps and floors. Set thresholds before reviewing results. A historical calibration proposal needs dated sources, independent validation periods and written limitations. Model assumptions and withdrawal policies must remain inspectable.
- Report sample size and conditional model meaning. For fixed or flexible rates, use a Wilson interval if the UX requires a measure of simulation precision. For policy differences, use discordant pairs or a paired bootstrap under the same markets. At a 50% success rate the approximate worst-case normal 95% Monte Carlo half-width is 9.8 percentage points for 100 paths and 3.1 for 1,000. These figures measure sampling variation under fixed assumptions. Use scenario and stress analysis for assumption sensitivity. Measure timing changes on the same model, horizon and sample size.

## Kansas funding estimates

The independent Kansas funding candidate uses the published 2027 federal tables and the Kansas resident policy for Single or Married Filing Jointly. Pass explicit Kansas income facts for a full-year resident return with the standard deduction and matching federal and state investment basis and loss history. Use the federal candidate's adjusted gross income and taxable Social Security, then apply classified pension, interest and employee KPERS adjustments. The calculation covers ordinary W-2 and retirement income and signed federal capital income. Additional credits, local taxes and income from other states are outside this case. [Kansas annual liability](https://www.ksrevenue.gov/pdf/k-40es26.pdf) · [2027 rate notice](https://www.ksrevenue.gov/taxnotices/notice26-11.pdf)

Both funding quotes and the detailed result include Kansas income tax in current tax. Keep federal payroll and any opening tax payable separate from the state income tax calculation. This candidate is callable from the independent runner's tax and funding functions. Workbook selection and saved market runs require their own qualification. [Candidate calculation](../../tools/risk_engine/tax.py) · [Kansas funding tests](../../tests/test_risk_kansas_candidate.py)

The worksheet compiler has a separate one-year Kansas mode for Calc evidence. It prices the same resident amounts and Schedule S adjustments in the existing funding rows and leaves the quote unavailable when the year, filing, state version or income facts fail validation. The Calc tests compare saved worksheet AGI, deductions, taxes, withdrawals and funding status to the independent Python candidate. The public workbook build uses its existing state modes. [Funding worksheet compiler](../../tools/funding_search.py) · [Calc parity tests](../../tests/test_risk_kansas_worksheet.py)

The independent Kansas planning policy distinguishes the confirmed 2026 and 2027 schedules from the 2028 and later forecast. The forecast holds 2027 Kansas thresholds, deductions, exemptions and rates in nominal dollars. Incorporate future certified Kansas rate reductions when updating the policy. Federal values continue to use the model's separate tax index. Annual quotes identify both the year priced and the Kansas source year. Workbook admission and native validation follow separately. [Kansas rate trigger](https://www.kslegislature.gov/laws/079_000_0000_chapter/079_032_0000_article/079_032_0110c_section/079_032_0110c_k/) · [2027 rate decision](https://www.ksrevenue.gov/taxnotices/notice26-11.pdf)

## Oregon candidate tax and wages

The first Oregon candidate uses the February 2026 income schedule as a nominal estimate for 2027, with published Oregon payroll rates for 2027. It covers one W-2 job per earner and the standard employee share of statewide charges. Enter gross pay, pre-tax traditional 401(k) contributions, Section 125 HSA deductions, and assessable work hours by earner. The calculation returns taxable income wages, federal payroll wages by earner, and spendable pay after Oregon payroll charges. [Oregon income schedule](https://www.oregonlegislature.gov/lro/Documents/Basic%20Facts%202026.pdf) · [Oregon payroll rates](https://www.oregon.gov/employ/Businesses/Pages/Current-Tax-Rate.aspx)

The Oregon income calculation uses federal AGI, federally taxable Social Security, federal income tax including AMT, and the allowable ACA credit for the same proposed withdrawal. Oregon payroll comes out of wage cash. The current annual tax due combines federal tax and Oregon income tax. The workbook needs separate checks for the funding search and the saved annual result before it can offer Oregon.

### Oregon Marketplace credit inputs

The independent 2027 and 2028 qualification uses confirmed full-year eligibility for each covered adult under age 65. Match the confirmation to the saved Healthcare eligibility flags, charged premiums, and benchmark for the covered adults. Use the tax household’s poverty guideline even if only one adult enrolls. The 2027 calculation uses the 2026 HHS amounts and the 2027 federal contribution table. The 2028 forecast applies the modeled 2027 inflation rate to the 2026 guideline and carries the 2027 contribution table forward. Each base or market path prices the credit with its own premiums, income and guideline.

Confirm eligibility for Oregon public coverage, Medicare, and employer coverage across the range of income the plan tests. This step qualifies the independent calculation. The workbook’s Marketplace inputs and withdrawal formulas still need desktop reconciliation. [Oregon coverage guidance](https://healthcare.oregon.gov/marketplace/blog/Pages/OHP-Bridge-and-the-Marketplace.aspx) · [2026 poverty guidelines](https://www.govinfo.gov/content/pkg/FR-2026-01-15/pdf/2026-00755.pdf) · [2027 federal contribution table](https://www.irs.gov/pub/irs-drop/rp-26-26.pdf)
