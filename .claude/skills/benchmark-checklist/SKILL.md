---
name: benchmark-checklist
description: "Check a performance number before it is reported or acted on."
disable-model-invocation: true
---

# Benchmark checklist

Write the sentence you want to claim first, with its number, its unit and its
case. Every question tests that sentence.

Timings come from homelab with all slots (`homelab-run --exclusive`). The laptop
and GitHub's runners share their cores, so a time from there is an impression.
Counts (lines, bytes of a plan, checker calls, heartbeats) can come from
anywhere, and are the better evidence where they fit.

1. What limits it? Take a profile in a separate run. If you can't say why it
   isn't twice as fast, you don't know what you measured.
2. Are both sides at their best? The same commit but for the change, the same
   data, a release build, caches equally warm, the engine's settings as a user
   has them.
3. Is it possible? A part that takes a tenth of the time can save a tenth at
   most.
4. Did anything fail? Count errors and refusals, and compare the rows. A refused
   query is very fast.
5. Did the work happen? A lazy frame that nobody collects, a Lake build that
   restored its result and a cached proof all measure nothing.
6. Does it repeat? At least five runs of each side, in turns. Give the median and
   the range. A difference inside the range is none.
7. Does anyone notice? Give the share of what the user waits for, such as the
   whole `sv.verify`.

For a rough figure, one run with questions 4 and 5 will do, called one run.

Lead with the verdict: faster, slower, no difference, or unclear. It is unclear
when you can't name the limit, when one side had worse conditions, or when 4 or 5
is open. Example: "checker 41 s to 33 s, median of 7, range 32 to 35 s after,
limited by reading the plan". In the PR, one number, with the rest linked.
