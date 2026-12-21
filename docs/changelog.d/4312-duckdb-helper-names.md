### DuckDB helper columns no longer collide with a column named `n` or `rowid`

A DuckDB sink delete removed the wrong copies of rows in a table with a column
named `n`
([#4312](https://github.com/AlexanderNenninger/sverify/issues/4312)), and the
initial uniqueness check counted no duplicates of a key named `n`
([#4313](https://github.com/AlexanderNenninger/sverify/issues/4313)). Both now
use names no column can share. A table with a column named `rowid` shadowed
DuckDB's row number, so a plan that follows the row order could return the wrong rows of a
FETCH; the engine and the exported SQL (`to_sql` with `rows="sequence"`) now raise
`UnsupportedError`
([#4349](https://github.com/AlexanderNenninger/sverify/issues/4349)).
