### Polars runs filters, comparisons and rounding on a quotient of doubles

A query that decides on a quotient of doubles, such as `x / 49 >= 1`, `floor(x / y)`, `round(x / 49, 2)` or a filter on `sum(a) / sum(b)` of whole numbers, was refused on Polars, since Polars's own division by a constant rounds differently. sverify has written each division so that Polars divides exactly since 0.12.2, and now counts on it: such queries run, also inside a lambda, and a quotient adds nothing to a column's stated error ([#6687](https://github.com/AlexanderNenninger/sverify/issues/6687)). Dividing by a subnormal number (below about 2.2e-308) no longer stops a run on Polars; a quotient past the largest double still does. Under `semantics="polars"`, where `%` and `//` mean Polars's own, these queries stay refused.

`sverify_polars.engine.SubnormalDivisor` and the check `"subnormal divisor"` are gone. A `guards=` that names the check raises `ValueError`; leave the name out.

### A comparison of lists of rounded doubles is refused

A comparison of two lists or structs counted as exact also where their doubles may differ in the last digits between engines, so a query such as `l.map(e ** 3) == l` ran on Polars and could give the other answer. It is now refused as the comparison of two such doubles is, also in `CASE`, `NULLIF` and `IN` ([#6686](https://github.com/AlexanderNenninger/sverify/issues/6686)).
