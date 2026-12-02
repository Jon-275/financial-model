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

### December 1 Oregon and Missouri calculation checks

Mac Excel 16.115.26112215 recalculated, saved and reopened each fictional inspection. The Oregon combined-credit checks reconciled both Marketplace years in the shared funding, cash, tax and healthcare sheets. The bounded search found $325.79 and $332.06 for Single and $3,862.27 and $1,816.12 for Joint. It also retained the exact $277.145 brokerage limit. A case crossing the reviewed credit boundary and a case with a missing coverage entry withheld both selected years and the market report.

The separate Oregon Medicare cash worksheets used the sampled annual inflation rates and an exactly depleted IRA. Single and Joint each matched ten years of spending, draw, closing cash and unpaid bills through age 74. When an input changed in the third year, the first two years still matched and the other eight withheld results.

Missouri’s two-year inspection used the 2032 cash, unpaid tax, unpaid bills and owner balance calculated in the same workbook. Excel matched the fixed Joint case and two variable cases. The fixed path closed 2033 with $4,103.33 in the spouse’s traditional account. The variable cases ended with $3,532.17 and zero, respectively. Changing the 2032 budget withheld both affected years. The separate independent fixed-spending model carried the surviving IRA to the first required withdrawal and carried unpaid bills through primary age 105 after depletion. Missouri’s tax schedule remains a planning forecast.

Mac Excel and Calc also reconciled six linked Missouri cash years from 2034 through 2039. The 2038 and 2039 required withdrawals were $5,901.25 and $5,876.35. Both used the spouse’s actual prior-year closing IRA balance. An edited 2037 budget withheld 2037 through 2039 and kept the earlier years verified.

| Inspection | Reopened SHA-256 |
| --- | --- |
| Oregon shared Single | `957f8f5f6ba78b0186f35535e5b079565dab4fcced3fae9dadf6159c77ab7f44` |
| Oregon shared Joint | `3c9ccd84210f890ee05db904dc9332e61ac19cb9b32b5ef1800fe4d2d83007c8` |
| Oregon shared fractional limit | `ab2461ec07b953d2881bc252f218e286c18010565670194142f5df1ae63c6525` |
| Oregon shared credit boundary | `53b02974edc06f06be72aba9c7c7ab4a7d7df13990089a1b15310808eaa3189e` |
| Oregon shared changed coverage | `c3f7c547bcceaa6f6d3d7f462896d04babe226dfcb806b8870e8d1caf9fc0bd4` |
| Oregon Medicare Single | `06de779721cda4c75a15a54e0d6da71bcf5c5abb5a2ba8445637b09cabcd4283` |
| Oregon Medicare Joint | `6dab0e0e23fffa790597b1eee278114579927383c901f0ca1979b211304804b2` |
| Oregon Medicare Joint with changed inflation | `14ece7d24d6032ddc700c61738e1425d4b04acf481a9d53ee4bc7abb5f2b7226` |
| Missouri Joint fixed trial 17 | `aafa22b59432bdb7b6800407c78c69fa476290f82bd9dff879b196b9ba3c8908` |
| Missouri Joint variable trial 1017 with positive IRA | `6c80bfb9b8ca579537a9ce5c88ed91fe04d9329c488f8c292a2b9c3380f7a142` |
| Missouri Joint variable trial 1017 with depleted IRA | `0288c9093b9b6a99b49c0594d6a7dd7f502421c55774a8e90578e82d71669e20` |
| Missouri Joint changed 2032 budget | `5ee74b4c875319323d6ea0ada3b51a95f197cba7cf8d6e48d0f0b893c2578282` |
| Missouri Joint six linked years | `11e7f8263ff1642aa2469404eb6044e680c92a89acfc41a2ad22e4f22447d6c2` |
| Missouri Joint changed 2037 budget | `b824652f2a672c8b5ee2f9ddd564416e5aa53ffb996f0afc20251583c8f26c66` |

For maintainers with the archived development worktrees, the Oregon shared cash inspection uses revision `7818c68`. Run `PYTHONPATH=tools:tests python -m unittest test_risk_oregon_sampled_cpi_common`. The workbook build flag is `--test-ordered-oregon-sampled-cpi-common`. Use the Single, Joint, fractional, boundary and coverage scenarios from that test. On the reopened files, compare both years on `Oregon CPI Funding`, `Trial_Funding_Calc`, `Trial_Cash_Flow`, `Trial_Projection` and `Trial_Healthcare`. For the separate Medicare inspection at `de71c7a`, use `test_risk_oregon_depleted_medicare_workbook` for the 2029–2038 cash cases and the altered 2031 rate.

