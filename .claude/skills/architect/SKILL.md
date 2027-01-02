---
name: architect
description: "Settle types, signatures and module boundaries before writing code."
disable-model-invocation: true
---

# Architect

1. Trace what the change touches: the SQL lift and the Ibis producer, the plan,
   Lean's model, each engine's writer, the report, the store.
2. Place it. The core holds no engine's behaviour: that goes into the engine's
   profile, its lowering or its shims (CLAUDE.md, "The design, in one picture").
   The import rules between layers are in `docs/layers.md`.
3. Sketch two shapes that really differ. Types and signatures, no bodies.
4. Choose the one where each fact has one owner, each job has one way, and a
   caller needs to know least. Prefer the one that adds no public name or option.
5. Show one use of it as a user would write it.

If the same workaround would appear twice, the shape is wrong, so change that.
Some shapes need an answer from the coordinator before you build: a new D-number,
a change to `Rel.Allowed`, a new top-level soundness theorem or a new hypothesis
on one (`prove-lean`), and a new public name. Send one paragraph and wait.

While the code is written, hold it against the sketch. When they part, decide
which one is right and change the other.

For a large or disputed design, use [arena](../arena/SKILL.md).
