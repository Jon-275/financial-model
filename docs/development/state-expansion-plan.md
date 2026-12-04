# Texas, Kansas, Missouri and Oregon expansion

Add four full-year resident state options alongside California and Florida. Keep the opening household choices **Joint** and **Single** and the existing survivor calculation. A scenario uses one state for everyone in the household. State rules affect the displayed estimate and the cash available to fund the plan.

## Published workbook and pilot

The public workbook offers California, Florida and Texas for Single and Joint households. Choose the state in **Household and plan dates** on **Plan Inputs**. Kansas, Missouri and Oregon are still in development. Windows remains unverified. [Current release](https://github.com/Jon-275/financial-model/releases/tag/v1.5.0) · [Latest Mac matrix](#recovery-candidate-mac-qualification)

| State | What has been tested | What is still needed |
| --- | --- | --- |
| Texas | **Released in v1.5.0.** The ordered workbook, tagged report, website and guides cover Single and Joint. Mac Excel reconciled the 1,000-pair Single run and the 25-pair Joint run. Calc checked both profiles. [Ordered workbook evidence](desktop-verification.md#texas-ordered-inputs-qualification) | Review source years and policy changes with the other published states. [Annual review](../annual-tax-review.md) |
| Oregon | Mac Excel replayed both native profiles under the previously verified Marketplace scope. The two-year worksheet matched the retirement-income and Marketplace credits together, including the 133% cutoff, a 4% inflation trial and an early IRA loss. [Native runner](https://github.com/Jon-275/financial-model/pull/177) · [Cutoff search](https://github.com/Jon-275/financial-model/pull/242) · [Trial inspection](https://github.com/Jon-275/financial-model/pull/248) | Extend credit and tax coverage, and qualify saved results with those calculations in the shared workbook. |
| Kansas | The corrected fiscal receipt merged. Mac Excel saved and reopened 1,000 pairs and 33 stresses for both profiles with invested brokerage and Social Security in a private shared native workbook. An altered final-year tax withheld the audited case in Mac Excel. [Receipt fix](https://github.com/Jon-275/financial-model/pull/175) · [Latest Mac evidence](#later-mac-checks) · [Social Security checks](../../tests/README.md#kansas-social-security-mac-checks) | Merge the shared runner and settlement changes through protected review, then recheck the exact six-state package. |
| Missouri | The owner-level annual calculation merged. The independent 2028 forecast carries each owner’s remaining balance, cash and unpaid obligations from 2027. Mac Excel matched Single and Joint forecasts through 2031. The independent market calculation covers the same years and prices the current withdrawal before applying the investment return to the remaining balance. A separate live ordered workbook matched 2027–2029 in Mac Excel and Calc. [Annual calculation](https://github.com/Jon-275/financial-model/pull/184) · [Two-year forecast](model-contracts.md#missouri-two-year-forecast) · [Dated owner forecast](https://github.com/Jon-275/financial-model/pull/241) · [Market path](https://github.com/Jon-275/financial-model/pull/245) · [Third cash year](model-contracts.md#missouri-live-ordered-third-cash-year) | Complete the shared live and saved market calculations. Review the official 2027 state schedule when available. |

### Complete Mac candidate matrix

On December 2, 2026, Excel for Mac 16.115.26112215 saved and reopened all twelve fictional cases from candidate `9fa7f687741f6cef8cda1f2ba5370ee39b467402b3c9901af1be55ea754b3c18`. Each case used seed 2026, 1,000 paired paths and 33 standard stresses. Independent checks matched all 24,396 outcomes and the three ranked funding histories for each case.

The candidate reserves scenarios 1 and 2 for the prepared Missouri Single and Joint market examples. Scenario 3 opens to Texas Single and also supports the verified California, Florida, Kansas and Oregon cases. The public release remains v1.5.0 while the source changes go through protected review. Windows remains unverified.

| Case | Excel run | Ranked trial IDs | Independent comparison | Reopened workbook SHA-256 |
| --- | ---: | --- | --- | --- |
| California Single | 1,449.660 s | 547, 895, 150 | 276,633 fields and 6,966 ranked funding fields | `801b3d39d24152133b55e67b419815cb29eb3f1593adf23b26a045088eb509e9` |
| California Joint | 789.548 s | 465, 895, 109 | 276,576 fields and 6,966 ranked funding fields | `4f5309d688eaeb422cdaa0dcfe367ec01b16f00006916b051b2bb9ad7a288d5a` |
| Florida Single | 1,020.622 s | 478, 682, 603 | 276,576 fields and 6,966 ranked funding fields | `3654e3083a2e9ab74f65c5ab778130d4026cb31343e4c3a5bf2a88aa8050eb6f` |
| Florida Joint | 916.294 s | 395, 484, 517 | 276,576 fields and 6,966 ranked funding fields | `1dcdafd7ed3243b6496e0fb8efcfd772975c73064883bd3106e45f6b3592e3b2` |
| Texas Single | 1,337.166 s | 478, 682, 603 | 276,576 fields and 6,966 ranked funding fields | `2732f7df820452a139cc10aeeb75a8f1b9c24656192e90ec2aef4c197fc0ee1b` |
| Texas Joint | 964.699 s | 395, 484, 517 | 276,576 fields and 6,966 ranked funding fields | `03ea51974d73527688f62b7d4dd1e7280a3e19a6e81992ff5b48ad95511a8602` |
| Kansas Single | 1,498.078 s | 587, 872, 448 | 87,739 fields and 12 ranked tax years | `9d516cad62a2943d520ed2b03289e94c274cff7bc73943956064a2c4f0b031f3` |
| Kansas Joint | 652.693 s | 919, 445, 567 | 87,775 fields and 12 ranked tax years | `755cbf7fcf91fda5f1f5a233f2fb61541d8491f84720fa0e47aa8bf14c56dd3f` |
| Oregon Single | 791.730 s | 345, 19, 692 | 593,782 fields | `669b575f37812114b357dd13ef506f57ac7cc7bab7415644a1f3e2b5341458a2` |
| Oregon Joint | 987.523 s | 189, 928, 373 | 593,782 fields | `cbaae819ff0d16461374f761c121df2b9afb43c48dd3eb3eac03eadd204c5237` |
| Missouri Single | 534.299 s | 769, 879, 84 | 593,781 fields | `39fe22d6d59a8ba8b9cfce1394bba0d4b175a085b68d9854563c887a95d585c8` |
| Missouri Joint | 1,355.030 s | 831, 494, 638 | 593,781 fields | `2d587c1cbead083d8210f3540684a5b6a72fa6ae47534f39899d129d94ad2f85` |

The native Excel Summary printed all six pages with 324 saved Summary cells and the Texas Single footers. The matching tagged PDF passed all 324 Summary cells and 244 chart values. The workbook, report and previews are ready for the protected release checks. [Exact workbook, PDF and case hashes](six-state-mac-release-evidence.json) · [Repeat the candidate matrix](six-state-mac-release-replay.md)

### Corrected Mac candidate matrix

The corrected candidate checks Oregon's indexed amounts before evaluating the four-decimal price limits. Its Mac qualification uses the same twelve fictional cases and independent comparisons. The [corrected replay guide](six-state-mac-release-corrected-replay.md) identifies the new candidate, source and portable inputs. The December 2 matrix above records the earlier workbook.

### Recovery candidate Mac qualification

On December 3, 2026, Excel for Mac 16.115.26112215 saved and reopened all twelve fictional cases with the Missouri receipt retry enabled. Each case used 1,000 paired paths and 33 stresses. The Missouri cases used the prepared Single and Joint profiles. The independent calculations matched 24,396 outcomes and 36 ranked funding histories. The runs took 303.96 minutes of native calculation in total. Windows remains unverified.

The native Excel print and tagged Texas Single report each have six US Letter pages. The tagged report matched 324 Summary cells and 244 chart values (0.032 PDF points maximum difference). The native print matched those Summary values and 228 plotted values (0.715 PDF points maximum difference). The [qualification receipt](six-state-mac-release-recovery-evidence.json) records the exact audited input, reopened workbook and calculation evidence for every case.

The public release at qualification was v1.5.0. For another run, use the [portable matrix inputs](six-state-mac-release-spec.json) and [replay steps](six-state-mac-release-corrected-replay.md#stage-and-compare-the-mac-saves) with the candidate SHA-256 below.

| Qualified item | SHA-256 |
| --- | --- |
| Native test candidate | `97eb47f34946df6d9b7d291962edb3519b357760119f0a7af1982d43fab2ca8a` |
| Assembled source | `4b1c4579381d6557fa387ad83dd72641f50c88f1c8ca24d6e4b45bff778376e5` |
| Original staged spec | `bbce1df19f052d80eec260886a0b5588b90f3cef31f12dd1b607f0cf7eae48b6` |
| Qualification receipt | `42689cc12856253227868d0012fb16eadc8624d23f941ed9d75f3f8958f1932f` |
| Excel and tagged print check | `72d5eee6baff6687252fa7498dc28131b35341a277024c7c85a03a2150a211da` |
| Saved Texas Single results | `cd706207c47df32d9375e8ed44cbda8ea7ce69585cf494db7e4100ff849e86a7` |
| `retirement-model.xlsm` | `e474699f1b745fc4a56700aeaa5984b5e5e2001101abe2c8e82ef8fbe71fdd00` |
| `retirement-plan-example.pdf` | `560656b4dac87e0f146e65371d3606d84ef11b43b5fdb85cb93550171fd4eeef` |
| `native-summary.pdf` | `830c0c7f1d2d3aea50fef4d8dcf7f3b736a70dc1acb36d5a07a620a786ab1acf` |
| `native-summary.xlsx` | `2e789b2aa126bb67475dce196a77998b9e363776b15ed1c17d8a6e8bfc570603` |
| `summary.png` | `cd88f7586b92a2f39acccca850586ff3404642965f00967715c2335da9b7f861` |
| `market-risk.png` | `a1f37f29fed4d085f219a45bf09ba557036fb27c68b1dadc4f9e4cfd8395c503` |
| `input-decisions.png` | `5cbe6e4151a452467b3d1a2d78600711ea6c6f5fbf5f7ec228d78967f990d715` |

### November 30 development evidence

The release workbook still offers California, Florida and Texas. The evidence below is for fictional development workbooks.

- **Oregon.** The ordered fiscal preflight and native runner merged. The Mac Single regression with the unused worker count blank saved 43 outcomes with a matching receipt after reopening. Mac Excel and Calc reconciled the separate 2027-to-2028 carry and confirmed that an uncertain opening withheld the 2028 settlement. For mapped Plan Inputs scenarios, both profiles matched positive Oregon IRA and Marketplace credits. [Ordered native runner](https://github.com/Jon-275/financial-model/pull/177) · [Two-year carry](https://github.com/Jon-275/financial-model/pull/217) · [Ordered intake](https://github.com/Jon-275/financial-model/pull/222)
- **Kansas.** The age-105 annual baseline merged. The invested stress preview matched all 33 stresses for both profiles in Calc. Mac Excel matched five stress workbooks covering 60 cash years. The separate invested native workbook saved and reopened matching results for 1,000 pairs and all 33 stresses for both profiles. Mac Excel and Calc also matched federal Social Security inclusion and the Kansas subtraction when a household sold taxable brokerage assets. [Annual baseline](https://github.com/Jon-275/financial-model/pull/169) · [Invested native candidate](https://github.com/Jon-275/financial-model/pull/216) · [Social Security preview](https://github.com/Jon-275/financial-model/pull/226)
- **Missouri.** The owner-level annual cash settlement merged. Calc and Mac Excel reconciled 20 cash years across four private Single and Joint workbooks through 2031. Calc also checked a live budget change and withheld a year when the spending link changed. Missouri's 2027 and later amounts remain projections. The Missouri Department of Revenue's MO-1040ES listing shows 2026 as its latest year. [Annual settlement](https://github.com/Jon-275/financial-model/pull/184) · [Private 2031 workbook](https://github.com/Jon-275/financial-model/pull/221) · [Missouri forms listing](https://dor.mo.gov/forms/index.php?formName=MO1040ES)

The private shared Kansas and Oregon workbook ran 1,000 pairs and all 33 stresses per profile in Mac Excel 16.115.26112215. Each workbook saved and reopened with the selected state’s fiscal receipt matching. The Kansas runs used brokerage at cost. The Oregon runs used dated Marketplace eligibility. Each Oregon profile also matched 14,376 ranked funding fields and 16,380 receipt fields.

| Profile | Excel run | Independently checked capture fields | Reopened SHA-256 |
| --- | ---: | ---: | --- |
| Kansas Single | 240.057 s | 53,002 | `c98dcfdeb80f147b74662f7f193c8b48d052e9a90cdca741a4315d656d6cde86` |
| Kansas Joint | 234.306 s | 53,002 | `f4b457d374fc0812c9ae11afee396e828cc34b6de15fbfdb2a0b7ae19595a4b6` |
| Oregon Single | 123.537 s | 579,405 | `ca282730d8ef79b53159b63b4e67a119be6fdedf3e70f2fca2bac17b66c12efe` |
| Oregon Joint | 128.037 s | 579,405 | `34bd4cb43dd262e115617a9e4bbe701e235b4272930accac18b20219591342ed` |

The tagged Calc report and native Mac PDF for the private Kansas Single case retained the same saved balances and risk totals. The native report displays all four ages on the short timeline after applying automatic label spacing. The public release gate still requires an integrated workbook, protected PR checks, and matching tagged report, website and guides. Windows remains unverified.

The age-105 Oregon Joint run finished in 240.060 seconds and kept a
matching receipt after reopening. It matched 4,214 annual values and
579,405 saved trial fields. The current five-state runner also matched
California Joint, Florida Single and Texas Single against their
independent five-pair controls. Both new state receipts stayed empty.

The private six-state workbook places Missouri on the existing **Plan
Inputs** dropdown. Its prepared reviews for both profiles reconciled
through 2031 and the 2032 opening in Mac Excel. The ordinary projection
and saved market results stay unavailable when Missouri is selected. Calc
matched the existing projection and trial results for the other five
states on identical inputs.

### December 1 integration evidence

The shared dependency check merged. The public workbook is still v1.5.0 for California, Florida and Texas. The checks below use fictional workbooks. Windows remains unverified. [Dependency check](https://github.com/Jon-275/financial-model/pull/182) · [Public release](https://github.com/Jon-275/financial-model/releases/tag/v1.5.0)

| State | Verified | Remaining release work |
| --- | --- | --- |
| Oregon | Calc and Mac Excel matched eight bounded withdrawal selections and five refusals, including the exact fractional account limit. Excel saved and reopened the same 13-case workbook. [Evidence](https://github.com/Jon-275/financial-model/pull/235) | Extend the shared cash calculation past 2028 and qualify both credits in native market runs. |
| Kansas | The receipt regression confirmed that Joint spouse age and pension edits make a saved receipt stale. In a separate shared trial workbook, Mac Excel matched four cash years each for Single and Joint. A changed final-year state tax withheld the trial result. Calc also refused changed benefit inclusion, closing basis and loss carry. [Receipt correction](https://github.com/Jon-275/financial-model/pull/175) | Merge the shared compiler and runner changes, then requalify the exact combined release workbook and reports. |
| Missouri | Calc and Mac Excel matched both sides of the age-65 withdrawal threshold and the capped shortfall. A bad healthcare link withheld 2028 while 2027 stayed verified. The Department of Revenue still lists 2026 as its latest estimated-tax declaration. [Worksheet evidence](https://github.com/Jon-275/financial-model/pull/234) · [State forms](https://dor.mo.gov/forms/index.php?formName=MO1040ES) | Complete the owner and fiscal checks for native market runs and later years. Keep 2027 and later amounts labeled as forecasts. |

The Kansas Mac results used Excel 16.115.26112215. Each source was recalculated, saved and reopened before comparison.

| Kansas case | Source SHA-256 | Reopened SHA-256 |
| --- | --- | --- |
| Single, invested brokerage and Social Security | `0c742fca6ff10fcc50b0810ca9a46c4becac2558c95b5dc1549e6fadbc560f04` | `13f04e894dacbda6dabed88ec2db6fcc5d2e08e81f7d245e7ef306702a346a1e` |
| Joint, invested brokerage and Social Security | `d4c562a39788533239f953e69e1bc3d3fa4283f2c4c65982619b06682984453c` | `954be6ef75a47a09b523b82702261dfee76fef3693d49fb1bbaebbd1a5cf5159` |
| Joint, changed final-year state tax | `6e6283446acc253d67ee75abaf6de063fdd5bcf3a786086f2247140167c59832` | `68c525d0fcdedfbde048c2aa378e66052512dad9652da56a0e69b26fb30fb11c` |

#### Later Mac checks

The private Kansas native workbook saved and reopened 1,000 paired paths and all 33 stresses for both filing choices. The independent calculation matched all 2,033 outcomes and 12 ranked tax years per profile. Mac Excel also exported the six-page Summary. The tagged PDF matched the same 253 Summary cells and all 20 vector chart values. The public release still needs the combined candidate.

| Kansas profile | Native run | Compared trial fields | Reopened SHA-256 |
| --- | ---: | ---: | --- |
| Single | 312.130 s | 87,739 | `6b055822f43adef772e2bbf33743f1355a97341d31675d9bf25ed507457e7441` |
| Joint | 316.232 s | 87,775 | `9a170f825aefa49de346ff76d235605d54305c89b2ed589f4818b54e0377838f` |

- **Oregon.** Mac Excel matched both credits in the shared cash, funding, tax and healthcare sheets for both filing choices in 2027 and 2028. A second set matched funded requests on both sides of the 133% Marketplace cutoff and carried unpaid costs into 2028 when available funds ran out. Native saved trials with both credits and longer horizons remain in development. [Shared worksheet](https://github.com/Jon-275/financial-model/pull/240) · [Cutoff evidence](https://github.com/Jon-275/financial-model/pull/242)
- **Missouri.** Mac Excel matched two Joint cases and working Single through 2031 and the 2032 opening. Three altered cases withheld the affected figures. Switching to Florida cleared the Missouri figures and switching back restored the verified draw. The private market calculation has passed independent five-year comparisons. The shared native run still needs qualification. [2029 evidence](https://github.com/Jon-275/financial-model/pull/239) · [2031 evidence](https://github.com/Jon-275/financial-model/pull/241)

The prepared Missouri interval worksheet independently matched the owner withdrawals at larger balances in Calc and Mac Excel. It carries both closing owner balances, cash and unpaid bills into the next year. [Prepared interval evidence](model-contracts.md#missouri-prepared-interval-workbook)

#### Shared cash and live trial integration

Oregon's guarded worksheet trial matched the independent calculation in three Mac Excel saves after reopening. The 4% inflation Single case drew $369.3975 from the IRA in 2027 and $629.5789 in 2028. The Joint asset-loss case applied the loss after the withdrawal and ended the two years with $13,962.47 and $13,110.91 of IRA assets. Cash, taxes and both credits were reconciled for all three cases. [Guarded worksheet trial](https://github.com/Jon-275/financial-model/pull/248)

The first six-state cash build exposed errors in inactive Oregon sheets. The corrected build keeps those calculations closed until the selected state and annual inputs are ready. Mac Excel and Calc matched Oregon and Kansas Single and Joint, both sides of the Missouri threshold, and working Single through the 2032 opening. The saved workbooks passed a full formula-error scan.

- **Oregon 400% cutoff.** Mac Excel matched the annual and 4% inflation trial, including the 2027 withdrawal, zero premium credit above the threshold and carried 2028 bills. A separate 2028 two-cut case kept the verified 2027 result and withheld the unproved year. Both saved copies passed the formula-error scan. [Higher cutoff](https://github.com/Jon-275/financial-model/pull/248)
- **Missouri market inspection.** Mac Excel and Calc matched five dated years for a zero-rate and an adverse Joint case. The adverse case ended with no IRA balance and $26,137.715 of unpaid bills. Replacing the original return formula with a constant at the same value withheld the full result. [Independent worksheet check](https://github.com/Jon-275/financial-model/pull/247)

A single private workbook then switched from Missouri to Oregon to Kansas and back to Missouri through the scenario selector. Oregon used the current Plan Inputs values, with its cash-only assumptions checked against the assets Oregon actually holds. The same file kept the separate invested Kansas portfolio. Mac Excel saved and reopened each selected state. Calc reconciled each selection independently. All three saved copies passed a complete formula-error scan, and inactive state results stayed blank.

| Selected state | Mac Excel 16.115.26112215 reopened SHA-256 |
| --- | --- |
| Oregon | `a0fa0ef8071beb2dcbb859c4a1b8fdba9bd17196ebea3990fd2e4351ba4be24c` |
| Kansas | `ed9e800aa33b18f9bf32e5afe85c558e8a2b52e87e1cab648317d1439c6938f7` |
| Missouri | `639f4f296686f205a339a080b8c3a7d705f120ac5d1ce3e7ceb353e87f411313` |

Fresh private Kansas Single and Joint variable-inflation runs matched all 1,000 pairs, 33 stresses, and the expanded household pension and spouse receipt after reopening in Mac Excel. The final shared release still needs its own full matrix. [Variable inflation desktop checks](../../tests/README.md#qualify-kansas-variable-inflation-native-batches)

#### Six-state native source checks

Mac Excel and Calc verified the formulas and named capture ranges before a market runner was installed. The same source switched among Oregon Single with Medicare, Kansas Single and Missouri Joint. Kansas passed the market preflight. The workbook withheld saved market results for Oregon and Missouri and kept their verified annual cash results. Mac Excel saved and reopened all three selections without formula errors.

| Selection | Reopened SHA-256 |
| --- | --- |
| Oregon Single | `3384ad15f32f29752781aa54103281a32b12bb868ed96d0139ac32d39b1e8dec` |
| Kansas Single | `459707296b99dced0345b0e8a107bd590ce5abd5f3eeb18be4a219c48912d6d0` |
| Missouri Joint | `4f3d4d534296e955f9ccf992ad767f047f943a96cb56b6cebbc2b47071066d30` |

A corrected private Kansas runner completed 1,000 paired paths and all 33 stresses for each filing profile. The reopened Single and Joint workbooks matched 87,739 and 87,775 independent outcome fields, respectively, and 12 ranked tax years each. The saved SHA-256 values were `2651b8558abaadbc6d4d70b8d404eb1fec5a426d03359d2509a3618db6e16073` for Single and `214315bc499388029df9f2f6929ded0444eb9d4377e3778b43900ebec4a48a8a` for Joint.

Release qualification requires 12 saved runs from the same six-state build, one for each state's Single and Joint profile, followed by a check of the matching Summary PDF and downloads. Oregon still needs native saved results with both credits, and Missouri still needs native saved results with owner-specific cash and taxes. Windows remains unverified.

#### Native Mac runs on the private shared workbook

Mac Excel 16.115.26112215 saved and reopened 1,000 pairs and all 33 stresses for Single and Joint in California, Florida, Kansas and Texas. Each workbook matched all 2,033 outcomes and the three ranked funding histories. Kansas also matched 12 dated tax years per profile. The runs used the same private workbook build and separate fictional input cases.

| State | Filing | Mac Excel run | Independent comparison | Reopened SHA-256 |
| --- | --- | ---: | --- | --- |
| California | Single | 250.569 s | 49,061 outcome fields and 582 ranked funding fields | `f84ce27142a78e5437ae86301cae3fa4ae9403004b298481c0c6b696c19a0125` |
| California | Joint | 297.723 s | 49,023 outcome fields and 582 ranked funding fields | `92e026815d2c3a1572114312867531cd800ace0872f8f3e14793c4bf1fab4cdd` |
| Florida | Single | 261.947 s | 49,023 outcome fields and 582 ranked funding fields | `3e6c1598c4c09d52236dfe7b2797f448613cc846dc2b82e1669304f3f95304cf` |
| Florida | Joint | 249.813 s | 49,023 outcome fields and 582 ranked funding fields | `42a258e0ad8e3e0dfb78a49ded376d18d81a4e22d7037bc9efb16a71e250da34` |
| Texas | Single | 211.111 s | 49,023 outcome fields and 582 ranked funding fields | `f8719d1c8344bfc921e2a9a8e383969279c6248d70bbc289bebf5155d37f32d1` |
| Texas | Joint | 213.903 s | 49,023 outcome fields and 582 ranked funding fields | `2b052cbdafd3528a88cc909e4155dae1d8c40c6acd0f18621e8ebf004b59edae` |
| Kansas | Single | 375.994 s | 87,739 outcome fields and 12 ranked tax years | `01a53420c29458850da664171cf1a5a5567624068ebef1b00d0712b3725d8896` |
| Kansas | Joint | 338.623 s | 87,775 outcome fields and 12 ranked tax years | `f2b85e2d08104ea1d9ad4f9847b7f4b3d166fc81b467f7d25e8dfe6b3e1a066c` |

Switching the same workbook to Oregon or Missouri withheld the market report before the runner changed any saved result. The previous California batch stayed intact after save and reopen. The scoped cash calculations remain available.

The private report check found a preview condition that hid seven valid stress results. The corrected report uses the saved stress results and the prices from each market path. A tagged Calc rehearsal matched all six pages, 253 Summary cells and 20 chart points. The report still needs to qualify against the final six-state workbook.

Release work remains open for Oregon’s combined credits and Missouri’s longer-horizon market calculations. Review the matching workbook, PDF and download links after all 12 native combinations pass on the release candidate. Windows remains unverified.

#### Ordinary Oregon in the integrated native workbook

The next private build kept the improved report and added native market runs for Oregon household plans with ordinary income and brokerage cash held at cost. Both filing profiles used variable inflation and all 33 standard stresses, including the age-105 stress. The archived numbers refer to Mac Excel 16.115.26112215, and the workbook source kept the same Missouri worksheet evidence.

| Oregon filing | Mac Excel run | Independent comparison | Reopened SHA-256 |
| --- | ---: | --- | --- |
| Single | 234.609 s | 4,214 annual, 579,405 trial, 14,376 ranked funding and 16,380 tax receipt values | `96f471f6b38883385b5d44c45c010f835e80098bd259d94de1dbd3c101782fb9` |
| Joint | 239.328 s | 4,214 annual, 579,405 trial, 14,376 ranked funding and 16,380 tax receipt values | `817596b6299685604339a9085bbf829befe9ec316ee1e09688017cd2d3853647` |

The corrected six-page Mac Excel and tagged Calc reports matched a freshly saved California case on the private candidate. Both matched the same 253 Summary cells and the saved path prices. The native chart check compared 52 positions within 0.473 pt. The tagged report matched 20 plotted data positions within 0.038 pt.

The corrected native six-page Oregon Single PDF from the 1,000-pair save matched 322 Summary cells and 183 chart positions within 0.537 pt. It shows the Oregon Single tax scope on every page and labels ages 62, 77, 92 and 105. Its SHA-256 is `a52f99b0a4458cad4ed848d73da442480da73b9618e20fd7f26fe7cdf62044df`.

The corrected tagged Calc rehearsal retained the checked workbook's currency display and all four age labels. It matched the same 322 cells and 176 chart points within 0.034 pt. The tags, page order and chart description passed. Its SHA-256 is `fff44ebbf155439710a4ab8afff47e21c5fd577b8a747223240f7acdca267009`.

Four five-pair Mac checks on the same build matched the independent California, Florida, Texas and Kansas Single calculations. Each matched 43 outcomes after reopening and left the Oregon receipts inactive. The full twelve-case release matrix is still open.

#### Missouri market continuation and Oregon combined credits

The Missouri worksheet independently matched 30 cash and tax stress paths through 2031. The three longer paths reach age 100 or 105 and still need the longer state tax and healthcare schedule. Mac Excel saved the selected Joint market trial, and the independent check used its 2031 closing owner balance, unpaid bills and 2030 income to model the following year on the same random stream. All 35 regression cases passed. The extra year is an independent projection. The native Missouri runner still needs the full age range, dated healthcare and required withdrawals, as well as its saved receipts.

Oregon's combined retirement-income and Marketplace credits still use selected live worksheet paths. An independent 2029 check carried the verified 2028 brokerage, cost basis and unpaid costs into Medicare only after the IRA reached exactly zero. It rejected a $0.0001 remaining balance and used the 2027 income from the same path for the Medicare surcharge.

#### December 1 Oregon and Missouri desktop follow-up

Mac Excel 16.115.26112215 recalculated, saved and reopened the fictional inspection workbooks below. Calc and the independent calculation matched the annual amounts and rejection cases. [Input fixtures and reproduction steps](state-expansion-desktop-inspections.md)

- **Oregon Single.** The 2027 and 2028 cash rows included both credits. Three selected paths used the 2027 income from the same path and carried brokerage and basis into the 2029 Medicare year after exact IRA depletion. The funded case drew $21,842.39 from brokerage and closed with $78,140.8625 of cash and basis. The 4% inflation arrears case ended 2029 with $24,158.35 unpaid. The separate remaining-IRA calculation matched a three-year loss, a 4% inflation case and exact withdrawal of the $0.0000665883 account remainder. Each calculation withheld the adjacent case that belonged to the other route.
- **Missouri Joint.** After the selected path reached exactly zero in both IRAs in 2032, the cash worksheet carried dated Medicare costs, bills and separately tracked tax through age 100 or 105. Mac Excel matched the independent calculation across 106 cash years in the three fixed-price or fixed-inflation checks. A fourth workbook calculated the 2032 close for authenticated trial 1017 with a $35,000 starting-price living budget and fed that close directly into 37 later cash years using the same trial’s inflation. Separate worksheets verified a $59,407.45 taxable Joint withdrawal in 2032 and a $0.00000000001 difference across the withdrawal boundary for a case with $100,000 of bills.

| Inspection | 2029 or final-year evidence | Reopened SHA-256 |
| --- | --- | --- |
| Oregon funded | $78,140.8625 brokerage cash and basis | `7c981c9657e2d0998c9185a3145bdb9a4d10e9745884741a9b29fbaf760a1d53` |
| Oregon arrears | $24,158.35 unpaid bills | `2ad13431aec50799fcaf139a18d2c99c622d2c725e6bb633c68fd68d0723913e` |
| Oregon exact account depletion | $0.0052520890 brokerage draw and zero closing brokerage | `2a51d11110513bdf7a55ac7487d589b181ca86d5f2e6cdb2898201b55f4bda35` |
| Oregon positive IRA neighbor | 2029 figures withheld | `dd98d8e35635263ba8f062d0dcec37a96f0257dbc431a4838d3437035d8d7148` |
| Oregon remaining IRA, three-year loss | $17,210.1439 IRA draw and $476.087049 Oregon credit | `28ac311c1b592199c2bbac2ac74742c26fdf81aa2665a4bdd532c6168dfa161e` |
| Oregon remaining IRA, 4% inflation | $22,462.1687473684 IRA draw and $3.4048127368 Oregon credit | `cfc660d59f99bc64d96ef3b07cf0c664478405940f3cb6dd23b6913f0db2504d` |
| Oregon remaining IRA, fractional endpoint | $0.0000665883 IRA draw and zero closing IRA | `92cf77a668d564528a06a81a4cfaa85e6a622e63ac1372e2caddf9c0a43228cb` |
| Oregon depleted neighbor | 2029 figures withheld on the remaining-IRA route | `1c8dfcc0a4e9af9e7a5cb6a6929e2b9b47e0a4550bbd5ba9eeb9d9befe71a915` |
| Missouri age 100, flat prices | 32 years checked, $1,827,496.665 unpaid bills | `6270276a9455f0d3bb3bdd7b03b45caf805b1334399bb84c2193c66fb04830ad` |
| Missouri age 105, flat prices | 37 years checked, $2,110,496.665 unpaid bills | `e8a72320a7adebe6ee5b97e6b1a4a715e8e387150ae7b24aa28598b12d9b4fe0` |
| Missouri age 105, 5% inflation from 2033 | 37 years checked, $5,595,973.985 unpaid bills | `3e28cfdf9b2f72b4085ec5c1dbb658b6002a2f5b22dbd60e1d3ce8d0c15c4ed6` |
| Missouri age 105, sampled inflation | 2032 close and 37 later years checked, $1,643,343.145 unpaid bills | `e02b45a0c26289fe5104162cb0a3f38a22c5a0d302aea970a4df1b3eee013a48` |
| Missouri taxable 2032 Joint withdrawal | $59,407.45 IRA draw and $2,507.44925775 current tax | `4470cd2a2e6515049ae85d112b5cd701e59e49b4e61679a06f3a6315e9057389` |

A separate market-only Excel inspection matched all 258 random words and 43 dated inflation and IRA return pairs for trial 1017. Its reopened SHA-256 is `46961843f8113ccae32e79eb1faff7defe07b3d4a4468b9eaae439a88573a270`. Its workbook market report stayed unavailable.

Native Oregon market runs still need variable inflation and the wider Medicare and later-year rules for both filing choices with both credits. Missouri still needs the long market runs with taxable income, required withdrawals and dated healthcare across both filing choices. The selected workbook inspections leave native batch publication closed for these cases.

Publish only after the final six-state workbook and matching PDF pass the full native matrix. Windows remains unverified.

#### Paired Oregon cash and Missouri 2033 handoff

[PR #202](https://github.com/Jon-275/financial-model/pull/202) merged the Oregon combined-credit funding guard. It requires confirmed Marketplace coverage before counting premiums, credits or other Marketplace inputs. [PR #255](https://github.com/Jon-275/financial-model/pull/255) merged the preceding Oregon and Missouri desktop evidence.

Mac Excel and Calc matched the selected Oregon fixed and flexible worksheets for Single and Joint. Each pair kept the same seed, annual inflation, IRA returns and healthcare costs through two Marketplace years and the first Medicare year. The flexible Single case cut living costs by $784.23 in 2028 and $783.95 in 2029. Joint cut $1,289.85 in 2028. Both pairs kept the workbook's saved batch unavailable.

Mac Excel and Calc also matched the 2033 Missouri Joint opening after exact IRA liquidation in 2032. The case carried both owners' balances, prior taxes and unpaid costs into the next cash year. The IRA stayed at zero and closing unpaid bills were $30,896.665.

The 2030 Oregon Medicare worksheets matched Mac Excel, Calc and the independent quote. The funded Single case drew $23,648.37 from the IRA, paid $1,467.00 in current tax and closed with $579.02 in the IRA. The Joint case drew its final $3,853.75 and carried $33,603.47 in unpaid bills. In Calc, changing the dated tax chart withheld 2030 and preserved the verified 2029 results.

Mac Excel and Calc also verified the two selections on copies of one workbook. Oregon used its sampled dates through 2030. Missouri used its dated review through 2031 and closed with $42,050 in the spouse's IRA. Each selection cleared the other state's cash figures and kept saved market results unavailable. The separate Missouri calculation checked all 33 standard stresses for Single and Joint, including the age-105 cases.

The [desktop checks](state-expansion-desktop-inspections.md#paired-oregon-credit-cash-and-missouri-zero-ira-opening) record the reopened checksums and how to repeat the comparisons. On December 2, Mac Excel saved and reopened selected Oregon combined-credit paths through age 105 and four Oregon stress paths. Independent calculations matched their Medicare cash and withdrawals for both filing choices. [Oregon age-105 and stress evidence](state-expansion-desktop-inspections.md#oregon-combined-credits-through-age-105)

Mac Excel saved and reopened both Missouri withdrawal worksheets through age 105. The withdrawal search used the required amount calculated from the actual prior owner balance. The independent Missouri calculation completed 1,000 fixed and flexible pairs and all 33 standard stresses for each filing choice. The twelve-case release matrix still needs both states' longer calculations inside the shared native runner. Windows remains unverified. [Missouri withdrawal and independent batch evidence](state-expansion-desktop-inspections.md#missouri-retirement-withdrawals-and-independent-batch)

#### Native Mac regression on one workbook build

Mac Excel 16.115.26112215 saved and reopened eight fictional cases from one development build, covering Single and Joint in California, Florida, Kansas and Texas. Each case used seed 2026, 1,000 paired paths and all 33 standard stresses. The independent calculation matched all 2,033 outcomes and the three ranked funding histories for each case. Kansas also matched 12 dated tax years for each profile. Oregon’s saved tax receipt stayed inactive in all eight cases. The common formula workbook SHA-256 was `ab42f3a6e899d5c42c1e8d24d018da2cf1000cddc0abe72cd4d0debbea544db8`, and the reviewed runner revision was `c658c770f338d507bba91cd54d1e82c8c2e7b723`.

| State | Filing | Mac Excel run | Independent comparison | Reopened SHA-256 |
| --- | --- | ---: | --- | --- |
| California | Single | 254.208 s | 49,061 outcome fields and 582 ranked funding fields | `3e82ef94849aa172bdd239700fe2b6d6ecb0d27cc2795404ca40a41cda0b4ba1` |
| California | Joint | 248.220 s | 49,023 outcome fields and 582 ranked funding fields | `13cc13fceec66828774bcb9da057d365b010c1125bee374a1c889c766eef8aad` |
| Florida | Single | 225.508 s | 49,023 outcome fields and 582 ranked funding fields | `97419e1633ec825c941f968362efcca4fc14c72c22c79f72324cfd6b53516379` |
| Florida | Joint | 235.696 s | 49,023 outcome fields and 582 ranked funding fields | `d13bfe635c813f9fb9db06163a80d60bc34bd170cfb43d820975b889edf9d857` |
| Texas | Single | 240.868 s | 49,023 outcome fields and 582 ranked funding fields | `cd0257eb5eeb43999c31017fa4a2100060515a6ba324a3b0a26441499a343719` |
| Texas | Joint | 221.396 s | 49,023 outcome fields and 582 ranked funding fields | `2a53117e50572f720de2cc6ff99fd4e66e5c7151115284e070efa72ec1e1a401` |
| Kansas | Single | 357.001 s | 87,739 outcome fields and 12 ranked tax years | `abe77ef064b006c0e815b4cf978c3817dbf8c7252b64eac39f841ffee64836fd` |
| Kansas | Joint | 361.709 s | 87,775 outcome fields and 12 ranked tax years | `2d25d908ce8ffda55ac4d921cbec9f72bb4efe510df34f8074433376219dab08` |

The two archived Oregon ordinary-income cases used the same formula workbook and runner. Both saved and reopened 2,033 outcomes. Each matched 4,214 annual fields, 579,405 outcome fields, 14,376 ranked funding fields and 16,380 tax receipt fields. These cases used brokerage held at cost and ordinary income. They leave the broader combined-credit cases open.

| Oregon ordinary-income case | Mac Excel run | Reopened SHA-256 |
| --- | ---: | --- |
| Single | 234.609 s | `96f471f6b38883385b5d44c45c010f835e80098bd259d94de1dbd3c101782fb9` |
| Joint | 239.328 s | `817596b6299685604339a9085bbf829befe9ec316ee1e09688017cd2d3853647` |

To repeat the comparison, start with the reviewed formula workbook and use one separate fictional copy per profile. Select the state and filing status in **Plan Inputs**, set seed 2026 and 1,000 pairs, and keep all 33 standard stresses. Recalculate, run, save, then reopen in Mac Excel. Compare the reopened outcomes and ranked paths with the independent calculation. Check the selected state’s policy receipt and confirm the inactive state receipts are empty. The [desktop inspection guide](state-expansion-desktop-inspections.md) records the approved Oregon and Missouri source assumptions.

This earlier workbook needed a newer candidate for the twelve-case release matrix. Oregon needs both credits in native saved trials for Single and Joint, including the transition to Medicare and the longer cash horizon. Missouri needs native saved trials for Single and Joint with dated taxes, healthcare and owner-level withdrawals across the full plan. Check the native and tagged Summary PDFs against the final saved workbook before publishing. Windows remains unverified. [Current downloads](https://github.com/Jon-275/financial-model/releases/tag/v1.5.0)

The [Oregon and Missouri calculation checks](state-expansion-desktop-inspections.md#december-1-oregon-and-missouri-calculation-checks) record the checked cash handoffs. The [later Single inspections](state-expansion-desktop-inspections.md#oregon-medicare-and-missouri-single-retirement-checks) cover funded and depleted Oregon Medicare years and Missouri's first two required IRA withdrawals.

The [later retirement inspections](state-expansion-desktop-inspections.md#oregon-sampled-paths-and-missouri-cash-after-depletion) verify the Oregon Joint Medicare handoff and both Missouri retirement cash chains through age 105. The independent Oregon calculation also reconciled 1,000 fixed and flexible pairs through age 105 for each profile. The remaining work is to run the combined-credit and longer Missouri paths in the shared native workbook, verify the final 12 saved batches, and compare the PDF against that build.

## State rules and source checks

| State | Model work | Primary sources |
| --- | --- | --- |
| Texas | Use the federal income and payroll rules with zero Texas individual income and employee unemployment tax. Give Texas its own policy version. The Texas and Florida estimates can match while their saved run identities differ. | [Texas Comptroller tax guide](https://comptroller.texas.gov/transparency/revenue/docs/96-1774.pdf) · [Texas Workforce Commission](https://apps.twc.texas.gov/UBS/afbfaq.do) |
| Kansas | Apply the resident rate table, standard deduction, senior adjustment and exemptions for the selected filing status. Remove federally taxable Social Security and apply pension treatment by income type. Review Kansas modifications and rate notices by year. | [2026 K-40ES](https://www.ksrevenue.gov/pdf/k-40es26.pdf) · [Kansas income questions](https://www.ksrevenue.gov/faqs-taxii.html) · [Rate and policy notices](https://www.ksrevenue.gov/prnewtaxnotices.html) |
| Missouri | Start from federal AGI and apply state additions, deductions and subtractions. Include the applicable capital-gain, Social Security and pension adjustments and the federal tax deduction. For a married combined return, attribute Missouri AGI to each spouse and calculate tax separately on each spouse’s taxable share. | [2026 MO-1040ES](https://dor.mo.gov/forms/MO-1040ES_2026.pdf) · [Combined return statute](https://revisor.mo.gov/main/OneSection.aspx?section=143.031) · [Missouri AGI statute](https://revisor.mo.gov/main/OneSection.aspx?section=143.121) |
| Oregon | Apply the resident rate table, deductions, exemptions, taxable Social Security subtraction and the applicable federal tax subtraction. Compute the federal subtraction using the allowable premium tax credit for each funding candidate. Calculate Statewide Transit Tax and Paid Leave on their own wage bases. Include the employee share of the hours-based assessment when the plan contains applicable work hours and the rate for that year. | [2026 OR-ESTIMATE](https://www.oregon.gov/dor/forms/FormsPubs/publication-or-estimate_101-026_2026.pdf) · [Oregon subtractions](https://www.oregon.gov/dor/programs/individuals/pages/subtractions.aspx) · [Transit tax](https://www.oregon.gov/dor/programs/businesses/pages/statewide-transit-tax.aspx) · [Paid Leave](https://paidleave.oregon.gov/employees/overview.html/) · [Oregon payroll rates by year](https://www.oregon.gov/employ/Businesses/Pages/Current-Tax-Rate.aspx) · [Workers' Benefit Fund](https://www.oregon.gov/dcbs/wbf/pages/index.aspx) |

Treat annual liability and employee payroll charges separately. Record the source and applicable year for each rate, cap, adjustment and credit. Use the published amount for its stated year and label any later forecast assumption. Model ordinary wages, benefits, taxable investments and retirement withdrawals within the supported scope. Identify when a pension needs an income type or another fact. Add municipal tax or cross-border income only after the corresponding residency and income-source rules can be verified. Show the relevant scope limits near the state inputs and in the report. [Kansas City earnings tax](https://www.kcmo.gov/city-hall/departments/finance/tax-home/tax-faqs) · [St. Louis earnings tax](https://www.stlouis-mo.gov/government/departments/collector/earnings-tax/individual-earnings-tax-info.cfm) · [Portland-area personal taxes](https://www.portland.gov/revenue/personal-tax)

## T3 delivery landmarks

The fictional release starts with 2026 opening balances and first models cash flows in 2027. Each additional state needs rules for that first cash year and the later projection years.

| Landmark | Evidence | Remaining release work |
| --- | --- | --- |
| Texas tax policy | The independent Joint and Single checks verified zero modeled Texas individual income and employee unemployment tax. [PR #120](https://github.com/Jon-275/financial-model/pull/120) · `ea189b2` | See the annual workbook preview below. |
| Missouri 2026 income tax quote | The independent quote covers 2026 Single and married combined returns. A separate check matches each owner’s income and share of Social Security to the same federal calculation. [PR #121](https://github.com/Jon-275/financial-model/pull/121) · [PR #132](https://github.com/Jon-275/financial-model/pull/132) | Verify official 2027 limits and expand the income and owner rules beyond the guarded two-year settlement. |
| Missouri bracket forecast | The bracket calculation reproduces the published 2024 through 2026 charts. A separate 2027 forecast uses an explicit missing-month CPI assumption and holds the 2026 rates. [PR #137](https://github.com/Jon-275/financial-model/pull/137) | Verify the official 2027 rates, deductions and adjustments before admitting a full return. |
| Missouri two-year forecast | Python prices Single and Joint through 2028 with a nominal Missouri chart forecast and an explicit federal index. Calc and Mac Excel repriced the prepared draws and verified the 2027 closing links to 2028. Hand calculations and per-cent tests confirm owner draws, liability and payment. [Two-year reference](model-contracts.md#missouri-two-year-forecast) · [Mac evidence](#missouri-two-year-workbook-mac-evidence) | Qualify added ages and sources of income, then test live reselection, longer projections and market trials. |
| Missouri senior owner settlement | The guarded independent 2027–2028 calculation prices the federal deduction and its phaseout separately from Missouri's aged standard deduction. Tests reconcile Single and Joint cash, the age-65 transition and both owner orders near deduction thresholds. [Senior evidence](model-contracts.md#missouri-senior-owner-settlement) | Carry the confirmed owner facts to the worksheet, qualify lower-income Single, broader income and ages, then verify the projection and market runs. |
| Missouri ordered age-65 transition | The private reader settles the first 2028 senior year from the actual 2027 close. Working Single and retiring Joint tests verify confirmed owner healthcare, tax, withdrawal and obligation carry. [Transition evidence](model-contracts.md#missouri-ordered-age-65-transition) | Qualify Medicare coverage and prior-return inputs, the low-income Single retirement search, and post-2028 senior years. |
| Missouri prepared age-65 worksheet | Calc and Mac Excel repriced the prepared Single and Joint draws and reconciled both deductions, dated healthcare and the 2029 opening. Edited facts withhold the results. [Worksheet evidence](model-contracts.md#missouri-prepared-age-65-worksheet) · [Mac saves](../../tests/README.md#verify-the-prepared-missouri-age-65-worksheet) | Carry the live certificate to a separate worksheet mode before workbook admission. |
| Missouri 2028 age-65 draw certificate | The private Python search reuses certified intervals for changes in spending on both sides of the $50,000 Missouri deduction cliff. It preserves the named owner, dated healthcare and actual 2029 opening. [Certificate evidence](model-contracts.md#missouri-2028-age-65-draw-certificate) | Use the live worksheet for a separate two-year check. |
| Missouri live age-65 worksheet | Calc reconciled the live 2028 withdrawal, taxes, cash, IRA balances and unpaid bills after changes in other spending. Changed eligibility or healthcare withholds the result. [Worksheet evidence](model-contracts.md#missouri-2028-live-age-65-worksheet) | Mac Excel matched four saved cases. Qualify the dated age-65 continuation and state switches in the shared workbook before public admission. [Mac evidence](#missouri-live-age-65-mac-evidence) |
| Missouri shared age-65 donor | The compiler binds the 2027 close and 2028 senior case to the exact macro-free staged workbook. Retirement spending can change in the reviewed Joint transition. Working Single uses fixed spending. [Donor scope](model-contracts.md#missouri-shared-age-65-donor) | Use the matching private mount and verify the dated selection, state switches and Mac Excel saves. |
| Missouri 2029 senior continuation | The dated solver uses the reselected 2028 closing records and separately confirmed 2029 healthcare. The ordinary aged deduction continues after the temporary federal deduction expires. A separate donor links the named access, policy and source to the 2029 cash year. [Continuation scope](model-contracts.md#missouri-2029-senior-continuation) | Calc and Mac Excel matched the shared 2029 package. Qualify later dated age and policy coverage and the native market path. [Mac evidence](#missouri-2029-shared-mac-evidence) |
| Missouri aged forecast through 2031 | The independent solver carries the confirmed 2029 close through 2030 and 2031 with dated healthcare, verified owner access and explicit forecast indices. The 2032 opening preserves each owner balance and obligation. [Dated scope and native gates](model-contracts.md#missouri-aged-forecast-through-2031) | Calc and Mac Excel matched the six shared cases. Qualify per-trial owner and fiscal inputs before native market runs. [Mac evidence](#missouri-aged-horizon-mac-evidence) |
| Missouri independent five-year market path | A typed 2027–2031 path binds the actual shared scenario and dated receipts. Zero rates match the independent base. A confirmed loss, inflation, dated expense and capped access reprice year by year. Unsupported horizons and width failures withhold the path. [Path scope and evidence](model-contracts.md#independent-missouri-five-year-market-path) | Bind and independently reprice a real selected shared trial, verify Mac Excel, then qualify atomic native batches. |
| Missouri fixed trial 1 evidence | The compiler reads the five actual common calendar and rate rows and writes independent funding, cash, tax and balance checks for one fixed inspection. The ledger requires all five years to pass. [Evidence scope](model-contracts.md#independent-evidence-for-missouri-fixed-trial-1) | Verify the exact shared inspection on Mac Excel and qualify supported paths and atomic native batches separately. |
| Missouri ordered workbook reader | The Python adapter reads an explicitly dated 2027 case from disposable shared workbook copies. It checks the selected wage split and the named traditional owner. Both Joint wage amounts, federal payroll, spouse draws and Single one-time expenses reconcile. [Ordered input and settlement evidence](model-contracts.md#missouri-ordered-workbook-reader) | Add supported owner and annual policy facts to the workbook controls and formula calculation. Then extend the relevant owner accounts, cash years and native market results. |
| Missouri ordered workbook review | Calc recalculated prepared Single and Joint cases from the copied **Plan Inputs**. The state dropdown withheld results on FL and restored them on MO when the inputs matched. Changes to the income split, owner, other inputs or tax chart also withheld results. [Ordered review evidence](model-contracts.md#missouri-ordered-workbook-review) | Verify the prepared review in Mac Excel. Extend case reselection, later years, income and owner coverage before native market and release checks. |
| Missouri live ordered two-year review | Mac Excel and Calc recalculated 2027 and 2028 for Single and Joint as spending changed, with the second year using actual closing cash, owner balance and unpaid bills from the first year. The prepared review supports draws up to $25 per year. [Workbook evidence](model-contracts.md#missouri-live-ordered-two-year-review) | Extend the live worksheet to the larger draws, owner changes and longer paths needed for native market qualification. |
| Missouri live withdrawal range | Mac Excel and Calc verified both dated searches with certified intervals, including larger Single and spouse-owned Joint draws, live spending edits and the remaining 2028 account limit. [Workbook evidence](model-contracts.md#missouri-live-ordered-withdrawals-at-larger-balances) | Extend income, owner and later-year coverage before the native market checks. |
| Missouri third cash year | Mac Excel and Calc verified the 2029 cumulative federal forecast, nominal Missouri chart, live budgets and carried owner balances, cash and obligations. Both two-year modes kept their workbook contents on the same inputs. [Third-year evidence](model-contracts.md#missouri-live-ordered-third-cash-year) | Qualify the later projection years, broader income, owners and native market reports. |
| Missouri private forecast calendar | Five-year Single and Joint checks verify explicit federal indices, the held state chart, each owner's balance and separate cash, tax and bill obligations through 2031. Each year supplies the compiler with a certified draw range and the actual independent opening and close. [Calendar evidence](model-contracts.md#missouri-private-ordered-forecast-calendar) | Expand the dated policy to support broader ages and income sources. |
| Missouri private live forecast workbook | Calc and Mac Excel reconciled four ordinary-income Single and Joint cases through 2031 and the 2032 opening. Calc also verified a live budget edit and that unsupported source, policy or carry edits withhold results. [Workbook evidence](model-contracts.md#missouri-private-live-forecast-workbook) · [Mac evidence](../../tests/README.md#verify-the-private-live-missouri-workbook) | Qualify broader ages, owner and income sources, official state updates, and native market reports before release. Windows remains unverified. |
| Oregon income and payroll estimates | Separate 2026 tax schedules preserve the department’s estimate and the newer legislative figures. The first 2027 income candidate carries forward the legislative figures as a forecast. Employee payroll uses published 2027 rates. [PR #122](https://github.com/Jon-275/financial-model/pull/122) · `b41a39a` | Verify later rule years and forecast assumptions. |
| Kansas 2026 and 2027 income tax quote | The independent Single and Joint estimates use year-specific rules, including published rules for the first cash year in 2027. [PR #123](https://github.com/Jon-275/financial-model/pull/123) · `cd68170` | Connect the estimates and forecast to the full workbook and trials. |
| Texas annual and live-trial preview | The guarded workbook offers CA, FL and TX. Calc matched Texas and Florida under the same assumptions for Joint and Single, matched the California v5 results, and checked Roth conversion funding. [PR #124](https://github.com/Jon-275/financial-model/pull/124) · `0e10cd2` | Qualify saved market runs and the exact release workbook, report and guides. |
| Texas saved market tests | Mac Excel reconciled both 25-pair profiles and the 1,000-pair Single fixture with all 33 stresses. The full save reopened with the same run stamp. The native PDFs, tagged Summary and three previews matched the candidate. Switching to Florida hid the old results and preserved the saved trial and funding cells. [PR #125](https://github.com/Jon-275/financial-model/pull/125) · [PR #127](https://github.com/Jon-275/financial-model/pull/127) · [PR #138](https://github.com/Jon-275/financial-model/pull/138) | Verify the versioned public workbook, report and site package through the release workflow. |
| Kansas funding candidate | The 2027 income quote feeds the proposed withdrawal and final amount due. Calc matched four Single and Joint funding cases to Python and rejected five invalid inputs. [PR #126](https://github.com/Jon-275/financial-model/pull/126) · [PR #130](https://github.com/Jon-275/financial-model/pull/130) | Match the full annual worksheet and native runs, including the later-year forecast. |
| Kansas planning years | Independent pricing distinguishes published 2026 and 2027 figures from the nominal 2027 state amounts used in later projections. Federal indexing continues independently. [PR #133](https://github.com/Jon-275/financial-model/pull/133) | Carry the state source year into the annual worksheet, trial context and report. |
| Kansas dated settlement | Each cash year uses the tax quote for that year and carries balances into the next. Calc checked a working-to-retired Single plan with unpaid spending and a Joint pension with spouse age 65. It withheld settlement for unsupported residency, opening year, policy or brokerage assumptions. [Dated settlement checks](../../tests/README.md#verify-dated-kansas-annual-settlement) | Use the same scope and source-year checks in the first live trials. |
| Kansas full-horizon settlement | The macro-free preview covered 43 Single and 37 Joint cash years. Calc matched the state and federal taxes, closing balances and distributions through age 105. Required distributions followed the account owner's age in both plans. An out-of-range age withheld settlement. [Full-horizon checks](../../tests/README.md#verify-the-kansas-full-horizon) | Extend the scope to signed investment income, Social Security, conversions and survivor filing before native market qualification. |
| Kansas live trials | Calc matched the base and trial formulas for expected returns, 4% inflation, and an extension to age 105. A trial also checks the retirement brokerage assumptions when the base plan ends before retirement. The preview withholds saved market results. [Live trial checks](../../tests/README.md#verify-kansas-live-trials) | Qualify all standard stresses and the saved state policy receipt before enabling native market runs. |
| Kansas policy receipt | A macro-free diagnostic uses the same protected state tax figures for pricing withdrawals and checking which plan produced a result. Calc and Mac Excel checked the fiscal years and rejected stale or invalid receipts. [Receipt checks](../../tests/README.md#verify-the-kansas-policy-receipt) | Verify all standard trial paths, then connect the receipt to the native runner and qualify saved batches. |
| Oregon wage cash and funding candidate | The 2027 candidate separates transit, Paid Leave and federal payroll wages. Python prices the proposed draw’s federal tax, calculates its allowable ACA credit and uses that credit for Oregon income tax. [PR #128](https://github.com/Jon-275/financial-model/pull/128) · [PR #136](https://github.com/Jon-275/financial-model/pull/136) | Check the earliest feasible draw around Oregon and ACA thresholds, then match the worksheet and desktop paths. |
| Oregon funding thresholds | The independent whole-cent tests recover the first funded draw when an Oregon tax cliff makes a larger draw fail. The tests also cover ACA boundaries, including cases where a credit change makes taxable income cross the same Oregon bracket twice. [PR #129](https://github.com/Jon-275/financial-model/pull/129) · [PR #139](https://github.com/Jon-275/financial-model/pull/139) | Extend the search proof to full-precision balances, investment income and conversions. Transfer the same cases to the worksheet. |
| Oregon income forecast | The independent calculator derives a labeled forecast from an explicit CPI-U assumption, preserves fixed thresholds and reproduces the published 2026 legislative schedule. BLS did not publish October 2025 CPI-U, so two 2027 test assumptions are kept distinct. [PR #131](https://github.com/Jon-275/financial-model/pull/131) · [BLS source note](https://www.bls.gov/cpi/additional-resources/2025-federal-government-shutdown-impact-cpi-faq.htm) | Use a dated forecast or a published table for each year and link that basis to the saved results. |
| Oregon payroll forecast | Future payroll estimates use the same year’s federal Social Security wage cap and state the Paid Leave and hourly rates used. A mismatch in year is rejected. [PR #134](https://github.com/Jon-275/financial-model/pull/134) | Carry hours and wage bases into annual and trial wage cash. |
| Oregon worksheet quote | Calc matched 124 valid candidates to Python across both named Oregon income bases and both filing profiles. The checks include ACA and Oregon thresholds. The worksheet withheld the quote in 24 invalid cases. [PR #135](https://github.com/Jon-275/financial-model/pull/135) | Connect the quote to the full-precision withdrawal search and reconcile annual payment and carryover. |
| Oregon annual workbook preview | The dropdown, income and payroll taxes, withdrawal and cash settlement passed seven cases in Mac Excel and Calc. The Single, Joint and exact Marketplace cutoff saves reopened with the same results. Unsupported scenarios withheld the projection. [Workbook PR #140](https://github.com/Jon-275/financial-model/pull/140) · [Exact checks and fixtures](oregon-preview-evidence.md) | Extend the rules and forecasts beyond the guarded 2027 cash year. Reconcile the broader workbook inputs, conversion comparisons, market trials and release artifacts. Windows remains unverified. |
| Oregon multi-year reference | The independent model follows dated tax and payroll rules through annual settlement and market repricing. Fictional Single and Joint fixtures each completed 1,000 market pairs and the 33 standard stresses, including coverage through age 105. [Calendar PR #143](https://github.com/Jon-275/financial-model/pull/143) · [Withdrawals PR #144](https://github.com/Jon-275/financial-model/pull/144) · [Reference PR #146](https://github.com/Jon-275/financial-model/pull/146) | Use the independent model to verify the next workbook tax cases. |
| Oregon dated workbook settlement | Mac Excel saved and reopened the guarded two-year Single and Joint trials with the same results. Calc matched the longer dated projection, including required minimum distributions and longevity stress through age 105. [Two-year settlement PR #147](https://github.com/Jon-275/financial-model/pull/147) · [Full-horizon preview PR #150](https://github.com/Jon-275/financial-model/pull/150) | Carry the dated settlement through the additional tax cases. |
| Oregon native market preflight | **Mac verified.** Single and Joint each completed 1,000 pairs and all 33 standard stresses. Both saved and reopened with 2,033 outcomes and a matching policy receipt. Each matched the independent annual calculation and all three ranked funding histories. [Native candidate PR #151](https://github.com/Jon-275/financial-model/pull/151) · [Exact Mac evidence](oregon-native-market-evidence.md) | Qualify the public workbook, PDF, and guides after broader tax coverage passes. Windows remains unverified. |
| Oregon Marketplace credit | The dated candidate uses each year's confirmed coverage, premiums and federal guideline to price withdrawals. Calc verified the Single cutoff and fixed 4% inflation. Calc and Mac Excel matched the Joint member and Medicare cases. [Independent candidate](https://github.com/Jon-275/financial-model/pull/154) · [Joint worksheet evidence](#joint-oregon-marketplace-worksheet-verification) | Carry the correct credit through saved native runs. Expand coverage for investment income, benefits, conversions and survivor filing. |

### Shared Oregon Marketplace preflight

Mac Excel 16.115.26112215 recalculated, saved and reopened seven fictional files on November 30, 2026. The selected state, filing profile, calculation gates and receipt status agreed before and after reopen. The macro-free build keeps saved market results disabled. Use the [fixture tests](../../tests/README.md#inspect-the-shared-oregon-marketplace-paths) to reproduce the calculation checks.

| Case | Independent check | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- | --- |
| Single, 2027 cutoff and 4% stress | Matched credit, tax, cash and 8,190 receipt fields | `39ee71ac93e31ea6446ee2ee599e6343d4f3d1b941ad5f595d56a19a498a7b13` | `02aa72bbc9ba6ee8d1a6d3f9d334df6d416fc6e4d9e17f19f62f28afb13b1e19` |
| Single, variable inflation and returns | Matched the independently priced path and 8,190 receipt fields | `8634a61a652f02c1a9ed7c08e8b4b923458fbd53b01b389b91ac85ed24422211` | `c9f4cdd38ba6a27068d93efd908779b160e094709af7fad9429881430fe1ec41` |
| Joint, one-year base and age-105 stress | Matched the independently priced stress and 8,190 receipt fields | `c132d5fe5c7c90e6c8c4c410beff30e787336ccafb1e07ae767a6cb45bcccd80` | `b7610e46d05ac5a1a4819ea7a0214bb4fb0a99e02c52a234b928f71c1a137b79` |
| Joint, 43-year base and age-105 stress | Matched 4,214 annual values, the stress and 8,190 receipt fields | `8bc7dcb1d25909644af0b72a2e08dfd3a3c118a08178ab45a8088a2aa0764636` | `4c0a604c29034390a822ca298841f2ac2fb358f2c96157f779fbcf789fde68c6` |
| Joint, missing spouse stress eligibility | Withheld the base and selected trial | `1d2e6b1c81156cf4f895f0bebffb5c9782c555aa3cf449ac176aaad60c0e6579` | `35b62abb994c58106a2a93f428b9428e56a85b326e7f52ecac30f1d53ed3eaf1` |
| Joint, coverage beyond 2028 | Withheld the base and selected trial | `a363353c7d542d98756d97e1307ea9a637009cc2910ec2acd5f3a13d9f1a22cb` | `37aa98dc888b0daf0c1a2c5e4ba1ee3115b1968c1771021afe28d8b32e4f4248` |
| Joint, missing stress-year Medicare cost | Withheld the base and selected trial | `ee08a67a600c7e98935cb9405aa49748bcbd561d2aa56a0f70710d289f5aa153` | `7d1a24a8e3c93c8b4584f2d063ad90e773cae878e559efc70031f92eb9fd635a` |

### Shared Oregon Marketplace native verification

Mac Excel 16.115.26112215 ran and reopened four fictional workbooks on November 30, 2026. Each full run used seed 2026 and recorded 2,033 outcomes, including all 33 stresses. The independent reference matched 579,405 capture values, 14,376 ranked funding values and 16,380 saved receipt fields per full run. The receipt stayed matching after reopen. The 2027 and 2028 eligibility inputs and the age-105 companion were held fixed across pair counts.

| Profile and pairs | VBA elapsed | Source SHA-256 | Reopened workbook SHA-256 |
| --- | ---: | --- | --- |
| Single, 5 | 5.709 s | `0048eec0b0a9132766bb55c93a7bf7e6952a129ef4e79ea38ff6bbee25588290` | `a831203c707c019d65afbdd893b9363fb078b37c46780636056e8ddc66939c12` |
| Joint, 5 | 6.277 s | `f774df4a5eae0b3dfe8bf17e4cd4719acbfd74fd7369ed38162a611371fb950b` | `0fee5c26b591249c34737bfb86a5ea811f09c41a686a14cf0d7e85a3e956ec5a` |
| Single, 1,000 | 137.089 s | `ce27e456b95d6a0a29b67d552bf4bc5bdb0021d9ce152608acb35cb03a8a2798` | `a85f978a0f475f4d123a7dec3553d6a3b30590abe0a3fd356b009a8909fbdade` |
| Joint, 1,000 | 121.428 s | `3c82b3ee9f048f777201570e663d3e59debac634eecf9ccc3a5c6c9a4e93059a` | `44504418a2603da4f6d804fd181e25761db9c6d4b0a9c65cea0ed48b0431dda0` |

The same native package passed five-pair comparisons on CA Joint, FL Single and TX Single. Each matched 43 outcomes and three ranked histories, and kept the Oregon receipt inactive. The Oregon case missing the 2028 spouse eligibility refused publication before it started. All four saved and reopened in Mac Excel.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| California Joint | `67e390ace23d56276c3d70e241cb40b3046939c94108b7d39cd1a2c4a3d646cd` | `559d3f49d9620351c9b7a2f425fc91db9ec5e845b566a96fb70c2f46ee116dab` |
| Florida Single | `64ab7fdcd26a8d06cbe4a0195a9431af75873d20134089649aa82c62117fc94f` | `d5bcbd838af70016d3cd21b98cbd163c1402f776a4f103c272cec09789fd2ee6` |
| Texas Single | `2744c736c57b28c2b057377477490478f2bf2106ae2382382fdc3d9cc405bf1b` | `da1512ea4c2d71bc9df6d9e0b8f990254ebaf1a7e160aa88308c6b89d409e3a7` |
| Oregon with missing spouse eligibility | `7f0c858c11d4f5cace93ba18b8907d1e37af34c13ab9c969098fb607031b301e` | `5083834faf29879d4b2117c5a884e65c537004d999bf098346530724de829f8c` |

The fictional plans use the supported ordinary-income and Marketplace scope. Broader public qualification still needs the eligible retirement-credit cases, the shared release package, and matching print and guides. Windows remains unverified.

### Oregon retirement-income credit guard

On November 30, 2026, Mac Excel 16.115.26112215 recalculated, saved and reopened four fictional cases. The guard checks possible year-end eligibility through 2031. The worksheet withholds Oregon calculations if a qualifying taxable pension could arise and the credit is absent from funding. Windows remains unverified.

| Case | Confirmed result | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- | --- |
| Oregon with no eligible payout | Base and trial matched the independent receipt | `4c5a0afef6f1cc60a3e3a60755ac118f9ef5ea506ab84ecb439d7bd3c205e3a4` | `3ff3865859c04c5648ea5832a28d12a2cf0c4955e3d26df583b4538a245587ca` |
| Oregon, possible eligibility only in a later stress year | Withheld both base and trial | `c78185bc95d9bf36fe8a2d866b2f1ba69f1a8187266d5928eaae3b62628b3d2e` | `580bbfe48c821b0c03702b7acbc2474a72ef022135da53eccd6f430925497b65` |
| Florida with dormant Oregon inputs | Base and trial admitted with Oregon scope inactive | `a907b0ec60866a9bbc090165e2a6517856ab09487d4728bbd27fdb53c793048d` | `712f9bd5b928e7a3613b3739cc718bf8e526520a9b5f80ed0f8733878ba5dafc` |
| Texas with dormant Oregon inputs | Base and trial admitted with Oregon scope inactive | `236a81dc5bf2714a5b2f82529ab58268cf4b6a9aff36f9ecb425a29ba1821186` | `e7285cadef1881deab0ba0842a439743544568db5fa8741cae2eec0d1119be5d` |

### Oregon IRA credit in annual and trial funding

Mac Excel 16.115.26112215 saved and reopened four fictional credit-aware worksheets on November 30, 2026. The independent pricing matched the annual and selected trial income tax, credit, funding, balances and unpaid cash. The chart witnesses select the earlier draw because Oregon tax rises to $250.999975 at $2,000.01. Combined Marketplace eligibility remains withheld in this preview. Windows remains unverified.

| Case | Selected withdrawal | Oregon income tax | Unpaid spending | Source SHA-256 | Reopened workbook SHA-256 |
| --- | ---: | ---: | ---: | --- | --- |
| Single | $17,774.02 | $266.615875 | $0 | `11b667232b4f7a7b1a227d0bca0b91a1c3d9fd4e004d799c8060a02377617451` | `d41cd0b98220ab636f3b0a97cbd6abf3c0f9010be00ecabbd9b8671e581acfdb` |
| Joint, spouse owns IRA | $35,810.99 | $572.38581250 | $0 | `e25741a3d4df0110c044fb2ed33f56a74abbf723ad65097e5097d3c6b30f5e90` | `7771d8683f1ae7d1f57d5043665c6ca85c8c81410ed7fef73499fafa9a4cf37f` |
| 2028 tax jump, first funded cent | $2,000 | $250.25 | $0 | `1ac869f28c1b43d51881c42a7d23db5ea8246c5af9cf5870013e722bb7aedf23` | `82fe2aebeb0bf5c2c1e018069471468f3bd8b9775e614778fdd5f95161d53416` |
| 2028 tax jump, best shortfall | $2,000 | $250.25 | $0.01 | `f9d0d72a35405c4839a3d76e1385c7ab30d56990fc65739ada2cab85842d581c` | `bc2024d8921ff2e744423f801450b8dad0e99bc2362f556ee907b66c37203bda` |

On December 1, Mac Excel reran all four cases from the protected-main integration. The independent checks matched the withdrawals, tax and unpaid amounts above. All four workbooks kept saved market results unavailable.

| Case | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- |
| Single | `ba40eba9c176e288147408cb21547ec1c3b46b55c1f0f542c8b0ff3e99750812` | `8c1fd4505820a09d1aee65ebbd1acbd87c97ee6430a9d98f912bb0d0b1d20a5b` |
| Joint, spouse owns IRA | `04e38f70522001c1e84de1a2b453d43bd5766b109ab619e9881630e88d28b06c` | `fed0070b6cf4889413f141f23beab170b8080afe949b0be4aaf5a7337b29a9ee` |
| 2028 bracket edge, first funded cent | `9e4d126cd1dc49d98fb1277458acf8ec4834e9a92c81ba2cc6dfcb53284c7cc5` | `e7b8bf53e0f423175c3dfaaa7bef85f89db6f0fe2848ce446919520ae6de4e93` |
| 2028 bracket edge, best shortfall | `1d97e59c43b01f7d50bf3cf57ffdf4c021b9b42c4f9857243362da219d72f74b` | `77d6e8116766dfbfcbd9f7bf3253f891743d6755c03f6ce01439430f35d6548e` |

A local integration rehearsal combined the planned tax, worksheet, runner and report changes. The combined set passed 267 risk tests, 175 native tests, the report and documentation checks, and the Kansas, Oregon and separate-return Calc fixtures. The Texas Calc comparison also matched Florida and legacy California and exercised two Roth conversion amounts.

### Shared Kansas annual preview

The private five-state workbook adds Kansas to **Plan Inputs** and keeps its residence and exempt retirement inputs on **State Details**. It uses published 2027 Kansas amounts and clearly labels later years as nominal forecasts. It shows annual Kansas results for Single and Joint. Kansas trial inspection and saved market results remain unavailable in this preview.

Calc matched both Kansas profiles against the independent tax, withdrawal and cash settlement. The missing Kansas fact withheld all corresponding annual cash results. California, Florida, Texas and Oregon retained their existing annual and live trial values with invalid dormant Kansas inputs. The released v1.5.0 and private shared v8 compiler plans also matched their archived builds byte for byte. The full Kansas native evidence stays with the dedicated candidate. [Kansas Mac evidence](https://github.com/Jon-275/financial-model/pull/187)

Mac Excel 16.115.26112215 recalculated, saved and reopened the five annual-preview fixtures on November 30, 2026. The independent Kansas quote matched both annual settlements. Windows remains unverified.

| Case | Outcome | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- | --- |
| Kansas Single | Matched published and forecast cash years | `0ea2d95faa9aa144c144b12c2fa8c8ba645b4c5c8a3b96f516f8a4116c9887c4` | `652fc948e53370d2e7bd5ad3bb620cc5ca4b0a8799bc1430832ca2c8c94682c4` |
| Kansas Joint | Matched published and forecast cash years | `5c488d46e2440cb77cf7cc0e86aad0107a8448ba458bc871b7c662e6fd349327` | `252a7fd8da32cf8d8de61f8265ae1c674b6046d157b84049f30cb0e488b51fde` |
| Kansas, missing exempt retirement amount | Withheld the annual settlement | `5c78bac3219b0c33b928a71c6209e838e1363538d476f2f36b80351a55d9d776` | `aeb11586b2c7430ec5155ef7d9fe4b94b5107dc53995c43243517094c231d399` |
| Texas, invalid dormant Kansas inputs | Preserved the base calculation and trial | `499185d8eb85cf327c65d6b500db4df49248ce202602f126b76ed643450776ab` | `6ce1b3228cf0d864ca73a47416e5b82f9bf6298da770cb23af36b55d6bcbd8ad` |
| Oregon, invalid dormant Kansas inputs | Preserved the base calculation and trial | `6cd34c5ca536ef1dab01d098966ce0f472464274bd1b7046dc2b5238dcdfd8b4` | `9a79f5eed9850b69d9a200e718b077c3cde6c87b1db106d85d8f35ae5b0bf37a` |

The next private shared preview adds Kansas trial inspection with fixed inflation. Calc independently matched a Single inflation stress, a Joint paired path, and Single required distributions through age 105. The preview withheld Kansas variable inflation and kept the Florida variable path available. Saved market results remain unavailable.

### Shared Kansas and Oregon trial preview

The private ordered workbook can inspect Oregon Marketplace cases and Kansas trial paths with variable inflation. The Kansas trial verifies each year's CPI against the previous cumulative index and the selected market path before it prices funding. A corrupt index leaves the affected cash amount blank and withholds the whole trial result. Calc matched the independent Kansas and Oregon prices. It also kept Florida separate when both sets of unused state facts were invalid. This preview keeps saved market results disabled.

The next private build adds separate Kansas and Oregon policy receipts to the shared preview. Calc checks the active Kansas policy figures and cash years, rejects altered figures and a stale exemption receipt, and keeps Oregon available when the unused Kansas figures are invalid. Matching a fiscal receipt does not enable saved market results.

## Build in this order

1. **State contract and Texas.** Define a new version for the expanded policy catalog. Resolve exact scenario codes to approved policies. Carry the selected code, policy version and filing profile through annual funding, the independent calculation, trial controls, saved results and reporting. Preserve the readers and runtime rules for published workbook formats. Verify Texas against Florida with identical assumptions and prove the state change makes the previous market run stale.
2. **Kansas and Oregon.** Implement the income adjustment and payroll components in separate PRs. Supply only the additional scenario facts each state needs. Reconcile bracket and deduction boundaries, Social Security and pension treatment, Roth conversions and investment income. Verify Oregon’s per-worker wage bases and any hours-based employee assessment around the calendar-year boundary.
3. **Missouri.** Add owner amounts where the source of income matters. Allocate each spouse’s Missouri AGI from wages, benefits, accounts, gains and adjustments before dividing taxable income. Preserve the surviving spouse’s income and balances after the modeled transition. Check one-earner and asymmetric two-earner households, owner withdrawals, capital gains and losses, and the survivor year. Require an actual owner amount where the result depends on it.
4. **Workbook and reports.** Under **Household and plan dates** on **Plan Inputs**, extend **State tax jurisdiction** as each policy qualifies. Keep **Household filing profile** in the same section and preserve the scenario columns. Show the selected state name and opening filing status on the results and identify the state policy year. Explain the Missouri combined return in the guide and show local and cross-border limits where relevant. Keep the fictional workbook, tagged PDF, previews and guides on the same release.
5. **Verify and publish.** Reconcile the base plan and a live market trial for every state and household combination in the release. The full six-state roadmap covers 12 combinations. Verify year boundaries, stale results after a selection change, retained history and rejection of unsupported codes. Open and save the exact public candidate in Mac Excel, run 1,000 pairs and 33 stresses, and compare the native PDF and tagged report with the saved values. Publish only after the protected PR checks pass. Record each policy, source, fixture and release in T3. Windows remains unverified.

### Oregon integration order

Repeat the independent market check with `PYTHONPATH=tools python3 tests/oregon_market_reference_acceptance.py Single`, then run the same command with `Joint`. Each run uses seed 2026, 1,000 pairs, 33 stresses, and three ranked funding paths. Pass `--pairs 100` for a shorter run.

1. Use a published schedule or an explicit forecast for each year. Preserve the source year, CPI assumption, Paid Leave rate, hourly rate and worker wage inputs in the scenario record. Derive the Paid Leave cap from that year’s federal schedule.
2. Calculate each worker’s spendable pay before funding. The cash ledger subtracts Oregon payroll charges from wages. When a proposed draw changes federal AGI, calculate its allowable ACA credit before the Oregon subtraction. The year’s tax amount then goes into the same settlement as the federal liability.
3. Match the full-precision worksheet and Python search around Oregon’s federal AGI thresholds, its taxable-income brackets and the ACA boundaries. Keep the first funded draw when there are two funded intervals. For an unfunded year, verify the best cash margin and closing unpaid amount. Include the whole-cent example as a separate reference and test fractional balances, signed capital gains, Roth conversions and a working-to-retired transition.
4. Carry the same calculations through annual detail, withdrawal comparisons, market trials and the saved result checks. Add Oregon to the public dropdown after the worksheet and desktop results agree and the workbook, PDF, website, and guides describe the same scope.

## Dated Kansas annual workbook verification

Excel for Mac 16.115.26112215 recalculated, saved and reopened both the 2027–2028 and age-105 Kansas workbooks on November 30, 2026. The independent comparison matched taxes, traditional draws, closing balances, carried amounts and the source year in each case. The long workbooks reconciled 43 Single cash years and 37 Joint cash years, including required distributions based on the traditional account owner's age.

| Mac case | Saved SHA-256 |
| --- | --- |
| Two-year Single | `9ecac2e67a1774bf87f34812853452ffe430e17bd62235e47e0c69c8b52c9203` |
| Two-year Joint | `e849fd1d635237f9d6b651eddc84ec4c91b18aabffba07705d78e76eb25463bb` |
| Age-105 Single | `5f6ace042e313f96db3fc52e2d34394d7ad3cd9277d20058d5e923329fb5e014` |
| Age-105 Joint | `1dea7e18ff3bf3de8ee7cf7f59f042f99d22721a43327ef31ed042c624e67d77` |

The Kansas amounts use published 2027 figures and hold those figures in nominal dollars for later years. The preview withholds saved market results. Windows remains unverified.

### Kansas live trial verification

Calc and Excel for Mac 16.115.26112215 reconciled the guarded expected-return, fixed 4% inflation, and age-105 longevity trials. Mac Excel saved and reopened all four fixtures on November 30, 2026. The independent comparison matched each admitted trial's tax, draw, source year and closing balances. Selector 2 withheld its trial values. Saved market batches remain disabled. Windows remains unverified.

| Mac case | Saved SHA-256 |
| --- | --- |
| Expected returns, trial 1 | `50480e758a79910e7cdbc60a4bdcba43ba826a989ef6de3aa5649eb40c1991ba` |
| Fixed 4% inflation, trial 2201 | `9efebfbb674dedff31d0b19e03759923593b28a4832bb43040b0306e3bb27643` |
| Longevity through age 105, trial 2204 | `a1ff4ecb41e909208f7109c88cac6248c5728bb23d4ce7ac25051ab0527b78b3` |
| Unsupported trial 2 | `7b8df671fd38eb9b901f8f59a7dda9b53e2ce76e978f8b04eacb4f180e5da228` |

## Results that must hold

- Changing the selected state or household profile makes the saved market run stale. The old history stays available for audit, and a completed rerun restores figures under the new selection.
- Older workbooks keep their existing financial results and format-specific rules. A migration preserves the user’s inputs and recalculates the market run under the new identity.
- For the same supported facts and year, workbook formulas and the independent calculation agree on taxes, funding and any shortfall. Scope warnings identify missing state-specific facts before a run.

## Ordered Oregon Market preflight

On November 30, 2026, Excel for Mac 16.115.26112215 recalculated, saved and reopened three macro-free workbooks built from `03029d4ee58c66f63e4b26f7d3b2315d52ab78b4`. The independent comparison checked that the Joint base stopping in 2027 still needed hours for a 2028 stress, that a Single plan used the scenario 2 column and that an employed spouse with missing hours blocked calculation. Calc matched the same scope and results. The preflight does not save market batches. Windows remains unverified.

| Fictional copy | Mac save SHA-256 |
| --- | --- |
| Joint with stress-year spouse hours | `99cef9ee34918cbe13559a674ccd9c312450893ce895b7d6e0299f8d3f7c9dfc` |
| Single in scenario 2 | `f6fff46f1c8eec5874e4181364136589146abe936a36698d586cf94096f0c3f7` |
| Missing hours for a working spouse | `2eb7b0f54c26d416e8771b5d1d9b5fd6365d89c3adccf32c71b0223cb6da4311` |

## Ordered Oregon native market smoke

On November 30, 2026, Excel for Mac 16.115.26112215 ran five pairs and all 33 standard stresses per filing choice using the Oregon-only ordered candidate `bcb098111772238383c1afa271e509ad8941b16f`. Each workbook reopened with 43 outcomes, a matching receipt and current results. The independent verifier matched 12,255 trial values, 14,376 ranked funding values and 16,380 live and saved receipt fields per workbook. The Single annual comparison covered 784 values. The Joint base ended in 2027, and its age-105 stress source independently covered the additional years.

| Fictional copy | Source SHA-256 | Mac save SHA-256 |
| --- | --- | --- |
| Single | `fe496a93f4964a2adfe803b6a421a3145c8fd68fdd83da2aa5311ec996fd4b15` | `653be6cdb036155c04005ddb0aa8ee6b533a684c91f65f3788d1001252c23aa3` |
| Joint | `06b85eb9b2608ce4c04c390be8eecf5f0718c0cb38d824cbdf088fce0c5d7c05` | `41faf2deb4cdb12922ebcb95d8bc841a72afedc2ed3005088c0b5b3e2dea15ee` |

With missing hours for a working spouse, the runner stopped before starting and preserved the results status, outcome count, selector and receipt status. The verifier compares the saved VBA source, including Excel's changes to the casing of two member names. The [reproduction steps](../../tests/README.md#verify-the-ordered-oregon-candidate) use ordinary income and brokerage cash held at cost. They exclude Marketplace credits, conversions and survivor filing. Integrating Oregon into the shared public workbook and qualifying that package remain open. Windows remains unverified.

## Shared four-state workbook preview

The macro-free workbook at `43261f513dd58353d256dd91e5de93d134da5b81` combines California, Florida, Texas and guarded Oregon on **Plan Inputs**. Calc matched all six already released state and filing combinations to the v6 workbook and checked Oregon Single and Joint. An inactive Oregon calendar neither changes another state's results nor populates its Oregon receipt.

On November 30, 2026, Excel for Mac 16.115.26112215 saved and reopened five pinned copies. California Joint and Texas Single each matched 2,074 base and live trial values to v6. Independent Oregon wage cash matched both profiles for the 2028 stress year. The stress reached age 105 in 2069. A duplicate Oregon fiscal year withheld both ledgers. All copies kept saved market batches unavailable.

| Fictional copy | Source SHA-256 | Mac save SHA-256 |
| --- | --- | --- |
| Oregon Single | `98f53df642442c1b73bb6964742e5cf07805bb9f708905cc86df54f3953bbf2b` | `5e0629c999787a830a4dfd7d1e6249d06ed2d8504014dd5265bce2f2c3de838c` |
| Oregon Joint | `16f0c9154f24bfe39fc7141b23017afea56a69f4e3428442e1bbaa4355173505` | `f2b3c110b18d9df29e190292bd3a28009948967096a4e3bb072c7134e4a1f5a8` |
| Duplicate Oregon fiscal year | `856949b3c80cb7e2d00fd45de1e637c68a8813a8ecece1d3fe92aa36991cebd4` | `836c90a42f7d8a30824fc061efdddf429c9dc7632772139797028605ecd5706f` |
| California Joint | `7efce2936d4df956680edbe886dda55986ed9aaf3c9204ea087766e2308b386c` | `5e2986d06c7254567e4d527056a8594eb10c21854c614fb189fbfc0eae3f6f48` |
| Texas Single | `bbf057d509cb577b87cb7f04bdcbf2b148d0ba08ed420967c3e34d6c5ffc99d4` | `aa680c198ed044bded5d7bf2d0063c844d661b737243ec0f9cee6b8125eb8100` |

The enlarged workbook moves some common cash inputs outside the v6 runner's refresh range. The next native version needs to cover the expanded dependencies and bind the selected state's rules to the batch. This is a development preview. Windows remains unverified.

### Shared native runner candidate

Source `eb60678b8d59ec6786eae16a654c237ca60ab479` builds a private macro-enabled candidate with a new run identity. It recalculates the full shared workbook before each capture and uses the typed Oregon receipt only for an Oregon plan. Calc verified five valid state and filing examples and refused an Oregon plan with missing spouse hours. The independent Oregon comparison matched the annual calculation and the base and stress receipt fields for both filing choices.

On November 30, 2026, Excel for Mac 16.115.26112215 completed, saved and reopened 1,000 pairs and 33 stresses for each Oregon filing choice. Both had 2,033 current outcomes and a matching receipt. The independent comparison matched 579,405 trial values, 14,376 ranked funding values and 16,380 typed receipt fields for each save. Run time before saving was about 185 seconds for Single and 143 seconds for Joint.

| Filing choice | Fictional source SHA-256 | Mac save SHA-256 |
| --- | --- | --- |
| Single | `8cc7569f98a218a20fd52c941e7c416d7bac231251e5838a2667195f1e54a0fe` | `bc5bc74f407adfd847841daf1b46b8f09d374adf6cad4bbab79ea21ad75332d4` |
| Joint | `fe038697b08cf7e0e7072211249185ffde964adbcd2256ffe474870c45b52e1c` | `f0a8e0bbdb4e25fc180de15014fafb3759ab9ec970d1f3212055281d4112a444` |

Mac Excel also matched independent five-pair runs for California Joint, Florida Single and Texas Single. Editing the selected Oregon plan to Florida hid the old results and retained 604,004 result and receipt positions. The successful Florida rerun left 8,190 dormant Oregon receipt positions intact.

This candidate covers ordinary Oregon income, worker hours and cash brokerage held at cost. The Marketplace, investment income, conversion and survivor cases still need release qualification. Windows remains unverified.

## Joint Oregon Marketplace worksheet verification

The dated diagnostic accepts separate Marketplace eligibility for each adult in 2027 and projected 2028. The poverty guideline comes from the tax household, and the benchmark premium comes from the adults covered in that year. Calc passed 12 cases. Excel for Mac 16.115.26112215 saved and reopened three Joint cases on November 30, 2026. The independent calculation checked draw, credit, Oregon tax, total tax, closing balances and cash.

| Mac case | What passed | Saved SHA-256 |
| --- | --- | --- |
| Primary enrolled, spouse on Medicare | At exactly 400% of the two-person guideline, the credit priced the lowest funded withdrawal. The fixed 4% inflation case passed too. | `303d4b614d8d9b6045fa751d38dbd9914513b85871f58baada840d6b1affe7ef` |
| Covered adults changed | The worksheet used spouse-only benchmark costs in 2027 and both adults in 2028. The small brokerage balance carried across years. | `22db3ebb63157ea6762e185559bcb4481b4c4d3644395cba5c99e95f107a25c4` |
| Ineligible Medicare spouse | Both the base and trial ledgers withheld the projection. | `a1a9902f29e7c7ee0f0ae42f69d22e0901555636ff37ab17b633b54953234b6b` |

This worksheet is a development preview with saved market batches disabled. Windows remains unverified. [Build and verify the Oregon worksheet](../../tests/README.md#verify-the-oregon-candidate-worksheet)

### Ordered Oregon Marketplace preview

The ordered version places dated eligibility by adult and worker hours on **State Details**. Open it from the section index on **Plan Inputs** and use the same scenario column on both sheets. The independent reader checks each entry and its year and adult before comparing saved results.

Calc verified the Joint projection and fixed 4% inflation trial. Excel for Mac 16.115.26112215 saved and reopened the ordered Joint case and the ineligible Medicare spouse case, then both matched the independent check. The Joint save had SHA-256 `b7f0c6bce0c9452dd40868efaf240fd57c2bffea89ed3ee353f17c1929449794`. The refusal save had SHA-256 `c0bdc6f0d0e617494e1552ce4ce4d9b963e2fa6f61e1d0ee0108f7c4ec01d87a`.

This worksheet is a development preview with saved market batches disabled. Windows remains unverified.

### Missouri proposed-draw Mac evidence

Mac Excel 16.115.26112215 recalculated, saved and reopened four fictional worksheet cases on November 30, 2026. Three accepted cases matched the independent tax and cash settlement, including owner balances at the 2028 opening. The worksheet withheld all 16 displayed results when asked to price 2028. This is a guarded 2027 estimate using the documented CPI assumption. Windows remains unverified.

| Case | Confirmed result | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- | --- |
| Single, exact coverage | Tax paid and verified 2028 opening balance | `19a12b793676641c0437868c86458d9b8688e329aec1ade88e4bf4594acdc532` | `fbc2857fcc587d5be686b52865dda73199e84e7403baf45d639482a142533fee` |
| Joint, first funded cent | Cash remained and both owner balances matched | `57263e49459fab50ccf5e12d952b3a3a7dd8633f6b18e36c7c950d0012e0cf97` | `759dd1397402a9040c3c7c3562b8dab30b256a1a4027cd368320387927284fcf` |
| Joint, one cent more | Shortfall matched at the tax threshold | `0fd3b55af1deae682c6efd39cbd71b0fe7f72202ec86677498865a9b5783660c` | `7f26fb2b131c909c0840d21fc790c4dcc7170e4fd41897710eeaf2473753f30a` |
| Unsupported 2028 calculation | All case results withheld | `c0c82017d7694202480f34347fedfc3cd6b3e0a715484b985978459cab36aebc` | `2724b0e8c51bc1fe91bb85bb92ea73928895d2243289dbabfc774f446d537f45` |

### Missouri automatic-draw Mac evidence

Mac Excel 16.115.26112215 saved and reopened three fictional automatic-draw cases on November 30, 2026. The selected cents, tax and dated owner balances matched the independent reference. This diagnostic searches up to $25 of accessible withdrawals. Windows remains unverified.

| Case | Confirmed result | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- | --- |
| Single after the tax cliff | $21.18 funded the plan | `78bd18fa93d01cab633bcf634e727d0c4f5708c3792d5f9f26a2039c90844862` | `df1e1fc7393cc5e99fce3218a45f608933156e17522b4ae60ffdf76b51bd8592` |
| Single with no funded draw | $0.02 left the smallest unpaid amount | `65cb383461fc892c0d85ef5f4e6eed3d6e7d37bf7be1873427f3c51ed568d396` | `ad4c9e34aeb7725cfe879f75b0628dc2668e905a21c11444fd165136f671b424` |
| Joint, spouse draws first | $0.03 from owner 2 funded the plan | `657c30687e32e8b20b9a4d0db6d43218fce63135e6e3fb531c7a98b5088e9e5a` | `fcd92bf159b4f66ed363161bff71cc64ae4e8bc0c6f4d39e8185edd6f7c503dd` |

### Missouri larger-balance Mac evidence

Mac Excel 16.115.26112215 recalculated, saved and reopened four fictional prepared worksheets on November 30, 2026. Each matched the independent tax, selected draw, payment order and dated owner balances. The interval search examined the full available cent range using the quotes below. Windows remains unverified.

| Case | Draw by owner | Tax quotes evaluated | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | ---: | --- | --- |
| Single, tax-cliff recovery | $21.18 | 23 | `e3a470124a9696962189d9210b9ce6b0504ff32cf6d7a2bc34a4e8df8fd8bb1e` | `e7d7c8a5bd9d773cf84b2b59021ecb279d6a0fc281b2832ded821413e5363ae8` |
| Single, smallest shortfall | $10,000 | 6 | `dcfa48684d7aaa9a5fd095a4974661302b24f878c2968785a2a9661dfdb3e7f0` | `6b239fa3e21534818676eaa24d7205c3db6305734621f29f9582d978266ea97e` |
| Joint, primary draws first | $8,000 and $5,079.95 | 273 | `9c72b24f1970a7cd805538e7f66161f9d032a17206f07c079782f45bb0a10429` | `532f8fae2b552143bfb6c611d651b36af06d010b6f900043f40b8a77885af0d7` |
| Joint, spouse draws first | $5,079.95 and $8,000 | 269 | `7536606638585d2fe577e5576600459ae95d6dc2393ad82dd6159eb2a7dd4b83` | `4faba31d4e1cbc5249270ce1e4ea1efcfe27a731e04355e5d7dfe4d83f169599` |

### Missouri two-year workbook Mac evidence

Mac Excel 16.115.26112215 recalculated, saved and reopened the four exact prepared workbooks on November 30, 2026. Both dates matched the prepared checks. Each 2028 opening agreed with the preceding owner balance and cash, tax and bill carryover. The forecast uses the documented nominal Missouri chart and explicit federal index. Windows remains unverified.

| Case | Verified result | Source SHA-256 | Reopened workbook SHA-256 |
| --- | --- | --- | --- |
| Joint | Carried $5,350 of bills and matched both 2028 owner balances | `3627b04b2b2c76c183d1f6e5b77ae5d0f985435c935bff1439ff5cdc33006ebc` | `756671d3bb33e7afeb995531cabd696c65c190a88f705496a9944732e7bb483d` |
| Single | Carried a fractional bill and matched the tax-cliff shortfall | `4b2e05d7ebd5aa107b982083c8607987122507b22b213a98808a034029e160b3` | `f264231c94ce9764792c342ada1aeea81f56025f672866403eaed7609b921dc6` |
| Single with carried cash | Carried $0.001 and settled all obligations | `276177a6ea7b2a929f4502ac1ea9fccd8e1b48c29800d81ad1912586743681e4` | `86b1e9555a79741fa1728bee57dbbdd8263938b1e1ffcac347f587951223ba87` |
| Single with carried tax | Paid $0.001 of deferred tax before current bills | `4c176e195edd795d67eac81f47c2bce760cad6cf7c9b0e1ef922aff76220f414` | `2cbdd76a268d91aa1a92d8acd6bae78b9febfda604fccccca6ed384d4834e805` |

After refreshing against `4e316b70`, Mac Excel repeated the Single and Joint saves on December 1. The Joint 2028 result paid the carried $5,350 and retained $571.63 in the second owner's traditional account. The Single check preserved $0.017136 of unpaid bills and left the spouse result blank. The reopened hashes were `c9f6b8703b27540b37fa2c0103e7bdda4927d040f00a98361efad8c8ba0c83a6` for Joint and `05e0c94bae7d6d3303b42ba1494b5ed911ac79924dff2994cbfebd275c11ccd1` for Single. Both passed the workbook error scan.

### Missouri live age-65 Mac evidence

On December 1, 2026, Excel for Mac 16.115.26112215 recalculated, saved and reopened these fictional two-year worksheets. The independent calculation matched the selected spouse draw, tax, outstanding bills and the 2029 opening. The bad healthcare link withheld the 2028 figures while keeping the verified 2027 result. Windows remains unverified.

| Case | Verified result | Source SHA-256 | Mac save SHA-256 |
| --- | --- | --- | --- |
| Before the threshold | $49,999.99 spouse draw, funded | `91fe48b5fe0ffbc95f346ca27b082e9593c0bb51c44d9ab675459f319119f299` | `60db925b7c0a2e33f63438c010555f62a5755a12ae6b520e002900123391803c` |
| After a one-cent spending increase | $50,004.55 spouse draw, funded | `b4c65269720754483a49b56697d2321a384aea97665aec08a69d5ebe3eb62ae4` | `05982240021f03b2d32ecb5f5ae76bb74330cb6eeac4a037f220d1f55346de90` |
| Limited access | $50,000 spouse draw, $0.00048 unpaid | `0f18da0bed86f2f68bbe771b05aa44fd0a88b69e19225037300f3b5995fd84fb` | `2740d5415e3172a38021951a27438bf314e984b68664385f6226440acd3ebb83` |
| Omitted healthcare | 2028 figures withheld | `59e1016135cb134dfcd2d0d99a614290a33d35aa1606968dee7c766b7a85affb` | `5247fc7b6e1032c199300e8cf1600b30b1c6cc40b7a24467416121fb43cf8bf5` |

### Missouri 2029 shared Mac evidence

On December 1, 2026, Excel for Mac 16.115.26112215 saved and reopened six fictional shared cases. Two Joint cases and working Single matched the year-end owner balances, unpaid costs and the 2030 opening. Broken prior cash, an inconsistent opening and missing dated evidence withheld the 2029 figures. Windows remains unverified.

| Case | Source SHA-256 | Reopened SHA-256 |
| --- | --- | --- |
| before-cliff | `110e1fb6aa3a04bbf7b7eaef3ef7767a3a36627ed93c844c01b6f51d55b0d4f1` | `7cdfedc9a4f109ea63b5d523381b90c889c846ce76ca79726d81c849d85543be` |
| after-cliff | `a1a12bb91748220bab0b10592691d55eebf03a69b42512d34db44443966b4600` | `ee90c594c7275b14bd5b1ef4c8f4ad419fc17466a5b0ce043249ef21753bde5e` |
| working-single | `db1ff9b5676afac6f51e5ed84f44c8dfe81238c3b98673a762987c245c052f11` | `e57a904b3d748c839ee0d1c2151cb8cc25f58285e9008e3f91c5379a1c4276bd` |
| broken-opening | `8c182939958759c5c5206b9fca44e9309baf84b3b9ed6b04cd35e0092f42e0e8` | `94bccc01cf59894526fa84510a8e14911bdb0672aa97238d7f4386fe5dc91af5` |
| damaged-prior-close | `ffae9ec41dc33b49e041b13df23c511667154bc285bbffa17521f043be66162e` | `aeb32e9c9b22d7a92484f59b7bf882b3956a73157363ce1a91e4298b38f86264` |
| missing-receipt | `7ee3a89edcb0722d8a8d0bd41f537cd1179bfb2f4b9ac74e4c2e76b09fc0aacd` | `5946a3fec50149e401e2d0ec83bf339018b435624bcc4e27c9b0f83cdf2343fa` |

### Missouri aged horizon Mac evidence

Excel for Mac 16.115.26112215 saved and reopened six fictional cases on December 1, 2026. Two Joint and one working Single case matched the independent year-end balances, unpaid amounts and 2032 opening. An altered 2029 owner amount, a broken prior-year link and missing 2031 evidence withheld the affected results. Windows remains unverified.

| Case | Source SHA-256 | Reopened SHA-256 |
| --- | --- | --- |
| before-cliff | `33de546d2f5e02f79445593d0973aa8964a985d0983315f90a94c1e775aeac54` | `53bcd071956f6661815f6ef9fa5c29f375b3f43b2e4a737df66f69bc512ae69e` |
| after-cliff | `0b91ffa3a5517b1a0772f3f5bb067b6bb4f6759afee6ca49b3f8efed600c14fb` | `a28515777e69a3b442e84e22e9d6cd16c14e80d2b65b5c9636a5e3ae5780528e` |
| working-single | `4075e387f2f9e777ecf7f9595b8d46f525dfb191d17b689f1089cebaa881d119` | `85e4034ab82e1ab552ddab595d1b3f16293da67ed382ecbdd6d3af1bfaf4083a` |
| damaged-2029-owner | `39a6c50382067b4708ddb4ac133f51efc9d1729363fa566783ef2337fc1feabe` | `2ec6572cc9d7650f36f55eafc04f78acf718acff2fa966532b516044cbe4ff97` |
| wrong-predecessor | `a336fe6c479f5cfc9c6ec272a6947f7f8df3cfc830ca3c9ec220393b2fba1e8b` | `3230498144b90d635fa9f275db69ecd22f44cb31bb80afae8d3a82d3cad01f32` |
| missing-2031-receipt | `f13f61cba4b63d0ff7f663652dd56317f41a443417384d396125137731b172c7` | `b70eb47a10cab508eea47054f038fb5e61f7e8cb85f30609f7a46e4da2e9219f` |
