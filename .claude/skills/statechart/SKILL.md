---
name: statechart
description: "Draw a Lean proof, or a part with states, as a small chart."
disable-model-invocation: true
---

# Statechart

pstack's own tool reads Lean 4.34.1 only, and sverify is on a newer version
(`lean-toolchain`). So the chart is drawn from the sources.

## A proof

1. Start with the theorem's statement and its entry in `docs/proofs.md`. Say in
   one sentence what it promises and under which hypotheses.
2. Take its axioms from `docs/trusted-base.md` if it is listed there. Otherwise
   let `#print axioms` run through `lean-check` in a scratch file, with the module
   already built.
3. Read the proof for the lemmas it uses, and follow the ones that carry it.
   Leave out library lemmas and plumbing.
4. Draw `flowchart TD`, with arrows that mean "uses". Each box says what the lemma
   claims in words, with its name below.
5. Mark what a reader must not miss: a hypothesis nobody has discharged, an axiom
   beyond Lean's three, and where "proved" ends and "tested" begins. Never leave
   one out to make the chart smaller. List which clean lemmas you left out.

The chart explains a proof. The build and the axioms check are what verify it.

## A part with states

1. Take the states from the code or its spec: what is saved, which writer is
   active, what a restart finds.
2. Draw `stateDiagram-v2`. Name states by what is true ("rows written, cursor
   not"), and arrows by what happens ("the process dies").
3. Draw the path to a fault in full, and mark the state where the promise breaks.
   Try that path on the real code. If it can't happen there, the chart is wrong.

Keep to about twenty arrows. Merge states that behave alike, except two that
break different promises. With each chart give the sources you drew it from, with
the commit, and what it leaves out.
