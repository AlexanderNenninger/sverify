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

/-- Snowflake's entry for the checker. `Rel.AllowedI` reads every relational choice of its
table: the list of unmodelled ones is empty. -/
def snowflake : EngineEntry :=
  (engine_entry% Engine.snowflake_sound).withRows Profile.snowflake.rows

#check_engine_profiles [snowflake]

-- No row is proved (ruling 554). A row is proved only where the lowering has an entry for
-- what the row is about, covered by `Engine.snowflake_sound`, and the SQL that runs is taken
-- from that entry. The package's writer takes none of its SQL from the lowering yet (#2979).
#guard Profile.snowflake.obs.all fun (_, _, r) => r.evidence matches .tested .. | .probed .. | .none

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

-- IEEE division against Snowflake's table, as `SubstraitLean/Engine.lean` checks the built-in
-- engines (ruling 517 G): no other value at the options the division asks at or at its
-- rounding, and a refusal at the zero divisor, where Snowflake raises.
#guard letI := Boxes.Ambient.none
  (["rounding", "on_division_by_zero", "on_domain_error", "nan_creation", "float_overflow"].filter
      (extraAtB Profile.snowflake.table (.bin .fdivIeee)),
    (ctorReads (.bin .fdivIeee)).filter Profile.snowflake.table.refuses |>.map (·.2.1)) ==
  ([], ["on_division_by_zero"])

-- The zeros are one key, so a key's read of `zero_sign` is within the reference. The read of a
-- function that tells the zeros apart is not: it has a basis only where no double occurs, so a
-- zero that a window's partition replaced by its equal reaches no verdict (ruling 577).
#guard letI := Boxes.Ambient.none
  let t := Profile.snowflake.table
  let within (g : String) := t.withinB Profile.reference.table (g, "zero_sign", [])
  let absorbers (noDouble : Bool) : Absorbers :=
    { issues := true, noDouble, nonEmpty := true, noList := true, nonzeroDiv := true }
  let basis (noDouble : Bool) := (absorbers noDouble).readBasis t "fp.atan2" "zero_sign"
  within "rel.keys" && !["cmp", "fp.arith", "fp.atan2", "fp.div"].any within &&
    basis true == some "no double" && (basis false).isNone

/-- The engines `substrait-check-snowflake` runs over. -/
def snowflakeEntries : List EngineEntry := builtinEntries ++ [snowflake]

#print axioms Engine.snowflake_sound

end Substrait
