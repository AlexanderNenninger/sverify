### Spark runs SUBSTRING with a start or length past INT

Spark's `substring` takes INT arguments, and a BIGINT past that range raised
`CAST_OVERFLOW` where the plan was verified (`substring(s, 3000000000, 2)`).
Both arguments are cut to the INT range, which no string reaches
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359), U25).
