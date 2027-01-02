### Polars: a struct you build may hold a NULL beside a table's struct

On Polars, a struct that the query builds stopped the run if one of its fields was NULL or an empty list and it met a table's struct, in a list, a `CASE`, a `COALESCE`, a comparison or a `UNION ALL`. It happened where the table's field wasn't an integer, and the report had said `proved`. It runs now: the NULL takes the type of the table's field ([#7071](https://github.com/AlexanderNenninger/sverify/issues/7071)).
