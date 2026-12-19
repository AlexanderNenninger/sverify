### SQL lift: SQL DuckDB refuses is refused, and no Python errors escape

The SQL lift refuses what DuckDB refuses, and what the model cannot state, instead of lifting a meaning for it or failing later ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)):

- `ORDER BY 'abc'`, a frame of `UNBOUNDED FOLLOWING` to a later row or of a row to `UNBOUNDED PRECEDING`, a window name defined twice, and a timestamp literal with a separator other than a space or `T` before its time are refused, as DuckDB refuses them.
- `time_bucket` of a width in days or less with an offset of months is refused. It ignored the months.
- A RANGE frame offset of a day or more over a `TIMESTAMPTZ` is refused. DuckDB adds days in the session's time zone, so the frame changes across a daylight saving change.
- `substring` with a length that is not a constant, and `GROUP BY ()` without an aggregate, are refused in the lift, with a hint, rather than by the checker.
- Date arithmetic in December 9999 and a date series that ends on 9999-12-31 lift. A date past year 9999 is refused, and a NULL string cast to `DECIMAL` lifts as NULL. Each raised a Python error before.
