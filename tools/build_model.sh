#!/usr/bin/env bash
set -euo pipefail

candidate_mode=
case ${1:-} in
  --california-candidate|--state-filing-candidate|--ordered-inputs-candidate|--ordered-state-catalog-candidate) candidate_mode=$1; shift ;;
esac

if [[ $# -ne 2 ]]; then
  printf 'Usage: %s [--california-candidate|--state-filing-candidate|--ordered-inputs-candidate|--ordered-state-catalog-candidate] BASELINE.xlsx OUTPUT.xlsm\n' "$0" >&2
  printf 'With no flag it builds the release: the plain six-state engine and its state catalog runner.\n' >&2
  exit 2
fi

tool_dir=$(cd -- "$(dirname -- "$0")" && pwd)
input_dir=$(cd -- "$(dirname -- "$1")" && pwd)
input="$input_dir/$(basename -- "$1")"
output=$2
[[ "$output" == *.xlsm ]] || { printf 'Choose an .xlsm output for the workbook with the market risk button.\n' >&2; exit 2; }
[[ -f "$input" && ! -e "$output" ]] || { printf 'Use an existing baseline and a new output path.\n' >&2; exit 2; }
python_bin=${PYTHON_BIN:-python3}
office_bin=${SOFFICE_BIN:-soffice}
# With no candidate flag, build the release: the plain six-state engine and its state catalog runner.
candidate_mode=${candidate_mode:---release}
output_dir=$(dirname -- "$output")
mkdir -p -- "$output_dir"
temp_dir=$(mktemp -d "$output_dir/.workbook-candidate.XXXXXXXX")
case "$candidate_mode" in
  --ordered-inputs-candidate) set -- --test-ordered-inputs-runtime ;;
  --release|--ordered-state-catalog-candidate) set -- --test-ordered-state-catalog-runtime ;;
  --state-filing-candidate) set -- --test-state-filing-runtime ;;
  --california-candidate) set -- --test-california-policy ;;
esac
trap 'rm -rf -- "$temp_dir"' EXIT
mkdir -- "$temp_dir/draft"

"$python_bin" "$tool_dir/model_plan.py" "$@" "$input" "$temp_dir/plan.json"
"$python_bin" "$tool_dir/author_model.py" "$temp_dir/plan.json" "$temp_dir/authored.xlsx"
"$python_bin" "$tool_dir/package_model.py" "$input" "$temp_dir/plan.json" "$temp_dir/authored.xlsx" "$temp_dir/draft/retirement-model.xlsx"
draft="$temp_dir/draft/retirement-model.xlsx"
set --
if [[ "$candidate_mode" == --state-filing-candidate ]]; then
  PYTHONPATH="$tool_dir" "$python_bin" - "$draft" "$temp_dir/draft/release-example.xlsx" <<'PYTHON'
from sys import argv
from xlsx_values import write_values

write_values(argv[1], argv[2], {'Inputs': {'D136': 'FL', 'D137': 'Single'}})
PYTHON
  draft="$temp_dir/draft/release-example.xlsx"
  set -- --test-state-filing-runtime
elif [[ "$candidate_mode" == --ordered-inputs-candidate ]]; then
  # The draft already has the ordered editor and uses the combined market schema.
  set -- --test-state-filing-runtime
elif [[ "$candidate_mode" == --release || "$candidate_mode" == --ordered-state-catalog-candidate ]]; then
  # R1: the release ships with empty market results; the user runs the market analysis first.
  set -- --test-state-catalog-runtime --empty-market-results
fi
"$python_bin" "$tool_dir/native_bootstrap.py" "$draft" \
  "$temp_dir/example/retirement-model.xlsx" --soffice "$office_bin" "$@"
"$python_bin" "$tool_dir/../tests/model_acceptance.py" --release "$temp_dir/example/retirement-model.xlsx"
candidate="$temp_dir/retirement-model.xlsm"
runner=--state-policy-preflight
audit_mode=$candidate_mode
if [[ "$candidate_mode" == --state-filing-candidate || "$candidate_mode" == --ordered-inputs-candidate ]]; then
  runner=--state-filing-preflight
  audit_mode=--state-filing-candidate
elif [[ "$candidate_mode" == --release ]]; then
  runner=--release
  audit_mode=--state-catalog-candidate
elif [[ "$candidate_mode" == --ordered-state-catalog-candidate ]]; then
  runner=--state-catalog-preflight
  audit_mode=--state-catalog-candidate
fi
"$python_bin" "$tool_dir/package_macro.py" "$runner" "$temp_dir/example/retirement-model.xlsx" "$candidate"
"$python_bin" -S -B "$tool_dir/check_workbook_commit.py" "$audit_mode" "$candidate"
"$python_bin" -c 'from os import link; import sys; link(*sys.argv[1:])' "$candidate" "$output"
