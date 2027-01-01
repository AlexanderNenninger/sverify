import SubstraitLean.Engine
import Sverify.DuckDB.Lowering
import Sverify.Polars.Lowering
import Sverify.Spark.Lowering
import Sverify.Engines.Manifest
import Sverify.DuckDB.Lift
import Sverify.DuckDB.LiftRefines
import Sverify.Spark.Lift
import Sverify.Spark.LiftRefines

/-!
# The built-in engines' manifests (#5010)

`builtinManifests` states each engine of `builtinEntries` as its manifest
(`engines/Sverify/Engines/Manifest.lean`), which `substrait-check --manifest ENGINE` prints. The
checks below print each one, read it back and compare: the value, and the rows the checker reads
from it.

`model_sources%` lists the sources of sverify that a proof about an engine may rest on;
`SubstraitModel.lean` hashes them for a manifest's `header.model`.
-/

namespace Substrait

open Lean (Json toJson)

deriving instance BEq for ProfileTable

open Lean in
/-- The package directory and the source file of an imported module that Lake built, or none for
one of the toolchain. `findOLean` takes the first package that has the module's root name, and the
packages of this repository share the root `Sverify`, so it is asked of every package in turn. -/
def moduleSource? (m : Name) : IO (Option (String × String)) := do
  let some dir ← (← searchPathRef.get).findM? fun p => (modToFilePath p m "olean").pathExists
    | return none
  -- `<package>/.lake/build/lib/lean/<A/B/C>.olean`
  match (modToFilePath dir m "lean").toString.splitOn "/.lake/build/lib/lean/" with
  | [pkg, file] => return some (pkg, s!"{pkg}/{file}")
  | _ => return none

