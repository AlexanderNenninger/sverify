---
name: tdd
description: "Fix a bug by first writing the test that fails."
disable-model-invocation: true
---

# Test first

1. State what should happen and what does, with the smallest query or input.
2. Choose the narrowest test beside those that exist. A wrong result compares
   rows with the engine or with Lean's model. A false proof asserts the verdict.
   A refusal asserts its construct. In Lean, a counterexample as `#guard` or an
   `example`.
3. Run it before the fix, and read the failure: it must be the bug, not a typo.
   Keep the output for the PR.
4. Make the smallest fix. Run the test again, then its neighbours.
5. Add the empty table and NULL, and the narrowest and widest type when types
   matter.

Run one file at a time from `python/`, with
`local-run -- ../.venv/bin/pytest tests/test_x.py -n 2`. For a test that
reads docs, facts or Lean sources, add `@needs_repo`.

Don't change a test to fit the code. Loosen an assertion only when the rule
itself changed, and name the ruling. Where a test would need a large setup, or
would only check mocks, write none: give a script as the evidence and say so.

Report the test, how it failed before and how it passes now.
