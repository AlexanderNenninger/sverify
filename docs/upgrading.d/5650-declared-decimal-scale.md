### A stored table with a cast to `DECIMAL(10)[]`

A query that casts a list to decimals without a scale, such as `CAST(y AS DECIMAL(10)[])`, kept the
decimal places of a list that has three and the same number of digits, a `DECIMAL(10,3)[]`: `1.500`
where DuckDB gives `2` ([#5650](https://github.com/AlexanderNenninger/sverify/issues/5650)). A table
stored from such a query can hold these values, or rows that a filter on them chose. You are
affected if both are true:

- a query has a cast to `DECIMAL(p)[]` or `NUMERIC(p)[]`, with one number, over a `DECIMAL(p,3)[]`
  with the same `p`;
- the stored values have decimal places, or the type `DECIMAL(p,3)`, where the cast asks for none.

The refresh of such a node now stops with an error before it writes. The table keeps its wrong rows
until you rewrite the query and refresh it. Cast single elements, which rounds as DuckDB does:

```sql
SELECT id, CAST(y[1] AS DECIMAL(10)) AS first FROM t
```

If you want the decimal places, state them, `CAST(y AS DECIMAL(10,3)[])`: the stored rows are then
right as they are. After a rewrite that changes rows, a node over a source that may forget rows,
such as `from_query`, stops with `SinkKept`. Write it to a new sink, and keep the old table until you
have compared the two. No other stored table is computed again.
