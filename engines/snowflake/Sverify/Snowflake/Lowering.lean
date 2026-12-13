import Sverify.Engines.LoweringExport
import Sverify.Snowflake.LoweringOn.Table

/-!
# The generated lowering to Snowflake

The table for Snowflake's profile, `snowflakeOn`, is generated with the
public generator (`generate_lowering`, `Sverify/Engines/LoweringSearch.lean`),
run in this package (`scripts/RegenLoweringSnowflake.lean`, ruling 346 Q1),
which writes each entry it found, with its proof, to
`Sverify/Snowflake/LoweringOn`; a build checks them without searching. Where
`Profile.snowflake` differs from the reference, an entry is a template over
Snowflake's functions (`snowflakeSchemas`); elsewhere the native function.

Refused (`Lowering.snowflake_refuses`): double `%`, the bit functions, casts
of a double to an integer or a decimal, `DATEADD`, `ATAN2`, integer `/` and
`POWER`. Each is one `Profile.snowflake` keeps as the reference's where it is
not reached (ruling 290 P2, `Snowflake.trueWhereReached`) or has no Lean-exact
template yet (ruling 346 Q3).

The writer does not read this table yet: that needs #2979. Until then it is the lowering `Engine.snowflake` runs, as the checker
states it.
-/

namespace Substrait

variable [Boxes.Ambient]

/-- The generated lowering to Snowflake. -/
def Lowering.snowflake : Lowering Profile.snowflake := snowflakeOn

/-- **The functions `Profile.snowflake` keeps as the reference's where they are
not reached are never lowered** (ruling 290 P2): their entries are refused. -/
theorem Lowering.snowflake_refuses :
    Lowering.snowflake.bin .fmod = none ∧ Lowering.snowflake.bin (.bit .shl) = none ∧
      Lowering.snowflake.bin (.bit .shr) = none ∧ Lowering.snowflake.un .ftoi = none ∧
      Lowering.snowflake.un .ftoiOrNull = none ∧ Lowering.snowflake.un (.ftod 0) = none ∧
      Lowering.snowflake.bin .idiv = none ∧ Lowering.snowflake.bin .ipow = none ∧
      Lowering.snowflake.bin .dateAdd = none ∧ Lowering.snowflake.bin .fatan2 = none :=
  ⟨rfl, rfl, rfl, rfl, rfl, rfl, rfl, rfl, rfl, rfl⟩

/-- **The lowered plan runs correctly on Snowflake, or raises**: a plan the
table lowers gives `Rel.eval`'s rows under Snowflake's functions, on a catalog
of doubles, for a plan whose constants are doubles, unless one of its
expressions raises on a row Snowflake evaluates it on. Trusted: that
`Profile.snowflake` is Snowflake's, and
that the translation writes each template's functions as Snowflake's. -/
theorem Rel.snowflake_lowered_sound {cat : Catalog} (hcat : cat.Dbl) {r r' : Rel} (hc : r.ConstsDbl)
    (hr : Lowering.snowflake.lowerRel? r = .ok r') (h : ¬r'.Raises Profile.snowflake cat) :
    r'.eval cat Profile.snowflake.impl = r.eval cat :=
  Lowering.lowerRel?_sound_dbl hcat hc hr h

end Substrait
