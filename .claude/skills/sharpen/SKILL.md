---
name: sharpen
description: "Rewrite a rough task as a deeper one of the same size."
disable-model-invocation: true
---

# Sharpen

Make the task deeper, not larger. Answer these four first, briefly:

1. What would an expert do here that the prompt doesn't ask for?
2. What would they start from? The engine's source instead of its docs, main's
   verdicts instead of a description, the failing rows instead of the report.
3. Which method or tool would they use? A sweep against the engine, a
   counterexample in Lean, a profile, a census of real queries.
4. What would show that the result is right, apart from your word or the user's?

Then write the prompt: the goal, the starting material with its paths, the
method, the check, and what stays out of scope. Ask in it that questions an
experiment can settle are settled that way. Leave choices of taste or direction
to the user, and name them.

Hand over the prompt and don't start the task.
