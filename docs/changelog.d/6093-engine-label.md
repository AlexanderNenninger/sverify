### An engine's label reads its own error bound

A column with `sin`, `cos` or another elementary function of an exact value counted as tested on Spark, with the reason
"a column's error bound has no theorem". It now counts as proved there: Spark's profile states how far its functions are
from the platform's math library, and a theorem bounds the column from that
([#6093](https://github.com/AlexanderNenninger/sverify/issues/6093)). DuckDB, Polars and the portable report keep
"tested" for such a column, because their error is zero only on a computer with the math library of the one that checked
the plan. Polars's `log10` and `log2` count as proved on Polars in the same way. No bound changes.
