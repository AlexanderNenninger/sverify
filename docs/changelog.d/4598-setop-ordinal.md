### A set operation's `ORDER BY 1` over repeated column names sorts by the first column

The SQL lift sorted `… UNION ALL … ORDER BY 1` by nothing when the select list repeated a column name, so `LIMIT` could keep the wrong row. The ordinal now names the column at that position, as in DuckDB ([#4598](https://github.com/AlexanderNenninger/sverify/issues/4598)).
