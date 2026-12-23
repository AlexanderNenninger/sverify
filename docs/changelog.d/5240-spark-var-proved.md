### Spark's VAR_* and STDDEV_* are proved again

The error bound of Spark's `VAR_SAMP`, `VAR_POP`, `STDDEV_SAMP` and `STDDEV_POP` is a theorem about
the update and the merge of partitions that Spark runs, over any tree of merges. No bound and no
result changes. `Report.epsilon`'s `proved_on` lists Spark for them again. Spark's `COVAR_*` and
`CORR` stay tested ([#5240](https://github.com/AlexanderNenninger/sverify/issues/5240)).
