### Resumed nodes stop or start over where their new rows can't match the stored ones

- A node that goes on after a restart on another engine is now computed again once if the two
  engines may round one of its doubles differently, as for `log10` or a division
  ([#5220](https://github.com/AlexanderNenninger/sverify/issues/5220)). In 0.13 and earlier it
  went on, and then stopped at every refresh with "changes delete rows that are not in the inputs"
  once a stored row changed. A `DeltaSink` or an `IcebergSink` stored nothing wrong. The new rows
  replace the stored ones at that first refresh, also if no source has changed. If the node can't
  be computed again, since its source has forgotten rows that the sink holds, it stops with
  `SinkKept`. A new version of the same engine changes nothing here.
- If two jobs refresh such a node on different engines, as while you move it, each now replaces
  the other's rows. A running job used to merge its next change into them. In a sink of your own that sets
  `keeps_retired = True` and can't be read back, a deleted row could stay that way.
- If a column of a node has another kind of value than its stored table, such as a text or a
  double for a stored `BIGINT`, the refresh stops before it writes, with an error that names the
  column and both types
  ([#5575](https://github.com/AlexanderNenninger/sverify/issues/5575)). A `DeltaSink` cast the
  new rows without a word: 2.5 was stored as 2 on Polars. This takes a change in sverify or in
  an engine; if you change the query, the node is computed again, as before. A column that
  holds only `NULL` goes on, now also in an `IcebergSink`.
- A warning has become an error: a sink of your own that sets `keeps_retired = True` and can't be read
  back refuses a node whose doubles may differ between two runs, such as a `SUM` of doubles
  beside a `MAX`. After a restart such a sink could hold a row twice
  ([#5222](https://github.com/AlexanderNenninger/sverify/issues/5222)).
