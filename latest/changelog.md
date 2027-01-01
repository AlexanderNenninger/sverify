# Changelog

This changelog is generated automatically from [GitHub Releases](https://github.com/AlexanderNenninger/sverify/releases).


# Nightly wheels

*2026-11-03* · *(pre-release)* · [GitHub](https://github.com/AlexanderNenninger/sverify/releases/tag/nightly)

Wheels of [main](reference/cli.main.html#sverify.cli.main) at 6948d7df3ee0966c1671349ca312387d2b1459bd, built 2027-01-01, version `0.14.0.dev16439+g6948d7d`. The nightly run adds newer ones when [main](reference/cli.main.html#sverify.cli.main) changes, and each build's wheels stay here for 30 days, so a pinned wheel URL works that long. They are not on PyPI.

``` bash
uv add "sverify[duckdb]>=0.14.0.dev0" --find-links https://github.com/AlexanderNenninger/sverify/releases/expanded_assets/nightly
pip install --pre "sverify[duckdb]" --find-links https://github.com/AlexanderNenninger/sverify/releases/expanded_assets/nightly
```

uv does not record the page, so add it to your `pyproject.toml`, and run `uv lock --upgrade-package sverify` for a newer nightly:

``` toml
[tool.uv]
find-links = ["https://github.com/AlexanderNenninger/sverify/releases/expanded_assets/nightly"]
```


# sverify 0.13.2

*2026-12-31* · [GitHub](https://github.com/AlexanderNenninger/sverify/releases/tag/v0.13.2)

0.13.2 fixes wrong results in 0.13.1. It has no new features. Upgrade if you do one of these:

- state `floats="exact"` or a tolerance for doubles;
- change [arrives_within](reference/arrives_within.html#sverify.arrives_within) on a node with a quarantine;
- have a struct or map column named `s` in a table that a node on DuckDB reads;
- count tables on Polars whose columns are all structs, maps or binaries.


### Before you upgrade

- Upgrade all sverify packages together, and name the extra for your engine:

  ``` bash
  pip install -U 'sverify[duckdb]'
  ```

- Some reports that were wrongly proved are now unproved, and their runs are refused. The [upgrading page](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/docs/upgrading.md#from-0131-to-0132) says what to do.

- Stored tables of 0.13.0 and 0.13.1 go on without being computed again. Wrong rows that are already stored stay until the source next changes. On Polars, rows that a query without an aggregate lost can stay missing after that too; `refresh(audit=True)` stops with an [AuditError](reference/errors.AuditError.html#sverify.errors.AuditError) if a table is wrong. To have a table right at once, write the node to a new sink and keep the old one.


### Fixed

- With `semantics="duckdb"`, a stated `floats="exact"` or tolerance was reported as proved without being checked, for queries that add up doubles. Under every semantics, the same held for such a sum as a group key or in a list ([\#6654](https://github.com/AlexanderNenninger/sverify/issues/6654), [\#6668](https://github.com/AlexanderNenninger/sverify/issues/6668)).
- With a quarantine, a longer bound of [arrives_within](reference/arrives_within.html#sverify.arrives_within), or none, could remove a finished time bucket from a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) ([\#6666](https://github.com/AlexanderNenninger/sverify/issues/6666)). If you rename or drop the bucket column, the refresh now stops once a bucket is finished. An [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) keeps no finished buckets, so nothing changes there.
- On DuckDB, a deleted row could stay in the result if a struct or map column was named `s`. A column named `t` or `z` could stop a refresh ([\#6604](https://github.com/AlexanderNenninger/sverify/issues/6604)).
- On Polars, a query that uses no column of a table, such as `SELECT count(*) FROM t` or `t.count()`, could read the table as empty if all its columns were structs, maps or binaries ([\#6605](https://github.com/AlexanderNenninger/sverify/issues/6605)).
- A running job no longer stops at a `NOT NULL` column that the node doesn't read ([\#5891](https://github.com/AlexanderNenninger/sverify/issues/5891)).


### Known issues

- If another tool, such as Spark or Databricks, deletes rows of a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink)'s table with a deletion vector while the job runs, the next refresh on DuckDB can bring the deleted rows back and store others twice, without an error ([\#6909](https://github.com/AlexanderNenninger/sverify/issues/6909)). This can undo a deletion made as in [Delete a person's rows for good](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/docs/how-to-time-buckets.md#delete-a-persons-rows-for-good). Delete such rows with deltalake's `DeltaTable.delete`, as that guide does, or switch off `delta.enableDeletionVectors` on the sink's table first. If you deleted rows with a deletion vector, check that they are gone.
- With deltalake 1.8.0, which came out on 31 December and which a new install gets, a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) on DuckDB can store `NULL` in a column, without an error ([\#6906](https://github.com/AlexanderNenninger/sverify/issues/6906)). This takes a sink's table on which another tool switched on column mapping, as Databricks and Spark can, and a changed query that gives a new column name. Install `deltalake<1.8`, with which such a change is refused. If you have changed a query over such a table with 1.8.0 installed, write the node to a new sink, even if the table looks right: an older deltalake doesn't help it.
- On Polars, an [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) stores a `NULL` list of structs as an empty list ([\#5794](https://github.com/AlexanderNenninger/sverify/issues/5794)).
- An [IcebergSource](reference/io.IcebergSource.html#sverify.io.IcebergSource) reads a field that was renamed inside a list of lists of structs, a map of such lists, or a list of maps with struct values, as `NULL`, or as another field if its old name is used again ([\#6578](https://github.com/AlexanderNenninger/sverify/issues/6578)). When an [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) compacts a table in which another writer renamed such a field, the wrong values are stored for good. Don't read such a column from an Iceberg table whose nested fields were renamed, and don't rename such a field in a sink's table.
- On Polars, an [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) stores `NULL` for a struct field inside nested lists or maps, such as a list of lists of structs, if the field's name has a space or a character such as `-`, or starts with a digit ([\#6595](https://github.com/AlexanderNenninger/sverify/issues/6595)). Write the node to a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink), or rename the field in the source's table and write the node to a new Iceberg table. A table that already has the `NULL`s keeps them until you write it anew.
- If a table has a struct column named `t`, a condition written as text, such as `t.id = 1`, reads the table's column `id` and not the struct's field. A source's [where](reference/sql.Dialect.html#sverify.sql.Dialect.where) then keeps the wrong rows, and a false `ensures` or [requires](reference/ContractedTransform.html#sverify.ContractedTransform.requires) can pass, without a message ([\#6612](https://github.com/AlexanderNenninger/sverify/issues/6612)). Rename the column in the source, and write a sink that may hold such rows anew.
- On Polars, a correlated SQL subquery can give other rows than DuckDB if the subquery's table has a struct column with the outer table's name: `t.id` then means the struct's field in DuckDB and the outer table's column in sverify ([\#6615](https://github.com/AlexanderNenninger/sverify/issues/6615)). Give the outer table an alias that no column has.
- If you remove [arrives_within](reference/arrives_within.html#sverify.arrives_within) and change the width of the time buckets at once, for example from days to hours, a row of a finished bucket can leave the sink without an error, if the source has deleted that row since the last refresh ([\#6679](https://github.com/AlexanderNenninger/sverify/issues/6679)). Keep [arrives_within](reference/arrives_within.html#sverify.arrives_within) when you change the width.
- A row that you delete for good from the source and from a final bucket of a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) comes back, without a warning, if the refresh just before the delete stopped ([\#6626](https://github.com/AlexanderNenninger/sverify/issues/6626)). Delete such rows only after a refresh that completed. If one came back, delete it from the sink again after a completed refresh.
- With a quarantine and `sv.unique`, a job treats two rows of one key as copies if they differ only in a column that was added to the source while the job ran. After a restart, it reports both as set aside, while the sink still holds one until the source changes again ([\#6650](https://github.com/AlexanderNenninger/sverify/issues/6650)). Write to a new sink after you add a column to such a source.
- With a quarantine and `sv.unique` over [from_files](reference/io.from_files.html#sverify.io.from_files) or a source class of your own, the sink can keep a row that belongs only in the quarantine, without an error ([\#6671](https://github.com/AlexanderNenninger/sverify/issues/6671)). This takes a row that the source sent repeatedly (with [from_files](reference/io.from_files.html#sverify.io.from_files), in several files), a write that stopped, a restart, and another row with the same key. More often, only the quarantine counts a row once too often. To check a sink, refresh with `audit=True` while the source still has all its rows: it stops with [AuditError](reference/errors.AuditError.html#sverify.errors.AuditError) in both cases. If the sink has a wrong row, write to a new sink, or stop the job and delete the row from the sink before you start it again. A running job writes the row back. We tested both on DuckDB with queries that don't aggregate. [from_query](reference/io.from_query.html#sverify.io.from_query) isn't affected, and [DeltaSource](reference/io.DeltaSource.html#sverify.io.DeltaSource) wasn't in our test.
- With a quarantine and `sv.unique` over a source class of your own that sends deletes, the sink can keep a row that the source no longer has, without an error ([\#6681](https://github.com/AlexanderNenninger/sverify/issues/6681)). This takes a repeated row, a write that stopped, and a copy that the source added and deleted before the restart. Delta and Iceberg tables shouldn't be affected.
- With a quarantine and a unique key over a source class of your own that sends deletes, the sink can keep two rows with the same key, without an error ([\#6688](https://github.com/AlexanderNenninger/sverify/issues/6688)). This takes a set-aside row that the source deletes, a job that stops between the sink's write and the quarantine's second one, and the same row sent again after the restart. Delta tables aren't affected.
- With the same kind of job and source, two refreshes that stop around a deleted copy of a row can also leave a row in the sink that the source no longer has, without an error ([\#6699](https://github.com/AlexanderNenninger/sverify/issues/6699)).
- If a source declares a column `NOT NULL` but gives a NULL in it, a refresh refuses the row. A running node without a contract accepts it if the source has added a column since the last refresh ([\#6661](https://github.com/AlexanderNenninger/sverify/issues/6661)). In our tests, the rows were those that a nullable column gives, and some queries on Polars stopped at the next refresh. A restarted node refuses the NULL.
- On Polars, a comparison or rounding of a quotient inside a lambda, such as `e / 49.0 == 1.0`, is reported as proved, although the same expression on a column is refused ([\#6669](https://github.com/AlexanderNenninger/sverify/issues/6669)). We found no wrong rows in about a million random divisions. A later release refuses it in a lambda too.
- In Ibis, `round`, `floor` or `ceil` of a decimal combined with a double, such as `(t.d + t.f).round(2)`, is computed as a double, where Ibis gives a decimal. A filter on the result can keep other rows than Ibis does, and the report says [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved) ([\#6753](https://github.com/AlexanderNenninger/sverify/issues/6753)). Cast the sum to `float64` before you round it: sverify and Ibis then give the same rows.
- On DuckDB, a list of nothing but `NULL`s with a type, such as `[NULL::VARCHAR]`, loses that type. An element of it beside text is then read as a number: `coalesce(x[1], '007')` gives 7, and the report says [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved) ([\#6760](https://github.com/AlexanderNenninger/sverify/issues/6760)). `list_prepend(NULL::VARCHAR, NULL::VARCHAR[])` does the same ([\#6775](https://github.com/AlexanderNenninger/sverify/issues/6775)). Lists that hold a value aren't affected.
- A condition that uses `~` or `identical_to` inside a comparison, such as `(~_.q) < _.q` or `(~_.k) % 5 == 0`, can lose its parentheses in the text that a sink stores and in `violations()`, so another condition is checked and bad rows can pass ([\#6786](https://github.com/AlexanderNenninger/sverify/issues/6786)). The checks before a run on sverify's own DuckDB connection were right in our tests. Compute such a value in a column first, and state the condition on that column.
- In Ibis, `pivot_longer` over a product of decimals keeps more digits than Ibis on DuckDB, for example 1.5625 and not 1.56, so a sum or a filter after it can give another result ([\#6782](https://github.com/AlexanderNenninger/sverify/issues/6782)). A cast to the same type before it doesn't help. Leave such a product out of `pivot_longer`.
- In Ibis, the text of a decimal's `sign()` is `1.00` where Ibis on DuckDB gives `1` ([\#6774](https://github.com/AlexanderNenninger/sverify/issues/6774)).
- An interval column cast to text or to a number gives microseconds ([\#6055](https://github.com/AlexanderNenninger/sverify/issues/6055)). An Ibis query that returns an interval column, such as `ibis.interval(days=3)`, gives an integer of microseconds too ([\#6739](https://github.com/AlexanderNenninger/sverify/issues/6739)). The difference of two timestamps is right.
- For an engine package from outside, the error bound of a double can be marked proved without a basis ([\#6327](https://github.com/AlexanderNenninger/sverify/issues/6327)). State `sum_order`, `window_sum_algo` and `stat_algo` in its manifest, and take the bound of an `EXP`, or any bound on an engine that sverify has no profile of, as not proved. DuckDB, Polars and Spark aren't affected.
- In SQL, a `CASE` over a double cast to `SMALLINT` or `INTEGER` gives a `BIGINT` column ([\#6447](https://github.com/AlexanderNenninger/sverify/issues/6447)).
- In Ibis, a `BIGINT` column times a constant such as 0.1 times the column (`t.n * 0.1 * t.n`) is [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved), but on Polars the run stops with `IntegerOverflow` if the column holds the smallest `BIGINT`, -2^63. DuckDB and Spark compute it. To run it on Polars, leave that value out with a bound, `requires={"t": [_.n.between(-(2**63 - 1), 2**63 - 1)]}`, or compute in double as 0.12 did, `t.n.cast("float64") * 0.1 * t.n`, whose last digits can differ ([\#6448](https://github.com/AlexanderNenninger/sverify/issues/6448)).
- On Spark, a run stops on a table with a `STRUCT` column, or on an empty one with a list or map column ([\#6471](https://github.com/AlexanderNenninger/sverify/issues/6471), [\#6470](https://github.com/AlexanderNenninger/sverify/issues/6470)). 0.12.2 does the same.
- A column that the query never names can still get it refused or stop its run: a list of structs on DuckDB and Spark ([\#6515](https://github.com/AlexanderNenninger/sverify/issues/6515)), a `STRUCT` in the refresh of an `sv.sql` step ([\#6516](https://github.com/AlexanderNenninger/sverify/issues/6516)), and a `UUID` in [Report.run](reference/Report.run.html#sverify.Report.run) ([\#6517](https://github.com/AlexanderNenninger/sverify/issues/6517)). 0.12.2 does the same.
- `sv.unique` on a column named `n`, or `sv.rows_per` on one named [rows](reference/io.Fact.html#sverify.io.Fact.rows), stops every run before it starts ([\#6512](https://github.com/AlexanderNenninger/sverify/issues/6512)). Rename the column. 0.12.2 does the same.
- A [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) on a local path stops at its first write if a list or map column, or on Polars a struct column, can't be `NULL`: the source's schema declares it so, or the query gives a fixed list such as `[1, 2]` ([\#6592](https://github.com/AlexanderNenninger/sverify/issues/6592)). The error says that the files "record no NULL count", and nothing is written. If the column comes from a source, make it nullable in the source's schema. An [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) isn't affected. 0.12.2 does the same.
- On Polars, a refresh over an Iceberg table with a dropped column can stop with `SchemaError: extra column in file`, depending on the order of the table's files ([\#6606](https://github.com/AlexanderNenninger/sverify/issues/6606)). Nothing is written.
- On Polars, a refresh over a Delta table with text or binary values in a struct stops with an [UnsupportedError](reference/errors.UnsupportedError.html#sverify.errors.UnsupportedError) once delta-rs has rewritten a file, as a delete, an update or a compaction does ([\#6611](https://github.com/AlexanderNenninger/sverify/issues/6611)). Nothing is written. Run the node on DuckDB.
- On DuckDB and Polars, a refresh over a Delta table stops with `Can't cast to non-nullable field` after a delete, if the table has a `NULL` struct with a `NOT NULL` field ([\#6614](https://github.com/AlexanderNenninger/sverify/issues/6614)). Nothing is written.
- On DuckDB, a node with a quarantine stops with a [SchemaError](reference/errors.SchemaError.html#sverify.errors.SchemaError) at its second refresh if the source has a struct with a `NOT NULL` field or, over Iceberg, a list column or a struct with text ([\#6627](https://github.com/AlexanderNenninger/sverify/issues/6627)). Run the node with `engine="polars"`. Over Delta, making the field nullable in the source also helps.
- If a source column that was `NOT NULL` starts to allow NULL and a NULL arrives, a running node without a contract can stop at every refresh, with [PostconditionError](reference/errors.PostconditionError.html#sverify.errors.PostconditionError) on DuckDB and [SchemaError](reference/errors.SchemaError.html#sverify.errors.SchemaError) on Polars ([\#6662](https://github.com/AlexanderNenninger/sverify/issues/6662)). Nothing wrong is stored. Restart the job.
- If a source lets a `NOT NULL` column be NULL after a node is made but before its first successful refresh, the node stops at every refresh once a NULL arrives ([\#6695](https://github.com/AlexanderNenninger/sverify/issues/6695)). Nothing wrong is stored. On Polars and Spark, a restart doesn't help either: write to a new sink.
- If you drop or loosen a precondition that kept NULLs out of a column, the column of a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) stays `NOT NULL`. The first NULL then stops the job at each refresh ([\#6762](https://github.com/AlexanderNenninger/sverify/issues/6762)). On DuckDB, that NULL is written first, so the table holds a NULL in a column that says `NOT NULL`. To allow NULL in the column, also once the job is stuck, run `DeltaTable(path).alter.drop_column_not_null("amount")` from `deltalake` with the column's name.
- If you make a precondition stricter after you corrected the source, a stored node that reads another stored node can stop with `ResumeRefused` at every refresh ([\#6763](https://github.com/AlexanderNenninger/sverify/issues/6763)). Its rows stay the old ones. Refresh once with the old precondition first.
- On Spark, a node with a quarantine stops with `AnalysisException` at the first refresh that deletes a row if its source has a map column, or a list of maps, even one that the node doesn't read ([\#6663](https://github.com/AlexanderNenninger/sverify/issues/6663)). Run the node on DuckDB or Polars, or leave the column out of the source.
- If the source has deleted the rows of a finished time bucket and you then remove [arrives_within](reference/arrives_within.html#sverify.arrives_within), a restart with `audit=True` stops with [AuditError](reference/errors.AuditError.html#sverify.errors.AuditError), although the sink is right ([\#6673](https://github.com/AlexanderNenninger/sverify/issues/6673)). Keep [arrives_within](reference/arrives_within.html#sverify.arrives_within) on such a job.
- On Polars, a division by a `DOUBLE` that a `CASE` guards can stop with "divide by zero" where the divisor is 0, for example `CASE WHEN d > 0 THEN 1.0 / d ELSE 0.0 END` ([\#6678](https://github.com/AlexanderNenninger/sverify/issues/6678)). No wrong value is returned, and DuckDB and Spark aren't affected. Write `coalesce(1.0 / nullif(d, 0), 0.0)`, or filter with `WHERE d > 0`.
- On Polars and Spark, an [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) can stop at every refresh with `Casting field … with null values to non-nullable` once a precondition gets stricter, because of a NULL in a row that is already deleted ([\#6777](https://github.com/AlexanderNenninger/sverify/issues/6777)). Nothing wrong is written. Write the node to a new sink.
- On Iceberg, a stored node that reads another stored node with a `SMALLINT` column can stop with `Cannot promote long to int` once the job has restarted ([\#6618](https://github.com/AlexanderNenninger/sverify/issues/6618)). Nothing wrong is written. Cast the column to `INTEGER` in the first node.
- A query that needs ASCII text, such as `ILIKE`, over a column that may hold `NULL` can't run on Polars or Spark: the condition that the refusal suggests isn't accepted, and the check of an inferred one can't run there ([\#6636](https://github.com/AlexanderNenninger/sverify/issues/6636)). Run it on DuckDB with `on_inferred="warn"`.
- In SQL, a grouping key such as `CAST(CAST(k AS INTEGER) AS BIGINT)` is an `INTEGER` column ([\#6519](https://github.com/AlexanderNenninger/sverify/issues/6519)). The rows are right. 0.12.2 does the same.
- On Spark, in a long random search, a few small queries with arithmetic on doubles used up the default 1 GB heap, and the run then usually hung ([\#6483](https://github.com/AlexanderNenninger/sverify/issues/6483)). Run on their own, the ones we measured need between 0.1 and 0.7 GB, the same as on 0.12.2. After the release we found one, a join with a window function and `UNION ALL`, that fills the 1 GB on its own in a new session, on 0.12.2 as on 0.13.0. With 4 GB it gave the right rows on both in every run. After such an error, start a new Spark session: the old one can fail or hang on the next query. `SVERIFY_MEMORY_LIMIT`, such as `4GB`, sets a higher limit in a session that sverify opens. In your own, set `spark.driver.memory` before Spark starts.
- If two jobs write the same sink and their source drops old rows between the two jobs' reads, a node with [arrives_within](reference/arrives_within.html#sverify.arrives_within) can stop with a [PreconditionError](reference/errors.PreconditionError.html#sverify.errors.PreconditionError) that calls old rows late ([\#6494](https://github.com/AlexanderNenninger/sverify/issues/6494)). Nothing is written, and refreshing again doesn't help: restart the job. After that, a bucket or total that still changes and has lost rows in the source stops with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept); its way on is a new sink. 0.12.2 stored such rows twice.
- If a source table is dropped and created again before a job restarts, a node with final time buckets can stop with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept), and the message may wrongly name an earlier release ([\#6495](https://github.com/AlexanderNenninger/sverify/issues/6495)). Nothing is written. Write the node to a new sink, which is computed from what the source has now, and keep the old one as the record. 0.12.2 stops too.
- On Snowflake, the tests of a model that reads `CURRENT_DATE` stay unproved ([\#6467](https://github.com/AlexanderNenninger/sverify/issues/6467)).
- If two jobs write the same sink of a node with [arrives_within](reference/arrives_within.html#sverify.arrives_within) and the newer one adds a measure, the older one can overwrite the measure with `NULL` while no time bucket is final. The newer job's next refresh corrects the rows ([\#6716](https://github.com/AlexanderNenninger/sverify/issues/6716)). Stop the older job before you start one with a changed query.
- On DuckDB, `arg_min` or `arg_max` stops with `the unchecked expressions are for another plan` if the query groups by a column that it doesn't return, as in `SELECT arg_min(s, i) FROM t GROUP BY a` ([\#6768](https://github.com/AlexanderNenninger/sverify/issues/6768)). Return the column too, or run the query on Polars.
- If a source, or a node's own result, has a column named `__weight` with a capital letter, such as `__Weight`, a refresh can repeat or lose rows without an error ([\#6778](https://github.com/AlexanderNenninger/sverify/issues/6778)). Rename the column.
- If two jobs with different queries write the same sink, for example the old and the new version during a deployment, and the old one stores new rows while the new one computes, the new one can replace them with a result of the older source, without an error. Its next refresh corrects the table ([\#6772](https://github.com/AlexanderNenninger/sverify/issues/6772)). Stop the old job before you start the new one.
- On Polars, a `TIME` constant in a list, such as `[TIME '01:02:03']`, comes back a thousand times too small, without an error ([\#6816](https://github.com/AlexanderNenninger/sverify/issues/6816)). Run such a query on DuckDB.
- A `TIMESTAMPTZ` constant in a list loses its time zone: the report says `timestamp('UTC', 6)`, and the column comes back without a time zone ([\#6817](https://github.com/AlexanderNenninger/sverify/issues/6817)).
- With `dialect="snowflake"`, and in sverify-dbt on Snowflake, a condition such as `a = b IS NULL`, without parentheses, is read as `a = (b IS NULL)`. Standard SQL reads `(a = b) IS NULL`, and Snowflake's documentation doesn't say which it is, so a report that says "proved" may be wrong. sverify-dbt reads a dbt test's arguments and its [where](reference/sql.Dialect.html#sverify.sql.Dialect.where) the same way, and may list such a test as safe to skip. `IS NOT NULL` and `IS TRUE` beside a comparison have the same problem. Write the parentheses that you mean ([\#6920](https://github.com/AlexanderNenninger/sverify/issues/6920)).
- On Snowflake, two runs at once in one Python process can return each other's rows, under a report that says "proved" ([\#6832](https://github.com/AlexanderNenninger/sverify/issues/6832)). A run on a connection you pass in also replaces your own temporary table of the same name. Start one run at a time. Checking a dbt project without running it is not affected.
- If an engine or SQL dialect from outside sverify changes while Python is running, [verify](reference/verify.html#sverify.verify) can still answer for the earlier version, and a run uses it ([\#6831](https://github.com/AlexanderNenninger/sverify/issues/6831)). Restart Python after such a change. sverify's own engines are not affected.
- sverify-dbt assumes that a source's dates and timestamps lie in the years 1 to 9999, and doesn't say so. If a table holds later dates, dates before the year 1 or `infinity`, a test that fails on them can be called proved and skipped ([\#6860](https://github.com/AlexanderNenninger/sverify/issues/6860)). `9999-12-31` itself is fine. If your sources may hold such values, run all tests in dbt.
- On DuckDB, sverify assumes that a `HUGEINT` column holds at most 38 digits, but the type goes up to about 1.7e38. A condition with a bound near that limit can be called proved although a row breaks it ([\#6872](https://github.com/AlexanderNenninger/sverify/issues/6872)). Smaller values are not affected.
- On Polars, nested [greatest](reference/sql.Dialect.html#sverify.sql.Dialect.greatest) and [least](reference/sql.Dialect.html#sverify.sql.Dialect.least) of doubles can need gigabytes of memory for a single row ([\#6713](https://github.com/AlexanderNenninger/sverify/issues/6713)). Run such a query on DuckDB.

An [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) keeps no finished time buckets: if the source deletes their rows, the next refresh removes the buckets from the sink too, also with [arrives_within](reference/arrives_within.html#sverify.arrives_within). The refresh report says so in its [retention](reference/io.Stored.html#sverify.io.Stored.retention) line. This is by design, but the page on time buckets names only [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) as a sink that keeps them. If the sink may become the only copy of old rows, write to a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink).


### What we tested

- DuckDB, Polars and Spark, with Delta and Iceberg: 0.13.2 goes on with tables written by the published 0.13.0 and 0.13.1, and 0.13.1 can use them again afterwards. After the way back, 0.13.1 shows its own bugs again: on Polars, for example, a right count can turn back into 0.
- Two jobs on one table whose source was created again: 224 cases, all right.
- Tables that 0.13.1 stored wrongly on DuckDB or Polars: they stay wrong until the source next changes, as described above.
- Not tested: hosted catalogs (Databricks, AWS Glue, S3 Tables, Snowflake Open Catalog) and Unity Catalog, and tables with a map column or column mapping over Iceberg.

The [changelog](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/docs/CHANGELOG.md) has the details.


# sverify 0.13.1

*2026-12-30* · [GitHub](https://github.com/AlexanderNenninger/sverify/releases/tag/v0.13.1)

[0.13.2](https://github.com/AlexanderNenninger/sverify/releases/tag/v0.13.2) is out and fixes more wrong results. Use it instead of 0.13.1. Its page has the current list of known issues.

0.13.1 fixes wrong results in 0.13.0: dbt tests that sverify-dbt listed as safe to skip although they can fail, and stored tables that could end up with wrong or too many rows. It has no new features. If you use sverify-dbt's list of tests to skip, run more than one job on a stored table, or restart jobs that read [from_query](reference/io.from_query.html#sverify.io.from_query) or [from_files](reference/io.from_files.html#sverify.io.from_files) with a row limit, upgrade.


### Before you upgrade

- Upgrade all sverify packages together, and name the extra for your engine:

  ``` bash
  pip install -U 'sverify[duckdb]'
  ```

- Coming from 0.12, read the [upgrading page](https://github.com/AlexanderNenninger/sverify/blob/v0.13.1/docs/upgrading.md#from-0122-to-0130) first: 0.13 changed how you install sverify and choose an engine.

- Stored tables of 0.13.0 go on without being computed again.


### Fixed in sverify-dbt

`dbt build` now runs more tests, because these were wrongly listed as safe to skip:

- Tests of models that read a seed or a snapshot, after the seed's column types changed ([\#6491](https://github.com/AlexanderNenninger/sverify/issues/6491)). On DuckDB, `full_refresh: true` and a type for each column in the seed's config bring the skips back.
- Tests of models that read a [source](reference/io.Sink.html#sverify.io.Sink.source) over a table that the same project builds ([\#6511](https://github.com/AlexanderNenninger/sverify/issues/6511)), or over a file in a project with an `external` model ([\#6525](https://github.com/AlexanderNenninger/sverify/issues/6525)). For a source over a model's table, [ref()](reference/io.Secret.html#sverify.io.Secret.ref) in its place brings the skips back.
- All tests in a project with a Python model, since its code can change any table after dbt has tested it ([\#6525](https://github.com/AlexanderNenninger/sverify/issues/6525)). The proofs stay; only the list of tests to skip is empty.
- Tests with the [condition](reference/io.Fact.html#sverify.io.Fact.condition) argument of dbt-utils 0.8 and 0.9, or with an argument sverify-dbt doesn't know ([\#6554](https://github.com/AlexanderNenninger/sverify/issues/6554)).
- On Snowflake, tests with `quote_columns: true` and tests of columns with quoted names, whose query fails in dbt ([\#6541](https://github.com/AlexanderNenninger/sverify/issues/6541), [\#6559](https://github.com/AlexanderNenninger/sverify/issues/6559)).


### Fixed in stored tables

- If two jobs refreshed a table while its source was dropped and created again, the old source's rows could replace the new ones ([\#6550](https://github.com/AlexanderNenninger/sverify/issues/6550)).
- After a restart, a table could hold more rows than a proved [max_rows](reference/max_rows.html#sverify.max_rows) allows, or two rows with one unique key, if the source no longer returned its old rows ([\#6285](https://github.com/AlexanderNenninger/sverify/issues/6285), [\#4596](https://github.com/AlexanderNenninger/sverify/issues/4596), [\#4516](https://github.com/AlexanderNenninger/sverify/issues/4516), [\#6453](https://github.com/AlexanderNenninger/sverify/issues/6453)). If a table already has too many rows, the first restart after the upgrade stops and says so.
- A running job goes on after its source table was created again, unless the stored table already holds final time buckets ([\#5917](https://github.com/AlexanderNenninger/sverify/issues/5917)).
- Two jobs that refresh a table at the same moment no longer ask for a new one without need ([\#6469](https://github.com/AlexanderNenninger/sverify/issues/6469)).


### Known issues

- On Polars, an [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) stores a `NULL` list of structs as an empty list ([\#5794](https://github.com/AlexanderNenninger/sverify/issues/5794)).
- An [IcebergSource](reference/io.IcebergSource.html#sverify.io.IcebergSource) reads a field that was renamed inside a list of lists of structs, a map of such lists, or a list of maps with struct values, as `NULL`, or as another field if its old name is used again ([\#6578](https://github.com/AlexanderNenninger/sverify/issues/6578)). When an [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) compacts a table in which another writer renamed such a field, the wrong values are stored for good. Don't read such a column from an Iceberg table whose nested fields were renamed, and don't rename such a field in a sink's table.
- On Polars, an [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) stores `NULL` for a struct field inside nested lists or maps, such as a list of lists of structs, if the field's name has a space or a character such as `-`, or starts with a digit ([\#6595](https://github.com/AlexanderNenninger/sverify/issues/6595)). Write the node to a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink), or rename the field in the source's table and write the node to a new Iceberg table. A table that already has the `NULL`s keeps them until you write it anew.
- On DuckDB, a struct or map column named `s` or `z` can stop a refresh with an error such as `Could not find key "id" in struct`. A deleted row stays in the result without a message if a map column is named `s`, or if the struct has a field for each column of the table ([\#6604](https://github.com/AlexanderNenninger/sverify/issues/6604)). Rename the column in the source, and write a sink that may hold such rows anew.
- If a table has a struct column named `t`, a condition written as text, such as `t.id = 1`, reads the table's column `id` and not the struct's field. A source's [where](reference/sql.Dialect.html#sverify.sql.Dialect.where) then keeps the wrong rows, and a false `ensures` or [requires](reference/ContractedTransform.html#sverify.ContractedTransform.requires) can pass, without a message ([\#6612](https://github.com/AlexanderNenninger/sverify/issues/6612)). Rename the column in the source, and write a sink that may hold such rows anew.
- On Polars, a correlated SQL subquery can give other rows than DuckDB if the subquery's table has a struct column with the outer table's name: `t.id` then means the struct's field in DuckDB and the outer table's column in sverify ([\#6615](https://github.com/AlexanderNenninger/sverify/issues/6615)). Give the outer table an alias that no column has.
- With a quarantine, making the bound of [arrives_within](reference/arrives_within.html#sverify.arrives_within) longer can remove a finished time bucket from the sink without an error, if the source has deleted the bucket's rows since the last refresh ([\#6666](https://github.com/AlexanderNenninger/sverify/issues/6666)). Don't make the bound longer or remove it on such a job if its source deletes old rows, also not together with a change of [on_violation](reference/ContractedTransform.html#sverify.ContractedTransform.on_violation). If you only have to make it longer, refresh with the old bound first: then the job stops with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept) instead of losing the bucket. With `on_violation="error"` before and after, the bucket is kept.
- If you remove [arrives_within](reference/arrives_within.html#sverify.arrives_within) and change the width of the time buckets at once, for example from days to hours, a row of a finished bucket can leave the sink without an error, if the source has deleted that row since the last refresh ([\#6679](https://github.com/AlexanderNenninger/sverify/issues/6679)). Keep [arrives_within](reference/arrives_within.html#sverify.arrives_within) when you change the width.
- A row that you delete for good from the source and from a final bucket of a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) comes back, without a warning, if the refresh just before the delete stopped ([\#6626](https://github.com/AlexanderNenninger/sverify/issues/6626)). Delete such rows only after a refresh that completed. If one came back, delete it from the sink again after a completed refresh.
- With a quarantine and `sv.unique`, a job treats two rows of one key as copies if they differ only in a column that was added to the source while the job ran. After a restart, it reports both as set aside, while the sink still holds one until the source changes again ([\#6650](https://github.com/AlexanderNenninger/sverify/issues/6650)). Write to a new sink after you add a column to such a source.
- With a quarantine and `sv.unique` over [from_files](reference/io.from_files.html#sverify.io.from_files) or a source class of your own, the sink can keep a row that belongs only in the quarantine, without an error ([\#6671](https://github.com/AlexanderNenninger/sverify/issues/6671)). This takes a row that the source sent repeatedly (with [from_files](reference/io.from_files.html#sverify.io.from_files), in several files), a write that stopped, a restart, and another row with the same key. More often, only the quarantine counts a row once too often. To check a sink, refresh with `audit=True` while the source still has all its rows: it stops with [AuditError](reference/errors.AuditError.html#sverify.errors.AuditError) in both cases. If the sink has a wrong row, write to a new sink, or stop the job and delete the row from the sink before you start it again. A running job writes the row back. We tested both on DuckDB with queries that don't aggregate. [from_query](reference/io.from_query.html#sverify.io.from_query) isn't affected, and [DeltaSource](reference/io.DeltaSource.html#sverify.io.DeltaSource) wasn't in our test.
- With a quarantine and `sv.unique` over a source class of your own that sends deletes, the sink can keep a row that the source no longer has, without an error ([\#6681](https://github.com/AlexanderNenninger/sverify/issues/6681)). This takes a repeated row, a write that stopped, and a copy that the source added and deleted before the restart. Delta and Iceberg tables shouldn't be affected.
- With a quarantine and a unique key over a source class of your own that sends deletes, the sink can keep two rows with the same key, without an error ([\#6688](https://github.com/AlexanderNenninger/sverify/issues/6688)). This takes a set-aside row that the source deletes, a job that stops between the sink's write and the quarantine's second one, and the same row sent again after the restart. Delta tables aren't affected.
- With the same kind of job and source, two refreshes that stop around a deleted copy of a row can also leave a row in the sink that the source no longer has, without an error ([\#6699](https://github.com/AlexanderNenninger/sverify/issues/6699)).
- If a source declares a column `NOT NULL` but gives a NULL in it, a refresh refuses the row. A running node without a contract accepts it if the source has added a column since the last refresh ([\#6661](https://github.com/AlexanderNenninger/sverify/issues/6661)). In our tests, the rows were those that a nullable column gives, and some queries on Polars stopped at the next refresh. A restarted node refuses the NULL.
- With `semantics="duckdb"`, a stated `floats="exact"` or tolerance is reported as proved without being checked, for queries that add up doubles (`SUM`, `AVG`). For example, the sum of `1e16`, `1.0` and `-1e16` can come back as 0.0 with a proved tolerance of `1e-6` ([\#6654](https://github.com/AlexanderNenninger/sverify/issues/6654)). Verify such queries without `semantics="duckdb"`, which checks the tolerance. A sum inside a list is reported as proved there too, but its run is refused, so no wrong rows come out ([\#6668](https://github.com/AlexanderNenninger/sverify/issues/6668)).
- On Polars, a comparison or rounding of a quotient inside a lambda, such as `e / 49.0 == 1.0`, is reported as proved, although the same expression on a column is refused ([\#6669](https://github.com/AlexanderNenninger/sverify/issues/6669)). We found no wrong rows in about a million random divisions. A later release refuses it in a lambda too.
- On Polars, a proved query that uses no column of a table can read the table as empty, if all its columns are structs, maps or binaries: `SELECT count(*) FROM t` or `t.count()` gives 0, and `EXISTS (SELECT 1 FROM t)` is false ([\#6605](https://github.com/AlexanderNenninger/sverify/issues/6605)). Add a plain column, such as a key, to the table.
- An interval column cast to text gives microseconds ([\#6055](https://github.com/AlexanderNenninger/sverify/issues/6055)).
- For an engine package from outside, the error bound of a double can be marked proved without a basis ([\#6327](https://github.com/AlexanderNenninger/sverify/issues/6327)). State `sum_order`, `window_sum_algo` and `stat_algo` in its manifest, and take the bound of an `EXP`, or any bound on an engine that sverify has no profile of, as not proved. DuckDB, Polars and Spark aren't affected.
- In SQL, a `CASE` over a double cast to `SMALLINT` or `INTEGER` gives a `BIGINT` column ([\#6447](https://github.com/AlexanderNenninger/sverify/issues/6447)).
- In Ibis, a `BIGINT` column times a constant such as 0.1 times the column (`t.n * 0.1 * t.n`) is [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved), but on Polars the run stops with `IntegerOverflow` if the column holds the smallest `BIGINT`, -2^63. DuckDB and Spark compute it. To run it on Polars, leave that value out with a bound, `requires={"t": [_.n.between(-(2**63 - 1), 2**63 - 1)]}`, or compute in double as 0.12 did, `t.n.cast("float64") * 0.1 * t.n`, whose last digits can differ ([\#6448](https://github.com/AlexanderNenninger/sverify/issues/6448)).
- On Spark, a run stops on a table with a `STRUCT` column, or on an empty one with a list or map column ([\#6471](https://github.com/AlexanderNenninger/sverify/issues/6471), [\#6470](https://github.com/AlexanderNenninger/sverify/issues/6470)). 0.12.2 does the same.
- A column that the query never names can still get it refused or stop its run: a list of structs on DuckDB and Spark ([\#6515](https://github.com/AlexanderNenninger/sverify/issues/6515)), a `STRUCT` in the refresh of an `sv.sql` step ([\#6516](https://github.com/AlexanderNenninger/sverify/issues/6516)), and a `UUID` in [Report.run](reference/Report.run.html#sverify.Report.run) ([\#6517](https://github.com/AlexanderNenninger/sverify/issues/6517)). 0.12.2 does the same.
- `sv.unique` on a column named `n`, or `sv.rows_per` on one named [rows](reference/io.Fact.html#sverify.io.Fact.rows), stops every run before it starts ([\#6512](https://github.com/AlexanderNenninger/sverify/issues/6512)). Rename the column. 0.12.2 does the same.
- A [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) on a local path stops at its first write if a list or map column, or on Polars a struct column, can't be `NULL`: the source's schema declares it so, or the query gives a fixed list such as `[1, 2]` ([\#6592](https://github.com/AlexanderNenninger/sverify/issues/6592)). The error says that the files "record no NULL count", and nothing is written. If the column comes from a source, make it nullable in the source's schema. An [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) isn't affected. 0.12.2 does the same.
- On Polars, a refresh over an Iceberg table with a dropped column can stop with `SchemaError: extra column in file`, depending on the order of the table's files ([\#6606](https://github.com/AlexanderNenninger/sverify/issues/6606)). Nothing is written.
- On Polars, a refresh over a Delta table with text or binary values in a struct stops with an [UnsupportedError](reference/errors.UnsupportedError.html#sverify.errors.UnsupportedError) once delta-rs has rewritten a file, as a delete, an update or a compaction does ([\#6611](https://github.com/AlexanderNenninger/sverify/issues/6611)). Nothing is written. Run the node on DuckDB.
- On Polars and Spark, a running job stops at its next refresh with `Casting field … with null values to non-nullable` if its source has a `NOT NULL` column that the node doesn't read, and the node filters or the source has a [where](reference/sql.Dialect.html#sverify.sql.Dialect.where) ([\#5891](https://github.com/AlexanderNenninger/sverify/issues/5891)). After a column was added to the source, DuckDB stops too. Nothing is written. Make the column nullable in the source, or read it in the node. Without an added column, running the node on DuckDB also helps.
- On DuckDB and Polars, a refresh over a Delta table stops with `Can't cast to non-nullable field` after a delete, if the table has a `NULL` struct with a `NOT NULL` field ([\#6614](https://github.com/AlexanderNenninger/sverify/issues/6614)). Nothing is written.
- On DuckDB, a node with a quarantine stops with a [SchemaError](reference/errors.SchemaError.html#sverify.errors.SchemaError) at its second refresh if the source has a struct with a `NOT NULL` field or, over Iceberg, a list column or a struct with text ([\#6627](https://github.com/AlexanderNenninger/sverify/issues/6627)). Run the node with `engine="polars"`. Over Delta, making the field nullable in the source also helps.
- If a source column that was `NOT NULL` starts to allow NULL and a NULL arrives, a running node without a contract can stop at every refresh, with [PostconditionError](reference/errors.PostconditionError.html#sverify.errors.PostconditionError) on DuckDB and [SchemaError](reference/errors.SchemaError.html#sverify.errors.SchemaError) on Polars ([\#6662](https://github.com/AlexanderNenninger/sverify/issues/6662)). Nothing wrong is stored. Restart the job.
- If a source lets a `NOT NULL` column be NULL after a node is made but before its first successful refresh, the node stops at every refresh once a NULL arrives ([\#6695](https://github.com/AlexanderNenninger/sverify/issues/6695)). Nothing wrong is stored. On Polars and Spark, a restart doesn't help either: write to a new sink.
- On Spark, a node with a quarantine stops with `AnalysisException` at the first refresh that deletes a row if its source has a map column, or a list of maps, even one that the node doesn't read ([\#6663](https://github.com/AlexanderNenninger/sverify/issues/6663)). Run the node on DuckDB or Polars, or leave the column out of the source.
- If the source has deleted the rows of a finished time bucket and you then remove [arrives_within](reference/arrives_within.html#sverify.arrives_within), a restart with `audit=True` stops with [AuditError](reference/errors.AuditError.html#sverify.errors.AuditError), although the sink is right ([\#6673](https://github.com/AlexanderNenninger/sverify/issues/6673)). Keep [arrives_within](reference/arrives_within.html#sverify.arrives_within) on such a job.
- On Polars, a division by a `DOUBLE` that a `CASE` guards can stop with "divide by zero" where the divisor is 0, for example `CASE WHEN d > 0 THEN 1.0 / d ELSE 0.0 END` ([\#6678](https://github.com/AlexanderNenninger/sverify/issues/6678)). No wrong value is returned, and DuckDB and Spark aren't affected. Write `coalesce(1.0 / nullif(d, 0), 0.0)`, or filter with `WHERE d > 0`.
- On Iceberg, a stored node that reads another stored node with a `SMALLINT` column can stop with `Cannot promote long to int` once the job has restarted ([\#6618](https://github.com/AlexanderNenninger/sverify/issues/6618)). Nothing wrong is written. Cast the column to `INTEGER` in the first node.
- A query that needs ASCII text, such as `ILIKE`, over a column that may hold `NULL` can't run on Polars or Spark: the condition that the refusal suggests isn't accepted, and the check of an inferred one can't run there ([\#6636](https://github.com/AlexanderNenninger/sverify/issues/6636)). Run it on DuckDB with `on_inferred="warn"`.
- In SQL, a grouping key such as `CAST(CAST(k AS INTEGER) AS BIGINT)` is an `INTEGER` column ([\#6519](https://github.com/AlexanderNenninger/sverify/issues/6519)). The rows are right. 0.12.2 does the same.
- On Spark, in a long random search, a few small queries with arithmetic on doubles used up the default 1 GB heap, and the run then usually hung ([\#6483](https://github.com/AlexanderNenninger/sverify/issues/6483)). Run on their own, the ones we measured need between 0.1 and 0.7 GB, the same as on 0.12.2. After the release we found one, a join with a window function and `UNION ALL`, that fills the 1 GB on its own in a new session, on 0.12.2 as on 0.13.0. With 4 GB it gave the right rows on both in every run. After such an error, start a new Spark session: the old one can fail or hang on the next query. `SVERIFY_MEMORY_LIMIT`, such as `4GB`, sets a higher limit in a session that sverify opens. In your own, set `spark.driver.memory` before Spark starts.
- If two jobs write the same sink and their source drops old rows between the two jobs' reads, a node with [arrives_within](reference/arrives_within.html#sverify.arrives_within) can stop with a [PreconditionError](reference/errors.PreconditionError.html#sverify.errors.PreconditionError) that calls old rows late ([\#6494](https://github.com/AlexanderNenninger/sverify/issues/6494)). Nothing is written, and refreshing again doesn't help: restart the job. After that, a bucket or total that still changes and has lost rows in the source stops with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept); its way on is a new sink. 0.12.2 stored such rows twice.
- If a source table is dropped and created again before a job restarts, a node with final time buckets can stop with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept), and the message may wrongly name an earlier release ([\#6495](https://github.com/AlexanderNenninger/sverify/issues/6495)). Nothing is written. Write the node to a new sink, which is computed from what the source has now, and keep the old one as the record. 0.12.2 stops too.
- On Snowflake, the tests of a model that reads `CURRENT_DATE` stay unproved ([\#6467](https://github.com/AlexanderNenninger/sverify/issues/6467)).


### What we tested

- DuckDB, Polars and Spark, with Delta and Iceberg: tables written by the published 0.12.2 and 0.13.0 go on with the right rows, and 0.13.0 can use them again afterwards.
- Real `dbt build` runs on DuckDB: none of the failing tests is listed as safe to skip any more. The Snowflake fixes are tested on what Snowflake documents about quoted names, not with a dbt build on an account.
- Not tested: hosted catalogs (Databricks, AWS Glue, S3 Tables, Snowflake Open Catalog) and Unity Catalog.

The [changelog](https://github.com/AlexanderNenninger/sverify/blob/v0.13.1/docs/CHANGELOG.md) has the details.


# sverify 0.13.0

*2026-12-29* · [GitHub](https://github.com/AlexanderNenninger/sverify/releases/tag/v0.13.0)

[0.13.2](https://github.com/AlexanderNenninger/sverify/releases/tag/v0.13.2) is out and fixes some of the wrong results listed here, such as dbt tests wrongly listed as safe to skip. Use it instead of 0.13.0. Its page has the current list of known issues.

sverify checks SQL queries, Ibis expressions and incremental tables with a proof before they run. 0.13.0 fixes most of the wrong results known in 0.12.2, reads more queries, and stops a refresh that would lose rows. The way you install it and choose an engine changes, so read the [upgrading page](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upgrading.md#from-0122-to-0130) first.


### Before you upgrade

- Upgrade all sverify packages together, and name the extra for your engine:

  ``` bash
  pip install -U 'sverify[duckdb]'
  ```

  `pip install sverify` alone no longer brings an engine or reads SQL.

- If DuckDB and Polars are both installed, choose one: `export SVERIFY_ENGINE=polars`. The `polars` extra installs both.

- If you pass your own Spark session, it needs one more setting, or runs are refused.

- Note the version of each stored table, and don't vacuum until you've checked the first refresh. That refresh computes some tables again.


### What's better

- Fixed: wrong values with `float32` columns, decimals and typed `NULL`s in some queries, and wrong rows after an interrupted refresh, with two jobs on one table, or after a table was moved. Most of these were reported as proved.
- A refresh no longer replaces rows that only your stored table still has. It stops, writes nothing, and tells you how to go on. The known issues name the cases that are left.
- More Spark SQL verifies: subqueries, derived tables, dates and timestamps.
- More Ibis verifies: [asof_join](reference/asof_join.html#sverify.asof_join), `topk`, filters on window functions, and number and date ranges.
- sverify starts to read Snowflake SQL and dbt projects on Snowflake. It reads a small part so far.
- Joins written with commas are much faster on DuckDB and Spark, and so is checking a query with many joins or a table with many columns.
- Slower: verifying `describe()` on a wide table takes about 1.2 times as long as in 0.12.2, for example 3.3 s instead of 2.6 s at 100 columns; up to 25 columns it is as fast as before ([\#6485](https://github.com/AlexanderNenninger/sverify/issues/6485)).


### What can break

- Some queries that ran before are refused, or need a bound or a cast. The error says which.
- In Ibis, comparing a `float32` column with a constant, and multiplying integers by a constant such as 0.1, can give other rows than before.
- A refresh can stop with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept) where it used to replace the table.
- A job that compares the JSON's [status](reference/Node.status.html#sverify.Node.status) with [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved) can fail. Use the exit code.
- In a dbt project, `dbt build` runs more tests if models read incremental models: sverify-dbt no longer lists the tests of such models as skippable ([\#6481](https://github.com/AlexanderNenninger/sverify/issues/6481)).
- Arrow Flight sources are gone, and engine packages need the new plugin interface.


### Known issues

- sverify-dbt can list a failing test as proved and skippable if its model reads a seed, directly or through other models, after the seed's `column_types` changed ([\#6491](https://github.com/AlexanderNenninger/sverify/issues/6491)). A plain `dbt build` keeps the seed's old table, a build in a new schema or with `--full-refresh` makes a new one, and sverify-dbt can take the types of the other one from the YAML or `target/catalog.json`. After such a change, don't skip the tests of models that read the seed until you have run `dbt build --full-refresh` and then `dbt docs generate`. We haven't run this way around.
- sverify-dbt can also list a failing test as proved and skippable if its model reads a [source](reference/io.Sink.html#sverify.io.Sink.source) that is declared over a table the same project builds, as a model or a seed ([\#6511](https://github.com/AlexanderNenninger/sverify/issues/6511)). dbt doesn't order the two, so the source's tests can run on the old table. Read such a table with [ref()](reference/io.Secret.html#sverify.io.Secret.ref) instead, or don't skip the tests of the models that read the source, directly or through other models. 0.12.2 does the same.
- The same happens with files on dbt-duckdb: sverify-dbt can list a failing test as proved and skippable if its model reads a [source](reference/io.Sink.html#sverify.io.Sink.source) over a file that an `external` model of the same project writes ([\#6525](https://github.com/AlexanderNenninger/sverify/issues/6525)). Don't skip the tests of the models that read such a file, directly or through other models. Or read the `external` model with [ref()](reference/io.Secret.html#sverify.io.Secret.ref): in 65 builds with 0.13.0, no test that sverify-dbt then listed as skippable failed.
- In a project with a Python model, sverify-dbt can list a test as skippable although it fails in the same `dbt build`, because the model's code can change a table or file after its tests ([\#6565](https://github.com/AlexanderNenninger/sverify/pull/6565)). Don't skip tests in such a project, unless you know that its Python models write nothing but their own tables.
- On Snowflake, sverify-dbt ignores `quote_columns: true` on a uniqueness test such as `dbt_utils.unique_combination_of_columns`. It can list the test as proved and skippable although dbt's query fails, because the quoted lower-case names don't exist in the table ([\#6541](https://github.com/AlexanderNenninger/sverify/issues/6541)). Don't skip tests with this setting.
- On Snowflake, sverify-dbt can also list a test as proved and skippable although dbt's query for it fails, if the test names a column that was made with a quoted name, like `"Total"`, without the quotes ([\#6559](https://github.com/AlexanderNenninger/sverify/issues/6559)). Give the column `quote: true` in the YAML for its own tests. In a test on the model, such as `unique_combination_of_columns`, write the name in quotes: `'"Total"'`. Or don't skip the tests of such columns.
- With dbt-utils 0.8 or 0.9, sverify-dbt ignores the [condition](reference/io.Fact.html#sverify.io.Fact.condition) of a `dbt_utils.expression_is_true` test and takes the test to hold on every row. It can then list a failing test of a model that reads the tested table as proved and skippable ([\#6554](https://github.com/AlexanderNenninger/sverify/issues/6554)). dbt-utils 1.0 and later don't have this argument. Don't skip tests in a project that uses it.
- After a restart, a stored table can break a proved [max_rows](reference/max_rows.html#sverify.max_rows) if a source no longer returns its old rows ([\#6285](https://github.com/AlexanderNenninger/sverify/issues/6285)). Seen on DuckDB, Polars and Spark with a Delta sink.
- On Polars, an [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) stores a `NULL` list of structs as an empty list ([\#5794](https://github.com/AlexanderNenninger/sverify/issues/5794)).
- An [IcebergSource](reference/io.IcebergSource.html#sverify.io.IcebergSource) reads a field that was renamed inside a list of lists of structs, a map of such lists, or a list of maps with struct values, as `NULL`, or as another field if its old name is used again ([\#6578](https://github.com/AlexanderNenninger/sverify/issues/6578)). When an [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) compacts a table in which another writer renamed such a field, the wrong values are stored for good. Don't read such a column from an Iceberg table whose nested fields were renamed, and don't rename such a field in a sink's table.
- On Polars, an [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) stores `NULL` for a struct field inside nested lists or maps, such as a list of lists of structs, if the field's name has a space or a character such as `-`, or starts with a digit ([\#6595](https://github.com/AlexanderNenninger/sverify/issues/6595)). Write the node to a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink), or rename the field in the source's table and write the node to a new Iceberg table. A table that already has the `NULL`s keeps them until you write it anew.
- On DuckDB, a struct or map column named `s` or `z` can stop a refresh with an error such as `Could not find key "id" in struct`. A deleted row stays in the result without a message if a map column is named `s`, or if the struct has a field for each column of the table ([\#6604](https://github.com/AlexanderNenninger/sverify/issues/6604)). Rename the column in the source, and write a sink that may hold such rows anew.
- If a table has a struct column named `t`, a condition written as text, such as `t.id = 1`, reads the table's column `id` and not the struct's field. A source's [where](reference/sql.Dialect.html#sverify.sql.Dialect.where) then keeps the wrong rows, and a false `ensures` or [requires](reference/ContractedTransform.html#sverify.ContractedTransform.requires) can pass, without a message ([\#6612](https://github.com/AlexanderNenninger/sverify/issues/6612)). Rename the column in the source, and write a sink that may hold such rows anew.
- On Polars, a correlated SQL subquery can give other rows than DuckDB if the subquery's table has a struct column with the outer table's name: `t.id` then means the struct's field in DuckDB and the outer table's column in sverify ([\#6615](https://github.com/AlexanderNenninger/sverify/issues/6615)). Give the outer table an alias that no column has.
- With a quarantine, making the bound of [arrives_within](reference/arrives_within.html#sverify.arrives_within) longer can remove a finished time bucket from the sink without an error, if the source has deleted the bucket's rows since the last refresh ([\#6666](https://github.com/AlexanderNenninger/sverify/issues/6666)). Don't make the bound longer or remove it on such a job if its source deletes old rows, also not together with a change of [on_violation](reference/ContractedTransform.html#sverify.ContractedTransform.on_violation). If you only have to make it longer, refresh with the old bound first: then the job stops with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept) instead of losing the bucket. With `on_violation="error"` before and after, the bucket is kept.
- If you remove [arrives_within](reference/arrives_within.html#sverify.arrives_within) and change the width of the time buckets at once, for example from days to hours, a row of a finished bucket can leave the sink without an error, if the source has deleted that row since the last refresh ([\#6679](https://github.com/AlexanderNenninger/sverify/issues/6679)). Keep [arrives_within](reference/arrives_within.html#sverify.arrives_within) when you change the width.
- A row that you delete for good from the source and from a final bucket of a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) comes back, without a warning, if the refresh just before the delete stopped ([\#6626](https://github.com/AlexanderNenninger/sverify/issues/6626)). Delete such rows only after a refresh that completed. If one came back, delete it from the sink again after a completed refresh.
- With a quarantine and `sv.unique`, a job treats two rows of one key as copies if they differ only in a column that was added to the source while the job ran. After a restart, it reports both as set aside, while the sink still holds one until the source changes again ([\#6650](https://github.com/AlexanderNenninger/sverify/issues/6650)). Write to a new sink after you add a column to such a source.
- With a quarantine and `sv.unique` over [from_files](reference/io.from_files.html#sverify.io.from_files) or a source class of your own, the sink can keep a row that belongs only in the quarantine, without an error ([\#6671](https://github.com/AlexanderNenninger/sverify/issues/6671)). This takes a row that the source sent repeatedly (with [from_files](reference/io.from_files.html#sverify.io.from_files), in several files), a write that stopped, a restart, and another row with the same key. More often, only the quarantine counts a row once too often. To check a sink, refresh with `audit=True` while the source still has all its rows: it stops with [AuditError](reference/errors.AuditError.html#sverify.errors.AuditError) in both cases. If the sink has a wrong row, write to a new sink, or stop the job and delete the row from the sink before you start it again. A running job writes the row back. We tested both on DuckDB with queries that don't aggregate. [from_query](reference/io.from_query.html#sverify.io.from_query) isn't affected, and [DeltaSource](reference/io.DeltaSource.html#sverify.io.DeltaSource) wasn't in our test.
- With a quarantine and `sv.unique` over a source class of your own that sends deletes, the sink can keep a row that the source no longer has, without an error ([\#6681](https://github.com/AlexanderNenninger/sverify/issues/6681)). This takes a repeated row, a write that stopped, and a copy that the source added and deleted before the restart. Delta and Iceberg tables shouldn't be affected.
- With a quarantine and a unique key over a source class of your own that sends deletes, the sink can keep two rows with the same key, without an error ([\#6688](https://github.com/AlexanderNenninger/sverify/issues/6688)). This takes a set-aside row that the source deletes, a job that stops between the sink's write and the quarantine's second one, and the same row sent again after the restart. Delta tables aren't affected.
- With the same kind of job and source, two refreshes that stop around a deleted copy of a row can also leave a row in the sink that the source no longer has, without an error ([\#6699](https://github.com/AlexanderNenninger/sverify/issues/6699)).
- If a source declares a column `NOT NULL` but gives a NULL in it, a refresh refuses the row. A running node without a contract accepts it if the source has added a column since the last refresh ([\#6661](https://github.com/AlexanderNenninger/sverify/issues/6661)). In our tests, the rows were those that a nullable column gives, and some queries on Polars stopped at the next refresh. A restarted node refuses the NULL.
- With `semantics="duckdb"`, a stated `floats="exact"` or tolerance is reported as proved without being checked, for queries that add up doubles (`SUM`, `AVG`). For example, the sum of `1e16`, `1.0` and `-1e16` can come back as 0.0 with a proved tolerance of `1e-6` ([\#6654](https://github.com/AlexanderNenninger/sverify/issues/6654)). Verify such queries without `semantics="duckdb"`, which checks the tolerance. A sum inside a list is reported as proved there too, but its run is refused, so no wrong rows come out ([\#6668](https://github.com/AlexanderNenninger/sverify/issues/6668)).
- On Polars, a comparison or rounding of a quotient inside a lambda, such as `e / 49.0 == 1.0`, is reported as proved, although the same expression on a column is refused ([\#6669](https://github.com/AlexanderNenninger/sverify/issues/6669)). We found no wrong rows in about a million random divisions. A later release refuses it in a lambda too.
- On Polars, a proved query that uses no column of a table can read the table as empty, if all its columns are structs, maps or binaries: `SELECT count(*) FROM t` or `t.count()` gives 0, and `EXISTS (SELECT 1 FROM t)` is false ([\#6605](https://github.com/AlexanderNenninger/sverify/issues/6605)). Add a plain column, such as a key, to the table.
- After a restart over a source that no longer returns its old rows, a node that reads another node's sink can count a row limit or a unique key as proved although the sink breaks it. Until this is fixed, run that node in a job of its own that reads the stored table with [DeltaSource](reference/io.DeltaSource.html#sverify.io.DeltaSource): it then checks the condition on the stored rows ([\#6453](https://github.com/AlexanderNenninger/sverify/issues/6453)).
- An interval column cast to text gives microseconds ([\#6055](https://github.com/AlexanderNenninger/sverify/issues/6055)).
- For an engine package from outside, the error bound of a double can be marked proved without a basis ([\#6327](https://github.com/AlexanderNenninger/sverify/issues/6327)). State `sum_order`, `window_sum_algo` and `stat_algo` in its manifest, and take the bound of an `EXP`, or any bound on an engine that sverify has no profile of, as not proved. DuckDB, Polars and Spark aren't affected.
- In SQL, a `CASE` over a double cast to `SMALLINT` or `INTEGER` gives a `BIGINT` column ([\#6447](https://github.com/AlexanderNenninger/sverify/issues/6447)).
- In Ibis, a `BIGINT` column times a constant such as 0.1 times the column (`t.n * 0.1 * t.n`) is [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved), but on Polars the run stops with `IntegerOverflow` if the column holds the smallest `BIGINT`, -2^63. DuckDB and Spark compute it. To run it on Polars, leave that value out with a bound, `requires={"t": [_.n.between(-(2**63 - 1), 2**63 - 1)]}`, or compute in double as 0.12 did, `t.n.cast("float64") * 0.1 * t.n`, whose last digits can differ ([\#6448](https://github.com/AlexanderNenninger/sverify/issues/6448)).
- On Spark, a run stops on a table with a `STRUCT` column, or on an empty one with a list or map column ([\#6471](https://github.com/AlexanderNenninger/sverify/issues/6471), [\#6470](https://github.com/AlexanderNenninger/sverify/issues/6470)). 0.12.2 does the same.
- A column that the query never names can still get it refused or stop its run: a list of structs on DuckDB and Spark ([\#6515](https://github.com/AlexanderNenninger/sverify/issues/6515)), a `STRUCT` in the refresh of an `sv.sql` step ([\#6516](https://github.com/AlexanderNenninger/sverify/issues/6516)), and a `UUID` in [Report.run](reference/Report.run.html#sverify.Report.run) ([\#6517](https://github.com/AlexanderNenninger/sverify/issues/6517)). 0.12.2 does the same.
- `sv.unique` on a column named `n`, or `sv.rows_per` on one named [rows](reference/io.Fact.html#sverify.io.Fact.rows), stops every run before it starts ([\#6512](https://github.com/AlexanderNenninger/sverify/issues/6512)). Rename the column. 0.12.2 does the same.
- A [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) on a local path stops at its first write if a list or map column, or on Polars a struct column, can't be `NULL`: the source's schema declares it so, or the query gives a fixed list such as `[1, 2]` ([\#6592](https://github.com/AlexanderNenninger/sverify/issues/6592)). The error says that the files "record no NULL count", and nothing is written. If the column comes from a source, make it nullable in the source's schema. An [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) isn't affected. 0.12.2 does the same.
- On Polars, a refresh over an Iceberg table with a dropped column can stop with `SchemaError: extra column in file`, depending on the order of the table's files ([\#6606](https://github.com/AlexanderNenninger/sverify/issues/6606)). Nothing is written.
- On Polars, a refresh over a Delta table with text or binary values in a struct stops with an [UnsupportedError](reference/errors.UnsupportedError.html#sverify.errors.UnsupportedError) once delta-rs has rewritten a file, as a delete, an update or a compaction does ([\#6611](https://github.com/AlexanderNenninger/sverify/issues/6611)). Nothing is written. Run the node on DuckDB.
- On Polars and Spark, a running job stops at its next refresh with `Casting field … with null values to non-nullable` if its source has a `NOT NULL` column that the node doesn't read, and the node filters or the source has a [where](reference/sql.Dialect.html#sverify.sql.Dialect.where) ([\#5891](https://github.com/AlexanderNenninger/sverify/issues/5891)). After a column was added to the source, DuckDB stops too. Nothing is written. Make the column nullable in the source, or read it in the node. Without an added column, running the node on DuckDB also helps.
- On DuckDB and Polars, a refresh over a Delta table stops with `Can't cast to non-nullable field` after a delete, if the table has a `NULL` struct with a `NOT NULL` field ([\#6614](https://github.com/AlexanderNenninger/sverify/issues/6614)). Nothing is written.
- On DuckDB, a node with a quarantine stops with a [SchemaError](reference/errors.SchemaError.html#sverify.errors.SchemaError) at its second refresh if the source has a struct with a `NOT NULL` field or, over Iceberg, a list column or a struct with text ([\#6627](https://github.com/AlexanderNenninger/sverify/issues/6627)). Run the node with `engine="polars"`. Over Delta, making the field nullable in the source also helps.
- If a source column that was `NOT NULL` starts to allow NULL and a NULL arrives, a running node without a contract can stop at every refresh, with [PostconditionError](reference/errors.PostconditionError.html#sverify.errors.PostconditionError) on DuckDB and [SchemaError](reference/errors.SchemaError.html#sverify.errors.SchemaError) on Polars ([\#6662](https://github.com/AlexanderNenninger/sverify/issues/6662)). Nothing wrong is stored. Restart the job.
- If a source lets a `NOT NULL` column be NULL after a node is made but before its first successful refresh, the node stops at every refresh once a NULL arrives ([\#6695](https://github.com/AlexanderNenninger/sverify/issues/6695)). Nothing wrong is stored. On Polars and Spark, a restart doesn't help either: write to a new sink.
- On Spark, a node with a quarantine stops with `AnalysisException` at the first refresh that deletes a row if its source has a map column, or a list of maps, even one that the node doesn't read ([\#6663](https://github.com/AlexanderNenninger/sverify/issues/6663)). Run the node on DuckDB or Polars, or leave the column out of the source.
- If the source has deleted the rows of a finished time bucket and you then remove [arrives_within](reference/arrives_within.html#sverify.arrives_within), a restart with `audit=True` stops with [AuditError](reference/errors.AuditError.html#sverify.errors.AuditError), although the sink is right ([\#6673](https://github.com/AlexanderNenninger/sverify/issues/6673)). Keep [arrives_within](reference/arrives_within.html#sverify.arrives_within) on such a job.
- On Polars, a division by a `DOUBLE` that a `CASE` guards can stop with "divide by zero" where the divisor is 0, for example `CASE WHEN d > 0 THEN 1.0 / d ELSE 0.0 END` ([\#6678](https://github.com/AlexanderNenninger/sverify/issues/6678)). No wrong value is returned, and DuckDB and Spark aren't affected. Write `coalesce(1.0 / nullif(d, 0), 0.0)`, or filter with `WHERE d > 0`.
- On Iceberg, a stored node that reads another stored node with a `SMALLINT` column can stop with `Cannot promote long to int` once the job has restarted ([\#6618](https://github.com/AlexanderNenninger/sverify/issues/6618)). Nothing wrong is written. Cast the column to `INTEGER` in the first node.
- A query that needs ASCII text, such as `ILIKE`, over a column that may hold `NULL` can't run on Polars or Spark: the condition that the refusal suggests isn't accepted, and the check of an inferred one can't run there ([\#6636](https://github.com/AlexanderNenninger/sverify/issues/6636)). Run it on DuckDB with `on_inferred="warn"`.
- In SQL, a grouping key such as `CAST(CAST(k AS INTEGER) AS BIGINT)` is an `INTEGER` column ([\#6519](https://github.com/AlexanderNenninger/sverify/issues/6519)). The rows are right. 0.12.2 does the same.
- On Spark, in a long random search, a few small queries with arithmetic on doubles used up the default 1 GB heap, and the run then usually hung ([\#6483](https://github.com/AlexanderNenninger/sverify/issues/6483)). Run on their own, the ones we measured need between 0.1 and 0.7 GB, the same as on 0.12.2. After the release we found one, a join with a window function and `UNION ALL`, that fills the 1 GB on its own in a new session, on 0.12.2 as on 0.13.0. With 4 GB it gave the right rows on both in every run. After such an error, start a new Spark session: the old one can fail or hang on the next query. `SVERIFY_MEMORY_LIMIT`, such as `4GB`, sets a higher limit in a session that sverify opens. In your own, set `spark.driver.memory` before Spark starts.
- If two jobs refresh the same node with final time buckets at the same moment, and its sink is new or another program has changed it, one of them can stop with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept) and advise a new sink, although the table is right. Run it again; no new sink is needed ([\#6469](https://github.com/AlexanderNenninger/sverify/issues/6469)). This is new in 0.13.
- If two jobs write the same sink and their source drops old rows between the two jobs' reads, a node with [arrives_within](reference/arrives_within.html#sverify.arrives_within) can stop with a [PreconditionError](reference/errors.PreconditionError.html#sverify.errors.PreconditionError) that calls old rows late ([\#6494](https://github.com/AlexanderNenninger/sverify/issues/6494)). Nothing is written, and refreshing again doesn't help: restart the job. After that, a bucket or total that still changes and has lost rows in the source stops with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept); its way on is a new sink. 0.12.2 stored such rows twice.
- If a source table is dropped and created again while a job runs, a node with final time buckets can stop at every refresh with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept), or with a [PreconditionError](reference/errors.PreconditionError.html#sverify.errors.PreconditionError) that calls the new rows late ([\#5917](https://github.com/AlexanderNenninger/sverify/issues/5917)). Nothing is written. Restart the job. If it still stops, write the node to a new sink and keep the old one as the record.
- If two jobs refresh the same node while its source table is dropped and created again, the job that read the old table can write last. The sink then holds the old table's rows, or, in a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) with time buckets, rows of both tables. The report doesn't warn about it ([\#6550](https://github.com/AlexanderNenninger/sverify/issues/6550)). After you recreate a source table, stop every job that reads it and start them again: the next refresh puts the rows right. If it stops with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept), write the node to a new sink. To avoid this, run only one job while you recreate the table. 0.12.2 does the same, and there a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) can also mix the rows of both tables at a later refresh.
- If a source table is dropped and created again before a job restarts, a node with final time buckets can stop with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept), and the message may wrongly name an earlier release ([\#6495](https://github.com/AlexanderNenninger/sverify/issues/6495)). Nothing is written. Write the node to a new sink, which is computed from what the source has now, and keep the old one as the record. 0.12.2 stops too.
- On Snowflake, the tests of a model that reads `CURRENT_DATE` stay unproved ([\#6467](https://github.com/AlexanderNenninger/sverify/issues/6467)).


### Not tested

- We haven't run an upgrade from the published 0.12.2 packages to the published 0.13.0 packages on existing stored tables.
- We haven't checked this release by hand against hosted catalogs (Databricks, AWS Glue, S3 Tables and Snowflake Open Catalog) or against Unity Catalog.

The [changelog](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/CHANGELOG.md%5B#0130%5D(https://github.com/AlexanderNenninger/sverify/issues/0130)-2026-12-28) has the full lists of changes and known issues.


# sverify 0.12.2

*2026-12-27* · [GitHub](https://github.com/AlexanderNenninger/sverify/releases/tag/v0.12.2)

0.12.2 fixes three faults that ordinary use can meet: a refresh that is interrupted right after its Delta commit deleted the files that commit names, and the table could not be read any more ([\#6026](https://github.com/AlexanderNenninger/sverify/issues/6026)); a run on a Spark session or with an engine name in capitals skipped a check and could return a group that isn't in the result ([\#6016](https://github.com/AlexanderNenninger/sverify/issues/6016)); and a proved `SUM` over a `DOUBLE` constant that an earlier step had put in a column was rounded ([\#6056](https://github.com/AlexanderNenninger/sverify/issues/6056)).

It also fixes other queries that could return or store wrong rows, most of them proved: integers that a cast widens ([\#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)), a constant beside a `NULL` ([\#5504](https://github.com/AlexanderNenninger/sverify/issues/5504)), computed `float32` values cast to `DOUBLE` ([\#5572](https://github.com/AlexanderNenninger/sverify/issues/5572)), lists cast to `DECIMAL(p)[]` ([\#5650](https://github.com/AlexanderNenninger/sverify/issues/5650)), products of decimals in a refresh ([\#5678](https://github.com/AlexanderNenninger/sverify/issues/5678)), and a `HAVING` on a sum of doubles run on a Spark session. A stop on Polars is fixed too ([\#5672](https://github.com/AlexanderNenninger/sverify/issues/5672)), and sverify warns about a source's [where](reference/sql.Dialect.html#sverify.sql.Dialect.where) that depends on the host's time zone ([\#5677](https://github.com/AlexanderNenninger/sverify/issues/5677)). Its plugin interface and its checker protocol are those of 0.12.1. Upgrade the packages of sverify together, since each pins the exact version. The first refresh computes the tables that a fix can have touched again, right ones too, and stops where that could lose rows: read the upgrading page first.

Two groups of known issues close this section. The first holds those that ordinary use can meet, most of which store wrong rows or leave some out. In the second, one matters most: a false condition on a computed decimal column can be proved ([\#5685](https://github.com/AlexanderNenninger/sverify/issues/5685)), and the entry says how to avoid it. The known issues of 0.12.1 stay open too, except the three that name [\#5543](https://github.com/AlexanderNenninger/sverify/issues/5543), [\#5572](https://github.com/AlexanderNenninger/sverify/issues/5572) and [\#5504](https://github.com/AlexanderNenninger/sverify/issues/5504); the division named with the first ([\#5552](https://github.com/AlexanderNenninger/sverify/issues/5552)) stays. So do the known issues of 0.12.0 that 0.12.1 lists as unchanged. [\#5369](https://github.com/AlexanderNenninger/sverify/issues/5369) is one of them: its issue is closed because the fix is on main, and 0.12.2 doesn't have it (entry in the first group).


### Arithmetic widened by a cast to BIGINT runs at 64 bits

A sum, difference, product or negation of narrower columns that a cast widens, such as `max(a::BIGINT + b::BIGINT)` over `INTEGER` columns, was proved and then checked against the columns' own width when it ran, in any query that has an aggregate, a window function, `QUALIFY`, `DISTINCT`, `UNION`, `INTERSECT`, `EXCEPT`, `NOT IN` or a scalar subquery with an aggregate anywhere in it ([\#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). On DuckDB and Spark the run stopped with `CAST to a 32-bit integer out of range`. On Polars it could return wrong values without a message: a sum past the narrower type became NULL, so `max`, `min`, `avg`, `count(DISTINCT)`, a group key or a `HAVING` was wrong. In Ibis no cast is needed to meet it, since `(t.a + t.a).max()` widens by itself. 0.10.0 to 0.12.1 do the same. 0.12.2 runs these queries at 64 bits. Arithmetic without a cast still stops past its column's width, as in DuckDB. Division isn't covered: `max(a::BIGINT // b)` still goes wrong for `-2147483648 // -1` ([\#5552](https://github.com/AlexanderNenninger/sverify/issues/5552)). One call loses a check: [sverify.engines.run](reference/engines.run.html#sverify.engines.run) given a report's [internal_plan](reference/Node.internal_plan.html#sverify.Node.internal_plan), for Ibis arithmetic on narrow integers under an aggregate, such as `(-t.s).max()` over `int16`. It stopped past the column's width, and now returns the wider value, as it did already without an aggregate. Use [Report.run](reference/Report.run.html#sverify.Report.run), or a node's [internal_plan](reference/Node.internal_plan.html#sverify.Node.internal_plan), which keep the check ([\#5566](https://github.com/AlexanderNenninger/sverify/issues/5566)). The first refresh computes a stored table of such a query again, whichever engine wrote it: the upgrading page says which queries count, and when the refresh stops instead.


### A constant beside a NULL is no longer read as a number

A text constant beside a `NULL` could come back as a number on DuckDB and Spark, under a proved verdict ([\#5504](https://github.com/AlexanderNenninger/sverify/issues/5504)):

- With Ibis, an `ifelse` or [cases](reference/testing.cases.html#sverify.testing.cases) whose first result is an untyped `NULL` and whose only other result is a constant: `ibis.ifelse(t.b, None, "007")` gave 7.
- In SQL, a `CASE`, `if`, `coalesce` or `nullif` of a `NULL` and a constant, where the same select list has a subquery: `SELECT CASE WHEN a = 1 THEN NULL ELSE '007' END AS c, (SELECT max(a) FROM u) AS k FROM t` gave 7.

`TRUE` became 1 on DuckDB and stopped the run on Spark; a date, or a text that is no number, stopped it on both. The `NULL` now has the type of the other result. A column in place of the constant was right. Also with Ibis, `t.a.nullif(ibis.null("float64"))` over an integer column gave doubles, which round integers past 2^53; it gives integers now. 0.11.0, 0.12.0 and 0.12.1 behave as described. Polars refused the runs with a constant and still does.

A query that ran on 0.12.1 can stop now: `if(2 IN (SELECT a FROM u), CASE WHEN TRUE THEN NULL ELSE 'z' END, NULL)`, where both branches are always `NULL` and one is a `CASE` on a constant condition, stops with a `BinderException` ("Cannot mix values of type VARCHAR and BIGINT in CASE expression"). Write `NULL` in place of the `CASE`.


### Arithmetic on a computed `float32` column is refused

In Ibis, a product or `round` over a column whose `float32` comes from a constant was computed in double, under a proved verdict ([\#6122](https://github.com/AlexanderNenninger/sverify/issues/6122)). Over `u = t.select(v=ibis.literal(0.1, "float32"))`, `u.v.round(2)` gave 0.1 for 0.10000000149011612, and `(u.v * u.v).cast("float64")` gave 0.010000000298023226 for 0.010000000707805157. The same happened where the column is an `ifelse` or [cases](reference/testing.cases.html#sverify.testing.cases) of such constants, a union whose first input is one, a difference or an intersection, `max` of the constant's column, a group key or a window. Polars returned and stored these values in 0.12.1; DuckDB and Spark stopped.

0.12.2 refuses `+`, `-`, `*`, `**`, `round`, `median` and [quantile](reference/sql.Dialect.html#sverify.sql.Dialect.quantile) over such a column with `… of FLOAT (fp32) values is not modelled` and the advice to cast, as it does over a `float32` column of a table. It refuses them over a [greatest](reference/sql.Dialect.html#sverify.sql.Dialect.greatest), [least](reference/sql.Dialect.html#sverify.sql.Dialect.least), `clip` or `first` of ordinary `float32` columns too: `greatest(f, g).round(2)` was wrong in 0.12.1 on DuckDB and Polars. Some refused queries were right, such as `u.v * u.v` kept as `float32`, where they ran. Cast the column before the arithmetic: `w = u.v.cast("float64")`, then `w * w`. SQL isn't affected.


### A sum over a column that holds a `DOUBLE` constant is no longer rounded

`SELECT sum(z) AS s FROM (SELECT CAST(3.5 AS DOUBLE) AS z FROM t)` over three rows gave 10 on DuckDB and Spark, under a proved verdict; 10.5 is right ([\#6056](https://github.com/AlexanderNenninger/sverify/issues/6056)). sverify took the constant for an integer once an earlier step had put it in a column, and rounded the sum. Every `SUM` over such a column did this: grouped, `DISTINCT`, with a `FILTER` or as a window function, also where the constant came from a joined row, a `CASE` of constants or both inputs of a union. A constant such as 4.0 gave the right number, as an integer. Polars was right, and so was a sum of a `DOUBLE` column or of an expression with one, such as `sum(x * 0.5)`.

Arithmetic, `AVG`, [abs](reference/types.Within.html#sverify.types.Within.abs), `round` and other steps over such a column run now. They were refused with `CAST to DOUBLE needs an integer, not float` ([\#6049](https://github.com/AlexanderNenninger/sverify/issues/6049)). 0.11.0 to 0.12.1 round the sum. The first refresh computes the nodes that this can have touched again ([Upgrading](https://alexandernenninger.github.io/sverify/semantics/upgrading.html)).


### Only the stored tables that a fix can have touched are computed again

A fix of a wrong result used to have every stored node computed again at the next refresh. A fix can now name the plans that it can move: those nodes are computed again, and every other one resumes. The first such fix is the cast of a FLOAT column to DOUBLE ([\#5538](https://github.com/AlexanderNenninger/sverify/issues/5538)). [Upgrading](https://alexandernenninger.github.io/sverify/semantics/upgrading.html) says which queries are touched and which nodes stop.


### A cast to DOUBLE is kept on every FLOAT value

`greatest(f, g)::DOUBLE * least(f, g)::DOUBLE` over float32 columns lost both casts in the plan sverify wrote, so DuckDB computed it in single precision and a proved filter could keep other rows. The same held for other functions that give a float32, such as `any_value`, `first`, `last`, `arg_max`, `arg_min` and `quantile_disc`, and for an element of a float32 list, as in `l[1]::DOUBLE * l[2]::DOUBLE`. The written plan now keeps a cast to DOUBLE unless the value states its own type. Only plans that name a FLOAT can change. One that does gets a new digest, so a stored table of it is computed again ([\#5572](https://github.com/AlexanderNenninger/sverify/issues/5572)).

DuckDB also computed `x::DOUBLE * x::DOUBLE` and `x::DOUBLE + x::DOUBLE + x::DOUBLE` in single precision under a proved verdict, in plain SQL, where a `float32` column `x` came from the first of two subqueries that a join reads, and the second had an integer cast to `BIGINT` at the same position and an otherwise equal computed column. 0.12.1 does it; 0.12.2 gives the right rows in the forms we ran on DuckDB.


### A type declared as `DECIMAL(5)` has scale 0

`DECIMAL(5)` and `NUMERIC(5)` as the type of a column in `tables=`, in a schema file, in an ODCS contract or in an OpenLineage event were read as `DECIMAL(5,3)`, so `amount < 100` was proved of a column that holds 12345. They are read as `DECIMAL(5,0)`, as DuckDB reads them. Verify such a query again: only its proof can have been wrong, since a run over a table with the column's right type stopped with a [PreconditionError](reference/errors.PreconditionError.html#sverify.errors.PreconditionError) ([\#5650](https://github.com/AlexanderNenninger/sverify/issues/5650)).

A cast in a query to a list of them was read the same way. `CAST(y AS DECIMAL(10)[])` of a `DECIMAL(10,3)[]` did nothing, so a run returned, and a stored table holds, `1.500` where DuckDB gives `2`. sverify refused such a cast of most other lists, but a node with `on_unproved="warn"` ran it on Polars and stored three decimal places there too, such as `1.550` for `1.55`. The cast of a list with decimal places is now unproved, since its rounding may overflow and sverify finds no bound inside a list. [Upgrading](https://alexandernenninger.github.io/sverify/semantics/upgrading.html) says what to do about a stored table.


### A refresh no longer rounds a product of decimals

An incremental refresh of an Ibis node could round what it computed from a product of two decimal columns to the decimal places of one factor, without an error and under a proved verdict ([\#5678](https://github.com/AlexanderNenninger/sverify/issues/5678)). With `price` as `decimal(9,2)` and `rate` as `decimal(4,2)`, the node `t.group_by("k").agg(fee=(t.price * t.rate).sum())` stored 0.3900 where 0.3885 is right. The first refresh of a node was right, and a later one was wrong for the groups that it changed. It could happen where a node groups, uses `distinct` or a semi or anti join, and the product is

- in a `sum`, also in a filter on that sum, which could drop rows;
- in a `min` or `max`, a key, a `distinct` or a column of the join, for a column computed from it, such as `max(price * rate) + 1`. The minimum, maximum or key itself was right.

The remainder of a product, `(price * rate) % 5`, and that of a constant with more decimal places than the column, `Decimal("0.001") % price`, were rounded in the same places and in an average. The second isn't proved by itself, so only a node with `on_unproved="warn"` could store it.

Projections, inner joins, totals without a group, averages and SQL nodes were right. So was a product cast to as many decimal places as both factors have together, `(t.price * t.rate).cast("decimal(13,4)")`. A cast to fewer places may do nothing: Ibis drops one to the type it gives the product ([\#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)). 0.9.0 to 0.12.1 do this, on DuckDB, Polars and Spark. The first refresh computes the nodes that this can have touched again, and a node that reads one gets the corrected rows with its next refresh ([Upgrading](https://alexandernenninger.github.io/sverify/semantics/upgrading.html)).

On Polars, nodes with such a product as a key, a `distinct` or a column of an earlier step or of a join stopped at the second refresh with `the plan expects Decimal(precision=9, scale=2)` instead; they refresh now ([\#5672](https://github.com/AlexanderNenninger/sverify/issues/5672)).

A group's sum of 10^36 or more, of a column with fewer than two decimal places, no longer stops a refresh.

A product of decimals in a choice or a union can still be rounded on DuckDB and Spark, also at a first run ([\#5715](https://github.com/AlexanderNenninger/sverify/issues/5715)): see the known issues below.


### A run on a Spark session could return a group that isn't in the result

A proved query that compares a `SUM` or `AVG` of doubles with a threshold, such as `HAVING SUM(amount) > 1000`, could return a group that doesn't pass, or leave one out, without a message ([\#6016](https://github.com/AlexanderNenninger/sverify/issues/6016)). `report.run(con, engine)` checks that no group's sum is too close to the threshold for the engine's rounding, and it skipped this check where [engine](reference/io.Stored.html#sverify.io.Stored.engine) was a Spark session or a name in capitals, such as `"DUCKDB"`. On a Spark session and on `"DUCKDB"`, a group of ten thousand times 0.1 was returned as more than 1000. Such a run now stops with [PreconditionError](reference/errors.PreconditionError.html#sverify.errors.PreconditionError), as it did with `"spark"`, `"duckdb"`, `"polars"` or no engine given. 0.12.1 skips the check too. A refresh always makes it, so no stored table is touched. A result that you stored yourself from such a run may be wrong: run the query again.


### An interrupted refresh no longer leaves a Delta table that can't be read

With [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) on a local path, an interruption while the commit was being written, such as Ctrl-C, could have sverify delete the files that this commit named ([\#6026](https://github.com/AlexanderNenninger/sverify/issues/6026)). Reading the table then raised `FileNotFoundError`, and so did every later refresh. It happened at a node's first write and where all rows were replaced, not where a change was applied. 0.12.0 and 0.12.1 do this, on every engine.

After an error, sverify now looks in the table's log first and keeps the files that a commit names. The table has either the old rows or the new ones, and the next refresh goes on from them.

A table that is already unreadable can be recovered: with the `deltalake` package, `table = DeltaTable(uri)` and `table.restore(table.version() - 1)` bring back the rows from before the interrupted refresh, and the next refresh brings them up to date. After an interrupted first write there are no older rows: move the table's directory away and refresh again.


### Snowflake 10.44

Verified runs on Snowflake accept versions 10.44.101 and 10.44.109. A run on a later patch of 10.44 warns, as for the other versions, and another release is still refused.


### Snowflake refuses a sort by a list

`to_sql("snowflake")` and runs on Snowflake refuse a plan that sorts by a list, in an `ORDER BY` or in a window's order, as Polars and Spark already do ([\#3004](https://github.com/AlexanderNenninger/sverify/issues/3004)). Before, the report called such a plan exact, though Snowflake may place a list with a `NULL` element elsewhere: `ORDER BY xs LIMIT 1` could return another row, and `row_number()` other numbers. 0.12.0 and 0.12.1 do the same: there, don't sort by a list whose elements can be `NULL`.


### Known issues that ordinary use can meet


#### A query can read the wrong column where a table has a column of a less common type

Where a table has a column whose type a plan can't hold (such as `UUID`, `STRUCT`, `MAP`, `BLOB`, `INTERVAL` or `UTINYINT`), these queries can be [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved) and return wrong values or rows ([\#6382](https://github.com/AlexanderNenninger/sverify/issues/6382)), in 0.11.0 to 0.12.2:

- a table with a column list, `FROM z r(x, y, w)`, also over a join in parentheses: a name after that column reads its neighbour;
- `NATURAL JOIN` and `NATURAL LEFT JOIN` over tables that share such a column: the join ignores it;
- a subquery in `EXISTS` or `IN` that names such a column in another case, `U` for `u`: the name can read a column of the outer query.

Until the fix is out, name the columns (`SELECT a FROM z`), write the join's keys out, and spell these columns as the table does.


#### On DuckDB, a nested list literal whose first list holds only NULLs can return wrong values

In `[[CAST(NULL AS DOUBLE)], [1.5]]` the first list holds only `NULL`s. The SQL that sverify writes for DuckDB then reads the other lists as integers: `1.5` comes back as `2`, and a date or a timestamp as a raw number, in a query that is [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved) ([\#6391](https://github.com/AlexanderNenninger/sverify/issues/6391)). Put a list with a value first where the order allows it, or read the lists from a column.


#### A `RANGE` window inside a `CASE` can stop on DuckDB, though it is proved

A query such as `CASE WHEN qty BETWEEN 0 AND 1000 THEN SUM(id) OVER (ORDER BY qty RANGE BETWEEN 2 PRECEDING AND CURRENT ROW) END` is [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved) without a bound on `qty`, and DuckDB stops with an error where `qty` is at the end of its type's range ([\#6399](https://github.com/AlexanderNenninger/sverify/issues/6399)). No wrong rows come out. Filter `qty` before the window.


#### `SELECT *` loses a column where a table has both `id` and `$id`

Over a table whose column names differ only by a leading `$`, `@` or `:`, `SELECT *` is [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved) and one of the two columns is missing from the result ([\#6359](https://github.com/AlexanderNenninger/sverify/issues/6359)). Rename the column.


#### After a refresh that failed or was interrupted, the retry can report success with rows missing

If one read of a source fails during a refresh, such as a lost connection to S3, or the refresh is interrupted, a retry in the same process can report success while the sink keeps the old rows ([\#6089](https://github.com/AlexanderNenninger/sverify/issues/6089)). 0.12.1 does the same. We saw it with:

- a Delta source without the change data feed, after any change of its rows, if the failure comes while sverify puts the source's old contents back
- a Delta source, with or without the feed, or an Iceberg source that was dropped and created again while the job kept running, whichever read failed

One source is enough. Delta sources with the change data feed and Iceberg sources gave the right rows after appends, deletes and overwrites.

After a refresh that raised or was interrupted, restart the job instead of retrying: that gave the right rows every time. If you drop and create a source table again, stop the job first and start it after.

If a retry has already reported success, restart the job with `refresh(audit=True)`. It raises [AuditError](reference/errors.AuditError.html#sverify.errors.AuditError) if the sink has the wrong rows, and repairs nothing. Then write the node to a new sink, and keep the old table until you have compared the two. A restart without the audit keeps the wrong rows and reports success. Don't rely on an audit in the job that is still running: with a recreated Iceberg table it can report success over wrong rows, and with a recreated Delta table it stops with an `IOException`.

We made single reads fail on 0.12.1 with DuckDB and Polars, over local files and into a Delta sink. We didn't try a real outage, S3, Spark, Snowflake, or other sources. Interruptions we tried on recreated tables only, with Delta and Iceberg sinks.


#### On Spark, a relative `SVERIFY_STATE_LOCATION` can lose rows

If `SVERIFY_STATE_LOCATION` is a relative path and a job changes its working directory after Spark has started, a node that keeps state, such as a join, loses rows, in a proved node and without a message ([\#5803](https://github.com/AlexanderNenninger/sverify/issues/5803), [\#5832](https://github.com/AlexanderNenninger/sverify/issues/5832)). If the directory changes before the first refresh, the sink is created empty. If it changes later, each new row is lost.

Set an absolute path that the driver can read too, or a URI such as `s3://bucket/state`. The same should happen on a cluster whose driver can't see the state's directory, which we haven't run. We haven't tested how to repair a sink that has lost rows.

Polars gives the right rows after such a change of directory. It loses a row only if an error makes the listing of a state directory come back empty.


#### Two jobs on one Delta sink can store a row twice

If one job vacuums a Delta sink while another job refreshes it, the next job that starts on the sink can store the last rows a second time ([\#5766](https://github.com/AlexanderNenninger/sverify/issues/5766)). It happens where the other job commits between the compaction and the vacuum, in `maintain(vacuum_retention=…)` or in a refresh of a sink with `compact_every` and `vacuum_retention`.

- Run `maintain(vacuum_retention=…)` when no job refreshes the sink. If two jobs write one sink, leave `vacuum_retention` out of both.
- `refresh(audit=True)` after a restart raises AuditError if the sink has such rows. For a node with a sum or mean of doubles beside a `min` or `max` it can raise on a right sink too: count the rows per group key there instead (the known issue [\#5564](https://github.com/AlexanderNenninger/sverify/issues/5564) below). To repair it, write the node to a new sink, and keep the old table until you have compared the two: the new one has only the rows that the sources still hold.


#### A source table that is recreated with the same file name can keep its old rows

If a Delta source table is dropped and created again while a job keeps running, and a data file of the new table has the name of an old one, the job can miss that file's rows ([\#5730](https://github.com/AlexanderNenninger/sverify/issues/5730)):

- A node with a filter, in the transform or as the source's [where](reference/sql.Dialect.html#sverify.sql.Dialect.where), misses them if the filter kept no row of the old file.
- A node without a filter keeps the old file's rows if the new table is at the version the old one had.

Writers that put a random id in their file names, such as delta-rs, aren't affected. Start the job again after you recreate the table, before its next refresh. If the sink is already wrong, starting the job again isn't enough: write the node to a new sink from the new job, and keep the old table until you have compared the two.


#### A source's [where](reference/sql.Dialect.html#sverify.sql.Dialect.where) on a zoned timestamp depends on the host's time zone

On a host whose time zone isn't UTC, a Delta or Iceberg source can read the wrong rows if its [where](reference/sql.Dialect.html#sverify.sql.Dialect.where) compares a timestamp with a time zone to a date or time without an offset, as in `where="ts >= '2026-01-01'"`, or uses a function of the column, as in `hour(ts) < 6` ([\#5677](https://github.com/AlexanderNenninger/sverify/issues/5677)). UTC is right. 0.12.2 warns once for each source and [where](reference/sql.Dialect.html#sverify.sql.Dialect.where) that this concerns, and names the bound to write.

- On DuckDB, the first load uses UTC and is right. Later refreshes, for a Delta source those through its change feed, use the host's zone. The table then misses new rows near the bound and keeps deleted ones, or the refresh stops with `cannot delete`.
- On Polars, the first load uses the host's zone too, so a table that Polars wrote has the wrong rows near the bound from the start.

Write the bound with its offset, `ts >= TIMESTAMPTZ '2026-01-01 00:00:00+00'`, which is right and doesn't warn. Changing the filter doesn't repair rows that are already stored: write the node to a new sink, and keep the old table if the source no longer has every row. A column without a time zone isn't affected. 0.9.0 to 0.12.1 do the same, without the warning. A later release will read the bound in UTC.


#### A source of your own can lose its first batch

If the first [read()](reference/odcs.read.html#sverify.odcs.read) of your own source returns a record batch reader or an Arrow stream, and the source doesn't declare `schema=`, its first batch is lost, in a proved node and without a message ([\#5728](https://github.com/AlexanderNenninger/sverify/issues/5728)). Declare `schema=`, or return an Arrow table.

A table that has lost the batch stays wrong until you repair it. Declare `schema=` first:

- If the source has no [restore](reference/io.Source.html#sverify.io.Source.restore), start the job again on the same sink, which computes the table again. If the source no longer returns its old rows, write the node to a new sink instead, and keep the old table.
- If the source has [restore](reference/io.Source.html#sverify.io.Source.restore), a job on the same sink resumes and stays wrong. Write the node to a new sink. In our run its first refresh brought the lost batch back. Rows that the source got after its first batch should come with the next refresh, which we haven't run.


#### On DuckDB and Spark, a product of decimals can be rounded in a choice or a union

Two forms of a query that put a value with fewer decimal places first round what is computed from them to the places of that value, under a proved verdict and at a first run too ([\#5715](https://github.com/AlexanderNenninger/sverify/issues/5715)):

- A choice with a remainder of a product after a column, a constant or a whole number: `ibis.ifelse(late, price, (price * rate) % 5)`, or the same `CASE` in SQL.
- An Ibis union of a column with a product or such a remainder: `t.select(v=t.price).union(t.select(v=t.price * t.rate))`. The union's own rows are right, and so is the same query written in SQL.

On DuckDB, sums, averages, arithmetic, comparisons and filters over both forms are wrong. On Spark, sums and arithmetic are; filters, comparisons and averages are right. Polars refuses both forms.

Cast the remainder in a choice, and every input of a union, to one type with enough decimal places for every value: for a product or its remainder, as many as both factors have together. With `price` as `decimal(9,2)` and `rate` as `decimal(4,2)` that's four:

``` python
wide = "decimal(13, 4)"
t.select(v=t.price.cast(wide)).union(t.select(v=(t.price * t.rate).cast(wide)))
```

A cast to the type that Ibis gives the product, here `decimal(9, 2)`, changes nothing ([\#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)).


#### A column added to a source can cost a node its old rows

If somebody adds a column to a Delta or Iceberg source table, a node that reads the table is computed again when its job starts anew, also if the node doesn't use the column ([\#5793](https://github.com/AlexanderNenninger/sverify/issues/5793)). If the node also reads a source that no longer returns its old rows, such as [from_query](reference/io.from_query.html#sverify.io.from_query), the rows that came from them are gone from the sink. No error says so, only `the plan changed` in the refresh's report. With an Iceberg source this happens at the first start after the change, with a Delta source at a later one.

The first refresh with 0.12.2 of a table that 0.12.1 wrote stops with [SinkKept](reference/errors.SinkKept.html#sverify.errors.SinkKept) instead, if the change shows then. Later ones lose the rows as before.

Before you start such a job again, check whether the query source still returns every row that the sink was computed from. If it doesn't, write the node to a new sink, and keep the old table: only it has the old rows.


#### The quarantine table can replace a table of somebody else

With `on_violation="quarantine"` or `"hold"`, the first refresh of a node over a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) replaces any table that already has the name of the sink with `_quarantine` after it, without a message, even if it sets no row aside ([\#5779](https://github.com/AlexanderNenninger/sverify/issues/5779)). Before you turn either on, check that no table has that name. The replaced rows stay in the Delta table's history until a vacuum.


#### On Polars, a refresh can stop after a small update when the query divides by a constant

If a node on Polars stores a quotient by a constant, such as `price / 100.0`, a refresh after an update or delete of a few old rows can stop with `ValueError: changes delete rows that are not in the inputs of <sink>` ([\#5996](https://github.com/AlexanderNenninger/sverify/issues/5996)). We saw it when a change had no more rows than Polars has threads, where an updated row counts as two. Polars rounds the last digit of such a quotient differently for few rows than for many, so the old row isn't found in the sink. The refresh stops before it writes, and in our runs no wrong row was stored. 0.12.1 does the same. The same rounding can store the largest double, about 1.8e308, where the division overflows, which should stop the refresh.

To go on, write the node to a new sink and refresh it on DuckDB. Continuing the old sink on DuckDB can stop too. To stay on Polars, multiply by the reciprocal instead, `price * (1 / 100.0)`, and write to a new sink; the last digit can then differ from the division's. Keep the old table until you have compared the two: the new one holds only the rows that the sources still have. Aggregates over a group, and division by a column of a source table, refreshed in our tests; a column that the query sets to a constant counts as a constant. The same can happen with `power(x, y)` when the exponent is a column ([\#6045](https://github.com/AlexanderNenninger/sverify/issues/6045)).


#### On Polars, a filter on `percent_rank` or `cume_dist` can lose a row

If a query on Polars ranks with `percent_rank()` or `cume_dist()` and a `PARTITION BY`, and the rows it ranks all fall into one partition, for example because a `WHERE region = 'EU'` before the ranking keeps only one, the rank can be off in its last digit ([\#6039](https://github.com/AlexanderNenninger/sverify/issues/6039)). A filter whose limit is exactly the rank of a row, such as `cume_dist() OVER (PARTITION BY region ORDER BY id) <= 0.7`, can then leave that row out, or keep one that it should leave out. The query is [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved), and no message says so. In our runs, 1,000 rows gave 699 where 700 is right. 0.12.1 does the same.

With two or three partitions, or without `PARTITION BY`, our runs gave the right rows. So run such a query on DuckDB, or leave out `PARTITION BY` where there is only one partition.

A stored table keeps the wrong rows, also when a later refresh runs on DuckDB. To correct it, write the node to a new sink and refresh it on DuckDB. Keep the old table until you have compared the two: the new one holds only the rows that the sources still have.


#### A running job can stop at every refresh when a table changes that the query doesn't read

A running job stops with `ValueError: no view reads …`, and so does every later refresh, when a table changes that the transform takes but its query doesn't read, also where only a rule such as [references](reference/references.html#sverify.references) names it ([\#6105](https://github.com/AlexanderNenninger/sverify/issues/6105)). No wrong row is stored. Starting the job again helps until the next change of that table. 0.12.1 does the same.


#### In Ibis, arithmetic on the elements of an unnested decimal list is computed in doubles

In Ibis, adding, subtracting or multiplying the elements of an unnested decimal list (`u = t.unnest("a")`, then `u.a * u.a`) is computed in doubles, so the last digits can be wrong under a [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved) verdict, and the result is a double column ([\#6110](https://github.com/AlexanderNenninger/sverify/issues/6110)). With `1234567.89` squared, the result is `1524157875019.0518`, where `1524157875019.0521` is exact. Cast the elements to a decimal type that is wider than the list's right after the `unnest`, for example `u.a.cast("decimal(18,2)")` for a list of `decimal(9,2)`, or write the query in SQL. A cast to the list's own type doesn't help, since Ibis drops it.

We tried it on 0.12.1 with DuckDB 2.0.1 and Polars 2.2.0 over `array<decimal(9,2)>` in an Arrow table. `a * a`, `a * y`, `a + y`, `a - y` and `a * 0.1` gave wrong digits and a double, with or without a cast to the same type or a `mutate` into a new column, and were right with the wider cast, inline or in a `mutate`. `a + 1` had right digits in our rows and was a double, until the wider cast. `sum(a)` and `max(a)` were right. `sum(a * a)` is refused as it stands and was right with the wider cast. Comparing an unnested decimal with a constant or a column stops with an `IbisTypeError`, which gives no wrong rows. In SQL, with `unnest` in a subquery, the rows were right; we didn't run `a - y` there. We haven't tried Spark, other decimal types than `decimal(9,2)`, or files.


#### Two jobs that refresh the same two nodes can lose rows for good

Where two jobs refresh the same two nodes, and the first node's sink can't be read back ([sink_from](reference/io.sink_from.html#sverify.io.sink_from), or a sink of your own without [source()](reference/io.Sink.html#sverify.io.Sink.source)), rows can be missing for good from the table of the node that reads it, under a proved verdict ([\#6086](https://github.com/AlexanderNenninger/sverify/issues/6086)). `refresh(audit=True)` finds it with an [AuditError](reference/errors.AuditError.html#sverify.errors.AuditError). To avoid it, let one job alone write these nodes, or give the first one a sink that can be read back, such as [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink). We ran the issue's script on 0.12.1: the row was missing after both jobs refreshed again, and `audit=True` raised the [AuditError](reference/errors.AuditError.html#sverify.errors.AuditError).


#### An interrupted refresh can make later refreshes in the same process fail

If a refresh on DuckDB is interrupted, for example with Ctrl-C in a notebook, every later refresh in that process can fail with `View with name "z" already exists` ([\#6114](https://github.com/AlexanderNenninger/sverify/issues/6114)). The stored rows are right. Restart the process. 0.12.1 does the same.


#### A column of NULLs beside a constant text

A constant text beside a column that holds only `NULL`s can come back as a number on DuckDB and Spark, in a proved plan ([\#5630](https://github.com/AlexanderNenninger/sverify/issues/5630)):

- With Ibis, if one step sets a column to `ibis.null()` and a later one puts the text beside it: `n.fill_null("007")` over `t.mutate(n=ibis.null())` gives 7. Give the `NULL` its type, `t.mutate(n=ibis.null("string"))`.
- In SQL, if a query with a subquery contains the same `CASE` of nothing but `NULL`s twice, as in `coalesce(x, x, '007')` where `x` is `CASE WHEN a = 9 THEN NULL::VARCHAR WHEN a = 8 THEN NULL END`. Write `NULL::VARCHAR` in its place.
- In SQL, if one step has a subquery in its select list and a typed `NULL` as another column, and a later step puts a constant beside that column: `coalesce(o, '007')` over `SELECT a, (SELECT max(a) FROM u) AS n, NULL::VARCHAR AS o FROM t` gives 7, and a table stored from it holds 7. Write a plain `NULL AS o`, or move the subquery into a step of its own. A cast in the later step doesn't help. The later step isn't needed for the wrong column type: without it, the column of `NULL`s is stored as `BIGINT`.
- In SQL, `if(7 IN (SELECT a FROM u), CASE WHEN TRUE THEN NULL ELSE 'z' END, '007')` gives 7 where 7 isn't in `u`. Write `NULL` in place of the `CASE`.


#### A `WHERE` on a `FULL JOIN` that is grouped with `ROLLUP`, `CUBE` or `GROUPING SETS`

On DuckDB, a `WHERE` on a `FULL JOIN` grouped with `ROLLUP`, `CUBE` or `GROUPING SETS` can keep the wrong rows in a proved plan, or stop with "Cannot compare values of type VARCHAR and type BIGINT" ([\#5398](https://github.com/AlexanderNenninger/sverify/issues/5398)). The result's column types don't show it. Filter inside the join's input, or add `count(*) AS n` to the grouped query. 0.11.0 to 0.12.1 do the same. The `max`, `ORDER BY` and `LIMIT` form of the same issue is in the 0.12.0 section, whose notes advise comparing the column types: that doesn't show this case.


#### Ibis: `fill_null(0.1)` on a `float32` column gives 0.1, not the `float32` value

`t.f.fill_null(0.1)` over a `float32` column gives 0.1 for a `NULL`, where Ibis on DuckDB gives 0.10000000149011612, under a proved verdict, on DuckDB, Polars and Spark ([\#5507](https://github.com/AlexanderNenninger/sverify/issues/5507)). Write the constant with its type: `t.f.fill_null(ibis.literal(0.1, "float32"))`. For the same reason a division or remainder of a `float32` column, such as `t.f / 3` or `t.f % 0.3`, and a comparison with a constant, such as `t.f > 0.1`, are computed in double. 0.12.1 does the same.

On a `float32` constant's column, `v / 3`, `v % 0.3`, and `+`, `-`, `*` and `//` with a number such as `0.1` or a `float64` stopped on DuckDB and Spark in 0.12.1. They now give the value computed in double, as they do over a `float32` column of a table, which differs from Ibis on DuckDB in the last digits of single precision: `v / 3` for 0.1 gives 0.03333333383, and Ibis gives 0.03333333507. A table's `float32` column gave such values in 0.12.1 already for `/`, `+`, `-` and `*`, and Polars gave them for a constant's column too, but refuses `v % 0.3`. Cast the column to `float64` first to make the meaning explicit: `v.cast("float64") / 3`.


#### A division widened by a cast is computed at 32 bits

A division widened by a cast, such as `a::BIGINT // b` over `INTEGER` columns, is computed at 32 bits. For `INTEGER` only `-2147483648 // -1` is affected: the right result is 2147483648 ([\#5552](https://github.com/AlexanderNenninger/sverify/issues/5552)).

- Under an aggregate or as a `GROUP BY` key, Polars computes `NULL` for the pair without an error, so `max` and the other aggregates leave that row out, under a proved verdict.
- DuckDB stops with `CAST to a 32-bit integer out of range` in the same places.

We didn't run Spark. Exclude the pair with a filter or a precondition, such as `b > 0`. 0.12.1 and 0.12.2 behave the same.


#### Snowflake: `-0.0` and `0.0` in window keys and sorts

Where a `FLOAT` column holds both `-0.0` and `0.0` and is a window's partition key or a sort key, a query can return wrong rows on Snowflake, some of them reported as proved ([\#6160](https://github.com/AlexanderNenninger/sverify/issues/6160)). sverify's semantics treats the two as equal. This affects `ROW_NUMBER`, removing duplicates with it, `RANK`, `DENSE_RANK`, running sums, and a sort with further keys or a `LIMIT`. An aggregate with `DISTINCT` is affected too, such as `SUM(DISTINCT v)`, where it is grouped by such a column or taken over it. Other aggregates in a `GROUP BY`, `SELECT DISTINCT` and joins are not affected. 0.12.1 does the same. Use a key without the sign, for example `(t.x == 0).ifelse(0.0, t.x)` in Ibis in place of `t.x`.


#### A `float32` beside a cast to `BIGINT` can be proved and then refused

Where a join reads two subqueries, the first gives a `float32` column and the second has an integer cast to `BIGINT` at the same position (and an otherwise equal computed column), a report can still say proved for `sum`, `mean` and `std` in Ibis, or a cast to `DECIMAL` in Ibis and in SQL, of the `float32` column; the run then stops with a refusal, and no rows come out ([\#5789](https://github.com/AlexanderNenninger/sverify/issues/5789)). Put the subquery with the cast first, and the plan is refused at the check. In SQL, `sum(x::DOUBLE)` and `avg(x::DOUBLE)` give the right rows in either order. We ran it with DuckDB, not with Polars or Spark.


#### A restarted job stores wrong totals if a [from_query](reference/io.from_query.html#sverify.io.from_query) source no longer returns its old rows

After a restart, a node that aggregates, joins or computes a window over a [from_query](reference/io.from_query.html#sverify.io.from_query) source, or over one of your own with [restore](reference/io.Source.html#sverify.io.Source.restore), computes each group, partition or join key that gets new rows from what the source still returns. If its old rows are gone, the stored result is wrong, for example a total that is too small, without a message ([\#5369](https://github.com/AlexanderNenninger/sverify/issues/5369)). Keep the old rows in the source, or run the first refresh after a restart with `audit=True`, which stops where the stored rows differ from what the sources give now. If a Delta source was also vacuumed or created again, `audit=True` isn't enough: see the next entry. The fix is on main, not in 0.12.2. 0.12.1 behaves the same.


#### A refresh over a vacuumed Delta table can delete rows that a [from_query](reference/io.from_query.html#sverify.io.from_query) source no longer returns

A refresh can delete stored rows, or store totals that are too small, when all three of these hold ([\#6197](https://github.com/AlexanderNenninger/sverify/issues/6197)):

- the node reads a [from_query](reference/io.from_query.html#sverify.io.from_query) source that no longer returns its old rows, together with a Delta table;
- the Delta table was changed and then vacuumed, or deleted and created again, since the node's last refresh;
- the refresh is the first one after a restart.

The table then holds only what the sources return now. The report may say only "resumed". Keep the old rows in the source. `audit=True` doesn't stop every such refresh, so don't rely on the advice of the entry before this one here. We ran it with Delta on DuckDB and Polars, not with Iceberg or Spark. 0.12.1 does the same.


#### A node can miss rows after its Delta table is moved

A stored node that reads [from_query](reference/io.from_query.html#sverify.io.from_query) or [from_files](reference/io.from_files.html#sverify.io.from_files) can miss rows after its Delta table is moved ([\#6207](https://github.com/AlexanderNenninger/sverify/issues/6207)). If the table goes to a directory with another last name, or the sink gets another `app_id`, the next refresh resumes without an error. Rows that arrived since the last refresh before the change are never stored. Keep the old name when you move a table, `DeltaSink(new_path, name="orders")` for a table that was in `.../orders`, and don't change its `app_id`. If you've already moved one, write the node to a new sink, and keep the old table until you've compared the two. We ran it with [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) on DuckDB, not with [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink), Polars or Spark. 0.12.1 does the same.


#### A restart can empty the quarantine table of rows that the source no longer returns

A node with `on_violation="quarantine"` can lose quarantined rows at the first refresh after a restart ([\#6264](https://github.com/AlexanderNenninger/sverify/issues/6264)). If a [from_query](reference/io.from_query.html#sverify.io.from_query) or [from_files](reference/io.from_files.html#sverify.io.from_files) source no longer returns a bad row that was set aside earlier, the refresh writes the quarantine table without it, although that table may hold the only copy. The refresh succeeds without a warning. The rows of the node's own table stay. Keep the old rows in the source, or copy the quarantine table before you restart the job. We ran it with 0.12.1, on DuckDB with a [from_query](reference/io.from_query.html#sverify.io.from_query) source and [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink); 0.12.2 has the same code there.


### Other known issues


#### A false condition on a computed decimal column can be proved

sverify can prove a false condition on a column that an earlier step computed from a decimal ([\#5685](https://github.com/AlexanderNenninger/sverify/issues/5685)). The next step's proof takes the column with too few digits, before or after the decimal point. With `price` as `decimal(9,2)` and `rate` as `decimal(4,2)`, let one transform compute `fee=t.price * t.rate`, and the next keep `_.fee < 0.01` with `ensures=[_.fee <= 0]`. That is proved, and a fee of 0.0005 breaks it. A third transform that requires the condition accepts it, and the row is stored without a message. The value that is stored is right in the cases we tried, on DuckDB and Polars; the condition is what's false.

The same happens, whether or not the first step is stored, where the first step computes

- a product or a sum of two decimals (we haven't tried a difference; treat it the same);
- a decimal combined with a constant, an integer or a double, such as `price * 0.05` or `price + 1`;
- a sum or an average of decimals, or a maximum of products;
- [greatest](reference/sql.Dialect.html#sverify.sql.Dialect.greatest), [least](reference/sql.Dialect.html#sverify.sql.Dialect.least) or a choice of a decimal and an integer;
- an Ibis union of a decimal column with a sum of decimals.

Put the steps into one transform, where the false condition isn't proved. Or cast the column in the first step to a type that holds it: a sum with a double to `float64`, as in `(t.x + t.price).cast("float64")`, and a product, as in `(t.price * t.rate).cast("decimal(18, 4)")`, to a decimal with as many decimal places as both factors have together: `decimal(18, 4)` for two columns with 2 places each, `decimal(38, 6)` for 4 and 2. With fewer, Ibis can drop the cast ([\#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)). If one factor has no decimal places, as in `decimal(18,4)` times `decimal(9,0)`, cast to `decimal(38, 4)`: Ibis drops the cast to `decimal(18, 4)` there too. The example is proved by 0.9.0 to 0.12.1, too.


#### Ibis arithmetic with a constant like 0.1 is computed in double

DuckDB reads the `0.1` in Ibis's SQL as a decimal, so Ibis on DuckDB computes `t.n * 0.1`, `t.n % 0.1` and `ibis.literal(0.1) + ibis.literal(0.2)` exactly. Sverify computes them in double and can report a plan as proved that gives other rows ([\#5616](https://github.com/AlexanderNenninger/sverify/issues/5616)). Over an integer column `n`, `t.filter(t.n * 0.1 == 0.3)` drops the row with 3, and `t.n % 0.1` gives 0.0999… instead of 0. Until this is fixed, write the constants as decimals: `t.n * Decimal("0.1") == Decimal("0.3")`. SQL queries aren't affected.

The same holds for a `float32` constant: `t.d == ibis.literal(0.1, "float32")` of a double column compares with 0.10000000149011612, where Ibis on DuckDB compares with 0.1. Write `t.d == 0.1`. 0.12.0 and 0.12.1 behave the same with `t.n * 0.1`; the `float32` constant was run on 0.12.1 only.


#### Rounding a `float32` list element gives other values than Ibis on DuckDB

Ibis on DuckDB rounds an element of an `array<float32>` in single precision: `t.l[0].round(2)` of 0.1 gives 0.10000000149011612. Sverify rounds it in double and gives 0.1, under a proved verdict, so a comparison such as `t.l[0].round(2) == 0.1` keeps other rows ([\#5576](https://github.com/AlexanderNenninger/sverify/issues/5576)). The same holds for an element of a nested list, of a [collect()](reference/sql.Dialect.html#sverify.sql.Dialect.collect) and of `ibis.array([t.f, t.g])`, and for `ibis.greatest(t.f, t.g).round(2)` over `float32` columns. Rounding a `float32` column itself is refused.

Cast before you round: `t.l[0].cast("float64").round(2)`, or the whole list to `array<float64>`. Ibis and sverify then give the same values.


#### On DuckDB, adding or multiplying elements of a `float32` list can give wrong last digits

On DuckDB, a query that adds or multiplies elements of a list can give rows with wrong last digits under a proved verdict, if the table holds a list of `float32` and the query declares a list of `float64` ([\#4877](https://github.com/AlexanderNenninger/sverify/issues/4877)). Cast the column to a list of `float64` in the table before you pass it to the run. Declaring the list as `FLOAT[]` doesn't help: that is the case above ([\#5576](https://github.com/AlexanderNenninger/sverify/issues/5576)). We tried in-memory Arrow tables with DuckDB 2.0.1 and Polars 2.2.0. Polars gave the right rows when the query declares `float64`, and plain columns, lists of integers and the division or `round` of an element were right on both.

On DuckDB a plain `float32` column is affected too, if you pass Parquet files to `sv.connect().put` as a [sverify.engines.Scan](reference/engines.Scan.html#sverify.engines.Scan) whose [schema](reference/Node.schema.html#sverify.Node.schema) says `float32` and the query declares `float64`: give the [Scan](reference/engines.Scan.html#sverify.engines.Scan) the `float64` schema instead. A Delta source whose `schema=` says `float64` over a `float32` table is refused. We tried plain columns with `a * a` and `b + c` on DuckDB 2.0.1, and Polars was right both ways. We haven't tried Spark, or the `float64` schema on a [Scan](reference/engines.Scan.html#sverify.engines.Scan) with a list column, so don't read the advice that far.


#### A `UNION` of a 32-bit integer and a grouped BIGINT can stop

A `UNION` whose first branch is a 32-bit integer and whose second groups a BIGINT by `ROLLUP`, `CUBE` or `GROUPING SETS` can stop with "not in range" ([\#5988](https://github.com/AlexanderNenninger/sverify/issues/5988)). No wrong row is returned. Cast the first branch to `BIGINT`. 0.12.1 does the same.


#### An exported plan writes a widened division at 32 bits

[Report.to_substrait()](reference/Report.to_substrait.html#sverify.Report.to_substrait) and OpenLineage events write `a::BIGINT // b` over `INTEGER` columns as a 32-bit division, so an engine that follows the plan stops at `-2147483648 // -1`, where the proved query gives 2147483648 ([\#6142](https://github.com/AlexanderNenninger/sverify/issues/6142)). `sv.Report.from_substrait` reads such a plan back as unproved. After the fix, export stored plans again. 0.12.1 and 0.12.2 behave the same.


#### Ibis drops a cast that rounds a decimal product to Ibis's own type

Ibis gives a product of two decimals the larger number of decimal places of its factors, though the product has as many as both together. A cast of the product to exactly the type Ibis gives it is dropped without a message, so sverify never sees it ([\#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)). With `price` as `decimal(9,2)` and `rate` as `decimal(4,2)`, `(t.price * t.rate).cast("decimal(9, 2)").sum()` adds up products with four places, where the query rounds each to two. To round, cast to another precision, `(t.price * t.rate).cast("decimal(18, 2)")`; `(t.price * t.rate).type()` shows the type to avoid. In SQL the cast is kept. 0.12.1 does the same.


#### On Polars, a node over a computed decimal can stop

On Polars, a node stops at its first refresh with `the plan expects Decimal(…)`, and writes nothing, if it reads what an earlier node of the same job stored and takes, grouped or total,

- a sum or an average of a stored product of two decimals, as in `orders.select("k", fee=orders.price * orders.rate)`, stored, and then `fees.group_by("k").agg(total=fees.fee.sum())`;
- a sum of a stored sum of such a product, `(orders.price * orders.rate).sum()`

([\#5683](https://github.com/AlexanderNenninger/sverify/issues/5683)). Cast the product in the first node, `(orders.price * orders.rate).cast("decimal(18, 4)")`, to a decimal with as many decimal places as both factors have together: `decimal(18, 4)` for two columns with 2 places each, `decimal(38, 6)` for 4 and 2. With fewer, Ibis can drop the cast ([\#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)). If one factor has no decimal places, as in `decimal(18,4)` times `decimal(9,0)`, cast to `decimal(38, 4)`: Ibis drops the cast to `decimal(18, 4)` there too. Or run the second node as a job of its own that reads the stored table. DuckDB is right, and so are a maximum, a `DISTINCT`, a key and a selection of a stored product on Polars. 0.12.1 does the same.


#### An `ENUM` column is read as text

A table's own `ENUM` column, and a column declared as `ENUM` in `tables=`, is read as text, as in 0.12.1 ([\#5377](https://github.com/AlexanderNenninger/sverify/issues/5377)). The SQL that [to_sql](reference/sql.to_sql.html#sverify.sql.to_sql) writes leaves out a cast of an `ENUM` column to `VARCHAR` ([\#5657](https://github.com/AlexanderNenninger/sverify/issues/5657)). Rank the text instead, for example with `ORDER BY CASE s WHEN 'low' THEN 1 WHEN 'mid' THEN 2 WHEN 'high' THEN 3 END`.


#### A `TIMETZ` column is read as `TIME`

A `TIMETZ` column is read as `TIME`, without its offset, so its order, and whether two values are equal, can be wrong, also in a run ([\#5651](https://github.com/AlexanderNenninger/sverify/issues/5651)). 0.12.1 behaves the same. Until this is fixed, convert the column in the source query:

- To compare for equality, group or join, read it as `CAST(c AS VARCHAR)`.
- To sort, use `extract('epoch' FROM c::TIME) - extract('timezone' FROM c)`, then `extract('timezone' FROM c) DESC`.


#### An interval constant's column becomes a number as text

A cast to text of a column that an earlier step filled with a constant interval gives the interval's microseconds, under a proved verdict ([\#6055](https://github.com/AlexanderNenninger/sverify/issues/6055)): `SELECT CAST(z AS VARCHAR) FROM (SELECT INTERVAL 3 DAY AS z FROM t)` gives `259200000000` on DuckDB, Polars and Spark, and `3 days` on DuckDB itself. A filter on such a text keeps the wrong rows. Write the text as a constant instead, `'3 days'`. Adding the column to a date or timestamp is right. 0.12.1 does the same.

A cast to `BIGINT` of a column that an earlier step filled with a constant timestamp, or [epoch_us](reference/sql.Dialect.html#sverify.sql.Dialect.epoch_us) of it, returns the timestamp itself on DuckDB, under a proved verdict too ([\#6106](https://github.com/AlexanderNenninger/sverify/issues/6106)). Take the number of the constant in the step that writes it: `epoch_us(TIMESTAMP '2024-01-01 02:03:04')` is right. 0.12.1 does the same.


#### [run_sharded](reference/engines.run_sharded.html#sverify.engines.run_sharded) can miss a split key that is on two shards

[run_sharded](reference/engines.run_sharded.html#sverify.engines.run_sharded) refuses data where rows with equal split keys (`keys=`) are on two shards. Since 0.9.0 it misses this if the shards hold the key in different physical types ([\#5688](https://github.com/AlexanderNenninger/sverify/issues/5688)):

- an unsigned integer on one shard and a signed one on another;
- a fixed-size binary and a plain one;
- a UTC timestamp whose zone is spelled `UTC` on one and `+00:00` on another.

A proved result can then be wrong: a join loses matches, `NOT EXISTS` keeps rows it should drop, and `DISTINCT` or `GROUP BY` returns a key twice. Data that is split by its key as stated isn't affected.

Cast the split key to one Arrow type in every table of every shard, for example `int64`. The check then refuses such data.


#### A second node can keep the rows of a source table that was recreated

If you drop a Delta or Iceberg source table and create it again, a second node that is built on the same source object ([DeltaSource](reference/io.DeltaSource.html#sverify.io.DeltaSource), [IcebergSource](reference/io.IcebergSource.html#sverify.io.IcebergSource)) and writes to the same sink can keep the old table's rows ([\#5711](https://github.com/AlexanderNenninger/sverify/issues/5711), [\#5729](https://github.com/AlexanderNenninger/sverify/issues/5729)). It happens where the new table is at the version that the sink was written from. Refreshing the same node again is right, unless a data file of the new table has the name of an old one ([\#5730](https://github.com/AlexanderNenninger/sverify/issues/5730)).

After you recreate a source table, start the job again or create a new source object. If the sink already has the old rows, starting the job again isn't enough: write the node to a new sink from the new job, and keep the old table until you have compared the two.


#### A running job misses rows after a Delta CHECK constraint is dropped

If you drop or loosen a CHECK constraint on a Delta table while a job that joins this table keeps running, the job can miss rows from then on, in a proved node ([\#5710](https://github.com/AlexanderNenninger/sverify/issues/5710)). sverify uses the constraint to filter the other table of the join, and keeps the filter after the constraint is gone.

This can also happen between your own nodes. sverify writes a node's guarantee as a CHECK constraint on its table. When you loosen the guarantee, the refresh stops, and its error offers dropping that constraint as one way on. If you drop it, a job that joins the table and keeps running is affected.

- Start every job that joins the table again before new rows arrive. Jobs that start a new process for each refresh aren't affected.
- If rows are already missing, starting the job again isn't enough: it keeps the wrong result. Write the node to a new sink from the new job, and keep the old table until you have compared the two.


#### Sources that can store wrong or missing rows

In each of these cases a proved node stores wrong rows, or leaves rows out, without a message. All were run on 0.12.1 and are still open in 0.12.2. The list isn't complete: after rarer events, [\#5731](https://github.com/AlexanderNenninger/sverify/issues/5731), [\#5735](https://github.com/AlexanderNenninger/sverify/issues/5735), [\#5748](https://github.com/AlexanderNenninger/sverify/issues/5748), [\#5759](https://github.com/AlexanderNenninger/sverify/issues/5759), [\#5760](https://github.com/AlexanderNenninger/sverify/issues/5760), [\#5761](https://github.com/AlexanderNenninger/sverify/issues/5761) and [\#5768](https://github.com/AlexanderNenninger/sverify/issues/5768) also gave wrong or missing rows, a wrong table for a callback or a false promise.

- A new file whose column was renamed, in a directory that [from_files](reference/io.from_files.html#sverify.io.from_files) reads: its rows are stored with NULL in the old column, and the new column is dropped. Declaring `schema=` doesn't help, and `refresh(audit=True)` passes although the rows are wrong. No way round is known ([\#5746](https://github.com/AlexanderNenninger/sverify/issues/5746)).
- `float64` data in a column that the source first read as `float32`: the values are rounded to `float32`, so 0.1 is stored as 0.10000000149011612. `refresh(audit=True)` passes although the rows are wrong. For [from_frame](reference/io.from_frame.html#sverify.io.from_frame), starting the job again stores the right values. For [from_files](reference/io.from_files.html#sverify.io.from_files) no way round is known ([\#5747](https://github.com/AlexanderNenninger/sverify/issues/5747)).
- A source's [where](reference/sql.Dialect.html#sverify.sql.Dialect.where) that reads the clock, such as `ts <= now()`: a row that is due later never arrives, also after a restart. `refresh(audit=True)` after a restart raises AuditError. No way round has been tested ([\#5740](https://github.com/AlexanderNenninger/sverify/issues/5740)).
- An [IcebergSink](reference/io.IcebergSink.html#sverify.io.IcebergSink) stores an empty list for a `NULL` list of structs, and an empty map for a `NULL` map with struct values, and an [IcebergSource](reference/io.IcebergSource.html#sverify.io.IcebergSource) reads them so. A [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink) stores them right ([\#5794](https://github.com/AlexanderNenninger/sverify/issues/5794)).
- An Iceberg column that is dropped and added again under its name: the sink keeps the old column's values where the table has NULL, also after a restart. `refresh(audit=True)` after a restart raises AuditError. No way round is known ([\#5732](https://github.com/AlexanderNenninger/sverify/issues/5732)).
- A NaN in the `cursor_on` column of [from_query](reference/io.from_query.html#sverify.io.from_query), if the query's engine sorts NaN above every number, as DuckDB does: the row is stored again at each read, and once a read returns only NaN, later rows are lost. No way round is known ([\#5754](https://github.com/AlexanderNenninger/sverify/issues/5754)).
- A Delta source table that is dropped and created again at the version it had, while another source of the node breaks a condition in the same refresh: once the condition holds again, the node keeps the old table's rows. Starting the job again repairs the sink, and so does the next append to the new table ([\#5798](https://github.com/AlexanderNenninger/sverify/issues/5798)).
- A timestamp column named `__hi`, in the table or by a rename in the query, in a distinct count per hour: an insert deletes the hour's row. On DuckDB, a column named `__sverify_pos` in a sink: a delete removes another row. Avoid column names that start with two underscores ([\#5807](https://github.com/AlexanderNenninger/sverify/issues/5807), [\#5801](https://github.com/AlexanderNenninger/sverify/issues/5801)).
- On DuckDB, a Delta source table partitioned by a column named `FILE` or `File`: the data file's path is stored in its place, from the first refresh on. Run such a node on Polars, which is right. A column named `file` is right on DuckDB, unless the table uses column mapping, and stops on Polars ([\#5801](https://github.com/AlexanderNenninger/sverify/issues/5801), [\#5742](https://github.com/AlexanderNenninger/sverify/issues/5742)).


#### Nodes that share a source which drops old rows

If a job stores several nodes over one [from_query](reference/io.from_query.html#sverify.io.from_query) source that stops returning old rows, a restart that finds new rows computes every node after the first again, from what the source returns now. The rows it no longer returns are lost from those tables, and only the refresh report says so (`rebuilt from what … returns now`). `sv.group` doesn't prevent it. Give each node a source object of its own: `from_query(…)` once per node ([\#5412](https://github.com/AlexanderNenninger/sverify/issues/5412), [\#5605](https://github.com/AlexanderNenninger/sverify/issues/5605)). Over [from_files](reference/io.from_files.html#sverify.io.from_files), a restart after a file was removed does the same to every node, also with a source of its own: keep the files that were read. 0.11.0, 0.12.0 and 0.12.1 have the same limit, and 0.11.0's report doesn't say that rows are gone.


#### Tuples from your own source can land in the wrong column

If your own versioned source (the [VersionedSource](reference/io.VersionedSource.html#sverify.io.VersionedSource) protocol) changes the order of its columns and passes new rows as tuples to [SourceBatch.from_changes](reference/io.SourceBatch.html#sverify.io.SourceBatch.from_changes), values can land in the wrong column ([\#5712](https://github.com/AlexanderNenninger/sverify/issues/5712)). Where the types match, nothing fails.

Pass the rows as an Arrow table, whose columns are matched by name, or keep the tuples in the order of the first version. To repair the node's table, start the job again with a new sink, and keep the old table until you have compared the two.


#### [StaticSource.apply](reference/io.StaticSource.html#sverify.io.StaticSource.apply) can delete another `float32` row

[StaticSource.apply](reference/io.StaticSource.html#sverify.io.StaticSource.apply) rounds a delete to `float32` where the column has that type. A value that `float32` can't hold can then delete a neighbouring row: a delete of 16777217.0 removes the row 16777216.0 ([\#5713](https://github.com/AlexanderNenninger/sverify/issues/5713)). It should raise `no such row`.

Leave out such values, or declare the column `float64`. To repair the source, insert the lost row again with `apply(Changes(inserts=…))`; the node's table then has it too.


#### `refresh(audit=True)` can raise on a right table, with doubles beside a `min` or `max`

On 0.12.1, `refresh(audit=True)` after a restart can raise [AuditError](reference/errors.AuditError.html#sverify.errors.AuditError) on a table that is right, if the node computes a sum or a mean of doubles beside a `min` or a `max` ([\#5564](https://github.com/AlexanderNenninger/sverify/issues/5564)). The message says that the table was changed outside sverify, or that sverify is wrong. No row is changed, and a refresh without `audit=True` goes on. A sum, a mean or a `min` alone passed. It happened in each of four audits on DuckDB and on Polars. The fix is on main and not in 0.12.2; we haven't run 0.12.2 itself, so it probably raises too. Wherever this section says that `refresh(audit=True)` raises after a restart, the false alarm is possible if the node has such columns. Counting the sink's rows per group key finds a group that is in the sink twice. It doesn't find missing rows or wrong values: for those, write the node to a new sink, and keep the old table until you have compared the two.


#### Two threads that change one [StaticSource](reference/io.StaticSource.html#sverify.io.StaticSource) can lose a change

If two threads call [apply](reference/engines.Store.html#sverify.engines.Store.apply) on the same [StaticSource](reference/io.StaticSource.html#sverify.io.StaticSource) at the same time, one of the changes can be missing from the source although the node's table has it ([\#5716](https://github.com/AlexanderNenninger/sverify/issues/5716)).

Hold one lock around each [apply](reference/engines.Store.html#sverify.engines.Store.apply). To repair it, insert the missing row again, and then write a new node over the same source to the same sink. Without the new node, the row is in the table twice.

The upgrading page lists what to change: https://alexandernenninger.github.io/sverify/semantics/upgrading.html


# sverify 0.12.1

*2026-12-25* · [GitHub](https://github.com/AlexanderNenninger/sverify/releases/tag/v0.12.1)

0.12.1 fixes wrong results, slow checks and Delta tables that 0.12.0 could leave unreadable, and changes nothing else. Its plugin interface ([PLUGIN_API](reference/engines.PLUGIN_API.html#sverify.engines.PLUGIN_API) 19) and its checker protocol are those of 0.12.0, so an engine plugin of your own, built for 0.12.0, keeps working. The packages of sverify itself (`sverify-duckdb`, `sverify-polars`, `sverify-spark`, `sverify-dbt`) pin the exact sverify version: upgrade them together. The cases below are refused or give the right value; the upgrading page says what to change.

On Polars, 0.12.1 can still return wrong values without an error, for arithmetic on integer columns that a cast widens, and in Ibis also without a cast, since Ibis widens integer arithmetic by itself ([\#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). On DuckDB and Spark the same queries stop with an error. The first of the Known issues below says which queries and gives the way around; 0.12.2 will fix it.


### Two `FLOAT` columns cast to `DOUBLE` were added in single precision on DuckDB

On DuckDB, a proved plan computed `f::DOUBLE + g::DOUBLE` of two `float32` columns in single precision, since 0.10.0: the SQL that sverify wrote had lost the casts, so DuckDB added two `FLOAT`s ([\#5538](https://github.com/AlexanderNenninger/sverify/issues/5538)). Values differed from the eighth digit on, and a filter on the sum could return another row: with `f = 0.1` and `g = 0.7`, `f::DOUBLE + g::DOUBLE > 0.8` kept the row, where DuckDB's own result does not. It concerns `+`, `-`, `*` and `/` of two such columns, or of one with itself, also inside `CASE`, `coalesce`, a filter, a window, `sum`, `avg` and `max`, and in Ibis's `.cast("float64")`. A cast column beside a double, an integer column or a constant was right. Spark and Polars computed these right; the SQL for Spark now carries the cast too, with the same values. The SQL keeps the cast now, except around [greatest](reference/sql.Dialect.html#sverify.sql.Dialect.greatest), [least](reference/sql.Dialect.html#sverify.sql.Dialect.least), `any_value` and `arg_max` ([\#5572](https://github.com/AlexanderNenninger/sverify/issues/5572), a known issue below). A plan's digest does not change, so a stored table resumes, and rows it already holds keep their old values until the node's next refresh that brings a change. In our tests that refresh corrected the stored rows, for a sum, a filter and a maximum of a product on DuckDB; a node that is updated only by its changes was not tested. To be sure, write the node to a new sink and compare it with the old table, which you keep, since the source may no longer have every row.


### A node whose query gains a timestamp column broke its Delta table

On 0.12.0, a refresh of a node whose changed query gives a table its first column of type `TIMESTAMP` (without a time zone), its first one in nanoseconds, or its first map that holds such a timestamp, or turns a text column into one, stopped with a `DeltaError` ("Table contains TIMESTAMP_NTZ columns but does not have the required 'timestampNtz' feature"), and the table could not be opened afterwards: not by sverify, not with the old query, not by `deltalake` ([\#5503](https://github.com/AlexanderNenninger/sverify/issues/5503)). 0.11.0 wrote the same change correctly. It concerns a node on a local Delta table that was created without such a column, where the engine writes the files itself. No data is lost: the files stay, and the versions before the bad commit open with `DeltaTable(path, version=n)`. A timestamp column added to a table that has one already, text turned into a date, and an integer into text were not affected. 0.12.1 writes the table right. It doesn't repair a table that 0.12.0 broke: a refresh with 0.12.1 stops, and its error names the repair, which the upgrading page lists. After a table feature added by hand with `add_feature`, a node of 0.12.0 forgot its record and could lose stored rows over a source that has purged rows; 0.12.1 keeps the record ([\#5513](https://github.com/AlexanderNenninger/sverify/issues/5513)). If you stay on 0.12.0, write a node that gains such a column to a new table.


### A refresh no longer breaks a Delta table with column mapping

0.12.0 can leave a local Delta table that nothing can open, neither sverify nor deltalake, if another tool has switched on column mapping for it ([\#5526](https://github.com/AlexanderNenninger/sverify/issues/5526)). It happens when a refresh replaces the table's rows: after a change of the node's query, also one that keeps the columns, and with an unchanged query if sverify doesn't know the operation that switched the mapping on. The refresh now stops with a `DeltaError` and leaves the table as it was, as 0.11.0 did. The cases were tested with mappings made by hand, not by Databricks or Spark.

- If the refresh is refused, write the node to a new table. Deltalake can't replace the rows of a table with column mapping.
- If 0.12.0 already broke a table, no rows are lost. Stop everything that writes it, and move the last file of its `_delta_log` folder away. The table opens again.


### SQL that the lift read wrong

The SQL lift now has a list of the clauses and options it reads for each kind of SQL expression, and refuses a query with any other. 0.12.0 ignored an option that nothing looked at, and the query could be proved without it ([\#5376](https://github.com/AlexanderNenninger/sverify/issues/5376), [\#5377](https://github.com/AlexanderNenninger/sverify/issues/5377)). Queries that may now be refused, or read differently, and what to do:

- A `PIVOT` or `UNPIVOT` directly on a `VALUES` was dropped: `SELECT count(*) AS n FROM (VALUES (1, 2), (1, 3)) v(a, b) UNPIVOT (x FOR k IN (a, b))` gave 2 where DuckDB gives 4. It is refused. For an `UNPIVOT`, put the `VALUES` in a CTE and label the columns, `UNPIVOT (x FOR k IN (a AS 'a', b AS 'b'))`.
- A cast to an `ENUM` written in the query was read as text, so `max`, `ORDER BY` and a comparison used the alphabet's order, and a text outside the values didn't raise. It is refused. A table's own `ENUM` column is still read as text, see Known issues.
- A `ROLLUP`, `CUBE` or `GROUPING SETS` that names one column in two ways, such as `ROLLUP (b, t.b)` or `GROUPING SETS ((b), (t.b))`, is refused: DuckDB counts two grouping columns there, and 0.12.0 read one and proved the plan ([\#5338](https://github.com/AlexanderNenninger/sverify/issues/5338)). An expression counts too, also where the two spellings differ only in quotes, as in `ROLLUP (coalesce(s, 'k'), coalesce("s", 'k'))`. Write the column in one way, under one name. This also refuses forms where the rows agreed, such as `ROLLUP (1, b)`, or `ROLLUP (k, b)` with `k` another name of `b` and `b` not selected itself.
- A column in parentheses beside the same column in another grouping set, as in `GROUPING SETS (((a), b), (a))`, counted as a second key, so a proved plan had NULL where DuckDB has the value. Parentheses around a key no longer matter, and `ROLLUP ((a), b)`, refused before, is read ([\#5351](https://github.com/AlexanderNenninger/sverify/issues/5351)).
- A column written with quotes in one place and without in another, as in `GROUPING SETS ((a, b), ("a"))`, counted as two columns, with the same wrong NULL. It is one column now, and a plain `GROUP BY "a"` beside `SELECT a`, refused before, is read ([\#5382](https://github.com/AlexanderNenninger/sverify/issues/5382)).
- A name in a star's `EXCLUDE`, `EXCEPT` or `REPLACE` that is no column of the star was ignored: `SELECT * EXCLUDE (sssn) FROM t` was proved and kept the column `ssn`. It is refused with the closest column's name, also a name that a list gives twice ([\#5408](https://github.com/AlexanderNenninger/sverify/issues/5408)).
- A `PIVOT`, `SUMMARIZE` or `DESCRIBE` in `FROM` is refused with a message, not an `AssertionError` ([\#5362](https://github.com/AlexanderNenninger/sverify/issues/5362)). A few calls that DuckDB rejects, such as `ceil(x, 1)` or `string_agg(s, ',', 'z')`, are refused too.

All of these were confirmed on 0.11.0 and 0.12.0.

Over 50,746 test queries, 160 that 0.12.0 read are refused now. The engine rejects 129 of them itself. For 20 of the others 0.12.0 gave wrong rows or no run, and for 11 it gave the right rows by chance, in the forms above. Two more forms that 0.12.0 read are refused: one grouping column written in two ways inside several `GROUPING SETS`, and on Spark a `rank(sum(a)) OVER (…)`, whose sum can overflow there; Spark's `rank` ignores its argument, so write `rank()`. `* RENAME (zz AS y)` stays read, as in 0.12.0.

`sverify.sql_lift` has one new public name, `ignore_argument(node, argument)`, for a dialect's lift to let an argument that its engine ignores pass the guard. `sverify-spark` uses it for the argument of `rank`.


### Column types of a query that keeps no row

Where a precondition or a constant rules every row out, such as `SELECT s FROM t WHERE FALSE`, the run returned each column as BIGINT, whatever its type, on DuckDB, Polars and Spark, and `coalesce(s, i::VARCHAR)` over such a filter was proved and stopped with a `BinderException` ([\#5339](https://github.com/AlexanderNenninger/sverify/issues/5339)). The columns keep their types now. No value was wrong, since the result has no rows, but a table created from it had the wrong column types.


### Checking a plan over a wide table takes less time

0.12.0 took longer than 0.11.0 to check some plans over wide named tables, with the same results ([\#5420](https://github.com/AlexanderNenninger/sverify/issues/5420), [\#5421](https://github.com/AlexanderNenninger/sverify/issues/5421)). The checker built a table's knowledge again at each read of it, and described a node's input again for each column or measure. It does each once now. Whole [verify](reference/verify.html#sverify.verify) calls over 100 columns of mixed types, one process each, no cache, on a 12-core Linux machine with other jobs running; seconds, the fastest run of several:

| Query                                           | 0.11.0 | 0.12.0 | 0.12.1 |
|-------------------------------------------------|--------|--------|--------|
| `describe()` of integer columns                 | 3.85   | 74.91  | 3.12   |
| `GROUP BY` with `SUM` and `AVG` of every number | 7.75   | 18.52  | 2.07   |
| arithmetic on every number                      | 9.23   | 13.95  | 8.60   |
| a cast or `* 2` of every column                 | 2.76   | 4.82   | 2.62   |
| arithmetic on 10 columns, the rest as they are  | 1.46   | 2.13   | 1.54   |
| `row_number` and a filter on it                 | 0.73   | 1.20   | 0.68   |

Eleven other queries (a filter, a join, `UNION ALL`, renames, `not_null` of each column) take 0.6 to 1.3 seconds in every version, within 5 % of 0.12.0. The verdicts are the same in the three versions.


### A proved join no longer raises on rows it drops

- On DuckDB, a condition in a join's `ON` over the key equality is copied to the other table, so a condition such as `t.i = u.k AND t.i + t.i = 2` could overflow on a row of `u` that meets no row of `t`, although the plan was proved ([\#5464](https://github.com/AlexanderNenninger/sverify/issues/5464)). sverify now writes such a condition in a form that DuckDB leaves in place. The proof holds for the SQL sverify writes; your own SQL, run on DuckDB directly, can still raise.
- On Spark, a copied filter on a join key could stop a proved plan with an arithmetic overflow, as in `t JOIN u ON t.i = u.k WHERE t.i + t.i > 1` ([\#5151](https://github.com/AlexanderNenninger/sverify/issues/5151)). sverify's own Spark session now leaves out the rule that does this. A session of your own, passed or already running in the process, runs as before, with one [EngineSettingsWarning](reference/errors.EngineSettingsWarning.html#sverify.errors.EngineSettingsWarning): add the rule to its list to be safe from the overflow. From 0.13 sverify refuses a session without it.


### Semi and anti joins run as hash joins on Spark and DuckDB

The SQL written for `EXISTS`, `IN`, and semi and anti joins hid the equality of its keys from the engine, which then compared every pair of rows. TPC-H's q21 at scale 1 took over a minute on DuckDB and now takes 0.4 seconds ([\#5244](https://github.com/AlexanderNenninger/sverify/issues/5244)). The rows are the same.


### The same SQL text in every process

[to_sql](reference/sql.to_sql.html#sverify.sql.to_sql) of a plan with a window numbered the window's columns (`w0`, `w1`, …) in an order that depended on Python's hash seed, so the same plan gave another text, with the same meaning, in another process ([\#5460](https://github.com/AlexanderNenninger/sverify/issues/5460)). It matters where a text is kept or compared: generated SQL in a repository, a cache by query text, a golden test. The text is the same in every process now.


### Known issues

- Arithmetic on integer columns narrower than `BIGINT`, widened with a cast (in Ibis, also by Ibis itself) and then added, subtracted, multiplied or negated, is held to the narrow type in some queries ([\#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). On Polars, sverify then returns wrong results without a message; on DuckDB and Spark it stops with an error. The plan is proved. Both of these must hold. First, the query adds, subtracts, multiplies or negates integer columns narrower than `BIGINT`. In SQL, a cast widens at least one of the columns; one such column is enough, and Ibis's `.cast("int64")` counts. In Ibis no cast is needed, since it widens by itself: `(t.a + t.a).max()` or `(t.qty * t.price).sum()` over `int32` columns meets it, and Polars returned 14 where 4,000,000,000 is right. Second, it has anywhere an aggregate, a `GROUP BY`, a window function, `QUALIFY`, `DISTINCT`, `UNION`, `INTERSECT`, `EXCEPT`, `NOT IN` or a scalar subquery with an aggregate. The wrong or stopped result is one that passes the range of the columns' own type: 2147483647 for `INTEGER`, 32767 for `SMALLINT`, 127 for `TINYINT`. Where none does, the results are right. A plain `SELECT`, `WHERE`, `ORDER BY`, `LIMIT`, `CASE`, `JOIN`, `UNION ALL`, `IN`, `EXISTS`, or arithmetic with a constant alone are not affected, and neither is a column stored as `BIGINT`. Example: `SELECT max(a::BIGINT + b::BIGINT) AS q FROM t` over `INTEGER` columns, on the rows (2000000000, 2000000000) and (7, 3), gives 10 on Polars, not 4000000000. A table made from such a query keeps its values after the fix, since the plan's digest stays: write the way around into the query first, or wait for 0.12.2, and then write the node to a new sink and keep the old table until you have compared them: a new sink written by the same query gets the same wrong values. 0.10.0, 0.11.0 and 0.12.0 behave the same; 0.12.2 will fix it.

  - Take one of the two columns through a decimal: `sum(qty::DECIMAL(18,0)::BIGINT * price::BIGINT)`, or in Ibis `t.qty.cast("decimal(18,0)").cast("int64") * t.price.cast("int64")`. One column only: with both, DuckDB overflows at 18 digits on `*`. This was right in 200 of 200 runs, on DuckDB and Polars with 0.11.0 and 0.12.0 and on Spark with 0.12.0, and the query stays proved. Moving the sum or the casts into a CTE, or Ibis's `mutate` first, does not help.
  - To find out whether a table is affected, count the rows past the narrow range in DuckDB itself, not through sverify, whose count is wrong in the same way: `SELECT count(*) FROM t WHERE qty::BIGINT * price::BIGINT NOT BETWEEN -2147483648 AND 2147483647`. Zero means this expression was right for `INTEGER` columns. Use -32768 and 32767 for `SMALLINT`, and -128 and 127 for `TINYINT`.
  - A division is left: `max(a::BIGINT // b::BIGINT)` over `INTEGER` columns gives 2 without a message on Polars for `-2147483648 // -1`, where DuckDB gives 2147483648 and sverify on DuckDB stops ([\#5552](https://github.com/AlexanderNenninger/sverify/issues/5552)).

- On DuckDB, arithmetic between two [greatest](reference/sql.Dialect.html#sverify.sql.Dialect.greatest), [least](reference/sql.Dialect.html#sverify.sql.Dialect.least), `any_value` or `arg_max` of `float32` columns, each cast to `DOUBLE`, is still computed in single precision, and the plan is proved: a filter on it can keep other rows than DuckDB. `max`, `lag`, `CASE`, `coalesce`, a CTE and a join are right. Cast the columns themselves, inside the call: `greatest(f::DOUBLE, g::DOUBLE)`, `any_value(f::DOUBLE)` and `arg_max(f::DOUBLE, d)` are right, where a cast outside them is wrong. 0.12.0 behaves the same ([\#5572](https://github.com/AlexanderNenninger/sverify/issues/5572)).

- In SQL, a `CASE … THEN NULL ELSE`, an `if` or a `coalesce(NULL, …)` of a constant, and for a text also a `nullif`, can return the constant as a number, and the plan is proved, where the same select list has a scalar subquery or an `IN (SELECT …)`: `SELECT CASE WHEN a = 1 THEN NULL ELSE '007' END AS c, (SELECT max(a) FROM u) AS k FROM t` gives 7 on DuckDB and Spark. `TRUE` becomes 1 on DuckDB, which stores a `BIGINT` column holding 1, and stops on Spark; a date stops the run on both. Polars refuses it. A text column in place of the constant, a `CASE` without `ELSE` and [greatest](reference/sql.Dialect.html#sverify.sql.Dialect.greatest) are right. A `NULL` alone beside a subquery comes back as BIGINT, whatever its type. Put the subquery in an inner query, `SELECT CASE WHEN a = 1 THEN NULL ELSE '007' END AS c, k FROM (SELECT *, (SELECT max(a) FROM u) AS k FROM t) q`, or, for a text only, append `|| ''` after the whole expression. A `CAST(… AS VARCHAR)` around the constant or the `NULL` doesn't help. A node with such a query has stored the number, and goes on storing it without a message: change the query first, then write the node to a new sink and keep the old table until you have compared them. 0.11.0 and 0.12.0 behave the same, and 0.12.2 will fix it ([\#5504](https://github.com/AlexanderNenninger/sverify/issues/5504)).

  - In Ibis, no subquery is needed: an `ifelse` or [cases](reference/testing.cases.html#sverify.testing.cases) whose first result is an untyped NULL (`None` or `ibis.null()`) and whose only other result is a constant text, such as `ibis.ifelse(t.b, None, "007")`, returns 7 on DuckDB and Spark, and the plan is proved; `True` becomes 1 on DuckDB. Give the NULL its type: `ibis.ifelse(t.b, ibis.null("string"), "007")`, or `ibis.null("boolean")` for `True`. A table that already stores the number keeps it: change the query first, then write the node to a new sink and keep the old table until you have compared them. In SQL, `EXISTS (SELECT …)` in the select list has the same effect as `IN`.

- [verify](reference/verify.html#sverify.verify) raises a [ConditionError](reference/errors.ConditionError.html#sverify.errors.ConditionError) on a query that has the largest `BIGINT` as a constant, such as `SELECT 9223372036854775807 + (9223372036854775807 - i) AS c FROM t` ([\#5258](https://github.com/AlexanderNenninger/sverify/issues/5258)): the condition it infers is outside `BIGINT` and can't be read back, so there is nothing for you to fix. No wrong result and no false proof. 0.11.0 does the same.

- On Spark, a proved query with a `UNION ALL`, a constant column and an `ORDER BY` can fail with the same internal Spark error as the `FULL JOIN` case of 0.12.0 (`PLAN_VALIDATION_FAILED_RULE_IN_BATCH`), and nothing is written. Set `spark.sql.lightweightPlanChangeValidation` to `false` on the Spark session to run it ([\#5296](https://github.com/AlexanderNenninger/sverify/issues/5296)).

The known issues of 0.12.0 remain, except those fixed above ([\#5464](https://github.com/AlexanderNenninger/sverify/issues/5464), [\#5376](https://github.com/AlexanderNenninger/sverify/issues/5376), [\#5338](https://github.com/AlexanderNenninger/sverify/issues/5338), [\#5351](https://github.com/AlexanderNenninger/sverify/issues/5351), [\#5382](https://github.com/AlexanderNenninger/sverify/issues/5382), [\#5408](https://github.com/AlexanderNenninger/sverify/issues/5408), [\#5339](https://github.com/AlexanderNenninger/sverify/issues/5339), [\#5420](https://github.com/AlexanderNenninger/sverify/issues/5420) and [\#5421](https://github.com/AlexanderNenninger/sverify/issues/5421)), and [\#5151](https://github.com/AlexanderNenninger/sverify/issues/5151), which is fixed on sverify's own Spark session only. These are added or still open:

- A table's own `ENUM` column, and a column declared as `ENUM` in `tables=`, is read as text: `min`, `max`, `ORDER BY` and a comparison of two enums use the alphabetical order, and a text outside the values doesn't raise ([\#5377](https://github.com/AlexanderNenninger/sverify/issues/5377)). Rank the text instead, as the 0.12.0 entry says. 0.11.0 and 0.12.0 behave the same.
- A comparison of a `float32` column with a constant like 0.1 in an Ibis expression gives other rows than Ibis on DuckDB, and the plan is proved: Ibis writes the constant as a bare `0.1`, which DuckDB reads as a DECIMAL and compares as FLOAT, and sverify compares at double, where 0.1 as a float32 is a little above 0.1. `t.f <= 0.1`, `t.f == 0.1` and `t.f.isin([0.1])` are true for the float32 value 0.1 in Ibis on DuckDB and false in sverify; `between(0.1, 0.3)` differs at 0.3. Two ways around give different answers: `ibis.literal(0.1, "float32")` gives Ibis's rows (true at 0.1), and `.cast("float64")` on the column gives sverify's, which Ibis then agrees with (false) ([\#5483](https://github.com/AlexanderNenninger/sverify/issues/5483)). A SQL query follows DuckDB there.
- On Spark, a run by the engine's name, `report.run(con, "spark")`, sets all of `SPARK_CONF` and `LOCAL_CONF` on a session that the process already has, among them the time zone (UTC), the shuffle partitions (2), `spark.sql.timestampType` (`TIMESTAMP_NTZ`) and `spark.sql.caseSensitive` (true). The one setting it leaves alone is the list of excluded optimizer rules. sverify's results are right, but your own later queries on that session can show other timestamps, or fail where they write a column's name in another case. Run sverify in a process without a session, or pass a session of your own that has the settings sverify asks for: `report.run(con, my_session)` changes nothing on it ([\#5494](https://github.com/AlexanderNenninger/sverify/issues/5494)). 0.12.0 does the same; 0.13 fixes it.
- In SQL, `CAST(floor(x) AS INTEGER)`, also with `round` or `ceil` and to `SMALLINT` or `TINYINT`, is proved without a check that the value fits the type, where the value is known to fit a BIGINT, such as after a filter on `x`; a plain double column is refused already ([\#5501](https://github.com/AlexanderNenninger/sverify/issues/5501)). Where it doesn't fit, DuckDB stops, while sverify's run returns rows or ends with an Arrow error. Values that fit are right. Cast to `BIGINT`, or filter to the type's range first. 0.12.0 behaves the same; 0.13 refuses such a cast where the range isn't known.
- A map that holds a timestamp without a time zone, in a new Delta table with `deltalake` 1.6.6: creating the table fails and leaves one that can't be opened. `sverify[delta]` allows 1.6.6. Delete that table's folder, which holds no rows yet, and upgrade `deltalake` to 1.7.0, unless you read tables with a deletion vector on some files only (the entry on [\#5528](https://github.com/AlexanderNenninger/sverify/issues/5528) below, which needs 1.6.6). 0.11.0 behaves the same.
- A timestamp in nanoseconds in a Delta table, on DuckDB and Polars ([\#5512](https://github.com/AlexanderNenninger/sverify/issues/5512)): added to an existing table, it is stored in microseconds, and the last three digits are cut without a message. In a new table it is stored in full, but the next refresh can't read it. Cast to microseconds on purpose, before sverify reads the data: sverify refuses a cast in the query, in SQL and in Ibis, so cast the source's data, for example `table.cast(...)` to `pa.timestamp("us")` in Arrow, which raises if a value has finer digits. Spark refuses nanoseconds. 0.11.0 behaves the same; 0.13 fixes it.
- With `deltalake` 1.7.0, sverify can't read a Delta table in which a file with a deletion vector is listed before one without, the usual state after a `DELETE` on one of several files, or a `MERGE`, with deletion vectors on Databricks or Spark ([\#5528](https://github.com/AlexanderNenninger/sverify/issues/5528)). [DeltaSource.snapshot()](reference/io.DeltaSource.html#sverify.io.DeltaSource.snapshot) and any node over the table stop with `TypeError: Invalid argument error: Column 'deletion_vector.storageType' is declared as non-nullable but contains null values`. No wrong rows. It is a bug of `deltalake` 1.7.0, which a fresh `pip install 'sverify[delta]'` takes; `pip install 'deltalake==1.6.6'` works, but then the map of timestamps entry above, which advises 1.7.0, applies to a new table with such a map: use 1.6.6 only where you read such tables, and 1.7.0 where you create tables with a map of timestamps. A sink that replaces such a table isn't affected. 0.11.0 behaves the same.
- If any other tool commits to a stored node's Delta table, the node starts over at its next refresh in a new process. Rows that its source no longer has are then gone from the table, without an error ([\#5516](https://github.com/AlexanderNenninger/sverify/issues/5516)). That includes commits that change no rows, such as a table description or a column comment. Table properties, table features, `OPTIMIZE` and `VACUUM` are safe (table features from 0.12.1 on), and so is a constraint that the node's query guarantees; otherwise the next refresh stops with an error. Don't write to such a table with other tools. Set descriptions and comments while the source still has every row, and refresh the node before it drops any. If rows are already gone, the table's version before that refresh still has them until a vacuum removes its files. 0.10.0, 0.11.0 and 0.12.0 do the same.
- On DuckDB, a join written with commas can take very long: `FROM t, u WHERE t.a = u.a AND t.b = u.b` compares every pair of rows as soon as the `WHERE` has more than one term ([\#5519](https://github.com/AlexanderNenninger/sverify/issues/5519)). Three tables of 4,000 rows took two minutes, and 0.006 seconds with `JOIN`. The rows are right. Write `t JOIN u ON t.a = u.a AND t.b = u.b`, and filters in the `WHERE`. 0.11.0 behaves the same with two tables.
- Every other known issue of 0.12.0, among them [\#5356](https://github.com/AlexanderNenninger/sverify/issues/5356), [\#5368](https://github.com/AlexanderNenninger/sverify/issues/5368), [\#5369](https://github.com/AlexanderNenninger/sverify/issues/5369), [\#4315](https://github.com/AlexanderNenninger/sverify/issues/4315), [\#5249](https://github.com/AlexanderNenninger/sverify/issues/5249), [\#5250](https://github.com/AlexanderNenninger/sverify/issues/5250), [\#5262](https://github.com/AlexanderNenninger/sverify/issues/5262), [\#5295](https://github.com/AlexanderNenninger/sverify/issues/5295), [\#5352](https://github.com/AlexanderNenninger/sverify/issues/5352), [\#5230](https://github.com/AlexanderNenninger/sverify/issues/5230), [\#5296](https://github.com/AlexanderNenninger/sverify/issues/5296) and [\#5309](https://github.com/AlexanderNenninger/sverify/issues/5309), is unchanged. The upgrading page lists what to change: https://alexandernenninger.github.io/sverify/semantics/upgrading.html


# sverify 0.12.0

*2026-12-24* · [GitHub](https://github.com/AlexanderNenninger/sverify/releases/tag/v0.12.0)

0.11.0 can return wrong values and rows under a proved verdict, and 0.12.0 fixes the cases we know of, except those under Known issues. Most fixes now raise or refuse where the old release answered; the others return the right value. The upgrading page lists every case. The main groups are these.


### Clauses of a SQL query that were ignored

0.11.0 dropped some clauses of a SQL query when it read it, so a proved query could return other rows than the SQL it came from. 0.12.0 reads each of them as the engine does, or refuses the query with an [UnsupportedError](reference/errors.UnsupportedError.html#sverify.errors.UnsupportedError) that names the clause. Rows that a plan with one of these returned or stored under 0.11.0 can be wrong. Run the plan again with 0.12.0 and compare. Where 0.12.0 refuses the query now, rewrite it first. Otherwise, the first refresh with 0.12.0 computes the stored node again and replaces its table. It stops with a `ValueError` and writes nothing for a node with an [arrives_within](reference/arrives_within.html#sverify.arrives_within) on a [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink), and for one over [from_query](reference/io.from_query.html#sverify.io.from_query) or [from_files](reference/io.from_files.html#sverify.io.from_files) if a stored row isn't in the new result. Write such a node to a new sink and compare. A node that keeps final time buckets and reads a corrected table keeps the wrong values in those buckets, with only a general warning: write it to a new sink too.

- A `QUALIFY` in a CTE, a derived table, a side of a join, an operand of `UNION ALL` or an `EXISTS`, the usual way to keep the latest row per key, was dropped ([\#5335](https://github.com/AlexanderNenninger/sverify/issues/5335)). With `a = 1, 2, 2, 5, NULL`, `SELECT count(*) AS n FROM (SELECT a FROM t QUALIFY row_number() OVER (ORDER BY a) = 1) x` returned 5 where DuckDB returns 1, and the report said [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved). It is now read. In the outermost `SELECT` it was read right.
- A `LIMIT`, `ORDER BY` or `OFFSET` after a query in parentheses was dropped: `SELECT a FROM ((SELECT a FROM t) LIMIT 1) s` returned every row of `t` ([\#5329](https://github.com/AlexanderNenninger/sverify/issues/5329)). The same held for a statement in an OpenLineage event ([\#5332](https://github.com/AlexanderNenninger/sverify/issues/5332)). Such a clause is now refused; write it inside the parentheses, or, where the query there has a `LIMIT` of its own, select from it: `SELECT * FROM (…) AS q LIMIT 1`. After `TABLE t`, as in `(TABLE t ORDER BY c LIMIT 1)`, it was dropped too, and is now read ([\#5340](https://github.com/AlexanderNenninger/sverify/issues/5340)).
- A join in parentheses that starts with a query was dropped where the parentheses have no alias: `SELECT count(*) AS n FROM ((SELECT a FROM t) y JOIN u z ON y.a = z.a)` counted the rows of `t` ([\#5350](https://github.com/AlexanderNenninger/sverify/issues/5350)). It is now refused; give the parentheses an alias, `(… JOIN …) AS s`.
- After `GROUP BY ALL`, a `UNION` with a query in parentheses was dropped: `SELECT a FROM t GROUP BY ALL UNION (SELECT a FROM u)` returned the first query's rows ([\#5354](https://github.com/AlexanderNenninger/sverify/issues/5354)). It is now refused; put the first query in parentheses too.
- `SELECT *` over a `VALUES` whose alias names fewer columns than it has lost the others: `SELECT * FROM (VALUES (1, 'a'), (2, 'b')) v(x)` returned `x` where DuckDB returns `x` and `col1` ([\#5331](https://github.com/AlexanderNenninger/sverify/issues/5331)). It now returns both.
- `ORDER BY (2)`, a position in parentheses, was read as a constant, which sorts nothing, `ORDER BY +2`, a constant in DuckDB, as the position 2, and `ORDER BY +c`, the table's `c`, as the output column `c` ([\#5336](https://github.com/AlexanderNenninger/sverify/issues/5336)). The first is now read as the position; the other two are refused.
- `ORDER BY c` after `SELECT * REPLACE (0 - c AS c)` sorted by the table's column, where DuckDB sorts by the replaced one ([\#5337](https://github.com/AlexanderNenninger/sverify/issues/5337)). It is now refused, also after `RENAME`; sort by the column's position, or in a `SELECT` around it.
- In Spark SQL, `count(* EXCEPT (b))`, `count(DISTINCT *)` and `count(*, a)` were read as `count(*)`, which also counts the rows Spark leaves out for a NULL or as duplicates ([\#5329](https://github.com/AlexanderNenninger/sverify/issues/5329)). All three are now refused. For the first and the last, write `count(CASE WHEN a IS NOT NULL AND … THEN 1 END)` with the columns named; for `count(DISTINCT *)`, count the rows of a CTE `SELECT DISTINCT a, … FROM t WHERE a IS NOT NULL AND …`.
- An ODCS rule that counts groups of a sample, an `UNPIVOT` or a renamed column was read as `sv.rows_per`, a statement about other rows ([\#5333](https://github.com/AlexanderNenninger/sverify/issues/5333)). It is now listed under `unread`.

All of these were confirmed on 0.11.0. Some words that DuckDB rejects, and the lift read past, are refused too: `GROUP BY DISTINCT`, `GROUP BY … WITH ROLLUP`, `CUBE` or `TOTALS`, `LIMIT n BY` and `ORDER BY … WITH FILL`.


### Decisions on a rounded double

An engine adds doubles in an order of its own, so a `SUM`, an `AVG` or a statistic of doubles comes out rounded differently from run to run. 0.11.0 treated such a value as exact wherever a plan reads it again, and a proved plan could return a wrong value or drop a group. 0.12.0 refuses these plans, and a plan that ran before may now raise [RouteError](reference/errors.RouteError.html#sverify.errors.RouteError). The shapes, each with an example:

- An aggregate that orders by the value or counts its distinct values: `first(x ORDER BY total)`, `COUNT(DISTINCT total)` ([\#5200](https://github.com/AlexanderNenninger/sverify/issues/5200)). The most frequent value (`MODE`) and a remainder of it, `total % 1.0`, are refused too ([\#5202](https://github.com/AlexanderNenninger/sverify/issues/5202)).
- A `HAVING` on a sum of sums: `HAVING SUM(subtotal) > 100` with `subtotal` a sum of doubles ([\#5214](https://github.com/AlexanderNenninger/sverify/issues/5214)). It is refused also far from the threshold, where 0.11.0 was right, because the check that runs on the data covers only a plain sum ([\#5223](https://github.com/AlexanderNenninger/sverify/issues/5223)).
- A square root, logarithm or arc function of the value, or arithmetic on it close to the largest double, under a proved `IS NOT NULL`: `sqrt(0.1 - avg_x)` ([\#5204](https://github.com/AlexanderNenninger/sverify/issues/5204)).
- A difference computed from the value under a proved sign: `0.1 - avg_x >= 0` ([\#5205](https://github.com/AlexanderNenninger/sverify/issues/5205)).
- With `reproducible=` or a sink's default: a ranking, limit or grouping on the value ([\#5201](https://github.com/AlexanderNenninger/sverify/issues/5201)). The verdict was right, but two runs could return different rows.

To keep such a plan, decide on an exact value: sum decimals or integers, for example `_.amount.cast("decimal(18, 2)").sum()`, or store the aggregate in a node of its own and rank or filter what it stored.

The first four cases are about plans verified under the portable semantics; `semantics="polars"` and `semantics="spark"` count as portable here. A plan verified under `semantics="duckdb"` still runs on DuckDB, since its verdict is about DuckDB's own values, unless the run has `reproducible=` or writes a sink. A postcondition that the rounding can change is not proved under it.


### `corr` of very small or very large spreads

`corr` of values whose spread (largest minus smallest) is tiny or huge returned a wrong number: 0.8998 for 1.0 near 1e-81 and 0.0 for 1.0 near 1e77 on Spark and Polars, -1.0 for -0.78 near 1e-162 on DuckDB, and -1.0 on Spark for values below about 1e-162 ([\#5191](https://github.com/AlexanderNenninger/sverify/issues/5191), [\#5117](https://github.com/AlexanderNenninger/sverify/issues/5117)). It now raises "overflow to infinity" where a spread, or the product of the two, is outside about 3e-145 to 8e140 (for two equal sides, below about 6e-73 or above about 3e70).


### Other wrong values

- A report verified with `semantics="duckdb"` whose plan divides doubles could run on Polars or Spark as an exact transfer. Polars divides by a literal through its reciprocal, which can be off in the last bit: `x / 3.0` at `x = 2.1` returned 0.7 on Polars and 0.7000000000000001 on DuckDB ([\#5114](https://github.com/AlexanderNenninger/sverify/issues/5114)). Such a report is now refused on Polars and Spark; verify it with `semantics="portable"` to run the plan there.
- On Polars, a plan that builds a list from other lists, as `ibis.array([t.a, t.b])` does, joined the inner lists into one, so `.length()` was wrong and a filter on it dropped rows ([\#5126](https://github.com/AlexanderNenninger/sverify/issues/5126)). It now returns the right value.
- A data check on your own Ibis table on DuckDB accepted rows that break a `Decimal` bound with more than three decimals, and the ODCS export published the rounded bound ([\#5146](https://github.com/AlexanderNenninger/sverify/issues/5146)); a bound above about 1.4×10¹⁴ that ends in zeros was exported with an exponent that DuckDB reads as a double ([\#5153](https://github.com/AlexanderNenninger/sverify/issues/5153)). Both now give the right value; publish these contracts again.
- Pipe syntax in SQL (`FROM t |> LIMIT 1 |> WHERE x > 1`) was read with its steps in another order: a filter or an `ORDER BY` after a `LIMIT` ran before it, and `|> AGGREGATE … GROUP BY 1` grouped by the constant 1, so a proved plan could return wrong rows. Sverify now refuses pipe syntax, in dbt models and OpenLineage events too; write each step as a CTE instead ([\#5276](https://github.com/AlexanderNenninger/sverify/issues/5276)).
- On Spark, runs in several threads of one session that each have a table of the same name could read each other's rows, without a message and under a proved verdict ([\#4499](https://github.com/AlexanderNenninger/sverify/issues/4499)). Each run now reads its own. Results that 0.11.0 computed that way may be wrong; compute them again.

All of these were confirmed on 0.11.0.


### Refreshes

A refresh of a node that filters on a `SUM` or `AVG` of doubles, such as `HAVING SUM(amount) > 100`, could store a table without a group that belongs in it, or with one that does not, where a group's sum lies so close to the threshold that the engine's rounding decides: a refresh never made the check that a run makes ([\#5207](https://github.com/AlexanderNenninger/sverify/issues/5207)). It concerns:

- a node of several transforms where a later one filters, sorts or groups by a double an earlier one computes;
- a node with such a filter and a `LIMIT`, a window, a `COUNT(DISTINCT …)`, a `MIN` or a `MAX`, or with the filter in a transform fused under another one;
- without pandas, which `sverify[polars]` does not bring, any node with such a filter, where 0.11.0 also stored plain sums and averages of doubles as the engine rounds them and said nothing.

Two jobs that refreshed one node on the same source versions could leave rows in the sink twice, or raise a `DeltaError` at each refresh of one job until it was restarted ([\#5217](https://github.com/AlexanderNenninger/sverify/issues/5217)).

Refresh each such node once with 0.12.0: it replaces the table with the right rows, except for a node that resumes over final time buckets, which keeps its stored rows, or it raises a [PreconditionError](reference/errors.PreconditionError.html#sverify.errors.PreconditionError) that counts the groups too close to the threshold. Then write the aggregate to a sink of its own and filter in the next node.

If another writer changed the rows of a stored table (an `UPDATE`, a `DELETE`, a `RESTORE`) and the job was then restarted, the final time buckets that only the sink held were lost without a message ([\#4595](https://github.com/AlexanderNenninger/sverify/issues/4595)). The refresh now raises and writes nothing; write the node to a new sink, and keep the old table for those buckets. An `OPTIMIZE` or a changed table property doesn't stop it.

Also fixed: negating a `DECIMAL(37, 37)` on Spark lost its last decimal place ([\#5158](https://github.com/AlexanderNenninger/sverify/issues/5158)).


### Before you upgrade

- Note the version of each sink, and don't run `VACUUM` or expire snapshots until the first refresh with 0.12.0 is checked. The first refresh computes every stored node again, once, and writes its table in full; the old version is what you return to.
- A node with a `SUM` of doubles that is fused into a stored node is now refused, also where the stored node does not use the sum. 0.11.0 ran it. Write the node to a sink of its own ([\#5232](https://github.com/AlexanderNenninger/sverify/issues/5232)).
- The first refresh also stops where a stored node would lose a row that only its sink holds: it raises a `ValueError` and the sink keeps its rows. Write the node to a new sink, or stay on the earlier version ([\#5136](https://github.com/AlexanderNenninger/sverify/issues/5136)). A node that drops its final time buckets ([arrives_within](reference/arrives_within.html#sverify.arrives_within)) on a 0.11 [DeltaSink](reference/io.DeltaSink.html#sverify.io.DeltaSink), or your own sink with `keeps_retired = True`, resumes with them instead, with a warning at each refresh that they are not checked against the fixes since ([\#4303](https://github.com/AlexanderNenninger/sverify/issues/4303)); upgrade first and change your nodes afterwards. A node that stops dropping buckets, or loses its [arrives_within](reference/arrives_within.html#sverify.arrives_within), raises on the refresh that would lose them ([\#5169](https://github.com/AlexanderNenninger/sverify/issues/5169), [\#5176](https://github.com/AlexanderNenninger/sverify/issues/5176)).
- A job that stores several nodes over one [from_query](reference/io.from_query.html#sverify.io.from_query) or [from_files](reference/io.from_files.html#sverify.io.from_files) source, where a node after the first keeps final time buckets ([arrives_within](reference/arrives_within.html#sverify.arrives_within)), and that is started again for each run, can stop after the upgrade although the source has every row, and although it ran under 0.11.0 ([\#5356](https://github.com/AlexanderNenninger/sverify/issues/5356)). The error's advice, to bring back a version or write the node to a new sink, isn't enough on its own: give each node a source object of its own. Over [from_query](reference/io.from_query.html#sverify.io.from_query), also write the node with final time buckets to a new sink, and keep the old one as the record; over [from_files](reference/io.from_files.html#sverify.io.from_files) it goes on with its sink.


### What changes

- A refresh checks the contract of every node it computes, a fused node included; an unproved one raises [UnverifiedRunError](reference/errors.UnverifiedRunError.html#sverify.errors.UnverifiedRunError). A refresh of a node that filters on a `SUM` or `AVG` of doubles runs one more query, 20 to 130 % of the time of the node's own query on 10 million rows on one laptop. An [IcebergSource](reference/io.IcebergSource.html#sverify.io.IcebergSource) of format version 1 is refused.
- `sverify check` refuses options it used to ignore (for a dbt project, `--fix`, `--diff`, `--against-sink`, `--require-proved`, the `.sql` options and a `:<node>`). `--memory-limit` takes a whole number and a unit (`2GB`, not `1.5GB`), and `--dialect=""` is a usage error. Three exit codes change, and `--format json` prints one compact document per line. It runs the `sverify-dbt` its own interpreter imports, and the check action at a release tag installs that release.
- A report's JSON is format 7, and `report.unproved` follows the verdict. [Report.run](reference/Report.run.html#sverify.Report.run) raises [PostconditionError](reference/errors.PostconditionError.html#sverify.errors.PostconditionError) where a postcondition left to the data breaks, and [Report.check_inputs](reference/Report.check_inputs.html#sverify.Report.check_inputs) raises where it passed before. `assert_contract(expected=...)` compares every column, and test helpers compare under the contract's `sv.equivalent(...)`. An imported ODCS contract claims less. `transform.verify` takes `tables={...}` or positions, not names as keywords. [run_sharded](reference/engines.run_sharded.html#sverify.engines.run_sharded) takes no `sharded=`, a tolerance is named, calls refuse arguments they misread, and the route `recheck` and [sverify.engines.run](reference/engines.run.html#sverify.engines.run)'s `keep=` are gone.
- More casts to `FLOAT` are refused, and a bare `DECIMAL` in a Spark schema is `DECIMAL(10, 0)`. A postcondition on the sign of a double computed from a `SUM`, `AVG` or variance, such as `total * 2 >= 0`, now reads `tested` on an engine where 0.11.0 said [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved) ([\#5210](https://github.com/AlexanderNenninger/sverify/issues/5210)); Snowflake's variance and covariance read `tested` as well. DuckDB's `COVAR_SAMP`, `COVAR_POP` and `CORR`, and all of Spark's statistics (`VAR_SAMP`, `VAR_POP`, `STDDEV_SAMP`, `STDDEV_POP`, `COVAR_SAMP`, `COVAR_POP`, `CORR`), are `tested`, not proved: the proofs were about a step that DuckDB's covariance update and Spark's variance update do not run, and 0.11.0's Spark rows cited a theorem about DuckDB's functions. No result changes: DuckDB's `VAR_*` and `STDDEV_*` and all of Polars's statistics stay proved ([\#5236](https://github.com/AlexanderNenninger/sverify/issues/5236), [\#5240](https://github.com/AlexanderNenninger/sverify/issues/5240)).
- Sverify needs SQLGlot 30.35 and Ibis 12, below 13. Your own sources and sinks state their kind and contract. `sverify-snowflake` carries Snowflake's SQL writer: `from sverify.sql.snowflake import SNOWFLAKE` becomes `from sverify_snowflake.dialect import SNOWFLAKE`. An engine plugin is built against [PLUGIN_API](reference/engines.PLUGIN_API.html#sverify.engines.PLUGIN_API) 19 (0.11.0 had 14) and states it as [built_for](reference/engines.EnginePlugin.html#sverify.engines.EnginePlugin.built_for); the checker and the plugins come from one release.

The upgrading page lists more than 130 further corrections of proofs and values by area, and the migration for each change above: [Upgrading](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/upgrading.md#from-011-to-012). The check action is referenced by this release's tag, `AlexanderNenninger/sverify/distribution/github-action@v0.12.0`.


### Known issues

Rows can be lost or wrong in a stored table, without a message:

- If one job stores two or more nodes over one [from_query](reference/io.from_query.html#sverify.io.from_query) or [from_files](reference/io.from_files.html#sverify.io.from_files) source object (or a source of your own with [restore](reference/io.Source.html#sverify.io.Source.restore)) and is started again for each run, only the first node can resume. A node after it with final time buckets stops with an error at each start; if the nodes are refreshed one by one, also where there is no new data. A node without them is computed again at each start and, over a source that forgets rows, loses what the source has forgotten, as under 0.11.0 ([\#5356](https://github.com/AlexanderNenninger/sverify/issues/5356)). Give each node a source object of its own; it then reads the source once for each node.
- If a job refreshes the nodes of one [from_query](reference/io.from_query.html#sverify.io.from_query) or [from_files](reference/io.from_files.html#sverify.io.from_files) source separately, and is started again in between, a later refresh of both together can resume one of them from another read. Its sink then lacks rows, and the refresh report says `resumed` ([\#5368](https://github.com/AlexanderNenninger/sverify/issues/5368)). The rows stay missing until a start with new data computes the node again, and come back then if the source still has them. Refresh all nodes of a source together, or give each node a source object of its own. To check for missing rows, write the node to a new sink and compare the two tables, or compare the sink with the source; that new sink also repairs the table. 0.11.0 behaves the same.
- If a node aggregates, joins or computes a window over a [from_query](reference/io.from_query.html#sverify.io.from_query) source, or one of your own with [restore](reference/io.Source.html#sverify.io.Source.restore), that no longer returns its old rows, a restart computes each group, partition or join key that gets new rows from what is left. Its stored result is then wrong, for example a total that is too small, without a message ([\#5369](https://github.com/AlexanderNenninger/sverify/issues/5369)). Keep the old rows in the source, or run the first refresh after a restart with `audit=True`, which stops where the stored rows differ from a recomputation. 0.11.0 behaves the same.
- If two jobs that read one [from_files](reference/io.from_files.html#sverify.io.from_files) or [from_query](reference/io.from_query.html#sverify.io.from_query) source write the same sink and overlap, under 0.11.0 or 0.12.0, rows can go missing from the sink without a message, and a restart doesn't bring them back ([\#4315](https://github.com/AlexanderNenninger/sverify/issues/4315)). A [DeltaSource](reference/io.DeltaSource.html#sverify.io.DeltaSource) isn't affected. Don't let such jobs overlap. To find out whether rows are missing, write the node to a new sink and compare the two tables. The new sink also has the missing rows, as long as the source still has them.
- A node whose [arrives_within](reference/arrives_within.html#sverify.arrives_within) was removed, and which filters on an aggregate such as `n < 4`, can write a wrong row when the source later deletes part of a time bucket the filter had left out ([\#5172](https://github.com/AlexanderNenninger/sverify/issues/5172)). Put [arrives_within](reference/arrives_within.html#sverify.arrives_within) back before the source next deletes rows. That does not remove a wrong row already stored: write the node to a new sink, whose oldest bucket can be wrong in the same way if the source has deleted part of it. 0.11.0 has the same gap.
- If you removed a node's whole contract after it had dropped final time buckets into its sink, and any column of its source is then dropped or changes to another type, the next refresh replaces the sink. The final buckets that only the sink held are lost without a message, though a Delta table's earlier versions keep them until a `VACUUM` ([\#5172](https://github.com/AlexanderNenninger/sverify/issues/5172)). Keep some contract on the node, or write it to a new sink before the source's schema changes.
- If you move a node to a new sink, the nodes that read it are computed again from it, and their sinks lose the rows that only the old one has, without a message ([\#5249](https://github.com/AlexanderNenninger/sverify/issues/5249)). Keep the old table, and give those nodes new sinks too. Before you delete the old table, compare the tables of those nodes as well. Only a Delta sink that 0.11 wrote and 0.12 has not refreshed yet, or such a sink of your own that keeps retired rows and can be read back, stops with an error instead.
- If you upgrade, remove a node's [arrives_within](reference/arrives_within.html#sverify.arrives_within) and rewrite its query in one step, its sink is replaced without a message, and the final time buckets that only the sink held are lost. Upgrade, refresh once and check the result, and change nodes afterwards ([\#5250](https://github.com/AlexanderNenninger/sverify/issues/5250)).
- A sink of your own that sets `keeps_retired = True` and can't be read back (no [source()](reference/io.Sink.html#sverify.io.Sink.source), or not [writes_atomically](reference/io.Sink.html#sverify.io.Sink.writes_atomically)) may hold a row twice after a restart, or after two jobs refreshed the node at once, if the node has a `SUM` or `AVG` of doubles that the store does not keep exactly ([\#5222](https://github.com/AlexanderNenninger/sverify/issues/5222)). Implement [source()](reference/io.Sink.html#sverify.io.Sink.source) and set `writes_atomically = True`. Delta and Iceberg sinks are not affected.
- If you change a quarantine condition and as many rows are set aside as before, the quarantine table keeps the old rows; the node's own table is right. Move the quarantine table away and refresh again ([\#4314](https://github.com/AlexanderNenninger/sverify/issues/4314)). 0.11.0 has the same gap.

Something is proved that doesn't hold, or a guarantee is wrong:

- [verify](reference/verify.html#sverify.verify) can prove integer arithmetic that overflows, where one operand is built from literals and NULL ([\#5262](https://github.com/AlexanderNenninger/sverify/issues/5262)). DuckDB stops the original SQL with an overflow error; sverify's own run returns the exact number or, in a few forms, stops too.
  - It concerns a `CASE` of literals whose last `THEN` is NULL, such as `CASE WHEN a < 0 THEN NULL ELSE 2147483647 END + a`; a `CASE` with a branch that is such a `CASE`, or a `CASE` of NULLs only; `nullif` of a literal; `coalesce(NULL, 2147483647)`; and [greatest](reference/sql.Dialect.html#sverify.sql.Dialect.greatest) or [least](reference/sql.Dialect.html#sverify.sql.Dialect.least) of a literal and NULL, or of a literal and a `CASE` of NULLs.
  - To compute at 64 bits, cast the literal: `ELSE CAST(2147483647 AS BIGINT)`. With a `CASE` of NULLs in the expression, [verify](reference/verify.html#sverify.verify) then refuses the query. A cast to `INTEGER` around the sum doesn't help.
  - To keep the `INTEGER` and have the overflow reported, write the `CASE` with only literals and NULL as its branches, and make its last `THEN` a literal.
- A few forms of DuckDB SQL change their meaning before sverify reads them, in a dbt model (sverify-dbt) and in an ODCS contract (`sverify.odcs`) ([\#5295](https://github.com/AlexanderNenninger/sverify/issues/5295)). 0.11.0 behaves the same. The issue lists a few rarer forms.
  - `INTERVAL '1 day ago'` is read as one day later. sverify-dbt can report a false test as proved. Importing a contract turns such a rule into another condition, which sverify then assumes, and exporting your own condition publishes the other one. Write `- INTERVAL '1 day'`, and export such contracts again.
  - In a dbt model, a unit that [date_trunc](reference/sql.Dialect.html#sverify.sql.Dialect.date_trunc) or `date_diff` takes from a column is read from the column's name, such as `s` for seconds. A false test on [date_trunc](reference/sql.Dialect.html#sverify.sql.Dialect.date_trunc) can be proved. Write the unit as text: `date_trunc('day', ts)`, `date_diff('day', a, b)`.
- In a `ROLLUP`, `CUBE` or `GROUPING SETS`, one column that appears twice gives other rows than DuckDB, and the plan is proved ([\#5338](https://github.com/AlexanderNenninger/sverify/issues/5338)). The forms are the column under two names (`ROLLUP (b, t.b)`, `GROUPING SETS ((b), (t.b))`), the column with and without parentheses (`CUBE (b, (b))`), and the column beside its position (`ROLLUP (b, 1)` with `b` first). DuckDB counts each spelling as a grouping column of its own, and a selected `b` is NULL in a set that holds only the other; sverify reads one column and keeps the value. With parentheses it is the reverse: DuckDB reads one column, and sverify gives NULL where a set holds the other spelling. A column in parentheses inside a set, as in `GROUPING SETS (((a), b), (a))`, is read as a second column ([\#5351](https://github.com/AlexanderNenninger/sverify/issues/5351)). Write each column once, under one name and without parentheses of its own. 0.11.0 behaves the same.
  - One column written with and without quotes, as in `GROUPING SETS (("a"), (a))`, in the same case or another, is counted as two columns, and sverify gives NULL where DuckDB has the value ([\#5382](https://github.com/AlexanderNenninger/sverify/issues/5382)). DuckDB reads both as `a`. The way around is the same: write the column one way in the whole query. 0.11.0 behaves the same.
- DuckDB 2.0.0 and 2.0.1 can lose a `LIMIT` without an `ORDER BY` over a `LEFT` or `RIGHT JOIN`, and a proved plan then returns more rows than its limit ([\#5352](https://github.com/AlexanderNenninger/sverify/issues/5352)). This is a bug of DuckDB itself: DuckDB alone loses the limit on those versions. It happens on stored tables, where a condition on the join's optional side lies outside the smallest and largest value DuckDB keeps for the column: with `b.w` from 0 to 4, `SELECT a.k FROM a LEFT JOIN b ON a.k = b.k AND b.w < 0 LIMIT 2` returns all 5 rows of `a`, though the report guarantees at most 2. Write an `ORDER BY` beside the `LIMIT`; `OFFSET 0` doesn't help. 0.11.0 behaves the same.
- If you add [max_rows](reference/max_rows.html#sverify.max_rows), or another guarantee about the whole table, to a node that has already dropped final time buckets into its sink, the report can prove it although the sink breaks it: the proof doesn't count the buckets that only the sink holds. Write the node with the new guarantee to a new sink ([\#4596](https://github.com/AlexanderNenninger/sverify/issues/4596), [\#4516](https://github.com/AlexanderNenninger/sverify/issues/4516)). Confirmed on 0.11.0.
- If another writer changes a stored table, [DeltaSource.contract()](reference/io.DeltaSource.html#sverify.io.DeltaSource.contract) and the pipeline template's catalog still show the guarantees from before. Refresh the node before you build the catalog ([\#4318](https://github.com/AlexanderNenninger/sverify/issues/4318)). 0.11.0 has the same gap.
- On DuckDB, arithmetic on a rounded average without a row cap ([max_rows](reference/max_rows.html#sverify.max_rows)), or of values past about 2.6e120, can in rare cases overflow to `inf`, or become `nan`, under a proved verdict where the exact result is a number. Sverify refuses the plans that would overflow with an average 0.1 % larger than the exact one can be, which is a precaution and not a proof. It does not cover a division by such an average, which may come out far too small. State a row cap with `sv.max_rows(n)` for values below 2.6e120 to have the overflow checked against a proved bound ([\#5230](https://github.com/AlexanderNenninger/sverify/issues/5230)). 0.11.0 has the same gap on DuckDB and Polars; Spark was not run.
- A cast to an `ENUM` written in the query is read as text ([\#5377](https://github.com/AlexanderNenninger/sverify/issues/5377)). `min`, `max`, `ORDER BY` and a comparison of two enums use the alphabetical order instead of the declared one, and a text outside the values doesn't raise. Rank the text instead: `ORDER BY CASE s WHEN 'low' THEN 1 WHEN 'mid' THEN 2 WHEN 'high' THEN 3 END`, and the same on both sides of such a comparison; for the largest value, compute the rank `n` in a CTE and take `arg_max(s, n)`. (DuckDB compares an enum with a text literal, `s >= 'mid'`, alphabetically itself.) A table's own `ENUM` column is refused in an Ibis expression and in `sv.sql`. `sv.verify` of a SQL query reads it as text too, whether [tables](reference/types.Counterexample.html#sverify.types.Counterexample.tables) gives an Ibis table or the type, `{"t": {"s": "ENUM('low', 'mid', 'high')"}}`: rank it there as well. 0.11.0 behaves the same.
- A `PIVOT` or `UNPIVOT` directly on a `VALUES` is dropped, and the plan is proved ([\#5376](https://github.com/AlexanderNenninger/sverify/issues/5376)): `SELECT count(*) AS n FROM (VALUES (1, 2), (1, 3)) v(a, b) UNPIVOT (x FOR k IN (a, b))` gives 2 instead of 4. For an `UNPIVOT`, put the `VALUES` in a CTE and label the columns: `UNPIVOT (x FOR k IN (a AS 'a', b AS 'b'))`. 0.11.0 behaves the same.
- A `FULL JOIN` can return an integer column as text on DuckDB where the query also has a `ROLLUP`, `CUBE`, `GROUPING SETS` or a `SELECT` of only `NULL`s, and the plan is proved ([\#5398](https://github.com/AlexanderNenninger/sverify/issues/5398)). `max`, `ORDER BY` and `LIMIT` then compare as text: over 9 and 10, `SELECT max(x.p) AS m FROM (SELECT a AS p, c AS q FROM t) x FULL JOIN (SELECT b, a FROM u GROUP BY ROLLUP (b, a)) y ON x.p = y.a` returned `'9'`. For grouping sets, add an aggregate to the grouped query, such as `count(*) AS n`; in every case, compare the result's column types with `report.output`. 0.11.0 behaves the same.
- A name in `* EXCLUDE (…)` or `* REPLACE (…)` that is no column of the table is ignored ([\#5408](https://github.com/AlexanderNenninger/sverify/issues/5408)). `SELECT * EXCLUDE (sssn) FROM t` is proved and keeps the column `ssn`, where DuckDB rejects the misspelt name. Check `report.output`, which lists the columns the plan gives, or name the columns you want. 0.11.0 behaves the same.

A proved plan can stop with an error:

- On Spark, a proved plan that joins on an integer key and filters on a sum, a product or the negative of that key can stop with an arithmetic overflow: Spark applies the filter to the other table's key too. The run fails and returns no wrong rows. Spark fixes it in 4.4.0, but 0.12.0 runs on Spark 4.3 only, so the fix does not help its users yet. Add `org.apache.spark.sql.catalyst.optimizer.InferFiltersFromConstraints` to the list in `spark.sql.optimizer.excludedRules` on your Spark session (keep the rules already there) and pass the session to [run](reference/Report.run.html#sverify.Report.run), or bound the other key in [requires](reference/ContractedTransform.html#sverify.ContractedTransform.requires). A later release sets the exclusion itself ([\#5151](https://github.com/AlexanderNenninger/sverify/issues/5151)).
- A proved plan that uses `pow` or `^` can raise on DuckDB when `ieee_floating_point_ops` is turned off (it is on by default): zero raised to a negative power stops the query, and sverify only warns before the run. No wrong value is known. Keep the setting on; `semantics="portable"` does not avoid it ([\#5171](https://github.com/AlexanderNenninger/sverify/issues/5171)). 0.10.1 and 0.11.0 have the same gap.
- On Spark, a proved query with a `FULL JOIN`, a constant column and an `ORDER BY` can fail with an internal Spark error (`PLAN_VALIDATION_FAILED_RULE_IN_BATCH`), and nothing is written. Set `spark.sql.lightweightPlanChangeValidation` to `false` on the Spark session to run it ([\#5296](https://github.com/AlexanderNenninger/sverify/issues/5296)). 0.11.0 fails the same way.
- Under `semantics="duckdb"`, a report can say [proved](reference/types.Postcondition.html#sverify.types.Postcondition.proved) for a plan that calls a square root, a logarithm, `asin`, `acos` or `pow` on a value computed from a sum, an average or a statistic of doubles, or that divides by such a value, for example `sqrt(0.1 - AVG(x))` with `x` at most 0.1. If DuckDB's rounded value leaves the function's domain, or is zero as a divisor, where the exact one doesn't, the run stops with a domain error or a division by zero; no wrong rows are returned ([\#5309](https://github.com/AlexanderNenninger/sverify/issues/5309)). Keep the argument inside the domain, for example `sqrt(greatest(0.1 - AVG(x), 0.0))`, and a divisor that is never negative above zero, for example `1.0 / greatest(0.1 - AVG(x), 1e-300)`. 0.11.0 has the same gap.
- `SELECT * FROM t WHERE FALSE` can lose its column types ([\#5339](https://github.com/AlexanderNenninger/sverify/issues/5339)): [Report.run](reference/Report.run.html#sverify.Report.run) returns text, decimal, BOOLEAN, date, time, timestamp and list columns as BIGINT, on DuckDB, Polars and Spark. The same happens under a filter the preconditions rule out, and `SELECT coalesce(b, c::VARCHAR) AS x FROM t WHERE FALSE` is proved and stops on DuckDB with a `BinderException`. The result has no rows, so no value is wrong, but a table you create from it gets the wrong column types. Pass `optimize=False` to [run](reference/Report.run.html#sverify.Report.run) to avoid both. Nodes keep their types, and so do the Delta tables they write. 0.11.0 behaves the same on DuckDB and Polars.

Other:

- Verifying some queries over wide named tables takes longer than with 0.11.0 ([\#5420](https://github.com/AlexanderNenninger/sverify/issues/5420), [\#5421](https://github.com/AlexanderNenninger/sverify/issues/5421)). With 100 columns, on one machine: a `describe()` of 40 to 100 numeric columns 45 to 71 seconds against 2 to 3; a `SUM` and an `AVG` of each numeric column 19 against 8; arithmetic on every column 37 against 13. The results are right, and an unchanged query is answered from the cache the next time. Filters, joins, `UNION ALL`, casts to text, `coalesce` and not-null guarantees over 100 columns take under a second, as before.
- A node whose source forgot rows stops without writing, and its sink keeps its rows; a later release lets such a node resume ([\#5165](https://github.com/AlexanderNenninger/sverify/issues/5165)). Write the node to a new sink, and keep the old one as the record of the earlier rows.
- Ibis's own `execute` of the expression a transform returns may still round a `Decimal` with more than three decimals to three. Run the plan with [Report.run](reference/Report.run.html#sverify.Report.run) ([\#5149](https://github.com/AlexanderNenninger/sverify/issues/5149)).

The [changelog](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/CHANGELOG.md) has every change in full.
