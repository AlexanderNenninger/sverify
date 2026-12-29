### Snowflake: a query that reads `CURRENT_DATE` is proved

Under Snowflake's own profile, every query that reads `CURRENT_DATE` stayed unproved, open at `list_null_order`, although it holds no list. In sverify-dbt, no test of such a model was proved. They are proved now where the rest of the proof holds.

The option counts only where a `MIN`, `MAX` or another call that orders its values may take a list or a struct. It counted wherever the plan held a list or a column of a type sverify doesn't read, such as `VARIANT`. Verdicts under `semantics="polars"` and `semantics="spark"` gain the same: `MAX` of an integer column beside a list column is proved ([#6467](https://github.com/AlexanderNenninger/sverify/issues/6467)).
