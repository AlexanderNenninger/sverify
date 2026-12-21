### Polars refuses a window aggregate of a literal

Polars answered `SUM(2) OVER (...)`, and MIN, MAX and AVG of a constant, with
the frame's width, as for `COUNT(*)`. Only `COUNT` of a non-NULL constant is
the width now; the other aggregates of a literal raise `Unsupported`
([#4356](https://github.com/AlexanderNenninger/sverify/issues/4356)).
