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
* `int_sum_exact`: `SUM` of integers, then checked against 64 bits. No partial sum of fewer than 10¹⁸ 64-bit values leaves 38
  digits (`Spark.partial_sums_fit`), so the sum is the exact total, the
  reference's `SUM` (`Shim.sum_empty_null`).
* `int_avg_mod`: `AVG` of integers as the exact sum less its `MOD` by the
  count, divided by the count: the reference's truncated mean
  (`Shim.avg_trunc`).
* `null_order`: the writer states each key's NULL placement
  (`Shim.null_order`).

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

/-- 38 digits are within Snowflake's `NUMBER` range. -/
theorem decimal38_lt : (10 : Nat) ^ 38 < 2 ^ 127 := by decide

variable [Boxes.Ambient]

/-- `int_sum_exact`: the exact sum, NULL for no values; the writer's range
check raises where the reference's overflow issue does. -/
def intSumExact (vs : List Int) : Value := Shim.sumEmptyNull vs

/-- **`Snowflake.int_sum_exact`**: the shimmed `SUM` is the reference's
(`AggFn.sum`); every partial sum fits 38 digits (`Spark.partial_sums_fit`),
so no order of the rows raises early. -/
theorem int_sum_exact (vs : List Int) : intSumExact vs = AggFn.sum.apply (vs.map .int) :=
  Shim.sum_empty_null vs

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

end Substrait.Snowflake
