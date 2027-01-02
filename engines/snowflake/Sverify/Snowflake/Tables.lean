import SubstraitLean.Obligations

/-!
# Snowflake's choice table and observation rows

Snowflake's choices and observation rows, and the proof that the table refines
the core (`Profile.snowflake_le_core`), hence `Allowed_snowflake ⊆ Allowed_core`.
`Profile.snowflake` (`Profile.lean`) states the functions.

Ruling 346 Q2: no new core option. Where Snowflake differs from every core
value, the row is `.any` at that option: `overflow` (integers are
`NUMBER(38,0)`), `division_type` of integer `/` (a decimal), `avg_int_result`
(a decimal), `sum_order` and `stat_algo`. The writer's shims and the
lowering's templates realize the reference's values there; what they refuse
is `Lowering.snowflake_refuses`.

No observation row names a theorem. `Rel.snowflake_sound` is about the
plan the lowering writes, and the package's SQL writer doesn't take its SQL from
it yet (#2979): it also writes some functions the lowering refuses. A plan's label
takes the rows' facts as given (`Evidence.given`). A row whose value or guard a lemma is about
names it in its note (`ObsRow.valueBy`, `ObsRow.guardBy`).
-/

namespace Substrait

/-! ## The choices and observation rows -/

/-- The options the table states a row for; the rest are the core's
(`uncharacterized`). -/
def Profile.snowflake.stated : List String :=
  ["overflow", "on_division_by_zero", "on_domain_error", "division_type", "min_mod_neg_one",
   "rounding", "float_to_int", "nan_creation", "float_overflow", "zero_sign", "round_zero_sign",
   "pow_one_inf", "nan_kind", "nan_order", "nan_equality", "list_null_order", "sum_order",
   "window_sum_algo", "stat_algo", "quantile_interp", "avg_int_result", "empty_group_aggregates",
   "null_order", "clustered", "tie_order", "tie_pick", "negative_start", "zero_start", "case_sensitivity",
   "string_positions", "decimal_rescale", "null_handling"]

/-- Snowflake's choices, for the SQL `sverify_snowflake.dialect` writes, under
the session parameters `sverify._engine_settings` checks. -/
def Profile.snowflake.table : ProfileTable where
  name := "snowflake"
  version := "10.40.102"
  choices := [
    (none, "overflow", .any),
    (none, "on_division_by_zero", .oneOf ["ERROR"]),
    (some "fp.div", "on_division_by_zero", .oneOf ["ERROR"]),
    (none, "on_domain_error", .oneOf ["ERROR", "NAN"]),
    (some "int.div", "on_domain_error", .any),
    (some "int.pow", "on_domain_error", .any),
    (none, "division_type", .asked ["TRUNCATE"] ["TRUNCATE"]),
    (some "int.div", "division_type", .any),
    (some "int.mod", "division_type", .asked ["TRUNCATE"] ["TRUNCATE"]),
    (none, "min_mod_neg_one", .oneOf ["ZERO"]),
    (none, "rounding", .asked ["TIE_TO_EVEN"] ["TIE_TO_EVEN"]),
    (some "fp.round", "rounding", .asked ["TIE_AWAY_FROM_ZERO"] ["TIE_AWAY_FROM_ZERO"]),
    (none, "float_to_int", .loose ["TRUNCATE", "TIE_AWAY_FROM_ZERO", "TIE_TO_EVEN"]),
    -- `CAST` of a double or a decimal to an integer rounds half away from zero; the writer
    -- truncates first (the observation row's shim).
    (some "cast.num", "float_to_int", .oneOf ["TIE_AWAY_FROM_ZERO"]),
    (none, "nan_creation", .oneOf ["NAN"]),
    (none, "float_overflow", .oneOf ["INFINITY"]),
    (none, "zero_sign", .oneOf ["IEEE"]),
    -- Groups and joins hold the two zeros as one; a window's partition may not.
    (some "rel.keys", "zero_sign", .oneOf ["IEEE", "ONE_ZERO"]),
    (none, "round_zero_sign", .oneOf ["POSITIVE"]),
    (some "fp.floor", "round_zero_sign", .oneOf ["POSITIVE", "IEEE"]),
    (some "fp.atan2", "round_zero_sign", .oneOf ["IEEE"]),
    (none, "pow_one_inf", .oneOf ["ONE"]),
    (none, "nan_kind", .oneOf ["IEEE"]),
    (none, "nan_order", .oneOf ["GREATEST"]),
    (none, "nan_equality", .oneOf ["NAN_IS_NAN"]),
    (none, "list_null_order", .loose ["NULL", "GREATEST", "LEAST"]),
    (none, "sum_order", .any),
    (none, "window_sum_algo", .oneOf ["RUNNING_ADD", "RECOMPUTE"]),
    (none, "stat_algo", .any),
    (none, "quantile_interp", .oneOf ["LINEAR"]),
    (none, "avg_int_result", .any),
    (none, "empty_group_aggregates", .oneOf ["NULL"]),
    -- `ARRAY_AGG` of no values is `[]`.
    (some "agg.list", "empty_group_aggregates", .oneOf ["ZERO"]),
    -- `LISTAGG`'s value of no values is stated from a partial record: both stay allowed
    -- (ruling 626, amendment C).
    (some "agg.seq", "empty_group_aggregates", .oneOf ["NULL", "ZERO"]),
    (none, "null_order", .asked ["NULLS_FIRST", "NULLS_LAST"] ["NULLS_LAST"]),
    (none, "clustered", .oneOf ["ADJACENT"]),
    (none, "tie_order", .oneOf ["ANY"]),
    (none, "tie_pick", .oneOf ["ANY_ROW"]),
    (none, "negative_start", .asked ["WRAP_FROM_END"] ["WRAP_FROM_END"]),
    (none, "zero_start", .oneOf ["AS_FIRST"]),
    (none, "case_sensitivity", .asked ["CASE_SENSITIVE"] ["CASE_SENSITIVE"]),
    (none, "string_positions", .oneOf ["ONE_BASED_CHARS"]),
    (none, "decimal_rescale", .oneOf ["TIE_AWAY_FROM_ZERO"]),
    (some "str.concat", "null_handling", .oneOf ["ACCEPT_NULLS"])] ++
    uncharacterized Profile.snowflake.stated

def Profile.snowflake.obs : ObsTable := [
  -- Integer `+ - *` and negation (`abs` too, which the parser writes through it) are
  -- `NUMBER(38,0)`'s (`Snowflake.number38`) under the 64-bit guard templates
  -- (`Snowflake.add_agree`, …); integer `/` and `POWER` are refused.
  (none, "overflow", (ObsRow.shimmed "int_range_check"
    "integer results checked against the 64-bit range" ["sf-ev-019", "sf-ev-018"]).tracking 3854),
  -- Decimals past 38 digits are kept up to 2¹²⁷ (sf-ev-011), which `Profile.snowflake`
  -- does not state.
  (some "dec.arith", "overflow", (ObsRow.native ["sf-ev-011"]).tracking 3854),
  (some "agg.isum", "overflow", ((ObsRow.shimmed "int_sum_exact"
    "an integer SUM computed exactly and checked against the 64-bit range" ["sf-ev-043", "sf-ev-015"]).valueBy
    "Snowflake.int_sum_exact").tracking 3854),
  -- A zero divisor raises, as the reference's does: integer `MOD` natively, double `/`
  -- (IEEE `/` is written as `/`, `Spark.ref_fdiv_fdivIeee`); integer `/` and double `%`
  -- are refused.
  (none, "on_division_by_zero", (ObsRow.native ["sf-ev-020", "sf-ev-021"]).tracking 3854),
  (some "fp.div", "on_division_by_zero", (ObsRow.native ["sf-ev-013"]).tracking 3854),
  -- Decimal `%`: no fact of its own yet.
  (some "dec.mod", "on_division_by_zero", (ObsRow.native ["sf-ev-021"]).tracking 3854),
  -- Outside its domain an elementary function raises, or gives the NaN `snowflakeUn`
  -- states; integer `/`, integer `POWER` and the logarithms are refused.
  (none, "on_domain_error", (ObsRow.native ["sf-ev-025"]).tracking 3854),
  (some "int.div", "on_domain_error", (ObsRow.native ["sf-ev-020"]).tracking 3854),
  (some "int.pow", "on_domain_error", (ObsRow.native ["sf-ev-025"]).tracking 3854),
  -- Double `POWER` outside the facts' probes.
  (some "fp.pow", "on_domain_error", (ObsRow.native ["sf-ev-025"]).tracking 3854),
  (some "fp.log", "on_domain_error", (ObsRow.native ["sf-ev-025"]).tracking 3854),
  -- Of the groups left, double `%` is refused.
  (none, "division_type", (ObsRow.native ["sf-ev-021"]).tracking 3854),
  (some "dec.mod", "division_type", (ObsRow.native ["sf-ev-021"]).tracking 3854),
  (some "int.div", "division_type", ((ObsRow.shimmed "int_div_mod"
    "integer division written through MOD, which truncates" ["sf-ev-020"]).valueBy
    "Snowflake.int_div_mod").tracking 3854),
  (some "int.mod", "division_type", (ObsRow.native ["sf-ev-021"]).tracking 3854),
  (none, "min_mod_neg_one", (ObsRow.native ["sf-ev-021"]).tracking 3854),
  (none, "rounding", (ObsRow.native ["sf-ev-012", "sf-ev-017"]).tracking 3854),
  -- Not proved: `ROUND(x)` and `ROUND(x, 0)` stay native and need a proof of their own.
  -- `froundEven` is refused (`Lowering.snowflake_refuses`): doubles have no `HALF_TO_EVEN`.
  (some "fp.round", "rounding", (ObsRow.native ["sf-ev-036"]).tracking 3854),
  (none, "nan_creation", (ObsRow.native ["sf-ev-012", "sf-ev-030"]).tracking 3854),
  -- `Shim.makes_infinite` covers the binary operations alone; the aggregates have rows of
  -- their own. A finite partial sum that overflows beside an infinity raises where the
  -- inputs do not explain the value (ruling 417), as on the other engines.
  (none, "float_overflow", ((ObsRow.native ["sf-ev-012"]).guardBy
    "Shim.makes_infinite").tracking 3854),
  (some "agg.fsum", "float_overflow",
    ((ObsRow.native ["sf-ev-030", "sf-ev-042"]).guardBy "Shim.sum_unexplained").tracking 3854),
  -- A variance or covariance whose value overflows: tested, as on DuckDB and Spark; no
  -- theorem states the aggregate guard on Snowflake yet.
  (some "agg.var", "float_overflow", (ObsRow.native ["sf-ev-030", "sf-ev-044"]).tracking 3854),
  (some "agg.stat", "float_overflow", (ObsRow.native ["sf-ev-030", "sf-ev-008"]).tracking 3854),
  (none, "zero_sign", (ObsRow.upTo { zeros := .canon } ["sf-ev-048", "sf-ev-047"]).tracking 3854),
  (some "rel.sort", "zero_sign", ((ObsRow.shimmed "canon_key"
    "a double's sort key written with one zero" ["sf-ev-047"]).valueBy
    "Snowflake.canon_key").tracking 3854),
  (some "rel.keys", "zero_sign", ({ ObsRow.shimmed "canon_key"
    "a double's partition key written with one zero" ["sf-ev-047"] with
    note := "Groups and joins by a double hold the two zeros as one natively. A window partitions by the written key, whose value `Snowflake.canon_key` proves. What runs on the engine is tested." } : ObsRow).tracking 3854),
  (none, "nan_kind", (ObsRow.upTo { zeros := .canon } ["sf-ev-028"]).tracking 3854),
  (none, "nan_order", (ObsRow.native ["sf-ev-027"]).tracking 3854),
  (none, "nan_equality", (ObsRow.native ["sf-ev-026"]).tracking 3854),
  -- No fact says how a double SUM is added up, so none covers the bound for every number of rows
  -- (ruling 509, A3), of a run or of a rerun; `sf-ev-042`, `sf-ev-001` and `sf-ev-015` are what was
  -- measured.
  (none, "sum_order", ({ ObsRow.approxWithin "plan" [] with
    evidence := .tested []
    rerun := some { floats := .within "plan" },
    rerunEvidence := .tested [] }).tracking 3855),
  (none, "window_sum_algo", ({ ObsRow.approxWithin "plan" ["sf-ev-045", "sf-ev-046"] with
    rerun := some { floats := .within "plan" },
    rerunEvidence := .tested ["sf-ev-046", "sf-ev-015"],
    note := "A moving frame's SUM or AVG of doubles is written as ARRAY_AGG and REDUCE over the frame's own values (#1078): Snowflake differs here." }).tracking 3855),
  (none, "stat_algo", ({ ObsRow.approxWithin "plan" ["sf-ev-044", "sf-ev-008", "sf-ev-007"] with
    rerun := some { floats := .within "plan" },
    note := "The writer shifts each value by its group's mean (#1023), which keeps the portable profile's value (momentNum_shift)." }).tracking 3855),
  (none, "quantile_interp", ({ ObsRow.native ["sf-ev-034"] with
    cls := .refused,
    note := "PERCENTILE_CONT's interpolation is not stated, so it is refused." } : ObsRow).tracking 3854),
  (none, "avg_int_result", ((ObsRow.shimmed "int_avg_mod"
    "the mean of integers written through MOD, which truncates" ["sf-ev-002"]).valueBy
    "Snowflake.int_avg_mod").tracking 3854),
  (none, "empty_group_aggregates", (ObsRow.native ["sf-ev-043", "sf-ev-042"]).tracking 3855),
  -- `[]` for no values, where the reference gives NULL.
  (some "agg.list", "empty_group_aggregates", ({ ObsRow.native ["sf-ev-016"] with
    cls := .refused
    note := "Snowflake's ARRAY_AGG of no values is an empty list, where the portable semantics gives NULL: the snowflake writer does not write list aggregates." }).tracking 3855),
  -- The empty string for no values, where the reference gives NULL (#6273).
  (some "agg.seq", "empty_group_aggregates", ({ ObsRow.native ["sf-ev-016"] with
    cls := .refused
    note := "Snowflake's LISTAGG of no values is an empty string, where the portable semantics gives NULL: the snowflake writer does not write string_agg. The choice is stated from a partial record, so the table allows NULL too." }).tracking 3855),
  (none, "null_order", ((ObsRow.shimmed "null_order"
    "every sort key states its NULL placement" ["sf-ev-032"]).valueBy
    "Snowflake.null_order").tracking 3855),
  (none, "clustered", (ObsRow.shimmed "sort on the keys"
    "sort on the keys" ["sf-ev-005"]).tracking 3855),
  (none, "tie_order", ({ ObsRow.native ["sf-ev-038", "sf-ev-035", "sf-ev-046"] with
    rerun := some { rows := .tiesPermuted, elements := .multiset },
    rerunEvidence := .probed ["sf-ev-038", "sf-ev-015"] }).tracking 3855),
  (none, "tie_pick", ({ ObsRow.native ["sf-ev-016"] with
    rerun := some { rows := .tiesPermuted },
    rerunEvidence := .probed ["sf-ev-016", "sf-ev-015"] }).tracking 3855),
  -- The writer passes `SUBSTR` a start of at least 1, and `LIKE` its escape (`Lowering.substring`,
  -- `Dialect.like`), as on the other engines.
  (none, "negative_start", (ObsRow.native ["sf-ev-040"]).tracking 3854),
  (none, "zero_start", ((ObsRow.shimmed "substr_from_one"
    "a substring taken from position 1 where its start is before it" ["sf-ev-040"]).valueBy
    "Shim.substr_from_one").tracking 3854),
  (none, "case_sensitivity", (ObsRow.native ["sf-ev-024"]).tracking 3854),
  (none, "string_positions", (ObsRow.native ["sf-ev-039", "sf-ev-040"]).tracking 3854),
  -- The lowering refuses the casts of a double to an integer (`Snowflake.trueWhereReached`),
  -- and the package's writer truncates a double or a decimal before the cast.
  (some "cast.num", "float_to_int", (ObsRow.shimmed "float_to_int"
    "the value truncated before the cast, which rounds" ["sf-ev-004", "sf-ev-057"]).tracking 3854),
  (none, "round_zero_sign", (ObsRow.upTo { zeros := .canon } ["sf-ev-037"]).tracking 3854),
  (none, "pow_one_inf", (ObsRow.native ["sf-ev-033"]).tracking 3854),
  (none, "decimal_rescale", (ObsRow.native ["sf-ev-011"]).tracking 3854),
  (some "str.concat", "null_handling", (ObsRow.native ["sf-ev-006"]).tracking 3854)]

/-- What reruns give at the options a plan may read without an observation row here
(ruling 291; #3274 refuses a rerun at an option without one). Exact where the value
is a function of the row's values; up to the zero's sign at aggregation orders and
grouping keys, where a class of equal zeros is shown by one of its members.

Left without a statement, so a rerun reading them is refused: `agg.first` and
`agg.list` at `agg_nulls`. -/
def Profile.snowflake.reruns : RerunTable := [
  rerunOneZeroOn (some "agg.order") "zero_sign" ["sf-ev-047", "sf-ev-015"],
  rerunOneZeroOn (some "rel.keys") "zero_sign" ["sf-ev-047", "sf-ev-015"],
  rerunExactOn (some "cmp") "zero_sign" ["sf-ev-047"],
  -- The table takes the option-wide `IEEE` at a sort, what Snowflake does. The writer's key
  -- (`canon_key`) ties the two zeros, on every run alike (#6160).
  rerunExactOn (some "rel.sort") "zero_sign" ["sf-ev-047"],
  rerunExactOn (some "fp.arith") "zero_sign" ["sf-ev-048", "sf-ev-017"],
  rerunExactOn (some "fp.div") "zero_sign" ["sf-ev-048", "sf-ev-017"],
  rerunExactOn (some "fp.neg") "zero_sign" ["sf-ev-048"],
  rerunExactOn (some "fp.elem") "zero_sign" ["sf-ev-037"],
  rerunExactOn (some "fp.pow") "zero_sign" ["sf-ev-037"],
  rerunExactOn (some "fp.atan2") "zero_sign" ["sf-ev-025", "sf-ev-037"],
  rerunExactOn (some "fp.round") "float_to_int" ["sf-ev-037", "sf-ev-036"],
  rerunExactOn (some "fp.floor") "float_to_int" ["sf-ev-037", "sf-ev-036"],
  rerunExactOn (some "fp.log") "on_log_zero" ["sf-ev-025"],
  rerunExactOn (some "int.shift") "shift_range" ["sf-ev-023"],
  rerunExactOn (some "agg.var") "distribution" ["sf-ev-044"],
  rerunExactOn (some "agg.var") "stat_degenerate" ["sf-ev-044"],
  rerunExactOn (some "agg.stat") "stat_degenerate" ["sf-ev-007"],
  rerunExactOn (some "str.ascii") "non_ascii_text" ["sf-ev-029"],
  rerunExactOn (some "str.case") "case_mapping" ["sf-ev-003"],
  rerunExactOn (some "str.case") "char_set" ["sf-ev-003"],
  rerunExactOn (some "str.sub") "substring_range" ["sf-ev-041"],
  rerunExactOn (some "time.arith") "date_range" ["sf-ev-010"]]

theorem Profile.snowflake_le_core : Profile.snowflake.table.Le Profile.core.table :=
  ProfileTable.le_of_leB (by decide +kernel)

/-- The session parameters Snowflake's facts hold under. The SQL sverify writes reads date and
timestamp literals in the default input formats and quotes every identifier. It leaves neither the
NULL placement of a sort key, nor the kind of a timestamp, nor the start of a week open, but the SQL
the front-end reads may (`ASSUMES` of the Python package). A limit of `ROWS_PER_RESULTSET` may cut
the rows a run fetches (#6235). `BEHAVIOR_CHANGE_BUNDLES` is no parameter: it is the list of
behaviour change bundles that are on, which change what an account computes without a new version,
and an account may have any of them off. -/
def snowflakeSettings : List EngineSetting := [
  { name := "DATE_INPUT_FORMAT", expected := [.text "auto"]
    affects := "how the written date literals are read" },
  { name := "TIMESTAMP_INPUT_FORMAT", expected := [.text "auto"]
    affects := "how the written timestamp literals are read" },
  { name := "TIME_INPUT_FORMAT", expected := [.text "auto"]
    affects := "how the written time literals are read" },
  { name := "QUOTED_IDENTIFIERS_IGNORE_CASE", expected := [.flag false]
    affects := "the written quoted column names" },
  { name := "DEFAULT_NULL_ORDERING", expected := [.text "last"]
    affects := "where NULLs sort in Snowflake SQL that doesn't say" },
  { name := "TIMESTAMP_TYPE_MAPPING", expected := [.text "timestamp_ntz"]
    affects := "which type TIMESTAMP is in Snowflake SQL" },
  { name := "WEEK_START", expected := [.text "0"]
    affects := "the first day of a week in Snowflake SQL" },
  { name := "WEEK_OF_YEAR_POLICY", expected := [.text "0"]
    affects := "which week of the year a date is in, in Snowflake SQL" },
  { name := "ROWS_PER_RESULTSET", expected := [.text "0"]
    affects := "how many rows a result has at most, where 0 is no limit" },
  { name := "BEHAVIOR_CHANGE_BUNDLES", expected := [.text "none", .text "2026_07"], action := .warn
    affects := "what Snowflake computes, without a new version" }]

/-- The functions Snowflake runs that not every engine runs (none), and those it refuses. Its
elementary functions of doubles are not documented to be C's libm, which the model uses, and its bit
shifts are not 64-bit. -/
def snowflakeFunctions : EngineFunctions :=
  { guards := ["Overflow in a RANGE frame bound"]
    refused := { name := "sverify_raise", issue := some 2849
                 reason := "Snowflake's SQL of the date guards grows past what it runs: a date from \
                  columns writes 208 MB of nested CASEs" } ::
      ["sqrt", "exp", "ln", "log10", "log2", "sin", "cos", "tan", "asin", "acos", "atan"].map (fun fn =>
        { name := fn, reason := s!"Snowflake's {fn.toUpper} is not documented to be C's libm, which the \
          Lean model uses" }) ++
      { name := "atan2", reason := "Snowflake's ATAN2 is not documented to be C's libm" } ::
      ["bitwise_shift_left", "bitwise_shift_right"].map fun fn =>
        { name := fn, reason := s!"Snowflake's bit shifts are not 64-bit ({fn})" } }

/-- The rows as the checker would report them, before the entry: their
well-formedness, consistency with the table, and `evidenced`. Snowflake's doubles
are not the reference's `libm`: `elemUlps` bounds the functions it lists, S + R
in ulps (ruling 132); `sqrt` is correctly rounded (`elemBounded`, ruling 409). -/
def Profile.snowflake.rows : EngineProfile :=
  { table := Profile.snowflake.table, obs := withReruns Profile.snowflake.obs,
    reruns := Profile.snowflake.reruns,
    alsoProbed := ["10.41.102", "10.42.104", "10.44.101", "10.44.109"],
    versionRange := some ("10.40.102", "11.0"),
    executes := "batch", exactRuns := none, ownVerdict := false,
    -- One `CURRENT_TIMESTAMP` and `CURRENT_DATE` for each statement (ruling 386 K4).
    context := some (.perStatement "sf-ev-009"),
    functions := snowflakeFunctions, settings := snowflakeSettings,
    shims := [("int_range_check", .expression), ("int_sum_exact", .expression),
      ("int_div_mod", .expression), ("int_avg_mod", .expression), ("float_to_int", .expression),
      ("substr_from_one", .expression), ("canon_key", .expression),
      ("null_order", .argument), ("sort on the keys", .sort)],
    sameLibm := [],
    elemUlps := [("exp", 1.0 + 1.0), ("ln", 0.504 + 1.0), ("log10", 1.98 + 2.0),
      ("log2", 1.32 + 2.0), ("sin", 0.504 + 1.0), ("cos", 0.504 + 1.0), ("tan", 0.504 + 3.0),
      ("asin", 0.504 + 1.0), ("acos", 0.5 + 1.0), ("atan", 0.504 + 1.0)] }

theorem Profile.snowflake_rows : Profile.snowflake.rows.rowsWf ∧ Profile.snowflake.rows.consistent ∧
    Profile.snowflake.rows.evidenced ∧ Profile.snowflake.rows.tracked := by
  -- One kernel run for the four: `consistent` and `evidenced` share the obligations.
  have h : (Profile.snowflake.rows.rowsWf && Profile.snowflake.rows.consistent &&
      Profile.snowflake.rows.evidenced && Profile.snowflake.rows.tracked) = true := by
    decide +kernel
  simp only [Bool.and_eq_true] at h
  exact ⟨h.1.1.1, h.1.1.2, h.1.2, h.2⟩

variable [Boxes.Ambient]

/-- `Allowed_snowflake ⊆ Allowed_core`. -/
theorem Rel.allowed_snowflake_core {cat : Catalog} {r : Rel} {out : Relation}
    (h : r.AllowedP Profile.snowflake.table cat out) : r.AllowedP Profile.core.table cat out :=
  Rel.AllowedP_mono Profile.snowflake_le_core h

-- A clustered key has an order (`ProfileTable.sortedP_nil`; ruling 631, amendment E).
#guard (Profile.snowflake.table).clusters

end Substrait
