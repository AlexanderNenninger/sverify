---
name: swarm
description: "Split a job into slices, run an agent on each, return one report."
disable-model-invocation: true
---

# Swarm

First ask whether a script can do it. A loop over cases is cheaper, repeatable
and misses nothing; runs that are heavy for the laptop go through `homelab-run`
or `gh-run`. Agents are for slices that need judgement.

1. Say what done means and what the report must hold.
2. Cut the work into slices that share no writing. List them, so that a missing
   one shows. For a race, give all the same brief and say beforehand how you
   will choose.
3. Brief each one fully ([work-mode, Agents](../work-mode/SKILL.md#agents)).
   Name the commit, and how to measure or check. Ask for `pass`, `issues` or
   `blocked`, each with evidence, and for all issues, not only the first.
4. Three or four at once, the rest in turn. More than ten agents need the user's
   yes.
5. A result without its commit or evidence doesn't count. Run that slice once
   more, then record a gap. A gap isn't a pass.
6. Rerun a sample of the findings yourself.

Report one table of slices and results, the issues with one line each, and the
gaps.
