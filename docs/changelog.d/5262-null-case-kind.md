### A CASE of NULL and a literal has the literal's type

`CASE WHEN a < 0 THEN NULL ELSE 2147483647 END + a` overflows an INTEGER, and
`verify` proved it. So did `nullif` of a literal, `coalesce(NULL, 1)` and
`greatest(1, NULL)` beside another literal. It now reports the overflow
([#5262](https://github.com/AlexanderNenninger/sverify/issues/5262)). A column
of such a `CASE` can also be computed with again: the run refused it, though
the plan was proved
([#5261](https://github.com/AlexanderNenninger/sverify/issues/5261)).
The run of a proved `max(CASE WHEN b THEN 5000000000 ELSE 1 END + a)` with an
INTEGER `a` no longer raises "CAST to a 32-bit integer out of range".
