### A list, map or struct column that a `DeltaSink` holds `NOT NULL`

A `DeltaSink` on a local path stopped at its first write if the node held a list, map or struct column
`NOT NULL`, as from a source whose schema says so, with "the files the engine wrote record no NULL count"
([#6592](https://github.com/AlexanderNenninger/sverify/issues/6592)). 0.12.2 and 0.13.0 have this fault.
Nothing was written, and no wrong rows were stored. The sink now writes such a node, and still refuses rows
where a list, map or struct itself is `NULL`. An empty list, or a `NULL` inside one, is no such row.

If a table had a struct `a` with a field `b` and also a column named `a.b`, the Delta statistics of the
column could be the field's. They are now the column's own.
