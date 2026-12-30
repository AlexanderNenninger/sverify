## engines.Store


Keeps an incremental pipeline's state on an engine (#1189): the part of


Usage

``` python
engines.Store()
```


a plugin that holds data ([EnginePlugin.store](engines.EnginePlugin.md#sverify.engines.EnginePlugin.store)). The plugin names the class; sverify makes an instance where a pipeline needs the engine's state (`sverify._store.store_for`), and a process shares one for the work that belongs to no engine.

`S` is the engine's own handle on a weighted table (`Resident` for a table DuckDB holds, [sverify.engines.parts.PartsState](engines.parts.PartsState.md#sverify.engines.parts.PartsState) for Polars and Spark, each a [sverify.engines.Native](engines.Native.md#sverify.engines.Native): sverify reads its [schema](Node.schema.md#sverify.Node.schema) and [to_arrow()](Node.to_arrow.md#sverify.Node.to_arrow)), or an Arrow table. The invariant: state stays a handle. The operations take and give back handles, so the state stays where the engine keeps it; only answers cross into concrete data (a count, whether a weight is negative, how many buckets were retired, a bounded set of violating keys), and the rows a sink writes at the end.

A store implements [merge](engines.Store.md#sverify.engines.Store.merge) and the nine operations that group rows or match whole rows. `sverify_duckdb.WeightedSQL` has the nine for Arrow tables, in DuckDB's SQL: a store names it before its base class.


## Attributes

| Name | Description |
|----|----|
| [keep](#keep) | Whether merges leave their result where the engine holds it. |

------------------------------------------------------------------------


#### keep


Whether merges leave their result where the engine holds it.


`keep=``False`


## Methods

| Name | Description |
|----|----|
| [apply()](#apply) | For each `(state, change, merged)`, all or none: replace the rows |
| [consolidated()](#consolidated) | The weighted tables added up: the weights of equal rows summed, |
| [content_digest()](#content_digest) | A digest of [table](Node.table.md#sverify.Node.table)'s schema, with its column names, and its rows, |
| [copy()](#copy) | A state with the rows of `z` that a later [apply](engines.Store.md#sverify.engines.Store.apply) leaves alone: |
| [duplicate_key_rows()](#duplicate_key_rows) | Up to [limit](errors.MemoryLimitError.md#sverify.errors.MemoryLimitError.limit) rows of [table](Node.table.md#sverify.Node.table) (or, with `among`, of `among`) whose |
| [duplicate_keys()](#duplicate_keys) | How many copies beyond the first the keys `cols` of [table](Node.table.md#sverify.Node.table) (or |
| [expanded()](#expanded) | Each row as many times as its weight. |
| [filter_rows()](#filter_rows) | The rows of [table](Node.table.md#sverify.Node.table) on which [where](sql.Dialect.md#sverify.sql.Dialect.where) is TRUE, in the table's schema: |
| [footer_bounds()](#footer_bounds) | Whether the footers of the files [write_files](engines.Store.md#sverify.engines.Store.write_files) writes bound the |
| [has_negative()](#has_negative) | Does a row of `z` have a negative weight? |
| [ibis()](#ibis) | The Ibis backend a connection's own Ibis queries and the pipelines' |
| [in_place()](#in_place) | Whether [apply](engines.Store.md#sverify.engines.Store.apply) may change `state` in place: a table this store holds |
| [kept()](#kept) | A weighted Arrow table as the store's state: the table itself, for |
| [key_counts()](#key_counts) | For each row of the weighted table `z`, the copies over all rows |
| [key_indices()](#key_indices) | The positions of the rows of `z` whose `cols` equal a row of |
| [limits()](#limits) | What the engine makes of the memory limit [budget](cli.budget.md#sverify.cli.budget) |
| [matching()](#matching) | The rows of the weighted table `z` (or handle) equal to some row |
| [memory_limit_error()](#memory_limit_error) | [error](types.Issue.md#sverify.types.Issue.error) as a [sverify.errors.MemoryLimitError](errors.MemoryLimitError.md#sverify.errors.MemoryLimitError) where it is this |
| [merge()](#merge) | The weighted tables `a` and `b` added up by the merge [plan](io.Stored.md#sverify.io.Stored.plan) |
| [missing()](#missing) | The rows the weighted table [change](io.SinkChange.md#sverify.io.SinkChange.change) deletes more copies of than |
| [negated()](#negated) | `z` with every weight negated. |
| [prune()](#prune) | [rows](io.Fact.md#sverify.io.Fact.rows) as the store holds a table that keeps only the columns [keep](engines.Store.md#sverify.engines.Store.keep) |
| [read()](#read) | The rows of `scan` ([sverify._scan.Scan](engines.Scan.md#sverify.engines.Scan), a table format's version |
| [reads()](#reads) | Whether [engine](io.Stored.md#sverify.io.Stored.engine) (a name, or a session the plugin recognises) reads |
| [refuse_plan()](#refuse_plan) | Raises [sverify.errors.UnsupportedError](errors.UnsupportedError.md#sverify.errors.UnsupportedError) for a plan that this engine |
| [refuse_uncompared()](#refuse_uncompared) | Raise [UnsupportedError](errors.UnsupportedError.md#sverify.errors.UnsupportedError), naming the column, where the engine can't tell rows of |
| [retire()](#retire) | Drop the rows of `view.state` whose bucket [column](types.Issue.md#sverify.types.Issue.column) starts at or |
| [row_count()](#row_count) | How many rows [table](Node.table.md#sverify.Node.table) has: an Arrow table's here, an engine |
| [sink_writer()](#sink_writer) | The engine's writer of a Delta or Iceberg sink's Parquet files from |
| [split_matching()](#split_matching) | The rows of [table](Node.table.md#sverify.Node.table) equal to some row of [rows](io.Fact.md#sverify.io.Fact.rows), and the others. |
| [weighted()](#weighted) | [rows](io.Fact.md#sverify.io.Fact.rows) (a batch the engine read) with the weight `weight` on |
| [weights_in()](#weights_in) | The weight in `z` (or handle) of each row of [rows](io.Fact.md#sverify.io.Fact.rows), 0 where `z` |
| [where_refusal()](#where_refusal) | Why a source's [where](sql.Dialect.md#sverify.sql.Dialect.where) is not a fact about the row alone, as the |
| [widen()](#widen) | [rows](io.Fact.md#sverify.io.Fact.rows) (an expanded state of pruned rows, [prune](engines.Store.md#sverify.engines.Store.prune)) with every column |
| [with_keys()](#with_keys) | The rows of `z` whose [columns](types.Counterexample.md#sverify.types.Counterexample.columns) equal a row of `keys` (the same |
| [without_keys()](#without_keys) | The rows of `z` whose [columns](types.Counterexample.md#sverify.types.Counterexample.columns) equal no row of `keys`: the rows |
| [write_files()](#write_files) | The rows of the weighted state [rows](io.Fact.md#sverify.io.Fact.rows), each as many times as its |

------------------------------------------------------------------------


#### apply()


For each `(state, change, merged)`, all or none: replace the rows


Usage

``` python
apply(updates)
```


of `state` equal to a row of [change](io.SinkChange.md#sverify.io.SinkChange.change) by `merged`, in place. Only a store whose states are changed in place ([keep](engines.Store.md#sverify.engines.Store.keep)) has it.


------------------------------------------------------------------------


#### consolidated()


The weighted tables added up: the weights of equal rows summed,


Usage

``` python
consolidated(*parts)
```


rows of weight 0 left out.


------------------------------------------------------------------------


#### content_digest()


A digest of [table](Node.table.md#sverify.Node.table)'s schema, with its column names, and its rows,


Usage

``` python
content_digest(table)
```


each as often as it occurs, in no order. A source whose cursors don't last is recognised by it after a restart, so equal digests of different contents would keep a wrong result: only a hash collision may give them. A NULL list differs from an empty one, and a NULL struct from one of NULLs. The same contents may give another digest under another version of the engine, and the source then reads as changed. None where the engine can't hash the table, and sverify computes a slower digest itself. Sverify asks only the store of the engine that reads its SQL, DuckDB's: a source belongs to no engine. Default: None.


------------------------------------------------------------------------


#### copy()


A state with the rows of `z` that a later [apply](engines.Store.md#sverify.engines.Store.apply) leaves alone:


Usage

``` python
copy(z)
```


`z` itself, for a store whose states are never changed in place.


------------------------------------------------------------------------


#### duplicate_key_rows()


Up to [limit](errors.MemoryLimitError.md#sverify.errors.MemoryLimitError.limit) rows of [table](Node.table.md#sverify.Node.table) (or, with `among`, of `among`) whose


Usage

``` python
duplicate_key_rows(table, cols, among, limit)
```


key `cols` occurs more than once in [table](Node.table.md#sverify.Node.table); NULLs equal.


------------------------------------------------------------------------


#### duplicate_keys()


How many copies beyond the first the keys `cols` of [table](Node.table.md#sverify.Node.table) (or


Usage

``` python
duplicate_keys(table, cols, among=None)
```


handle) have, over all keys or only those of `among`; NULLs equal.


------------------------------------------------------------------------


#### expanded()


Each row as many times as its weight.


Usage

``` python
expanded(z)
```


------------------------------------------------------------------------


#### filter_rows()


The rows of [table](Node.table.md#sverify.Node.table) on which [where](sql.Dialect.md#sverify.sql.Dialect.where) is TRUE, in the table's schema:


Usage

``` python
filter_rows(table, where)
```


a Delta or Iceberg source's [where](sql.Dialect.md#sverify.sql.Dialect.where). The text is DuckDB's SQL with DuckDB's meaning, and sverify asks only the store of the engine that reads that SQL, DuckDB's. A store that can't give that meaning returns None and never reads the text as its own SQL. Default: None.


------------------------------------------------------------------------


#### footer_bounds()


Whether the footers of the files [write_files](engines.Store.md#sverify.engines.Store.write_files) writes bound the


Usage

``` python
footer_bounds(t)
```


values of a column of type `t`, NaN left out and -0.0 below 0.0, as the engine's Parquet writer fact says: only then does a sink record a footer's bounds, which every reader that skips files trusts (ruling 449). -0.0 sits below 0.0 because Iceberg orders doubles so, and arrow-rs's kernels, through which delta-rs and DataFusion prune, do too. Default: False.


------------------------------------------------------------------------


#### has_negative()


Does a row of `z` have a negative weight?


Usage

``` python
has_negative(z)
```


------------------------------------------------------------------------


#### ibis()


The Ibis backend a connection's own Ibis queries and the pipelines'


Usage

``` python
ibis()
```


state tables run on, holding the connection's tables ([sverify.engine.Connection](engines.Connection.md#sverify.engines.Connection)), as an object with the backend's [name](io.Secret.md#sverify.io.Secret.name), the `backend`, made on first need, and `put(name, table, calendar)` and `drop(name)` for the tables. `calendar` holds, for each date or timestamp column of a table the engine reads where it is whose files don't show its values in range, the column and what its values are called (`"dates"`, `"timestamps"`). [put](engines.Connection.md#sverify.engines.Connection.put) checks that every value of those columns lies within 0001-01-01 to 9999-12-31 (D32) and raises where one does not; it is empty for an Arrow table, whose rows sverify checked (#4279). A connection's tables belong to no engine, so a connection asks the default engine's store (ruling 403, amendment F). Default: None, and an Ibis query over a connection's tables is refused.


------------------------------------------------------------------------


#### in_place()


Whether [apply](engines.Store.md#sverify.engines.Store.apply) may change `state` in place: a table this store holds


Usage

``` python
in_place(state)
```


itself. Only [apply](engines.Store.md#sverify.engines.Store.apply) changes such a table, so every read of it between two refreshes gives the same rows ([Report.run](Report.run.md#sverify.Report.run) relies on it). A refresh that would change the states of two engines' stores in place raises `RuntimeError`. Default: False.


------------------------------------------------------------------------


#### kept()


A weighted Arrow table as the store's state: the table itself, for


Usage

``` python
kept(table)
```


a store that holds Arrow tables.


------------------------------------------------------------------------


#### key_counts()


For each row of the weighted table `z`, the copies over all rows


Usage

``` python
key_counts(z, cols)
```


with its key `cols`; NULLs equal.


------------------------------------------------------------------------


#### key_indices()


The positions of the rows of `z` whose `cols` equal a row of


Usage

``` python
key_indices(z, cols, keys)
```


`keys`, NULLs equal, in `z`'s order.


------------------------------------------------------------------------


#### limits()


What the engine makes of the memory limit [budget](cli.budget.md#sverify.cli.budget)


Usage

``` python
limits(budget)
```


(`SVERIFY_MEMORY_LIMIT`, such as `4GB`): None where it applies it, else a note saying why it does not, which `sverify refresh` prints once. Default: None.


------------------------------------------------------------------------


#### matching()


The rows of the weighted table `z` (or handle) equal to some row


Usage

``` python
matching(z, rows)
```


of [rows](io.Fact.md#sverify.io.Fact.rows), with their weights.


------------------------------------------------------------------------


#### memory_limit_error()


[error](types.Issue.md#sverify.types.Issue.error) as a [sverify.errors.MemoryLimitError](errors.MemoryLimitError.md#sverify.errors.MemoryLimitError) where it is this


Usage

``` python
memory_limit_error(error, stage)
```


store's own engine running out of its memory limit, else None. [stage](errors.MemoryLimitError.md#sverify.errors.MemoryLimitError.stage) is where it ran out, `"run"` or `"refresh"`. Default: None, and the engine's error is raised as it is.


------------------------------------------------------------------------


#### merge()


The weighted tables `a` and `b` added up by the merge [plan](io.Stored.md#sverify.io.Stored.plan)


Usage

``` python
merge(plan, schema, a, b, *, keep)
```


(`sverify._state.Merger`: its tables are [MERGE_A](engines.parts.MERGE_A.md#sverify.engines.parts.MERGE_A) and [MERGE_B](engines.parts.MERGE_B.md#sverify.engines.parts.MERGE_B)), run on the store's engine: the result as the store's state with [keep](engines.Store.md#sverify.engines.Store.keep), else an Arrow table. Either operand may be an Arrow table instead of the store's state: a run's result before it is kept, or the empty table a first consolidation merges with (#4279). Raises [sverify.errors.UnsupportedError](errors.UnsupportedError.md#sverify.errors.UnsupportedError) where the engine refuses the plan: sverify then adds the tables up in Arrow, where the engine lets the rows into the driver.


------------------------------------------------------------------------


#### missing()


The rows the weighted table [change](io.SinkChange.md#sverify.io.SinkChange.change) deletes more copies of than


Usage

``` python
missing(table, change)
```


[table](Node.table.md#sverify.Node.table) (or handle) holds, each weighted by the copies it lacks.


------------------------------------------------------------------------


#### negated()


`z` with every weight negated.


Usage

``` python
negated(z)
```


------------------------------------------------------------------------


#### prune()


[rows](io.Fact.md#sverify.io.Fact.rows) as the store holds a table that keeps only the columns [keep](engines.Store.md#sverify.engines.Store.keep)


Usage

``` python
prune(rows, keep)
```


(#1329, reduction 2): here, the others NULL, which Parquet stores at almost no cost. [WEIGHT](engines.parts.WEIGHT.md#sverify.engines.parts.WEIGHT) stays.


------------------------------------------------------------------------


#### read()


The rows of `scan` ([sverify._scan.Scan](engines.Scan.md#sverify.engines.Scan), a table format's version


Usage

``` python
read(scan)
```


as its files) as an Arrow table in its schema: the reader of the portable semantics, which an engine's own scan of the files must equal (`Scan.to_arrow`). Default: none.


------------------------------------------------------------------------


#### reads()


Whether [engine](io.Stored.md#sverify.io.Stored.engine) (a name, or a session the plugin recognises) reads


Usage

``` python
reads(scan, engine)
```


`scan`, a table format's version as its files, itself, so that a pipeline holds such a source as those files and keeps no copy of it (#2907). Default: no.


------------------------------------------------------------------------


#### refuse_plan()


Raises [sverify.errors.UnsupportedError](errors.UnsupportedError.md#sverify.errors.UnsupportedError) for a plan that this engine


Usage

``` python
refuse_plan(plan)
```


can run and can't maintain: the engine may compute a row with other bits in a refresh of a few rows than in a run over all of them, and the refresh then can't take the stored row back. The message names the engine fact and the ways on.

[plan](io.Stored.md#sverify.io.Stored.plan) (Substrait JSON, parsed) is the one the view is maintained from, as sverify holds it, or the check of a precondition that sets rows aside. Sverify asks wherever a view's state is about to be kept on the engine, before the view writes anything: when the view is made if the engine is known then, else at its first refresh, also for a view that an earlier release stored.

The answer depends on the plan alone, never on the installed engine's version, a session or data. A plan the engine can't run at all is [Runner.refuse_plan](engines.Runner.md#sverify.engines.Runner.refuse_plan)'s or [EnginePlugin.refuses](engines.EnginePlugin.md#sverify.engines.EnginePlugin.refuses)'s to refuse. Default: no plan is refused.


------------------------------------------------------------------------


#### refuse_uncompared()


Raise [UnsupportedError](errors.UnsupportedError.md#sverify.errors.UnsupportedError), naming the column, where the engine can't tell rows of


Usage

``` python
refuse_uncompared(schema)
```


[schema](Node.schema.md#sverify.Node.schema) apart by every column, as a source that keeps them all needs.


------------------------------------------------------------------------


#### retire()


Drop the rows of `view.state` whose bucket [column](types.Issue.md#sverify.types.Issue.column) starts at or


Usage

``` python
retire(view, column, cutoff)
```


before `cutoff` (`sverify._retention`); returns how many buckets.


------------------------------------------------------------------------


#### row_count()


How many rows [table](Node.table.md#sverify.Node.table) has: an Arrow table's here, an engine


Usage

``` python
row_count(table)
```


handle's in the store that reads it.


------------------------------------------------------------------------


#### sink_writer()


The engine's writer of a Delta or Iceberg sink's Parquet files from


Usage

``` python
sink_writer()
```


its state (#173), a private protocol of the core (`sverify.io._sink`, `_SinkWriter`). Default: None, and a sink writes the Arrow tables through delta-rs or pyiceberg.


------------------------------------------------------------------------


#### split_matching()


The rows of [table](Node.table.md#sverify.Node.table) equal to some row of [rows](io.Fact.md#sverify.io.Fact.rows), and the others.


Usage

``` python
split_matching(table, rows)
```


------------------------------------------------------------------------


#### weighted()


[rows](io.Fact.md#sverify.io.Fact.rows) (a batch the engine read) with the weight `weight` on


Usage

``` python
weighted(rows, weight=1)
```


every row.


------------------------------------------------------------------------


#### weights_in()


The weight in `z` (or handle) of each row of [rows](io.Fact.md#sverify.io.Fact.rows), 0 where `z`


Usage

``` python
weights_in(z, rows)
```


lacks it.


------------------------------------------------------------------------


#### where_refusal()


Why a source's [where](sql.Dialect.md#sverify.sql.Dialect.where) is not a fact about the row alone, as the


Usage

``` python
where_refusal(where)
```


rest of a sentence ("reads now, the clock or the connection"), or None where [where](sql.Dialect.md#sverify.sql.Dialect.where) is. A source tests each row once, as it arrives, so a condition that reads the clock, a random value, a window, an aggregate or another query would lose rows under a proved node (#5740). The text is DuckDB's SQL with DuckDB's meaning, and sverify asks only the store of the engine that reads that SQL, DuckDB's. None only where the text is one expression, every part of which depends on the row alone; the answer depends on the text and the engine's built-in catalogue, never on a table, a session's own macros or data, and a [where](sql.Dialect.md#sverify.sql.Dialect.where) it accepts is one [filter_rows](engines.Store.md#sverify.engines.Store.filter_rows) answers. Default: a reason, since a store that doesn't read the text knows nothing about it.


------------------------------------------------------------------------


#### widen()


[rows](io.Fact.md#sverify.io.Fact.rows) (an expanded state of pruned rows, [prune](engines.Store.md#sverify.engines.Store.prune)) with every column


Usage

``` python
widen(rows, schema)
```


of [schema](Node.schema.md#sverify.Node.schema), a column [prune](engines.Store.md#sverify.engines.Store.prune) dropped as NULL: here, [rows](io.Fact.md#sverify.io.Fact.rows) as they are. [schema](Node.schema.md#sverify.Node.schema) says that such a column may be NULL.


------------------------------------------------------------------------


#### with_keys()


The rows of `z` whose [columns](types.Counterexample.md#sverify.types.Counterexample.columns) equal a row of `keys` (the same


Usage

``` python
with_keys(z, columns, keys)
```


number of columns, in order), NULLs equal.


------------------------------------------------------------------------


#### without_keys()


The rows of `z` whose [columns](types.Counterexample.md#sverify.types.Counterexample.columns) equal no row of `keys`: the rows


Usage

``` python
without_keys(z, columns, keys)
```


[with_keys](engines.Store.md#sverify.engines.Store.with_keys) leaves out.


------------------------------------------------------------------------


#### write_files()


The rows of the weighted state [rows](io.Fact.md#sverify.io.Fact.rows), each as many times as its


Usage

``` python
write_files(rows, schema, directory)
```


weight, written by the engine as Parquet files in `directory`, which it creates and which must not exist: a sink's files (#3746, ruling 449). The files take [schema](Node.schema.md#sverify.Node.schema)'s columns and types, NOT NULL where its fields are, and Iceberg's field ids where its fields' metadata has `PARQUET:field_id`. Returns the files written. Default: None, and a sink writes the Arrow tables through delta-rs or pyiceberg.
