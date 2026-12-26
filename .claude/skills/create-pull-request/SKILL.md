---
name: create-pull-request
description: Open a pull request for sverify: branch, the cheap checks before the push, the body (Fixes #N or Part of #N, the Improvement lines, the changelog fragment), one push, the reviewer, and how the mergeq service merges it. Use whenever you are about to push a branch and open a PR, or push again to a PR that is open.
---

# Create a pull request

A PR goes from a branch off `main` to `main`, is reviewed, carries the
`reviewed` label, and the mergeq service merges it in a batch once its `qa`
check is green. Nobody merges by hand.

## 1. Branch

- Branch off a fresh `origin/main` (`git fetch origin main`), never off another
  PR's branch: a PR into a branch other than main runs `static` only and its `qa`
  fails (`.github/workflows/retarget.yml`).
- Stay in your task's files. A file outside them that needs changing goes to
  the coordinator, since another session may own it.
- Before a new Lean module or a new name, check it is free (`git ls-files`,
  `git grep`).

## 2. Checks before the push

From the repository root, with the venv's poe (the tasks are in the root `pyproject.toml`, docs/development.md):

```bash
.venv/bin/poe fmt
.venv/bin/poe lint
.venv/bin/poe typecheck
```

Never use a plain `uv run`: after a `pyproject.toml` or `uv.lock` change it rebuilds the package, and the build hook starts a full `lake build` outside the capacity slots. poe runs its tasks in the root `.venv` directly, never through `uv run`.

- **Lean changes:** build with `lake build --wfail` through the drivers
  (`local-run --slots 2`) or on homelab, never bare on the laptop.
- **Regens and ledger re-recordings:** on a GitHub runner
  (`gh workflow run regen.yml -f branch=<branch> -f task=<task>`, on the
  pushed branch: it commits the result there, and its push starts CI) or on
  homelab (`homelab-run --detach`), whichever is free.
- **Tests:** run the tests of the files you changed through `local-run`, one slot. The full suite runs in CI.
- **Resolved conflicts:** after a merge with conflicts, run the tests of every file you resolved, not only your own change's.

## 3. The body

- **Issues:** `Fixes #N` for each issue the PR completes, so GitHub closes it at the merge. A PR that does part of an issue says `Part of #N`, and you comment on the issue what remains, so the issue still reads true. Never `Fixes` an issue whose acceptance isn't fully met.
- **What and why:** in plain words. Name the decision (D-number) or ruling a semantic change rests on. User docs carry no D-numbers.
- **Neighbours:** what you looked at for CLAUDE.md, "Before you push": the other places with the same rule, and the events a refresh can meet. "None" needs its reason.
- **Improvement:** one line for performance and one for code quality, each with a number before and after (CLAUDE.md, "Every PR leaves its area faster and simpler"). A PR with nothing measurable says so.
- **Not verified:** what you did not run, such as engines, homelab or the full suite.
- **Changelog:** a change a user notices adds one file to `docs/changelog.d/` (its README). Never edit `docs/CHANGELOG.md`.
- **Migration note:** a breaking change also adds its note as one file in `docs/upgrading.d/` (its README), never an edit of `docs/upgrading.md`.
- **Generated files:** the generated tables are not committed on a feature branch; generated Lean modules are committed after `poe regen-*` ([development.md, Generated files](../../../docs/development.md#generated-files) lists both).
- **Closing line:** end with the attribution line the session's instructions give.

## 4. Push and open

- **Push once:** push finished work in one push. Every push queues a CI run, and runs wait on each other for runner slots ([development.md, How CI picks jobs](../../../docs/development.md#how-ci-picks-jobs)).
- **Open as ready:** open the PR ready for review, not as a draft (`gh pr create --base main`).
- **Watch for the first failure:** follow the run with `gh pr checks <N> --watch --fail-fast` in the background. It returns when the first job fails, a median 9 min before `qa` turns red (`docs/build-performance.md`, "CI's wall time"), so the fix starts while the rest of the run finishes. Read that job's log, fix every failure the run shows by its end, and push once.
- **What the run covers:** a PR's run holds what you and the reviewer need: `static`, the Lean build when Lean changes, the tests the change can affect, and the slower jobs (the replays, `notebooks`, `bench`, `template`, `dbt`, `outside-repo`, `evidence`) only when it changes their own files. The merge batch runs every gate. `poe ci-changes` prints your PR's jobs. When the change can move a slower job without touching its files, as a verdict, refusal or expectation change can, or a change to Lean, the lift or the package's hot path can slow `verify` past `bench`'s budgets, run everything on the PR's merge with main before review: `gh workflow run ci.yml --ref <branch> -f pr=<N>` (the header of `ci.yml`).
- **Main merges:** merge `main` into the branch only when it conflicts, when mergeq refuses it as stale (base older than 6 h), or when the coordinator asks.

## 5. Review and merge

- **Reviewer:** send the PR to the reviewer of its area, and tell the coordinator.
  - Reviewer 1 takes implementation and Lean.
  - Reviewer 2 takes Python code and coverage.
  - Reviewer 3 takes docs, tests and CI.
  - A PR across areas goes to the reviewer of its main change, who asks another for a part outside theirs.
- **The label:** the reviewer adds `reviewed`. mergeq admits the PR once `qa` is green at its head and its base is under 6 h old, swaps the label for `queued`, batches it with others and bisects a failed batch.
- **Pushes after approval:** a push after the approval is let back in on green `qa` without a new review. After a substantive push, tell the reviewer, who removes the label until they have looked. A clean merge of `main` needs nothing.
- **Cancelled runs:** a red `qa` whose other jobs were cancelled means a batch is testing the PR. Don't rerun it or "fix" it.
- **Refusals, drops and batches:** the `mergeq` skill covers reading the queue, each refusal and its fix, dropped PRs, and closing issues after a batch.
