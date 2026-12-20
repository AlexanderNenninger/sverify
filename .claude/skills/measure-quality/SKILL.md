---
name: measure-quality
description: Measure whether sverify's quality is improving over time. Takes a dated snapshot of six measures (defects per Codex review pass, escaped wrong results, proof assurance, evidence rates, code simplicity, CI health), compares it with the last one and posts it to the quality-trend issue; also schedules the periodic Codex re-review. Use when asked how quality is trending, for the weekly snapshot, or before a release.
---

# Measure quality

Quality shows in trends. This skill takes a snapshot of six measures, compares it with the previous one, and posts both to the
tracking issue. Each measure names its source, so two snapshots taken the
same way compare.

## Where snapshots live

Snapshots go to one open GitHub issue with the label `quality-trend`, one
comment per snapshot. Nothing is committed: the numbers come from main and
GitHub, and a table in the repository would only conflict with other pull
requests.

```bash
gh issue list --label quality-trend --state open --json number,title
```

If there is none, create the label and the issue once:

```bash
gh label create quality-trend --color 0E8A16 --description "Quality snapshots over time"
gh label create escaped-wrong-result --color B60205 --description "A wrong result found in merged code"
gh issue create --label quality-trend --title "Quality trend" --body "One comment per snapshot, taken with the measure-quality skill."
```

Read the last snapshot comment before taking a new one, and take each
measure the way it was taken there.

## Capacity

Every measure reads main, committed files or GitHub. None needs a Lean
build, a checker run or a test run on the laptop. A measure that would need
one (a fresh `#print axioms`, a replay) reads CI's latest run on main
instead, or is marked "not taken" for this snapshot. Keep `gh` calls few: the
API quota is shared across sessions.

## The measures

Record each as a number with its source, the main SHA, and the date.

### 1. Defects per Codex review pass

The most direct measure: the same reviewer reading the same code later
should find fewer and milder problems.

- Count findings, not issues: each issue titled "Review (Codex): …" holds
  one area's findings as a list. Count the findings in the latest pass by
  severity (wrong result, unsound or weakened proof, other bug, minor) and
  how many are fixed.
- Divide by the thousands of lines the pass covered (`git ls-files <area> |
  xargs wc -l`), per area.
- A re-review is due every two weeks, over the areas the last pass covered.
  It runs through the codex-reviews session (see "Re-review" below), not in
  this skill.

### 2. Escaped wrong results

A wrong result found in merged code, by a review, a replay, a fuzz run or a
user, is an escape. Each one gets the `escaped-wrong-result` label on its
issue, with a line saying how it was found and whether a test could have
caught it first.

```bash
gh issue list --label escaped-wrong-result --state all --search "created:>=<last snapshot date>" --json number,title,state
```

Record the count since the last snapshot, and how many had a test that
failed on main before the fix (the fail-first rule makes this countable).

### 3. Proof assurance

From main's committed files and the latest green `lean` job on main:

- the trusted base: rows in [docs/trusted-base.md](../../../docs/trusted-base.md)
  by kind (`axiom`, `opaque`, `implemented_by`, `extern`, `native_decide`;
  `sorry` must be zero);
- the axioms column `poe regen-trusted-base` writes, as committed on main;
- the composition points of epic #4641 (ruling 482's T1 to T9) with a merged
  theorem, out of nine.

### 4. Evidence rates

From the generated tables main keeps
([docs/development.md, Generated files](../../../docs/development.md#generated-files)):

- the catalogue (`catalogue/status.json`): queries by checker verdict, and by
  contract proved, per engine;
- the replay totals in `engines/<engine>/facts/README.md` for DuckDB, Polars
  and Spark: agree, disagree, refused and skipped, with each disagreement's
  `side` (`lean`, `engine` or `both`) from the ledgers.

A disagreement on the `engine` side is an engine's behaviour the ledger
explains, often an upstream bug. Record each engine's `lean` and `both`
counts with the README entry or issue that explains each one. Those are
known gaps in the model, and their count should fall. A new `lean` or
`both` disagreement, or any disagreement with no explanation, is a possible
wrong result. The improvement is refusals and explained disagreements
falling with no new unexplained one.

### 5. Code simplicity

Every pull request records before and after numbers under "Improvement"
(CLAUDE.md). Sum them over the PRs merged since the last snapshot:

```bash
gh pr list --state merged --search "merged:>=<last snapshot date>" --limit 300 --json number,body
```

Report the count of PRs with the section, and the totals the lines state
plainly (lines removed, shims, xfails, hypotheses, axioms, public names).
Skip a line whose number isn't clear. Add the size of
`python/src` and `SubstraitLean/` in lines for context.

### 6. CI health

From GitHub's runs on main and the merge queue, since the last snapshot:

- the median wall time of the CI workflow on main, and of the slowest job;
- failed or cancelled jobs on main that passed on rerun (flakes);
- merge queue pauses: issues mergeq filed with the `mergeq-paused` label.

## The snapshot comment

Post one comment to the tracking issue: a table with each measure, this
value, the last value and the change, then two or three lines on what moved
and why, each with a link to its support. Take every number from command
output, never from memory.

## Re-review

Every two weeks, ask the codex-reviews session to re-review the areas the
last pass covered, on current main, with the same instructions as that pass.
Its findings become issues as before; measure 1 reads them. Send it code
pointers and the areas, never the expected answer.

## When a measure gets worse

Name it in the comment with its likely cause and tell the coordinator. A new
escaped wrong result, or a new unexplained replay disagreement, is a
blocker: report it at once.
