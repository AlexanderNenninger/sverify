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
  { (engine_entry% Engine.snowflake_sound unmodelled [("rel.keys", "zero_sign")]) with
    executes := "batch",
    reruns := Profile.snowflake.reruns,
    shims := [("int_range_check", .expression), ("int_sum_exact", .expression),
      ("int_div_mod", .expression), ("int_avg_mod", .expression), ("float_to_int", .expression),
      ("Dialect.canon", .expression), ("null_order", .argument), ("sort on the keys", .sort)],
    -- Snowflake's doubles and their bounds, as its rows state them.
    alsoProbed := Profile.snowflake.rows.alsoProbed,
    sameLibm := Profile.snowflake.rows.sameLibm, recheckRoute := Profile.snowflake.rows.recheckRoute,
    elemUlps := Profile.snowflake.rows.elemUlps }

#check_engine_profiles [snowflake]

/-- The engines `substrait-check-snowflake` runs over. -/
def snowflakeEntries : List EngineEntry := builtinEntries ++ [snowflake]

#print axioms Engine.snowflake_sound

end Substrait
