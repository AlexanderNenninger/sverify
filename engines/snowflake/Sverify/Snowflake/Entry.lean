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

/-- How Snowflake's plans are lowered. -/
def snowflakeLowered : LoweredEntry where
  profile := Profile.snowflake
  lowering := Lowering.snowflake
  families := Lowering.snowflakeFamilies
  familiesOf := Lowering.snowflake_families
  refusals := Lowering.snowflakeRefusals

theorem Engine.snowflake_lowers [Boxes.Ambient] :
    Engine.snowflake.LowersAs (some snowflakeLowered) :=
  fun _ => rfl

/-- Snowflake's entry for the checker. Its table says more than `Rel.AllowedI`
reads at one relational option (ruling 289 N2): `zero_sign` at grouping and
join keys, where it allows both one zero, as Snowflake's groups and joins have it,
and IEEE's two, as its window partitions may. The writer's key has one (`canon_key`).

The table's choice at `agg.seq` holds only for the plans the package admits. `string_agg` over no
values is an empty string on Snowflake and NULL in the reference, and it reads no option that
says so. The observation row says it, so no route to Snowflake is `exact` there. A plan verified
under Snowflake's own semantics reads the choice alone: the package's `Profile.refuse_plan`
refuses it before the checker is asked (ruling 626), and this checker, asked directly, does not. -/
def snowflake : EngineEntry :=
  { (engine_entry% Engine.snowflake_sound unmodelled [("rel.keys", "zero_sign")]).withRows
      Profile.snowflake.rows with
    lowered := some snowflakeLowered, lowers := Engine.snowflake_lowers, guardFree := none }

#check_engine_profiles [snowflake]
#guard snowflake.rows.tracked

-- No row is proved (ruling 554). A row is proved only where the lowering has an entry for
-- what the row is about, covered by `Engine.snowflake_sound`, and the SQL that runs is taken
-- from that entry. The package's writer takes none of its SQL from the lowering yet (#2979).
#guard Profile.snowflake.obs.all fun (_, _, r) => r.evidence matches .tested .. | .probed .. | .none

-- `string_agg`'s row states that Snowflake differs over no values (ruling 626): the general row at
-- `tie_order` would call the function exact.
#guard (Profile.snowflake.rows.obs.row? "agg.seq" "tie_order").any (·.cls == .refused) &&
  (Functions.groups.filter (·.1 == "agg.seq")).map (·.2) == [["tie_order"]]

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

-- Every function the lowering refuses has its reason, and none that it runs.
#guard letI := Boxes.Ambient.none
  (Manifest.LoweringTable.of snowflakeLowered []).unexplained?.isNone &&
    Lowering.snowflakeRefusals.all fun
      | (.un f, _) => (Lowering.snowflake.un f).isNone
      | (.bin f, _) => (Lowering.snowflake.bin f).isNone
      | _ => false

/-- The engines `substrait-check-snowflake` runs over. -/
def snowflakeEntries : List EngineEntry := builtinEntries ++ [snowflake]

#print axioms Engine.snowflake_sound

end Substrait
