# How it works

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

For using sverify, start with [Getting started](../examples/examples.md) and [Tasks](../examples/tasks.md). [Proofs](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md) maps the proofs: each module's job, and the theorems each guarantee rests on.

``` python
import ibis
import sverify as sv
from ibis import _

con = sv.connect()
con.create("orders", ibis.schema({"id": "int64", "customer": "string", "amount": "int64"}),
           [(2, "bob", 5), (3, "cy", 50)])
```

``` bash
# skip: builds or tests the repository, which needs elan and takes minutes
lake build                                                  # proofs + CLI
poe test-golden                                             # golden tests for the CLI
```

The core package depends on Lean core alone. Mathlib is used only by the separate [`float-bounds/`](float-bounds.md) project.


# Checking real plans

`substrait-check` reads any Substrait JSON plan, shows it in readable form, and reports what was proved about it:

``` python
from sverify.engines.plan import substrait_json

plan = substrait_json(con, "select id, amount * 2 as doubled from orders where amount > 10")
open("plan.json", "w").write(plan)
```

``` text
$ .lake/build/bin/substrait-check plan.json
Emit [1, 2]                    ← output columns: id, doubled
  Project +[($0 * 2)]          ← append amount * 2
    Filter (10 < $0)           ← amount > 10
      Emit [2, 0]              ← read only (amount, id)
        Read orders
tables: orders(3)
arity: 2
well-formed: yes               ← every column reference exists (a check proven correct)
incremental: yes               ← a proven update plan exists
roundtrip: ok                  ← writing the plan back out reproduces it
rows (0):                      ← named tables carry no data here, only their schema
```

Columns are referred to by position, as in Substrait: `$0` is the first column.

`substrait-check plan.json` reads a Substrait plan in protobuf-JSON form. The plan can come from [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify)'s Ibis producer or its SQL lift, or from another Substrait producer (Substrait 0.77). The checker then takes three steps:

1.  It translates the plan into the formal `Rel` model, or rejects anything outside the fragment (exit 1).
2.  It decides whether the plan is well formed, and checks that the root's output names match the output arity (exit 2 if ill-formed). The proofs show this decision equals the formal one ([Proved theorems](proved-theorems.md)).
3.  It evaluates the plan. Named tables carry a schema and no rows (arity from `baseSchema`), so only `VirtualTable` data produces output rows.

``` text
$ substrait-check tests/fixtures/virtual_left_join.json
Emit [0, 4]
  Project +[IF IS_NULL($3) THEN "unknown" ELSE $3]
    LeftJoin ($1 = $3)
      Values[3] 3 row(s)
      Values[1] 2 row(s)
arity: 2
well-formed: yes
rows (3):
  (1, "ada")
  (2, "unknown")
  (3, "ada")
```

