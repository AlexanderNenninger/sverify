---
name: why
description: "Find out why something is the way it is, from the record."
disable-model-invocation: true
---

# Why

The code shows what was decided. The reasons are in the record. Look in this
order and stop once the question is answered:

1. `docs/ledger.md` and `docs/decisions.md`. Follow `superseded_by` to the
   ruling that holds now.
2. `git log -S'<text>' -- <path>` and `git log -L`, then the PR and its issue.
3. The engine facts (`engines/<engine>/facts/`) and `docs/upstream/bugs/`, when
   an engine's behaviour forced it.
4. The rulings in the shared notes folder and the memory files.

Cite each source. Keep apart what the authors wrote, what you infer, and what
the record doesn't say. Private rulings and Snowflake evidence don't go into
anything public.

If the reason no longer holds, say so. That is a proposal and not a licence to
change it.
