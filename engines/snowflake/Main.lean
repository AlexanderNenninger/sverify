import Sverify.Snowflake.Entry

/-! `substrait-check-snowflake`: sverify's checker with Snowflake among its
engines (`Substrait.Checker.checkerMain`). -/

open scoped Substrait.DuckDB in
def main (args : List String) : IO UInt32 :=
  Substrait.Checker.checkerMain Substrait.snowflakeEntries args
