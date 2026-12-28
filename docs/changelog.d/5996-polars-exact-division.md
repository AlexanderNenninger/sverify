### Polars divides doubles exactly, and small updates no longer stop a refresh

On Polars, a node that divides a double by a constant, such as `price / 100.0`, could stop at a
refresh after an update or delete of a few old rows, with `changes delete rows that are not in the
inputs of <sink>` ([#5996](https://github.com/AlexanderNenninger/sverify/issues/5996)). Polars
multiplies many rows by the divisor's rounded reciprocal and divides a single row exactly, so the
row to take back differed from the stored one in its last digit. For the same reason a quotient
just past the largest double could come back as the largest double, where the job should have
stopped.

`percent_rank` and `cume_dist` had the same fault where a window has a single partition. The last
digit could be off, and a filter on it could lose or keep a row wrongly: `cume_dist() <= 0.7` over
1,000 rows gave 699 rows, though the query was proved
([#6039](https://github.com/AlexanderNenninger/sverify/issues/6039)).

sverify now writes the division so that Polars divides every row exactly, as DuckDB and Spark do.
A quotient on Polars can differ in its last digit from the one that an earlier release gave. A
stored table whose query divides doubles or uses these two functions on Polars is computed again
once: see [Upgrading](upgrading.md#what-the-first-refresh-does).
