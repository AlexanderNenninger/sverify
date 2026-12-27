### Arithmetic on a returned FLOAT is refused

`greatest(f, g)`, `least`, `any_value`, `first`, `last`, `mode`, `arg_min`, `arg_max` and
`quantile_disc` of `float32` columns return a `float32`. In Ibis, arithmetic on such a
value, or its `sum`, `mean` or `round`, was proved as double arithmetic and then ran in
single precision: `ibis.greatest(t.f, t.g).round(2)` was proved as 0.1 and Ibis itself
gives 0.10000000149011612. An element of a list was proved the same way:
`t.l[0].round(2)` of an `array<float32>`. A cast of such a value to a decimal went through
as well, also in SQL. All of these are refused now, as they were on the column itself. Cast
the value to `float64` first. The upgrading page has the forms
([#5576](https://github.com/AlexanderNenninger/sverify/issues/5576)).

A `float32` column of one subquery could also be read as a double beside a later subquery
with an integer cast to `BIGINT` at the same position, if both have an otherwise equal
computed column. Its `sum`, `mean`, `std` or cast to a decimal was proved, and the run then
stopped. The check refuses them now.
