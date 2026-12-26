### `DeltaSink.maintain` beside a refreshing job stores no row twice

A scheduled `sink.maintain(vacuum_retention=...)` can run while another job refreshes the sink.
If that job committed between the maintenance's compaction and its vacuum, the vacuum's commit named
the sources as they were before that refresh. The next restart then applied the last changes again,
and rows were stored twice ([#5766](https://github.com/AlexanderNenninger/sverify/issues/5766)). The
compaction's own commit could do the same. DuckDB and Polars were both affected, and a job that
compacts by itself (`compact_every`) too, when a second job writes to the same sink.

The compaction and the vacuum no longer record anything. `maintain` ends with a commit of its own
that repeats the sink's last record, and only if no other writer committed since it was read.

A table with such rows keeps them, and `refresh(audit=True)` finds them. To repair it, delete the
table and refresh: the node is computed again from the rows its sources have now.