open Lean Elab Term in
/-- The modules of this repository that the file imports, each with the git blob id of its source,
one `<module> <blob>` line each, sorted. It names modules and no paths, so a package that builds on
sverify gets the same text from its own copy of the same sources. The build fails where git or a
source is missing: a checker without a model refuses every manifest, its own too (#5563). -/
elab "model_sources%" : term => do
  let mut mods : Array (String × String) := #[]
  for m in (← getEnv).header.moduleNames do
    unless m.getRoot == `Sverify || m.getRoot == `SubstraitLean do continue
    let some (_, file) ← moduleSource? m
      | throwError "the hash of sverify's model needs the source of {m}, which the build did not find"
    mods := mods.push (m.toString, file)
  let sorted := mods.qsort fun a b => a.1 < b.1
  -- Only the files' bytes count, so git looks for no repository: the wheel is built in uv's cache,
  -- where an empty file `.git` stops git that looks for one.
  let out ← try IO.Process.output {
      cmd := "git", args := #["hash-object", "--no-filters", "--"] ++ sorted.map (·.2)
      env := #[("GIT_DIR", some "/dev/null")] }
    catch e => throwError "the hash of sverify's model needs `git`, which did not start: {e.toMessageData}"
  let blobs := ((out.stdout.splitOn "\n").filter (· ≠ "")).toArray
  if out.exitCode ≠ 0 || blobs.size ≠ sorted.size then
    throwError "the hash of sverify's model needs `git hash-object`, which failed: {out.stderr}"
  return mkStrLit (String.join ((sorted.zip blobs).toList.map fun ((m, _), b) => s!"{m} {b}\n"))

/-- The theorems each of `ms` names, by its engine. -/
def Manifest.citesOf (ms : List Manifest) : List (String × List String) :=
  ms.map fun m => (m.header.engine, (m.cites.map (·.2)).eraseDups)

open Lean Elab Term Meta in
unsafe def evalCitesUnsafe (e : Lean.Expr) : TermElabM (List (String × List String)) := do
  let type ← inferType e
  evalExpr (List (String × List String)) type e

open Lean Elab Term Meta in
@[implemented_by evalCitesUnsafe]
opaque evalCites (e : Lean.Expr) : TermElabM (List (String × List String))

open Lean Elab Term Meta in
/-- How the SQL of an engine is read, by the engine's name, for those with a dialect. -/
def builtinLifts : List (String × Manifest.Lift) := [
  ("duckdb", Lift.manifest ``liftReference_refines_duckdb),
  ("spark", SparkLift.manifest ``liftSparkReference_refines_spark)]

/-- The manifests of `es`, printed by the build `b`, each with how `lifts` reads the engine's SQL. They
state no axioms (`with_axioms%`). -/
def Manifest.ofEntries (es : List EngineEntry) (lifts : List (String × Manifest.Lift) := [])
    (b : Manifest.Build) : List Manifest :=
  es.map fun e => Manifest.ofEntry b e (lifts.lookup e.name)

open Lean Elab Term Meta in
/-- `with_axioms% es lifts`: the manifests of the entries `es` for a build (`Manifest.ofEntries`), each with
the axioms that the theorems it names rest on, sorted (`Manifest.Header.axioms`). `lifts` may be left out.
It stands in a file that imports every one of those theorems. It fails on a name that is none, on a
theorem that doesn't state its field's claim of the entry (`EngineEntry.checkClaims`), and where a proof
that an entry holds rests on an axiom that no manifest lists. `sorryAx` is among the axioms where a build
left the generated proofs unchecked. A theorem of `float-bounds` rests on `floatBoundsAxioms`. -/
elab "with_axioms% " es:term:max lifts:(term:max)? : term => do
  let es ← elabTermEnsuringType es (mkApp (mkConst ``List [.zero]) (mkConst ``EngineEntry))
  let lifts ← elabTermEnsuringType (← match lifts with | some l => pure l | none => `([]))
    (← inferType (mkConst ``builtinLifts))
  synthesizeSyntheticMVarsNoPostponing
  let es ← instantiateMVars es
  let f := mkApp2 (mkConst ``Manifest.ofEntries) es (← instantiateMVars lifts)
  -- What follows grows with the engines and the library, so it isn't counted against the declaration
  -- that this stands in.
  let spent ← IO.getNumHeartbeats
  for (e, i) in (← evalEngines es).zipIdx do e.checkClaims es i
  let cited ← evalCites (mkApp (mkConst ``Manifest.citesOf) (.app f (mkConst ``Manifest.Build.unknown)))
  let env ← getEnv
  let axioms ← cited.mapM fun (engine, thms) => do
    let (far, near) := thms.partition floatBoundsTheorems.contains
    let names ← near.mapM fun thm => do
      let some n := [`Substrait ++ thm.toName, thm.toName].find? fun n =>
          (env.find? n).any (· matches .thmInfo _ | .defnInfo _)
        | throwError "with_axioms%: {engine}: {thm}: no theorem that this file imports"
      return n
    let (axs, _) := axiomsAndSorries env names {} {} {}
    return (engine, (axs.toList.map (·.toString) ++ if far.isEmpty then [] else floatBoundsAxioms).eraseDups.mergeSort)
  let (held, _) := axiomsAndSorries env es.getUsedConstants.toList {} {} {}
  for a in held.toList do
    unless trustedAxioms.contains a || axioms.any (·.2.contains a.toString) do
      throwError "with_axioms%: a proof the entries hold rests on {a}, which no manifest lists"
  IO.setNumHeartbeats spent
  mkAppM ``Manifest.addAxioms #[toExpr axioms, f]

/-- The manifests of `builtinEntries`, printed by the build `b`. They state no axioms (`with_axioms%`). -/
def builtinManifests (b : Manifest.Build) : List Manifest :=
  Manifest.ofEntries builtinEntries builtinLifts b

private def noBuild : Manifest.Build := .unknown

/-- How the SQL of each engine in `ms` is read, by the engine's name. -/
def Manifest.lifts (ms : List Manifest) : List (String × Manifest.Lift) :=
  ms.filterMap fun m => m.lift.map (m.header.engine, ·)

/-- `substrait-check --lift-table`, from the manifests of `builtinManifests` and those of `loaded`. -/
def liftTable (loaded : List Manifest := []) : Lean.Json :=
  liftTableJson (Manifest.lifts (builtinManifests noBuild ++ loaded))

/-- `l` with no proof named for a scalar row of its own meaning, for the check here. -/
private def withoutProofs (l : Manifest.Lift) : Manifest.Lift :=
  let bare (r : Manifest.LiftRow) : Manifest.LiftRow := { r with «proved» := none }
  { l with own := { l.own with scalars := l.own.scalars.map bare } }

-- DuckDB and Spark have a SQL dialect. Each row of theirs is proved or refused, one of Spark's
-- refused; DuckDB's own verdict stands for its run, and a file that says so over a row without a
-- proof is refused.
#guard (Manifest.lifts (builtinManifests noBuild)).map (fun (e, l) => (e, l.ownVerdict,
    [l.own, l.portable].map fun t => (t.scalars.length, t.aggregates.length, t.unproved.length))) ==
  [("duckdb", true, [(29, 3, 0), (29, 3, 0)]), ("spark", false, [(21, 3, 0), (21, 3, 0)])]
