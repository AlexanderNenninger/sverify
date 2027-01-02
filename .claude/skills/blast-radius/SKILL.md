---
name: blast-radius
description: "Look for damage outside a diff, and prove what its safety rests on."
disable-model-invocation: true
---

# Blast radius

Anyone can list the callers. This is about what a search doesn't show. An
account that sounds right proves nothing, so the result rests on a run.

1. Say what the change does, with the part the diff leaves unsaid.
2. Find the one fact that makes it safe, such as "this branch is never reached
   with a NULL key". Spend the time here.
3. Follow the change where `grep` stops:
   - the other way in: SQL lift and Ibis producer; `Report.run`, first build,
     refresh, restart and `to_sql`;
   - each engine's writer, and the packages outside `python/`: `engines/`,
     `dbt/`, the templates;
   - generated Lean modules, goldens, replay ledgers and expectations;
   - what is stored: a sink's digest, a stored plan, a cursor written by the
     last release;
   - the source of the library you call, at the pinned version.
4. Push the fact down this list as far as is cheap, and say where it stopped:
   claimed; a line that shows it; the bad case walked through step by step; a
   script that runs the real code and fails if the fact is false; the whole path
   run as a user does.
5. Keep apart the risks you confirmed and those you cleared. Give each a
   `file:line`, how it breaks, how likely and how bad.

Report what it does, the fact and its proof (or "unproven"), the risks, what you
cleared, and the cheapest test that would catch the worst one. It fits under
"Neighbours" in the PR body.