The checker accepts the model's fragment. [`core/Sverify/Core/Rel.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/Rel.lean) lists its operators. The coverage table under [What is supported](https://github.com/AlexanderNenninger/sverify/blob/main/docs/coverage.md) probes the fragment from the Ibis side. The catalogue's [`features.toml`](https://github.com/AlexanderNenninger/sverify/blob/main/catalogue/features.toml) records it per feature. Function calls are matched by name in `extensions`, and the checker rejects anything else.

The CLI also reports whether the plan is in the incremental fragment (`isIncremental`, which the proofs show equals the formal definition). It also reports whether writing the plan back out as JSON and re-parsing it gives the same plan (`roundtrip: ok`).

The parser ([Parse.lean](https://github.com/AlexanderNenninger/sverify/blob/main/frontend/Sverify/Frontend/Parse.lean)) and writer ([Write.lean](https://github.com/AlexanderNenninger/sverify/blob/main/frontend/Sverify/Frontend/Write.lean)) are trusted, unproved code. The proofs are about `Rel`, so a parser bug would make the CLI check the wrong plan. The golden tests in `tests/fixtures` guard against that. The `df_*.json` fixtures are real plans that DataFusion's Substrait producer (`datafusion==51.0.0`) wrote for the Ibis pipelines in `sverify_dev/examples.py`, before sverify stopped planning SQL with DataFusion (#211). They stay as static golden inputs ([`tests/fixtures/README.md`](https://github.com/AlexanderNenninger/sverify/blob/main/tests/fixtures/README.md)). The other fixtures are hand-written.


# How incremental views work

`python/` holds [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify). Sverify maintains query results incrementally on DuckDB (the default) or Polars, with delta plans that the checker derives. A node's [refresh](../reference/Node.refresh.md#sverify.Node.refresh) runs an incremental view (`sverify.incremental`, internal):

``` python
import ibis
import sverify as sv
from sverify.incremental import IncrementalView
from sverify.io import Changes

con = sv.connect()          # Arrow tables; plans run on DuckDB
orders = ibis.table({"id": "int64", "customer": "string", "amount": "int64"}, name="orders")
customers = ibis.table({"name": "string", "city": "string"}, name="customers")
con.create("orders", orders.schema(), [(1, "ada", 30)])
con.create("customers", customers.schema(), [("ada", "Paris")])
query = orders.join(customers, orders.customer == customers.name).select(orders.id, customers.city)
view = IncrementalView(con, query, "v")
view.apply({"orders": Changes(inserts=[(3, "bob", 7)], deletes=[(1, "ada", 30)]),
            "customers": Changes(inserts=[("bob", "Rome")])})
assert view.rows() == view.recompute()
```

The query can be an Ibis expression or a SQL string. A node's view reads its sources, or the stored nodes it reads, as the view's base tables.

An incremental view works in three steps:

1.  The query becomes a Substrait plan. An Ibis expression goes through the vendored [Ibis producer](#the-ibis-producer), and a SQL string through sverify's own [SQL lift](#the-sql-lift).
2.  `substrait-check --delta` compiles the plan into its delta plan and applies the weight-column encoding. It checks that the plan is incremental and well formed, then prints one Substrait plan.
3.  For each change batch, [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) registers the change tables `t$delta`: the rows plus `__weight` = ±1. It runs the delta plan as one query on the connection's engine. It then sums the weights per row and merges the result into the view. A k-way join's delta plan is one `UNION ALL` of its 2^k − 1 terms.

sverify reserves `$` in table names for the tables a refresh makes: `t$delta`, the state of a view and the others. A source or view whose name holds a `$` is refused where it is registered (#4647).

`python/tests/test_incremental.py` is a differential test with `hypothesis`. After random batches of inserts and deletes, the maintained view must equal the query recomputed from scratch. The test runs every pipeline in `sverify_dev/examples.py`: filters and projections, inner joins, self-joins, `UNION ALL`, cross products, and a filter-join-compute chain. It also runs one plain-SQL query, so the SQL entry point stays covered.


## Connections and scans

`sv.connect(engine=...)` gives a [Connection](../reference/engines.Connection.md#sverify.engines.Connection). A connection holds three things:

- the Arrow tables (`con.create`, `con.put`, `con.get`);
- the engine that plans run on;
- Ibis tables bound to the Arrow tables (`con.table(name)`).

The Ibis tables go through an in-memory Ibis DuckDB backend that views the Arrow tables. So Ibis's own `.to_pyarrow()` works, and contracts find a table's data. Tables store their doubles as the portable profile reads them ([doubles under the portable profile](#doubles-under-the-portable-profile)).

On DuckDB, sverify holds a Delta or Iceberg source as a scan ([sverify._scan.Scan](../reference/engines.Scan.md#sverify.engines.Scan)). A scan records the data files sverify keeps after its own pruning and the schema. It also records the source's filter, and the rows that deletion vectors or position delete files remove, by file and row position. DuckDB reads the scan as a view over `read_parquet`. The Ibis backend views the same files, so the table never passes through Python.

DuckDB casts the scan's columns to the types it gives the Arrow schema, and a column that no file has is NULL. Doubles are read as the portable profile has them. That also keeps DuckDB from trusting Parquet's NaN-free statistics ([`upstream/bugs/DD-4.json`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/DD-4.json)). The other engines get the table as Arrow: `con.rows`, or an engine other than DuckDB, reads the scan into Arrow.

A refresh holds the table as the files of the new version, after DuckDB checks that the batch's deletes are in the old files. If those files were vacuumed, the views reading the table are recomputed on the new snapshot. `python/tests/test_io_native.py` compares both paths at every version and through refreshes.


## View state

An incremental view's state is a weighted table: its rows, each once, with their number of copies (`sverify._weighted`). Where the state is kept depends on the engine:

- On DuckDB, DuckDB holds the state between refreshes, and the view's rows are a DuckDB view of it. The state is a `Resident` table in DuckDB's table store. That table is in the process's one DuckDB database, which the engine and every connection's Ibis backend share.
- On Polars and Spark, the state is a list of Parquet parts that the engine writes and reads (`sverify._parts`).

On every engine, one plan adds up states and changes (`sverify._state.Merger`), and `substrait-check` checks that plan. The plan takes the union of two weighted tables and groups it by every column. It sums the weights and leaves out the groups of weight 0. Each engine's lowering groups rows as the portable semantics compares them, so the merge gives the same state on every engine (`python/tests/test_state.py` runs it on each).

Two kinds of view have no merge plan:

- a view with an opaque column (binary or map), which no plan groups by ([D67](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d67-opaque-columns-a-kind-with-no-operations));
- on DuckDB, a view with a struct column, which DuckDB's lowering refuses ([\#94](https://github.com/AlexanderNenninger/sverify/issues/94)).

For these, the refresh adds the states up in the driver's memory, not on the engine. It compares an opaque column's values only for sameness, so the state holds the view's rows and counts (ruling 438). When the refresh builds such a view's state, it says so with a [SverifyWarning](../reference/errors.SverifyWarning.md#sverify.errors.SverifyWarning) that names the column. On DuckDB, Polars and a local Spark session the refresh goes on. On a Spark cluster or Spark Connect session the view is refused, since its whole state would pass through the driver. Spark refuses a view with a map column on any session: Spark compares no map values, and a delete or a sink's merge looks the state's rows up by every column. To keep such a state on the engine, leave the column out of the maintained view and join it back by key downstream.

On DuckDB, a refresh changes a view's state in place, at the cost of the change (the store's [apply](../reference/engines.Store.md#sverify.engines.Store.apply)). The refresh looks up the state rows equal to a row of the change, with a null-safe equality join on the canonical values. It adds the change to them with the merge plan and replaces them. One DuckDB transaction does this for every view, so a failed commit changes no view. The state still holds each row once with its weight.

A view is merged in full when something reads its new contents before the commit: a view recomputed on the new tables, or the audit. Each view keeps a log of its changes for the sinks that have not written them yet. A sink writes their sum (`IncrementalView.changes_since`), so no old state is kept.

On Polars and Spark, a refresh writes the change as a new part and leaves the state's other parts where they are. The state then stays out of the Python process (#1329). Sverify adds the parts up, with the same merge plan, in three cases:

- when something reads the table (the view's rows, a sink, [rows()](../reference/io.Fact.md#sverify.io.Fact.rows));
- when a change deletes a row;
- when the rows added since the last sum are as many as the sum holds, or there are more than 16 parts.

These rules keep the files on disk within about twice the added-up state. A refresh that only inserts costs the change.

On Polars, with a state of 2 or 8 million rows, inserting 100,000 rows takes 0.1 s at either size. A refresh that deletes a row takes 0.4 s and 1.6 s. The first read of the table after four inserts takes 0.2 s and 0.5 s ([\#1712](https://github.com/AlexanderNenninger/sverify/pull/1712)).

On Spark each change is a Spark job that writes Parquet. A refresh therefore costs more than it did while the driver held the state. On a local session, four inserts of a quarter of the rows each into a filter view take about 2.9 times as long (17.3 s against 6.0 s for 2 million rows). The driver peaks at 525 MB where it peaked at 708 MB, and for 8 million rows at 1104 MB where it peaked at 1849 MB ([\#1680](https://github.com/AlexanderNenninger/sverify/pull/1680)).

On Spark, inserting 100,000 rows into a built state takes 1.0 s at 2 or 8 million rows. A refresh that deletes a row takes 2.8 s and 9.3 s. The first read of the table after four inserts takes 2.9 s and 10.1 s. On both engines, a read after every refresh and a refresh that deletes a row each pay the merge over the whole state.

`SVERIFY_STATE_LOCATION` names where the parts are kept: a directory, or on Spark a URI that the driver and every executor read and write. Polars refuses a URI ([Environment variables](../examples/how-to-command-line.md#environment-variables)). sverify doesn't write into that location directly. Each process keeps its parts in a run directory of its own inside it, `run-<host>-<pid>-<id>`, and removes that directory at exit. While the process runs, it holds a lock on a file in its run directory. A process that crashes leaves its run directory behind, and the system frees its lock. In a directory, the next process to start on the same host removes every run directory of that host whose lock no process holds. Three exceptions:

- Under a URI there is no lock. Delete the run directories of processes that have ended yourself, for example with a lifecycle rule on the bucket. A Spark Connect session can't delete files, so there a process that ended normally leaves its parts too.
- Windows has no `flock`, so nothing is swept there. The run directory is named `unlocked-run-<host>-<pid>-<id>`.
- Where the lock fails, as it can on a network drive that has run out of locks, the run directory has that same name, and no process sweeps it. If such a process crashes, delete its run directory yourself.


## Sinks

A sink's first write, and every write that replaces its rows, commits Parquet files that the node's engine writes (the runtime's [write_files](../reference/engines.Store.md#sverify.engines.Store.write_files)). DuckDB, Polars and Spark each write the state in a new directory of the table's, cast to the sink's schema with its NOT NULL columns and Iceberg's field ids. The state never comes back to the Python process. Before the commit, the engine checks the rows against each constraint the sink adds, by the guarantee's plan, and the footers' NULL counts give the NOT NULL columns. A refused write removes its files.

A change, on DuckDB, is written by DuckDB too (`sverify_duckdb.sink`, its runtime's [sink_writer](../reference/engines.Store.md#sverify.engines.Store.sink_writer)): the rows the change inserts, cast to the sink's schema. To find the rows a change deletes, DuckDB joins the sink's scan to the deleted rows by the model's row equality. The scan carries each row's file and position, and the join takes one position per deleted copy. On Polars and Spark a change goes through delta-rs and pyiceberg, since it is the size of the change.

Sverify then commits the files:

- For Delta, it commits add and remove actions in one transaction, with the transaction `(app_id, epoch)`. The files holding deleted rows are rewritten without them.
- For Iceberg, it commits a data file with the table's field ids and a position delete file, in one snapshot.

The statistics come from the files' footers: row and NULL counts always, and a column's bounds only where the engine's Parquet writer fact says its footers bound the values (`<engine>-parquet-writer`). Spark's footers give NaN as a double's maximum, so a Spark-written sink has no double bounds. DuckDB's footers take -0.0 and 0.0 as one value, while readers that skip files order the two apart, so a DuckDB-written sink has no double bounds either.

Readers of the sink's change feed see the rewritten files as deleted and added, which nets to the change. `python/tests/test_io_engine_sinks.py` writes the same nodes through DuckDB, and through delta-rs and pyiceberg. It compares the tables after every refresh, and the statistics both record.

Other engines read what the sinks write (#861). `python/tests/test_io_sink_readers.py` writes a merged, a maintained and a replaced table in each format. Each of these readers reads the rows the writes call for:

- delta-rs and pyiceberg;
- DuckDB's `delta_scan` and `iceberg_scan`;
- sverify's own sources.

The contract record survives each library's own maintenance. `python/tests/test_delta_dat.py` reads the Delta Acceptance Testing suite through [DeltaSource](../reference/io.DeltaSource.md#sverify.io.DeltaSource).

Spark's own readers are outside these tests. Sverify pins pyspark 4.3. On Maven Central (2026-11-21), the newest delta-spark, 4.4.1, builds against Spark 4.2. The newest iceberg-spark-runtime, 1.12.0, builds against Spark 4.1 ([\#2140](https://github.com/AlexanderNenninger/sverify/issues/2140)).


## Doubles under the portable profile

The core has IEEE's doubles, with both zeros and signed NaNs. Each profile chooses how to read them ([core, profiles and engines](core-and-profiles.md)).

The portable profile compares doubles as users expect from SQL (PostgreSQL, DuckDB, Spark, Snowflake). In it, −0.0 equals 0.0, and every NaN is one NaN, equal to itself and above `inf` (`ONE_ZERO`, `ONE_NAN`, `NAN_IS_NAN`, NaN `GREATEST`). `-0.0 >= 0` is TRUE, and `GROUP BY`, `DISTINCT`, joins, partitions and sorts put the two zeros together, and all NaNs together.

Elsewhere a zero and a NaN are each one [class](../semantics/portable-semantics.md#equivalence-classes): an engine may return either zero and any NaN, and every proof covers each member. Each engine is made to agree:

- DuckDB, Polars, Snowflake and Spark already compare this way. Ibis queries on a connection run on DuckDB, so they agree too.
- [Report.to_substrait](../reference/Report.to_substrait.md#sverify.Report.to_substrait) writes each double operation `x` for other consumers as `if is_nan(x + 0.0) then NaN else x + 0.0` (ST-4), which gives every NaN the same sign and payload.


## The Ibis producer

Ibis expressions become Substrait directly, without SQL. `sverify/ibis_substrait` is [ibis-substrait](https://github.com/ibis-project/ibis-substrait), vendored and ported to Ibis 12. Upstream is Apache 2.0 and was last released for Ibis 9. The producer writes the functions and encodings the Lean parser reads. Each operation means what [the Ibis frontend](../semantics/portable-semantics.md#the-ibis-frontend) says, with Ibis's type promotions written as explicit casts. That makes plans typed: `qty > amount` compares as doubles.

The port fixes upstream's mistakes:

- integer `/` divided integers;
- `where=` filters were dropped;
- sorts were always `NULLS FIRST`;
- promotions could cast a double down to an integer;
- timestamp literals were read in local time.

Anything outside the model raises [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError). `python/tests/test_ibis_substrait.py` checks every proved coverage case against DuckDB running Ibis's own SQL on random tables. It skips the cases where DuckDB's SQL computes something else (`coverage.NO_DUCKDB_SQL`).

A few operations have no node of their own:

- Memtables and `ibis.literal(…).as_table()` become virtual tables.
- Table-level `fill_null` becomes a `COALESCE` per column, as Ibis rewrites it.
- A sort by an expression projects the key, sorts and drops it.
- SQL strings (`t.alias("v").sql(…)`) are compiled by sverify's SQL lift and spliced in, with reads of the alias replaced by its plan.
- `INTERSECT ALL` and `EXCEPT ALL` number the copies of each row (`ROW_NUMBER() OVER (PARTITION BY` every column`)`). They then semi- or anti-join on the rows and their numbers. That keeps min(m, n) or max(m − n, 0) copies: SQL's meaning, as DuckDB computes it.

Ibis writes a `LIMIT` that is not an integer as a subquery over the table, and sverify refuses it.

A correlated `[NOT] EXISTS` subquery in a filter becomes a semi (anti) join on the subquery's condition. A correlated scalar subquery can reduce with `count`, `sum`, `mean`, `min` and `max`. Its table is filtered by equalities of its columns with the outer table's, as in `t.filter(t.amount > p.filter(p.name == t.name).amount.mean().as_scalar())`. The subquery becomes a left join with those aggregates grouped by its keys, as the SQL lift's does. That gives one row per key, so each outer row is kept once. A key with no rows reads NULL, or 0 for `count`, as the subquery does ([\#3119](https://github.com/AlexanderNenninger/sverify/issues/3119), [\#813](https://github.com/AlexanderNenninger/sverify/issues/813)). Other correlated subqueries are refused. A filter against a mean of doubles runs on an engine only as an exact compare, `x * COUNT(y) > SUM(y)`, correlated or not ([the doubles' threshold rule](float-bounds.md#what-a-postcondition-on-a-double-asks-of-the-route)).

Uncorrelated subqueries go into the plan as Substrait subquery expressions. The checker lifts them into joins (`liftSubquery` in `frontend/Sverify/Frontend/Parse.lean`):

- A scalar subquery is a left join on `TRUE`. The checker accepts it only where the derived keys prove at most one row (an aggregate without groups, `LIMIT 1`).
- `x IN (subquery)` outside a filter's conjuncts is a left join with the subquery's distinct values plus a count of its `NULL`s. That gives SQL's three-valued answer.
- `EXISTS` compares a `COUNT(*)` with 0.


## The SQL lift

SQL strings are DuckDB's SQL, and they go through sverify's own lift (`sverify.sql_lift`). SQLGlot parses the query and resolves its names against the input tables. The lift then writes a Substrait plan in which every choice that DuckDB's SQL leaves implicit is explicit: casts, output types, function options and sort directions. The lift reads a subset of SQL and refuses the rest.

The parser also reads encodings that other producers write:

- typed function names (`add:date_iday`);
- CHAR and VARCHAR literals;
- window functions inside expressions (`ROW_NUMBER() OVER (…) - 1`), hoisted into a window;
- [is_true](../reference/sql.Dialect.md#sverify.sql.Dialect.is_true);
- timestamps at precision 0.

The parser checks the argument kinds a signature names.


## Engines

Plans come from the Ibis producer or sverify's SQL lift. They run on DuckDB (the default), [Polars](https://pola.rs) or Spark ([the engines](../semantics/stability.md#engines)). You pick one with `engine="polars"` on `node.refresh`, `sv.connect` or `sverify.engines.run(con, node.internal_plan, "polars")`. The tables stay in `con` and are handed to the engine as Arrow. Contracts take `engine=` for their runtime checks on data too:

``` python
view = IncrementalView(con, query, "by_engine", engine="duckdb")

@sv.transform(ensures=[_.amount < 100], on_unproved="check", check_engine="duckdb")
def passthrough(orders): ...
```

[Engine profiles](engine-profiles.md#the-translations-today) gives each engine's translation, what it pins, how it is tested and its known gaps.

Some parts are trusted: the parser and writer, the glue, the translators, each engine's execution and the size hypothesis. Golden tests, round trips and the differential tests cover them. [What is trusted](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md#what-is-trusted) lists each.


# How the results are checked

- Proofs: `lake build` re-checks every theorem. The main ones say that the update plan computes exactly the change to the result, and that running it with the weight-column encoding gives that result. See [Proved theorems](proved-theorems.md).
- Randomized testing: `uv run pytest` generates random tables and random batches of inserts and deletes, including NULLs and duplicates. After every batch it checks that the maintained result equals a full recompute. This covers the parts the proofs don't: the JSON translation, the Python glue and the engine itself.


# What is proved

[Proved theorems](proved-theorems.md) lists what `lake build` re-checks for each guarantee: contracts, composition, runtime errors, incremental view maintenance and table formats. [Proofs](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md) maps each guarantee to its module.


# Where an engine evaluates an expression

A runtime error depends on which rows an engine evaluates an expression on, and engines evaluate more than the plan says. Sverify assumes the following:

- A filter or join condition may run on its input's rows before the filters below it.
- `AND`, `OR` and `COALESCE` evaluate every argument.
- A `CASE` evaluates a branch only on the rows that take it.
- Each part of a condition that always runs may run on the rows of the join inputs it reads alone, even when another input is empty. DuckDB's filter pushdown and hash joins do this (#1484).

The header of [`Safety.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Safety.lean) states these assumptions. The checker proves that it reports every issue they allow, on every order of the ties ([the runtime-error theorems](proved-theorems.md#runtime-errors)).


# Modelling choices

[How the model holds a plan](../semantics/portable-semantics.md#how-the-model-holds-a-plan) describes how the Lean model represents and evaluates a plan. It covers positional schemas, bags as lists, the parser's rewrites, overflow, strings, elementary functions and time.


# Prior work to build on

[Prior work](prior-work.md) credits the work sverify builds on, the formal semantics of SQL in Coq and Lean among it, and compares sverify with related tools.
