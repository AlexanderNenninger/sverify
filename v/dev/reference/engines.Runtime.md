## engines.Runtime


Runs plans on an engine and keeps an incremental pipeline's state there


Usage

``` python
engines.Runtime()
```


(#1189): the part of a plugin that holds data. The plugin names the class; sverify makes an instance where a pipeline needs the engine's state (`sverify._store.store_for`) and reads the rest from the class.

The class says what the engine runs, each None where it does not:

- `run(con, plan_json, session, *, keep, finite, tie_free, **extra)` runs a plan in Lean's written form over a [Connection](engines.Connection.md#sverify.engines.Connection)'s tables, with `session` the object `session` recognised (None: the engine's own); [sverify.engines.run](engines.run.md#sverify.engines.run) runs plans with it. Beside the three keywords it always takes, the core passes these, each only where it applies, so a runner declares the ones its engine meets (#4279):
  - [rows](io.Fact.md#sverify.io.Fact.rows), `"sequence"` or `"multiset"`: to a runner whose rows are Lean's order ([Dialect.rows](sql.Dialect.md#sverify.sql.Dialect.rows) is `"sequence"`, and every runtime without a dialect), where the caller says whether the result needs the ordinal ([Report.run](Report.run.md#sverify.Report.run), an incremental view);
  - `unchecked`, the plan's marks (`Rel.marks`): on a checked run, to an engine whose checker names a `"marks_theorem"` (ruling 223);
  - [issue_free](sql.Dialect.md#sverify.sql.Dialect.issue_free) and [credentials](Node.credentials.md#sverify.Node.credentials): where the class attributes of those names say.
- `run_tables(plan_json, tables, *, guard_free=False, finite=True, rows=…)` runs one over Arrow tables by name. `guard_free=True` leaves out the per-row checks a `guard_free` contract report discharged, keeping the assumed issues' checks ([Profile.guard_free_theorem](engines.Profile.md#sverify.engines.Profile.guard_free_theorem)). [finite](sql.Dialect.md#sverify.sql.Dialect.finite) is a [Finite](engines.Finite.md#sverify.engines.Finite): True checks every overflow to ±∞, False none, and "aggregates" only a `SUM`'s or `AVG`'s. [rows](io.Fact.md#sverify.io.Fact.rows) as [run](Report.run.md#sverify.Report.run)'s, passed on a guard-free run where the caller gives it. For [sverify.partition.run_sharded](engines.run_sharded.md#sverify.engines.run_sharded) and guard-free runs.
- `fallbacks(plan, tables)`: the nodes of a plan (Lean's written form, parsed) the engine runs outside its chosen executor over these tables (Polars's in-memory nodes of a streaming plan). Each table comes as the engine reads it: the connection's [Native](engines.Native.md#sverify.engines.Native) table where `read_route` says `"native"`, else Arrow. A route records them; `streaming="require"` refuses a plan with any.
- `read_route(con, name, session)`: how [run](Report.run.md#sverify.Report.run) reads table [name](io.Secret.md#sverify.io.Secret.name) of the [Connection](engines.Connection.md#sverify.engines.Connection) on `session` (None: the engine's own), as a `sverify.routes.ReadRoute` and why: `("native", "Parquet files")`, `("arrow", "a filter the scan doesn't apply")`, `("refused", …)`. [run](Report.run.md#sverify.Report.run) reads each table so, and [Report.run](Report.run.md#sverify.Report.run) records it ([Route.read_routes](types.Route.md#sverify.types.Route.read_routes)).
- `session(obj)`: whether `obj` is a session of the engine passed as `engine=` in place of its name (a Spark session).
- [version()](types.Reading.md#sverify.types.Reading.version): the engine version this process runs, where it can tell.
- `run_version(session)`: the engine version on the connection a run uses, `session` or with None this package's own, for an engine whose version only a connection tells. A verified run or refresh checks it against the profile before anything runs (D70, \#4276).
- `read_settings(names, session)`: the values of the named settings in `session` (None: the session the next run uses); empty where it cannot tell yet. None: they are read where the engine runs.
- `restore(setting)`: how the user puts a setting back.
- `refuse_plan(plan, tables)`: for an engine without a [Dialect](sql.Dialect.md#sverify.sql.Dialect), raise `ValueError` for a plan (Substrait JSON, parsed) its runner cannot run, without running it, as [Dialect.refuse_plan](sql.Dialect.md#sverify.sql.Dialect.refuse_plan) does for a SQL writer (#4359). [tables](types.Counterexample.md#sverify.types.Counterexample.tables) holds an empty Arrow table of the declared types for each table the plan reads. A plan the runner cannot read is not refused here. Only the route asks it, so it must refuse only what the runner's own translation refuses at the run: a path without a route ([sverify.engines.run](engines.run.md#sverify.engines.run), a sharded run) then loses no refusal. A refusal the runner does not raise has no place here.
- `refuse_declared_types(backend, table_op)` refuses an Ibis base table of the engine's backend by the types the engine declares for its columns, which Ibis may type as another kind (DuckDB's ENUM is `string` to Ibis), raising `ValueError` with the exit. Called once for each base table of an expression that [to_substrait](Node.to_substrait.md#sverify.Node.to_substrait) compiles.

`local`: a [Connection](engines.Connection.md#sverify.engines.Connection) takes the engine as the one it runs plans on, so it needs [run](Report.run.md#sverify.Report.run). `modules`: the modules a run needs ([sverify.testing.installed_engines](testing.installed_engines.md#sverify.testing.installed_engines)). [credentials](Node.credentials.md#sverify.Node.credentials): the secrets [run](Report.run.md#sverify.Report.run) takes, by keyword, each with the name the caller's configuration looks it up by ([sverify.io.Secret](io.Secret.md#sverify.io.Secret), \#775). A run passes each as a [Secret](io.Secret.md#sverify.io.Secret) (the caller's own reference where `sverify.engines.run(credentials=)` gives one), so the runner reads the value through the configured resolver when it connects and no value passes through sverify.

An instance is the engine's state store. `S` is the engine's own handle on a weighted table (`Resident` for a table DuckDB holds, [sverify._parts.PartsState](engines.parts.PartsState.md#sverify.engines.parts.PartsState) for Polars and Spark), opaque to sverify. The invariant: state stays a handle. The operations take and give back handles, so the state stays where the engine keeps it; only answers cross into concrete data (a count, whether a weight is negative, how many buckets were retired, a bounded set of violating keys), and the rows a sink writes at the end.

`keep`: whether merges leave their result where the engine holds it.


## Attributes

| Name | Description |
|----|----|
| [issue_free](#issue_free) | [run](Report.run.md#sverify.Report.run) takes the keyword [issue_free](sql.Dialect.md#sverify.sql.Dialect.issue_free): True where the report found no |
| [run_version](#run_version) | The engine's version on the connection a run uses: the caller's |

------------------------------------------------------------------------


#### issue_free


[run](Report.run.md#sverify.Report.run) takes the keyword [issue_free](sql.Dialect.md#sverify.sql.Dialect.issue_free): True where the report found no


`issue_free: bool = ``False`


runtime error in the plan, assumes none, and its preconditions were checked on the run's tables, so that no check the runner writes can fire. A writer may then take a form it writes only for such a plan: an as-of join with a tolerance as the engine's own join and a condition on the matched pair (ruling 424, amendment G).


------------------------------------------------------------------------


#### run_version


The engine's version on the connection a run uses: the caller's


`run_version: Callable[[Any], str | None] | None = None`


session it is given, or with None this package's own, which it opens. For an engine whose version only a connection tells ([version](types.Reading.md#sverify.types.Reading.version) is None before): a verified run or refresh reads it before anything runs (`sverify.routes.run_version`) and checks it against the profile (D70).


## Methods

| Name | Description |
|----|----|
| [apply()](#apply) | For each `(state, change, merged)`, all or none: replace the rows |
| [consolidated()](#consolidated) | The weighted tables added up: the weights of equal rows summed, |
| [copy()](#copy) | A state with the rows of `z` that a later [apply](io.StaticSource.md#sverify.io.StaticSource.apply) leaves alone: |
| [duplicate_key_rows()](#duplicate_key_rows) | Up to [limit](errors.MemoryLimitError.md#sverify.errors.MemoryLimitError.limit) rows of [table](Node.table.md#sverify.Node.table) (or, with `among`, of `among`) whose |
| [duplicate_keys()](#duplicate_keys) | How many copies beyond the first the keys `cols` of [table](Node.table.md#sverify.Node.table) (or |
| [expanded()](#expanded) | Each row as many times as its weight. |
| [footer_bounds()](#footer_bounds) | Whether the footers of the files [write_files](engines.parts.Backend.md#sverify.engines.parts.Backend.write_files) writes bound the |
| [has_negative()](#has_negative) | Does a row of `z` have a negative weight? |
| [ibis()](#ibis) | The Ibis backend a connection's own Ibis queries and the pipelines' |
| [kept()](#kept) | A weighted Arrow table as the store's state: the table itself, for |
| [key_counts()](#key_counts) | For each row of the weighted table `z`, the copies over all rows |
| [key_indices()](#key_indices) | The positions of the rows of `z` whose `cols` equal a row of |
| [limits()](#limits) | What the engine makes of the memory limit [budget](cli.budget.md#sverify.cli.budget) |
| [matching()](#matching) | The rows of the weighted table `z` (or handle) equal to some row |
| [merge()](#merge) | The weighted tables `a` and `b` added up by the merge [plan](io.Stored.md#sverify.io.Stored.plan) |
| [missing()](#missing) | The rows the weighted table [change](io.SinkChange.md#sverify.io.SinkChange.change) deletes more copies of than |
| [negated()](#negated) | `z` with every weight negated. |
| [prune()](#prune) | [rows](io.Fact.md#sverify.io.Fact.rows) as the store holds a table that keeps only the columns `keep` |
| [read()](#read) | The rows of `scan` ([sverify._scan.Scan](engines.Scan.md#sverify.engines.Scan), a table format's version |
| [reads()](#reads) | Whether [engine](io.Stored.md#sverify.io.Stored.engine) (a name, or a session the plugin recognises) reads |
| [retire()](#retire) | Drop the rows of `view.state` whose bucket [column](types.Issue.md#sverify.types.Issue.column) starts at or |
| [row_count()](#row_count) | How many rows [table](Node.table.md#sverify.Node.table) has: an Arrow table's here, an engine |
| [sink_writer()](#sink_writer) | The engine's writer of a Delta or Iceberg sink's Parquet files from |
| [split_matching()](#split_matching) | The rows of [table](Node.table.md#sverify.Node.table) equal to some row of [rows](io.Fact.md#sverify.io.Fact.rows), and the others. |
| [weighted()](#weighted) | [rows](io.Fact.md#sverify.io.Fact.rows) (a batch the engine read) with the weight `weight` on |
| [weights_in()](#weights_in) | The weight in `z` (or handle) of each row of [rows](io.Fact.md#sverify.io.Fact.rows), 0 where `z` |
| [widen()](#widen) | [rows](io.Fact.md#sverify.io.Fact.rows) (an expanded state of pruned rows, [prune](engines.Runtime.md#sverify.engines.Runtime.prune)) with every column |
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


of `state` equal to a row of [change](io.SinkChange.md#sverify.io.SinkChange.change) by `merged`, in place. Only a store whose states are changed in place (`keep`) has it.


------------------------------------------------------------------------


#### consolidated()


The weighted tables added up: the weights of equal rows summed,


Usage

``` python
consolidated(*parts)
```


rows of weight 0 left out.


------------------------------------------------------------------------


#### copy()


A state with the rows of `z` that a later [apply](io.StaticSource.md#sverify.io.StaticSource.apply) leaves alone:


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


#### footer_bounds()


Whether the footers of the files [write_files](engines.parts.Backend.md#sverify.engines.parts.Backend.write_files) writes bound the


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


state tables run on, holding the connection's tables ([sverify.engine.Connection](engines.Connection.md#sverify.engines.Connection)), as an object with the backend's [name](io.Secret.md#sverify.io.Secret.name), the `backend`, made on first need, and `put(name, table, calendar)` and `drop(name)` for the tables. `calendar` holds, for each date or timestamp column of a table the engine reads where it is whose files don't show its values in range, the column and what its values are called (`"dates"`, `"timestamps"`). [put](engines.Connection.md#sverify.engines.Connection.put) checks that every value of those columns lies within 0001-01-01 to 9999-12-31 (D32) and raises where one does not; it is empty for an Arrow table, whose rows sverify checked (#4279). A connection's tables belong to no engine, so a connection asks the default engine's runtime (ruling 403, amendment F). Default: None, and an Ibis query over a connection's tables is refused.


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


#### merge()


The weighted tables `a` and `b` added up by the merge [plan](io.Stored.md#sverify.io.Stored.plan)


Usage

``` python
merge(plan, schema, a, b, *, keep)
```


(`sverify._state.Merger`: its tables are [MERGE_A](engines.parts.MERGE_A.md#sverify.engines.parts.MERGE_A) and [MERGE_B](engines.parts.MERGE_B.md#sverify.engines.parts.MERGE_B)), run on the store's engine: the result as the store's state with `keep`, else an Arrow table. Either operand may be an Arrow table instead of the store's state: a run's result before it is kept, or the empty table a first consolidation merges with (#4279). Raises [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) where the engine refuses the plan.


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


[rows](io.Fact.md#sverify.io.Fact.rows) as the store holds a table that keeps only the columns `keep`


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


#### widen()


[rows](io.Fact.md#sverify.io.Fact.rows) (an expanded state of pruned rows, [prune](engines.Runtime.md#sverify.engines.Runtime.prune)) with every column


Usage

``` python
widen(rows, schema)
```


of [schema](Node.schema.md#sverify.Node.schema), a column [prune](engines.Runtime.md#sverify.engines.Runtime.prune) dropped as NULL: here, [rows](io.Fact.md#sverify.io.Fact.rows) as they are.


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


[with_keys](engines.Runtime.md#sverify.engines.Runtime.with_keys) leaves out.


------------------------------------------------------------------------


#### write_files()


The rows of the weighted state [rows](io.Fact.md#sverify.io.Fact.rows), each as many times as its


Usage

``` python
write_files(rows, schema, directory)
```


weight, written by the engine as Parquet files in `directory`, which it creates and which must not exist: a sink's files (#3746, ruling 449). The files take [schema](Node.schema.md#sverify.Node.schema)'s columns and types, NOT NULL where its fields are, and Iceberg's field ids where its fields' metadata has `PARQUET:field_id`. Returns the files written. Default: None, and a sink writes the Arrow tables through delta-rs or pyiceberg.
