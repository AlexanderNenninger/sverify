### A stored table with a cast to `DECIMAL(10)[]`

A cast of a list to decimals without a scale, such as `CAST(y AS DECIMAL(10)[])`, gave the elements
three decimal places instead of none
([#5650](https://github.com/AlexanderNenninger/sverify/issues/5650)). A table stored from such a
query can hold `1.500` where DuckDB gives `2`, or rows that a filter on these values chose. You are
affected if a node's query has a cast to `DECIMAL(p)[]` or `NUMERIC(p)[]`, with one number, and one of
these is true:

- the cast is of a `DECIMAL(p,3)[]` with the same `p`;
- the node has `on_unproved="warn"` and ran on Polars, whatever numbers the list holds. A list of
  whole numbers was stored with the right values, but as `DECIMAL(p,3)[]`.

If the table stores the list itself, you see the fault in its type: `DECIMAL(p,3)[]`, where the cast
asks for `DECIMAL(p)[]`.

What the next refresh does depends on the node:

- With `on_unproved="warn"` on Polars, it computes the table again, with the right values. Over a
  source that may forget rows, such as `from_query`, it stops with `SinkKept` if a stored row isn't in
  the new result.
- Any other node stops with an error before it writes. The table keeps its wrong rows until you
  rewrite the query and refresh it.

Cast single elements, which rounds as DuckDB does:

```sql
SELECT id, CAST(y[1] AS DECIMAL(10)) AS first FROM t
```

If you want the decimal places, state them, `CAST(y AS DECIMAL(10,3)[])`: the stored rows are then
right as they are. After a rewrite that changes rows, a node over a source that may forget rows,
such as `from_query`, stops with `SinkKept`. Write it to a new sink, and keep the old table until you
have compared the two. This fix leaves every other stored table as it is.
