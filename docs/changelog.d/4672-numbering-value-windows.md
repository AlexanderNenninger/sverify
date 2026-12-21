### DuckDB and Polars keep the reference's tie order for a checked window

On DuckDB and Polars, a run that checks assumed issues keeps the reference's
row numbering whenever that check reads a window over ties, including a window
whose value is only a value, such as `LAG(x) * y`. The check and the run then
read the same tie order. The route's note says why the numbering stays: declare
the window's order key unique, or order by a key that includes one, to drop it.
Spark still warns
([#4672](https://github.com/AlexanderNenninger/sverify/issues/4672)).
