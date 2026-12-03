# Replay the corrected six-state Mac candidate

The corrected workbook gives a specific message when Oregon's indexed
input prices cannot be represented to four decimals. Valid annual
calculations use the same amounts. The [December 2 matrix](six-state-mac-release-replay.md)
records the earlier candidate and its report. Both records keep
their own workbook and source hashes. Windows remains unverified.

## Candidate and inputs

| Item | SHA-256 |
| --- | --- |
| Corrected candidate workbook | `c8affba89dce940e055c4b2169e385c2cd3aa1c6f412e54c5bcc03d49700c177` |
| Corrected assembled source | `95d0d56f4915f447f742f1d6d3c75a042d32277bdf0820ed6e5b10a614186fe8` |
| Original staged spec for this corrected candidate | `b2a3a37d9b5d6cb4a19172c765a4bc443461098dd49e66be49d7f8c5d2070075` |

Use the [shared portable spec](six-state-mac-release-spec.json) with the
corrected candidate hash and the same independent reference files as the
[December 2 replay](six-state-mac-release-replay.md#identify-the-candidate).
The new spec keeps all twelve inputs, the seed, and the reference recipes.
Qualification requires actual saves from the new candidate.

## Stage and compare the Mac saves

Set the path variables to your local copies of the approved inputs,
reference scripts and audit checkout. Use a new spec file and bundle.
The expected spec hash applies to the exact original path spellings.
When relocating the archive, omit that flag and keep the new spec's
hash with the receipts.

```sh
PYTHONPATH=tools:tests "$matrix_python" tests/materialize_six_state_release_spec.py "$replay_spec" \
  --candidate-sha256 c8affba89dce940e055c4b2169e385c2cd3aa1c6f412e54c5bcc03d49700c177 \
  --python "$matrix_python" --audit-worktree "$audit_checkout" \
  --neighbor-comparator "$neighbor_comparator" --oregon-reference "$oregon_reference" \
  --missouri-sources "$missouri_sources" --missouri-python "$missouri_python" \
  --expected-sha256 b2a3a37d9b5d6cb4a19172c765a4bc443461098dd49e66be49d7f8c5d2070075
PYTHONPATH=tools:tests "$matrix_python" tests/six_state_release_matrix.py \
  stage "$candidate" "$replay_spec" "$replay_bundle"
PYTHONPATH=tools:tests "$matrix_python" tests/six_state_release_matrix.py \
  audit "$replay_bundle" "$case"
```

Use a dedicated Excel for Mac session with one workbook at a time. For
each case, run 1,000 paired market paths and all 33 stresses, save and
reopen, then record the native observations before the audit command.
Use one Excel build across the twelve cases. Record the build on the
new receipts. [Native observation steps](six-state-mac-release-replay.md#restore-and-stage-the-cases)

Generate the report workbook from the approved Texas Single save after
all twelve audits pass. Use the exact new report values to check the
native print, tagged PDF and previews. Record the workbook and report
hashes in the qualification evidence before approval and publication.
