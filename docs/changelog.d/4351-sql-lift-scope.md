### SQL steps find the tables a CTE reads, and aliases lift beside other inputs

- `sv.sql(query)` as a pipeline step finds a table that a CTE of the same name reads (`WITH orders AS (SELECT … FROM orders) …`), and resolves a CTE's name without case, as DuckDB does ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)).
- The SQL lift no longer refuses an output alias in `WHERE`, `GROUP BY` or `HAVING` when its name is a column of another input, or `today` or `now`, the columns sverify supplies for `CURRENT_DATE` and `CURRENT_TIMESTAMP`. Only a column of the SELECT's own `FROM` clashes ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)).
