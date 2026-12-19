### Ibis `nunique()` of a table

`nunique()` of a table of one column no longer counts NULL, as Ibis's SQL
counts `COUNT(DISTINCT x)` ([#4337](https://github.com/AlexanderNenninger/sverify/issues/4337)), and of more columns it
compares every column, also one no other part of the query reads
([#4336](https://github.com/AlexanderNenninger/sverify/issues/4336)).
