### `string_agg` under the engines' own semantics

`verify` under `semantics="polars"` and `semantics="snowflake"` no longer refuses a plan with `string_agg` (Ibis `group_concat`). It proves the plan where every group and window frame holds a value, such as over a column declared not null. Elsewhere the report names `empty_group_aggregates` as open: over no values these engines give an empty string, where the portable semantics gives NULL. A run on Polars still gives NULL ([#6360](https://github.com/AlexanderNenninger/sverify/issues/6360)).

A portable report now names the guard in the route to an engine that needs it for `string_agg` or `array_agg` over no values, such as `concat_empty_null` on Polars. Before, it named it for sums and averages only.
