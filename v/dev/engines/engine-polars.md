# Polars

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

`sverify-polars` runs a verified plan as a Polars lazy frame on the streaming engine.


# When you need it

You need Polars (`engine="polars"`) to:

- run a verified plan or refresh a node on Polars, with sverify translating the plan to a `LazyFrame`;
- verify under Polars's own semantics (`semantics="polars"`);
- test that a plan gives the same rows on Polars and DuckDB (`sv_engine` in [the pytest plugin](../examples/how-to-production.md)).

Polars has no SQL dialect in sverify: it runs the plan itself and writes no SQL.


# Install

``` bash
# skip: installs software on the reader's machine
pip install 'sverify[polars]'
```

The extra installs `sverify-polars[run]`, which requires `polars>=2.2.0,<2.3` and `numpy>=2.5.4`. The package is released with sverify at the same version and registers its [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin) in the entry-point group `sverify.engines`.

The extra also installs DuckDB (`sverify-duckdb[run]`). With both installed, no engine is the default: set `SVERIFY_ENGINE=polars`, or name the engine in each call ([choosing an engine](../examples/how-to-engines-and-sql.md#engines-and-sql)).

The engine is fixed to Polars 2.2, the minor its facts probe ([D70](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d70-engine-versions-probed-in-range-out-of-range)). A run on an unprobed patch of 2.2 warns ([EngineVersionWarning](../reference/errors.EngineVersionWarning.md#sverify.errors.EngineVersionWarning)), and a run on another minor is refused ([EngineVersionError](../reference/errors.EngineVersionError.md#sverify.errors.EngineVersionError)). The [realizability table](../ledgers/realizability.md) names the probed patch.


# What sverify proves on Polars

Sverify verifies a plan under the portable profile, writes it back from the checker as a small canonical form and translates that form to a `LazyFrame` (`sverify_polars.engine`). A form the translator does not know raises [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError). The proof states the result: for a plan without guards, Polars returns the rows the portable semantics computes. Where a plan keeps guards, each runs as a per-row flag that raises the portable profile's error. The translator is tested against the portable semantics, row for row, and trusted ([what a proved engine run covers](../design/trusted-base.md#what-a-proved-engine-run-covers)).


# Polars's profile

Polars's profile states what Polars 2.2 computes, from its [facts](https://github.com/AlexanderNenninger/sverify/tree/main/engines/polars/facts):

- Integer `//` and `%` floor, and a zero divisor gives NULL ([int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-divide.json), [int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-modulus.json)). An integer plan that states `FLOOR` runs on Polars without a shim.
- Integer arithmetic wraps at the column's width ([int-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-arith.json)). The profile states this wrap (`SILENT`), and the portable profile's error is met by a precondition that every result fits its width.
- Doubles follow IEEE 754. NaN sorts above +inf and equals NaN in comparisons, grouping and joins ([nan-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nan-order.json), [nan-equality](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nan-equality.json)).
- NULLs sort first in both directions ([null-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-null-order.json)).
- Decimals have 38 digits and round half to even ([decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-arith.json), [decimal-casts](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-casts.json)).
- Regular expressions are Rust's `regex` crate, without backreferences or lookaround ([regex](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-regex.json)).

The profile is a sibling of the others, and it refines neither DuckDB's nor the portable semantics ([Engine profiles](../design/engine-profiles.md#polars-as-a-profile)).


# Shims

Polars gives the portable profile's value natively for 27 options. For the rest, the translation applies 17 shims, each giving the portable profile's value, by a theorem or by tests (the [realizability table](../ledgers/realizability.md#shims) says which, row by row):

| Shim | What it does | Cost | Options |
|----|----|----|----|
| `int_mod_trunc` | writes integer remainder as a truncating operation | expression | `division_type`, dec.mod: `division_type`, int.mod: `division_type` |
| `int_div_trunc` | writes integer division as a truncating operation | expression | int.div: `division_type` |
| `decimal_round_half_away` | rounds a decimal rescale half away from zero | expression | `decimal_rescale` |
| `decimal_div_half_away` | rounds a decimal division half away from zero | expression | dec.div: `decimal_rescale` |
| `round_half_away` | rounds half away from zero | argument | fp.round: `rounding` |
| `exact_division` | divides doubles row by row, where Polars multiplies by the reciprocal of a divisor held as one value | expression | fp.div: `rounding` |
| `max_nan_greatest` | makes NaN the greatest value of an ordered aggregate | expression | agg.order: `nan_order` |
| `substring from the slice` | turns Polars's 0-based string positions into the portable profile's 1-based ones | expression | `substring_range`, `zero_start`, str.sub: `string_positions` |
| `corr_degenerate_null` | writes degenerate correlations as the portable semantics states them | expression | `stat_algo`, agg.stat: `stat_degenerate` |
| `avg_int_declared` | writes an integer mean as the portable semantics states it | expression | `avg_int_result` |
| `quantile_guard` | guards a quantile's interpolation | sort | `quantile_interp` |
| `null_order` | writes the NULL placement of every sort key | argument | `null_order` |
| `sort on the keys` | sorts on the keys where the plan needs rows clustered | sort | `clustered` |
| `sum_empty_null` | writes a sum of no values as the portable semantics states it | expression | `empty_group_aggregates` |
| `collect_nulls_empty` | writes list aggregates over NULLs and empty groups as the portable semantics states them | expression | agg.list: `agg_nulls`, agg.list: `empty_group_aggregates` |
| `agg_nulls` | writes `FIRST` over NULLs as the portable semantics states it | expression | agg.first: `agg_nulls` |
| `strpos from the split` | turns Polars's 0-based string positions into the portable profile's 1-based ones | expression | str.match: `string_positions` |

The counts and each option's class are in the [realizability table](../ledgers/realizability.md#polars-220).


# Known engine differences

- A float `SUM` on the streaming engine adds in the order the scheduler delivers, so a grouped result can vary between runs ([sum-float-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sum-float-streaming.json)). Sums, means and variances of doubles are checked within the plan's float bound ([float bounds](../design/float-bounds.md)).
- Dividing a double column by a one-row divisor multiplies by the divisor's reciprocal, which rounds differently ([scalar-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-scalar-divisor.json)). Sverify gives each divisor of `/` the column's length, so its quotients are exact ([exact-division](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exact-division.json)), also inside a lambda. A filter, a comparison or `floor` may therefore decide on one. Under `semantics="polars"`, `%` and `//` mean Polars's own, whose results differ from the exact quotient's. There a grouping key, arithmetic over one, and any divisor over a relation of at most one row count as exact; a table's column doesn't, since a caller's frame or a partition can hold it as one value ([materialized-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-materialized-divisor.json)). For every other divisor, sverify refuses `%` and `//` of doubles there, and a decision on a quotient ([float bounds](../design/float-bounds.md)).
- `x ** n` with a literal integer `n` from 2 to 9 multiplies `x` by itself `n − 1` times, up to `n − 1` ulp from the portable profile's `pow` ([ulp-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ulp-arith.json)). Every `pow` on Polars has that bound, and sverify refuses a filter, key or comparison on a power that lies within it of its threshold.
- Streaming `sort` is unstable above the partition threshold without `maintain_order` ([sort-stability-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sort-stability-streaming.json)); the translation orders ties as the portable semantics allows.
- The streaming engine runs some operations on the in-memory engine ([exec-streaming-fallback](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exec-streaming-fallback.json)), and a strict cast raises on the rows left after predicate pushdown ([exec-predicate-pushdown](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exec-predicate-pushdown.json)).
- A decimal has at most 38 digits, and Polars raises `ComputeError` on overflow, as the portable semantics raises ([exec-size-limits](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exec-size-limits.json)).
- A string longer than `u32::MAX` bytes panics (`PanicException`) where other engines raise an error ([exec-size-limits](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exec-size-limits.json)).
- Past 2^32 - 1 rows the default runtime reports its maximum length, as an error at most sites and a panic at some; `polars[rt64]` lifts the limit ([exec-size-limits](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exec-size-limits.json)).

The [ledgers](../ledgers/) render every Polars fact, searchable by id, function and option, and list the replay of Polars's own tests.


# Settings

Sverify runs the streaming engine (`collect(engine="streaming")`). A run refuses an engine affinity that forces another engine (`pl.Config.set_engine_affinity("in-memory")`, which writes `POLARS_ENGINE_AFFINITY`), since the algorithms of float aggregates depend on it ([`EngineTables.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/SubstraitLean/EngineTables.lean)).


# Limits

- Polars refuses `md5`, `sha256`, `levenshtein`, [like](../reference/sql.Dialect.md#sverify.sql.Dialect.like) and [ilike](../reference/sql.Dialect.md#sverify.sql.Dialect.ilike), which have no expression there ([string-functions-missing](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-string-functions-missing.json)). A plan that uses one is refused on Polars.
- It refuses a double `%` that states `FLOOR` and the list orderings of aggregates and lists whose NULL placement differs ([realizability table](../ledgers/realizability.md#polars-220)).
- A stored node on Polars can't raise a double to an exponent that isn't a constant, as in `x ** y` with a column `y`, nor set rows aside by such a condition. Polars gives a row computed alone other last digits than it has among many rows ([elem-rounding](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-elem-rounding.json)), so a refresh of a few rows couldn't take the stored ones back. `x ** 3.0` is maintained, and a query that isn't stored runs either way.
- A plan more than about 400 relations deep raises `RecursionError` in the translator ([Engines and installs](../design/engines.md)).
- The soundness theorem covers plans without guards.
- The translator and the code that runs it are tested and trusted.

Polars 2.2 is in the 1.x promise ([Stability in 1.x](../semantics/stability.md#engines)). The other engines are [DuckDB](engine-duckdb.md) and [Spark](engine-spark.md); [Engines and installs](../design/engines.md) compares all of them, and names what exists outside the tree.
