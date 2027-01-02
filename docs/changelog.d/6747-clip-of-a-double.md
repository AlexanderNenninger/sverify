### A step after `clip` of a decimal plus a double no longer stops with an error

An Ibis query that used `clip` on a decimal plus a double, such as `(t.x + t.f).clip(lower=0).sum()`, stopped with an
`AttributeError` as soon as another step used the result
([#6747](https://github.com/AlexanderNenninger/sverify/issues/6747)). sverify now computes it in doubles, as Ibis on
DuckDB does.
