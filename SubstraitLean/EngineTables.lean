import Sverify.Engines.Transfer
import Sverify.Frontend.Parse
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

/-! ## The engines -/

/-- DuckDB's tables under its default settings, as the reports read them. -/
def duckdbRows : EngineProfile :=
  { table := Profile.duckdb.table {}, obs := withReruns Profile.duckdb.obs, reruns := Profile.duckdb.reruns,
    shims := Profile.duckdb.shimCosts, alsoProbed := ["2.0.1"],
    -- An exact run on DuckDB is covered end to end by `ContractCheck.verified_duckdb_runs_exact`
    -- (`keys_duckdb_runs_exact` for reported keys), as Polars's is (#5021, ruling 553).
    exactRuns := some `Substrait.ContractCheck.verified_duckdb_runs_exact,
    -- DuckDB's SQL runs as written, under a verdict of its own profile (ruling 375).
    ownVerdict := true,
    -- DuckDB calls the platform's `libm`, the reference's (`duckdb-ulp-libm`).
    sameLibm := true,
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
    exactRuns := some `Substrait.ContractCheck.verified_polars_runs_exact, ownVerdict := false,
    -- What Polars cannot run: `ascii` and `repeat` are renderings of its
    -- expressions (`Lowering.polarsRenderings`), and `LIKE`/`ILIKE` of a
    -- literal pattern a regular expression (`test_trusted_base`).
    missing := (["md5", "sha256", "levenshtein", "like", "ilike"].map
      (·, ["polars-string-functions-missing"])),
    -- Polars calls the platform's `libm` but for `log10` and `log2` (`polars-ulp-libm`).
    sameLibm := true,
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
    -- Spark's SQL lifts with its own meaning, but its run is the portable route's (ruling 375).
    ownVerdict := false,
    -- Java's functions, not the reference's `libm` (`spark-ulp-libm`, ruling 132):
    -- S + R for `fp64`, `sin`, `cos` and `tan` guarded to `|x| ≤ 2²⁰` (`Epsilon.trigArgMax`).
    sameLibm := false,
    elemUlps := [("ln", 1.0 + 1.0), ("log10", 1.0 + 2.0), ("log2", 2.5 + 2.5), ("logb", 3.0 + 2.5),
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
those the checker adds by the kinds of a plan's sort keys (`sortKeyOptions`). `listOrderOptions`
are in a function's group. -/
def planOptions : List (String × String) :=
  relationalReads ++ sortKeyOptions.map fun (g, o, _) => (g, o)

#guard (options.map (·.id)).filter choosesMember == ["zero_sign", "round_zero_sign", "nan_kind"]
-- Each engine states what a rerun gives at every option that chooses a member: a plan that reads
-- the members is refused where an entry says nothing (`Realize.openMembers`, #5558).
#guard builtinEngines.all fun E =>
  (Functions.groups.flatMap (fun (g, os) => os.map (g, ·)) ++ planOptions).all fun (g, o) =>
    !choosesMember o || (E.rerunAt? g o).isSome

/-- The elementary functions an engine may bound in `elemUlps`, by the names it is read by
(`Epsilon.elemKey`): `sqrt` is correctly rounded everywhere, and `exp` has a rule of its own. -/
def elemNames : List String :=
  (FMath.all.filter fun f => f != .sqrt && f != .exp).map (·.name) ++ ["logb", "pow", "atan2"]

/-- Every elementary function has a bound on the engine: `sqrt` is correctly rounded and `exp`
has `rule_exp` (one ulp on each side), so each other one is the reference's (`sameLibm`) or has
an `elemUlps` entry (`Epsilon.opExtra` gives a function with neither no bound, ruling 409). -/
def EngineProfile.elemBounded (e : EngineProfile) : Bool :=
  e.sameLibm || FMath.all.all fun f => f == .sqrt || f == .exp || (e.elemUlps.lookup f.name).isSome

/-- Every elementary function has a bound on every engine (`EngineProfile.elemBounded`). -/
example : builtinEngines.all (·.elemBounded) := by decide +kernel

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
say more at than the model reads (`unmodelled`), and the tool table. -/
def tablesJson (es : List EngineProfile) : Json :=
  optionsJson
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
        ("executes", toJson e.executes), ("exact_runs", toJson e.exactRuns.isSome),
        ("own_verdict", toJson e.ownVerdict),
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
