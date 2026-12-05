# Replay the editable Missouri diagnostics

Repeat these fictional cases in desktop Excel for Mac with Automatic calculation. Use a fresh copy of each candidate. The [evidence record](missouri-editable-evidence.md#live-calculation-diagnostics) lists the exact Mac saves and comparison counts.

## Builds and verification

| Check | Workbook source snapshot | Native writer snapshot | Candidate SHA-256 |
| --- | --- | --- | --- |
| Four-year Single base | `ba3c2998` with the final worksheet quote's three account endpoints kept active for Missouri | `7a90c49c` | `4cb595ef98e0c06cba206ae3b22dfbe5c7541dc9bd03a778150f826745a2ed6f` |
| Four-year Single and Joint market diagnostics | `5373b791` with the unquoted Missouri policy references from `62457aeb` | `091157c2` | `d7c41b97c6d160f1ca122d93969025b46fbcea0e34f2f6f8601875fb7870cbbe` |
| 41-year Single base | `8abeecde` qualification assembly | Same checkout | `5512ed34e9e804f3e93cd8a59761b3c3df1df405c7d349b47f7273b2ec0572b3` |

The three assembled source hashes are `0c2b7bd81de76e57da536a8a2e385d2565a150d060c2c96e6217baf23fa69313`, `f9a33d43aae8b0fda5724c064259077485f94f626b0f91517098ccb04faee345`, and `e9c001000e88a8e7d1e45f1af886de8f360340049349fd5d107a128de5ab2f7b`, in the same order. The first snapshot applies the account-endpoint part of `6ba64c2b` before its admission change. The second adds the Excel form of the policy sheet reference. The assembled workbook for the 41-year check includes both.

Use `--test-ordered-six-state-editable-missouri-funding-source` in `tools/model_plan.py` and `--retirement-missouri-funding` in `tools/package_macro.py` for the first build. Use `--test-ordered-six-state-editable-missouri-marketplace-source` and `--retirement-missouri-marketplace` for the other two. Both macro installs require `--retirement-editable-missouri` and the assembled source SHA-256. [Workbook build and desktop checks](../../tests/README.md)

The four-year market comparisons used independent audit revision `950ac24c`. The 41-year base comparison includes the exact cash precision correction in `4c774cc7`. Run the checks on the actual saved Excel file.

```sh
PYTHONPATH=tools python3 tools/missouri_editable_audit.py "$saved"
PYTHONPATH=tools:tests python3 tests/missouri_editable_market_acceptance.py market "$saved" --pairs 1 --short-smoke
```

## Four-year cases

Start with the corresponding Kansas Single or Joint overrides in the [fictional matrix spec](six-state-mac-release-spec.json). Use scenario 3 and the same asset assumptions. The addresses below are logical `Inputs` addresses. Map them to the editable cells on **Plan Inputs**. Use the State Details addresses directly.

| Input | Override |
| --- | --- |
| State and name | `F136` starts as `FL`. In Excel select `MO` on **Plan Inputs**. Use `Missouri Single diagnostic` or `Missouri Joint diagnostic` in `F7`. |
| Dates, income and savings | `F53=68`, `F44=18000`, `F45=67`, `F25=26000`, `F51=28000`, `F26=215000` |
| Spending and coverage | `F37=42000`, `F101=0` |
| State Details | `F31=1`, `F32=0.6`, `F33=0.4`, `F34=1`, `F35=1`, `F36=0`, `F37=0` |
| Risk_Settings | `B29=1`, `B30=2026`, `B31=1`, `B32=0` |

For the Joint Marketplace check, use these additional logical overrides.

```text
F101=1 F102=1 F103=1 F104=65 F105=65
F106=12000 F107=10000 F108=500 F109=500
F110=0 F111=0 F112=0 F113=0 F114=0 F115=0
F116=0 F117=1 F118=22000 F119=12500 F120=10500
F122=34800 F123=35000 F138=MFJ F139=MFJ F140=2025 F141=2026
```

Open **Summary**, calculate, and save. For the market checks, run **Run market risk** before saving. The short audit covers the paths within the four-year calendar and reports the three longer stress paths separately.

## 41-year Single base

Start again from the Kansas Single overrides. Use `F7=Missouri Single example`, `F8=64`, `F25=68000`, `F51=70000`, `F26=475000`, `F37=37000`, `F53=105`, `F54=999`, `F44=22000`, and `F45=67`. Use State Details `F31=1`, `F32=0.6`, `F33=0.4`, `F34=0.55`, `F35=1`, `F36=0.5`, and `F37=0.6`. Keep the matrix risk settings. In Excel choose Missouri and Single in scenario 3, calculate, and save the base.
