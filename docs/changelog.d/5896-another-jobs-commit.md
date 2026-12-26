### A failed write no longer takes another job's commit for its own

With two jobs on one sink, a job whose write failed could store a group twice at its next
batches, under a proved verdict, or stop with a `DeltaError` where the columns are `NOT NULL`
([#5896](https://github.com/AlexanderNenninger/sverify/issues/5896)). It needed the other job to
commit the same source versions first, with sums of doubles that it had added in another order.
The first job then deleted the rows that it remembered, which weren't the stored ones. Now it
goes on from the rows in the sink. 0.12.1 does this on DuckDB and Polars, with `DeltaSink`.
`refresh(audit=True)` after a restart finds such a table with an `AuditError`. If it does, write
the node to a new sink, and keep the old table until you have compared the two.
