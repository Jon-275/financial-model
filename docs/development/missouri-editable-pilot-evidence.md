# Editable Missouri Mac pilot evidence

These tests used fictional Single and Joint plans, seed 2026, and Excel for Mac 16.115.26112915 on December 4, 2026. The pilot checks the editable Missouri inputs, saved results, and the change from a current batch to a stale batch and back. The shared workbook requires separate qualification.

## Full Single diagnostic

The diagnostic used a Missouri Single plan with 41 projected years through age 105. The saved market comparison reconciled 4,018 base fields, 593,784 market fields, all 2,033 results, and all three ranked histories. Excel rewrote a VBA numeric literal when it saved this candidate. The corrected candidate uses the exact upper bound expression. [Open the native writer PR](https://github.com/Jon-275/financial-model/pull/334)

| Artifact | SHA-256 |
| --- | --- |
| Staged candidate | `5512ed34e9e804f3e93cd8a59761b3c3df1df405c7d349b47f7273b2ec0572b3` |
| Full Single input | `164fc6da0ead282f59d6f2c25ae413f7a30a2dbfa40dfc308fff9395ce281cd7` |
| Saved base projection | `63d8dac028d022cfcc6bb88216538582774de7f5beb248f5831d78c6f5234d11` |
| Saved first batch | `72ec0d6eab5d8550bdbd6a84472bbfc814d70cc70cee5b355d6921905851d8fb` |

Qualification revision `4822c9bfe7fe16190eb0bc2d3fada6d3bf1e8243` contains the independent reader used for this test. The command below records the run from that candidate checkout. The reader and retained fictional batch belong to the separate editable Missouri qualification.

```sh
PYTHONPATH=tools:tests python3 tests/missouri_editable_market_acceptance.py market first-batch.xlsm --pairs 1000
```

## Corrected writer save and reopen

The four-year smoke test used the corrected VBA bound and validated the trial after recalculating the capture range. Excel saved 10 paired paths and 33 stresses. After reopening, the workbook showed Missouri, Single, 53 outcomes, and current and complete results. The ranked IDs were 5, 6, and 1. The saved workbook passed the exact native project verification. The four-year independent reader requires a matched age-105 copy to compare all the longevity stresses for a 10-pair run. This smoke test establishes the native round trip and VBA fidelity.

| Artifact | SHA-256 |
| --- | --- |
| Corrected staged candidate | `270d4bbd461990d5847edb02ed9a24bdb265cd725ebb2b940320eddbaac6c451` |
| Macro-free source | `e9c001000e88a8e7d1e45f1af886de8f360340049349fd5d107a128de5ab2f7b` |
| Smoke input | `78528cefa29a61149fb2fc111652ce68c73e597266367787b0209c512f8e91ee` |
| Saved and reopened smoke workbook | `9a352c02d46987ab0e2b43fd8cfd12be7710333bfb662c41937efa73147fe36e` |

## Corrected full Single batch

The corrected candidate above covered 41 years through age 105. Excel saved
all 1,000 paired paths and 33 stresses. The independent calculation matched
4,018 base fields and 593,784 market fields across all 2,033 outcomes,
including the three ranked histories. The saved project retained the exact
embedded VBA source. The ranked IDs were 809, 82, and 747.

The test changed the annual retirement budget to $39,000. Excel marked the
market results out of date and withheld them from the report, while preserving
the prior saved batch. The edited 1,000-pair run then stopped at stress 2001
and retained the previous batch.

| Artifact | SHA-256 |
| --- | --- |
| Full corrected Single input | `24e7fa66c01a9a048ee58cf2a21669c7d04cb6a1a4388b122e7744c4218139f7` |
| Saved base projection | `d372e0f7329cc27ee93d0846a1cf763bd1490fefa1648e4dcb5e9c0156e62aa6` |
| Saved first batch | `e228ed15d7f117c4c968b07a6e13128bb253170a1f6e69bfb66b115856d96416` |
| Saved budget edit with stale results | `76f7a99d7e0726b0721a99a5aca7ad2750c16c891b75ff7f6dd1c7711afa574d` |

## Corrected stress 2001

The old funding calculation treated a binary remainder of
`-3.637978807091713e-12` as negative at a zero-withdrawal boundary.
That made the funding function return an error before brokerage could close.
The revised validation uses the same comparison as the funding search.
Regression tests accept the zero and reject genuine negative amounts at
either endpoint.

On the rebuilt package, Mac Excel selected the same $30,171.60 brokerage
withdrawal as the independent model and closed the account at $326.93312
at age 66. At age 67 it drew that full balance and retained about $0.0046964
after reinvestment. The workbook passed the closing checks in both years.
Both values preserve the precision used by the cash ledger.

The rebuilt workbook also completed a native one-pair batch over 41 years.
The independent check matched all 35 outcomes, including every named
stress, and all three ranked histories across 24,354 market fields. The
saved workbook retained the exact embedded VBA source.

| Artifact | SHA-256 |
| --- | --- |
| Saved failed run with the prior batch intact | `4a10867e72b168260bf2eb06b154ec261577e3b5f527604ad73899e3dfa2a4a0` |
| Saved failing stress on the old package | `6badfb0e9f0e7ef4abd4003edb13e594cdc5092d3bb98b40f5ab81812d10bf62` |
| Rebuilt package | `e0c0f08bda9463b73d37ef5f1c56f82813a61bcb751e49e851a14315e6d7a7df` |
| Saved one-pair batch with all 33 stresses | `918b1db753067eb11882ab83323710505a1a9447a75324a6e44cd2749be67735` |

## Repaired full run and reopen

On December 4, 2026, Excel for Mac 16.115.26112915 completed the
41-year Missouri Single plan with the edited $39,000 retirement budget.
The native calculation took 3,518.35 seconds. Excel saved all 1,000
paired paths and 33 stresses, including stress 2001. The independent
calculation matched 4,018 base fields and 593,784 market fields across
all 2,033 outcomes and three ranked histories. The ranked IDs were
974, 374, and 747.

After reopening with the workbook's macros enabled, Excel reported
current and complete results and the same base and market captions,
ranked IDs, scenario and seed. The original save retained the same
bytes. A separate reopen with macros disabled retained the saved market
results but could not calculate the live base projection. The edited
Single Mac run is complete. The shared release still needs matched
first and edited runs on its exact package for Single and Joint.

| Artifact | SHA-256 |
| --- | --- |
| Saved edited full batch | `fdb9b10cb9cd54211906859496ae27ebddc3cc73b46a51324573d6687d506f99` |
| Verified embedded VBA source | `30ac158d992b41cb73168b3e8279fc2ba6f56d9da14615340a0ebcb9c611431c` |
| Native observations before close and after reopen | `42bedd01edb8e21332075525364ca0d5da89421d8e30443692dbe42894599879` |

## Joint pilot

On December 4, 2026, Excel for Mac 16.115.26112915 selected Missouri
Joint in the editable scenario and saved the 41-year projection through
age 105. The independent calculation matched 4,018 fields. The largest
difference was less than one millionth of a dollar. The saved base
used the same verified native project as the repaired Single run. The
first batch completed 1,000 pairs and 33 stresses in 4,084.20 seconds.
The independent comparison matched 593,784 fields, 2,033 outcomes, and
three ranked histories. The ranked IDs were 791, 938, and 398.

Changing the annual retirement budget to $46,500 kept the first batch in
the workbook and hid it from current reports. The rerun completed in
4,351.97 seconds. The independent calculation matched 4,018 edited base
fields, 593,784 edited market fields, all 2,033 outcomes, and all three
ranked histories. Excel reopened with current and complete results,
ranked IDs 539, 374, and 222, and the same Summary captions. The VBA
matched the exact staged pilot and the saved package retained its
checksum after reopening.

| Artifact | SHA-256 |
| --- | --- |
| Staged Joint input | `a383d44537c9cf5ded75a9750d0e18a6e49b549acbc640648235fa340bdfb3d5` |
| Saved Joint base | `ac01e4a97d25294bb3fb6cd811336efb4b986d091a5a56016ac46de6d1c0e56c` |
| Saved first batch | `4de6cecaf876db533e08f7732368e0c13220375fd21a09460d749f4662fcbb71` |
| Saved budget edit with stale results | `e4802b95f6a72eec52a57026c7c229adacb264b0ea9d4cb075e1bf1946291135` |
| Saved and reopened edited batch | `451495bed1db6da74cb12432cea381e4b6b3e432731d96056c35eb55b3f19dc9` |
| Native observations before close and after reopen | `8f78724482ab3fee3eac23d9273c4bb5a67eed60577d04cb7bbeca3fd38016bb` |
| Reviewed Joint fixture specification | `3499408d268f03904bacae39cade6d8f972d1ffcb0744233e1b4216027fca80b` |
| Independent financial comparison log | `ccc5ccd897303eae1bce13588ebd6562fed53a82f6073d08005eae2538a0d568` |
| Complete Joint pilot receipt | `45d727d28419be34e5158a1c7dc9438a4f7a6e1f10df1fe95d6d9cb7d7fcfca5` |

The quote, Mac acceptance harness and cent-boundary changes merged after
their required checks passed. The dependent inputs and funding changes
now target `main` with fresh checks. [Quote](https://github.com/Jon-275/financial-model/pull/331) · [Mac harness](https://github.com/Jon-275/financial-model/pull/332) · [Cent boundaries](https://github.com/Jon-275/financial-model/pull/336) · [Inputs](https://github.com/Jon-275/financial-model/pull/335) · [Funding](https://github.com/Jon-275/financial-model/pull/338)

The workbook files are retained as local test fixtures. The release uses a separate qualification receipt.
