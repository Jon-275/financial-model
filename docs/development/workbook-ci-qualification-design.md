# Workbook CI and release qualification

The [docs-only routing rollout](docs-only-ci-design.md) kept the full
workbook suite on every push to main. The Oregon and Missouri PR runs
used 942 and 938 runner-minutes. The checks now need three entry points
so the cost is tied to the decision being made.

## Pull requests

- Keep the required `Workbook checks` result and every other repository
  gate. Keep the existing docs-only rules and all 24 workbook jobs for
  changes outside those rules.
- Validate GitHub's test merge ref, commit and ordered base and head
  parents. Record the tree under test. An unmatched checkout fails before
  any workbook jobs start. An unknown file change on a verified merge
  takes the full path.
- Require PRs to be up to date with protected main before merging. This
  personal repository uses individual PR merges. Set the current required
  workbook ruleset to strict and retain all required check names and sources.
  Merge through GitHub after verifying the reviewed head and tested tree
  match the current merge candidate. If main moves, refresh the candidate
  and its checks before merging.
- Admit one full workbook run at a time. Use the current passing result
  while its identities and required status remain valid. If the same
  candidate hits a transient runner failure, use `gh run rerun RUN_ID
  --failed`. A changed head, base, tree or test inputs needs fresh
  verification. [GitHub retry behavior](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)

## Main smoke test

Give pushes to main one read-only `Workbook smoke` job with a ten-minute
limit. Use the current tracked-workbook privacy and identity check, the
published workbook acceptance check, and the existing documentation and
CI scope tests.
The job uses the pushed commit and records its tree and result. Keep the
website build and drift checks on their current workflows. The smoke
result is separate from the required PR result and release evidence.

## Releases

Start full qualification from the protected main workflow. Supply the
exact release source SHA and verify that it belongs to protected main.
All 24 jobs check out that source. Give release qualification a distinct
result and record the candidate checkout separately from the workflow ref.
A release requires the successful full run, the recorded source tree,
matching workbook and PDF digests, and the existing native Mac and
publication checks. Match the evidence to the
candidate before publishing the GitHub release and again before activating
the site's downloads. See the [release procedure](../publishing.md).

## Evidence and verification

Record workflow run, attempt, event, route, checked-out SHA and tree. PR
runs also record their ordered base and head. Record runner-minutes as the
sum of elapsed job times, separately from queue time and total elapsed
time. Count work from each actual attempt, including failed attempts, once.

| Case | Expected result |
| --- | --- |
| Guide-only PR | Documentation checks pass and all workbook jobs skip. |
| Workbook PR on the current base | All 24 jobs pass on the recorded test merge tree before GitHub permits the merge. |
| Main advances after a PR passes | GitHub blocks the stale candidate until the new combination passes. |
| PR event and checkout disagree | The required result fails before starting the full suite. |
| Push to main | Only the workbook smoke job runs for workbook CI. A broken published workbook or guide fails it. |
| Release dispatch with a valid source | All 24 workbook jobs use the specified source. Native and artifact evidence must still match. |
| Wrong or unverified source, failed job, or smoke-only evidence | The release qualification fails. |
| Retry failed jobs on the same candidate | Completed jobs can be reused. The new attempt is recorded separately. |

Review this design before implementation. Verify the required contexts
and strict setting in GitHub before removing the old main full run.
Verify real PR, main and release runs during rollout and record the
results in the [delivery ledger](audit-remediation.md).
