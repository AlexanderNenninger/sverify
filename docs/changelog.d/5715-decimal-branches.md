### Ibis: decimals that meet have the same decimal places

In Ibis, a `CASE` or a `union` of a decimal column and a decimal product, or the remainder of
one, could give wrong rows, called proved, on DuckDB and Spark
([#5715](https://github.com/AlexanderNenninger/sverify/issues/5715)). Ibis types the product
with the places of its first factor, and what read the result kept only those:
`t.select(x=t.r).union(t.select(x=(t.a * t.r) % 5)).agg(s=_.x.sum())` gave 12.969 for
12.96922, and a filter on `x` could lose rows. The result's rows alone were right, and so was
the same query in SQL. Each input now has the most places among them. Polars refused these
queries and now runs them, and so do `intersect`, `difference` and `isin` of such a column,
which every engine refused.
