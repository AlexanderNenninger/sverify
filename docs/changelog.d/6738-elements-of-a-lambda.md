### A cast or a sum of an element that a lambda gave no longer stops a run on Polars

A plan that casts or sums an element of a filtered or mapped list, such as `t.l.filter(lambda e: e > 2)[0]`, counted as
one with a choice sverify can't name ([#6738](https://github.com/AlexanderNenninger/sverify/issues/6738)). A run that
checks an assumption on its data could stop for it, and an incremental view whose result isn't fully determined was
recomputed as a whole. Both now go by the choices that the plan has, as over a plain column.
