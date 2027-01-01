### Snowflake SQL: a query may pass on `VARIANT`, `TIMESTAMP_TZ` and other columns

A query, and so a dbt model, may give a column of type `TIMESTAMP_TZ`, `TIME`, `VARIANT`, `OBJECT`, `ARRAY` or `BINARY` as an output, as it could a `TIMESTAMP_LTZ` ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). It may also test such a column with `IS NULL` or `IS NOT NULL`, and count a `TIMESTAMP_TZ`, `TIMESTAMP_LTZ`, `TIME` or `BINARY` with `COUNT`. sverify says nothing about the column's value, and refuses every other use by the column's name.

`COUNT` of a `VARIANT`, `OBJECT` or `ARRAY` is refused, because Snowflake's `COUNT` leaves out a JSON null, which isn't NULL to `IS NULL`.
