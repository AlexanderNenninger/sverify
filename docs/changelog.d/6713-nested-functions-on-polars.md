### Nested functions no longer exhaust the memory on Polars

A query that nests functions, such as `least(greatest(x, -5.0), 800.0)` inside another clamp or an `exp`, needed gigabytes on Polars for a single row ([#6713](https://github.com/AlexanderNenninger/sverify/issues/6713)). sverify repeated a function's operand in the expression it wrote, so each level multiplied the size. It now computes a repeated operand once, as a column, for every function, also inside a lambda and in a join's condition.
