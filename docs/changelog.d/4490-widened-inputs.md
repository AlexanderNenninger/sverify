### DuckDB reads a widened input at the declared width

A `float32` column for a plan that declares `double` (and a narrower integer
column for a wider declared one) was accepted and registered as it is, so
DuckDB added two FLOAT columns in single precision: `a + b > a` was false for
16777216 and 1. The run casts such columns to the declared type
([#4490](https://github.com/AlexanderNenninger/sverify/issues/4490)).
