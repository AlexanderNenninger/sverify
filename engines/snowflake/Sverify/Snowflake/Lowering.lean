import Sverify.Engines.Families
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
template yet (ruling 346 Q3). Refused too, the functions the Snowflake writer
never writes (#4932), so that no entry proves a translation that never runs:
the elementary functions and `LOG(b, x)`, `ROUND` half to even, `overflow` =
`SILENT` or `SATURATE`, time zones, a date as a timestamp, a timestamp's
microseconds, a decimal's text, rounding and widening, lists, `md5`, `sha256`,
`regexp_extract`, `regexp_replace` and the black boxes.

The entry states this lowering (`snowflakeLowered`), so the checker exports its templates. The writer
does not read them yet: that needs #2979.
-/

namespace Substrait

/-- Why the lowering refuses a function that the writer writes by hand. -/
def Lowering.snowflakeNoTemplate : String := "no proved template yet: the writer's own SQL, tested"

/-- Why it refuses one that the writer never writes (#4932). -/
def Lowering.snowflakeUnwritten : String := "the Snowflake writer never writes it"

/-- Why Snowflake's lowering has no entry for a function (`LoweredEntry.refusals`). -/
def Lowering.snowflakeRefusals : List (Functions.Ctor × String) :=
  ([.bin .fmod, .bin .idiv, .bin .ipow, .bin .dateAdd, .un .ftoi, .un .ftoiOrNull,
      .bin (.bit .and), .bin (.bit .or), .bin (.bit .xor), .bin (.bit .shl),
      .bin (.bit .shr)] : List Functions.Ctor).map (·, Lowering.snowflakeNoTemplate) ++
    (FMath.all.map (fun f => .un (.fmath f)) ++
      ([.silent, .saturate] : List OverflowMode).flatMap (fun m =>
        ([.i8, .i16, .i32, .i64] : List IntWidth).map fun w => .un (.fit m w)) ++
      ([.prepend, .concat, .contains, .position] : List ListOp).map (fun o => .bin (.listFn o)) ++
      [.un .froundEven, .un .dtext, .un .dtextFull, .un .dwiden, .un (.atUtc false), .un (.atUtc true),
        .un .md5, .un .sha256, .un .dateTime, .un .epochUs, .un .cardinality, .un .flatten,
        .bin .fatan2, .bin .flogb, .bin .splitFirst] : List Functions.Ctor).map
      (·, Lowering.snowflakeUnwritten)

/-- **Snowflake's functions with a parameter**: those the lowering refuses, and every other as
Snowflake's own. -/
def Lowering.snowflakeFamilies : List Family :=
  let refused (why fn : String) : Family := { fn, cases := [⟨.any, .refused why⟩] }
  Family.all (refused Lowering.snowflakeNoTemplate "Substrait.UnFn.ftod" ::
    ["Substrait.UnFn.regexExtract", "Substrait.UnFn.regexReplace", "Substrait.UnFn.dround",
      "Substrait.UnFn.listElement", "Substrait.UnFn.bbox", "Substrait.BinFn.bbox2"].map
      (refused Lowering.snowflakeUnwritten))

#guard Lowering.snowflakeFamilies.all Family.wf

variable [Boxes.Ambient]

/-- The generated lowering to Snowflake. -/
def Lowering.snowflake : Lowering Profile.snowflake := snowflakeOn

/-- **The functions `Profile.snowflake` keeps as the reference's where they are
not reached are never lowered** (ruling 290 P2): their entries are refused, as are
those of the functions the Snowflake writer never writes (#4932). -/
theorem Lowering.snowflake_refuses :
    Lowering.snowflake.bin .fmod = none ∧ Lowering.snowflake.bin (.bit .shl) = none ∧
      Lowering.snowflake.bin (.bit .shr) = none ∧ Lowering.snowflake.un .ftoi = none ∧
      Lowering.snowflake.un .ftoiOrNull = none ∧ Lowering.snowflake.un (.ftod 1 0) = none ∧
      Lowering.snowflake.bin .idiv = none ∧ Lowering.snowflake.bin .ipow = none ∧
      Lowering.snowflake.bin .dateAdd = none ∧ Lowering.snowflake.bin .fatan2 = none ∧
      (∀ f, Lowering.snowflake.un (.fmath f) = none) ∧ Lowering.snowflake.bin .flogb = none ∧
      Lowering.snowflake.un .froundEven = none ∧ (∀ m w, Lowering.snowflake.un (.fit m w) = none) ∧
      (∀ i, Lowering.snowflake.un (.atUtc i) = none) ∧ Lowering.snowflake.un .dateTime = none ∧
      Lowering.snowflake.un .epochUs = none ∧ Lowering.snowflake.un .dtext = none ∧
      Lowering.snowflake.un .dtextFull = none ∧ (∀ k, Lowering.snowflake.un (.dround k) = none) ∧
      Lowering.snowflake.un .dwiden = none ∧ Lowering.snowflake.un .cardinality = none ∧
      (∀ o, Lowering.snowflake.un (.listElement o) = none) ∧ Lowering.snowflake.un .flatten = none ∧
      (∀ op, Lowering.snowflake.bin (.listFn op) = none) ∧ Lowering.snowflake.un .md5 = none ∧
      Lowering.snowflake.un .sha256 = none ∧
      (∀ p g, Lowering.snowflake.un (.regexExtract p g) = none) ∧
      (∀ p r g, Lowering.snowflake.un (.regexReplace p r g) = none) ∧
      (∀ n, Lowering.snowflake.un (.bbox n) = none) ∧ (∀ n, Lowering.snowflake.bin (.bbox2 n) = none) :=
  -- The table refuses some functions one argument at a time (each `FMath`, …).
  by and_intros <;> first
    | rfl
    | (intro a; cases a <;> rfl)
    | (intro a b; cases a <;> cases b <;> rfl)
    | (intros; rfl)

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

/-- **The families are the entries of Snowflake's lowering** (`Family.Of`). -/
theorem Lowering.snowflake_families : Family.Of Lowering.snowflakeFamilies Lowering.snowflake where
  un f t _ h := by
    cases f <;> simp only [Family.un, UnFn.family?, Option.map_none, Option.map_some, reduceCtorEq] at h <;>
      cases h
    all_goals rfl
  bin f t h := by
    cases f <;> simp only [Family.bin, BinFn.family?, Option.map_none, Option.map_some, reduceCtorEq] at h <;>
      cases h
    all_goals rfl

end Substrait
