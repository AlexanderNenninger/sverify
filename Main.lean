import SubstraitCheck
import SubstraitLean.Version
import SubstraitModel
import Sverify.DuckDB.Boxes

/-! `substrait-check`, over this repository's engine profiles. The modes are
`SubstraitCheck.lean`'s. -/

/-- The blob ids of the sources this checker is built from (`checker_sources%`). -/
def sources : String := checker_sources%

-- The checker runs with DuckDB's black boxes, the only engine package that has any (#1189).
open scoped Substrait.DuckDB in
def main (args : List String) : IO UInt32 :=
  if args == ["--sources"] then do IO.print sources; return 0
  else Substrait.Checker.checkerMain Substrait.builtinEntries args
    { model := some (Substrait.modelAt Substrait.sverifyVersion), manifests := with_axioms% Substrait.builtinEntries Substrait.builtinLifts }
