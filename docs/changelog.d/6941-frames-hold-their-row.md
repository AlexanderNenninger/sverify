### A window aggregate over a frame that holds its own row is not NULL

`not_null` is proved for a `SUM`, `MIN`, `MAX` or `AVG` over a window where the column has no NULL and each frame holds its own row, as `PARTITION BY` alone, a running total and the last three rows do ([#7002](https://github.com/AlexanderNenninger/sverify/issues/7002)). A `COUNT` of such a column over such a frame is proved to be at least 1. Under `semantics="polars"`, such a `SUM` is now proved at all: it was left open because Polars gives 0 for a sum of no values ([#6941](https://github.com/AlexanderNenninger/sverify/issues/6941)).

A frame that can miss its own row, such as `ROWS BETWEEN 2 PRECEDING AND 1 PRECEDING`, stays unproved. So do an aggregate of a column that may be NULL, and a `RANGE` frame with an offset.
