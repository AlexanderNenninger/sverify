### Smaller SQL for nested functions

The SQL that sverify writes for DuckDB and Spark no longer multiplies in size with each nested `abs`, `log10`, `exp` or other function with a check, in a projection, an aggregate's argument or a filter with one condition: five nested `log10` take 3 KB, not 206 MB ([#6723](https://github.com/AlexanderNenninger/sverify/issues/6723)). `abs` of a double is written as the engine's own `ABS`.
