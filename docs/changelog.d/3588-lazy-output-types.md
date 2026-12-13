### A proved SQL `verify` reads no output types

`verify` reads the types of a SQL query's output, through DuckDB's
`DESCRIBE`, only when it searches for a counterexample, where they print
dates and timestamps as such. A SQL `verify` that proves every postcondition
no longer imports DuckDB or opens a connection for them
([#3588](https://github.com/AlexanderNenninger/sverify/issues/3588)).
