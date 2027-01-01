# Writing your own sources and sinks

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

You write a source to read any table sverify has no reader for, such as an API, a database, a log file or a folder of CSV files, and a sink to write to any target. Nodes reading your source refresh incrementally, and your sink gets each state once, with its contract, as the [Delta and Iceberg](how-to-table-formats.md) sources and sinks do.

You need sverify installed, a way to read your rows into an Arrow table or a Polars or pandas DataFrame, and [nodes](how-to-nodes.md) to read and write them.

The examples run in order, in one fresh working directory (`python/tests/test_readme.py`).


# Writing a source and a sink

Subclass [Source](../reference/io.Source.md#sverify.io.Source) and implement `read(since)`, and `restore(cursor)` to resume after a restart. Subclass [Sink](../reference/io.Sink.md#sverify.io.Sink) and implement `write(change)`, and [contract()](../reference/io.Sink.md#sverify.io.Sink.contract) to read back what it committed. This job reads an append-only log of orders, one JSON object per line, and writes the big orders to another JSON lines file:

``` python
import json
from pathlib import Path

import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import Batch, Contract, Sink, Source

LOG = Path("orders.jsonl")
LOG.write_text('{"id": 1, "amount": 30}\n{"id": 2, "amount": 5}\n', encoding="utf-8")


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


class OrderLog(Source):
    """Orders appended to a JSON lines file. The cursor is the number of lines read."""

    def __init__(self, path):
        schema = pa.schema({"id": pa.int64(), "amount": pa.int64()})
        super().__init__("orders", schema=schema, assumes="lines are only appended")
        self.path = path

    def read(self, since):
        new = lines(self.path)[since or 0 :]
        if not new:
            return None
        return Batch(table=pa.Table.from_pylist(new), cursor=(since or 0) + len(new))

    def restore(self, cursor):
        old = lines(self.path)
        if len(old) < cursor:
            return None  # the log was truncated: read it all again
        return pa.Table.from_pylist(old[:cursor], schema=self.schema())


class JsonLinesSink(Sink):
    """Each state as a JSON lines file, with its contract in a file beside it."""

    def __init__(self, path):
        super().__init__(Path(path).stem, location=str(path))
        self.path = Path(path)
        self.record = self.path.with_suffix(".contract.json")

    def contract(self, version=None):
        if not self.record.exists():
            return None
        return Contract.from_json(self.record.read_text(encoding="utf-8"))

    def write(self, change):
        rows = "".join(json.dumps(r) + "\n" for r in change.table.to_pylist())
        self.record.unlink(missing_ok=True)  # after a crash, the next refresh writes it all
        self.path.write_text(rows, encoding="utf-8")
        self.record.write_text(change.contract.to_json(), encoding="utf-8")


@sv.transform(requires={"orders": [_.amount >= 0]}, ensures=[_.amount > 10])
def big_orders(orders):
    return orders.filter(orders.amount > 10)


def job():
    return big_orders(OrderLog(LOG)).write(JsonLinesSink("big_orders.jsonl"))


node = job()
print(node.refresh().writes[0])
# big_orders from orders@v1: overwrite, 1 row(s) written, 0 deleted
with LOG.open("a", encoding="utf-8") as f:
    f.write('{"id": 3, "amount": 50}\n')
print(node.refresh())
# big_orders:
#   route on duckdb: ...
#   orders@v1→v2: 1 insert(s), 0 delete(s); Δ trusted as rows appended to orders v1→v2, assuming lines are only appended; reads orders in place at v2, its deletes found against the table it holds
#   requires orders: (_.amount >= 0) (checked on data)
#   view big_orders: orders@v2
#   wrote big_orders from orders@v2: update, 1 row(s) written, 0 deleted
```


# Reading new rows

`read(since)` returns what is new since the last read, as a [Batch](../reference/io.Batch.md#sverify.io.Batch), or None if nothing is new. Sverify calls it with `since=None` on the first read, and from then on with the `cursor` of the last batch. A cursor is any value you can read from again: a line count, the greatest timestamp read, the files read so far.

The batch's [kind](../reference/types.Issue.md#sverify.types.Issue.kind) says what its [table](../reference/Node.table.md#sverify.Node.table) holds:

- `"append"`, the default: the rows added since the last read;
- `"snapshot"`: the whole table. Sverify diffs it against the last read, so the change is exact;
- `"changes"`: rows added, with `deletes=` the rows removed, one copy each.

Each batch that changes something is a new version of the source: 1, 2 and so on. A refresh hands each node reading the source the change between the version it last saw and the latest. Pass `schema=` to `Source.__init__`: a node then proves its contract when you build it, without reading the source, and a source whose first read returns nothing still has a schema.

Sverify keeps the source's whole table, as of its latest version, in memory in the Python process. It needs that copy to diff snapshots and to check deletes ([`Source`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/_source.py)). If the table does not fit in memory, keep it in a [table format](how-to-table-formats.md) instead.


# Stating what a source assumes

An `"append"` batch rests on an assumption: rows are only ever added, after the cursor. State it as `assumes=`, and every refresh report repeats it, as the line `Δ trusted as rows appended to orders v1→v2, assuming lines are only appended` above shows. `"snapshot"` batches assume nothing, and `"changes"` batches are trusted as read.

`refresh(audit=True)` checks the assumption. It reads the whole table again with `reread(cursor)`, compares it with the state the batches built, and raises [AuditError](../reference/errors.AuditError.md#sverify.errors.AuditError) where they differ. The default [reread](../reference/io.Source.md#sverify.io.Source.reread) calls `read(None)`. Override it to read only up to the cursor, so that rows arriving during the audit are not reported. Here a copy of the log has an earlier line edited, which an append-only reader cannot see:

``` python
from sverify.errors import AuditError

copy = Path("orders-copy.jsonl")
copy.write_text(LOG.read_text(encoding="utf-8"), encoding="utf-8")
audited = big_orders(OrderLog(copy))
audited.refresh()
copy.write_text(copy.read_text(encoding="utf-8").replace('"amount": 5}', '"amount": 15}'), encoding="utf-8")
with copy.open("a", encoding="utf-8") as f:
    f.write('{"id": 4, "amount": 70}\n')
try:
    audited.refresh(audit=True)
except AuditError as e:
    print(e)
# orders@v1→v2: the batches of source 'orders' do not match its table read again in full, so its assumption broke: lines are only appended; nothing was applied. ...
```

Nothing was applied, so the node and its sinks keep the last state that passed.

An audited restart checks the stored rows too. A source that implements [restore](../reference/io.Source.md#sverify.io.Source.restore) reads its table again as of the recorded cursor, so a row that arrived at or below the cursor while the job was down is in the restored table and not in the sink. With a sink that sets [writes_atomically](../reference/io.Sink.md#sverify.io.Sink.writes_atomically) and implements [source()](../reference/io.Sink.md#sverify.io.Sink.source), the first `refresh(audit=True)` after a restart compares the rows the sink stored with the recomputation on the restored table, before any batch, and raises [AuditError](../reference/errors.AuditError.md#sverify.errors.AuditError) naming the source and its [assumes](../reference/types.Reading.md#sverify.types.Reading.assumes) where they differ. Nothing is written. A late row passes if the stored rows would be the same with it, such as one the node filters out. The stored rows are then right, though the assumption broke, and nothing records what the earlier process read. A sink that lacks either one, such as `JsonLinesSink` above, has no stored rows to compare, so an edited output file is not found. Start the node on a new sink to read the sources again. The comparison covers the buckets a node with [retention](how-to-time-buckets.md) still maintains: a row missing from a final bucket is not found, and the refresh report says which it left out (`audit: matches recomputation; final buckets through 2026-11-03T01:00:00 not compared`). To check those, write the node to a new sink and compare the two tables. The comparison costs one recomputation, once per process and node. An unaudited restart resumes as before.

A source with no metadata, such as this one, has its preconditions checked on the rows of every batch (`checked on data` in the report).


# Choosing a helper

Four functions build a source or a sink from a plain function or a directory, for the common cases:

- `from_query(fn, cursor_on="ts", name=...)`: `fn(since)` returns the rows whose `cursor_on` column is greater than `since`, and the next read starts from the greatest value it returned. It assumes rows arrive in order of that column, and the report says so;
- `from_frame(fn, name=...)`: [fn()](../reference/sql.Dialect.md#sverify.sql.Dialect.fn) returns the whole table on every refresh, which sverify diffs, so nothing is assumed;
- `from_files(path, format="parquet", name=...)`: the files new in a directory since the last refresh, appended. The path may be local, relative to the directory the source is built in, or a URI such as `s3://bucket/drop`;
- `sink_from(fn, name=...)`: hands the node's whole table to [fn](../reference/sql.Dialect.md#sverify.sql.Dialect.fn) whenever it changes.

``` python
import pyarrow.compute as pc
import pyarrow.parquet as pq
from sverify.io import from_files, from_query, sink_from

payments = pa.table({"id": [1, 2], "ts": [10, 20], "amount": [30, 5]})


def new_payments(since):
    return payments if since is None else payments.filter(pc.greater(payments["ts"], since))


@sv.transform()
def big(payments):
    return payments.filter(payments.amount > 10)


saved = []
paid = big(from_query(new_payments, cursor_on="ts", name="payments")).write(
    sink_from(saved.append, name="big_payments")
)
paid.refresh()
print(saved[-1].to_pylist())
# [{'id': 1, 'ts': 10, 'amount': 30}]

Path("drop").mkdir()
pq.write_table(payments, "drop/part-0.parquet")
dropped = big(from_files("drop", name="payments"))
dropped.refresh()
print(dropped.to_arrow().to_pylist())
# [{'id': 1, 'ts': 10, 'amount': 30}]
```

[from_query](../reference/io.from_query.md#sverify.io.from_query) and [from_files](../reference/io.from_files.md#sverify.io.from_files) implement [restore](../reference/io.Source.md#sverify.io.Source.restore), so they resume after a restart ([Resuming after a restart](#resuming-after-a-restart)). [from_frame](../reference/io.from_frame.md#sverify.io.from_frame) and [sink_from](../reference/io.sink_from.md#sverify.io.sink_from) don't need to: [from_frame](../reference/io.from_frame.md#sverify.io.from_frame) reads the whole table anyway, and [sink_from](../reference/io.sink_from.md#sverify.io.sink_from) writes the whole table.


# Writing each state exactly once

Every refresh that changes a node hands its sink a [SinkChange](../reference/io.SinkChange.md#sverify.io.SinkChange):

- [inserts](../reference/io.SinkChange.md#sverify.io.SinkChange.inserts) and [deletes](../reference/io.SinkChange.md#sverify.io.SinkChange.deletes): the rows added and removed since the state the sink wrote last;
- [table](../reference/Node.table.md#sverify.Node.table): the node's whole state;
- [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace): True when the sink's contents must be replaced by [table](../reference/Node.table.md#sverify.Node.table): on the first write, and over contents this process or this plan did not write. Then [inserts](../reference/io.SinkChange.md#sverify.io.SinkChange.inserts) is [table](../reference/Node.table.md#sverify.Node.table), and [deletes](../reference/io.SinkChange.md#sverify.io.SinkChange.deletes) is empty;
- [schema](../reference/Node.schema.md#sverify.Node.schema): the node's columns, NOT NULL where the node proves it, with the integer and float types in `report.output`;
- [contract](../reference/io.Sink.md#sverify.io.Sink.contract): what to record with the write: the node, the plan, the source versions and cursors, and what the node proved about every row.

A sink that can apply a change writes [inserts](../reference/io.SinkChange.md#sverify.io.SinkChange.inserts) and [deletes](../reference/io.SinkChange.md#sverify.io.SinkChange.deletes) unless [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) is set. The example's sink writes [table](../reference/Node.table.md#sverify.Node.table) every time, which costs the whole table per write. [write](../reference/Node.write.md#sverify.Node.write) may return a [SinkWrite](../reference/io.SinkWrite.md#sverify.io.SinkWrite) to report its own mode and version. None reports `"overwrite"` or `"update"`.

[contract()](../reference/io.Sink.md#sverify.io.Sink.contract) makes the writes exactly once. Each contract has an [epoch](../reference/io.Contract.md#sverify.io.Contract.epoch) that grows with every state. Before a write, sverify reads [contract()](../reference/io.Sink.md#sverify.io.Sink.contract) and skips a state whose epoch the sink already committed, which the report shows as `already committed`. If another plan committed that epoch, or the state was computed from other tables, sverify writes the whole table instead.

The default [contract()](../reference/io.Sink.md#sverify.io.Sink.contract) remembers what this process wrote, so a restarted job would write again. Read the contract back from the sink, as `JsonLinesSink` does, to hold across restarts.

If two processes may refresh one sink, make [write](../reference/Node.write.md#sverify.Node.write) fail for the one that commits second: raise [sverify.errors.ConcurrentWriteError](../reference/errors.ConcurrentWriteError.md#sverify.errors.ConcurrentWriteError) when the sink no longer holds what [contract()](../reference/io.Sink.md#sverify.io.Sink.contract) returned. Sverify calls [contract()](../reference/io.Sink.md#sverify.io.Sink.contract) before it reads the sources and again before the write, and raises the error itself if another plan has committed in between. If the sink then holds the state this refresh was writing, the refresh reports it as already committed. Otherwise the refresh reads the sink and the sources again and tries a second time. If that write fails too, or the sink holds another plan's state, the error reaches the caller.


## Keeping retired rows

A node with a time bucket can drop final buckets from its state ([Time buckets](how-to-time-buckets.md)). It does so only when every sink keeps those rows after the node drops them: a sink that writes each change and the whole table only on [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace). Such a sink sets the class attribute `keeps_retired = True`. `JsonLinesSink` writes [table](../reference/Node.table.md#sverify.Node.table) every time, so it would lose the retired rows and keeps the default, False.

If a restarted job can't read the sink's rows back ([Resuming after a restart](#resuming-after-a-restart)), it computes the node again and replaces the whole table. It raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) instead if the contract says that the sources have expired rows of final buckets, since the sink then has the only copy. A running job does the same after a refresh that a fault stopped part-way. If no source has a new version since the sink's last commit, restart the job, and the node goes on from there. A vacuum or a compaction makes a new version too. If a source has one, write the node to a new sink. Rows of final buckets that expire after the sink's last commit aren't in the contract: they are lost from the sink then, and the refresh warns. A node that reads the stored one gets its rows from the running job. After a restart its refresh raises an error if the job doesn't have every final bucket, and writes nothing. To let a restarted job go on from the sink, implement [source()](../reference/io.Sink.md#sverify.io.Sink.source) and set `writes_atomically = True`.

Without them, such a sink refuses a node whose doubles may differ between two runs, such as a `SUM` of doubles beside a `MAX`: a restarted job couldn't tell which value the sink holds, and would leave the row in it twice.


# Resuming after a restart

A sink records each source's version and cursor in its contract. A restarted job builds the same nodes again. For each source that implements `restore(cursor)`, sverify asks it for the whole table as of the recorded cursor, and the next read starts there with `read(cursor)`:

``` python
restarted = job()
print(restarted.refresh().writes[0])
# big_orders from orders@v2: already committed
```

The restarted job computed the node from the restored table, at the version the sink recorded, and wrote nothing: the sink already held that state. [restore](../reference/io.Source.md#sverify.io.Source.restore) returns None when the cursor's rows are gone, such as a truncated log. Then the job reads the whole table with `read(None)` and recomputes. The sink stores the cursor as plain text, readable by everyone who reads the table: never make a cursor a credential, a signed URL or a token. A cursor needs a JSON form; datetimes, dates, decimals, bytes and tuples are tagged and come back as they were.


## Two jobs on one sink

Two jobs that read the same source each number their own reads, so version 2 of one can hold other rows than version 2 of the other. The cursor tells them apart. If a job finds that another one wrote its sink from a different read, it starts over from the sink, as after a restart, and reads on from the recorded cursor. The refresh report says so (`started over, as another job wrote a sink of its source`). No row that either job read is lost.

Sverify records the cursor as JSON: a number that is finite, a text, a boolean, a date or time, a decimal, bytes, or a list, tuple or dict of these. For any other cursor, such as a duration, it compares the table's contents instead, which reads the whole table at each write.

If the other job writes while a refresh is running, the refresh writes nothing, reads the sink and the sources again and tries once more. If the other job writes again in that time, the refresh raises [ConcurrentWriteError](../reference/errors.ConcurrentWriteError.md#sverify.errors.ConcurrentWriteError); refresh again. The same happens where a table that this job read was dropped and created again, and another job may have written the new table's rows: before it replaces rows of another table, a job reads the source's id again. A sink of your own that keeps retired rows (`keeps_retired = True`) and can't be read back takes one job only, unless everything its node reads can be read again in full: a second job gets the same error at every refresh.

A recompute reads only what the sources still return. Where a [from_query](../reference/io.from_query.md#sverify.io.from_query) query or a source of your own may have dropped rows since, sverify first compares: if the sink holds a row that the result lacks, the refresh raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) and writes nothing, whether you changed the node, sverify did, or another tool changed the table ([\#5793](https://github.com/AlexanderNenninger/sverify/issues/5793)).

A source without [restore](../reference/io.Source.md#sverify.io.Source.restore) has its sink record a digest of its contents instead. If the restarted job's first read has the recorded digest, it resumes there and writes nothing. Otherwise its nodes are recomputed and written once more in full.

Either way, a restarted job computes the node again from its sources: the sink's [contract()](../reference/io.Sink.md#sverify.io.Sink.contract) only decides whether a write is skipped. After a skipped write the job doesn't know which rows the sink holds, since another job may have written them, so its next write sets [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace), unless the sink keeps retired rows. To resume from the rows the sink holds instead, as [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) and [IcebergSink](../reference/io.IcebergSink.md#sverify.io.IcebergSink) do, implement [source()](../reference/io.Sink.md#sverify.io.Sink.source) to read them and set `writes_atomically = True` on the class. That promises two things: every write commits its rows and its contract together, and nothing else writes the table. Sverify reads the contract before and after the rows and resumes only when the two agree, but it can't check the promises themselves. If either is false, the node's state is wrong and no error says so.


## Sources whose old rows are purged

A query over a table whose owner deletes old rows no longer returns every row that the sink was computed from. An aggregate, a window or a join over it is right after a restart only where each group, partition or key that can still change keeps all its rows in the source. A window with a bounded frame needs only the rows in the frames of the new ones. Rows that nothing changes any more stay in the sink as they are, so daily totals over a query of the last 30 days go on at each start.

After a restart, sverify has the rows that the source returns and the rows in the sink, and nothing else. That has two effects:

- A precondition about the source as a whole, a key or a row limit such as `sv.max_rows`, holds of the rows it is checked on. An `ensures` that was proved from it is no longer proved for the stored rows and the new ones together, so each batch is checked for it. One that would break it raises [PostconditionError](../reference/errors.PostconditionError.md#sverify.errors.PostconditionError) and writes nothing. The report's [started](../reference/types.StageRefresh.md#sverify.types.StageRefresh.started) names such an `ensures` and the precondition. A node that reads this node's sink gets the same: a key or a row limit that it requires of the stored table is checked on that table's rows, at the restart and with each batch.
- A step that needs rows which are in neither can't go on for them, so the stored rows are compared before they are replaced, as described below.

A required key, `sv.unique` or `sv.key`, is checked after a restart against the rows that the source still returns and, where the node passes the key's columns on, against the rows it stored. A new row with a stored key raises or holds the batch. With `on_violation="quarantine"` the new row is set aside, and the stored one stays. If the node drops or aggregates the key's columns, or its filter left the purged row out, nothing stored shows the key, so a new row with the same key passes. A key with a NULL also passes this way in a node with a join or an aggregate.

A left or outer join, a top-N, an `INTERSECT`, an `EXCEPT` and, in SQL, an `IN` or `EXISTS` with a subquery are computed again as a whole. An Ibis semi or anti join without its key among the node's columns is compared as a whole. They need every row that their stored rows came from, so they stop at any purge, and a query over a rolling window doesn't work for them.

The first refresh after a restart that brings new rows compares the stored rows with what the view gives on the restored table. If the new rows would replace a stored row that the view no longer gives, the refresh raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) and writes nothing; its [rows](../reference/io.Fact.md#sverify.io.Fact.rows) has some of them. Have the source return every row of a group that can still change, or declare [`arrives_within`](how-to-time-buckets.md) on it if only recent time buckets change. A total over all time needs all its rows, so its only other way on is a new sink, computed from what is left.

A job's nodes may be refreshed apart, one by one or some of them. After a restart, the source goes back to what the first of them had read, and the record of another node may be of a later read. That node then goes on from its own record: sverify calls [restore](../reference/io.Source.md#sverify.io.Source.restore) once more, with that node's cursor, and gives it the difference to what the job has read. The report says that it resumed and caught up from its own record. This first refresh holds two copies of the source's table in the process. Refreshing the nodes together, with `sv.group`, avoids it.

A node can't catch up where a row that the job had read has left the source before the node's turn, or where a new row changes a group that lost rows. The refresh then compares all its stored rows with what the view gives on the source up to the recorded cursor, and raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) if a row is missing there. Give that node a source object of its own, and it reads on from its own record.

The same comparison runs where another tool changed the rows of the sink's table after sverify's last commit. In that case write the node to a new sink, since a source object of its own doesn't bring the old record back.

Sometimes that comparison can't be made: [restore](../reference/io.Source.md#sverify.io.Source.restore) no longer has the recorded cursor, the recorded version of a table beside the source was vacuumed, or that table was dropped and created again. The stored rows are then compared with the node's new result, and the refresh raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) if one is missing, whichever of these it was. New data can also change a group, and an update can change a row of that table, so this can stop a refresh that would have lost nothing. To avoid that after a vacuum, keep the table's old versions for longer than the job ever goes without a refresh.

A change of the node itself follows the same rule, whether you change its query, its conditions, its [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics) or the rows of a [StaticSource](../reference/io.StaticSource.md#sverify.io.StaticSource) or [from_frame](../reference/io.from_frame.md#sverify.io.from_frame) table beside the source. The node is computed again if every stored row is in the new result. If one is missing, sverify can't tell whether the source lost it or your change leaves it out, so the refresh raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept). A changed measure or a new column therefore always stops. Write the changed node to a new sink. To keep the same place, move the old table away and refresh again.

A sink of your own that can't be read back is written again from what its sources return now, after each restart that brings new rows. Beside a source that purges rows it holds only what is left, and a warning says so at each restart.

The comparison doesn't see each purge:

- A purged row and a new one can cancel out in a count or a sum. A group of 5 rows that lost one and gained one counts 5 again, and the sink keeps 5 where it should hold 6.
- An average, a median or a statistical aggregate can stay the same without some of its rows: 2, 4 and 6 average 4, and so does 4 alone. The next average is then wrong.
- A filter over groups, `HAVING` in SQL, stores no row for a group that it leaves out, so nothing stored shows that such a group lost rows. With `HAVING COUNT(*) > 2`, a group whose only row is purged and that then gains three rows is stored with a count of 3, where 4 is right.
- In a source of your own that sends deletes, one of two rows with the same value may have been purged. If the other one is deleted, a distinct count or a `DISTINCT` drops the value, although the purged row had it too. A window that keeps the latest row of each key can lose one in the same way.
- A purged row that had no match in a join, or a value that `EXCEPT` left out, has no row in the sink. If its match arrives later, the join misses it, and an anti join keeps a row that it should leave out.
- An aggregate over a join is compared by its groups. A new row whose partner was purged is in no group.
- An inner join whose key isn't among the node's columns, or a join that another step reads, can't be compared by key. The refresh goes on, and the report says that stored rows differ.
- Where the plan leaves a value open, such as a tie, nothing is compared, and the report says so.
- An engine adds doubles in an order of its own, so a sum, a mean or a statistic that sverify doesn't keep exactly can come out with other last digits. That is so beside a `min` or `max`, and in a window. Such a value counts as unchanged if it differs by less than a billionth, or by less than about 10⁻¹² of the largest double that the column is computed from. A purge that moves it by less isn't seen.

That last threshold can also be too narrow, so that a refresh stops though no row is missing: where positive and negative doubles nearly cancel in a large group, where the doubles added up are computed from larger ones, and where several rows of the node have the same values in all other columns. The message then shows the two values, or the rows. `refresh(audit=True)` compares in the same way.


## Files that were read and removed

Once every node that reads the directory has stored a file, you can delete it, or archive it outside the directory. Don't rename it, merge it with others or move it inside the directory: sverify takes the file for a new one and stores its rows a second time. Subfolders are read too, so a file that went to one, such as `archive/`, raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept).

After a file is gone, the nodes keep what was computed from it, also after a restart, and the refresh report counts such files. A file that comes back under its name isn't read twice. If other files are new at the same time, the report also says that they may be the same files, moved.

If you move the whole directory, a restart raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept): every file would count as new. Give the source the old directory, or write to a new sink.

Sverify can go on without the file, but it can't build a node again:

- New rows for a group that has rows of a removed file raise [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept).
- New rows that may belong to a removed file's rows raise it too, where the stored rows can't show it: rows of one side of a join while a file of the other side is gone, rows that reach a filter over groups or over a window, and rows for a stored group whose columns don't carry it on, such as an average, a median, or a ratio without its two parts.
- A restart that has to compare or compute a node at its own record raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) if stored rows came from a removed file.
- If several nodes share the source and a file goes before each of them has read it, a restart raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) for a node that would miss it, or read it twice once it's back.
- `refresh(audit=True)` reads the files again, so it raises [AuditError](../reference/errors.AuditError.md#sverify.errors.AuditError) once one of them is gone.

So a node can run over archived files if its stored rows have all it needs from them: a projection, a filter, a total, a count, a minimum or maximum, or an average of groups that are finished. A join with a side that still grows, a filter over groups, the latest row of each key ([\#5372](https://github.com/AlexanderNenninger/sverify/issues/5372)), and an average of groups that still change need the files they read. This is stricter than for [purged queries](#sources-whose-old-rows-are-purged), because a source of files knows which files are gone and a query source doesn't know which rows are.

Each stop writes nothing and names the files. Put them back and run the job again. To have the rows of a removed file leave the table, write the node to a new sink, or move the old table away.


# Passing credentials

Name the secrets a source or sink uses, and read their values where you open the connection. Reports, contracts and logs then show the names only. The helpers, [Source](../reference/io.Source.md#sverify.io.Source) and [Sink](../reference/io.Sink.md#sverify.io.Sink) take `credentials=`. Read the value inside the function with `Secret(name).value()`:

``` python
from sverify.io import Secret, Storage


def from_db(since):
    # Connect here with Secret("payments-db").value().
    return new_payments(since)


secured = big(from_query(from_db, cursor_on="ts", name="payments", credentials="payments-db")).write(
    sink_from(saved.append, name="big_payments", credentials="warehouse")
)
for use in secured.credentials():
    print(use)
# reads payments with payments-db
# writes big_payments (big_payments) with warehouse
```

A source or sink that reaches an object store passes a [Storage](../reference/io.Storage.md#sverify.io.Storage) as `credentials=`, and calls its [options()](../reference/io.Storage.md#sverify.io.Storage.options) when it opens a table. [Storage](../reference/io.Storage.md#sverify.io.Storage) resolves the secrets by name each time. `node.credentials()` lists what each source and sink declares, with the scope its `reads=` and `writes=` give; sverify doesn't see what your code opens:

``` python
class ObjectStoreSink(Sink):
    def __init__(self, uri):
        self.lake = Storage(credentials="lake")
        super().__init__("exports", location=uri, credentials=self.lake)

    def write(self, change):
        options = self.lake.options()  # resolved now, never stored
        ...


stored = big(from_query(new_payments, cursor_on="ts", name="payments")).write(
    ObjectStoreSink("s3://lake/exports")
)
for use in stored.credentials():
    print(use)
# writes exports (s3://lake/exports) with lake
```

[Credentials](how-to-credentials.md) has the secret references sverify resolves, and how to declare what a credential may read and write.


# Fixing common errors

- [AuditError](../reference/errors.AuditError.md#sverify.errors.AuditError) from `refresh(audit=True)`: the table no longer matches what the batches built, so the source's [assumes](../reference/types.Reading.md#sverify.types.Reading.assumes) broke. Nothing was applied. Read the source again from scratch, or change it to return `"snapshot"` batches, which assume nothing.
- [AuditError](../reference/errors.AuditError.md#sverify.errors.AuditError) from the first `refresh(audit=True)` after a restart: the rows the sink stored differ from the recomputation on the restored table, so the source's [assumes](../reference/types.Reading.md#sverify.types.Reading.assumes) broke below the cursor, or the sink was changed outside sverify. Nothing was written. Start the node on a new sink.
- A state written again after every restart: the sink keeps the default [contract()](../reference/io.Sink.md#sverify.io.Sink.contract), which lasts only as long as the process. Read the contract back from the sink.
- A restarted job that recomputes from the whole table: the source has no [restore](../reference/io.Source.md#sverify.io.Source.restore), or [restore](../reference/io.Source.md#sverify.io.Source.restore) returned None for the recorded cursor.
- [ConcurrentWriteError](../reference/errors.ConcurrentWriteError.md#sverify.errors.ConcurrentWriteError): another process committed to the sink first, at both tries of the refresh, or with another plan. The nodes refreshed before that are written, and no other. Refresh again. If the message says that [refresh()](../reference/Node.refresh.md#sverify.Node.refresh) was called inside another refresh, your source's function refreshes a node that another thread is refreshing: refresh that node before or after the outer one.
- A node that reads the source when you build it: pass `schema=` to the source.


# Next

The tour's [notebook 5](https://github.com/AlexanderNenninger/sverify/blob/main/docs/notebooks/05_pipelines_and_engines.py) builds a pipeline from sources and sinks of your own. A table format with metadata and a change feed implements the full [sverify.io.VersionedSource](../reference/io.VersionedSource.md#sverify.io.VersionedSource) protocol instead, as [`DeltaSource`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/delta.py) does.
