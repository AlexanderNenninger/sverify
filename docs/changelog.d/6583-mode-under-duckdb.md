### DuckDB's `mode` keeps the bounds of its column

- With `semantics="duckdb"`, a contract on `mode(x)` without an order is proved where it holds of every value of `x` and of NULL, such as `v IS NULL OR v BETWEEN 0 AND 9`. sverify used to allow any value when two values are equally frequent ([#6583](https://github.com/AlexanderNenninger/sverify/issues/6583)).
