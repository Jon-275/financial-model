# Reproduce the Oregon and Missouri desktop inspections

These December 1 development checks used fictional inputs and Excel for Mac 16.115.26112215. See the [state expansion ledger](state-expansion-plan.md#december-1-oregon-and-missouri-desktop-follow-up) for the saved results. Set up Python and Calc using the [maintainer guide](../../tests/README.md). Run the commands from the root of each matching development checkout. The compiler revisions and raw `.xlsx` files are retained in the maintainer's development archive. The inputs below are fictional and can be shared. Reopening a newly rebuilt copy can produce a different file checksum.

## Oregon 2029 Medicare

Use `ef01aaf54f7b113c862adf0d4453537382265f74` for the exact-depletion route and `77999f5521a5b1da05f2ea9e830e3874dbca43d8` for the remaining-IRA route. Both start from the same Oregon Single household at age 62 with brokerage held at cost. The 2027 and 2028 fixtures use $21,000 of ordinary income, $12,000 each for actual and benchmark Marketplace premiums, and $100 in other medical costs in opening-year dollars. The test builds set the end age to 65 and confirm full-year Medicare in 2029, using $1,800 and $300 for the two premium inputs and $100 for other medical costs. The 2001 depletion fixture runs two early IRA years at −100%. The 2001 remaining-IRA fixture applies −20% in each of the three cash years. Selector 2201 uses 4% inflation.

| Fixture | Route | Selector | Opening brokerage | Opening IRA | Annual living costs before inflation |
| --- | --- | ---: | ---: | ---: | ---: |
| `funded` | Exact depletion | 2001 | $99,999.0001 | $1,500 | $19,000 |
| `arrears` | Exact depletion | 2201 | $100.0125 | $500 | $19,000 |
| `terminal` | Exact depletion | 2201 | $100.0125 | $951.7564 | $19,000 |
| `positive-ira` | Exact-depletion refusal | 2201 | $100.0125 | $951.7565 | $19,000 |
| `loss` | Remaining IRA | 2001 | $100.0125 | $40,000 | $17,500 |
| `inflation` | Remaining IRA | 2201 | $100.0125 | $40,000 | $18,000 |
| `minor` | Remaining IRA | 2201 | $100.0125 | $951.7565 | $19,000 |
| `depleted` | Remaining-IRA refusal | 2201 | $100.0125 | $951.7564 | $19,000 |

Run the applicable fixture and reference suite in its matching checkout.

```sh
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_trial_medicare
PYTHONPATH=tools:tests python -m unittest test_risk_oregon_positive_ira_trial
```

To retain the inputs for Excel, use the same test module rather than a test run's temporary directory. In the following command, choose `test_risk_oregon_trial_medicare` or `test_risk_oregon_positive_ira_trial` as `MODULE` and use a new `FOLDER`.

```sh
PYTHONPATH=tools:tests python - "$MODULE" "$FOLDER" <<'PY'
from importlib import import_module
from pathlib import Path
from sys import argv

module, output = import_module(argv[1]), Path(argv[2])
output.mkdir(parents=True)
base = module.oregon.build(output / 'build', module.OPTION)
for label, values in module.CASES.items():
    module.oregon.prepare_xlsx(base, output / f'{label}.xlsx', module.fixture(*values), compact=False)
PY
```

Open each `.xlsx` in Mac Excel and recalculate, save, close and reopen. For accepted cases, use the suite's `reconcile` method with the reopened file and the original case input. For the refusal use `withheld`. Inspect `Risk_Trials!C7`, `Trial_Healthcare!Y8`, `Trial_Projection!BE7`, `Trial_Projection!BE8` and `Oregon Trial Detail!E8:Q8`. Admitted rows require `C7=1`. Refused rows keep `C7=0` and hide the 2029 figures. Keep `Market_Paths!AL3` outside `OK` for every inspection. The tests compare the saved cells with the separate Oregon funding and tax calculation.

## Missouri 2032 and later cash

Use `4013c002003f4defee6edd2a96693e83eeda725f` for the connected and taxable 2032 workbooks. The standalone sampled workbook was first checked at `514be89c0e4700899ed93194e10e31ff8b54f529`. The split-cash test is at `83824846d798be7b9e45f15ea28ca892d489c9f8`. Use these archived fictional sources for the authenticated prior years.

| Input | SHA-256 |
| --- | --- |
| `zero-source.xlsx` | `45293053d94772c82b5adc5febaad377adc310e5360da9514d4bb83b37ab7203` |
| `zero-aged.xlsx` | `b56aebe07ed5f77b4a887704ff620897b5fc24787610021232852e2fa53a385e` |
| Fixed trial `zero-17.xlsx` | `10a5c0f7521c8088f784bcc9a656626fc14d1351a26402eb8ec352a0bc0286c0` |
| Flexible trial `pair-1017.xlsx` | `bccff7e5c87aa286bd0137b5fa19e2c3522a356ab8910ef371eb5de9b5e7eeb1` |

Use the `PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS` directory containing both source workbooks. Set `PLANNER_MISSOURI_2032_ZERO_SAVE` and `PLANNER_MISSOURI_2032_SHOCKED_SAVE` to their respective reopened trial files. The deterministic checks use seed 2026, zero return variation, $50,000 in initial-price living costs and a fully depleted 2032 close. Set end age to 100 or 105 and apply either 0% inflation or 5% from 2033. The sampled fixture uses seed 2028, return variation 1, sampled inflation, selector 1017 and a $35,000 initial-price living budget from 2032. For all later years, the fixture uses $3,300 of nominal medical costs per owner, no new income or accounts, and the prior two-year income record from the selected result.

```sh
PYTHONPATH=tools:tests python -m unittest \
  test_risk_missouri_split_interval_search \
  test_risk_missouri_post_depletion_workbook \
  test_risk_missouri_sampled_depletion \
  test_risk_missouri_2032_cash_workbook
```

Use `MissouriPostDepletionTest.build_years` for the flat and 5% variants, or `MissouriSampledDepletionTests.project` for the variable path. Pass its independent result to `author_missouri_post_depletion` to keep the pre-Excel copy. Recalculate and reopen each file in Mac Excel and pass the reopened file and its reference to `verify_post_depletion_save`. Check the `Missouri cash after depletion` sheet for dates, price, payments, cash, unpaid tax and unpaid bills. Keep the two cash columns together when checking the sub-cent balance.

For the connected workbook, pass the sampled result and the reviewed tax tables to `author_missouri_connected_depletion`. After reopening, run `verify_missouri_2032_cash` with the sampled 2032 settlement and `verify_post_depletion_save` with `connected=True`. The taxable 2032 fixture edits the approved scenario's traditional balance to $250,000 and sets the 2032 access limit to $62,000. `test_real_tax_and_source_guards` builds that fictional case, calls `author_missouri_2032_cash` and checks the selected draw, current tax and closing balance. Use the same verifier on the Mac reopen.

For the market-only check, make a copy of the exact archived `pair-1017.xlsx`. Keep the common market formulas and set only `Market_Paths!D3` to the private test formula `=44`, which requests the opening row and 43 cash years. Recalculate and reopen. Compare `Random_Numbers!H5:H262` with the 36 initial and 222 later words from the sampled reference. Cross-check `Market_Paths!A7:A49`, `F7:F49` and `AB7:AB49` against the dated CPI and IRA rates at 12 decimal places. Require `Risk_Data!Z1` to stay `invalid` and `Risk_Trials!C7` to stay `0`.
