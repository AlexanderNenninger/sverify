### Polars's `x ** n` carries its error bound

Polars computes `x ** n` with a literal integer `n` from 2 to 9 as `n − 1`
products, up to `n − 1` ulp from the reference's `pow`
([polars-ulp-arith](../engines/polars/facts/polars-ulp-arith.json),
[#3692](https://github.com/AlexanderNenninger/sverify/issues/3692)). Sverify
treated it as the reference's `pow`, so a filter on `x ** 3` next to its
threshold was verified while Polars kept other rows. Every `pow` on Polars
now takes that bound, and such a plan is refused on Polars. DuckDB and Spark
are unchanged.
