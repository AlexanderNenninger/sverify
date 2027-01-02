### No hint about `//` and `%` under `semantics="polars"`

With `semantics="polars"`, the report of an Ibis query that uses `//` and `%` on the same operands no longer says that the two don't add up to the value for negative numbers. Polars rounds both down, so they do ([#7067](https://github.com/AlexanderNenninger/sverify/issues/7067)).
