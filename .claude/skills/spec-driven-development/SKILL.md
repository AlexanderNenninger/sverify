---
name: spec-driven-development
description: Write a short human-readable spec before the code (numbered promises, states and steps, what can go wrong, assumptions), then test the code against it with a Hypothesis state machine and one targeted test for each fault the spec names. Use when writing or changing code whose correctness depends on state and on the order of events - retries, crashes and restarts, concurrent writers, leases, queues, caches, incremental updates, migrations, payments, exactly-once claims - and when the user asks to "write a spec first", "what are the invariants here", "find the race" or for a RuleBasedStateMachine. Not for small changes, pure functions, parsers or formatting, where a plain test does.
---

# Spec-driven development

Three things, in this order:

1. `spec.md`: what the code promises, in sentences the user can judge. The
   user reads it before any code is written.
2. A Hypothesis state machine that takes the real code through the spec's
   steps in random order and checks every promise after each step.
3. One targeted test for each fault, race or edge the spec names: a fixed
   schedule that passes, and fails when the fault is put back.

The spec is for the user: a wrong promise costs a sentence there and a rewrite
later. The tests are translations of it. When a test needs a decision that the
spec doesn't make, the spec has a gap. Put it there, as a statement or a
question, before the test settles it quietly in a guard or an `assume`.

[references/example.md](references/example.md) is a small case in all three
forms, with tests that run. Read it before the first spec.

## When it doesn't fit

- The outcome doesn't depend on the order of events: write a plain `@given`
  test and say so.
- Only one part has state: spec that part.

## In this repository

- Refreshes, sinks, sources and the store have their state machine already:
  the chaos suite in `python/tests/chaos/`, with its fault points
  (`_faults.py`) and its worlds and checks (`_world.py`). Work on those
  extends that suite, and the `chaos-run` skill has the commands. A new
  `RuleBasedStateMachine` is for other code.
- The spec has no file of its own. The user reads it in the conversation, it
  then opens the pull request's description, and its promises, fault rows
  and assumptions go into the docstring of the test module that names their
  ids.
- `poe test` runs a tenth of each `@given` test's examples
  (`python/tests/_suite.py`), but `run_state_machine_as_test` takes its count
  from the call. Scale it there, with
  `max_examples=max(3, round(200 * _suite.SCALE))`. A short run often misses
  a fault row, so assert the counts only at the full count
  (`if _suite.SCALE == 1:`), which CI runs; locally the targeted tests cover
  each fault. A random run that still takes more than a few seconds gets the
  `slow` marker.
- A known failure is `@pytest.mark.xfail(strict=True, reason="…, #N")` with
  the issue's number. The chaos suite keeps its own list, which `chaos-run`
  describes.

## Step 1: the spec

One page, with these sections. Each promise, fault, assumption and question
has an id (P1, F1, A1, Q1) that the tests name; never reuse the id of a removed
one.

- Promises: what must always hold, said as the user would complain. "Every
  paid order has a ticket, or the payment was returned" finds faults; a
  promise that repeats the algorithm holds of a wrong algorithm too.
- State: what exists, and what of it survives a crash.
- Steps: what the system does and what the outside does to it, each with the
  condition under which it can happen and what it changes.
- What can go wrong: each fault, race or edge, with the promise it threatens.
- Assumptions: what is excluded, and what it costs if it happens anyway.
- Questions: what only the user can answer, each with a "Taken as".

What makes a spec find faults:

- Ask what the outside can do. For each thing the system doesn't control (a
  message, a file, a worker, a provider, a clock): can it be lost, repeat,
  come out of order, be late, change, come back, reuse a name, be two at once?
  Each yes is a fault row or an assumption. No test finds an event that nobody
  mentioned, so ask the user these together, before the steps.
- Look for steps that aren't one step. If the process stops in the middle,
  what is already saved, and what does the next process believe?
- Use two of everything that can be more than one: writers, workers, versions
  of the code. Faults sit between two users of one shared thing.
- For everything remembered (a version, a cursor, a cached copy, a token), ask
  what it is compared with later, and whether that can have moved meanwhile.
