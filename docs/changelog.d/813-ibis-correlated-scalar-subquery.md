### A correlated scalar subquery from Ibis is checked

The Ibis producer reads a correlated scalar subquery of `count`, `sum`, `mean`, `min`
and `max` whose table is filtered by equalities with the outer table's columns, such as
`t.filter(t.amount > p.filter(p.name == t.name).amount.mean().as_scalar())` with
`p = t.view()`. It becomes the left join with the aggregates grouped by the keys that the
SQL lift writes for the same SQL, under the same rules: `count` reads 0 where no row
matches, and a non-equality on the outer table or float keys are refused by name
([#813](https://github.com/AlexanderNenninger/sverify/issues/813)). ANY and ALL stay
refused. As for any mean of doubles, an engine runs the filter only as an exact compare,
`t.qty * g.qty.count() > g.qty.sum()`
([float-bounds.md](float-bounds.md#what-a-postcondition-on-a-double-asks-of-the-route)).
An integer `sum` of a correlated subquery no longer refuses while `verify` writes its hint.
