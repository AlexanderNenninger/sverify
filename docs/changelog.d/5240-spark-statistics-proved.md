### Spark's statistics are proved again

The error bounds of Spark's `VAR_SAMP`, `VAR_POP`, `STDDEV_SAMP`, `STDDEV_POP`, `COVAR_SAMP` and
`COVAR_POP`, and the range of its `CORR`, are theorems about the update and the merge of partitions
that Spark runs. No bound and no result changes. `Report.epsilon`'s `proved_on` lists Spark for
`VAR_*`, `STDDEV_*` and `COVAR_*` again
([#5240](https://github.com/AlexanderNenninger/sverify/issues/5240)).
