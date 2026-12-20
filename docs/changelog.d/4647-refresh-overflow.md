### A refresh holds where the portable semantics refuses an overflow

A refresh no longer commits `inf` for a SUM, AVG, VAR, STDDEV, COVAR or
CORR of finite doubles whose value leaves the range of doubles. Under the
portable semantics, and any semantics whose profile raises on such an
overflow, the node holds and commits nothing, as `Report.run` refuses the
batch. This covers every measure of the groups the batch touches, also one
the view doesn't read. An AVG of finite values stays finite, and a group
with an infinity among its values keeps it. Under `semantics="duckdb"`,
Polars's or Spark's, whose profiles give `inf`, the state keeps it, and a
refresh does with the batch what `Report.run` does.

A view whose reports assume a value stays finite where its maintained plan
may not compute that value, such as an `x * x` it drops, checks the
assumption on every row of its inputs on each refresh, and the refresh
summary says so. This covers the report of every transform the view is made
of. Where such a transform reads an input the same view computes, no refresh
can check it, and the view is refused where it is built: make the step that
produces that input a node of its own, so its result is a stored table.

sverify reserves `$` in table names for the tables a refresh makes (such as
`orders$delta`): a table whose name holds a `$` is refused when it is
registered (#4647).
