---
name: maintain-formal-verification-skill
description: "Bring a model or proof back in line with the code it describes."
disable-model-invocation: true
---

# Maintain a formal verification skill

The dangerous case is a check that still passes and describes code that is gone.

It applies to the `check-*` skills, and to each place where Lean models something
written elsewhere: an engine's profile and its facts, the function tables and
their Python mirror, a writer's shim and its lemma.

Edit the model, its harness and its skill. Leave product code alone.

1. Collect for each check: the promise, the code it covers, its bounds, the
   command, and the commit where it last matched. If none is recorded, take the
   last commit that changed the check, and say so.
2. Run it unchanged and note the result. It says nothing yet about today's code.
   Lean builds go to CI or homelab.
3. Read every change to the covered code since that commit, moved and new code
   included. Sort each:
   - no effect on what the model describes;
   - the model no longer fits: a step became two, a branch came or went, a range
     changed;
   - the promise changed on purpose. Cite the decision, the changelog or the test;
   - the promise may be broken.
4. Update the model from the code before you run it, and not from what would
   make it pass. Change a promise only in the third case, and write down the old
   and new wording. A theorem is never weakened (docs/development.md, "Lean
   rules").
5. Run it again.
   - It passes: break the code the way the promise forbids, see it fail, and undo
     that.
   - It fails: replay the counterexample on the real code. If a step can't happen
     there, the model is wrong. If all can, the code is wrong: say which
     commit brought the fault.
6. Record the new commit, except for a check that is blocked.

Report for each check: in step, updated, bug or blocked; the commits you read;
what you changed and why; the break it caught; and what it still doesn't cover.
Updates to a model and a fix of the product are separate PRs.
