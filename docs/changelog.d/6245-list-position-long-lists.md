### `list_position` raises on DuckDB for a list of more than 2³¹ − 1 elements

DuckDB gives the position of an element past the 2147483647th as a negative number, without an
error. The SQL that sverify writes now raises for such a list, at `list_position`, at Ibis's
`index` and where two lists are ordered. SQL of your own that DuckDB runs as you wrote it still
gives the negative number
([#6245](https://github.com/AlexanderNenninger/sverify/issues/6245)).
