# Delta Lake and Iceberg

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

The examples run in order (`python/tests/test_readme.py`), from this setup:

``` python
import ibis
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import Changes, StaticSource

orders = StaticSource(
    pa.table({"id": [1, 2], "customer": ["ada", "bob"], "amount": [30, 5]}), name="orders"
)
orders.apply(Changes(inserts=[(3, "cy", 50)], deletes=[(1, "ada", 30)]))  # now orders holds bob and cy
from sverify.io import DeltaSink, DeltaSource
```


# Setting up a complete job

The sections below build on this job, the first notebook of the [tour](https://github.com/AlexanderNenninger/sverify/blob/main/README.md#the-tour) in outline. It has a Delta table of card payments, a contract that finds double charges, a sink, and a refresh from the Change Data Feed.

``` python
import datetime as dt
from pathlib import Path
from tempfile import mkdtemp

import pyarrow as pa
from deltalake import DeltaTable, write_deltalake
from sverify.engines import ENGINES
from sverify.io import DeltaSink, DeltaSource

lake = Path(mkdtemp())
TXN = pa.schema([
    pa.field("txn_id", pa.int64(), nullable=False),
    pa.field("card_id", pa.int64(), nullable=False),
    pa.field("merchant", pa.string()),
    pa.field("amount_cents", pa.int64(), nullable=False),
    pa.field("ts", pa.timestamp("us"), nullable=False),
])

def txns(*rows):
    return pa.Table.from_pylist([dict(zip(TXN.names, r)) for r in rows], schema=TXN)

def at(minute):
    return dt.datetime(2026, 3, 2, 9, minute)

write_deltalake(lake / "transactions",
                txns((1, 10, "coffee", 450, at(0)), (2, 10, "coffee", 450, at(2)),
                     (3, 11, "books", 2599, at(10))),
                configuration={"delta.enableChangeDataFeed": "true"})
DeltaTable(lake / "transactions").alter.add_constraint({"non_negative": "amount_cents >= 0"})

@sv.transform(
    requires={"transactions": [sv.unique("txn_id"), _.amount_cents >= 0,
                               _.ts < dt.datetime(2100, 1, 1)]},
    ensures=[sv.unique("first_txn", "duplicate_txn"), _.first_txn != _.duplicate_txn,
             _.merchant.notnull(), _.amount_cents >= 0],
)
def duplicate_payments(transactions):
    a, b = transactions, transactions.view()
    return a.join(
        b,
        (a.card_id == b.card_id) & (a.merchant == b.merchant)
        & (a.amount_cents == b.amount_cents) & (a.txn_id != b.txn_id)
        & (b.ts >= a.ts) & ((b.ts > a.ts) | (a.txn_id < b.txn_id))
        & (b.ts <= a.ts + ibis.interval(minutes=5)),
    ).select(first_txn=a.txn_id, duplicate_txn=b.txn_id, merchant=a.merchant,
             amount_cents=a.amount_cents)

transactions = DeltaSource(str(lake / "transactions"))
dups = transactions.pipe(duplicate_payments)  # proves the contract
sink = DeltaSink(str(lake / "duplicate_payments"))
stored = dups.write(sink)  # NOT NULL and CHECK constraints from `ensures`, the contract in the commit
first = stored.refresh()   # checks the preconditions, computes, writes
for p in first["duplicate_payments"].preconditions:
    print(p)
# transactions: unique(txn_id) (checked on data)
# transactions: (_.amount_cents >= 0) (Delta constraint, trusted)
# transactions: (_.ts < datetime(2100, 1, 1)) (file stats @v1, trusted)

# A late duplicate of transaction 3 arrives, and transaction 2 is reversed.
t = DeltaTable(lake / "transactions")
write_deltalake(t, txns((4, 11, "books", 2599, at(13))), mode="append")
t.delete("txn_id = 2")
print(stored.refresh())  # the Change Data Feed v1→v3, the proved delta plans, one MERGE commit
# duplicate_payments:
#   transactions@v1→v3: 1 insert(s), 1 delete(s); Δ trusted as coming from Delta CDF v1→v3; transactions read as its v3 files; deletes valid by the change log of transactions, v1→v3
# ...
#   wrote duplicate_payments from transactions@v3: merge v3, 1 row(s) written, 1 deleted
assert stored.to_arrow().to_pylist() == [
    {"first_txn": 3, "duplicate_txn": 4, "merchant": "books", "amount_cents": 2599}]

for engine in ENGINES:  # the same rows on DuckDB and Polars
    again = duplicate_payments(transactions)
    again.refresh(engine=engine)
    assert again.to_arrow().to_pylist() == stored.to_arrow().to_pylist()
```


# Using Delta Lake and Iceberg tables

`sverify.io` reads and writes Delta Lake (delta-rs) and Iceberg (pyiceberg) tables. It uses a table format in four ways: as a change source, as a source of preconditions, to skip files with a proof, and as a sink that stores the contract.


## Reading a table as a change source

A transform reads `DeltaSource(uri)` or `IcebergSource(catalog, identifier)` directly. The first [refresh()](../reference/Node.refresh.md#sverify.Node.refresh) loads a snapshot and records its version. Each later refresh reads the changes from that version to the latest, applies them, and records the new version. For Delta the changes come from the Change Data Feed, and for Iceberg from the files that appends added. A refresh brings each node up to date upstream first, and each stored node commits its sink before the next node runs. A refresh that fails before its write commits nothing. One that fails after the sink committed (a version read that raised) leaves the commit in place, and the next refresh finds it and continues from it, so a retry never applies a batch twice; the error is not proof that the sink is unchanged. A failure in a later node leaves the earlier nodes' commits in place ([`Node.refresh`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/nodes.py)).

Where the history is gone, the report says so. For Iceberg (row-level deletes, overwrites) sverify diffs the data files that changed. For Delta (CDF off, files vacuumed) it reads the whole snapshot at the new version, so that refresh costs a full read. It diffs the snapshot against the stored state, and recomputes the nodes that read the table when the difference is not empty. Where the old files are vacuumed and the pipeline held the table as files, there is nothing to compare with, and the nodes are always recomputed (#4294). A node that also reads a source whose old rows can go, such as [from_query](../reference/io.from_query.md#sverify.io.from_query), then stops if a stored row isn't in the new result ([what a source forgets](how-to-custom-io.md#sources-whose-old-rows-are-purged)). `refresh(audit=True)` also compares the batch with the new snapshot and each node with a recompute, each before its own commit ([AuditError](../reference/errors.AuditError.md#sverify.errors.AuditError)). Where sverify keeps a source's rows itself, as for a source of your own, it keeps only the columns that the node and its preconditions read, and compares those. The first audit after a restart compares the rows that the sink stored too. Where the files of the version they were computed from are gone, it can't, and the report says so; the node is recomputed from the new version.

Where it can, the pipeline holds a Delta or Iceberg table, local or on S3, as the Parquet files of its version, with the rows that deletion vectors or position delete files remove, and each engine reads the files itself:

- DuckDB with `read_parquet`;
- Polars with `scan_parquet` on the streaming engine;
- Spark with its Parquet reader.

Otherwise sverify reads the snapshot into Arrow in the Python process, so size that process for the table. That happens for a Delta table with a reader feature the engines don't read, deletion vectors on S3, or column mapping over nested columns; for an Iceberg table with partition fields, a name mapping or a non-Parquet file; and for a Spark session that shares the driver's filesystem, where the table has a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) or the session lacks a Parquet setting the read needs ([incremental.py, `_native`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/incremental.py)). A Spark Connect or cluster session that doesn't share the driver's filesystem has no such fallback: it reads a table without a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) itself, and refuses a table with a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where), or with many deleted positions, since it can't read the driver's files.

