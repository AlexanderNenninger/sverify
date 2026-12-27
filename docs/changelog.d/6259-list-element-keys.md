### A list element or a struct field as a grouping or join key runs on Polars

Grouping by an element of a list (`t.group_by(k=t.l[0])`), and joining on one, stopped on Polars with a `KeyError` from inside sverify, although the plan was proved and DuckDB ran it ([#6259](https://github.com/AlexanderNenninger/sverify/issues/6259)). Polars runs both now, and the join on such a key is a keyed join, not a comparison of every pair of rows. A field of a struct (`t.group_by(k=t.st["a"])`), which Polars refused by name, runs as a grouping and a join key too.
