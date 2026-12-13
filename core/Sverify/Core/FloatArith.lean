import Sverify.Core.FloatExact

/-!
# Double arithmetic, rounded once (D31)

A double `+`, `-`, `*` or `/` is the exact result of its operands' values
rounded once to binary64, to nearest with ties to even, with IEEE 754's rules
for infinities, NaN and the sign of zero (D31, `docs/core-semantics.md`).
Every finite double is an integer multiple of `2⁻¹⁰⁷⁴` (`scaled`), so the
exact sum, difference and product are integers in that unit (the product in
`2⁻²¹⁴⁸`), and the quotient is a fraction of two; `ofExactDiv` rounds each,
as it rounds D25's sums.

`addI`, `subI`, `mulI` and `divI` are IEEE 754's operations on the full set of
codes, `-0.0` (`negZero`) and the negative NaN included:

* an exact zero from operands that are not both `-0.0` is `+0.0`, so
  `x - x` is `+0.0` and `(-0.0) + (-0.0)` is `-0.0`;
* a product or quotient has the XOR of the operands' signs, a zero or an
  infinity included: `x / ±0` is `±∞` by that XOR;
* a non-zero result that rounds to zero keeps its sign;
* NaN in gives NaN, as do `∞ - ∞`, `0 · ∞`, `∞ / ∞` and `0 / 0`. The sign of
  a NaN an operation produces is open; these give the NaN code.

