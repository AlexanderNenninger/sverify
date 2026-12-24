DuckDB SQL refuses a `* RENAME (zz AS y)` where the star gives no column `zz`. DuckDB runs
it and renames nothing, and so did sverify up to 0.12.1. Check the name, or drop it from the
list:

```sql
SELECT * RENAME (amount AS total) FROM orders
```
