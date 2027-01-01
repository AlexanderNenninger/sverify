### A list function of typed `NULL`s keeps their type

`list_prepend(NULL::VARCHAR, NULL::VARCHAR[])` was written for DuckDB as a list
of `BIGINT`. A text beside one of its elements was then read as a number: over a
subquery with that list as `x`, `coalesce(x[1], '007')` was `PROVED` and gave 7,
and a date in its place stopped the run. `list_concat` and `flatten` of nothing
but `NULL`s had the same fault. `list_concat` of two `NULL` lists gave `NULL`,
where DuckDB gives an empty list. A lambda over nothing but `NULL`s, such as
Ibis's `ibis.array([ibis.null("string")]).map(lambda x: x)`, is refused now: on
Polars its column came back as a list of integers
([#6775](https://github.com/AlexanderNenninger/sverify/issues/6775)).

A literal list that starts with an untyped `NULL`, such as `[NULL, 'x']`, has the
type of its other elements.

The refusal of an empty list literal in SQL no longer recommends `[]::INT[]`,
which was refused too ([#6797](https://github.com/AlexanderNenninger/sverify/issues/6797)).
