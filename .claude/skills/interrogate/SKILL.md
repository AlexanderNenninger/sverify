---
name: interrogate
description: "Agents attack a change or design; only findings that a run proves stay."
disable-model-invocation: true
---

# Interrogate

For your own work before review, or for a design. The reviewers' method for a
PR is [review-pull-request](../review-pull-request/SKILL.md). Findings are
reported and not fixed.

1. Fix the scope: what was named, otherwise the diff from the merge base,
   uncommitted changes included. Write the intent in one sentence.
2. Start two or three agents, on different models where possible, each in its
   own worktree with the whole change in it. Add the limits from
   [work-mode, Agents](../work-mode/SKILL.md#agents) to this brief:

   > Break this. The intent is: … Show each finding by running the real code: a
   > query, a failing test, a counterexample in Lean. For each, give the command,
   > what it printed and what it should have printed. Leave out what you didn't
   > run, style included. Finding nothing is a fine answer.

   Give each another angle: a wrong result, a proof that assumes too much, a
   crash or a second writer, an input nobody reads.
3. Run every finding again yourself. Keep those that fail and break the intent.
   Compare with main, since a fault that main has too is an issue and not a flaw
   of this change.
4. Put findings with one cause together.

Report the intent, each finding with its command and output, and how many you
dropped and why. For a second opinion from another vendor's model, the
coordinator can ask the `codex-reviews` session.
