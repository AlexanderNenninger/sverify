### The testing helpers compare every expected column and take `sv.equivalent()`

`sverify.testing` no longer passes a wrong expectation or crashes on an
observation ([#4272](https://github.com/AlexanderNenninger/sverify/issues/4272)):

- `assert_contract(expected=...)` fails when an expected row, given as a
  mapping, has a column the output lacks or lacks one it has, and names them.
  Before, extra keys were dropped and missing ones read as NULL.
- `assert_contract` and `assert_engines_agree` check a transform whose
  `ensures` holds `sv.equivalent()` against its other conditions, instead of
  raising `AttributeError`.