#guard (builtinManifests noBuild).all fun m => match m.lift with
  | none => m.header.engine == "polars"
  | some l =>
    match Manifest.read { m with lift := some (withoutProofs l) }.print.compress with
    | .ok _ => !l.ownVerdict
    | .error e => l.ownVerdict && e.startsWith "lift.ownVerdict"

-- One manifest for each engine, found by its name, each with its lowering.
#guard (builtinManifests noBuild).all (·.lowering.isSome)
#guard (builtinManifests noBuild).map (·.header.engine) == builtinEntries.map (·.name)
#guard builtinEntries.map (·.name) == ["duckdb", "polars", "spark"]

-- Printed and read back, each is itself, and gives the rows the reports read.
#guard (builtinManifests noBuild).all (·.roundTrips)
#guard ((builtinManifests noBuild).zip builtinEntries).all fun (m, e) => match m.toRows with
  | some r => r.table == e.rows.table && r.obs == e.rows.obs && r.reruns == e.rows.reruns &&
      r.shims == e.rows.shims && r.executes == e.rows.executes && r.missing == e.rows.missing &&
      r.alsoProbed == e.rows.alsoProbed && r.sameLibm == e.rows.sameLibm &&
      r.context == e.rows.context && r.functions == e.rows.functions && r.settings == e.rows.settings &&
      r.versionRange == e.rows.versionRange &&
      r.exactRuns == e.rows.exactRuns && r.exactKeys == e.rows.exactKeys && r.ownVerdict == e.rows.ownVerdict && r.elemUlps == e.rows.elemUlps
  | none => false

-- What a manifest that isn't whole or was changed is refused with.
#guard
  let why (j : Json) : String := match Manifest.read j.compress with
    | .ok _ => "" | .error e => e
  let starts (s p : String) : Bool := s.startsWith p
  (builtinManifests noBuild).all fun m =>
    let j := m.print
    let header := (j.getObjVal? "header").toOption.getD .null
    let profile := (j.getObjVal? "profile").toOption.getD .null
    starts (why (j.setObjVal! "header" (header.setObjVal! "schema" (toJson 99)))) "header.schema: 99" &&
    starts (why (j.setObjVal! "header" (header.setObjVal! "engine" "other"))) "header.seal" &&
    starts (why (j.setObjVal! "profile" (profile.setObjVal! "more" "x"))) "profile.more" &&
    starts (why (j.setObjVal! "more" "x")) "more" &&
    starts (why ({ m with rows := none }.print)) "rows: missing" &&
    starts (why ({ m with settings := none }.print)) "settings: missing"

-- What a lowering refuses and the engine's functions don't: Polars runs `%` of doubles in another way.
#guard (builtinManifests noBuild).map (·.unrefused) ==
  [[], ["sverify_fmod"], ["sverify_split_first"]]