For Missouri, use development revision `7feef44` and run `PYTHONPATH=tools:tests python -m unittest test_risk_missouri_2033_joint test_risk_missouri_2033_cash_workbook` with the two source paths and two reopened trial files described above. The fixed case uses $15,000 for the 2032 living budget and $8,000 for 2033. The variable cases use $1,000 in both years for the positive balance and $9,000 in both years for exact depletion. For the refusal, set the 2032 living budget to zero in the prepared depleted case. Reopen each workbook and compare the 2033 withdrawal, cash, taxes, bills and spouse IRA against the independent result. Use `test_risk_missouri_later_ira` at `5752d0c` for the separate later-year fixed reference.

For those six linked years, run `test_risk_missouri_later_cash_workbook` at development revision `c78e50c`. Use its $400,000 fictional opening IRA, 0% inflation and 1% annual IRA return from 2034. The fixture uses the planned $2,000 living budget and a separate lower 2038 budget so the required withdrawal determines the transaction. Recalculate and reopen both workbooks. Compare the spouse account and the required withdrawal in both distribution years, and use the saved verifier to check the edited year and later outputs.

The [release matrix](state-expansion-plan.md#native-mac-regression-on-one-workbook-build) tracks the remaining saved-market and publication checks. Windows remains unverified.

### Oregon Medicare and Missouri Single retirement checks

Mac Excel 16.115.26112215 and Calc agreed with the independent Oregon cash calculation for a fictional Single household. The same sampled path used two Marketplace years and then Medicare in 2029. One case drew $23,318.34 from the IRA and retained $11,123.83. A second drew the exact $14,442.169007852624 remaining in the account, applied $312.96 of Oregon retirement-income credit and carried $7,425.79 of unpaid bills. The depleted case carried the earlier unpaid bills into 2029. Missing Medicare confirmation and an IRA outside the reviewed range withheld the 2029 amounts. Two additional paths used deflation and two equal rates set by the inflation cap. The saved market report stayed unavailable in all seven workbooks.

Mac Excel and Calc matched eight linked Missouri Single cash years from 2032 through 2039, using the same owner's prior closing IRA to calculate required withdrawals of $3,671.57 and $3,656.08. Editing the 2037 living budget withheld that year and the two dependent years. Single inputs kept the spouse fields blank. The independent reference separately followed the same fictional plan through age 105 and reconciled cash and unpaid bills after depletion. Missouri amounts for 2027 and later use a forecast.

| Reopened Mac Excel inspection | SHA-256 |
| --- | --- |
| Oregon Single funded Medicare | `2cc0bda2a93b7c0d7a02ab32680c0588557930b80d669a0cb29335d5edcf221e` |
| Oregon Single Medicare IRA liquidation | `5b433260b4926f311c83caf369f67a23478d6fdbd7bc4758de6ee4458a1aba81` |
| Oregon Single Medicare after IRA depletion | `54cc2013dac3de667fe250cf5b6313fc16194bae400b8bc3a3abf9c0d2149f86` |
| Oregon Single Medicare missing confirmation | `1fe7d47f5d58ea0536e19f3199e59ed8607a8fdbcaf9ed6ae05f1162b94b484c` |
| Oregon Single Medicare IRA above reviewed range | `27486d7d299075f9074a8a2c883b05f7cef32c84882ff25329dace91fca4b850` |
| Oregon Single with two deflation years | `17b9fffe727b8dc5585ec58e8e47f197831df02f2c8a898601c4766450db9d11` |
| Oregon Single with two rates at the inflation cap | `ef4e54de181ab9d1b7eb130661e3294403e85b5c5d48763046907912f5f7cc2d` |
| Missouri Single eight linked years | `ccbf2d965b66aa91885bffb7484d5ce880dd280ca2db60e68a1df2641b610402` |
| Missouri Single changed 2037 budget | `b3d31fe27358059bdab27a1eb0125c1045e8b36788ec5d076d62cd748500dbed` |

Use the archived Oregon trial revision `f4ccde2` for the first five cases and `48a675b` for the final two. Build with `--test-ordered-oregon-sampled-cpi-medicare`. The `test_risk_oregon_sampled_cpi_medicare` suite defines the fictional inputs. It compares the saved trial withdrawal, tax, medical cost, prior-year IRA and current closing balances. It also checks that the preview cannot publish market results.

For Missouri, use archived revision `2ba7fb7` and the fictional `single-source.xlsx` from the approved 2031 worksheet inspection. Set `PLANNER_MISSOURI_AGED_HORIZON_DONORS` to its directory and run `PYTHONPATH=tools:tests python -m unittest test_risk_missouri_later_single test_risk_missouri_later_cash_workbook`. Use the tests' $125,000 IRA case and the changed 2037 budget. Recalculate, save and reopen the two workbooks. The worksheet test's saved verifier compares both halves of each carried cash amount, the current owner draw and the subsequent balance.

These inspections support the [remaining release matrix](state-expansion-plan.md#native-mac-regression-on-one-workbook-build). Windows remains unverified.

### Oregon sampled paths and Missouri cash after depletion

Mac Excel and Calc matched the Oregon Joint handoff from two Marketplace years to Medicare. The funded case used both enrollees' Medicare costs and applied $659.11 in Oregon retirement-income credit. Withholding the spouse's Medicare confirmation cleared the 2029 result. Later Single and Joint inspections applied the actual sampled IRA return after the withdrawal. A brokerage allocation with investment volatility withheld the result because those inspections assume brokerage cash held at cost.

The independent Oregon calculation then reconciled 1,000 fixed and flexible pairs for each profile through age 105. The flexible paths compared each opening account balance with the same year's fixed plan. They cut eligible living expenses while preserving medical costs, later required IRA withdrawals and separate unpaid tax and bills. This comparison used the fictional combined-credit assumptions and the sampled market path for each pair.

Mac Excel recalculated Missouri Single's 37 linked retirement years and Joint's 36 linked years. Both shared the same dated payment logic across the first depleted opening in 2055. The reopened workbooks had no formula errors. The age-105 closing arrears were $89,086.41 for Single and $139,140.54 for Joint. A change to the first depleted year's living budget withheld that year and later amounts in both workbooks. A separate sampled Single cash inspection reconciled $75,883.95 of available cash at full approved access in 2045 and retained the $7,149.82 required withdrawal.

| Reopened Mac Excel inspection | SHA-256 |
| --- | --- |
| Oregon Joint funded Medicare | `6a9d268bd6c4425279b1181e69a8c67bc8dc3194b593acacc70155f7f0cb9c92` |
| Oregon Joint missing Medicare confirmation | `b9f715d65ff1f2219cbe9bb090a0e7e8c223b13a575bb17689ae89f41c67435e` |
| Oregon Single with sampled IRA returns | `3f7430efa1a09cb1cb7404857f381beb4296b5b560e10197fb4b83b475f32948` |
| Oregon Joint with sampled IRA returns | `533199600ab0195712163d0b01c45e8888ca53c49dc25c6ddf4998bc3252614b` |
| Missouri Single through age 105 | `ccc421d68acbfa344f75996e8588f32a6c17f55fd01dbede46397fa777f45d58` |
| Missouri Single changed 2055 budget | `b922f9697b0e8fda8ae04e2528966b78e9ee69e83cc98b3d3f41f4c3177db57e` |
| Missouri Joint through age 105 | `0061fbc5c5f719a28641b2852dcf7c77e9edea956a72e097bfdc33b1d4dc22d2` |
| Missouri Joint changed 2055 budget | `cf97f67ce72bbf233f1d5afaf8c2a0b9151921ecbb7b09b0f9b702ae9effac1e` |
| Missouri Single 2045 cash range | `40115aeb8df798e5d602153210345999fc2c8d0c7b306172c4eb90bbf8f4677f` |

Use archived Oregon revisions `382306c` and `7c618cd` with `--test-ordered-oregon-sampled-cpi-medicare` and the fictional cases in `test_risk_oregon_sampled_cpi_medicare`. Use `test_risk_oregon_sampled_medicare_horizon` at `2eda466` for the independent spending comparison. For Missouri, use `test_risk_missouri_later_cash_workbook` at `ea80907` with the approved fictional Single and Joint source workbooks. Continue each dated scenario through age 105, then edit the first depleted year's budget. The saved verifier compares owner balances, withdrawals and both parts of each carried payment amount. Revision `be38f4e` covers the wider split-cash range.

The [same-build release matrix](state-expansion-plan.md#native-mac-regression-on-one-workbook-build) remains open. Windows remains unverified.

### Paired Oregon credit cash and Missouri zero IRA opening

Mac Excel 16.115.26112215 recalculated, saved and reopened the five fictional worksheets. Calc independently repeated the spending and carry checks.

| Reopened inspection | SHA-256 |
| --- | --- |
| Oregon Single, fixed | `d8d909f5491980f1612b1b45dd2ff9053bcc376b6547a018d7fe4955f8ea2f42` |
| Oregon Single, flexible | `eed94158c1ecad2f5f0ecb4b7747de2d8cc8aa4976bfed50381e151cbd99fe7f` |
| Oregon Joint, fixed | `a65b5727a9645a6e41a2a0f0e20243332177b74881a42cb8a5043816a92390c0` |
| Oregon Joint, flexible | `7769025261d1a6016ceecc8e9747c09453c7e936d1186052bc42bd34a1249182` |
| Missouri Joint, 2033 zero IRA opening | `e73af8379b80cf22da6fdb4494698b9ca753a428043caa5aa3577e122ff810e4` |

For Oregon, use archived development revision `e06cbd0` and the fictional fixtures `single-return` and `joint-return` in `test_risk_oregon_sampled_cpi_medicare`. Build with `--test-ordered-oregon-sampled-cpi-medicare`. Use a 99% trigger, a 20% cut, and a 20% flexible share. For each profile, prepare one fixed copy with its original trial selector and a flexible copy using that selector plus 1,000. Run `verify_paired_spending` on the reopened files. It compares three annual observation rows and measures each cut against the actual and planned opening balances. It also checks annual healthcare cash, the 2029 Medicare result, an error-free workbook, and `Risk_Trials!C7=0`.

For Missouri, use archived development revision `165fc8d` and the same fictional Joint source as the 2033 worksheet inspection. Set the 2032 living budget to $50,000 and the 2033 budget to $8,000. Run the zero IRA handoff cases in `test_risk_missouri_2033_joint` and `test_risk_missouri_2033_cash_workbook`. Compare the reopened worksheet with the independent 2033 settlement. The checked row starts and ends with zero IRA, makes zero owner withdrawals and carries the exact prior tax and bill balances.

#### Oregon 2030 and state switching

| Reopened inspection | SHA-256 |
| --- | --- |
| Oregon Single funded in 2030 | `a44c4df821850889ff2639fe2caa72de85304eed7433c68dc59329ec20d9009b` |
| Oregon Joint IRA exhaustion in 2030 | `e5ef4425989760650ff3199e81a662f695b32cffd60be80f65572cd6aba9075f` |
| Shared source with Missouri Joint active | `bcef749be2b515c63c3ad43c153e479855d5c4cdf0731b93a60403016eabf39d` |
| Shared source with Oregon Single active | `ffcb84104191fb43495fbd9c3c2b5a57104e4014462419a1645d2b44abcd3fd3` |

Use archived revision `a1afefa` for the 2030 worksheet. Set the plan end age to 66. Use the same Oregon test fixtures, with $52,500 in the Single opening IRA and $48,000 for Joint. The `verify_second_medicare` check compares withdrawals, the dated tax quote, closing IRA and the two-year Medicare lookback. The funded workbook uses its original trial selector.

For the shared source, use the archived Oregon and Missouri calculation branches and the mount at `55e86de`. The Missouri donor is bound to the exact staged worksheet. In the preview, scenario 1 selects the Oregon Single trial and scenario 2 selects the Missouri Joint review. Open, recalculate, save and reopen each selection separately. Compare `Oregon Medicare 2030!B2`, `Missouri 2031!C33` and `Risk_Trials!C7`. Only the selected state's result appears and the saved market flag stays zero. The independent Missouri reference at `7ad0c58` checks the named stresses with the original dated owner and tax inputs.

These worksheets support the [release matrix](state-expansion-plan.md#native-mac-regression-on-one-workbook-build). Windows remains unverified.

#### Oregon combined credits through age 105

On December 2, 2026, Excel for Mac 16.115.26112215 recalculated, saved and reopened two fictional selected paths. Both ran through age 105. The independent check compared 410 fields per filing choice across 41 Medicare years. It used each workbook's dated inputs and applied the federal and Oregon tax rules, healthcare costs and IRA withdrawals. It also checked the cash carried to the next year.

To rebuild the two paths, use archived compiler revision `918aef2` and the `--test-ordered-oregon-sampled-cpi-medicare` build in `test_risk_oregon_sampled_cpi_medicare`. Start from that test's `single-return` and `joint-return` fixtures. In scenario 2, set the end age to 105, opening IRA to $43,500, annual living costs to $500 and primary Medicare premium to $500. Set primary other medical costs and out-of-pocket costs to zero. For Joint, set the spouse Medicare premium to $500 and spouse other medical costs to zero as well. Use trial 4, seed 2026 and the fixture's inflation and asset assumptions.

Recalculate, save and reopen the copies in Mac Excel. Run `python tests/oregon_age105_acceptance.py ORACLE_CHECKOUT REOPENED_SINGLE.xlsx REOPENED_JOINT.xlsx` from the ledger checkout. Use the archived independent calculation at `fdca318` for `ORACLE_CHECKOUT`. The command checks ten numeric fields in each row and rejects an incomplete horizon or a cash row with an error.

| Filing choice | First required IRA withdrawal | IRA at age 105 | Source SHA-256 | Reopened SHA-256 |
| --- | ---: | ---: | --- | --- |
| Single | $1,289.02 | $1,242.05 | `8b882d6c8123925997ad304791c389a9d559d722031cf68694eb96d02d66dd04` | `b1d1db2eab15f534ac733be3aaa98cc571b70a381cb9c1055c696c125528ce03` |
| Joint | $1,548.28 | $1,458.60 | `ebf2ad6306d4dd390995925c1a9a247e61e7ebed9cd616456ac750ab79b5771c` | `783de813f5054d642e11666cc221f0478f3ed18228be390e145dd5a5c8f6d3d3` |

Mac Excel also saved and reopened four selected stress paths. The independent check used the dated cash and market values and matched taxes, healthcare, living-cost cuts, IRA withdrawals and closing balances through the selected age.

| Filing choice and stress | End age | Medicare values checked | Source SHA-256 | Reopened SHA-256 |
| --- | ---: | ---: | --- | --- |
| Single, early loss and flexible spending | 66 | 22 | `106f968a20ff811cbef6e387ee0bf7d28015a17415186cd95a35987b4d45ba13` | `d22786cd102564ac2214a78bb0558a13f2a11908c209b673bd5a092bc37326c8` |
| Single, lower returns and longer life | 105 | 451 | `85784ab211553d4832ee21ed3ea82d1deb3b3c7b719c0c669d96a225c95aaa85` | `031139b72e36239e82e7970dfbad4b7390415237cbc6ac43512be40b0c01ba5a` |
| Joint, lower returns and longer life | 105 | 451 | `dfa4f71806284ffd19f4f55c9a7dae9c2a46075cc70e72c21ca29288990ba898` | `ed2630e71fcdced652bc3f48f8b35e86ca7c8badedc2fcad67e5fb25a20f0b89` |
| Joint, $25,000 medical spending floor | 66 | 22 | `f3ed4c75c9f8d6781f8f87d2f903bf82d9f7910c59e69d9f71a99e7bf5afddd9` | `dd25cfc419d05b5a5f427a925b0f6bb5f8a319613e8077d3f51a860793165f50` |

The snapshots kept the saved market flag at zero. The shared native batch, the release workbook and the matching PDF remain open in the [release matrix](state-expansion-plan.md#native-mac-regression-on-one-workbook-build). Windows remains unverified.

#### Missouri retirement withdrawals and independent batch

On December 2, 2026, Excel for Mac 16.115.26112215 saved and reopened the two fictional withdrawals worksheets through age 105. The independent check matched the owner balances and both parts of the carried tax and bill amounts across 37 Single and 36 Joint retirement years. Each first required withdrawal was charged to the correct owner.

| Filing choice | First required withdrawal in 2038 | Source SHA-256 | Reopened SHA-256 |
| --- | ---: | --- | --- |
| Single | $3,671.57 | `34ab19cbbb0f8fd58aee92f19c546eb4e46a0b862b43d7bdb84082dafa8d5ab9` | `1ca73b7a220c9cc32b33e43029ff76042aaa1d763ec502f921cd0f8450244771` |
| Joint | $5,901.25 | `35f27f24905cd58b288eb30ebccbf0621d439fb80c27e680ff92b6a9a4b13b4a` | `0e793057a2d1e46099d5f0799b44537f412a30558a353e1d313110bf43a19ebc` |

The independent Missouri calculation used seed 2028 with varying inflation and a default end age of 98. Each profile produced 2,033 outcomes from 1,000 fixed and flexible pairs and 33 standard stresses. Every pair shared the same market values, and each year's cash and account close matched the next opening. The age extensions reached 100 or 105 as specified.

| Filing choice | Later retirement years checked across all outcomes | Result SHA-256 |
| --- | ---: | --- |
| Single | 61,006 | `7133bfa0e1882a2e0787fa54f8914188f80e8d41213ceadb991f9c5499a82e9b` |
| Joint | 63,039 | `22a4aea1cae7dfac0d8c2f6c44874f7cacb16299657f7f4307949a0b6aabf767` |

The Mac evidence covers individual retirement paths. The independent batch supplies expected values for the [shared native run](state-expansion-plan.md#native-mac-regression-on-one-workbook-build). Windows remains unverified.
