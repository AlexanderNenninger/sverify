### Spark's variances are proved again

The error bounds of Spark's `VAR_SAMP`, `VAR_POP`, `STDDEV_SAMP`, `STDDEV_POP`, `COVAR_SAMP` and
`COVAR_POP`, and the range of its `CORR`, are theorems about the update and the merge of partitions
that Spark runs. No bound and no result changes. `Report.epsilon`'s `proved_on` lists Spark for
`VAR_*` and `STDDEV_*` again. The NULL and NaN cases of `COVAR_*` are written by hand, so its bound
is tested ([#5240](https://github.com/AlexanderNenninger/sverify/issues/5240)).
