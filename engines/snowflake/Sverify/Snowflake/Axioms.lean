import Sverify.Snowflake

/-! The axioms of Snowflake's theorems, for CI: the `Snowflake` workflow fails
if any of them rests on `sorryAx`. It is no part of `Sverify.Snowflake`: CI
builds it alone (`lake build Sverify.Snowflake.Axioms`), as the root does
`SubstraitLean.Examples`. -/

#print axioms Substrait.Engine.snowflake_sound
#print axioms Substrait.Rel.snowflake_sound_or_raises
#print axioms Substrait.Profile.snowflake_withinOk
#print axioms Substrait.Profile.snowflake_le_core
#print axioms Substrait.Lowering.snowflake_refuses
#print axioms Substrait.Snowflake.int_div_mod
#print axioms Substrait.Snowflake.int_sum_exact
#print axioms Substrait.Snowflake.int_avg_mod
#print axioms Substrait.Snowflake.null_order
#print axioms Substrait.Snowflake.canon_key
