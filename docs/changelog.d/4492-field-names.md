### Field names are names on every engine

Polars and Spark read a field name whole. A Polars table with a field called `*` or
`^x$`, and a Spark table or native scan with a field containing a dot or a backtick,
were read as a wildcard, a regular expression or a path: columns were dropped or the
run failed. DuckDB refuses what it would read as another name: an Arrow table with
two fields that differ only in ASCII case (`a` and `A`, which it gave the first one's
values), and a plan that reads a qualified table name such as `s.t`, which it looked
up as a schema and a table
([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).
