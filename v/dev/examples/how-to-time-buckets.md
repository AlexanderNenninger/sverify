# Time buckets: bounded state

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

A node that aggregates by a time bucket keeps a row per bucket and group, so its state grows with every hour it has seen. A bound on how late rows arrive lets sverify drop the buckets no later batch can change:

``` python
from datetime import datetime, timedelta

import pyarrow as pa
import sverify as sv
from deltalake import write_deltalake
from ibis import _
from sverify.io import DeltaSink, DeltaSource

start = datetime(2026, 11, 3)
write_deltalake(
    "lake/samples",
    pa.table({
        "host": ["a", "b"] * 30,
        "ts": [start + timedelta(minutes=10 * (k // 2)) for k in range(60)],
        "cpu": list(range(60)),
    }),
    configuration={"delta.enableChangeDataFeed": "true"},
)


@sv.transform(
    requires={"samples": [
        sv.arrives_within("ts", "PT2H"),
        _.ts >= datetime(2000, 1, 1), _.ts < datetime(2100, 1, 1),
    ]}
)
def hourly(samples):
    return samples.group_by(["host", samples.ts.truncate("h").name("hour")]).aggregate(
        n=samples.count(), peak=samples.cpu.max()
    )


rollup = DeltaSource("lake/samples").pipe(hourly).write(DeltaSink("lake/hourly"))
print(rollup.refresh())  # samples until 4:50, so the hours before 2:00 are final
# hourly:
# ...
#   retention hourly.hour: 3 bucket(s) open (bound 3), 2 retired, 12 state row(s); watermark 2026-11-03 02:50:00
```

