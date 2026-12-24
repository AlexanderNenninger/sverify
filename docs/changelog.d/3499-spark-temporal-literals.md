### Spark SQL: date and timestamp literals and casts

`verify` reads `DATE '2024-02-29'` and `TIMESTAMP_NTZ '2024-02-29 10:30:00'` in Spark SQL, a string beside a `DATE` or `TIMESTAMP_NTZ` column (`d >= '2024-01-01'`, `IN`, `BETWEEN`), a date beside a `TIMESTAMP_NTZ`, and `CAST` between the two types ([#3499](https://github.com/AlexanderNenninger/sverify/issues/3499)). The text must be written in full: Spark also reads `'2024-2-29'` and `'2024'`, and cuts a time of day off beside a `DATE`; these are refused. So are `TIMESTAMP '2024-02-29 10:30:00'` without an offset and `CAST(… AS TIMESTAMP)`, whose type and value follow the session's settings: write `TIMESTAMP_NTZ` or `TIMESTAMP_LTZ`.

A window function in an `ORDER BY` is refused, as Spark rejects it: give it an alias in the `SELECT` and sort by that. Beside a window function, an `ORDER BY` a subquery's aggregate is read ([#5437](https://github.com/AlexanderNenninger/sverify/issues/5437)).
