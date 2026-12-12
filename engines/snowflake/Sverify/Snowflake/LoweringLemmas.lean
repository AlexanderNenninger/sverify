import Sverify.Spark.LoweringLemmas
import Sverify.Snowflake.Profile

/-!
# Lemmas for Snowflake's generated lowering

What `generate_lowering … : Profile.snowflake` (`scripts/RegenLoweringSnowflake.lean`)
reads besides the profile's definitions: Snowflake's functions on arguments
that are not doubles are the reference's (as Spark's `spark_bin_nondouble_l`
and its siblings), so a generated proof keeps such an argument whole.
-/

namespace Substrait

/-- The functions of doubles `snowflakeBin` overrides. -/
def BinFn.snowflakeOnFloats : BinFn → Bool
  | .fadd | .fsub | .fmul | .fdiv | .fdivIeee | .fatan2 => true
  | _ => false

namespace Snowflake

variable [Boxes.Ambient]

theorem snowflake_bin_nondouble_l {f : BinFn} (hf : f.snowflakeOnFloats = true) {x : Value}
    (hx : x.isDouble = false) (y : Value) :
    Profile.snowflake.bin f x y = Profile.reference.bin f x y := by
  show (snowflakeBin f x y).getD _ = _
  cases f <;> simp only [BinFn.snowflakeOnFloats, Bool.false_eq_true] at hf <;>
    cases x <;> simp only [Value.isDouble, Bool.true_eq_false] at hx <;> rfl

theorem snowflake_bin_nondouble_r {f : BinFn} (hf : f.snowflakeOnFloats = true) (x : Value) {y : Value}
    (hy : y.isDouble = false) :
    Profile.snowflake.bin f x y = Profile.reference.bin f x y := by
  show (snowflakeBin f x y).getD _ = _
  cases f <;> simp only [BinFn.snowflakeOnFloats, Bool.false_eq_true] at hf <;>
    cases y <;> simp only [Value.isDouble, Bool.true_eq_false] at hy <;> cases x <;> rfl

omit [Boxes.Ambient] in
theorem sparkOnFloats_of {f : BinFn} (hf : f.snowflakeOnFloats = true) : f.sparkOnFloats = true := by
  cases f <;> simp_all [BinFn.snowflakeOnFloats, BinFn.sparkOnFloats]

theorem ref_bin_nondouble_l {f : BinFn} (hf : f.snowflakeOnFloats = true) {x : Value}
    (hx : x.isDouble = false) (y : Value) : Profile.reference.bin f x y = .ok .null :=
  Spark.ref_bin_nondouble_l (sparkOnFloats_of hf) hx y

theorem ref_bin_nondouble_r {f : BinFn} (hf : f.snowflakeOnFloats = true) (x : Value) {y : Value}
    (hy : y.isDouble = false) : Profile.reference.bin f x y = .ok .null :=
  Spark.ref_bin_nondouble_r (sparkOnFloats_of hf) x hy

/-- Snowflake's unary functions other than negation on an argument that is not
a double are the reference's (`snowflakeUn` differs there only at negation). -/
theorem snowflake_un_nondouble {f : UnFn} (hf : f ≠ .neg) {x : Value} (hx : x.isDouble = false) :
    Profile.snowflake.un f x = Profile.reference.un f x := by
  show (snowflakeUn f x).getD _ = _
  cases x <;> simp only [Value.isDouble, Bool.true_eq_false] at hx <;> cases f <;>
    first | rfl | exact absurd rfl hf

end Snowflake
end Substrait
