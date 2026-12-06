# Run documentation checks for documentation-only pull requests

## Scope

Keep `Workbook checks` required on `main`. A pull request that only adds or
edits ordinary Markdown guides or development notes can run existing
documentation checks without building or recalculating the workbook. Keep the
24 workbook jobs for changes to workbook code, tests, workflows, release
artifacts, and any other unclassified file. Pushes to `main` and manual runs
continue to run the full suite during this rollout.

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
  covered by `tests/test_docs_and_glossary.py`, including top-level Markdown
  notes in `docs/development/`. Exclude release notes, release
  metadata, changelog fragments, agent and repository configuration, binary
  files, and all other paths. Deletions, renames, type or mode changes, and
  malformed diff data use the full suite.
- On the documentation route, run the existing documentation tests for local
  links and anchors, copy and glossary checks, and the shipped example. Record
  the route and results in `Workbook checks`. Require the routing and
  documentation job to succeed, and require all 24 workbook jobs to be skipped.
- On the full route, require the routing job and all 24 workbook jobs to
  succeed. A failing routing or documentation job, missing route, or unexpected
  workbook job status fails the required result. Keep the aggregate job
  unconditional so skipped or failed prerequisites cannot leave it pending.

## Verification

| Case | Required result |
| --- | --- |
| Edit the README, an approved guide, or a development note | Documentation checks run and all 24 workbook jobs are skipped. |
| Break a checked local link | Documentation fails and `Workbook checks` fails. |
| Mix Markdown with projection, tax, runner, test, workflow, release or asset changes | Full suite runs. |
| Delete or rename a guide, introduce a symlink, change a file mode, report no paths, or lose the exact Git comparison | Full suite runs. |
| Push to `main` or run the workflow manually | Full suite runs. |
| A required predecessor fails, is cancelled, or is unexpectedly skipped | `Workbook checks` cannot report success. |

Run the implementation PR against `main` to exercise the full suite. After
merge, verify both routes against the protected branch on real PR heads.
Check a broken relative link on a documentation PR, then fix it and check the
new revision. Require all 24 workbook jobs to pass on a shared-engine PR.
Record the event, base, head and test-merge commits, job results, and required
check contexts from GitHub. Reuse existing PRs for positive checks when possible.

## Design review

| Review | Decision |
| --- | --- |
| Workbook and runtime | Verify the exact PR merge ref and both ordered parents. Use file modes and preserve the full path on ambiguous comparisons. |
| Release workflow | Test with real pull request events and keep the unconditional required result. Keep website and desktop release checks in place. |
| Independent verification | Limit fast-path files to Markdown already covered by the docs tests. Exclude assets, release evidence data, code, and configuration. |
