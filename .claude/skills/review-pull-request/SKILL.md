---
name: review-pull-request
description: Review a sverify pull request by running it - find what the change's correctness rests on, try to break it with a sweep against the engine and against main, and post a verdict in which every finding has a repro. Use when asked to review a PR, to look again after a push, or to decide whether a PR can get the `reviewed` label. Not for writing or opening a PR (`create-pull-request`), or for labels, refusals and batches once the verdict stands (`mergeq`).
---

# Review a pull request

The bugs that matter here are wrong rows and false proofs, and both look right
on the page. So a review runs the change. Reading decides what to run.

## 1. Fix the head and the claim

- Note the head's full SHA. The verdict holds for that commit only.
- Read the issue, the PR's body and any ruling it cites, then the diff. Write
  one sentence: what is true after this PR that wasn't before.
- On a second look, read the diff since the SHA you judged last. A clean merge
  of main keeps an approval. A push that changes the PR's own files doesn't:
  take off `reviewed` and `queued` at once, or the new head gets in on a green
  `qa` without a review.

## 2. Find what it rests on

Most changes are right because of one or two facts: "every write goes through
`_commit`", "this rule never sees a NULL". Write them down and test those
first. If one is false, the rest of the diff hardly matters.

Then look where the diff doesn't:

- **The PR's "Neighbours" list.** Search for the rule yourself before you read
  the list, and compare. Each "read, not tested" is a candidate for step 3.
- **The four causes in CLAUDE.md, "Before you push".** Take the ones the change
  touches.
- **What got wider.** A dropped refusal, a longer allowlist, a check that now
  trusts more: these can make a false "proved". Without a ruling that allows
  it, ask the coordinator before you approve.
- **Tests that moved or changed.** An expectation changed to fit the code, or a
  test that lost its `@needs_repo`, passes the PR's own CI.

## 3. Try to break it

Write a small script that generates many cases around those facts, rather than
a few by hand: kinds of value, the operation, a step in between, the engines.
Include NULL, the empty table, the narrowest and the widest type.

Compare three things for each case:

| Compare | It finds |
|---|---|
| rows, with the engine's own answer | wrong results |
| verdict and refusal, with main's | a proof lost, or a refusal gone, without a word |
| the run's types, with the report's | a report that doesn't describe the run |

State needs a second kind of sweep, since a list of queries never reaches it.
For a refresh, sink or source, generate sequences: appends, updates and deletes,
with a crash, a restart in a new process or a second job in between. After each
refresh, compare the sink with a fresh build.

Comparing rows alone isn't enough: a query that main proves and the PR doesn't
has the right rows and is still a regression.

Show that the sweep can fail. For a fix, run it on main or the last release,
where the bug still is: clean on both sides, it hasn't tested the fix. For a
refactor or a new check, equal answers are what you want, so break the code on
purpose, or make the engine refuse, and see the sweep notice.

Show which code ran: print `sverify.__file__` on both sides. A worktree's `.venv`
often links to another checkout, and then both sides test that one. Each side
also needs the checker built from it.

The script goes through `homelab-run` or `gh-run`, never as a long run on the
laptop. What runs on GitHub is public, so nothing about Snowflake or Fabric
goes there. Keep the script beside the verdict, for the next head.

## 4. Judge each finding

- **Blocks,** when it comes from this PR's own change and you showed it:
  - a wrong result, a false or weakened proof, or a regression;
  - a message, a report or a docs sentence that is false;
  - a job that fails because of the change, also one that only the merge batch
    runs;
  - a fix without a test that fails before it.
- **On main too:** not this PR's fault. File an issue, or name the existing
  one, and say so.
- **Not reproduced:** ask it as a question. It doesn't block.

Cut each blocking case to the smallest script that still shows it.

## 5. Post the verdict

One comment that starts with who you are, the verdict and the SHA: "Reviewer B:
approved at …" or "Reviewer B: changes requested at …". All sessions post from
one account, so without the name nobody sees who approved. The comment is public,
its script too: nothing about Snowflake or Fabric. Then:

1. each blocking finding: a script to paste, what it prints, what it should
   print, and which cases are affected;
2. what you ran, with counts and engines, and what held;
3. what you did not run;
4. what you found that isn't from this PR, with its issue.

Name the part you reviewed when another reviewer has the rest.

After an approval, `reviewed` goes on once `qa` is green at that SHA. Right
before you add it, compare the PR's head with the SHA you approved, and see that
`queue-alone` is set if a verdict, a refusal or an expectation changes
(`mergeq`).

Fixes go back to the author. A reviewer who pushes to the PR would approve their
own work.

If you learn later that an approval was wrong, take the labels off, say on the
PR what you missed, and add that comparison to the sweep.
