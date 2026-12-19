### Spark runs SUBSTRING and REPEAT with counts past INT

Spark's `substring` and `repeat` take INT arguments, and a BIGINT past that
range raised `CAST_OVERFLOW` where the plan was verified (`repeat('', 3000000000)`,
`substring(s, 3000000000, 2)`); a very negative count made the guard's own
product overflow. Both are cut to the INT range, which no string reaches, and
the guard clamps a negative count at zero
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359), U22, U23, U25).
