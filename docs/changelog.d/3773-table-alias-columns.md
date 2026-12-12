### A column alias list on a table renames its columns

`FROM t AS p(a, b)` renames `t`'s first columns by position, as DuckDB does,
and `verify` now reads the renamed columns. Before, it read each name as the
table's own column of that name, so a postcondition on a renamed column could
be proved about another one
([#3773](https://github.com/AlexanderNenninger/sverify/issues/3773)). A list
of more names than the table has columns is refused.
