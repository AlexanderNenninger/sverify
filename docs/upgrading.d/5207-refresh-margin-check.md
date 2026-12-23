A filter on a `SUM` or `AVG` of doubles, such as `HAVING SUM(amount) > 100`, may have
stored a wrong table under 0.11: a group is missing, or one is there that doesn't
belong, where its sum lies so close to the threshold that the engine's rounding decides
([#5207](https://github.com/AlexanderNenninger/sverify/issues/5207)). It concerns a node
that has a `LIMIT`, a window, a `COUNT(DISTINCT …)`, a `MIN` or a `MAX` beside such a
filter, and a node of several transforms. Without pandas installed, as after
`pip install "sverify[polars,delta]"`, it concerns every node with such a filter, and
0.11 also stored plain sums and averages of doubles as the engine rounded them.

The first refresh with 0.12 computes the node again from its source. It stores the
right rows, or raises a `PreconditionError` that counts the groups too close to the
threshold, also under `on_inferred="warn"`. The table then stays as 0.11 wrote it, so
don't rely on it. Write the aggregate to a sink of its own, which keeps the sums
exactly, and filter in the next node:

```python
sums = orders.pipe(sum_per_customer).write(DeltaSink("warehouse/sums"))
large = sums.pipe(over_threshold).write(DeltaSink("warehouse/large"))
```

A node of several transforms is refused with an `UnsupportedError` where a later one
filters, sorts, limits, groups or compares by a double that an earlier one computes and
the engine rounds. The same split into two nodes is the way out.

A node that resumes on final time buckets keeps the rows 0.11 stored in them. Its
warning at each refresh says that their sums may be rounded and that a filter on one
was not checked. To have every row computed again, write the node to a new sink.
