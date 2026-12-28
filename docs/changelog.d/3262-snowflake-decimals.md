### Snowflake SQL: `+`, `-`, `*` and `SUM`

sverify reads `+`, `-` and `*` of numbers in Snowflake SQL, and `SUM` of numbers with digits after the point. Until now it refused the query, and in sverify-dbt the whole model ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)).

- The result has Snowflake's type: `NUMBER(12,2) * NUMBER(10,4)` is a `NUMBER(22,6)`.
- A product of more than 12 digits after the point, which Snowflake would round, is refused. So are `/`, `%` and `AVG`, and arithmetic on a `FLOAT`, a date or a text.
- A guarantee is proved only where no result can have more than 38 digits. `id + 1` of a `NUMBER(38,0)` needs a bound on `id`.
- `CAST(NULL AS TIMESTAMP)` is read too.
