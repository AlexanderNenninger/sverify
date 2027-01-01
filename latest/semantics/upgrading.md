# Upgrading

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

Each breaking change of a release has a migration note below: what to write in its place, with an example. [The changelog](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/docs/CHANGELOG.md) lists the changes. Before 1.0 a name may go in any release. From 1.0 on a name goes only after a deprecation, and its note appears here in the release that deprecates it ([Deprecations](stability.md#deprecations)). Each release's last section names the engine fact or upstream record behind its soundness fixes.


# From 0.13.2 to 0.13.3

0.13.3 fixes wrong results of 0.13.2 and changes no API. Upgrade all packages of sverify together, since each pins the exact version: `pip install -U 'sverify[duckdb]'`, and `sverify-dbt` or `sverify-snowflake` if you use them.


## Column-mapped Delta sinks

On a Delta table for which another tool has switched on column mapping (`delta.columnMapping.mode`), a [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) now stops with a `DeltaError` if it has to replace the rows, for example after you change the query. With deltalake 1.8.0, earlier releases replaced them ([\#6906](https://github.com/AlexanderNenninger/sverify/issues/6906)). Write the changed query to a new table. A node whose query stays the same goes on.

If you changed a query on such a table with deltalake 1.8.0 and refreshed it on DuckDB, look for `NULL` in the columns that the change added or renamed. Without any, the table is right, and refreshes go on. If you find some that the query can't give, write the node to a new table: a refresh may leave them in rows that don't change. If the change added a column that is never `NULL`, such as a `COUNT(*)`, the next refresh stops with "Non-nullable column … is missing" instead, and the node needs a new table too.


## Delta sinks with deletion vectors

If another tool deleted rows of a [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink)'s table between two refreshes of one process, with `delta.enableDeletionVectors` on, and the node runs on DuckDB, check the table for rows stored twice and for deleted rows that came back ([\#6909](https://github.com/AlexanderNenninger/sverify/issues/6909)). They stay after the update. Write the node to a new table to get rid of them.

A new table is computed from the source alone. With [arrives_within](../reference/arrives_within.md#sverify.arrives_within), final buckets whose rows the source no longer has exist only in the old table: keep it, and read those buckets from it, without the duplicates and the rows you had deleted. If you deleted the rows for good, delete them from the old table again, and `VACUUM` it.


## Snowflake SQL that needs parentheses

A Snowflake query, or a dbt model on Snowflake, with `IS` beside a comparison is refused until you write the parentheses ([\#6920](https://github.com/AlexanderNenninger/sverify/issues/6920)): `(a = b) IS NULL`, or `a = (b IS NULL)`. A dbt test on Snowflake with such a condition in an argument or its [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) is no longer proved, and dbt runs it as before. The same goes for `a = b not in (true, false)` or `a = b = c`, on Snowflake and on Spark.


# From 0.13.1 to 0.13.2

0.13.2 fixes wrong results of 0.13.1 and changes no API. Upgrade all packages of sverify together, since each pins the exact version: `pip install -U 'sverify[duckdb]'`, and `sverify-dbt` or `sverify-snowflake` if you use them.


## Some stated tolerances are no longer proved

A query that states `floats="exact"` or a tolerance for a sum, a mean or a variance of doubles can go from proved to unproved, and its run is then refused ([\#6654](https://github.com/AlexanderNenninger/sverify/issues/6654)). This affects `semantics="duckdb"` and, under every semantics, such a sum used as a group key or held in a list. If the report names a tolerance that holds, state that one. Otherwise state `floats="plan"`, which claims nothing about that column.


## A renamed time bucket column, or a removed [arrives_within](../reference/arrives_within.md#sverify.arrives_within), stops the refresh

If you rename or drop the time bucket column of a node with [arrives_within](../reference/arrives_within.md#sverify.arrives_within), such as `hour` to `h` or to a count per day, and its sink already holds final buckets, the refresh now stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) and writes nothing ([\#6666](https://github.com/AlexanderNenninger/sverify/issues/6666)). Before, the node was computed again. It also stops if you remove [arrives_within](../reference/arrives_within.md#sverify.arrives_within) in the same step. Keep the earlier name in the node and rename the column where you read the sink, or write the node to a new sink and keep the old one as the record.

With `on_violation="quarantine"`, removing [arrives_within](../reference/arrives_within.md#sverify.arrives_within) also stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) if the refresh would change a final bucket. 0.13.1 went on and could lose the bucket.


## Wrong rows that are already stored

The upgrade computes no stored table again. A deleted row that DuckDB kept ([\#6604](https://github.com/AlexanderNenninger/sverify/issues/6604)) or a wrong count from Polars ([\#6605](https://github.com/AlexanderNenninger/sverify/issues/6605)) stays until a source of the node next changes. Rows that a Polars query without an aggregate lost, such as `t.select(k=ibis.literal(1))`, can stay missing after that too. Check the table with `refresh(audit=True)`, which stops with an [AuditError](../reference/errors.AuditError.md#sverify.errors.AuditError) if it is wrong. To have the table right at once, write the node to a new sink and keep the old one. sverify doesn't look for final buckets that have already left a sink.


# From 0.13.0 to 0.13.1

0.13.1 fixes wrong results of 0.13.0 and changes no API. Upgrade all packages of sverify together, since each pins the exact version: `pip install -U 'sverify[duckdb]'`, and `sverify-dbt` or `sverify-snowflake` if you use them.


## `dbt build` runs more tests

sverify-dbt no longer lists these tests in `sverify_proved`, because they can fail in the same `dbt build`. Write the selector again with `sverify-dbt check . --selectors` before the next build.

| Tests | How to bring the skips back |
|----|----|
| Of models that read a seed or a snapshot ([\#6491](https://github.com/AlexanderNenninger/sverify/issues/6491)) | On DuckDB, for a seed: `full_refresh: true` and a type in `column_types` for each column of its CSV ([materializations](../dbt/dbt-reference.md#materializations)) |
| Of models that read a [source](../reference/io.Sink.md#sverify.io.Sink.source) over a table the project builds ([\#6511](https://github.com/AlexanderNenninger/sverify/issues/6511)) | Read a model's table with [ref()](../reference/io.Secret.md#sverify.io.Secret.ref). A seed also needs the settings of the first row; for a snapshot there is no way |
| Of models that read a file source, in a project with an `external` model ([\#6525](https://github.com/AlexanderNenninger/sverify/issues/6525)) | None for the model that reads the file. An enforced contract on it, as a table, brings back those of the models after it ([materializations](../dbt/dbt-reference.md#materializations)) |
| All tests of a project with an enabled Python model ([\#6525](https://github.com/AlexanderNenninger/sverify/issues/6525)) | None in 0.13.1 |
| With an argument that sverify-dbt doesn't know ([\#6554](https://github.com/AlexanderNenninger/sverify/issues/6554)) | None; the report names the argument |
| On Snowflake, with `quote_columns: true` and names that aren't in upper case ([\#6541](https://github.com/AlexanderNenninger/sverify/issues/6541)) | Write the names in upper case, if the columns have no quotes |
| On Snowflake, of columns with quoted names that aren't in upper case ([\#6559](https://github.com/AlexanderNenninger/sverify/issues/6559)) | None in 0.13.1 |


## A restart can stop over a table with too many rows

An earlier release may have stored more rows than an `ensures` or [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) such as `sv.max_rows(3)` allows, or two rows with one `sv.unique` key ([\#6285](https://github.com/AlexanderNenninger/sverify/issues/6285), [\#6453](https://github.com/AlexanderNenninger/sverify/issues/6453)). The first restart after the upgrade then raises and writes nothing. Look at the sink's table, for example with `SELECT count(*)`. Then raise the limit, or write the node to a new sink. If the node reads another node's sink, write both nodes to new sinks.


# From 0.12.2 to 0.13.0

Most jobs need three things: the extra for their engine, a default engine if two are installed, and on Spark one more setting in a session of their own. Read [what the first refresh does](#what-the-first-refresh-does) before you upgrade a job that stores tables.


## Install the extra for your engine


### SQL and DuckDB need the `duckdb` extra

`pip install sverify` no longer brings `sverify-duckdb`, which reads SQL ([\#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)). If you use DuckDB, or write a query or a condition as SQL, upgrade with the extra:

``` bash
pip install -U 'sverify[duckdb]'
```

Name the extra in your `requirements.txt` or `pyproject.toml` too. Without it, `sv.sql`, a SQL query given to [verify](../reference/verify.md#sverify.verify), a condition such as `"amount > 0"`, `semantics="duckdb"` and `report.to_sql` raise [EngineMissingError](../reference/errors.EngineMissingError.md#sverify.errors.EngineMissingError), an `ImportError` that says what to install. `pip install -U sverify` alone leaves the old `sverify-duckdb` installed, and `pip check` fails.

Nothing changes for:

- Ibis expressions with Ibis conditions under the portable semantics, which verify in the plain install;
- `sverify[polars]`, `sverify[spark]`, `sverify[snowflake]` and `sverify-dbt`, whose usual install commands still bring the reader for SQL.

[sverify.odcs.read](../reference/odcs.read.md#sverify.odcs.read) works in the plain install. The rules it reads are SQL conditions, so verifying with them needs `sverify[duckdb]`.

If you pass `extras` to the check action, such as `extras: delta`, and your pipelines use SQL, add `duckdb`: `extras: duckdb,delta`.


### Catch [EngineMissingError](../reference/errors.EngineMissingError.md#sverify.errors.EngineMissingError) where no engine is installed

If your code catches the `ValueError` that `sv.connect()`, or a run without an [engine](../reference/io.Stored.md#sverify.io.Stored.engine), raised where no engine is installed, catch [sverify.errors.EngineMissingError](../reference/errors.EngineMissingError.md#sverify.errors.EngineMissingError), an `ImportError`, in its place ([\#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)). A `SVERIFY_ENGINE` that names no engine, and several engines with none chosen, still raise `ValueError`.

``` python
import sverify as sv
from sverify.errors import EngineMissingError

try:
    con = sv.connect()
except EngineMissingError as e:
    print(e)  # names the extra to install
```


### Install the package of each engine that a call names

Install the package of each engine your calls name, even where nothing runs ([\#6015](https://github.com/AlexanderNenninger/sverify/issues/6015)). Where it is missing, a check under `semantics="duckdb"` and an Ibis table bound to a DuckDB, Polars or Snowflake backend now raise [sverify.errors.EngineMissingError](../reference/errors.EngineMissingError.md#sverify.errors.EngineMissingError):

``` bash
pip install sverify-duckdb
```

`sverify-duckdb` installs without DuckDB itself, so a CI machine that runs no queries can still check plans under DuckDB's rules. Unbound Ibis tables (`ibis.table(...)`) under the portable semantics need no engine package.


## Name the default engine

A call that names no engine (`sv.connect()`, [Node.refresh()](../reference/Node.refresh.md#sverify.Node.refresh), `sverify refresh` without `--engine`) used to run on DuckDB. With DuckDB and Polars both installed, such a call now raises an error that names them. The `polars` extra installs both: `sverify[polars]` brings DuckDB with it. With DuckDB alone, nothing changes. Set the engine once, to `duckdb` as before or to `polars`:

``` bash
export SVERIFY_ENGINE=duckdb
```

Or name it in the call: `sv.connect("duckdb")`, `node.refresh(engine="duckdb")` or `sverify refresh --engine duckdb` ([\#5003](https://github.com/AlexanderNenninger/sverify/issues/5003)).


## Set these in a session of your own

A session that sverify opens itself already has the settings below.


### Spark: exclude `InferFiltersFromConstraints`

Sverify refuses every run on a Spark session of your own that doesn't exclude the optimizer rule `InferFiltersFromConstraints`, with an [EngineSettingsError](../reference/errors.EngineSettingsError.md#sverify.errors.EngineSettingsError). The rule evaluates a filter on a join key for rows that the join drops, so a proved plan could stop with an arithmetic overflow ([\#5151](https://github.com/AlexanderNenninger/sverify/issues/5151)). Add it to the session's list before the run:

``` python
spark.conf.set(
    "spark.sql.optimizer.excludedRules",
    spark.conf.get("spark.sql.optimizer.excludedRules", "")
    + ",org.apache.spark.sql.catalyst.optimizer.InferFiltersFromConstraints",
)
```


### Spark 4.3.0: a `UNION ALL` in a join can stop with a `ClassCastException`

Spark 4.3.0 can stop with a `ClassCastException` that names `UnionExec.children`. It happens where a `UNION ALL` of small tables in memory is one side of a broadcast join without an equality, and the aggregate above reads no column of the union. No wrong rows come of it, and tables in Parquet files aren't affected. Sverify's own session can stop too. If you meet it, turn off broadcast joins in a session of your own, and pass that session:

``` python
spark.conf.set("spark.sql.autoBroadcastJoinThreshold", "-1")
```


### DuckDB: leave `ieee_floating_point_ops` on

Sverify refuses every run on DuckDB while its setting `ieee_floating_point_ops` is off, also for a plan without doubles. Before, most plans ran with a warning. The setting is on by default. If you turned it off, turn it on again before the run:

``` sql
SET GLOBAL ieee_floating_point_ops = true
```


### DuckDB: one S3 directory, one set of credentials

A scan raises `RuntimeError` while another scan with other credentials is attached to the same S3 directory, to one inside it or to one around it. DuckDB could read either with the other's secret ([\#6238](https://github.com/AlexanderNenninger/sverify/issues/6238)). Give both sources one [Storage](../reference/io.Storage.md#sverify.io.Storage), or run them one after the other.


### Snowflake: two parameters stop a run

Sverify refuses every run on a Snowflake session of your own where `DEFAULT_NULL_ORDERING` isn't `LAST` or `TIMESTAMP_TYPE_MAPPING` isn't `TIMESTAMP_NTZ`, also for a query that isn't written in Snowflake SQL. Before, such a run went ahead: the first parameter only warned, and the second wasn't checked. Both have these values by default. If yours differ, set them back before the run:

``` sql
ALTER SESSION SET DEFAULT_NULL_ORDERING = 'LAST', TIMESTAMP_TYPE_MAPPING = 'TIMESTAMP_NTZ'
```

A connection that sverify opens itself needs nothing.


### Snowflake: lift the result limit

Sverify refuses every run on a Snowflake session of your own where `ROWS_PER_RESULTSET` isn't 0, Snowflake's default. Before, such a run went ahead. If your account, user or session sets a limit, lift it before the run:

``` sql
ALTER SESSION SET ROWS_PER_RESULTSET = 0
```

A connection that sverify opens itself needs nothing.


## What the first refresh does

The first refresh with this release computes some stored nodes again. [started](../reference/types.StageRefresh.md#sverify.types.StageRefresh.started) in the refresh's report says why: `sverify changed what this plan computes`, with the issue, or `the plan changed`. For a source of your own without [restore](../reference/io.Source.md#sverify.io.Source.restore), it can say `could not resume from …: s no longer keeps v1 (latest: v2)`. The nodes concerned are in the notes of this group, and in the notes further down that say so. Every other node resumes.


### When the first refresh stops

A node that is computed again reads its sources in full, and its sink is written in full. The refresh stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept), and writes nothing, in two cases:

- The node drops its final time buckets, and one of them may exist only in the table: see [Nodes with final time buckets](#nodes-with-final-time-buckets).
- The node reads a source that may forget rows, such as [from_query](../reference/io.from_query.md#sverify.io.from_query), and a stored row isn't in the new result. A corrected row looks the same as a lost one, so this stops also where the source still has every row.

Write such a node to a new sink, and keep the old table until you've compared the two ([Move a node to a new sink](../examples/how-to-time-buckets.md#move-a-node-to-a-new-sink)).

If two jobs refresh the same node with final time buckets at the same moment, and its sink is new or another program has changed it, one of them can stop with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) and advise a new sink, although the table is right. Run it again; no new sink is needed ([\#6469](https://github.com/AlexanderNenninger/sverify/issues/6469)). This is new in 0.13: 0.12.2 goes on in both cases.


### Nodes with final time buckets

A node with final time buckets ([`arrives_within`](../examples/how-to-time-buckets.md)) that this release doesn't compute differently resumes as before. If this page says that a node is computed again, its first refresh computes it at the source versions that its table recorded, and replaces the table. This includes the final buckets, and works while the sources still have all their rows.

The refresh stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept), and writes nothing, if a final bucket may exist only in the table:

- The table's record counts rows of final buckets that the source has deleted, or can't say how many.
- Sverify 0.11 or earlier wrote the record, so it doesn't name the final buckets. If a later release has refreshed the table since, the count can still be unknown.
- A source no longer has the recorded version, for example after a vacuum, and the table has a final bucket.
- An Iceberg source's column names were used again ([\#5732](https://github.com/AlexanderNenninger/sverify/issues/5732)), and the table has a final bucket.

Write the node to a new sink, and keep the old table as the record. The new sink holds only what the sources still have.

A node that also reads a source that forgets rows, such as [from_query](../reference/io.from_query.md#sverify.io.from_query), has a second reason to stop: a stored row is missing from the new result.


### Nodes that 0.12.2 refreshed, and are computed again

A node that 0.12.2 has refreshed resumes, unless its query is one of these. A condition that sets rows aside (`on_violation="quarantine"`) counts as part of the query. The stored rows were right, except where the entry says otherwise.

- A query that divides, if its node runs on Polars and a `DOUBLE` occurs in the query: in a column of a table it reads, used or not, in a cast or in a constant. Dividing integers with `/` counts, since it casts them to `DOUBLE`. Polars rounded a quotient by a constant differently from DuckDB and Spark, in its last digit ([\#5996](https://github.com/AlexanderNenninger/sverify/issues/5996)). A query on Polars with `percent_rank` or `cume_dist` is touched too: over a single partition their last digit could be off, so that a filter such as `p <= 0.7` lost or kept a row wrongly ([\#6039](https://github.com/AlexanderNenninger/sverify/issues/6039)). On DuckDB and Spark such a node resumes. If Polars stored the table and you now refresh it on another engine, write to a new sink: a refresh of the old one can stop with `changes delete rows that are not in the inputs`.
- A query that divides narrower integers at 64 bits, as in `a::BIGINT // b` over `INTEGER` columns, also where its rows were right ([\#5552](https://github.com/AlexanderNenninger/sverify/issues/5552)). A Substrait plan whose 64-bit integer arithmetic states `overflow` as `SILENT` or `SATURATE` over narrower operands counts too.
- A query with a `CASE`, `if`, `nullif`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) or [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) of a constant and an untyped `NULL`, as in `CASE WHEN a = 1 THEN NULL ELSE '007' END` next to a subquery, and an Ibis `nullif` with a `NULL` of another type than the column, such as `t.a.nullif(ibis.null("float64"))` over an integer column ([\#5504](https://github.com/AlexanderNenninger/sverify/issues/5504)).
- A query with `x NOT IN (SELECT …)`, with `x IN (SELECT …)` as a column, or with a number beside an untyped `NULL` next to a subquery. Its rows were right and stay the same.
- An Ibis query that computes on integers with a constant such as `0.1`, or sums a column that holds such a constant ([its note](#integers-with-a-constant-such-as-01-are-exact)). Rows can change.
- A query that makes a column of `NULL`s and reads it beside a value of another type ([its note](#a-typed-null-in-a-result-column-keeps-its-type)). DuckDB and Spark could store a wrong value.
- A query over a source with a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) ([its note](#a-sources-where-is-read-in-utc)). Rows can change on a host outside UTC.
- A query named in one of the other notes of this group, or in a note further down that says its node is computed again.


### Nodes that 0.12.1 or earlier refreshed last

If you skip 0.12.2, its list of queries applies to you as well: see [Some stored tables are computed again](#some-stored-tables-are-computed-again) in the section on 0.12.2, which also says which of these tables can hold wrong rows and how to tell.


### Lists, structs and maps from a source of your own

A node over a source of your own without [restore](../reference/io.Source.md#sverify.io.Source.restore) is computed again once if that source has a list, struct or map column, also if the query doesn't read the column ([\#6086](https://github.com/AlexanderNenninger/sverify/issues/6086)). [started](../reference/types.StageRefresh.md#sverify.types.StageRefresh.started) says `could not resume from …: s no longer keeps v1 (latest: v2)`. The refresh after that one resumes. A source with plain columns only resumes at once.


### Tables with a column named like one of sverify's own

An earlier release may have stored wrong rows for a node if

- its query outputs a column named `__sverify_file` or `__sverify_pos` ([\#5801](https://github.com/AlexanderNenninger/sverify/issues/5801));
- it reads a Delta table that is partitioned by a column named `file`, which DuckDB read wrong ([\#5801](https://github.com/AlexanderNenninger/sverify/issues/5801)), or was when the node last read it;
- a table it reads, a step of its query or its output has a column named `__lo`, `__hi`, `__olo` or `__ohi` ([\#5807](https://github.com/AlexanderNenninger/sverify/issues/5807)), or named `__weight` ([\#5870](https://github.com/AlexanderNenninger/sverify/issues/5870)).

The names count in any case, so `FILE` is one of them. The first refresh with this release computes such a node again, also if its rows are right or another engine stored them. [started](../reference/types.StageRefresh.md#sverify.types.StageRefresh.started) in the refresh's report says `sverify changed what this plan computes`, with the issue. The next refresh resumes as usual.

Upgrade and refresh first if you want to rename such a column in a step of your query. Afterwards nothing shows the old name. If you have renamed it already, run `refresh(audit=True)` once, which raises [AuditError](../reference/errors.AuditError.md#sverify.errors.AuditError) if the stored rows differ.

The refresh can [stop](#when-the-first-refresh-stops) where rows could be lost.


### Decimals of different places in a [union](../reference/engines.parts.Backend.md#sverify.engines.parts.Backend.union) or a `CASE`

A stored node counts as changed if its Ibis query has a [union](../reference/engines.parts.Backend.md#sverify.engines.parts.Backend.union) or a `CASE` whose decimal inputs differ in decimal places, such as a column beside a product of decimals or the remainder of one. Its stored rows can be wrong ([\#5715](https://github.com/AlexanderNenninger/sverify/issues/5715)). Its next refresh computes it again, or stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) where [only the table has a row](#when-the-first-refresh-stops). A [union](../reference/engines.parts.Backend.md#sverify.engines.parts.Backend.union) of columns with the same decimal places keeps its plan, and SQL nodes don't change.


### A regular expression with a dash at the edge of a class

A stored node is computed again once if its Ibis query calls `re_search`, `re_extract` or `re_replace` with a `-` that starts or ends a character class, as in `t.phone.re_search("^[a-z0-9-]+$")`. Sverify now stores that pattern as `[a-z0-9\-]`, which matches the same text, so the node's plan reads as changed. Its sources are read in full at the first refresh, and its sink is written in full. SQL nodes don't change ([\#4656](https://github.com/AlexanderNenninger/sverify/issues/4656)).


### SQL joins on a second key with a function

A stored node is computed again once at its first refresh if its SQL joins on a second key with a function, in the `ON` of a join or in a correlated `EXISTS` or `IN`: [trim](../reference/sql.Dialect.md#sverify.sql.Dialect.trim), `ltrim`, `rtrim`, `||`, `length`, [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace), `coalesce`, `nullif`, or a cast of a number to a double or to text. An example is `t JOIN u ON t.f = u.f AND trim(t.s) = trim(u.s)`. Its rows are the same, and the join is hashed from then on. You don't have to change anything ([\#5467](https://github.com/AlexanderNenninger/sverify/issues/5467)).


### Windows and aggregates that may choose among ties refresh as a whole

A node that may choose among tied rows, such as a window whose `ORDER BY` may leave ties or an aggregate with `arbitrary()`, no longer recomputes only the groups or partitions a batch touches. Each refresh with new data computes it as a whole, because the kept rows could stop matching the input. This also holds for a window whose data has no ties, if sverify can't tell: the key that shows it has to be declared. On a table of a million rows, a refresh after one deleted row took 0.14 s instead of 0.07 s on DuckDB, and 0.12 s instead of 0.07 s on Polars.

To recompute only the touched partitions of a window again, end the window's `ORDER BY` in a key, and declare the key with `sv.unique` if you haven't:

``` python
@sv.transform(requires={"readings": [sv.unique("device_id", "ts")]})
def with_previous(readings):
    w = ibis.window(group_by="device_id", order_by="ts")
    return readings.mutate(previous=readings.temperature.lag(1).over(w))
```

`node.status()` names a node that this concerns: "no touched groups: it may choose among tied rows".


### Repair: a CHECK constraint that was dropped while a job ran

A node that reads a Delta table with a CHECK constraint under a filter or a join may hold wrong rows if the constraint was dropped or loosened while a job of 0.12.2 or earlier ran, or after it, and rows that it would have refused arrived since ([\#5710](https://github.com/AlexanderNenninger/sverify/issues/5710)). Sverify doesn't look for them in a stored table. To repair such a sink, write the node to a new sink, and keep the old table until you've compared them: the new sink reads every source in full, as it is now, so it doesn't have rows that a source has lost. This release no longer uses a CHECK constraint to skip rows.


### Repair: a source of your own that lost its first batch

A source of your own that returned a record batch reader, or an Arrow stream, from its first [read()](../reference/odcs.read.md#sverify.odcs.read) and declared no `schema=` could store a table without the rows of that first batch ([\#5728](https://github.com/AlexanderNenninger/sverify/issues/5728)): every release with sources of your own had this. Sources with `schema=`, [from_query](../reference/io.from_query.md#sverify.io.from_query), the file sources and [from_frame](../reference/io.from_frame.md#sverify.io.from_frame) are not affected. To check a table, refresh with `refresh(audit=True)`: the audit compares the source's batches with its table read again in full, and stops with an [AuditError](../reference/errors.AuditError.md#sverify.errors.AuditError) where they differ.

To repair a table, upgrade. A source without [restore](../reference/io.Source.md#sverify.io.Source.restore) is computed again at its next restart, with no change on your side. A source with [restore](../reference/io.Source.md#sverify.io.Source.restore) resumes from the sink's record, so write its node to a new sink and keep the old table as the record.


## A refresh stops where only the sink has a row

[SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) is a `ValueError`, and its code is `sink_kept`, where it was [error](../reference/types.Issue.md#sverify.types.Issue.error) ([\#5979](https://github.com/AlexanderNenninger/sverify/issues/5979)). Import it from `sverify.errors`. A job that compares the code compares it with the new one.


### A recomputed node that lacks a stored row

A refresh after a restart can raise [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) where it replaced the sink's rows before. This concerns a node that reads a source whose old rows can go without sverify seeing a delete: a [from_query](../reference/io.from_query.md#sverify.io.from_query) query with a cursor, [from_files](../reference/io.from_files.md#sverify.io.from_files), or a [Source](../reference/io.Source.md#sverify.io.Source) of your own with [restore](../reference/io.Source.md#sverify.io.Source.restore). If the node is computed again and a stored row isn't in the new result, nothing is written.

That now includes a query that you changed, which used to be replaced with a warning. A changed query over such a source usually needs a new sink, as a changed measure or a new column changes the stored rows. Write the node to a new sink to compute it from what is left, and keep the old one as the record. To go on at the same place, move the old table away and refresh again.

A job that went on until now can stop, and then stops at every refresh: one whose node reads both such a source and a Delta or Iceberg table, if rows of the table were updated and a vacuum then removed the files of the version that the job had read. sverify can't tell an updated row from one that the source no longer returns. Write the node to a new sink, and keep the old table until you have compared the two. To avoid the stop, keep the table's old files (Delta's retention, an Iceberg table's snapshots) for longer than the job ever goes without a refresh.

If the message names a condition without a stable text, state the condition as an Ibis deferred (`_.amount >= 0`) or SQL before the source purges any rows.


### New rows for a group whose source rows are gone

A restarted job over a [from_query](../reference/io.from_query.md#sverify.io.from_query) source, or one of your own with [restore](../reference/io.Source.md#sverify.io.Source.restore), can now stop with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept): new rows change a stored group, and the source no longer returns all the rows it was computed from. Before, the group was replaced by what was left. Have the query return every row of a group that can still change, or write the node to a new sink. To find groups that an earlier version has replaced already, compare the sink with the rows from before the purge; the source can't show them any more ([Sources whose old rows are purged](../examples/how-to-custom-io.md#sources-whose-old-rows-are-purged)).

A node with final time buckets that resumes on rows sverify 0.11 stored isn't compared, and its report says so: a double that 0.11 rounded would look like a purged row. Write it to a new sink to have this check.


### Nodes refreshed one by one over a shared source

If you refresh the nodes of one job one by one over a shared [from_query](../reference/io.from_query.md#sverify.io.from_query) source, each now goes on from its own record after a restart ([\#5358](https://github.com/AlexanderNenninger/sverify/issues/5358)). A node still stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) in two cases. If a row that the job had read has left the source before that node's turn, give the node a source object of its own, or refresh the nodes together with `sv.group`. If a new row changes a group that lost rows, neither helps: have the query return every row of a group that can still change, or write the node to a new sink ([Sources whose old rows are purged](../examples/how-to-custom-io.md#sources-whose-old-rows-are-purged)). The changelog of 0.12.2 says that `sv.group` doesn't help there. That holds for 0.12: upgrade before you rely on it.

If you wrote a source with [restore](../reference/io.Source.md#sverify.io.Source.restore), check that its `read(since)` starts at `since`. sverify can now call [restore](../reference/io.Source.md#sverify.io.Source.restore) between two reads, on a copy that shares your consumer or connection. A [read](../reference/odcs.read.md#sverify.odcs.read) that goes on from where a consumer stands would read rows again, and a sink would store them twice.


### Files that were removed after they were read

If a file that [from_files](../reference/io.from_files.md#sverify.io.from_files) had read was removed, such as moved to an archive, a restart computed each stored node again from the files that were left, and the table lost the rows of that file. The node now goes on from its stored rows. A file that you renamed or moved inside the directory counts as removed and as new, and its rows are stored twice. A restart no longer repairs that, so archive files outside the directory. A file that went to a subfolder of its folder, such as `archive/`, raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept), also while the job runs. If the whole directory moved, a restart raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept); give the source the old directory, or write to a new sink. If you removed a file to have its rows leave the table, write the node to a new sink instead, or move the old table away and refresh again.

Without the file, sverify can't build a node again: new rows for a group that has rows of the file raise [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept), and `refresh(audit=True)` raises [AuditError](../reference/errors.AuditError.md#sverify.errors.AuditError). New rows also raise [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) in a join whose other side lost a file, a filter over groups and an average of a stored group. Each names the files. Put them back to go on ([Files that were read and removed](../examples/how-to-custom-io.md#files-that-were-read-and-removed)).


### Nodes that read a node that has moved

A refresh can now stop where 0.12 replaced a sink without a message: if a node reads a stored node that has moved to a new sink, and a stored row is missing from its new result. It raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept), writes nothing, and names the ways on. Write that node to a new sink too, and keep the old table until you have compared the two ([Move a node to a new sink](../examples/how-to-time-buckets.md#move-a-node-to-a-new-sink)). New data that changed one of its rows stops it as well ([\#5249](https://github.com/AlexanderNenninger/sverify/issues/5249)).

If you upgrade from 0.11 and change a node on a [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) in the same step, the stored rows are compared with the new result, and the refresh stops if one is missing. That holds for any change of the query and for a node that now reads a table in memory. To avoid it, refresh the node once as it was, and change it afterwards. A query in SQL that groups by a time bucket is compared also if you didn't change it: 0.11 recorded only a digest of the plan, which can't tell it from one that you have just rewritten. It stops only where a fix since 0.11 corrects one of its rows ([\#5250](https://github.com/AlexanderNenninger/sverify/issues/5250), [\#5252](https://github.com/AlexanderNenninger/sverify/issues/5252)).


### Checks over stored rows keep every time bucket

A node over a source with [`arrives_within`](../examples/how-to-time-buckets.md) that checks `sv.rows_per`, `sv.non_overlapping` or `sv.references` with `on_unproved="check"` now keeps every time bucket, since the check needs the stored rows. Such a node resumes from a table of an earlier release. If its source then deletes the rows of a final bucket, or no longer has the version that the table was computed from, the refresh stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) and writes nothing. Write the node to a new sink, and keep the old table until you have compared them: it may hold buckets whose rows the source no longer has.


### Quarantined rows in the count of expired rows

Up to 0.12, a sink's record counted a row as expired if quarantine set it aside after its time bucket was final ([\#5890](https://github.com/AlexanderNenninger/sverify/issues/5890)). The count stays in the record. So after a change of the node's plan, the first refresh can stop with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) ("the sources expired … of their rows") although the source still has every row. No stored row is wrong. If you know that the source is complete, write the node to a new sink, and keep the old table until you've compared them.


### [arrives_within](../reference/arrives_within.md#sverify.arrives_within) on another time column

If you move a node's [arrives_within](../reference/arrives_within.md#sverify.arrives_within) to another column and its sink holds final buckets of the earlier one, the refresh raises [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) and writes nothing ([\#5866](https://github.com/AlexanderNenninger/sverify/issues/5866)). A late row could replace a final row before. Put [arrives_within](../reference/arrives_within.md#sverify.arrives_within) back on the earlier column, or write the node to a new sink.


## Queries that need a bound or a cast


### Casts of doubles to `INTEGER` and narrower

A cast of a double to `INTEGER`, `SMALLINT` or `TINYINT`, such as `CAST(round(x) AS INTEGER)`, needs a bound that fits the type. A plan whose bound is wider was [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) and is now [unproved](../reference/Report.unproved.md#sverify.Report.unproved), since a value outside the range stops the run on the engine ([\#5501](https://github.com/AlexanderNenninger/sverify/issues/5501)). A plan that states no bound on `x` was [unproved](../reference/Report.unproved.md#sverify.Report.unproved) already.

| The cast | The bound you state | Now |
|----|----|----|
| `CAST(floor(x) AS SMALLINT)`, also in a `WHERE` | `x BETWEEN 0 AND 1000000` | [unproved](../reference/Report.unproved.md#sverify.Report.unproved) |
| `CAST(round(x) AS INTEGER)` | `x BETWEEN 0 AND 1e10` | [unproved](../reference/Report.unproved.md#sverify.Report.unproved) |
| `CAST(round(x * 100) AS INTEGER)` | `x BETWEEN 0 AND 1e10` | [unproved](../reference/Report.unproved.md#sverify.Report.unproved) |
| `CAST(round(SUM(x)) AS INTEGER)` | `x BETWEEN 0 AND 1000000`, at most a million rows | [unproved](../reference/Report.unproved.md#sverify.Report.unproved) |
| `CAST(round(x) AS SMALLINT)` | `x BETWEEN 0 AND 100` | [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved), as before |

Change one of these:

- State the bound your data keeps, if it fits the type: `requires={"t": ["x BETWEEN -32768 AND 32767"]}`. Sverify checks it before the run.
- Cast to a wider type that your bound fits: `INTEGER` for values up to 1000000, `BIGINT` for values up to 1e10.
- Keep the rows outside the range and give them NULL: `CASE WHEN x BETWEEN -32768 AND 32767 THEN CAST(floor(x) AS SMALLINT) END`. The column is a `BIGINT` then, where 0.12.2 gave a `SMALLINT` ([\#6447](https://github.com/AlexanderNenninger/sverify/issues/6447)). To keep the narrow type, state a bound or clamp the value. A table that 0.12.2 stored has a `BIGINT` column already.
- Clamp them: `CAST(floor(least(greatest(x, -32768), 32767)) AS SMALLINT)`. This changes the result without a message: 40000 becomes 32767, and so does NaN; NULL becomes -32768.

A stored node with such a cast is computed again once, at its first refresh.


### Casts of doubles to a wide decimal

The bound of a cast to a wide decimal has to stay below the type's edge, where DuckDB stops ([\#5502](https://github.com/AlexanderNenninger/sverify/issues/5502)). `CAST(x AS DECIMAL(38, 10))` with `x BETWEEN 0 AND 1e28` was [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) and no longer is. State a bound below the edge:

``` python
sv.verify(
    "SELECT CAST(x AS DECIMAL(38, 10)) AS d FROM t",
    tables={"t": {"x": "float64"}},
    requires={"t": ["x BETWEEN 0 AND 9.999999999999997e27"]},
)
```

Other precisions have the same edge. The error's hint proposes a bound that fits.


### A `RANGE` window over an integer key in Ibis

An Ibis window with a [range](../reference/engines.parts.PartsState.md#sverify.engines.parts.PartsState.range) frame and an offset over an integer key, such as `ibis.range_window(preceding=1, following=0, order_by="k")`, is no longer proved without a bound on the key, since the run can overflow at the end of the key's type. State the bound your keys have, such as `requires={"r": [_.k.between(0, 1_000_000)]}`; the report suggests one.

A stored node with such a window is computed again once, since its plan has the new check. Its sources are read in full at the first refresh, and its sink is written in full ([\#5721](https://github.com/AlexanderNenninger/sverify/issues/5721)).

The refresh can [stop](#when-the-first-refresh-stops) where rows could be lost.


### A `RANGE` window inside `CASE`, `AND` or `OR` in SQL

A SQL window with a `RANGE` frame and an offset over an integer key now needs a bound on the key also where the query reads the window's value only on some rows: in a `CASE` branch, or after an `AND` or `OR`. `CASE WHEN qty BETWEEN 0 AND 1000 THEN count(*) OVER (ORDER BY qty RANGE BETWEEN 2 PRECEDING AND CURRENT ROW) END` was proved, but DuckDB computes the frame on every row, and a key at the end of its type stopped the run. State the bound your keys have, such as `requires={"t": ["qty BETWEEN 0 AND 1000"]}`, or filter the rows in a subquery below the window.

A stored SQL node with any such frame, in a `CASE` or not, is computed again once, since the check has another place in its plan. Its sources are read in full at the first refresh, and its sink is written in full ([\#6399](https://github.com/AlexanderNenninger/sverify/issues/6399)).

The refresh can [stop](#when-the-first-refresh-stops) where rows could be lost.


### Conditions over an earlier step need an `ensures`

A pipeline of several transforms can stop with [VerificationError](../reference/errors.VerificationError.md#sverify.errors.VerificationError) where 0.12 proved it ([\#5685](https://github.com/AlexanderNenninger/sverify/issues/5685)). 0.12 took some bounds from Ibis's type of an earlier step's column, which can be too small for the values. If the bound is true, state it in the `ensures` of the step that computes the column:

| The later step | 0.12 took for granted | State in the earlier step |
|----|----|----|
| `ensures=[_.v <= 100_000]` over `v = quantity * rate`, an `int8` and a decimal | `v` has the digits of the decimal | `ensures=[_.v <= 100_000]` |
| `v.sum()` or `v.mean()` over `v = x + d`, a double and a decimal | `v` is a decimal, so never infinite | `ensures=[_.v.between(0, 2e6)]` |

The earlier step proves the bound from its own [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), such as `_.rate.between(0, 1)`. Arithmetic, casts and other aggregates over such a sum of a double and a decimal need the same bound as `v.sum()`. Comparisons with a column, sums of decimals and arithmetic on integers need no change.

A call also stops with [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) if its input is a plain Ibis expression that sverify can't read, such as one with `t.s.hash()`, and that expression computes a decimal column. sverify can't tell how many digits the column needs. Compute the decimal column in a `sv.transform` of its own first, and add the hash to its result.

A decimal column that such an expression only reads doesn't stop the call: through filters, sorts, samples, joins, group keys, `min`, `max`, and unions of decimals with the same number of places. Any other operation on the column, such as `fill_null`, counts as computing it. Do it in the `sv.transform` too, or leave the column out with [drop](../reference/engines.Connection.md#sverify.engines.Connection.drop).

A table that an earlier release stored may hold a row that breaks a condition this release no longer proves, or a value that a checked run would have refused. The stored values are the ones the query gives, so a node resumes as before and isn't computed again for this. To test a condition on the table, count the rows that break it, for example `SELECT count(*) FROM low WHERE NOT (p <= 0)`.

One kind of node is computed again once, at its first refresh, though its stored values are right: one with arithmetic over a [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) or [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) of two decimal types, or of a decimal and an integer, such as `greatest(e, d) * greatest(e, d)`. Its plan now has the wider type ([\#5908](https://github.com/AlexanderNenninger/sverify/issues/5908)). The refresh can [stop](#when-the-first-refresh-stops) where rows could be lost.


### The order of lists and structs under `semantics="duckdb"`

A plan that orders lists or structs (`<`, `<=`, `>`, `>=`, `BETWEEN`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least)) under `semantics="duckdb"` is no longer proved, and its run is refused. Its result was the portable one, NULL where a NULL element decides the order, and not DuckDB's. To keep that result, verify the plan with `semantics="portable"`, the default:

``` python
report = sv.verify(query)
```


### Rounded doubles in roots, logarithms and divisors under `semantics="duckdb"`

Under `semantics="duckdb"`, a plan is [unproved](../reference/Report.unproved.md#sverify.Report.unproved) where a sum, a mean or a statistic of doubles goes into a call that DuckDB's rounding can push out of range: `sqrt`, `ln` and the other logarithms, `asin`, `acos`, `pow`, a divisor, or a cast and the arithmetic on it. The error's kind is `own_raise`, and it names the call ([\#5309](https://github.com/AlexanderNenninger/sverify/issues/5309)). Clamp the argument:

| No longer proved | Write |
|----|----|
| `sqrt(0.1 - AVG(x))`, with every `x` at most `0.1` | `sqrt(greatest(0.1 - AVG(x), 0))` |
| `1.0 / d`, where `d` is such a value | `1.0 / greatest(d, 1e-300)` |
| `CAST(ceil(m) AS TINYINT)`, where `m` is the mean of an `x BETWEEN 0 AND 127` | `CAST(ceil(least(m, 127)) AS TINYINT)` |

You can also ask first in a `CASE` or with `NULLIF`, or state bounds in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) that keep the value clear of the edge. A `SUM` or an `AVG` may need a row cap, `sv.max_rows`, as well.


### A `SUM` over rows or values that a rounded double picks

A run under an engine's own semantics raises [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) where the report assumes that a `SUM` fits its type, and a rounded double decides which rows or values it adds up: `SUM(n)` over the group with the smallest `SUM(x)`, or `SUM(CASE WHEN a > 1 THEN n END)` over an `AVG(x) AS a`. The check and the run could each see other rows ([\#5272](https://github.com/AlexanderNenninger/sverify/issues/5272), [\#5615](https://github.com/AlexanderNenninger/sverify/issues/5615)). State bounds that rule the overflow out:

``` python
report = sv.verify(
    "SELECT SUM(CASE WHEN a > 1 THEN n END) AS s "
    "FROM (SELECT k, AVG(x) AS a, MAX(n) AS n FROM t GROUP BY k)",
    tables={"t": {"k": "int64", "x": "float64", "n": "int64"}},
    requires={"t": ["n BETWEEN 0 AND 1000000", sv.max_rows(1_000_000)]},
    semantics="duckdb",
)
```

To run without the check, pass `on_inferred="warn"`.


### A sort by a double under `semantics="substrait"`

Under `semantics="substrait"`, a plan that sorts by a double is no longer proved, since Substrait leaves NaN's place in the order open ([\#5626](https://github.com/AlexanderNenninger/sverify/issues/5626)). Verify it under the portable semantics, the default, or sort by a column of another type:

``` python
report = sv.verify(expr)  # was semantics="substrait"
```

Under the other semantics such a plan can move from [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) to `tested` evidence. Its result stays the same. The checker also refuses a Substrait plan that calls `list_contains` or `list_position` where either argument may hold a double, and a sort by a struct on Polars raises [RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError).


### A Substrait plan that mixes types in one column

A plan whose `CASE`, `UNION`, `coalesce`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) or list has values of different types is refused, also where they are decimals with different numbers of places ([\#5715](https://github.com/AlexanderNenninger/sverify/issues/5715)). Sverify's SQL and Ibis front ends write the casts themselves, so this concerns plans that another producer wrote. The error names both types and the cast: have the producer cast each value to that type, such as `DECIMAL(9, 2)` and `DECIMAL(12, 3)` to `DECIMAL(12, 3)`.


## Ibis: `float32` columns and decimal constants

0.12.2 already refuses some computations on a `float32` constant's column, or on [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least), `clip` and `first` of `float32` columns. These notes hold for every such form. One cast helps in nearly all of them: `t.f.cast("float64")`.


### Comparing a `float32` column with a constant

An Ibis expression that compares a float32 column with a constant can give other rows. The constant is rounded to single precision and compared there, as Ibis does on DuckDB. Before, the column was widened to a double, so `t.f == 0.1` never held ([\#5483](https://github.com/AlexanderNenninger/sverify/issues/5483)). SQL queries are not affected. To keep the old result, cast the column:

``` python
t.filter(t.f.cast("float64") > 0.1)
```

A float32 constant with an exponent is a double to DuckDB too, so `t.f == ibis.literal(1e-05, "float32")` finds no row now. Write `ibis.literal(1e-05).cast("float32")`.

A stored node with such a comparison counts as changed. Its next refresh computes it again, or stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) where [only the table has a row](#when-the-first-refresh-stops). A node that had the cast already has the plan 0.12 wrote, and resumes.


### Arithmetic on a `float32` column

Ibis expressions that compute on a float32 column stop with an [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError), which shows the same expression with the cast to write ([\#5507](https://github.com/AlexanderNenninger/sverify/issues/5507)):

| Stops | Write |
|----|----|
| `t.f / 2`, also `//` and `%` | `t.f.cast("float64") / 2` |
| `t.f + 0.1`, also `-` and `*` with such a constant | `t.f.cast("float64") + 0.1` |
| `t.f.fill_null(0.0).sum()`, also `mean`, `var`, `std`, `median` | `t.f.cast("float64").fill_null(0.0).sum()` |
| `t.f.clip(lower=ibis.literal(1e-05, "float32"))`, a bound with an exponent | `t.f.cast("float64").clip(lower=1e-05)` |
| `t.f > t.n * 0.1`, or beside a column that holds a constant | `t.f.cast("float64") > t.n * 0.1` |

`t.f.sum()` alone, and the other statistics of a float32 column, were refused before and still are. The same cast helps.

`t.f.fill_null(0.1)` still runs, and so do `coalesce`, `ifelse`, [cases](../reference/testing.cases.md#sverify.testing.cases), [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) and [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) with a constant. The constant is rounded to single precision now, so 0.1 comes out as 0.10000000149011612. To keep it exact, cast the column first: `t.f.cast("float64").fill_null(0.1)`.

A stored node resumes once the cast is written, since its plan is then the one 0.12 wrote without it. Without the cast, a node with a filled constant counts as changed: its next refresh computes it again, or stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) where [only the table has a row](#when-the-first-refresh-stops).


### Computing on a `float32` that a function returns

A query that computes on a `float32` value returned by [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least), `any_value` (Ibis's `arbitrary`), `first`, `last`, [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode), `arg_min`, `arg_max` or `quantile_disc` stops with an [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError). Cast the value to `float64` ([\#5576](https://github.com/AlexanderNenninger/sverify/issues/5576)):

| Stops | Write |
|----|----|
| `ibis.greatest(t.f, t.g) * 2.5` | `ibis.greatest(t.f, t.g).cast("float64") * 2.5` |
| `t.f.arbitrary()`, then `sum`, `mean` or `round` of it | `t.f.arbitrary().cast("float64")` |
| `t.l[0].round(2)` of an `array<float32>` | `t.l[0].cast("float64").round(2)` |
| `any_value(f)::DECIMAL(9, 2)` in SQL | `any_value(f)::DOUBLE::DECIMAL(9, 2)` |

`min` and `max` of a `float32` column were refused here before. Returning, comparing and grouping by such a value still works without the cast, and so does every `float64` column. In a query over a table with a `float32` column, or that names a `float32` elsewhere, a `float64` field of a struct that has `float32` fields too stops as well, since sverify doesn't know its type. A cast to `float64` doesn't help there, since Ibis drops it. Write the value to a sink of its own as a column, and compute on it in the next node: a node without a sink stores nothing, and the next one is refused too.


### A list of a `float32` column and a constant

`ibis.array([t.f, 0.1])` of a `float32` column `f` and a constant that a `float32` can't hold exactly stops with an [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError). Write `ibis.array([t.f.cast("float64"), 0.1])` ([\#6374](https://github.com/AlexanderNenninger/sverify/issues/6374)).


### Computing on a column that holds a `float32` constant

`round`, `ceil`, `floor`, [abs](../reference/types.Within.md#sverify.types.Within.abs), `-v`, `v ** v` and a cast to `decimal` stop with an [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) on a column that holds a `float32` constant or NULL beside other values, as they do on a table's `float32` column. Cast the column to `float64` first ([\#6122](https://github.com/AlexanderNenninger/sverify/issues/6122)):

| Stops | Write |
|----|----|
| `u.v.round(2)` after `u = a.union(b)`, where `a.v` is a `float32` constant or NULL and `b.v` a `float32` column | `u.v.cast("float64").round(2)` |
| `u.v.round(2)` after `u = t.select(v=ibis.ifelse(t.k < 2, ibis.literal(0.1, "float32"), ibis.null("float32")))` | `u.v.cast("float64").round(2)` |
| `u.v.abs()`, `-u.v`, `u.v.ceil()`, `u.v.floor()` or `u.v ** u.v` on either column | the same with `u.v.cast("float64")` for `u.v` |
| `u.v.cast("decimal(9, 4)")` on either column | `u.v.cast("float64").cast("decimal(9, 4)")` |

A stored node with such a query stops at its next refresh, before it writes, and its table stays as it was. With the cast in the query, the next refresh computes the node again from the rows its sources return now. Over a [from_query](../reference/io.from_query.md#sverify.io.from_query) source that no longer gives a stored row, it stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) and writes nothing: write the node to a new sink then.


### Integers with a constant such as `0.1` are exact

An Ibis expression that computes `+`, `-`, `*` or `%` on integers with a constant written like `0.1` is computed exactly, as Ibis on DuckDB computes it ([\#5616](https://github.com/AlexanderNenninger/sverify/issues/5616)). It was computed in double before, so rows can change: `t.filter(t.n * 0.1 == 0.3)` keeps the row with 3 now.

- To keep the old reading, cast the column: `t.n.cast("float64") * 0.1`. Ibis drops the cast of the product, `(t.n * 0.1).cast("float64")`, since it types that a float64 already.
- A stored node with such an expression counts as changed: its next refresh computes it again, or stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) where [only the table has a row](#when-the-first-refresh-stops). With the column cast, its plan is the one 0.12 wrote, and it resumes.
- An Ibis node that sums a column with such a constant, as in `t.mutate(z=ibis.literal(0.25))` and `z.sum()`, counts as changed too. 0.12.0 and 0.12.1 could store that sum rounded to an integer ([\#6056](https://github.com/AlexanderNenninger/sverify/issues/6056)). The refresh corrects it, and gives "the plan changed" as its reason, where a SQL node names \#6056. Over a [from_query](../reference/io.from_query.md#sverify.io.from_query) source it stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) if the stored sum isn't the right one.
- `median` and [quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile) of such a number, and a list of them, stop with an [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError). The same cast helps.
- The sum of such a number, `(t.n * 0.1).sum()`, can be `proved_with_checks` where it was [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved): a check that the decimal sum fits its type runs with it.
- Two forms are no longer proved, and refused until they are: a constant modulo a column, `0.1 % (t.n + 200)`, and a product with a constant of two decimal places, `t.n * 0.12 * t.n` over an `int64`, which asks for a bound on `n`. The same cast helps, in the modulo of the whole divisor: `(t.n + 200).cast("float64")`.
- A float32 constant, `ibis.literal(0.1, "float32")`, stands for 0.1 beside a double and no longer for 0.10000000149011612. Refused now are its `min` and `max`, its column after a join, in a [union](../reference/engines.parts.Backend.md#sverify.engines.parts.Backend.union) with another such constant or compared with a float32 column, and `ibis.greatest(t.f, ibis.literal(1e-05, "float32"))` used in a later step. Write `ibis.literal(0.1).cast("float32")` for a constant that is a float32 on every engine.
- Polars and Spark compute such a number after a shim, where they needed none: `t.x / (t.n + 0.5)` is `shim` for both in the report, and was `observed` on Polars and `exact` on Spark.
- A stored view that counts distinct values, or groups by such a number, is kept by touched groups, and `distinct()` of one is recomputed and diffed. Its refreshes can read more rows.
- Exact numbers take longer. For 5 million rows, `t.mutate(x=t.n * 0.1)` took 0.15 s on DuckDB and 0.07 s on Polars, where the doubles took 0.03 s and 0.01 s; the sum took 0.05 s and 0.57 s in place of 0.02 s and 0.01 s. The cast of the column gives the old speed.


### Unnested decimals stay decimals

Arithmetic on an unnested decimal in Ibis (`t.unnest("a")`, then `u.a * u.a` or `u.a + 1`) gives a decimal, where it gave a double whose last digits could be wrong. If you kept a result of such a query, run it again. To keep a double column, cast the result: `(u.a * u.a).cast("float64")` ([\#6110](https://github.com/AlexanderNenninger/sverify/issues/6110)).

The next refresh of a stored node with such a query computes it again from the rows its sources return now, and its column becomes a decimal. Over a [from_query](../reference/io.from_query.md#sverify.io.from_query) source it does so only if the source still gives every stored row, with the same value. If a value was rounded or a row is gone, each refresh stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) and writes nothing. Write the node to a new sink then, and keep the old table until you've compared the two. Do the same before you refresh if a stored table may hold final time buckets whose rows are gone.

On an unnested `float32`, `u.a * 0.1` and `u.a.sum()` are refused: cast the column first, as in `u.a.cast("float64").sum()`.


## Queries that are refused


### The order of an `ENUM` column

A SQL query that orders a column declared as an `ENUM` is refused. For the text's order, which sverify proved up to now, cast the column:

``` sql
SELECT max(CAST(status AS VARCHAR)) AS last FROM orders
```

For the `ENUM`'s own order, rank its values:

``` sql
SELECT id FROM orders ORDER BY CASE status WHEN 'open' THEN 1 WHEN 'paid' THEN 2 END, id
```


### `TIME WITH TIME ZONE` columns

A `TIME WITH TIME ZONE` column is refused, where sverify read it as a `TIME` without its offset. Convert it in a view, or in the query that reads the source, for what you do with it:

``` sql
CREATE VIEW shops_v AS
SELECT
  id,
  opens::TIME AS opens_clock,                -- the clock time, as sverify read it before
  CAST(opens AS VARCHAR) AS opens_text,      -- to compare for equality, group or join
  epoch_us(opens::TIME) - 1000000 * extract('timezone' FROM opens) AS opens_order,
  extract('timezone' FROM opens) AS opens_offset
FROM shops
```

`ORDER BY opens_order, opens_offset DESC` is DuckDB's order of the column. If a stored table comes from a query that sorted, compared or joined on such a column, compute it again from the view.


### `sv.equivalent()` where the sign of a zero is open

`sv.equivalent()` tells `-0.0` from `0.0`, and sverify now refuses to run such a contract on an engine that leaves the sign of a zero open: arithmetic on doubles on Polars, and on every engine a `MIN`, a `MAX` and a `DISTINCT` or `GROUP BY` key of doubles. If the sign doesn't matter to you, say so:

``` python
ensures=[sv.equivalent(zeros="canon")]
```

If it does, [fix the zero in an outer query](../examples/how-to-engines-and-sql.md#fixing-a-zeros-or-a-nans-member). A contract without `sv.equivalent` reads both zeros as one and isn't affected.


### `* RENAME` of a name that the star doesn't give

DuckDB SQL refuses a `* RENAME (zz AS y)` where the star gives no column `zz`. DuckDB runs it and renames nothing, and so did sverify up to 0.12. Check the name, or drop it from the list:

``` sql
SELECT * RENAME (amount AS total) FROM orders
```

It also refuses a `* RENAME` of the right table's key under `USING`, which DuckDB passes over and sverify applied. Name the key without its table:

``` sql
SELECT * RENAME (customer_id AS customer) FROM orders JOIN customers USING (customer_id)
```


### `BETWEEN` of two texts and a date

`'2024-02-29' BETWEEN '2024-01-01' AND due` is refused in DuckDB SQL where `due` is a `DATE`, `TIME` or `TIMESTAMP`, as DuckDB refuses to run it ([\#5461](https://github.com/AlexanderNenninger/sverify/issues/5461)). Give the texts their type:

``` sql
SELECT id FROM orders WHERE DATE '2024-02-29' BETWEEN DATE '2024-01-01' AND due
```


### A column list or a `NATURAL JOIN` over a type sverify can't read

A table can have a column of a type that sverify can't read, such as `UUID` or `INTERVAL`. A column list or a `NATURAL JOIN` over it is refused, since the column takes part in both ([\#6382](https://github.com/AlexanderNenninger/sverify/issues/6382)). Name the columns you need in a subquery, and the join's key in `USING`:

| Refused                 | Write                                  |
|-------------------------|----------------------------------------|
| `FROM z r(x, y, w)`     | `FROM (SELECT a, b FROM z) AS r(x, w)` |
| `FROM x NATURAL JOIN y` | `FROM x JOIN y USING (a)`              |

A `NATURAL JOIN` over such a subquery is still refused.

With a `STRUCT` column, both forms are proved and run on Polars, but DuckDB refuses to run them ([\#94](https://github.com/AlexanderNenninger/sverify/issues/94)). The forms on the right run on both. On 0.12.2, `FROM z r(x, y)` over such a table could give another column's values: run such a query again.


### `lag` and `lead` with a default of another type

In Ibis, `t.i.lag(1, 2.5)` over an integer column is refused, and so is an integer default over a date or a timestamp ([\#5903](https://github.com/AlexanderNenninger/sverify/issues/5903)). Write a default of the column's type, or cast the column in an earlier step:

``` python
w = ibis.window(order_by=ibis._.ts)
t.mutate(f=t.i.cast("float64")).mutate(previous=ibis._.f.lag(1, 2.5).over(w))
t.mutate(previous=t.day.lag(1, ibis.date("1970-01-01")).over(w))
```

A default without a fraction, such as `2.0`, still works over an integer column.


### A `NULL` of a struct type

`SELECT NULL::ROW(i BIGINT, j VARCHAR)` no longer runs, and [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) raises [RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError) ([\#6370](https://github.com/AlexanderNenninger/sverify/issues/6370)). Its column had lost the struct type. Leave the column out, or make one `NULL` for each field: `NULL::BIGINT AS i, NULL::VARCHAR AS j`. The same holds for a list of structs.


### Spark SQL: `* EXCLUDE`, `* REPLACE`, `* RENAME` and `* ILIKE`

Spark rejects these, `* EXCEPT` without parentheses, and a comma with nothing after it, and [verify](../reference/verify.md#sverify.verify) now refuses them too ([\#5397](https://github.com/AlexanderNenninger/sverify/issues/5397)). To leave a column out, write `* EXCEPT`. For the others, name the columns:

``` sql
SELECT * EXCEPT (amount) FROM orders        -- was * EXCLUDE (amount)
SELECT id, amount AS total FROM orders      -- was * RENAME (amount AS total)
```


### Spark SQL: two `NULL` columns without a type

`EXCEPT`, `INTERSECT` and a comparison of two untyped `NULL` columns are refused, since Spark doesn't match their `NULL`s ([\#5471](https://github.com/AlexanderNenninger/sverify/issues/5471)). A type on one side is enough:

``` sql
SELECT id, CAST(NULL AS INT) AS n FROM orders
EXCEPT
SELECT order_id, NULL AS n FROM returns
```


### Spark SQL: window functions in `ORDER BY`, and column lists

Three more forms that Spark rejects are refused ([\#3499](https://github.com/AlexanderNenninger/sverify/issues/3499), [\#5437](https://github.com/AlexanderNenninger/sverify/issues/5437)):

| Refused | Write |
|----|----|
| `SELECT id FROM t ORDER BY row_number() OVER (ORDER BY ts)` | `SELECT id, row_number() OVER (ORDER BY ts) AS rn FROM t ORDER BY rn` |
| `(SELECT a, b FROM t) s(x)`, a list shorter than its query | `(SELECT a, b FROM t) s(x, y)` |
| `((SELECT a FROM t) y, u) s` | `(SELECT a FROM t) y JOIN u ON true` |

`row_number()` is an `INT` in Spark, so the query in the first row is proved only with a bound on the table's rows: `requires={"t": [sv.max_rows(2**31 - 1)]}`.


### An integer `RANGE` offset over a key that isn't a number or a date

In DuckDB SQL and Spark SQL, an integer offset of a `RANGE` frame over a timestamp, a time, a text, a boolean or a list is refused ([\#3499](https://github.com/AlexanderNenninger/sverify/issues/3499)). Over a timestamp in DuckDB SQL, write an interval:

``` sql
SELECT count(*) OVER (ORDER BY ts RANGE BETWEEN INTERVAL 1 DAY PRECEDING AND CURRENT ROW) FROM events
```

For other keys, order by a number that you compute first.


### [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) under `semantics="polars"`

Expect [verify](../reference/verify.md#sverify.verify) under `semantics="polars"` to raise [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) for a plan with [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) (Ibis `group_concat`): Polars's `str.join` over no values gives an empty string, where the portable semantics gives NULL. Verify the plan under `semantics="portable"`; a run on Polars is unchanged ([\#6273](https://github.com/AlexanderNenninger/sverify/issues/6273)).


### [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) under `semantics="snowflake"`

Expect [verify](../reference/verify.md#sverify.verify) under `semantics="snowflake"` to raise [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) for a plan with [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) (Ibis `group_concat`): Snowflake's `LISTAGG` over no values gives an empty string, where the portable semantics gives NULL. Verify the plan under `semantics="portable"` ([\#6273](https://github.com/AlexanderNenninger/sverify/issues/6273)).


### A power with a column as its exponent on Polars

A node on Polars whose query has `x ** y`, `pow` or `power` of doubles, where the exponent isn't a constant in the call, stops with an [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) at its first refresh with this release ([\#6045](https://github.com/AlexanderNenninger/sverify/issues/6045)). A constant that the query first puts in a column counts as a column. So does such a power in a condition that sets rows aside (`on_violation="quarantine"`). The stored table stays as it is. An earlier release could stop such a node at a small update.

- If the exponent is always the same, write it in the call, as in `x ** 3.0`.
- Otherwise refresh the node on DuckDB or Spark, into a new sink: the table that Polars wrote can hold other last digits, and a refresh of it there could stop too.


## Column types and names that change


### A typed `NULL` in a result column keeps its type

`SELECT NULL::BIGINT AS c` gives a `BIGINT` column, where 0.12 gave a `TINYINT`. The same holds for `NULL::SMALLINT` and `NULL::INTEGER`, and for `ibis.null("int64")`. If a consumer relies on the narrow type, cast the column. A `NULL` without a type is still a `TINYINT` column. To choose another type, state it where the `NULL` is made: `NULL::VARCHAR`, or `ibis.null("string")`.

A stored node whose query makes a column of `NULL`s and reads it beside a value of another type, as in `t.mutate(n=ibis.null()).select(c=ibis._.n.fill_null("007"))`, is computed again at the first refresh. On DuckDB and Spark, 0.12 stored the number 7 there ([\#5630](https://github.com/AlexanderNenninger/sverify/issues/5630)). If its source has lost rows since, the refresh stops with a [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) error: write the node to a new sink.


### Names that hold `$`, `@` or `:`, and the case of a `USING` key

Sverify reads each table and column name as it is written ([\#6359](https://github.com/AlexanderNenninger/sverify/issues/6359)):

- An input of `sv.sql` that you declare as `main.$o` no longer serves a query of `main.o`. Declare `main.o`.
- `SELECT *` over a table with both `id` and `$id` returns both columns. It was proved with `id` alone. Verify and run such a query again.
- The key of a `JOIN … USING` or a `NATURAL JOIN` keeps the case of its column: `Zq`, where it was `zq`. A sink, a contract or a reader sees the column under that name. To keep the earlier name, write it in the query: `SELECT Zq AS zq`.


## Sources, sinks and quarantine tables


### A precondition that a dropped row breaks

A job whose Delta or Iceberg source holds a row that breaks a precondition, and that an earlier release didn't see because the query drops the row, raises [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) at its next batch, as it does at a restart. Correct the row in the source, or state a looser precondition.


### A required key is checked against stored rows

After a restart, `sv.unique` on a [from_query](../reference/io.from_query.md#sverify.io.from_query) or [from_files](../reference/io.from_files.md#sverify.io.from_files) source is also checked against the rows that the sink holds, if the node passes the key's columns on ([\#6266](https://github.com/AlexanderNenninger/sverify/issues/6266)). A new row with the key of a row that the source has lost raises [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError), or is held or set aside as [on_violation](../reference/ContractedTransform.md#sverify.ContractedTransform.on_violation) says. Before, it was stored beside the old row. To find keys that are stored twice, group the node's table by the key and list the groups with more than one row. Correct the new row in the source, or drop the key from [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) if it no longer holds.


### A source's [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) is read in UTC

A source's [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) on a column with a time zone was read in the host's zone by every path but DuckDB's first read of a Delta source ([\#5677](https://github.com/AlexanderNenninger/sverify/issues/5677)). It is now read in UTC on every path, so the same rows come from any host. Affected: a Delta or Iceberg source with a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) that compares a zoned column with a time without an offset (`ts >= '2026-01-01'`, `year(ts) = 2026`, a cast to `DATE`), read on a host outside UTC. A bound with an offset never depended on the host. Every node over a source with a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) is computed again, since a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) is no part of the plan.

The refresh can [stop](#when-the-first-refresh-stops) where rows could be lost. A node that keeps every bucket loses the rows the source deleted, as with any delete.


### A source's [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) must be about the row alone

A [DeltaSource](../reference/io.DeltaSource.md#sverify.io.DeltaSource) or [IcebergSource](../reference/io.IcebergSource.md#sverify.io.IcebergSource) whose [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) is not a fact about the row alone raises a `ValueError` where the source is built: one that reads the clock or the connection (`now()`, `current_date`, `current_timestamp`), a random value, a window, an aggregate or a subquery; that calls a function DuckDB does not list, such as one of your own, or a DuckDB macro that reads any of these (`ago`, `geomean`); or that has text after the condition (`LIMIT`, `QUALIFY`, a second statement). Move the condition into the node's query, which is computed on every refresh: `DeltaSource(uri, where="ts > now() - INTERVAL 7 DAY")` becomes `t.filter(t.ts.cast("timestamp") > ibis.now() - ibis.interval(days=7))` inside the transform. The node's plan then differs, so its first refresh computes it again. A table built under such a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) lacks the rows it held back. If the source no longer has every row that the table stores, the refresh stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) and writes nothing: write the node to a new sink, and keep the old table until you have compared the two ([\#5740](https://github.com/AlexanderNenninger/sverify/issues/5740)).


### Files with other columns, and doubles rounded to float

A [from_files](../reference/io.from_files.md#sverify.io.from_files) source without `schema=` now raises `ValueError` for a file whose columns, or the fields of whose structs, differ from those of the files it read before. Before, it read the file under the first file's schema: a renamed column was NULL and a new one dropped. A JSON file whose rows leave out an optional key is such a file. Give the source `schema=` to read files that differ, and the next refresh goes on.

A source also raises where a double would be rounded to a float: a Parquet file with a `double` column where the first files had a `float`, also with `schema=`, and a batch whose double doesn't round-trip through a `float` column. Declare the column `double` in the schema, or cast the column in the reader.


### NaN in a float cursor

A [from_query](../reference/io.from_query.md#sverify.io.from_query) source whose `cursor_on` column is a float now raises `ValueError` for a batch with a NaN in it, where the read went on and the NaN row could be lost at a restart. Remove the NaN rows from the query, or give them a number.


### Iceberg columns that were dropped, renamed or added again

A node that reads an Iceberg table is computed again once, at its first refresh, if a column of that table was ever dropped and added again under the same name, or renamed onto another column's old name. Earlier releases may have stored the old column's values there. An [IcebergSink](../reference/io.IcebergSink.md#sverify.io.IcebergSink) did this to its own table when a changed node gave a column another type or made it nullable, so nodes reading such a table are included. Other nodes resume as before. If the table's metadata no longer lists its earlier schemas, for example after an expiry that removed them, sverify can't tell whether a name was used again, and the node resumes too. If you know of such a change, check the node with `refresh(audit=True)`. Don't run 0.12 beside the new release on a node that is computed again: 0.12 takes the new record for another table's and replaces the rows without looking for lost ones.

Rows deleted from the Iceberg table since are gone from the result, as after any refresh. Where the old rows may be the only copy of something, the job stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) and writes nothing: if the node also reads a source that may no longer return its old rows, such as a query with a cursor, and a stored row is missing from the new result, or if the sink holds final time buckets. This can happen at the upgrade although you changed nothing. Write the node to a new sink and keep the old table as the record, or move the old table away and refresh again.

If somebody drops, renames or adds again a column of an [IcebergSink](../reference/io.IcebergSink.md#sverify.io.IcebergSink)'s table, the next refresh now replaces the table's rows and brings the node's columns back. The report names the column. If the node reads a source that may no longer return its old rows, and a stored row is missing from the result, the job stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) instead and writes nothing. In 0.12 a running job sometimes wrote on into the renamed column, and a restarted one always failed with a `ValueError`. To rename a stored column, rename it in the node.


### Iceberg files without field ids

A refresh raises an error that names the file if a tool added a Parquet file without field ids to an Iceberg table and set no name mapping. DuckDB and Polars read its columns as `NULL` before ([\#5922](https://github.com/AlexanderNenninger/sverify/issues/5922)). Set the table property `schema.name-mapping.default`, as pyiceberg's `add_files` does, or rewrite the file. Delta tables with column mapping by id are checked the same way.


### An Iceberg sink checks what it promises

[IcebergSink](../reference/io.IcebergSink.md#sverify.io.IcebergSink) raises [PostconditionError](../reference/errors.PostconditionError.md#sverify.errors.PostconditionError) and commits nothing where a row breaks a condition the node guarantees, as [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) does ([\#5768](https://github.com/AlexanderNenninger/sverify/issues/5768)). It happens where a source's files break a CHECK constraint that the source declares. Correct the rows in the source.


### Nanoseconds in a Delta sink

[DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) stores a nanosecond timestamp in microseconds. A value that doesn't fit exactly stops the refresh with a `ValueError`, where its last digits were cut before ([\#5512](https://github.com/AlexanderNenninger/sverify/issues/5512)). Cast the column to microseconds before sverify reads it, since a query can't.


### A [StaticSource](../reference/io.StaticSource.md#sverify.io.StaticSource) change that a `float32` column can't hold

[StaticSource.apply](../reference/io.StaticSource.md#sverify.io.StaticSource.apply) raises `ValueError` for an Arrow table with a `float64` value that the table's `float32` column can't hold ([\#5698](https://github.com/AlexanderNenninger/sverify/issues/5698)). It rounded the value before. If you want the rounding, cast the change first:

``` python
rows = pa.table({"x": [0.1]}).cast(pa.schema([("x", pa.float32())]))
source.apply(Changes(inserts=rows))
```


### Two nodes that name one quarantine table

If two nodes name the same table with `.write(sink, quarantine=...)`, the refresh now raises `ValueError`, since each write replaced the other node's rows. Give each node a table of its own, or leave [quarantine](../reference/types.StageRefresh.md#sverify.types.StageRefresh.quarantine) out to get one next to its sink. The same error comes if you gave a node's sink another [name](../reference/io.Secret.md#sverify.io.Secret.name) and it names its quarantine table: name a new table, or move the old one away. `quarantine=` with the sink's own table is refused when you write the node.


## Reports, exit codes and exports


### [status](../reference/Node.status.md#sverify.Node.status) in the JSON of `sverify refresh` and `sverify check`

With exit code 0, the [status](../reference/Node.status.md#sverify.Node.status) in the JSON of `sverify refresh` and `sverify check` is no longer always [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved). It is [checked](../reference/types.Postcondition.md#sverify.types.Postcondition.checked) where a postcondition is only checked on the data (`on_unproved="check"`), and `unverified` where a refresh ran a node whose contract isn't proved (`on_unproved="warn"`). A job that compares it with `"proved"` now fails for such nodes. To accept them as before, test the exit code, which stays 0:

``` bash
sverify refresh pipeline.py:daily --format json > refresh.json || exit 1
```


### [status](../reference/Node.status.md#sverify.Node.status) in the JSON of `sverify-dbt check`

With exit code 0, the [status](../reference/Node.status.md#sverify.Node.status) in the JSON of `sverify-dbt check` (and of `sverify check` on a dbt project) is [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) only if every test and constraint is proved. A job that compares it with `"proved"` now fails for a project with unproved tests. To accept what `--fail-on` accepts, test the exit code, which stays the same:

``` bash
sverify-dbt check --format json > check.json || exit 1
```

The [status](../reference/Node.status.md#sverify.Node.status) of `sverify explain --format json` is `ok`, and so is `sverify.cli.ExitCode.PROVED.status`. [Meaning.line()](../reference/types.Meaning.md#sverify.types.Meaning.line) takes no argument any more.


### `Report.meaning` counts what a proof needs

`Report.meaning` no longer says [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) for a report that needs a precondition, [max_rows](../reference/max_rows.md#sverify.max_rows) or [unique](../reference/unique.md#sverify.unique) you haven't stated, so a script or test that reads `report.meaning.verdict` may now see [unproved](../reference/Report.unproved.md#sverify.Report.unproved); add what the report names to [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) ([\#6326](https://github.com/AlexanderNenninger/sverify/issues/6326)).


### [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) and `sverify refresh` for a lambda or a struct column

[to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) raises [RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError), where it raised [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError), for a plan with a lambda over a list or a struct column on DuckDB and Spark. `sverify refresh` of such a node exits 4, where it exited 3 ([\#5607](https://github.com/AlexanderNenninger/sverify/issues/5607)). Polars runs plans with a lambda.


### A saved report that contradicts itself

[Report.from_json](../reference/Report.from_json.md#sverify.Report.from_json) raises `ValueError` for a document whose findings don't add up to the verdict it states, such as one that was edited ([\#6007](https://github.com/AlexanderNenninger/sverify/issues/6007), [\#3541](https://github.com/AlexanderNenninger/sverify/issues/3541)). Verify the query again and save the new report. Reports that sverify wrote read as before.


### The name of an assumed overflow

[Issue.shown](../reference/types.Issue.md#sverify.types.Issue.shown) names an assumed overflow by its aggregate: `sum(b * 2)`, where it was `b * 2`, and in SQL `avg`, where it was `mean` ([\#6351](https://github.com/AlexanderNenninger/sverify/issues/6351)). Update a script that compares the text.


### Export stored Substrait plans again

Three kinds of plan that [Report.to_substrait](../reference/Report.to_substrait.md#sverify.Report.to_substrait) wrote have to be exported again:

- Integer arithmetic that a cast widens, such as `a::BIGINT + b` over `INTEGER` columns, or Ibis's `t.a + t.b`. It was written at 32 bits, and a consumer could stop where the query has a value ([\#5557](https://github.com/AlexanderNenninger/sverify/issues/5557)).
- A division widened the same way ([\#5552](https://github.com/AlexanderNenninger/sverify/issues/5552)).
- An Ibis window with a [range](../reference/engines.parts.PartsState.md#sverify.engines.parts.PartsState.range) frame over an integer key without a bound. It reads back as not proved. Verify the query with a bound first, such as `requires={"t": [_.qty.between(0, 1000)]}` ([\#6165](https://github.com/AlexanderNenninger/sverify/issues/6165)).


### Substrait plans with fields that sverify doesn't read

[Report.from_substrait](../reference/Report.from_substrait.md#sverify.Report.from_substrait) and `substrait-check` refuse a plan with a field that the checker doesn't read, such as an `offset_expr` in a window's frame, an aggregation phase other than `INITIAL_TO_RESULT`, an unknown option of a window function or an `enhancement` ([\#6406](https://github.com/AlexanderNenninger/sverify/issues/6406)). The field was ignored before. Have the producer leave it out. No plan that sverify writes has one.


### Substrait plans with functions from other extensions

[Report.from_substrait](../reference/Report.from_substrait.md#sverify.Report.from_substrait) refuses a plan whose function isn't declared under the extension URN that [to_substrait](../reference/Node.to_substrait.md#sverify.Node.to_substrait) writes for it, and the error names both ([\#6433](https://github.com/AlexanderNenninger/sverify/issues/6433)). Before, it read a function by its name alone, so another producer's `add` was taken for Substrait's. Import plans that [to_substrait](../reference/Node.to_substrait.md#sverify.Node.to_substrait) wrote, those of earlier releases included. For a plan from another producer, verify the query itself with `sv.verify` or `sv.sql`.


### [openlineage.Upstream.schema](../reference/openlineage.Upstream.md#sverify.openlineage.Upstream.schema) and a bare `NUMBER`

[openlineage.Upstream.schema](../reference/openlineage.Upstream.md#sverify.openlineage.Upstream.schema) gives the type `unknown` for a Snowflake column that the event lists as `NUMBER`, `DECIMAL` or `NUMERIC` without precision and scale. Before, it gave `decimal(38, 0)`, which is wrong for a column with a scale. If you pass such a schema to `verify(tables=…)`, state the column's type yourself:

``` python
# skip: needs an upstream dataset
tables = {"orders": {**upstream.schema, "AMOUNT": "decimal(12, 2)"}}
```


### OpenLineage inputs of one name in two namespaces

Verifying an OpenLineage query raises [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) if two of its inputs have one name in two namespaces, since the query names a table by its name alone ([\#5975](https://github.com/AlexanderNenninger/sverify/issues/5975)). One schema replaced the other before. Pass `sv.verify` the query with a name of its own for each table.


### ODCS contracts with two comparisons or an interval

- A `rowCount` rule with two comparisons, `mustBeGreaterThan` beside `mustBeLessOrEqualTo`, is reported as unread, and an error under `strict=True` ([\#5974](https://github.com/AlexanderNenninger/sverify/issues/5974)). To have the upper bound read as `sv.max_rows`, write it as a rule of its own. The lower bound stays unread, so `strict=True` still refuses the contract.

  ``` yaml
  quality:
    - {metric: rowCount, mustBeLessOrEqualTo: 1000}
    - {metric: rowCount, mustBeGreaterThan: 0}
  ```

- If you exported a contract from a condition with `INTERVAL '… ago'`, export it again: the published rule has the interval's sign reversed ([\#5295](https://github.com/AlexanderNenninger/sverify/issues/5295)). Such an interval is refused now. Write a subtraction: `placed - INTERVAL 1 DAY`.


### sverify-dbt: models with several statements or a lone `PIVOT`

sverify-dbt refuses a compiled model that holds more than one statement, and one that is a lone `PIVOT` statement ([\#5295](https://github.com/AlexanderNenninger/sverify/issues/5295)). Keep one `SELECT` in the model, and move another statement, such as a `COPY … TO`, to a hook. Write a pivot as conditional aggregates:

``` sql
SELECT
  customer,
  sum(CASE WHEN status = 'paid' THEN amount END) AS paid,
  sum(CASE WHEN status = 'open' THEN amount END) AS open
FROM {{ ref('orders') }}
GROUP BY customer
```


### sverify-dbt: the selector `sverify_proved` names fewer tests

`dbt build --exclude selector:sverify_proved` can run more tests than before. A test whose proof assumes that a `SUM` fits its type, or that a double stays finite, is no longer in the selector, since dbt doesn't check the assumption ([\#6342](https://github.com/AlexanderNenninger/sverify/issues/6342)). On the [measured projects](../dbt/dbt-measurements.md) that takes out 6 of 177 tests. To have such a test skipped again, add an `accepted_range` test to the columns the model reads, and for a `SUM` a cap on the rows.


### sverify-dbt: tests of models that read an incremental model

The tests of a model that reads an incremental model, directly or through other models, now always run in `dbt build`, so `sverify_proved` skips fewer tests ([\#6481](https://github.com/AlexanderNenninger/sverify/issues/6481)). The incremental model's table can keep older column types than its current SQL gives, and a proved test can fail on it. The same goes for models that read one whose materialization is overridden, or is one that sverify-dbt doesn't know. A few tests on later models can go from proved to not proved, where their proof rested on a test or constraint of such a model that doesn't stop the build. On DuckDB and Snowflake, an enforced contract on a model in between that is materialized as a table brings the skips back for the models after it ([materializations](../dbt/dbt-reference.md#materializations)).


### sverify-dbt: [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic) and two arguments

- `ModelResult.deterministic` is `False` for a model without a verdict, and where the engine's own rules leave a value open, such as a sum of doubles ([\#5976](https://github.com/AlexanderNenninger/sverify/issues/5976), [\#5203](https://github.com/AlexanderNenninger/sverify/issues/5203)).
- `sverify_dbt.check` raises `ValueError` for a negative `counterexamples`, and for a `target_path` beside a loaded `Project`. Give `target_path` to `sverify_dbt.load` ([\#5977](https://github.com/AlexanderNenninger/sverify/issues/5977), [\#5981](https://github.com/AlexanderNenninger/sverify/issues/5981)).


### Verdicts under `semantics="snowflake"`

Under `semantics="snowflake"`, `report.meaning` is [unproved](../reference/Report.unproved.md#sverify.Report.unproved) for a plan that casts a double or a decimal to an integer, sorts by a double, or collects values into a list. `report.meaning.open` names the option it leaves open ([\#3262](https://github.com/AlexanderNenninger/sverify/issues/3262), [\#6160](https://github.com/AlexanderNenninger/sverify/issues/6160)). `report.verdict` and the SQL sverify writes for Snowflake rest on the portable semantics, so they stay as they are.

`to_sql("snowflake")` and runs on Snowflake refuse a window partitioned by a list of doubles, under any semantics. Partition by a key without doubles.


### Reports on Snowflake say tested

A report on Snowflake calls its route tested where it said proved, since no theorem covers the SQL that `sverify-snowflake` writes ([\#2979](https://github.com/AlexanderNenninger/sverify/issues/2979)). The SQL and the results stay the same. If your code or CI looks for a proved route on Snowflake, expect tested there.


## Names that are gone


### Arrow Flight

`FlightSource`, `sverify.io.flight`, `sverify.testing.FlightLog` and the `flight` extra (`pip install 'sverify[flight]'`) are removed.

To go on reading a Flight server, use one of these:

- A subclass of [sverify.io.Source](../reference/io.Source.md#sverify.io.Source) that reads the server in its own `read(since)` ([Writing your own sources and sinks](../examples/how-to-custom-io.md)).
- 0.12's `sverify/io/flight.py`, copied into your project. It needs `pyarrow` built with Flight, as the PyPI wheels are, and its source keeps its cursors, so a sink it wrote goes on. It uses private names of sverify, so a later release may break the copy.

A node whose sink holds a table `FlightSource` wrote stops at its next refresh with a `ValueError`, and writes nothing. A source of your own can't resume from the batch numbers in that table's cursor: write the node to a new sink, and keep the old table as the record. `pip` warns that sverify has no `flight` extra: drop it from your requirements.


### `display.show` and `display.table`

`sverify.display.show` and `sverify.display.table` are removed. Show rows with `display.arrow(table)`, and rows with weights with `display.zset(rows, columns)`. `sverify.display` is internal, for the tour's notebooks.


### `sverify-dbt suggest --output`

`sverify-dbt suggest --output FILE` is removed, and so is `-o`. Let the shell write the file: `sverify-dbt suggest . > FILE`.


### `sverify_polars.engine.Unsupported`

A plan run on Polars with [sverify.engines.run](../reference/engines.run.md#sverify.engines.run) that calls a function Polars doesn't run, such as `md5` or `levenshtein`, raises [sverify.errors.UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) itself. Before, it raised Polars's subclass of it, `sverify_polars.engine.Unsupported`. `except sverify.errors.UnsupportedError` catches both. If your code catches the subclass, catch [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) instead.


## If you maintain an engine package

The plugin interface goes from 19 to 20: [PLUGIN_API](../reference/engines.PLUGIN_API.md#sverify.engines.PLUGIN_API) is 20 and [PLUGIN_API_OLDEST](../reference/engines.PLUGIN_API_OLDEST.md#sverify.engines.PLUGIN_API_OLDEST) is 20, so sverify skips a package built for 19, with an [EnginePluginWarning](../reference/errors.EnginePluginWarning.md#sverify.errors.EnginePluginWarning). The checker's protocol is 27, so rebuild your checker against this release's Lean sources. This change came without a release of notice, before the plugin interface's [one release of notice](stability.md#the-python-api) holds. [Build an engine plugin](../design/build-an-engine-plugin.md) builds a package for 20.


### The record is [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin), in `sverify.engines`

`ProfilePlugin` is [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin), and the module `sverify.profiles` is gone. `Runtime` is split in two: a [Runner](../reference/engines.Runner.md#sverify.engines.Runner) runs plans, and a [Store](../reference/engines.Store.md#sverify.engines.Store) keeps an incremental pipeline's state ([\#5004](https://github.com/AlexanderNenninger/sverify/issues/5004), [\#5006](https://github.com/AlexanderNenninger/sverify/issues/5006)). For 0.12:

``` python
from sverify.profiles import ProfilePlugin, Runtime
from sverify_duckdb.weighted import WeightedSQL

class MyRuntime(WeightedSQL, Runtime):
    run = staticmethod(run_plan)
    version = staticmethod(engine_version)

    def merge(self, plan, schema, a, b, *, keep): ...

PLUGIN = ProfilePlugin("mydb", built_for=19, runtime=MyRuntime, fired_check=fired)
```

For this release, with every field of the record by keyword:

``` python
from sverify.engines import EnginePlugin, Runner, Store
from sverify_duckdb import WeightedSQL

class MyStore(WeightedSQL, Store):
    def merge(self, plan, schema, a, b, *, keep): ...

PLUGIN = EnginePlugin(
    engine="mydb",
    built_for=20,
    runner=Runner(run=run_plan, version=engine_version, fired_check=fired),
    store=MyStore,
)
```

- [Profile](../reference/engines.Profile.md#sverify.engines.Profile), [Runner](../reference/engines.Runner.md#sverify.engines.Runner), [Store](../reference/engines.Store.md#sverify.engines.Store), [SQLFrontEnd](../reference/engines.SQLFrontEnd.md#sverify.engines.SQLFrontEnd), [Lifted](../reference/engines.Lifted.md#sverify.engines.Lifted), [Setting](../reference/engines.Setting.md#sverify.engines.Setting), [Finite](../reference/engines.Finite.md#sverify.engines.Finite), [PLUGIN_API](../reference/engines.PLUGIN_API.md#sverify.engines.PLUGIN_API), [PLUGIN_API_OLDEST](../reference/engines.PLUGIN_API_OLDEST.md#sverify.engines.PLUGIN_API_OLDEST), [plugins](../reference/engines.plugins.md#sverify.engines.plugins), [installed](../reference/engines.installed.md#sverify.engines.installed) and [dialect_tables](../reference/engines.dialect_tables.md#sverify.engines.dialect_tables) come from `sverify.engines`.
- [WEIGHT](../reference/engines.parts.WEIGHT.md#sverify.engines.parts.WEIGHT), [MERGE_A](../reference/engines.parts.MERGE_A.md#sverify.engines.parts.MERGE_A), [MERGE_B](../reference/engines.parts.MERGE_B.md#sverify.engines.parts.MERGE_B), [fresh](../reference/engines.parts.fresh.md#sverify.engines.parts.fresh) and [probed_footer_type](../reference/engines.parts.probed_footer_type.md#sverify.engines.parts.probed_footer_type) come from `sverify.engines.parts`.
- [RANGE_GUARD](../reference/engines.plan.RANGE_GUARD.md#sverify.engines.plan.RANGE_GUARD), [MIN_MOD_GUARD](../reference/engines.plan.MIN_MOD_GUARD.md#sverify.engines.plan.MIN_MOD_GUARD) and [DECIMAL_MOD_38](../reference/engines.plan.DECIMAL_MOD_38.md#sverify.engines.plan.DECIMAL_MOD_38) come from `sverify.engines.plan`.
- The warning `ProfilePluginWarning` is [EnginePluginWarning](../reference/errors.EnginePluginWarning.md#sverify.errors.EnginePluginWarning), in `sverify.errors`.
- `ProfilePlugin(default=True)` has no successor: `SVERIFY_ENGINE` names the default engine ([\#5003](https://github.com/AlexanderNenninger/sverify/issues/5003)).


### The entry-point group is `sverify.engines`

Register the record under the entry-point group `sverify.engines`, where it was `sverify.profiles`, and reinstall the package:

``` toml
[project.entry-points."sverify.engines"]
toysql = "sverify_toysql:PLUGIN"
```

Sverify skips an engine registered only under the old group, with an [EnginePluginWarning](../reference/errors.EnginePluginWarning.md#sverify.errors.EnginePluginWarning) that names the package ([\#5004](https://github.com/AlexanderNenninger/sverify/issues/5004)).


### [Runner](../reference/engines.Runner.md#sverify.engines.Runner) and [Store](../reference/engines.Store.md#sverify.engines.Store)

- The class attributes of `Runtime` ([run](../reference/Report.run.md#sverify.Report.run), [local](../reference/engines.Runner.md#sverify.engines.Runner.local), [credentials](../reference/Node.credentials.md#sverify.Node.credentials), [read_route](../reference/engines.Runner.md#sverify.engines.Runner.read_route) and the others) are fields of [Runner](../reference/engines.Runner.md#sverify.engines.Runner) with the same names. They take plain functions, without `staticmethod`. [run](../reference/Report.run.md#sverify.Report.run) is required.
- [fired_check](../reference/engines.Runner.md#sverify.engines.Runner.fired_check) moves from the record to [Runner](../reference/engines.Runner.md#sverify.engines.Runner).
- The methods of `Runtime` are methods of [Store](../reference/engines.Store.md#sverify.engines.Store), unchanged.
- An engine that keeps no state leaves [store](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.store) out. Sverify skips a plugin whose store leaves an operation abstract, or that names a store and no runner, with an [EnginePluginWarning](../reference/errors.EnginePluginWarning.md#sverify.errors.EnginePluginWarning).
- [Store](../reference/engines.Store.md#sverify.engines.Store) has two new optional methods for your engine. State [memory_limit_error](../reference/engines.Store.md#sverify.engines.Store.memory_limit_error) to have your engine's out-of-memory error raised as sverify's [MemoryLimitError](../reference/errors.MemoryLimitError.md#sverify.errors.MemoryLimitError), and [in_place](../reference/engines.Store.md#sverify.engines.Store.in_place) if [apply](../reference/engines.Store.md#sverify.engines.Store.apply) changes a state in place. Two more, [content_digest](../reference/engines.Store.md#sverify.engines.Store.content_digest) and [filter_rows](../reference/engines.Store.md#sverify.engines.Store.filter_rows), are only asked of DuckDB's store, so leave them out ([\#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)).
- Test your store with `sverify.testing.assert_store(MyStore)`.
- `WeightedSQL`, the operations that group rows, comes from `sverify_duckdb` ([\#5006](https://github.com/AlexanderNenninger/sverify/issues/5006)).


### [refuses](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.refuses) lists what the engine refuses

Move what your dialect refuses into the record: `Dialect.refusals` is gone, and [EnginePlugin.refuses](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.refuses) lists every function the engine refuses. Each entry is the reason and what tracks it, `""` where the engine refuses the function for good:

``` python
PLUGIN = EnginePlugin(
    engine="toysql",
    refuses={"atan2": ("Toy SQL's ATAN2 loses the sign of a zero", "")},
    ...,
)
```

Sverify no longer reads a `refusals` left on the dialect. That includes one a dialect inherits: if yours subclasses Spark's, state Spark's `atan2` in your own record. Rename `Profile(refuse=...)` to `Profile(refuse_plan=...)` ([\#5005](https://github.com/AlexanderNenninger/sverify/issues/5005)).


### Functions and settings come from the checker

Remove these fields from its record. Sverify reads each from the engine's checker or manifest, where the plugin's Lean entry states it:

| Removed | Where the Lean entry states it |
|----|----|
| `EnginePlugin.functions` | `EngineProfile.functions.extra` |
| `EnginePlugin.window_functions` | `EngineProfile.functions.window` |
| `EnginePlugin.guards` | `EngineProfile.functions.guards` |
| [settings](../reference/types.Route.md#sverify.types.Route.settings) of [Profile](../reference/engines.Profile.md#sverify.engines.Profile) | `EngineProfile.settings` |
| `context_fact` of [Profile](../reference/engines.Profile.md#sverify.engines.Profile) | `EngineProfile.context`, `perStatement` |
| `context_refused` of [Profile](../reference/engines.Profile.md#sverify.engines.Profile) | `EngineProfile.context`, [refused](../reference/types.Route.md#sverify.types.Route.refused) |

The packages `sverify_duckdb`, `sverify_polars`, `sverify_spark` and `sverify_snowflake` no longer export `SETTINGS`. Read an engine's settings with `sverify.engines.plan.settings_of("<engine>")`.

Ship the checker or manifest with a record that has a [profile](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.profile). Where the checker in use doesn't know the profile, a call that needs one of these facts raises [sverify.errors.EngineMissingError](../reference/errors.EngineMissingError.md#sverify.errors.EngineMissingError) ([\#5011](https://github.com/AlexanderNenninger/sverify/issues/5011)).

`verify(semantics="<engine>")` raises the same error, an `ImportError`, where the checker in use has no such profile. It raised a `ValueError` before, so an `except ValueError` around the call no longer catches it:

``` python
# skip: needs an engine package without its checker
from sverify.errors import EngineMissingError

try:
    report = sv.verify(expr, semantics="snowflake")
except EngineMissingError as e:
    print(e)
```


### A dialect has its engine's name

An engine plugin's dialect has the engine's name. If your plugin writes another engine's SQL, rename the dialect; otherwise writing SQL for the engine raises [PluginConflictError](../reference/errors.PluginConflictError.md#sverify.errors.PluginConflictError):

``` python
from dataclasses import replace

from sverify_duckdb import PLUGIN as DUCKDB

PLUGIN = EnginePlugin(engine="acme", dialect=lambda: replace(DUCKDB.dialect(), name="acme"), ...)
```


### The Lean entry

Your package's Lean entry (`EngineEntry`) and its rows (`EngineProfile`) state `sameLibm` as the list of the engine facts that say the engine's doubles call the platform's `libm`. Write `sameLibm := ["myengine-libm"]` for `true`, with the fact's id, and `sameLibm := []` for `false`. The bounds stay as they were ([\#5649](https://github.com/AlexanderNenninger/sverify/issues/5649)).

The field [lowered](../reference/sql.Dialect.md#sverify.sql.Dialect.lowered), which states the engine's lowering, is new and optional. An entry that has it also proves that its engine lowers by it. Add `lowers`, a proof of the engine's `LowersAs`: `fun _ => rfl` where the engine's [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) is written as `(lowering.lowerRel? r).toOption`. For an engine that runs on another one, write `myEntry.runsOn duckdbEntry fun _ => rfl` in place of both.

Two more fields have no default, so your Lean sources don't build until you state them. Write `exactRuns := none` where it was `false`, and the name of the theorem that covers the engine's exact run where it was `true`. Write `ownVerdict := false`, unless a verdict under the engine's own semantics stands for its own run ([\#3574](https://github.com/AlexanderNenninger/sverify/issues/3574), [\#5014](https://github.com/AlexanderNenninger/sverify/issues/5014)).


### Smaller changes

- The first column of `Scan.partitions` is the file, under a name that no column of the table has. Read it by position, or with `Scan.partition_values()` and `Scan.partition_columns()` ([\#5801](https://github.com/AlexanderNenninger/sverify/issues/5801)).
- The checker refuses a negative bound in `elemUlps` ([\#5993](https://github.com/AlexanderNenninger/sverify/issues/5993)), and an engine profile whose table has no answer at an option that a plan can read ([\#5114](https://github.com/AlexanderNenninger/sverify/issues/5114)).
- `substrait-check --entry` is gone. A function with a parameter is a case with holes in the lowering, which `sverify.sql.lowering.entry` reads.
- `--lowering-coverage` is `--lowering-coverage-duckdb`, `--lowering-table` names DuckDB's templates `duckdb`, where it said `on`, and `--lift-table` names the portable tables `duckdb-portable` and `spark-portable` ([\#5020](https://github.com/AlexanderNenninger/sverify/issues/5020), [\#5014](https://github.com/AlexanderNenninger/sverify/issues/5014)).


# From 0.12.1 to 0.12.2

0.12.2 fixes wrong results of 0.12.1 and changes no API.


## A table that Polars wrote from widened arithmetic

A table that Polars wrote may hold wrong rows if its query widens integer columns before it adds, subtracts, multiplies or negates them, as in `max(a::BIGINT + b::BIGINT)` over `INTEGER` columns or `(t.a + t.a).max()` in Ibis, and has an aggregate or a window function anywhere, `DISTINCT` and `UNION` included ([\#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). It concerns results past the columns' own type, past 2,147,483,647 for `INTEGER`, and versions 0.10.0 to 0.12.1 at least. The first refresh with 0.12.2 computes such a node again, or stops where that could lose rows: "Some stored tables are computed again" says which queries count and when it stops. DuckDB and Spark wrote no wrong rows, since the run stopped there.


## Some stored tables are computed again

This release corrects the result of some queries that 0.12.1 or an earlier release may have stored wrongly. The first refresh with it computes such a node again, and [started](../reference/types.StageRefresh.md#sverify.types.StageRefresh.started) in the refresh's report says `sverify changed what this plan computes`, with the issue. Every other node resumes as before. These queries are touched, on every engine, also where the engine computed them right:

- A query that casts a column or an expression to `float64` and reads a table with a `float32` column, also one that the query doesn't use ([\#5538](https://github.com/AlexanderNenninger/sverify/issues/5538)).
- A query that has an aggregate or a window function and adds, subtracts, multiplies or negates integers, if a type narrower than `BIGINT` occurs in it: a column of a table it reads, used or not, or a cast, as in `max(j::INTEGER::BIGINT + j)`. Arithmetic on the result of a subquery, a join or another calculation then counts whatever its type ([\#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). `DISTINCT`, `UNION`, `INTERSECT`, `EXCEPT` and `NOT IN` count as aggregates.
- A query with a `CASE`, `if`, `nullif`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) or [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) of a `NULL` and another value, if sverify can't tell from the plan that both have one type ([\#5504](https://github.com/AlexanderNenninger/sverify/issues/5504)). It can for most queries: `sum(a) / nullif(sum(b), 0)`, `nullif(trim(s), '')`, `CASE WHEN c THEN a / b END` and `x IN (SELECT …)` aren't touched. Division by a sum of decimals over a window, `a / nullif(sum(d) OVER (…), 0)`, is. On DuckDB and Spark such a node could store the text `'007'` as the number 7, and on DuckDB `TRUE` as 1; the column has its own type after the refresh.
- A query that groups, uses `DISTINCT` or a semi or anti join, and multiplies two decimals that both have decimal places, as in `sum(price * rate)`, or takes a remainder of such a product or of a constant ([\#5678](https://github.com/AlexanderNenninger/sverify/issues/5678)). It doesn't count in a filter, in an Ibis `count`, in an Ibis `mean` without a remainder, above the group, or under a cast to more decimal places than either factor has, and neither does a query with one aggregate over another. SQL nodes are touched too, though their rows were right. A node that reads such a table resumes, and gets the corrected rows once the table has them.
- A query with a `SUM` and a `DOUBLE` constant that may be what a column holds, as in `SELECT sum(z) FROM (SELECT CAST(3.5 AS DOUBLE) AS z FROM t)` ([\#6056](https://github.com/AlexanderNenninger/sverify/issues/6056)). A constant that is only an operand doesn't count, as in `sum(x * 0.5)`, nor does one beside a `DOUBLE` column, as in `sum(coalesce(x, 0.0))`. On DuckDB and Spark such a node stored the sum as an integer, 10 for 10.5; its column is `DOUBLE` after the refresh, also where the integer was right.

To see whether a refresh rounded a table (#5678), look at the decimal places of the column: `sum(price * rate)` of two columns with two places has four, and a rounded sum ends in `00`, as 0.3900 does for 0.3885. One such value can be right; a column where most groups that a refresh changed end so isn't. To be sure, run the query on the source and compare.

A query that casts a computed `float32` to `float64` is computed again too, and [started](../reference/types.StageRefresh.md#sverify.types.StageRefresh.started) says `the plan changed`: the cast stands on a `float32` that a function gives, such as [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least), `any_value`, `first`, `last`, `arg_max`, `arg_min` (`max_by`, `min_by`) or `quantile_disc`, on an element of a `float32` list (`l[1]`, `unnest(l)`), or on a subquery's column that holds one of these. Examples are `greatest(f, g)::DOUBLE * least(f, g)::DOUBLE` and `l[1]::DOUBLE * l[2]::DOUBLE` ([\#5572](https://github.com/AlexanderNenninger/sverify/issues/5572)). A right table among them is computed again as well. A table that Polars or Spark wrote was right. One that DuckDB wrote can be wrong only where the query does arithmetic (`+`, `-`, `*`, `/`) between two values that are `float32` before the cast: the engine computed it in single precision, about 7 digits. The value alone, a comparison, and arithmetic with a constant, an integer or a `float64` column were right. On DuckDB, `x::DOUBLE * x::DOUBLE` could also be wrong where the `float32` column `x` came from the first of two joined subqueries, the second had an integer cast to `BIGINT` at the same position, and both had an otherwise equal computed column. Such a table is computed again at the first refresh, and [started](../reference/types.StageRefresh.md#sverify.types.StageRefresh.started) says `the plan changed`.

A condition that sets rows aside (`on_violation="quarantine"`) is touched in the same cases, and its node is computed again too.

Some touched nodes can't be computed again without a risk to rows that only the table holds, and the refresh stops with a [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) error before it writes:

- a node whose time buckets are final ([arrives_within](../reference/arrives_within.md#sverify.arrives_within)), if its source has deleted rows of those buckets and the node was refreshed since, if the source version it last read is gone, for example after a vacuum, or if 0.11 or earlier first wrote the table;
- a node over a source that may forget rows, such as [from_query](../reference/io.from_query.md#sverify.io.from_query), if a stored row isn't in the new result. A corrected row looks the same as a lost one, so this stops also where the source still has every row.

Any other node with final buckets is computed again once and keeps them.

A node in this list stops at every refresh, also where its table is right, and nothing is written. 0.12.2 has no way to refresh the same table again. You can:

- Stay on 0.12.1. The node refreshes as before, and what 0.12.1 computes wrongly stays wrong.
- Write the node to a new sink. The new table holds only what the source still has. If the source has lost rows, the old table is the only record of them: keep it, and read those rows from there. They are right if the old table can't be wrong by the lists above. If it could be wrong, compare the two tables where both have a row.

A table that 0.12.1 wrote from the start has the right rows for the `float32` queries (#5538). It may hold wrong rows, as one that 0.12.0 wrote may, for the integer queries (#5543) if Polars wrote it, for those with a `NULL` (#5504) or a sum of a constant's column (#6056) if DuckDB or Spark did, for a computed `float32` (#5572) if DuckDB did, and for a product of decimals (#5678) on every engine, once a later refresh has changed the table. Its record looks like that of a table that 0.12.0 began, so it is treated the same in each case: its node is computed again once, or stops in the two cases above and needs a new sink.


## An Ibis query that computes on a `float32` constant's column, or on a [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least), `clip` or `first` of `float32`, is refused

An Ibis query with `+`, `-`, `*`, `**`, `round`, `median` or [quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile) over a `float32` constant's column, or over a [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least), `clip` or `first` of `float32` columns, constant or not, is refused, also where 0.12.1 computed it right ([\#6122](https://github.com/AlexanderNenninger/sverify/issues/6122)). A refresh of its node stops before it writes, and the table stays as it was. Cast the column to `float64` before the arithmetic. A table that 0.12.1 wrote with Polars, or on any engine with [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least), `clip` or `first`, can hold wrong values in the columns computed this way: compute it again after the change, since sverify doesn't detect such tables.


## A query with a `CASE` of nothing but `NULL`s can stop

A query that ran on 0.12.1 can stop with a `BinderException` on DuckDB in 0.12.2: an `if` whose two branches are always `NULL`, one of them a `CASE` on a constant condition, in a query with a subquery, such as `if(2 IN (SELECT a FROM u), CASE WHEN TRUE THEN NULL ELSE 'z' END, NULL)`. The error says "Cannot mix values of type VARCHAR and BIGINT in CASE expression". Write `NULL` in place of the `CASE`. We tried this one form with DuckDB.


## A column declared as `DECIMAL(5)`

A column declared as `DECIMAL(5)` is a `DECIMAL(5,0)` ([\#5650](https://github.com/AlexanderNenninger/sverify/issues/5650)). If a proof relied on its three decimal places, declare the scale the column has, such as `DECIMAL(8,3)`.


## A stored table with a cast to `DECIMAL(10)[]`

A cast of a list to decimals without a scale, such as `CAST(y AS DECIMAL(10)[])`, gave the elements three decimal places instead of none ([\#5650](https://github.com/AlexanderNenninger/sverify/issues/5650)). A table stored from such a query can hold `1.500` where DuckDB gives `2`, or rows that a filter on these values chose. You are affected if a node's query has a cast to `DECIMAL(p)[]` or `NUMERIC(p)[]`, with one number, and one of these is true:

- the cast is of a `DECIMAL(p,3)[]` with the same `p`;
- the node has `on_unproved="warn"` and ran on Polars, whatever numbers the list holds. A list of whole numbers was stored with the right values, but as `DECIMAL(p,3)[]`.

If the table stores the list itself, you see the fault in its type: `DECIMAL(p,3)[]`, where the cast asks for `DECIMAL(p)[]`.

What the next refresh does depends on the node:

- With `on_unproved="warn"` on Polars, it computes the table again, with the right values. Over a source that may forget rows, such as [from_query](../reference/io.from_query.md#sverify.io.from_query), it stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept) if a stored row isn't in the new result.
- Any other node stops with an error before it writes. The table keeps its wrong rows until you rewrite the query and refresh it.

Cast single elements, which rounds as DuckDB does:

``` sql
SELECT id, CAST(y[1] AS DECIMAL(10)) AS first FROM t
```

If you want the decimal places, state them, `CAST(y AS DECIMAL(10,3)[])`: the stored rows are then right as they are. After a rewrite that changes rows, a node over a source that may forget rows, such as [from_query](../reference/io.from_query.md#sverify.io.from_query), stops with [SinkKept](../reference/errors.SinkKept.md#sverify.errors.SinkKept). Write it to a new sink, and keep the old table until you have compared the two. This fix leaves every other stored table as it is.


# From 0.12.0 to 0.12.1

0.12.1 fixes results and times of 0.12.0 and changes no API, so no call of sverify's API needs to change. A pipeline that ran on 0.12.0 may now stop with an [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) for a query that the SQL lift used to read wrongly, and a few plans read differently. [The changelog](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/docs/CHANGELOG.md) lists the cases.


## Stored tables that 0.12.1 doesn't correct

Two fixes of 0.12.1 change values, and neither recomputes the rows that a table already holds, since the plan's digest stays and a refresh resumes. For the `float32` case, those rows keep their old values until the node's next refresh that brings a change, which corrected them in our tests; to be sure, write the node to a new sink and compare. A query with two `float32` columns cast to `DOUBLE` and added, subtracted, multiplied or divided, run on DuckDB, could store other values than 0.12.1 computes ([\#5538](https://github.com/AlexanderNenninger/sverify/issues/5538)). A query with arithmetic on narrow integer columns cast to `BIGINT`, or in Ibis without a cast, can store wrong values on Polars; 0.12.1 doesn't change that, and 0.12.2 will fix it ([\#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). For the `float32` case, write the node to a new sink and keep the old table until you have compared the two: the source may no longer hold every row. For the integer case, a new sink written by the same query gets the same wrong values: write the way around into the query first (the first known issue of the changelog), or wait for 0.12.2, and then write the new sink.


## A Delta table that a refresh with 0.12.0 broke

If a refresh with 0.12.0 stopped with a `DeltaError` that names `timestampNtz`, after the node's query gained a timestamp column, the table can't be opened ([\#5503](https://github.com/AlexanderNenninger/sverify/issues/5503)). No data is lost, and 0.12.1 doesn't repair the table by itself: a refresh with it fails, and the error names these steps.

1.  Upgrade, and stop everything that writes the table.
2.  In `_delta_log`, find the file whose `metaData` names a `timestamp_ntz` column that the table didn't have. It is normally the last one. Move it away, and every later one too, if another writer has committed since. Keep it until the table is right: a good file moved by mistake can be put back before the next refresh.
3.  Refresh the node. The refresh writes the new column with the table feature it needs.

If you added the table feature by hand with `add_feature`, as the issue first advised, install 0.12.1 before the next refresh: 0.12.0 forgot the node's record after that and could lose stored rows over a source that has purged rows ([\#5513](https://github.com/AlexanderNenninger/sverify/issues/5513)). 0.12.1 keeps the record.

A table that a refresh with 0.12.0 broke through column mapping, with an error about the `delta.columnMapping.physicalName` annotation ([\#5526](https://github.com/AlexanderNenninger/sverify/issues/5526)), is repaired by the same move of the last `_delta_log` file. Then the refresh stops again with a `DeltaError`, as 0.11.0 did, and the node needs a new table.

Earlier versions of the table open with `DeltaTable(path, version=n)`. A table that 0.12.0 hasn't touched needs nothing: 0.12.1 writes it right. If you stay on 0.12.0, write a node that gains such a column to a new table.


## On Spark, add the rule that 0.13 will require

With a Spark session of your own, passed to [run](../reference/Report.run.md#sverify.Report.run) or already running in the process, add `InferFiltersFromConstraints` to `spark.sql.optimizer.excludedRules` now: a proved join can overflow on a row it drops without it ([\#5151](https://github.com/AlexanderNenninger/sverify/issues/5151)). 0.12.1 warns once, and 0.13 refuses a session without it.

``` python
spark.conf.set(
    "spark.sql.optimizer.excludedRules",
    spark.conf.get("spark.sql.optimizer.excludedRules", "")
    + ",org.apache.spark.sql.catalyst.optimizer.InferFiltersFromConstraints",
)
```

sverify's own session needs nothing.


## Upgrade the engine packages with sverify

`sverify-duckdb`, `sverify-polars`, `sverify-spark`, `sverify-dbt` and `sverify-snowflake` pin the sverify of their own release, so install them at one version. Name each package you use:

``` bash
pip install -U sverify sverify-spark
```

Upgrading sverify alone, `pip install -U sverify`, leaves an installed `sverify-spark` at 0.12.0. pip then prints that `sverify-spark 0.12.0 requires sverify==0.12.0`, and `pip check` fails. Run the command above to fix it.

An engine plugin of your own, built for [PLUGIN_API](../reference/engines.PLUGIN_API.md#sverify.engines.PLUGIN_API) 19, needs no change.


## A query that the SQL lift read wrongly is refused

Run the queries of your pipelines again with 0.12.1. A query is refused, or read differently, in these cases:

- `ROLLUP`, `CUBE` or `GROUPING SETS` that names one column in two ways, as in `ROLLUP (b, t.b)`, also an expression, as in `ROLLUP (coalesce(s, 'k'), coalesce("s", 'k'))`: write each column once, under one name. Some of these gave the right rows under 0.12.0 and are refused too.
- A `PIVOT` or `UNPIVOT` directly on a `VALUES`: put the `VALUES` in a CTE and, for an `UNPIVOT`, label the columns, `UNPIVOT (x FOR k IN (a AS 'a', b AS 'b'))`.
- On Spark, `rank(sum(a)) OVER (…)`: write `rank()`, since Spark's `rank` ignores the argument.
- A cast to an `ENUM` written in the query: rank the text instead, as the known issue of [0.12.0](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/docs/CHANGELOG.md#0120-2026-12-23) says.
- A name in a star's `EXCLUDE`, `EXCEPT` or `REPLACE` that is no column of the star: correct the name. `report.output` lists the columns a plan gives.

A grouping set with a column in parentheses, or with quotes in one place only, now gives the column's value where 0.12.0 gave NULL, as in `GROUPING SETS ((a, b), ("a"))` and `GROUPING SETS (((a), b), (a))`. Nothing is refused there, so a table that 0.12.0 stored from such a query holds the NULLs: run the plan again and compare.

A table that a pipeline wrote from such a query under 0.12.0 can have wrong rows. Run the plan again with 0.12.1 and compare the two tables before you delete the old one.


## Column types of a query that keeps no row

A query over a filter that keeps no row, `WHERE FALSE` or a filter that a precondition rules out, now returns its columns in their own types, where 0.12.0 returned BIGINT. Code that read such a result as integers needs the type of the column.


# From 0.11 to 0.12


## Sverify needs SQLGlot 30.35 and Ibis 12

Sverify requires `sqlglot>=30.35.0,<30.36`, where 0.11 took 30.8 and later. An environment that pins an older SQLGlot, such as one with SQLMesh, no longer resolves: install sverify in an environment of its own, or drop the pin ([\#3578](https://github.com/AlexanderNenninger/sverify/issues/3578)). Sverify and sverify-dbt require `ibis-framework>=12.0.0,<13`: stay on Ibis 12 ([\#3582](https://github.com/AlexanderNenninger/sverify/issues/3582)).


## Before you upgrade, note the version of each sink

The first refresh with 0.12 writes most sinks again. A sink's old rows stay in its table's history until you clean that history up. Note each sink's version, and don't run `VACUUM` on a Delta table or expire the snapshots of an Iceberg table until you have checked the first refresh. A sink with `vacuum_retention` (Delta) or `snapshot_retention` (Iceberg) cleans up by itself: take the option off until then.

Keep the engine's version and your nodes as they are during the upgrade. Refresh once, check the result, and change them afterwards: a node that loses its [arrives_within](../reference/arrives_within.md#sverify.arrives_within) and is rewritten in the same step loses its final time buckets without a message ([\#5250](https://github.com/AlexanderNenninger/sverify/issues/5250)). A job that stores several nodes over one [from_query](../reference/io.from_query.md#sverify.io.from_query) or [from_files](../reference/io.from_files.md#sverify.io.from_files) source, where a node after the first keeps final time buckets ([arrives_within](../reference/arrives_within.md#sverify.arrives_within)), and that is started again for each run, can stop after the upgrade although the source has every row, and although it ran under 0.11 ([\#5356](https://github.com/AlexanderNenninger/sverify/issues/5356)). The error's advice, to bring back a version or write the node to a new sink, isn't enough on its own: give each node a source object of its own. Over [from_query](../reference/io.from_query.md#sverify.io.from_query), also write the node with final time buckets to a new sink, and keep the old one as the record; over [from_files](../reference/io.from_files.md#sverify.io.from_files) it goes on with its sink. If two jobs may have refreshed one node at once, look for [doubled rows](#tables-that-two-jobs-refreshed-at-once-may-hold-rows-twice) first.

If rows are missing afterwards, copy the old version into a table of its own. For a Delta table:

``` python
from deltalake import DeltaTable, write_deltalake

# before the upgrade: note it as n
DeltaTable(path).version()
# afterwards: copy that version
write_deltalake(path + "_before", DeltaTable(path, version=n).to_pyarrow_table())
```

For an Iceberg table:

``` python
# before the upgrade: note it as snapshot
catalog.load_table("ns.out").current_snapshot().snapshot_id
# afterwards: copy that snapshot
rows = catalog.load_table("ns.out").scan(snapshot_id=snapshot).to_arrow()
catalog.create_table("ns.out_before", schema=rows.schema).append(rows)
```

Both read the whole version into memory. For a large table, filter for the rows that are missing. Don't restore or roll back the sink itself: it can then differ from its node without a message ([\#5173](https://github.com/AlexanderNenninger/sverify/issues/5173)).


## Verify the contracts you rely on again with 0.12

Sverify 0.12 corrects proofs and values that 0.11 gave wrongly. After the upgrade, verify again each contract you rely on, with `transform.verify()` or `sverify check`, and run again what the list names. These are the cases most likely in ordinary use:

- You run plans on Polars that build a list from other lists, as `ibis.array([t.a, t.b])` does. The inner lists were joined into one, so `.length()` was wrong and a filter on it dropped rows ([\#5126](https://github.com/AlexanderNenninger/sverify/issues/5126)).
- You verify DuckDB SQL that divides doubles, and run it on Polars. The last digit can differ between the engines, so a proved bound could fail: `x / 3.0` gave 0.7 where `>= 0.7000000000000001` was proved. 0.12 refuses to run it there, and on Spark: verify it with `semantics="portable"` ([\#5114](https://github.com/AlexanderNenninger/sverify/issues/5114)).
- You state a bound as a `Decimal` with more than three decimals and check it on a table that Ibis runs on DuckDB, such as a memtable. The bound was rounded, so `_.h >= Decimal("1.1234")` accepted 1.1231. 0.12 refuses such data. Tables of `sv.connect()`, sources and nodes were checked right ([\#5146](https://github.com/AlexanderNenninger/sverify/issues/5146)). Ibis's own `execute` of the expression a transform returns may still round the `Decimal`; [Report.run](../reference/Report.run.md#sverify.Report.run) does not ([\#5149](https://github.com/AlexanderNenninger/sverify/issues/5149)).
- You run on Polars over a table whose columns are in another order than the plan declares. The columns were matched by position, so their values were swapped ([\#4310](https://github.com/AlexanderNenninger/sverify/issues/4310)).
- You read an Iceberg table of format version 1. A refresh missed the rows appended after the first one. 0.12 raises until you [upgrade the table](#a-refresh-refuses-what-it-used-to-commit-or-replace) ([\#4307](https://github.com/AlexanderNenninger/sverify/issues/4307)).
- You count distinct values with Ibis's `nunique()` on a table of one column. NULL was counted as a value ([\#4337](https://github.com/AlexanderNenninger/sverify/issues/4337)).
- A view of yours reads `ibis.now()`, `ibis.today()` or `CURRENT_TIMESTAMP`, and the job restarts with unchanged sources. The sink got the previous run's time ([\#4300](https://github.com/AlexanderNenninger/sverify/issues/4300)).
- You decide on a sum or average of doubles. A stored node with a filter such as `HAVING SUM(amount) > 100` could keep or drop a group whose sum lies close to the threshold. `first`, `last` or [collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) ordered by such a sum, and `COUNT(DISTINCT ...)` of one, could return a wrong value, although the plan was proved ([\#5207](https://github.com/AlexanderNenninger/sverify/issues/5207), [\#5200](https://github.com/AlexanderNenninger/sverify/issues/5200)).

[Soundness fixes and their evidence](#soundness-fixes-and-their-evidence-0-12) lists every one, by area.


## A refresh checks the contract of every node it computes

A refresh checks every node it computes, including one that is not written and runs inside a later node's plan. A pipeline such as `orders.pipe(paid).pipe(later).write(sink)`, where `paid`'s contract is not proved, used to refresh without a refusal. It now raises [UnverifiedRunError](../reference/errors.UnverifiedRunError.md#sverify.errors.UnverifiedRunError), as it did when `paid` was written, and `sverify refresh` exits `not_proved`. To run it anyway, pass `refresh(unverified=True)` or mark the transform `@sv.transform(..., on_unproved="warn")`.

A node stored in a sink also needs every node fused into it to give the same values on a rerun, exactly. A `SUM`, an `AVG` or a statistic of doubles can vary between runs, so a stored node with one in a node fused into it raises [RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError) on DuckDB, Polars and Spark: "a rerun must give the same", then the fused transform's name. This holds also where the stored node does not use the sum, as one that filters on a count ([\#5232](https://github.com/AlexanderNenninger/sverify/issues/5232)). 0.11 ran such nodes. Write the node with the sum to a sink of its own, whose table fixes its values: `orders.pipe(total).write(DeltaSink(...)).pipe(scaled).write(sink)`. Write the last node to a new sink too, and [keep the old one](#split-a-node-0-12).

A precondition on a node's result that does not follow from what that node proves raises [UnverifiedRunError](../reference/errors.UnverifiedRunError.md#sverify.errors.UnverifiedRunError) at the refresh, where it raised a plain `ValueError`. The new error is a `ValueError` too, so an existing handler still catches it; `except VerificationError` catches every unproved contract ([\#4878](https://github.com/AlexanderNenninger/sverify/issues/4878)).


## What the first refresh after the upgrade does

Upgrade first, and change your nodes afterwards. The first refresh compares the sink's rows with the new result where the sink may hold the only copy of a row, and two changes in the same step go around that check:

- changing a node's output columns;
- removing a node's [arrives_within](../reference/arrives_within.md#sverify.arrives_within) and rewriting its query, in SQL or with a join ([\#5250](https://github.com/AlexanderNenninger/sverify/issues/5250)).

The sink is then replaced without a message, and the rows that only it held are lost. (After the first, a node that still declares its [arrives_within](../reference/arrives_within.md#sverify.arrives_within) stops instead.) A changed `cursor_on` can make the refresh stop although nothing is lost.

<span id="changed-sources-0-12"></span> The refresh also compares if a node reads other sources than its sink recorded: after you split a node, after you drop and create its source table again, or where a source is at a lower version than 0.11 recorded, such as the same table name in a new folder or an Iceberg table that was rolled back. If a stored row is missing from the new result, it raises a `ValueError`, writes nothing, and the sink keeps its rows. Data that arrived since the last refresh under 0.11 stops it too. If every row comes back, the sink is replaced. This applies to:

- a [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink);
- any sink of a node over a source with a cursor, such as [from_query](../reference/io.from_query.md#sverify.io.from_query), that sverify can read back, as it can Delta and Iceberg tables;
- a sink of your own with `keeps_retired = True` that sverify can read back ([source()](../reference/io.Sink.md#sverify.io.Sink.source) and `writes_atomically = True`). Another one is replaced without the check.

A node whose only source is a table in memory ([StaticSource](../reference/io.StaticSource.md#sverify.io.StaticSource), [from_frame](../reference/io.from_frame.md#sverify.io.from_frame)) is computed again at every restart, so its sink is replaced without a stop.

<span id="split-a-node-0-12"></span> Some sections below ask you to split a node, because 0.12 refuses it as it is:

- Write the last of the two nodes to a new sink too, and keep the old sink until you have checked the new one and the tables of the nodes that read it.
- Look at [the nodes that read it](#nodes-downstream-0-12): they can lose older rows too.
- Keep the old sink for good, as the record, if any source of the node has or had an [arrives_within](../reference/arrives_within.md#sverify.arrives_within), or forgets rows: [from_query](../reference/io.from_query.md#sverify.io.from_query), [from_files](../reference/io.from_files.md#sverify.io.from_files), or a source of your own with [restore](../reference/io.Source.md#sverify.io.Source.restore). It may hold the only copy of some rows.
- To go on at the same place instead, move the old table away and refresh again: the node is written there from its sources. Before you delete the old table, compare the new one with it, and the tables of the nodes that read it as well: its history goes with it.

Every node stored in a sink is computed again once, and its table written in full, because 0.12 corrects values that 0.11 may have stored. [Nodes that drop final time buckets](#kept-final-buckets-0-12) are the exception. (A time bucket is final once [arrives_within](../reference/arrives_within.md#sverify.arrives_within) says that no more rows can arrive for it.) The node's [started](../reference/types.StageRefresh.md#sverify.types.StageRefresh.started) in the refresh report says "sverify changed what this plan computes". For most nodes there is nothing to change. Plan for one full read of each source and one full write of each sink ([\#3774](https://github.com/AlexanderNenninger/sverify/issues/3774), [\#4491](https://github.com/AlexanderNenninger/sverify/issues/4491)).

The refresh stops where the sink may be the only place that still has some rows. It raises a `ValueError`, writes nothing, and the sink keeps its rows. For a node with [arrives_within](../reference/arrives_within.md#sverify.arrives_within) on a sink that keeps final buckets, the next section says when. Of the others, this concerns two kinds:

- Time buckets without [arrives_within](../reference/arrives_within.md#sverify.arrives_within): a node grouped by a time bucket, on a [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) or a sink of your own with `keeps_retired = True`. If it once had an [arrives_within](../reference/arrives_within.md#sverify.arrives_within), its sink may hold buckets whose rows the source has deleted, and 0.11 did not record that. 0.12 compares first, and stops only if the sink holds a row that the new result lacks. A row that a fix since 0.11 corrects stops it too. If every stored row comes back, the sink is replaced as usual ([\#5176](https://github.com/AlexanderNenninger/sverify/issues/5176)).
- Sources that forget: a node over [from_query](../reference/io.from_query.md#sverify.io.from_query), [from_files](../reference/io.from_files.md#sverify.io.from_files), or a source of your own with [restore](../reference/io.Source.md#sverify.io.Source.restore). 0.12 compares first, and stops only if the sink holds a row that the new result lacks: the source no longer returns what it came from, or a fix since 0.11 corrects it. The message counts the rows; in Python, the error's [rows](../reference/io.Fact.md#sverify.io.Fact.rows) has some of them ([\#5137](https://github.com/AlexanderNenninger/sverify/issues/5137)). Such a node can't resume on its old rows yet ([\#5165](https://github.com/AlexanderNenninger/sverify/issues/5165)).

In both cases, write the node to a new sink, and keep the old one as the record of the earlier rows. The new sink starts with what the source still has. Until you have one, you can refresh that node with 0.11, in an environment of its own.

<span id="nodes-downstream-0-12"></span> If you move a node to a new sink, the nodes that read it are computed again from it, and their sinks lose the rows that only the old one has, without a message. Keep the old table, and give those nodes new sinks too ([\#5249](https://github.com/AlexanderNenninger/sverify/issues/5249)). Only a Delta sink that 0.11 wrote and 0.12 has not refreshed yet, or such a sink of your own that keeps retired rows and can be read back, stops with an error instead.

Changing a node's plan also reads its sources again, as it did in 0.11. The sink is written from what the sources return now, so it loses rows that a [from_query](../reference/io.from_query.md#sverify.io.from_query) query or a source of your own no longer returns. To keep them, write the changed node to a new sink. A node that resumed on 0.11's final time buckets refuses the change.

<span id="kept-final-buckets-0-12"></span> \### Nodes that drop final time buckets keep 0.11's rows

This concerns a node over a source with [arrives_within](../reference/arrives_within.md#sverify.arrives_within) that writes to a [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink), or to a sink of your own with `keeps_retired = True`. Only the sink may still hold its final buckets, and 0.11 did not record whether the source had deleted their rows. So 0.12 does not compute such a node again: it resumes on the sink that 0.11 wrote. A sink last written by 0.10.1 or earlier stops the refresh instead.

It covers a node that still drops its final buckets under 0.12. A node that keeps every bucket now is refused instead, and its refresh report under 0.12 would say `retention off`: one with a [max_rows](../reference/max_rows.md#sverify.max_rows) whose proof needs a bound on the source, with a postcondition checked at run time on the whole output, with a metric that reads other groups, or with a cast before the bucket that floors past its edge. You don't have to find out beforehand: the refresh raises a `ValueError` and writes nothing.

- The final buckets stay as 0.11 computed them. If one of the [soundness fixes](#soundness-fixes-and-their-evidence-0-12) gives a bucket another value, the wrong value stays wrong. Each refresh warns of it, and the refresh report and the sink's record say it ([unchecked_since](../reference/types.RetentionReport.md#sverify.types.RetentionReport.unchecked_since)).
- To get everything computed again, write the node to a new sink, and keep the old one as the record of the earlier buckets. The new sink starts with the buckets the source still has. Do the same for [the nodes that read it](#nodes-downstream-0-12).
- The refresh raises a `ValueError`, writes nothing, and the sink keeps its rows where a fix is known to touch the node: its plan uses [abs](../reference/types.Within.md#sverify.types.Within.abs), a regular expression search, `log` with a base, or a variance, standard deviation, covariance or correlation; its source has a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where); or a condition sets rows aside with `on_violation="quarantine"`. Write such a node to a new sink.
- It raises too if sverify reads the node's query into another plan than 0.11 did, such as a cast of an integer list to a narrower integer type ([\#4382](https://github.com/AlexanderNenninger/sverify/issues/4382)), Ibis's `substr`, and in SQL a `DATE` plus or minus an `INTERVAL`, [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) of a `DATE` in a comparison ([\#4334](https://github.com/AlexanderNenninger/sverify/issues/4334), [\#4335](https://github.com/AlexanderNenninger/sverify/issues/4335)), or `unnest` of a list whose elements have different types ([\#4598](https://github.com/AlexanderNenninger/sverify/issues/4598)).
- It raises too if the node's source is a [from_query](../reference/io.from_query.md#sverify.io.from_query), whose position 0.11 stored without the column's name, or if the engine or its version changed in the same step and the plan leaves a value open, such as a sum of doubles. Keep the engine's version during the upgrade.
- If the newest rows of the source were deleted under 0.11, some final buckets can count as open again after the upgrade. 0.12 goes by the time range of the stored rows, which doesn't show all of them. A late row or a delete in such a bucket then changes it. To rule that out, write the node to a new sink.
- A later change of the node's plan is refused as well, for the life of that sink ([\#4303](https://github.com/AlexanderNenninger/sverify/issues/4303)).


## Check sinks that may have lost final time buckets

In two cases 0.11 removed final time buckets from a sink without a message.

The first is a node whose [arrives_within](../reference/arrives_within.md#sverify.arrives_within) you removed after it had dropped final buckets, on a [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) or a sink of your own with `keeps_retired = True`. When its source next deleted old rows, their buckets left the sink too, or stayed with values computed from what remained of them. 0.12 raises a `ValueError`, writes nothing, and the sink keeps its rows ([\#5169](https://github.com/AlexanderNenninger/sverify/issues/5169)):

- on the first refresh after the upgrade, if the sink holds a row that the new result lacks;
- later, if a change of the source would delete or replace a bucket that became final while 0.12 ran the node with [arrives_within](../reference/arrives_within.md#sverify.arrives_within).

If the source still has every row at the upgrade, the sink is replaced as usual, and buckets whose rows the source deletes afterwards leave it.

The second is a restart that could not resume, for example after someone else changed rows of the sink. It rebuilt the sink from the current source, without the buckets whose rows the source had expired ([\#4303](https://github.com/AlexanderNenninger/sverify/issues/4303), [\#4595](https://github.com/AlexanderNenninger/sverify/issues/4595)).

A [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) that lost buckets still has them in its earlier table versions, until a `VACUUM` removes their files. Copy the version from before the loss into a table of its own, as [before the upgrade](#before-you-upgrade-note-the-version-of-each-sink), and leave the sink as it is.


## Tables that filter on a sum of doubles may be wrong

A filter on a `SUM` or `AVG` of doubles, such as `HAVING SUM(amount) > 100`, may have stored a wrong table under 0.11: a group is missing, or one is there that doesn't belong, where its sum lies so close to the threshold that the engine's rounding decides ([\#5207](https://github.com/AlexanderNenninger/sverify/issues/5207)). It concerns a node that has a `LIMIT`, a window, a `COUNT(DISTINCT …)`, a `MIN` or a `MAX` beside such a filter, and a node of several transforms. Without pandas installed, as after `pip install "sverify[polars,delta]"`, it concerns every node with such a filter, and 0.11 also stored plain sums and averages of doubles as the engine rounded them.

The first refresh with 0.12 computes the node again from its source. It stores the right rows, or raises a [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) that counts the groups too close to the threshold, also under `on_inferred="warn"`. The table then stays as 0.11 wrote it, so don't rely on it. Write the aggregate to a sink of its own, which keeps the sums exactly, and filter in the next node:

``` python
sums = orders.pipe(sum_per_customer).write(DeltaSink("warehouse/sums"))
large = sums.pipe(over_threshold).write(DeltaSink("warehouse/large"))
```

A node of several transforms is refused where a later one filters, sorts, limits, groups or compares by a double that an earlier one computes and the engine rounds. For a `SUM`, an `AVG` or a statistic of doubles on a sink's default, that is the [RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError) [above](#a-refresh-checks-the-contract-of-every-node-it-computes), which comes even if the later step doesn't decide by the double; otherwise it is an [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError). The same split into two nodes is the way out. Write the last node to a new sink too, and [keep the old one](#split-a-node-0-12).

A node that resumes on final time buckets keeps the rows 0.11 stored in them. Its warning at each refresh says that their sums may be rounded and that a filter on one was not checked. To have every row computed again, write the node to a new sink, and look at [the nodes that read it](#nodes-downstream-0-12).

With such a filter, a refresh runs one more query. It took 20 to 130 % of the time of the node's own query on 10 million rows on one laptop.


## Tables that two jobs refreshed at once may hold rows twice

If two jobs refreshed one node on the same source versions, 0.11 could leave some of its rows in the table twice, or raise a `DeltaError` at each refresh of one job until it was restarted ([\#5217](https://github.com/AlexanderNenninger/sverify/issues/5217)). It concerns some nodes with a `SUM` or `AVG` of doubles; the query below finds the rows. The first refresh with 0.12 writes the table again and removes such rows, except for a node that resumes on final time buckets, which keeps its stored rows: write that one to a new sink, and look at [the nodes that read it](#nodes-downstream-0-12).

To find such rows before you upgrade, list the keys that occur more than once. For a node grouped by `region` and `day`:

``` sql
SELECT region, day, count(*) FROM stored GROUP BY region, day HAVING count(*) > 1
```

A `NULL` key counts as one group here, as it does in the node.


## Decisions on a rounded double are refused in more places

A plan that decides on a sum, a mean or a statistic of doubles is refused in more places, since the engine rounds such a value and may decide otherwise. A plan that ran before may now raise [RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError):

- `HAVING` on a sum or mean of such values, as in `SUM(total) > 1000` with `total` a sum of doubles, however far the sum is from the threshold: the check on the data covers only a plain sum ([\#5214](https://github.com/AlexanderNenninger/sverify/issues/5214), [\#5223](https://github.com/AlexanderNenninger/sverify/issues/5223)).
- `first`, `last`, [collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) and `group_concat` ordered by such a value, `COUNT(DISTINCT ...)` and `MODE` of one, and a remainder, `atan2`, `tan` or black box computed from one.
- A run with `reproducible=`, or a sink, for a plan verified under an engine's own semantics (`semantics="duckdb"`) that ranks, limits, groups, joins or filters by such a value. A sink asks for this by default.
- [run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) with `floats="plan"` for a plan with a `HAVING` on one, which raises `ValueError`, unless you pass `tolerance=True` and read [rows_exact](../reference/engines.Sharded.md#sverify.engines.Sharded.rows_exact).

A refresh of a node whose plan is refused raises [RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError) and leaves the stored table as it was; the table stops following its source until you change the node. The routes of a group are checked before any node runs, so one refused node stops the refresh of the whole group.

Decide on an exact value instead: sum decimals or integers, for example `_.amount.cast("decimal(18, 2)").sum()`, or store the aggregate in a node of its own and rank or filter what it stored. To sum the stored values again, state a bound on them in the first node's `ensures`, so that sverify can bound the new sum. Write the last node to a new sink too, and [keep the old one](#split-a-node-0-12) ([\#5200](https://github.com/AlexanderNenninger/sverify/issues/5200), [\#5201](https://github.com/AlexanderNenninger/sverify/issues/5201)).

The first two cases are about plans verified under the portable semantics; `semantics="polars"` and `semantics="spark"` count as portable here. A plan verified under `semantics="duckdb"` still runs on DuckDB, since its verdict is about DuckDB's own values, unless the run has `reproducible=` or writes a sink. A postcondition that the rounding can change is not proved under it.


## A sign computed from a rounded double can be refused

A postcondition on the sign of a double computed from a `SUM`, `AVG` or variance runs only where its operands give it the sign on the engines too: `0.1 - AVG(x) >= 0` with `x` at most 0.1 is proved of the exact mean, and the route to an engine now refuses it, since the engine's mean may round above 0.1. `total * 2 >= 0` runs as before. Put `sv.approx` on the postcondition, or aggregate decimals, whose mean and sum are exact. The evidence for `total * 2 >= 0` on an engine is now `tested`, where 0.11 said [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) ([\#5205](https://github.com/AlexanderNenninger/sverify/issues/5205)).


## A root or logarithm of a rounded double can be refused

A square root, logarithm, `asin`, `acos`, power or division whose argument is computed from a sum, a mean or a statistic of doubles is refused with a [RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError) where the engine's rounding may take the argument out of the function's domain, as in `(0.1 - mean).sqrt()`. The error names the function and says what to change. Keep the argument inside by a margin, for example `ibis.greatest(0.1 - mean, 0.0).sqrt()`, or compute it from exact values such as decimals. 0.11 proved such plans, and DuckDB could return NaN and Polars NULL ([\#5204](https://github.com/AlexanderNenninger/sverify/issues/5204)). Under `semantics="duckdb"` such a plan is not refused, and its run on DuckDB can stop with a domain error or a division by zero.

An operation that may overflow on the engine alone is refused as well, which concerns only values close to the largest double, about 1.8e308. State a tighter bound on the column in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) ([\#5230](https://github.com/AlexanderNenninger/sverify/issues/5230)).


## A refresh refuses what it used to commit or replace

- An Iceberg table of format version 1: reading it raises a `ValueError`, because its snapshots carry no sequence numbers and a refresh missed the appends after the first. Upgrade the table once ([\#4307](https://github.com/AlexanderNenninger/sverify/issues/4307)), in PyIceberg:

  ``` python
  with catalog.load_table("db.orders").transaction() as tx:
      tx.upgrade_table_version(2)
  ```

  or on Spark: `ALTER TABLE db.orders SET TBLPROPERTIES ('format-version' = '2')`.

- A `SUM`, `AVG`, `VAR`, `STDDEV`, `COVAR` or `CORR` of finite doubles that leaves the range of doubles: the refresh holds the node and commits nothing, where it committed `inf`. Bound the column in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), or verify under a semantics that gives `inf` ([\#4647](https://github.com/AlexanderNenninger/sverify/issues/4647)).

- `refresh(reproducible=...)` adds to each sink's own `reproducible=` and no longer replaces it. To loosen a sink, state the looser value on the sink ([\#4937](https://github.com/AlexanderNenninger/sverify/issues/4937)).

- [from_query](../reference/io.from_query.md#sverify.io.from_query) refuses a row whose `cursor_on` is NULL, since no later read would return it. Filter such rows out in the query, or give them a value ([\#4320](https://github.com/AlexanderNenninger/sverify/issues/4320)).


## A refresh no longer rounds or fails late

A refresh refuses, before it computes, what it used to round or fail on ([\#4319](https://github.com/AlexanderNenninger/sverify/issues/4319)):

- A source column named `__weight`. Rename it.
- A double that has no exact value in the pipeline's `float32` column, such as `0.1`, which was rounded. Declare the column as a double.
- `+inf` and `-inf` in one group of an exact double `SUM` on the first build, as on every later one.

[run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) with a tolerance of your own, `sv.within(...)`, refuses a `HAVING` on a sum of doubles that the shards split. Filter after the run, or pass `floats="plan"` with `tolerance=True`.


## A sink follows an Iceberg source that is rolled back

After a source table is rolled back, the next refresh rewrites the sink with the rows of the source's current snapshot, where it kept the newer ones. The first refresh after the upgrade is the exception for a [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) that 0.11 wrote: it compares first, and [stops if a stored row would be lost](#changed-sources-0-12). A `refresh(until=...)` to a version before the one the node holds raises a `ValueError` while the Iceberg table still has that newer version: use a new sink for the older state, or roll the table back ([\#4320](https://github.com/AlexanderNenninger/sverify/issues/4320)).


## A report's run and input check raise where they passed

[Report.run](../reference/Report.run.md#sverify.Report.run) raises [sverify.errors.PostconditionError](../reference/errors.PostconditionError.md#sverify.errors.PostconditionError) where a transform's `on_unproved="check"` left a postcondition to the data and the result breaks it. It returned the result before. Fix the data or the transform, or catch the error ([\#4267](https://github.com/AlexanderNenninger/sverify/issues/4267)).

[Report.check_inputs](../reference/Report.check_inputs.md#sverify.Report.check_inputs) raises where it passed without checking:

- `ValueError` for a report read back with [Report.from_json](../reference/Report.from_json.md#sverify.Report.from_json), which holds no plan. Call it on the report `sv.verify` or the transform gave, or verify again ([\#4267](https://github.com/AlexanderNenninger/sverify/issues/4267)).
- [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) for a precondition the report holds no check for, as [Report.run](../reference/Report.run.md#sverify.Report.run) did already. Verify again from the query ([\#4267](https://github.com/AlexanderNenninger/sverify/issues/4267)).
- [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) for a table that has preconditions and is missing from the connection. [Report.run](../reference/Report.run.md#sverify.Report.run) raises it too. Put the table in the connection with `con.put(name, table)` ([\#4646](https://github.com/AlexanderNenninger/sverify/issues/4646)).

It checks a precondition given as a function as the function read when it was verified. After a change to state the function captures, verify again ([\#4325](https://github.com/AlexanderNenninger/sverify/issues/4325)).


## Name each tolerance

`sv.approx` and `sv.within` take their tolerance by name. A bare number meant relative in one and absolute in the other ([\#4948](https://github.com/AlexanderNenninger/sverify/issues/4948)):

``` python
# 0.11
sv.approx(_.avg <= 100, 0.01)
sv.within(0.01)
# 0.12
sv.approx(_.avg <= 100, rel=0.01)
sv.within(abs=0.01)
```

`Lenses.checker_json` is private: store the report's JSON, [Report.to_json](../reference/Report.to_json.md#sverify.Report.to_json) ([\#4955](https://github.com/AlexanderNenninger/sverify/issues/4955)).


## `sverify check` refuses options it used to ignore

A script that passed one of these now exits 2, a usage error ([\#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)):

- For a dbt project, `--fix`, `--diff`, `--against-sink`, `--require-proved`, the options for a `.sql` file and a `:<node>` target. Drop them.
- `--memory-limit` with a fraction or in bytes. Write a whole number and a unit: `2GB` or `512MB`, where `1.5GB` or `512B` was read.
- `--dialect ""`. Leave the flag out for the default dialect.


## A bare `DECIMAL` in a Spark schema is `DECIMAL(10, 0)`

In a schema for Spark (`sverify check --dialect spark --schema`, or sverify-dbt), a bare `DECIMAL` reads as Spark reads it. It was `DECIMAL(38, 18)`. Write the precision and scale the column has, such as `DECIMAL(38, 18)`.

`sv.verify` of an OpenLineage [Query](../reference/openlineage.Query.md#sverify.openlineage.Query) from a DuckDB job reads a `TIMESTAMP` input as a timestamp without a zone, where it read an instant. The verdict can change ([\#4943](https://github.com/AlexanderNenninger/sverify/issues/4943)).


## More SQL has DuckDB's types and values

Verify and run SQL again that uses one of these ([\#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)):

- `coalesce(100) + x` and `-(-100) + x` with a `TINYINT` or `SMALLINT` `x` overflow at that width, as in DuckDB, where 0.11 gave 200. `round(100) + x` is an `INTEGER`, where 0.11 asked for a bound on `x`.
- The key of a `USING` or `NATURAL` join has the type of the column DuckDB and Spark read: the left one for an inner or `LEFT` join, the right one for a `RIGHT` join. 0.11 gave the wider type of the two, so a cast of the key to text gave `1.2500` for `1.25`.
- `CAST(0.5::DOUBLE AS DECIMAL(38, 37))` gives what DuckDB's own cast gives, 0.4999…, where 0.11 gave 0.5. Casts to a scale up to 22 do not change.
- `UNPIVOT` over a source with a column list, `t AS s(b, a)`, renames the source's columns, where 0.11 renamed the output's. Its labels take the names a CTE's column list declares.

These are refused, where 0.11 gave a value DuckDB may not give:

- A `DATE` column compared with a `TIMESTAMPTZ` constant, which follows the session's time zone. Write `CAST(d AS TIMESTAMP) AT TIME ZONE 'UTC'` for the column, or compare with a `DATE`.
- A `generate_series` bound cast to `TIMESTAMP(0)` to `(3)` or `(7)` to `(9)`. Write the rounded constant.
- On Spark, a `USING` or `NATURAL` join whose key the two sides spell in different cases. Write the join with `ON`.

SQL that the engine itself rejects is refused, where 0.11 read it ([\#4667](https://github.com/AlexanderNenninger/sverify/issues/4667)): an `ORDER BY` position outside the select list, such as `ORDER BY 0`, and a `WITH` that defines a name twice. On Spark also `IN ()`, a literal past its type's range, a CTE that reads a later one, and `GROUP BY all` beside a column named `all`.

`Report.dialect_differences` and the report's JSON may hold a new key, `decimal_compare_cast`, for a comparison of decimals too wide for one type. The verdict does not change. A reader that knows a fixed set of keys must accept it.


## More casts to `FLOAT` are refused

In SQL and in Ibis, [verify](../reference/verify.md#sverify.verify) refuses a cast of a decimal to `FLOAT` (`float32`), and a cast of a list of doubles or decimals to a list of `FLOAT`. 0.11 accepted both. The message says "casts to FLOAT (fp32) are not modelled; they round to 32 bits". Cast to `DOUBLE`, or to a list of `DOUBLE` ([\#4440](https://github.com/AlexanderNenninger/sverify/issues/4440), [\#4382](https://github.com/AlexanderNenninger/sverify/issues/4382)).


## Narrow integer arithmetic overflows at its declared width

llif` of a literal; for `coalesce(NULL, 2147483647)`; and for [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) or [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) of a literal and NULL, or of a literal and a `CASE` of NULLs. DuckDB stops the original SQL there; sverify's own run returns the exact number or, in a few forms, stops too. Cast the literal to BIGINT, as in `ELSE CAST(2147483647 AS BIGINT)`, and the sum is computed at 64 bits, as DuckDB does; with a `CASE` of NULLs in the expression, [verify](../reference/verify.md#sverify.verify) refuses the query after the cast. To keep the INTEGER and have the overflow reported, write the `CASE` with only literals and NULL as its branches, and make its last `THEN` a literal. A cast to INTEGER around the sum doesn't help ([\#5262](https://github.com/AlexanderNenninger/sverify/issues/5262)).


## Three exit codes change

- `sverify refresh` exits 1 where an unproved upstream node stops it. It exited 4, which stays the code for a proved node with no route to the engine.
- `sverify check --schema` exits 2 for a malformed YAML file, as for a malformed JSON one. It exited 8.
- `sverify check --timeout nan` exits 2, a usage error. It exited 8.

Change a script that tells these codes apart ([\#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).


## [sverify.cli.budget](../reference/cli.budget.md#sverify.cli.budget) needs the main thread

[sverify.cli.budget](../reference/cli.budget.md#sverify.cli.budget) raises `RuntimeError` for a finite budget off the main thread. 0.11 ran the block there without a deadline. Call it from the main thread, or give a budget of 0, which means no limit ([\#4952](https://github.com/AlexanderNenninger/sverify/issues/4952)).


## `--format json` prints one line per document

[sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) prints one compact document per line, for any number of targets, where one target printed an indented document. A reader that parses the whole output of one target keeps working. A reader that looks for a `{` alone on a line does not: read the last line that is a JSON object. In a project made from the `pipelines` template, change [sverify()](../reference/io.Stored.md#sverify.io.Stored.sverify) in `scripts/lake.py` the same way ([\#4944](https://github.com/AlexanderNenninger/sverify/issues/4944)).


## `sverify check` of a dbt project runs its own environment's sverify-dbt

`sverify check` runs the sverify-dbt that its own Python imports, where it took the first `sverify-dbt` on `PATH`. Install `sverify-dbt` in the environment that has sverify. With `--format json`, a dbt check that prints no JSON document matching its exit status gives an error document for that target ([\#4957](https://github.com/AlexanderNenninger/sverify/issues/4957)).


## Calls refuse arguments they misread or ignored

All of these are from [\#4502](https://github.com/AlexanderNenninger/sverify/issues/4502):

- `sv.equivalent().equal(a, b)` is False where a column holds another kind of value on each side: an integer column no longer equals a Boolean or a double one. Integer widths are one kind, and so are float widths. If you intend the difference in type, cast one side first: `a.cast(b.schema)`.
- `sv.references(..., to="ab")` raises `TypeError`. A two-letter string was read as table `a`, column `b`. Name both: `to=("customers", "id")` or `to=customers.id`.
- `sv.approx` raises `ValueError` for a tolerance that is NaN or infinite, as `sv.within` did already. Give a finite number.
- `sv.verify(counterexamples=-1)` raises `ValueError`. Pass `0` to skip the search.
- `Report.run(unverified=True, reproducible=...)` raises [RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError) where a rerun of the plan need not give the same result. It ignored [reproducible](../reference/types.Route.md#sverify.types.Route.reproducible) before. Order the result on a unique key, or leave [reproducible](../reference/types.Route.md#sverify.types.Route.reproducible) out.
- Tables passed through a transform's `*args` or `**kwargs` get the preconditions [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) states for that parameter, so data that breaks one raises [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) where it passed. Fix the data.
- A report's postconditions are read-only: assigning to a field of a [Postcondition](../reference/types.Postcondition.md#sverify.types.Postcondition) raises. Use `dataclasses.replace` for a changed copy.


## A condition with a `Decimal` on an Ibis table can be refused

This concerns a condition checked on a memtable or on a table of your own Ibis backend. It is refused where Ibis gives the number no exact type: with `fill_null`, `ifelse`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), `%`, `+` or `-` and a number of more decimal places than the column, or where 38 digits can't hold both. The message says what to write.

If a contract of yours has a `Decimal` bound with more than three decimals, or one above about 1.4e14 that ends in zeros, publish it again: [sverify.odcs.export](../reference/odcs.export.md#sverify.odcs.export) and the OpenLineage facet could write another number ([\#5146](https://github.com/AlexanderNenninger/sverify/issues/5146), [\#5153](https://github.com/AlexanderNenninger/sverify/issues/5153)).


## Name a transform's inputs in a table or by position

A transform's [verify](../reference/verify.md#sverify.verify) takes its inputs as `sv.sql` takes its tables. The names are no longer keywords of the call:

``` python
# 0.11
paid.verify(orders=schema)
# 0.12
paid.verify(tables={"orders": schema})  # or paid.verify(schema)
```

If the transform declares `schemas=`, `paid.verify()` takes those ([\#4942](https://github.com/AlexanderNenninger/sverify/issues/4942)).


## `assert_contract(expected=...)` compares every column

An expected row given as a mapping fails where it has a column the output lacks, or lacks one the output has. Before, [assert_contract](../reference/testing.assert_contract.md#sverify.testing.assert_contract) dropped the extra column and read the missing one as NULL. Name every output column, for an output of `id` and `total`:

``` python
# 0.11
assert_contract(node, data, expected=[{"id": 1}])
# 0.12
assert_contract(node, data, expected=[{"id": 1, "total": None}])
```

Rows given as tuples do not change ([\#4272](https://github.com/AlexanderNenninger/sverify/issues/4272)).


## Test helpers compare as the contract states

Where a contract states `sv.equivalent(...)` in `ensures`, `assert_contract(expected=...)` and [assert_engines_agree](../reference/testing.assert_engines_agree.md#sverify.testing.assert_engines_agree) compare under it. Before, they compared rows as a bag, with doubles to 12 significant digits, whatever the contract stated. A contract without `sv.equivalent(...)` compares as before ([\#4939](https://github.com/AlexanderNenninger/sverify/issues/4939)).

- `sv.equivalent()` compares doubles exactly, so an expected `0.3` no longer matches `0.1 + 0.2`. State a tolerance, `sv.equivalent(floats=sv.within(rel=1e-9))`, or expect the exact value.
- `sv.equivalent(rows="sequence")` compares the rows in order, and fails where the plan does not fix their order. Sort the result with `order_by` on a key, or state `rows="multiset"`.
- An [expected](../reference/engines.Setting.md#sverify.engines.Setting.expected) given as an Arrow table is compared with its column types.


## An imported ODCS contract claims less

- A percentage rule that must be under 1 (`unit: percent`, `mustBeLessThan: 1`) reads as a [threshold](../reference/threshold.md#sverify.threshold), where it read as the strict condition. A [threshold](../reference/threshold.md#sverify.threshold) is no precondition: passing it in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) raises, and so does `ensures` with `on_unproved="check"`. If every row meets the condition, state the strict one, which the message names. Otherwise leave it out:

  ``` python
  from sverify.types import Threshold

  conditions = [c for c in contract.conditions() if not isinstance(c, Threshold)]
  ```

- A SQL rule that counts repeated groups reads as [rows_per](../reference/rows_per.md#sverify.rows_per) only in the shape [sverify.odcs.export](../reference/odcs.export.md#sverify.odcs.export) writes. With a filter, a join, another table or `COUNT(column)` it is listed in `contract.unread`, with a warning, and `sverify.odcs.read(..., strict=True)` raises. If the condition holds, state it in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) yourself.

- [sverify.odcs.read](../reference/odcs.read.md#sverify.odcs.read) raises a `ValueError` for a schema object, or a property of one object, named twice, and for a `required`, [unique](../reference/unique.md#sverify.unique) or `primaryKey` that is not `true` or `false`. Write `required: false`, where `required: "false"` was read as true.

The changes are [\#4273](https://github.com/AlexanderNenninger/sverify/issues/4273) and [\#4354](https://github.com/AlexanderNenninger/sverify/issues/4354).


## Your own sources and sinks state their kind and contract

- A [Batch](../reference/io.Batch.md#sverify.io.Batch) with [deletes](../reference/io.SinkChange.md#sverify.io.SinkChange.deletes) needs `kind="changes"`. An `"append"` or `"snapshot"` batch dropped them, and now raises where it is built, as an unknown kind does.
- A [Sink](../reference/io.Sink.md#sverify.io.Sink) subclass that defines `committed()` and not [contract()](../reference/io.Sink.md#sverify.io.Sink.contract) is refused when the class is defined. Rename the method to `contract(self, version=None)` ([\#4271](https://github.com/AlexanderNenninger/sverify/issues/4271)).
- A sink of your own that can't be read back (no [source()](../reference/io.Sink.md#sverify.io.Sink.source), or not [writes_atomically](../reference/io.Sink.md#sverify.io.Sink.writes_atomically)) is replaced once, at its next write, after each restart that finds its state already stored. One with `keeps_retired = True` still gets changes only, and warns where a rerun may give another double. Implement [source()](../reference/io.Sink.md#sverify.io.Sink.source) and set `writes_atomically = True` to avoid both ([\#5217](https://github.com/AlexanderNenninger/sverify/issues/5217), [\#5222](https://github.com/AlexanderNenninger/sverify/issues/5222)).


## Settings of the secrets resolver are refused where they were ignored or misread

- [reads](../reference/io.Storage.md#sverify.io.Storage.reads) or [writes](../reference/io.Storage.md#sverify.io.Storage.writes) given as one string, in `Storage(...)` or in the configuration's `names`. Pass a list: `reads=["s3://bucket/"]`.
- A Bao `kv_version` other than the number 1 or 2. Write `kv_version = 2` in the TOML file: `kv_version = "2"` was read as version 1.
- Options for the `env` and `file` backends (`[tool.sverify.secrets.env]`, `[tool.sverify.secrets.file]`). Remove them; they had no effect.

The last two raise when a secret of that backend is first read. A credential with `writes = []` or `reads = []` may now write or read nowhere ([\#4275](https://github.com/AlexanderNenninger/sverify/issues/4275)): leave the key out for no limit ([\#4733](https://github.com/AlexanderNenninger/sverify/issues/4733)).


## Snowflake's SQL writer is in `sverify-snowflake`

Install it with `pip install 'sverify[snowflake]'`. Without it, `to_sql(..., dialect="snowflake")` raises [EngineMissingError](../reference/errors.EngineMissingError.md#sverify.errors.EngineMissingError). The writer's import moves ([\#3872](https://github.com/AlexanderNenninger/sverify/issues/3872)):

``` python
# 0.11
from sverify.sql.snowflake import SNOWFLAKE
# 0.12
from sverify_snowflake.dialect import SNOWFLAKE
```


## A variance, covariance or correlation can raise "overflow to infinity"

A SQL engine's `VAR`, `STDDEV`, `COVAR` or `CORR` raises "overflow to infinity" where its value is NaN though no input is, as a double `SUM` does and as Polars's variance has since 0.9 ([\#1486](https://github.com/AlexanderNenninger/sverify/issues/1486)). The portable semantics gives no NaN there, and an engine's algorithm can overflow or underflow on the way ([\#4863](https://github.com/AlexanderNenninger/sverify/issues/4863)).

A correlation also raises where the spread of a column, its largest value minus its smallest, or the product of the two spreads is outside the range sverify allows: from 2⁻⁴⁸⁰ (about 3e-145) to 2⁴⁶⁸ (about 8e140). For two columns of equal spread, that is about 6e-73 to 3e70. Near the edges it raises also where an engine would have been right. A column of one constant value still gives NULL. On Polars the message starts with "corr of finite values whose spreads are outside the range sverify allows". Scale the columns so that the spreads and their product lie in that range: scaling by a positive number does not change a correlation ([\#5191](https://github.com/AlexanderNenninger/sverify/issues/5191)).


## Statistics on Spark, and covariance on DuckDB, are tested, not proved

A report gives the engine's algorithm as `tested`, where 0.11 said [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved), for `COVAR_SAMP`, `COVAR_POP` and `CORR` on DuckDB, and on Spark for these and for `VAR_SAMP`, `VAR_POP`, `STDDEV_SAMP` and `STDDEV_POP`. The proofs did not cover the calculation these engines run. No result changes. `proved_on` in `Report.epsilon` no longer lists the engine there. If you require a proved engine, run the plan on Polars, or a variance or standard deviation on DuckDB ([\#5236](https://github.com/AlexanderNenninger/sverify/issues/5236), [\#5240](https://github.com/AlexanderNenninger/sverify/issues/5240)).

[Postcondition.robust_on](../reference/types.Postcondition.md#sverify.types.Postcondition.robust_on) is decided for each postcondition and each engine, and names fewer engines as proved. It names none where the postcondition rests on an error bound the report marks as not proved, such as `v <= 101` on `AVG(CAST(d AS DOUBLE))` for a decimal `d`, or on the sign of a black box. For the sign of a variance or standard deviation, it names DuckDB and Polars, and not Spark. Only code that reads [robust_on](../reference/types.Postcondition.md#sverify.types.Postcondition.robust_on), or asks for proved evidence, sees a difference: verdicts, routes and results are the same ([\#5233](https://github.com/AlexanderNenninger/sverify/issues/5233)).


## [Report.unproved](../reference/Report.unproved.md#sverify.Report.unproved) and the report's JSON follow the verdict

`report.unproved` now also lists a postcondition that is proved but rests on what the contract's lenses ignore. Its [reason](../reference/types.Postcondition.md#sverify.types.Postcondition.reason) is `"lenses"`. The ODCS and OpenLineage exports, [CompositionError](../reference/errors.CompositionError.md#sverify.errors.CompositionError) and the report's JSON count it the same way. The JSON is format 7: it writes such a postcondition as `fail`, where format 6 wrote `pass`. In your own reader, take `kind == "pass"` as "holds" and `ruleId == "lenses"` as the cause. [Report.from_json](../reference/Report.from_json.md#sverify.Report.from_json) reads both formats, and [Postcondition.proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) still says what the checker proved ([\#4936](https://github.com/AlexanderNenninger/sverify/issues/4936)).

In a report verified under an engine's semantics, `Meaning.proved` and `Meaning.with_checks` are one field, [Meaning.verdict](../reference/types.Meaning.md#sverify.types.Meaning.verdict):

``` python
# 0.11
report.meaning.proved
report.meaning.with_checks
# 0.12
report.meaning.verdict != sv.Verdict.UNPROVED
report.meaning.verdict == sv.Verdict.PROVED_WITH_CHECKS
```

A condition on an unbound `ibis.param` is listed under `sverify_context`, where it was under `parameters` ([\#4949](https://github.com/AlexanderNenninger/sverify/issues/4949), [\#3949](https://github.com/AlexanderNenninger/sverify/issues/3949)).


## No route `recheck`

It was off for every engine and never applied. `route="recheck"` raises `ValueError`, and `sverify.routes.recheck` is removed. Pass `route="auto"`, or name `"native"`, `"translated"` or `"transfer"`. To run a plan on every engine, verify it with `semantics="portable"` ([\#4916](https://github.com/AlexanderNenninger/sverify/issues/4916)).


## [run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) takes no `sharded=`

The split tables are the keys of the shard mappings of [sverify.engines.run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded), which must be the same on every shard:

``` python
# 0.11
run_sharded(plan, shards, sharded=["orders"], broadcast=tables)
# 0.12
run_sharded(plan, shards, broadcast=tables)
```

It also refuses a `reproducible=` that sets a component other than [floats](../reference/types.Lenses.md#sverify.types.Lenses.floats) and [bound](../reference/types.Lenses.md#sverify.types.Lenses.bound), such as `rows="sequence"`, which it used to ignore. State only `sv.equivalent(floats=...)`, or sort the result after the run ([\#4953](https://github.com/AlexanderNenninger/sverify/issues/4953)).


## [run](../reference/Report.run.md#sverify.Report.run) takes no `keep=`

[sverify.engines.run](../reference/engines.run.md#sverify.engines.run) always returns an Arrow table. With `keep=True` it returned the engine's own table or frame:

``` python
# 0.11
run(con, plan, engine, keep=True)
# 0.12
run(con, plan, engine)
```


## Check action: a tag installs that release

`distribution/github-action` at a release tag from 0.12.0 on installs that release of sverify and sverify-dbt where `version:` is empty. Write `version: latest` for the latest release. A workflow on `@main` still installs the latest, and tags up to `@v0.11.0` do not change ([\#4960](https://github.com/AlexanderNenninger/sverify/issues/4960)).


## An as-of join on your own Spark session needs no setting

Remove `spark.conf.set("spark.sql.join.asofJoin.enabled", "true")` if you set it for `sv.asof_join`. Every engine runs the join in one sorted pass ([\#3933](https://github.com/AlexanderNenninger/sverify/issues/3933)).


## A checker of your own comes from the same release

This concerns you only if you build `substrait-check` or set `SVERIFY_CHECKER`. Sverify refuses a checker from another version, and one that gives an engine profile no versions. Rebuild it from the release you install ([\#4990](https://github.com/AlexanderNenninger/sverify/issues/4990), [\#4993](https://github.com/AlexanderNenninger/sverify/issues/4993)).


## For authors of engine plugins

The plugin interface goes from 14 to 19. [Build an engine plugin](../design/build-an-engine-plugin.md) builds one for 19.

- State the interface revision your package is built for: `ProfilePlugin("toysql", built_for=19, ...)`, the value of `sverify.profiles.PLUGIN_API` you build against. Sverify skips a plugin without it, with a `ProfilePluginWarning`, and loads one whose [built_for](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.built_for) lies between [PLUGIN_API_OLDEST](../reference/engines.PLUGIN_API_OLDEST.md#sverify.engines.PLUGIN_API_OLDEST) and [PLUGIN_API](../reference/engines.PLUGIN_API.md#sverify.engines.PLUGIN_API). [PLUGIN_API_OLDEST](../reference/engines.PLUGIN_API_OLDEST.md#sverify.engines.PLUGIN_API_OLDEST) is 19. Your package's own check at import, `PLUGIN_API != BUILT_FOR`, is no longer needed ([\#5001](https://github.com/AlexanderNenninger/sverify/issues/5001)).
- Name the entry point after its engine. Sverify skips a record whose entry point has another name, with a `ProfilePluginWarning`, so look for that warning if an engine goes missing ([\#5002](https://github.com/AlexanderNenninger/sverify/issues/5002)).
- Check the spelling of the functions, window functions, refusals, guards, SQL dialect and setting options the record names. One sverify does not know blocks the engine: each use raises [PluginConflictError](../reference/errors.PluginConflictError.md#sverify.errors.PluginConflictError), naming the field and the name. A dialect named other than the engine must be one SQLGlot knows ([\#5002](https://github.com/AlexanderNenninger/sverify/issues/5002)).
- Give the runtime a [run_version](../reference/engines.Runner.md#sverify.engines.Runner.run_version) if only a connection tells your engine's version. Where the profile states [versions](../reference/Node.versions.md#sverify.Node.versions), a verified run raises [EngineVersionError](../reference/errors.EngineVersionError.md#sverify.errors.EngineVersionError) if neither `Runtime.version`, the caller's session nor [run_version](../reference/engines.Runner.md#sverify.engines.Runner.run_version) gives one ([\#4992](https://github.com/AlexanderNenninger/sverify/issues/4992)).
- Update the SQL writer hooks your [Dialect](../reference/sql.Dialect.md#sverify.sql.Dialect) overrides. [asof_join](../reference/asof_join.md#sverify.asof_join) takes two more required keywords, `aliases` and `kinds` ([\#3933](https://github.com/AlexanderNenninger/sverify/issues/3933)). [window_string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.window_string_agg) takes a last argument, `in_order`. `range_time_key(x)` is `range_key(x, kind)`, which also gets integer keys: sverify no longer calls the old name ([\#4486](https://github.com/AlexanderNenninger/sverify/issues/4486)).
- Write the engine's name in lower case, and give a runtime that is [local](../reference/engines.Runner.md#sverify.engines.Runner.local) a [run](../reference/Report.run.md#sverify.Report.run): sverify skips a record without either, with a `ProfilePluginWarning`. `sverify.profiles.plugins()` is read-only; to add a record while a process runs, use `with sverify.profiles.installed(PLUGIN):` ([\#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
- Rename a plugin whose engine is [portable](../reference/types.Postcondition.md#sverify.types.Postcondition.portable) or [reference](../reference/io.Resolver.md#sverify.io.Resolver.reference): sverify skips both names, with a `ProfilePluginWarning` ([\#4277](https://github.com/AlexanderNenninger/sverify/issues/4277)).
- Expect a route to refuse what your writer refuses. By default, [Dialect.refuse_plan](../reference/sql.Dialect.md#sverify.sql.Dialect.refuse_plan) now writes the plan without running it, and raises what the writer raises. If you override it, call `super().refuse_plan(...)` to keep that. An engine without a SQL dialect can define `Runtime.refuse_plan` ([\#4359](https://github.com/AlexanderNenninger/sverify/issues/4359)).
- Expect [Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql) to raise what your [Dialect.refuse_plan](../reference/sql.Dialect.md#sverify.sql.Dialect.refuse_plan) raises, also for a dialect whose engine has no profile. Only a route asked it before ([\#4277](https://github.com/AlexanderNenninger/sverify/issues/4277)).
- Rebuild your package's checker against sverify 0.12's Lean sources. In your own, move `alsoProbed` and [missing](../reference/engines.Store.md#sverify.engines.Store.missing) from the `ProfileTable` to the `EngineProfile`, and state its `exactRuns`, whether a theorem covers the engine's exact run ([\#3575](https://github.com/AlexanderNenninger/sverify/issues/3575)).
- Prove your engine's soundness theorem in full. Your package's Lean build fails where the theorem rests on a `sorry` of its own, or on an axiom outside sverify's [trusted base](../design/trusted-base.md), and the engine's profile can't be registered until then. Build the checker you release with `check_generated`: a quick build may leave the generated proofs of sverify's engines unchecked ([a profile's Lean side](../design/engine-profiles.md#a-profiles-lean-side), [\#5008](https://github.com/AlexanderNenninger/sverify/issues/5008)).


## QUALIFY in a CTE, and other clauses that 0.11 ignored

0.11 dropped or misread some clauses of a SQL query, among them a `QUALIFY` in a CTE or a derived table and a `LIMIT` after a query in parentheses, so a proved plan could return other rows than its SQL. The rows of these fixes are in the table of soundness fixes below, under Checker, from "A nested `QUALIFY` keeps its filter" on. Rows that a plan with one of these returned or stored under 0.11.0 can be wrong. Run the plan again with 0.12.0 and compare. Where 0.12.0 refuses the query now, rewrite it first. Otherwise, the first refresh with 0.12.0 computes the stored node again and replaces its table. It stops with a `ValueError` and writes nothing for a node with an [arrives_within](../reference/arrives_within.md#sverify.arrives_within) on a [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink), and for one over [from_query](../reference/io.from_query.md#sverify.io.from_query) or [from_files](../reference/io.from_files.md#sverify.io.from_files) if a stored row isn't in the new result. Write such a node to a new sink and compare, or stay at the same place: move the old table away and refresh. The old table keeps its rows; the new table, as with a new sink, holds only what the source still has. A node that keeps final time buckets and reads a corrected table keeps the wrong values in those buckets, with only a general warning: write it to a new sink too.

<span id="soundness-fixes-and-their-evidence-0-12"></span> \### Soundness fixes and their evidence

These changes correct a proof or a value that 0.11 gave wrongly. The tables name each one, by area. The second column says what you may have got:

- value: a run, a refresh or written SQL gave a wrong value. Run it again.
- proof: a contract was proved, or a check passed, that need not hold. Verify it again.
- misread: sverify read your SQL, Ibis expression, dbt project or file as something else, so its proof and its values are about another query. Verify and run it again.


### Decisions about what an operation means

| Changelog entry (0.12.0) | What you may have got | Decision |
|----|----|----|
| [abs](../reference/types.Within.md#sverify.types.Within.abs) of a double clears the sign (#3774) | value | [D57](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/docs/decisions.md#d57-a-doubles-abs-clears-the-sign) |
| A virtual table's timestamp cells have their column's precision (#4077) | misread | [D61](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/docs/decisions.md#d61-timestamp-precisions) |
| `log(+∞, +∞)` is a domain error (#4441) | value | [D37](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/docs/decisions.md#d37-no-operation-creates-a-nan) |
| A left join's condition no longer guards an expression above the join (#3993, \#4019): a report could leave out that the expression may raise | proof | [D81](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/docs/decisions.md#d81-the-loose-reading-of-a-left-join-keeps-no-fact-from-its-condition) |
| A timestamp moved past ±(2⁶³ − 2) microseconds raises (#4215) | value | [D82](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/docs/decisions.md#d82-a-computed-timestamp-keeps-clear-of-the-ends-of-64-bits) |

The tables below list the other fixes, by area.


### SQL

| Changelog entry (0.12.0) | What you may have got | What was wrong |
|----|----|----|
| SQL refuses a decimal remainder with FLOOR or NULL-on-zero (#4357) | value | `-7 % 3` with `FLOOR` was written as `-1`, where `2` was meant |
| Seven more queries mean what DuckDB computes (#4351) | misread | for example, a `USING` join after a comma join was joined to the wrong sources |
| Seven more constructs as the engines compute them (#4329 to \#4335) | misread | for example, `QUALIFY` did not filter before `DISTINCT` and `LIMIT` |
| A QUALIFY name that is both an input column and an alias (#4351) | misread | it was read as the output column, which kept the wrong row |
| SQL DuckDB refuses is refused (#4351) | misread | `time_bucket` ignored an offset's months |
| `date_diff` with a computed unit (#4598) | misread | `'m' \|\| s` was read as minutes |
| `list_extract` with a computed index (#4598) | misread | it read one element too far |
| A FROM-first query joining a series (#4598) | misread | its joins were dropped |
| A set operation's `ORDER BY 1` (#4598) | misread | it sorted by nothing when the select list repeated a column name, so a plan with `LIMIT` could return the wrong row |
| An UNNEST element's type (#4598) | misread | it was compared as an integer where DuckDB compares doubles |
| DECIMAL cast of non-ASCII digits (#4599) | misread | it was proved equal to 12, where DuckDB raises |
| Date and timestamp text DuckDB rejects (#4599) | misread | forms such as `'20240101'` were given a value |
| A Spark decimal literal has the type Spark gives it (#4351) | misread | a literal with exactly 38 digits after the point, such as `0.` and 38 digits, was read as a `DOUBLE` |
| `GROUP BY all` beside a column named `all`, on Spark (#4667) | misread | it was read as `GROUP BY ALL`, where Spark groups by the column |
| Integer literals in `coalesce` and under two minus signs (#4351) | misread | `coalesce(100) + x` with a `TINYINT` `x` gave 200, where DuckDB raises |
| The type of a `USING` key (#4351) | misread | it was the wider of the two, where DuckDB takes one column's |
| Constant doubles cast to a decimal (#4351) | misread | 0.5 stayed 0.5 at scale 37, where DuckDB gives 0.4999… |
| `UNPIVOT` over a column list (#4351) | misread | the list renamed the output, so values and names were wrong |
| A `DATE` against a zoned constant (#4351) | misread | the zone was dropped |
| A series bound cast to `TIMESTAMP(0)` (#4351) | misread | the series started at .7 seconds, where DuckDB rounds to 1 |


### Ibis

| Changelog entry (0.12.0) | What you may have got | What was wrong |
|----|----|----|
| Comparisons with float constants, `substr` and slices as DuckDB reads them (#4352) | misread | they were read otherwise than DuckDB reads Ibis's SQL |
| `nunique()` of a table (#4337) | misread | it counted NULL |
| Window ranks (#4338) | misread | they did not count from 0 inside an expression |
| Mixed operands (#4340, \#4341, \#4343) | misread | they were compared at another type than Ibis's SQL uses |
| Narrow integer casts (#4345) | misread | the target's range was not checked |
| Inputs' schemas and NULLs (#4324, \#4326, \#4327) | misread | `lag()` of a non-NULL column was taken as non-NULL |
| `lag` and `lead` by an interval or another column's offset (#4352) | misread | the offset was read as something else |


### Checker

| Changelog entry (0.12.0) | What you may have got | What was wrong |
|----|----|----|
| A postcondition that may raise is not proved (#4469) | proof | `x + 1 > 0` was proved where `x` could be the largest BIGINT, though `x + 1` overflows there |
| A key that names a column is refused (#4475) | proof | in a contract given to the checker as JSON, or an imported export, it dropped out, leaving the empty key, which says the table has at most one row |
| Value functions over RANGE frames follow the window's order of ties (#4492) | value | with `rows="sequence"`, or beside a function that reads the order of ties such as `ROW_NUMBER`, `FIRST_VALUE` over a running RANGE frame could pick another of the tied rows |
| Constants mean what a column holding them means (#4441) | proof | a plan that negates the smallest value of a narrower integer type, written as a cast constant, was proved without reporting the overflow |
| A timestamp column's range follows its precision (#4475) | proof | 0.11 may have done this: a count of nanoseconds was taken to lie within the microseconds' calendar bounds |
| A window function over distinct values (#4438) | misread | in a Substrait plan of your own, a window sum over distinct values was read as a sum over all of them |
| A decimal cast to FLOAT (#4440) | proof | it was read as a cast to DOUBLE |
| A list cast narrows each element (#4382) | value | the cast was dropped, so an `array<int8>` could hold 300 |
| Five malformed plans (#4441) | misread | sverify read them as another plan, where it now refuses them |
| Bounds cover subnormal results (#3958) | proof | an engine function's error bound was 0 there |
| Rewritten plans read back (#4260) | misread | an emptied `UNION ALL` branch became integer, so a double `SUM` above it ran as integers |
| A cast of a window's average reads its result type (#4439) | value | in a Substrait plan of your own, a cast of a decimal window average to an integer read the average at another scale, and could give a far too large value |
| Narrow integer arithmetic overflows at its declared width (#5257) | proof | `any_value(a) + 1` with an INTEGER `a` was proved free of overflow and computed at 64 bits, where DuckDB raises past 2147483647 |
| Pipe syntax is refused (#5276) | misread | `FROM t \|> ORDER BY x \|> LIMIT 1 \|> WHERE x > 1` was read with its steps in another order and filtered before the limit, so a proved plan could return other rows than Spark; write each step as a CTE |
| A nested `QUALIFY` keeps its filter (#5335) | misread | in a CTE, a derived table, a side of a join, a `UNION ALL` or an `EXISTS` the filter was dropped, so a deduplication kept every row; compute again what 0.11 computed that way |
| A clause after a query in parentheses is refused (#5329, \#5332) | misread | `SELECT a FROM ((SELECT a FROM t) LIMIT 1) s` was read without the `LIMIT`, `ORDER BY` or `OFFSET`, also in an OpenLineage event's statement, so a proved plan returned every row; write the clause inside the parentheses, or select from the query: `SELECT * FROM (…) AS q LIMIT 1` |
| A join in parentheses without an alias is refused (#5350) | misread | `FROM ((SELECT a FROM t) y JOIN u z ON …)` was read as its first side alone; give the parentheses an alias, `(… JOIN …) AS s` |
| `UNION (SELECT …)` right after `GROUP BY ALL` is refused (#5354) | misread | the second query was dropped; put the first query in parentheses too: `(SELECT a FROM t GROUP BY ALL) UNION (SELECT a FROM u)` |
| `TABLE t` keeps its clauses (#5340) | misread | `(TABLE t ORDER BY c LIMIT 1)` was read as every row of `t` |
| `VALUES` keeps the columns its alias doesn't name (#5331) | misread | `SELECT * FROM (VALUES (1, 2)) v(x)` lost the second column, which DuckDB names `col1` |
| A position in parentheses sorts (#5336) | misread | `ORDER BY (2)` was read as a constant and sorted nothing; `ORDER BY +2`, a constant, was read as the position, and `ORDER BY +c` as the output column `c` instead of the table's; both are refused |
| Sorting by a replaced column is refused (#5337) | misread | `SELECT * REPLACE (0 - c AS c) FROM t ORDER BY c` sorted by the table's `c`; sort by the column's position, or in a `SELECT` around it |
| Spark's `count` of a changed or distinct `*` is refused (#5329) | misread | `count(* EXCEPT (b))`, `count(DISTINCT *)` and `count(*, a)` were read as `count(*)`, which also counts rows Spark leaves out; write `count(CASE WHEN a IS NOT NULL AND … THEN 1 END)` with the columns named, or count the rows of a CTE `SELECT DISTINCT a, … WHERE a IS NOT NULL AND …` |
| An ODCS rule that counts groups of changed rows is unread (#5333) | misread | a rule over a sample, an `UNPIVOT` or a renamed column was read as [rows_per](../reference/rows_per.md#sverify.rows_per) of the object's own rows |
| Runs of one Spark session read their own tables (#4499) | value | runs in several threads that each had a table of the same name registered it under that name, and could read each other's rows; compute again what 0.11 computed that way |


### Contracts and reports

| Changelog entry (0.12.0) | What you may have got | What was wrong |
|----|----|----|
| A check keeps every decimal of a `Decimal` bound (#5146) | proof | with more than three decimals, the bound was rounded in a check on a table Ibis runs on DuckDB, such as a memtable, and in [sverify.odcs.export](../reference/odcs.export.md#sverify.odcs.export): `_.h >= Decimal("1.1234")` accepted 1.1231. Ibis's own `execute` may still round it in 0.12 (#5149) |
| Conditions keep their numbers exact (#4475) | proof | `sv.approx` rounded an integer column's bounds: a zero tolerance at `2**53 + 1` selected `2**53` |
| A relative tolerance no longer accepts values that overflow (#4502) | proof | comparing two results under `sv.within(rel=...)` with [rel](../reference/types.Within.md#sverify.types.Within.rel) above about 1.8 found `1e308` and `-1e308` equal |
| Four ways a contract could be proved under the wrong assumptions (#4352) | proof | for example, the report left out the preconditions the proof assumed of an Ibis table named `sverify_context` |
| Export refuses an integer bound a double would round (#4959) | misread | an integer bound over 2\*\*53 reached the contract as a different bound |
| A report's run checks a postcondition it could not prove (#4267, \#4268) | value | [run](../reference/Report.run.md#sverify.Report.run) returned results that broke an unproved postcondition |
| A transform's proof is redone when a function condition changes (#4325, \#4470 to \#4472) | proof | a changed function condition reused the old proof |
| A SQL postcondition's case (#4473) | proof | `A` for the output `a` skipped that column's checks |
| An open choice upstream (#4474) | proof | a transform over it was reported determined |
| Calendar bounds of computed dates (#4475) | proof | a composed input's computed dates were assumed in range |
| An imported export (#4475) | proof | its stored facts were taken on trust |
| A transform's input taken by default (#4475) | proof | an input taken by default skipped its [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) |
| A regular expression with a space (#4475) | proof | a pattern with a space was taken for the ASCII-only fact |
| Each transform's own proof (#4498, \#4502) | proof | a node could carry the later transform's report |
| SQL for a postcondition checked only on data (#4500) | value | the SQL carried no check |
| Two runs on one connection (#4502) | value | the second run's parameters could replace the first's |
| Input checks under the plan's semantics (#4623) | proof | conditions were always read under the portable semantics |
| A requirement on another transform's doubles (#4623) | proof | it was proved as if the producer's doubles were exact |
| A condition by position (#4628) | proof | `_[2]` could constrain a later column |
| Input checks with a table missing from the connection (#4646) | proof | its preconditions were never checked, yet the check passed |
| Result equality (#4502) | proof | an integer column equalled a Boolean one |
| The testing helpers compare every expected column (#4272) | proof | `assert_contract(expected=...)` passed where an expected row named a column the output lacks, or left one out |
| A transform's `*args` and `**kwargs` (#4502) | proof | tables passed through them skipped the preconditions [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) states |
| Input checks compare TIME, instant, interval and list columns (#4355) | proof | a column of another type was accepted, such as text for a `TIME` |
| Equality of decimals inside lists and structs (#4502, \#4537) | proof | `decimals="exact"` did not compare their scales |
| ODCS rules read as what they state (#4273) | misread | a percentage rule that lets rows fail was read as one that every row meets |
| A Substrait import refuses what it does not know (#4962) | misread | an unknown [floats](../reference/types.Lenses.md#sverify.types.Lenses.floats) value was read as [plan](../reference/io.Stored.md#sverify.io.Stored.plan), and the report said proved |
| A transform proves again when the engines or the checker change (#4641) | proof | in one process, a later call kept the first call's proof after `SVERIFY_CHECKER` named another checker |
| A check against a sink by a transform's name (#4502) | proof | `sverify check file.py:<transform> --against-sink` compared nothing and exited 0 |
| `sv.approx` keeps a decimal column's bound, and a float bound of an integer column, exact (#5144) | proof | with a bound above 2\*\*53, the edge of the tolerance was rounded to a double, so a value just outside it was accepted: `sv.approx(_.h >= 9007199254740994.0, abs=1.0)` was proved of a column that holds 9007199254740992 |
| A large `Decimal` bound that ends in zeros is written in full (#5153) | proof | above about 1.4e14 it was exported with an exponent, which DuckDB reads as a double: `158444026813430` read as 158444026813430.016 in the ODCS export, the OpenLineage facet and a sink's contract record |
| [robust_on](../reference/types.Postcondition.md#sverify.types.Postcondition.robust_on) names no engine for an unproved error bound (#5233) | proof | it named DuckDB, Polars and Spark as proved for a postcondition such as `AVG(CAST(d AS DOUBLE)) <= 101` with a decimal `d` |


### Runs on an engine

| Changelog entry (0.12.0) | What you may have got | What was wrong |
|----|----|----|
| Polars keeps a list of lists (#5126) | value | `ibis.array([t.a, t.b])` held the items of `a` and `b`, so its length was wrong and a filter on it dropped rows |
| An IEEE division reads the options of `/` (#5114) | proof | under `semantics="duckdb"`, a bound proved of `x / 3.0` was carried to Polars, whose last digit can differ |
| A plan's raise always raises on Spark (#4511) | value | Spark gave NULL where a plan's raise should raise |
| A statistical aggregate that is NaN though no input is NaN raises (#4863) | value | `VAR`, `STDDEV`, `COVAR` and `CORR` returned the engine's NaN where the portable semantics has none |
| The run-time check of an assumed overflow refuses open rows (#4261) | proof | a `LIMIT` without a total order, or `ANY_VALUE`, left the rows open and the check ran anyway |
| A window over ties that chooses rows is open for the assumed check (#4629) | proof | a filter such as `ROW_NUMBER() OVER (...) = 1` over ties could keep other rows in the check than in the run |
| Polars reads more plans' types as the model does (#4359) | value | a virtual table's TIME cells, counts of microseconds, were read as nanoseconds on Polars |
| Split keys compare by value across string, binary and decimal types (#4309) | value | an equal key on two shards went unnoticed when the shards held it in two types, so a keyed `DISTINCT` could return it twice |
| [run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) refuses an observation it cannot keep (#4953) | value | `rows="sequence"` was accepted and ignored |
| DuckDB reads a widened input (#4490) | value | `float32` columns were added in single precision |
| Spark regex search (#4491) | value | `x$` matched `'x\n'` |
| Spark variable substitution (#4492) | value | Spark replaced `${name}` inside a string literal |
| Spark runs read their own tables (#4492) | value | a concurrent run could supply the rows |
| Struct fields that differ only in case (#4492) | value | for `a` and `A`, DuckDB gave the first one's values for both |
| A window sum between infinities (#4492) | value | it did not raise the domain error |
| Polars ROWS offsets near 2⁶³ (#4359) | value | they gave NULLs |
| Polars reads columns by name (#4310) | value | a reordered table was read with its values swapped |
| Scans with equality deletes (#4488, \#4489) | value | rows the delete does not reach were dropped |
| DuckDB helper columns (#4312, \#4313, \#4349) | value | duplicates of a key named `n` were not counted |
| A nested date read in place (#4475) | proof | a year of at most 9999 was proved and 10000 returned |
| Polars keeps the double cast in a window `MIN` and `MAX` (#4356) | value | integers came back where the plan declares doubles |
| A dialect's refusals hold wherever SQL is written (#4606, \#4641) | value | [sverify.engines.plan.to_sql](../reference/engines.plan.to_sql.md#sverify.engines.plan.to_sql) and `to_sql(optimize=True)` wrote SQL for a plan the engine's dialect refuses |
| An engine without a profile has no bound on its doubles (#4171) | proof | for a plugin that states a translation and no checker profile, a sum of doubles got a route of class `exact` |
| A checked window over ties keeps one order (#4672) | proof | on DuckDB and Polars, the check of an assumed overflow could read ties in a different order than the run; no wrong result was found |
| A node's SQL is its report's SQL (#4501) | value | under `semantics="duckdb"`, [Node.to_sql](../reference/Node.to_sql.md#sverify.Node.to_sql) wrote SQL that raised where DuckDB gives infinity, and SQL that read `sverify_context` without binding it |
| [run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) with a tolerance refuses a `HAVING` on a split double (#4319) | proof | the groups kept could differ, whatever the tolerance |
| Spark negates a `DECIMAL(37, 37)` exactly (#4359, \#5158) | value | `-x` and `abs(x)` came back without the last decimal place, so `-x` of `5E-37` gave `-1.0E-36`, or raised for values near 1 |
| A correlation of very small or very large values raises (#5117, \#5191) | value | with inputs bounded in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) the contract was proved, and `CORR` returned a wrong number, such as 0.8998 for 1.0 near 1e-81 or 0.0 for 1.0 at 1e77 on Spark and Polars, and -1.0 for -0.7776 near 1e-162 on DuckDB |
| An order or a distinct count over a rounded double is refused (#5200) | value | `FIRST`, `LAST`, [collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) and `group_concat` ordered by a sum of doubles, `COUNT(DISTINCT ...)` and `MODE` of one, and a remainder computed from one could give a wrong value under a proved contract |
| `HAVING` on a sum of sums of doubles is refused (#5214) | value | the check on the data covered the outer sum alone, so a group could be kept or dropped wrongly |
| A rerun of a plan under `semantics="duckdb"` that ranks by a sum of doubles is refused (#5201) | proof | `reproducible=` accepted it, and a sink's default did too, though two runs could give different rows; the contract itself held |
| The sign of a difference from a rounded double is refused (#5205) | value | `0.1 - AVG(x) >= 0` with `x` at most 0.1 was proved, and DuckDB and Polars could return -1.4e-17 |
| A root or logarithm of a rounded double is refused where it may leave the domain (#5204) | value | `sqrt(0.1 - AVG(x))`, and `ln`, `log10`, `log`, `asin` or `acos` at the edge of their domain, gave NaN on DuckDB and NULL on Polars under a proved contract |
| Arithmetic that may overflow on the engine alone is refused (#5204, \#5230) | value | `AVG(x) * k` close to the largest double gave an infinity on DuckDB, and `AVG(x) * k * 0.0 + 1.0` a NaN, under a proved contract; Polars raised |
| Spark's statistics and DuckDB's covariance and correlation are tested, not proved (#5236, \#5240) | proof | the report said proved, but the proofs did not cover the calculation the engines run; no result was found wrong |


### Refreshes, sources and sinks

| Changelog entry (0.12.0) | What you may have got | What was wrong |
|----|----|----|
| A refresh holds where the portable semantics refuses an overflow (#4647) | value | a refresh committed `inf` for a `SUM`, `AVG`, `VAR`, `STDDEV`, `COVAR` or `CORR` of finite doubles that overflows |
| A semi join that reorders its columns keeps each value under its name (#4299) | value | the maintained rows carried values under the wrong names |
| Sources, sinks, [asof_join](../reference/asof_join.md#sverify.asof_join) and `sv.sql` no longer drop data or error types (#4271) | value | an `"append"` or `"snapshot"` batch dropped its deletes while the cursor moved past them |
| Incremental store: four fixes (#4294) | value | a source whose old files were vacuumed and whose new snapshot is empty kept the deleted rows in its views |
| Fused nodes (#4878) | proof | an unproved middle node refreshed with `status: proved` |
| In-place views (#4131) | value | dates outside the calendar were published unchecked |
| Table-wide conditions (#4296) | proof | skipped files could hide a duplicate key |
| Quarantine copies (#4298) | value | a node could drop a row the source still held |
| Quarantine index (#4354) | value | the wrong rows were set aside |
| Context views (#4300, \#4301) | value | a restart kept the previous run's timestamp |
| Whole-table checks (#4304) | proof | a check could pass while the sink broke it |
| Whole-output guarantees (#4305) | proof | one proved from the source could break after expiry |
| Late rows behind a flooring cast (#4475) | value | a bucket could be retired too early |
| Iceberg v1 (#4307) | value | a refresh missed later appends |
| Iceberg snapshots (#4308) | proof | an old snapshot claimed a guarantee its rows broke |
| Struct-field filter (#4311) | value | matching files were skipped |
| Source cursors (#4320) | value | a job resumed over rows its source no longer holds |
| A sink's record of its source versions (#4321) | value | a sink skipped a state whose versions had the same sum |
| A view with a scalar subquery (#4322) | value | it stayed stale after a refresh |
| A metric over the whole table (#4465) | value | untouched groups kept stale values |
| A restart that cannot resume keeps the final time buckets (#4303) | value | it rebuilt the sink from the current source, which lost buckets whose rows the source had expired |
| A restart after someone else changed rows of a sink with final time buckets (#4595) | value | it rebuilt the sink from the current source, with the same loss; it now raises a `ValueError` and writes nothing |
| A refresh's `reproducible=` adds to each sink's (#4937) | proof | a looser value let a rerun through that the sink refused |
| A refresh narrows doubles exactly (#4319) | value | a double was rounded to the pipeline's `float32` column without a warning |
| Iceberg rollbacks (#4320) | value | a sink kept the rows of a snapshot its source had given up, and a rolled-back sink table was read under a later write's contract |
| A node that stops dropping time buckets keeps the final ones (#5169) | value | after [arrives_within](../reference/arrives_within.md#sverify.arrives_within) was removed, the next delete of old rows in the source removed final buckets from the sink, or left rows computed from what remained of them |
| Two jobs that refresh one node at once (#5217) | value | rows could be stored twice |
| A stored node checks a filter on a sum of doubles (#5207) | value | with a `LIMIT`, a window, a `COUNT(DISTINCT ...)`, a `MIN` or a `MAX` beside it, or without pandas installed, the table could lack a group or hold one too many where the sum lay close to the threshold |


### sverify-dbt

| Changelog entry (0.12.0) | What you may have got | What was wrong |
|----|----|----|
| Only what the check proved (#4270) | proof | a project with a contract error could read `"proved"` |
| The relation dbt builds (#4518, \#4526, \#4527) | misread | an incremental model's constraints were taken as facts about its table |
| Selector names (#4519) | proof | an unproved test sharing a name was skipped |
| Table modifiers (#4520) | misread | `TABLESAMPLE` and the like were dropped |
| Names of CTEs, columns and relations (#4521, \#4522, \#4529) | misread | a CTE differing in case read the source |
| NULLs and arguments (#4523 to \#4525) | proof | `expect_column_values_to_be_in_set` let a NULL pass |
| Test arguments (#4530) | misread | some tests were proved as something other than what dbt runs |
| Manifest gaps (#4530) | proof | tests were left out of `dbt build` as proved where a project macro changes what dbt runs |
| `skippable` (#4940) | proof | it was true for tests that could not be checked |
| An overridden table materialization (#4360) | misread | a contract's `not_null` constraints were taken as facts about the built table |

<span id="after-010"></span>


# From 0.10 to 0.11

Pass input tables to `sv.sql` in a mapping: `sv.sql(query, orders=orders)` becomes `sv.sql(query, tables={"orders": orders})`. Keys such as [name](../reference/io.Secret.md#sverify.io.Secret.name) and [dialect](../reference/types.Reading.md#sverify.types.Reading.dialect) are then ordinary table names. A step inside [pipe](../reference/Node.pipe.md#sverify.Node.pipe) still takes its inputs from the pipeline.

A route and a report's meaning name the profile their proof is under [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics), as `Report.semantics` and the report's JSON already do: `route.profile` becomes `route.semantics`, and `report.meaning.profile` becomes `report.meaning.semantics`.

`sv.transform` infers its semantics as `sv.verify` does: a body whose SQL is all `sv.sql(..., semantics="duckdb")` is verified under DuckDB's semantics. To keep the portable semantics there, say so: `@sv.transform(..., semantics="portable")`.

With several engines installed and none marked the default, name the engine a plan runs on: `node.refresh(engine="polars")`, `report.run(con, "polars")`. Before, sverify took whichever it found first.

`sv.asof_join` has no `max_pairs`: remove the argument. Every engine runs the join as its own sorted as-of join ([\#3824](https://github.com/AlexanderNenninger/sverify/issues/3824)). No run counts pairs or refuses a join for their number. `sv.asof_join(left, right, on="ts", by="device", max_pairs=None)` becomes `sv.asof_join(left, right, on="ts", by="device")`. A run on your own Spark session needs `spark.conf.set("spark.sql.join.asofJoin.enabled", "true")` up to 0.11.

A join with a [tolerance](../reference/engines.Sharded.md#sverify.engines.Sharded.tolerance) runs on DuckDB as before. On Polars and Spark it runs under a bound on its `on` column, which keeps `on - tolerance` from overflowing. [verify](../reference/verify.md#sverify.verify) names the bound; state it in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), as in `sv.verify(joined, requires={"trades": [_.ts >= datetime(2000, 1, 1)]})`. A run that keeps the check of `on - tolerance`, such as one with `unverified=True`, is refused there. On Spark the plan must also have no other runtime check left, until [\#3833](https://github.com/AlexanderNenninger/sverify/issues/3833).

The first refresh after the upgrade computes every node stored in a sink once, and writes its table in full: a sink's record now names the conditions that set rows aside, and a record from 0.10 or earlier doesn't. The node's [started](../reference/types.StageRefresh.md#sverify.types.StageRefresh.started) says the record predates them. A node whose quarantining condition is a callable computes at every restart; state the condition as an Ibis deferred (`_.amount >= 0`) or SQL to resume it.

`report.rewrites.rules` lists only the rules of the rewrite a run is given, and is empty where `report.rewrites.gate` is set. Code that read a rule there to learn what the analysis found reads the gate as well.

The report's JSON is format 6: [rewrites](../reference/Report.rewrites.md#sverify.Report.rewrites) is an object with the fields of `report.rewrites`, and the top-level `run_gate` is gone. A reader of the JSON takes the gate from `rewrites.gate`, and the rules by id from `rewrites.rules` in place of the checker's sentences. [Report.from_json](../reference/Report.from_json.md#sverify.Report.from_json) reads formats 2 to 5 as before:

``` json
{"rewrites": ["DISTINCT on a key"], "run_gate": null}
```

becomes

``` json
{"rewrites": {"rules": ["distinct_key"], "gate": null, "runs": {}}}
```


# From 0.9 to 0.10

0.10.0 keeps no deprecated alias: an old spelling raises, and [`tests/test_breaking_0_10.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/python/tests/test_breaking_0_10.py) runs each one.


## `ProfilePendingWarning` is gone

`verify(semantics="polars")` and `"spark"` no longer warn. The report holds `Report.meaning` ([sverify.types.Meaning](../reference/types.Meaning.md#sverify.types.Meaning)): whether the postconditions hold under that engine's own profile, and the options that leave them open. Drop the filter or `except` that named the warning.

``` python
import warnings

import sverify as sv
import sverify.errors

# 0.9
with warnings.catch_warnings():
    warnings.simplefilter("ignore", sverify.errors.ProfilePendingWarning)
    report = sv.verify(query, semantics="polars")
# 0.10
report = sv.verify(query, semantics="polars")
report.meaning.verdict  # the verdict under Polars's own profile
report.meaning.open     # the options that leave them unproved there
```


## [sverify.engines.plan.to_sql](../reference/engines.plan.to_sql.md#sverify.engines.plan.to_sql) writes every check

[to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) no longer takes `guards=` or `unchecked=`: SQL from it checks the preconditions on the data it reads. A run that may drop checks where a proof allows it is [Report.run](../reference/Report.run.md#sverify.Report.run), which decides that from the report.

``` python
from sverify.engines.plan import to_sql

# 0.9
sql = to_sql(plan, "duckdb", guards=False)
# 0.10
sql = to_sql(plan, "duckdb")          # every run-time check written
table = report.run(con, "duckdb")     # drops the checks the proof allows
```


## `sverify.contracts` re-exports nothing

0.9.0's changelog said so, and 25 names it imported for its own use still imported from it. They are private there now. Import them from [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) and `sverify.types`.

``` python
# 0.9
from sverify.contracts import Report, unique
from sverify.contracts import Issue, Lenses
# 0.10
from sverify import Report, unique
from sverify.types import Issue, Lenses
```


## A pipeline reads its in-memory sources in place

A pipeline reads a [StaticSource](../reference/io.StaticSource.md#sverify.io.StaticSource)'s table, or a `sverify.io` source's, in place, at the version it consumed. A refresh whose change does not start at the version the pipeline holds is refused, since a source's deletes hold against that version only. A source of your own returns, from `changes(since)`, a batch that starts at `since`.

``` python
# 0.10: a sketch of a source of your own
def changes(self, since, until=None):
    batch = ...                     # the changes after version `since`
    assert batch.start == since     # else the refresh is refused
    return batch
```


## Add every view before the first refresh

A pipeline stores only the columns its views and preconditions read. A view added after the first refresh that reads a column the store dropped is refused, so add every view before the first refresh.

The refusal names the column. To add such a view later, build the pipeline again with every view in place.


## A zero comes as the engine gives it

A run gives each zero as the engine computes it, and sverify promises a double's zero up to its sign. A rerun compared under `sv.equivalent(zeros="exact")` is refused where the engine's zero may change between runs: a `MIN`, `MAX` or key of doubles, and on Polars `+` and `-` of doubles. Compare under `zeros="canon"`, or fix the member in the plan with a tie-down above the pick, which the report suggests (a `MIN`, `MAX` or `QUANTILE_DISC`).

``` python
# 0.9: passed, since a shim fixed the sign
report.run(con, "polars", reproducible=sv.equivalent(zeros="exact"))
# 0.10
report.run(con, "polars", reproducible=sv.equivalent(zeros="canon"))
# or, in the plan, a tie-down above the pick:
# CASE WHEN m = 0.0 THEN 0.0 WHEN isnan(m) THEN CAST('NaN' AS DOUBLE) ELSE m END
```


## Soundness fixes and their evidence

Each soundness fix of 0.10.0 that refuses or changes a proof, with the engine fact, upstream record or decision behind it.

| Changelog entry (0.10.0) | Evidence |
|----|----|
| `round(x, d)` on DuckDB 2.0.1 gives the portable profile's value at a midpoint (#2825) | [`duckdb-round-digits-3`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/engines/duckdb/facts/duckdb-round-digits-3.json) |
| `atan2` of a zero and a non-positive `x` raises (#2787) | [`polars-atan2`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/engines/polars/facts/polars-atan2.json), [D76](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/docs/decisions.md#d76-the-reference-raises-where-a-zeros-member-decides-the-result) |
| Each engine states what a rerun gives (#2628) | each statement's facts, for example `duckdb-window-sum-order`, `polars-corr-degenerate-ungrouped`, `spark-zero-sign` |
| A zero result is the engine's own member of the class (#2510) | `polars-zero-add`, `polars-min-max-zero`, `polars-zero-order`, `polars-zero-sign-streaming` |
| A double `SUM` or `AVG` of zeros on Polars is the portable profile's `+0.0` (#3029) | [`polars-sum-negative-zero`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/engines/polars/facts/polars-sum-negative-zero.json), [`polars-literal-sign`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/engines/polars/facts/polars-literal-sign.json), ruling 367 |
| Polars raises on non-ASCII text where engines differ (#2857) | the R3 probes in \#2857 |

These rest on sverify's own reading of a plan, so no engine fact applies:

| Changelog entry (0.10.0) | What was wrong |
|----|----|
| A rank over a double sum is refused where the sum is inexact (#2573) | the checker's error bound named only some double outputs, and a window's keys were not row decisions; `test_routes.py::test_two_engines_rank_the_same_double_sums_differently` is the counterexample |
| A decimal quotient runs on DuckDB at every scale it verifies (#2844) | the written quotient's tail overflowed a HUGEINT at a 19-place step |


# From 0.8 to 0.9

Each breaking change of 0.9.0 has a migration note below: what to write in its place, with an example. [The changelog](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/docs/CHANGELOG.md)'s 0.9.0 section lists the changes, and [Stability in 1.x](stability.md#the-python-api) states the rule each break follows. The last section names the engine fact or upstream record behind each soundness fix of 0.9.0.

0.9.0 keeps no deprecated alias. An old spelling raises. Through 0.10, a renamed name of a public module read as an attribute (`sverify.types.Observation`) and a removed flag also said what replaced them. After 0.10 they raise Python's own `AttributeError`, `ImportError` or argument error, and the notes below name the replacement ([\#3390](https://github.com/AlexanderNenninger/sverify/issues/3390)). A sink that sets `_keeps_retired` still raises a `TypeError` naming [keeps_retired](../reference/io.Sink.md#sverify.io.Sink.keeps_retired). [`tests/test_breaking_0_9.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.3/python/tests/test_breaking_0_9.py) runs each old spelling.


## Install

Each engine is an extra of its own, and `pip install sverify` installs none.

``` bash
pip install 'sverify[duckdb]'
```

Use `sverify[polars]`, `sverify[spark]` or `sverify[all]` for the others. `sv.verify`, the SQL dialects and `report.to_sql` need no engine up to 0.12.


## Python names


### [Report.verdict](../reference/Report.verdict.md#sverify.Report.verdict) replaces `Report.proved`

`bool(report.verdict)` raises `TypeError`, so compare with the verdict you expect.

``` python
# 0.8
assert report.proved
# 0.9
assert report.verdict == sv.Verdict.PROVED
# either proved value, as the old `proved` read
assert report.verdict in (sv.Verdict.PROVED, sv.Verdict.PROVED_WITH_CHECKS)
```


### A custom sink sets [keeps_retired](../reference/io.Sink.md#sverify.io.Sink.keeps_retired)

0.8's custom sinks set `_keeps_retired`. 0.9 reads the class attribute [keeps_retired](../reference/io.Sink.md#sverify.io.Sink.keeps_retired) alone, and refuses a sink class that sets the old one.

``` python
# 0.8
class ParquetSink(Sink):
    _keeps_retired = True
# 0.9
class ParquetSink(Sink):
    keeps_retired = True
```


### `semantics="portable"`

The semantics every engine reaches is `"portable"`, and `"reference"` is refused.

``` python
# 0.8
sv.verify(expr, semantics="reference")
# 0.9
sv.verify(expr, semantics="portable")  # the default
```


### The deprecated aliases

Each row of "Breaking: deprecated aliases are removed" in the changelog, old form first:

``` python
from sverify.io import Changes                     # was sverify.Changes
report = sv.Report.from_substrait(data)            # was sv.from_substrait(data)
from sverify.testing import FlightLog              # was sverify.io.FlightLog
sink.contract()                                    # was sink.committed()
delta_sink.maintain(vacuum_retention="7d")         # was maintain(vacuum="7d")
iceberg_sink.maintain(snapshot_retention="7d")     # was maintain(expire="7d")
FlightSource(uri, "orders", credentials="flight")  # was FlightSource(..., token=...)
run_sharded(plan, reproducible=sv.equivalent(floats="plan"))  # was float_order="any"
sv.sql(query, name="orders")                       # was sv.sql(query, as_="orders")
sv.arrives_within("ts", timedelta(hours=1))        # was arrives_within("ts", hours=1)
sv.rows_per("a", "b", at_most=3)                   # was rows_per(["a", "b"], 3)
```

`IcebergSink.create_options_ignored`, `Sink.view` and `SinkChange.native` were internal and have no replacement. For the environment variable:

``` bash
export SVERIFY_PREBUILT_CHECKER=path/to/substrait-check  # was SVERIFY_PREBUILT_CHECK
```


### [References](../reference/types.References.md#sverify.types.References) has `cols`, [table](../reference/Node.table.md#sverify.Node.table) and `others`

A foreign key takes several columns, so its fields are tuples.

``` python
fk = sv.references("customer_id", to=customers.id)
# 0.8
fk.col, fk.other
# 0.9
fk.cols, fk.table, fk.others  # ("customer_id",), "customers", ("id",)
```

Export a report again where it was exported before 0.9.0, so that it reads back.


### Checks on data run the proved plan

A check of [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), of `on_unproved="check"` and of [Report.check_inputs](../reference/Report.check_inputs.md#sverify.Report.check_inputs) runs the plan the checker wrote, on the engine of the table's connection. A condition outside the model raises [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) with the reason; write it in the subset [verify](../reference/verify.md#sverify.verify) reads, which `sv.verify` of the same condition tells you.

`sv.connect()`'s DuckDB runs at the time zone UTC. Name the zone where raw SQL turns a `TIMESTAMPTZ` into text or a calendar value:

``` sql
-- 0.8: the host's zone
SELECT CAST(ordered_at AS DATE) FROM orders
-- 0.9: the zone you mean
SELECT CAST(timezone('Europe/Berlin', ordered_at) AS DATE) FROM orders
```


### [BatchRefresh](../reference/types.BatchRefresh.md#sverify.types.BatchRefresh) and [SinkChange](../reference/io.SinkChange.md#sverify.io.SinkChange)

``` python
# 0.8
from sverify.types import RefreshReport
SinkChange(view, contract, schema, change)
# 0.9
from sverify.types import BatchRefresh
SinkChange(view=view, contract=contract, schema=schema, change=change)
```


### [Report.from_substrait](../reference/Report.from_substrait.md#sverify.Report.from_substrait)

``` python
# 0.8
from sverify.substrait_export import recheck
report = recheck(data)
# 0.9
report = sv.Report.from_substrait(data)
```


### One name for each concept

Every rename of "One name for each concept in the public API" in the changelog, as a job meets it:

``` python
from sverify.types import Lenses, Postcondition  # Observation, CheckedCondition
from sverify.errors import SQLError              # SqlError
from sverify.odcs import ODCSContract            # OdcsContract

issue.suggested_requires                         # issue.hint_needs
route.taken, route.why                           # route.kind, route.reason
route.engine_facts, route.theorem_facts          # route.facts, route.proved_facts
route.probed_version                             # route.version
contract.semantics, stored.semantics             # .profile
stored.location, stored.location_key             # stored.where, stored.where_key
write.inserts, write.deletes                     # write.inserted, write.deleted
batch.assumes, batch.mode                        # batch.trusted, batch.kind
SourceBatch.from_changes(0, 1, inserts=rows, assumes="the log")  # trusted=
SourceBatch.from_snapshot(0, 1, table, why="first read")             # reason=
retention.node                                   # retention.view
FlightSource(uri, "orders", credentials="flight")  # secret=
unread.why                                       # unread.reason
upstream.why, upstream.assertions                # .why_unverified, .evidence
sverify.engines.run(con, node.internal_plan)     # run(con, plan_json)
```

A job that reads the JSON reads the new keys: a route's [taken](../reference/types.Route.md#sverify.types.Route.taken), [why](../reference/types.Route.md#sverify.types.Route.why), [engine_facts](../reference/types.Route.md#sverify.types.Route.engine_facts), [probed_version](../reference/types.Route.md#sverify.types.Route.probed_version) and [theorem_facts](../reference/types.Route.md#sverify.types.Route.theorem_facts), and a write's [inserts](../reference/io.SinkChange.md#sverify.io.SinkChange.inserts) and [deletes](../reference/io.SinkChange.md#sverify.io.SinkChange.deletes). [Report.from_json](../reference/Report.from_json.md#sverify.Report.from_json) and [Contract.from_json](../reference/io.Contract.md#sverify.io.Contract.from_json) read the earlier formats.


### `sverify.contracts`

Import public names from [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) and `sverify.types`.

``` python
# 0.8
from sverify.contracts import unique, Report, Unique
# 0.9
import sverify as sv
from sverify.types import Unique
sv.unique("id"), sv.Report
```


### `RefreshReport.diffed` is a dict

[BatchRefresh.diffed](../reference/types.BatchRefresh.md#sverify.types.BatchRefresh.diffed) maps each view recomputed and diffed to why.

``` python
# 0.8
for view in batch.diffed: print(view)
batch.diffed[0]
# 0.9
for view, why in batch.diffed.items(): print(view, why)
next(iter(batch.diffed))
```


### [Report.needs](../reference/Report.needs.md#sverify.Report.needs), and keyword-only results

``` python
# 0.8
report.needed_text
Batch(rows, n)
# 0.9
[n.text for n in report.needs]
Batch(table=rows, cursor=n)
```

[Report](../reference/Report.md#sverify.Report), [Contract](../reference/io.Contract.md#sverify.io.Contract), [Batch](../reference/io.Batch.md#sverify.io.Batch), [Snapshot](../reference/io.Snapshot.md#sverify.io.Snapshot), [SourceBatch](../reference/io.SourceBatch.md#sverify.io.SourceBatch) and [SinkWrite](../reference/io.SinkWrite.md#sverify.io.SinkWrite) take keywords only.


### One verb for proving, and the plan layer

``` python
# 0.8
report = orders_by_day.check(orders=schema)
@sv.transform(on_unproved="runtime")
from sverify.engines import to_sql
# 0.9
report = orders_by_day.verify(schema)
@sv.transform(on_unproved="check")
from sverify.engines.plan import to_sql
```

`sverify.engines.create_table` and `table_rows` are `con.create` and `con.rows`.


## Command line


### Exit codes run from the best to the worst

A script that tests a code reads [sverify.cli.ExitCode](../reference/cli.ExitCode.md#sverify.cli.ExitCode), whose members keep their names.

| Outcome                         | 0.8.0 | 0.9.0 |
|---------------------------------|-------|-------|
| refused: no route to the engine | 3     | 4     |
| budget exceeded                 | 4     | 5     |
| quarantined                     | 5     | 6     |
| held                            | 5     | 7     |
| error                           | 6     | 8     |

``` bash
# 0.8
sverify refresh pipeline.py:orders || [ $? -eq 5 ]   # quarantined is fine
# 0.9
sverify refresh pipeline.py:orders || [ $? -eq 6 ]
```

``` python
from sverify.cli import ExitCode
if code == ExitCode.QUARANTINED: ...
worst = max(codes)  # the worst of several runs
```


### `check --require-proved`

A node whose postconditions are only checked on the data exits 1 under `--require-proved`. Drop the flag where such a node is accepted, or state what the proof needs:

``` bash
sverify check pipeline.py --require-proved
```


### `--format`

`--output-format` and `--json` are removed, and the error says what to write.

``` bash
# 0.8
sverify check pipeline.py --output-format sarif
sverify check pipeline.py --json
# 0.9
sverify check pipeline.py --format sarif
sverify check pipeline.py --format json
```

`sverify contract export` writes ODCS alone, so drop its `--format odcs`.


## Defaults that changed


### The default lenses read one zero and a multiset of elements

Name the lens to keep observing what 0.8 observed.

``` python
# 0.9: -0.0 equals 0.0, and a list's elements are a multiset
@sv.transform(ensures=[sv.unique("id")])
# 0.8's reading
@sv.transform(ensures=[sv.unique("id"), sv.equivalent(zeros="exact", elements="sequence")])
```


### An integer cast of a double in DuckDB SQL

Under `semantics="portable"`, DuckDB SQL's integer cast of a double is refused, since DuckDB rounds it. Say which rounding you mean:

``` sql
-- 0.8
SELECT CAST(price AS BIGINT) FROM orders
-- 0.9
SELECT CAST(round(price) AS BIGINT) FROM orders  -- or floor(price), ceil(price)
```


## sverify-dbt

``` python
# 0.8
doc["models"]; result.proved; test.status == "not proved"
# 0.9
doc["items"]; result.proved_tests; test.status == "not_proved"
```

`sverify_dbt.Needed` is `NeededTest`, `because` is [why](../reference/types.Route.md#sverify.types.Route.why) on it and on `Suggestion`, and its result types take keywords.

``` bash
# 0.8
sverify-dbt check . --output-format json
# 0.9
sverify-dbt check . --format json
```


## Soundness fixes and their evidence

Each soundness fix of 0.9.0 that refuses or changes a proof, with the engine fact or upstream record that holds its evidence. Facts are under [`engines/<engine>/facts/`](https://github.com/AlexanderNenninger/sverify/tree/v0.13.3/engines), upstream records under [`docs/upstream/bugs/`](https://github.com/AlexanderNenninger/sverify/tree/v0.13.3/docs/upstream/bugs).

| Changelog entry (0.9.0) | Evidence |
|----|----|
| An Ibis table with a DuckDB ENUM column is refused (#1253) | `duckdb-enum-order` |
| DuckDB UUID, ENUM, BIT and BIGNUM columns are refused with their exit | `duckdb-enum-order`, `duckdb-uuid-text-order`, `duckdb-uuid-string-cast` |
| Breaking for raw SQL: an integer cast of a double under the default semantics (D54) | `duckdb-R9` |
| A FLOAT cast to an integer in DuckDB SQL is refused (#2152) | `duckdb-R9` |
| SQL lift: `MEDIAN` of a date, timestamp or FLOAT is refused (#2153) | `duckdb-quantile-cont-interpolation` |
| A cast to a type that holds a struct is refused (#2376) | `duckdb-struct-cast-by-name`, `polars-struct-cast-by-name`, `spark-struct-cast-by-position` |
| Polars refuses a variance beside a list in one grouping (#2507) | `polars-var-std-streaming` |
| Polars raises where its variance of finite values is NaN (#1486) | `polars-var-bound`, `polars-var-std-streaming` |
| DuckDB's integer mean depends on the plan's shape and the platform (#1608) | `duckdb-avg-int` |
| A decision on DuckDB's integer `AVG` is refused where DuckDB may take it the other way (#1735) | `duckdb-avg-int` |
| Fixed: Spark's IEEE division by `-0.0` | `spark-double-divide` |
| Fixed: a rounded, cast or compared double that an engine computes within a bound (#1849) | `polars-double-scalar-divisor` |
| QUANTILE_CONT of infinities reads nan_creation (#1475) | `duckdb-quantile-cont-interpolation`, `polars-quantile`, `spark-quantile` |
| `signbit` at zero, and black-box refusals in a long-lived checker (#2154) | `duckdb-signbit` |
| Polars runs no Python: five operations refused | `polars-ulp-libm` |
| Decimal `+` and `-` raise where DuckDB's operand cast does | `duckdb-decimal-addsub-operand-cast` |
| Spark refuses a decimal comparison it would round | `spark-decimal-compare-scale` |
| An integer literal next to a TINYINT or SMALLINT column has the column's type | `duckdb-coerce-int-literal-width` |
| float32 columns, interval casts, and unread columns under SQL conditions | `duckdb-coerce-real` |
| A double→integer cast in [to_substrait](../reference/Node.to_substrait.md#sverify.Node.to_substrait) carries ST-6's shim or assumption | `ST-6` |
| A cast of a double to a decimal, and a decimal cast to a smaller scale, in [to_substrait](../reference/Node.to_substrait.md#sverify.Node.to_substrait) | `ST-8` |
| A `MIN` or `MAX` of doubles in [to_substrait](../reference/Node.to_substrait.md#sverify.Node.to_substrait) is no longer reported as shimmed | `ST-4` |
| Spark names a parser refusal | `spark-exec-parser-depth` |
| Spark's refusal of a time of day names the setting | `spark-time-type` |

These fixes rest on sverify's own reading of a plan, so no engine fact or upstream record applies:

| Changelog entry (0.9.0) | What was wrong |
|----|----|
| A `VALUES` row that raises or misses its type is refused (#1491) | the parser folded computed rows |
| Refused: a sample of a series, and a percent limit (#321) | the SQL lift read a percent limit as a row count |
| The SQL lift refuses what DuckDB refuses for `if` and `iff` (#328) | the lift read a two-argument `if` that DuckDB's binder refuses |
| `power` is strict in a NULL base (D71) | the parser folded `power(x, 0)` to 1 |
| A postcondition that reads an unbounded double is refused with its exit (#1045) | a route ran what it refused with a row cap |
| Substrait export: a set relation whose inputs differ in type is refused | the export wrote what Substrait does not allow |
| Checks on data run the proved plan by default (F219) | Ibis read a condition as its backend does |
