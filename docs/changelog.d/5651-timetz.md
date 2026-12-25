### Known issue: a `TIMETZ` column is read as `TIME`

A `TIMETZ` column is read as `TIME`, without its offset, so its order, and whether two values
are equal, can be wrong, also in a run
([#5651](https://github.com/AlexanderNenninger/sverify/issues/5651)). 0.12.1 behaves the same.
Until this is fixed, convert the column in the source query:

- To compare for equality, group or join, read it as `CAST(c AS VARCHAR)`.
- To sort, use `extract('epoch' FROM c::TIME) - extract('timezone' FROM c)`, then
  `extract('timezone' FROM c) DESC`.
