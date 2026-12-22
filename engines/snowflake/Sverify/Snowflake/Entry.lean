import SubstraitCheck
import Sverify.Snowflake.Engine
import Sverify.Snowflake.Shims

/-!
# Snowflake's checker entry

The entry from `Engine.snowflake_sound` (`engine_entry%`), its rows checked by
`#check_engine_profiles`, and the engines `substrait-check-snowflake` runs
over: sverify's own and Snowflake (`Main.lean`).
-/

namespace Substrait

-- DuckDB's black boxes, as the built-in engines bring them (#1189).
open scoped Substrait.DuckDB

/-- Snowflake's entry for the checker. Its table says more than `Rel.AllowedI`
reads at one relational option (ruling 289 N2): `zero_sign` at grouping and
join keys, where it allows IEEE's two zeros, which Snowflake's keys may not
tell apart. It is pending a shim. -/
def snowflake : EngineEntry :=
  (engine_entry% Engine.snowflake_sound unmodelled [("rel.keys", "zero_sign")]).withRows
    Profile.snowflake.rows

#check_engine_profiles [snowflake]

-- IEEE division against Snowflake's table, as `SubstraitLean/Engine.lean` checks the built-in
-- engines (ruling 517 G): no other value at the options the division asks at or at its
-- rounding, and a refusal at the zero divisor, where Snowflake raises.
#guard letI := Boxes.Ambient.none
  (["rounding", "on_division_by_zero", "on_domain_error", "nan_creation", "float_overflow"].filter
      (extraAtB Profile.snowflake.table (.bin .fdivIeee)),
    (ctorReads (.bin .fdivIeee)).filter Profile.snowflake.table.refuses |>.map (·.2.1)) ==
  ([], ["on_division_by_zero"])

/-- The engines `substrait-check-snowflake` runs over. -/
def snowflakeEntries : List EngineEntry := builtinEntries ++ [snowflake]

#print axioms Engine.snowflake_sound

end Substrait
