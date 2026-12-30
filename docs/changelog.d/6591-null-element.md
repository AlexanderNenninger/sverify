### An element of a list of `NULL`s keeps its type

`(NULL::BIGINT[])[1]` was `PROVED` and came back from DuckDB as text, also
where the report's `output` said `int64`, and `[(NULL::BIGINT[])[1], id]`
failed when it ran. A list whose elements are all `NULL`, such as
`[NULL::DATE]`, came back as a list of `BIGINT`. Each now has its own type, in
a run and in `to_sql`
([#6591](https://github.com/AlexanderNenninger/sverify/issues/6591)).
