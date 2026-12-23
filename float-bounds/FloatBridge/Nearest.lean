import FloatBridge.Codes
import FloatBounds.IntExact
import FloatBounds.MeanSize

/-!
# The core's rounding goes to nearest (#5230, ruling 532)

`FloatBridge.model` meets what the theorems of `float-bounds` ask beyond the standard model:
`StdModel.Grid`, `StdModel.Mono`, `StdModel.ExactInts` and `StdModel.Nearest` (#5364). So these hypotheses can hold together, and
what they give, such as the size of a mean (`StdModel.FitSum.mean_size`), holds of the core's
codes with no trusted link.

`roundMagDiv_nearest` is the step for `Nearest`. The rounded magnitude is the nearest multiple of
the grid at `a`. A double below that grid's binade is no nearer than the binade's least value, and
any other is a multiple of the grid.
-/

namespace FloatBridge

open FloatBounds Substrait FloatCode

/-- No multiple of `2 ^ gridExp a 1` is nearer to `a` than its rounding. -/
theorem roundMagDiv_le_of_dvd {a D : Nat} (h : 2 ^ gridExp a 1 ∣ D) :
    ((roundMagDiv a 1 : Int) - a).natAbs ≤ ((D : Int) - a).natAbs := by
  have hp := Nat.two_pow_pos (gridExp a 1)
  have he := rndDiv_err a (Nat.mul_pos Nat.one_pos hp)
  have hr : 2 ^ gridExp a 1 ∣ roundMagDiv a 1 := Nat.dvd_mul_left _ _
  have hR : roundMagDiv a 1 = rndDiv a (1 * 2 ^ gridExp a 1) * (1 * 2 ^ gridExp a 1) := by
    simp [roundMagDiv]
  rw [← hR, Nat.one_mul] at he
  generalize 2 ^ gridExp a 1 = g at *
  generalize roundMagDiv a 1 = r at *
  by_contra hlt
  push Not at hlt
  have hne : (D : Int) - r ≠ 0 := by intro h0; omega
  have hd : (g : Int) ∣ (D : Int) - r :=
    dvd_sub (Int.natCast_dvd_natCast.mpr h) (Int.natCast_dvd_natCast.mpr hr)
  have := Int.le_of_dvd (Int.natAbs_pos.mpr hne |> Int.natCast_pos.mpr) (Int.dvd_natAbs.mpr hd)
  omega

/-- **No double is nearer to a magnitude than its rounding.** -/
theorem roundMagDiv_nearest {a D : Nat} (hD : roundMagDiv D 1 = D) :
    ((roundMagDiv a 1 : Int) - a).natAbs ≤ ((D : Int) - a).natAbs := by
  have hdvd : 2 ^ gridExp D 1 ∣ D := by
    conv_rhs => rw [← hD]
    exact Nat.dvd_mul_left _ _
  by_cases hg : gridExp a 1 ≤ gridExp D 1
  · exact roundMagDiv_le_of_dvd ((Nat.pow_dvd_pow 2 hg).trans hdvd)
  · -- `D` lies below the binade of `a`, whose least value is on the grid of `a`.
    push Not at hg
    have h1 := le_of_gridExp (a := a) (n := 1) (by omega)
    have h2 := lt_of_gridExp D 1
    rw [Nat.div_one] at h1 h2
    have h3 : 2 ^ (gridExp D 1 + 53) ≤ 2 ^ (gridExp a 1 + 52) :=
      Nat.pow_le_pow_right (by omega) (by omega)
    have := roundMagDiv_le_of_dvd (a := a) (D := 2 ^ (gridExp a 1 + 52))
      (Nat.pow_dvd_pow 2 (by omega))
    omega

/-- `roundMagDiv_nearest` of the core's rounding, signs included. -/
theorem onUnits_nearest {S D : Int} (hS : S.natAbs ≤ maxMag) (hD : onUnits D = D) :
    (onUnits S - S).natAbs ≤ (D - S).natAbs := by
  have h0 : onUnits S =
      if S < 0 then -(roundMagDiv S.natAbs 1 : Int) else roundMagDiv S.natAbs 1 := by
    simp only [onUnits, hS, ↓reduceIte, scaled_ofExact hS]
  have hle : (onUnits S).natAbs ≤ maxMag := by
    simp only [onUnits, hS, ↓reduceIte]; exact scaled_ofExact_le hS
  -- `0` is a double, so the rounding moves by at most the magnitude itself.
  have hz := roundMagDiv_nearest (a := S.natAbs) (roundMagDiv_zero 1)
  by_cases hd : D.natAbs ≤ maxMag
  · have h1 : roundMagDiv D.natAbs 1 = D.natAbs := by
      have := scaled_ofExact hd
      rw [show scaled (ofExact D) = D by simpa only [onUnits, hd, ↓reduceIte] using hD] at this
      split at this <;> omega
    have h2 := roundMagDiv_nearest (a := S.natAbs) h1
    rw [h0]
    split <;> omega
  · -- Past the largest double, which is one itself.
    have hm : roundMagDiv maxMag 1 = maxMag := by
      have h := scaled_ofExact (g := (maxMag : Int)) (by simp)
      rw [ofExact_maxMag, scaled_posCode (Nat.le_refl _)] at h
      simp only [Int.natAbs_natCast, show ¬ ((maxMag : Int) < 0) by omega, ↓reduceIte] at h
      omega
    have h2 := roundMagDiv_nearest (a := S.natAbs) hm
    rw [h0]
    split <;> omega

theorem onGrid_iff {z : ℝ} : OnGrid z ↔ ∃ S : Int, z = (S : ℝ) / 2 ^ 1074 := by
  unfold OnGrid eta
  simp only [inv_pow, div_eq_mul_inv]

theorem fl_units (S : Int) : fl ((S : ℝ) / 2 ^ 1074) = (onUnits S : ℝ) / 2 ^ 1074 := by
  simp only [fl, div_mul_cancel₀ _ two_pow_pos'.ne', round_intCast]

/-- The core's rounding is monotone. -/
theorem model_mono : model.Mono := ⟨fun _ _ h => fl_mono h⟩

/-- The core's rounding gives multiples of `2⁻¹⁰⁷⁴`, and rounds one with a relative error. -/
theorem model_grid : model.Grid where
  on_grid z := onGrid_iff.mpr ⟨_, rfl⟩
  rel z hz h := by
    obtain ⟨S, rfl⟩ := onGrid_iff.mp hz
    have hS : S.natAbs ≤ maxMag := by
      have := round_natAbs_le h
      rwa [div_mul_cancel₀ _ two_pow_pos'.ne', round_intCast] at this
    change |fl _ - _| ≤ _
    rw [fl_units, ← sub_div, abs_div, abs_div, abs_of_pos two_pow_pos', ← mul_div_assoc]
    refine div_le_div_of_nonneg_right ?_ two_pow_pos'.le
    have hd : 2 ^ 53 * (onUnits S - S).natAbs ≤ S.natAbs := by
      simp only [onUnits, hS, ↓reduceIte]
      rcases ofExact_err_near hS with h | h
      · rw [h]; simp
      · omega
    have hd' : (2 : ℝ) ^ 53 * |(onUnits S : ℝ) - S| ≤ |(S : ℝ)| := by
      have : (((2 ^ 53 * (onUnits S - S).natAbs : ℕ)) : ℝ) ≤ (S.natAbs : ℝ) := by exact_mod_cast hd
      push_cast at this
      rw [Nat.cast_natAbs, Nat.cast_natAbs, Int.cast_abs, Int.cast_abs, Int.cast_sub] at this
      rw [show (2 : ℝ) ^ 53 = 9007199254740992 by norm_num]; exact this
    rw [u_val]; linarith

theorem onUnits_int {k : Int} {s : Nat} (hk : k.natAbs ≤ 2 ^ 53) (hs : 53 + s ≤ 2097) :
    onUnits (k * 2 ^ s) = k * 2 ^ s := by
  have hp : 0 < 2 ^ s := Nat.two_pow_pos _
  have ha : (k * 2 ^ s : Int).natAbs = k.natAbs * 2 ^ s := by
    rw [Int.natAbs_mul, Int.natAbs_pow]; rfl
  have hm : (k * 2 ^ s : Int).natAbs ≤ maxMag := by
    rw [ha]
    refine le_trans ?_ (pow_le_maxMag hs)
    rw [pow_add]; exact Nat.mul_le_mul_right _ hk
  have hr : roundMagDiv (k.natAbs * 2 ^ s) 1 = k.natAbs * 2 ^ s := by
    rcases Nat.lt_or_eq_of_le hk with h | h
    · exact roundMagDiv_exact h
    · rw [h, ← pow_add, ← Nat.one_mul (2 ^ (53 + s))]
      exact roundMagDiv_exact (by norm_num)
  simp only [onUnits, hm, ↓reduceIte]
  rw [scaled_ofExact hm, ha, hr, ← ha]
  split <;> omega

set_option exponentiation.threshold 2200 in
/-- The core's rounding leaves integers up to `2⁵³` in magnitude as they are. -/
theorem model_exactInts : model.ExactInts where
  int k hk := by
    have hk' : k.natAbs ≤ 2 ^ 53 := by
      rw [← Int.cast_abs, Int.abs_eq_natAbs] at hk
      exact_mod_cast hk
    have e : (k : ℝ) = ((k * 2 ^ 1074 : Int) : ℝ) / 2 ^ 1074 := by
      rw [Int.cast_mul, Int.cast_pow, Int.cast_ofNat, mul_div_cancel_right₀ _ two_pow_pos'.ne']
    change fl _ = _
    rw [e, fl_units, onUnits_int hk' (by norm_num)]

/-- **The core's rounding goes to the nearest double.** -/
theorem model_nearest : model.Nearest where
  near z d hz h hd := by
    obtain ⟨S, rfl⟩ := onGrid_iff.mp hz
    have hS : S.natAbs ≤ maxMag := by
      have := round_natAbs_le h
      rwa [div_mul_cancel₀ _ two_pow_pos'.ne', round_intCast] at this
    obtain ⟨D, rfl⟩ : ∃ D : Int, d = (D : ℝ) / 2 ^ 1074 := ⟨_, hd.symm⟩
    have hD : onUnits D = D := by
      have : fl ((D : ℝ) / 2 ^ 1074) = (D : ℝ) / 2 ^ 1074 := hd
      rw [fl_units, div_left_inj' two_pow_pos'.ne'] at this
      exact_mod_cast this
    change |fl _ - _| ≤ _
    rw [fl_units, ← sub_div, ← sub_div, abs_div, abs_div, abs_of_pos two_pow_pos']
    refine div_le_div_of_nonneg_right ?_ two_pow_pos'.le
    have := onUnits_nearest hS hD
    have : (((onUnits S - S).natAbs : ℕ) : ℝ) ≤ ((D - S).natAbs : ℕ) := by exact_mod_cast this
    rwa [Nat.cast_natAbs, Nat.cast_natAbs, Int.cast_abs, Int.cast_abs, Int.cast_sub,
      Int.cast_sub] at this

/-- **The size of a mean under the core's rounding** (`StdModel.FitSum.mean_size`), where every
exact partial sum is at most `maxFinite`. In the half unit above, the core's addition gives
`maxFinite` and `model.fl` keeps the exact sum, so this says nothing of such a run of the core. -/
theorem mean_size {B : ℝ} (hB : 0 ≤ B) {xs : List ℝ} {s : ℝ} (h : model.FitSum xs s)
    (hne : xs ≠ []) (hx : ∀ x ∈ xs, |x| ≤ B) (hl : xs.length ≤ 2 ^ 64)
    (hf : model.Fits (s / model.fl xs.length)) :
    |model.fl (s / model.fl xs.length)| ≤ 3 * B + u * tiny :=
  h.mean_size model_grid model_nearest hB hne hx hl hf

end FloatBridge

/-! The main theorems on the size of a mean and on the core's rounding rest on Lean's three
standard axioms alone. -/
open Lean in
run_cmd do
  for thm in [``FloatBounds.StdModel.FitSum.size, ``FloatBounds.StdModel.FitSum.mean_size,
      ``FloatBridge.model_nearest, ``FloatBridge.model_grid, ``FloatBridge.model_mono,
      ``FloatBridge.model_exactInts, ``FloatBridge.mean_size] do
    for ax in ← collectAxioms thm do
      unless [``propext, ``Classical.choice, ``Quot.sound].contains ax do
        throwError "{thm} rests on the axiom {ax}"
