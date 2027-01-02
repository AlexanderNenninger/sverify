import Sverify.Engines.Transfer
import Sverify.Frontend.Parse
import Sverify.DuckDB.Boxes
import Sverify.DuckDB.Tables
import Sverify.Substrait.Profile
import Sverify.Spark.Tables
import Sverify.Polars.Tables

/-!
# The engines' tables, together (#444, step 3a)

`builtinEngines`, the tables of this repository's engines, and the reports
over them: `substrait-check --options` (`tablesJson`), `--dependencies`
(`Rel.dependenciesJson`) and `--transfer` (`transferJson`). Each engine's
choice table and observation rows are in its package
(`engines/duckdb/Sverify/DuckDB/Tables.lean`,
`engines/polars/Sverify/Polars/Tables.lean`,
`engines/spark/Sverify/Spark/Tables.lean`), with the proof that it refines
the core, and the costs of the shims its rows name. The engines' `Engine`
values with their soundness proofs, the registry the checker is built over
(`builtinEntries`), are in `SubstraitLean/Engine.lean`, which only the checker's
entry points import: the reports read the tables alone, and their modules do
not load the engines' lowerings and proofs. The rows' constructors,
`EngineProfile` and the JSON a table is reported in are engines-common
(`engines/Sverify/Engines/Tables.lean`).
-/

namespace Substrait

/-! ## The settings and the functions each engine states

