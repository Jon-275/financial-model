# Verify reviewed matrix tooling in workbook CI

The Mac qualification tools stage disposable workbooks and check the saved
evidence. The reviewed frozen-input change modifies those tools and their
tests. The workbook, its calculations, the installed runner and the
publication artifacts stay outside this change.

## Required checks

Keep the GitHub Actions `Workbook checks` result, strict current-base checks
and the existing review and drift gates. Compare the verified test-merge
tree with its ordered base parent. Continue to use full checks for workbook
changes, unknown paths and release qualification. Keep the docs-only route
and main smoke test as they are.

Use the matrix-tools route only for the three exact additions and edits
recorded below. Read the approval from the protected base, never from a
proposed change. Require the full diff to match the recorded paths, file
modes, operations and exact old and new content hashes. Renames, extra files, and mismatches
cannot use this route. This approval covers the frozen-input change reviewed
for PR #382. Future changes need their own review.

Use an archived-mode command check in hosted CI. Stage a disposable copy
of the unchanged published workbook. Verify that the command identifies
the correct Texas Single fixture and rejects a change to that saved
package before a native run. Check that the shared mode accepts the pinned
inflation volatility as a literal and rejects that same number in a formula.
Keep the local ordinary-input results with the review record. The hosted check does not issue a release receipt.

## One-time rollout

Merge this design on the docs-only route. The gate implementation can use
focused verification only if the exact prior workflow and classifier,
and every new file's action and contents, match this approved record.
The migration expires when the workflow or classifier changes on main.
Require its scope and aggregate contract tests to pass. Compare the
existing 24 full-job definitions to the protected base byte for byte.
Release dispatch always requires all 24 jobs and its existing receipt.

This is a pull request workflow, so GitHub obtains its workflow file from
the proposed merge tree. The required check name alone does not identify
the implementation. Before merging, compare the hosted base, head and
tree with the reviewed candidate, check all approved digests against
protected main, and verify the focused result and all 24 skips. An
unverified or failing gate cannot merge.

The release still requires qualified native runs, independent financial
comparisons, and matching workbook and report artifacts.

<!-- workbook-gate-approval
{
  "matrix": {
    "changes/shared-state-mac-frozen-inputs.added.md": {
      "old_sha256": null,
      "sha256": "944c24c94155f7a5ad82ea6dfdd24ec30f6bf73e5f5e8be4a2a78abd521c4afb",
      "status": "A"
    },
    "tests/six_state_release_matrix.py": {
      "old_sha256": "1cd94b670e821d122d428d0607f28b2f96a9acbd235c9e06d03314f8c04aa901",
      "sha256": "df2dc0eca240993c5b917598f798fe8f4f0a9231a001b9fdda3fb9cf3ea980d6",
      "status": "M"
    },
    "tests/test_risk_shared_state_matrix_inputs.py": {
      "old_sha256": "63a563a5cbd1bbc774e5a14aa914e5f80fb39c7bfda098bdba62e3757f2f1aff",
      "sha256": "a2d9bd2bb3b2e4a43ffd2f1487debf8899daee04031126567c1729330be0e8e1",
      "status": "M"
    }
  },
  "migration": {
    ".github/workflows/workbook-checks.yml": {
      "old_sha256": "cf34a118163b8ec539242cbefc68658ade88b97e50dd314c83394fae7295514b",
      "sha256": "ddd2665c47bf733f1bd8ca274d068378eb03d690cdbc5825bd26b74e5aa8741b",
      "status": "M"
    },
    "changes/workbook-matrix-tools-gate.changed.md": {
      "old_sha256": null,
      "sha256": "39161243c78cbb02d803db1b6768fc7c617490d006e5b326ce035d7da9509897",
      "status": "A"
    },
    "tests/test_workbook_ci_scope.py": {
      "old_sha256": "af4cfdaddb940938c6a73dd14e7c4291c5f2bb721dcbd8a9c4760fcdf7ec6206",
      "sha256": "002c11af78004b19512c9f1fc86878320a6978fa76771f333042bf86e7af6a2b",
      "status": "M"
    },
    "tools/workbook_ci_scope.py": {
      "old_sha256": "c5ae56064cb7aad464a7b84b76d725bf9eeacf6ff9f6466cca40f68acb17a692",
      "sha256": "eabdb4aaf32ad37d44751457151b9dea1bd7ad1643666fdec934bf96f255388a",
      "status": "M"
    }
  },
  "old": {
    ".github/workflows/workbook-checks.yml": "cf34a118163b8ec539242cbefc68658ade88b97e50dd314c83394fae7295514b",
    "tools/workbook_ci_scope.py": "c5ae56064cb7aad464a7b84b76d725bf9eeacf6ff9f6466cca40f68acb17a692"
  }
}
-->
