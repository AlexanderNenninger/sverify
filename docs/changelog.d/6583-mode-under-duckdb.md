### DuckDB's `mode` keeps the bounds of its column

- With `semantics="duckdb"`, a contract on `mode(x)` without an order is proved where it holds of every value of `x` and of NULL, such as `v IS NULL OR v BETWEEN 0 AND 9`. sverify used to allow any value when two values are equally frequent ([#6583](https://github.com/AlexanderNenninger/sverify/issues/6583)).

### `mode` picks a member of a class of doubles

- The portable semantics lets a `mode` over doubles, or over lists and structs that hold them, return any member of the class it picks, `-0.0` or `0.0` for a zero and any NaN for a NaN, as it does for `min` and `max`. DuckDB, Polars and Spark each return another member than the picked row's in some case. `report.deterministic` doesn't change. Under lenses that read the member, such as `sv.equivalent()`, sverify refuses to run `mode(x ORDER BY k)` over doubles, as it refuses a `max`, and names the projection that fixes the member ([#6583](https://github.com/AlexanderNenninger/sverify/issues/6583)).
