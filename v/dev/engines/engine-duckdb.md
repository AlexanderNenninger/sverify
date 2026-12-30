# DuckDB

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

`sverify-duckdb` runs plans on DuckDB, holds sverify's tables and writes DuckDB SQL.


# When you need it

DuckDB runs plans where a call names `engine="duckdb"`, or names none and DuckDB is the only engine installed or the one `SVERIFY_ENGINE` names ([choosing an engine](../examples/how-to-engines-and-sql.md#engines-and-sql)). You need it to:

- run a verified plan or refresh a node on this machine;
- keep a node's state, since DuckDB is sverify's table store;
- verify under DuckDB's own semantics (`semantics="duckdb"`);
- write a plan as DuckDB SQL, with or without DuckDB installed.


# Install

``` bash
# skip: installs software on the reader's machine
pip install 'sverify[duckdb]'   # runs plans: adds DuckDB 2.0
pip install sverify-duckdb      # reads and writes DuckDB SQL and verifies, without running plans
```

`sverify[duckdb]` installs `sverify-duckdb[run]`, which requires `duckdb>=2.0.0,<2.1`. The package is released with sverify at the same version, and sverify finds it through its [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin) in the entry-point group `sverify.engines`.

The engine is fixed to one minor version, DuckDB 2.0, the one its facts probe ([D70](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d70-engine-versions-probed-in-range-out-of-range)). A run on an unprobed patch of 2.0 warns ([EngineVersionWarning](../reference/errors.EngineVersionWarning.md#sverify.errors.EngineVersionWarning)), and a run on another minor is refused ([EngineVersionError](../reference/errors.EngineVersionError.md#sverify.errors.EngineVersionError)). Each fact names the patch it was probed at, and the [realizability table](../ledgers/realizability.md) names the patch of the profile.


# What sverify proves on DuckDB

Sverify verifies a plan under the portable profile and runs it on DuckDB as SQL that a generated lowering writes. The lowering's entries are proved against a model of DuckDB's functions: for a plan proved never to raise, DuckDB returns what the portable semantics computes. The code that writes the SQL is tested against the portable semantics and trusted ([what a proved engine run covers](../design/trusted-base.md#what-a-proved-engine-run-covers)).

With `semantics="duckdb"`, [verify](../reference/verify.md#sverify.verify) proves the plan's meaning under DuckDB's profile. The route then says how the proof reaches DuckDB ([Verifying: the two paths](../design/verifying.md)).


# DuckDB's profile

DuckDB's profile states what DuckDB 2.0 computes under its default settings, from its [facts](https://github.com/AlexanderNenninger/sverify/tree/main/engines/duckdb/facts):

- Integer arithmetic raises on overflow at the declared width, and a division by zero raises ([R1](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R1.json), [R2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R2.json)). Integer division and remainder truncate toward zero.
- With `ieee_floating_point_ops` on, doubles follow IEEE 754 and NaN and ±inf arise from arithmetic ([R14](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R14.json) records its treatment of -0.0).
- NULLs sort last in both directions ([F2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-F2.json)).
- Casts of doubles to integers round half to even, and casts of decimals round half away from zero ([R9](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R9.json)).
- A sum of doubles adds in the order the parallel plan delivers ([sum-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-sum-double.json)), so the proof allows it within the plan's float bound.

The engine profiles are siblings, and no engine profile refines another or the portable semantics ([Engine profiles](../design/engine-profiles.md)).


# Shims

DuckDB gives the portable profile's value natively for 38 options. For the rest, the translation applies 13 shims, each giving the portable profile's value, by a theorem or by tests (the [realizability table](../ledgers/realizability.md#shims) says which, row by row):

| Shim | What it does | Cost | Options |
|----|----|----|----|
| `integer power as checked products` | writes integer `POWER` as products that raise on overflow | expression | int.pow: `on_domain_error`, int.pow: `overflow` |
| `MIN % -1 written out` | writes the remainder of the smallest integer by -1 as the portable semantics states it | expression | `min_mod_neg_one` |
| `log(b, x) domain guard` | guards a logarithm's domain | expression | fp.log: `on_domain_error` |
| [list_lt](../reference/sql.Dialect.md#sverify.sql.Dialect.list_lt) | writes list comparison as the portable semantics states it | expression | `list_null_order` |
| [nan_through](../reference/sql.Dialect.md#sverify.sql.Dialect.nan_through) | writes variances of doubles with NaN as the portable semantics states them | expression | agg.var: `stat_algo`, agg.var: `stat_degenerate` |
| `corr_degenerate_null` | writes degenerate correlations as the portable semantics states them | expression | agg.stat: `stat_degenerate` |
| [int_avg](../reference/sql.Dialect.md#sverify.sql.Dialect.int_avg) | computes an integer `AVG` as the exact `HUGEINT` sum divided by the count, truncated toward zero | expression | `avg_int_result` |
| `quantile_guard` | guards a quantile's interpolation | expression | `quantile_interp` |
| `null_order` | writes the NULL placement of every sort key | argument | `null_order` |
| `ORDER BY the keys` | sorts on the keys where the plan needs rows clustered | sort | `clustered` |
| `trunc before the cast` | truncates a double before a cast to an integer | expression | cast.num: [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) |
| `agg_nulls` | writes `FIRST` over NULLs as the portable semantics states it | expression | agg.first: `agg_nulls` |
| `collect_nulls_empty` | writes list aggregates over NULLs and empty groups as the portable semantics states them | expression | agg.list: `agg_nulls` |

The counts and each option's class are in the [realizability table](../ledgers/realizability.md#duckdb-200).


# Known engine differences

The facts record each difference with its evidence and the engine version. These differences shape a plan:

- DuckDB copies a condition on a join key to the other table and evaluates it there, also on rows that the join drops, where it can overflow or divide by zero ([exec-filter-pushdown](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-exec-filter-pushdown.json)). Sverify writes such a condition in a form that DuckDB leaves in place. The proof holds for the SQL sverify writes: your own SQL, run on DuckDB directly, can raise although [verify](../reference/verify.md#sverify.verify) proves it.
- Integer `SUM` returns a `HUGEINT` that never overflows at 64 bits, so the written SQL casts the result back and raises past `i64` ([R6](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R6.json)). An `AVG` of integers lifted under `semantics="duckdb"` checks the same 64-bit sum ([`liftDuckDB.avgBigint`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/Sverify/DuckDB/Lift/Duckdb/Aggregates.lean), ruling 455, [\#4147](https://github.com/AlexanderNenninger/sverify/issues/4147)).
- Integer `AVG` is a `DOUBLE` within a bound of the exact mean ([avg-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-avg-int.json)).
- Decimal result types are DuckDB's own, capped at 18 digits while the operands fit 64 bits ([decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-decimal-arith.json)); the writer casts around each operation.
- `/` on integers divides as doubles and `//` as integers ([F1](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-F1.json)).
- `MIN % -1` returns 0 at 2.0.1 and raised at 2.0.0 ([int-modulus-min-neg-one](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-modulus-min-neg-one.json)).

The [ledgers](../ledgers/) render every DuckDB fact, searchable by id, function and option, with the replay of DuckDB's own sqllogictests.


# Settings

A run reads DuckDB's settings and compares them with what the facts assume. A setting that differs refuses every run or, where only some plans rely on it, the runs of those plans, and otherwise warns ([Checking engine settings and versions](../examples/how-to-production.md#checking-engine-settings-and-versions)). The settings include `default_null_order`, `default_order`, `integer_division`, `error_on_division_by_zero`, `ieee_floating_point_ops`, `default_collation` and `scalar_subquery_error_on_multiple_rows`, among others ([`EngineTables.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/SubstraitLean/EngineTables.lean)). Sverify runs each plan on a cursor of its own, so a `SET` on another cursor leaves it alone and `SET GLOBAL` reaches it.


# Limits

- The soundness theorem covers plans proved never to raise. Where a plan keeps a guard, the run raises where the portable semantics does, and the guard is checked on the data.
- Of a plan's timestamp conversions on UTC-zoned instants, only those to and from a naive timestamp are written, by their microseconds ([instant-conversion](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-instant-conversion.json)). The others are refused, and so are calendar functions of an instant in SQL, interval arithmetic and differences of instants, since the written SQL never reads `TimeZone`. The Ibis producer writes a calendar function of an instant over its UTC wall clock, a cast to a naive timestamp ([D69](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d69-a-calendar-function-of-a-utc-instant-in-ibis-reads-its-utc-wall-clock)) ([time-zones](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-time-zones.json), [the plugin's settings note](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/__init__.py)).
- Sums of doubles are within the plan's float bound of the portable profile's correctly rounded sum and can differ from it in the last bits ([float bounds](../design/float-bounds.md)).
- The writer and the code that runs it are tested and trusted.

DuckDB 2.0 is in the 1.x promise ([Stability in 1.x](../semantics/stability.md#engines)). The other engines are [Polars](engine-polars.md) and [Spark](engine-spark.md); [Engines and installs](../design/engines.md) compares all of them, and names what exists outside the tree.
