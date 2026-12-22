### A metric that reads the whole table recomputes the view

An aggregate whose metric reads rows outside its group, such as a scalar
subquery over the source, was maintained group by group. The groups a batch
didn't touch kept stale values, and a touched group's value counted only
its own rows. Such a view now recomputes and diffs, and with
`arrives_within` it keeps every bucket. Its status says why
([#4465](https://github.com/AlexanderNenninger/sverify/issues/4465)).
