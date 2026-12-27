import Sverify.Engines.Shims
import Sverify.Spark.Shims

/-!
# The writer's integer and sort shims on Snowflake, proved

Where Snowflake's value differs from the reference's on the reference's
non-raising domain, sverify's Snowflake writer writes a shim. This module
proves, per shim, that the shimmed expression gives the reference's value,
over what `Profile.snowflake` says Snowflake computes.

* `int_div_mod`: integer `/` (Snowflake differs here; see
  `Snowflake.trueWhereReached`); the writer divides `a - MOD(a, b)`, a multiple of `b`, by `b`, which is exact,
  and `MOD` truncates: the reference's `tdiv`.
* `int_sum_exact`: `SUM` of integers, then checked against 64 bits. No
  partial sum of fewer than 2⁶³ 64-bit values leaves 38 digits
  (`Spark.partial_sums_fit`), so Snowflake's `NUMBER(38,0)` sum is the exact
  total in any order; the check raises where the reference's `SUM` does
  (`Measure.sumOk`) and gives the reference's `SUM` elsewhere
  (`Shim.sum_empty_null`).
* `int_avg_mod`: `AVG` of integers as the exact sum less its `MOD` by the
  count, divided by the count: the reference's truncated mean
  (`Shim.avg_trunc`).
* `null_order`: the writer states each key's NULL placement
  (`Shim.null_order`).
* `canon_key`: a sort or partition key of doubles is written with one zero,
  `CASE WHEN x = 0 THEN 0 ELSE x END`; Snowflake's order of such keys, `-0.0`
  below `0.0`, is then the reference's, which ties them.

Snowflake's soundness is `Engine.snowflake_sound` over its own profile
(ruling 346 Q1).
-/

namespace Substrait.Snowflake

/-! ## Integers -/

/-- Snowflake's `/` on a multiple of the divisor, whose quotient has no
fraction to round: the exact quotient. -/
def exactDiv (a b : Int) : Int := a / b

/-- **`Snowflake.int_div_mod`**: `(a - MOD(a, b)) / b`, with `MOD`
truncating, is the truncated quotient, the reference's integer `div`. -/
theorem int_div_mod (a : Int) {b : Int} (hb : b ≠ 0) : exactDiv (a - a.tmod b) b = a.tdiv b := by
  unfold exactDiv
  have h := Int.mul_tdiv_add_tmod a b
  have : a - a.tmod b = b * a.tdiv b := by omega
  rw [this, Int.mul_ediv_cancel_left _ hb]

/-! ## Aggregates: `SUM` and `AVG` of integers -/

variable [Boxes.Ambient]

/-- `int_sum_exact`, the written `SUM` of 64-bit integers: Snowflake's exact
`NUMBER(38,0)` sum, NULL for no values, raising (`none`) where the range check
finds the total outside 64 bits. -/
def intSumChecked (vs : List Int) : Option Value :=
  if inI64 (Shim.sum0 vs) then some (Shim.sumEmptyNull vs) else none

/-- **`Snowflake.int_sum_exact`**: on fewer than 2⁶³ 64-bit values (the size
hypothesis, which `Spark.partial_sums_fit_small` derives from `Rel.Small`), no partial sum, in whatever order
Snowflake adds and merges them, leaves 38 digits, so its `NUMBER(38,0)` sum is
the exact total; and the checked sum raises exactly where the reference's
integer `SUM` leaves 64 bits (`Measure.sumOk`, `sumWraps`) and is the
reference's `SUM` (`AggFn.sum`) elsewhere. -/
theorem int_sum_exact (m : Measure) (hm : m.sumDigits = none) {vs : List Int}
    (hv : ∀ x ∈ vs, inI64 x = true) (hn : vs.length < 2 ^ 63) :
    (∀ ws : List Int, ws.Sublist vs → ws.sum.natAbs < 10 ^ 38) ∧
      intSumChecked vs =
        if m.sumOk (intSum (vs.map .int)) then some (AggFn.sum.apply (vs.map .int)) else none :=
  ⟨fun _ hs => Spark.partial_sums_fit hv hn hs, by
    simp only [intSumChecked, Measure.sumOk, sumFits, hm, Shim.intSum_map_int, Shim.sum0,
      Shim.sum_empty_null]⟩

/-- `int_avg_mod`: the exact sum less its `MOD` by the count, divided by the
count, NULL for no values. -/
def intAvgMod (vs : List Int) : Value :=
  if vs.length = 0 then .null else .int (exactDiv (vs.sum - vs.sum.tmod vs.length) vs.length)

/-- **`Snowflake.int_avg_mod`**: the shimmed `AVG` of integers is the
reference's (`AggFn.iavg`). -/
theorem int_avg_mod (vs : List Int) : intAvgMod vs = AggFn.iavg.apply (vs.map .int) := by
  rw [← Shim.avg_trunc]
  unfold intAvgMod Shim.avgTrunc
  split
  · rfl
  · rename_i h
    rw [int_div_mod _ (by omega)]

/-! ## Sorts -/

omit [Boxes.Ambient] in
/-- **`Snowflake.null_order`**: with each key's placement written, Snowflake
orders rows as the reference (`sortLe`); its comparator is the engines'
(`Shim.sortWith`). -/
theorem null_order (ks : List SortKey) :
    Shim.sortWith (ks.map fun k => (k, Shim.nullsLast k)) = sortLe ks :=
  Shim.null_order ks

/-- The key the writer writes for a double: `CASE WHEN x = 0 THEN 0 ELSE x END`. -/
def canonKey (c : Int) : Int := if FloatCode.isZeroCode c then 0 else c

omit [Boxes.Ambient] in
/-- **`Snowflake.canon_key`**: on the written keys, the order that puts `-0.0` right below
`0.0` (`FloatFormat.key`) is the reference's order of the values (`Value.le`). So two keys
are equal exactly where the reference holds the values equal, and all others keep their
order. The negative NaN is left out: the writer sorts NaN by a rank of its own
(`Dialect.float_rank`), and Snowflake holds every NaN as one. -/
theorem canon_key {a b : Int} (ha : a ≠ FloatCode.negNan) (hb : b ≠ FloatCode.negNan) :
    decide (fp64.key (canonKey a) ≤ fp64.key (canonKey b)) =
      Value.le (.float a) (.float b) := by
  have key_eq : ∀ {c : Int}, c ≠ FloatCode.negNan →
      fp64.key (canonKey c) = 2 * FloatCode.canon c := by
    intro c hc
    have h0 : (0 : Int) ≠ fp64.negZero := by rw [fp64.negZero_eq]; omega
    have h1 : (0 : Int) ≠ fp64.negNan := by rw [fp64.negNan_eq]; omega
    by_cases hz : c = 0 ∨ c = FloatCode.negZero
    · rcases hz with rfl | rfl <;>
        simp [canonKey, FloatCode.isZeroCode, FloatFormat.key, FloatFormat.canon, h0, h1]
    · have hz' := not_or.mp hz
      simp [canonKey, FloatCode.isZeroCode, FloatFormat.key, FloatFormat.canon, hz'.1, hz'.2, hc]
  rw [key_eq ha, key_eq hb, Value.le, Value.canonV_float, Value.canonV_float, Value.leRaw_def]
  simp only [Value.leScalar]
  exact decide_eq_decide.mpr (by omega)

end Substrait.Snowflake
