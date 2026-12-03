# Repeat the December 2 six-state Mac matrix

Use the original candidate and the 12 fictional cases recorded in the [Mac matrix](state-expansion-plan.md#complete-mac-candidate-matrix). The [audit receipt](six-state-mac-release-evidence.json) identifies the saved workbooks, cases and results.

## Identify the candidate

These revisions identify the local build and audit source used for this candidate.

| Item | Exact identity |
| --- | --- |
| Workbook packer and native runner revision | `1d182977f5aebd143f77ae7ab769530d7b1b512c` |
| Matrix audit source revision | `18063ee469d69490b32113a25d4f85221ae42e4e` |
| Assembled formula workbook SHA-256 | `124e7d153e3feea14c301ed52fde84a9d308c9d845ddf5bed60ca3c9dbf9b6d8` |
| Native VBA project SHA-256 | `6bb753e59899b5ad79bf8be9da4efcd29f940e8a84ac2fa1bd3c816fdfac1237` |
| Candidate workbook SHA-256 | `9fa7f687741f6cef8cda1f2ba5370ee39b467402b3c9901af1be55ea754b3c18` |
| Original case spec SHA-256 | `9e16bbe749d44802a80e584b0ea8e8183ce51c15bf3818d4f07e1b99c766de14` |

The maintainer qualification archive is named `dec2-ordered-debt`. It holds `bundle/candidate.xlsm`, `bundle/spec.json`, the saved case directories and `comparator-provenance.txt`. The workbook packages and the exact spec with workstation paths stay in that archive. The original comparison commands used the following archived references:

| Reference | Revision or SHA-256 |
| --- | --- |
| Shared California, Florida, Texas and Kansas command adapter, `compare_six_state_release_case.py` | `6a69e8701351c8d6756f1a5f0f80609dcd40f0247cc0963ea35e1d3d834b0af0` |
| California, Florida and Texas independent calculation, `compare_neighbors.py` | `aa11d627835d2f434fbc20dc547255fdd880f9befbef8f34dfeebb09459f0527` |
| Kansas independent comparison checkout | `5eefabdf47d7014990cac5390a81878aef94f432` |
| Oregon independent calculation checkout | `fdca318c40a203efe759b52d83ab7bf698203946` |
| Missouri saved batch comparator, `verify-native.py` | `9bdfcf1e6dd5159a9abe6421516f07bfef1bd44b6aa6bf8c942e4806f96c3170` |

Keep the archived comparison scripts, reference files and their directory layout together. The comparator provenance file also records the individual reference workbook hashes. Use the same Mac Excel build, `16.115.26112215`, for a repeat of the desktop checks. Windows remains unverified.

## Restore and stage the cases

The [portable case spec](six-state-mac-release-spec.json) retains every fictional override, slot, the seed and each verifier argument in order. It uses named placeholders for the workstation paths inside those arguments. Set the variables below to the matching files and checkouts in your copy of the archive. Use the original path spellings from the archived spec, including any `..` segments, when checking against its recorded fingerprint.

From the repository that contains these replay instructions, generate the spec in a fresh directory. The [materializer](../../tests/materialize_six_state_release_spec.py) validates all 12 cases before writing.

```sh
PYTHONPATH=tools:tests "$matrix_python" tests/materialize_six_state_release_spec.py "$replay_spec" \
  --python "$matrix_python" --audit-worktree "$audit_checkout" \
  --neighbor-comparator "$neighbor_comparator" --oregon-reference "$oregon_reference" \
  --missouri-sources "$missouri_sources" --missouri-python "$missouri_python" \
  --expected-sha256 9e16bbe749d44802a80e584b0ea8e8183ce51c15bf3818d4f07e1b99c766de14
```

If you relocate the worktrees or Python executable, the command paths change the spec fingerprint. Omit the expected-hash option for that new replay and keep its new spec and receipts together. The candidate hash and fictional inputs stay the same.

Run the following from the archived audit checkout after installing its project dependencies. Set `candidate` to the archived candidate and `replay_bundle` to a fresh path. Then repeat the second command for each case. In Mac Excel, open the case's `input.xlsm`, run the market analysis, save and reopen it, and collect the native observations and timing through the archive's Mac runner before running `audit`. The audit compares the reopened workbook with the correct independent calculation. The archived path substitutions reproduced the original spec byte for byte, and staging that spec reproduced the contents of all twelve input packages.

```sh
PYTHONPATH=tools:tests "$matrix_python" tests/six_state_release_matrix.py \
  stage "$candidate" "$replay_spec" "$replay_bundle"
PYTHONPATH=tools:tests "$matrix_python" tests/six_state_release_matrix.py \
  audit "$replay_bundle" "$case"
```