The reference has one zero and one NaN (`zero_sign` `ONE_ZERO`, #89), so its
operations `fadd`, `fsub`, `fmul` and `fdiv` are these followed by `canon`. On
finite operands they are `ofExact` and `ofExactDiv` of the exact result
(`fadd_fin` …), from which the bounds the contract checker used to trust as
axioms (#582) follow: `add_scaled`, `sub_scaled`, `mul_scaled`, `div_scaled`,
`div_scaled_err`, `add_nonneg`, `mul_nonneg` and `div_nonneg`.

Everything here is integer arithmetic.
-/

namespace Substrait.FloatCode

set_option exponentiation.threshold 3200

/-- `2¹⁰⁷⁴`: a product of two scaled values is in units of `2⁻²¹⁴⁸`. -/
def unitK : Nat := 2 ^ 1074

/-- A NaN code: the NaN or the negative NaN. -/
def isNanCode (c : Int) : Bool := c == nan || c == negNan

/-- An infinity's code. -/
def isInfCode (c : Int) : Bool := c == posInf || c == negInf

/-- A zero's code: `+0.0` or `-0.0`. -/
def isZeroCode (c : Int) : Bool := c == 0 || c == negZero

/-- A finite code's value in units of `2⁻¹⁰⁷⁴`; `-0.0` is `0`. -/
def sv (c : Int) : Int := if c = negZero then 0 else scaled c

/-- The zero of sign `neg`. -/
def zeroOf (neg : Bool) : Int := if neg then negZero else 0

/-- The infinity of sign `neg`. -/
def infOf (neg : Bool) : Int := if neg then negInf else posInf

/-- `v / n` rounded once; a negative value that rounds to zero is `-0.0`. -/
def rnd (v : Int) (n : Nat) : Int :=
  let r := ofExactDiv v n
  if r = 0 ∧ v < 0 then negZero else r

/-- IEEE 754's negation: the sign flips, of a zero and a NaN too. -/
def negI (c : Int) : Int := if c = 0 then negZero else if c = negZero then 0 else -c

/-- IEEE 754's `a + b`. -/
def addI (a b : Int) : Int :=
  if isNanCode a || isNanCode b then nan
  else if a = posInf then (if b = negInf then nan else posInf)
  else if a = negInf then (if b = posInf then nan else negInf)
  else if isInfCode b then b
  else
    let v := sv a + sv b
    if v = 0 then zeroOf (a < 0 && b < 0) else rnd v 1

/-- IEEE 754's `a - b`. -/
def subI (a b : Int) : Int := addI a (negI b)

/-- IEEE 754's `a · b`. -/
def mulI (a b : Int) : Int :=
  if isNanCode a || isNanCode b then nan
  else
    let s := decide (a < 0) != decide (b < 0)
    if (isInfCode a && isZeroCode b) || (isZeroCode a && isInfCode b) then nan
    else if isInfCode a || isInfCode b then infOf s
    else
      let v := sv a * sv b
      if v = 0 then zeroOf s else rnd v unitK

/-- IEEE 754's `a / b`. -/
def divI (a b : Int) : Int :=
  if isNanCode a || isNanCode b then nan
  else
    let s := decide (a < 0) != decide (b < 0)
    if isInfCode a && isInfCode b then nan
    else if isInfCode a then infOf s
    else if isInfCode b then zeroOf s
    else if isZeroCode b then (if isZeroCode a then nan else infOf s)
    else if isZeroCode a then zeroOf s
    else rnd ((if sv b < 0 then -sv a else sv a) * unitK) (sv b).natAbs

/-- The reference's `+` on doubles (D31): IEEE 754's on the raw values; a zero
result keeps IEEE's sign. -/
def fadd (a b : Int) : Int := addI a b

/-- The reference's `-` on doubles (D31). -/
def fsub (a b : Int) : Int := subI a b

/-- The reference's `*` on doubles (D31). -/
def fmul (a b : Int) : Int := mulI a b

/-- The reference's `/` on doubles (D31). -/
def fdiv (a b : Int) : Int := divI a b

/-! ### Finite operands -/

theorem negZero_eq' : negZero = -(2 * (maxMag : Int) + 6) := fp64.negZero_eq

theorem negNan_eq' : negNan = -(2 * (maxMag : Int) + 5) := fp64.negNan_eq

theorem posCode_le_posInf (m : Nat) : posCode m ≤ posInf := by
  have := posInf_eq; unfold posCode; split
  · exact Int.le_refl _
  · split <;> omega

/-- A code in `[0, +∞]` is its own canon. -/
theorem canon_of_bounds' {c : Int} (h0 : 0 ≤ c) (h1 : c ≤ posInf) : canon c = c := by
  have := posInf_eq; have := negZero_eq'; have := negNan_eq'
  have e1 : fp64.negZero = negZero := rfl
  have e2 : fp64.negNan = negNan := rfl
  exact fp64.canon_eq_self ⟨by show c ≠ fp64.negZero; omega, by show c ≠ fp64.negNan; omega⟩

theorem isRef_ofExactDiv (v : Int) (n : Nat) : IsRef (ofExactDiv v n) := by
  have h1 := posCode_le_posInf (roundMagDiv v.natAbs n)
  have h2 := posCode_nonneg (roundMagDiv v.natAbs n)
  have := posInf_eq; have := negInf_eq; have := nan_eq
  show negInf ≤ _ ∧ _ ≤ nan
  unfold ofExactDiv; split <;> omega

theorem canon_nonFinite {vs : List Value} {c : Int} (h : nonFinite vs = some c) : canon c = c := by
  have := posInf_eq; have := negInf_eq; have := nan_eq
  have e1 : fp64.negInf = negInf := rfl
  have e2 : fp64.nan = nan := rfl
  unfold nonFinite at h
  split at h <;> (try split at h) <;> (try split at h) <;> cases h <;>
    exact canon_of_isRef ⟨by show fp64.negInf ≤ _; omega, by show _ ≤ fp64.nan; omega⟩

/-- `SUM` and `AVG` of doubles are reference codes (D25, D31). -/
theorem canon_floatSumCR (vs : List Value) : canon (floatSumCR vs) = floatSumCR vs := by
  unfold floatSumCR
  cases h : nonFinite vs with
  | none => exact canon_of_isRef (isRef_ofExactDiv _ _)
  | some c => exact canon_nonFinite h

theorem canon_floatAvgCR (vs : List Value) : canon (floatAvgCR vs) = floatAvgCR vs := by
  unfold floatAvgCR
  cases h : nonFinite vs with
  | none => exact canon_of_isRef (isRef_ofExactDiv _ _)
  | some c => exact canon_nonFinite h

theorem canon_rnd (v : Int) (n : Nat) : canon (rnd v n) = ofExactDiv v n := by
  unfold rnd; dsimp only; split
  · rename_i h; rw [h.1]; exact fp64.canon_negZero
  · exact canon_of_isRef (isRef_ofExactDiv v n)

theorem ofExactDiv_zero (n : Nat) : ofExactDiv 0 n = 0 := by
  simp [ofExactDiv, roundMagDiv_zero, posCode]

theorem canon_zeroOf (neg : Bool) : canon (zeroOf neg) = 0 := by
  cases neg
  · rfl
  · exact fp64.canon_negZero

/-- What a finite code is not. -/
theorem IsFin.ne {c : Int} (h : IsFin c) :
    c ≠ nan ∧ c ≠ negNan ∧ c ≠ posInf ∧ c ≠ negInf ∧ c ≠ negZero := by
  have := posInf_eq; have := negInf_eq; have := nan_eq
  have := negZero_eq'; have := negNan_eq'
  obtain ⟨h1, h2⟩ := h
  refine ⟨?_, ?_, ?_, ?_, ?_⟩ <;> intro e <;> subst e <;> simp_all <;> omega

theorem IsFin.sv_eq {c : Int} (h : IsFin c) : sv c = scaled c := by
  simp [FloatCode.sv, h.ne.2.2.2.2]

theorem IsFin.not_nan {c : Int} (h : IsFin c) : isNanCode c = false := by
  simp [isNanCode, h.ne.1, h.ne.2.1]

theorem IsFin.not_inf {c : Int} (h : IsFin c) : isInfCode c = false := by
  simp [isInfCode, h.ne.2.2.1, h.ne.2.2.2.1]

/-- A finite sum is the rounded exact one, up to the sign of a zero. -/
theorem fadd_fin {a b : Int} (ha : IsFin a) (hb : IsFin b) :
    canon (fadd a b) = ofExact (scaled a + scaled b) := by
  unfold fadd addI
  simp only [ha.not_nan, hb.not_nan, hb.not_inf, ha.ne.2.2.1, ha.ne.2.2.2.1, ha.sv_eq, hb.sv_eq,
    Bool.or_false, Bool.false_eq_true, ite_false]
  split
  · rename_i h; rw [canon_zeroOf, h]; exact (ofExactDiv_zero 1).symm
  · exact canon_rnd _ 1

theorem IsFin.negI_parts {b : Int} (hb : IsFin b) :
    isNanCode (FloatCode.negI b) = false ∧ isInfCode (FloatCode.negI b) = false ∧
      FloatCode.sv (FloatCode.negI b) = -scaled b := by
  have := posInf_eq; have := negInf_eq; have := nan_eq
  have := negZero_eq'; have := negNan_eq'
  have hz := hb.ne.2.2.2.2
  obtain ⟨h1, h2⟩ := hb
  unfold FloatCode.negI
  by_cases h0 : b = 0
  · subst h0
    refine ⟨?_, ?_, ?_⟩ <;> simp [isNanCode, isInfCode, FloatCode.sv, scaled] <;> omega
  · simp only [h0, hz, ite_false]
    have e : -b ≠ negZero := by omega
    refine ⟨by simp [isNanCode]; omega, by simp [isInfCode]; omega, ?_⟩
    simp only [FloatCode.sv, e, ite_false]
    unfold scaled; split <;> split <;> omega

theorem fsub_fin {a b : Int} (ha : IsFin a) (hb : IsFin b) :
    canon (fsub a b) = ofExact (scaled a - scaled b) := by
  obtain ⟨n1, n2, n3⟩ := hb.negI_parts
  unfold fsub subI addI
  simp only [ha.not_nan, n1, n2, ha.ne.2.2.1, ha.ne.2.2.2.1, ha.sv_eq, n3,
    Bool.or_false, Bool.false_eq_true, ite_false, ← Int.sub_eq_add_neg]
  split
  · rename_i h; rw [canon_zeroOf, h]; exact (ofExactDiv_zero 1).symm
  · exact canon_rnd _ 1

/-- A finite product is the rounded exact one, up to the sign of a zero. -/
theorem fmul_fin {a b : Int} (ha : IsFin a) (hb : IsFin b) :
    canon (fmul a b) = ofExactDiv (scaled a * scaled b) unitK := by
  unfold fmul mulI
  simp only [ha.not_nan, hb.not_nan, ha.not_inf, hb.not_inf, ha.sv_eq, hb.sv_eq,
    Bool.or_false, Bool.false_and, Bool.and_false, Bool.false_eq_true, ite_false]
  split
  · rename_i h; rw [canon_zeroOf, h]; exact (ofExactDiv_zero _).symm
  · exact canon_rnd _ _

/-- A finite quotient is the rounded exact one, up to the sign of a zero. -/
theorem fdiv_fin {a b : Int} (ha : IsFin a) (hb : IsFin b) (hb0 : scaled b ≠ 0) :
    canon (fdiv a b) = ofExactDiv ((if scaled b < 0 then -scaled a else scaled a) * unitK)
      (scaled b).natAbs := by
  have hbz : isZeroCode b = false := by
    have h0 : b ≠ 0 := fun e => hb0 (by subst e; rfl)
    simp [isZeroCode, h0, hb.ne.2.2.2.2]
  unfold fdiv divI
  simp only [ha.not_nan, hb.not_nan, ha.not_inf, hb.not_inf, hbz, ha.sv_eq, hb.sv_eq,
    Bool.or_false, Bool.and_false, Bool.false_eq_true, ite_false]
  split
  · rename_i h
    have ha0 : a = 0 := by
      simp only [isZeroCode, Bool.or_eq_true, beq_iff_eq] at h
      exact h.resolve_right ha.ne.2.2.2.2
    subst ha0
    rw [canon_zeroOf]
    simp only [show scaled 0 = 0 from rfl, Int.neg_zero, ite_self, Int.zero_mul]
    exact (ofExactDiv_zero _).symm
  · exact canon_rnd _ _

/-- Rounding moves by at most `2⁻⁵³` of the magnitude, or half a unit of the
grid below `2⁵³`: `2⁵³ · |n · r − v| ≤ max |v| (n · 2⁵²)`. -/
theorem ofExactDiv_err {v : Int} {n : Nat} (hn : 0 < n) (hf : IsFin (ofExactDiv v n)) :
    2 ^ 53 * ((n : Int) * scaled (ofExactDiv v n) - v).natAbs ≤ max v.natAbs (n * 2 ^ 52) := by
  have h1 := ofExactDiv_within hn hf
  have h2 := ulpDiv_le v hn
  generalize ulpDiv v n = u at h1 h2
  generalize ((n : Int) * scaled (ofExactDiv v n) - v).natAbs = E at h1 ⊢
  have h3 := Nat.mul_le_mul_left (2 ^ 52) h1
  rw [Nat.mul_right_comm n] at h2
  rw [show 2 ^ 53 * E = 2 ^ 52 * (2 * E) by rw [← Nat.mul_assoc]]
  rw [Nat.mul_comm (n * u)] at h2
  exact Nat.le_trans h3 h2

/-! ### The bounds the checker trusted before D31 (#582)

A double `+`, `-`, `*` or `/` of finite doubles whose exact result is well
below the largest double is finite, and within a few `u` of the exact
result. Stated on scaled values, so the checker bounds the result with
integer interval arithmetic (`floatArith` in `Contracts.lean`) and rules out
an overflow to `±∞` from the inputs' bounds (`BinFn.mayInf`). Axioms before
D31, theorems of it now. -/

theorem add_scaled {a b : Int} (ha : IsFin a) (hb : IsFin b)
    (h : (scaled a).natAbs + (scaled b).natAbs ≤ 2 ^ 2097) :
    IsFin (canon (fadd a b)) ∧ (scaled (canon (fadd a b)) - (scaled a + scaled b)).natAbs ≤
      ((scaled a).natAbs + (scaled b).natAbs) / 2 ^ 50 + 1 := by
  rw [fadd_fin ha hb]
  have hS := Int.natAbs_add_le (scaled a) (scaled b)
  obtain ⟨hf, hr⟩ := ofExact_rel (S := scaled a + scaled b) (by omega)
  refine ⟨hf, ?_⟩
  generalize (scaled (ofExact (scaled a + scaled b)) - (scaled a + scaled b)).natAbs = E at hr ⊢
  omega

theorem sub_scaled {a b : Int} (ha : IsFin a) (hb : IsFin b)
    (h : (scaled a).natAbs + (scaled b).natAbs ≤ 2 ^ 2097) :
    IsFin (canon (fsub a b)) ∧ (scaled (canon (fsub a b)) - (scaled a - scaled b)).natAbs ≤
      ((scaled a).natAbs + (scaled b).natAbs) / 2 ^ 50 + 1 := by
  rw [fsub_fin ha hb]
  have hS := Int.natAbs_sub_le (scaled a) (scaled b)
  obtain ⟨hf, hr⟩ := ofExact_rel (S := scaled a - scaled b) (by omega)
  refine ⟨hf, ?_⟩
  generalize (scaled (ofExact (scaled a - scaled b)) - (scaled a - scaled b)).natAbs = E at hr ⊢
  omega

theorem mul_scaled {a b : Int} (ha : IsFin a) (hb : IsFin b)
    (h : (scaled a).natAbs * (scaled b).natAbs ≤ 2 ^ 3171) :
    IsFin (canon (fmul a b)) ∧
      (2 ^ 1074 * scaled (canon (fmul a b)) - scaled a * scaled b).natAbs ≤
        (scaled a).natAbs * (scaled b).natAbs / 2 ^ 50 + 2 ^ 1074 := by
  rw [fmul_fin ha hb]
  have hv : (scaled a * scaled b).natAbs = (scaled a).natAbs * (scaled b).natAbs :=
    Int.natAbs_mul _ _
  have hn : 0 < unitK := Nat.two_pow_pos _
  have hf := ofExactDiv_fin (v := scaled a * scaled b) hn (by
    rw [hv]; refine Nat.le_trans h (Nat.le_of_eq ?_); unfold unitK; rw [← Nat.pow_add])
  refine ⟨hf, ?_⟩
  have he := ofExactDiv_err hn hf
  rw [hv] at he
  have hk : ((unitK : Nat) : Int) = 2 ^ 1074 := Int.natCast_pow 2 1074
  rw [hk] at he
  generalize (2 ^ 1074 * scaled (ofExactDiv (scaled a * scaled b) unitK) -
    scaled a * scaled b).natAbs = E at he ⊢
  rw [show unitK = 2 ^ 1074 from rfl] at he
  generalize (scaled a).natAbs * (scaled b).natAbs = P at he ⊢
  generalize (2 : Nat) ^ 1074 = K at he ⊢
  omega

/-- The quotient's sign moved onto the numerator: `|n · r − v|` is
`|r · B − A · 2¹⁰⁷⁴|`. -/
theorem div_err_eq (r A B : Int) :
    (((B.natAbs : Nat) : Int) * r - (if B < 0 then -A else A) * ((unitK : Nat) : Int)).natAbs =
      (r * B - A * 2 ^ 1074).natAbs := by
  have hk : ((unitK : Nat) : Int) = 2 ^ 1074 := Int.natCast_pow 2 1074
  rw [hk]
  generalize (2 : Int) ^ 1074 = K
  split
  · rw [show ((B.natAbs : Nat) : Int) = -B by omega]
    rw [show -B * r - -A * K = -(r * B - A * K) by
      rw [Int.neg_mul, Int.neg_mul, Int.sub_neg, Int.mul_comm B r]; omega]
    exact Int.natAbs_neg _
  · rw [show ((B.natAbs : Nat) : Int) = B by omega, Int.mul_comm B r]

theorem div_parts {a b : Int} (ha : IsFin a) (hb : IsFin b) (hb0 : scaled b ≠ 0)
    (h : (scaled a).natAbs * 2 ^ 1074 ≤ 2 ^ 2097 * (scaled b).natAbs) :
    IsFin (canon (fdiv a b)) ∧ 2 ^ 53 * (scaled (canon (fdiv a b)) * scaled b - scaled a * 2 ^ 1074).natAbs ≤
      max ((scaled a).natAbs * 2 ^ 1074) ((scaled b).natAbs * 2 ^ 52) := by
  rw [fdiv_fin ha hb hb0]
  have hn : 0 < (scaled b).natAbs := Int.natAbs_pos.2 hb0
  have hv : ((if scaled b < 0 then -scaled a else scaled a) * ((unitK : Nat) : Int)).natAbs =
      (scaled a).natAbs * 2 ^ 1074 := by
    rw [Int.natAbs_mul]
    have : ((unitK : Nat) : Int).natAbs = 2 ^ 1074 := Int.natAbs_natCast _
    rw [this]; split <;> simp only [Int.natAbs_neg]
  have hf := ofExactDiv_fin (v := (if scaled b < 0 then -scaled a else scaled a) * unitK) hn (by
    rw [hv, Nat.mul_comm (scaled b).natAbs]; exact h)
  refine ⟨hf, ?_⟩
  have he := ofExactDiv_err hn hf
  rw [div_err_eq, hv] at he
  exact he

/-- The arithmetic of `div_scaled`, with `K₁ = 2¹⁰⁷⁴` and `K₂ = 2¹⁰²⁴` as
variables so that no power is evaluated. -/
theorem div_bound_arith {R B A E c K₁ K₂ : Nat} (hB : 0 < B) (h1 : K₁ = c * 2 ^ 53)
    (h2 : K₂ = c * 2 ^ 3) (htri : R * B ≤ A * K₁ + E) (he : 2 ^ 53 * E ≤ max (A * K₁) (B * 2 ^ 52)) :
    R ≤ A * (K₁ + K₂) / B + 1 := by
  subst h1 h2
  rw [← Nat.mul_assoc] at htri he
  rw [Nat.mul_add, ← Nat.mul_assoc, ← Nat.mul_assoc]
  generalize A * c = X at htri he ⊢
  have hle : (R - 1) * B ≤ X * 2 ^ 53 + X * 2 ^ 3 := by
    rw [Nat.sub_mul, Nat.one_mul]
    generalize R * B = RB at htri ⊢
    omega
  have := (Nat.le_div_iff_mul_le hB).2 hle
  omega

theorem div_err_arith {E A B : Nat} (he : 2 ^ 53 * E ≤ max A (B * 2 ^ 52)) :
    2 ^ 51 * E ≤ 2 * A + 2 ^ 50 * B := by omega

theorem div_scaled {a b : Int} (ha : IsFin a) (hb : IsFin b) (hb0 : scaled b ≠ 0)
    (h : (scaled a).natAbs * 2 ^ 1074 ≤ 2 ^ 2097 * (scaled b).natAbs) :
    IsFin (canon (fdiv a b)) ∧
      (scaled (canon (fdiv a b))).natAbs ≤
        (scaled a).natAbs * (2 ^ 1074 + 2 ^ 1024) / (scaled b).natAbs + 1 := by
  obtain ⟨hf, he⟩ := div_parts ha hb hb0 h
  refine ⟨hf, ?_⟩
  have hn : 0 < (scaled b).natAbs := Int.natAbs_pos.2 hb0
  have hrb : (scaled (canon (fdiv a b)) * scaled b).natAbs = (scaled (canon (fdiv a b))).natAbs * (scaled b).natAbs :=
    Int.natAbs_mul _ _
  have htri : (scaled (canon (fdiv a b)) * scaled b).natAbs ≤
      (scaled (canon (fdiv a b)) * scaled b - scaled a * 2 ^ 1074).natAbs + (scaled a * 2 ^ 1074).natAbs := by
    have := Int.natAbs_add_le (scaled (canon (fdiv a b)) * scaled b - scaled a * 2 ^ 1074) (scaled a * 2 ^ 1074)
    rwa [Int.sub_add_cancel] at this
  have hak : (scaled a * 2 ^ 1074).natAbs = (scaled a).natAbs * 2 ^ 1074 := by
    rw [Int.natAbs_mul]; rfl
  rw [hrb, hak] at htri
  generalize (scaled (canon (fdiv a b)) * scaled b - scaled a * 2 ^ 1074).natAbs = E at he htri
  generalize (scaled (canon (fdiv a b))).natAbs = R at htri ⊢
  generalize hB : (scaled b).natAbs = B at hn htri he ⊢
  generalize (scaled a).natAbs = A at he htri ⊢
  exact div_bound_arith hn (Nat.pow_add 2 1021 53) (Nat.pow_add 2 1021 3)
    (by rw [Nat.add_comm]; exact htri) he

theorem div_scaled_err {a b : Int} (ha : IsFin a) (hb : IsFin b) (hb0 : scaled b ≠ 0)
    (h : (scaled a).natAbs * 2 ^ 1074 ≤ 2 ^ 2097 * (scaled b).natAbs) :
    IsFin (canon (fdiv a b)) ∧
      2 ^ 51 * (scaled (canon (fdiv a b)) * scaled b - scaled a * 2 ^ 1074).natAbs ≤
        2 * (scaled a).natAbs * 2 ^ 1074 + 2 ^ 50 * (scaled b).natAbs := by
  obtain ⟨hf, he⟩ := div_parts ha hb hb0 h
  refine ⟨hf, ?_⟩
  exact Nat.le_trans (div_err_arith he) (Nat.le_of_eq (by rw [Nat.mul_assoc]))

theorem scaled_nonneg {c : Int} (h : 0 ≤ c) : 0 ≤ scaled c := scaled_mono (c := 0) h

/-- Rounding keeps the sign (#441): a sum or product of non-negative finite
doubles, and a quotient of one by a positive one, is non-negative. -/
theorem add_nonneg {a b : Int} (ha : IsFin a) (hb : IsFin b)
    (_h : (scaled a).natAbs + (scaled b).natAbs ≤ 2 ^ 2097) (ha0 : 0 ≤ a) (hb0 : 0 ≤ b) :
    0 ≤ canon (fadd a b) := by
  rw [fadd_fin ha hb]
  exact ofExact_nonneg (Int.add_nonneg (scaled_nonneg ha0) (scaled_nonneg hb0))

theorem mul_nonneg {a b : Int} (ha : IsFin a) (hb : IsFin b)
    (_h : (scaled a).natAbs * (scaled b).natAbs ≤ 2 ^ 3171) (ha0 : 0 ≤ a) (hb0 : 0 ≤ b) :
    0 ≤ canon (fmul a b) := by
  rw [fmul_fin ha hb]
  exact ofExactDiv_nonneg _ (Int.mul_nonneg (scaled_nonneg ha0) (scaled_nonneg hb0))

theorem div_nonneg {a b : Int} (ha : IsFin a) (hb : IsFin b) (hb0 : scaled b ≠ 0)
    (_h : (scaled a).natAbs * 2 ^ 1074 ≤ 2 ^ 2097 * (scaled b).natAbs) (ha0 : 0 ≤ a) (hb0' : 0 ≤ b) :
    0 ≤ canon (fdiv a b) := by
  rw [fdiv_fin ha hb hb0]
  have : ¬ scaled b < 0 := by have := scaled_nonneg hb0'; omega
  simp only [this, ite_false]
  exact ofExactDiv_nonneg _ (Int.mul_nonneg (scaled_nonneg ha0) (by unfold unitK; omega))

/-! ### Doubles read through `canon` (D31)

Under `zero_sign` = `ONE_ZERO` and `nan_kind` = `ONE_NAN` the reference has one
zero and one NaN: each operation gives the same result for `-0.0` as for
`+0.0`, and for the negative NaN as for the NaN. -/

/-- `-0.0` or the negative NaN, or a code `canon` keeps. -/
theorem canon_cases (c : Int) : (c = negZero ∧ canon c = 0) ∨ (c = negNan ∧ canon c = nan) ∨ canon c = c := by
  by_cases h0 : c = negZero
  · exact .inl ⟨h0, h0 ▸ fp64.canon_negZero⟩
  by_cases h1 : c = negNan
  · exact .inr (.inl ⟨h1, h1 ▸ fp64.canon_negNan⟩)
  exact .inr (.inr (fp64.canon_eq_self ⟨h0, h1⟩))

theorem isNanCode_negZero : isNanCode negZero = false ∧ isNanCode 0 = false := by
  have := negZero_eq'; have := negNan_eq'; have := nan_eq
  constructor <;> simp only [isNanCode, Bool.or_eq_false_iff, beq_eq_false_iff_ne] <;> constructor <;> omega

theorem sv_zero : sv 0 = 0 := by simp [sv, scaled]

theorem sv_negZero : sv negZero = 0 := by simp only [sv, ite_true]

/-- `a + b` reads `a` through `canon`, up to the sign of a zero result. -/
theorem canon_addI_canon_left (a b : Int) : canon (addI (canon a) b) = canon (addI a b) := by
  have := posInf_eq; have := negInf_eq; have := nan_eq; have := negNan_eq'; have := negZero_eq'
  rcases canon_cases a with ⟨rfl, h⟩ | ⟨rfl, h⟩ | h
  · rw [h]
    obtain ⟨n1, n2⟩ := isNanCode_negZero
    unfold addI
    rw [n1, n2, sv_negZero, sv_zero]
    simp only [Bool.false_or, show (0 : Int) ≠ posInf by omega, show (0 : Int) ≠ negInf by omega,
      show negZero ≠ posInf by omega, show negZero ≠ negInf by omega, ite_false]
    split
    · rfl
    · split
      · rfl
      · split
        · rw [canon_zeroOf, canon_zeroOf]
        · rfl
  · rw [h]
    have hn : isNanCode nan = true := by simp [isNanCode]
    have hn' : isNanCode negNan = true := by simp [isNanCode]
    unfold addI; rw [hn, hn']; rfl
  · rw [h]

theorem canon_addI_canon_right (a b : Int) : canon (addI a (canon b)) = canon (addI a b) := by
  have := posInf_eq; have := negInf_eq; have := nan_eq; have := negNan_eq'; have := negZero_eq'
  rcases canon_cases b with ⟨rfl, h⟩ | ⟨rfl, h⟩ | h
  · rw [h]
    obtain ⟨n1, n2⟩ := isNanCode_negZero
    have i1 : isInfCode negZero = false := by simp only [isInfCode, Bool.or_eq_false_iff, beq_eq_false_iff_ne]; constructor <;> omega
    have i2 : isInfCode 0 = false := by simp only [isInfCode, Bool.or_eq_false_iff, beq_eq_false_iff_ne]; constructor <;> omega
    unfold addI
    rw [n1, n2, sv_negZero, sv_zero, i1, i2]
    simp only [Bool.or_false, show (0 : Int) ≠ posInf by omega, show (0 : Int) ≠ negInf by omega,
      show negZero ≠ posInf by omega, show negZero ≠ negInf by omega, ite_false, Bool.false_eq_true]
    split
    · rfl
    · split
      · rfl
      · split
        · rfl
        · split
          · rw [canon_zeroOf, canon_zeroOf]
          · rfl
  · rw [h]
    have hn : isNanCode nan = true := by simp [isNanCode]
    have hn' : isNanCode negNan = true := by simp [isNanCode]
    unfold addI; rw [hn, hn']; simp only [Bool.or_true]; rfl
  · rw [h]


theorem isZeroCode_zero : isZeroCode negZero = true ∧ isZeroCode 0 = true := by
  simp [isZeroCode]

theorem isInfCode_zero : isInfCode negZero = false ∧ isInfCode 0 = false := by
  have := posInf_eq; have := negInf_eq; have := negZero_eq'
  constructor <;> simp only [isInfCode, Bool.or_eq_false_iff, beq_eq_false_iff_ne] <;> constructor <;> omega

theorem isNanCode_nans : isNanCode nan = true ∧ isNanCode negNan = true := by simp [isNanCode]

/-- A product reads its first factor through `canon`, up to the sign of a zero. -/
theorem canon_mulI_canon_left (a b : Int) : canon (mulI (canon a) b) = canon (mulI a b) := by
  rcases canon_cases a with ⟨rfl, h⟩ | ⟨rfl, h⟩ | h
  · rw [h]
    obtain ⟨n1, n2⟩ := isNanCode_negZero
    obtain ⟨z1, z2⟩ := isZeroCode_zero
    obtain ⟨i1, i2⟩ := isInfCode_zero
    unfold mulI
    rw [n1, n2, z1, z2, i1, i2, sv_negZero, sv_zero, Int.zero_mul]
    simp only [Bool.false_or, Bool.false_and, Bool.true_and, ite_true]
    split
    · rfl
    · split
      · rfl
      · rw [canon_zeroOf, canon_zeroOf]
  · rw [h]; unfold mulI; rw [isNanCode_nans.1, isNanCode_nans.2]; simp only [Bool.true_or, ↓reduceIte]
  · rw [h]

theorem canon_mulI_canon_right (a b : Int) : canon (mulI a (canon b)) = canon (mulI a b) := by
  rcases canon_cases b with ⟨rfl, h⟩ | ⟨rfl, h⟩ | h
  · rw [h]
    obtain ⟨n1, n2⟩ := isNanCode_negZero
    obtain ⟨z1, z2⟩ := isZeroCode_zero
    obtain ⟨i1, i2⟩ := isInfCode_zero
    unfold mulI
    rw [n1, n2, z1, z2, i1, i2, sv_negZero, sv_zero, Int.mul_zero]
    simp only [Bool.or_false, Bool.and_false, Bool.and_true, ite_true]
    split
    · rfl
    · split
      · rfl
      · rw [canon_zeroOf, canon_zeroOf]
  · rw [h]; unfold mulI; rw [isNanCode_nans.1, isNanCode_nans.2]; simp only [Bool.or_true, ↓reduceIte]
  · rw [h]

/-- A quotient reads its dividend through `canon`, up to the sign of a zero. -/
theorem canon_divI_canon_left (a b : Int) : canon (divI (canon a) b) = canon (divI a b) := by
  rcases canon_cases a with ⟨rfl, h⟩ | ⟨rfl, h⟩ | h
  · rw [h]
    obtain ⟨n1, n2⟩ := isNanCode_negZero
    obtain ⟨z1, z2⟩ := isZeroCode_zero
    obtain ⟨i1, i2⟩ := isInfCode_zero
    unfold divI
    rw [n1, n2, z1, z2, i1, i2]
    simp only [Bool.false_or, Bool.false_and, ite_false, Bool.false_eq_true, ite_true]
    split
    · rfl
    · split
      · rw [canon_zeroOf, canon_zeroOf]
      · split
        · rfl
        · rw [canon_zeroOf, canon_zeroOf]
  · rw [h]; unfold divI; rw [isNanCode_nans.1, isNanCode_nans.2]; simp only [Bool.true_or, ↓reduceIte]
  · rw [h]


theorem canon_negI_canon (b : Int) : canon (negI (canon b)) = canon (negI b) := by
  have := negZero_eq'; have := negNan_eq'; have := nan_eq
  rcases canon_cases b with ⟨rfl, h⟩ | ⟨rfl, h⟩ | h
  · rw [h, show negI 0 = negZero by unfold negI; split <;> omega,
      show negI negZero = 0 by unfold negI; split <;> (try split) <;> omega, h, canon_zero]
  · rw [h, show negI nan = negNan by unfold negI; split <;> (try split) <;> omega,
      show negI negNan = nan by unfold negI; split <;> (try split) <;> omega, h,
      canon_of_isRef isRef_nan]
  · rw [h]

/-- IEEE's negation is code negation, up to `canon` (D31). -/
theorem canon_negI_neg (c : Int) : canon (negI c) = canon (neg (canon c)) := by
  have := negZero_eq'; have := negNan_eq'; have := nan_eq
  have hzn : negI 0 = negZero := by unfold negI; split <;> omega
  rcases canon_cases c with ⟨rfl, h⟩ | ⟨rfl, h⟩ | h
  · rw [h, show negI negZero = 0 by unfold negI; split <;> (try split) <;> omega,
      show neg 0 = 0 from rfl]
  · rw [h, show negI negNan = nan by unfold negI; split <;> (try split) <;> omega,
      show neg nan = negNan by unfold neg; omega, canon_of_isRef isRef_nan,
      show canon negNan = nan from fp64.canon_negNan]
  · rw [h]
    by_cases h0 : c = 0
    · subst h0; rw [hzn, show neg 0 = 0 from rfl, show canon negZero = 0 from fp64.canon_negZero,
        canon_zero]
    · have h1 : c ≠ negZero := fun e => by
        have := fp64.canon_ne c; rw [show fp64.canon c = c from h] at this; exact this.1 e
      unfold negI; rw [ite_eq_right h0, ite_eq_right h1]; rfl

/-- **`+`, `-`, `*` and `/` of doubles are congruent for `canon`** (D31): up to
the sign of a zero, their results do not depend on which zero or NaN they
read (`/` in its dividend; a zero divisor raises). -/
theorem fadd_canon (a b : Int) : canon (fadd (canon a) (canon b)) = canon (fadd a b) := by
  unfold fadd; rw [canon_addI_canon_left, canon_addI_canon_right]

theorem fsub_canon (a b : Int) : canon (fsub (canon a) (canon b)) = canon (fsub a b) := by
  unfold fsub subI
  rw [canon_addI_canon_left, ← canon_addI_canon_right, canon_negI_canon, canon_addI_canon_right]

theorem fmul_canon (a b : Int) : canon (fmul (canon a) (canon b)) = canon (fmul a b) := by
  unfold fmul; rw [canon_mulI_canon_left, canon_mulI_canon_right]

theorem fdiv_canon_left (a b : Int) : canon (fdiv (canon a) b) = canon (fdiv a b) := by
  unfold fdiv; rw [canon_divI_canon_left]

theorem unitK_pos : 0 < unitK := Nat.two_pow_pos _

theorem scaled_exactCode (i : Int) : scaled (exactCode i) = i * (unitK : Int) := by
  simp only [scaled, exactCode, FloatFormat.exactCode, fp64_scale, unitK]
  split
  · subst_vars; simp
  · split <;> omega

/-- Dividing `v · 2¹⁰⁷⁴` by `n · 2¹⁰⁷⁴` rounds as `v / n` does. -/
theorem ofExactDiv_unitK (v : Int) (n : Nat) :
    ofExactDiv (v * unitK * unitK) (n * unitK) = ofExactDiv (v * unitK) n := by
  rw [← ofExactDiv_mul_mul (v * unitK) (k := unitK) (n := n) unitK_pos, Int.mul_comm (v * unitK),
    Nat.mul_comm n]

set_option exponentiation.threshold 2200 in
/-- An integer of at most `2⁵³` in magnitude, times `2¹⁰⁷⁴`, is a double's
exact value: it rounds to its own code. -/
theorem ofExact_int {k : Int} (hk : k.natAbs ≤ 2 ^ 53) : ofExact (k * unitK) = exactCode k := by
  by_cases h0 : k = 0
  · subst h0
    simp only [Int.zero_mul, ofExact, ofExactDiv_zero]; rfl
  have hm : k.natAbs * 2 ^ 1074 ≤ maxMag := by
    have h1 : k.natAbs * 2 ^ 1074 ≤ 2 ^ 53 * 2 ^ 1074 := Nat.mul_le_mul_right _ hk
    rw [← Nat.pow_add] at h1
    exact Nat.le_trans h1 (pow_le_maxMag (by omega))
  have hpos : 0 < k.natAbs * 2 ^ 1074 := Nat.mul_pos (by omega) (Nat.two_pow_pos _)
  have hcode : exactCode k = ofMag (decide (k < 0)) (k.natAbs * 2 ^ 1074) := by
    rw [ofMag_eq _ hm]
    unfold posCode
    simp only [exactCode, FloatFormat.exactCode, fp64_scale, h0, ↓reduceIte,
      show ¬ maxMag < k.natAbs * 2 ^ 1074 by omega, show k.natAbs * 2 ^ 1074 ≠ 0 by omega]
    by_cases hn : k < 0 <;> simp [hn]
  have hval : k * (unitK : Int) = exact (ofMag (decide (k < 0)) (k.natAbs * 2 ^ 1074)) := by
    have hU : (unitK : Int) = ((2 ^ 1074 : Nat) : Int) := rfl
    rw [ofMag_eq _ hm, hU]
    by_cases hn : k < 0
    · simp only [hn, decide_true, ↓reduceIte, exact]
      rw [scaled_neg_posCode hm, Int.natCast_mul, ← Int.neg_mul]
      congr 1; omega
    · simp only [hn, decide_false, Bool.false_eq_true, ↓reduceIte, exact]
      rw [scaled_posCode hm, Int.natCast_mul]
      congr 1; omega
  rw [hval, hcode]
  rcases Nat.lt_or_ge k.natAbs (2 ^ 53) with hlt | hge
  · exact ofExact_exact _ hlt hm
  · have e : k.natAbs * 2 ^ 1074 = 1 * 2 ^ 1127 := by
      rw [show k.natAbs = 2 ^ 53 by omega, Nat.one_mul, ← Nat.pow_add]
    rw [e]
    exact ofExact_exact _ (by decide) (by rw [← e]; exact hm)

/-! ### One-sided bounds of a sum and a product (#1485, item 7)

A lower bound on a double's code bounds a sum or a product from below even
where the double may be `+∞` or NaN (the NaN code is the greatest): `amount >= 0`
gives `amount * 3 + 1 ≥ 1`. -/

theorem ofExactDiv_le_posInf (v : Int) (n : Nat) : ofExactDiv v n ≤ posInf := by
  have := posInf_eq; have := posCode_nonneg (roundMagDiv v.natAbs n)
  have := posCode_le_posInf (roundMagDiv v.natAbs n)
  unfold ofExactDiv; split <;> omega

theorem canon_nan : canon nan = nan := canon_of_isRef isRef_nan

/-- `la ≤ i` and `lb ≤ j`, finite lower ends: the sum is at least the rounded sum
of the ends, whatever `i` and `j` are above them (`+∞` and NaN included). -/
theorem fadd_lower {i j la lb : Int} (hla : negInf < la) (hlb : negInf < lb)
    (hi : la ≤ i) (hj : lb ≤ j) :
    ofExact (scaled la + scaled lb) ≤ canon (fadd i j) := by
  have hL : ofExact (scaled la + scaled lb) ≤ posInf := ofExactDiv_le_posInf _ 1
  have hpn : posInf < nan := fp64.posInf_lt_nan
  have e1 := negZero_eq'; have e2 := negNan_eq'; have e3 := negInf_eq; have e4 := posInf_eq
  have hsi := scaled_mono hi
  have hsj := scaled_mono hj
  unfold fadd addI isNanCode isInfCode
  simp only [Bool.or_eq_true, beq_iff_eq]
  split
  · rw [canon_nan]; omega
  · rename_i hn
    split
    · rename_i h1
      split
      · exfalso; omega
      · rw [canon_posInf]; omega
    · split
      · exfalso; omega
      · split
        · rename_i h3
          rcases h3 with h3 | h3
          · rw [h3, canon_posInf]; omega
          · exfalso; omega
        · rename_i h1 h2 h3
          have hs1 : sv i = scaled i := by unfold sv; split <;> first | rfl | (exfalso; omega)
          have hs2 : sv j = scaled j := by unfold sv; split <;> first | rfl | (exfalso; omega)
          split
          · rename_i hv
            rw [canon_zeroOf]
            have : ofExact (scaled la + scaled lb) ≤ ofExact 0 := ofExact_mono (by omega)
            exact Int.le_trans this (Int.le_of_eq (ofExactDiv_zero 1))
          · rw [canon_rnd]
            exact ofExact_mono (by omega)

/-- `la ≤ i` with a finite `j` of scaled value at most `H`: the difference is at
least the rounded difference of `la` and `H`, whatever `i` is above `la` (`+∞`
and NaN included). -/
theorem fsub_lower {i j la : Int} {H : Int} (hla : negInf < la) (hj : IsFin j)
    (hjb : scaled j ≤ H) (hi : la ≤ i) :
    ofExact (scaled la - H) ≤ canon (fsub i j) := by
  obtain ⟨n1, n2, n3⟩ := hj.negI_parts
  have hL : ofExact (scaled la - H) ≤ posInf := ofExactDiv_le_posInf _ 1
  have hpn : posInf < nan := fp64.posInf_lt_nan
  have e1 := negZero_eq'; have e2 := negNan_eq'; have e3 := negInf_eq; have e4 := posInf_eq
  have hsi := scaled_mono hi
  have hsj := hjb
  unfold fsub subI
  generalize negI j = b at n1 n2 n3
  simp only [isNanCode, isInfCode, Bool.or_eq_false_iff, beq_eq_false_iff_ne] at n1 n2
  unfold addI isNanCode isInfCode
  simp only [Bool.or_eq_true, beq_iff_eq]
  split
  · rw [canon_nan]; omega
  · rename_i hn
    split
    · rename_i h1
      split
      · exfalso; omega
      · rw [canon_posInf]; omega
    · split
      · exfalso; omega
      · split
        · exfalso; omega
        · rename_i h1 h2 h3
          have hs1 : sv i = scaled i := by unfold sv; split <;> first | rfl | (exfalso; omega)
          split
          · rename_i hv
            rw [canon_zeroOf]
            have : ofExact (scaled la - H) ≤ ofExact 0 := ofExact_mono (by omega)
            exact Int.le_trans this (Int.le_of_eq (ofExactDiv_zero 1))
          · rw [canon_rnd]
            exact ofExact_mono (by omega)

/-- `0 ≤ i` and `0 < j`: the quotient is at least `0`, whatever `i` and `j` are
above (`+∞` and NaN included, the NaN code being the greatest). -/
theorem fdiv_nonneg_open {i j : Int} (hi : 0 ≤ i) (hj : 0 < j) : 0 ≤ canon (fdiv i j) := by
  have hpn : posInf < nan := fp64.posInf_lt_nan
  have e1 := negZero_eq'; have e2 := negNan_eq'; have e3 := negInf_eq; have e4 := posInf_eq
  have hsi := scaled_nonneg hi
  have hK : 0 < unitK := Nat.two_pow_pos _
  unfold fdiv divI isNanCode isInfCode isZeroCode
  simp only [Bool.or_eq_true, beq_iff_eq, Bool.and_eq_true]
  split
  · rw [canon_nan]; omega
  · simp only [show ¬ i < 0 by omega, show ¬ j < 0 by omega, decide_false, bne_self_eq_false]
    split
    · rename_i h; rw [canon_nan]; omega
    · split
      · simp only [infOf, Bool.false_eq_true, ↓reduceIte]; rw [canon_posInf]; omega
      · split
        · rw [canon_zeroOf]; omega
        · split
          · exfalso; omega
          · split
            · rw [canon_zeroOf]; omega
            · rw [canon_rnd]
              have : ¬ sv j < 0 := by unfold sv; split <;> first | omega | (have := scaled_nonneg (by omega : 0 ≤ j); omega)
              simp only [this, ite_false]
              exact ofExactDiv_nonneg _ (Int.mul_nonneg (by unfold sv; split <;> first | omega | exact hsi) (by unfold unitK; omega))

/-- `0 ≤ la ≤ i` and `0 ≤ lb ≤ j`: the product is at least the rounded product of
the ends, whatever `i` and `j` are above them. -/
theorem fmul_lower {i j la lb : Int} (hla : 0 ≤ la) (hlb : 0 ≤ lb)
    (hi : la ≤ i) (hj : lb ≤ j) :
    ofExactDiv (scaled la * scaled lb) unitK ≤ canon (fmul i j) := by
  have hL : ofExactDiv (scaled la * scaled lb) unitK ≤ posInf := ofExactDiv_le_posInf _ _
  have hpn : posInf < nan := fp64.posInf_lt_nan
  have e1 := negZero_eq'; have e2 := negNan_eq'; have e3 := negInf_eq; have e4 := posInf_eq
  have hsi := scaled_mono hi
  have hsj := scaled_mono hj
  have h0a := scaled_nonneg hla
  have h0b := scaled_nonneg hlb
  have hprod : scaled la * scaled lb ≤ scaled i * scaled j :=
    Int.mul_le_mul hsi hsj h0b (by omega)
  have hK : 0 < unitK := Nat.two_pow_pos _
  have hlt1 : ¬ i < 0 := by omega
  have hlt2 : ¬ j < 0 := by omega
  unfold fmul mulI isNanCode isInfCode isZeroCode
  simp only [Bool.or_eq_true, beq_iff_eq, hlt1, hlt2, decide_false, bne_self_eq_false]
  split
  · rw [canon_nan]; omega
  · split
    · rw [canon_nan]; omega
    · split
      · rename_i h3
        have : i ≠ negInf := by omega
        have : j ≠ negInf := by omega
        simp only [infOf, Bool.false_eq_true, ite_false, canon_posInf]; omega
      · have hs1 : sv i = scaled i := by unfold sv; split <;> first | rfl | (exfalso; omega)
        have hs2 : sv j = scaled j := by unfold sv; split <;> first | rfl | (exfalso; omega)
        split
        · rename_i hv
          rw [hs1, hs2] at hv
          rw [canon_zeroOf]
          have : ofExactDiv (scaled la * scaled lb) unitK ≤ ofExactDiv 0 unitK :=
            ofExactDiv_mono hK (by omega)
          exact Int.le_trans this (Int.le_of_eq (ofExactDiv_zero _))
        · rw [canon_rnd, hs1, hs2]
          exact ofExactDiv_mono hK hprod

/-! ### Quotients and products no larger than their first operand (#1787)

A finite double divided by one of at least `1` in magnitude, or multiplied by
one of at most `1`, is at most the first in magnitude. Rounding keeps it
finite: the largest double rounds to itself, and rounding is monotone. So
`x / 100.0`, `x * 0.01` and `x / CAST(n AS DOUBLE)` with `n ≠ 0` do not
overflow. -/

set_option exponentiation.threshold 2200 in
theorem maxMag_le_2098 : maxMag ≤ 2 ^ 2098 := by rw [maxMag_def]; omega

/-- A finite double's magnitude is at most the largest one. -/
theorem IsFin.scaled_le {c : Int} (h : IsFin c) : (scaled c).natAbs ≤ maxMag := by
  have := posInf_eq; have := negInf_eq
  obtain ⟨h1, h2⟩ := h
  unfold scaled; split <;> omega

/-- A quotient at most the largest double in magnitude rounds to a finite one. -/
theorem ofExactDiv_fin_of_le {v : Int} {n : Nat} (hn : 0 < n) (h : v.natAbs ≤ n * maxMag) :
    IsFin (ofExactDiv v n) := by
  have hc : ((v.natAbs : Nat) : Int) ≤ ((n * maxMag : Nat) : Int) := Int.ofNat_le.mpr h
  rw [Int.natCast_mul] at hc
  have hup := ofExactDiv_mono hn (v := v) (w := n * (maxMag : Int)) (by
    generalize (n : Int) * (maxMag : Int) = P at hc ⊢; omega)
  have hlow := ofExactDiv_mono hn (v := n * -(maxMag : Int)) (w := v) (by
    rw [Int.mul_neg]; generalize (n : Int) * (maxMag : Int) = P at hc ⊢; omega)
  rw [ofExactDiv_mul _ hn] at hup hlow
  have f1 := ofExact_fin_of_le (g := (maxMag : Int)) (by simp)
  have f2 := ofExact_fin_of_le (g := -(maxMag : Int)) (by simp)
  unfold IsFin at f1 f2 ⊢; omega

/-- A finite double divided by one of at least `1` in magnitude is finite. -/
theorem fdiv_fin_of_one_le {a b : Int} (ha : IsFin a) (hb : IsFin b)
    (h1 : unitK ≤ (scaled b).natAbs) : IsFin (canon (fdiv a b)) := by
  have hb0 : scaled b ≠ 0 := fun e => by
    have := unitK_pos; rw [e] at h1; simp at h1; omega
  rw [fdiv_fin ha hb hb0]
  apply ofExactDiv_fin_of_le (Int.natAbs_pos.2 hb0)
  have hv : ((if scaled b < 0 then -scaled a else scaled a) * (unitK : Int)).natAbs =
      (scaled a).natAbs * unitK := by
    rw [Int.natAbs_mul]; split <;> simp only [Int.natAbs_neg, Int.natAbs_natCast]
  rw [hv, Nat.mul_comm (scaled b).natAbs]
  exact Nat.mul_le_mul ha.scaled_le h1

/-- A finite double multiplied by one of at most `1` in magnitude is finite. -/
theorem fmul_fin_of_le_one {a b : Int} (ha : IsFin a) (hb : IsFin b)
    (h1 : (scaled a).natAbs ≤ unitK ∨ (scaled b).natAbs ≤ unitK) : IsFin (canon (fmul a b)) := by
  rw [fmul_fin ha hb]
  apply ofExactDiv_fin_of_le unitK_pos
  rw [Int.natAbs_mul]
  rcases h1 with h | h
  · rw [Nat.mul_comm, Nat.mul_comm unitK]; exact Nat.mul_le_mul hb.scaled_le h
  · rw [Nat.mul_comm unitK]; exact Nat.mul_le_mul ha.scaled_le h

/-- A finite double plus or minus a zero is finite: the sum is the other operand. -/
theorem fadd_fin_of_zero {a b : Int} (ha : IsFin a) (hb : IsFin b)
    (h0 : scaled a = 0 ∨ scaled b = 0) : IsFin (canon (fadd a b)) := by
  rw [fadd_fin ha hb]
  apply ofExact_fin_of_le
  rcases h0 with h | h <;> rw [h]
  · simpa using hb.scaled_le
  · simpa using ha.scaled_le

theorem fsub_fin_of_zero {a b : Int} (ha : IsFin a) (hb : IsFin b)
    (h0 : scaled a = 0 ∨ scaled b = 0) : IsFin (canon (fsub a b)) := by
  rw [fsub_fin ha hb]
  apply ofExact_fin_of_le
  rcases h0 with h | h <;> rw [h]
  · simpa [Int.natAbs_neg] using hb.scaled_le
  · simpa using ha.scaled_le

/-- A finite double divided by a nonzero integer, as a double, is finite. -/
theorem fdiv_ofInt_fin {a k : Int} (ha : IsFin a) (hk : k ≠ 0) : IsFin (canon (fdiv a (ofInt k))) := by
  apply fdiv_fin_of_one_le ha (ofInt_bounds k)
  have hone : ∀ j : Int, j.natAbs ≤ 2 ^ 53 → scaled (ofInt j) = j * (unitK : Int) := fun j hj => by
    rw [ofInt_exact hj, scaled_exactCode]
  rcases Int.lt_or_gt_of_ne hk with hneg | hpos
  · have := scaled_mono (ofInt_mono (show k ≤ -1 by omega))
    rw [hone (-1) (by decide)] at this
    omega
  · have := scaled_mono (ofInt_mono (show 1 ≤ k by omega))
    rw [hone 1 (by decide)] at this
    omega


/-! ### `ROUND(x, d)` (#335, ruling 292) -/

/-- `ROUND(x, d)` (#335) halves away from zero, as DuckDB 2.0.0's `round` does
(`duckdb-round-digits-2`; 2.0.1 differs at 1 to 22 digits, `duckdb-round-digits-3`):
with `m = 10^|d|` (C's `pow`), `round(x · m) / m` for `d ≥ 0` and
`round(x / m) · m` for `d < 0`, or `x` itself where that is not finite
(`round(1.5e308, -308)` is `1.5e308`, not `2e308`). `±∞` and NaN stay.

Below `d = -308`, where `10^|d|` is infinite, every finite input gives `+0.0`
(`round(42, -1000)` is 0), `-0.0` included. Elsewhere the zero is
IEEE's, as `round(x)`'s (D75, `round_zero_sign`): a zero stays as it is, and a negative
value whose result is a zero gives `-0.0` (`round(-0.004, 2)` and `round(-4.0, -1)`), the
zero C's `round` and the division give.

"`x` itself" is `ofExact (scaled x)`, which is `x` on every double's code
(`Dbl.ofExact_scaled`) and differs only on codes no value has, so `roundTo` is closed
on doubles (`dbl_roundTo`), as `EvalDbl`'s preservation (`cat.Dbl`, `ConstsDbl`) needs. -/
def roundTo (d : Int) (c : Int) : Int :=
  if c = fp64.nan ∨ c = fp64.negNan ∨ c = fp64.posInf ∨ c = fp64.negInf then c else
  if d < -308 then (if (toFloat c).isNaN || (toFloat c).isInf then ofExact (scaled c) else 0) else
  if c = 0 ∨ c = fp64.negZero then c else
  let x := toFloat c
  if x.isNaN || x.isInf then ofExact (scaled c)
  else
    let m := Float.pow 10.0 (Float.ofNat d.natAbs)
    let r := if 0 ≤ d then (x * m).round / m else (x / m).round * m
    if r.isNaN || r.isInf then ofExact (scaled c) else
    ofFloat r

-- `ROUND(x, d)` (#335), at ordinary and extreme digits.
#guard roundTo (-1) (ofFloat 42.0) == ofFloat 40.0 && roundTo (-2) (ofFloat 42.0) == 0
#guard roundTo (-1000) (ofFloat 42.0) == 0 && roundTo (-2147483648) (ofFloat 1.0) == 0
#guard roundTo (-5) (ofFloat 521924.88982515107) == ofFloat 500000.0
#guard roundTo 2 (ofFloat 42.123) == ofFloat 42.12 && roundTo 0 (ofFloat 2.5) == ofFloat 3.0
#guard roundTo 400 (ofFloat 5e-324) == ofFloat 5e-324 && roundTo 308 (ofFloat 5e-324) == 0
#guard roundTo (-309) (ofFloat 1e308) == 0 && roundTo (-308) (ofFloat 1e308) == ofFloat 1e308
#guard roundTo (-308) (ofFloat 1.5e308) == ofFloat 1.5e308 && roundTo (-308) (ofFloat 5e307) == ofFloat 1e308
#guard roundTo (-308) (ofFloat (-1.5e308)) == ofFloat (-1.5e308) && roundTo (-309) (ofFloat 1.5e308) == 0
#guard roundTo (-3) posInf == posInf && roundTo 3 nan == nan
-- The zero sign (D75, at ruling 292's G1 and G3 inputs): a
-- zero stays, and a negative value that rounds to zero gives `-0.0` where `10^|d|` is
-- finite; where it is infinite every finite input is `+0.0`.
#guard roundTo 2 fp64.negZero == fp64.negZero && roundTo 2 0 == 0
#guard roundTo 2 (ofFloat (-0.004)) == fp64.negZero && roundTo (-1) (ofFloat (-4.0)) == fp64.negZero
#guard roundTo 0 (ofFloat (-0.4)) == fp64.negZero && roundTo 300 (ofFloat (-5e-324)) == fp64.negZero
#guard roundTo 2 (ofFloat 0.004) == 0
#guard roundTo (-308) fp64.negZero == fp64.negZero && roundTo (-309) fp64.negZero == 0
#guard roundTo (-1000) fp64.negZero == 0 && roundTo (-1000) (ofFloat (-42.0)) == 0
-- `roundTo`'s split at `d < -308` is where C's `pow` makes `10^|d|` infinite: finite at
-- 308, infinite at 309 (ruling 292, E2), so the kernel needs no fact about native floats.
#guard !(Float.pow 10.0 308.0).isInf && (Float.pow 10.0 309.0).isInf
-- A double whose rounding is not finite stays (ruling 292, K4).
#guard roundTo 1 (ofFloat 1.5e308) == ofFloat 1.5e308

/-- `roundTo` keeps `-0.0` where `10^|d|` is finite, and the negative NaN. -/
theorem roundTo_negZero {d : Int} (hd : -308 ≤ d) : roundTo d negZero = negZero := by
  have := fp64.negZero_eq; have := fp64.nan_eq; have := fp64.posInf_lt_nan
  have h1 : fp64.negZero ≠ fp64.nan := by omega
  have h2 : fp64.negZero ≠ fp64.negNan := fp64.negZero_ne_negNan
  have h3 : fp64.negZero ≠ fp64.posInf := by have := fp64.zero_lt_posInf; omega
  have h4 : fp64.negZero ≠ fp64.negInf := by rw [fp64.negInf_eq]; omega
  have h5 : ¬ d < -308 := by omega
  simp [roundTo, h1, h2, h3, h4, h5]
theorem roundTo_negNan (d : Int) : roundTo d negNan = negNan := by simp [roundTo]

theorem ofExact_ne_negZero (v : Int) : ofExact v ≠ negZero := by
  have h := isRef_ofExactDiv v 1
  have := fp64.negZero_eq; have := fp64.negInf_eq
  intro he; rw [ofExactDiv_one, he] at h; exact absurd h.1 (by show ¬ fp64.negInf ≤ fp64.negZero; omega)

theorem ofExact_ne_negNan (v : Int) : ofExact v ≠ negNan := by
  have h := isRef_ofExactDiv v 1
  have := fp64.negNan_eq; have := fp64.negInf_eq
  intro he; rw [ofExactDiv_one, he] at h; exact absurd h.1 (by show ¬ fp64.negInf ≤ fp64.negNan; omega)

/-- `roundTo` gives the negative NaN only for itself. -/
theorem roundTo_ne_negNan (d : Int) {c : Int} (h : c ≠ negNan) : roundTo d c ≠ negNan := by
  have h0 : (0 : Int) ≠ negNan := by
    show (0 : Int) ≠ fp64.negNan; rw [fp64.negNan_eq]; omega
  have hq : ∀ f : Float, ofFloat f ≠ negNan := fun f he => by
    by_cases hz : ofFloat f = fp64.negZero
    · rw [hz] at he; exact fp64.negZero_ne_negNan he
    have hc := (ofFloat_cases f).resolve_left hz
    rw [he, show canon negNan = nan from fp64.canon_negNan] at hc
    have := nan_eq; have := negNan_eq'; omega
  unfold roundTo
  dsimp only
  repeat' (split <;> try dsimp only)
  all_goals first | exact h | exact h0 | exact ofExact_ne_negNan _ | exact hq _

end Substrait.FloatCode
