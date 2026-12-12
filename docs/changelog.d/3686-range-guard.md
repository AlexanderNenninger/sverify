### A range guard before a cast is proved

`x BETWEEN 0 AND 100 AND CAST(x AS TINYINT) > 1` is proved: where the guard is
not FALSE, the column is NULL or in the range, so the cast after it fits. Before,
the cast was reported as an inferred precondition. The SQL and Ibis frontends
already ran the cast only where the guard holds
([D50](decisions.md#d50-the-frontends-lift-and-and-or-so-a-guard-protects-the-next-operand),
[#3686](https://github.com/AlexanderNenninger/sverify/issues/3686)). A pattern
guard before a string cast stays an inferred precondition.
