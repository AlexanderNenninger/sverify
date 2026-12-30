# Engines and installs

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

Sverify runs a proved plan on DuckDB, Polars and Spark, and writes it as DuckDB, Snowflake or Spark SQL.


# Choosing an engine

[Stability in 1.x](../semantics/stability.md#engines) lists the engines, with each engine's profile, proof and extra.

- `node.refresh(engine=...)` and `report.run(con, engine)` pick the engine that runs a plan, and `sv.connect(engine=...)` opens a connection to an engine that runs in your process, DuckDB or Polars. Spark runs through a Spark session you pass in place of the engine's name. A route says how the proof reaches that engine ([Verifying: the two paths](verifying.md)).
- `node.to_sql(dialect)`, `report.to_sql(dialect)` and `sverify.engines.plan.to_sql(plan, dialect)` write the checked plan as SQL in the dialect you name. The dialect comes from an installed engine. Sverify refuses what a dialect cannot write ([UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError)).
- `semantics=` on [verify](../reference/verify.md#sverify.verify) picks the profile the proof is under. That is the portable semantics by default, or an engine's own ([The core and the profiles](core-and-profiles.md)).

DuckDB, Polars and Spark are in the 1.x promise, and so is the SQL sverify writes for Snowflake. The `all` extra installs every engine in the promise ([Stability in 1.x](../semantics/stability.md#engines)).


# Installing

``` bash
# skip: installs software on the reader's machine
pip install 'sverify[duckdb]'          # DuckDB: runs plans, holds tables, incremental maintenance
pip install sverify                    # verify Ibis expressions and their contracts, without SQL
pip install 'sverify[polars]'          # and Polars
pip install 'sverify[spark]'           # and Spark (needs Java 17 or 21)
pip install 'sverify[snowflake]'       # and Snowflake SQL and its profile
pip install 'sverify[all]'             # every engine in the promise, Delta, Iceberg and the rest
```

- Each engine is a package of its own, released with sverify at the same version: `sverify-duckdb`, `sverify-polars` and `sverify-spark`. A package carries the engine's plugin, its dialect where it has one, and its facts. Its `[run]` extra brings the runtime: `duckdb`, `polars` and `numpy`, or `pyspark`.
- [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) itself brings no engine package. It verifies Ibis expressions; a SQL query or a condition written as SQL raises an error that names what to install. It brings Ibis, PyArrow and SQLGlot, and its wheel holds the checker as a native binary.
- Every other engine package depends on `sverify-duckdb` without its [run](../reference/Report.run.md#sverify.Report.run) extra. It is there as the reader of SQL and brings no DuckDB.
- `sverify[duckdb]` adds DuckDB, which runs plans and is also sverify's table store. `sverify[polars]` and `sverify[spark]` install the engine's package with its runtime.
- `pip install sverify-spark` without the extra verifies under Spark's profile and writes Spark SQL without PySpark.
- Sverify finds every installed engine through its plugin ([sverify.engines.EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin)). The plugin is registered in the entry-point group `sverify.engines`. A package of your own adds an engine, with a SQL dialect to read, a runtime or a profile ([Build an engine plugin](build-an-engine-plugin.md)).
- [Install](../examples/how-to-install.md#extras) lists the other extras by group.


# What each engine does

An engine's facts say what it computes, option by option. Each fact has its evidence and the engine version it was probed at. DuckDB's are in [`engines/duckdb/facts/`](https://github.com/AlexanderNenninger/sverify/tree/v0.13.1/engines/duckdb/facts), Polars's in [`engines/polars/facts/`](https://github.com/AlexanderNenninger/sverify/tree/v0.13.1/engines/polars/facts) and Spark's in [`engines/spark/facts/`](https://github.com/AlexanderNenninger/sverify/tree/v0.13.1/engines/spark/facts).

The [ledgers](../ledgers/) render the facts, searchable by id, function and option. The [realizability table](../ledgers/realizability.md) gives each engine's class on every option. [Engine profiles](engine-profiles.md) describes each engine's translation and shims.

Spark's parser refuses a statement nested about 80 levels deep, such as a nest of bound guards in a contract. Sverify then raises [Unsupported](../reference/sql.Unsupported.md#sverify.sql.Unsupported) and names the fact ([`spark-exec-parser-depth`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.1/engines/spark/facts/spark-exec-parser-depth.json)).

The writers turn a plan into an engine's SQL or a Polars query. They recurse once per level of nested relations, so a plan more than about 400 relations deep raises `RecursionError` before it runs, for example hundreds of filters or joins stacked on each other. A chain of `UNION ALL`s, as `a.union(b).union(c)` builds it, counts as one level however many inputs it has. A union of 1,000 inputs runs on every engine ([`test_deep_plans.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.1/python/tests/test_deep_plans.py), [\#2769](https://github.com/AlexanderNenninger/sverify/issues/2769)).
