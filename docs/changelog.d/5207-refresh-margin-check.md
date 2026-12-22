### A refresh checks a filter on a double sum before it stores rows

A refresh could store a table without a group that belongs in it, although the plan
was proved: a `HAVING` on a `SUM` or `AVG` of doubles, where a group's sum lies so
close to the threshold that the engine's rounding decides. `Report.run` refuses such
data. A refresh now makes the same check on the rows it reads, raises a
`PreconditionError`, also under `on_inferred="warn"`, and leaves the sink as it was
([#5207](https://github.com/AlexanderNenninger/sverify/issues/5207)). A way out is
to write the aggregate to a sink of its own and to filter in the next node. The
check is one more query per refresh of such a node: on 10 million rows it added
20 to 130 % to the time of the node's own query, at most 0.3 s on one laptop.

A node that keeps its sums exactly, such as a plain `GROUP BY` with a `HAVING`,
needs no check and was right. Without pandas installed, as after
`pip install "sverify[polars,delta]"`, such a node used the engine's rounded sums
without a word. It now keeps them exactly there too.
