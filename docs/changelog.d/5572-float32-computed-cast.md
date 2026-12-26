### A cast to DOUBLE is kept on every FLOAT value

`greatest(f, g)::DOUBLE * least(f, g)::DOUBLE` over float32 columns lost both casts in the
plan sverify wrote, so DuckDB computed it in single precision and a proved filter could keep
other rows. The same held for other functions that give a float32, such as `any_value`,
`first`, `last`, `arg_max`, `arg_min` and `quantile_disc`, and for an element of a float32
list, as in `l[1]::DOUBLE * l[2]::DOUBLE`. The written plan now keeps a cast to DOUBLE
unless the value states its own type. Only plans that name a FLOAT can change. One that does
gets a new digest, so a stored table of it is computed again
([#5572](https://github.com/AlexanderNenninger/sverify/issues/5572)).
