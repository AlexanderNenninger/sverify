import Sverify.Core.Aggregate
import Sverify.Core.FloatDbl

/-!
# What a statistical aggregate may give (#85)

`VARIANCE`, `STDDEV`, `COVAR_SAMP`/`COVAR_POP` and `CORR` are computed by each
engine's own algorithm, and none documents which (the tier-1 engines use Welford's update with
Chan's merge, or blockwise two-pass with Schubert and Gertz's merge). Before D30 the reference
allowed any value with the generic properties of Welford's update with Chan's merge and of
two-pass; since D30 it is the exact moments rounded once, and these properties (`StatProps`)
are what an engine's algorithm may give (`core/Sverify/Core/AllowedP.lean`). An engine profile
may name a stricter algorithm (`Profile.statAlgo`); without one, these hold. Their constants
are a `StatTol`: Chan's (`StatTol.chan`) for `GENERIC` and `WELFORD_CHAN`, and Schubert and
Gertz's (`StatTol.sg`) for `SCHUBERT_GERTZ`, whose merge falls outside Chan's (ruling 271).

For `n ≤ 2³²` finite values at most `2³⁹⁸` in magnitude, with `u = 2⁻⁵³`,
the exact co-moments `C = Σxy − Σx · Σy / n`, `S_xx`, `S_yy`, and
`Q' = Σ (|xᵢ| + tiny)²` of each side:

* `NULL` exactly where the reference says: no values, a sample of one value,
  and for `CORR` fewer than two pairs or a side whose values are all equal;
* a variance or deviation is `≥ 0`;
* `VAR_*`, `S / d` with `d = n − 1` (sample) or `n` (population), is within
  `(160 n u √(Q' S) + 3970 n² u² Q' + 800 n² u · tiny) / d` (`varTol`);
* `COVAR_*`, `C / d`, is within
  `(k n u (√(Q'_x S_yy) + √(Q'_y S_xx)) + 15 n u √(S_xx S_yy) + 3970 n² u² √(Q'_x Q'_y) + 800 n² u · tiny) / d`
  (`covTol`), `k` 71 for Chan's merge and 107 for Schubert and Gertz's;
