### A plan that mixes types in one column is refused

A `CASE` or a `UNION` whose values are decimals with different numbers of decimal places was
accepted, and a sum, comparison or addition over it could lose places in a proved plan. In Ibis,
`ifelse(t.i > 1, t.a, (t.a * t.r) % 5).sum()` gave 13.467 where 13.46722 is right. The checker now
refuses such a plan, names both types and says which cast to write
([#5715](https://github.com/AlexanderNenninger/sverify/issues/5715)). The rule covers every type,
and also `coalesce`, `greatest`, `least` and the list functions. No plan of the catalogue is
affected.
