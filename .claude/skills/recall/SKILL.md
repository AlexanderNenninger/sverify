---
name: recall
description: "Rebuild where the work on a topic stands, from the record."
disable-model-invocation: true
---

# Recall

To take over one lane, use [hand-over](../hand-over/SKILL.md). This is for a
topic that runs across lanes and days.

1. Fix the topic and the period. Seven days if none is given. Say so.
2. Read the record: the lanes' state files in the shared notes folder, the
   ledger, `docs/changelog.d/`, `git log --since` on the paths.
3. Ask GitHub once, with `--limit`, for the PRs and issues of the topic, closed
   ones too. A fix that was reverted or a bug that came back matters most.
4. Check what you found against today's state: merged, open, `qa`, released or
   only on main.
5. Stop when the topic is covered.

Old transcripts come last, only for a decision that is nowhere else, and only of
this project.

The brief fits one screen:

- where it stands, in five lines at most;
- each thread with its state: merged, open PR, on a branch, uncommitted,
  reverted, or planned;
- what keeps coming back, and what was tried and didn't hold;
- the next step, one.