A Delta table's partition values come from its log. Its column mapping by name or by id is followed, so a renamed column is found. A [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) goes on with a table that another tool has mapped, and refuses to replace its rows, for example after the query has changed ([\#5526](https://github.com/AlexanderNenninger/sverify/issues/5526)). Iceberg files are read by field id, and equality deletes apply to the files written before them.

pyiceberg 0.12 reads and writes a `NULL` list of structs, or a `NULL` map with struct values, as an empty one. sverify refuses rather than lose the `NULL` (#5794). An [IcebergSink](../reference/io.IcebergSink.md#sverify.io.IcebergSink) refuses such rows before it writes: filter them out in the query, or use a [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink). A node that reads such a column of an [IcebergSource](../reference/io.IcebergSource.md#sverify.io.IcebergSource) is refused if a data file holds a `NULL` in it, also in a deleted row: store a node that selects the other columns, and read that one. An aggregate or a `distinct()` after a [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select) reads only the columns it names. Where Polars reads the files itself, it keeps the `NULL`: such a node loads, and stops at the first change whose files hold one. A pyiceberg release with the fix ends the refusal ([\_iceberg_nulls.py](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/_iceberg_nulls.py)).

pyiceberg 0.12 also finds a field by its name inside a list or map that is itself in a list or map, such as `list<list<struct>>` (#6578). If such a field was renamed, a node that reads the column is refused while the table has a data file from before the rename: select the other columns, or have an engine that maps nested fields by their ids write those files again ([\_iceberg_renames.py](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/_iceberg_renames.py)). A compaction of an [IcebergSink](../reference/io.IcebergSink.md#sverify.io.IcebergSink) leaves every file that pyiceberg would read wrong as it is, and warns with the names.

For the same reason, an [IcebergSink](../reference/io.IcebergSink.md#sverify.io.IcebergSink) refuses such a column if a field's name has a character that isn't a letter, digit or underscore, or starts with a digit, such as `first-name` (#6595): pyiceberg changes the name in the file and would store `NULL`. A compaction leaves every file of a table with such a column. Write the node to a [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink). Or leave the column out, or rename the field in the source, and write the node to a new Iceberg table.

An Iceberg column dropped and added again under its name, or renamed onto another, is another field, and the rows written before have no value in it, or the other column's. Nodes reading the table are then computed again, also after a restart, although such a change adds no snapshot. A restarted job stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) if the sink may have the only copy of some rows. A contract recorded before the change no longer counts, so its conditions are checked on the data. If it was a sink's column that changed, the next refresh replaces the sink's rows, or stops in the same case.

A Delta table on S3 is read with its [Storage](../reference/io.Storage.md#sverify.io.Storage). An Iceberg table on S3 is read with the S3 options of the table's FileIO, as the catalog configures them, credentials a REST catalog vends included. sverify reads them each time it reads the table and writes them nowhere. A FileIO that signs each request through the catalog (`s3.signer`), or sets a role, a profile, anonymous access or virtual-host addressing, makes sverify read the table through Arrow ([\#3760](https://github.com/AlexanderNenninger/sverify/issues/3760)).

DuckDB reads S3 tables through its `httpfs` extension, with a temporary secret made from those options, kept out of SQL text and logs and dropped with the read. With no explicit key, DuckDB's `aws` extension is needed. Without that extension the table reads through Arrow (sverify installs nothing). A table the scan cannot describe also reads through Arrow:

- a Delta table with other reader features, column mapping over nested columns, partition columns whose type the log's values do not give exactly, or deletion vectors on S3;
- a store other than S3, or an Iceberg file under `s3a://` or `s3n://`;
- an Iceberg table whose files are not Parquet, or that has a name mapping (`schema.name-mapping.default`) for files without field ids.

A refresh raises if an Iceberg file has no field ids and the table has no name mapping, since nothing tells which column is which.

Polars reads S3 files with the same options. It finds an Iceberg file's columns by field id from the file's footer, which it reads in its own process: one read of the file's tail per file and refresh.

Spark reads S3 files with its own settings and credentials, never the [Storage](../reference/io.Storage.md#sverify.io.Storage) or the FileIO's options, and needs Hadoop's S3A for `s3://` ([Reading tables in object stores](../engines/engine-spark.md#reading-tables-in-object-stores)). A credential an Iceberg catalog vends doesn't reach Spark, so the session needs its own access to the bucket. On a Spark cluster or Spark Connect, the deleted positions go into the query plan, up to 10,000 in a file and 100,000 in all. A table with more is refused, since sverify reads the positions in the driver. Read it on a local session, or compact the table.


## Proving preconditions from table metadata

[requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) conditions are proved from schema nullability, Delta CHECK constraints and per-file statistics. The statistics are min/max of integers, doubles, dates and timestamps, and NULL counts. A double's lower bound needs no NaN count; its upper bound needs files that count no NaN. Timestamps in UTC get bounds, and other zones do not. So a nullable column still proves `amount >= 0 OR amount IS NULL`. A batch only uses the statistics of the files it added.

Strings, decimals and timestamps in a zone other than UTC get no bounds. Keys are always checked on the data, since neither format enforces them. A CHECK constraint the checker can't read, such as a regular expression, proves nothing and leaves the others in use. A precondition then checked on the data names it, as in `checked on data; unread: card_last4 ~ '^[0-9]{4}$' (Delta constraint)`.


## Pruning files with a proof

`DeltaSource(uri, where="amount * 2 > 100")` and `IcebergSource(catalog, identifier, where=...)` read only the rows on which the condition is TRUE. They skip a file only if the checker proves from the file's statistics that the condition is TRUE on none of its rows. That covers conditions the readers' own statistics pushdown doesn't, such as arithmetic on a column. Changes are filtered the same way, and the condition becomes a fact about every row for the contracts. It names the table's columns alone, so `t.id` is the field `id` of a struct column `t`, and is refused where the table has no such column. The condition must be a fact about the row alone: a source tests each row once, as it arrives. These are refused:

- a function that reads the clock or the connection, such as `now()` or one-argument `age(ts)`, and `random()`;
- a function DuckDB doesn't list, and a DuckDB macro that reads the clock or other rows;
- a window, an aggregate or a subquery;
- text after the condition.

Put such a condition in the node's query, which is computed on every refresh.


## Writing a sink that carries the contract

`node.write(DeltaSink(uri))` and `node.write(IcebergSink(catalog, identifier))` store a node in one commit per state, exactly once (keyed by the source versions). A Delta source dropped and created again at the same path has a new table id, which the contract records. Its sinks are then rewritten from the new table. If a sink holds final time buckets, the refresh stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) instead, in a running job and after a restart, since only the sink may still have their rows ([Time buckets](how-to-time-buckets.md)).

When two processes refresh the same [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink), the second to commit an epoch writes nothing. If the first wrote the same state, the second's refresh reports "already committed". Otherwise the second reads the sink and its sources again and tries once more. It raises [ConcurrentWriteError](../reference/errors.ConcurrentWriteError.md#sverify.errors.ConcurrentWriteError) if that fails too, or if the first runs another plan.

A refresh also tries once more, and then raises the same error, if another job brings a stored node to other versions of a source than the refresh reads, and another node of the refresh reads that source. No node that reads the stored node is written then, so no result mixes two versions (#5927).

If something other than sverify changes rows of a stored node's table during a refresh, the nodes that read it still read the version that the refresh wrote or found (#6272). The next refresh handles the change. A sink that keeps no versions, as a [custom sink](how-to-custom-io.md) may, is read as it is.

Among processes that run one plan, none returns a Delta or Iceberg source to an earlier version. If the sink's rows are from a later version of one than the process has read, it writes nothing and reads again. A [StaticSource](../reference/io.StaticSource.md#sverify.io.StaticSource) has no table id: a job that gives it other rows under a lower version replaces the sink's rows.

The proved guarantees that SQL states become NOT NULL columns and CHECK constraints (Delta) or table properties (Iceberg). A key is recorded in the contract only, and [max_rows](../reference/max_rows.md#sverify.max_rows) is not recorded. The NOT NULL columns are those `ensures` states (`_.id.notnull()`) and those the proved report shows are never NULL (not nullable in `report.output`).

The integer and float columns of a table that a sink creates have the types in `report.output`, whichever engine runs the node, and so does a column that the node adds to a table later. Iceberg has no 16-bit integer and stores a `SMALLINT` as an `int`. A column that the table has keeps its type where that type holds every value of the report's. A value that doesn't fit the column's type raises an error, and nothing is written.

The commit records the plan hash, the source versions and the contract. The contract is a [sverify.io.Contract](../reference/io.Contract.md#sverify.io.Contract), under the key `sverify.contract`, in the format of [`sink-contract.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/schemas/sink-contract.schema.json), which every 1.x release reads ([the formats](../semantics/stability.md#the-formats)). A job that reads the table gets its preconditions from the table's constraints and statistics. It checks a key on the data, since the contract's record of it is descriptive. After the first write, [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) MERGEs each change in one commit. [IcebergSink](../reference/io.IcebergSink.md#sverify.io.IcebergSink) writes each change as one snapshot of position delete files and a data file of the new rows. A replacement of the whole table is a delete-all snapshot followed by the new rows, so the history holds an empty state between them. If a column is a list, struct or map, a change that deletes or updates a row replaces the table's rows instead.

`IcebergSink(catalog, identifier, location=..., partition_by=[("ts", "day")], properties={...})` creates its table at that location, partitioned and with those properties. A catalog without a default location, such as Unity Catalog's, needs them.

A streaming sink adds a snapshot and small files on every refresh. `DeltaSink(uri, compact_every=..., vacuum_retention=...)` and `IcebergSink(catalog, identifier, compact_every=..., snapshot_retention=...)` compact the table after every so many writes. They then remove what only older versions used. [maintain()](../reference/io.DeltaSink.md#sverify.io.DeltaSink.maintain) does the same on demand.


# Handling schema changes

A batch whose data fits the old schema is read in that schema, and the report names the change. The data fits when the change adds columns or widens types whose values still fit. Otherwise the nodes reading the source are planned again and recomputed. A node with a contract, that is a requirement or a guarantee, is the exception, since its proof was for the old schema: [refresh](../reference/Node.refresh.md#sverify.Node.refresh) then raises [SchemaError](../reference/errors.SchemaError.md#sverify.errors.SchemaError) and changes nothing. A source with a declared `schema=` is stricter: a difference in names or types from it, an added column included, raises [SchemaError](../reference/errors.SchemaError.md#sverify.errors.SchemaError) on every refresh, whatever the order of the columns, and a column declared NOT NULL that the table allows to be NULL raises too. A column declared nullable over a NOT NULL one is accepted.


# Using tables outside a table format

Wrap a table outside a table format, such as a small lookup table, in `StaticSource(table, version=1, name="regions")`. Sinks then still have a version for every input. `regions.apply(Changes(...))` changes some rows. `regions.replace(new_table, version=2)` swaps the table, which recomputes the nodes that read it.


# Writing your own sources and sinks

A table outside Delta and Iceberg is read by a source of your own, which implements `read(since)`, and written by a sink of your own, which implements `write(change)` and [contract()](../reference/io.Sink.md#sverify.io.Sink.contract). The helpers [from_query](../reference/io.from_query.md#sverify.io.from_query), [from_frame](../reference/io.from_frame.md#sverify.io.from_frame), [from_files](../reference/io.from_files.md#sverify.io.from_files) and [sink_from](../reference/io.sink_from.md#sverify.io.sink_from) cover the common cases. [Writing your own sources and sinks](how-to-custom-io.md) shows both in a job that runs, with what the report assumes, the exactly-once writes, resuming after a restart and credentials.


# Restarting a job

A restarted job resumes from its sink and skips the recompute. To restart, build the same nodes again and refresh. A stored node takes the stored rows only if its plan, its source versions and each source's [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) match what the sink recorded. Otherwise the node is computed, and the report says why. A node that reads the current time (`ibis.now()`) is computed on every refresh, and its sink takes the new rows.

A source of your own resumes too if it implements `restore(cursor)` ([Resuming after a restart](how-to-custom-io.md#resuming-after-a-restart)). A Delta source resumes from its version:

``` python
restarted = DeltaSource(str(lake / "transactions")).pipe(duplicate_payments).write(
    DeltaSink(str(lake / "duplicate_payments")))
print(restarted.refresh())
# duplicate_payments:
#   resumed from .../duplicate_payments@v3
# ...
#   wrote duplicate_payments from transactions@v3: already committed (v3)
```


# Keeping a Delta sink small

A [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) that writes every minute gathers commits and small files, which readers replay and open. Its options keep the table small:

- `checkpoint_interval` and `log_retention` set the table's checkpoint interval and log retention;
- `compact_every=n` compacts the table after every `n` writes;
- `vacuum_retention` then removes the files older versions needed.

`sink.maintain(vacuum_retention=...)` does the same by hand. It first records the contract of the sink's last commit again, if no other writer changed rows since. The commits of a compaction or a vacuum record no contract ([\#5766](https://github.com/AlexanderNenninger/sverify/issues/5766)). A restarted job resumes past them, as it does past another writer's commit that changes no rows: an `OPTIMIZE`, a `VACUUM`, a property, a constraint, a table feature, a description or a comment. Sverify reads that from what the commit did, not from its name, and trusts a writer that marks its commit as no change of data (`dataChange = false`). A commit that changes rows or columns, by anyone else, makes the job compute the node again.

A restarted job stops instead and writes nothing in two cases, since the table may have the only copy of its rows:

- the sink holds [final time buckets](how-to-time-buckets.md);
- a source such as [from_query](../reference/io.from_query.md#sverify.io.from_query) no longer returns every row that sverify had stored.

Write the node to a new sink then, and keep the old table for its rows.

Keep the log retention longer than the gap between two writes, since the contract is read from the log.


# What a refresh trusts and proves

Each refresh report names what it trusted: that the change feed turns the old snapshot into the new one, and that the table's writers kept its metadata true. That metadata is Delta's schema nullability, CHECK constraints and file statistics, and Iceberg's required fields and manifest statistics. Delta's millisecond timestamp maxima are widened by 999 µs. With deletion vectors the statistics cover deleted rows too, which still bounds the live ones. A precondition proved from the metadata reads, for example, `requires amount_cents >= 0 (Delta constraint, trusted)`.

Where the metadata contradicts itself, such as a NOT NULL column whose files count a NULL, it proves nothing, and every precondition is checked on the data. With `refresh(audit=True)`, the preconditions the metadata proved are checked on every row of the table too, and a violation fails the audit ([the trusted base](../design/trusted-base.md#the-trusted-parts-in-detail)).

Iceberg tables with equality deletes are read by DuckDB, Polars and Spark, from local or S3 Parquet files, when the table has no default name mapping, never had partition fields (in any spec), keeps the names of its nested fields and still has the top-level column of every equality delete that applies to one of its data files. Otherwise the read raises and names the condition that fails ([test_io_iceberg_s3.py](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_io_iceberg_s3.py)). What is proved is listed under [Table formats](../design/proved-theorems.md#table-formats).
