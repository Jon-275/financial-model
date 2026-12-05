# Editable Missouri Mac pilot evidence

These tests used fictional Single plans, seed 2026, and Excel for Mac 16.115.26112915 on December 4, 2026. They cover the first market run, a save-and-reopen smoke test, and the corrected writer’s full first batch. Full qualification still requires both filing profiles and the remaining state cases.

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
the prior saved batch. Qualification of the edited rerun and reopen remains
in progress.

| Artifact | SHA-256 |
| --- | --- |
| Full corrected Single input | `24e7fa66c01a9a048ee58cf2a21669c7d04cb6a1a4388b122e7744c4218139f7` |
| Saved base projection | `d372e0f7329cc27ee93d0846a1cf763bd1490fefa1648e4dcb5e9c0156e62aa6` |
| Saved first batch | `e228ed15d7f117c4c968b07a6e13128bb253170a1f6e69bfb66b115856d96416` |
| Saved budget edit with stale results | `76f7a99d7e0726b0721a99a5aca7ad2750c16c891b75ff7f6dd1c7711afa574d` |

The workbook files are retained as local test fixtures. The release uses a separate qualification receipt.
