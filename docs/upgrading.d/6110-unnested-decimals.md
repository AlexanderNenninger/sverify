Arithmetic on an unnested decimal in Ibis (`t.unnest("a")`, then `u.a * u.a` or
`u.a + 1`) gives a decimal, where it gave a double whose last digits could be
wrong. If you kept a result of such a query, run it again. To keep a double
column, cast the result: `(u.a * u.a).cast("float64")`
([#6110](https://github.com/AlexanderNenninger/sverify/issues/6110)).

The next refresh of a stored node with such a query computes it again from the
rows its sources return now, and its column becomes a decimal. If the stored
table may hold rows that a source no longer returns, such as final time buckets
or rows an expired `from_query` source dropped, write the node to a new sink
before you refresh, and keep the old table until you've compared them.

On an unnested `float32`, `u.a * 0.1` and `u.a.sum()` are refused: cast the
column first, as in `u.a.cast("float64").sum()`.
