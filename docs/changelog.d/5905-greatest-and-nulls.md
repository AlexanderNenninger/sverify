### `greatest` and `least` say what a NULL gives

- `Report.to_substrait` writes SQL's `greatest` and `least` as Substrait's
  `greatest_skip_null` and `least_skip_null`. It wrote `greatest` and `least`, which are NULL
  where any argument is, so a consumer returned NULL where the verified query returns a value
  ([#5905](https://github.com/AlexanderNenninger/sverify/issues/5905)).
- `Report.from_substrait` refuses an export of an earlier sverify that holds either: it isn't
  the plan that was proved.
- `substrait-check` refuses a front end's plan that calls `greatest` or `least` without a
  signature, since producers mean different things by it. The message names both spellings.
  `substrait-check --help` says which form of a plan each command takes.
