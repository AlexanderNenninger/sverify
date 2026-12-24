import FloatBounds.Model
import Sverify.Core.FloatExact

/-!
# The core's doubles meet the standard model (#1196, part 1)

`float-bounds` proves its bounds for any rounding that meets the standard
model (`StdModel`), and the core rounds with integer codes (D31,
`FloatCode.ofExact`): a value `S · 2⁻¹⁰⁷⁴` rounds to the double nearest to it,
ties to even. The link between the two was trusted (`NativeLink`,
`docs/proofs.md`, "What is trusted").

`FloatBridge.model` is the core's rounding as a `StdModel`: a real `z` goes to
the nearest multiple of `2⁻¹⁰⁷⁴` and then through `ofExact`. On the values the
core rounds, multiples of `2⁻¹⁰⁷⁴`, it is `ofExact` itself (`fl_grid`), so
what `float-bounds` proves of `StdModel.fl` holds of the core's codes.

The error bound takes one look past `ofExact_rel`: rounding to the grid first
moves `z` by up to half a unit, and the second rounding moves the grid point
`g` by at most `(|g| − 1) / 2⁵³` where it moves it at all
(`FloatCode.ofExact_err_near`), which is below `|z| · 2¹⁰⁷⁴ / 2⁵³`.
-/

namespace FloatBridge

open FloatBounds Substrait FloatCode

/-- A code's value: its scaled magnitude over `2¹⁰⁷⁴`. -/
noncomputable def val (c : Int) : ℝ := (scaled c : ℝ) / 2 ^ 1074

/-- The core's rounding of a multiple of `2⁻¹⁰⁷⁴`: `ofExact` up to the largest double. The model
asks nothing past it, and a multiple stays as it is there. -/
def onUnits (S : Int) : Int := if S.natAbs ≤ maxMag then scaled (ofExact S) else S

/-- The core's rounding of a real: to the nearest multiple of `2⁻¹⁰⁷⁴`, then `ofExact`
(`onUnits`). -/
noncomputable def fl (z : ℝ) : ℝ := (onUnits (round (z * 2 ^ 1074)) : ℝ) / 2 ^ 1074

theorem two_pow_pos' : (0 : ℝ) < 2 ^ 1074 := by positivity

set_option exponentiation.threshold 2200 in
theorem maxFinite_scaled : maxFinite * 2 ^ 1074 = (maxMag : ℝ) := by
  rw [maxMag_def, maxFinite]; push_cast; norm_num

theorem round_mono' {a b : ℝ} (h : a ≤ b) : round a ≤ round b := by
  rw [round_eq, round_eq]; exact Int.floor_mono (by linarith)

