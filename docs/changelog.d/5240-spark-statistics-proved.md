### Theorems bound the error of Spark's statistics

The error bounds of Spark's `VAR_SAMP`, `VAR_POP`, `STDDEV_SAMP`, `STDDEV_POP`, `COVAR_SAMP` and
`COVAR_POP`, and the range of its `CORR`, are theorems about the update and the merge of partitions
that Spark runs. No bound and no result changes. `Report.epsilon`'s `proved_on` lists Spark for
`VAR_*` and `STDDEV_*`. For `COVAR_*` and `CORR` the report says tested, since their NULL and NaN
cases and `CORR`'s range check are written by hand
([#5240](https://github.com/AlexanderNenninger/sverify/issues/5240)).
