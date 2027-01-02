import Lake
open Lake DSL

/-! Snowflake's Lean half: its choice table, its shims, `Profile.snowflake`
and its lowering (the generated entries and the lemmas they compute with), its
`Engine` value and its entry. Unlike the engines built into `substrait-check`,
it is a package of its own, as an engine from outside is
(`docs/templates/engine/outside/`): `substrait-check-snowflake`,
`checkerMain` over `builtinEntries ++ [snowflake]`, prints the manifest that the
wheel ships (`hatch_build.py`). It requires the root
package by path, so it builds against the commit it sits in. -/

/-- `lake -R -Kcheck_generated=true build` checks the proofs of the root
package's generated lowering and lift entries, which the checker carries; a
plain build takes them as proved. This package's own generated lowering
(`Sverify/Snowflake/LoweringOn/`) is checked either way. -/
def checkGenerated : Bool := get_config? check_generated == some "true"

package «sverify-snowflake»

require «substrait-lean» from "../.." with
  NameMap.empty.insert `check_generated (if checkGenerated then "true" else "false")

@[default_target]
lean_lib SverifySnowflake where
  roots := #[`Sverify.Snowflake]

/-- `#print axioms` of Snowflake's theorems, for CI; not a default target. -/
lean_lib SverifySnowflakeAxioms where
  roots := #[`Sverify.Snowflake.Axioms]

/-- The checker: `substrait-check` with Snowflake's entry added. -/
@[default_target]
lean_exe «substrait-check-snowflake» where
  root := `Main
