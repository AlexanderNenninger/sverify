### CORR raises where a spread leaves the range the engines' arithmetic holds

A `CORR` whose side has a spread (largest minus smallest value), or whose two
spreads have a product, below about 3e-145 or above about 8e140 raises
"overflow to infinity" in written SQL and on Polars, from the data alone. Before,
Spark and Polars returned a wrong number there under a proved verdict (0.8998
for 1.0 near 1e-81, 0.0 for 1.0 near 1e77) and DuckDB near 1e-162 (-1.0 for
-0.78). A constant side stays NULL
([#5191](https://github.com/AlexanderNenninger/sverify/issues/5191)).
