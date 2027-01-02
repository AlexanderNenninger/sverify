---
name: create-verification-skill
description: "Write a skill that drives one of sverify's surfaces as a user does."
disable-model-invocation: true
---

# Create a verification skill

The unit tests call functions. This is about the path a user takes: install, one
command, its output. Write for an agent that has never seen that surface.

1. Pick one surface: the Python API, the `sverify` command, sverify-dbt, the
   GitHub action, the pipeline template, a notebook, the docs site. Look first at
   what drives it already (`poe test-wheel`, `test-notebooks`, the chaos suite,
   the action's workflow) and build on that.
2. Find out from the repository: how it starts, what it needs (a checker, Java,
   a warehouse), how to drive it, what can be captured, and whether two runs can
   stand side by side. If it doesn't run as it is, fix or report that first.
3. Write `.claude/skills/verify-<surface>/SKILL.md`, with real commands only:
   - Start: from an empty folder to a usable state. It installs nothing into the
     shared `.venv`, and takes a checker through `SVERIFY_CHECKER`.
   - Doctor: one command that says whether this instance is worth testing, with
     sverify's version and path, the checker's commit and the engine's version.
   - Drive: the user's path. No internal function, no flag that only tests use.
   - Evidence: the command, its output and exit code, the report, and the rows or
     files that it wrote. Say where they are kept.
   - Clean up: what this run started, by process id. The evidence stays.
4. Add `features/`, one page for each of the three to five main features: what it
   is, every way to reach it, how to drive it, what shows that it works, and what
   trips people up.
5. Follow the skill once from start to clean-up, and check that the evidence is
   still there. An unrun skill is a draft, so say so if it stays one. Name what
   your machine had that the user's won't.

Heavy parts run on homelab or in CI. Keep it current with
[maintain-verification-skill](../maintain-verification-skill/SKILL.md).