- `arrives_within("ts", "PT2H")` says every row a batch inserts has `ts` at or after the watermark. The watermark is the largest `ts` seen before the batch, minus two hours. The first refresh checks that `ts` has no NULLs. Every later batch is checked at refresh, and a late row rejects the batch with [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError), so nothing is applied.
- Retention needs a sink that keeps what the state drops. [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) does, and a custom sink that does sets `keeps_retired = True`. With a sink that may rewrite its whole table, such as [IcebergSink](../reference/io.IcebergSink.md#sverify.io.IcebergSink) or [sink_from](../reference/io.sink_from.md#sverify.io.sink_from), the node keeps every bucket and none is final: rows that the source deletes leave the sink too, however old they are. If the sink is to be the only copy of old buckets, write to a [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink). A node without a sink holds only its open buckets.
- If the source table is dropped and created again, the watermark starts anew from the new table's rows, in a running job as after a restart, and the report says so. None of the rows it reads first is late. A sink with final buckets of the old table keeps them, and the refresh stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept). A table that is overwritten or restored stays the same table and keeps its watermark.
- Where a vacuum removed the source files that a running job read last, the table's change feed tells an old row from a late one. If the feed can't, the Delta log may still show that rows were only added, and none before the watermark. If the log shows that, the refresh trusts its file statistics and goes on. If it doesn't, a row before the watermark rejects the batch. Keep the source's old files longer than the longest gap between refreshes. A refresh that stopped before it wrote its sinks doesn't end a gap.
- A bucket that ends at or before the watermark is final. A Lean theorem proves that no admissible batch changes a final bucket, for every measure. So the final buckets kept in the sink and the open ones in the state add up to a full recompute (see [the proved theorems](../design/proved-theorems.md)). For a delete, a bucket is final once every sink has committed a state that says so. If a refresh stops before that, the buckets it would have closed stay open, and a row that leaves the source leaves them too.
- A delete before the watermark is an expiry when its row is in a final bucket of the node's view. Each node decides for its own view: in a refresh of several nodes (`sv.group`), a 15-minute node can keep a delete as an expiry while an hourly node rejects the batch, because the row's hour is still open. An expiry is the source's own retention (a Delta `VACUUM` of old partitions). The views and their sinks keep those buckets as they were, and the report counts the expired rows. The final buckets in the sink and the open ones in the state are then a full recompute over every row the source received, less the deletes at or after the watermark. A Lean theorem proves it for one batch (see [the proofs](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md)). Repeating that step over a stream of batches is [trusted and tested](../design/trusted-base.md#tested). A final bucket also stays as it was if [quarantine](how-to-quarantine.md#final-time-buckets) later sets one of its rows aside or releases one. Such a row is neither expired nor late. A delete before the watermark in a bucket that is still open rejects the batch. With no view that drops buckets of `ts`, every delete is applied as it is.
- A node can stop dropping buckets, for example when you add a [max_rows](../reference/max_rows.md#sverify.max_rows) or remove its [arrives_within](../reference/arrives_within.md#sverify.arrives_within). Its sink may still have the only copy of the final buckets from before. A change of the source that would add, delete or replace a row of theirs raises a `ValueError`, and nothing is written. Once the source has deleted rows of a final bucket, a node without [arrives_within](../reference/arrives_within.md#sverify.arrives_within) can't go on in that sink: its first refresh with new rows after a restart raises the same error, also where they are all in open buckets. Put [arrives_within](../reference/arrives_within.md#sverify.arrives_within) back, or write the changed node to a new sink and keep the old one as the record. Where the sink's record can't say which buckets are final, a row that is only added passes. That is so on a sink that 0.11 wrote, and until its next write on one that 0.12 wrote for a node that filters its groups (`HAVING`).
- The buckets the sink keeps after an expiry were each final on a state of the source that met every precondition, but they need not meet a precondition about the whole table together. So a postcondition about each row of the output, such as a bound on a count or a column never NULL, holds of the sink. One about the output as a whole, such as [max_rows](../reference/max_rows.md#sverify.max_rows) or [unique](../reference/unique.md#sverify.unique), holds only where its proof needs no precondition about the whole source: [unique](../reference/unique.md#sverify.unique) on the bucket always does. Where one needs it, the node keeps every bucket, and the report says why. If you add it to a node whose sink already keeps expired buckets, it is checked on the stored rows and on each batch, as over [a source whose old rows are purged](how-to-custom-io.md#sources-whose-old-rows-are-purged). A sink that can't be read back stops the restart with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept), since nothing can check its rows. A node that reads the sink likewise proves nothing about it from a precondition about the whole source.
- After the sink has written a refresh, the node drops the final buckets from its state. At most `⌈lateness / width⌉ + 1` buckets stay open, so the state holds that many rows per group. The refresh report gives the open and retired buckets, the bound and the watermark ([RetentionReport](../reference/types.RetentionReport.md#sverify.types.RetentionReport)).
- The bucket is `ts.truncate(unit)` to a second, minute, hour or day, or `ts.bucket(...)` with a constant interval of days or less. Its column is a timestamp column of the source, under filters and projections that read only their own row. Calendar units (weeks, months), and time zones other than UTC for hours and days, keep every bucket, and the report says why.
- A restarted job resumes from the sink with every bucket, takes the watermark from the source's largest `ts`, and drops the final buckets at the end of its first refresh. The watermark never falls below the one that made the sink's last final bucket final, so deleting the source's latest rows doesn't reopen it. To resume, the source must still serve the version the sink recorded, so keep the source's own retention longer than the longest gap between refreshes. A job that can't resume, because that version is gone or the source table was created again, raises `ValueError` when the sink's record names a final bucket, and the sink keeps its rows. Computed from the source as it is now, the view would replace buckets whose rows the source may have expired. Bring back the recorded version, or write the node to a new sink and keep the old one as the record. A sink that holds buckets whose rows the source expired is never computed again, also after a change of plan or of sverify: the build raises `ValueError` and says what to do.
- If you change the bound of [arrives_within](../reference/arrives_within.md#sverify.arrives_within), a bucket that the sink's record names final stays final. A wider bound lets in late rows of the other buckets alone, and rows that the source deletes from a final one stay in the sink.
- If you change the width of the buckets, the time that the sink's record names final stays final. With narrower buckets the node goes on. If a new bucket would be final in part, such as a day of which only the first hours are final, the refresh raises a `ValueError` and writes nothing. Keep the earlier buckets, or write the node to a new sink.
- The record of a sink that sverify 0.13 or earlier wrote doesn't say where the final time ends, until the first refresh on a later release stores it. Refresh once before you change the width of the buckets or widen [arrives_within](../reference/arrives_within.md#sverify.arrives_within): otherwise a finished bucket could open again. Without [arrives_within](../reference/arrives_within.md#sverify.arrives_within), a changed query over final buckets of such a sink raises a `ValueError`. Refresh once with the unchanged query first.
- If you rename or drop the bucket column, or move [arrives_within](../reference/arrives_within.md#sverify.arrives_within) to another time column, and the sink already holds final buckets, the next refresh raises a `ValueError` and writes nothing: the record can't tell the two apart. Keep the earlier name and column, or write the node to a new sink and keep the old one as the record.
- The record of a sink that sverify 0.11 or earlier wrote names no final bucket and no count of expired rows. A node that drops its final buckets resumes on a sink that 0.11 wrote and keeps them as 0.11 computed them. They can't be computed again, and they aren't checked against the fixes since: each refresh warns of it, and the report and the sink's record say it, for as long as the sink exists. The [upgrading page](../semantics/upgrading.md) lists the fixes. The build raises the `ValueError` instead in each of these cases: 0.10.1 or earlier last wrote the sink; a fix is known to touch the node's plan, or sverify reads the query into another plan since 0.11; a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) on the source or a quarantining condition decides its rows; the source is a [from_query](../reference/io.from_query.md#sverify.io.from_query); the engine or its version changed too and the plan leaves a value open; the node dropped buckets under 0.11 and keeps every one now (its report says `retention off`). A change of the node's plan is refused too, now and later. Write the node to a new sink and keep the old one as the record.
- A restarted job whose contract changed checks the live source against its preconditions, as every start does, and checks each guarantee the sink's record lacks against the stored rows. If a stored row breaks one, the node is computed again, and its report says so. Where the sink may have the only copy of such a row, such as a final bucket an earlier contract allowed, the job stops before it writes, with the row and the guarantee in the error.

A refresh maintains the open buckets as it maintains any group: from a state per group where the aggregate has one, or by recomputing the groups that the batch touches ([what refresh maintains](how-to-nodes.md#maintaining-a-node-incrementally)). Windows over time with bounded frames, and interval joins, keep every bucket. Bounded state for them is tracked in [issue \#294](https://github.com/AlexanderNenninger/sverify/issues/294).


# Move a node to a new sink

If you write a node to a new sink, or move its table away, the node is computed from what its sources hold now. The nodes that read it are computed again too, from its new table. A node that would lose stored rows this way stops with a `ValueError` and writes nothing, where one of the stored nodes before it drops final buckets or reads a source that forgets rows, such as [from_query](../reference/io.from_query.md#sverify.io.from_query). New data that changed one of its rows stops it as well.

1.  Write each node that stops to a new sink too.
2.  Compare the new tables with the old ones.
3.  Keep the old tables as the record of the rows that only they have.

Where no node before it can have lost rows, the node is replaced, and the refresh report counts the stored rows that the result lacks. A warning says so if there are any. A table that another job writes counts as a source: its readers are replaced, with the count and the warning.


# Delete a person's rows for good

A final bucket may exist in the sink alone, so rows in it can only be deleted there. Delete them between two refreshes of one process: a job that starts on a sink that someone else changed stops, since it can't tell what changed ([\#4595](https://github.com/AlexanderNenninger/sverify/issues/4595)). This deletes host `b` of the first example up to 2:00, the end of the final buckets:

``` python
from deltalake import DeltaTable

rollup.refresh()
DeltaTable("lake/samples").delete("host = 'b' and ts < '2026-11-03 02:00:00'")
DeltaTable("lake/hourly").delete("host = 'b' and hour < '2026-11-03 02:00:00'")
rollup.refresh()  # the same node object; it warns that rows of final buckets are gone
left = DeltaTable("lake/hourly").to_pyarrow_table().to_pylist()
print(sorted(r["hour"].hour for r in left if r["host"] == "b"))
# [2, 3, 4]
```

A row at or after the watermark can be deleted from the source at any time, and the refresh takes it out of its bucket. A row before the watermark whose bucket is still open can't: the refresh raises [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) and applies nothing. Delete it once its bucket is final. Here those are the rows of host `b` from 2:00 to 2:40.

The second refresh records the new state, and later jobs resume from it. The rows don't come back, and the other rows in the final buckets stay. In a bucket that is still open, a row that you delete only in the sink does come back, so delete it from the source too. The deleted rows stay in the tables' earlier versions until a `VACUUM`.

Before it writes, the refresh warns how many rows are gone from final buckets, whoever deleted them. If that was a mistake, read the rows from the table's earlier version and write them elsewhere: the next refresh raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) if you restore the table to that version. It also does if someone added a row to a final bucket or changed one there.
