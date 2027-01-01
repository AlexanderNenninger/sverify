# Proved optimizations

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

[sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) checks a plan with its Lean checker and then compiles it to an engine. The optimizations that the checker could justify with a proof rank by what engines cannot already do. Two of them are implemented and public:

- guard elimination: `analysis/Sverify/Analysis/Guards.lean`, `Report._guard_free` and [Report.run](../reference/Report.run.md#sverify.Report.run). [Report.run](../reference/Report.run.md#sverify.Report.run) drops the checks on a run that checked the preconditions on the same data first.
- sharded evaluation: `analysis/Sverify/Analysis/Partition.lean`, `substrait-check --shard` and [sverify.engines.run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) (`sverify.partition`).


# What engines already do

Engines apply these optimizations to any plan sverify emits, so they need no proof from sverify.

|  | DuckDB | Polars | Snowflake | Spark |
|----|----|----|----|----|
| Predicate and projection pushdown | yes | yes | yes | yes |
| Join reordering | yes (cost-based) | no | yes | with CBO (off by default, [`spark.sql.cbo.joinReorder.enabled`](https://spark.apache.org/docs/latest/configuration.html)) |
| Min/max file and row-group pruning | zone maps, Parquet statistics | Parquet statistics | micro-partitions | Parquet, Delta data skipping |
| Hash-partitioned parallelism inside the engine | yes | yes | yes | yes |
| Partial/final (two-phase) aggregation inside the engine | yes | yes | yes | yes |

An optimization worth proving uses what the checker knows and the engine does not. The checker knows three such things:

1.  Contracts. The preconditions are checked on the data at call time and composed across pipelines (`Compose.lean`). `Contracts.lean` derives value ranges, NULL-freedom and keys (`Keys.lean`) from them.
2.  Exact semantics. The checker knows where results are exact and where an engine would wrap, round or fail.
3.  Guards. The SQL that sverify emits contains run-time checks that only sverify inserted, so only sverify can remove them.


# Ranking

| Rank | Candidate | Why engines cannot do it | Status |
|----|----|----|----|
| 1 | Guard elimination | The checks are sverify's. An engine cannot know that a `CASE WHEN b = 0 THEN error(…)` never fires. | Public, proved: [Report.run](../reference/Report.run.md#sverify.Report.run) drops the checks of a plan whose report's internal `_guard_free` holds, after checking the preconditions on its data |
| 2 | Constraint-based rewrites | Snowflake, BigQuery and Spark/Databricks keep PK/FK/UNIQUE as unenforced metadata. Snowflake and Databricks use it only when the user asserts `RELY`, BigQuery whenever it is declared, and the result is then silently wrong if the data disagrees. Sverify's contracts are checked or proved. | `analysis/Sverify/Analysis/Semantic.lean`: DISTINCT elimination, implied filters, outer to inner joins, join elimination, GROUP BY through FDs, eager aggregation |
| 3 | Sharded evaluation with exact semantics | Engines parallelise only inside one engine. Splitting work across engine instances, files or systems needs a proof that the plan commutes with the split, and has the 64-bit and float problems below. | Public, proved, including split keys: [sverify.engines.run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) |
| 4 | Proved partition and file pruning | Engines prune from statistics they trust. Sverify can prune from predicates implied by contracts, which engines do not infer, and prove pruning sound against how statistics are defined (truncated strings, NaN, NULL counts). | Proved, [section 4](#4-partition-and-file-pruning) |
| 5 | View matching and shared subplans | Needs plan equivalence across pipelines (`≈ᵣ`), which only the checker has. | Not started ([issue \#82](https://github.com/AlexanderNenninger/sverify/issues/82)) |


# 1. Guard elimination

Lean's integers are unbounded, so the SQL of every dialect checks each operation. `Snowflake` wraps `+`, `-`, `*` in an `IFF(… BETWEEN -2^63 AND 2^63-1, …, error)`. Every dialect writes integer division and remainder as `CASE WHEN b = 0 THEN error(…)`, and [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) gets a range check. The Polars engine adds a native flag check per operator and disables predicate pushdown. Most of these checks never fire on data that meets a contract.

`analysis/Sverify/Analysis/Guards.lean` proves that dropping these checks is sound:

- `Impl` is an engine's own functions, without checks. `Impl.Faithful` is the trusted assumption: these functions agree with Lean wherever `UnFn.issue` and `BinFn.issue` report nothing. Wrapping 64-bit arithmetic is faithful, because it is exact in range. So is a division that does anything at all on a zero divisor.
- `Expr.evalI_eq`: an expression without issues on a row evaluates the same with unchecked functions.
- `Rel.evalI_eq`: suppose every issue a plan can run into (`Rel.HasIssue`) is an integer `SUM` that may wrap. Then running it with unchecked functions gives `Rel.eval`. `SUM` keeps its check, because no row-level contract bounds a group's size.
- `Rel.guardFree_sound`: the same, derived from `Rel.mayIssues` under the contract's preconditions. `substrait-check --contract` reports this as `guard_free`, and the report keeps it as `_guard_free`.
- `Rel.evalG_marks`: the same per expression. `Rel.marks` lists, per node, the expressions without abstract issues on the inputs that `Rel.mayIssues` analyses them on. The list is a tree parallel to the plan. Its units are a filter's, join's or semi-join's condition, each of a projection's expressions, and an aggregate's expressions together. `Rel.evalG` runs the marked expressions with unchecked functions and the rest with Lean's. It gives `Rel.eval` with no hypothesis on the other issues. `substrait-check --contract` reports the tree as `unchecked`, and the report keeps it as `_unchecked`.

`Safety.lean` reports the `SUM` case as an issue of its own, `Issue.sumWraps`, named "SUM overflow". [verify](../reference/verify.md#sverify.verify) assumes it away (inferred, `Report.assumed`), and the job checks it on the data. So the guards keep the `SUM` check, unlike the other checks.

The specification has a gap. `Rel.HasIssue` evaluates filter and join conditions on the rows of `Rel.loose`: the plan without the filters an engine may reorder. Under a left join whose right side has a filter, `loose` can lose rows. With the filter gone, a left row may find a match, so its NULL-padded row is no longer produced. `Rel.looseSub` decides when `loose` keeps every row, and `guard_free` requires it.

On other plans the guards stay; `test_filtered_right_side_of_a_left_join_keeps_guards` covers this case. `Rel.mayIssues` itself is probably still sound on such plans, because the abstract left join always allows padded rows. But `mayIssues_sound` is stated against `HasIssue`, so it does not cover them. Strengthening `HasIssue` to cover every evaluated row is open ([issue \#83](https://github.com/AlexanderNenninger/sverify/issues/83)).

In the code, the whole-plan result is `Report._guard_free`. The writer's `guards=False` (`sverify.sql.core.to_sql`, internal) drops these checks:

- the division-by-zero `CASE`s;
- the [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) range check;
- Snowflake's row-level `IFF` range checks;
- Snowflake's `CAST(double AS BIGINT)` check.

The writer keeps `MIN % -1 = 0`, which belongs to the semantics, and every `SUM` check. `sverify_polars.engine.run(…, guards=False)` skips the per-operator `guard`. Only [Report.run](../reference/Report.run.md#sverify.Report.run) passes these flags, for a `guard_free` plan, after checking the preconditions on the data it runs (ruling 322). The public [sverify.engines.plan.to_sql](../reference/engines.plan.to_sql.md#sverify.engines.plan.to_sql) takes neither flag, and writes every check.

The writer's `unchecked=report._unchecked` drops the checks of the expressions that `unchecked` lists, the check against `±∞` included. It keeps the other expressions' checks, and every aggregate's own. A marked expression meets no issue on data that meets the preconditions (`Expr.issues_nil_of_safe`). So its [finite](../reference/sql.Dialect.md#sverify.sql.Dialect.finite) check, which `guards=False` keeps, would never fire there (ruling 223).

[Report.run](../reference/Report.run.md#sverify.Report.run) passes the marks of the plan it runs on a checked, translated run under the portable semantics. The engine must be one that the checker names a `"marks_theorem"` for: DuckDB (`Rel.duckdb_marks`). The run rests on [check_inputs](../reference/Report.check_inputs.md#sverify.Report.check_inputs) deciding the contract on the data the run reads, as Polars's guard-free run does. The marks are those of the plan as the checker writes it, with the arguments of nested calls bound as columns (`Rel.duckdb_marks_written`, ruling 228). A run passes them only where they fit the plan the writer reads.

A plan with a decimal `AVG` keeps every check for now. The checker reads the `AVG` as a sum and a count, which the writer folds back (ruling 226). The writer checks that the tree's nodes are the plan's, so a report on another plan raises [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError). Take `SELECT a // b, a * b` with `0 ≤ a ≤ 1000` and `b ≥ 1`. The division loses its `CASE`, and the product keeps its overflow check (`test_per_expression_guards` in `python/tests/test_guards.py`). The Polars engine still drops all of its checks or none, and DuckDB's whole-plan `guard_free` stays refused.

`python/scripts/bench/bench_optimizations.py` measures the gain on a 12-core Linux machine. It runs `a // b`, `a % b` and `a * 3 + b` under a filter over 10⁶ rows, with preconditions `0 ≤ a ≤ 10⁶` and `1 ≤ b ≤ 1000`:

| Engine | checked | unchecked |  |
|----|----|----|----|
| Polars | 281 ms | 103 ms | 2.7× |
| DuckDB | 30 ms | 26 ms | 1.1× (DuckDB checks overflow natively; only the `CASE`s go) |

The elimination first had two limits. `Bound.mul` of two non-constant ranges used to be ⊤, so `a * b` kept its overflow guard even when both columns are bounded. It now multiplies the corners of two finite intervals (`Bound.mem_corners`), so such products go guard-free. A half-open range still gives ⊤. The elimination was also all or nothing per plan, and `Rel.evalG_marks` now decides per expression.


## A double `SUM` no summation order overflows

DuckDB writes a double `SUM` or `AVG` in two stages (ruling 212). Stage 1 is the engine's sum per group. Stage 2 is the portable profile's checks against `±∞` for the groups whose sum is not finite. Where no summation order can overflow, the second stage never runs, and a checked run writes the plain sum (#1787 item 4, rulings 238 and 242). `Rel.marks` marks measure `i` of an aggregate (slot `i + 1`) where `Measure.finiteAnyOrder` holds:

- the argument's values are doubles in a finite interval `[lo, hi]`;
- the aggregate's input has at most `n ≤ 2³²` rows, from a [max_rows](../reference/max_rows.md#sverify.max_rows) precondition (`Rel.capReads`) or the plan's shape (`Rel.maxRows`);
- `2 · (n · M + n · 2⁻¹⁰²²)` stays within the largest double, `M` the larger of `|lo|` and `|hi|`, and `4` in place of `2` for a mean.

Then every sum and mean that any `sum_order` behaviour allows has a finite canonical code. These behaviours include DuckDB's `ANY` and `SCALED_CONSTANT`. The proof is `Rel.marks_measure_finite`, from `SumOrder.near` and `AvgOrder.near`. The portable profile's own bound (`crBound`, which `Measure.mayInf` reads) has no margin for an order that rounds at every step, so the mark reads the bound above. D35's canonical clause covers a `-0.0` among the values. The marked measure is written as stage 1 writes it: `SUM(x)`, or `SUM(x)` over `COUNT(x)` for a mean, and `NULL` for an empty group.

`python/tests/test_finite_any_order.py` checks that a capped, bounded `SUM` and `AVG` lose both stages and give the rows of the checked run, groups of `-0.0` included. It also checks that a contract whose bound passes under the portable semantics, and whose margin does not, keeps both stages.

`python/scripts/bench/bench_finite_sum.py` times a grouped `SUM` and `AVG` of a bounded double over 10⁷ rows and 10⁵ groups on DuckDB 2.0.1 with 4 threads (homelab, median of 5, seconds; the SQL's length in characters):

| input | two stages   | as a checked run writes it | speed-up |
|-------|--------------|----------------------------|----------|
| table | 0.099 (3115) | 0.082 (456)                | 1.21×    |
| join  | 0.178 (3407) | 0.181 (3407)               | 0.98×    |

A `SUM(x)` and an `AVG(x)` of the same argument read one projected column of the aggregate's input. If they read it twice, DuckDB aggregates the column twice, and the table's speed-up drops to 1.14×. The join is not marked: `Rel.maxRows` bounds a join by the product of its inputs' caps, which is past `2³²`. A bound that reads a unique key would mark it.


## Leaving out the row ordinal

To give the rows in Lean's order ([to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql)'s `rows="sequence"`), DuckDB's and Polars's runners number them. DuckDB reads `rowid` for the numbering. It first copies each input into a temporary table, Parquet scans included. A run writes the numbering only where the observation reads the order (`Report._run_rows`, ruling 223 O2, ruling 300 Q4):

- Under a lens whose [rows](../reference/io.Fact.md#sverify.io.Fact.rows) is not `"sequence"`, the run leaves the order open where `Rel.Allowed` does. That covers the ties of a sort, the rows a `LIMIT` keeps among them, and the order of joins, groups and `DISTINCT`s. This rests on the lens alone and needs no data, as [Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql) and [Node.to_sql](../reference/Node.to_sql.md#sverify.Node.to_sql) write it (`Report._rows`). On Polars the joins and sorts then keep no order, and a window leaves its input's order unrestored (`Translator.sequence`). A window still sorts once, and every function of the node reads that one arrangement of its ties. DuckDB's windows drop their tiebreak where the report is exact ([to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql)'s [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic)).
- Under `rows="sequence"`, or a `reproducible=` whose [rows](../reference/io.Fact.md#sverify.io.Fact.rows) is `"sequence"`, a run can still leave the numbering out. It does so where the report is sequence-determined: the plan's last sort orders the result on a key, so every result the portable semantics allows is the same row by row (`check_sequence_determined_sound`). That rests on the preconditions, so the run must have checked them on its tables.
- A margin check that reads open choices below its sum (a `LIMIT` or a window over ties) is a statement of its own. Where the check sums an aggregate's input, that input runs once into a table, and both the check and the run read that table (`Report._share_margins`, \#2792). The two see one choice, so the run needs no numbering. The run then keeps every check of its expressions, since the theorems that drop them are about the plan as written over its checked tables. `Rel.allowed_substRead` proves that the run's result is one the plan allows. Every read of the table is an aggregate's input, which reads its input in any order. A window's check sums over a window that reads its input's order (ruling 307). So that run keeps the numbering, and its route's [warnings](../reference/types.Route.md#sverify.types.Route.warnings) say why.
- An incremental view's plans run without the numbering under the same lenses (`IncrementalView.lens_rows`, \#2759). That holds for its first run, its delta plans and its recomputations alike, because its state is a bag. A view whose plan has open choices keeps the numbering, unless its report is deterministic. The view's state holds the choices of earlier runs. A later run (the audit's recomputation) sees them only through the numbering (#2795).

`python/tests/test_ordinal_free.py` compares each run with the run that keeps the ordinal, as the lens compares, on DuckDB and Polars.

`python/scripts/bench/bench_ordinal.py` measures the change on homelab, with DuckDB 2.0.1 and Polars 2.1.0. It uses 10⁷ rows in a shuffled key order and 4 threads, and reports the median of 5 runs in seconds. Before is a run as it was written before ruling 300 Q4, with the ordinal unless the report was exact:

| Plan             | Engine, input   | Before | Now   |      |
|------------------|-----------------|--------|-------|------|
| top-N by the key | DuckDB, Arrow   | 0.011  | 0.011 | 1.0× |
| top-N by the key | DuckDB, Parquet | 0.052  | 0.048 | 1.1× |
| top-N by the key | Polars, Arrow   | 0.018  | 0.011 | 1.7× |
| top-N with ties  | DuckDB, Arrow   | 0.059  | 0.011 | 5.4× |
| top-N with ties  | DuckDB, Parquet | 0.102  | 0.017 | 6.1× |
| top-N with ties  | Polars, Arrow   | 0.017  | 0.010 | 1.8× |
| sort with ties   | DuckDB, Arrow   | 0.371  | 0.363 | 1.0× |
| sort with ties   | DuckDB, Parquet | 0.254  | 0.270 | 0.9× |
| sort with ties   | Polars, Arrow   | 0.172  | 0.170 | 1.0× |
| window over ties | DuckDB, Arrow   | 1.765  | 0.465 | 3.8× |
| window over ties | DuckDB, Parquet | 1.880  | 0.529 | 3.6× |
| window over ties | Polars, Arrow   | 0.336  | 0.333 | 1.0× |
| join on a key    | DuckDB, Arrow   | 0.099  | 0.090 | 1.1× |
| join on a key    | DuckDB, Parquet | 0.117  | 0.138 | 0.8× |
| join on a key    | Polars, Arrow   | 0.359  | 0.051 | 7.1× |
| grouped sum      | DuckDB, Arrow   | 0.026  | 0.025 | 1.1× |
| grouped sum      | DuckDB, Parquet | 0.035  | 0.037 | 1.0× |
| grouped sum      | Polars, Arrow   | 0.025  | 0.026 | 1.0× |

The top-N by the key and the exact grouped sum ran without the ordinal on DuckDB before as well, so their rows measure noise. Polars's `DISTINCT` keeps its first rows in order. With `keep="any"` and no order it took 0.277 s where it took 0.203 s.

`python/scripts/bench/bench_margin_input.py` times margin checks over a `LIMIT` with ties, through [Report.run](../reference/Report.run.md#sverify.Report.run). It ran on the laptop with DuckDB 2.0.1 and Polars 2.1.0: 10⁶ rows, a double `SUM` per group of 1000 groups, 4 threads, the median of 5, in seconds. Before runs the check and the run with the numbering, the run marked on DuckDB and guard-free on Polars, as before \#2792:

| Plan                       | Engine | Before | Now   |      |
|----------------------------|--------|--------|-------|------|
| a `LIMIT` of half the rows | DuckDB | 0.130  | 0.075 | 1.7× |
| a `LIMIT` of half the rows | Polars | 0.858  | 0.089 | 9.7× |
| a `LIMIT` of a tenth       | DuckDB | 0.043  | 0.032 | 1.3× |
| a `LIMIT` of a tenth       | Polars | 0.323  | 0.068 | 4.7× |

At 10⁵ rows DuckDB's `LIMIT` of half the rows takes as long either way.

`python/scripts/bench/bench_incremental_ordinal.py` times incremental views. It ran on the laptop with DuckDB 2.0.1 and Polars 2.1.0: 10⁶ rows in a shuffled key order, a batch of 10⁴ inserts, 4 threads, the median of 3, in seconds. Before runs every plan with the numbering, as views did before \#2759:

| View          | Engine | Step                    | Before | Now   |      |
|---------------|--------|-------------------------|--------|-------|------|
| join on a key | DuckDB | build                   | 0.030  | 0.026 | 1.1× |
| join on a key | DuckDB | batch (delta rules)     | 0.014  | 0.012 | 1.2× |
| join on a key | Polars | build                   | 0.032  | 0.013 | 2.4× |
| join on a key | Polars | batch (delta rules)     | 0.010  | 0.008 | 1.3× |
| grouped sum   | DuckDB | build                   | 0.014  | 0.014 | 1.0× |
| grouped sum   | DuckDB | batch (state per group) | 0.015  | 0.014 | 1.0× |
| grouped sum   | Polars | build                   | 0.012  | 0.009 | 1.3× |
| grouped sum   | Polars | batch (state per group) | 0.018  | 0.014 | 1.2× |
| window sum    | DuckDB | build                   | 0.078  | 0.043 | 1.8× |
| window sum    | DuckDB | batch (touched groups)  | 0.230  | 0.202 | 1.1× |
| window sum    | Polars | build                   | 0.084  | 0.077 | 1.1× |
| window sum    | Polars | batch (touched groups)  | 0.320  | 0.304 | 1.1× |

Under a multiset observation the writer numbers no rows of its own (#2186, ruling 217). Take a root sort, or a top-N, under column selections. It used to number the rows by its keys and sort by the number. It now sorts the result by its own keys. Ties are open under `rows="multiset"`, so any order the keys give is one that `Rel.Allowed` allows.

The SQL then holds no `ROW_NUMBER` beyond the plan's own window functions. `tests/test_plan_size.py` checks this for every coverage case and catalogue query in DuckDB, Spark and Snowflake. Under `rows="sequence"` the SQL is as it was (the DuckDB snapshots in `tests/sql_snapshots/`).

The benchmark ran on homelab with DuckDB 2.0.1: 10⁷ rows, 4 threads, the median of 5 `CREATE TABLE … AS` runs, in seconds. It compares, under `rows="multiset"`, the SQL the writer used to write, which numbers the rows and then sorts, with the SQL it writes now, sorted by the keys:

| Plan | Numbered, then sorted | Sorted by the keys |  |
|----|----|----|----|
| sort by two keys | 1.009 | 0.549 | 1.8× |
| sort by a key, two columns selected | 0.668 | 0.463 | 1.4× |
| top-1000 by a key | 0.044 | 0.046 | 1.0× |

A top-N numbered only the rows it kept, so it gains nothing.


# 2. Sharded evaluation

Sharded evaluation runs a plan on parts of its data and combines the results. The sharded tables `S` are split over shards `cs`, and every other table is broadcast (`Sharding S K cat cs`). A table may have a split key `K t`: columns on which rows of different shards never agree, across all keyed tables (`Sharding.keyDisj`). All rows with one key value are then on one shard. A Delta or Iceberg partition column, or a hash of it, guarantees that. The question is when `eval q (D₁ ⊎ … ⊎ Dₙ) ~ eval q D₁ ⊎ … ⊎ eval q Dₙ` holds, or something close to it.

Proved (`analysis/Sverify/Analysis/Partition.lean`, all without `sorry`):

- `Rel.eval_sharded`. A plan linear in `S` (`Rel.linear`) gives the union of its results on the shards, as bags. Linear means filters, projections, emits, sorts and `UNION ALL` of linear inputs. Inner joins, cross joins, left joins and semi/anti joins count too, when the side that is not linear reads only broadcast tables. For inner and cross joins that side can be either one; for left and semi joins it must be the right side. Literal tables (`VALUES`) are not linear, because every shard would repeat them.
- With split keys, `Rel.linear` also accepts an aggregate whose `GROUP BY` contains the key, and a `DISTINCT` whose columns do. No group, and no duplicate row, spans two shards (`aggregateEval_flatten_disjoint`, `dedup_flatten_disjoint`). So each shard's result is final, for every measure except `SUM`/`AVG` of doubles. Those add in row order, and neither sharding nor engines keep the order. `COUNT(DISTINCT …)` grouped by the key is therefore fine. `Rel.keyCols` follows the key's columns through filters, projections (and their copies of a column), emits, joins with broadcast tables, unions and aggregates. `Rel.keyRows` proves that every output row carries the key of a row on its own shard.
- Co-partitioned joins. An inner, left, semi or anti join of two linear plans runs on each shard when both plans have split keys that the condition equates. The condition is `ON r.k = s.k`, possibly among other conjuncts (`Expr.eqFields`, `coCond`). A row of one shard never matches a row of another (`Sharding.coDisjoint`), so the cross product keeps only same-shard pairs (`cross_filter_diag`), and a left join's padding and a semi join's test only see the row's own shard (`flatMap_rowwise`, `filter_rowwise`).
- Windows. A window whose `PARTITION BY` contains the split key runs on each shard, when its partition and sort columns form a key of its input (`windowEval_sharded`). The key is needed because Lean breaks ties in a window's sort by row order, which neither sharding nor engines keep. `--shard` derives the key with `Rel.keyedWindows` from [unique](../reference/unique.md#sverify.unique) columns declared for the tables, which [run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) checks on the data.
- `twoPhase_correct`. Take `COUNT`, integer `SUM`, `MIN` and `MAX`, with or without `FILTER`. `MIN(DISTINCT x)` and `MAX(DISTINCT x)` are allowed too, since `DISTINCT` changes nothing for them (`AggFn.apply_minMax_mem`). `COUNT(DISTINCT k)` and `SUM(DISTINCT k)` are allowed when `k` is the whole split key, because then no value is on two shards (`Measure.SplitOk`). First aggregate each part by the grouping keys, then aggregate the partial rows by their keys (`keyFields`, `combineMeasures`: `COUNT` combines by `SUM`). That gives the aggregate of the whole, with and without `GROUP BY`. The NULL and empty-group cases come out right because both phases skip NULLs. A shard without the group, or with only NULL values in it, contributes a NULL partial (`SUM`, `MIN`, `MAX`) or `0` (`COUNT`), and both are neutral. A global aggregate over zero shards would give NULL where `COUNT = 0` is due, so at least one shard is required.
- `Rel.eval_algebraic`. An algebraic aggregate is a final expression over a tuple of distributive partials: each shard computes the partials, the combining phase combines each of them as above, and the final expression gives the result (`aggregateEval_algFinish`). The instance is the integer `AVG` (`AggFn.iavg`): Substrait's `avg` of `i64` with an `i64` result. Each shard computes a `SUM` and a `COUNT` (`Measure.part`, `Measure.part₂`). The final expression is `SUM / COUNT` truncated toward zero, and NULL without values (`algFinal`, `Measure.final_eval`). The mean of the shards' means would be wrong, since shards differ in size and each mean truncates. The model's `iavg` clamps the mean between the smallest and largest value, which changes nothing only when every value is an integer (`clampInts_mean`), so the split needs the argument to be one. `--shard` reads that from the plan's column types by abstract evaluation (`IntArgs.ofTypes`, sound for rows of those types by `IntArgs.ofTypes_sound`). `AVG(DISTINCT x)` splits when `x` is the whole split key, like `COUNT(DISTINCT x)`. `AVG` with a double result stays refused (see the float sums below). `VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR` are doubles in the model, also of integers, so the same caveat holds for them; their exact partials (`n`, `Σx`, `Σx²`, …) are not split.
- `Rel.eval_twoPhase`, `Rel.shardSplit_sound`. `Rel.shardSplit` turns a plan into the plan each shard runs and the plan that combines their concatenated results. Filters, projections and sorts above the aggregate (`HAVING`, renames, `ORDER BY`) move to the combining plan.
- `inI64_partial`. When all values have the same sign, every partial sum lies between 0 and the total, so it fits in 64 bits whenever the total does.

Sharding a plan raises four problems for exact semantics. Sverify handles each as follows:

- A 64-bit partial sum can overflow when the total does not, or the reverse. Example: a shard with `2^62, 2^62` next to one with `-2^62, -2^62`. Engines differ here. Polars wraps, and since wrapping addition is associative the wrapped total is still right mod 2⁶⁴. Spark in ANSI mode raises on an overflowing partial sum ([spark-sum-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sum-int.json)). DuckDB sums `BIGINT` into `HUGEINT`. Sverify's dialects check each `SUM` ([Dialect.int_sum](../reference/sql.Dialect.md#sverify.sql.Dialect.int_sum)), so two-phase evaluation either gives the exact answer or raises. It never returns a wrong value (`test_partial_sum_may_overflow_where_the_total_does_not`). A spurious failure is ruled out when all values have one sign (`inI64_partial`). A contract bound such as `_.amount >= 0` gives that. Wiring that bound into `--shard`, to say "cannot fail spuriously", is not done. The reverse case is caught: a total that leaves 64 bits fails in the combining `SUM`.

- Float sums are not associative. `SUM` and `AVG` of doubles round the exact sum once in Lean (`floatSumCR`). Engines already return results that depend on their thread partitioning. A split rounds each shard's partial sum before the combine, so `--shard` refuses these aggregates by default.

  With `float_order="any"`, `--shard` splits them anyway (`floatCombine`). The combine takes the `SUM` of partial sums, and the `AVG` as summed sums over summed counts. The result stays within the bound that `Shard.lean` proves over the reals (`sharded_near`). Each shard also reports `SUM(|x|)`, `COUNT(x)` and `MAX(|x|)` per split double (`floatBoundParts`). From them, the combined `SUM` of a group of `n` values in `k` shards of at most `m` is within `(γ (m + k) + γ n) · (mag + k · 2⁻¹⁰²²)` of Lean's one-pass sum. The `AVG` is within the same with `+ 2` in each `γ`, over `n` (`floatSplit_sum`, `floatSplit_avg`, proved over the reals in [`float-bounds/FloatBounds/Shard.lean`](float-bounds.md#sharded-sum-and-avg)).

  The result stays `proved: false`. `float_bounds` in `--shard`'s output says which output columns carry the bound, and `run_sharded(..., tolerance=True)` gives τ per row. Everything else is still Lean's value.

  Rewriting `AVG` as `SUM / COUNT` does not help for doubles. For integers, `AVG(x)` is defined as the `AVG` of the converted doubles (`Aggregate.lean`), which is not `CAST(SUM(x)) / COUNT(x)` either. An exact result would need an exact accumulator, which `--shard` does not keep.

- Other `DISTINCT` aggregates are refused: a value in two shards counts once in the whole and twice in the parts. `DISTINCT` without the split key, windows and `FETCH` are refused because they look at rows of other shards.

- Joins of two sharded tables that are not co-partitioned are refused, and so are windows without the split key in `PARTITION BY`, or with possible ties.

`substrait-check --shard {"plan", "sharded", "keys", "unique", "float_order"}` returns the partial and combining plans in Lean's written form. It also says whether the result is proved, and gives the split doubles where their bound is read (`float_bounds`). Otherwise it exits with code 5 and the reason. The schema of `__partials` is trusted.

`sverify.partition.split` and `run_sharded(plan, shards, broadcast=…, keys=…, unique=…, reproducible=…)` run the shards on Polars in parallel threads. [run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) checks split keys and [unique](../reference/unique.md#sverify.unique) columns on the data before relying on them (`check_keys`, `check_unique`). It compares doubles by their bits, as the checker does. `tests/test_partition.py` compares the sharded result with the whole on random data and random splits.

On one machine, a grouped aggregate over 10⁶ rows in 8 shards takes 157 ms against 112 ms in one Polars run (0.7×). Polars already parallelises a single query, and the threads share the GIL in the Python glue. Sharding pays off where the data is already stored apart: Delta/Iceberg partitions processed where they are stored, several engines or warehouses, or incremental maintenance of one partition at a time.


# 3. Constraint-based semantic rewrites

Snowflake does not enforce PK, FK or UNIQUE constraints on standard tables. It enforces only NOT NULL and CHECK. Its optimizer eliminates joins only for constraints marked `RELY`, which the user asserts and does not check ([Snowflake's constraints](https://docs.snowflake.com/en/sql-reference/constraints-overview)). BigQuery's PK/FK constraints are unenforced, and its optimizer uses them to eliminate and reorder joins ([BigQuery's keys](https://docs.cloud.google.com/bigquery/docs/primary-foreign-keys)). Databricks' are informational (`RELY` again, [Databricks' constraints](https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-ddl-create-table-constraint)), and Spark itself has none. DuckDB enforces PK, UNIQUE and FK ([DuckDB's constraints](https://duckdb.org/docs/stable/sql/constraints)). Polars has no constraints. Sverify's contracts are checked at ingestion or proved through composition, so each rewrite below rests on facts that sverify knows hold:

- Join elimination. Take `R ⋈ S` on a condition that determines a key of `S` (`Keys.determines`), so each left row has at most one partner. A left join then gives exactly one row per left row, and so does an inner join on a NOT NULL foreign key (`sv.references`, as in the outer-to-inner conversion below). When an emit, a projection or an aggregate above reads no column of `S`, the join is removed (`Rel.joinElim`, `flatMap_single`, `aggregateEval_map`).
- DISTINCT elimination. If `Rel.keys` proves any key of `r`, its rows are pairwise distinct and `DISTINCT r` is `r` (`dedup_of_nodup`). The same goes for a `GROUP BY` without measures whose grouping expressions contain a key's columns (it becomes a projection), and for `fn(DISTINCT x)` when `x` alone is a key (`COUNT(DISTINCT id)` becomes `COUNT(id)`).

`Rel.optimize` (`analysis/Sverify/Analysis/Semantic.lean`) applies the rewrites bottom-up. It decides each one from the analyses of the already rewritten inputs. `Rel.optimize_sound` proves that on data meeting the preconditions, the result is well formed and has the same arity. It also gives the same list of rows: the same bag, in the same order. `substrait-check --contract` reports the rewritten plan as `optimized`, in Lean's written form, with the names of the rules applied ([rewrites](../reference/Report.rewrites.md#sverify.Report.rewrites)). `report.rewrites.rules` gives their ids, such as `distinct_key`. A run takes the rewrite only where the gate below lets it ([When an engine runs a rewrite](#when-an-engine-runs-a-rewrite)). - Outer-to-inner join conversion. A filter above a left join that is never TRUE on a padded row (`Expr.absD` with the right columns NULL) turns it into an inner join; engines do this case too. With a foreign key and NOT NULL, every left row matches, so the conversion holds without a filter. `sv.references(col, to=...)` declares the foreign key (`ForeignKeys.Hold`), checked on the data like [unique](../reference/unique.md#sverify.unique). `Rel.origin` follows the join column back to a table column and `Rel.cover` checks that the right side keeps every value of the referenced one. The inner join is in the incremental fragment (`--delta`), which excludes left joins. Incremental views do not take [references](../reference/references.md#sverify.references) preconditions yet: they would have to check deletes from the referenced table. - Filters implied by CHECK constraints. If `Expr.absD` shows the condition certainly TRUE on the input's abstract rows (`AVal.certainlyTrue`, as for a postcondition), `filter r c` is `r`. If it shows the condition never TRUE (`tt = false`), the condition becomes `FALSE`, and the input gives the empty result its column types. Either rewrite applies only where evaluating the condition raises on no row (`Rel.condSafe`, [\#4469](https://github.com/AlexanderNenninger/sverify/issues/4469)): `a + 1 > 1` stays where `a + 1` may overflow. This composes: a downstream re-check of an upstream guarantee disappears (`test_composed_pipeline_drops_the_downstream_check`). - GROUP BY simplification through functional dependencies. `Rel.fds` derives dependencies: input keys and aggregate groups determine every column, equalities in filters and inner joins and copied columns determine each other, and they follow emits, projections and joins (`Rel.fds_sound`; the same dependencies give `Rel.keys` its keys, `analysis/Sverify/Analysis/FunctionalDeps.lean`). `Rel.fdAgg` drops each grouping column that the closure of the others determines and carries it through `MIN`, which is the group's one value, NULL included (`Measure.eval_min_const`). The groups stay the same (`dedup_parallel`), so the result is the same list of rows. It is off by default. On 10⁶ line items through a TPC-H Q3-style `GROUP BY l_orderkey, o_date, o_prio` after a join on the order key, the rewrite is slower on DuckDB and gains nothing beyond the spread on Polars and Spark (the table below, \#3840). The engines hash a few more key columns more cheaply than they compute the `MIN`s. The rewrite may pay off on engines with costly wide hash keys or spilling, which is not measured here. - Eager aggregation below joins (for joins on a key). Take a `GROUP BY` of left columns over `R ⋈ S`, where the condition determines a key of `S` (so each left row has at most one partner, `Rel.partners_le_one`) and reads only left columns that are grouped (so the rows of a group all have a partner or none). Then `R` is aggregated first and the groups are joined with `S` (`Rel.eagerAgg`): the join keeps or drops whole groups (`aggregateEval_filter`, `dedup_filter_map`). No scaling of `COUNT` or `SUM` is needed, since every multiplicity is 0 or 1. The general case, without a key, needs measures scaled by match counts (`AggFn.combine_apply` in `Partition.lean`) and is not done. It is off by default: the gain depends on how many left rows have no partner and how far the grouping shrinks the left side, and no contract states either. Where a foreign key gives every left row a partner, join elimination fires first and removes the join, so eager aggregation runs only where the join may drop left rows. There it aggregates the rows the join would have dropped. On 10⁶ line items without a foreign key ([\#3938](https://github.com/AlexanderNenninger/sverify/issues/3938)), it gains where every line item has an order (1.65× on Polars and 1.37× on DuckDB over 2.5 × 10⁵ groups), and loses where one in ten has one: 0.28× on Polars, 0.37× on DuckDB and 0.73× on Spark, far beyond the spread. With no cost model it can't tell the two apart, so it stays off. It also keeps no `Rel.Small` bound on the rows it aggregates (`Rule.keepsSmall`), so the plan to run never takes it.


## When an engine runs a rewrite

Every rule above is proved for every plan (`Rel.optimize_sound`), and `report.rewrites.rules` names the rules the checker applied. An engine runs the rewrite in place of the plan as written only where its rule is on and every check of `Request.runPlanIn` passes (`SubstraitLean/RunPlan.lean`, \#1787). This is the gate. Its checks are these, in order, each with the code `report.rewrites.gate` names it by where it fails:

- [profile](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.profile): the request is under the portable semantics;
- `no_rewrite`: a rule that is on fired;
- [rows](../reference/io.Fact.md#sverify.io.Fact.rows): the rewrite refines the plan, up to the order of rows for a `multiset` observation, exactly under an `ORDER BY` otherwise;
- [issues](../reference/types.Route.md#sverify.types.Route.issues): neither plan has an issue;
- `guard_free`: the rewrite stays guard-free where the plan is;
- `near`: no double or open measure occurs where the observation compares doubles within a bound; each engine also asks its own table, and runs the plan as written where that table leaves the portable profile (the run's `"near"`);
- `closed`: the rewrite decomposes no measure the plan keeps whole;
- [reads](../reference/io.Storage.md#sverify.io.Storage.reads) and `functions`: the rewrite reads no option and calls no function that the plan does not;
- `written`: the rewrite reads back as itself from the JSON an engine runs (#4260).

`Same` equates the portable profile's results and says nothing of where a plan raises. So a rule that drops a part of the plan that may raise keeps the plan as written (#2006). An unused join input with an [assumed](../reference/types.Issue.md#sverify.types.Issue.assumed) overflow is such a part. The report names the check that kept the plan as written (`rewrites.gate`), and `check_run_plan_sound` proves the rest. On an engine's model the statement is `verified_holds_run_plan_duckdb`, `_polars` or `_spark`.

[Report.run](../reference/Report.run.md#sverify.Report.run) takes the rewrite on the translated and transfer routes (`routes.RUNS_REWRITE`). On those routes it checked the preconditions on its data (`check_requires=True`, the default), and every rewrite rests on them. So `run(check_requires=False)` takes the plan as written (ruling 150). So does [Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql), which cannot see the data its SQL runs on: a rewrite is taken by default exactly where its preconditions are checked on the data (ruling 426).

The report says which plan an engine ran. `report.rewrites.gate` names the checker's gate (`rewrites.gate` in the report's JSON). `report.rewrites.runs` names the engine's own: `"route"`, `"unchecked"`, `"near"`, `"optimize"` or `"writer"`. `"near"` is the per-engine half of the checker's `near` gate (ruling 494): an engine runs the rewrite only where its own table agrees with the portable profile at every option both plans read, besides those only doubles read. An engine without a profile runs the plan as written. [Proved rewrites](../examples/how-to-rewrites.md) shows how to read both and how to turn the rewrite off per run. A native route runs the plan as written, so that the SQL stays the user's: "No, we want to reproduce the user-written SQL closely" (maintainer, 2026-11-20, ruling 217).

A rule is on by default only with a measured gain on one engine, in run time or written SQL, and no loss beyond the bench's run-to-run spread on DuckDB, Polars and Spark. Snowflake was not measured.

`python/scripts/bench/bench_optimizations.py 1000000 rules` measured each rule on homelab: 12 cores, 10⁶ rows, the median of 7 runs. Each cell is as written / rewritten. The brackets hold the spread of the slower side, (max − min) / median. Spark times the query over views registered once. The Default column is the `on` field that `substrait-check --rules` prints, and `tests/test_run_plan.py` checks the two agree. Ruling 150 turned seven rules on. A later bench with a median below 1 beyond the spread on DuckDB, Polars or Spark turns a rule off again. The other rules stay reachable through the request's `"rules"`. The four off rules were measured again for [\#3840](https://github.com/AlexanderNenninger/sverify/issues/3840), with the median of 15 runs; that issue has both sides' spreads. The rule for a filter the contract rules out was measured again too, for [\#5339](https://github.com/AlexanderNenninger/sverify/issues/5339), since it keeps its input under `FALSE`. Eager aggregation's row is its worst of six cases, one in ten line items matched over 2.5 × 10⁵ groups, from the 15-run bench of [\#3938](https://github.com/AlexanderNenninger/sverify/issues/3938), which has all six with their interquartile ranges.

| Rule | Default | Polars | DuckDB | Spark | Written SQL | Why |
|----|----|----|----|----|----|----|
| filter implied by the contract | on | 2.1× (±77 %) | 1.15× (±21 %) | 1.20× (±23 %) | 244 → 122 | gain |
| filter the contract rules out | on | 1.4× (±61 %) | 1.6× (±31 %) | 6.3× (±123 %) | 238 → 214 | gain |
| left join under a filter rejecting NULLs | off | 0.74× (±71 %) | 1.09× (±33 %) | 1.09× (±37 %) | 385 → 386 | off: no gain beyond the spread; the engines already join inner |
| left join on a foreign key | off | 0.95× (±35 %) | 0.82× (±42 %) | 0.97× (±68 %) | 365 → 366 | off: no gain beyond the spread |
| DISTINCT on a key | on | 423× (±13 %) | 2.6× (±38 %) | 1.27× (±23 %) | 227 → 122 | gain |
| GROUP BY a key | on | 12.6× (±26 %) | 2.5× (±16 %) | 1.01× (±31 %) | 276 → 301 | gain |
| DISTINCT aggregate of a key | on | 8.2× (±19 %) | 3.7× (±48 %) | 1.28× (±39 %) | 244 → 235 | gain |
| join on a foreign key, no column used | on | 106× (±18 %) | 4.0× (±55 %) | 1.30× (±36 %) | 364 → 172 | gain |
| left join on a key, no column used | on | 119× (±21 %) | 4.0× (±41 %) | 1.14× (±28 %) | 363 → 172 | gain |
| GROUP BY columns that others determine | off | 1.15× (±111 %) | 0.63× (±31 %) | 0.95× (±87 %) | 843 → 922 | off: slower on DuckDB |
| aggregate below a join on a key | off | 0.28× (±55 %) | 0.37× (±34 %) | 0.73× (±34 %) | 685 → 772 | off: slower where the join drops most rows |


# 4. Partition and file pruning

`sverify.io` reads Delta and Iceberg with per-file statistics. `TableFormat.lean` proves that statistics bound a file's rows (`stats_table`, `stats_bounds`). A source can take a condition: `DeltaSource(uri, where=...)` or `IcebergSource(catalog, name, where=...)`. Such a source reads the rows on which the condition is TRUE, and skips the data files whose statistics rule it out. `analysis/Sverify/Analysis/Pruning.lean` proves the criterion:

- Shard the source by data file. A skipped file's shard holds no row on which the condition is TRUE, so dropping it leaves a sharding of the same tables (`Sharding.prune`), and every plan linear in the source gives the same rows from the files read (`Rel.eval_pruned`, from `Rel.eval_sharded`). `prune_sound` gives the rows in order.
- A file is skipped when the abstract value of the condition on the file's statistics cannot be TRUE (`stats_prune`, from `Expr.abs_sound`). `sverify.io` asks the contract checker, which proves "the condition is not TRUE" from the same facts (`contract_sound`) and also follows conjunctions and disjunctions through `refine`.
- NULL counts: a column is NULL-free only where the NULL count is 0, and a file whose NULL count equals its row count holds only NULLs (`ColStats.aval`). With deletion vectors or delete files the statistics describe a superset of the rows, which keeps them correct.
- NaN: writers leave NaN out of a double column's minimum and maximum. NaN is the greatest code, so the minimum still bounds the column, and the maximum only where the file counts no NaN (`DoubleStats.colStats_correct`). Delta and pyiceberg count no NaN, so their double maxima are not used, and a file with maximum `1.0` and a NaN row is read for `x > 100` ([test](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_io_pruning.py)).
- Truncated strings: Delta and Iceberg may keep a prefix of a string bound (pyiceberg keeps 16 characters and increments the last one of a maximum). Every value is at least the minimum, and every value cut to the maximum's length is at most the maximum, whichever convention the writer follows (`StrStats.Correct`). From that, `StrStats.mayTrue` decides `=`, `<`, `<=`, `>`, `>=`, `IN`, `AND` and `OR` of string columns and literals (`strPrune_sound`). `str_may_true` in `sverify.io` mirrors it, and a Hypothesis test checks it on truncated bounds.

Engines prune too. For `amount * 2 > 100`, pyarrow's statistics pushdown keeps every file, and sverify skips those with `amount <= 50` (`test_where_skips_files_the_reader_would_scan` in `test_io_delta.py`, `test_iceberg_where_skips_files_the_reader_would_scan` in `test_io_pruning.py`). An Iceberg refresh skips appended files the same way.

A view can also imply a predicate on a base table that the query does not state. Engines do not derive such predicates. With `o.ts >= c.since` in a join of orders and customers, and `since >= DATE '2026-01-01'` among the customers' preconditions, only orders from 2026 on can reach the result. `Rel.need` (`analysis/Sverify/Analysis/Implied.lean`) finds such predicates. It pushes a demand down the plan through filters, emits, projections, unions and inner joins. At a join, it refines the join condition and the demand on the other input's abstract values (`Rel.aeval`), carrying bounds across comparisons of two columns (`geTransfer`). Under an aggregate, a window, a left join or a `FETCH` it derives no predicate. `Rel.need_eval` proves that the view gives the same result on any table that agrees with the original on the rows passing the predicate (`SameOn`). So a node's Delta or Iceberg source reads only those rows, adds the predicate to its [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where), and skips the files whose statistics rule it out (`test_a_predicate_the_view_implies_prunes_files` in `test_io_pruning.py`). File statistics change between versions, so no predicate rests on them.

`Rel.need_eval` assumes that every row of every table meets the facts the predicate rests on: a source's own condition, Delta CHECK constraints and the preconditions. A source with preconditions of its own is therefore read whole, and they are checked on every row, unless its condition or a CHECK proves them. In the example, the customers are read whole and the orders, which have no precondition, are pruned ([\#5898](https://github.com/AlexanderNenninger/sverify/issues/5898)). A CHECK that is dropped while a job runs is not noticed yet ([\#5710](https://github.com/AlexanderNenninger/sverify/issues/5710)). A `NOT NULL` can be dropped too, and proves no precondition here.


# 5. View matching and shared subplans

Pipelines often recompute the same subplan, such as one filtered fact table feeding several aggregates. The checker could find subplans equal up to `≈ᵣ` (canonical forms from `Rewrites.lean` and `Terms.lean`), compute them once, and answer a query from a materialised view when the query is a filter or projection of it. Incremental views (what a node's [refresh](../reference/Node.refresh.md#sverify.Node.refresh) maintains) are the natural targets. This needs a decision procedure for plan containment beyond syntactic equality, so it comes after the items above.


# 6. Incremental maintenance

A node's [refresh](../reference/Node.refresh.md#sverify.Node.refresh) maintains filters, projections, inner and cross joins and `UNION ALL` from the changes to their inputs. It uses delta rules that Lean theorems prove over Z-sets, bags whose rows carry integer weights (`Rel.incremental_sound` in [`analysis/Sverify/Analysis/Incremental.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Incremental.lean)). Further delta rules cover operators that are not linear:

- `COUNT` and integer `SUM` per group, and `DISTINCT` ([`analysis/Sverify/Analysis/IncrementalAgg.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/IncrementalAgg.lean), [`sverify._linear`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/_linear.py));
- exact `SUM` and `AVG`, `MIN` and `MAX` per group ([`analysis/Sverify/Analysis/IncrementalMinMax.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/IncrementalMinMax.lean));
- semi and anti joins ([`analysis/Sverify/Analysis/IncrementalSemi.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/IncrementalSemi.lean), [`sverify._semi`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/_semi.py)).

`COUNT` and `SUM` per group are linear over Z-sets: each is a sum of a row's value times its weight. So a view that ends in such an aggregate keeps a state beside its rows, one row per group. A state row holds the group's keys and its number of input rows. For each measure it also holds the number of values the measure adds up, and their exact sum. Those values are the rows that pass the measure's `FILTER`, with a non-NULL argument.

A batch adds each changed row's contribution to the state of its group. The view's rows of the groups the batch touches are finished from the new state. `COUNT` is the number of values. `SUM` is NULL without values, and the sum otherwise. A group is in the view while it has rows, so groups appear when their row count leaves 0 and disappear when it returns to 0. `DISTINCT` is the same with every column a key and no measures: a count per row, and a row is in the view while its count is positive.

Lean theorems prove that the old state plus the state of the change finishes to an aggregate of the new input the portable semantics allows, with the groups that appear and disappear (`LinearAgg.aggregate_maintained`), and the same for `DISTINCT` (`LinearAgg.distinct_maintained`). The state keeps one row per class of keys equal up to `-0.0` and the NaN's sign. The theorems are about the class's canonical key, which for the zeros is `0.0`. DuckDB may keep `-0.0` ([duckdb-float-signs](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-signs.json)), and sverify takes the two as one value. The change only needs the right weights, so a change feed that deletes and re-inserts a row is fine (`ChangeFeed`). The maintenance reads the change of the aggregate's input and the touched groups' state. Computing that change reads a source table only where the input joins it: a change on one side is joined with the other side. Touched-group recompute (`TouchedGroups.touched_sound`) scans the input for the groups a batch touches.

An integer `SUM` that may leave 64 bits is assumed to fit and checked on the data while the job runs (`Report.assumed`). The maintained sum is the exact sum of the group's values. A batch's contributions, each a value times its weight, are multiplied and added up at 38 digits, so one of them may leave 64 bits. The group's new sum is then narrowed to 64 bits, which raises when it doesn't fit, so the check is the same as on a full recompute.

`SUM` and `AVG` of doubles keep an exact state: the count, the exact sum of the values (an integer in units of `2⁻¹⁰⁷⁴`, which every finite double is a multiple of) and the counts of NaN, `+∞` and `-∞` among them. A batch adds each changed row's value times its weight to the state. The view's value is the exact sum rounded once, `floatSumCR`. A Lean theorem proves that after any sequence of batches the state finishes to the aggregate of the current rows (`LinearAgg.fsum_no_drift` in [`analysis/Sverify/Analysis/IncrementalFloat.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/IncrementalFloat.lean)): a delete cancels its insert exactly. Over 1,000 batches of the prototype (`python -m sverify_dev.ivm_float_sum`), a running double sum was off in 17,226 of 18,432 group results, the worst by 9.4·10¹⁴ ulps.

The engine keeps the exact integer itself, in limbs. A finite double is `m · 2^(p - 1074)`, and `m · 2^(p mod 32)` adds to limb `p div 32` of the group. A limb is a `DECIMAL(38,0)` row of the group state. The checked `contrib` and [merge](../reference/engines.Store.md#sverify.engines.Store.merge) plans add the limbs up per group with the engine's `SUM` (#1447). Python reads back the limbs of the touched groups only and rounds them once ([what is trusted](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md#what-is-trusted)). A group keeps 1 to 2 limbs for `Σx` and 3 to 5 for `Σx²` on typical data. The state is rebuilt from the inputs when a job starts. That takes 1.8 s for 10⁷ rows in 1,000 groups once the checker's answer on the plans is cached, and 8.2 s the first time (`sverify_dev.ivm_float_sum --init 10000000`, DuckDB, homelab).

`VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR` of doubles keep their exact moments the same way: the count, `Σx`, `Σx²`, and for pairs `Σy`, `Σxy`, `Σy²`, with the counts of NaN and infinities. From these the view's value is the portable profile's: the exact moments rounded once (`varState_sound`, `covState_sound`, `corrState_sound`, and `LinearAgg.no_drift` for every batch sequence).

A `SUM` or `AVG` of `FLOAT` (single precision), a variance of anything but `DOUBLE`, or any of these beside a `MIN` or `MAX` recomputes the touched groups.

With retention ([arrives_within](../reference/arrives_within.md#sverify.arrives_within)), the state drops the groups of the retired buckets along with the view's rows. The contributions to final buckets are left out: an admissible batch changes none of them, and a source's expiry deletes only their rows (`Retention.expiry_sound`).

A view is maintained this way when it ends in such an aggregate or `DISTINCT`, under filters, projections and sorts of its rows that keep the keys, and the aggregate's input has delta rules. [status()](../reference/Node.status.md#sverify.Node.status) reports it as maintained, like a view with delta rules. The tests ([`test_linear.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_linear.py)) compare every refresh with a full recompute over random change streams on DuckDB and Polars.

`AVG` of exact types is a `SUM`, a `COUNT` and a division. In the model, a `DECIMAL` `AVG` is an aggregate of the `SUM` and the `COUNT`, with a projection that divides them at four more decimal places (`Parse.decimalAvgs`). So the state of `SUM` maintains it. The view divides the group's sum by its count when it finishes the row, with the same `sverify_decimal_div` that a full recompute runs. A projection of a maintained aggregate that keeps its keys is maintained (`ExtremeAgg.map_maintained`). A `DECIMAL` `SUM` keeps its sum at the type of the full `SUM`, ten more digits, so it raises where a full recompute does. An integer `AVG` with an integer result (`AggFn.iavg`) finishes from the same state as `SUM / COUNT` truncated (`ExtremeAgg.finish_iavg`). Ibis types `mean()` of integers as a double, which is left to touched-group recompute.

`MIN` and `MAX` are linear under inserts: the `MIN` of a group's old values and the inserted ones is the `MIN` of the two (`minMax_combine`). When a group's extreme is deleted, though, the state does not hold the next one. So the state keeps each `MIN` or `MAX` measure's extreme beside the counts and sums. A batch merges the groups it only inserts into. It recomputes the groups it deletes from out of the new input, with a semi-join on their keys, as touched-group recompute does. A Lean theorem proves the result is an aggregate of the new input the portable semantics allows, for any mix of `COUNT`, integer or decimal `SUM`, `MIN` and `MAX` (`ExtremeAgg.extreme_maintained`). While a job runs, a batch that only inserts into a time-series rollup of one table is merged without reading that table. Two cases recompute the touched groups instead: a `MIN` or `MAX` beside a `SUM`, `AVG` or statistical aggregate of doubles, and a `MIN` or `MAX` of a column that is never NULL.

A semi join keeps the left rows with a match on the right, and an anti join those without. Whether a left row has a match is whether the weight of the right rows that match it is positive, and that weight is linear in the right side. So a view that ends in a semi or anti join on equal keys keeps a count of the right rows per key (rows with a NULL key match nothing), and a batch changes the view by

- the left side's change, kept where the new counts keep it;
- the old left rows of the keys whose count leaves 0, which a semi join emits and an anti join retracts;
- the old left rows of the keys whose count returns to 0, the other way round.

Lean theorems prove that the old view plus this change has the weights of the new view, for any join condition (`SemiDelta.semi_maintained`), and that the count of an equi-join only depends on the left row's key (`SemiDelta.matchCount_by_key`). Once the changes of both sides are known, the right side isn't read, and the left side only for the keys whose count crosses 0. A side that is itself a join reads its tables to compute its change. The filters and projections above the join pass the weights through. A condition other than equal keys, or a key that is a double, is recomputed and diffed. The tests ([`test_semi.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_semi.py)) compare every refresh with a full recompute over random change streams on both sides, on DuckDB and Polars.

A failed commit leaves the state of every view as it was, the counts per key and the extremes included: the commit swaps them in with the rest, and puts them back on any error ([`test_io_delta.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_io_delta.py)).

A window of aggregates over bounded RANGE frames of one time column (`sverify._touched.Framed`) is maintained by recomputing the rows near the change. A window row depends only on the rows of its partition whose time lies in its frame (`TouchedFrames.outRow_local` in [`analysis/Sverify/Analysis/TouchedFrames.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/TouchedFrames.lean)). Take frames from [start](../reference/types.SourceRefresh.md#sverify.types.SourceRefresh.start) to [end](../reference/types.SourceRefresh.md#sverify.types.SourceRefresh.end) around each row, with `start ≤ 0 ≤ end`, and a batch whose changed rows lie in the touched partitions at times `[t0, t1]`. The output rows outside `[t0 - end, t1 - start]` keep their values. The rows inside come out the same from the input narrowed to the touched partitions and the times `[t0 - end + start, t1 - start + end]` (`TouchedFrames.framed_batch`). Like the touched partitions (`TouchedGroups.touched_window_sound`), it needs no two input rows tied on the partition and time columns. The tests ([`test_touched_frames.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_touched_frames.py)) compare every refresh with a full recompute, duplicate and NULL times included.

These have no delta rule yet, tracked in [issue \#248](https://github.com/AlexanderNenninger/sverify/issues/248):

- global aggregates (no `GROUP BY`), one output row even on an empty input;
- left joins, which retract their NULL-padded rows when a match arrives;
- windows.
