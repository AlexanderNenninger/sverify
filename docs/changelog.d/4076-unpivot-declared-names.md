### Fixed: wrong proofs on UNPIVOT's name column (0.8.0 to 0.10.x)

sverify 0.8.0 through 0.10.x could prove a wrong result for a DuckDB `UNPIVOT` whose `IN` list spells a column differently from its declaration, such as `IN (jan, feb)` over columns `Jan, Feb`. DuckDB names each row by the declared column (`'Jan'`), while sverify used the `IN` list's spelling (`'jan'`). So a report could prove a postcondition on the name column that DuckDB's result breaks. Re-verify any such plan proved with those releases.

sverify now names the row as the input declares the column: a table's schema, an alias in a subquery or CTE, or, for a column selected without an alias from one table or CTE, that source's declaration. Where it cannot read the declaration, it refuses an unlabelled column: a `SELECT *`, a column selected over a join, or a CTE name used twice or only out of scope. Label the column with `IN (jan AS 'jan')` ([#4076](https://github.com/AlexanderNenninger/sverify/issues/4076)).
