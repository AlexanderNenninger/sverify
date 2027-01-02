---
name: python-best-practices
description: "Rules for typed Python that pyrefly and ruff do not catch."
disable-model-invocation: true
---

# Python best practices

Python 3.12 or newer. pyrefly checks the types and ruff the rest, so this page
holds what they don't catch. First see how the module does it now, and do the
same.

| Rule | In practice |
|---|---|
| A variant is a type | One frozen dataclass for each case, joined as a union. No class whose fields are `None` in some cases |
| Every case is handled | `match` with `assert_never` in the last branch, so that a new case fails the type check |
| Names for meanings | `NewType` or a small class where two strings or integers could be swapped |
| The wrong value can't be built | Check once, in the constructor or the parsing function. Pass the result on |
| Outside data is `object` | SQL, a plan, JSON, YAML and settings go through one function that returns a typed value and refuses what it doesn't read |
| `Any` stops early | It doesn't leave the function that had to take it. `cast` only after a check, with the check in view |
| A guard tells the truth | A `TypeGuard` function tests everything its type claims |
| Literals over flags | `mode: Literal["append", "replace"]`. Two booleans that exclude each other are one literal |
| Keyword-only | Everything after the obvious first arguments, options above all |
| Derived types | A list of names that exists once: a `Literal`, an enum or a table, and the others read from it |
| Immutable by default | Tuples, `frozenset`, `Mapping` in signatures. No mutable default |
| Exceptions | Catch the type you expect. Never a bare `except`, and keep the cause with `from` |
| Native work | Rows stay in the engine or in Arrow. No Python loop over rows |
| Real tests | The real engine and a real file. Mock only what can't run here |

Public functions follow the shape of their neighbours: the same parameter names,
order and return types. A new public name needs a reason in the PR.

For Lean, `prove-lean` has the rules.
