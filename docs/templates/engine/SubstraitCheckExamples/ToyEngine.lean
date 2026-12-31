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

/-- toysql: DuckDB's engine under its own name. Its versions are DuckDB's, which its facts were
probed at. -/
def Engine.toy : Engine :=
  { Engine.duckdb {} rfl with
    name := "toysql",
    table := { Profile.duckdb.table {} with name := "toysql" },
    within := (Engine.duckdb {} rfl).within }

/-- Its run is DuckDB's, sound where the lowered plan does not raise. -/
theorem Engine.toy_sound : Engine.toy.Sound Engine.toy.NoRaiseSide :=
  fun hl hs => Engine.duckdb_sound hl hs

end

/-- toysql's registry entry, with DuckDB's rows (`duckdbRows`), and lowered as DuckDB is. No run
of Toy SQL's own SQL was compared with DuckDB's profile, so its own verdict stands for none. -/
def toysql : EngineEntry :=
  EngineEntry.runsOn { (engine_entry% Engine.toy_sound).withRows duckdbRows with
    ownVerdict := false } duckdbEntry fun _ => rfl

#check_engine_profiles [toysql]

/-- What `substrait-check --manifest toysql` prints: DuckDB's lowering under toysql's name, table and
soundness theorem (ruling 447). -/
def toysqlManifests (b : Manifest.Build) : List Manifest := [Manifest.ofEntry b toysql]

#guard toysql.name == "toysql"
#guard toysql.rows.table.version == duckdbEntry.rows.table.version &&
  toysql.alsoProbed == duckdbEntry.alsoProbed && !toysql.ownVerdict

-- The manifest is toysql's, over DuckDB's lowering, and reads back as it was printed.
#guard (toysqlManifests .unknown).map (·.header.engine) == ["toysql"]
#guard (toysqlManifests .unknown).map (·.lowering) ==
  ((builtinManifests .unknown).filter (·.header.engine == "duckdb")).map (·.lowering)
#guard (toysqlManifests .unknown).all (·.roundTrips)
-- DuckDB's exact runs are covered by theorems about DuckDB, so toysql names none.
#guard duckdbEntry.exactRuns.isSome && toysql.exactRuns.isNone && toysql.exactKeys.isNone
#guard ((realizabilityJson (builtinEntries ++ [toysql])).getObjValD "toysql"
  |>.getObjValD "theorem") == "ToyEngine.Engine.toy_sound"
#guard ((realizabilityJson (builtinEntries ++ [toysql])).getObjValD "toysql"
  |>.getObjValD "side") == "Engine.NoRaiseSide"

end Substrait.ToyEngine
