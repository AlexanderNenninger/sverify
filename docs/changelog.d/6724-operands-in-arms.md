### Nested functions in an arm of a `CASE` no longer blow up the written SQL

In an arm of a `CASE` or a `COALESCE`, each level of nested functions multiplied
the size of the SQL for DuckDB and Spark by about five. Each level now adds about
as much as the one before, as elsewhere. The operand is computed once below, only
on the rows that take the arm. A filter with several conditions and a join's condition
still grow ([#6724](https://github.com/AlexanderNenninger/sverify/issues/6724)).
