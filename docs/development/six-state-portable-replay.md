# Replay a v1.6.0 financial comparison

Use this command to check a relocated copy of the [v1.6.0 recovery evidence](six-state-mac-release-recovery-evidence.json). It checks the exact saved workbook and the sources used to calculate its expected results. It runs one case at a time and does not use desktop Excel.

From the repository root, install `tools/requirements.txt` and use Git to check the reference revisions. California, Florida and Texas also require LibreOffice Calc to prepare independent reference inputs. Use `SOFFICE_BIN` if the executable is outside your path.

```sh
PYTHONPATH=tools:tests python3 tests/replay_six_state_archive.py tx-single "$evidence_bundle" "$references"
PYTHONPATH=tools:tests python3 tests/replay_six_state_archive.py tx-single "$evidence_bundle" "$references" --compare
```

Choose any of the twelve state and filing cases in the evidence. The first command reports missing or changed files and references. The second repeats the recorded financial comparison after the prerequisite checks pass. Separate output shows whether prerequisites passed or a comparison actually ran.

## Evidence bundle

Keep the archived `candidate.xlsm` at the bundle root. Under each case name, keep `input.xlsm`, `reopened.xlsm`, `before.txt`, `reopened.txt`, `native.json` and `financial-audit.txt`. The checker reads each SHA-256 from the unchanged recovery receipt. The optional original `spec.json` keeps its recorded fingerprint if supplied. The replay recipe uses the relocated paths and never runs commands stored in that original spec.

The public workbook download is the cleaned Texas example. Its SHA-256 differs from the archived candidate and reopened saves. Use the [public workbook audit](../../tests/README.md#audit-the-released-workbook) to check the download by itself.

## Reference layout

Place the following files and Git checkouts below the reference directory. Each case needs only its own references.

| Case | Reference directory and content |
| --- | --- |
| California, Florida, Texas | `audit/` at `18063ee469d69490b32113a25d4f85221ae42e4e`. Put the original `compare_neighbors.py` and the original `ca-single-native-ref-5-compiler/ready.xlsx`, named `ready.xlsx`, in `neighbors/`. |
| Kansas | `kansas-writer/` at `5eefabdf47d7014990cac5390a81878aef94f432`, `kansas-oracle/` at `a42d0ff546a4b1fda33c62c33f8cf3b4589993a7` with its tracked `workbook/retirement-model.xlsm` tax reference, and the archived slot-aware `shared_kansas_invested_acceptance.py` in `kansas-overlay/`. |
| Oregon | `audit/` at the revision above and `oregon/` at `fdca318c40a203efe759b52d83ab7bf698203946`. |
| Missouri | `audit/` at the revision above with its tracked `workbook/build-template.xlsx` for distribution rules. Put the archived `verify-native.py` and `single-source.xlsx` and `single-aged.xlsx` for Single, or `zero-source.xlsx` and `zero-aged.xlsx` for Joint, in `missouri/`. |

The [checker](../../tests/replay_six_state_archive.py) pins each of these files or revisions and requires clean Python source directories. It rejects extra files in those directories, including files ignored by Git. The comparator runs from a temporary folder. The Kansas adapter reads only the pinned overlay file. The older [December 2 provenance](six-state-mac-release-replay.md#identify-the-candidate) records the original command adapters. The v1.6.0 replay uses the same financial oracles with explicit paths.

The native saves, reference workbooks, and historical Git revisions are separate archived inputs. A clean checkout supplies the checker and proof receipts. A separately distributed archive containing the pinned inputs is needed to replay without the maintainer copy.

## Export one verified case

From the maintainer archive, export one local archive to a new file.

```sh
PYTHONPATH=tools:tests python3 tests/export_release_archive.py or-joint "$evidence_bundle" "$references" "$delivery_file"
```

The exporter first verifies the original evidence files and comparator references. It includes the pinned candidate, the selected fictional input and reopened workbook, the needed comparator source and reference workbooks, and a deterministic manifest. The manifest records the original evidence and source fingerprints. The original command spec, machine observations, transcripts and Git metadata stay out of the archive.

The privacy gate rejects personal document properties, local paths, private links and data connections. It permits the basic Excel save properties in the exact historical captures so the worksheet and VBA bytes still match the recorded fingerprints. The exporter writes a new archive and leaves the evidence and sources unchanged.

Unpack the archive you just exported to a fresh directory. You only need Git on the export side. The extracted reference source is checked against the recorded snapshot fingerprints.

```sh
mkdir "$extracted_delivery"
tar -xzf "$delivery_file" -C "$extracted_delivery"
PYTHONPATH=tools:tests python3 tests/replay_six_state_archive.py or-joint \
  "$extracted_delivery/bundle" "$extracted_delivery/references" --delivery --compare
```

Omit `--compare` to check the sealed inputs and comparator prerequisites without running them. Each archive contains one case. Repeat the export for any other case you need.
