import SubstraitLean.Version
import SubstraitModel
import Sverify.Snowflake.Entry

/-! `substrait-check-snowflake`: sverify's checker with Snowflake among its
engines (`Substrait.Checker.checkerMain`). `--manifest snowflake` prints the manifest that `substrait-check`
loads in this checker's place (#4928). It states its model and prints sverify's own manifests as
`substrait-check` does, so that it loads those of other packages' engines too (#6844). -/

open scoped Substrait.DuckDB in
def main (args : List String) : IO UInt32 :=
  Substrait.Checker.checkerMain Substrait.snowflakeEntries args
    { model := some (Substrait.modelAt Substrait.sverifyVersion), manifests := with_axioms% Substrait.snowflakeEntries Substrait.builtinLifts }
