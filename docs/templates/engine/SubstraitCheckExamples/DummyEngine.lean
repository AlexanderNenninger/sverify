import SubstraitCheck
import Sverify.DuckDB.Boxes

/-!
# An engine from outside, as a package adds one (the template; a test)

A package with an engine of its own requires this repository and copies this
file. It states its `Engine` value (profile, choices, observation rows,
translation, functions, and the proof that its table allows them) and proves
it sound (`Engine.Sound`), writes its registry entry from that theorem
(`engine_entry%`, `EngineEntry`), checks the entry's rows with
`#check_engine_profiles`, and builds a checker over `builtinEntries ++ [its
entry]`. `docs/templates/engine/outside/` is that package around this file
(its lakefile, and the checker's `main` in `Main.lean`), which the `Outside
engine` workflow builds outside this workspace.

An entry whose theorem does not state its engine's soundness does not
type-check. This module does that for `dummy`, Spark's engine under another
name, and checks what the checker then reports. It is built
with the library (`lean_lib SubstraitCheckExamples`), not into
`substrait-check`.
-/

namespace Substrait.DummyEngine

-- The black-box catalogue in scope: DuckDB's, as the built-in engines bring
-- it. An engine with black boxes of its own declares them as a `scoped
-- instance` and joins them to DuckDB's with `Boxes.combine` (#1189).
open scoped Substrait.DuckDB

section
variable [Boxes.Ambient]

/-- The engine: Spark's, under another name. Its version is a placeholder, since no run
reads it. A real engine states the versions its facts were probed at, its own profile,
table, rows, translation and functions. -/
def Engine.dummy : Engine :=
  { Engine.spark with
    name := "dummy", table := { Profile.spark.table with name := "dummy", version := "0.1.0" },
    within := Engine.spark.within }

/-- Its run is sound under Spark's side condition, as Spark's is. -/
theorem Engine.dummy_sound : Engine.dummy.Sound Engine.SparkSide := Engine.spark_sound

set_option warn.sorry false in
/-- The same claim left to `sorry`, which `#check_engine_profiles` refuses below. -/
theorem Engine.dummy_sorry : Engine.dummy.Sound Engine.SparkSide := sorry

end

/-- Its registry entry. It is lowered as Spark is (`EngineEntry.runsOn`), since its `lower` is Spark's. An
engine with a lowering of its own states it in `lowered`, with the proof in `lowers`. -/
def dummy : EngineEntry :=
  EngineEntry.runsOn { (engine_entry% Engine.dummy_sound) with
    executes := "batch",
    shims := Profile.spark.shimCosts,
    -- What the engine runs and assumes, which sverify reads from here alone.
    context := sparkRows.context, functions := sparkRows.functions, settings := sparkRows.settings,
    -- Spark's doubles: Java's functions, not the reference's `libm` (`sparkRows`).
    sameLibm := [], exactRuns := none, ownVerdict := false, elemUlps := sparkRows.elemUlps }
    sparkEntry fun _ => rfl

#check_engine_profiles [dummy]

/-- What `substrait-check --manifest dummy` prints. It states the lowering that `dummy`'s entry proves to be
its engine's. -/
def dummyManifests (b : Manifest.Build) : List Manifest := [Manifest.ofEntry b dummy]

-- The manifest is dummy's, over Spark's lowering, and reads back as it was printed.
#guard (dummyManifests .unknown).map (·.header.engine) == ["dummy"]
#guard (dummyManifests .unknown).all fun m => m.lowering.isSome && m.roundTrips

-- DuckDB's lowering is not dummy's: no proof says that the two lower alike.
#guard_msgs (drop info) in
#check_failure (dummy.runsOn duckdbEntry fun _ => rfl : EngineEntry)

-- An entry whose theorem does not state its engine's soundness does not
-- elaborate: here Spark's table within the core's. Nor does one whose side
-- condition is no named predicate.
#guard_msgs (drop info) in
#check_failure (engine_entry% Profile.spark_le_core)

-- A soundness theorem that rests on a `sorry` of the package's own fails the
-- build (ruling 494, R5). A plain build leaves substrait-lean's generated
-- entries to `sorry`, which passes: a released checker builds with
-- `check_generated`.
/-- error: dummy: Substrait.DummyEngine.Engine.dummy_sorry rests on `sorry` in Substrait.DummyEngine.Engine.dummy_sorry, outside the generated proofs this build left unchecked -/
#guard_msgs in
#check_engine_profiles [{ dummy with soundName := ``Engine.dummy_sorry }]

-- A `sorry` is let through only from a generated module recorded unchecked, so
-- such a module exists exactly when the build reports itself unchecked
-- (ruling 494, Amendment C2): in a plain build and with `check_generated`.
#guard_msgs in
run_cmd do
  unless (uncheckedModules (← Lean.getEnv)).isEmpty == generated_checked% do
    throwError "a generated module's record disagrees with generated_checked%"

-- A shim without a cost fails the build.
/-- error: dummy: rows: a shim or row without evidence or cost -/
#guard_msgs in
#check_engine_profiles [{ dummy with shims := [] }]

-- A rerun claim of the reruns table fails the build when it cites a theorem that sverify doesn't list
-- for its option: a missing one, a definition, or a theorem about something else (#4277, #6862). An
-- engine's own theorem is none of them. A tested one owes no issue of sverify's tracker (ruling 586).
/-- error: dummy: profile.reruns[0]: date_range of time.arith: NoSuchTheorem: no theorem that sverify lists for this option; count it as tested -/
#guard_msgs in
#check_engine_profiles [{ dummy with
  reruns := [(some "time.arith", "date_range", .upTo Obs.exact, .proved "NoSuchTheorem" [])] }]
