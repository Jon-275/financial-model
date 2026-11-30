# Oregon native market verification

On November 29, 2026, Excel for Mac 16.115.2 on macOS 26.7.3 ran the guarded Oregon workbook from [the native market candidate](https://github.com/Jon-275/financial-model/pull/151). The fictional Single and Joint households start in 2026 at age 62 and plan through age 70. Longevity stresses extend the test to age 105. The fixtures use seed 2026, variable traditional-account returns and inflation, and brokerage cash held at cost. Oregon payroll uses entered hours for 2027 and 2028. The tests cover plans without a survivor year, Marketplace subsidies or Roth conversions. Windows remains unverified.

## Reopen and reconcile

Build the [fictional desktop fixtures](../../tests/README.md#verify-the-oregon-native-market-candidate). Recalculate each matching `-long.xlsx` companion in Calc or Excel and save it without changing the inputs. Use that saved copy for `extended` and set `desktop` to the file saved after the Mac run. Set `pairs` to the count in the fixture.

```sh
PYTHONPATH=tools:tests python3 tests/oregon_native_acceptance.py "$desktop" --stress-source "$extended" --pairs "$pairs"
```

The checker reads the saved input values and fiscal years, reconstructs the Oregon policy receipt, checks the saved runner source, and compares the outcomes and three ranked funding histories with the independent annual model. It checks each active monetary comparison to a cent. The receipt uses exact typed comparisons. It also checks that inactive trial funding cells are blank. The stricter VBA metadata audit for distribution packages continues to apply to the original build.

All four workbooks reopened with the same result, count, timestamp, and SHA-256. Each matched 784 annual values, 14,376 ranked funding fields, 16,380 live and saved receipt fields, and 8,190 receipt fields in the age-105 companion. Each five-pair workbook matched 12,255 trial fields. Each 1,000-pair workbook matched 579,405 trial fields across all 2,033 outcomes, including the 33 standard stresses.

| Filing profile | Pairs | Outcomes | Excel run time | Verified flexible paths reused | Low, median, high path IDs |
| --- | ---: | ---: | ---: | ---: | --- |
| Single | 5 | 43 | 8.10 s | 5 | 5, 1, 2 |
| Joint | 5 | 43 | 7.80 s | 6 | 5, 4, 2 |
| Single | 1,000 | 2,033 | 172.50 s | 722 | 716, 548, 977 |
| Joint | 1,000 | 2,033 | 165.97 s | 747 | 877, 681, 863 |

Timings cover the desktop market command. Saving, reopening, and the independent comparison run separately. The workbook files are disposable verification evidence. The repository records their hashes and build instructions.

## Changed assumptions

Excel opened two copies of the saved Single five-pair workbook with macros disabled. Adding one 2027 assessable work hour made the prior run stale and Summary requested a refresh. Replacing the required 2056 policy row’s year with 2057 made the policy invalid and hid the result. Each case retained the original run time, all 43 outcomes, and all expected values and blanks across 604,004 positions in the saved result and receipt areas.

Pass either recalculated copy to the checker with `--stale-copy path-to-copy.xlsm`. The option can be repeated for several edits to the same prior workbook.

## SHA-256

The macro-free build was `8e2f3f33afbd6979963458788fbbc8481362d4e62da241b084c54100fe9985a3`.

| Fixture | Starting Mac file | Saved and reopened Mac file | Recalculated age-105 companion |
| --- | --- | --- | --- |
| Single, 5 pairs | `3f3767051f43b1c1fc38509ce7681a3c5721cec3d16c4075b2708abd088cfe46` | `9eafc3b49b8631f879778e7da8e4beb3b038ddca060288aba25e5461db3d7b62` | `744eda11347a630e38e188a6cce478f31214d877a3dfe8748002b664a3b9cf8f` |
| Joint, 5 pairs | `459103546d432e1031e9602327e508f2aef2fdb7ae4dde78cda96cdf49790235` | `fd983c32251097bfab1bcf4fc97369f900e78b6083f65d4872b8c892ae0e5364` | `839ab050d6de7b14403e4eb0959ffe2cd2deee47d22b1a553334ded7ea39c29f` |
| Single, 1,000 pairs | `1c32b1f9be22719a5f9dff11c469afb61889e582f531c0bed698836bdee368fa` | `a19a44f70937ac8f52671e34d3c7c15382d991d9add30d00c9e9d8872bb2ed9f` | `9932b5e2a348db57a9f8b6e4f8c579268a2fda5d6888d41878a05b2c18672156` |
| Joint, 1,000 pairs | `54b961944af64e4b33c5341687bb213dc0eba1f3fb8b0206301f56466d14c7ee` | `9f13a9b891915fe342648eded4d09fbcde977c781ab4d23c5d2cf30317626dcc` | `e406b967ac8a9507693715a9bc2ba310bb3c651b1e874e9281332ef955f617a0` |
