### Every double division on Polars takes the reciprocal's error bound

Polars divides by a length-1 divisor as `x * (1 / c)`, and a divisor's
syntax does not show its length: a constant projected into a column reached
the division as a column, and its bound said the quotient was exact. Every
double division on Polars, IEEE division included, now takes the
reciprocal's bound ([polars-scalar-divisor](../engines/polars/facts/polars-scalar-divisor.json),
[#3690](https://github.com/AlexanderNenninger/sverify/issues/3690),
[#3691](https://github.com/AlexanderNenninger/sverify/issues/3691)). A Polars
division by a column whose range includes 0 now has no bound, so an exact
float lens or a postcondition on it is unproved on Polars. DuckDB and Spark
are unchanged.
