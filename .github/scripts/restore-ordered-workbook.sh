#!/usr/bin/env bash
set -euo pipefail

# Keep the established three-state contract tests on the exact v1.5.0 workbook.
released_commit=0e36a087414103c9aa194ced069eb4d04f2da115
released_sha256=c0100be51634584e5a0709da123d432b65784a54c40a528eae096840af0eded2
repo_file=workbook/retirement-model.xlsm
archive="$RUNNER_TEMP/retirement-model-v1.5.0.xlsm"

workbook_hash() {
  shasum -a 256 "$1" | cut -d ' ' -f 1
}

if [[ "$(workbook_hash "$repo_file")" == "$released_sha256" ]]; then
  cp "$repo_file" "$archive"
else
  if ! git cat-file -e "$released_commit:$repo_file"; then
    git fetch --no-tags --depth=1 origin "$released_commit"
  fi
  git show "$released_commit:$repo_file" > "$archive"
fi

printf '%s  %s\n' "$released_sha256" "$archive" | shasum -a 256 -c -
printf 'LEGACY_V150_WORKBOOK=%s\n' "$archive" >> "$GITHUB_ENV"
