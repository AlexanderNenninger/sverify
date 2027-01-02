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

Run one file at a time, from `python/`:

```bash
export PYTHONPATH=$(printf '%s:' "$PWD"/{src,tools} "$PWD"/../engines/*/src "$PWD"/../dbt/src)
../.venv/bin/python -c 'import sverify; print(sverify.__file__)'
local-run -- ../.venv/bin/pytest tests/test_x.py -n 2
```

The first line matters in a worktree whose `.venv` is a link: without it, pytest
imports the sverify of the checkout that owns the venv, and your fix seems to do
nothing. The second must print a path in your own worktree.

For a test that reads docs, facts or Lean sources, add `@needs_repo`.

Don't change a test to fit the code. Loosen an assertion only when the rule
itself changed, and name the ruling.

A wrong result or a false proof always gets a test. For another bug whose test
would need a large setup or only check mocks, a script can be the evidence. Say
in the PR that it is the only one, and the reviewer decides.

Report the test, how it failed before and how it passes now.
