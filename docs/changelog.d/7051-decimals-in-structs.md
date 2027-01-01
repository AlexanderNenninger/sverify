### Polars: a struct you build may hold decimals beside a table's struct

A table's struct with a decimal field of fewer than 38 digits, such as `DECIMAL(6, 2)`, stopped the run on Polars in a list, a `CASE` or a `COALESCE` with a struct that the query builds, though the report's route said `translated`. It runs now, and a list of such decimals does too. The result has the larger precision of the two ([#7051](https://github.com/AlexanderNenninger/sverify/issues/7051)).

A join that compares a struct from a `CASE` or a `COALESCE` could also stop with a panic inside Polars, depending on the rows. sverify now writes such a struct in a form that Polars compares without one.
