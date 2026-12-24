### Spark SQL: date and timestamp literals and casts

`verify` reads `DATE '2024-02-29'` and `TIMESTAMP_NTZ '2024-02-29 10:30:00'` in Spark SQL, a string beside a `DATE` or `TIMESTAMP_NTZ` column (`d >= '2024-01-01'`, `IN`, `BETWEEN`), a date beside a `TIMESTAMP_NTZ`, and `CAST` between the two types ([#3499](https://github.com/AlexanderNenninger/sverify/issues/3499)). The text must be written in full: Spark also reads `'2024-2-29'` and `'2024'`, and cuts a time of day off beside a `DATE`; these are refused. So is `TIMESTAMP '2024-02-29 10:30:00'` without an offset, which is an instant of the session's time zone.

In a `GROUP BY` query with a window function, an `ORDER BY` a subquery's aggregate is read, and one of the query's own aggregates inside a window is refused, as Spark does ([#5437](https://github.com/AlexanderNenninger/sverify/issues/5437)).
