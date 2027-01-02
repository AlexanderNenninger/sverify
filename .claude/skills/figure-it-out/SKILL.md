---
name: figure-it-out
description: "Design the way of working for a large or unusual task before doing it."
disable-model-invocation: true
---

# Figure it out

1. Ground it. Read enough to state: when it is done, as something a command can
   answer; how big it is, in units; what blocks it. Look in `docs/ledger.md` for
   decisions already taken.
2. Set the care. More for what can't be undone or changes meaning (the core, a
   stored format, a public name), less for what a commit reverts. Care means
   checks and evidence.
3. Cut it into units that land alone. The riskiest unknown comes first, and the
   check comes before the work, with main's values recorded as the baseline.
4. Write the phases down and show them. Small, undoable work starts at once. A
   run of several hours, or one that needs more sessions, waits for the user's
   yes.
5. Run each unit as an experiment: what you expect, the smallest change, the
   check, keep it or take it back. The answers are yes, no or unclear, and
   unclear isn't yes. When something passes too easily, suspect the check.
6. If the check is wrong, fix it in a change of its own. Never go round it.
7. Keep the trail as you go ([show-me-your-work](../show-me-your-work/SKILL.md)).
8. At the end test the whole against step 1, as a user would meet it.

Report the phases you chose, the care and why, the trail, what is shown, and
what is open.
