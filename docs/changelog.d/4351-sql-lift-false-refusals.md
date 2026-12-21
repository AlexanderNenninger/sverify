### SQL lift: six DuckDB forms lift

The SQL lift reads these DuckDB queries, which it used to refuse ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)):

- `FETCH FIRST n ROWS ONLY` and `FETCH FIRST ROW ONLY`.
- `HAVING` without `GROUP BY` or an aggregate, which is one group of every row.
- `date_trunc` of a written `DATE`, such as `date_trunc('month', DATE '2024-03-05')`.
- A query in parentheses, and `TABLE t` on its own.
- A `SELECT DISTINCT` sorted by an expression of its output columns, such as `ORDER BY a + 1`.
- `ORDER BY ALL`, with its direction and NULL order.
