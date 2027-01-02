import Sverify.Engines.Tables
import Sverify.DuckDB.Functions

/-!
# DuckDB's choice table and observation rows (#444, step 3a)

DuckDB's choices and observation rows, from its facts
(`engines/duckdb/facts/`), pinned to the version they were probed at (D14).
The rows cover the prototype slice: integer `+ - × /` and `%`, `SUM` and
`AVG` of integers and doubles, double arithmetic, and an `ORDER BY`'s NULL
order, clustering and ties, with what these need (zeros, NaNs, rounding).
Decimal rows state the SQL the printer writes, which `Profile.duckdb` models,
so they are tested and never proved until DuckDB's own decimal functions are
in the profile (#1985).
Every other option is left as the core has it (`loose` over its behaviours):
not characterized, so anything. The exceptions are a group's option that a fact
pins at the reference's choice (ruling 376), each with its fact.

The table refines the core for every setting, by `decide`
(`Profile.duckdb_le_core`), hence `Rel.AllowedP_mono` gives
`Allowed_duckdb ⊆ Allowed_core`. `Profile.duckdb s`, the semantic profile the
lowering proves its shims against, stays as it is; its table names what it
models.

Each observation row says how the engine's behaviour relates to the
reference's: an error-side option refines on the reference's non-raising
domain, so a verified plan needs no shim there (`docs/core-semantics.md`,
"What strictness buys"); a value-side one names its shim. The machinery is
engines-common (`engines/Sverify/Engines/Tables.lean`); `builtinEngines`
(`SubstraitLean/EngineTables.lean`) lists this table beside the others.
-/

namespace Substrait

/-- DuckDB 2.0.0 under the settings `s`. -/
def Profile.duckdb.table (s : DuckDBSettings) : ProfileTable where
  name := "duckdb"
  version := "2.0.0"
  choices := [
    (none, "overflow", .asked ["ERROR"] ["ERROR"]),
    (none, "on_division_by_zero", .oneOf [if s.errorOnDivZero then "ERROR" else "NULL"]),
    -- `/` and `%` of doubles by a zero: IEEE's `±∞` or NaN with `ieee_floating_point_ops`
    -- on; without it the integers' error, or NULL with `error_on_division_by_zero` off
    -- too (`duckZero`; duckdb-R5, duckdb-R15-double-arith, duckdb-R15-double-modulus).
    (some "fp.div", "on_division_by_zero",
      .oneOf [if s.ieeeOps then "IEEE" else if s.errorOnDivZero then "ERROR" else "NULL"]),
    (some "fp.mod", "on_division_by_zero",
      .oneOf [if s.ieeeOps then "IEEE" else if s.errorOnDivZero then "ERROR" else "NULL"]),
    (none, "on_domain_error", .oneOf [if s.ieeeOps then "NAN" else "ERROR"]),
    -- `atan2(0, 0)` is 0 and `atan2(±0, x < 0)` is `±π` (duckdb-R15-atan2), a finite
    -- value no behaviour of the option names: uncharacterized.
    (some "fp.atan2", "on_domain_error", .loose ["NAN", "NULL", "ERROR"]),
    (some "int.div", "on_domain_error", .any),
    (some "int.pow", "on_domain_error", .any),
    (none, "division_type", .asked ["TRUNCATE"] ["TRUNCATE"]),
    (some "int.div", "division_type", .asked ["TRUNCATE"] ["TRUNCATE"]),
    (some "int.mod", "division_type", .asked ["TRUNCATE"] ["TRUNCATE"]),
    -- `MIN % -1` raised at 2.0.0 and is 0 at 2.0.1 (duckdb-int-modulus-min-neg-one): the
    -- table holds at both versions.
    (none, "min_mod_neg_one", .oneOf ["ERROR", "ZERO"]),
    (none, "rounding", .asked ["TIE_TO_EVEN"] ["TIE_TO_EVEN"]),
    -- `round` rounds half away from zero and `round_even` half to even, the form the
    -- writer gives `TIE_TO_EVEN` (duckdb-round-even).
    (some "fp.round", "rounding", .asked ["TIE_AWAY_FROM_ZERO", "TIE_TO_EVEN"] ["TIE_AWAY_FROM_ZERO"]),
    -- `float_to_int` (ruling 273): a cast's conversion is the engine's own;
    -- elsewhere it stays uncharacterized.
    (none, "float_to_int", .loose ["TRUNCATE", "TIE_AWAY_FROM_ZERO", "TIE_TO_EVEN"]),
    -- `CAST` of a double rounds half to even, of a decimal half away from zero
    -- (duckdb-R9): `cast.num` holds both.
    (some "cast.num", "float_to_int", .oneOf ["TIE_TO_EVEN", "TIE_AWAY_FROM_ZERO"]),
    -- `round`, `floor` and `ceil` return a double, already whole: no conversion takes place
    -- (duckdb-float-round-floor-fp32).
    (some "fp.round", "float_to_int", .oneOf ["TRUNCATE"]),
    (some "fp.floor", "float_to_int", .oneOf ["TRUNCATE"]),
    -- Dates and timestamps go on past 0001-01-01 … 9999-12-31, and raise past the limits of
    -- DuckDB's own types (duckdb-date-range).
    (none, "date_range", .oneOf ["ERROR", "COMPUTE"]),
    -- `substring` raises outside `[-2³², 2³²)`, as the reference does (duckdb-substring-range).
    (none, "substring_range", .oneOf ["ERROR"]),
    -- Text past ASCII gives the engine's own value (duckdb-text-past-ascii), where the
    -- written query's guard raises.
    (none, "non_ascii_text", .oneOf ["ERROR", "COMPUTE"]),
    -- `variance` and `stddev` are the sample's, `var_pop` the population's
    -- (duckdb-var-distribution).
    (none, "distribution", .asked ["SAMPLE", "POPULATION"] ["SAMPLE"]),
    -- `VAR_*`, `STDDEV_*` and `COVAR_*` of too few values are NULL (duckdb-var-distribution,
    -- duckdb-stat-degenerate-pairs). `CORR` of one pair or a constant side is NaN, and of no pairs
    -- NULL (duckdb-corr).
    (none, "stat_degenerate", .oneOf ["NULL"]),
    (some "agg.stat", "stat_degenerate", .oneOf ["NULL", "NAN"]),
    (none, "nan_creation", .oneOf ["NAN"]),
    (none, "float_overflow", .oneOf ["INFINITY"]),
    (none, "zero_sign", .oneOf ["ONE_ZERO"]),
    (none, "round_zero_sign", .oneOf ["IEEE"]),
    -- `atan2(-0.0, 1)` is `-0.0`, the reference's member, and an underflow keeps its sign
    -- (duckdb-R15-atan2, rulings 317, 318).
    (some "fp.atan2", "round_zero_sign", .oneOf ["ANY"]),
    -- C's `pow`: `power(1, ±∞)` is 1 (D40).
    (none, "pow_one_inf", .oneOf ["ONE"]),
    (none, "nan_kind", .oneOf ["IEEE"]),
    (none, "nan_order", .oneOf ["GREATEST"]),
    (none, "nan_equality", .oneOf ["NAN_IS_NAN"]),
    -- A NULL element sorts above every value, in `<` and in MIN and MAX (duckdb-R11).
    (none, "list_null_order", .oneOf ["GREATEST"]),
    -- Sequential at one thread; partials merged in finishing order at more, or
    -- spilled; a constant vector as one `fl(k · x)` (#633).
    (none, "sum_order", .oneOf ["ANY", "SCALED_CONSTANT"]),
    -- DuckDB's `avg` of integers is a `DOUBLE` (duckdb-avg-int); the writer's `int_avg`
    -- shim gives the reference's mean (the observation row).
    (none, "avg_int_result", .oneOf ["FP64"]),
    (none, "empty_group_aggregates", .oneOf ["NULL"]),
    (none, "null_order", .asked ["NULLS_FIRST", "NULLS_LAST"] ["NULLS_LAST"]),
    (none, "clustered", .oneOf ["ADJACENT"]),
    (none, "tie_order", .oneOf ["ANY"]),
    (none, "tie_pick", .oneOf ["FIRST_READ"]),
    -- `first` and `last` keep a NULL (duckdb-agg-keeps-nulls, D78).
    (some "agg.first", "agg_nulls", .oneOf ["KEEP"]),
    -- `list` keeps a NULL too (duckdb-agg-keeps-nulls, ruling 330).
    (some "agg.list", "agg_nulls", .oneOf ["KEEP"]),
    (none, "negative_start", .asked ["WRAP_FROM_END"] ["WRAP_FROM_END"]),
    (none, "zero_start", .oneOf ["LEFT_OF_BEGINNING"]),
    (none, "case_sensitivity", .asked ["CASE_SENSITIVE"] ["CASE_SENSITIVE"]),
    (none, "string_positions", .oneOf ["ONE_BASED_CHARS"]),
    -- A segment tree of fanout 16 for framed windows, per-thread partials
    -- for a whole-partition frame, a running sum for a streaming running
    -- total, each frame anew without the optimizer (duckdb-window-sum-order).
    (none, "window_sum_algo", .oneOf ["TREE", "RUNNING_ADD", "RECOMPUTE"]),
    (none, "stat_algo", .oneOf ["WELFORD_CHAN"]),
    (none, "quantile_interp", .oneOf ["LINEAR"]),
    -- Every drop of decimal places rounds half away from zero: a decimal's result
    -- and a cast to a smaller scale, and a double's cast to a decimal
    -- (duckdb-decimal-arith, ruling 376). No other group reads the option.
    (none, "decimal_rescale", .loose ["TIE_AWAY_FROM_ZERO", "TIE_TO_EVEN", "TRUNCATE"]),
    (some "dec.arith", "decimal_rescale", .oneOf ["TIE_AWAY_FROM_ZERO"]),
    (some "cast.dec", "decimal_rescale", .oneOf ["TIE_AWAY_FROM_ZERO"]),
    -- Options outside the slice that a fact pins at the reference's choice
    -- (ruling 376): `ntile` fills the standard's buckets (duckdb-ntile).
    -- `||` is NULL where an input is (duckdb-null-concat), the form every writer
    -- emits for `str_concat`; DuckDB's `concat` skips NULLs, and no plan writes it
    -- (ruling 282).
    (some "str.concat", "null_handling", .oneOf ["ACCEPT_NULLS"])] ++
    uncharacterized prototypeSlice

def Profile.duckdb.obs : ObsTable := [
  -- `||` propagates NULL (duckdb-null-concat), the reference's ACCEPT_NULLS (ruling 282).
  (some "str.concat", "null_handling", (ObsRow.native ["duckdb-null-concat"]).proved "Lowering.duckdb_exact"),
  -- A default row covers every group that takes its option: `proved` where the
  -- listed facts support the model at each of them; a group they do not cover
  -- has a row of its own (ruling 185).
  (none, "overflow", (ObsRow.native ["duckdb-R1", "duckdb-R15-int-arith", "duckdb-R1-min",
    "duckdb-R15-int-modulus"]).proved "Lowering.duckdb_exact"),
  -- DuckDB's `power` is of doubles (duckdb-int-pow): sverify writes an integer
  -- power as checked products, a shim, tested; integer powers are After 1.0
  -- (ruling 227). Decimals are as the printer writes them (`Profile.duckdb`
  -- states that SQL, not DuckDB's own functions): tested, not proved.
  (some "int.pow", "overflow", (ObsRow.shimmed "integer power as checked products"
      "integer power as checked products"
    ["duckdb-int-pow"]).tracking 1985),
  (some "dec.arith", "overflow", (ObsRow.native ["duckdb-decimal-arith", "duckdb-decimal-compare-scale"]).tracking 1985),
  -- Rescaling rounds half away from zero, the reference's (duckdb-decimal-arith):
  -- native, tested as every decimal row is (#1985).
  (some "dec.arith", "decimal_rescale", (ObsRow.native ["duckdb-decimal-arith"]).tracking 1985),
  (some "cast.dec", "decimal_rescale", (ObsRow.native ["duckdb-decimal-arith"]).tracking 1985),
  -- Decimal `%` truncates and raises by zero as the reference (D62); its type
  -- is wider, and the written plan casts it back (duckdb-decimal-modulus).
  (some "dec.mod", "division_type", (ObsRow.native ["duckdb-decimal-modulus"]).tracking 1985),
  (some "dec.mod", "on_division_by_zero", (ObsRow.native ["duckdb-decimal-modulus"]).tracking 1985),
  -- `SUM(BIGINT)` is a `HUGEINT`; the written plan casts it back, which raises
  -- where the reference does: a type, not a value, so no shim.
  (some "agg.isum", "overflow", (ObsRow.native ["duckdb-R6"]).tracking 1985),
  (none, "on_division_by_zero", (ObsRow.native ["duckdb-R2", "duckdb-R15-int-divide", "duckdb-R3",
    "duckdb-R4", "duckdb-R15-double-modulus"]).proved "Lowering.duckdb_exact"),
  (some "fp.div", "on_division_by_zero", (ObsRow.native ["duckdb-R5", "duckdb-R15-double-arith"]).proved
    "Lowering.duckdb_exact"),
  (none, "on_domain_error", (ObsRow.native ["duckdb-R15-double-arith", "duckdb-int-div-domain",
    "duckdb-R15-math-domain", "duckdb-R15-atan2", "duckdb-float-math-double"]).proved "Lowering.duckdb_exact"),
  (some "int.pow", "on_domain_error", (ObsRow.shimmed "integer power as checked products"
      "integer power as checked products"
    ["duckdb-int-pow"]).tracking 1985),
  -- DuckDB's `log(b, x)` is `ln x / ln b`, NaN or `±inf` outside the domain with
  -- `ieee_floating_point_ops` on (duckdb-R15-math-domain). `Profile.duckdb` has no
  -- `flogb` case, so the lowering's entry is native and the reference's raise comes
  -- from the writer's guard (`float_logb` under `domain`), tested. #1985 states
  -- DuckDB's quotient in the profile and generates the guard.
  (some "fp.log", "on_domain_error", (ObsRow.shimmed "log(b, x) domain guard"
      "log(b, x) domain guard"
    ["duckdb-R15-math-domain", "duckdb-float-math-double"]).tracking 1985),
  -- `//`, `%` and `%` of doubles truncate (duckdb-R2, duckdb-int-div-domain,
  -- duckdb-R3, duckdb-R15-double-modulus), as `Profile.duckdb` states them.
  (none, "division_type", (ObsRow.native ["duckdb-R2", "duckdb-int-div-domain", "duckdb-R3",
    "duckdb-R15-double-modulus", "duckdb-R15-int-divide", "duckdb-R15-int-modulus"]).proved "Lowering.duckdb_exact"),
  (none, "min_mod_neg_one", (ObsRow.shimmed "MIN % -1 written out"
      "MIN % -1 written out" ["duckdb-R15-int-modulus", "duckdb-int-modulus-min-neg-one"]).proved "Lowering.duckdb_exact"),
  (none, "rounding", (ObsRow.native ["duckdb-float-ieee", "duckdb-ieee-arith-macos-arm64", "duckdb-ieee-arith-linux-x86-64", "duckdb-R15-elementary", "duckdb-float-math-double", "duckdb-stat-arg-types", "duckdb-ulp-arith", "duckdb-ulp-libm"]).tracking 1985),
  -- Read by days and months added to a date, months added to a timestamp, `date_diff` and
  -- `date_bin`: a plan is proved to keep them inside the calendar, or the writer checks the
  -- value. A timestamp plus an interval is integer arithmetic, doesn't read the option and may
  -- leave the calendar.
  (none, "date_range", (ObsRow.native ["duckdb-date-range"]).tracking 1985),
  (none, "nan_creation", (ObsRow.native ["duckdb-R15-double-arith", "duckdb-R15-double-modulus",
    "duckdb-nonfinite-aggregates", "duckdb-R4", "duckdb-float-sum-order"]).proved "Rel.duckdb_shim_sound"),
  -- Values are raw (D31), and the zeros are one at `=`, `<`, keys and
  -- partitions, as the reference has them. MIN, MAX and QUANTILE_DISC return a
  -- member of the class (D31, D45), and so do keys (`IsReps`): DuckDB's pick among
  -- equal zeros depends on row order (duckdb-minmax-zero-sign), so a rerun gives the
  -- same zero up to its sign there (`Profile.duckdb.reruns`). Arithmetic is IEEE's per
  -- row, on every run.
  (none, "zero_sign", ({ ObsRow.native ["duckdb-R14", "duckdb-float-signs", "duckdb-minmax-zero-sign", "duckdb-float-round-floor-fp32", "duckdb-signbit"] with
    rerun := some Obs.exact,
    rerunEvidence := .probed ["duckdb-minmax-zero-sign", "duckdb-R14", "duckdb-float-signs"] }).tracking 1985),
  -- `round` and `ceil` emit IEEE's `-0.0`, the reference's (D75).
  (none, "round_zero_sign", (ObsRow.native ["duckdb-R15-round", "duckdb-round-digits-3", "duckdb-R15-atan2", "duckdb-float-round-floor-fp32"]).proved
    "Lowering.duckdb_exact"),
  (none, "pow_one_inf", (ObsRow.native ["duckdb-pow-one-inf", "duckdb-float-round-floor-fp32"]).proved "Lowering.duckdb_exact"),
  (none, "nan_kind", (ObsRow.upTo { zeros := .canon } ["duckdb-signbit", "duckdb-float-signs"]).tracking 1985),
  (none, "nan_order", (ObsRow.native ["duckdb-arg-min-nulls", "duckdb-nan-order", "duckdb-quantile-disc"]).tracking 1985),
  (none, "nan_equality", (ObsRow.native ["duckdb-nan-equality", "duckdb-nan-is-null"]).proved "Lowering.duckdb_exact"),
  -- `<` of lists is NULL where a NULL element decides it, which DuckDB gives as FALSE or TRUE:
  -- the written `list_lt` finds the first distinct position (`Dialect.list_lt`). MIN and MAX
  -- of lists order a NULL element greatest, as the reference does at `agg.order`.
  (none, "list_null_order", (ObsRow.shimmed "list_lt"
      "list comparisons written element by element" ["duckdb-R11"]).tracking 1985),
  (some "agg.order", "list_null_order", (ObsRow.native ["duckdb-R11"]).tracking 1985),
  -- A sort key: NaN above every number, the zeros peers, a list's NULL element greatest.
  (some "rel.sort", "nan_order", (ObsRow.native ["duckdb-nan-order"]).tracking 1985),
  (some "rel.sort", "zero_sign", (ObsRow.native ["duckdb-R14"]).tracking 1985),
  (some "rel.sort", "list_null_order", (ObsRow.native ["duckdb-R11"]).tracking 1985),
  -- Partials merged in finishing order are trees the reference allows, but a
  -- constant vector's `fl(k · x)` is not known to be one (#633): within #85's
  -- bound of the reference's correctly rounded sum (`StdModel.epsilon_sum_cr`).
  -- Which order depends on the parallel plan, so at two threads or more runs
  -- vary (3 to 4 values in 5 runs), each within the bound. `fsum` (Kahan)
  -- does not vary.
  (none, "sum_order", ObsRow.fsumOrder ["duckdb-sum-double", "duckdb-avg-double", "duckdb-R7", "duckdb-float-sum-order", "duckdb-window-sum-order"]
    ["duckdb-sum-double", "duckdb-avg-double", "duckdb-exec-row-order"]
    "Sequential only at one thread; partials merged in finishing order at more threads or when spilled (ANY); a constant vector, or a constant-compressed segment, is added as one fl(k · x), which is not known to be a tree sum (#633). Every one of them is within the plan's bound of the portable profile's correctly rounded sum (StdModel.epsilon_sum_cr, D25)."),
  (some "agg.fsum", "rounding", ObsRow.fsumRounding
    ["duckdb-float-ieee", "duckdb-sum-double", "duckdb-avg-double", "duckdb-float-sum-order", "duckdb-window-sum-order"]
    "Each addition rounds to nearest, ties to even (duckdb-float-ieee); the sum is sequential runs merged in any tree, with a constant run as one fl(k · x) (duckdb-sum-double), and AVG divides it once by the count (duckdb-avg-double): StdModel.TreeSum (its const case) and fl(s / n), which epsilon_sum_cr and epsilon_avg_cr bound for any rounding to nearest."),
  -- The writer's `int_avg`, `SUM // COUNT` over a HUGEINT sum (ruling 329, R3'):
  -- DuckDB's own `avg` of integers is a `DOUBLE` (duckdb-avg-int).
  (none, "avg_int_result",
    (ObsRow.shimmed "int_avg"
        "the mean of integers written as an exact sum divided by the count" ["duckdb-avg-int",
      "../engines/duckdb/tests/test_duckdb_int_avg.py::test_the_integer_mean_is_the_references", "duckdb-avg-int-rendering"]).proved
      "Shim.avg_trunc"),
  (none, "empty_group_aggregates", (ObsRow.native ["duckdb-sum-double", "duckdb-avg-int"]).tracking 1985),
  (some "agg.seq", "empty_group_aggregates", (ObsRow.native ["duckdb-string-agg-empty"]).tracking 1985),
  -- The printer writes every key's placement (`NULLS FIRST`/`LAST`).
  (none, "null_order", (ObsRow.shimmed "null_order"
      "NULLs sorted as the portable semantics sorts them" ["duckdb-F2", "duckdb-window-frame"]).proved "Shim.null_order"),
  -- The written `ORDER BY` is the model's sort, which `SortAllowed` allows for
  -- a clustered key (`Rel.duckdb_refines`; `test_realizability.py` runs it).
  (none, "clustered", (ObsRow.shimmed "ORDER BY the keys"
      "ORDER BY the keys" ["duckdb-clustered"]).proved "Rel.duckdb_refines"),
  -- Ties come in the order threads read the rows.
  -- `ORDER BY`, `row_number`, `ntile`, `lag` and `list` without a total order:
  -- ties, and a list's elements, come in a different order run to run.
  (none, "tie_order", ({ ObsRow.native ["duckdb-sort-ties", "duckdb-mode-ties"] with
    rerun := some { rows := .tiesPermuted, elements := .multiset },
    rerunEvidence := .probed ["duckdb-sort-ties", "duckdb-mode-ties", "duckdb-exec-row-order"] }).tracking 1985),
  -- The checker writes the measure again with `AND NOT v IS NULL` in its filter
  -- (`Rel.aggShims`, `AggShimKind.nulls`). Grouped, the SQL writer writes that filter
  -- as `first(…) FILTER (WHERE …)` (ruling 347); over a window the written plan states
  -- it as `null_handling: IGNORE_NULLS` (`Write.windowSkip?`, ruling 353), which the
  -- writer renders as `FIRST_VALUE(v IGNORE NULLS)`, and only from it.
  (some "agg.first", "agg_nulls",
    (ObsRow.shimmed "agg_nulls"
        "FIRST and LAST written to skip NULLs" [
      "../engines/duckdb/tests/test_duckdb_first_nulls.py::test_first_and_last_skip_nulls",
      "../engines/duckdb/tests/test_duckdb_window_first_nulls.py::test_first_and_last_skip_nulls", "duckdb-first-last-rendering",
      "duckdb-agg-keeps-nulls"]).proved
      "Rel.AllowedI.aggShims"),
  -- `array_agg` without its NULLs and NULL for none (`AggShimKind.collect`, ruling 330),
  -- through the SQL path `list(…) FILTER (WHERE …)`: the writer writes the plan's
  -- filter as the aggregate's `FILTER` (`Dialect.agg_filter`, ruling 347). No plan
  -- has a windowed `array_agg` (`parseWindow`; ruling 354, pinned by
  -- `test_no_plan_reaches_a_window_list`).
  (some "agg.list", "agg_nulls",
    (ObsRow.shimmed "collect_nulls_empty"
        "an array_agg written without NULLs, and NULL for no values" [
      "../engines/duckdb/tests/test_duckdb_first_nulls.py::test_filtered_measures_and_lists_skip_nulls", "duckdb-collect-empty",
      "duckdb-agg-keeps-nulls"]).proved
      "Rel.AllowedI.aggShims"),
  (none, "tie_pick", ({ ObsRow.native ["duckdb-mode-ties", "duckdb-arg-min-nulls"] with
    rerun := some { rows := .tiesPermuted },
    rerunEvidence := .probed ["duckdb-mode-ties", "duckdb-exec-row-order"] }).tracking 1985),
  -- `round(x, d)` is 2.0.0's `round(x · 10^d) / 10^d`. At 2.0.1 and `1 ≤ d ≤ 22` the
  -- exact product decides a midpoint (duckdb-round-digits-3, #2825), which the profile
  -- does not state yet: the writer writes the formula there (a rendering,
  -- `Lowering.duckdbRenderings`), and `semantics="duckdb"` refuses those digits. So
  -- `Lowering.duckdb_exact`, about 2.0.0's formula, is not this row's theorem (ruling 576).
  (some "fp.round", "rounding", ({ ObsRow.native ["duckdb-R15-round", "duckdb-round-digits-3", "duckdb-float-math-double", "duckdb-ulp-round",
      "duckdb-round-even"] with
    note := "round(x, d) holds at 2.0.0 only: at 2.0.1 and 1 <= d <= 22 the exact product decides a midpoint (duckdb-round-digits-3). The writer writes round(x * 10^d) / 10^d there, a rendering tested against the portable semantics (Lowering.duckdbRenderings, docs/trusted-base.md), and semantics='duckdb' refuses those digits (#2825)." }).tracking 1985),
  -- A double or decimal to integer cast: DuckDB's `CAST` rounds, so the
  -- lowering writes `trunc` first (duckdb-R9, ruling 273).
  (some "cast.num", "float_to_int", (ObsRow.shimmed "trunc before the cast"
      "trunc before the cast" ["duckdb-R9", "duckdb-decimal-trunc"]).proved
    "Lowering.duckdb_exact"),
  (none, "float_overflow", (ObsRow.native ["duckdb-R15-double-arith", "duckdb-double-overflow"]).tracking 1985),
  -- A variance or covariance whose correctly rounded value overflows is `+inf`
  -- (duckdb-double-overflow, #1601).
  -- A finite partial sum that overflows beside an infinity is NaN (ruling 417, #3802); the
  -- written plan raises where the inputs do not explain the value (`Shim.sum_unexplained`).
  (some "agg.fsum", "float_overflow",
    (ObsRow.native ["duckdb-sum-partial-overflow", "duckdb-double-overflow"]).proved
      "Shim.sum_unexplained"),
  (some "agg.var", "float_overflow", (ObsRow.native ["duckdb-double-overflow"]).tracking 1985),
  (some "agg.stat", "float_overflow", (ObsRow.native ["duckdb-double-overflow"]).tracking 1985),
  -- The string functions are the reference's in `Profile.duckdb`, as the facts
  -- find DuckDB's (`substring` wraps from the end, `LIKE` is case-sensitive).
  (none, "negative_start", (ObsRow.native ["duckdb-R13"]).proved "Lowering.duckdb_exact"),
  (none, "zero_start", (ObsRow.native ["duckdb-R13"]).proved "Lowering.duckdb_exact"),
  (none, "substring_range", (ObsRow.native ["duckdb-substring-range"]).proved
    "Lowering.duckdb_exact"),
  -- The engine's own value past ASCII is never returned: a plan is proved to have ASCII text
  -- there, or the written query checks it.
  (none, "non_ascii_text", (ObsRow.native ["duckdb-ascii", "duckdb-text-past-ascii", "duckdb-R15-regexp"]).tracking 1985),
  (some "fp.round", "float_to_int", (ObsRow.native ["duckdb-float-round-floor-fp32"]).tracking 1985),
  (some "fp.floor", "float_to_int", (ObsRow.native ["duckdb-float-round-floor-fp32"]).tracking 1985),
  (none, "distribution", (ObsRow.native ["duckdb-var-distribution"]).tracking 1985),
  -- Too few values are NULL, as in the reference. `VAR_POP` and `STDDEV_POP` of one NaN or infinity
  -- are 0 on DuckDB itself (DD-3), where the written guard gives the reference's NaN. The user's own
  -- SQL has no guard: there `Epsilon.ownStatistics` refuses one that may meet that input.
  (some "agg.var", "stat_degenerate", ({ ObsRow.shimmed "nan_through" "nan through"
      ["duckdb-var-distribution", "duckdb-var-pop-one-value", "duckdb-stat-arg-types"] with
    note := "NULL for no values and for a sample of one, as in the portable semantics. DuckDB's VAR_POP and STDDEV_POP of one NaN or infinity are 0 (DD-3, duckdb-var-pop-one-value), where the written plan's guard gives NaN." }).proved
    "Stat.nanGuard_varStat"),
  -- The written `CORR` decides its NULL cases itself, by the count of pairs and each side's `MIN`
  -- and `MAX`. The user's own SQL doesn't: there `Epsilon.ownCorrelations` refuses it (ruling 665).
  (some "agg.stat", "stat_degenerate", { (ObsRow.shimmed "corr_degenerate_null" "corr degenerate null"
      ["duckdb-corr", "duckdb-stat-degenerate-pairs", "duckdb-stat-arg-types"]).tracking 1985 with
    note := "COVAR_* of too few pairs is NULL, as in the portable semantics. DuckDB's CORR of one pair or a constant side is NaN, where the written plan's guard gives NULL. `Stat.corrGuard_corrStat` proves the guard's value. What runs on the engine is tested." }),
  (none, "case_sensitivity", (ObsRow.native ["duckdb-string-match-case"]).proved
    "Lowering.duckdb_exact"),
  (none, "string_positions", (ObsRow.native ["duckdb-string-match-case", "duckdb-R13"]).proved
    "Lowering.duckdb_exact"),
  -- A whole-partition frame adds per-thread partials, so two runs add in other orders:
  -- within the plan's bound of each other (ruling 291).
  (none, "window_sum_algo", ({ ObsRow.approxWithin "plan" ["duckdb-window-sum-order"] with
    rerun := some { floats := .within "plan" } }).tracking 1985),
  -- Welford with Chan's merge meets the generic properties the reference allows.
  -- D30: the reference's statistics are the exact moments rounded once, so
  -- DuckDB's are within the plan's bound of them (`Epsilon.statEps`).
  -- `float-bounds` proves `VAR_*`, `COVAR_*` and DuckDB's `CORR` formula within
  -- `StatProps` (`core_var_chan`, `core_cov_chan`, `core_corr_chan`; `STDDEV_*`
  -- by `core_stddev` of the variance), for IEEE rounding (`Mono`, `Grid`), whether the
  -- compiler rounds a product before the sum it feeds or fuses the two (ruling 522, #5236).
  (none, "stat_algo", ({ ObsRow.approxWithin "plan" ["duckdb-var-stddev", "duckdb-covar", "duckdb-covar-zero-sign", "duckdb-corr", "duckdb-stat-arg-types"] with
    rerun := some { floats := .within "plan" } }).proved "FloatBounds.StdModel.core_cov_chan"),
  -- `VAR_POP` and `STDDEV_POP` of one value are 0 on DuckDB, NaN included
  -- (DD-3), where the reference gives NaN; sverify's SQL returns NaN for a
  -- NaN among the values. `core_var_chan` covers finite values, the guard
  -- the rest (`Stat.nanGuard_varStat`).
  (some "agg.var", "stat_algo", ({ ObsRow.approxWithin "plan" ["duckdb-var-stddev", "duckdb-var-pop-one-value", "duckdb-stat-arg-types"] with
    shim := some "nan_through", shimText := "nan through",
    rerun := some { floats := .within "plan" },
    note := "Welford with Chan's merge meets StatProps on finite values (FloatBounds.StdModel.core_var_chan); DuckDB's VAR_POP and STDDEV_POP of one value are 0 even for NaN (DD-3), so the written plan returns NaN where a value is NaN (nan_through), which meets StatProps everywhere without an infinity (Stat.nanGuard_varStat); an infinity raises first (#257)." }).proved
    "Stat.nanGuard_varStat"),
  -- `LINEAR` is DuckDB's own `quantile_cont`: the neighbours of its double
  -- position, an ulp past them where the lower neighbour is first (findings A
  -- and B, #900). The written plan guards both (`Dialect.quantile`, #1502), which
  -- the shim names, and meets `BETWEEN`.
  (none, "quantile_interp", ({ ObsRow.shimmed "quantile_guard"
      "a continuous quantile written from its exact neighbours" ["duckdb-quantile-cont-interpolation", "tests/test_duckdb_quantile_900.py::test_the_whole_positions_the_double_misses_give_the_model_value", "tests/test_duckdb_quantile_900.py::test_a_random_group_stays_between_the_neighbours"] with
    precondition := "COUNT(x) − 1 < 10^14, checked on the data (the written plan raises past it); a fraction of more than 21 decimals is refused when the plan is written",
    note := "`LINEAR` states DuckDB's own `quantile_cont`, which leaves the model's neighbours where its double position misses the exact position's floor or ceiling and where the lower neighbour is first; in the band where the double can miss them, whole positions included, the written plan takes `quantile_disc` of the fraction moved by 10^-15 toward 1/2, whose position is the nearest whole one, and bounds the first lower neighbour by the second smallest value (python/tests/test_duckdb_quantile_900.py)." }).tracking 1985)]

/-- What reruns give at the options a plan may read without an observation row here
(ruling 291): each a function of each row's values, or a fixed choice, as its fact pins. -/
def Profile.duckdb.reruns : RerunTable := [
  rerunOneZeroOn (some "agg.order") "zero_sign" ["duckdb-minmax-zero-sign"],
  -- `first` and `last` of a list or a struct give the canonical value (`Epsilon.pickReads`).
  rerunOneZeroOn (some "agg.first") "zero_sign" ["duckdb-first-last-ties"],
  rerunOneZeroOn (some "rel.keys") "zero_sign" ["duckdb-minmax-zero-sign"],
  rerunExactOn (some "rel.sort") "zero_sign" ["duckdb-R14"],
  rerunExactOn (some "time.arith") "date_range" ["duckdb-date-range"],
  rerunExactOn (some "time.arith") "time_interval_months" ["duckdb-time-plus-interval"],
  rerunExactOn (some "agg.var") "distribution" ["duckdb-var-distribution"],
  rerunExactOn (some "agg.var") "stat_degenerate" ["duckdb-var-pop-one-value"],
  rerunExactOn (some "agg.stat") "stat_degenerate" ["duckdb-corr"],
  rerunExactOn (some "int.shift") "shift_range" ["duckdb-R15-shift-left", "duckdb-R15-shift-right"],
  rerunExactOn (some "str.case") "case_mapping" ["duckdb-case-mapping"],
  rerunExactOn (some "str.case") "char_set" ["duckdb-case-mapping"],
  rerunExactOn (some "fp.log") "on_log_zero" ["duckdb-R15-math-domain"],
  rerunExactOn (some "str.ascii") "non_ascii_text" ["duckdb-ascii"],
  rerunExactOn (some "str.sub") "substring_range" ["duckdb-substring-range"]]

-- No decimal row is proved: `Profile.duckdb` states decimals as the printer
-- writes them, not DuckDB's own functions (ruling 185, #1985).
#guard Profile.duckdb.obs.all fun (g, _, r) =>
  !(g.any (·.startsWith "dec.")) || match r.evidence with | .proved _ _ => false | _ => true

/-- What each shim DuckDB's rows name costs at run time. -/
def Profile.duckdb.shimCosts : List (String × ShimCost) :=
  [("MIN % -1 written out", .expression),
   ("ORDER BY the keys", .sort), ("nan_through", .expression),
   ("corr_degenerate_null", .expression), ("quantile_guard", .expression),
   ("null_order", .argument), ("list_lt", .expression), ("log(b, x) domain guard", .expression),
   ("integer power as checked products", .expression), ("trunc before the cast", .expression),
   ("int_avg", .expression), ("agg_nulls", .expression), ("collect_nulls_empty", .expression)]

/-- The table's test against the core (`ProfileTable.leB`), decided once in
the kernel for every setting. -/
theorem Profile.duckdb_leB (s : DuckDBSettings) :
    (Profile.duckdb.table s).leB Profile.core.table = true := by
  obtain ⟨e, i⟩ := s
  cases e <;> cases i <;> decide +kernel

/-- **Every DuckDB setting refines the core.** -/
theorem Profile.duckdb_le_core (s : DuckDBSettings) : (Profile.duckdb.table s).Le Profile.core.table :=
  ProfileTable.le_of_leB (Profile.duckdb_leB s)

variable [Boxes.Ambient]

/-- `Allowed_duckdb ⊆ Allowed_core`, for every setting. -/
theorem Rel.allowed_duckdb_core (s : DuckDBSettings) {cat : Catalog} {r : Rel} {out : Relation}
    (h : r.AllowedP (Profile.duckdb.table s) cat out) : r.AllowedP Profile.core.table cat out :=
  Rel.AllowedP_mono (Profile.duckdb_le_core s) h

-- A clustered key has an order (`ProfileTable.sortedP_nil`; ruling 631, amendment E).
#guard (Profile.duckdb.table {}).clusters

end Substrait
