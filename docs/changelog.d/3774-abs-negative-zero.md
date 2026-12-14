### `abs` of a double clears the sign

`abs(-0.0)` is now `+0.0`, as IEEE and DuckDB, Polars and Spark give it ([D57](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d57-a-doubles-abs-clears-the-sign), [#3774](https://github.com/AlexanderNenninger/sverify/issues/3774)). Before, the reference kept the sign. The default observation sees no difference; one that keeps the sign of a zero does, and a stored sink is recomputed once.
