### SQL: two strings side by side are refused, as in DuckDB

`x IN ('new' 'paid')`, with a comma forgotten, was read as `x IN ('newpaid')`, and a
query or a condition with it could be proved. DuckDB rejects such a text. sverify now
refuses two strings side by side in every SQL dialect, and names them. In DuckDB's SQL,
strings that a line break separates are still one string, as DuckDB reads them
([#6937](https://github.com/AlexanderNenninger/sverify/issues/6937)).
