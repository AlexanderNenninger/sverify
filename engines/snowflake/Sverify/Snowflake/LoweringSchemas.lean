import Sverify.Engines.LoweringGuards
import Sverify.Snowflake.LoweringLemmas
import Sverify.Snowflake.LoweringTemplates

/-!
# Snowflake's hand-written template schemas

The constructs the lowering search does not reach on `Profile.snowflake`, for
`generate_lowering … hand_written snowflakeSchemas` (`scripts/RegenLoweringSnowflake.lean`):

* `+ - * /` of doubles raise where the reference does (`nanGuard`).
  Snowflake differs here; see `snowflakeBin`.
* Integer `+ - *` and negation raise outside 64 bits: the writer's
  `int_range_check`, as a guard entry (ruling 342 B1). Hand-written templates with their proofs
  (`Snowflake.addTemplate`, `Snowflake.add_agree`, …), which the search cannot
  prove from samples (`Sverify.Snowflake.LoweringTemplates`).
* IEEE division is `/`'s entry (`Spark.ref_fdiv_fdivIeee`, not exact,
  ruling 249).

`Lowering.snowflakeRefusals` says why each refused function is refused
(`refusing`, ruling 346 Q3).
-/

namespace Substrait.LoweringSearch

open Lean

/-- **Snowflake's schemas.** -/
def snowflakeSchemas : Schemas where
  un
    | .neg => some (.expr Snowflake.negTemplate (mkConst ``Snowflake.negTemplate)
        "int_range_check: -#0, raising outside 64 bits")
    | _ => none
  bin f :=
    let self := Tm.self [.field 0, .field 1]
    match f with
    | .fadd | .fsub | .fmul | .fdiv =>
      (nanGuard f).map fun g => .ite g (.raise "domain error" (.field 1)) self
    | .add => some (.expr Snowflake.addTemplate (mkConst ``Snowflake.addTemplate)
        "int_range_check: #0 + #1, raising outside 64 bits")
    | .sub => some (.expr Snowflake.subTemplate (mkConst ``Snowflake.subTemplate)
        "int_range_check: #0 - #1, raising outside 64 bits")
    | .mul => some (.expr Snowflake.mulTemplate (mkConst ``Snowflake.mulTemplate)
        "int_range_check: #0 * #1, raising outside 64 bits")
    | _ => none
  proofs := `Substrait.Snowflake
  derived := [(``BinFn.fdivIeee, ``BinFn.fdiv, ``Spark.ref_fdiv_fdivIeee)]

end Substrait.LoweringSearch
