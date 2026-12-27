### DOUBLEs in nested lists and structs are computed beside a FLOAT

In a query that also names a `float32`, a `float64` taken from a nested list, from a list that
`filter`, `map`, `concat` or `flatten` returns, from a list built with a constant or from a struct
can now be rounded, multiplied, summed and cast to a decimal. It was refused, since the checker
didn't know its type ([#5859](https://github.com/AlexanderNenninger/sverify/issues/5859)).

A field of a struct that has both `float32` and `float64` fields is still refused there.

`sverify.proposers.confirm` refuses a proposed plan whose result has a list of `float32` where the
report's query has one of `float64`
([#6188](https://github.com/AlexanderNenninger/sverify/issues/6188)).