* `STDDEV_*` is within `(1 ± u)` of `√(V ± τ)`, stated squared;
* `|CORR| ≤ 1 + 3E/L + 8u`, `E = 447 n u R + 11883 n² u² (Q'_x + Q'_y) + 2379 n² u · tiny`
  (`corrErr`, Chan's constants), for an `R` at least `√(Q' S)` of each side, `√(Q'_x S_yy)`,
  `√(Q'_y S_xx)` and `√(S_xx S_yy)`, when the co-moments of both sides are
  at least `L ≥ 8E` (and `L ≥ 2⁻⁵⁰⁰`, their product at most `2¹⁰⁰⁰`).
  Without such a lower bound `CORR` may be any double.

The core has no square roots, so each property holds for every rational
witness `r ≥ 0` with `r² ≥` the product it bounds. The bounds scale with the
spread of the values: they stay small for values far from zero that vary
little. They hold for the two-pass algorithm (the reference's own,
`twoPass_var_rel`, `twoPass_cov_rel`) and for Welford's update with Chan's
merge in any tree, in the order of operations that `chanVar_rel` and
`chanCov_rel` state (with
`core_var_chan`, `core_cov_chan` and `core_corr_chan` the
properties themselves, the `CORR` formula of `core_corr_chan` included), and
for two-pass blocks with Schubert and Gertz's merge (`SCHUBERT_GERTZ`) at `StatTol.sg`
(`core_var_polars`, `core_cov_polars`, `core_corr_polars`), all in `float-bounds/`. The textbook formula `Σx² − (Σx)²/n`
cancels catastrophically and is not covered. A NaN or an infinity among the
values gives the reference's own value. Finite values outside the range above
(`Stat.fits`) allow any double: the reference's value there is the exact moments
rounded once, and an engine's algorithm may overflow on the way or round
differently (`[1e150, 3e150]`, `[1e308, 1e308]`; `polars-var-bound`,
`duckdb-var-stddev`; #1486, D30).

Since D30 the reference's own value is one value, the exact moments rounded
once (`varOf`, `covOf`, `corrOf` in `Aggregate.lean`), and `StatProps` is what
an engine's algorithm may give (`StatAlgo "GENERIC"`, `"WELFORD_CHAN"` and
`"SCHUBERT_GERTZ"`, `core/Sverify/Core/AllowedP.lean`). The three axioms that made Lean's native
two-pass results meet these properties (`varOf_props`, `covOf_props`,
`corrOf_props`) are retired with it.
-/

namespace Substrait.Stat
variable [Boxes.Ambient]

/-- The unit roundoff, `2⁻⁵³`. -/
def u : Rat := 1 / 2 ^ 53

/-- The smallest normal double, `2⁻¹⁰²²`. -/
def tiny : Rat := 1 / 2 ^ 1022

/-- The value of a finite double code (`FloatCode.scaled` is it times `2¹⁰⁷⁴`). -/
def val (c : Int) : Rat := (FloatCode.scaled c : Rat) / 2 ^ 1074

def absQ (q : Rat) : Rat := if q < 0 then -q else q

/-- `Q' = Σ (|xᵢ| + tiny)²`, the magnitude the bounds scale with. -/
def qsum (xs : List Rat) : Rat := (xs.map fun x => (absQ x + tiny) ^ 2).sum

/-- The co-moment `Σxy − Σx · Σy / n` of exact values. -/
def comoment (ps : List (Rat × Rat)) : Rat :=
  (ps.map fun p => p.1 * p.2).sum - (ps.map (·.1)).sum * (ps.map (·.2)).sum / ps.length

/-- The error bound of `VAR_*`, `S / d`, for an `r ≥ √(Q' S)`. -/
def varTol (n d : Nat) (r Q : Rat) : Rat :=
  (160 * n * u * r + 3970 * n ^ 2 * u ^ 2 * Q + 800 * n ^ 2 * u * tiny) / d

/-- The constants of an algorithm's `COVAR_*` and `CORR` bounds (ruling 271):
`covTol`'s leading coefficient and `corrErr`'s three. `VAR_*`'s `varTol` is
the same for every algorithm. -/
structure StatTol where
  cov : Rat
  corrR : Rat
  corrQ : Rat
  corrT : Rat

/-- Welford's update with Chan's merge, and two-pass (`core_cov_chan`,
`core_corr_chan`). -/
def StatTol.chan : StatTol := ⟨71, 447, 11883, 2379⟩

/-- Two-pass blocks with Schubert and Gertz's merge (`SCHUBERT_GERTZ`,
`core_cov_polars`, whose co-moment's leading constant is 106). Its `CORR`
constants are Chan's: the co-moments fit them (`core_corr_polars`). -/
def StatTol.sg : StatTol := ⟨107, 447, 11883, 2379⟩

/-- The error bound of `COVAR_*`, `C / d`, for `r₁ ≥ √(Q'_x S_yy)`,
`r₂ ≥ √(Q'_y S_xx)`, `r_s ≥ √(S_xx S_yy)` and `r_q ≥ √(Q'_x Q'_y)`. -/
def covTol (t : StatTol) (n d : Nat) (r1 r2 rs rq : Rat) : Rat :=
  (t.cov * n * u * (r1 + r2) + 15 * n * u * rs + 3970 * n ^ 2 * u ^ 2 * rq
    + 800 * n ^ 2 * u * tiny) / d

/-- Chan's `covTol` is the one before ruling 271. -/
example : covTol .chan = fun (n d : Nat) (r1 r2 rs rq : Rat) => (71 * n * u * (r1 + r2)
    + 15 * n * u * rs + 3970 * n ^ 2 * u ^ 2 * rq + 800 * n ^ 2 * u * tiny) / d := rfl

/-- The error bound of the three co-moments of `CORR`, for an `R` at least
`√(Q' S)` of each side, `√(Q'_x S_yy)`, `√(Q'_y S_xx)` and `√(S_xx S_yy)`, and
`Q = Q'_x + Q'_y`. -/
def corrErr (t : StatTol) (n : Nat) (R Q : Rat) : Rat :=
  t.corrR * n * u * R + t.corrQ * n ^ 2 * u ^ 2 * Q + t.corrT * n ^ 2 * u * tiny

/-- Chan's `corrErr` is the one before ruling 271. -/
example : corrErr .chan = fun (n : Nat) (R Q : Rat) =>
    447 * n * u * R + 11883 * n ^ 2 * u ^ 2 * Q + 2379 * n ^ 2 * u * tiny := rfl

/-- At most `2³²` doubles, each at most `2³⁹⁸` in magnitude (finite). -/
def fits (cs : List Int) : Bool :=
  cs.length ≤ 2 ^ 32 && cs.all fun c => (FloatCode.scaled c).natAbs ≤ 2 ^ 1472

/-- A deviation `σ` near `√V` with `V` within `τ`: squared,
`(σ − u·tiny)² ≤ (1 + u)² (V + τ)` (where `σ > u·tiny`) and
`(1 − u)² (V − τ) ≤ (σ + u·tiny)²`. -/
def sdNear (σ V τ : Rat) : Prop :=
  (σ ≤ u * tiny ∨ (σ - u * tiny) ^ 2 ≤ (1 + u) ^ 2 * (V + τ)) ∧
    (1 - u) ^ 2 * (V - τ) ≤ (σ + u * tiny) ^ 2

/-- Every value a double. -/
def allInts (vs : List Value) : Prop := ∀ w ∈ vs, ∃ i, w = .float i

instance (vs : List Value) : Decidable (allInts vs) :=
  if h : vs.all (fun | .float _ => true | _ => false) then
    isTrue fun w hw => by
      have := List.all_eq_true.mp h w hw
      cases w <;> simp_all
  else isFalse fun h' => h (List.all_eq_true.mpr fun w hw => by
    obtain ⟨i, rfl⟩ := h' w hw; rfl)

/-! The three properties below read the result by its canonical code (`varStat`,
`covStat` and `corrStat` pass it): a result of `-0.0`, which IEEE arithmetic gives where
negative products underflow, meets them as `0.0` does (#4441, ruling 510). -/

/-- The properties of `VAR_*` (`sqrt = false`) or `STDDEV_*` of the doubles
`cs`, for a non-`NULL` result `c`: `≥ 0`, and within `varTol r` of
`V = S / d` for every `r ≥ √(Q' S)`. -/
def varProps (sample sqrt : Bool) (cs : List Int) (c : Int) : Prop :=
  let xs := cs.map val
  let d := if sample then cs.length - 1 else cs.length
  let S := comoment (xs.map fun x => (x, x))
  let Q := qsum xs
  0 ≤ c ∧ ∀ r : Rat, 0 ≤ r → Q * S ≤ r * r →
    let τ := varTol cs.length d r Q
    if sqrt then sdNear (val c) (S / d) τ else absQ (val c - S / d) ≤ τ

/-- The property of `COVAR_*` of the pairs `ps`, for a non-`NULL` result `c`:
within `covTol t` of `C / d` for every set of witnesses. -/
def covProps (t : StatTol) (sample : Bool) (ps : List (Int × Int)) (c : Int) : Prop :=
  let qs := ps.map fun p => (val p.1, val p.2)
  let d := if sample then ps.length - 1 else ps.length
  let sx := comoment (qs.map fun q => (q.1, q.1))
  let sy := comoment (qs.map fun q => (q.2, q.2))
  let Qx := qsum (qs.map (·.1))
  let Qy := qsum (qs.map (·.2))
  ∀ r1 r2 rs rq : Rat, 0 ≤ r1 → 0 ≤ r2 → 0 ≤ rs → 0 ≤ rq →
    Qx * sy ≤ r1 * r1 → Qy * sx ≤ r2 * r2 → sx * sy ≤ rs * rs → Qx * Qy ≤ rq * rq →
    absQ (val c - comoment qs / d) ≤ covTol t ps.length d r1 r2 rs rq

/-- The property of `CORR` of the pairs `ps`, for a non-`NULL` result `c`. -/
def corrProps (t : StatTol) (ps : List (Int × Int)) (c : Int) : Prop :=
  let qs := ps.map fun p => (val p.1, val p.2)
  let sx := comoment (qs.map fun q => (q.1, q.1))
  let sy := comoment (qs.map fun q => (q.2, q.2))
  let Qx := qsum (qs.map (·.1))
  let Qy := qsum (qs.map (·.2))
  ∀ R L : Rat, 0 ≤ R →
    (∀ a ∈ [Qx, Qy, sx], ∀ b ∈ [sx, sy], a * b ≤ R * R) →
    8 * corrErr t ps.length R (Qx + Qy) ≤ L → 1 / 2 ^ 500 ≤ L → L ≤ sx → L ≤ sy →
      sx * sy ≤ 2 ^ 1000 →
      absQ (val c) ≤ 1 + 3 * corrErr t ps.length R (Qx + Qy) / L + 8 * u

omit [Boxes.Ambient] in
/-- A side's co-moment is at most its `Q'`. -/
theorem comoment_self_le_qsum (xs : List Rat) : comoment (xs.map fun x => (x, x)) ≤ qsum xs := by
  have hsum : (xs.map fun x => x * x).sum ≤ (xs.map fun x => (absQ x + tiny) ^ 2).sum := by
    induction xs with
    | nil => exact Rat.le_refl
    | cons x xs ih =>
      have ht : 0 ≤ tiny := by unfold tiny; decide +kernel
      have ha : 0 ≤ absQ x ∧ absQ x * absQ x = x * x := by unfold absQ; split <;> grind
      have h1 := Rat.mul_nonneg ha.1 ht
      have h2 := Rat.mul_nonneg ht ht
      simp only [List.map_cons, List.sum_cons]
      grind
  have hsq : 0 ≤ xs.sum * xs.sum / (xs.length : Rat) := by
    have hs : 0 ≤ xs.sum * xs.sum := by
      rcases Rat.le_total (a := 0) (b := xs.sum) with h | h
      · exact Rat.mul_nonneg h h
      · have := Rat.mul_nonneg (a := -xs.sum) (b := -xs.sum) (by grind) (by grind)
        grind
    rw [Rat.div_def]
    rcases Rat.le_iff_lt_or_eq.mp (Rat.natCast_nonneg (a := xs.length)) with hn | hn
    · exact Rat.mul_nonneg hs (Rat.le_of_lt (Rat.inv_pos.mpr hn))
    · rw [← hn]; simp
  simp only [comoment, qsum, List.map_map, Function.comp_def, List.map_id', List.length_map]
  grind

omit [Boxes.Ambient] in
/-- **`corrProps` doesn't depend on which side comes first** (#5198): the pairs with
their sides exchanged have the same property. So `core_corr_chan`, whose update
reads the new mean of the pair's second side, covers an engine that reads the
first side's. The hypotheses of `corrProps` leave out `S_yy · S_yy ≤ R²`, which
follows from `Q'_y · S_yy ≤ R²`. -/
theorem corrProps_swap (t : StatTol) (ps : List (Int × Int)) (c : Int) :
    corrProps t (ps.map Prod.swap) c ↔ corrProps t ps c := by
  have key : ∀ ps : List (Int × Int), corrProps t ps c → corrProps t (ps.map Prod.swap) c := by
    intro ps h
    simp only [corrProps, List.map_map, Function.comp_def, Prod.fst_swap, Prod.snd_swap,
      List.length_map] at h ⊢
    intro R L hR hab hE hL hy hx hxy
    have hle := comoment_self_le_qsum (ps.map fun p => val p.1)
    simp only [List.map_map, Function.comp_def] at hle
    have hpos : (0 : Rat) ≤ 1 / 2 ^ 500 := by decide +kernel
    have hsx := Rat.le_trans hpos (Rat.le_trans hL hx)
    have hmul := Rat.mul_le_mul_of_nonneg_right hle hsx
    rw [Rat.add_comm (qsum _) (qsum _)] at hE ⊢
    refine h R L hR ?_ hE hL hx hy (Rat.mul_comm _ _ ▸ hxy)
    simp only [List.mem_cons, List.not_mem_nil, or_false, forall_eq_or_imp, forall_eq] at hab ⊢
    grind
  refine ⟨fun h => ?_, key ps⟩
  have := key _ h
  rwa [List.map_map, Prod.swap_swap_eq, List.map_id] at this

end Stat

open Stat

variable [Boxes.Ambient]
/-- `VAR_*` / `STDDEV_*` of `vs` may give `v`: `NULL` where the reference
says; the properties for finite values inside `fits`; any double for finite
values outside it (#1486); the reference's own value where a value is NaN or
infinite. -/
def varStat (sample sqrt : Bool) (vs : List Value) (v : Value) : Prop :=
  if vs = [] ∨ (sample = true ∧ vs.length = 1) then v = .null
  else if allInts vs ∧ fits ((floatsOf vs).map FloatCode.canon) = true then
    ∃ c, v = .float c ∧ varProps sample sqrt ((floatsOf vs).map FloatCode.canon) (FloatCode.canon c)
  else if allInts vs ∧ nonFinite vs = none then True
  else v = (AggFn.var sample sqrt).apply vs

/-- `COVAR_*` of `vs` may give `v`, at the constants `t`. -/
def covStat (t : StatTol) (sample : Bool) (vs : List Value) (v : Value) : Prop :=
  if (pairsOf vs).isEmpty = true ∨ (sample = true ∧ (pairsOf vs).length = 1) then v = .null
  else if fits ((pairsOf vs).map (·.1) ++ (pairsOf vs).map (·.2)) = true then
    ∃ c, v = .float c ∧ covProps t sample (pairsOf vs) (FloatCode.canon c)
  else if nonFinite (pairCodes (pairsOf vs)) = none then True
  else v = (AggFn.cov sample).apply vs

/-- `CORR` of `vs` may give `v`, at the constants `t`. -/
def corrStat (t : StatTol) (vs : List Value) (v : Value) : Prop :=
  if (pairsOf vs).length < 2 ∨ ((pairsOf vs).map (·.1)).all
        (· == ((pairsOf vs).map (·.1)).headD 0) = true ∨
      ((pairsOf vs).map (·.2)).all (· == ((pairsOf vs).map (·.2)).headD 0) = true then
    v = .null
  else if fits ((pairsOf vs).map (·.1) ++ (pairsOf vs).map (·.2)) = true then
    ∃ c, v = .float c ∧ corrProps t (pairsOf vs) (FloatCode.canon c)
  else if nonFinite (pairCodes (pairsOf vs)) = none then True
  else v = AggFn.corr.apply vs

/-- The values a statistical aggregate `f` of `vs` may give: `NULL` where the
reference says, otherwise a result with the generic properties for finite
values in range, any double for finite values outside it (`Stat.fits`), and
the reference's own value where a value is NaN or infinite, at the
constants `t`. -/
def StatProps (t : StatTol) (f : AggFn) (vs : List Value) (v : Value) : Prop :=
  match f with
  | .var sample sqrt => varStat sample sqrt vs v
  | .cov sample => covStat t sample vs v
  | .corr => corrStat t vs v
  | _ => v = f.apply vs

/-! ## The NaN guard of a written variance (DD-3)

`VAR_POP` and `STDDEV_POP` of one value are `0` whatever the value, NaN
included, where an engine follows `duckdb-var-pop-one-value` (upstream DD-3);
`varStat` asks for the reference's NaN. `Stat.nanGuard` is the guarded
expression `CASE WHEN n ≤ k THEN NULL WHEN COUNT(isnan(x)) > 0 THEN NaN ELSE
body END` (an infinity raises first, #257); `Stat.nanGuard_varStat` says it
gives what `varStat` allows whenever `body` does on finite values. -/

namespace Stat

/-- The written variance: `NULL` for no values or a sample of one, NaN where
a value is NaN, else the engine's `body`. -/
def nanGuard (sample : Bool) (vs : List Value) (body : Value) : Value :=
  if vs = [] ∨ (sample = true ∧ vs.length = 1) then .null
  else if anyCode (fun c => decide (FloatCode.nan ≤ c)) vs then .float FloatCode.nan
  else body

omit [Boxes.Ambient] in
set_option exponentiation.threshold 2100 in
/-- A NaN's code is past `fits`'s range. -/
private theorem not_fits_of_nan {vs : List Value} {c : Int} (hc : .float c ∈ vs)
    (hn : FloatCode.nan ≤ FloatCode.canon c) : fits ((floatsOf vs).map FloatCode.canon) = false := by
  have hM : 2 ^ 1472 < FloatCode.maxMag := by
    rw [FloatCode.maxMag_def]
    exact Nat.lt_of_lt_of_le (Nat.pow_lt_pow_right (by decide) (by decide))
      (Nat.le_mul_of_pos_left _ (by decide))
  have hnan := nan_eq
  have hs : ¬ (FloatCode.scaled (FloatCode.canon c)).natAbs ≤ 2 ^ 1472 := by
    generalize FloatCode.canon c = c' at hn ⊢
    unfold FloatCode.scaled
    generalize (2 : Nat) ^ 1472 = A at hM ⊢
    generalize FloatCode.maxMag = M at hM hnan
    split <;> omega
  simp only [fits, Bool.and_eq_false_iff, List.all_eq_false]
  exact .inr ⟨FloatCode.canon c, List.mem_map.mpr ⟨c, mem_floatsOf.mpr hc, rfl⟩, by simpa using hs⟩

/-- **The NaN guard is sound for `VAR_*` and `STDDEV_*`.** If the engine's
`body` meets `varStat` on finite values, the guarded expression meets it on
every input without an infinity (where the written plan raises, #257). -/
theorem nanGuard_varStat {sample sqrt : Bool} {vs : List Value} {body : Value}
    (hfin : (∀ c ∈ floatsOf vs, FloatCode.IsFin (FloatCode.canon c)) → varStat sample sqrt vs body)
    (hinf : ∀ c ∈ floatsOf vs, ¬ FloatCode.IsFin (FloatCode.canon c) → FloatCode.nan ≤ FloatCode.canon c) :
    varStat sample sqrt vs (nanGuard sample vs body) := by
  unfold nanGuard
  by_cases hd : vs = [] ∨ (sample = true ∧ vs.length = 1)
  · simp only [varStat, hd, ite_true]
  by_cases ha : anyCode (fun c => decide (FloatCode.nan ≤ c)) vs = true
  · obtain ⟨w, hw, hp⟩ := List.any_eq_true.mp ha
    cases w with
    | float c =>
      have hn : FloatCode.nan ≤ FloatCode.canon c := by simpa using hp
      have hnf : nonFinite vs = some FloatCode.nan := by simp [nonFinite, ha]
      have hs : (sample && vs.length == 1) = false := by
        cases sample <;> simp_all
      simp only [varStat, hd, ite_false, not_fits_of_nan hw hn, Bool.false_eq_true, and_false,
        ha, ite_true, hnf, reduceCtorEq]
      rcases vs with _ | ⟨v0, vs'⟩
      · simp at hw
      · simp only [AggFn.apply, varOf, varNull, hs, hnf, Bool.false_eq_true, ite_false]
    | _ => simp at hp
  · simp only [ha, ite_false, Bool.false_eq_true, hd]
    exact hfin fun c hc => Classical.byContradiction fun h => ha (List.any_eq_true.mpr
      ⟨.float c, mem_floatsOf.mp hc, by simpa using hinf c hc h⟩)

omit [Boxes.Ambient] in
/-- **The NaN guard fires on `stat_degenerate`'s extra** (ruling 295 T2): a
population variance or deviation of exactly one double that is NaN or
infinite is the guard's NaN, the reference's value there
(`varOf_one_nonFinite`), unless it is an infinity, where the reference raises
(`AggFn.nanCase`, #257). -/
theorem nanGuard_one_nonFinite {c : Int} {body : Value} (hd : FloatCode.Dbl c)
    (h : (nonFinite [.float c]).isSome) (hinf : c ≠ FloatCode.posInf ∧ c ≠ FloatCode.negInf) :
    nanGuard false [.float c] body = .float FloatCode.nan := by
  have hp := FloatCode.posInf_eq
  have hn := FloatCode.negInf_eq
  have hq := nan_eq
  have hcan : FloatCode.canon c = FloatCode.nan := by
    by_cases h3 : c = FloatCode.nan
    · subst h3; exact FloatCode.canon_of_isRef FloatCode.isRef_nan
    by_cases h4 : c = FloatCode.negNan
    · subst h4; exact fp64.canon_negNan
    exfalso
    have hfin : FloatCode.IsFin (FloatCode.canon c) := by
      by_cases h5 : c = FloatCode.negZero
      · subst h5
        rw [show FloatCode.canon FloatCode.negZero = 0 from fp64.canon_negZero]
        exact ⟨by omega, by omega⟩
      · have hf := hd.isFin hinf.1 hinf.2 h3 h4 h5
        have h6 := hf.2
        have := fp64.posInf_eq; have := fp64.nan_eq
        have hmm : (FloatCode.maxMag : Int) = (fp64.maxMag : Int) := rfl
        rwa [FloatCode.canon_of_isRef ⟨Int.le_of_lt hf.1, by omega⟩]
    have hnf := nonFinite_of_fin (cs := [c]) (by simpa using hfin)
    simp only [List.map_cons, List.map_nil] at hnf
    rw [hnf] at h
    exact absurd h (by simp)
  unfold nanGuard
  simp [anyCode, hcan]

end Stat

/-! ### `CORR`'s degenerate case by its values (ruling 295 S4)

`corrOf` tests a side by its co-moment, `corrStat` by its values; on the codes
of doubles the two agree (`corrNull_iff`). -/

section Degenerate
open FloatCode

omit [Boxes.Ambient] in
/-- A double's canonical code is `0` or `±(2m + 1)` with `m ≥ 1`. -/
theorem Dbl.odd_or_zero {c : Int} (hd : Dbl c) (hc : canon c = c) :
    c = 0 ∨ (c % 2 = 1 ∧ 3 ≤ c.natAbs) := by
  have := fp64.posInf_eq; have := fp64.negInf_eq; have := fp64.nan_eq
  have hne := fp64.canon_ne c
  rw [show fp64.canon c = c from hc] at hne
  simp only [Dbl, FloatFormat.Dbl, FloatFormat.dbl, Bool.or_eq_true, beq_iff_eq, Bool.and_eq_true,
    decide_eq_true_eq] at hd
  rcases hd with ((((((h | h) | h) | h) | h) | h) | ⟨⟨⟨h1, h2⟩, _⟩, _⟩)
  · exact .inl h
  · exact absurd h hne.1
  · right; rcases Int.natAbs_eq c with e | e <;> omega
  · right; rcases Int.natAbs_eq c with e | e <;> omega
  · right; rcases Int.natAbs_eq c with e | e <;> omega
  · exact absurd h hne.2
  · right; rcases Int.natAbs_eq c with e | e <;> omega

omit [Boxes.Ambient] in
/-- Distinct doubles have distinct scaled values. -/
theorem scaled_inj {c d : Int} (hc : c = 0 ∨ (c % 2 = 1 ∧ 3 ≤ c.natAbs))
    (hd : d = 0 ∨ (d % 2 = 1 ∧ 3 ≤ d.natAbs)) (h : scaled c = scaled d) : c = d := by
  unfold scaled at h
  rcases Int.natAbs_eq c with hc' | hc' <;> rcases Int.natAbs_eq d with hd' | hd' <;>
    split at h <;> split at h <;> omega

omit [Boxes.Ambient] in
/-- Lagrange's identity read backwards: `Σ (x − c)² = 0` makes every scaled
value `c`'s. -/
theorem scaled_eq_of_devSq_zero (c : Int) :
    ∀ cs : List Int, devSq c cs = 0 → ∀ x ∈ cs, scaled x = scaled c
  | [], _ => by simp
  | y :: cs, h => by
    have hn := devSq_nonneg c cs
    have hsq : 0 ≤ (scaled y - scaled c) * (scaled y - scaled c) := by
      rcases Int.le_total 0 (scaled y - scaled c) with h | h
      · exact Int.mul_nonneg h h
      · rw [← Int.neg_mul_neg]; exact Int.mul_nonneg (by omega) (by omega)
    rw [devSq_cons] at h
    have h0 : (scaled y - scaled c) * (scaled y - scaled c) = 0 := by omega
    have hy : scaled y = scaled c := by
      rcases Int.mul_eq_zero.mp h0 with h' | h' <;> omega
    intro x hx
    rcases List.mem_cons.mp hx with rfl | hx
    · exact hy
    · exact scaled_eq_of_devSq_zero c cs (by omega) x hx

omit [Boxes.Ambient] in
theorem devSq_eq_zero_of_scaled (c : Int) :
    ∀ cs : List Int, (∀ x ∈ cs, scaled x = scaled c) → devSq c cs = 0
  | [], _ => by simp [devSq]
  | y :: cs, h => by
    have ih := devSq_eq_zero_of_scaled c cs fun x hx => h x (List.mem_cons_of_mem _ hx)
    have hy := h y (List.mem_cons_self ..)
    rw [devSq_cons, hy, ih]
    simp

omit [Boxes.Ambient] in
/-- **A side's co-moment is `0` exactly where its doubles are all equal.** -/
theorem comomentNum_zero_iff {cs : List Int}
    (hc : ∀ x ∈ cs, x = 0 ∨ (x % 2 = 1 ∧ 3 ≤ x.natAbs)) :
    (comomentNum cs == 0) = cs.all (· == cs.headD 0) := by
  cases cs with
  | nil => rfl
  | cons c cs =>
    have h1 := comomentNum_nonneg cs
    have h2 := devSq_nonneg c cs
    have hcons := comomentNum_cons c cs
    apply Bool.eq_iff_iff.mpr
    simp only [beq_iff_eq, List.headD_cons, List.all_cons, beq_self_eq_true, Bool.true_and,
      List.all_eq_true]
    constructor
    · intro h x hx
      exact scaled_inj (hc x (List.mem_cons_of_mem _ hx)) (hc c (List.mem_cons_self ..))
        (scaled_eq_of_devSq_zero c cs (by omega) x hx)
    · intro h
      have hall : ∀ x ∈ c :: cs, x = c := by
        intro x hx
        rcases List.mem_cons.mp hx with rfl | hx
        · rfl
        · exact h x hx
      have hz : ∀ ds : List Int, (∀ x ∈ ds, x = c) → comomentNum ds = 0 := by
        intro ds
        induction ds with
        | nil => intro _; simp [comomentNum, sqSumOf, scaledSum]
        | cons d ds ih =>
          intro hd
          rw [comomentNum_cons, ih fun x hx => hd x (List.mem_cons_of_mem _ hx),
            devSq_eq_zero_of_scaled d ds fun x hx => by
              rw [hd x (List.mem_cons_of_mem _ hx), hd d (List.mem_cons_self ..)]]
          rfl
      exact hz _ hall

omit [Boxes.Ambient] in
/-- **`corrNull` is the reference's degenerate `CORR` by its values**
(ruling 295 S4): fewer than two pairs, or a side whose codes are all equal,
as `corrStat` states it, for the pairs of doubles `pairsOf` gives. -/
theorem corrNull_iff {ps : List (Int × Int)} (hd : ∀ p ∈ ps, Dbl p.1 ∧ Dbl p.2)
    (hc : ∀ p ∈ ps, canon p.1 = p.1 ∧ canon p.2 = p.2) :
    corrNull ps = (decide (ps.length < 2) || (ps.map (·.1)).all (· == (ps.map (·.1)).headD 0) ||
      (ps.map (·.2)).all (· == (ps.map (·.2)).headD 0)) := by
  have hx : ∀ x ∈ ps.map (·.1), x = 0 ∨ (x % 2 = 1 ∧ 3 ≤ x.natAbs) := by
    intro x hx
    obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hx
    exact Dbl.odd_or_zero (hd p hp).1 (hc p hp).1
  have hy : ∀ x ∈ ps.map (·.2), x = 0 ∨ (x % 2 = 1 ∧ 3 ≤ x.natAbs) := by
    intro x hx
    obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hx
    exact Dbl.odd_or_zero (hd p hp).2 (hc p hp).2
  simp only [corrNull, comomentNum_zero_iff hx, comomentNum_zero_iff hy]

end Degenerate

/-! ## The NULL cases of a written correlation (rulings 374, 665)

Engines differ on `CORR` of one pair and of a side whose values are all equal, where the reference is
NULL (`stat_degenerate`), so a written query decides the case itself, by the number of pairs and by
each side's flatness. How a side is found flat is the engine's: `MIN(x) = MAX(x)` where
NaN is the greatest value (`flat_iff_min_eq_max`), a guard of its own where `min` and `max` skip NaN. -/

namespace Stat
open FloatCode

/-- The code of a double of the reference: the one zero `0`, or `±(2m + 1)`
for a magnitude `m ≥ 1` (`FloatFormat.ofMag`). `canon` gives one for each
code a column holds. -/
def IsValueCode (c : Int) : Prop := c = 0 ∨ (c % 2 = 1 ∧ 3 ≤ c.natAbs)

omit [Boxes.Ambient] in
/-- **A side's numerator is `0` only where its doubles are all equal.** -/
theorem all_eq_of_comomentNum_zero {cs : List Int} (hc : ∀ x ∈ cs, IsValueCode x)
    (h : comomentNum cs = 0) : cs.all (· == cs.headD 0) = true := by
  simpa [h] using (comomentNum_zero_iff hc).symm

set_option exponentiation.threshold 2100 in
omit [Boxes.Ambient] in
/-- A NaN is past `fits`'s range. -/
theorem fits_false_of_nan {cs : List Int} (h : nan ∈ cs) : fits cs = false := by
  have hM : 2 ^ 1472 < maxMag := by
    rw [maxMag_def]
    exact Nat.lt_of_lt_of_le (Nat.pow_lt_pow_right (by decide) (by decide))
      (Nat.le_mul_of_pos_left _ (by decide))
  have hnan := nan_eq
  have hs : ¬ (scaled nan).natAbs ≤ 2 ^ 1472 := by
    unfold scaled
    generalize (2 : Nat) ^ 1472 = A at hM ⊢
    generalize nan = q at hnan ⊢
    generalize maxMag = M at hM hnan
    split <;> omega
  simp only [fits, Bool.and_eq_false_iff, List.all_eq_false]
  exact .inr ⟨nan, h, by simpa using hs⟩

/-- `CORR` as written: NULL for fewer than two pairs or a flat side (`fx`, `fy`: was the side found
flat), NaN where a value is NaN, else the engine's `body`. -/
def corrGuard (vs : List Value) (fx fy : Bool) (body : Value) : Value :=
  if decide ((pairsOf vs).length < 2) || fx || fy then .null
  else if anyCode (fun c => decide (nan ≤ c)) (pairCodes (pairsOf vs)) then .float nan
  else body

omit [Boxes.Ambient] in
/-- **`MIN = MAX` exactly where a side's values are all equal**, NaN the greatest and equal to itself,
and the two zeros one value (`canon`). -/
theorem flat_iff_min_eq_max {cs : List Int} {mn mx : Int} (hmn : mn ∈ cs) (hmx : mx ∈ cs)
    (hlo : ∀ c ∈ cs, mn ≤ c) (hhi : ∀ c ∈ cs, c ≤ mx) :
    (mn == mx) = cs.all (· == cs.headD 0) := by
  cases cs with
  | nil => cases hmn
  | cons a cs =>
    apply Bool.eq_iff_iff.mpr
    simp only [beq_iff_eq, List.all_eq_true, List.headD_cons]
    constructor
    · intro e c hc
      have h1 := hlo c hc
      have h2 := hhi c hc
      have h3 := hlo a (List.mem_cons_self ..)
      have h4 := hhi a (List.mem_cons_self ..)
      omega
    · intro h
      rw [h mn hmn, h mx hmx]

omit [Boxes.Ambient] in
theorem canon_pairsOf {vs : List Value} {p : Int × Int} (hp : p ∈ pairsOf vs) :
    canon p.1 = p.1 ∧ canon p.2 = p.2 := by
  simp only [pairsOf, List.mem_filterMap] at hp
  obtain ⟨v, -, hv⟩ := hp
  match v, hv with
  | .list [.float a, .float b], hv =>
    simp only [Option.some.injEq] at hv
    subst hv
    exact ⟨canon_idem a, canon_idem b⟩

omit [Boxes.Ambient] in
/-- A NaN among the pairs' codes is one of the sides' codes, `nan` itself. -/
theorem nan_mem_of_anyCode {ps : List (Int × Int)}
    (hle : ∀ p ∈ ps, p.1 ≤ nan ∧ p.2 ≤ nan) (hcan : ∀ p ∈ ps, canon p.1 = p.1 ∧ canon p.2 = p.2)
    (h : anyCode (fun c => decide (nan ≤ c)) (pairCodes ps) = true) :
    nan ∈ ps.map (·.1) ++ ps.map (·.2) := by
  simp only [anyCode, pairCodes, List.any_flatMap, List.any_eq_true, List.any_cons, List.any_nil,
    Bool.or_false, Bool.or_eq_true, decide_eq_true_eq] at h
  obtain ⟨p, hp, h⟩ := h
  simp only [List.mem_append, List.mem_map]
  rcases h with h | h
  · rw [(hcan p hp).1] at h; exact .inl ⟨p, hp, by have := (hle p hp).1; omega⟩
  · rw [(hcan p hp).2] at h; exact .inr ⟨p, hp, by have := (hle p hp).2; omega⟩

omit [Boxes.Ambient] in
theorem nonFinite_of_anyCode {vs : List Value}
    (h : anyCode (fun c => decide (nan ≤ c)) vs = true) : nonFinite vs = some nan := by
  simp [nonFinite, h]

set_option exponentiation.threshold 2200 in
/-- **`Stat.corrGuard_corrStat`**: the written `CORR` gives what `corrStat` allows on every input
without an infinity (where the written plan raises, #257), wherever the engine's own `body` does on
pairs without a NaN: NULL exactly where the reference says, and the reference's NaN. -/
theorem corrGuard_corrStat {t : StatTol} {vs : List Value} {fx fy : Bool} {body : Value}
    (hfx : fx = ((pairsOf vs).map (·.1)).all (· == ((pairsOf vs).map (·.1)).headD 0))
    (hfy : fy = ((pairsOf vs).map (·.2)).all (· == ((pairsOf vs).map (·.2)).headD 0))
    (hle : ∀ p ∈ pairsOf vs, p.1 ≤ nan ∧ p.2 ≤ nan)
    (hcode : ∀ p ∈ pairsOf vs, IsValueCode p.1 ∧ IsValueCode p.2)
    (hfin : anyCode (fun c => decide (nan ≤ c)) (pairCodes (pairsOf vs)) = false →
      corrStat t vs body) :
    corrStat t vs (corrGuard vs fx fy body) := by
  have hap : AggFn.corr.apply vs = corrOf vs := by cases vs <;> rfl
  unfold corrGuard
  rw [hfx, hfy]
  by_cases hD : (pairsOf vs).length < 2 ∨
      ((pairsOf vs).map (·.1)).all (· == ((pairsOf vs).map (·.1)).headD 0) = true ∨
      ((pairsOf vs).map (·.2)).all (· == ((pairsOf vs).map (·.2)).headD 0) = true
  · have hg : (decide ((pairsOf vs).length < 2) ||
        ((pairsOf vs).map (·.1)).all (· == ((pairsOf vs).map (·.1)).headD 0) ||
        ((pairsOf vs).map (·.2)).all (· == ((pairsOf vs).map (·.2)).headD 0)) = true := by
      rw [Bool.or_eq_true, Bool.or_eq_true]
      rcases hD with h | h | h
      · exact .inl (.inl (decide_eq_true h))
      · exact .inl (.inr h)
      · exact .inr h
    simp only [hg, ↓reduceIte]
    unfold corrStat
    simp only [hD, ↓reduceIte]
  · obtain ⟨hlen, hrest⟩ := not_or.mp hD
    obtain ⟨hflx, hfly⟩ := not_or.mp hrest
    have hg : (decide ((pairsOf vs).length < 2) ||
        ((pairsOf vs).map (·.1)).all (· == ((pairsOf vs).map (·.1)).headD 0) ||
        ((pairsOf vs).map (·.2)).all (· == ((pairsOf vs).map (·.2)).headD 0)) = false := by
      rw [Bool.or_eq_false_iff, Bool.or_eq_false_iff]
      exact ⟨⟨decide_eq_false hlen, Bool.eq_false_iff.mpr hflx⟩, Bool.eq_false_iff.mpr hfly⟩
    simp only [hg, Bool.false_eq_true, ↓reduceIte]
    by_cases hn : anyCode (fun c => decide (nan ≤ c)) (pairCodes (pairsOf vs)) = true
    · simp only [hn, ↓reduceIte]
      have hnf := nonFinite_of_anyCode hn
      have hfit := fits_false_of_nan (nan_mem_of_anyCode hle (fun p hp => canon_pairsOf hp) hn)
      have hnx : comomentNum ((pairsOf vs).map (·.1)) ≠ 0 := fun h0 =>
        hflx (all_eq_of_comomentNum_zero (fun c hc => by
          obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hc; exact (hcode p hp).1) h0)
      have hny : comomentNum ((pairsOf vs).map (·.2)) ≠ 0 := fun h0 =>
        hfly (all_eq_of_comomentNum_zero (fun c hc => by
          obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hc; exact (hcode p hp).2) h0)
      have hc : (decide ((pairsOf vs).length < 2) || comomentNum ((pairsOf vs).map (·.1)) == 0 ||
          comomentNum ((pairsOf vs).map (·.2)) == 0) = false := by
        simp [hlen, hnx, hny]
      unfold corrStat
      simp only [hD, hfit, hnf, Bool.false_eq_true, reduceCtorEq, ↓reduceIte, hap]
      unfold corrOf
      simp only [hc, Bool.false_eq_true, ↓reduceIte, hnf]
    · simp only [Bool.not_eq_true] at hn
      simp only [hn, Bool.false_eq_true, ↓reduceIte]
      exact hfin hn

end Stat

/-! ### `stat_degenerate`'s scope at the degenerate inputs (ruling 295 T3)

The facts' table is `degenerateFacts`, in the engines' tables (S5). -/

-- T3: a population variance of one finite value is outside the scope, of one
-- NaN or one infinity inside, of two values outside; `COVAR_POP` of one NaN
-- pair outside (`covOf`'s NaN, duckdb-var-pop-one-value).
#guard !(AggFn.var false false).degenerate [.float (FloatCode.ofInt 3)]
#guard (AggFn.var false false).degenerate [.float FloatCode.nan]
#guard (AggFn.var false false).degenerate [.float FloatCode.posInf]
#guard !(AggFn.var false false).degenerate [.float FloatCode.nan, .float FloatCode.nan]
#guard !(AggFn.var false false).degenerate [.float FloatCode.nan, .float (FloatCode.ofInt 1)]
#guard !(AggFn.cov false).degenerate [.list [.float FloatCode.nan, .float FloatCode.nan]]

end Substrait
