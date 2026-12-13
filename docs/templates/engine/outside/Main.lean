import DummyEngine
import ToyEngine

/-! The outside package's checker (`lakefile.lean`): `substrait-check`'s modes
over the built-in engines, `dummy` and `toysql`. -/

-- DuckDB's black boxes, as the template's module has them in scope.
open scoped Substrait.DuckDB in
def main (args : List String) : IO UInt32 :=
  Substrait.Checker.checkerMain
    (Substrait.DummyEngine.entries ++ [Substrait.ToyEngine.toysql]) args
