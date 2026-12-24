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
- A bucket that ends at or before the watermark is final. A Lean theorem proves that no admissible batch changes a final bucket, for every measure. So the final buckets kept in the sink and the open ones in the state add up to a full recompute (see [the proved theorems](../design/proved-theorems.md)).
- A delete before the watermark is an expiry when its row is in a final bucket of the node's view. Each node decides for its own view: in a refresh of several nodes (`sv.group`), a 15-minute node can keep a delete as an expiry while an hourly node rejects the batch, because the row's hour is still open. An expiry is the source's own retention (a [FlightSource](../reference/io.FlightSource.md#sverify.io.FlightSource) floor, a Delta `VACUUM` of old partitions). The views and their sinks keep those buckets as they were, and the report counts the expired rows. The final buckets in the sink and the open ones in the state are then a full recompute over every row the source received, less the deletes at or after the watermark. A Lean theorem proves it (see [the proved theorems](../design/proved-theorems.md)). A delete before the watermark in a bucket that is still open rejects the batch. With no view that drops buckets of `ts`, every delete is applied as it is.
- A node can stop dropping buckets, for example when you add a [max_rows](../reference/max_rows.md#sverify.max_rows) or remove its [arrives_within](../reference/arrives_within.md#sverify.arrives_within). Its sink may still have the only copy of the final buckets from before. A change of the source that would delete or replace one of their rows raises a `ValueError`, and nothing is written. Go back to the node that drops buckets, or write the changed node to a new sink and keep the old one as the record.
- The buckets the sink keeps after an expiry were each final on a state of the source that met every precondition, but they need not meet a precondition about the whole table together. So a postcondition about each row of the output, such as a bound on a count or a column never NULL, holds of the sink. One about the output as a whole, such as [max_rows](../reference/max_rows.md#sverify.max_rows) or [unique](../reference/unique.md#sverify.unique), holds only where its proof needs no precondition about the whole source: [unique](../reference/unique.md#sverify.unique) on the bucket always does. Where one needs it, the node keeps every bucket, and the report says why. A node that reads the sink likewise proves nothing about it from a precondition about the whole source.
- After the sink has written a refresh, the node drops the final buckets from its state. At most `⌈lateness / width⌉ + 1` buckets stay open, so the state holds that many rows per group. The refresh report gives the open and retired buckets, the bound and the watermark ([RetentionReport](../reference/types.RetentionReport.md#sverify.types.RetentionReport)).
- The bucket is `ts.truncate(unit)` to a second, minute, hour or day, or `ts.bucket(...)` with a constant interval of days or less. Its column is a timestamp column of the source, under filters and projections that read only their own row. Calendar units (weeks, months), and time zones other than UTC for hours and days, keep every bucket, and the report says why.
- Retention needs a sink that keeps what the state drops. [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) does, and a custom sink that does sets `keeps_retired = True`. With a sink that may rewrite its whole table, such as [sink_from](../reference/io.sink_from.md#sverify.io.sink_from), the node keeps every bucket. A node without a sink holds only its open buckets.
- A restarted job resumes from the sink with every bucket, takes the watermark from the source's largest `ts`, and drops the final buckets at the end of its first refresh. The watermark never falls below the one that made the sink's last final bucket final, so deleting the source's latest rows doesn't reopen it. To resume, the source must still serve the version the sink recorded, so keep the source's own retention longer than the longest gap between refreshes. A job that can't resume, because that version is gone or the source table was created again, raises `ValueError` when the sink's record names a final bucket, and the sink keeps its rows. Computed from the source as it is now, the view would replace buckets whose rows the source may have expired. Bring back the recorded version, or write the node to a new sink and keep the old one as the record. A sink that holds buckets whose rows the source expired is never computed again, also after a change of plan or of sverify: the build raises `ValueError` and says what to do.
- The record of a sink that sverify 0.11 or earlier wrote names no final bucket and no count of expired rows. A node that drops its final buckets resumes on a sink that 0.11 wrote and keeps them as 0.11 computed them. They can't be computed again, and they aren't checked against the fixes since: each refresh warns of it, and the report and the sink's record say it, for the life of the sink. The [upgrading page](../semantics/upgrading.md) lists the fixes. The build raises the `ValueError` instead where 0.10.1 or earlier last wrote the sink, where a fix is known to touch the node's plan or sverify reads the query into another plan since 0.11, where a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) on the source or a quarantining condition decides its rows, where the source is a [from_query](../reference/io.from_query.md#sverify.io.from_query), where the engine or its version changed too and the plan leaves a value open, and where the node dropped buckets under 0.11 and keeps every one now (its report says `retention off`). A change of the node's plan is refused too, now and later. The way out is a new sink, with the old one kept as the record.
- A restarted job whose contract changed checks the live source against its preconditions, as every start does, and checks each guarantee the sink's record lacks against the stored rows. A stored row that breaks one, such as a final bucket an earlier contract allowed, stops the job before it writes, with the row and the guarantee in the error.

The refresh still recomputes the aggregate from the source, and keeps the buckets after the last one retired. Windows over time with bounded frames, and interval joins, keep every bucket. Bounded state for them is tracked in [issue \#294](https://github.com/AlexanderNenninger/sverify/issues/294).
