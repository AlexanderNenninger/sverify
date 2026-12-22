### Delta deletion vectors and constraints match exactly

- A Delta source applies a deletion vector only to its own file. Before, a vector for `a/x.parquet` could also delete rows of a file `x.parquet` at the table's root.
- A Delta sink no longer treats a stored constraint with a rounding cast, such as `x > CAST('16777217' AS REAL)`, as the same constraint as `x > 16777217`, so the obsolete one is replaced.

([#4354](https://github.com/AlexanderNenninger/sverify/issues/4354))
