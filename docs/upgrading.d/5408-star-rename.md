DuckDB SQL refuses a `* RENAME (zz AS y)` where the star gives no column `zz`. DuckDB runs
it and renames nothing, and so did sverify up to 0.12.1. Check the name, or drop it from the
list:

```sql
SELECT * RENAME (amount AS total) FROM orders
```

It also refuses a `* RENAME` of the right table's key under `USING`, which DuckDB passes over
and sverify applied. Name the key without its table:

```sql
SELECT * RENAME (customer_id AS customer) FROM orders JOIN customers USING (customer_id)
```
