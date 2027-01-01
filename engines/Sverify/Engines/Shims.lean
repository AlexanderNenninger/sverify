import Sverify.Core.Profile
import Sverify.Core.Order
import Sverify.Core.AllowedP

/-!
# Shims the engines share (#1166)

Lemmas about a shim, or a guard, that more than one engine's translation
writes the same way, stated once for all of them: `Shim.<name>`. An engine's
own shims are in its module (`engines/polars/Sverify/Polars/Shims.lean`,
`engines/spark/Sverify/Spark/Shims.lean`, DuckDB's lowering); its rows cite these
where its shim is one of them.

* `null_order`: each key's NULL placement written (`nullsLast`, `sortWith`).
* `sum_empty_null`: an exact integer `SUM`, NULL for no values (Polars's
  `sum_empty_null`, Spark's `int_sum_decimal`).
* `avg_trunc`: an `AVG` of integers as the exact sum truncated by the count
  (Polars's `avg_int_declared`, Spark's `int_avg_decimal`).
* `makes_infinite`: the guard on an overflow to `±∞` (A4).
* `sum_unexplained`: the guard on a double `SUM` or `AVG` its values do not
  explain (ruling 417).
* `quant_diff_guard`: the correction of `LINEAR_DIFF`'s continuous quantile
  (Spark's and Polars's `lo + (hi − lo)·w`, #2540), and `quant_diff_nan_of`,
  `quant_diff_posInf_of`: what it detects comes from those cases only.
* `substr_from_one`: a `substring` whose start is before position 1, taken from 1 (Spark's
  `substr_from_one`, D83).

**Trusted**, per engine: that its function is the model here, from its facts.
-/

namespace Substrait.Shim
variable [Boxes.Ambient]

open FloatCode

/-! ## Aggregates: `empty_group_aggregates` and `avg_int_result` -/

/-- An engine's `sum` of a group's integers, exact: 0 for no values
(polars-sum-int); Spark sums them as `DECIMAL(38,0)` (spark-sum-int). -/
def sum0 (vs : List Int) : Int := vs.sum

/-- `sum_empty_null`: NULL where the group has no values. -/
def sumEmptyNull (vs : List Int) : Value := if vs.length = 0 then .null else .int (sum0 vs)

omit [Boxes.Ambient] in
theorem intSum_map_int : ∀ vs : List Int, intSum (vs.map .int) = vs.sum
  | [] => rfl
  | v :: vs => by simp [intSum, intSum_map_int vs, List.sum_cons]

omit [Boxes.Ambient] in
theorem sumOf_map_int (vs : List Int) : sumOf (vs.map .int) = .int (intSum (vs.map .int)) := by
  rcases sumOf_cases (vs.map .int) with ⟨s, h1, _⟩ | ⟨_, e⟩
  · exfalso
    simp only [allDecOf, Bool.and_eq_true, Bool.not_eq_true', List.isEmpty_eq_false_iff] at h1
    obtain ⟨w, hw⟩ := List.exists_mem_of_ne_nil _ h1.1
    have hd := List.all_eq_true.mp h1.2 w hw
    obtain ⟨i, _, rfl⟩ := List.mem_map.mp hw
    simp [Value.isDecOf] at hd
  · exact e

/-- **`Shim.sum_empty_null`**: the shimmed `SUM` is the reference's
(`AggFn.sum`): NULL for no values. -/
theorem sum_empty_null (vs : List Int) : sumEmptyNull vs = AggFn.sum.apply (vs.map .int) := by
  cases vs with
  | nil => rfl
  | cons v vs =>
    simp only [sumEmptyNull, List.length_cons, Nat.add_one_ne_zero, ite_false, sum0]
    show _ = sumOf ((v :: vs).map .int)
    rw [sumOf_map_int, intSum_map_int]

/-- `avg_trunc`: the exact sum of a group's integers truncated by their
count, NULL for no values (Spark's `div` truncates, spark-int-divide; Polars's
`avg_int_declared` corrects its floored quotient to it). -/
def avgTrunc (vs : List Int) : Value :=
  if vs.length = 0 then .null else .int (vs.sum.tdiv vs.length)

omit [Boxes.Ambient] in
theorem sum_between (lo hi : Int) : ∀ vs : List Int, (∀ x ∈ vs, lo ≤ x ∧ x ≤ hi) →
    vs.length * lo ≤ vs.sum ∧ vs.sum ≤ vs.length * hi
  | [], _ => by simp
  | v :: vs, h => by
    have ih := sum_between lo hi vs fun x hx => h x (List.mem_cons_of_mem _ hx)
    have hv := h v (List.mem_cons_self ..)
    simp only [List.length_cons, List.sum_cons, Int.natCast_add, Int.natCast_one, Int.add_mul,
      Int.one_mul]
    omega

omit [Boxes.Ambient] in
/-- A truncated mean lies between the values. -/
theorem tdiv_mean_between {s lo hi : Int} {n : Nat} (hn : 0 < n) (h1 : n * lo ≤ s)
    (h2 : s ≤ n * hi) : lo ≤ s.tdiv n ∧ s.tdiv n ≤ hi := by
  have hn' : (0 : Int) < n := by omega
  have hd := Int.emod_add_ediv_mul s n
  have hr0 := Int.emod_nonneg s (b := n) (by omega)
  have hr1 := Int.emod_lt_of_pos s hn'
  -- `s = q n + r`, `0 ≤ r < n`.
  have hq := Int.mul_comm (s / n) n
  have l1 : lo ≤ s / n := by
    apply Int.le_of_lt_add_one
    apply Int.lt_of_mul_lt_mul_left (a := (n : Int)) _ (by omega)
    rw [Int.mul_add, Int.mul_one]
    omega
  have l2 : s / n ≤ hi := Int.le_of_mul_le_mul_left (by omega) hn'
  rw [Int.tdiv_eq_ediv]
  simp only [Int.sign_eq_one_of_pos hn']
  split
  · omega
  · rename_i hnot
    have hm : s % n ≠ 0 := fun h => hnot (.inr (Int.dvd_of_emod_eq_zero h))
    -- `s` is not a multiple of `n`, so the quotient is below `hi`.
    have l3 : s / n < hi := by
      apply Int.lt_of_mul_lt_mul_left (a := (n : Int)) _ (by omega)
      omega
    omega

omit [Boxes.Ambient] in
theorem foldl_min_le_mem : ∀ (x : Int) (xs : List Int), ∀ y ∈ x :: xs, xs.foldl min x ≤ y
  | x, [], y, hy => by simp at hy; subst hy; exact Int.le_refl _
  | x, z :: zs, y, hy => by
    simp only [List.foldl_cons]
    rcases List.mem_cons.mp hy with h | h
    · subst h
      exact Int.le_trans (foldl_min_le_mem (min y z) zs _ (List.mem_cons_self ..)) (Int.min_le_left _ _)
    · rcases List.mem_cons.mp h with h | h
      · subst h
        exact Int.le_trans (foldl_min_le_mem (min x y) zs _ (List.mem_cons_self ..)) (Int.min_le_right _ _)
      · exact foldl_min_le_mem (min x z) zs y (List.mem_cons_of_mem _ h)

omit [Boxes.Ambient] in
theorem le_foldl_max_mem : ∀ (x : Int) (xs : List Int), ∀ y ∈ x :: xs, y ≤ xs.foldl max x
  | x, [], y, hy => by simp at hy; subst hy; exact Int.le_refl _
  | x, z :: zs, y, hy => by
    simp only [List.foldl_cons]
    rcases List.mem_cons.mp hy with h | h
    · subst h
      exact Int.le_trans (Int.le_max_left _ _) (le_foldl_max_mem (max y z) zs _ (List.mem_cons_self ..))
    · rcases List.mem_cons.mp h with h | h
      · subst h
        exact Int.le_trans (Int.le_max_right _ _) (le_foldl_max_mem (max x y) zs _ (List.mem_cons_self ..))
      · exact le_foldl_max_mem (max x z) zs y (List.mem_cons_of_mem _ h)

omit [Boxes.Ambient] in
theorem intsOf_map_int (vs : List Int) : intsOf (vs.map .int) = vs := by
  induction vs with
  | nil => rfl
  | cons v vs ih => simp [intsOf] at ih ⊢; exact ih

/-- **`Shim.avg_trunc`**: the truncated mean is the reference's `AVG` of
integers (`AggFn.iavg`): it lies between the values, so the reference's
clamp leaves it. -/
theorem avg_trunc (vs : List Int) : avgTrunc vs = AggFn.iavg.apply (vs.map .int) := by
  cases vs with
  | nil => rfl
  | cons v vs =>
    have hl : (v :: vs).length ≠ 0 := by simp only [List.length_cons]; omega
    simp only [avgTrunc, hl, ite_false, AggFn.apply, List.map_cons]
    rw [← List.map_cons, intSum_map_int, List.length_map]
    congr 1
    unfold clampInts
    rw [intsOf_map_int]
    simp only
    have hb := sum_between (vs.foldl min v) (vs.foldl max v) (v :: vs) fun x hx =>
      ⟨foldl_min_le_mem v vs x hx, le_foldl_max_mem v vs x hx⟩
    have hm := tdiv_mean_between (s := (v :: vs).sum) (n := (v :: vs).length) (by simp) hb.1 hb.2
    rw [Int.max_eq_left hm.1, Int.min_eq_left hm.2]

/-! ## Sorts: `null_order` -/

/-- The placement of NULLs the translation writes for a key: as the key
states, and last for an `UNSPECIFIED` key (D8). Natively Polars puts NULLs
first in both directions (polars-null-order), Spark first in an ascending
key and last in a descending one (spark-null-order). -/
def nullsLast (k : SortKey) : Bool := if k.nullsOpen then true else !k.nullsFirst

/-- An engine's sort comparator for keys with their direction and NULL
placement written per key: NULLs first unless last, the values by `Value.le`
(polars-null-order, spark-null-order; NaN greatest, polars-nan-order,
spark-nan-order).

This is the engine's order for keys without lists only: Polars and Spark order a
NULL element of a list lowest (polars-list-order-2, spark-list-order), the
reference greatest, and their writers refuse a sort key that holds a list
(#3004). -/
def sortWith (ks : List (SortKey × Bool)) : Row → Row → Bool :=
  sortLeWith Value.le (ks.map fun (k, last) => (k, !last))

omit [Boxes.Ambient] in
/-- **`Shim.null_order`**: with each key's placement written, the engine
orders rows as the reference (`sortLe`). -/
theorem null_order (ks : List SortKey) : sortWith (ks.map fun k => (k, nullsLast k)) = sortLe ks := by
  rw [← sortLeWith_le]
  unfold sortWith
  congr 1
  rw [List.map_map]
  congr 1
  funext k
  simp only [Function.comp, nullsLast, SortKey.firstNulls]
  cases k.nullsOpen <;> cases k.nullsFirst <;> rfl

/-! ## Guards: `makes_infinite` -/

/-- `makes_infinite`: finite arguments, an infinite result (`is_finite`,
`is_infinite` on codes; `-0.0` is finite, read through `canon`, D31). -/
def makesInfinite (y : Int) (xs : List Int) : Bool :=
  xs.all (fun x => isFiniteCode (FloatCode.canon x)) && isInfCode y

/-- **`Shim.makes_infinite`** (A4): an engine whose IEEE operations are the
reference's (D31; `polars-ieee-arith-*`, spark-double-arith) flags a row
exactly where the reference's overflow to `±∞` does (`BinFn.infIssue`). -/
theorem makes_infinite (f : BinFn) (hf : f.makesInf = true) (a b : Int) :
    makesInfinite (match (f.apply (.float a) (.float b)) with | .float r => r | _ => 0) [a, b] =
      (f.infIssue (.float a) (.float b)).isSome := by
  have hf' : f = .fadd ∨ f = .fsub ∨ f = .fmul ∨ f = .fdiv ∨ f = .fdivIeee ∨ f = .fpow := by
    cases f <;> simp_all [BinFn.makesInf]
  rcases hf' with rfl | rfl | rfl | rfl | rfl | rfl <;>
    simp [BinFn.infIssue, makesInfinite, BinFn.apply, BinFn.makesInf, Bool.and_assoc] <;>
    split <;> simp_all

/-! ## Guards: `sum_unexplained` -/

/-- `sum_unexplained` (ruling 417): a double `SUM` or `AVG` `c` of `vs` other
than what IEEE's addition of `vs`'s non-finite values gives (`nonFinite`: NaN
for a NaN or both infinities, else the one infinity), or not finite though
every value is. A finite partial sum that overflowed made it, beside whatever
infinity `vs` holds: `[1.7e308, 1.7e308, -∞]` summed in that order is
`+∞ + -∞`, NaN. A finite `c` beside a non-finite value is flagged too
(ruling 417, G1), so the lemma below holds of any `c`. -/
def sumUnexplained (c : Int) (vs : List Value) : Bool :=
  match nonFinite vs with
  | some r => decide (canon c ≠ r)
  | none => !isFiniteCode (canon c)

omit [Boxes.Ambient] in
/-- **`Shim.sum_unexplained`** (ruling 417): where the guard does not flag an
engine's `SUM` or `AVG`, it is the reference's where the values hold a
non-finite one, and finite where they do not, whatever order or algorithm the
engine summed in: so for every value an engine's `sum_order` allows, the
checked form gives the reference's non-finite value, or a finite value of
finite values (which `SumBound` bounds), or raises. -/
theorem sum_unexplained {c : Int} {vs : List Value} (h : sumUnexplained c vs = false) :
    (canon c = floatSumCR vs ∧ canon c = floatAvgCR vs) ∨
      (nonFinite vs = none ∧ isFiniteCode (canon c) = true) := by
  unfold sumUnexplained at h
  split at h
  next r hr =>
    simp only [decide_eq_false_iff_not, Classical.not_not] at h
    exact .inl (by simp [floatSumCR, floatAvgCR, hr, h])
  next hr => exact .inr ⟨hr, by simpa using h⟩

-- The issue's group: NaN after a partial sum overflows is flagged, and so is a
-- finite value beside the infinity; the reference's `-∞` is not.
#guard let big := Value.float (ofFloat 1.7e308)
  let vs := [big, big, .float negInf]
  sumUnexplained nan vs && !sumUnexplained negInf vs && sumUnexplained posInf vs &&
    sumUnexplained (ofFloat 2.0) vs && sumUnexplained posInf [big, big] &&
    !sumUnexplained (ofFloat 2.0) [big, .float (ofFloat 1.0)] &&
    !sumUnexplained nan [big, .float nan] && !sumUnexplained nan [.float posInf, .float negInf]

/-! ## Continuous quantiles: `quantile_interp` = `LINEAR_DIFF` -/

/-- The correction of `lo + (hi − lo)·w`'s value `r` (`LINEAR_DIFF`,
spark-quantile, polars-quantile) at the neighbours `l` and `h`: `-∞` at a `-∞`
lower neighbour below an upper one that is not NaN (the engine's value is NaN
there; a NaN upper neighbour keeps it, as the reference's evaluator and DuckDB
give it, #2983), `l` for a `+∞` below a finite upper one (the
difference overflowed), and `r` kept between `l` and `h` elsewhere. The writers
write it
(`SparkDialect.quantile`, Polars's `qcont`); where `l` is `-∞` and `h` is
`+∞` they raise first, as the reference does (`AggFn.makesNan`, #561). -/
def quantDiffCorrect (l h r : Int) : Int :=
  if l = FloatCode.negInf ∧ FloatCode.canon h ≠ FloatCode.nan then FloatCode.negInf
  else if r = FloatCode.posInf ∧ h ≠ FloatCode.posInf then l
  -- Rounding may take `lo + (hi − lo)·w` an ulp past `hi` (`hi − lo` rounds up):
  -- kept between the neighbours, in the order of canonical codes (`ORDER BY`'s).
  else if FloatCode.canon r < FloatCode.canon l then l
  else if FloatCode.canon h < FloatCode.canon r then h
  else r

omit [Boxes.Ambient] in
/-- **`Shim.quant_diff_guard`**: the written value of `LINEAR_DIFF`, corrected
and kept between the neighbours, lies between them (`contAllowedOf`), whatever
the engine's value `r`. -/
theorem quant_diff_guard (l h w r : Int) :
    contAllowedOf (some (l, h, w)) (.float (quantDiffCorrect l h r)) := by
  unfold quantDiffCorrect
  split
  · rename_i h1
    exact ⟨_, rfl, .inl h1.1.symm⟩
  split
  · exact ⟨l, rfl, .inl rfl⟩
  split
  · exact ⟨l, rfl, .inl rfl⟩
  split
  · exact ⟨h, rfl, .inr (.inl rfl)⟩
  rename_i h3 h4
  exact ⟨r, rfl, .inr (.inr ⟨Int.not_lt.mp h3, Int.not_lt.mp h4⟩)⟩

-- #2983: a NaN upper neighbour stays above `-∞`.
#guard quantDiffCorrect FloatCode.negInf FloatCode.nan FloatCode.nan = FloatCode.nan

omit [Boxes.Ambient] in
/-- **The `-∞` branch covers every such NaN**: a NaN from `LINEAR_DIFF` where
neither neighbour is NaN has a `-∞` lower neighbour. -/
theorem quant_diff_nan_of {l h w : Int}
    (hq : contAllowedOf (some (l, h, w)) (.float FloatCode.nan) ∨
      contDiffExtra (some (l, h, w)) (.float FloatCode.nan))
    (hl : FloatCode.canon l < FloatCode.nan) (hh : FloatCode.canon h < FloatCode.nan) :
    l = FloatCode.negInf := by
  have hn : FloatCode.canon FloatCode.nan = FloatCode.nan := FloatCode.canon_of_isRef FloatCode.isRef_nan
  have hpn : FloatCode.posInf ≠ FloatCode.nan := Int.ne_of_lt fp64.posInf_lt_nan
  rcases hq with ⟨c, hc, hc'⟩ | hq
  · simp only [Value.float.injEq] at hc
    subst hc
    rcases hc' with e | e | ⟨_, e⟩
    · rw [← e, hn] at hl; exact absurd hl (Int.lt_irrefl _)
    · rw [← e, hn] at hh; exact absurd hh (Int.lt_irrefl _)
    · rw [hn] at e; exact absurd (Int.lt_of_le_of_lt e hh) (Int.lt_irrefl _)
  · simp only [contDiffExtra, Value.float.injEq] at hq
    rcases hq with ⟨_, hl', _⟩ | ⟨hr, _⟩
    · exact hl'
    · exact absurd hr.symm hpn

omit [Boxes.Ambient] in
/-- **Detecting the `+∞` is exact**: a `+∞` from `LINEAR_DIFF` below an upper
neighbour that is neither `+∞` nor NaN comes from a difference `hi − lo` that
overflowed. -/
theorem quant_diff_posInf_of {l h w : Int}
    (hq : contAllowedOf (some (l, h, w)) (.float FloatCode.posInf) ∨
      contDiffExtra (some (l, h, w)) (.float FloatCode.posInf))
    (hlh : FloatCode.canon l ≤ FloatCode.canon h) (hh : FloatCode.canon h < FloatCode.posInf) :
    FloatCode.fsub h l = FloatCode.posInf := by
  have hp : FloatCode.canon FloatCode.posInf = FloatCode.posInf := FloatCode.canon_posInf
  have hpn : FloatCode.posInf ≠ FloatCode.nan := Int.ne_of_lt fp64.posInf_lt_nan
  rcases hq with ⟨c, hc, hc'⟩ | hq
  · simp only [Value.float.injEq] at hc
    subst hc
    exfalso
    rcases hc' with e | e | ⟨_, e⟩
    · rw [← e, hp] at hlh; exact absurd (Int.lt_of_le_of_lt hlh hh) (Int.lt_irrefl _)
    · rw [← e, hp] at hh; exact absurd hh (Int.lt_irrefl _)
    · rw [hp] at e; exact absurd (Int.lt_of_le_of_lt e hh) (Int.lt_irrefl _)
  · simp only [contDiffExtra, Value.float.injEq] at hq
    rcases hq with ⟨hr, _, _⟩ | ⟨_, hd⟩
    · exact absurd hr hpn
    · exact hd

/-! ## Strings: `zero_start` -/

omit [Boxes.Ambient] in
/-- **`Shim.substr_from_one`**: the reference's substring, a start below 1 left of the first
character (D83), is one from position 1 that ends where it ends. The writer calls the engine's
function with the start and length on the right, so its own reading of a start of 0 never
counts. -/
theorem substr_from_one (s : String) (a : Int) (n : Option Nat) :
    Text.substr s a n =
      if 1 ≤ a then Text.substr s a n else Text.substr s 1 (n.map fun n => (a + n - 1).toNat) := by
  split
  · rfl
  · next h =>
    have h0 : (a - 1).toNat = 0 := by omega
    cases n with
    | none => simp [Text.substr, h0]
    | some n =>
      have h1 : (a - 1 + (n : Int)).toNat = (a + n - 1).toNat := by omega
      simp [Text.substr, h0, h1]

end Substrait.Shim
