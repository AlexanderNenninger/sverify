### Arithmetic on a returned FLOAT is refused in more places

0.12.2 refuses arithmetic, `round`, `median` and `quantile` over a `greatest`, `least`, `clip` or `first` of `float32` columns in
Ibis. The same now holds for `any_value`, `last`, `mode`, `arg_min`, `arg_max` and `quantile_disc`, for `sum` and `mean`, and for an
element of a list: `t.l[0].round(2)` of an `array<float32>` was proved as double arithmetic and then ran in single
precision. A cast of such a value to a decimal is refused as well, also in SQL. Cast the value to `float64` first: the
[upgrading page](upgrading.md#computing-on-a-float32-that-a-function-returns) has the forms
([#5576](https://github.com/AlexanderNenninger/sverify/issues/5576)).

A `float32` column of one subquery could also be read as a double beside a later subquery
with an integer cast to `BIGINT` at the same position, if both have an otherwise equal
computed column. Its `sum`, `mean`, `std` or cast to a decimal was proved, and the run then
stopped. The check refuses them now.
