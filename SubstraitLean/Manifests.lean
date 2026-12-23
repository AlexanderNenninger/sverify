import SubstraitLean.Engine
import Sverify.DuckDB.Lowering
import Sverify.Polars.Lowering
import Sverify.Spark.Lowering
import Sverify.Engines.Manifest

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
sverify gets the same text from its own copy of the same sources. Empty where git or a source is
missing. -/
elab "model_sources%" : term => do
  let mut mods : Array (String × String) := #[]
  for m in (← getEnv).header.moduleNames do
    unless m.getRoot == `Sverify || m.getRoot == `SubstraitLean do continue
    let some (_, file) ← moduleSource? m | return mkStrLit ""
    mods := mods.push (m.toString, file)
  let sorted := mods.qsort fun a b => a.1 < b.1
  let out ← try
      let out ← IO.Process.output { cmd := "git", args := #["hash-object", "--"] ++ sorted.map (·.2) }
      pure (if out.exitCode == 0 then out.stdout else "")
    catch _ => pure ""
  let blobs := ((out.splitOn "\n").filter (· ≠ "")).toArray
  if blobs.size ≠ sorted.size then return mkStrLit ""
  return mkStrLit (String.join ((sorted.zip blobs).toList.map fun ((m, _), b) => s!"{m} {b}\n"))

/-- The sources of sverify's model and of its engines, by module (`model_sources%`). -/
def modelSources : String := model_sources%

/-- Which model a manifest's claims were made against, for the sverify at `version`: the SHA-256 of
`modelSources`. None where the build could not list them. -/
def modelAt (version : String) : Option Manifest.Model :=
  if modelSources.isEmpty then none
  else some { hash := Digest.sha256 modelSources, sverify := version }

open Lean Elab Term Meta in
/-- `axioms_of% thm`: the names of the axioms the theorem `thm` rests on, sorted. `sorryAx` is among
them where a build left the generated proofs unchecked. -/
elab "axioms_of% " thm:ident : term => do
  let n ← realizeGlobalConstNoOverloadWithInfo thm
  let (axs, _) := axiomsAndSorries (← getEnv) [n] {} {} {}
  mkListLit (Lean.mkConst ``String)
    ((axs.toList.map (·.toString)).mergeSort.map mkStrLit)

/-- The manifests of `builtinEntries`, printed by the build `b`. -/
def builtinManifests (b : Manifest.Build) : List Manifest :=
  letI := Boxes.Ambient.none
  let lowered (e : EngineEntry) (l : Manifest.LoweringTable) (axioms : List String) :=
    Manifest.ofEntry b e l axioms
  match builtinEntries with
  | [duckdb, polars, spark] => [
      lowered duckdb (.of Lowering.duckdb duckdbOn.coverage Lowering.duckdbRenderings)
        (axioms_of% Engine.duckdb_sound),
      lowered polars (.of Lowering.polars polarsOn.coverage Lowering.polarsRenderings)
        (axioms_of% Engine.polars_sound),
      lowered spark (.of Lowering.spark sparkOn.coverage Lowering.sparkRenderings)
        (axioms_of% Engine.spark_sound)]
  | _ => []

/-- A build that knows nothing of itself, for the checks here. -/
private def noBuild : Manifest.Build :=
  { model := none, toolchain := none, generatedProofs := false }

-- One manifest for each engine. `builtinManifests` gives the entries their lowerings and axioms by
-- position, so the names are written out: a registry in another order fails here.
#guard (builtinManifests noBuild).map (·.header.engine) == ["duckdb", "polars", "spark"]
#guard builtinEntries.map (·.name) == ["duckdb", "polars", "spark"]

-- Printed and read back, each is itself, and gives the rows the reports read.
#guard (builtinManifests noBuild).all (·.roundTrips)
#guard ((builtinManifests noBuild).zip builtinEntries).all fun (m, e) => match m.toRows with
  | some r => r.table == e.rows.table && r.obs == e.rows.obs && r.reruns == e.rows.reruns &&
      r.shims == e.rows.shims && r.executes == e.rows.executes && r.missing == e.rows.missing &&
      r.alsoProbed == e.rows.alsoProbed && r.sameLibm == e.rows.sameLibm &&
      r.exactRuns == e.rows.exactRuns && r.elemUlps == e.rows.elemUlps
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

-- An engine without a profile has a header and a lowering, and gives no rows.
#guard (builtinManifests noBuild).all fun m =>
  let small := { m with table := none, rows := none, profile := none, theorems := none }
  small.roundTrips && small.toRows.isNone && (small.print.getObjVal? "table").toOption.isNone

-- A function in `missing` is not refused by the lowering: the two lists say different things, that
-- the engine has no function at all, and that no template gives the reference's value.
#guard (builtinManifests noBuild).all fun m =>
  let refused := (m.lowering.un.filterMap fun (f, x) =>
      match x with | .refused _ => Functions.rowOf (.un f) | _ => none) ++
    m.lowering.bin.filterMap fun (f, x) =>
      match x with | .refused _ => Functions.rowOf (.bin f) | _ => none
  match m.profile with
  | some p => refused.all fun r => !(p.missing.map (·.1)).contains r.name
  | none => false

end Substrait
