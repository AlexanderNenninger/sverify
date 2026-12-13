### Clock arithmetic is proved for a clock from 1900 to 2999

- A plan that reads `CURRENT_TIMESTAMP`, `CURRENT_DATE`, `ibis.now()` or
  `ibis.today()` is now proved for a clock from 1900-01-01 to before
  3000-01-01. Before, the clock could be any date or timestamp the
  reference holds, so `today() - 7 days` was unproved, with a need no
  contract could state.
- The report lists the range under `sverify_context`, and each
  `Report.run` checks it on the time it binds; a run outside it raises
  `PreconditionError`. SQL from `Report.to_sql` reads the engine's own clock
  and assumes the range
  ([#4109](https://github.com/AlexanderNenninger/sverify/issues/4109)).
