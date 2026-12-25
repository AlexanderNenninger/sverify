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

`modelSources` says which sources of sverify a proof about an engine may rest on, and
`modelAt` is their hash beside sverify's version, the manifest's `header.model`.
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

/-- The sources of sverify's model and of its engines, by module (`model_sources%`). -/
def modelSources : String := model_sources%

/-- Which model a manifest's claims were made against, for the sverify at `version`: the SHA-256 of
`modelSources`. -/
def modelAt (version : String) : Manifest.Model :=
  { hash := Digest.sha256 modelSources, sverify := version }

open Lean Elab Term Meta in
/-- `axioms_of% thm`: the names of the axioms the theorem `thm` rests on, sorted. `sorryAx` is among
them where a build left the generated proofs unchecked. -/
elab "axioms_of% " thm:ident : term => do
  let n ← realizeGlobalConstNoOverloadWithInfo thm
  let (axs, _) := axiomsAndSorries (← getEnv) [n] {} {} {}
  mkListLit (Lean.mkConst ``String)
    ((axs.toList.map (·.toString)).mergeSort.map mkStrLit)

/-- What a manifest prints that a build reads off an engine's theorems: the axioms its soundness
rests on, and how its SQL is read. By the engine's name. -/
def builtinClaims : List (String × List String × Option Manifest.Lift) := [
  ("duckdb", axioms_of% Engine.duckdb_sound, some (Lift.manifest ``liftReference_refines_duckdb)),
  ("polars", axioms_of% Engine.polars_sound, none),
  ("spark", axioms_of% Engine.spark_sound,
    some (SparkLift.manifest ``liftSparkReference_refines_spark))]

/-- The manifests of `builtinEntries`, printed by the build `b`: of each entry that holds a
lowering and has its claims in `builtinClaims`. -/
def builtinManifests (b : Manifest.Build) : List Manifest :=
  letI := Boxes.Ambient.none
  builtinEntries.filterMap fun e => do
    let l ← e.lowered
    let (axioms, lift) ← builtinClaims.lookup e.name
    return Manifest.ofEntry b e (.of l.lowering l.families l.renderings e.missing l.decision)
      axioms lift

/-- A build that knows nothing of itself. -/
private def noBuild : Manifest.Build :=
  { model := none, toolchain := none, generatedProofs := false }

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

-- One manifest for each engine, found by its name: an entry without a lowering or without claims in
-- `builtinClaims` would have none.
#guard (builtinManifests noBuild).map (·.header.engine) == builtinEntries.map (·.name)
#guard builtinEntries.map (·.name) == ["duckdb", "polars", "spark"]

-- Printed and read back, each is itself, and gives the rows the reports read.
#guard (builtinManifests noBuild).all (·.roundTrips)
#guard ((builtinManifests noBuild).zip builtinEntries).all fun (m, e) => match m.toRows with
  | some r => r.table == e.rows.table && r.obs == e.rows.obs && r.reruns == e.rows.reruns &&
      r.shims == e.rows.shims && r.executes == e.rows.executes && r.missing == e.rows.missing &&
      r.alsoProbed == e.rows.alsoProbed && r.sameLibm == e.rows.sameLibm &&
      r.exactRuns == e.rows.exactRuns && r.ownVerdict == e.rows.ownVerdict && r.elemUlps == e.rows.elemUlps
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
    starts (why ({ m with rows := none }.print)) "rows: missing"

-- Polars selects a kind of exactness decision. A manifest that does is refused where it is no
-- engine's of the checker, where it selects two kinds or one unknown, and where its product is exact.
#guard (builtinManifests noBuild).map (·.lowering.decisions) ==
  [[], [⟨"decimal_avg_divided_first", "Lowering.polars_productWithin"⟩], []]
#guard
  let own := builtinManifests noBuild
  let why (m : Manifest) (own : List Manifest) : String :=
    match Manifest.read m.print.compress fun _ => own with | .ok _ => "" | .error e => e
  let has (s part : String) : Bool := (s.splitOn part).length > 1
  own.all fun m => match m.lowering.decisions with
    | [d] =>
      let asks (ds : List Manifest.Decision) : Manifest :=
        { m with lowering := { m.lowering with decisions := ds } }
      let exact : Manifest := { m with lowering := { m.lowering with
        bin := m.lowering.bin.map fun (f, x) => (f, if f == .dmul then .native true false else x) } }
      -- Another build's print of the same engine is read; another engine with its contents is not.
      why m own == "" && has (why m []) "issues/5482" &&
        why { m with header := { m.header with toolchain := some "x", generated_proofs := true } } own
          == "" &&
        has (why { m with header := { m.header with engine := "other" } } own) "issues/5482" &&
        has (why { m with header := { m.header with versions := ["0"] } } own) "issues/5482" &&
        has (why (asks [d, d]) own) "2 kinds" && has (why (asks [⟨"x", d.claim⟩]) own) "x: a kind" &&
        has (why exact own) "not what the kind needs"
    | _ => why m [] == ""

-- An engine without a profile has a header and a lowering, and gives no rows.
#guard (builtinManifests noBuild).all fun m =>
  let small := { m with table := none, rows := none, profile := none, lift := none, theorems := none }
  small.roundTrips && small.toRows.isNone && (small.print.getObjVal? "table").toOption.isNone

-- A function the engine does not have is refused in the lowering too, and a file that says otherwise
-- is refused.
#guard (builtinManifests noBuild).map (fun m => (m.profile.map (·.missing.length)).getD 0) == [0, 5, 0]
#guard (builtinManifests noBuild).all fun m => match m.profile with
  | some p => (m.lowering.missing? p.missing).isNone &&
      ["round", "substring"].all fun fn =>
        (m.lowering.missing? ((fn, []) :: p.missing)) == some fn
  | none => false

end Substrait
