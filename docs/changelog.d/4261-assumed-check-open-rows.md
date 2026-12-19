### The run-time check of an assumed overflow refuses open rows, as the margin check does

The check of an assumed overflow runs as a statement of its own. Where the plan
leaves rows open below the overflow (a `LIMIT` without a total order, or a pick
such as `ANY_VALUE` or `FIRST`) and the engine leaves them open too (Spark), the
check and the run may keep different rows, so a passing check said nothing about
the rows the run returned. Such a run is now refused before it starts, as one over
a margin check is. Pin the rows with `reproducible=`, order by a key that makes the
order total, or verify with `on_inferred="warn"` to run it with a warning. Below a
window over ties the rows are the same under every tie order, so the run warns
instead. The margin check also reads a pick as an open choice now
([#4261](https://github.com/AlexanderNenninger/sverify/issues/4261)).
