### Snowflake SQL: load stamps and `CURRENT_DATE`

sverify reads a Snowflake query that stamps its rows, such as `SELECT *, CURRENT_TIMESTAMP() AS _loaded_at FROM orders`. Until now it refused the whole query, and in sverify-dbt the whole model ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)).

- `CURRENT_TIMESTAMP`, `GETDATE()`, `LOCALTIMESTAMP` and `SYSTIMESTAMP()` can be output columns, and `_loaded_at IS NOT NULL` is proved. Comparing, casting, sorting or grouping by one is refused, and so is `SYSDATE()`.
- `CURRENT_DATE` is read as a date.
- A query can give a `TIMESTAMP_LTZ` column as an output, so a model that selects `*` from a stamped model is read too. sverify says nothing about its value, and `Report.run` refuses such a query. A column of another type sverify doesn't read, such as `VARIANT`, is still refused as an output, and a `NUMBER` needs its precision and scale.
- The refusal of a column names its type.
- For a refused clock function, sverify-dbt suggests only constants that the project's adapter reads. On Spark the suggestion is now `TIMESTAMP '{{ run_started_at }}'`, since `::timestamptz` is refused there.
