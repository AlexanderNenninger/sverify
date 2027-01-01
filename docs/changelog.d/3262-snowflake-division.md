### Snowflake SQL: `/`, `AVG`, `DIV0`, `GREATEST` and `LEAST`

sverify reads these in Snowflake SQL ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). Until now each one refused the query, and in sverify-dbt the whole model and the models that read it:

- `/` and `AVG` of numbers, as decimals of Snowflake's type: 6 more digits after the point than the number divided, rounded half away from zero.
- `DIV0`.
- `GREATEST` and `LEAST` of numbers and dates, which are NULL where an argument is.

A division raises where the divisor is 0, so the tests of a model with `amount / quantity` are proved only where a bound rules that out. `amount / 100`, `amount / NULLIF(quantity, 0)` and a `CASE` that handles `quantity = 0` first need no bound.

`%`, `DIV0NULL`, `AVG` over a window, a division of a `FLOAT`, and one of a number with more than 6 digits after the point are still refused by name.
