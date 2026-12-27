A SQL query that orders a column declared as an `ENUM` is refused. For the text's order,
which sverify proved up to now, cast the column:

```sql
SELECT max(CAST(status AS VARCHAR)) AS last FROM orders
```

For the `ENUM`'s own order, rank its values:

```sql
SELECT id FROM orders ORDER BY CASE status WHEN 'open' THEN 1 WHEN 'paid' THEN 2 END, id
```

A column declared as `DECIMAL(5)` is a `DECIMAL(5,0)`. If a proof relied on its three decimal
places, declare the scale the column has, such as `DECIMAL(8,3)`.
