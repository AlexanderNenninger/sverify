### A list element as a grouping or join key runs on Polars

Grouping by an element of a list (`t.group_by(k=t.l[0])`), and joining on one, stopped on Polars with a `KeyError` from inside sverify, although the plan was proved and DuckDB ran it ([#6259](https://github.com/AlexanderNenninger/sverify/issues/6259)). Polars runs both, and refuses a window, sort or aggregate key that isn't a column by name where it can't read it.
