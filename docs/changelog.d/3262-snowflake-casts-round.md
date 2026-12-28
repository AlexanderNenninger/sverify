### Snowflake: a cast to an integer rounds

Fixed: `semantics="snowflake"` read a cast of a double or a decimal to an integer as truncating. Snowflake [rounds it](https://docs.snowflake.com/en/sql-reference/data-type-conversion), so `0.7` becomes 1. A report could call a condition proved that Snowflake breaks, such as `n = 0` for the cast of a value below 0.75 ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)).

- A plan with such a cast is no longer proved under `semantics="snowflake"`: the report leaves it open at `float_to_int`.
- A list aggregate (`collect`) is open at `empty_group_aggregates` too, since Snowflake [gives an empty list](https://docs.snowflake.com/en/sql-reference/functions/array_agg) over no rows, where the portable semantics gives NULL.
- The SQL sverify writes for Snowflake doesn't change: it truncates before the cast, as the portable semantics does.
