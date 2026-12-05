---
name: planner-pr-workflow
description: Prepare and review Retirement Planner pull requests with dev-loop and choose the workbook checks needed for formula or runner changes.
---

# Retirement Planner pull requests

Use the maintainer guide at `tests/README.md` from the repository root. It lists the checks and release evidence for the planner. Use fictional workbooks in test and review evidence.

## Design review before implementation

For tier-1 and tier-2 work, bring a design-only PR to the council before changing production code. Give reviewers the user task, model scope, calculation order, component responsibilities, data and state transitions, failure behavior, and what the published workbook will claim. Include examples that should pass and examples that should fail. For changes to state support, use the same ordinary household assumptions across states as well as cases at state-specific tax thresholds.

The financial reviewer checks sources, effective dates, and cash and tax effects. The workbook reviewer checks that the same plan flows through the worksheet, native runner, and reports. The independent reviewer proposes cases that would disprove the design. Keep open objections visible in the design PR. Resolve them, record the decisions and verification criteria, and merge the reviewed design through the normal checks before implementing it. Review a material change to the design the same way.

## Verify the implementation

1. Create a topic branch from `origin/main` in its own worktree. For tier-1 and tier-2 work, use a base that contains the reviewed design. Describe the change and how to verify it. For saved financial state, specify the states, identities, legal transitions and invariants before changing behavior. Exercise invalidation, interrupted runs and retry when they apply. An interrupted runner retains the prior batch for inspection. Only a complete matching run appears current.
2. Run the applicable tests and add a changelog fragment when the behavior or workflow changes. Check the fragment with `devloop changelog check`, and run `devloop doctor --check` when editing its configuration or skills. For workbook or VBA changes, record independent comparison and applicable desktop evidence from the maintainer guide.
3. Commit the candidate on the topic branch. Run `devloop size --base origin/main` **after committing**, because it reads the commit graph. For a stack use the actual predecessor ref instead of `origin/main`. Split an oversized change into independently verifiable PRs or document why an exception was approved. The `large-pr-approved` label applies to the hosted size check. Review the committed diff locally and run `devloop pr-open` before pushing the branch for review.
4. Link the reviewed design revision in the implementation PR. Map each applicable design criterion to a test or workbook evidence. Include failures, supported and unsupported cases, and any gaps that still block release. Have the independent reviewer use the exact candidate to verify the calculation and user workflow against the design. Check the source and released workbook separately when the build can change behavior. A design approval covers the design. A passing build or bot review does not replace verification against the design.
5. Wait for the configured GitHub reviews on the latest commit. Address all findings, run the checks again, commit the fixes, and recheck the committed size before pushing the review round together. Reply with `accepted:` and evidence or `rejected:` and the reason, then resolve the threads. Merge through the PR once the required checks and thread resolution pass.

For a stack, put shared behavior and its tests first. Use merge commits, retarget the dependent PR before deleting its predecessor branch, then check size against `origin/main`. Verify fresh required checks against `main`. If retargeting does not trigger them, merge the updated `main` into the dependent branch and push once to start the checks. For a release, use `docs/publishing.md` and the workbook checks in the maintainer guide.