-- What a manifest says of its functions, settings, versions and asks is refused where it doesn't fit.
#guard
  let whyNot (m : Manifest) (own : List Manifest) : String :=
    match Manifest.read m.print.compress fun _ => own with | .ok _ => "" | .error e => e
  (builtinManifests noBuild).all fun m =>
    let asks (fn option behaviour : String) : Manifest :=
      { m with lowering := m.lowering.map ({ · with asks := [{ fn, option, behaviour }] }) }
    let functions (f : EngineFunctions → EngineFunctions) : Manifest :=
      { m with functions := f m.functions }
    let silent : Manifest := { m with lowering := m.lowering.map fun l =>
      { l with un := l.un.map fun (f, _) => (f, .refused "") } }
    let wrong (m' : Manifest) (key : String) : Bool := (whyNot m' [m, m']).startsWith key
    wrong (asks "noSuch" "rounding" "TIE_TO_EVEN") "lowering.asks[0]: noSuch: a function" &&
      wrong (asks "Substrait.UnFn.fround" "no_such" "TIE_TO_EVEN") "lowering.asks[0]: no_such: an option" &&
      wrong (asks "Substrait.UnFn.fround" "overflow" "ERROR")
        "lowering.asks[0]: Substrait.UnFn.fround does not read" &&
      wrong (asks "Substrait.UnFn.fround" "rounding" "UP") "lowering.asks[0]: UP: a behaviour" &&
      wrong silent "lowering.un[0]: " &&
      wrong (functions ({ · with extra := ["md5", "md5"] })) "functions.extra: md5: stated twice" &&
      wrong (functions ({ · with extra := ["md5"], refused := [{ name := "md5", reason := "why" }] }))
        "functions.refused: md5: a function the engine runs" &&
      wrong (functions fun _ => { refused := [{ name := "md5", reason := "" }] })
        "functions.refused: md5: no reason" &&
      wrong (functions fun _ => { refused := [{ name := "md5", reason := "why", ids := some [] }] })
        "functions.refused: md5: ids names no fact" &&
      whyNot { m with black_boxes := some { scalars := [], aggregates := [] } }
        [{ m with black_boxes := some { scalars := [], aggregates := [] } }] == "" &&
      wrong { m with profile := m.profile.map ({ · with sameLibm := some [] }) } "profile.sameLibm"

private def aScalar : Manifest.BlackBoxScalar :=
  { name := "mydb_soundex", sql := "SOUNDEX({0})", args := ["str"], result := "str", strict := true
    raises := "never", laws := [.arr #["non_null"]], sample := "A100", evidence := .tested ["a-fact"] none }
private def anAggregate : Manifest.BlackBoxAggregate :=
  { name := "mydb_hll", sql := "HLL({0})", arg := "any", result := "int", raises := "never", empty := 0
    laws := [.arr #["at_least", 0]], sample := 1, evidence := .probed ["a-fact"] none }

-- The functions of an engine's own are read as the rows of a catalogue, and each part of a row that says
-- nothing the checker can use is refused by its function and key (ruling 682).
#guard match ({ scalars := [aScalar], aggregates := [anAggregate] } : Manifest.BlackBoxes).read "mydb" with
  | .ok B => B.check && B.names == ["mydb_soundex", "mydb_hll"] &&
      B.scalars.map (fun f => (f.args, f.result, f.strict, f.raises, f.laws, f.sample)) ==
        [([.str], .str, true, .never, [.nonNull], .str "A100")] &&
      B.aggregates.map (fun f => (f.arg, f.result, f.raises, f.laws, f.empty, f.sample)) ==
        [(.any, .int, .never, [.atLeast 0], .int 0, .int 1)]
  | .error _ => false
#guard
  let why (ss : List Manifest.BlackBoxScalar) (as : List Manifest.BlackBoxAggregate := []) : String :=
    match ({ scalars := ss, aggregates := as } : Manifest.BlackBoxes).read "mydb" with
    | .ok _ => ""
    | .error e => e
  let s := aScalar
  let scalar (s : Manifest.BlackBoxScalar) (key : String) : Bool :=
    (why [s]).startsWith s!"black_boxes: {s.name}: {key}"
  let aggregate (a : Manifest.BlackBoxAggregate) (key : String) : Bool :=
    (why [] [a]).startsWith s!"black_boxes: {a.name}: {key}"
  ["soundex", "mydb", "mydb_", "mydb2_soundex", "mydb_Soundex", "mydb_a:str"].all
      (fun n => scalar { s with name := n } "name: a function of mydb's own") &&
    scalar { s with sql := "SOUNDEX(x)" } "sql: has no {0}" &&
    scalar { s with sql := "SOUNDEX({0}, {1})" } "sql: has {1}" &&
    why [{ s with sql := "" }] == "" &&
    scalar { s with args := [], sql := "" } "args: 0 of them" &&
    scalar { s with args := ["str", "str", "str"], sql := "" } "args: 3 of them" &&
    scalar { s with args := ["varchar"] } "args: varchar: a type" &&
    scalar { s with result := "varchar" } "result: varchar: a type" &&
    scalar { s with result := "any" } "result: any: stands for several" &&
    scalar { s with raises := "maybe" } "raises: maybe" &&
    scalar { s with laws := [.arr #["unique"]] } "laws: [\"unique\"]: a law" &&
    scalar { s with laws := [.arr #["at_least", 0]] } "laws: [\"at_least\",0]: a bound, and the result" &&
    scalar { s with result := "int", laws := [.arr #["at_most", "x"]] } "laws: [\"at_most\",\"x\"]: the bound" &&
    scalar { s with sample := 1 } "sample: 1: no value" &&
    scalar { s with sample := .null } "sample: null: no value of type str that keeps" &&
    why [{ s with sample := .null, laws := [] }] == "" &&
    scalar { s with evidence := .none } "evidence: names nothing" &&
    scalar { s with evidence := .tested [] (some 1) } "evidence: names nothing" &&
    scalar { s with evidence := .tested [""] none } "evidence: names nothing" &&
    scalar { s with evidence := .proved "Rel.mydb_sound" ["a-fact"] } "evidence: Rel.mydb_sound: no theorem" &&
    aggregate { anAggregate with empty := "x" } "empty: \"x\": no value" &&
    aggregate { anAggregate with sample := Lean.toJson (-1 : Int) } "sample: -1: no value" &&
    aggregate { anAggregate with arg := "varchar" } "arg: varchar: a type" &&
    why [s, s] == "black_boxes: mydb_soundex: stated twice" &&
    why [s] [{ anAggregate with name := s.name }] == "black_boxes: mydb_soundex: stated twice"

-- A bound on a double is the number it looks like, and not a double's code.
#guard
  let row (k : Json) : Manifest.BlackBoxScalar :=
    { aScalar with result := "double", sample := "1/2", laws := [.arr #["at_least", 0], .arr #["at_most", k]] }
  let read (k : Json) := ({ scalars := [row k], aggregates := [] } : Manifest.BlackBoxes).read "mydb"
  (match read 1 with
    | .ok B => B.check && B.scalars.map (fun f => (f.laws, f.sample)) ==
        [([.atLeast 0, .atMost (FloatCode.ofInt 1)], .float (FloatCode.ofFloat 0.5))]
    | .error _ => false) &&
  (read "1/3" matches .error _) && (read "x" matches .error _)

-- A list, a date, a timestamp and a double.
#guard
  let value (t : BlackBox.Ty) (j : Json) : Option Value := (Manifest.boxValue "sample" t j).toOption
  value .ints (.arr #[1, .null]) == some (.list [.int 1, .null]) && value .date 3 == some (.date 3) &&
    value .timestamp 3 == some (.ts 3) && value .double 1 == some (.float (FloatCode.ofInt 1)) &&
    value .doubles (.arr #["1/2", .null]) == some (.list [.float (FloatCode.ofFloat 0.5), .null]) &&
    value .strs (.arr #["a", 1]) == none && value .bool 1 == none && value .atom 1 == none

-- Each function a lowering refuses has a reason, and a verdict that stands for the engine's own run is
-- an engine of sverify's own.
#guard (builtinManifests noBuild).all (·.lowering.all (·.unexplained?.isNone))
#guard (builtinManifests noBuild).all fun m =>
  match Manifest.read m.print.compress fun _ => [] with
  | .ok _ => !m.lift.any (·.ownVerdict)
  | .error e => m.lift.any (·.ownVerdict) && e.startsWith "lift.ownVerdict: true"

-- Another build's print of one of sverify's engines is that engine's. Another engine or another version
-- with its contents is not, and gets no verdict of its own.
#guard
  let own := builtinManifests noBuild
  own.all fun m => m.isOwn (fun _ => own) &&
    { m with header := { m.header with toolchain := some "x", generated_proofs := true } }.isOwn (fun _ => own) &&
    !{ m with header := { m.header with engine := "other" } }.isOwn (fun _ => own) &&
    !{ m with header := { m.header with versions := ["0"] } }.isOwn (fun _ => own)

-- Polars selects a kind of exactness decision, and an engine from outside may (ruling 585). A manifest that
-- selects two kinds, one unknown, one whose needs its entries don't meet, or one whose functions the
-- engine doesn't list is refused.
#guard (builtinManifests noBuild).map (·.decisions) ==
  [[], [⟨"decimal_avg_divided_first", "Lowering.polars_productWithin"⟩], []]
#guard
  let own := builtinManifests noBuild
  let why (m : Manifest) : String :=
    match Manifest.read m.print.compress fun _ => own with | .ok _ => "" | .error e => e
  let has (s part : String) : Bool := (s.splitOn part).length > 1
  own.all fun m => match m.decisions with
    | [d] =>
      let asks (ds : List Manifest.Decision) : Manifest :=
        { m with lowering := m.lowering.map ({ · with decisions := ds }) }
      let exact : Manifest := { m with lowering := m.lowering.map fun l =>
        { l with bin := l.bin.map fun (f, x) => (f, if f == .dmul then .native true false else x) } }
      why m == "" && why { m with header := { m.header with engine := "other" } } == "" &&
        has (why (asks [d, d])) "2 kinds" && has (why (asks [⟨"x", d.claim⟩])) "x: a kind" &&
        has (why exact) "not what the kind needs" &&
        has (why { m with functions := {} }) "sverify_decimal_avg, which functions.extra does not list"
    | _ => why m == ""

-- An engine without a profile has a header and a lowering, and gives no rows.
#guard (builtinManifests noBuild).all fun m =>
  let small := { m with table := none, rows := none, profile := none, settings := none, lift := none, theorems := none }
  small.roundTrips && small.toRows.isNone && (small.print.getObjVal? "table").toOption.isNone

-- An engine whose build has no proof of how it lowers states none, and one with neither a table nor a
-- lowering is refused.
#guard builtinEntries.all fun e =>
  let m := Manifest.ofEntry noBuild { e with lowered := none, lowers := trivial, guardFree := none, marks := none }
  m.lowering.isNone && m.roundTrips && m.toRows.isSome &&
    match Manifest.read { m with table := none, rows := none, profile := none, settings := none, theorems := none }.print.compress with
    | .ok _ => false
    | .error e => e.startsWith "lowering: missing"

-- A guard-free theorem speaks of the engine's lowering, so a manifest that names one states it.
#guard (builtinManifests noBuild).all fun m =>
  match Manifest.read { m with lowering := none, lift := none }.print.compress with
  | .ok _ => (m.theorems.bind (·.guardFree)).isNone
  | .error e => e.startsWith "theorems.guardFree: " && (m.theorems.bind (·.guardFree)).isSome

-- A function the engine does not have is refused in the lowering too, and a file that says otherwise
-- is refused.
#guard (builtinManifests noBuild).map (fun m => (m.profile.map (·.missing.length)).getD 0) == [0, 5, 0]
#guard (builtinManifests noBuild).all fun m => match m.profile with
  | some p => m.lowering.any fun l => (l.missing? p.missing).isNone &&
      ["round", "substring"].all fun fn => l.missing? ((fn, []) :: p.missing) == some fn
  | none => false

end Substrait
