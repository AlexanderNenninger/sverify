# Float error bounds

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

Doubles round. Sverify models them exactly where it can: comparisons, `MIN` and `MAX`. It computes `+ − × ÷` as the exact result rounded once ([double arithmetic](../semantics/portable-semantics.md#floating-point)), and `pow`, `log` and the other libm functions with Lean's native `Float`. Proved error bounds cover the aggregates that add up doubles: `SUM`, `AVG`, `VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR`.


# Where the proofs live

The proofs are in a separate Lake package, [`float-bounds/`](https://github.com/AlexanderNenninger/sverify/tree/main/float-bounds), that depends on Mathlib (`v4.35.0`, the tag for the repository's toolchain). The core package `SubstraitLean` stays free of Mathlib, so its build, CI cache and toolchain pin are unchanged. CI's `float-bounds` job builds the package with Mathlib's prebuilt oleans, and `poe check-float-bounds` does the same locally. The package is not part of `poe qa`, because of the Mathlib download.

The core cross-references the bound formulas to the proofs here. It proves the arithmetic ones itself (`core/Sverify/Core/FloatArith.lean`). `FloatCode.exp_fin` stays a trusted fact, next to the core's other trust in native `Float` (`core/Sverify/Core/Float.lean`).


# Rounding model

[`Model.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Model.lean) states the standard model of rounding (Higham, *Accuracy and Stability of Numerical Algorithms*, §2.1) with its underflow term. Without overflow, a rounded result is the exact one `z` up to

    |fl(z) − z| ≤ u · (|z| + tiny),   u = 2⁻⁵³, tiny = 2⁻¹⁰²²,

where `u · tiny = 2⁻¹⁰⁷⁵` is half the spacing of the subnormals. Without that term, no rounding meets the model: `2⁻¹⁰⁸⁰` rounds to `0` or `2⁻¹⁰⁷⁴`. Rounding also keeps the sign of a result, as rounding to nearest does. `StdModel` is a structure that theorems take as a hypothesis. `γ n = n·u / (1 − n·u)` bounds the relative error of `n` roundings.

[`Link.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Link.lean) states the trusted link to Lean's `Float`, `NativeLink`. It says that addition, subtraction, multiplication, division and square root of finite doubles round as one `StdModel` does. These operations also give a finite double when the exact result is at most the largest finite double. This is IEEE 754 binary64 with round to nearest. `NativeLink` is a hypothesis, like `Impl.Faithful` in `analysis/Sverify/Analysis/Guards.lean`.

`native_sum_error` and `native_avg_error` apply the bounds below to a fold of native doubles, `xs.foldl (· + ·) 0`, which is what `floatSum` computes. Since Lean 4.35, `Float` has a logical model in the kernel (`Init/Data/Float/Model`). The link could be proved from that model once Lean has lemmas about it.


# `SUM` and `AVG`

[`Sum.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Sum.lean) proves these bounds, with `mag xs = Σ (|xᵢ| + tiny)`:

| Theorem | Bound |
|----|----|
| `sum_error` | `\|Σ̃ xs − Σ xs\| ≤ γ n · mag xs` |
| `sharded_error` | `k` shards of at most `m` values, added in two phases: `γ (m + k) · (mag xs + k · tiny)` |
| `avg_error` | the mean: `γ (n + 2) · mag xs / n` |
| `sharded_avg_error` | the sharded mean: `γ (m + k + 2) · (mag xs + k · tiny) / n` |
| `sum_error_of_bound`, `avg_error_of_bound` | with every `\|xᵢ\| ≤ B`: `γ n · n · (B + tiny)` and `γ (n + 2) · (B + tiny)` |

Each assumes that no partial result overflows. The assumption is a condition on the exact values, `(1 + γ) · mag xs ≤ maxFinite`. Together with `sum_error`, `sharded_error` bounds how far a sharded sum is from the sequential one.

[`Core.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Core.lean) proves the bounds of the sequential sum in the integer form the contract checker uses, where a value `x` is scaled to `x · 2¹⁰⁷⁴` (`core_sum`, `core_avg`). Take `n ≤ N` values in `[lo, hi]`, with `N ≤ 2³²` and `|x| ≤ 2⁴⁰⁰`. Their sum lies in `[min(lo, N·lo) − τ, max(hi, N·hi) + τ]`, and their mean in `[lo − τ', hi + τ']`. Here `τ = sumTolScaled N Bs / 2¹⁰⁷⁴` and `τ' = avgTolScaled N Bs / 2¹⁰⁷⁴` round the bounds above up.

The tolerances `τ` and `τ'` allow for the decoding of codes with more than 53 significant bits (`Decoded`). `core_sign` keeps signs exact: a `SUM` or `AVG` of values `≥ 0` is `≥ 0`.


# Sharded `SUM` and `AVG`

`--shard` with `float_order="any"` adds each shard's doubles first, then the partial sums (`floatPartial`, `floatCombine` in `analysis/Sverify/Analysis/Partition.lean`). So does [sverify.engines.run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) with a `reproducible=` that accepts a tolerance on doubles. The portable semantics adds all the doubles in one pass. [`Shard.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Shard.lean) bounds the difference from what the partial rows report:

| Theorem | Bound |
|----|----|
| `sharded_near` | two phases against one pass over the same `n` values in any order: `(γ (m + k) + γ n) · (mag xs + k · tiny)` |
| `sharded_avg_near` | the same for the means: `(γ (m + k + 2) + γ (n + 2)) · (mag xs + k · tiny) / n` |
| `mag_le_absSum`, `mag_flatten_le` | the shards' rounded `SUM(\|x\|)`s, adding up to `A`, bound the magnitude: `(1 − γ m) · mag xs ≤ A + n · tiny` |
| `shardTol_le`, `shardAvgTol_le` | both bounds with `mag xs ≤ (A + n · tiny) / (1 − γ m)`, scaled by `2¹⁰⁷⁴` and rounded up: `shardTolScaled n m k As`, `shardAvgTolScaled` |
| `core_shard_sum`, `core_shard_avg` | the same in the core's integer form, for codes of magnitude at most `Bs` with `n ≤ 2³²` and `n (Bs + 2·2⁵²) ≤ 2²⁰⁹⁶` |
| `sharded_near_of_bound`, `sharded_avg_near_of_bound` | before running, with at most `N` values, each `\|x\| ≤ B`, in at most `k` shards: `(γ (N + k) + γ N) · (N (B + tiny) + k · tiny)` and `(γ (N + k + 2) + γ (N + 2)) · (B + tiny + k · tiny)` |

Each shard reports `SUM(|x|)`, `COUNT(x)` and `MAX(|x|)` per split double (`floatBoundParts`). These columns come after the columns `floatCombine` reads. The counts give `n`, `m` and `k`, and the `SUM(|x|)`s give `A`. The `MAX(|x|)`s show the values far from overflow. Together they bound an engine's own two-phase sum.

The core proves Lean's own split on integers, without axioms (`twoPhaseSum_near`, `twoPhaseAvg_near` in `Partition.lean`). The mean uses `FloatCode.div_scaled_err` for its division. `floatSplit_sum` and `floatSplit_avg` apply these lemmas to a group's shards. They compare `floatPartial`'s `SUM` and `COUNT`, combined as `floatCombine` combines them, against the measure on the whole group. `absPart_eval` says what the `SUM(|x|)` column holds.

`run_sharded(..., tolerance=True)` computes the bound per group from the partial rows, with exact rationals. `sverify.partition.apriori_tolerance` gives the bound before running, from a row cap and a bound on `|x|`. A bounded column is a plain copy of a split `SUM` or `AVG`, and an expression of one gets no bound. A `HAVING` that reads one may keep a group near its threshold that the portable semantics drops ([Sharded.rows_exact](../reference/engines.Sharded.md#sverify.engines.Sharded.rows_exact)). The bound is about the two-phase plan as Lean evaluates it, with each shard adding its values in one pass.


# `VARIANCE`, `STDDEV`, `COVAR` and `CORR`

Engines compute the co-moment `C = Σ (xᵢ − x̄)(yᵢ − ȳ)` with different algorithms, and none documents which. The variance is the case `y = x`. The bounds assume no particular algorithm. Each of the three common algorithms is within the same, generous bound

    |Ĉ − C| ≤ 64 · n² · u · B²

for `n ≤ 2³²` pairs, all at most `B` in magnitude, with `2⁻⁵⁰⁰ ≤ B ≤ 2⁴⁰⁰` (`Scale`; raising `B` is always allowed):

| Algorithm | Theorem | Used by |
|----|----|----|
| Two-pass: the means, then `Σ (xᵢ − x̄)(yᵢ − ȳ)` added in order | `twoPass_error` ([`TwoPass.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/TwoPass.lean)) | Lean's reference (`sqDevSum`, `coDevSum`) |
| Textbook: `Σxy − Σx · Σy / n` | `textbook_error` ([`Textbook.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Textbook.lean)) | the weakest, absolute error `O(n · u · Σx²)` |
| Welford's update and Chan's merge, in any tree | `plan_good` ([`Welford.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Welford.lean)) | DuckDB and Spark, each in its order of operations |

`64 · n² · u · B²` is of the form `γ_{cn} · Σxᵢ²` with `Σxᵢ² ≤ n · B²`. If an engine ever pins its algorithm, a tighter bound for that algorithm can come later.

[`Variance.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Variance.lean) derives the results from any co-moment within `E` of `C`:

- `VAR_*` and `COVAR_*` divide by `d = n` or `n − 1`. The result is within `E / d + 3u · Cm / d` of `C / d`, where `|C| ≤ Cm` (`covar_error`).
- `STDDEV_*` is the square root of a variance within `E`. It is within `√E + u · (√V + √E + tiny)`, and at most `(1 + u)·√W + u · tiny` for any upper bound `W` of the variance (`stddev_error`, `stddev_le`).
- `CORR` is at most `1 + 3E/L + 8u` in magnitude when the co-moments of both sides are at least `L ≥ 8E` (`corr_le`; Cauchy-Schwarz, `sq_comoment_le`). Without such a lower bound, `CORR` can be any double. With `Sxx` or `Syy` near `0`, `C / √(Sxx · Syy)` divides rounding errors by almost nothing. The written query raises "overflow to infinity" where an engine's sums of squares can lose their digits or overflow. That is where a side is not constant and its spread (the largest value minus the smallest), or the product of the two spreads, is below 2⁻⁴⁸⁰ (about 3e-145) or above 2⁴⁶⁸ (about 8e140), or a spread overflows. For two sides of equal spread that is below about 6e-73 or above about 3e70. The spreads are read from the data, never from the engine's value, so the query raises near the edges also where an engine would have been right. Inside the range the value can still lose digits where the values are large next to their spread (about 1e16 beside a spread of 4), and the model then allows any double: the bound above decides how close the value is. For a constant side the value is NULL ([\#5191](https://github.com/AlexanderNenninger/sverify/issues/5191)).


# In contracts

The contract checker uses theorems about the portable profile's correctly rounded sum (`floatSumCR_mem`, `floatAvgCR_mem` and `floatSumCR_sign` in `core/Sverify/Core/FloatExact.lean`). Their tolerances, `FloatCode.sumTolScaled` and `avgTolScaled`, are defined there as here. `core_sum`, `core_avg` and `core_sign` prove the same bounds here for the sequential sum. The bounds cost a few integer operations per measure.

- Signs are exact: a `SUM` or `AVG` of doubles `≥ 0` is `≥ 0`, and of doubles `≤ 0` is `≤ 0`.

- The portable semantics rounds the exact sum or mean once, and rounding is monotone. So an `AVG` of finite doubles in `[lo, hi]` lies in `[lo, hi]` rounded, which is `[lo, hi]` itself where `lo` and `hi` are doubles. The mean of `cpu` in `[0, 100]` is in `[0, 100]` (`crBound`, `crBound_sound`, `FloatCode.ofExactDiv_mul`). A mean needs no row count.

- A `SUM` needs one. `sv.max_rows(n)` in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) caps an input. The cap is checked on the data (`COUNT(*) <= n`), or proved from the record counts of a Delta or Iceberg table's files. The same cap proves integer `SUM`s fit 64 bits ([Row caps](../examples/how-to-bounds.md#row-caps)).

  The checker reads capped tables through a `FETCH` of `n` rows, which keeps their rows (`Rel.capReads`, `Rel.capReads_eval`). From the caps it bounds every relation's rows (`Rel.maxRows`, `Rel.maxRows_sound`). With a cap `n`, a `SUM` of doubles in `[lo, hi]` lies in `[min(lo, n·lo), max(hi, n·hi)]` rounded once.

  Without a cap, `n` is 2⁶³ - 1, by the [size hypothesis](../semantics/portable-semantics.md#overrides). That range is too wide for most postconditions, but it rules out an overflow to infinity: `SUM(x) * 2` with `x` in `[-1000, 1000]` stays finite, and the report lists no check for it. An engine's own sum has no proved end without a cap, so DuckDB, Polars and Spark still check the product while the job runs.

- The sequential sum's tolerances hold too. Take a cap `n ≤ 2³²` and an input interval `[lo, hi]` within `2⁴⁰⁰`. A `SUM` lies in `[min(lo, n·lo) − τ, max(hi, n·hi) + τ]` (`floatSumCR_mem`). An `AVG` lies in `[lo − τ', hi + τ']` with no cap, since its error is at most `B / 2⁵²` for `B` the larger magnitude of the ends (`floatAvgCR_within`, `floatAvgCR_mem`). The result rounded once lies inside these intervals, so the tolerances add nothing. `floatBound` (`Measure.abs`) is the bound above. It keeps the sign where the values have no finite bound or nothing bounds a `SUM`'s rows (`signBound`).

- The checker bounds a cast from these bounds. A cast to an integer truncates both ends of the interval, so `CAST(AVG(cpu) AS BIGINT)` is in `[0, 100]`. A cast to a decimal rounds the ends. Both casts are monotone, and [verify](../reference/verify.md#sverify.verify) reports no failed cast or overflow where the casts of the ends fit. `Rel.issuesCapped` decides every issue on the plan with capped reads (`Rel.hasIssue_capReads`).

  A `SUM` of integers cast to doubles adds the doubles they convert to. Their bounds are the conversions of the integers' bounds (`FloatCode.ofInt_mono`). So each conversion's rounding beyond `2⁵³` is in them already.

- `sv.approx(cond, rel=1e-6)` relaxes each comparison of a column with a number `k` in `cond` by `rel · max(1, |k|)`. It is for a bound that is not a double, or for an engine whose order of additions differs from the portable semantics ([The engines' orders](#the-engines-orders-and-epsilon)). A report hints at `sv.approx` when an exact claim fails only by rounding.

A metrics rollup states its contract this way:

``` python
# skip: a fragment: the decorated function follows
@sv.transform(
    requires={"metrics": [_.cpu >= 0, _.cpu <= 100, _.cpu.notnull(), sv.max_rows(10_000_000)]},
    ensures=[_.cpu_avg >= 0, _.cpu_avg <= 100],
)
```


## What a postcondition on a double asks of the route

A route to an engine checks each postcondition that reads a double against the bound the checker proves on that column (`ε`, below).

- The column has a finite bound and the postcondition reads its value (`_.avg <= 100`). The claim is proved of the portable profile's exact value, and the engine's value is only near it. The route refuses and names the exits: `sv.approx(...)` for the claim, or `sv.equivalent(floats=sv.within(...))` for the engines' tolerance.

- The column has no bound: a double `SUM` without a row cap, a value computed from one, or a window aggregate of doubles. The checker then knows only the sign of the engine's value. A sum of values of one sign keeps that sign in every order the engines use (`signKeptOn`: DuckDB, Polars and Spark). A postcondition that reads only the sign (`_.total >= 0`) runs.

- A sum of values that are all at least `m`, with `m ≥ 0`, is at least `m` in each of these orders (`TreeSum.bound`), and an average of values at least `2⁻⁹⁰⁰` is above 0 (`TreeSum.avg_away`). So with `x` at least 0.01, `_.avg > 0` runs with a row cap or without one, and `_.total > 0` with one: without a cap the portable semantics proves only `_.total >= 0`.

- A double computed from a sum, an average or a variance keeps a sign only where its operands give it one: a negation, a product or quotient with a value of known sign, a sum of terms of one sign, and `COALESCE` (`Expr.engineAbs_mem`, `EngineSign.lean`). `ABS` of such a double is refused by another rule, since the `CASE` it is written as compares a rounded value. `_.total * 2 >= 0` runs, with the evidence `tested`, since no theorem covers that step. With `x` at most 0.1, `0.1 - _.x.mean() >= 0` holds of the exact mean, and DuckDB and Polars give -1.4e-17 for three values of 0.1: the route refuses it ([\#5205](https://github.com/AlexanderNenninger/sverify/issues/5205)).

  A postcondition that reads more (`_.avg <= 100`, proved of the exact mean) is refused as for a column with a bound. Its exits are `sv.approx(...)` for the claim, or `sv.max_rows(n)` in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) and a tolerance in `ensures`. Where a tolerance is stated with `sv.within`, the route has no bound to check it against and refuses the whole plan. The refusal names the column and its exits: `sv.max_rows(n)` in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), `sv.equivalent(floats="plan")`, or no tolerance.

- A filter, grouping key or sort on a double may keep other rows on an engine than on the portable semantics. That happens where its threshold lies within the bound of the doubles' range (#568's threshold rule). An aggregate's own `ORDER BY`, `FILTER` and `DISTINCT` count too, as in `first(x ORDER BY total)` and `COUNT(DISTINCT total)`. The route refuses the whole plan, whether or not a postcondition reads the double. For a constant threshold, state a precondition that keeps the values away from it. For a threshold computed from the data, compare exact columns: for a mean of integers, `x * COUNT(y) > SUM(y)`.

  The same holds for a projection that rounds, casts or compares such a double (`floor`, `round`, a cast to an integer, a decimal or text, `=`, ruling 275, [\#1849](https://github.com/AlexanderNenninger/sverify/issues/1849)). For example, a sum of doubles may land one ulp below `1` on one engine and on `1` on another, and its `floor` is `0` or `1`. `CAST(SUM(x) AS BIGINT)` may round to another integer on an engine that sums in another order. An engine where the double is exact runs the plan, and `route="auto"` picks one.

  A function with a domain is refused where the engine's argument may leave it, as in `sqrt(0.1 - AVG(x))` with `x` up to 0.1. So is an operation that may overflow on the engine and not for the exact value, such as a mean times a constant close to the largest double ([\#5204](https://github.com/AlexanderNenninger/sverify/issues/5204)).

  One corner stays a precaution. An engine's `AVG` without a row cap (`sv.max_rows`), or of values past about 2.6e120, has no proved upper end. There an operation is refused only where it would overflow with a value 0.1 % larger than the exact range allows. Past that, the operation may overflow on the engine although the exact result is finite, and give an infinity, or a NaN where that infinity meets a zero or an opposite infinity. So the run keeps the operation's check against an infinity, and raises, unless a theorem shows the result finite: an engine's mean is at most three times the size of its values, whatever the number of rows ([`FitSum.mean_size`](#the-engines-orders-and-epsilon)). `avg(x) * 1e7` with `x` up to 1e300 runs without the check, and `avg(x) * 1e8` keeps it ([\#5230](https://github.com/AlexanderNenninger/sverify/issues/5230)). The route lists that check ([Route.kept_checks](../reference/types.Route.md#sverify.types.Route.kept_checks)), and a run may stop on it with the verdict standing. It lists every other check at a limit of the engine too: a sum past the largest double under an `AVG`, unless a range and a row cap (`sv.max_rows`) rule it out, a sum of squared deviations past it under a `VARIANCE` or `STDDEV`, a partial sum of the products of the deviations under a `COVAR`, a `CORR` whose spreads leave the range above, a `QUANTILE_CONT` of more than 10^14 values on DuckDB, a decimal `SUM` whose partial sums leave 128 bits, and on Polars a product of decimals past 2^126 - 1 in units of its last place, also in the quotient of an `AVG` of a `DECIMAL` with 34 digits ([\#6141](https://github.com/AlexanderNenninger/sverify/issues/6141)). The verdict and `Report.assumed` are still about the portable semantics. A kept check writes every guard of its operation today, so a quotient also keeps its division-by-zero guard. On `1.0 / avg(x)` per group, over 10 million rows in 100,000 groups, the run takes 1 % longer (the PR that added it gives the measurements).

  A `HAVING` on a `SUM` or `AVG` of doubles runs with a check on the data: `report.run` refuses the batch where a group's sum lies within its bound of the threshold. The values it adds up must be stored values or exact products of them, or, for a `SUM`, sums of such values at any number of levels, with filters and projections between them ([\#5223](https://github.com/AlexanderNenninger/sverify/issues/5223)). A mean of sums, a sum of means, `SUM(DISTINCT ...)` of a sum, a window over sums and a sum over a join of sums are refused.

  Only `report.run` makes this check, and `str(report)` names it. The SQL of [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) runs without it and starts with a comment that names the condition of each threshold the check covers. For Snowflake [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) also writes a threshold that no check covers, such as two in one `HAVING`, which the other engines refuse, and nothing names it ([\#5274](https://github.com/AlexanderNenninger/sverify/issues/5274)). The plan of [to_substrait](../reference/Node.to_substrait.md#sverify.Node.to_substrait) runs without it too, and its manifest holds the condition under `run_checks`. A transform's Ibis expression runs without the check and doesn't mention it.

  A plan verified under an engine's own semantics runs there, since the engine may decide on its own rounded value. Two runs may then decide differently, so a run that must reproduce (`reproducible=`, a sink's default included) is refused.

  A function with a domain, or a divisor, that reads such a double is an error of kind `own_raise` there, where the engine's rounded value may leave the domain ([\#5309](https://github.com/AlexanderNenninger/sverify/issues/5309)). Clamp the argument, as in `sqrt(greatest(0.1 - m, 0))`, or test the value first in a `CASE` (`CASE WHEN d <> 0 THEN x / d END`, `x / NULLIF(d, 0)`). A `WHERE` on the computed value doesn't count.

  The same holds of a cast of such a double, the integer and decimal arithmetic on its result, a `SUM` of it, and a value that a comparison of it picks: with a mean of 0.7, `CEIL(m * 10)` is 7 on the portable semantics and may be 8 on DuckDB. Clamp the double before the cast, as in `CEIL(least(m * 10, 7))`. Without a row cap an engine's `AVG` is known to stay within three times the bound of its values. That is enough to allow a cast whose type has room for that size, but no function with a domain and no divisor. A `SUM` has a size only with a row cap.

[Notebook 05](https://github.com/AlexanderNenninger/sverify/blob/main/docs/notebooks/05_pipelines_and_engines.py) ("Averages round") runs both.

<span id="the-engines-orders-and-epsilon-444"></span>


# The engines' orders and `epsilon`

An engine may add a double `SUM` in another order than the portable semantics. So a contract's double `SUM` or `AVG` is `observed`: within a per-plan `ε` of a result the portable semantics allows. `substrait-check --contract` reports `ε` per output column (`"epsilon"`, `SubstraitLean/Epsilon.lean`). [`Epsilon.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Epsilon.lean) proves the bound for every order the engine profiles allow (`sum_order`):

| Behaviour | Algorithm | Theorem |
|----|----|----|
| `SEQUENTIAL`, `ANY`, `PAIRWISE` | a tree of rounded additions in any order (`FloatSums`, `core/Sverify/Core/AllowedP.lean`) | `Rnd.Tree.error`, `TreeSum.tree` ([`Tree.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Tree.lean)) |
| `SCALED_CONSTANT` | DuckDB's constant run, one `fl(k · x)` ([duckdb-sum-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-sum-double.json)) | `TreeSum.const` |
| `COMPENSATED` | Kahan's sum, DuckDB 2.0.0's `kahan_sum` ([duckdb-kahan-sum](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-kahan-sum.json)) | `Rnd.kahan_near` ([`Kahan.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Kahan.lean)) |

Each order is within `γ n · Σ (|xᵢ| + tiny)` of the exact sum, the sequential sum's bound, for `n ≤ 2³²` doubles. For a tree, an error grows with the additions on one value's path to the root (Higham, §4.2). For Kahan's sum the proof is cruder than Knuth's `(2u + O(n u²)) Σ |xᵢ|`. Each step after the second adds at most `2u |x| + 3u · tiny + 14 u² A` to the error of `s − c`. The first two steps are exact or nearly so, which keeps `n = 3` within `γ 3`.

So two results of any of these orders are within twice the core's tolerance of each other. One of them is within the tolerance plus `u` of the portable profile's correctly rounded sum, which `"epsilon"` reports.

Integers add exactly. Where every value is an integer and `Σ |xᵢ| ≤ 2⁵³`, every partial sum is an integer binary64 holds. So every order above gives the exact sum, under the model hypothesis `StdModel.ExactInts` (`StdModel.Summed.int_exact`, [`IntExact.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/IntExact.lean)). The core proves the shaped orders itself and states the others in `SumOrder` (D35, amended 2026-11-19). `"epsilon"` is then `0` for a `SUM` or `AVG` of converted integers with `N · max M 1 ≤ 2⁵²` (`Epsilon.intMeanExact`, \#1608).

These theorems give the values of `"epsilon"`:

| Theorem | `"epsilon"` |
|----|----|
| `epsilon_sum`, `epsilon_avg` | two engine orders: `2 · sumTolScaled N Bs`, `2 · avgTolScaled N Bs`, scaled by `2¹⁰⁷⁴` |
| `epsilon_sum_cr`, `epsilon_avg_cr` | `"abs"`, an engine order against the portable semantics: `sumTolScaled N Bs + u · N · Bs`, `avgTolScaled N Bs + u · Bs` |
| `epsilon_sum_rel` | `"rel"` of a `SUM` of values of one sign: `2γ/(1 − γ)`, `γ = γ n` |
| `epsilon_avg_rel` | `"rel"` of an `AVG` of values of one sign whose mean is at least `2⁻¹⁰²²` in magnitude: `γ = γ (n + 2)` |

The relative bounds need more of IEEE 754 than the standard model has. Every rounded value is a multiple of `2⁻¹⁰⁷⁴`, and such a multiple rounds with a relative error, since one below the normal range is a double (`StdModel.Grid`; a sum that underflows is exact, Hauser 1996). The bounds are proved once for a rounding `Rnd` with error `u · (|z| + τ)` on a set of values closed under `+` and `−`. The standard model is `τ = tiny` on every value, and `Grid` is `τ = 0` on the multiples of `2⁻¹⁰⁷⁴`.

The checker marks a bound `"proved"` where these theorems cover it. That takes three conditions:

- every engine's `sum_order` is in the table above;
- the plan has no `fp32` column (Polars sums `Float32` in single precision);
- the measure's argument, filter and groups are the same values on every engine.

A route that rests on a proved bound has evidence [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved). The `sum_order` rows of DuckDB and Polars cite `StdModel.epsilon_sum` ([realizability](../ledgers/realizability.md)).


## Against the correctly rounded sum

The portable profile's `SUM` of doubles is the exact sum of the values rounded once ([float aggregates](../semantics/portable-semantics.md#aggregates-of-doubles)). Its `AVG` is the exact mean rounded once (`floatSumCR`, `floatAvgCR`, [`FloatExact.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/FloatExact.lean)). The core computes them on integers, since every finite double is a multiple of `2⁻¹⁰⁷⁴`. It proves without axioms that the result is the nearest double (`FloatCode.ofExactDiv_within`), within `u` of the exact value relatively (`FloatCode.ofExact_rel`), monotone, and a function of the multiset (`floatSumCR_perm`).

`floatSumCR_mem`, `floatAvgCR_mem` and `floatSumCR_sign` state the checker's bounds as theorems about the correctly rounded sum.

An engine's result is then within its order's bound of the exact sum, plus `u` of it:

| Theorem          | Distance to the portable semantics                  |
|------------------|-----------------------------------------------------|
| `epsilon_sum_cr` | `sumTolScaled N Bs + u · N · Bs`, scaled by `2¹⁰⁷⁴` |
| `epsilon_avg_cr` | `avgTolScaled N Bs + u · Bs`, scaled by `2¹⁰⁷⁴`     |

`float-bounds` cannot see the core's definitions. So the portable profile's value enters these theorems as a hypothesis, `|r − Σ| ≤ u · |Σ|`, which `ofExact_rel` proves of it. `test_duckdb_is_within_the_bound_of_the_correctly_rounded_sum` (`python/tests/test_float_bounds.py`) checks both bounds against DuckDB and Python's `math.fsum`.


## Through arithmetic

`"epsilon_by_engine"` gives each column's `ε`, computed through the double arithmetic between the aggregates and the output (forward mode). [`Propagate.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Propagate.lean) proves the rules. The portable semantics rounds the exact result `z` of its inputs once, and the engine rounds `z'` of its own. `StdModel.transfer` adds the two roundings to the difference `Δ` of the exact results. With `|a| ≤ ma`, `|b| ≤ mb`:

| Operation | Rule |
|----|----|
| `a ± b` (`rule_add`, `rule_sub`) | `(εa + εb)(1 + u) + 2u (ma + mb + tiny)` |
| `a · b` (`rule_mul`) | `(ma εb + mb εa + εa εb)(1 + u) + 2u (ma mb + tiny)` |
| `a / b`, `b` the same on both sides, `\|b\| ≥ lb > 0` (`rule_div`) | `(εa / lb)(1 + u) + 2u (ma / lb + tiny)` |
| Polars's `a / b` by a literal, `fl(a · fl(1/b))` (`rule_div_recip`) | `(εa / lb)(1 + u)² + (3u + u²) ma / lb + (u (1 + u)(ma + εa) + 2u) tiny` |
| `abs a`, `-a` (`rule_abs`) | `εa` |
| `FLOOR`, `CEIL`, `ROUND` (`rule_floor`, `rule_ceil`, `rule_round`) | `εa + 1` |
| a cast to an integer, by truncation (`rule_trunc`) | `εa + 2` |
| `sqrt a`, `a ≥ εa` on both sides (`rule_sqrt`) | `Δ (1 + u) + 2u (√ha + tiny)`, `Δ = min(√εa, εa / (√(la − εa) + √la))` |

A comparison is exact where the ranges of its sides, widened by their `ε`, do not meet (`rule_threshold`). Then a filter, `CASE` condition, grouping key or sort key on the comparison keeps the same rows on both sides. Where the ranges meet, the rows may differ, and no column's bound below or after the comparison is marked proved.

A comparison whose ranges meet can still be decided on the data. [`Margin.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Margin.lean) bounds a group's sum against the portable profile's from its own row count `n` and `Σ |xᵢ|`, in any order an engine adds. The bound is `(γₙ + u) · Σ(|xᵢ| + tiny)` (`StdModel.epsilon_group`).

The engine computes a check per group from its `SUM(ABS(x))` `A`: `|fl(v − t)| > fl(cₙ · fl(A + n · tiny))`, `cₙ = (8n + 16) · 2⁻⁵³`. The check is exact in doubles but for its two roundings. A group that passes is farther than twice the bound from `t` (`StdModel.check_sound`). So every evaluation of its sum, the check's and the filter's, lies on the portable profile's side of `t` (`margin_sound`, `StdModel.margin_check`). The factor 2 covers an engine that computes the sum twice, in two orders.

An `AVG`'s threshold has the same check over `n`. The engine's mean is within `(γₙ + 4u) · Σ(|xᵢ| + tiny) / n` of the portable profile's (`StdModel.epsilon_group_avg`). The check is `|fl(v − t)| > fl(cₙ · fl(fl(A + n · tiny) / n))`, `cₙ = (8n + 32) · 2⁻⁵³` (`StdModel.check_sound_avg`, `StdModel.margin_check_avg`).

A partition's window `SUM` or `AVG` over the whole partition has the same check per row, against the row's own value (`x > AVG(x) OVER (PARTITION BY k)`) or a constant (`SUM(x) OVER (PARTITION BY k) > 0.5`). The bound comes from the partition's count and `Σ|x|`. DuckDB's own semantics gives an infinite or NaN sum by a `CASE` on the partition's `MAX` and `MIN`. The check reads the sum inside it, as it does for a group's sum (`margin_finish`). A group or partition whose sum or threshold is an infinity or a NaN is flagged too, also where the `CASE` alone would decide it. The check plan computes `v − t` and the margin once each in a projection, so that an engine's SQL does not repeat a window's aggregate.

The checker writes the check as a plan of its own (`Rel.marginCheck`, `"margin_checks"` of `--contract`). Given the check, the threshold filter it covers keeps the portable profile's rows. [Report.run](../reference/Report.run.md#sverify.Report.run) runs the check on the engine before the plan. A flagged group refuses the run with a [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) that counts the flagged groups. Verified with `on_inferred="warn"`, the run gives a warning that counts them, and the flagged groups are kept up to the bound.

A refresh of a node runs the check too, on the rows it reads and before it stores any. A flagged group raises there also under `on_inferred="warn"`, and leaves the sink as it was. Where a node has several transforms, the check and the threshold rule are those of its whole query, since a later step may filter on a double that an earlier one computes. A node whose store keeps the sums exactly ([proofs](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md)) needs no check: its filter reads the portable profile's sum.

A double `SUM` of exact values with no row cap has no number that bounds every group, but each group has its own bound. `"epsilon"` reports that bound as `"per_group"`, in place of a missing `"abs"` (`StdModel.epsilon_group`).

An `AVG` with no row cap still has a bound on its size ([`MeanSize.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/MeanSize.lean)):

| Theorem | Bound, for doubles of magnitude at most `B` and no addition that overflows |
|----|----|
| `FitSum.size` | a `SUM` of `n` values: `3 · n · B` |
| `FitSum.mean_size` | an `AVG`: `3 · B + 2⁻¹⁰⁷⁵` |

No addition overflows where `3 · 2⁶⁴ · B` is a double's size, as for values that fit an integer or a decimal type (`TreeSum.fitSum`).

The two bounds say nothing of the distance to the exact value, of its sign or of a lower end. They hold for every tree of additions of up to 2⁶⁴ values, as `TreeSum.avg_away` does. These theorems about an engine's aggregate cover no more rows than its 64-bit counter holds. The checker uses them for one question: whether an operation on such a `SUM` or `AVG` can overflow, so that its run needs no check ([\#5230](https://github.com/AlexanderNenninger/sverify/issues/5230)).

They need rounding to nearest itself (`StdModel.Nearest`): no double is nearer to an exact sum than the rounded one. So a sum of two doubles errs by at most the smaller of them. The standard model allows a rounding that always goes up, and under it a long sum can grow without limit. The engines' facts state rounding to nearest for an addition: [DuckDB](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-ieee.json), [Polars](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-fp-ieee.json) and [Spark](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-arith.json). The additions inside Polars's own sum and mean have [a fact](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sum-addition-rounding.json) of their own.

Each column whose range leaves out zero also has a relative bound: `ε` over the least magnitude of the portable profile's value. A difference of nearly equal values has a range that reaches zero and gets no relative bound: cancellation loses relative accuracy, and the report does not claim it.

The core's own rounding meets the standard model. `float-bounds/FloatBridge/Codes.lean` (#1196) proves that `FloatCode.ofExact`, after the nearest multiple of `2⁻¹⁰⁷⁴`, is a `StdModel` (`FloatBridge.model`). On multiples of `2⁻¹⁰⁷⁴`, the values the core adds, that model's rounding is `ofExact` (`model_fl_grid`). So the theorems here about `StdModel.fl` hold of the core's codes with no trusted link. `NativeLink` remains the link for Lean's `Float`.

[`FloatBridge/Nearest.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBridge/Nearest.lean) proves that the model also meets `Grid`, `Mono`, `ExactInts` and `Nearest`, what the theorems here ask beyond the standard model. So these hypotheses can hold together ([the list](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md#float-bounds)).

`float-bounds/FloatBridge/Sums.lean` applies the model to the core's sums. A `FloatSums` sum (`ANY`, `PAIRWISE`, `SEQUENTIAL`) of finite doubles is a `TreeSum` of their values (`FloatSums.treeSum`). So it meets the core's `SumBound` (`FloatSums.sumBound`), which `Rel.AllowedP` otherwise takes as given.

`float-bounds/FloatBridge/Orders.lean` does the same for the two orders without a shape in `SumOrder`:

- Kahan's sum on codes (`kahanSum`) is `Rnd.kahan` step by step, so it meets `SumOrder` under `COMPENSATED` (`KahanSums.sumOrder`).
- A tree of sums whose constant runs enter as one product (`FloatSumsK`) is a `TreeSum` with `const` nodes. So it meets `SumOrder` under `SCALED_CONSTANT` (`FloatSumsK.sumOrder`).

Both take the values to be doubles' codes (`FloatCode.Dbl`, ruling 268), which the portable semantics keeps (`Rel.eval_dbl`, `Expr.eval_dbl`).

`exp` is the platform's `libm` on both sides, and IEEE 754 does not require `libm` to round correctly. `NativeLink.exp` trusts it to one ulp. That is what glibc's manual lists for x86_64 and AArch64 ([Errors in Math Functions](https://sourceware.org/glibc/manual/2.39/html_node/Errors-in-Math-Functions.html), glibc 2.39, the largest error its tests found). The probes measured 0.502 ulp on macOS ([duckdb-ulp-libm](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-ulp-libm.json)). `rule_exp` bounds `exp a`, `a ≤ ha`, by `εa · exp(ha + εa)(1 + 2u) + 4u (exp ha + tiny)`. The other elementary functions take the accuracy that the engine's profile records (`EngineProfile.elemUlps`), which a proof takes as given. On equal inputs, `rule_elem` bounds the difference by `2 (S + R) u (m + tiny)`, for `S` and `R` ulps of the engine and of the portable semantics and a result of at most `m`. An engine that records no ulps because it calls the platform's library (`sameLibm`) has a difference of zero, which holds only on the host that checked the plan and is no theorem. So a column with `sin` is proved on Spark and tested on DuckDB, on Polars and in the portable report.

The checker evaluates the formulas exactly, in rationals (`core/Sverify/Core/ExactBound.lean`, [\#660](https://github.com/AlexanderNenninger/sverify/issues/660)):

- square roots are rounded outward (`sqrtUp_sq`, `sqrtDown_sq`);
- `exp` is bounded above by `(1 - x/2⁶⁰)^(-2⁶⁰)` for `x ≥ 0`, and by `1 / (1 + |x|/2⁶⁰)^(2⁶⁰)` below 0;
- a bound is written as a decimal at least `ε · (1 + 2⁻⁵⁰) + 2⁻¹⁰⁷⁴` (`upDecimal_ge`), so the double a JSON reader takes from it is at least `ε`.


## One operation's bounds and overflow

The checker bounds a double `+`, `-`, `*` and `/` from its inputs' bounds (`faddBound`, `fmulBound`, `fdivBound` in `analysis/Sverify/Analysis/Contracts/Transfer.lean`). So chains such as `(a + b) * c` have bounds. A result the bounds keep below the largest double needs no "stays finite" precondition on the data (`BinFn.mayInf`). The core states one fact per operation on scaled values, and proves all but `exp_fin` in `FloatArith.lean`. [`Arith.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Arith.lean) proves each fact for native doubles decoded within `2u` of the codes' values:

| Core fact | Theorem | Where | Result, against the exact one |
|----|----|----|----|
| `FloatCode.add_scaled`, `sub_scaled` | `core_add`, `core_sub` | `\|A\| + \|B\| ≤ 2¹⁰²³` | finite, within `(\|A\| + \|B\|) / 2⁵¹ + u · tiny` |
| `FloatCode.mul_scaled` | `core_mul` | `\|A B\| ≤ 2¹⁰²³` | finite, within `\|A B\| / 2⁵⁰ + u · tiny` |
| `FloatCode.div_scaled` | `core_div` | `B ≠ 0`, `\|A / B\| ≤ 2¹⁰²³` | finite, within `\|A / B\| / 2⁵⁰ + u · tiny` |
| `FloatCode.exp_fin` | `core_exp` | `A ≤ 709` | finite (`709 < 1023 · ln 2`) |
| `FloatCode.add_nonneg`, `mul_nonneg`, `div_nonneg` | `core_add_nonneg`, `core_mul_nonneg`, `core_div_nonneg` | as `add_scaled` …, and both inputs at least `0` (the divisor not `0`) | at least `0` |

Scaled by `2¹⁰⁷⁴`, `u · tiny` is `1/2`, which the core's integer forms round up to `1`.

The checker's bound of a finite `x + y`, `x - y` and `x * y` is the exact result's ends rounded as the operation rounds them (`FloatCode.fadd_fin`, `fmul_fin`, `ofExact_mono`). Rounding is monotone, so no widening by an error term is needed. A sum or product of non-negative doubles starts at `0` without a special case. So `x ∈ [0, 1]`, `y ∈ [0, 1]` give `x + y` in `[0, 2]`, and `amount ∈ [0, 10³⁰⁰)` gives `amount * 3 + 1` in `[1, 3 · 10³⁰⁰]`.

A quotient by one divisor `d ≠ 0` (`a / 8`) is bounded the same way, by `ofExactDiv_mono` on the dividend's ends. A quotient by a divisor with a range keeps the error bound of `div_scaled`. That bound is raised to `0` for a non-negative dividend and a positive divisor (`faddBound`, `fmulBound`, `fdivBound`, `fdivBoundS` in `analysis/Sverify/Analysis/Contracts/Transfer.lean`).

A sum of two bounds with finite lower ends keeps the sum of the ends as its lower end. A product of two bounds with finite lower ends at least `0` keeps the product of the ends. Both hold whatever the operands are above, `+∞` and NaN included (`FloatCode.fadd_lower`, `fmul_lower`). So `amount >= 0` alone gives `amount * 3 + 1` at least `1`, and proves it positive. A difference has no lower end from them.


# Generic properties of statistical aggregates

An engine's `VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR` have the generic properties (`StatProps`, [portable semantics](../semantics/portable-semantics.md#statistical-aggregates)). The portable profile's own value is the exact moments rounded once ([statistical aggregates](../semantics/portable-semantics.md#statistical-aggregates)), within half an ulp of the exact value. So an engine is within these bounds plus that half ulp of the portable profile's value (`Epsilon.statEps`).

[`CoreKappa.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/CoreKappa.lean) proves the properties of Lean's native two-pass results. `core_var_k`, `core_cov_k` and `core_corr_k` cover two-pass on the decoded doubles. `core_stddev` with `sd_mono` covers the deviation. Decoding moves a co-moment by `2u (√(S_xx Q'_y) + √(S_yy Q'_x)) + 4u² √(Q'_x Q'_y)` (`decode_cov`), which the bounds include.

The bounds are the ones below, with the constants rounded up to cover DuckDB's algorithm and the final division. For `CORR`, one witness `R` stands for all the square roots, which keeps the statement small.

The generic bound, `128 n² u B²` with `B = max |xᵢ|` ([`CoreStats.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/CoreStats.lean)), does not scale with the spread. For a variance it is about `128 · n · u · B²`. That is far below the last digit that matters for CPU percentages (`B = 100`). For `10⁶` values near `10⁶` that vary by about `1` (timestamps in seconds), it is `1.4 · 10⁴`, against a variance of about `1`.

Bounds that scale with the spread are proved for three of the algorithms:

- Two-pass ([`TwoPassRel.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/TwoPassRel.lean), `twoPass_var_rel`): `|Ŝ − S| ≤ 8 n u S + 80 n² u² Σx² + 8 n² u · tiny`. The error of the mean adds `n ε²` to the sum of squares, because the deviations from the exact mean sum to `0`. So the bound is first order in `u` relative to `S` itself.
- Welford's update within one thread ([`WelfordRel.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/WelfordRel.lean), `welfordVar_rel`): `|Ŝ − S| ≤ 32 n u √(Q' S) + 104 n² u² Q' + 4 n u · tiny`, with `Q' = Σ (|x| + tiny)²`. This is the first-order behaviour Chan, Golub and LeVeque (1983) describe. The proof needs the model to know that a double rounds to itself (`StdModel.idem`, `StdModel.zero`), which makes Welford's first step exact.
- DuckDB's parallel aggregation: Welford's update in each thread, and Chan's merge of the threads' states in any order ([`MergeRel.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/MergeRel.lean), `chanVar_rel`): `|Ŝ − S| ≤ 148 n u √(Q' S) + 3961 n² u² Q' + 793 n u · tiny`. DuckDB's merge computes the mean with a fused multiply-add (`dmean_spec`). Where one expression adds a product to a sum, DuckDB's source leaves it to the compiler to round the product first or to fuse the two. The probed wheels fuse it in the covariance's update and not in the variance's. The theorems hold for either, chosen anew at each step: such a product is any value between the exact one and the rounded one (`StdModel.TermRound`), at the update of both states and at the two products of a covariance's merged mean (`StdModel.Computes`, `StdModel.VComputes`). A merge of `a` and `b` values adds `2 min(a, b)` to a weight that stays below `2 n (⌈log₂ n⌉ + 1)` (`Lw_merge`). The constants take `⌈log₂ n⌉ ≤ 32`.

The covariance has the same kind of bounds, with `S_xx`, `S_yy` the co-moments of each side and `Q'_x = Σ (|x| + tiny)²`:

- Two-pass ([`CovTwoPass.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/CovTwoPass.lean), `twoPass_cov_rel`): `|Ĉ − C| ≤ 6 n u √(S_xx S_yy) + 1.1 u (√(Q'_y S_xx) + √(Q'_x S_yy)) + 120 n² u² √(Q'_x Q'_y) + 4 n² u · tiny`.
- DuckDB's parallel aggregation, Welford's update and the merge with the weighted mean ([`CovRel.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/CovRel.lean), `chanCov_rel`): `|Ĉ − C| ≤ 70 n u (√(Q'_x S_yy) + √(Q'_y S_xx)) + 11 n u √(S_xx S_yy) + 3961 n² u² √(Q'_x Q'_y) + 793 n u · tiny`.

By Cauchy-Schwarz every partial co-moment and every increment is at most `√(S_xx S_yy)` (`comoment_sq_le`). The proofs scale with that quantity.

Take those timestamps again (`10⁶` rows near `10⁶`, spread `1`), whose variance is `1`. Welford's bound on the variance is about `32 · 10⁶ · 1.1 · 10⁻¹⁶ · 10⁶ ≈ 3.6 · 10⁻³`. The parallel bound is about `1.6 · 10⁻²`, and two-pass's about `10⁻⁶`.

DuckDB's own results have the properties the portable semantics allows. [`Chan.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/Chan.lean) and [`ChanCorr.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/ChanCorr.lean) prove them for Welford's update with Chan's merge in any tree, as DuckDB computes them:

| Theorem | Property |
|----|----|
| `VComputes.nonneg` | the co-moment is `≥ 0` |
| `core_var_chan` | `VAR_*` is `≥ 0` and within `varTol` (`STDDEV_*` follows by `core_stddev`) |
| `core_cov_chan` | `COVAR_*` is within `covTol` |
| `corr_duck_le`, `core_corr_chan` | DuckDB's `CORR`, `COVAR_POP / (STDDEV_POP_x · STDDEV_POP_y)` from three states, is at most `1 + 3E/L + 8u` |
| `epsilon_var_cr` | `"abs"` of a `VAR_*` against the portable semantics: `varTol + u · abs(S / d)` |
| `epsilon_stddev_cr` | `"abs"` of a `STDDEV_*` against the portable semantics: `√τ + u (√V + √τ) + 2u · tiny + u √V`, `τ = varTol`, `V = S / d` |
| `epsilon_cov_cr` | `"abs"` of a `COVAR_*` against the portable semantics: `covTol + u · abs(C / d)` |

`VComputes.nonneg` needs two facts of IEEE rounding beyond the standard model. Rounding is monotone (`StdModel.Mono`), and doubles are multiples of `2⁻¹⁰⁷⁴` that round relatively (`Grid`). With them, Welford's new mean lies between the old one and the value. So the two differences that Welford's update multiplies have one sign. DuckDB's `stat_algo` rows are proved by them: `core_cov_chan` and `core_corr_chan` for `COVAR_*` and `CORR`, `core_var_chan` for `VAR_*` and `STDDEV_*` ([realizability](../ledgers/realizability.md)).

Spark keeps the same state and computes it in another order ([`SparkStats.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/SparkStats.lean)). Its variance update adds `d · (d − d/n)`, which is as near `D · (x − m')` as DuckDB's `d · (x − m')` (`sdev_step`). Its merge divides before it multiplies, `m = m_l + (Δ/n) · n_r`. Where `Δ/n` is subnormal it loses up to `u · tiny`, and the count multiplies the loss. Over any tree of merges that is at most `u · n² · tiny` of the mean, which the tolerance of `VAR_*` takes (`TInvG.near`). So Spark's `VAR_*` and `STDDEV_*` are within DuckDB's bounds (`core_var_spark`, `epsilon_var_spark`, `epsilon_stddev_spark`), and its `agg.var` row cites `core_var_spark`.

Spark's `COVAR_*` merges the same way ([`SparkCov.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/SparkCov.lean)), but there the lost part of `x̄` meets the spread of `y`, which may be of any size. So `covTol` doesn't hold over every tree of merges. By the formula, `x`s a few subnormal steps apart leave it from about 1,000 pairs on when the tree is nested to the right. Spark folds the partial states of a stage one after the other, and merges nest only where a partial state is a stage's result. The theorems `core_cov_spark`, `core_corr_spark` and `epsilon_cov_spark` hold for merges nested at most 59 deep, with DuckDB's bounds. Spark nests at most 7 ([`spark-stat-merge-depth`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-stat-merge-depth.json)).

Polars computes the same state with other kernels ([`SchubertGertz.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/SchubertGertz.lean)):

- a two-pass block of at most 128 values, its sums in any order and each square rounded or fused into its addition (`Block`);
- Welford's update for groups;
- Schubert and Gertz's merge (`sgMerge`).

The merge's correction term `n_b (m_b − m) Δ` cancels in `m_b − m`, whose error is about `u |m|`. Times `n_b |Δ|`, that error is within the tree invariant's `u A Σ|D|` term.

Any merge that meets `MergeSpec` keeps the invariant (`tInv_merge_of`). DuckDB's merge (`dMerge_spec`) and Polars's (`sgMerge_spec`) both meet it. So Polars's co-moment is within DuckDB's bound (`plVar_rel`). Its `VAR_*`, clamped at `0` as `VarState::finalize` does, is within `varTol` (`core_var_polars`). The fuzz (`polars-var-bound`) measured `1.03 n u √(Q' S)` against the proved `148`, and Polars's `agg.var` row cites `core_var_polars`.

Polars's `COVAR_*` (`CovState`, [`CovSG.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/CovSG.lean)) merges with Schubert and Gertz's update too, which falls outside Chan's constants. Its `n_b (m_b − m̂)` term has a part `u n_b |Δ_x| |Δ_y|`, which Chan's merge does not have. Any merge that meets `CMergeSpec C` keeps the covariance invariant at the constants `C` (`cInv_merge_of`). Schubert and Gertz's merge meets it at `CConst.sg` (`sgCov_spec`).

A two-pass block of pairs meets the invariant with `D_x = √(n S_xx)` (`cInvC_block`). So every plan of blocks, single pairs and merges meets it (`cInvC_pcrun`). The invariant's bound over any constants (`covRel_of_cInvC`) gives the co-moment within `106 n u (…)`, against DuckDB's `70` (`plCov_rel`). `COVAR_*` is then within `covTolK 107` (`core_cov_polars`, `StatTol.sg` in `StatProps.lean`, ruling 271).

Polars's `CORR` ([`CorrSG.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/CorrSG.lean)) keeps one `PearsonState`. Its two sides and co-moment are, term for term, the variance's and the covariance's states over the same means (`PRRun.proj`). `dp_xy / √(dp_xx · dp_yy)` takes three roundings, fewer than DuckDB's formula. It stays within `1 + 3E/L + 8u` at Chan's `corrErr` (`corr_pl_le`, `core_corr_polars`). The `agg.stat` row cites `core_cov_polars` and is proved ([\#1808](https://github.com/AlexanderNenninger/sverify/issues/1808)).

`Epsilon.statEps` reports these bounds per column. A `VAR_*`'s and a `COVAR_*`'s bounds are `epsilon_var_cr` and `epsilon_cov_cr`, for ranges `[-B, B]` and the row cap `n`. For a pair, each of its two sides has a range (`BinFn.pair`). The bounds are proved on the engines `statsProvedOn` names for the measure's group: those whose profile states the algorithm from a recorded fact. `"proved_on"` lists DuckDB, Polars and Spark for `VAR_*`, `STDDEV_*` and `COVAR_*`.

A `STDDEV_*`'s bound is `epsilon_stddev_cr`. The variance's bound passes through the square root as `|√a − √b| ≤ √|a − b|`, so it needs no lower bound on the variance. `CORR` has no bound: its error grows as a side's variance shrinks, and ranges give no lower bound on a variance.

Snowflake's textbook formula on values shifted by their group's mean is the corrected two-pass algorithm. The shift keeps the portable profile's value (`momentNum_shift`). [`CorrTwoPass.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/float-bounds/FloatBounds/CorrTwoPass.lean) bounds the algorithm for any shift `c` and any summation order (`StdModel.Summed`).

The result is within `(2n + 9) u W + 7 u K √(n W) + 128 n² u² W + 64 n² u · tiny` of `S` (`corrTwoPass_error`). Here `W = Σ (|xᵢ − c| + tiny)²` and `K = |Σ (xᵢ − c)|`. For the group's computed mean, `K` is of order `n u` and `W` is `S` to first order, so the bound is `(2n + 9) u S` to first order. The private fuzz measured `2 n u S`. Snowflake's `stat_algo` row, which cites the theorem, is private.

`VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR` keep their descriptions in the checker ("a double ≥ 0 or NULL", "a double or NULL"), for three reasons:

- a useful upper bound of the variance also needs Popoviciu's inequality;
- the arguments of `COVAR` and `CORR` are pairs whose components the abstract domain does not bound;
- no contract can state the lower bound on the variances that `corr_le` needs.


# Checking the proofs

``` bash
# skip: builds or tests the repository, which needs elan and takes minutes
poe check-float-bounds
```

The package builds in about a minute on a laptop once Mathlib's oleans are fetched. Every theorem depends only on Lean's standard axioms.


# Alternatives considered

- Mathlib in the core package is the simplest to set up. Every build would then pull Mathlib and follow Mathlib's releases for its toolchain, and cold CI builds would get much slower.
- FloatSpec (a Flocq port) and Flean are more faithful (round to nearest even, ulps), but they pin other Lean versions and are incomplete. The bounds need only the standard model, which can later be derived from one of them or from Lean's own `Float` model.
