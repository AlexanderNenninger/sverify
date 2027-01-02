import Sverify.Engines.Tables

/-!
# Spark's choice table and observation rows (#444, step 3a)

Spark's choices and observation rows, from its facts
(`engines/spark/facts/`), pinned to the version they were probed at (D14),
and the proof that the table refines the core (`Profile.spark_le_core`),
hence `Allowed_spark ⊆ Allowed_core`. The machinery is engines-common
(`engines/Sverify/Engines/Tables.lean`); `builtinEngines`
(`SubstraitLean/EngineTables.lean`) lists this table beside the others.
-/

namespace Substrait

/-- Spark 4.3.0 under `sverify_spark.dialect.SPARK_CONF`: ANSI mode on, `TIMESTAMP`
as `TIMESTAMP_NTZ`, the session time zone UTC (spark-exec-settings). -/
def Profile.spark.table : ProfileTable where
  name := "spark"
  version := "4.3.0"
  choices := [
    -- ANSI raises past the width (spark-int-arith, spark-int-abs).
    (none, "overflow", .asked ["ERROR"] ["ERROR"]),
    -- ANSI raises: `DIVIDE_BY_ZERO`, `REMAINDER_BY_ZERO`, for doubles too.
    (none, "on_division_by_zero", .oneOf ["ERROR"]),
    (some "fp.div", "on_division_by_zero", .oneOf ["ERROR"]),
    -- `sqrt(-1)`, `asin(2)` are NaN; the logarithms of `x ≤ 0` are NULL
    -- (spark-math-domain, ST-16).
    (none, "on_domain_error", .oneOf ["NAN", "NULL"]),
    -- `<<` and `>>` take the count modulo 64 (spark-int-shift); the profile keeps
    -- the reference's value, for counts the lowering never reaches outside
    -- `[0, 64)` (`Spark.shiftExcepted`, ruling 290's form, ruling 414).
    (none, "shift_range", .oneOf ["DROP_BITS"]),
    (some "int.div", "on_domain_error", .any),
    (some "int.pow", "on_domain_error", .any),
    (none, "division_type", .asked ["TRUNCATE"] ["TRUNCATE"]),
    (some "int.div", "division_type", .asked ["TRUNCATE"] ["TRUNCATE"]),
    (some "int.mod", "division_type", .asked ["TRUNCATE"] ["TRUNCATE"]),
    (none, "min_mod_neg_one", .oneOf ["ZERO"]),
    (none, "rounding", .asked ["TIE_TO_EVEN"] ["TIE_TO_EVEN"]),
    -- `round(x)` rounds halves away from zero and `bround(x)` to even, the form the
    -- writer gives `TIE_TO_EVEN`; `round(x, d)` rounds the shortest decimal text,
    -- which the writer never calls (spark-round).
    (some "fp.round", "rounding", .asked ["TIE_AWAY_FROM_ZERO", "TIE_TO_EVEN"] ["TIE_AWAY_FROM_ZERO"]),
    -- `float_to_int` (ruling 273): a cast's conversion is the engine's own;
    -- elsewhere (`fp.floor`) it stays uncharacterized.
    (none, "float_to_int", .loose ["TRUNCATE", "TIE_AWAY_FROM_ZERO", "TIE_TO_EVEN"]),
    (some "cast.num", "float_to_int", .oneOf ["TRUNCATE"]),
    -- `round` returns a double, already whole: no conversion takes place
    -- (spark-float-round-floor).
    (some "fp.round", "float_to_int", .oneOf ["TRUNCATE"]),
    -- Dates and timestamps go on past 0001-01-01 … 9999-12-31. Past its own type a timestamp
    -- raises, and a date's day count wraps (spark-date-range, SP-2).
    (none, "date_range", .oneOf ["ERROR", "COMPUTE"]),
    -- `substring` takes `INT`s and raises for a wider offset (spark-substring-range). The writer
    -- cuts one to that range, which no string reaches, so the written call computes.
    (none, "substring_range", .oneOf ["ERROR", "COMPUTE"]),
    -- Text past ASCII gives the engine's own value (spark-ilike-past-ascii), where the
    -- written query's guard raises.
    (none, "non_ascii_text", .oneOf ["ERROR", "COMPUTE"]),
    -- `var_samp` and `var_pop`, each by its name (spark-var-stddev).
    (none, "distribution", .asked ["SAMPLE", "POPULATION"] ["SAMPLE"]),
    -- Too few values or pairs and a constant side are NULL (spark-var-stddev,
    -- spark-stat-degenerate-pairs).
    (none, "stat_degenerate", .oneOf ["NULL"]),
    (none, "nan_creation", .oneOf ["NAN"]),
    (none, "float_overflow", .oneOf ["INFINITY"]),
    (none, "zero_sign", .oneOf ["ONE_ZERO"]),
    (none, "round_zero_sign", .oneOf ["POSITIVE"]),
    -- Spark adds `0.0` to `atan2`'s arguments (spark-zero-sign): its input zeros are one,
    -- and `atan2(-0.0, 1)` is `+0.0`; an underflow keeps IEEE's sign (rulings 316, 318).
    (some "fp.atan2", "round_zero_sign", .oneOf ["POSITIVE"]),
    -- `StrictMath.pow(1, ±∞)` is NaN (spark-math-domain, D40).
    (none, "pow_one_inf", .oneOf ["NAN"]),
    (none, "nan_kind", .oneOf ["IEEE"]),
    (none, "nan_order", .oneOf ["GREATEST"]),
    (none, "nan_equality", .oneOf ["NAN_IS_NAN"]),
    -- Left open until the scope narrows to list arguments (ruling 171): a refused row for the
    -- facts' LEAST (spark-list-order, polars-list-order) would refuse every MIN and MAX, integer ones too.
    (none, "list_null_order", .loose ["NULL", "GREATEST", "LEAST"]),
    -- A sort reads it by its keys' kinds, so the facts' LEAST can be stated (ruling 561).
    (some "rel.sort", "list_null_order", .oneOf ["LEAST"]),
    -- Partials per task, merged in the order the tasks finish.
    (none, "sum_order", .oneOf ["ANY"]),
    -- A whole partition at once, a growing frame by a running sum, any other
    -- frame anew; a segment tree only with `segmentTree.enabled` (spark-window-agg).
    (none, "window_sum_algo", .oneOf ["RECOMPUTE", "RUNNING_ADD", "TREE"]),
    (none, "stat_algo", .oneOf ["WELFORD_CHAN"]),
    (none, "quantile_interp", .oneOf ["LINEAR_DIFF"]),
    (none, "avg_int_result", .oneOf ["FP64"]),
    (none, "empty_group_aggregates", .oneOf ["NULL"]),
    -- `collect_list` and `array_agg` of no values are `[]` (spark-collect-empty).
    (some "agg.list", "empty_group_aggregates", .oneOf ["ZERO"]),
    -- First for an ascending key, last for a descending one.
    (none, "null_order", .asked ["NULLS_FIRST", "NULLS_LAST"] ["NULLS_FIRST"]),
    (none, "clustered", .oneOf ["ADJACENT"]),
    (none, "tie_order", .oneOf ["ANY"]),
    -- `first` after a shuffle: the first row of whichever partition comes
    -- first (spark-first-last).
    (none, "tie_pick", .oneOf ["ANY_ROW"]),
    -- `first` and `last` keep a NULL (spark-first-last, D78).
    (some "agg.first", "agg_nulls", .oneOf ["KEEP"]),
    -- `collect_list` and `array_agg` skip NULLs (spark-collect-empty).
    (some "agg.list", "agg_nulls", .oneOf ["SKIP"]),
    (none, "negative_start", .asked ["WRAP_FROM_END"] ["WRAP_FROM_END"]),
    -- A start of 0 reads as 1 (spark-substring). `Profile.spark` keeps the reference's value
    -- there, for a start the written call never has (ruling 290's form, as `shift_range`).
    (none, "zero_start", .oneOf ["AS_FIRST"]),
    (none, "case_sensitivity", .asked ["CASE_SENSITIVE"] ["CASE_SENSITIVE"]),
    (none, "string_positions", .oneOf ["ONE_BASED_CHARS"]),
    -- Decimals raise past their type under ANSI (spark-decimal-arith).
    (some "dec.arith", "overflow", .oneOf ["ERROR"]),
    -- `ROUND_HALF_UP` on `BigDecimal` (spark-decimal-arith).
    (none, "decimal_rescale", .oneOf ["TIE_AWAY_FROM_ZERO"]),
    -- A double to a decimal rounds the double's shortest decimal text half up,
    -- no tie mode of the product the reference rounds (spark-double-to-decimal,
    -- rulings 278 and 414): loose, as `Spark.doubleToDecimal` states nothing of it.
    (some "cast.dec", "decimal_rescale", .loose ["TIE_AWAY_FROM_ZERO", "TIE_TO_EVEN", "TRUNCATE"]),
    -- `||` is NULL where an input is (spark-concat), the form the writer emits for
    -- `str_concat`; `concat_ws` skips NULLs, and no plan writes it (ruling 282).
    (some "str.concat", "null_handling", .oneOf ["ACCEPT_NULLS"])] ++
    uncharacterized prototypeSlice

/-- The note of Spark's `writer_sort` rows (#2824, ruling 358). -/
def ObsRow.writerSortNote : String :=
  "An ordered `first`, `last` or `array_agg` takes the ends or the values of the group's rows sorted by `array_sort` with the writer's comparator (`_sorted`, spark-sorted-pick-rendering): the verdict rests on that sort, which no proof covers (#2824). Keys that hold a list are refused (#3004). Without an order, Spark's own `first` and `collect_list` run; they carry the label too, the table having no row per ordering."

def Profile.spark.obs : ObsTable := [
  -- `||` propagates NULL (spark-concat), the reference's ACCEPT_NULLS (ruling 282).
  (some "str.concat", "null_handling", (ObsRow.native ["spark-concat"]).proved "Lowering.spark_exact_except"),
  (none, "overflow", (ObsRow.native ["spark-int-arith", "spark-int-abs", "spark-int-modulus", "spark-int-pow"]).proved "Rel.spark_sound"),
  -- A `BIGINT` partial sum raises by the order of the rows; the writer sums
  -- exact `DECIMAL(38,0)` values (`Spark.partial_sums_fit`).
  (some "agg.isum", "overflow", (ObsRow.shimmed "int_sum_decimal"
      "an integer SUM written over exact decimals" ["spark-sum-int", "spark-exec-parallel"]).proved
    "Spark.partial_sums_fit"),
  (some "int.div", "overflow", (ObsRow.native ["spark-int-divide"]).proved "Rel.spark_sound"),
  (none, "on_division_by_zero", (ObsRow.native ["spark-int-divide", "spark-int-modulus", "spark-double-modulus"]).proved
    "Rel.spark_sound_or_raises"),
  -- Plain `/` (#1846): a zero divisor of either sign raises `DIVIDE_BY_ZERO`, as
  -- `sparkBin .fdivIeee` says.
  (some "fp.div", "on_division_by_zero", (ObsRow.native ["spark-double-divide"]).proved
    "Rel.spark_sound_or_raises"),
  (none, "on_domain_error", (ObsRow.native ["spark-math-domain", "spark-double-divide", "spark-int-divide", "spark-int-pow"]).proved "Rel.spark_sound"),
  -- Spark's `power` casts both arguments to `DOUBLE`, and neither an overflow nor a
  -- negative exponent raises (spark-int-pow): the writer writes an integer power as
  -- checked products, a shim, as DuckDB's does.
  (some "int.pow", "overflow", (ObsRow.shimmed "integer power as checked products"
      "integer power as checked products" ["spark-int-pow"]).tracking 2544),
  (some "int.pow", "on_domain_error", (ObsRow.shimmed "integer power as checked products"
      "integer power as checked products" ["spark-int-pow"]).tracking 2544),
  -- `log(b, x)` is NULL for `x ≤ 0` and `+∞` for `log(1, x)` (spark-math-domain): the
  -- writer guards its domain and raises where the reference does.
  (some "fp.log", "on_domain_error", (ObsRow.shimmed "log(b, x) domain guard"
      "log(b, x) domain guard" ["spark-math-domain"]).tracking 2544),
  (none, "division_type", (ObsRow.native ["spark-int-modulus", "spark-double-modulus"]).proved "Rel.spark_sound"),
  (some "int.div", "division_type", (ObsRow.native ["spark-int-divide"]).proved "Rel.spark_sound"),
  (some "int.mod", "division_type", (ObsRow.native ["spark-int-modulus"]).proved "Rel.spark_sound"),
  -- Decimal `%` truncates, exactly, at Substrait's type; ANSI raises by zero (D62).
  (some "dec.mod", "division_type", (ObsRow.native ["spark-decimal-modulus"]).proved "Rel.spark_sound"),
  (some "dec.mod", "on_division_by_zero", (ObsRow.native ["spark-decimal-modulus"]).proved
    "Rel.spark_sound_or_raises"),
  (none, "min_mod_neg_one", (ObsRow.native ["spark-int-modulus"]).proved "Rel.spark_sound"),
  (none, "rounding", (ObsRow.native ["spark-double-arith", "spark-double-divide", "spark-ieee-arith-linux-x86-64", "spark-ieee-arith-macos-arm64", "spark-var-stddev"]).proved "Rel.spark_sound"),
  -- `Rel.spark_sound` takes `round(x, d)` as Spark's own call with the reference's value, which it
  -- is not (`Lowering.sparkRenderings`), so it is not this row's theorem (ruling 576).
  (some "fp.round", "rounding", ({ ObsRow.native ["spark-round"] with
    note := "round(x) rounds halves away from zero and bround(x) to even; round(x, d) rounds the double's shortest decimal text (round(1.005, 2) is 1.01, the portable profile's 1.00), so the writer computes ROUND(x · 10ᵈ) / 10ᵈ as the portable semantics does (FloatCode.roundTo) and never calls it." }).tracking 2544),
  -- Read by days and months added to a date, months added to a timestamp, `date_diff` and
  -- `date_bin`: a plan is proved to keep them inside the calendar, or the writer checks the
  -- value. A timestamp plus an interval is integer arithmetic, doesn't read the option and may
  -- leave the calendar.
  (none, "date_range", (ObsRow.native ["spark-date-range"]).tracking 2544),
  (none, "nan_creation", (ObsRow.native ["spark-double-arith", "spark-nonfinite-aggregates", "spark-double-divide", "spark-double-modulus"]).proved "Rel.spark_sound"),
  (none, "float_overflow", (ObsRow.native ["spark-double-arith", "spark-double-divide", "spark-nonfinite-aggregates"]).proved "Shim.makes_infinite"),
  -- A finite partial sum that overflows beside an infinity is NaN, as on DuckDB (ruling 417,
  -- #3802); the written plan raises where the inputs do not explain the value.
  (some "agg.fsum", "float_overflow",
    (ObsRow.native ["spark-sum-partial-overflow", "spark-nonfinite-aggregates"]).proved
      "Shim.sum_unexplained"),
  -- A variance or covariance whose correctly rounded value overflows is `+inf`
  -- (spark-nonfinite-aggregates, #1601). `Shim.makes_infinite` is about binary
  -- operations; no theorem states Spark's aggregate guard yet (#185).
  (some "agg.var", "float_overflow", (ObsRow.native ["spark-nonfinite-aggregates"]).tracking 2544),
  (some "agg.stat", "float_overflow", (ObsRow.native ["spark-nonfinite-aggregates"]).tracking 2544),
  -- Values are raw (D31), and the zeros are one at `=`, `<`, keys and
  -- partitions; MIN and MAX keep whichever zero came first, a member of the class.
  -- Arithmetic is IEEE's per row, and comparisons hold the zeros equal, on every run; MIN
  -- and MAX keep either zero (`Profile.spark.reruns`, ruling 291).
  (none, "zero_sign", ({ ObsRow.native ["spark-zero-sign", "spark-zero-order", "spark-double-modulus", "spark-float-power-atan2", "spark-math-domain"] with
    rerun := some Obs.exact }).tracking 2544),
  -- At its keys the zeros are one at inner, left, semi and anti joins, `GROUP BY`, `DISTINCT`
  -- and `PARTITION BY`, and a group key comes out `0.0` (spark-float-keys, ruling 309 K3).
  (some "rel.keys", "zero_sign", (ObsRow.native ["spark-float-keys", "spark-zero-order"]).tracking 2544),
  -- A sort key: NaN above every number, the zeros peers, a list's NULL element least.
  (some "rel.sort", "nan_order", (ObsRow.native ["spark-nan-order"]).tracking 2544),
  (some "rel.sort", "zero_sign", (ObsRow.native ["spark-zero-order"]).tracking 2544),
  (some "rel.sort", "list_null_order", ({ ObsRow.native ["spark-list-order"] with
    cls := .refused
    note := "Spark sorts a NULL element of a list least (spark-list-order), where the portable semantics sorts it greatest: the spark writer does not write sort keys with lists yet (#3004)." }).tracking 2544),
  -- A double or decimal to integer cast truncates natively
  -- (spark-cast-double-to-int, ruling 273).
  (some "cast.num", "float_to_int", (ObsRow.native ["spark-cast-double-to-int"]).proved
    "Rel.spark_sound"),
  -- `atan2` of a zero: `π` where the reference gives `-π`, a difference in value that
  -- `zeros := .canon` does not describe: refused (the lowering refuses it too,
  -- `Lowering.spark_refuses`). `power` and `atan2` are refused at `rounding` too, so neither
  -- inherits the unary functions' row (ruling 163). A refused row names no theorem: nothing
  -- runs, and `Lowering.spark_refuses` says only that the table has no entry (ruling 576).
  -- The unary functions keep a zero's sign (spark-unary-zero-sign).
  -- IEEE's per row, as every engine's arithmetic: two runs agree (ruling 291).
  (some "fp.elem", "zero_sign", ({ ObsRow.native ["spark-unary-zero-sign"] with
    rerun := some Obs.exact }).proved "Rel.spark_sound"),
  (some "fp.atan2", "zero_sign", ({ ObsRow.native ["spark-zero-sign", "spark-float-power-atan2", "spark-math-domain"] with
    cls := .refused, rerun := some Obs.exact }).tracking 2544),
  (some "fp.atan2", "rounding", ({ ObsRow.native ["spark-elem-rounding"] with
    cls := .refused }).tracking 2544),
  (some "fp.atan2", "round_zero_sign", ({ ObsRow.native ["spark-zero-sign", "spark-float-power-atan2"] with
    cls := .refused }).tracking 2544),
  (some "fp.pow", "rounding", ({ ObsRow.native ["spark-elem-rounding"] with
    cls := .refused }).tracking 2544),
  -- `round` emits `+0.0` through a decimal; `ceil` is a `BIGINT`, which the
  -- lowering's template casts back to a double (`Spark.fceilEntry`).
  (none, "round_zero_sign", (ObsRow.native ["spark-round", "spark-floor-ceil-bigint", "spark-float-round-floor"]).proved "Rel.spark_sound"),
  -- `StrictMath.pow(1, ±∞)` is NaN; the lowering refuses double `power`
  -- (spark-elem-rounding, `Lowering.spark_refuses`).
  (none, "pow_one_inf", ({ ObsRow.native ["spark-math-domain", "spark-elem-rounding", "spark-float-power-atan2"] with
    cls := .refused }).tracking 2544),
  -- `exp`, `ln`, `log10` and `log(b, x)` are `StrictMath`'s (fdlibm), `log2` is
  -- `ln x / ln 2`, and the trigonometric functions are `java.lang.Math`'s, each
  -- within the ulps of spark-elem-rounding of libm's value, which the reference
  -- takes. The ulps are measured, and a proof takes them as the profile's (`Evidence.given`).
  (some "fp.elem", "rounding", ({ ObsRow.approxWithin "plan" ["spark-elem-rounding", "spark-ulp-libm"] with
    note := "StrictMath and java.lang.Math, S + R ulps of libm's value per call (spark-ulp-libm, EngineProfile.elemUlps); sin, cos and tan only up to |x| ≤ 2²⁰." }).tracking 2544),
  (some "fp.log", "rounding", ({ ObsRow.approxWithin "plan" ["spark-elem-rounding", "spark-ulp-libm"] with
    note := "StrictMath's logarithms, and log2 as ln x / ln 2 (two roundings), S + R ulps of libm's value per call (spark-ulp-libm, EngineProfile.elemUlps)." }).tracking 2544),
  (none, "nan_kind", (ObsRow.upTo { zeros := .canon } ["spark-nan-sign", "spark-literal-sign", "spark-negated-nan-literal"]).tracking 2544),
  (none, "nan_order", (ObsRow.native ["spark-nan-order", "spark-nan-is-null"]).tracking 2544),
  (none, "nan_equality", (ObsRow.native ["spark-nan-equality", "spark-nan-is-null"]).tracking 2544),
  -- Partial sums merged in the order the tasks finish: trees the reference
  -- allows, within #85's bound, varying run to run with the partitioning.
  (none, "sum_order", ObsRow.fsumOrder ["spark-sum-double", "spark-avg-double"]
    ["spark-sum-double", "spark-avg-double", "spark-exec-parallel"]),
  (some "agg.fsum", "rounding", ObsRow.fsumRounding
    ["spark-double-arith", "spark-sum-double", "spark-avg-double"]
    "Each addition is the JVM's, rounded to nearest, ties to even (spark-double-arith); the sum is plain additions in an order the partitioning sets (spark-sum-double), a FLOAT column summed in DOUBLE, and AVG divides it once by the count (spark-avg-double): StdModel.TreeSum and fl(s / n), which epsilon_sum_cr and epsilon_avg_cr bound for any rounding to nearest."),
  (none, "avg_int_result", (ObsRow.shimmed "int_avg_decimal"
      "the mean of integers written over exact decimals" ["spark-avg-int"]).proved
      "Shim.avg_trunc"),
  (none, "empty_group_aggregates", (ObsRow.native ["spark-sum-int", "spark-sum-double"]).tracking 2544),
  (some "agg.seq", "empty_group_aggregates", (ObsRow.native ["spark-string-agg"]).tracking 2544),
  -- `[]` for no values: the checker writes NULL through a `COUNT` (`AggShimKind.collect`,
  -- ruling 316).
  (some "agg.list", "empty_group_aggregates", (ObsRow.shimmed "collect_nulls_empty"
      "an array_agg written without NULLs, and NULL for no values"
    ["spark-collect-empty"]).proved "Rel.AllowedI.aggShims"),
  -- `collect_list` skips a NULL itself, as the reference does.
  (some "agg.list", "agg_nulls", (ObsRow.native ["spark-collect-empty"]).tracking 2544),
  -- Unstated, Spark puts NULLs first in an ascending key; the writer states
  -- each key's placement (`Shim.null_order`).
  (none, "null_order", (ObsRow.shimmed "null_order"
      "NULLs sorted as the portable semantics sorts them" ["spark-null-order"]).proved "Shim.null_order"),
  (none, "clustered", (ObsRow.shimmed "sort on the keys"
      "sort on the keys" ["spark-clustered"]).tracking 2544),
  -- After a shuffle, ties come in the order the partitions' rows arrive.
  (none, "tie_order", ({ ObsRow.native ["spark-sort-stability", "spark-window-values", "spark-rank", "spark-first-last", "spark-string-agg"] with
    rerun := some { rows := .tiesPermuted, elements := .multiset },
    rerunEvidence := .probed ["spark-sort-stability", "spark-exec-parallel"] }).tracking 2544),
  -- The checker writes the measure again with `AND NOT v IS NULL` in its filter
  -- (`Rel.aggShims`, `AggShimKind.nulls`), and the SQL path carries it: `first(v)
  -- FILTER (WHERE …)`, or the end of `collect_list(…) FILTER (WHERE …)` sorted
  -- (`Dialect.agg_filter`, ruling 347). Spark refuses `first` over a window, so the
  -- grouped aggregate is the row's only context (ruling 351).
  (some "agg.first", "agg_nulls",
    (ObsRow.shimmed "agg_nulls"
        "FIRST and LAST written to skip NULLs" ["spark-first-last", "spark-first-last-rendering"]).proved
      "Rel.AllowedI.aggShims"),
  (none, "tie_pick", ({ ObsRow.native ["spark-first-last"] with
    rerun := some { rows := .tiesPermuted },
    rerunEvidence := .probed ["spark-first-last", "spark-exec-parallel"] }).tracking 2544),
  -- With an order, `first`, `last` and `array_agg` take the ends or the values of the
  -- group's rows sorted by `array_sort` with the writer's comparator (`_sorted`), which
  -- no lowering entry covers: a named exception (ruling 358, #2824). The ties stay open.
  (some "agg.first", "tie_pick", ({ ObsRow.shimmed "writer_sort"
      "the group's rows sorted by the writer"
      ["spark-first-last", "spark-sorted-pick-rendering"] with
    rerun := some { rows := .tiesPermuted },
    rerunEvidence := .probed ["spark-first-last", "spark-exec-parallel"],
    note := ObsRow.writerSortNote }).tracking 2544),
  (some "agg.list", "tie_order", ({ ObsRow.shimmed "writer_sort"
      "the group's rows sorted by the writer"
      ["spark-sort-stability", "spark-window-values", "spark-sorted-pick-rendering", "spark-first-last"] with
    rerun := some { rows := .tiesPermuted, elements := .multiset },
    rerunEvidence := .probed ["spark-sort-stability", "spark-exec-parallel"],
    note := ObsRow.writerSortNote }).tracking 2544),
  -- The writer calls Spark's `substring` with starts of at least 1 (`Dialect.substring`), and
  -- `Rel.spark_sound` takes the native call as the reference's.
  (none, "negative_start", (ObsRow.native ["spark-substring"]).tracking 2544),
  -- Spark's `substring` reads a start of 0 as 1, where the portable semantics puts it left of the
  -- string. The mapping of a start below 1 is the option's shim (ruling 692, R18).
  (none, "zero_start", (ObsRow.shimmed "substr_from_one"
      "a substring taken from position 1 where its start is before it"
    ["spark-substring"]).proved "Shim.substr_from_one"),
  -- An offset outside the range gives a string where the reference raises. It is never returned:
  -- a plan is proved not to have one, or the writer checks it.
  (none, "substring_range", (ObsRow.native ["spark-substring-range"]).tracking 2544),
  -- The engine's own value past ASCII is never returned: a plan is proved to have ASCII text
  -- there, or the written query checks it.
  (none, "non_ascii_text", (ObsRow.native ["spark-string-plain", "spark-regex", "spark-ilike-past-ascii"]).tracking 2544),
  (some "fp.round", "float_to_int", (ObsRow.native ["spark-float-round-floor"]).tracking 2544),
  (none, "distribution", (ObsRow.native ["spark-var-stddev"]).tracking 2544),
  (some "agg.var", "stat_degenerate", (ObsRow.native
    ["spark-var-stddev", "spark-var-pop-one-nan"]).tracking 2544),
  -- `CORR` is NULL too where a side's squares underflow (spark-corr-underflow), which isn't a NULL
  -- case of the reference's: the written query raises there (ruling 520).
  (some "agg.stat", "stat_degenerate", (ObsRow.native
    ["spark-corr", "spark-stat-degenerate-pairs", "spark-corr-underflow"]).tracking 2544),
  (none, "case_sensitivity", (ObsRow.native ["spark-match-functions"]).proved "Rel.spark_sound"),
  (none, "string_positions", (ObsRow.native ["spark-strpos", "spark-substring"]).proved "Rel.spark_sound"),
  -- Each frame's values are added in some order, which no fact fixes between runs: within
  -- the plan's bound of each other (ruling 291).
  (none, "window_sum_algo", ({ ObsRow.approxWithin "plan" ["spark-window-agg"] with
    rerun := some { floats := .within "plan" } }).tracking 2544),
  -- This row holds for `COVAR_*` and `CORR` (`agg.stat`): `float-bounds` proves them for Spark's
  -- own merge (`core_cov_spark`, `core_corr_spark`, #5240), nested at most 59 deep. Over any tree
  -- `COVAR_*`'s tolerance would be wrong, and Spark nests at most 7 (spark-stat-merge-depth,
  -- ruling 523).
  (none, "stat_algo", ({ ObsRow.approxWithin "plan" ["spark-covar", "spark-covar-zero-sign", "spark-corr", "spark-stat-merge-depth"] with
    rerun := some { floats := .within "plan" },
    note := "Welford's update and Spark's merge of partitions, `ck.l + ck.r + dx * dyN * n1 * n2`. The theorem covers merges nested at most 59 deep, and Spark nests them at most 7 deep (spark-stat-merge-depth)." }).proved
    "FloatBounds.StdModel.core_cov_spark"),
  -- `var_pop` and `stddev_pop` of one NaN are NaN (spark-var-pop-one-nan): Spark's
  -- variance needs no NaN guard, where DuckDB's does (DD-3). The SQL writer reads
  -- this row (`Dialect.var_nan`): without a shim, it writes Spark's own `VAR_*`.
  (some "agg.var", "stat_algo", ({ ObsRow.approxWithin "plan" ["spark-var-stddev", "spark-var-pop-one-nan"] with
    rerun := some { floats := .within "plan" },
    note := "Welford's update and the merge of partitions, each in Spark's own form (`delta * (delta - deltaN)`, `delta * deltaN * n1 * n2`), over any tree of merges; a NaN among the values gives NaN, one NaN included (spark-var-pop-one-nan), so the written plan carries no NaN guard; an infinity raises first (#257)." }).proved "FloatBounds.StdModel.core_var_spark"),
  -- `lo + (hi - lo) · w`, as Polars's: NaN with a `-∞` lower neighbour, `+∞` where `hi - lo` overflows (spark-quantile).
  (none, "quantile_interp", ObsRow.quantGuard "Spark's" "spark-quantile"),
  (none, "decimal_rescale", (ObsRow.native ["spark-decimal-arith", "spark-decimal-compare-scale"]).tracking 2544),
  -- A double to a decimal: the native cast rounds the shortest decimal text
  -- (spark-double-to-decimal), so the writer rounds the double product half away
  -- from zero (`SparkDialect.decimal_cast`); a decimal to a smaller scale is
  -- native, `ROUND_HALF_UP` (spark-decimal-arith).
  (some "cast.dec", "decimal_rescale", (ObsRow.shimmed "decimal_cast"
    "a double cast to a decimal rounded half away from zero"
    ["spark-double-to-decimal", "spark-decimal-arith"]).tracking 2544),
  -- `-x` and `abs` round past 34 digits (SP-1); the writer's `0 - x` is exact
  -- where its type keeps the scale, and a type past 38 digits at a scale
  -- above 6, which Spark would round, is refused.
  (some "dec.arith", "overflow", (ObsRow.shimmed "decimal_negate_sub"
    "a decimal negation written as 0 - x"
    ["spark-decimal-negate", "spark-decimal-arith"]).proved "Spark.decimal_negate_sub")]

/-- What reruns give at the options a plan may read without an observation row here
(ruling 291). `MIN` and `MAX` keep the first of two equal zeros in a partition
(spark-zero-order), and partitions merge by their order, so two runs give the same zero up
to its sign. A group or distinct key of a zero is `0.0` on every run (spark-float-keys). The
others are functions of each row's values, or fixed choices, as their
facts pin. -/
def Profile.spark.reruns : RerunTable := [
  rerunOneZeroOn (some "agg.order") "zero_sign" ["spark-zero-order"],
  rerunExactOn (some "rel.keys") "zero_sign" ["spark-float-keys", "spark-zero-order"],
  rerunExactOn (some "rel.sort") "zero_sign" ["spark-zero-order"],
  rerunExactOn (some "agg.first") "zero_sign" ["spark-first-last"],
  rerunExactOn (some "time.arith") "date_range" ["spark-date-range"],
  rerunExactOn (some "time.arith") "time_interval_months" ["spark-time-type"],
  rerunExactOn (some "agg.var") "distribution" ["spark-var-stddev"],
  rerunExactOn (some "agg.var") "stat_degenerate" ["spark-var-stddev"],
  rerunExactOn (some "agg.stat") "stat_degenerate" ["spark-corr", "spark-corr-underflow"],
  rerunExactOn (some "fp.floor") "float_to_int" ["spark-floor-ceil-bigint"],
  -- `<<` and `>>` take the count modulo 64 (spark-int-shift): the lowering's
  -- `Spark.shiftTemplate` raises outside `[0, 64)`, as the reference does
  -- (`Spark.shift_agree`).
  rerunExactOn (some "int.shift") "shift_range" ["spark-int-shift"],
  rerunExactOn (some "str.case") "case_mapping" ["spark-case"],
  rerunExactOn (some "str.case") "char_set" ["spark-case"],
  -- A logarithm of zero is NULL (spark-math-domain), the core's `NULL` at
  -- `on_log_zero`. The option is outside the prototype slice, so, as on
  -- DuckDB and Polars, this rerun line states it and no row does.
  rerunExactOn (some "fp.log") "on_log_zero" ["spark-math-domain"],
  rerunExactOn (some "str.ascii") "non_ascii_text" ["spark-string-plain"],
  rerunExactOn (some "str.sub") "substring_range" ["spark-substring-range"]]

/-- What each shim Spark's rows name costs at run time. -/
def Profile.spark.shimCosts : List (String × ShimCost) :=
  [("int_sum_decimal", .expression), ("int_avg_decimal", .expression),
   ("null_order", .argument), ("sort on the keys", .sort), ("decimal_negate_sub", .expression),
   ("decimal_cast", .expression), ("quantile_guard", .sort), ("agg_nulls", .expression),
   ("collect_nulls_empty", .expression), ("writer_sort", .sort), ("substr_from_one", .expression),
   ("integer power as checked products", .expression), ("log(b, x) domain guard", .expression)]

theorem Profile.spark_leB : Profile.spark.table.leB Profile.core.table = true := by
  decide +kernel

theorem Profile.spark_le_core : Profile.spark.table.Le Profile.core.table :=
  ProfileTable.le_of_leB Profile.spark_leB

variable [Boxes.Ambient]

/-- `Allowed_spark ⊆ Allowed_core`. -/
theorem Rel.allowed_spark_core {cat : Catalog} {r : Rel} {out : Relation}
    (h : r.AllowedP Profile.spark.table cat out) : r.AllowedP Profile.core.table cat out :=
  Rel.AllowedP_mono Profile.spark_le_core h

-- A clustered key has an order (`ProfileTable.sortedP_nil`; ruling 631, amendment E).
#guard (Profile.spark.table).clusters

end Substrait
