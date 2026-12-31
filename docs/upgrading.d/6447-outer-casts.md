These integer columns change their type in `report.output` and in the run ([#6447](https://github.com/AlexanderNenninger/sverify/issues/6447), [#6737](https://github.com/AlexanderNenninger/sverify/issues/6737)). Their values stay the same.

| The column | Before | Now |
|---|---|---|
| `CASE WHEN b THEN 1 ELSE 0 END` | `INTEGER` | `BIGINT` |
| `CASE WHEN k BETWEEN 0 AND 9 THEN CAST(floor(x) AS SMALLINT) END` | `SMALLINT` in 0.12, `BIGINT` in 0.13 | `BIGINT` |
| `CAST(COALESCE(a, a) AS SMALLINT)` of a `SMALLINT` `a` | `BIGINT` | `SMALLINT` |
| A list computed from narrow integers, such as `[n]`, `COALESCE(l, [n])` or `list(n)` | `INTEGER[]` | `BIGINT[]` |

To keep a narrow type, write the cast around the whole expression: `CAST(CASE WHEN b THEN 1 ELSE 0 END AS INTEGER)`, or `CAST([n] AS INTEGER[])`. In Ibis, a cast to the type Ibis already gives is dropped before sverify sees it, so cast through a wider type: `.cast("int32").cast("int16")`.

A Delta or Iceberg table that a pipeline wrote before keeps its column's type and its values. So does a column of lists of integers. A new table gets the types in `report.output`, and so do a function sink and your own `Sink` ([#6500](https://github.com/AlexanderNenninger/sverify/issues/6500)).
