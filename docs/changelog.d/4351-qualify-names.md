### A QUALIFY name that is both an input column and an output alias is refused

DuckDB reads such a name in QUALIFY as the input column. The SQL lift read it as the output column, so `SELECT -a AS a FROM t QUALIFY row_number() OVER (ORDER BY t.a) = 1` kept the wrong row. When the two differ, the lift now refuses the query and asks for another alias. A name only an output column has still reads that column ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)).
