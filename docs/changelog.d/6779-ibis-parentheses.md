### D74 lists the operands whose parentheses Ibis's SQL leaves out

For a few operands, such as `(~t.k) % 5` and `t.q == t.a.identical_to(t.b)`, Ibis's own run on DuckDB gives other rows
than sverify, since Ibis writes their SQL without the parentheses they need
([IB-31](upstream/bugs/IB-31.json)). sverify's rows are the expression's. [Portable
semantics](portable-semantics.md) names them, and how to get the same rows from Ibis
([#6779](https://github.com/AlexanderNenninger/sverify/issues/6779)).
