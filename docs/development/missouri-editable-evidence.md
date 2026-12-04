# Editable Missouri verification

The [delivery ledger](enhancement-plan.md#editable-missouri-qualification) tracks the release checks for editable Single and Joint plans.

## Tax and input checks

On December 4, 2026, Excel for Mac 16.115.26112915 saved the fictional worksheet fixtures. The same tests reconciled the saved Excel and Calc values to the independent tax calculation.

| Check | Saved Mac evidence |
| --- | --- |
| 45 tax quotes, including adjacent cents around state brackets and the federal tax deduction thresholds | `ea2c49bd5689f4523c07cc381c36e51c32dcd6a5fdc5fda41a66d538d04b7ee7` |
| Joint wages, benefits, brokerage gains and losses, pension income, and traditional distributions assigned to the correct person | `246423c34f7d029362927b5b4e3aa2bccb2c6a0d86106e71f46343b3d44b1518` |

The input checks covered ten cases, including a blank required share, a valid zero, pasted text, a formula in an input cell, a different scenario, and dormant spouse fields in a Single plan. [Tax calculations](https://github.com/Jon-275/financial-model/pull/331) · [Owner facts](https://github.com/Jon-275/financial-model/pull/335)

## Workbook controls

The macro-free workbook built from `1de1c1fc` had SHA-256 `1b076a919bee07dbfd47414394d70e3e827d30bdef5d7d9a5e74f8cc64237ba0`. In Excel for Mac, each copy accepted **MO** in **Plan Inputs**, the chosen filing profile and a changed spending budget. Both accepted the required **State Details** inputs. The source intentionally held calculation admission closed while the withdrawal search was being integrated.

| Filing profile | Saved Mac workbook SHA-256 |
| --- | --- |
| Single | `a9de787e00dec127a638478331d4a02e16bb92acbb1451a60d25fd08dc8ff401` |
| Joint | `6cc027f5dc7d73acfeb8c299991dc1b011cbb71eb60327f27097e43faa031d59` |

## Live calculation diagnostics

[Build snapshots, fictional inputs, and verification commands](missouri-editable-replay.md)

Excel for Mac reconciled the edited Single base projection across 392 values over four years. The largest difference was less than $0.000001. The saved workbook SHA-256 is `d2d3b534f68685ec216cb30cedf144202d6fff58f3306bddb5a75144ed2fa8c2`.

After the market gate was made to match Excel's formula text, the rebuilt Single workbook saved a current batch with one pair and 33 stresses. The independent check compared 32 outcomes and all three ranked histories across 23,499 values. The three longevity paths require the longer fixture. The saved workbook SHA-256 is `a3ca6c2851427bdd7f79c3e54154cb01582c405815168c8823304f8edfd349d1`.

Excel for Mac also saved a current Joint diagnostic with two years of Marketplace credits. The independent check matched 392 base values, 32 outcomes and three ranked histories across 23,499 market values. The saved workbook SHA-256 is `81868b6adf2779e54a6913d181f122addd62834b49ff398758f0a497f8d6a70b`.

The longer Single base projection matched 4,018 values over 41 years. Its saved workbook SHA-256 is `63d8dac028d022cfcc6bb88216538582774de7f5beb248f5831d78c6f5234d11`. The 1,000-pair market batches, save and reopen checks, and matching reports are still in qualification. Windows remains unverified.
