# Run documentation checks for documentation-only pull requests

## Scope

Keep `Workbook checks` required on `main`. A pull request that only adds or
edits ordinary Markdown guides or development notes can run existing
documentation checks without building or recalculating the workbook. Keep the
workbook jobs for changes to workbook code, tests, workflows, release
artifacts, and any other unclassified file. The workflow has eight workbook
jobs: `fresh_workbooks`, `structure_and_reports`, `risk_tests`,
`published_workbook_calc`, `engine_facts_calc`, `release_workbook`, `input_validation` and
`inputs_and_healthcare`. The full route runs all eight. A pull request into an
`integration/<version>` branch runs the first six, the core jobs; where this
note says a change uses the full suite, such a pull request runs those six.
Manual runs from `main` run all eight; the workflow does not run on pushes.
(`risk_tests` and `engine_facts_calc` were added after this design, when the market
risk tests and the VBA facts in Calc no longer fitted the time limits of
`structure_and_reports` and `published_workbook_calc`.)

Repository drift, protected reviews, website build and deployment, and native
release qualification continue through their existing workflows. The public
site stays pinned to its guide revision. Changing the pin, release manifest,
or a published asset uses the full suite.

## Routing

- Compare the tree of the checked-out pull request merge commit with its
  verified base parent. Require the event's pull request merge ref and commit,
  and compare both commit parents in order with the event's base and head.
  If the event or Git cannot establish the comparison, use the full suite.
- Use Git's complete NUL-delimited diff, without rename detection. Accept
  only a nonempty set of additions or edits of regular, nonexecutable
  Markdown files. Limit the path list to the guides and maintainer pages
  that `tests/test_docs_and_glossary.py` reads, including top-level Markdown
  notes in `docs/development/` and `docs/decisions/`, and to changelog
  fragments in `changes/`. No documentation test reads the fragments;
  `devloop changelog check` validates them. Exclude release notes, release
  metadata, agent and repository configuration, binary
  files, and all other paths. Deletions, renames, type or mode changes, and
  malformed diff data use the full suite.
- Keep two development notes off the documentation route:
  `docs/development/filing-policy-evidence.md` and
  `docs/development/shared-traditional-owner-draws-design.md`. Law fixtures in
  `tests/reference/law.json` cite them by line number, and
  `tests/test_reference_tables.py`, which runs in the workbook jobs, reads the
  cited lines. A test compares the classifier's list with the fixtures, so a
  newly cited note cannot be left on the documentation route.
- The classifier that decides is the base branch's copy of
  `tools/workbook_ci_scope.py`, read from the verified base commit. A pull
  request that edits the classifier or the workflow is not documentation-only,
  so it runs the workbook jobs.
- For a pull request into `integration/<version>`, the answer is the
  documentation route only when the base classifier can be read, exits
  successfully and prints the documentation route. A missing classifier, an
  error exit whatever it printed, or any other answer selects the integration
  route with its six core jobs. For a pull request into `main`, the base
  classifier's answer is used as given, and a classifier that fails stops the
  routing job, which fails the required result.
- On the documentation route, run the existing documentation tests for local
  links and anchors, copy and glossary checks, and the shipped example. Record
  the route and results in `Workbook checks`, or in `Integration workbook
  checks` for an integration base. Require the routing and
  documentation job to succeed, and require all eight workbook jobs to be skipped.
- On the integration route, require the routing job and the six core jobs to
  succeed, and require the other two workbook jobs to be skipped.
- On the full route, require the routing job and all eight workbook jobs to
  succeed. A failing routing or documentation job, missing route, or unexpected
  workbook job status fails the required result. Keep the aggregate job
  unconditional so skipped or failed prerequisites cannot leave it pending.

## Verification

| Case | Required result |
| --- | --- |
| Edit the README, an approved guide, a development note, a decision record or a changelog fragment, on `main` or an integration base | Documentation checks run and all eight workbook jobs are skipped. |
| Edit a development note that a law fixture cites by line number | Workbook jobs run: all eight on `main`, the six core jobs on an integration base. |
| Integration base whose classifier is missing, or prints the documentation route and exits with an error | The six core jobs run. |
| Break a checked local link | Documentation fails and `Workbook checks` fails. |
| Mix Markdown with projection, tax, runner, test, workflow, release or asset changes | Full suite runs. |
| Delete or rename a guide, introduce a symlink, change a file mode, report no paths, or lose the exact Git comparison | Full suite runs. |
| Run the workflow manually from `main` | Full suite runs. |
| A required predecessor fails, is cancelled, or is unexpectedly skipped | `Workbook checks` cannot report success. |

Run the implementation PR against `main` to exercise the full suite. After
merge, verify both routes against the protected branch on real PR heads.
Check a broken relative link on a documentation PR, then fix it and check the
new revision. Require all eight workbook jobs to pass on a shared-engine PR.
Record the event, base, head and test-merge commits, job results, and required
check contexts from GitHub. Reuse existing PRs for positive checks when possible.

## Design review

| Review | Decision |
| --- | --- |
| Workbook and runtime | Verify the exact PR merge ref and both ordered parents. Use file modes and preserve the full path on ambiguous comparisons. |
| Release workflow | Test with real pull request events and keep the unconditional required result. Keep website and desktop release checks in place. |
| Independent verification | Limit fast-path files to Markdown already covered by the docs tests. Exclude assets, release evidence data, code, and configuration. |
