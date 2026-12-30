### An element of a list of `NULL`s keeps its type

`(NULL::BIGINT[])[1]` was `PROVED` and came back from DuckDB as text, and
`[(NULL::BIGINT[])[1], id]` failed when it ran. A list whose elements are all
`NULL`, such as `[NULL::DATE]`, came back as a list of `BIGINT`. The written
query now gives each its own type
([#6591](https://github.com/AlexanderNenninger/sverify/issues/6591)).
