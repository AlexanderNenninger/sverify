### Snowflake SQL: `MD5`, `CONCAT`, `LIKE` and more text functions

sverify reads these functions in Snowflake SQL ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). Until now each one refused the query, and in sverify-dbt the whole model and the models that read it:

- `MD5` and `SHA2` with 256 bits, so a model with a key from `dbt_utils.generate_surrogate_key` is read. The key's `not_null` test can be proved. Its `unique` test still runs, since two texts can have the same hash.
- `CONCAT`, `CONCAT_WS` with a constant separator, and numbers and booleans beside a text in `||`.
- `LIKE` with a constant pattern, `CONTAINS`, `STARTSWITH`, `ENDSWITH` and `LENGTH`.
- `SUBSTR` at constant positions counted from the start. No test of a model that uses it is proved yet, as for `UPPER` and `LOWER`.

`ILIKE`, `LEFT`, `RIGHT`, `REPLACE`, and `LIKE` with an `ESCAPE` are still refused by name.
