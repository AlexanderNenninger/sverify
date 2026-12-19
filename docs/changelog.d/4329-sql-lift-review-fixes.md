### The SQL lift reads seven more constructs as the engines compute them

- A qualified table such as `main.t` reads the input, also beside a CTE named `t` ([#4329](https://github.com/AlexanderNenninger/sverify/issues/4329)).
- `QUALIFY` filters before `DISTINCT`, `ORDER BY`, `LIMIT` and `OFFSET`, as DuckDB does; `DISTINCT ON` with `QUALIFY`, and an `ORDER BY` expression that is not an output column, are refused ([#4330](https://github.com/AlexanderNenninger/sverify/issues/4330)).
- Spark's `CROSS JOIN … ON` is the inner join, and a join modifier the lift doesn't read, such as DuckDB's `NEAREST`, is refused ([#4331](https://github.com/AlexanderNenninger/sverify/issues/4331)).
- Spark's `count(a, b)` is refused; write `count(*) FILTER (WHERE a IS NOT NULL AND b IS NOT NULL)` ([#4332](https://github.com/AlexanderNenninger/sverify/issues/4332)).
- Spark's bare `DECIMAL` is a `DECIMAL(10, 0)`, and `DECIMAL(p)` now lifts ([#4333](https://github.com/AlexanderNenninger/sverify/issues/4333)).
- A whole-day `DATE` arithmetic or `date_trunc` result is a `TIMESTAMP` wherever a function reads it: its hour of a NULL date is NULL, and `greatest`, `lag` and the like keep the timestamp ([#4334](https://github.com/AlexanderNenninger/sverify/issues/4334), [#4335](https://github.com/AlexanderNenninger/sverify/issues/4335)).
- `time_bucket` with a width of months writes a plan about ten times smaller.
