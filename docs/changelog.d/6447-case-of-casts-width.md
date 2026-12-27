### Changed: a `CASE` of casts to a narrow integer has the type they name

`CASE WHEN k BETWEEN 0 AND 9 THEN CAST(k AS SMALLINT) END` over a `BIGINT` gives a `SMALLINT` column, as in DuckDB ([#6447](https://github.com/AlexanderNenninger/sverify/issues/6447)). It gave a `BIGINT` before. The same holds for `TINYINT` and `INTEGER`, for `if`, for constants beside the casts, and for Ibis's `ifelse` and `cases`. In DuckDB SQL, a `CASE` of casts of a double had their type already. The values stay the same, and `report.output` names the new type.