/-- The grid point of a real up to the largest double is at most the largest
double's magnitude. -/
theorem round_natAbs_le {z : ℝ} (hz : |z| ≤ maxFinite) : (round (z * 2 ^ 1074)).natAbs ≤ maxMag := by
  have hx : |z * 2 ^ 1074| ≤ (maxMag : ℝ) := by
    rw [abs_mul, abs_of_pos two_pow_pos', ← maxFinite_scaled]
    exact mul_le_mul_of_nonneg_right hz two_pow_pos'.le
  have hM : ((maxMag : Nat) : ℝ) = ((maxMag : Int) : ℝ) := by norm_cast
  have h1 : round (z * 2 ^ 1074) ≤ (maxMag : Int) := by
    have := round_mono' (le_of_abs_le hx)
    rwa [hM, round_intCast] at this
  have h2 : -(maxMag : Int) ≤ round (z * 2 ^ 1074) := by
    have := round_mono' (neg_le_of_abs_le hx)
    rwa [hM, ← Int.cast_neg, round_intCast] at this
  omega

theorem fl_of_le {z : ℝ} (hz : |z| ≤ maxFinite) :
    fl z = val (ofExact (round (z * 2 ^ 1074))) := by
  simp only [fl, onUnits, round_natAbs_le hz, ↓reduceIte, val]

/-- **On the grid, `fl` is the core's `ofExact`.** -/
theorem fl_grid {S : Int} (hS : S.natAbs ≤ maxMag) : fl ((S : ℝ) / 2 ^ 1074) = val (ofExact S) := by
  simp only [fl, onUnits, div_mul_cancel₀ _ two_pow_pos'.ne', round_intCast, hS, ↓reduceIte, val]

/-- `u · tiny = 2⁻¹⁰⁷⁵`: half a unit of the grid. -/
theorem u_mul_tiny : u * tiny = 1 / 2 / 2 ^ 1074 := by
  rw [u_val, tiny]; field_simp

set_option exponentiation.threshold 2200 in
/-- **The standard model's bound** for the core's rounding. -/
theorem fl_err (z : ℝ) (hz : |z| ≤ maxFinite) : |fl z - z| ≤ u * (|z| + tiny) := by
  have hg := round_natAbs_le hz
  have hpos := two_pow_pos'
  set x := z * 2 ^ 1074 with hxdef
  set g := round x
  have hxg : |x - g| ≤ 1 / 2 := abs_sub_round x
  have hfl : fl z - z = ((scaled (ofExact g) : ℝ) - x) / 2 ^ 1074 := by
    rw [fl_of_le hz]; simp only [val, hxdef, g]; field_simp
  rw [hfl, abs_div, abs_of_pos hpos, div_le_iff₀ hpos, mul_add, add_mul, u_mul_tiny,
    div_mul_cancel₀ _ hpos.ne']
  have hux : u * |z| * 2 ^ 1074 = |x| / 2 ^ 53 := by
    rw [u_val, hxdef, abs_mul, abs_of_pos hpos]; ring
  rw [hux]
  have htri : |(scaled (ofExact g) : ℝ) - x| ≤ |(scaled (ofExact g) : ℝ) - g| + |x - g| := by
    have := abs_sub_le (scaled (ofExact g) : ℝ) g x
    rw [abs_sub_comm (g : ℝ) x] at this; exact this
  rcases ofExact_err_near hg with h | h
  · rw [h]
    have : (0 : ℝ) ≤ |x| / 2 ^ 53 := by positivity
    rw [abs_sub_comm]
    linarith
  · -- `2⁵³ |d| + 1 ≤ |g| ≤ |x| + 1/2`
    have hd : (2 : ℝ) ^ 53 * |(scaled (ofExact g) : ℝ) - g| + 1 ≤ |(g : ℝ)| := by
      have h' : (((2 ^ 53 * (scaled (ofExact g) - g).natAbs + 1 : ℕ)) : ℝ) ≤ (g.natAbs : ℝ) := by
        exact_mod_cast h
      push_cast at h'
      rw [Nat.cast_natAbs, Nat.cast_natAbs, Int.cast_abs, Int.cast_abs, Int.cast_sub] at h'
      rw [show (2 : ℝ) ^ 53 = 9007199254740992 by norm_num]; exact h'
    have hgx : |(g : ℝ)| ≤ |x| + 1 / 2 := by
      have := abs_sub_abs_le_abs_sub (g : ℝ) x
      rw [abs_sub_comm] at this; linarith
    have : |(scaled (ofExact g) : ℝ) - g| ≤ |x| / 2 ^ 53 := by
      rw [le_div_iff₀ (by positivity)]; linarith
    linarith

theorem onUnits_mono {S T : Int} (h : S ≤ T) : onUnits S ≤ onUnits T := by
  unfold onUnits
  split <;> split
  · exact scaled_mono (ofExact_mono h)
  · have := scaled_ofExact_le (by assumption : S.natAbs ≤ maxMag); omega
  · have := scaled_ofExact_le (by assumption : T.natAbs ≤ maxMag); omega
  · exact h

theorem onUnits_zero : onUnits 0 = 0 := by
  have := scaled_ofExact (g := 0) (by simp)
  simpa [onUnits, roundMagDiv_zero] using this

theorem onUnits_idem (S : Int) : onUnits (onUnits S) = onUnits S := by
  by_cases h : S.natAbs ≤ maxMag
  · simp only [onUnits, h, scaled_ofExact_le h, ↓reduceIte, ofExact_idem h]
  · simp only [onUnits, h, ↓reduceIte]

/-- The core's rounding is monotone. -/
theorem fl_mono {a b : ℝ} (h : a ≤ b) : fl a ≤ fl b := by
  have : round (a * 2 ^ 1074) ≤ round (b * 2 ^ 1074) :=
    round_mono' (mul_le_mul_of_nonneg_right h two_pow_pos'.le)
  exact div_le_div_of_nonneg_right (by exact_mod_cast onUnits_mono this) two_pow_pos'.le

theorem fl_idem (z : ℝ) : fl (fl z) = fl z := by
  simp only [fl, div_mul_cancel₀ _ two_pow_pos'.ne', round_intCast, onUnits_idem]

theorem fl_zero : fl 0 = 0 := by simp [fl, onUnits_zero]

theorem fl_nonneg (z : ℝ) (hz : 0 ≤ z) : 0 ≤ fl z := fl_zero ▸ fl_mono hz

theorem fl_nonpos (z : ℝ) (hz : z ≤ 0) : fl z ≤ 0 := fl_zero ▸ fl_mono hz

/-- **The core's rounding is a `StdModel`.** -/
noncomputable def model : StdModel where
  fl := fl
  err := fl_err
  nonneg := fl_nonneg
  nonpos := fl_nonpos
  idem := fl_idem
  zero := fl_zero

/-- What `model` rounds a multiple of `2⁻¹⁰⁷⁴` to is the core's `ofExact`. -/
theorem model_fl_grid {S : Int} (hS : S.natAbs ≤ maxMag) :
    model.fl ((S : ℝ) / 2 ^ 1074) = val (ofExact S) := fl_grid hS

end FloatBridge
