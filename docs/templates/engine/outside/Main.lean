import DummyEngine
import SubstraitLean.Version
import SubstraitModel
import ToyEngine

/-! The outside package's checker (`lakefile.lean`): `substrait-check`'s modes
over the built-in engines, `dummy` and `toysql`. `--manifest ENGINE` prints an
engine's manifest, which a plugin's Python half ships and sverify's own checker
loads (`lake run manifest ENGINE`). `with_axioms%` adds the axioms that the engine's theorems rest on. -/

-- DuckDB's black boxes, as the template's module has them in scope.
open scoped Substrait.DuckDB in
def main (args : List String) : IO UInt32 :=
  Substrait.Checker.checkerMain
    (Substrait.DummyEngine.entries ++ [Substrait.ToyEngine.toysql]) args
    { model := some (Substrait.modelAt Substrait.sverifyVersion)
      manifests := with_axioms% fun b =>
        Substrait.DummyEngine.dummyManifests b ++ Substrait.ToyEngine.toysqlManifests b }
