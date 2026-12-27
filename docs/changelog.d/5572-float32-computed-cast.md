### A cast to DOUBLE is kept on every FLOAT value

`greatest(f, g)::DOUBLE * least(f, g)::DOUBLE` over float32 columns lost both
casts in the plan sverify wrote, so DuckDB computed it in single precision and a
proved filter could keep other rows. The same held for `any_value`, `first`,
`arg_max` and `quantile_disc` of a float32 column. The written plan now keeps a
cast to DOUBLE unless the value is known to be a DOUBLE. Only plans that name a
FLOAT can change. One that does gets a new digest, so a stored table of it is
computed again
([#5572](https://github.com/AlexanderNenninger/sverify/issues/5572)).