/-- error: dummy: profile.reruns[0]: date_range of time.arith: DummyEngine.Engine.dummy: no theorem that sverify lists for this option; count it as tested -/
#guard_msgs in
#check_engine_profiles [{ dummy with
  reruns := [(some "time.arith", "date_range", .upTo Obs.exact, .proved "DummyEngine.Engine.dummy" [])] }]
/-- error: dummy: profile.reruns[0]: date_range of time.arith: Shim.sum_empty_null: no theorem that sverify lists for this option; count it as tested -/
#guard_msgs in
#check_engine_profiles [{ dummy with
  reruns := [(some "time.arith", "date_range", .upTo Obs.exact, .proved "Shim.sum_empty_null" [])] }]
#check_engine_profiles [{ dummy with
  reruns := [(some "time.arith", "date_range", .upTo Obs.exact, .tested ["fact-1"] none)] }]

def entries : List EngineEntry := builtinEntries ++ [dummy]
def engines : List EngineProfile := entries.map (·.rows)

open Lean (Json) in
def has (j : Json) (path : List String) : Bool :=
  (path.foldlM (fun (j : Json) k => (j.getObjVal? k).toOption) j).isSome

-- The checker's tables list it beside the built-in engines.
#guard has (tablesJson engines) ["profiles", "dummy"]
#guard has (tablesJson engines) ["choices", "dummy"]
#guard !has (tablesJson builtinEngines) ["profiles", "dummy"]
#guard ((realizabilityJson entries).getObjValD "dummy" |>.getObjValD "theorem") ==
  "DummyEngine.Engine.dummy_sound"
#guard ((realizabilityJson entries).getObjValD "dummy" |>.getObjValD "side") ==
  "Engine.SparkSide"
-- A request under its name gets the reference's report, with its verdict under `dummy`'s
-- own profile as `meaning`.
#guard (Checker.underProfile engines (Lean.Json.mkObj [("profile", "dummy")]) (Lean.Json.mkObj [])
  true (fun e _ => Lean.Json.str e.name) |>.toOption.map (·.1.getObjValD "meaning")) ==
  some (Lean.Json.str "dummy")
#guard (Checker.underProfile builtinEngines (Lean.Json.mkObj [("profile", "dummy")])
  (Lean.Json.mkObj []) true |>.toOption.map (·.1.getObjValD "profile")) == some "reference"
-- The derived engine-wide facts take it in.
-- `dummy` takes Spark's rows, so a theorem bounds its statistics too.
#guard Epsilon.statsProvedOn "agg.var" engines == ["duckdb", "polars", "spark", "dummy"]
#guard Epsilon.statsProvedOn "agg.stat" engines == ["duckdb", "polars", "spark", "dummy"]

end Substrait.DummyEngine
