---
name: how
description: "Explain how a part of sverify works, or where new code belongs."
disable-model-invocation: true
---

# How

1. Say how you read the question if it is open, and go on.
2. Start at the map: `docs/how-it-works.md`, `docs/layers.md` and
   `docs/proofs.md` for Lean. Then read the code, which wins where they differ.
   Report such a difference.
3. Follow one real query from its entry to the result. For a wide area, let one
   Explore agent do the reading and check the lines it cites.
4. Explain: what the part is for, the few concepts, the path of the example, where
   things are (`file:line`), what surprises people.

For "where does this belong", name the owner, the rule that says so and the
nearest existing example.

Change nothing. For reasons use [why](../why/SKILL.md), and for what a query
means on an engine `query-semantics`.
