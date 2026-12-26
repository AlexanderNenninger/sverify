### A theorem bounds the error of DuckDB's COVAR_* and CORR

The error bound of DuckDB's `COVAR_SAMP` and `COVAR_POP` is a theorem about the update DuckDB
runs, which rounds a product and the sum it feeds once. The theorem covers both ways a compiler
may round there, so it doesn't depend on the build. No bound and no result changes. The NULL and
NaN cases around the update are written by hand, so `Report.epsilon`'s `proved_on` doesn't list
DuckDB for `COVAR_*`
([#5236](https://github.com/AlexanderNenninger/sverify/issues/5236)).
