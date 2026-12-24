### A column of only NULLs has its declared type

`Report.run` returned a column of only `NULL`s without a type on DuckDB, and as
a BIGINT on Polars, where the query had typed `NULL`s of two types beside each
other. It now has the type that `Report.output` states
([#5403](https://github.com/AlexanderNenninger/sverify/issues/5403)).
