### Snowflake: a string aggregate is refused

Fixed: `semantics="snowflake"` proved the meaning of a plan with `string_agg` (Ibis `group_concat`, SQL `LISTAGG`), though Snowflake's `LISTAGG` over no values [gives an empty string](https://docs.snowflake.com/en/sql-reference/functions/listagg) and the portable semantics gives NULL ([#6273](https://github.com/AlexanderNenninger/sverify/issues/6273)).

- `verify` under `semantics="snowflake"` now raises `UnsupportedError` for such a plan, grouped or over a window, and names the function. Verify it under `semantics="portable"`.
- The SQL sverify writes for Snowflake doesn't change: the writer already refused the function.
