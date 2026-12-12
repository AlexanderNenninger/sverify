### T-SQL lift: `CASE`, CTEs and `UNION ALL`

`sv.sql(..., dialect="tsql")` from the unpublished `sverify-fabric` package
(#3016) reads searched and simple `CASE`, CTEs that don't read themselves and
`UNION ALL`, each resting on a Fabric fact. A simple `CASE` on strings
compares them padded, as `=` does. `UNION`, `EXCEPT`, `INTERSECT`, recursive
CTEs and `CONCAT` are refused, naming #3016; `CONCAT`'s refusal names the
8,000-byte cut the Warehouse makes where no argument is a `varchar(max)`.
