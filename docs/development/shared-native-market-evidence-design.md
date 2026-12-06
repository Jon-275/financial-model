# Verify the market inputs used by Mac Excel

Use this design for S2 and S7. Compare the balances and outcomes in the saved workbook with the returns and price indices collected as Excel calculates each leg. [Shared calculation plan](shared-state-calculation-design.md)

## Run one workbook and collect the inputs it used

Use the exact candidate workbook and installed runner for each of the twelve ordinary cases. The published Run market risk button and the test entry point use the same calculation and publication path. The test entry point requests a local capture for one run in the harness's disposable directory. An ordinary run starts with capture off. Keep capture settings in the harness and VBA. [Ordinary cases](shared-state-fixture-design.md)

Keep the existing no-argument runner for the button. The harness calls a workbook-qualified capture entry point with its nonce. The capture entry point calls the same private runner. Verify the two entry points in the macro contract and check that an ordinary button run produces the existing result. [Macro contract](../../tests/test_macro_runner_contract.py)

Read cash year, annual inflation rate, cumulative price index and the four account returns after the runner accepts each calculation. Read the values used by the annual settlement, in taxable, Traditional, Roth and HSA order as defined by the shared market path. Start at the first cash year and use the accepted trial horizon, including the longer named stresses. Check the active trial ID and horizon while reading the numeric cells. If the runner accepts a retry, record that attempt once. The three ranked history checks use the saved primary trial IDs. Reconcile the medical, tax and benefit indices through the annual ledger.

In the current compiler, take the year from column A, annual inflation from F, the price index from G and the returns from AA:AD on `Market_Paths`. Row 7 is the first cash year. Derive the number of cash rows from the accepted horizon using `Trial_Inputs!B70 - 1`. Verify these references against the installed candidate before recording a result. [Market worksheet authoring](../../tools/native_risk.py) · [Accepted capture](../../tools/vba/RunMarketRisk.bas)

Record the saved position, trial ID and year count for each leg. A reused flexible leg may refer to a fixed leg after checking the paired seed or stress identity, partner ID, no-cut condition and freshness. The evidence identifies each reuse explicitly. The verifier resolves the reference to the accepted fixed leg and checks the years and horizons. A newly calculated flexible leg supplies its own values.

Write a versioned binary receipt with the exact numeric values as IEEE binary64. Use a bounded local stream, a fresh directory and a fixed pending filename. The harness identifies the test with a fresh nonce and checks it in the receipt. The harness accepts the receipt after the same assumption record has passed the publication check, the workbook reports a complete current batch, Excel restores its settings, and the save reopens. Reject partial or failed runs. Keep the saved workbook and its audit as separate files.

## Bind the receipt to the saved run

The desktop harness records the candidate, staged input, installed runner and reopened workbook hashes. It also records the Excel build, live run stamp, assumption-record hash, case, slot, seed, pair count, nonce and raw receipt hash. Compare the receipt's binary stamp with the live value and check the saved date representation on reopen. Verify the identities against the actual package, completed batch and before-close and reopened observations. A prior receipt, a different saved workbook, a changed assumption record or a changed runner fails verification.

Read two outcomes per validated pair and all 33 named stresses. A two-pair probe yields 37 entries. The 1,000-pair release run yields 2,033. Reject nonfinite values, missing or duplicate positions, wrong IDs, missing years, bad reuse references, truncated receipts and extra data. Require the same saved order and year coverage for the independent capture. Compute separate return and inflation fingerprints from the decoded values.

Within each engine, matched cases for the same filing profile must have exactly equal typed tape fingerprints across the six states. Compare the native and independent numeric rows as well. Their random and spreadsheet calculations can round differently, so freeze the numeric comparison tolerances on an independently reviewed probe before the full matrix. Continue to check exact years, trial codes, policy decisions and posted amounts where the financial design requires them. A native year, return or CPI mismatch cannot pass because ending balances happened to agree.

## Implementation checks

| Case | Required result |
| --- | --- |
| Ordinary runner invocation | The existing workflow, package layout and saved result format still work with capture off. |
| A fresh two-pair run with all named stresses | Check that Mac Excel can write and the harness can decode the exact binary values in its disposable directory. Compare accepted records with independently observed worksheet values and dates. Check a reused leg against a fresh calculation. Long stresses include all modeled years. |
| Retry, reuse and ranked histories | The receipt records one accepted leg per saved position. A wrong fixed partner or a ranked lookup posing as a new leg fails. |
| Corrupted or stale proof | Changing a value, run identity, year, workbook, receipt or byte count prevents the case from passing. |
| Full matrix | Twelve 1,000-pair runs reconcile independently and survive save and reopen. Each matched profile passes both engines' tape checks, the annual ledger, market outcomes and the three ranked histories. |

Time the normal installed runner with capture off and report the cost of capture separately. Keep the existing [matched cold and warm criteria](shared-state-calculation-design.md#verification-criteria). Compare the release workbook and PDF only after the reviewed candidate passes the full matrix.
