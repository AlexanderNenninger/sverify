### Engine library-function bounds cover subnormal results

The extra error sverify charges an engine whose elementary function differs
from the reference's (Polars's `log10`, `log2` and `pow`, Spark's `StrictMath`
calls) was relative to the result's magnitude only. Where the result could be
0 or subnormal, the bound was 0 while one rounding there can still lose half
an ulp of the smallest subnormal. The bound now carries that absolute term
too ([#3958](https://github.com/AlexanderNenninger/sverify/issues/3958)).
