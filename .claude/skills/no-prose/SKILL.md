---
name: no-prose
description: "Turn instructions for agents into checks, and cut what is left."
disable-model-invocation: true
---

# No prose

The scope is what was named, otherwise `.claude/skills/`. For CLAUDE.md and the
memory files, propose the edits and let the user decide.

1. List the files with their sizes. Sort each claim, not each file:
   - it repeats code, a poe task, a docs page or another skill: delete it, or
     link to the owner;
   - a program could check it: make the check first
     ([stop-repeats](../stop-repeats/SKILL.md)), see it fail on a real case, then
     delete the text;
   - it was true once, such as a date, a version or a finished release: delete
     it;
   - it needs judgement: keep it, as short as it can be, in the skill that is
     loaded at that moment.
2. Never delete a rule about safety, capacity, privacy or a ruling because a
   check could exist. The check has to run first.
3. Look for two texts that say different things. That is worse than either.
4. Where it is open whether a text helps, a trial can tell
   ([Skill trial](../work-mode/references/playbooks.md#skill-trial)). It costs
   many runs, so ask first, and write down beforehand which result deletes the
   text.

Report the size before and after, what became a check, what you deleted and why,
and the contradictions.
