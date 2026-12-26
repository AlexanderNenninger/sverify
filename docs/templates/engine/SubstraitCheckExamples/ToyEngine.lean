import SubstraitCheck
import Sverify.DuckDB.Boxes

/-!
# An engine that runs on another engine (the toysql example; a test)

`toysql` is the engine of the Toy SQL dialect in
`docs/build-an-engine-plugin.md`. It reads its own SQL and runs its plans on
DuckDB, so what it may return is what DuckDB may return: its `Engine` value is
DuckDB's under another name, with DuckDB's table, lowering and functions, and
its run is sound by DuckDB's theorem (ruling 447).

Which file a package copies:

- an engine of its own, with a profile, a lowering and the proof that its run
  is sound: `DummyEngine.lean`, which also checks what the registry and the
  checker report for an added engine;
- a dialect over an engine that already has a profile: this file.

Toy SQL's own difference from DuckDB's SQL (its `/`) is the front-end's, in
Python: the lift reads the text into a plan whose value is Toy SQL's, or refuses
it. The Lean side holds no rewrite and no shim for it. A shim compensates a
difference between an engine's value and the reference's choice; to read one, see `Rel.duckdb_shim_allowed`
(`engines/duckdb/Sverify/DuckDB/Lowering.lean`).

The table keeps every option DuckDB's keeps open. Narrowing one to the value
DuckDB's model picks would claim of the engine what no fact says (ruling 447).
-/

namespace Substrait.ToyEngine

open scoped Substrait.DuckDB

section
variable [Boxes.Ambient]

/-- toysql: DuckDB's engine under its own name and version. -/
def Engine.toy : Engine :=
  { Engine.duckdb {} rfl with
    name := "toysql",
    table := { Profile.duckdb.table {} with name := "toysql", version := "0.1.0" },
    within := (Engine.duckdb {} rfl).within }

/-- Its run is DuckDB's, sound where the lowered plan does not raise. -/
theorem Engine.toy_sound : Engine.toy.Sound Engine.toy.NoRaiseSide :=
  fun hl hs => Engine.duckdb_sound hl hs

end

/-- toysql's registry entry, with DuckDB's rows (`duckdbRows`). DuckDB's later versions are not
Toy SQL's, and no run of Toy SQL's own SQL was compared with DuckDB's profile, so its own verdict
stands for none. -/
def toysql : EngineEntry :=
  { (engine_entry% Engine.toy_sound).withRows duckdbRows with
    alsoProbed := [], ownVerdict := false }

#check_engine_profiles [toysql]

/-- Its manifest, as `substrait-check --manifest toysql` prints it: DuckDB's lowering under
toysql's name, table and soundness theorem (`Manifest.alias`, ruling 447). -/
def toysqlManifests (b : Manifest.Build) : List Manifest :=
  (builtinManifests b).filterMap fun m =>
    if m.header.engine == "duckdb" then m.alias b toysql (axioms_of% Engine.toy_sound) else none

#guard toysql.name == "toysql"
#guard toysql.rows.table.version :: toysql.alsoProbed == ["0.1.0"] && !toysql.ownVerdict

private def build : Manifest.Build := { model := none, toolchain := none, generatedProofs := false }

-- The manifest is toysql's, over DuckDB's lowering, and reads back as it was printed.
#guard (toysqlManifests build).map (·.header.engine) == ["toysql"]
#guard (toysqlManifests build).map (·.lowering) ==
  ((builtinManifests build).filter (·.header.engine == "duckdb")).map
    fun m => { m.lowering with decisions := [] }
#guard (toysqlManifests build).all (·.roundTrips)
-- An alias is of an engine whose table the entry's is: Spark's manifest gives none for toysql.
#guard ((builtinManifests build).filter (·.header.engine == "spark")).all
  (·.alias build toysql [] |>.isNone)

-- An entry that holds its own lowering prints what `builtinManifests` prints for it.
#guard (builtinEntries.filterMap fun e => do
    let (axioms, lift) ← builtinClaims.lookup e.name
    Manifest.ofLowered build e axioms lift) == builtinManifests build
#guard ((realizabilityJson (builtinEntries ++ [toysql])).getObjValD "toysql"
  |>.getObjValD "theorem") == "ToyEngine.Engine.toy_sound"
#guard ((realizabilityJson (builtinEntries ++ [toysql])).getObjValD "toysql"
  |>.getObjValD "side") == "Engine.NoRaiseSide"

end Substrait.ToyEngine
