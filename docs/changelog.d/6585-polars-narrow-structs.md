### Polars runs plans over a struct with narrow fields

On Polars, a node over a table with a struct column stopped with `column has type Struct(…), the plan expects Struct(…)` if a field of the struct was narrower than 64 bits, such as an `INTEGER` or a `FLOAT` ([#6585](https://github.com/AlexanderNenninger/sverify/issues/6585)). A node that never names the struct could stop too, at a refresh after a delete. Such a struct is now widened as it's loaded, as columns and lists already were.
