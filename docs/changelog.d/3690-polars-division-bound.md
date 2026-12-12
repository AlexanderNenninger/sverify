### Every double division on Polars takes the reciprocal's error bound

Polars divides a column by a length-1 divisor as `x * (1 / c)`, and the plan
doesn't show a divisor's length: a constant projected into a column reached
the division as a column, and its bound said the quotient was exact. Every
double division on Polars, IEEE division included, now takes the
reciprocal's bound ([polars-scalar-divisor](../engines/polars/facts/polars-scalar-divisor.json),
[#3690](https://github.com/AlexanderNenninger/sverify/issues/3690),
[#3691](https://github.com/AlexanderNenninger/sverify/issues/3691)).

- A Polars division by a column whose range includes 0 has no bound, so an
  exact float lens or a postcondition on it is unproved on Polars.
- `%` and `//` of doubles under `semantics="polars"` are refused, as they
  were by a literal: their `floor` jumps on a quotient an ulp off. They run
  with `unverified=True`.
- The mean of integers keeps its bound on every engine; on Polars the bound
  adds the division's error.

DuckDB and Spark are unchanged.
