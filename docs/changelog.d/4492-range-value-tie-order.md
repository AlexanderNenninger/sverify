### Value functions over RANGE frames follow the window's arrangement of ties

Under `rows="sequence"`, and under `rows="multiset"` beside a function that reads the order of ties, `FIRST_VALUE` over a running RANGE frame (from `UNBOUNDED PRECEDING` to the current row or later) is written over the same order as `ROW_NUMBER` beside it. Other cases are refused, with a hint to use a ROWS frame or keys that are unique together:
- `LAST_VALUE` or `NTH_VALUE` over a RANGE frame whose keys can tie.
- `FIRST_VALUE` that ignores NULLs, over such a frame.

On Spark, `string_agg` over such a RANGE frame is refused there too, since Spark joins tied rows in its own order. Engines picked among tied rows in their own order there ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).
