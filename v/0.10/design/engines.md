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
main .ledger-meta {
  font-style: italic; font-size: 0.9em; color: var(--bs-secondary-color, #6c757d);
}
main .ledger-meta p { margin-bottom: 0.75rem; }
</style>

Sverify runs a proved plan on DuckDB, Polars and Spark, and writes it as DuckDB, Snowflake or Spark SQL.


# The engines

| Engine | Runs plans | Writes its SQL | Verify under its profile | Installed by |
|----|----|----|----|----|
| DuckDB | `engine="duckdb"`, the default | `"duckdb"` | `semantics="duckdb"` | `sverify[duckdb]`, its SQL [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) |
| Polars, on its streaming engine | `engine="polars"` |  | `semantics="polars"` | `sverify[polars]` |
| Spark 4 | `engine="spark"`, or a Spark session | `"spark"` | `semantics="spark"` | `sverify[spark]` |
| Snowflake | in your account, from the written SQL | `"snowflake"` |  | [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) |

- `node.refresh(engine=...)`, `report.run(con, engine)` and `sv.connect(engine=...)` pick the engine that runs a plan, and a route says how the proof reaches it ([Verifying: the two paths](verifying.md)).
- `node.to_sql(dialect)`, `report.to_sql(dialect)` and `sverify.engines.plan.to_sql(plan, dialect)` write the checked plan as SQL in the dialect named, among the installed engines'. What a dialect cannot write is refused ([UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError)).
- `semantics=` on [verify](../reference/verify.md#sverify.verify) picks the profile the proof is under: the reference by default, or an engine's own ([The core and the profiles](core-and-profiles.md)).

DuckDB, Polars and Spark are in the 1.x promise, and so is Snowflake's written SQL; the `all` extra installs every engine in it ([Stability in 1.x](../semantics/stability.md#engines)).


# Installing

``` bash
# skip: installs software on the reader's machine
pip install 'sverify[duckdb]'          # DuckDB: runs plans, holds tables, incremental maintenance
pip install sverify                    # verify, contracts, DuckDB and Snowflake SQL (no engine runs plans)
pip install 'sverify[polars]'          # and Polars
pip install 'sverify[spark]'           # and Spark (needs Java 17 or 21)
pip install 'sverify[all]'             # every engine in the promise, Delta, Iceberg and the rest
```

- Each engine is a package of its own, released with sverify at the same version: `sverify-duckdb`, `sverify-polars` and `sverify-spark`. A package carries the engine's plugin, its dialect where it has one, and its facts; its `[run]` extra brings the runtime (`duckdb`, `polars` and `numpy`, or `pyspark`).
- [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) itself brings `sverify-duckdb` without DuckDB, so it writes DuckDB's SQL, and Ibis, PyArrow and SQLGlot, with the checker as a native binary in the wheel. `sverify[duckdb]` adds DuckDB, which runs plans and is also sverify's table store. `sverify[polars]` and `sverify[spark]` install the engine's package with its runtime.
- `pip install sverify-spark` without the extra verifies under Spark's profile and writes Spark SQL without PySpark.
- Sverify finds every installed engine through its plugin, registered in the entry-point group `sverify.profiles` (`sverify.profiles.ProfilePlugin`).
- The other extras: `delta`, `iceberg`, `flight`, `testing`, `odcs`, `openlineage` and the secret backends (`secrets-aws`, `secrets-gcp`, `secrets-azure`, `secrets-keychain`), each glossed in [Install](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/how-to-install.md#extras).


# What each engine does

What an engine computes, option by option, is in its facts, each with its evidence and the engine version it was probed at:

- DuckDB: [`engines/duckdb/facts/`](https://github.com/AlexanderNenninger/substrait-lean/tree/main/engines/duckdb/facts)
- Polars: [`engines/polars/facts/`](https://github.com/AlexanderNenninger/substrait-lean/tree/main/engines/polars/facts)
- Spark: [`engines/spark/facts/`](https://github.com/AlexanderNenninger/substrait-lean/tree/main/engines/spark/facts)

The [ledgers](https://alexandernenninger.github.io/substrait-lean/ledgers/) render them, searchable by id, function and option, and the [realizability table](../ledgers/realizability.md) gives each engine's class on every option. [Engine profiles](engine-profiles.md) describes each engine's translation and shims.

Spark's parser refuses a statement nested about 80 levels deep (a nest of bound guards in a contract); sverify then raises [Unsupported](../reference/sql.Unsupported.md#sverify.sql.Unsupported) naming the fact ([`spark-exec-parser-depth`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/spark-exec-parser-depth.json)).

The writers that turn a plan into an engine's SQL or Polars query recurse once per level of nested relations, so a plan more than about 400 relations deep, such as hundreds of filters or joins stacked on each other, raises `RecursionError` before it runs. A chain of `UNION ALL`s, as `a.union(b).union(c)` builds it, is one level however many inputs it has: a union of 1,000 inputs runs on every engine ([`test_deep_plans.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tests/test_deep_plans.py), [\#2769](https://github.com/AlexanderNenninger/substrait-lean/issues/2769)).
