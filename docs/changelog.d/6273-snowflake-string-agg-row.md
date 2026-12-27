### Snowflake: a portable report names the string aggregate

Fixed: with sverify-snowflake installed, a portable report of a plan with `string_agg` (Ibis `group_concat`) called the route to Snowflake `exact`. Snowflake's `LISTAGG` over no values [gives an empty string](https://docs.snowflake.com/en/sql-reference/functions/listagg), where the portable semantics gives NULL, so the route is now `refused` ([#6273](https://github.com/AlexanderNenninger/sverify/issues/6273)). No run changes: the SQL writer already refused the function.
