---
name: create-formal-verification-skill
description: "Check one property of sverify's own code for all cases in a stated scope."
disable-model-invocation: true
---

# Create a formal verification skill

sverify proves the user's queries. Its own Python, such as the store, the
cursors and the lift, is tested. This is for one promise of that code
where a break costs users most and a test seldom gets there.

1. Choose the promise, by harm and not by ease. "A refresh that crashes never
   counts a row twice" is one. State it and its harm in one sentence each.
2. Choose the cheapest tool that answers it:
   - the order of events: `spec-driven-development` first. Its state machine
     runs the real code, but only samples. Where every order matters, a small
     model in TLA+ covers all orders up to a bound;
   - a function for every input: a theorem in Lean if the function has a model
     there (`prove-lean`), otherwise generated inputs against the real code;
   - a condition over numbers or bounds: an SMT solver or Lean's own tactics.

   A tool that the project doesn't use yet is a new dependency. Ask the user
   before you install one.
3. Write it true to the code. Every step points to a line, and one step in the
   model is one step that can't be interrupted in the code.
4. Make it fail. For each property, take out a check or swap two steps, and see
   it break.
5. If the code as it is breaks the promise, that is the finding. Tell it as a
   short story in the code's words, and replay it on the real code. Don't weaken
   the promise, and fix the code only if asked.
6. Write `.claude/skills/check-<area>/SKILL.md`: when it applies, the command,
   the files and functions it covers, the bounds and assumptions, the commit at
   which it last matched, how to tell a bug from an error in the model, and how
   to update it.
7. Try the skill: break the promise in the code on purpose, follow the skill, and
   see it catch that. Then undo the break.

Say what is covered and up to which bound. Don't call a bounded check or a sample
"proved": in this project the word has a meaning.

Keep it in step with
[maintain-formal-verification-skill](../maintain-formal-verification-skill/SKILL.md).