- If a documented limit permits a loss, write it as an assumption, so that the
  user sees the price. Don't weaken a promise until it holds.

Then walk the two or three nastiest schedules by hand against the promises. A
fault that is plain already goes to the user with the spec.

The gate: the user reads the spec, answers the questions and approves it. Ask
for that and stop. If the user asked for everything in one go, or can't be
reached, go on with the status `draft`, follow each "Taken as", and put the
questions at the top of the report.

## Step 2: the state machine

One `RuleBasedStateMachine` drives the real code:

- Each step is a `@rule` with the spec's condition as its guard. Each promise
  is an `@invariant` named after its id (`p1_counts_once`), and its message
  starts with the id (`"P1: …"`).
- The machine keeps the truth in fields of its own, such as everything ever
  sent, and reads the saved state as its user would. A promise never asks the
  code under test what should be there.
- A crash is a rule with a place. Wrap the lowest seam of each durable effect
  (write, commit, delete, acknowledgement) so that the nth one raises before
  it happens, or after, as for a lost answer. Raise a `BaseException`, so that
  the code's handlers don't tidy up as they couldn't in a real crash. Then
  drop every object of the old process and build new ones from what is saved.
- Two actors take turns by rule. Where the fault needs one of them stopped
  inside a call, run it up to a seam, run the other, and let the first go on.
  Threads give schedules that can't be replayed or shrunk.
- The clock and any random source are rule arguments.
- Keep the domains small: two workers, two or three keys, amounts of 1 and 2.
  Collisions find faults, and large random values avoid them.
- Add no guard, filter or `assume` that the spec doesn't have. Where a rule
  tolerates an error, name its type and let the promises judge the state
  behind it; a bare `except` turns faults into passes.
- Count how often the schedules meet each fault row, and fail the run when one
  is never met. A machine can pass by never reaching anything of interest.

If the code already breaks a promise, a random run stops at that fault every
time and never looks behind it. Give the fault its targeted test, then run
again with the faulty method replaced by a small subclass in the test file.

## Step 3: targeted tests

For each fault row, `test_f1_<name>`: the shortest schedule of the machine's
own rules that reaches the situation, with the promises checked after each
step.

- Each has a partner that puts the fault back and expects the named promise to
  break. Without it, nothing shows that the schedule reached the fault.
- The faulty variant lives in the test file, as a small subclass. A variant
  borrowed from the code under test stops being faulty when that code is
  fixed.
- Give the partner a fixed schedule. A random search can meet another end of
  the same fault first, and then the test passes in some runs only.
- Each schedule that Hypothesis shrinks a failure to becomes a targeted test,
  since its example database doesn't travel with the repository. If the spec
  has no fault row for it, add one.

## When a test fails

First check that the spec allows every step of the schedule, and play it by
hand against the code without the machine.

| The schedule is | And the outcome | Then |
|---|---|---|
| allowed | breaks a promise | The code is wrong, or the design if the code does what the spec says. Tell the user the schedule in the spec's words. A fix to the design changes the spec first. |
| not allowed | any | The test is wrong: a rule does more than its step. |
| allowed | is one nobody minds | A question for the user: the promise is too strong, or an assumption is missing. |

Don't make a failure go away with a smaller domain or an extra guard. Fix the
code only if the user asked for fixes; otherwise the failing schedule is the
result, kept as the project marks known failures. A test that fails once and
passes on replay has state hidden in the harness: a cache, a clock, a folder
shared between runs.

## Changing code that has a spec

Change the spec's sentence first, then the tests that name its id, then the
code. A bug that got past the tests means a missing fault row: add it with its
targeted test, and see the old code fail before the fix goes in.

## The report

1. Faults found: each as a schedule in the spec's words, with what the user
   loses.
2. Questions for the user, each with a recommendation.
3. What ran: how many schedules and steps, how often each fault row was met,
   which partners failed as they should. And what didn't: steps left out,
   assumptions nobody confirmed.

Random schedules are a sample. Don't write "proved" or "verified".
