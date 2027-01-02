---
name: principles
description: "Twenty-four short working rules, each with the sign that it applies."
disable-model-invocation: true
---

# Principles

Read the entry you are about to apply, not the whole page. In a report, name a
principle only when it changed a choice, and say which choice.

## Size and shape

### Laziness
When: a diff grows, or a new layer looks tempting.
Take the smallest change that solves the problem. Make each decision in one
place and pass its result on. Refusing a case is often smaller and safer than
supporting it. The two improvements that CLAUDE.md asks of every PR stay due, in
the code it already touches.

### Foundations first
When: before the logic of anything new.
Settle the data first: the types, who owns them, every way they are read. What
helps all later steps (a shared type, a test fixture) comes first.

### Redesign for the new fact
When: a requirement arrives that the design didn't expect.
Ask what you would build if it had been known from the start. Aim for that
shape, and get there in small steps. Carry the change into the names, the docs
and the messages too.

### Attack the premise
When: two fixes that assume the same thing have failed the same check.
Write the assumed thing down in one sentence. Find an observation that would
differ if it were false, and make it before the third fix. Look at which cases
fail, as well as how many.

### Subtract first
When: before an addition or a rewrite.
Remove dead code, spare checks and unused parameters, then build on what is
left. It can be the PR's improvement in code quality. The one in performance is
still due.

### Reader load
When: code is hard to follow.
Count the layers between a question and its answer, and the state a reader must
remember. Inline a wrapper with one caller. Prefer a returned value to a changed
one, and a derived value to a stored one.

### Aim at the end state
When: a planned rewrite in phases.
Build towards the target without scaffolding for the states in between. Say
where something may be broken for a while, and check everything at the end. On
main nothing is ever broken, so the phases stay on the branch.

### The user's experience first
When: what is easy to build and what is good to use differ.
sverify's users write Python, SQL and dbt projects, and they meet it through its
API, its report and its messages. Fewer parts that work well beat many rough
ones. A refusal is part of the experience: it says what to write instead.

### Explore the design space
When: a decision has no example in the code to follow.
Sketch two or three different answers, try them on one real query, and compare
before you choose.

### Build the lever
When: work is more than a couple of plain edits.
Do one unit by hand, then write the script that does or checks the rest, and try
it on that first unit. A reviewer can run a script again. Keep it small, and
commit it only if it outlives the task.

## Architecture

### Model the domain
When: an `if` chain gets one more branch, or two flags must agree.
Put the cases into a type, a table or a state machine, so that the wrong state
can't be written. Leave plain code alone where it is clear and won't grow.

### Guard the boundary
When: adding a check or an error.
Check where data comes in: SQL, a Substrait plan, a contract, a schema, a
setting, a file. Refuse every part that isn't read. Inside, trust the types and
don't check again.

### Types carry meaning
When: designing a signature.
Two arguments of one primitive type that mean different things get types of
their own. In Lean, prefer a type or a decidable check to a hypothesis.
Derive a type from the source that owns the shape.

### Run it twice
When: a command, a refresh or a loop can crash or be retried.
Each step reads the state that is there and applies the difference. What a dead
run left behind must be recognisable as old. Ask what happens if the run stops
at each point, then starts again.

### Move the callers, drop the old way
When: an internal function or name is replaced.
Change every caller and delete the old one in the same PR. For a public name,
follow `docs/stability.md`.

### Separate before you lock
When: two writers may touch one file, branch, table or key.
Give each its own and combine them on reading. Lock only where one shared thing
is the point, and with a real lock: a written rule doesn't stop a race.

## Checking

### Prove it works
When: before saying done.
Look at the thing itself: the rows, the report, the file, the diff. "It
compiles", a green label or an agent's summary stands for none of them. If a
check fails, first ask whether the check is right.

### Fix the cause
When: debugging.
Follow the symptom back to the first wrong step and fix that. If the state that
caused it is legitimate, handle it there. If it should never exist, find what
made it, because a guard would hide it. Then look for the same fault elsewhere.

### One checked step at a time
When: a sweep, a migration or a row of similar edits.
Start from a green state, change one thing, check, go on. Order the commits so
that they argue for themselves: the failing test, then the fix.

### Test what a user sees
When: writing or keeping a test.
Imagine two edits. One breaks the behaviour: the test must fail. One changes
only the inside: the test must pass. Take the expected value from the rule or
the engine, never from the code under test.

### Explain the number
When: before trusting a time, a rate or a count.
Name what limits it, and why it isn't twice as good. Then rule out the other
things it might have measured: a cache, a skip, an error, noise.

## Working with others

### Keep the context clean
When: large outputs, long files, many searches.
Filter before you print, read the part you need, and send broad reading to a
subagent that returns a conclusion.

### Don't wait for an answer you don't need
When: about to ask "should I?" about something that can be undone.
Do it, and say what you chose and why. Ask for what can't be undone, what other
people see, and what the user or the theory advisor has to rule.

### Put the lesson into the structure
When: writing the same instruction a second time.
Make it a type, a check or a script: [stop-repeats](../stop-repeats/SKILL.md).
