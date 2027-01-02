### Queries over a struct column or a lambda no longer stop on Polars

A query that Polars accepts stopped when it ran, with "struct columns have no SQL form yet" or the same for a lambda, if
the run checks an assumption or a threshold on its data and the rows below come from a `LIMIT` or a window over ties
([#6730](https://github.com/AlexanderNenninger/sverify/issues/6730)). It now runs. An incremental view over such a column
is recomputed as a whole only if it has a tie to choose from; before, it was whenever its result wasn't fully determined.
