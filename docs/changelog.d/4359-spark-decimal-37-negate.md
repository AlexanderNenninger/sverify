### Negated `DECIMAL(37, 37)` values keep their last digit on Spark

On Spark, `-x` and `abs(x)` of a `DECIMAL(37, 37)` lost the last decimal
place, or raised for values near 1, in a plan that `verify` had proved. For
example, `-x` of `5E-37` returned `-1.0E-36`. Both are exact now. Other decimal
types weren't affected ([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359)).
