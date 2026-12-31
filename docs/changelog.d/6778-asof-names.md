### `sv.asof_join` keeps its rows beside a column named `_ASOF_ROW`

Over a table with a column `_ASOF_ROW` or `_ASOF_RANK` in capitals, the join returned no rows on DuckDB, with no error
([#6778](https://github.com/AlexanderNenninger/sverify/issues/6778)). It now gives its own columns names that differ in
more than case.
