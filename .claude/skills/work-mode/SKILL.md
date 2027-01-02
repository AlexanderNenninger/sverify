---
name: work-mode
description: "Do a task with full care: pick a playbook, check by running, report."
disable-model-invocation: true
---

# Work mode

The chat that gets `/work-mode` owns the task to the end. CLAUDE.md and the
coordinator's instructions come before anything here.

## Always

- Start by saying what the goal is and how little would reach it, then go on.
- Stay in your task's files. Anything outside them goes to the coordinator.
- Settle a question by running something where that is possible, and ask only
  for what no run can answer.
- Before code: name the data. If the change crosses a function or module
  boundary, use [architect](../architect/SKILL.md).
- Check every claim you will make, and give it its evidence. Otherwise label it
  as a guess.
- A number you measured goes through
  [benchmark-checklist](../benchmark-checklist/SKILL.md).
- Text goes through [unslop](../unslop/SKILL.md), and docs through `write-docs`.
- Say no when no is the right answer: to scope that isn't worth its cost, to a
  premise that is wrong, to an option nobody needs.

[principles](../principles/SKILL.md) holds the rules behind these.

The skills linked here start only when a person types their name. When a step sends
you to one, open the linked file and follow it.

## Pick a playbook

The steps are in [references/playbooks.md](references/playbooks.md). Copy the
ones for your task into the task list.

| Task | Playbook |
|---|---|
| a question, no change | Investigation |
| a wrong result or an error | Bug fix |
| new behaviour | Feature |
| same behaviour, better structure | Refactoring |
| one slow or large thing | Performance |
| one number, pushed over many attempts | Hill climb |
| a choice that an experiment can settle | Prototype |
| a process that hangs, leaks or grows | Forensics |
| several PRs | Plan |
| work without the user for hours | Long run |
| a skill, or whether a skill helps | Skill, Skill trial |
| old worktrees | Worktrees |
| anything larger, or none of these | [figure-it-out](../figure-it-out/SKILL.md) |

Skills that exist already win over a playbook: `add-function`, `engine-fact`,
`prove-lean`, `chaos-run`, `query-semantics`, `spec-driven-development`,
`upstream-bug`, `release-sverify`. For the end of the work: `create-pull-request`
and `mergeq`. To stop or take over: [hand-over](../hand-over/SKILL.md).

## Agents

Use one when its work is independent and its answer is shorter than the reading.
Otherwise do it yourself.

- The brief stands alone: the goal, the files, what done looks like, how to
  check it, what to report. It names the files instead of quoting them.
- Every brief carries the limits an agent can't know: no Lean build and no long
  checker run on the laptop, no plain `uv run`, expensive commands through the
  drivers, no `gh` polling, no push and no GitHub comment unless you say so.
- Agents that build or test take slots like everyone else, through the drivers. At
  most three sessions build or test at once, and each such agent counts as one.
- Two agents never write to one worktree. Reading agents can share one.
- Keep to three or four at once: the laptop runs out of memory with more, and
  other sessions are awake too.
- You own what comes back. Read the diff or rerun the command before you repeat
  a claim. Give a second attempt to a fresh agent with the first one's report.
- Models: [choose-models](../choose-models/SKILL.md).

## Ask first

Anything that can't be undone or that others see: a release, a force-push,
deleting data or someone else's branch, a post outside this repository. Scope,
semantics and public names follow the rulings in `docs/ledger.md`. A new one
goes to the coordinator.

## The report

What changed for the user of the work comes first. Then the evidence, what you
didn't check, and what is open. Never hand over a check that you could run.
