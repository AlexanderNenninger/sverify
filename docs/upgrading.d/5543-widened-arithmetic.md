If Polars wrote a stored table from a query that widens integer columns with a cast
before it adds, subtracts, multiplies or negates them, the table may hold wrong rows if
the query has an aggregate, a window function, `QUALIFY`, `DISTINCT`, `UNION`,
`INTERSECT`, `EXCEPT`, `NOT IN` or a scalar subquery with an aggregate anywhere in it.
An example is `max(a::BIGINT + b::BIGINT)` over `INTEGER` columns, or `(t.a + t.a).max()`
in Ibis, which widens the sum by itself. It concerns results
past the columns' own type, past 2,147,483,647 for `INTEGER`, and versions 0.10.0 to
0.12.1 at least ([#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)).
The upgrade doesn't correct such a table: its node goes on from the stored rows. Write
the node to a new sink, and keep the old table until you have compared the two ([Move a
node to a new sink](how-to-time-buckets.md#move-a-node-to-a-new-sink)). Tables written
by DuckDB or Spark aren't affected, since the run stopped there.
