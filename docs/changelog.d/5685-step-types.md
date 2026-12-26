### A step no longer takes Ibis's type of an earlier result for true

A condition over two transforms could be proved and still be false
([#5685](https://github.com/AlexanderNenninger/sverify/issues/5685)). The table that stands for
an earlier step's result had Ibis's types, and Ibis gives some decimals too few digits. With `p`
the product of a decimal(9,2) and a decimal(4,2), a later step `t.filter(t.p < 0.01)` proved
`p <= 0`, and a `p` of 0.0005 was stored. Every release from 0.9.0 to 0.12.1 did this, for nodes
and for transforms called on tables. Products, sums, means and maxima of decimals, and
decimals combined with doubles, were concerned. The table now has the types that the earlier
step's plan gives, and such a condition is refused, as it always was in one transform.

The checker's own type of a `greatest`, a `least`, a `CASE` or a union could also have too few
digits, where one input was a narrower decimal or an integer. It now has those of the wider input.

This also ends a stop on Polars: a `sum` or `mean` over a stored product of decimals, both nodes
in one job, failed with `the plan expects Decimal(precision=9, scale=2)`
([#5683](https://github.com/AlexanderNenninger/sverify/issues/5683)).

A step now also hands on the ranges that it proves of its integers. So `-t.year` or `t.n * 2` over
an earlier step's `year()` or `int8 * int32` is proved, where 0.12.1 reported a possible overflow. The
report lists these ranges under `Proved of the steps before`.