Stated here alone: Python reads them from the checker (`_checker.engine_entry`, #5011). -/

/-- The settings that DuckDB's facts hold under. -/
def duckdbSettings : List EngineSetting := [
  { name := "default_null_order", expected := [.text "nulls_last"]
    affects := "where NULLs sort in a key without a placement (null_order), and in FIRST/LAST(... ORDER BY) \
      and list_sort"
    options := ["null_order", "list_null_order"] },
  { name := "default_order", expected := [.text "ascending", .text "asc"]
    affects := "the direction of a sort key without one"
    options := ["null_order", "list_null_order"] },
  { name := "integer_division", expected := [.flag false]
    affects := "whether `/` of integers divides as integers (division_type)"
    options := ["division_type"] },
  { name := "error_on_division_by_zero", expected := [.flag true]
    affects := "what a division by zero gives (on_division_by_zero): `//` and `%` give NULL instead of \
      raising; deprecated in DuckDB 2.0.0, still read and still in effect there"
    options := ["on_division_by_zero"] },
  { name := "ieee_floating_point_ops", expected := [.flag true]
    affects := "which operations on doubles raise instead of giving NaN or ±inf: `/` and `%` by zero, a \
      power of zero, and a function outside its domain" },
  { name := "default_collation", expected := [.text ""]
    affects := "how strings compare; NOCASE changes `=`, sorting and grouping, and from 2.0.1 `LIKE`, \
      `contains`, `starts_with` and `strpos` too (`replace` is unchanged; \
      duckdb-default-collation-matching)" },
  { name := "scalar_subquery_error_on_multiple_rows", expected := [.flag true]
    affects := "whether a scalar subquery with several rows raises or takes one" },
  { name := "enable_optimizer", expected := [.flag true]
    affects := "which rows a raising expression sees" },
  { name := "disabled_optimizers", expected := [.text ""]
    affects := "which rows a raising expression sees" },
  { name := "preserve_insertion_order", expected := [.flag true], action := .warn
    affects := "the order of rows without an ORDER BY; a plan that follows its input's row order is refused \
      when it is off" }]

/-- The functions DuckDB runs that not every engine runs, its black boxes among them. -/
def duckdbFunctions : EngineFunctions :=
  { extra := ["regexp_extract", "regexp_replace", "md5", "sha256", "first", "last", "string_agg",
      "array_agg", "median", "quantile_cont", "quantile_disc", "mode", "arg_min", "arg_max",
      "covar_samp", "covar_pop", "corr", "sverify_pair", "list_prepend", "list_concat",
      "list_contains", "list_position", "flatten", "sverify_raise"] ++
      Boxes.duckdb.scalars.map (·.name) ++ Boxes.duckdb.aggregates.map (·.name)
    window := ["variance", "std_dev", "first", "last", "string_agg"]
    guards := ["Overflow in a RANGE frame bound", "integer overflow: MIN % -1"] }

/-- The settings that Polars's facts hold under. -/
def polarsSettings : List EngineSetting := [
  { name := "engine_affinity", expected := [.text "auto", .text "streaming"]
    affects := "the engine a query runs on, and with it the algorithms of float aggregates (sum_order, \
      stat_algo); sverify runs Polars's streaming engine" }]

/-- The string functions Polars has no expression for. -/
def polarsNoString : List String := ["md5", "sha256", "levenshtein"]

/-- The functions Polars runs that not every engine runs, and those it refuses. -/
def polarsFunctions : EngineFunctions :=
  { extra := ["array_agg", "string_agg", "first", "last", "arg_min", "arg_max", "list_prepend",
      "quantile_disc", "quantile_cont", "median", "mode", "covar_samp", "covar_pop", "corr",
      "sverify_pair", "sverify_decimal_avg", "regexp_extract", "regexp_replace", "octet_length",
      "strlen"]
    window := ["variance", "std_dev", "string_agg"]
    guards := ["Overflow in a RANGE frame bound", "integer overflow: MIN % -1"]
    refused := polarsNoString.map (fun fn =>
        { name := fn, reason := s!"Polars has no {fn} (polars-string-functions-missing)"
          ids := some ["polars-string-functions-missing"] }) ++
      -- The guard is the plan's expanded arithmetic, and Polars computes every copy of a nested
      -- operand (#2210): 25 s and +1.3 GB at 2 000 rows, past 4 GB at 10^5 (#2849).
      [{ name := "sverify_raise", issue := some 2849
         reason := "Polars's evaluation of the date guards outgrows memory (the guard is 30 KB of \
          nested CASEs, every copy computed: #2210)" }] }

/-- The settings that Spark's facts hold under. -/
def sparkSettings : List EngineSetting := [
  { name := "spark.sql.ansi.enabled", expected := [.flag true]
    affects := "whether integer overflow, a zero divisor and a bad cast raise or give NULL or a wrapped \
      value (overflow, on_division_by_zero, cast_failure)" },
  { name := "spark.sql.timestampType", expected := [.text "timestamp_ntz"]
    affects := "what TIMESTAMP means: an instant in the session time zone or a wall-clock time" },
  { name := "spark.sql.session.timeZone", expected := [.text "utc", .text "etc/utc"]
    affects := "the wall clock the written SQL reads microseconds as (`unix_micros`, `timestamp_micros`)" },
  { name := "spark.sql.caseSensitive", expected := [.flag true]
    affects := "whether columns `a` and `A` are one column" },
  { name := "spark.sql.parser.escapedStringLiterals", expected := [.flag false]
    affects := "how a backslash in a string literal reads" },
  { name := "spark.sql.variable.substitute", expected := [.flag false]
    affects := "whether `${name}` in a string literal or a name of the written SQL is replaced by a \
      setting's value" },
  { name := "spark.sql.optimizer.excludedRules", expected := [.text "org.apache.spark.sql.catalyst.optimizer.inferfiltersfromconstraints"]
    affects := "whether Spark copies a filter over a join's equality to the other input, where it may raise \
      on rows that the join drops" },
  { name := "spark.sql.legacy.statisticalAggregate", expected := [.flag false]
    affects := "whether a sample variance, covariance or correlation of one value is NULL or NaN \
      (stat_degenerate)"
    options := ["stat_degenerate", "stat_algo"] },
  { name := "spark.sql.decimalOperations.allowPrecisionLoss", expected := [.flag true]
    affects := "the scale of a decimal result past 38 digits (decimal_rescale)"
    options := ["decimal_rescale"] },
  { name := "spark.sql.legacy.percentileDiscCalculation", expected := [.flag false]
    affects := "which value percentile_disc takes (quantile_interp)"
    options := ["quantile_interp"] }]

/-- The functions Spark runs that not every engine runs, and those it refuses. -/
def sparkFunctions : EngineFunctions :=
  { extra := ["array_agg", "quantile_disc", "quantile_cont", "median", "mode", "string_agg", "first",
      "last", "arg_min", "arg_max", "list_prepend", "covar_samp", "covar_pop", "corr",
      "sverify_pair", "md5", "sha256", "regexp_extract", "regexp_replace", "octet_length", "strlen"]
    window := ["variance", "std_dev", "string_agg"]
    guards := ["Overflow in a RANGE frame bound", "integer overflow: MIN % -1"]
    refused := [
      { name := "sverify_raise", issue := some 2849
        reason := "Spark's SQL of the date guards exhausts its JVM's heap (a date from columns is 38 KB \
          of nested CASEs)" },
      -- atan2(-0.0, -1) is π, where the reference gives -π (spark-zero-sign).
      { name := "atan2"
        reason := "Spark's ATAN2 adds 0.0 to its arguments, so -0.0 is 0.0 (zero_sign)" }] }

/-! ## The engines -/

/-- DuckDB's tables under its default settings, as the reports read them. -/
def duckdbRows : EngineProfile :=
  { table := Profile.duckdb.table {}, obs := withReruns Profile.duckdb.obs, reruns := Profile.duckdb.reruns,
    shims := Profile.duckdb.shimCosts, alsoProbed := ["2.0.1"],
    -- An exact run on DuckDB is covered end to end by `ContractCheck.verified_duckdb_runs_exact`
    -- (`keys_duckdb_runs_exact` for reported keys), as Polars's is (#5021, ruling 553).
    exactRuns := some `Substrait.ContractCheck.verified_duckdb_runs_exact,
    exactKeys := some `Substrait.ContractCheck.keys_duckdb_runs_exact,
    -- DuckDB's SQL runs as written, under a verdict of its own profile (ruling 375).
    ownVerdict := true,
    context := some (.perStatement "duckdb-current-timestamp-per-statement"),
    functions := duckdbFunctions, settings := duckdbSettings,
    -- DuckDB calls the platform's `libm`, the reference's.
    sameLibm := ["duckdb-ulp-libm"],
    -- `log(b, x)` is two libm calls and a division: the reference's own formula is 2.5 ulp
    -- from exact, DuckDB's 2 (`duckdb-ulp-libm`).
    elemUlps := [("logb", 2.0 + 2.5)] }

/-- Polars' tables, as the reports read them. -/
def polarsRows : EngineProfile :=
  { table := Profile.polars.table, obs := withReruns Profile.polars.obs, reruns := Profile.polars.reruns,
    shims := Profile.polars.shimCosts, executes := "streaming",
    -- An exact run on Polars is covered end to end by `ContractCheck.verified_polars_runs_exact`
    -- (`ContractCheck.keys_polars_runs_exact` for reported keys), where the checker's
    -- `Request.exactRoute` holds: the translated route's line names them (#3811, ruling 478
    -- amendment H).
    exactRuns := some `Substrait.ContractCheck.verified_polars_runs_exact,
    exactKeys := some `Substrait.ContractCheck.keys_polars_runs_exact, ownVerdict := false,
    -- What Polars cannot run: `ascii` and `repeat` are renderings of its
    -- expressions (`Lowering.polarsRenderings`), and `LIKE`/`ILIKE` of a
    -- literal pattern a regular expression (`test_trusted_base`).
    missing := ((polarsNoString ++ ["like", "ilike"]).map
      (·, ["polars-string-functions-missing"])),
    context := some (.refused "polars-current-timestamp-per-query"),
    functions := polarsFunctions, settings := polarsSettings,
    -- Polars calls the platform's `libm` but for `log10` and `log2`.
    sameLibm := ["polars-ulp-libm"],
    -- `ln x / ln b`: within 2.1 ulp for `log10` and `log2` of the exact `ln x / ln b`
    -- (`polars-ulp-libm`), plus the reference's 2; `log(b, x)` is the reference's formula twice.
    -- `x ** n` for a literal `n` from 2 to 9 is `n - 1` products, up to `n - 1` ulp from the
    -- exact power (polars-ulp-arith, #3692), so 8 at `n = 9`, plus the reference's libm `pow`,
    -- 1 ulp (glibc's bound, polars-ulp-libm). A plan does not show whether an exponent is
    -- such a literal, so every `pow` takes it.
    elemUlps := [("log10", 2.1 + 2.0), ("log2", 2.1 + 2.0), ("logb", 2.5 + 2.5),
      ("pow", 8.0 + 1.0)] }

/-- Spark's tables, as the reports read them. -/
def sparkRows : EngineProfile :=
  { table := Profile.spark.table, obs := withReruns Profile.spark.obs, reruns := Profile.spark.reruns,
    shims := Profile.spark.shimCosts, executes := "batch",
    -- `ContractCheck.verified_spark_runs_exact`, and `keys_spark_runs_exact` for reported keys (#5021).
    exactRuns := some `Substrait.ContractCheck.verified_spark_runs_exact,
    exactKeys := some `Substrait.ContractCheck.keys_spark_runs_exact,
    -- Spark's SQL lifts with its own meaning, but its run is the portable route's (ruling 375).
    ownVerdict := false,
    -- Java's functions, not the reference's `libm` (`spark-ulp-libm`, ruling 132):
    -- S + R for `fp64`, `sin`, `cos` and `tan` guarded to `|x| ≤ 2²⁰` (`Epsilon.trigArgMax`).
    sameLibm := [],
    context := some (.perStatement "spark-current-timestamp-per-query"),
    functions := sparkFunctions, settings := sparkSettings,
    elemUlps := [("exp", 1.0 + 1.0), ("ln", 1.0 + 1.0), ("log10", 1.0 + 2.0), ("log2", 2.5 + 2.5), ("logb", 3.0 + 2.5),
      ("sin", 1.0 + 1.0), ("cos", 1.0 + 1.0), ("tan", 1.0 + 3.0),
      ("asin", 1.0 + 1.0), ("acos", 1.0 + 1.0), ("atan", 1.0 + 1.0)] }

-- What reruns give, as the rerun check reads it (`EngineProfile.rerunAt?`, ruling 291): a
-- group's statement over the option-wide row's, the option-wide row's where the group has none.
#guard (sparkRows.rerunAt? "agg.order" "zero_sign").map (·.1) == some (.upTo { zeros := .canon })
#guard (sparkRows.rerunAt? "fp.div" "zero_sign").map (·.1) == some (.upTo Obs.exact)
#guard (duckdbRows.rerunAt? "win.agg" "window_sum_algo").map (·.1) ==
  some (.upTo { floats := .within "plan" })
#guard (polarsRows.rerunAt? "win.agg" "window_sum_algo").map (·.1) == some (.upTo Obs.exact)
#guard (polarsRows.rerunAt? "agg.stat" "stat_degenerate").map (·.1) == some (.upTo Obs.exact)
#guard (polarsRows.rerunAt? "cmp" "zero_sign").map (·.1) == some (.upTo Obs.exact)
-- An engine's zero may change from run to run where it picks the member: `MIN`, `MAX` and
-- keys, and Polars's `+` and `-`, whose literal kernels depend on the morsel (ruling 301).
-- Division, negation and `power` give the same zero on every run.
#guard (polarsRows.rerunAt? "agg.order" "zero_sign").map (·.1) == some (.upTo { zeros := .canon })
#guard (polarsRows.rerunAt? "fp.div" "zero_sign").map (·.1) == some (.upTo Obs.exact)
#guard (polarsRows.rerunAt? "fp.pow" "zero_sign").map (·.1) == some (.upTo Obs.exact)
#guard (polarsRows.rerunAt? "fp.arith" "zero_sign").map (·.1) == some (.upTo { zeros := .canon })
#guard (polarsRows.rerunAt? "rel.keys" "zero_sign").map (·.1) == some (.upTo { zeros := .canon })
#guard (duckdbRows.rerunAt? "agg.order" "zero_sign").map (·.1) == some (.upTo { zeros := .canon })
#guard (duckdbRows.rerunAt? "rel.keys" "zero_sign").map (·.1) == some (.upTo { zeros := .canon })
#guard (duckdbRows.rerunAt? "fp.arith" "zero_sign").map (·.1) == some (.upTo Obs.exact)

/-- The tables of this repository's engines, as the reports read them. Each
engine's rows are written once here; the registry (`builtinEntries`,
`SubstraitLean/Engine.lean`) takes its shims and bounds from them, and
`builtinEntries_rows` proves the tables are its own. -/
def builtinEngines : List EngineProfile := [duckdbRows, polarsRows, sparkRows]

-- None states a range of versions: Python derives each one's from its probed versions (D70).
#guard builtinEngines.all (·.versionRange.isNone)

-- `FIRST` and `LAST` may give another member of the picked value's class where an engine's table
-- opens it: DuckDB's canonical lists and structs, and Polars's table, which allows more than the
-- probes found (`Measure.AllowedP`, ruling 655). No table opens it for another function.
#guard builtinEngines.map (fun e => [.pick false, .pick true, .mode, .min].map
  (AggFn.tieOpenB e.table)) ==
  [[true, true, false, false], [true, true, false, false], [false, false, false, false]]

-- A function that only a window's aggregate calls counts among those an engine lacks (#5597).
#guard
  let r : Rel := .window (.read "t") [] [] [.agg { fn := .min, arg := .un .md5 (.field 0) } [] .all]
  r.functions == ["min", "md5"] && (polarsRows.missingIn r.functions).map (·.1) == ["md5"] &&
    (duckdbRows.missingIn r.functions).isEmpty

/-- Does the option `o` choose only which member of its class a result is: does any behaviour of
it give the reference's value up to canonical codes? As the tables have it: what the reference
leaves open there (`Profile.reference.tools`), or how Substrait's own looseness relates to the
reference (`Profile.substrait.obs`). -/
def choosesMember (o : String) : Bool :=
  (Profile.reference.tools.any fun t => t.option == o && t.q == some { zeros := .canon }) ||
    Profile.substrait.obs.any fun (g, o', r) => g.isNone && o' == o && r.q == { zeros := .canon }

/-- The relational options a plan reads, by group: those of a statement (`relationalReads`) and
those the checker adds by the kinds of a plan's sort keys (`sortKeyOptions`) and of its picks
(`pickMemberOptions`). `listOrderOptions` are in a function's group. -/
def planOptions : List (String × String) :=
  relationalReads ++ (sortKeyOptions ++ pickMemberOptions).map fun (g, o, _) => (g, o)

/-- The options that choose a member of a class at which the engine states no rerun, or that it is
open, each with the groups of functions it says so of. A route to the engine is refused there where the
postcondition tells the members apart (`Realize.openMembers`). -/
def EngineProfile.openMemberOptions (e : EngineProfile) : List (String × List String) :=
  let silent := (Functions.groups.flatMap (fun (g, os) => os.map (g, ·)) ++ planOptions).filter
    fun (g, o) => choosesMember o && match e.rerunAt? g o with
      | some (.upTo _, _) => false
      | some (.open, _) | none => true
  ((options.map (·.id)).map fun o => (o, (silent.filter (·.2 == o)).map (·.1) |>.eraseDups)).filter
    (!·.2.isEmpty)

#guard (options.map (·.id)).filter choosesMember == ["zero_sign", "round_zero_sign", "nan_kind"]
-- Each engine states what a rerun gives at every option that chooses a member: a plan that reads
-- the members is refused where an entry says nothing (`Realize.openMembers`, #5558).
#guard builtinEngines.all (·.openMemberOptions.isEmpty)
-- An engine that states nothing is silent at the two that a function reads: none reads `nan_kind`.
#guard ({ duckdbRows with obs := [], reruns := [] } : EngineProfile).openMemberOptions.map (·.1) ==
  ["zero_sign", "round_zero_sign"]
-- It is also silent at the key of a sort, which the checker reads by the key's kind.
#guard ({ duckdbRows with obs := [], reruns := [] } : EngineProfile).openMemberOptions.any
  fun (o, gs) => o == "zero_sign" && gs.contains "rel.sort"
#guard Functions.groups.all fun (_, os) => !os.contains "nan_kind"

/-- The elementary functions an engine may bound in `elemUlps`, by the names it is read by
(`Epsilon.elemKey`): `sqrt` is correctly rounded everywhere. -/
def elemNames : List String :=
  (FMath.all.filter (· != .sqrt)).map (·.name) ++ ["logb", "pow", "atan2"]

/-- The elementary functions without a bound on the engine: neither the reference's (`sameLibm`)
nor in `elemUlps`. A plan that calls one gets no bound there (`Epsilon.opExtra`, ruling 409). -/
def EngineProfile.elemNoBound (e : EngineProfile) : List String :=
  if e.sameLibm.isEmpty then elemNames.filter fun f => (e.elemUlps.lookup f).isNone else []

/-- The elementary functions an engine may leave without a bound: those of two arguments. -/
def elemOptional : List String := ["logb", "pow", "atan2"]

/-- Is the engine's `elemUlps` complete and possible: does every elementary function of one
argument but `sqrt`, which is correctly rounded, have a bound, and is none negative? -/
def EngineProfile.elemBounded (e : EngineProfile) : Bool :=
  e.elemUlps.all (fun (_, ulps) => decide (0 ≤ ulps)) && e.elemNoBound.all (elemOptional.contains ·)

example : builtinEngines.all (·.elemBounded) := by decide +kernel
-- Only Spark leaves some out: no fact bounds Java's `pow` and `atan2` yet (`spark-ulp-libm`).
#guard builtinEngines.map (·.elemNoBound) == [[], [], ["pow", "atan2"]]

variable [Boxes.Ambient]
example : builtinEngines.all (·.rowsWf) := by decide +kernel

/-- `planOptions`, by group. -/
def relationsJson : Lean.Json :=
  Lean.Json.mkObj <| (planOptions.map (·.1)).eraseDups.map fun g =>
    (g, Lean.toJson ((planOptions.filter (·.1 == g)).map (·.2)))

open Lean (Json toJson) in
/-- `substrait-check --options`: the options, the groups' options and the
relations' (`relations`), each profile's choices and observation rows (the
engines `es`), the profiles' versions with the relational options their tables
say more at than the model reads (`unmodelled`), the functions each engine runs beside its lowering
(`more`: those of engines without a profile), and the tool table. -/
def tablesJson (es : List EngineProfile) (more : List (String × EngineFunctions) := []) : Json :=
  optionsJson
    |>.setObjVal! "functions" (Json.mkObj ((es.map fun e => (e.name, toJson e.functions)) ++
      more.map fun (n, f) => (n, toJson f)))
    |>.setObjVal! "relations" relationsJson
    |>.setObjVal! "choices" (Json.mkObj ([
        ("reference", profileRowsJson Profile.reference.table Profile.reference.obs true),
        ("core", choicesJson Profile.core.table),
        ("substrait", profileRowsJson Profile.substrait.table Profile.substrait.obs false)] ++
      es.map fun e => (e.name, profileRowsJson e.table e.obs false)))
    |>.setObjVal! "profiles" (Json.mkObj ([
        ("reference", Json.mkObj [("engine", Json.null)]),
        ("core", Json.mkObj [("engine", Json.null)]),
        ("substrait", Json.mkObj [("engine", Json.null), ("yaml", toJson Profile.substrait.table.version)])] ++
      es.map fun e => (e.name, Json.mkObj [
        ("engine", toJson e.name), ("versions", toJson (e.table.version :: e.alsoProbed)),
        ("executes", toJson e.executes), ("exact_runs", toJson (e.exactRuns.map fun n =>
          Json.mkObj [("posts", toJson (reportedName n)), ("keys", toJson (e.exactKeys.map reportedName))])),
        ("own_verdict", toJson e.ownVerdict),
        ("version_range", toJson (e.versionRange.map fun (lo, hi) => [lo, hi])),
        ("context", toJson e.context), ("settings", toJson e.settings),
        ("unmodelled", toJson (e.table.unmodelled.map fun (g, o) => [g, o])),
        ("missing", Json.arr <| (e.missing.map fun (f, ids) =>
          Json.mkObj [("function", toJson f), ("facts", toJson ids)]).toArray)])))
    |>.setObjVal! "observations" (Json.mkObj ([("reference", obsTableJson Profile.reference.obs),
        ("substrait", obsTableJson Profile.substrait.obs)] ++
      es.map fun e => (e.name, obsTableJson e.obs)))
    |>.setObjVal! "versions" (Json.mkObj (es.map fun e => (e.name, toJson e.table.version)))
    |>.setObjVal! "tools" (toolsJson es)
    |>.setObjVal! "levels" obsLevelsJson

/-! ## The dependency and transfer reports, over these profiles (`engines/Sverify/Engines/Transfer.lean`) -/

/-- The profiles a report compares. -/
def reportProfiles (es : List EngineProfile) : List (ProfileTable × ObsTable) :=
  (Profile.reference.table, Profile.reference.obs) ::
    (Profile.substrait.table, Profile.substrait.obs) :: es.map fun e => (e.table, e.obs)

open Lean (Json toJson) in
/-- An option the plan meets, as `--dependencies` writes it beside each profile's entry. -/
def readFields (p : Read) : List (String × Json) := [
  ("group", toJson p.1), ("option", toJson p.2.1), ("preferences", toJson p.2.2),
  ("tool", toJson ((Profile.reference.tools.find? (·.option == p.2.1)).map fun t =>
    match t.tool with | .raise => "raise" | .choose => "choose" | .leaveOpen => "leave_open"))]

/-- The keys of `readFields`, which no engine can have as its name. -/
def readKeys : List String := (readFields ("", "", [])).map (·.1)

open Lean (Json toJson) in
/-- `substrait-check --dependencies`: the options the plan meets, each with
every profile's choice and observation row; per pair of profiles whether a
proof under the first holds under the second (`transferB`); and per engine
the shims its translation from the reference needs for this plan. -/
def Rel.dependenciesJson (es : List EngineProfile) (r : Rel) : Json :=
  let reads := r.reads.eraseDups
  let choiceAt (t : ProfileTable) (p : Read) : Json :=
    match t.choice? p.1 p.2.1 with | some c => c.json | none => Json.null
  let rowAt (obs : ObsTable) (p : Read) : Json :=
    match obs.row? p.1 p.2.1 with | some row => row.json | none => Json.null
  Json.mkObj [
    ("options", Json.arr <| (reads.map fun p => Json.mkObj (readFields p ++
      (reportProfiles es).map fun (t, obs) => (t.name, Json.mkObj [
        ("choice", choiceAt t p), ("allows", toJson (t.allows p.1 p.2.1 p.2.2)),
        ("row", rowAt obs p), ("version", toJson t.version)]))).toArray),
    ("transfer", Json.mkObj ((reportProfiles es).map fun (t, _) => (t.name,
      Json.mkObj ((reportProfiles es).map fun (u, _) => (u.name, toJson (transferB r t u)))))),
    ("functions", toJson r.functions),
    ("missing", Json.mkObj (es.map fun e => (e.name,
      Json.arr <| ((e.missingIn r.functions).map fun (f, ids) =>
        Json.mkObj [("function", toJson f), ("facts", toJson ids)]).toArray))),
    -- A shim the plan needs at an option, unless every read there states a
    -- preference the engine gives as stated (a key's `NULLS LAST` on Polars):
    -- the shim is for the reference's default (#444, step 3b).
    ("shims", Json.mkObj (es.map fun e => (e.name,
      Json.arr <| ((reads.map fun p => (p.1, p.2.1)).eraseDups.filterMap fun (g, o) =>
        let stated := reads.filter fun p => p.1 == g && p.2.1 == o
        if stated.all (fun p => !p.2.2.isEmpty &&
            (e.table.allows g o p.2.2).all (Profile.reference.table.allows g o p.2.2).contains) then none
        else (e.obs.row? g o).bind fun row => row.shim.map fun sh =>
          Json.mkObj [("group", toJson g), ("option", toJson o), ("shim", toJson sh)]).toArray)))]

/-- The profiles by name: the reference, the core, Substrait, and the engines
(DuckDB under its default settings). -/
def profileNamed (es : List EngineProfile) (name : String) : Option (ProfileTable × ObsTable) :=
  ((Profile.reference.table, Profile.reference.obs) :: (Profile.core.table, []) ::
    (Profile.substrait.table, Profile.substrait.obs) :: es.map fun e => (e.table, e.obs)).find?
    (·.1.name == name)

open Lean (Json toJson) in
/-- `substrait-check --transfer`, on stdin `{"from": P, "to": E, "depends":
[{"group", "option", "preferences"?, "behaviours"?}], "functions"?: [...]}`:
whether a proof under `P` that uses only `depends` holds under `E`. Each row
fails where `E` allows a behaviour not below one the proof used (`behaviourLe`;
`behaviours`, or else all `P` allows there), and each function `E` lacks fails. With
`depends` = `Rel.reads` and no `behaviours`, this is `transferB`, which
`Rel.transfer_of_transferB` proves sound. -/
def transferJson (es : List EngineProfile) (input : Json) : Except String Json := do
  let name (k : String) : Except String (ProfileTable × ObsTable) := do
    let n ← input.getObjValAs? String k
    match profileNamed es n with
    | some p => pure p
    | none => throw s!"unknown profile {n}"
  let (P, _) ← name "from"
  let (E, obsE) ← name "to"
  let strs (j : Json) (k : String) : Except String (List String) := do
    (← Parse.requestArr j k).mapM (·.getStr?)
  let rows ← Parse.requestArr input "depends"
  let mut failures : Array Json := #[]
  for row in rows do
    let group := (row.getObjValAs? String "group").toOption
    let option ← row.getObjValAs? String "option"
    let ps ← strs row "preferences"
    let used ← if (row.getObjVal? "behaviours").isOk then strs row "behaviours"
      else pure (P.allowsAt group option ps)
    -- A target that supports none of the preferences refuses the plan (`ProfileTable.refuses`).
    let refused := (E.allowsAt group option ps).isEmpty
    let target := E.allowsAt group option (if refused then [] else ps)
    unless !refused && target.all (fun b => used.any (behaviourLe option b ·)) do
      failures := failures.push (Json.mkObj [("group", toJson group), ("option", toJson option),
        ("from", toJson used), ("to", toJson target), ("facts", toJson (obsE.factsAt group option))])
  let fns ← strs input "functions"
  let missing := ((engineNamed? es (← input.getObjValAs? String "to")).map (·.missingIn fns)).getD []
  for (f, ids) in missing do
    failures := failures.push (Json.mkObj [("function", toJson f), ("facts", toJson ids)])
  return Json.mkObj [("ok", toJson failures.isEmpty), ("failures", Json.arr failures)]

end Substrait
