### SQL lift: types and values as the engine gives them

- `round(100)` and a literal negated in parentheses, such as `-(100)`, next to a `TINYINT` or `SMALLINT` column have DuckDB's type. `coalesce(100)` is the literal itself, so `coalesce(100) + tinyint_col` raises past 127, as DuckDB does.
- The key of a `JOIN … USING` or `NATURAL` join has the engine's type, on DuckDB and Spark: the left column's for an inner or `LEFT` join, the right column's for a `RIGHT` join. On Spark, a decimal key is now read, but with a `FULL` join in the chain it is still refused ([#3499](https://github.com/AlexanderNenninger/sverify/issues/3499)).
- A constant `DOUBLE` cast to a `DECIMAL` is computed in the plan where DuckDB's own cast rounds it.
- `UNPIVOT` over a source with a column list (`t AS s(b, a)`) renames the source's columns, not the output's, and its labels take a CTE's or subquery's declared names.
- Refused, where the lift read another value than the engine: a `DATE` column compared with a `TIMESTAMPTZ` constant, a `generate_series` bound cast to `TIMESTAMP(0)`, and on Spark a `USING` or `NATURAL` key the two sides spell in different cases.
- A comparison of decimals, or of a decimal and an integer, whose common type needs more than 38 digits is in `Report.dialect_differences` as `decimal_compare_cast`: DuckDB casts both sides and raises on a value that does not fit, and the plan compares the exact values.
- `AS export_state` is an ordinary alias, and a constant too large for its `DECIMAL` no longer ends the lift in a Python error.

Part of [#4351](https://github.com/AlexanderNenninger/sverify/issues/4351).
