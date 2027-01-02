---
name: stop-repeats
description: Turn a mistake that sessions keep making in this repository into something that can't happen or that fails a check, instead of one more written rule. Use when the user or a reviewer corrects the same thing a second time, when several PRs or merge batches fail for one reason, when a memory or a CLAUDE.md line is about to be added for a mistake somebody already made, or when asked "why does this keep happening". Not for a single bug, or for counting defects over time (`measure-quality`).
---

# Stop repeats

A written rule works only in a session that reads it and remembers it at the
right moment. Two mistakes of one kind show that the rule, if there is one,
isn't enough. Change the code or the checks, and then take the rule away.

## 1. Collect the cases

Name the mistake in one sentence, and list where it happened, each with its
PR, commit or issue. Look in:

- the reviewers' comments that ask for changes, and the drop comments of the
  merge queue;
- issues labelled `escaped-wrong-result`;
- the memory files and CLAUDE.md: a rule with a PR number behind it was
  written after a mistake.

One case isn't a kind yet: fix it and stop here. Cases that need different
fixes are different kinds, even when they broke the same job.

Keep the search small. The GitHub quota is shared, so make one query with
`--limit`, not one call for each PR.

## 2. Choose the highest level that works

| Level | In this repository |
|---|---|
| 1. The mistake can't be made | one place holds the fact and the rest derives from it; one function that every path goes through; the old way deleted |
| 2. It doesn't compile or typecheck | a Lean type or a hypothesis that is a decidable check; a required parameter without a default |
| 3. A fast check fails and names the fix | `poe lint`, a `sverify_dev` checker, or a source scan such as `test_constructs.py` |
| 4. A test fails | a behaviour that only a run shows |
| 5. Text | a judgement no program can make |

Start at the top, and note in a few words why each level you pass over doesn't
work. For text, choose the skill that is loaded when the mistake happens.
CLAUDE.md is read by every session, so a line there costs the most; propose it
to the user and don't edit it yourself.

Where a check runs matters as much as what it checks. A mistake that shows
only in the merge batch costs every PR in that batch, so prefer a check in the
pull request's `static` job.

## 3. Build it and see it fail

- Run the new check on the tree of one of the collected cases, before its fix.
  It must fail there, and pass on main. A check never seen failing may check
  nothing.
- Its message says what to do, not only what is wrong: "add `@needs_repo` from
  `tests/_repo.py`" instead of "marker missing".
- If main has old violations, fix them in the same PR when they are few.
  Otherwise record the count and fail only when it grows.
- Give its time in the PR body. A slow check gets skipped, and then it's text
  again.
- When the fix needs files that another session owns, send the coordinator the
  cases and the level you chose.

## 4. Take the rule away

Once the check runs in CI, delete the text it replaces from the skill or docs
page in the same PR, and shorten the memory to the name of the check. For a
line in CLAUDE.md, give the user the exact line to remove. A rule kept beside
its check goes stale and hides the rules that still need reading.

## Report

The mistake and its cases, the level and why no higher one worked, the output
of the check failing on the old case, and the text that is gone.

If it happens again after this, the check has a hole. Fix the check; don't add
a sentence.
