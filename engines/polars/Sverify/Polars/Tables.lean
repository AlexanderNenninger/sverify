import Sverify.Engines.Tables

/-!
# Polars's choice table and observation rows (#444, step 3a)

Polars's choices and observation rows, from its facts
(`engines/polars/facts/`), pinned to the version they were probed at (D14),
and the proof that the table refines the core (`Profile.polars_le_core`),
hence `Allowed_polars ⊆ Allowed_core`. The machinery is engines-common
(`engines/Sverify/Engines/Tables.lean`); `builtinEngines`
(`SubstraitLean/EngineTables.lean`) lists this table beside the others.
-/

namespace Substrait

/-- Polars 2.2.0 (its Python API). -/
def Profile.polars.table : ProfileTable where
  name := "polars"
  version := "2.2.0"
  choices := [
    (none, "overflow", .oneOf ["SILENT"]),
    (none, "on_division_by_zero", .oneOf ["NULL"]),
    (some "fp.div", "on_division_by_zero", .oneOf ["IEEE"]),
    -- `%` of doubles by a zero is NaN, IEEE's (polars-double-modulus).
    (some "fp.mod", "on_division_by_zero", .oneOf ["IEEE"]),
    (none, "on_domain_error", .oneOf ["NAN"]),
    -- `arctan2(0, 0)` is 0 and `arctan2(±0, x < 0)` is `±π` (polars-atan2), a finite
    -- value no behaviour of the option names: uncharacterized.
    (some "fp.atan2", "on_domain_error", .loose ["NAN", "NULL", "ERROR"]),
    (some "int.div", "on_domain_error", .any),
    (some "int.pow", "on_domain_error", .any),
    (none, "division_type", .oneOf ["FLOOR"]),
    (some "int.div", "division_type", .oneOf ["FLOOR"]),
    (some "int.mod", "division_type", .oneOf ["FLOOR"]),
    (none, "min_mod_neg_one", .oneOf ["ZERO"]),
    (none, "rounding", .asked ["TIE_TO_EVEN"] ["TIE_TO_EVEN"]),
    -- `round` rounds half to even unless asked `mode="half_away_from_zero"`, which it
    -- gives as asked (polars-round; ruling 282's C8, M2): the lowering asks it (`Polars.asks`).
    (some "fp.round", "rounding", .asked ["TIE_TO_EVEN", "TIE_AWAY_FROM_ZERO"] ["TIE_TO_EVEN"]),
    -- `float_to_int` (ruling 273): a cast's conversion is the engine's own;
    -- elsewhere it stays uncharacterized.
    (none, "float_to_int", .loose ["TRUNCATE", "TIE_AWAY_FROM_ZERO", "TIE_TO_EVEN"]),
    (some "cast.num", "float_to_int", .oneOf ["TRUNCATE"]),
    -- `round`, `floor` and `ceil` return a double, already whole: no conversion takes place
    -- (polars-float-round-floor-elem).
    (some "fp.round", "float_to_int", .oneOf ["TRUNCATE"]),
    (some "fp.floor", "float_to_int", .oneOf ["TRUNCATE"]),
    -- By a length-1 divisor, `x * (1 / c)` (polars-scalar-divisor).
    (some "fp.div", "rounding", .oneOf ["TIE_TO_EVEN", "RECIPROCAL"]),
    (some "fp.mod", "division_type", .oneOf ["FLOOR"]),
    -- Dates and timestamps go on past 0001-01-01 … 9999-12-31 (polars-date-range); past 64
    -- bits the translation raises.
    (none, "date_range", .oneOf ["ERROR", "COMPUTE"]),
    -- `str.slice` takes any 64-bit offset (polars-substring-range); the written slice raises
    -- outside `[-2³², 2³²)`.
    (none, "substring_range", .oneOf ["ERROR", "COMPUTE"]),
    -- Text past ASCII gives the engine's own value (polars-ilike-past-ascii), where the
    -- written query's guard raises.
    (none, "non_ascii_text", .oneOf ["ERROR", "COMPUTE"]),
    -- The translation passes `ddof` 1 or 0 (polars-var-std-streaming).
    (none, "distribution", .asked ["SAMPLE", "POPULATION"] ["SAMPLE"]),
    -- `CORR` of a constant side is NaN grouped, and NaN, 0 or another number ungrouped
    -- (polars-corr-degenerate-ungrouped), so the choices stay loose; `VAR_*` and `STDDEV_*` of too
    -- few values are NULL (polars-var-std-streaming).
    (none, "stat_degenerate", .loose ["NULL", "NAN", "ERROR"]),
    (some "agg.var", "stat_degenerate", .oneOf ["NULL"]),
    (none, "nan_creation", .oneOf ["NAN"]),
    (none, "float_overflow", .oneOf ["INFINITY"]),
    -- A zero result is a member of the zero class (D47 rule 1, as amended): the literal
    -- kernels of `+` and `-` pick the member by morsel (polars-zero-sign-streaming), and
    -- comparisons, keys, `min` and `max` hold the zeros as one (polars-join-float-keys,
    -- polars-zero-order).
    (none, "zero_sign", .oneOf ["ONE_ZERO"]),
    -- At its keys (joins of every kind, `group_by`, `unique`, `over`) the zeros are one,
    -- in memory and streaming (polars-join-float-keys, ruling 309 K1).
    (some "rel.keys", "zero_sign", .oneOf ["ONE_ZERO"]),
    (none, "round_zero_sign", .oneOf ["IEEE"]),
    -- `atan2(-0.0, 1)` is `-0.0`, the reference's member, and an underflow keeps its sign
    -- (polars-atan2, rulings 317, 318).
    (some "fp.atan2", "round_zero_sign", .oneOf ["ANY"]),
    -- C's `pow`: `power(1, ±∞)` is 1 (D40).
    (none, "pow_one_inf", .oneOf ["ONE"]),
    (none, "nan_kind", .oneOf ["IEEE"]),
    (none, "nan_order", .oneOf ["GREATEST"]),
    -- `min` and `max` skip NaN unless every value is NaN (polars-min-max-nan).
    (some "agg.order", "nan_order", .oneOf ["IGNORED"]),
    (none, "nan_equality", .oneOf ["NAN_IS_NAN"]),
    -- A NULL element sorts least, in sorts and in `min` and `max` of lists and structs,
    -- grouped and ungrouped, on both engines (polars-list-order-2, ruling 332); `<` of
    -- lists raises. No other group reads the option.
    (none, "list_null_order", .loose ["NULL", "GREATEST", "LEAST"]),
    (some "list.order", "list_null_order", .oneOf ["LEAST"]),
    (some "agg.order", "list_null_order", .oneOf ["LEAST"]),
    (some "rel.sort", "list_null_order", .oneOf ["LEAST"]),
    -- Streaming, the engine sverify runs (polars-sum-float-streaming): grouped,
    -- `+=` per value with pipelines merged by `+`; ungrouped, pairwise morsel
    -- sums added in scheduling order. No Kahan: that is the in-memory engine's
    -- (polars-sum-float), which sverify refuses.
    (none, "sum_order", .oneOf ["SEQUENTIAL", "ANY"]),
    -- What Polars computes for the operations the lowering emits
    -- (polars-window-agg): a frame from UNBOUNDED PRECEDING reads
    -- `cum_sum().over(partition)` at its last row, a sequential `+=` from 0.0
    -- with no compensation, so `RUNNING_ADD`; without a partition the streaming
    -- `cum_sum` adds each block's running sum to the earlier blocks' total, a
    -- tree over the frame's values, so `TREE` (polars-cum-sum-float-2, ruling 332); any
    -- other frame adds blocks of 2ᵏ rows with explicit IEEE `+`, each a
    -- balanced tree (polars-fp-ieee), so `TREE`. Not Polars's `sum`
    -- aggregate (Kahan in memory) and not `rolling_sum`, a sliding Kahan sum
    -- (polars-rolling-sum-float). A row is scoped by function group, not by
    -- frame kind, so both values stand for every frame: sound, as both sum
    -- the frame's own values. Evidence: the differential test
    -- (`test_polars_windows.py`); a proof under #2544 later.
    (none, "window_sum_algo", .oneOf ["RUNNING_ADD", "TREE"]),
    -- Two-pass blocks of at most 128 values with Schubert and Gertz's merge
    -- (polars-var-std-streaming), for `VAR_*` and `COVAR_*` alike (ruling 271).
    (none, "stat_algo", .oneOf ["SCHUBERT_GERTZ"]),
    -- Streaming falls back to the in-memory engine; the translation asks for
    -- `linear` (polars-quantile).
    (none, "quantile_interp", .oneOf ["LINEAR_DIFF"]),
    (none, "avg_int_result", .oneOf ["FP64"]),
    (none, "empty_group_aggregates", .oneOf ["ZERO"]),
    (none, "null_order", .asked ["NULLS_FIRST", "NULLS_LAST"] ["NULLS_FIRST"]),
    (none, "clustered", .oneOf ["ADJACENT"]),
    (none, "tie_order", .oneOf ["ANY"]),
    (none, "tie_pick", .oneOf ["FIRST_READ"]),
    -- `first` and `last` keep a NULL (polars-first-last, D78).
    (some "agg.first", "agg_nulls", .oneOf ["KEEP"]),
    -- A list aggregate keeps a NULL too (polars-collect-empty, ruling 330).
    (some "agg.list", "agg_nulls", .oneOf ["KEEP"]),
    (none, "negative_start", .asked ["WRAP_FROM_END"] ["WRAP_FROM_END"]),
    (none, "zero_start", .oneOf ["LEFT_OF_BEGINNING"]),
    (none, "case_sensitivity", .asked ["CASE_SENSITIVE"] ["CASE_SENSITIVE"]),
    (some "str.sub", "string_positions", .oneOf ["ZERO_BASED_CHARS"]),
    -- `str.find` counts characters from 0 (polars-strpos-2), which the lowering never calls.
    (some "str.match", "string_positions", .oneOf ["ZERO_BASED_CHARS"]),
    -- Decimals are `Decimal(38, max(s₁, s₂))`: they raise past 38 digits, and
    -- round a product, a quotient and a rescale half to even
    -- (polars-decimal-arith, polars-decimal-casts).
    (some "dec.arith", "overflow", .oneOf ["ERROR"]),
    -- Decimal `%` floors, and raises by zero (polars-decimal-modulus).
    (some "dec.mod", "division_type", .oneOf ["FLOOR"]),
    (some "dec.mod", "on_division_by_zero", .oneOf ["ERROR"]),
    (none, "decimal_rescale", .oneOf ["TIE_TO_EVEN"]),
    -- `pl.concat_str` without `ignore_nulls` is NULL where an input is
    -- (polars-concat), the form the translation writes for `str_concat` (ruling 282).
    (some "str.concat", "null_handling", .oneOf ["ACCEPT_NULLS"])] ++ uncharacterized prototypeSlice

def Profile.polars.obs : ObsTable := [
  -- `concat_str` propagates NULL (polars-concat), the reference's ACCEPT_NULLS (ruling 282).
  (some "str.concat", "null_handling", (ObsRow.native ["polars-concat"]).proved "Lowering.polars_exact"),
  (none, "overflow", (ObsRow.native ["polars-int-arith", "polars-int-divide", "polars-int-abs", "polars-int-mod-overflow"]).proved "Rel.polars_sound"),
  (some "agg.isum", "overflow", (ObsRow.native ["polars-sum-int", "polars-decimal-arith"]).proved
    "Polars.sum_leaves_i64"),
  (none, "on_division_by_zero", (ObsRow.native ["polars-int-divide", "polars-int-modulus", "polars-double-modulus"]).proved "Rel.polars_sound"),
  (some "fp.div", "on_division_by_zero", (ObsRow.native ["polars-double-divide"]).proved "Rel.polars_sound"),
  (none, "on_domain_error", (ObsRow.native ["polars-double-divide", "polars-atan2", "polars-int-div-domain", "polars-int-pow-exponent", "polars-math-domain"]).proved "Rel.polars_sound"),
  -- The truncating `//` and `%` are the generated lowering's templates
  -- (`Polars.idivTemplate`, `Polars.imodTemplate`, #271).
  (none, "division_type", (ObsRow.shimmed "int_mod_trunc"
      "integer remainder rewritten to truncate" ["polars-int-modulus"]).proved "Lowering.polars_exact"),
  (some "int.div", "division_type", (ObsRow.shimmed "int_div_trunc"
      "integer division rewritten to truncate" ["polars-int-divide"]).proved "Lowering.polars_exact"),
  (some "int.mod", "division_type", (ObsRow.shimmed "int_mod_trunc"
      "integer remainder rewritten to truncate" ["polars-int-modulus"]).proved "Lowering.polars_exact"),
  -- Decimal `%`: Polars's floored `%` made truncating (`Polars.dmodTemplate`, D62).
  (some "dec.mod", "division_type", (ObsRow.shimmed "int_mod_trunc"
      "integer remainder rewritten to truncate" ["polars-decimal-modulus"]).proved "Lowering.polars_exact"),
  (some "dec.mod", "on_division_by_zero", (ObsRow.native ["polars-decimal-modulus"]).proved "Rel.polars_sound"),
  (none, "min_mod_neg_one", (ObsRow.native ["polars-int-modulus"]).proved "Rel.polars_sound"),
  -- `rounding`, `pow_one_inf`, `negative_start` and `case_sensitivity`: Polars's
  -- choice is the reference's (`Profile.polars` states no case), so the generated
  -- lowering's entries are native (`Lowering.polars_exact`, #271).
  (none, "rounding", (ObsRow.native ["polars-fp-ieee", "polars-ieee-arith-macos-arm64", "polars-ieee-arith-linux-x86-64", "polars-elem-rounding", "polars-ulp-arith", "polars-ulp-libm", "polars-var-std-streaming"]).proved "Lowering.polars_exact"),
  -- Read by days and months added to a date, months added to a timestamp, `date_diff` and
  -- `date_bin`: a plan is proved to keep them inside the calendar, or the writer checks the
  -- value. A timestamp plus an interval is integer arithmetic, doesn't read the option and may
  -- leave the calendar.
  (none, "date_range", (ObsRow.native ["polars-date-range"]).tracking 2544),
  (none, "nan_creation", (ObsRow.native ["polars-double-arith", "polars-nonfinite-aggregates", "polars-double-divide", "polars-double-modulus", "polars-double-scalar-divisor"]).proved "Rel.polars_sound"),
  -- A zero result is a member of the reference's class (D47 rule 1, as amended; ruling
  -- 301), as DuckDB's and Spark's are, which the translation leaves as Polars gives it.
  -- Division, negation, `power` and the elementary functions give the same zero on every
  -- run, at every morsel length (polars-zero-sign-streaming's 2026-11-29 probe); `+` and
  -- `-` (`fp.arith`), `MIN` and `MAX` (`agg.order`) and keys (`Profile.polars.reruns`) don't.
  (none, "zero_sign", ({ ObsRow.native ["polars-zero-sign-streaming",
    "polars-zero-order", "polars-double-modulus", "polars-float-round-floor-elem"] with rerun := some Obs.exact }).tracking 2544),
  -- `round` and `ceil` emit IEEE's `-0.0`, the reference's (D75).
  (none, "round_zero_sign", (ObsRow.native ["polars-round", "polars-round-digits", "polars-atan2", "polars-float-round-floor-elem"]).proved
    "Lowering.polars_exact"),
  (none, "pow_one_inf", (ObsRow.native ["polars-pow-one-inf", "polars-float-round-floor-elem"]).proved "Lowering.polars_exact"),
  (none, "nan_kind", (ObsRow.upTo { zeros := .canon } ["polars-nan-sign", "polars-literal-sign"]).tracking 2544),
  (none, "nan_order", (ObsRow.native ["polars-nan-order", "polars-min-max-nan", "polars-nan-is-null"]).tracking 2544),
  (none, "nan_equality", (ObsRow.native ["polars-nan-equality", "polars-nan-is-null"]).tracking 2544),
  -- The zeros are one key at inner, left, semi and anti joins, `group_by`, `unique` and
  -- `over` (polars-join-float-keys). A group or `unique` keeps the zero it sees first, which
  -- may be `-0.0` (polars-zero-order): a member of the key's class, which the model admits
  -- (`IsReps`, ruling 309 K2; the example below).
  (some "rel.keys", "zero_sign", (ObsRow.native ["polars-join-float-keys", "polars-zero-order"]).tracking 2544),
  -- Streaming sums are trees: sequential per group, pairwise per morsel, of
  -- any shape overall, within #85's bound (`StdModel.epsilon_sum_cr`).
  -- Run to run the order varies (morsels, pipelines), within the plan's bound,
  -- whatever the input's size: a grouped sum of [1e16, 1, 1, -1e16] gave 2.0,
  -- 1.0 and 0.0 over 200 runs on 10 threads (always 0.0 with
  -- POLARS_MAX_THREADS ≤ 2).
  (none, "sum_order", ObsRow.fsumOrder ["polars-sum-float-streaming", "polars-mean-float-streaming"]
    ["polars-sum-float-streaming", "polars-exec-row-order"]),
  (some "agg.fsum", "rounding", ObsRow.fsumRounding
    ["polars-fp-ieee", "polars-sum-float-streaming", "polars-mean-float-streaming"]
    "Each Float64 addition rounds to nearest, ties to even (polars-fp-ieee); streaming sums are sequential or pairwise trees of any shape, and mean divides the f64 sum once: StdModel.Summed and fl(s / n), which epsilon_sum_cr and epsilon_avg_cr bound for any rounding to nearest. Float32 sums run in single precision, which no bound covers: the checker marks their bound unproved (Epsilon.hasFp32)."),
  -- A sequential sum in row order, and blocks of 2^k rows in frame order: the same on
  -- every run once the rows' order is (ruling 291).
  (none, "window_sum_algo", ({ ObsRow.approxWithin "plan"
    ["polars-window-agg", "polars-cum-sum-float-2", "polars-fp-ieee"] with
    rerun := some Obs.exact }).tracking 2544),
  -- This row holds for `COVAR_*` and `CORR` (`agg.stat`): `float-bounds` proves
  -- `COVAR_*` within `StatTol.sg` (`core_cov_polars`) and `PearsonState`'s `CORR`,
  -- `dp_xy / √(dp_xx · dp_yy)`, within `corrErr` (`core_corr_polars`), for two-pass
  -- blocks, single pairs and Schubert and Gertz's merge in any tree (ruling 271,
  -- #1808). `VAR_*` and `STDDEV_*` read the `agg.var` row below.
  -- The run decides `CORR`'s NULL and NaN cases itself, from counts, `min`, `max` and the
  -- NaNs, which Polars computes exactly in any thread count, where Polars's own value is
  -- NaN grouped and NaN, 0 or a number ungrouped (polars-corr-degenerate-ungrouped,
  -- ruling 374); `COVAR_*` take their NULL and NaN cases the same way
  -- (`Polars.covGuard_covStat`). `stat_degenerate` is outside the slice, so the shim sits
  -- on this row and `reruns` states that value exact.
  (none, "stat_algo", ({ ObsRow.approxWithin "plan" ["polars-var-std-streaming", "polars-cov", "polars-cov-zero-sign", "polars-corr-2", "polars-var-bound", "polars-corr-degenerate-ungrouped"] with
    shim := some "corr_degenerate_null", shimText := "corr degenerate null",
    rerun := some { floats := .within "plan" },
    note := "COVAR_* and CORR: Polars's cov and corr meet StatProps on finite values (FloatBounds.StdModel.core_cov_polars, core_corr_polars; ruling 271). The run writes the NULL and NaN cases itself (Polars.corr_degenerate_null, Polars.covGuard_covStat; ruling 374)." }).proved "FloatBounds.StdModel.core_cov_polars"),
  -- Two-pass blocks, Welford's update and Schubert and Gertz's merge in any
  -- tree meet `StatProps`: `float-bounds` proves `VAR_*` within `varTol`
  -- (`core_var_polars`, #1808), the fuzz (polars-var-bound) two orders of
  -- magnitude inside it. A NaN or an infinity among the values gives NaN, the
  -- reference's, a one-row streaming `group_by` included (polars-var-pop-one-nan-2).
  (some "agg.var", "stat_algo", ({ ObsRow.approxWithin "plan"
      ["polars-var-std-streaming", "polars-var-bound", "polars-var-pop-one-nan-2"] with
    rerun := some { floats := .within "plan" },
    note := "Two-pass blocks of at most 128 values (CHUNK_SIZE in crates/polars-compute/src/moment.rs, unchanged from py-2.1.0 to py-2.2.0, a hypothesis of the theorem), Welford's update and Schubert and Gertz's merge, over every partition of the values into blocks, every summation order and every merge tree, meet StatProps on finite values (FloatBounds.StdModel.core_var_polars, #1808; polars-var-bound fuzzes it); VAR and STDDEV of a NaN or an infinity are NaN on every path, the one-row streaming group_by included (polars-var-pop-one-nan-2), as the portable semantics gives. Over a window the translation regroups each row's frame and aggregates its values the same way (`Windows.framewise`); Polars's own rolling and `over` variances are other algorithms (polars-rolling-var, polars-var-over)." }).proved
    "FloatBounds.StdModel.core_var_polars"),
  -- `lo + (hi - lo) · w`: with an infinite neighbour `hi - lo` is infinite and the
  -- result a NaN where `lo` is `-∞` and `+∞` where `hi - lo` overflows
  -- (polars-quantile), values the reference does not allow at `BETWEEN`;
  -- DuckDB's `lo · (1 - w) + hi · w` has neither.
  (none, "quantile_interp",
    { ObsRow.quantGuard "Polars's" "polars-quantile" with engine := some "in-memory" }),
  -- `min` and `max` skip NaN unless every value is NaN (polars-min-max-nan): `min`
  -- agrees with NaN as the greatest double (`Polars.min_ignore_nan`), and the
  -- `max_nan_greatest` shim makes `max` NaN where the group holds one.
  (some "agg.order", "nan_order", ({ ObsRow.shimmed "max_nan_greatest"
      "MAX written as NaN where the group holds one" ["polars-min-max-nan"] with
    note := "MIN and MAX. Over a window, the fold skips NaN and `shims.min_ignore_nan` reads NaN where every value of the frame is NaN (`Polars.min_ignore_nan`); MAX reads `shims.max_nan_greatest` of the frame." }).proved
    "Polars.max_nan_greatest"),
  -- A NULL element sorts least in Polars's sorts and in `min` and `max` of lists and structs
  -- (polars-list-order-2), where the reference's `<` gives NULL and its `MIN` and `MAX` order
  -- it greatest: no shim yet, so the translation refuses both where a NULL element can
  -- decide, and Polars raises on `<` of lists (ruling 332).
  (some "list.order", "list_null_order", ({ ObsRow.native ["polars-list-order-2"] with
    cls := .refused
    note := "Polars orders a NULL element least (polars-list-order-2) and raises on `<` of lists; the portable profile's `<` gives NULL. Refused where a list or struct may hold a NULL element; a shim is after 1.0." }).tracking 2544),
  (some "agg.order", "list_null_order", ({ ObsRow.native ["polars-list-order-2"] with
    cls := .refused
    note := "`min` and `max` of lists and structs order a NULL element least on Polars 2.2 (polars-list-order-2), where the portable semantics orders it greatest (`GREATEST`). Refused where a NULL element can decide, until a shim is proved (ruling 332)." }).tracking 2544),
  -- A sort key: NaN above every number, the zeros peers, a list's NULL element least.
  (some "rel.sort", "nan_order", (ObsRow.native ["polars-nan-order"]).tracking 2544),
  (some "rel.sort", "zero_sign", (ObsRow.native ["polars-zero-order"]).tracking 2544),
  (some "rel.sort", "list_null_order", ({ ObsRow.native ["polars-list-order-2"] with
    cls := .refused
    note := "Polars sorts a NULL element of a list or a struct least (polars-list-order-2), where the portable semantics sorts it greatest: sort keys with lists or structs are not supported on Polars (#3004, #3098)." }).tracking 2544),
  -- `min`/`max` of `-0.0` and `0.0`: either zero, up to one zero (`Polars.min_ignore_nan`).
  (some "agg.order", "zero_sign", ({ ObsRow.native
    ["polars-zero-order", "polars-min-max-zero"] with
    rerun := some { zeros := .canon }
    note := "Over a window the fold keeps either zero of a frame's two." }).proved "Polars.min_ignore_nan"),
  (none, "avg_int_result", (ObsRow.shimmed "avg_int_declared"
      "the mean of integers cast to its declared type" ["polars-avg-int", "polars-avg-int-rendering"]).proved "Polars.avg_int_declared"),
  -- Written into the plan by the checker (`Rel.aggShims`, `--write-engine`):
  -- a `SUM` or `AVG` with its `COUNT` beside it, NULL where that is 0.
  (none, "empty_group_aggregates", (ObsRow.shimmed "sum_empty_null"
      "a SUM of no rows written as NULL" ["polars-sum-int", "polars-avg-int", "polars-mean-float-streaming", "polars-sum-float-streaming"]).proved "Rel.AllowedI.aggShims"),
  -- `str.join` of no values is the empty string, as the global `ZERO` says: the same guard
  -- (ruling 626, amendment B).
  (some "agg.seq", "empty_group_aggregates", (ObsRow.shimmed "concat_empty_null"
      "a string_agg of no values written as NULL"
    ["polars-string-join-empty"]).proved "Rel.AllowedI.aggShims"),
  -- A list of no values is `[]`, as the global `ZERO` says: the checker writes NULL through
  -- a `COUNT` (`AggShimKind.collect`, rulings 316, 330).
  (some "agg.list", "empty_group_aggregates", (ObsRow.shimmed "collect_nulls_empty"
      "an array_agg written without NULLs, and NULL for no values"
    ["polars-collect-empty"]).proved "Rel.AllowedI.aggShims"),
  -- Every stated placement is native, by `nulls_last`; where a key leaves it
  -- open, Polars's default (first) is not the reference's (last), which the
  -- choices say (`transferB`), so the translation writes `nulls_last` on every
  -- key, a written argument. `Shim.null_order`: with it, Polars orders as
  -- `sortLe`.
  (none, "null_order", (ObsRow.shimmed "null_order"
      "NULLs sorted as the portable semantics sorts them" ["polars-null-order"]).proved "Shim.null_order"),
  (none, "clustered", (ObsRow.shimmed "sort on the keys"
      "sort on the keys" ["polars-clustered"]).tracking 2544),
  -- A streaming sort of a large input does not keep ties in input order.
  (none, "tie_order", ({ ObsRow.native ["polars-sort-stability-streaming", "polars-first-last", "polars-rank", "polars-window-values"] with
    rerun := some { rows := .tiesPermuted } }).proved "Polars.tie_order"),
  -- `first` and `last` follow input order on streaming, run after run.
  (none, "tie_pick", ({ ObsRow.native ["polars-first-last", "polars-arg-min-max"] with rerun := some Obs.exact }).tracking 2544),
  -- Written into the plan by the checker (`Rel.aggShims`, `AggShimKind.nulls`):
  -- the measure again with `AND NOT v IS NULL` in its filter.
  (some "agg.first", "agg_nulls",
    (ObsRow.shimmed "agg_nulls"
        "FIRST and LAST written to skip NULLs" ["polars-first-last"]).proved "Rel.AllowedI.aggShims"),
  (some "agg.list", "agg_nulls",
    (ObsRow.shimmed "collect_nulls_empty"
        "an array_agg written without NULLs, and NULL for no values" ["polars-collect-empty"]).proved "Rel.AllowedI.aggShims"),
  (some "fp.round", "rounding", (ObsRow.shimmed "round_half_away"
      "rounding rewritten to round half away from zero" ["polars-round", "polars-round-digits", "polars-ulp-round"]).proved "Polars.round_half_away"),
  -- A double or decimal to integer cast truncates natively
  -- (polars-cast-double-to-int, ruling 273).
  (some "cast.num", "float_to_int", (ObsRow.native ["polars-cast-double-to-int"]).proved
    "Rel.polars_sound"),
  (some "fp.div", "rounding", ({ ObsRow.shimmed "exact_division"
      "a division of doubles written with a divisor of the dividend's length, which Polars divides by exactly" ["polars-scalar-divisor", "polars-double-scalar-divisor", "polars-materialized-divisor", "polars-exact-division", "polars-fp-ieee", "polars-ieee-arith-linux-x86-64", "polars-ieee-arith-macos-arm64", "polars-ulp-arith"] with
    note := "By a length-1 divisor against a longer dividend Polars's `/` computes fl(x · fl(1 / y)): two roundings, and an overflow below the smallest normal. The writer's one division, `sverify_polars.expr.fdiv`, gives every divisor the dividend's length, so Polars divides row by row, as IEEE does, by a subnormal divisor too (polars-exact-division, rulings 574 and 673)." }).tracking 2544),
  -- `x ** n` with a literal `n` from 2 to 9 is `n - 1` chained products (polars-ulp-arith,
  -- polars-elem-rounding), where the reference takes the platform's `libm` `pow`: within
  -- `n - 1` ulp, which the plan's bound adds per call (`Epsilon.opExtra`, #3692).
  (some "fp.pow", "rounding", ({ ObsRow.approxWithin "plan" ["polars-ulp-arith", "polars-elem-rounding", "polars-ulp-libm"] with
    note := "A literal integer exponent from 2 to 9 is computed as n − 1 products, rounding after each: up to n − 1 ulp from libm's pow (polars-ulp-arith, 3.8 ulp seen). A plan does not show whether an exponent is such a literal, so the plan's bound adds 8 ulp plus the portable profile's 1 to every pow on Polars (Epsilon.opExtra, #3692). The ulps are measured, and a proof takes them as given." }).tracking 2544),
  -- `log10` and `log2` are `ln x / ln b` (polars-log-base), where the
  -- reference takes the platform's `libm`: within 2.1 ulp (polars-ulp-libm),
  -- which the plan's bound adds per call (`Epsilon.opExtra`, #1270). Both rows' ulps are
  -- measured, and a proof takes them as the profile's (`Evidence.given`).
  (some "fp.log", "rounding", ({ ObsRow.approxWithin "plan" ["polars-log-base", "polars-ulp-libm"] with
    note := "Polars has no libm log10 or log2: both divide natural logarithms, log10 as x.log(10), log2 as x.log(2), within 2.1 ulp of libm's (polars-ulp-libm, measured). The translation runs them natively (#1270); the plan's bound adds 2.1 ulp per call (Epsilon.opExtra). The ulps are measured, and a proof takes them as given." }).tracking 2544),
  -- Polars floors `%` of doubles (`x - y * floor(x / y)`, D41), where the
  -- reference truncates, and no shim gives the truncating `fmod` exactly
  -- (polars-double-modulus, #1270): the reference route refuses it. A plan
  -- that states `division_type: FLOOR`, or is produced for
  -- `semantics="polars"`, runs Polars's own `%` on the translated route
  -- (`Profile.polars_fmod`), the divisions by a scalar taking `/`'s class
  -- (polars-scalar-divisor).
  (some "fp.mod", "division_type", ({ ObsRow.native ["polars-double-modulus", "polars-scalar-divisor", "polars-double-scalar-divisor", "polars-materialized-divisor"] with
    cls := .refused
    note := "`%` of doubles floors the quotient, so the portable profile's truncating `fmod` has no exact form on Polars: refused under the portable semantics, and Polars's lowering refuses it (`Lowering.polars_no_fmod`: no lowered plan calls it). Under `semantics=\"polars\"` (`division_type: FLOOR`, D41) Polars computes `x - y * floor(x / y)` (`Profile.polars_fmod`), exactly where the divisor is one Polars holds at the frame's height (`Rel.polarsHeld`, polars-materialized-divisor, ruling 441); by any other divisor its `/` takes the reciprocal and the floor may differ by one: refused there, naming the cause. A zero remainder is `0.0` on Polars whatever the dividend's sign; the reported meaning is the portable semantics' zero, `-0.0` for a negative dividend or `-0.0`." }).tracking 2544),
  -- `x + 0.0`, `x - 0.0` and `0.0 - x` take the literal kernel's shortcut in a morsel of two
  -- rows or more (polars-zero-sign-streaming, polars-zero-add): a zero result is a member of
  -- the class of IEEE's, which morsels pick, so not a function of the inputs (ruling 300),
  -- and a rerun may give the other.
  (some "fp.arith", "zero_sign", ({ ObsRow.native
    ["polars-zero-sign-streaming", "polars-zero-add"] with
    rerun := some { zeros := .canon } }).tracking 2544),
  (none, "float_overflow", (ObsRow.native ["polars-double-arith", "polars-double-divide", "polars-exact-division", "polars-nonfinite-aggregates"]).proved "Shim.makes_infinite"),
  -- A variance or covariance whose correctly rounded value overflows is `+inf`
  -- (polars-nonfinite-aggregates, #1601); the guard flags it (`Polars.agg_makes_infinite`).
  -- A finite partial sum that overflows beside an infinity is NaN, in an order the morsels
  -- pick (ruling 417, #3802); the guard flags a value the inputs do not explain.
  (some "agg.fsum", "float_overflow",
    (ObsRow.native ["polars-sum-partial-overflow", "polars-nonfinite-aggregates"]).proved
      "Shim.sum_unexplained"),
  (some "agg.var", "float_overflow", (ObsRow.native ["polars-nonfinite-aggregates"]).proved
    "Polars.agg_makes_infinite"),
  (some "agg.stat", "float_overflow", (ObsRow.native ["polars-nonfinite-aggregates"]).proved
    "Polars.agg_makes_infinite"),
  (none, "negative_start", (ObsRow.native ["polars-substring"]).proved "Lowering.polars_exact"),
  -- The slice has no position left of its first: the lowering cuts the length instead.
  (none, "zero_start", (ObsRow.shimmed "substring from the slice"
      "substring positions rewritten as the portable semantics reads them"
    ["polars-substring"]).proved "Polars.substrWrap_agree"),
  -- The written slice raises for an offset outside the range before it reads one.
  (none, "substring_range", (ObsRow.shimmed "substring from the slice"
      "substring positions rewritten as the portable semantics reads them"
    ["polars-substring-range"]).proved "Polars.substrWrap_agree"),
  -- The engine's own value past ASCII is never returned: a plan is proved to have ASCII text
  -- there, or the written query checks it.
  (none, "non_ascii_text", (ObsRow.native ["polars-reverse", "polars-regex", "polars-string-functions-missing", "polars-ilike-past-ascii"]).tracking 2544),
  (some "fp.round", "float_to_int", (ObsRow.native ["polars-float-round-floor-elem"]).tracking 2544),
  (some "fp.floor", "float_to_int", (ObsRow.native ["polars-float-round-floor-elem"]).tracking 2544),
  (none, "distribution", (ObsRow.native ["polars-var-std-streaming"]).tracking 2544),
  (some "agg.var", "stat_degenerate", (ObsRow.native
    ["polars-var-std-streaming", "polars-var-pop-one-nan-2"]).tracking 2544),
  (some "agg.stat", "stat_degenerate", { (ObsRow.shimmed "corr_degenerate_null" "corr degenerate null"
      ["polars-corr-2", "polars-corr-degenerate-ungrouped", "polars-stat-degenerate-pairs"]).tracking 2544 with
    note := "The run decides the NULL cases of CORR and COVAR_* itself, from counts, min and max. `Polars.corr_degenerate_null` proves the guard's value. What runs on the engine is tested." }),
  (none, "case_sensitivity", (ObsRow.native ["polars-match-functions"]).proved "Lowering.polars_exact"),
  -- `substring` from Polars's `str.slice`, code points from 0 (ruling 286 B).
  (some "str.sub", "string_positions", (ObsRow.shimmed "substring from the slice"
      "substring positions rewritten as the portable semantics reads them" ["polars-substring"]).proved
    "Polars.substrWrap_agree"),
  -- `strpos` from the split, without `str.find`'s 0-based positions (ruling 286, ruling 332).
  (some "str.match", "string_positions", (ObsRow.shimmed "strpos from the split"
      "string positions counted in characters"
    ["polars-strpos-2", "polars-split-first"]).proved "Polars.strpos_agree"),
  -- Past 38 digits, where the reference raises past the result's precision,
  -- which the translation checks (`fit_decimal`).
  (some "dec.arith", "overflow", (ObsRow.native ["polars-decimal-arith"]).tracking 2544),
  -- A product's scale is the sum of the operands' there, computed on the
  -- unscaled values; a decimal's cast to a smaller scale rounds half away from zero
  -- (`decimal_round_half_away`). A double's cast rounds its double product half away
  -- (`round_half_away`, in the `UnFn.ftod` rendering `double_to_decimal`).
  (none, "decimal_rescale", (ObsRow.shimmed "decimal_round_half_away"
      "decimal rounding rewritten to round half away from zero"
    ["polars-decimal-arith", "polars-decimal-casts"]).proved "Polars.decimal_round_half_away"),
  -- `AVG` of decimals and `sverify_decimal_div`: Polars's `mean` is a
  -- `Float64`, its `/` rounds half to even.
  (some "dec.div", "decimal_rescale", (ObsRow.shimmed "decimal_div_half_away"
      "decimal division rewritten to round half away from zero"
    ["polars-decimal-arith"]).proved "Polars.decimal_div_half_away")]

/-- What reruns give at the options a plan may read without an observation row here
(ruling 291). Comparisons hold the zeros equal on every run; a group's key is the zero
it saw first, which may change from run to run (polars-zero-order). The sample variance of
one value is NULL on every run, and a degenerate `CORR` is the run's own NULL, decided by
the guard on the `stat_algo` row of `agg.stat` (`corr_degenerate_null`, ruling 374). The others are functions of each row's values, or fixed
choices, as their facts pin. -/
def Profile.polars.reruns : RerunTable := [
  rerunExactOn (some "cmp") "zero_sign" ["polars-zero-order"],
  rerunOneZeroOn (some "rel.keys") "zero_sign" ["polars-zero-order"],
  rerunExactOn (some "rel.sort") "zero_sign" ["polars-zero-order"],
  rerunExactOn (some "agg.first") "zero_sign" ["polars-first-last"],
  -- Polars's own value there varies (polars-corr-2, polars-corr-degenerate-ungrouped); the
  -- run's is exact because the guard decides the case (`Polars.corr_degenerate_null`).
  (some "agg.stat", "stat_degenerate", .upTo Obs.exact,
    .proved "Polars.corr_degenerate_null" ["polars-corr-2", "polars-corr-degenerate-ungrouped"]),
  rerunExactOn (some "agg.var") "stat_degenerate"
    ["polars-var-std-streaming", "polars-corr-degenerate-ungrouped"],
  rerunExactOn (some "agg.var") "distribution" ["polars-var-std-streaming"],
  rerunExactOn (some "time.arith") "date_range" ["polars-date-range"],
  rerunExactOn (some "time.arith") "time_interval_months" ["polars-month-arith"],
  rerunExactOn (some "int.shift") "shift_range" ["polars-int-shift"],
  rerunExactOn (some "str.case") "case_mapping" ["polars-case"],
  rerunExactOn (some "str.case") "char_set" ["polars-case"],
  rerunExactOn (some "fp.log") "on_log_zero" ["polars-math-domain"],
  rerunExactOn (some "str.ascii") "non_ascii_text" ["polars-reverse", "polars-regex"],
  rerunExactOn (some "str.sub") "substring_range" ["polars-substring-range"]]

/-- What each shim Polars's rows name costs at run time. They are
`engines/polars/src/sverify_polars/shims.py`'s `SHIMS`, named as their lemmas
`Polars.<name>`, which `tests/test_realizability.py` checks against these, and
the generated lowering's templates (`sverify_polars.lowering`). -/
def Profile.polars.shimCosts : List (String × ShimCost) :=
  [("null_order", .argument), ("round_half_away", .argument),
   ("int_div_trunc", .expression), ("int_mod_trunc", .expression),
   ("sum_empty_null", .expression), ("concat_empty_null", .expression), ("collect_nulls_empty", .expression),
   ("avg_int_declared", .expression), ("strpos from the split", .expression),
   ("substring from the slice", .expression),
   ("decimal_round_half_away", .expression), ("decimal_div_half_away", .expression),
   ("max_nan_greatest", .expression), ("corr_degenerate_null", .expression),
   ("agg_nulls", .expression), ("exact_division", .expression),
   ("sort on the keys", .sort), ("quantile_guard", .sort)]

theorem Profile.polars_leB : Profile.polars.table.leB Profile.core.table = true := by
  decide +kernel

theorem Profile.polars_le_core : Profile.polars.table.Le Profile.core.table :=
  ProfileTable.le_of_leB Profile.polars_leB

variable [Boxes.Ambient]

/-- `Allowed_polars ⊆ Allowed_core`. -/
theorem Rel.allowed_polars_core {cat : Catalog} {r : Rel} {out : Relation}
    (h : r.AllowedP Profile.polars.table cat out) : r.AllowedP Profile.core.table cat out :=
  Rel.AllowedP_mono Profile.polars_le_core h

omit [Boxes.Ambient] in
/-- **Ruling 309 K2: the model admits the member Polars keeps as a key.**
Grouping `[-0.0, 0.0]`, either zero is a key `IsReps` allows: `-0.0`, which
Polars may see first (polars-zero-order), and `0.0`. -/
theorem Polars.key_zero_member (k : Int) (hk : k = FloatCode.negZero ∨ k = 0) :
    IsReps Row.canon [[.float FloatCode.negZero], [.float 0]] [[.float k]] := by
  have hz : FloatCode.canon FloatCode.negZero = 0 := FloatFormat.canon_negZero (F := fp64)
  have h0 : FloatCode.canon 0 = 0 := FloatCode.canon_zero
  refine ⟨List.pairwise_singleton _ _, fun x hx => ?_, fun x hx => ⟨_, List.mem_singleton_self _, ?_⟩⟩
  · simp only [List.mem_singleton] at hx
    subst hx
    rcases hk with rfl | rfl
    · exact ⟨_, List.mem_cons_self .., rfl, .inl rfl⟩
    · exact ⟨_, List.mem_cons_of_mem _ (List.mem_singleton_self _), rfl, .inl rfl⟩
  · simp only [List.mem_cons, List.not_mem_nil, or_false] at hx
    rcases hk with rfl | rfl <;> rcases hx with rfl | rfl <;>
      simp [Row.canon, Value.canonV_float, hz, h0]

-- A clustered key has an order (`ProfileTable.sortedP_nil`; ruling 631, amendment E).
#guard (Profile.polars.table).clusters

end Substrait
