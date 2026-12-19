### A refresh holds where the portable semantics refuses an overflow

A refresh no longer commits `inf` for a SUM, AVG, VAR, STDDEV, COVAR or
CORR of finite doubles whose value leaves the range of doubles. Under the
portable semantics, and any semantics whose profile raises on such an
overflow, the node holds and commits nothing, as `Report.run` refuses the
batch. This covers every measure of the groups the batch touches, also one
the view doesn't read. An AVG of finite values stays finite, and a group
with an infinity among its values keeps it. Under `semantics="duckdb"`,
Polars's or Spark's, the value is `inf`, as the engine gives it.

A view whose report assumes a value stays finite where its maintained plan
may not compute that value, such as an `x * x` it drops, checks the
assumption on every row of its inputs on each refresh, and the refresh
summary says so. A table whose name holds a `$`, the form the store gives
its own tables (such as `orders$delta`), is refused when it is registered
(#4647).
