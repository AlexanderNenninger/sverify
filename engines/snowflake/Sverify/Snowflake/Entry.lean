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

-- The near gate at Snowflake's own table (`Rel.nearAt`, ruling 494 R3), over the plans
-- `SubstraitLean/RunPlan.lean` checks the built-in engines on. A `GROUP BY` on an integer key
-- and an integer comparison transfer. An integer `MAX` does not, since the table leaves
-- `list_null_order` loose, nor does an integer `AVG`, whose `avg_int_result` it leaves open.
#guard
  let near (r : Rel) := r.nearAt Profile.snowflake.table
  near (.aggregate (.read "t") [.field 0] [{ fn := .count, arg := .field 0 }]) &&
    near (.filter (.read "t") (.bin .lt (.field 0) (.lit (.int 1)))) &&
    !near (.aggregate (.read "t") [] [{ fn := .max, arg := .field 0 }]) &&
    !near (.aggregate (.read "t") [] [{ fn := .iavg, arg := .field 0 }])

/-- The engines `substrait-check-snowflake` runs over. -/
def snowflakeEntries : List EngineEntry := builtinEntries ++ [snowflake]

#print axioms Engine.snowflake_sound

end Substrait
