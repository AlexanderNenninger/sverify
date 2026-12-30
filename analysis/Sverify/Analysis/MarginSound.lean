import Sverify.Core.MarginCheck
import Sverify.Core.SumBound
import Sverify.Core.FloatArith
import Sverify.Analysis.Partition
import Sverify.Analysis.Guards

/-!
# The margin check is sound, in codes (#929)

`marginCount` (`MarginCheck.lean`) writes, per group, the test
`|fl(v − t)| > fl(cₙ · fl(A + n · 2⁻¹⁰²²))`, `cₙ = (8n + 16) · 2⁻⁵³`, in the
core's doubles. This module proves it sound against `Rel.AllowedP`'s sums:
when the check passes on one engine sum `v₁` of a group, with `A` the
engine's `SUM(ABS(x))`, every sum `SumOrder` allows (`v₂`, the sink's) and the
reference's `floatSumCR` lie on one side of `t`, strictly.

The proof follows `StdModel.check_sound` (`float-bounds`), in integers: the
values in units of `2⁻¹⁰⁷⁴` (`scaled`), the rounding of each operation from
`ofExact_rel` and `ofExactDiv_err` (relative `2⁻⁵³`, plus `2⁻¹⁰⁷⁵` below the
normal range), and each sum's distance from the exact sum from `SumBound`
(D35). It loses a factor of two where `check_sound` keeps `γₙ`: with
`T = Σ|xᵢ| + n · 2⁻¹⁰²²`, each sum is within `2(n + 1) · T · 2⁻⁵³` of the
exact sum, and the check's margin is at least `(8n + 16) · T / 2 · 2⁻⁵³`
less its roundings, which leaves `4 · T · 2⁻⁵³` to spare.
-/

namespace Substrait

open FloatCode

set_option exponentiation.threshold 3200

/-! ## Codes of exact constants -/

theorem scaled_neg (c : Int) : scaled (-c) = -scaled c := by
  unfold scaled
  by_cases h : c = 0
  · subst h; rfl
  · rw [Int.natAbs_neg]; split <;> split <;> omega

theorem IsFin.neg' {c : Int} (h : IsFin c) : IsFin (-c) := by
  have := posInf_eq; have := negInf_eq
  obtain ⟨h1, h2⟩ := h
  exact ⟨by omega, by omega⟩

/-- A finite code is canonical. -/
theorem fin_canon {c : Int} (h : IsFin c) : canon c = c := canon_of_bounds h

theorem isFin_posCode {m : Nat} (h : m ≤ maxMag) : IsFin (posCode m) := by
  have := posInf_eq; have := negInf_eq
  rw [posCode_of_le h]
  constructor <;> split <;> omega

/-- Codes order finite doubles as their values, strictly where the values
differ. -/
theorem lt_of_scaled_lt {c d : Int} (h : scaled c < scaled d) : c < d := by
  apply Classical.byContradiction; intro h'
  have := scaled_mono (Int.not_lt.1 h'); omega

/-- An integer of at most `2⁵³` converts exactly. -/
theorem ofInt_nat {n : Nat} (h : n ≤ 2 ^ 53) :
    IsFin (ofInt n) ∧ scaled (ofInt n) = n * 2 ^ 1074 := by
  rw [ofInt_exact (by simpa using h), FloatCode.scaled_exactCode, unitK, Int.natCast_pow]
  refine ⟨?_, rfl⟩
  by_cases h0 : n = 0
  · subst h0
    have e : exactCode ((0 : Nat) : Int) = 0 := by simp [exactCode, FloatFormat.exactCode]
    have := posInf_eq; have := negInf_eq; rw [e]; exact ⟨by omega, by omega⟩
  · have hm : n * 2 ^ 1074 ≤ maxMag := by
      rw [maxMag_def]
      calc n * 2 ^ 1074 ≤ 2 ^ 53 * 2 ^ 1074 := Nat.mul_le_mul_right _ h
        _ ≤ (2 ^ 53 - 1) * 2 ^ 2045 := by omega
    have e : exactCode (n : Int) = posCode (n * 2 ^ 1074) := by
      rw [posCode_of_le hm]
      simp only [exactCode, FloatFormat.exactCode, fp64_scale, Int.natAbs_natCast]
      have h1 : ¬ (n : Int) = 0 := by omega
      have h2 : ¬ (n : Int) < 0 := by omega
      have h3 : ¬ n * 2 ^ 1074 = 0 := by exact Nat.mul_ne_zero h0 (by omega)
      simp only [h1, h2, h3, ↓reduceIte]
    rw [e]; exact isFin_posCode hm

/-! ## One rounding, relative `2⁻⁵³` -/

theorem add_rel {a b : Int} (ha : IsFin a) (hb : IsFin b)
    (h : (scaled a + scaled b).natAbs ≤ 2 ^ 2097) :
    IsFin (canon (fadd a b)) ∧ 2 ^ 53 * (scaled (canon (fadd a b)) - (scaled a + scaled b)).natAbs ≤
      (scaled a + scaled b).natAbs := by
  rw [fadd_fin ha hb]; exact ofExact_rel h

theorem sub_rel {a b : Int} (ha : IsFin a) (hb : IsFin b)
    (h : (scaled a - scaled b).natAbs ≤ 2 ^ 2097) :
    IsFin (canon (fsub a b)) ∧ 2 ^ 53 * (scaled (canon (fsub a b)) - (scaled a - scaled b)).natAbs ≤
      (scaled a - scaled b).natAbs := by
  rw [fsub_fin ha hb]; exact ofExact_rel h

theorem mul_rel {a b : Int} (ha : IsFin a) (hb : IsFin b)
    (h : (scaled a).natAbs * (scaled b).natAbs ≤ 2 ^ 3171) :
    IsFin (canon (fmul a b)) ∧
      2 ^ 53 * (2 ^ 1074 * scaled (canon (fmul a b)) - scaled a * scaled b).natAbs ≤
        (scaled a).natAbs * (scaled b).natAbs + 2 ^ 1074 * 2 ^ 52 := by
  have hv : (scaled a * scaled b).natAbs = (scaled a).natAbs * (scaled b).natAbs :=
    Int.natAbs_mul _ _
  have hn : 0 < unitK := Nat.two_pow_pos _
  rw [fmul_fin ha hb]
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
  have := Nat.max_le.2 ⟨Nat.le_add_right P (2 ^ 1074 * 2 ^ 52), Nat.le_add_left (2 ^ 1074 * 2 ^ 52) P⟩
  omega

/-! ## A group's sums -/

/-- `|x|` of a double's code, as `Expr.fabs` computes it. -/
def absCode (c : Int) : Int := if c < 0 then -c else c

theorem absCode_fin {c : Int} (h : IsFin c) : IsFin (absCode c) := by
  unfold absCode; split
  · exact IsFin.neg' h
  · exact h

theorem scaled_absCode (c : Int) : scaled (absCode c) = (scaled c).natAbs := by
  unfold absCode
  split
  · rename_i h; rw [scaled_neg]
    have : scaled c ≤ 0 := by unfold scaled; split <;> omega
    omega
  · rename_i h
    have : 0 ≤ scaled c := by unfold scaled; split <;> omega
    omega

theorem natAbs_exactSum_le {cs : List Int} (hf : ∀ c ∈ cs, IsFin c) :
    (exactSum (cs.map .float)).natAbs ≤ scaledAbsSum (cs.map .float) := by
  induction cs with
  | nil => simp [exactSum, scaledAbsSum]
  | cons c cs ih =>
    simp only [List.map_cons, exactSum, scaledAbsSum, exact]
    rw [fin_canon (hf c List.mem_cons_self)]
    have := Int.natAbs_add_le (scaled c) (exactSum (cs.map .float))
    have := ih fun x hx => hf x (List.mem_cons_of_mem _ hx)
    omega

theorem scaledAbsSum_abs (cs : List Int) :
    scaledAbsSum ((cs.map absCode).map .float) = scaledAbsSum (cs.map .float) := by
  induction cs with
  | nil => rfl
  | cons c cs ih =>
    simp only [List.map_cons, scaledAbsSum, scaled_absCode, Int.natAbs_natCast]
    simp only [List.map_map] at ih ⊢
    rw [ih]

theorem exactSum_abs {cs : List Int} (hf : ∀ c ∈ cs, IsFin c) :
    exactSum ((cs.map absCode).map .float) = scaledAbsSum (cs.map .float) := by
  induction cs with
  | nil => rfl
  | cons c cs ih =>
    simp only [List.map_cons, exactSum, scaledAbsSum, exact]
    rw [fin_canon (absCode_fin (hf c List.mem_cons_self)), scaled_absCode]
    simp only [List.map_map] at ih ⊢
    rw [ih fun x hx => hf x (List.mem_cons_of_mem _ hx)]; push_cast; rfl

/-- **D35's bound in `SumOrder.near`'s form**: on `n ≤ 2³²` finite doubles
whose `T = Σ|xᵢ| + n · 2⁻¹⁰²²` stays below half the largest double, a sum
`SumBoundRaw` bounds is finite and within `2(n + 1) · T · 2⁻⁵³` of the exact
sum, its `γₙ + u` taken as `2(n + 1) · 2⁻⁵³`. -/
theorem SumBoundRaw.near {cs : List Int} {v : Int}
    (h : SumBoundRaw (cs.map .float) v) (hf : ∀ c ∈ cs, IsFin c) (hn : cs.length ≤ 2 ^ 32)
    (hov : 2 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) ≤ maxMag) :
    IsFin v ∧ (scaled v - exactSum (cs.map .float)).natAbs * 2 ^ 53 ≤
      2 * (cs.length * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52)) +
        2 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) := by
  have hlen : (cs.map Value.float).length = cs.length := List.length_map _
  obtain ⟨hfin, hineq⟩ := h
    (fun x hx => by
      obtain ⟨y, hy, e⟩ := List.mem_map.1 hx
      injection e with e; subst e; exact hf _ hy)
    (by rw [hlen]; omega)
    (by rw [hlen]; omega)
  generalize hB : scaledAbsSum (cs.map .float) = B at hov hineq ⊢
  generalize hT : B + cs.length * 2 ^ 52 = T at hov ⊢
  rw [hlen, hT] at hineq
  refine ⟨hfin, ?_⟩
  generalize (scaled v - exactSum (cs.map .float)).natAbs = e at hineq ⊢
  generalize cs.length = n at hineq hn ⊢
  clear hov hB hT hfin hf h
  have hk : 2 ^ 52 ≤ 2 ^ 53 - n := by omega
  have h1 : e * (2 ^ 53 * 2 ^ 52) ≤ e * (2 ^ 53 * (2 ^ 53 - n)) :=
    Nat.mul_le_mul_left e (Nat.mul_le_mul_left _ hk)
  have h2 : (n * 2 ^ 53 + (2 ^ 53 - n)) * T ≤ (n * 2 ^ 53 + 2 ^ 53) * T :=
    Nat.mul_le_mul_right T (Nat.add_le_add_left (Nat.sub_le _ _) _)
  have h3 : (n * 2 ^ 53 + 2 ^ 53) * T = 2 ^ 53 * (n * T) + 2 ^ 53 * T := by
    rw [Nat.add_mul, Nat.mul_comm n, Nat.mul_assoc]
  have h4 : e * (2 ^ 53 * 2 ^ 52) = e * 2 ^ 53 * 2 ^ 52 := by rw [Nat.mul_assoc]
  have h5 := Nat.le_trans h1 (Nat.le_trans hineq h2)
  rw [h3, h4] at h5
  have h6 : 2 ^ 53 * (n * T) + 2 ^ 53 * T = (2 * (n * T) + 2 * T) * 2 ^ 52 := by
    grind
  rw [h6] at h5
  exact Nat.le_of_mul_le_mul_right h5 (Nat.two_pow_pos 52)

/-- **A sum `SumOrder` allows is near the exact sum**: on `1 ≤ n ≤ 2³²`
finite doubles whose `T = Σ|xᵢ| + n · 2⁻¹⁰²²` stays below half the largest
double, every behaviour's sum is finite and within `2(n + 1) · T · 2⁻⁵³` of
the exact sum. `EXACT` by `ofExact_rel`; every other behaviour by `SumBound`
(D35), through `SumBoundRaw.near`. -/
theorem SumOrder.near {b : Behaviour} {cs : List Int} {v : Int}
    (h : SumOrder b (cs.map .float) v) (hf : ∀ c ∈ cs, IsFin c) (hn : cs.length ≤ 2 ^ 32)
    (hov : 2 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) ≤ maxMag) :
    IsFin v ∧ (scaled v - exactSum (cs.map .float)).natAbs * 2 ^ 53 ≤
      2 * (cs.length * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52)) +
        2 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) := by
  by_cases hb : b = "EXACT"
  · simp only [SumOrder, hb, ↓reduceIte] at h
    have hS := natAbs_exactSum_le hf
    generalize hB : scaledAbsSum (cs.map .float) = B at hS hov ⊢
    generalize hT : B + cs.length * 2 ^ 52 = T at hov ⊢
    rw [h, floatSumCR, nonFinite_of_fin (fun c hc => by rw [fin_canon (hf c hc)]; exact hf c hc), Option.getD_none]
    have hmax : maxMag ≤ 2 ^ 2098 := by rw [maxMag_def]; omega
    obtain ⟨hfin, he⟩ := ofExact_rel (S := exactSum (cs.map .float)) (by omega)
    refine ⟨hfin, ?_⟩
    have : cs.length * T ≥ 0 := Nat.zero_le _
    omega
  · simp only [SumOrder, hb, ↓reduceIte] at h
    exact SumBoundRaw.near h.1.1 hf hn hov

/-! ## Roundings as integer bounds -/

theorem add_le {a b : Int} (ha : IsFin a) (hb : IsFin b) (h0 : 0 ≤ scaled a + scaled b)
    (h : scaled a + scaled b ≤ 2 ^ 2097) :
    IsFin (canon (fadd a b)) ∧ (2 ^ 53 - 1) * (scaled a + scaled b) ≤ 2 ^ 53 * scaled (canon (fadd a b)) ∧
      2 ^ 53 * scaled (canon (fadd a b)) ≤ (2 ^ 53 + 1) * (scaled a + scaled b) := by
  obtain ⟨hf, he⟩ := add_rel ha hb (by omega)
  refine ⟨hf, ?_⟩
  generalize scaled a + scaled b = S at h0 h he
  generalize scaled (canon (fadd a b)) = r at he
  omega

theorem mul_le {a b : Int} (ha : IsFin a) (hb : IsFin b) (h0a : 0 ≤ scaled a) (h0b : 0 ≤ scaled b)
    (h : scaled a * scaled b ≤ 2 ^ 3171) :
    IsFin (canon (fmul a b)) ∧
      (2 ^ 53 - 1) * (scaled a * scaled b) - 2 ^ 1126 ≤ 2 ^ 53 * (2 ^ 1074 * scaled (canon (fmul a b))) ∧
      2 ^ 53 * (2 ^ 1074 * scaled (canon (fmul a b))) ≤ (2 ^ 53 + 1) * (scaled a * scaled b) + 2 ^ 1126 := by
  have hP : 0 ≤ scaled a * scaled b := Int.mul_nonneg h0a h0b
  obtain ⟨hf, he⟩ := mul_rel ha hb (by rw [← Int.natAbs_mul]; omega)
  refine ⟨hf, ?_⟩
  rw [← Int.natAbs_mul] at he
  generalize scaled a * scaled b = P at hP h he
  generalize scaled (canon (fmul a b)) = r at he
  omega

/-! ## The check -/

/-- The margin `marginCount` computes for a group of `n` values whose
`SUM(ABS(x))` is `a`: `fl(cₙ · fl(a + n · 2⁻¹⁰²²))`, divided by `n` first for
an `AVG`, with `cₙ = fl(fl(fl(8 · n) + c₀) · 2⁻⁵³)`, in canonical codes: the
operations read their operands up to `canon`, as comparisons do (D31). -/
def marginCode (avg : Bool) (n : Nat) (a : Int) : Int :=
  let n' := ofInt n
  let c := canon (fmul (canon (fadd (canon (fmul marginEight n')) (marginC0 avg))) marginUlp)
  let p := canon (fadd a (canon (fmul n' marginTiny)))
  canon (fmul c (if avg then canon (fdiv p n') else p))

/-- The check passes on a group whose sum is `v`: the margin is below
`|fl(v − t)|`, as `marginCount`'s `pass` compares, on canonical codes. -/
def marginPass (avg : Bool) (n : Nat) (a v t : Int) : Prop :=
  marginCode avg n a < canon (fsub v t) ∨ marginCode avg n a < canon (neg (canon (fsub v t)))

/-- The check reads the sum up to `canon`. -/
theorem marginPass_canon {avg : Bool} {n : Nat} {a v t : Int} (ht : IsFin t)
    (h : marginPass avg n a v t) : marginPass avg n a (canon v) t := by
  have e : canon (fsub (canon v) t) = canon (fsub v t) := by
    have := fsub_canon v t; rwa [fin_canon ht] at this
  unfold marginPass at h ⊢; rw [e]; exact h

theorem posCode_const {m : Nat} (h : m ≤ 2 ^ 1080) : IsFin (posCode m) ∧ scaled (posCode m) = m := by
  have hm := maxMag_def
  exact ⟨isFin_posCode (by omega), by rw [scaled_posCode (by omega)]⟩

theorem marginEight_eq : IsFin marginEight ∧ scaled marginEight = 8 * 2 ^ 1074 :=
  posCode_const (by omega)

theorem marginC0_eq (avg : Bool) :
    IsFin (marginC0 avg) ∧ scaled (marginC0 avg) = marginConst avg * 2 ^ 1074 :=
  posCode_const (by cases avg <;> simp [marginConst] <;> omega)

theorem marginUlp_eq : IsFin marginUlp ∧ scaled marginUlp = 2 ^ 1021 := posCode_const (by omega)

theorem marginTiny_eq : IsFin marginTiny ∧ scaled marginTiny = 2 ^ 52 := posCode_const (by omega)

/-- `scaled m ≤ |scaled d|` when the check passes. -/
theorem pass_le {m d : Int} (hd : IsFin d) (h : m < d ∨ m < canon (neg d)) :
    scaled m ≤ (scaled d).natAbs := by
  have hn : canon (neg d) = -d := by
    have : posInf < nan := fp64.posInf_lt_nan; have := hd.2
    rw [canon_neg (isRef_of_bounds hd)]; split
    · omega
    · rfl
  rw [hn] at h
  rcases h with h | h
  · have := scaled_mono (Int.le_of_lt h); omega
  · have := scaled_mono (Int.le_of_lt h); rw [scaled_neg] at this; omega

/-- **The check of a `SUM`, in codes**: a group of `1 ≤ n ≤ 2³²` values with
`T = Σ|xᵢ| + n · 2⁻¹⁰²²` at most a quarter of the largest double, whose
engine `SUM(ABS(x))` `a` is near `Σ|xᵢ|` (`SumOrder.near`), and whose engine
sum `v` passes the check, has `|v − t| > 4(n + 1) · T · 2⁻⁵³`: twice the
distance `SumOrder.near` allows any sum from the exact one. -/
theorem check_sum {v t a : Int} {n B : Nat} (hv : IsFin v) (ht : IsFin t) (ha : IsFin a)
    (hn1 : 1 ≤ n) (hn : n ≤ 2 ^ 32) (hov : 4 * (B + n * 2 ^ 52) ≤ maxMag)
    (hA : (scaled a - B).natAbs * 2 ^ 53 ≤ 2 * (n * (B + n * 2 ^ 52)) + 2 * (B + n * 2 ^ 52))
    (hpass : marginPass false n a v t) :
    4 * (n * (B + n * 2 ^ 52)) + 4 * (B + n * 2 ^ 52) < (scaled v - scaled t).natAbs * 2 ^ 53 := by
  have hm := maxMag_def
  generalize hT : B + n * 2 ^ 52 = T at hov hA ⊢
  have hnT : n * T ≤ 2 ^ 32 * T := Nat.mul_le_mul_right T hn
  have hWi : ((n * T : Nat) : Int) = (n : Int) * (T : Int) := by push_cast; rfl
  generalize hW : n * T = W at hA hnT hWi ⊢
  obtain ⟨fN, sN⟩ := ofInt_nat (n := n) (by omega)
  obtain ⟨f8, s8⟩ := marginEight_eq
  obtain ⟨f16, s16⟩ := marginC0_eq false
  obtain ⟨fU, sU⟩ := marginUlp_eq
  obtain ⟨fT, sT⟩ := marginTiny_eq
  simp only [marginConst, Bool.false_eq_true, ↓reduceIte] at s16
  simp only [marginPass, marginCode, Bool.false_eq_true, ↓reduceIte] at hpass
  generalize hc1 : canon (fmul marginEight (ofInt n)) = c1 at hpass
  generalize hc2 : canon (fadd c1 (marginC0 false)) = c2 at hpass
  generalize hc3 : canon (fmul c2 marginUlp) = c3 at hpass
  generalize hq : canon (fmul (ofInt n) marginTiny) = q at hpass
  generalize hp : canon (fadd a q) = p at hpass
  generalize hmc : canon (fmul c3 p) = m at hpass
  generalize hd : canon (fsub v t) = d at hpass
  -- `c₁ = fl(8 · n)`, `c₂ = fl(c₁ + 16)`, `c₃ = fl(c₂ · 2⁻⁵³)`.
  obtain ⟨f1, l1, u1⟩ := mul_le f8 fN (by omega) (by omega) (by rw [s8, sN]; omega)
  rw [hc1, s8, sN] at l1 u1; rw [hc1] at f1
  obtain ⟨f2, l2, u2⟩ := add_le f1 f16 (by omega) (by omega)
  rw [hc2] at f2 l2 u2
  obtain ⟨f3, l3, u3⟩ := mul_le f2 fU (by omega) (by omega) (by rw [sU]; omega)
  rw [hc3, sU] at l3 u3; rw [hc3] at f3
  have hc3lo : (8 * (n : Int) + 16) * (2 ^ 1021 * (2 ^ 53 - 4)) ≤ 2 ^ 53 * scaled c3 := by omega
  have hc3hi : scaled c3 ≤ 2 ^ 1060 := by omega
  clear l1 u1 l2 u2 l3 u3
  -- `q = fl(n · 2⁻¹⁰²²)`, `p = fl(a + q)`: `p ≥ T / 2`.
  obtain ⟨fq, lq, uq⟩ := mul_le fN fT (by omega) (by omega) (by rw [sN, sT]; omega)
  rw [hq, sN, sT] at lq uq; rw [hq] at fq
  obtain ⟨fp, lp, up⟩ := add_le ha fq (by omega) (by omega)
  rw [hp] at fp lp up
  have hP2 : (T : Int) ≤ 2 * scaled p := by omega
  have hP3 : 0 ≤ scaled p ∧ scaled p ≤ 2 ^ 2097 := by omega
  clear lq uq lp up
  -- `m = fl(c₃ · p)`.
  have hcp : scaled c3 * scaled p ≤ 2 ^ 3171 := by
    have := Int.mul_le_mul hc3hi hP3.2 hP3.1 (by omega)
    omega
  obtain ⟨fm, lm, -⟩ := mul_le f3 fp (by omega) hP3.1 hcp
  rw [hmc] at lm
  have hQ : 8 * (2 ^ 1021 * (2 ^ 53 - 4)) * ((n : Int) * scaled p) +
      16 * (2 ^ 1021 * (2 ^ 53 - 4)) * scaled p ≤ 2 ^ 53 * (scaled c3 * scaled p) := by
    have := Int.mul_le_mul_of_nonneg_right hc3lo hP3.1
    have e1 : (8 * (n : Int) + 16) * (2 ^ 1021 * (2 ^ 53 - 4)) * scaled p =
        8 * (2 ^ 1021 * (2 ^ 53 - 4)) * ((n : Int) * scaled p) +
          16 * (2 ^ 1021 * (2 ^ 53 - 4)) * scaled p := by grind
    have e2 : 2 ^ 53 * scaled c3 * scaled p = 2 ^ 53 * (scaled c3 * scaled p) := Int.mul_assoc _ _ _
    omega
  have hNP : (n : Int) * T ≤ 2 * ((n : Int) * scaled p) := by
    have := Int.mul_le_mul_of_nonneg_left hP2 (Int.natCast_nonneg n)
    have e : (n : Int) * (2 * scaled p) = 2 * ((n : Int) * scaled p) := by grind
    omega
  generalize scaled c3 * scaled p = Q at hQ lm
  generalize (n : Int) * scaled p = NP at hQ hNP
  -- `d = fl(v − t)`.
  by_cases hbig : (scaled v - scaled t).natAbs ≤ 2 ^ 2097
  · obtain ⟨fd, hd'⟩ := sub_rel hv ht hbig
    rw [hd] at fd hd'
    have hmd := pass_le fd hpass
    omega
  · omega

/-- **The margin check of a `SUM`, end to end, in codes** (#929): on a group
of `1 ≤ n ≤ 2³²` finite doubles with `Σ|xᵢ| + n · 2⁻¹⁰²²` at most a quarter of
the largest double, if the check passes on one sum `v₁` an engine's
`sum_order` allows, with `a` the engine's `SUM(ABS(x))`, then every sum `v₂`
any `sum_order` allows and the reference's `floatSumCR` lie strictly on one
side of `t`. The codes compare as the values do, so a filter comparing `v₂`
with `t` keeps the group exactly when the reference's does. -/
theorem margin_sum {b₁ b₂ bA : Behaviour} {cs : List Int} {v₁ v₂ a t : Int}
    (hf : ∀ c ∈ cs, IsFin c) (hne : cs ≠ []) (hn : cs.length ≤ 2 ^ 32)
    (hov : 4 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) ≤ maxMag)
    (h₁ : SumOrder b₁ (cs.map .float) v₁) (h₂ : SumOrder b₂ (cs.map .float) v₂)
    (hA : SumOrder bA ((cs.map absCode).map .float) a) (ht : IsFin t)
    (hpass : marginPass false cs.length a v₁ t) :
    (t < v₂ ∧ t < floatSumCR (cs.map .float)) ∨ (v₂ < t ∧ floatSumCR (cs.map .float) < t) := by
  have hn1 : 1 ≤ cs.length := by
    cases cs with
    | nil => exact absurd rfl hne
    | cons => simp
  have hov2 : 2 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) ≤ maxMag := by omega
  have hr : SumOrder "EXACT" (cs.map .float) (floatSumCR (cs.map .float)) := by simp [SumOrder]
  obtain ⟨f1, e1⟩ := SumOrder.near h₁ hf hn hov2
  obtain ⟨-, e2⟩ := SumOrder.near h₂ hf hn hov2
  obtain ⟨-, er⟩ := SumOrder.near hr hf hn hov2
  have hfa : ∀ c ∈ cs.map absCode, IsFin c := by
    intro c hc
    obtain ⟨x, hx, rfl⟩ := List.mem_map.1 hc
    exact absCode_fin (hf x hx)
  have hla : (cs.map absCode).length = cs.length := List.length_map _
  obtain ⟨fa, ea⟩ := SumOrder.near hA hfa (by rw [hla]; exact hn)
    (by rw [hla, scaledAbsSum_abs]; exact hov2)
  rw [hla, scaledAbsSum_abs, exactSum_abs hf] at ea
  have hX := check_sum f1 ht fa hn1 hn hov ea hpass
  generalize scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52 = T at e1 e2 er hX
  generalize cs.length * T = W at e1 e2 er hX
  have key : (scaled t < scaled v₂ ∧ scaled t < scaled (floatSumCR (cs.map .float))) ∨
      (scaled v₂ < scaled t ∧ scaled (floatSumCR (cs.map .float)) < scaled t) := by omega
  rcases key with ⟨k1, k2⟩ | ⟨k1, k2⟩
  · exact .inl ⟨lt_of_scaled_lt k1, lt_of_scaled_lt k2⟩
  · exact .inr ⟨lt_of_scaled_lt k1, lt_of_scaled_lt k2⟩

/-! ## Sums of sums (#5223)

A `SUM` over double sums, to any depth. `Near w B S v` is `SumOrder.near`'s bound for a value
`v` of weight `w`, against the exact sum `S` of the innermost values and the sum `B` of their
magnitudes. A plain sum has its count for weight (`SumOrder.near`); a sum of values `vᵢ` of
weights `wᵢ` has any weight from `Σ (wᵢ + 3)` on (`Nest.near`). `check_sum` holds at every
weight, so the check of a plain sum decides a nest too, with the weight in the count's place
(`margin_nest`, ruling 524). -/

/-- `v` is finite and within `2(w + 1) · (B + w · 2⁻¹⁰²²) · 2⁻⁵³` of `S`. -/
def Near (w B : Nat) (S v : Int) : Prop :=
  IsFin v ∧ (scaled v - S).natAbs * 2 ^ 53 ≤ 2 * ((w + 1) * (B + w * 2 ^ 52))

theorem Near.mono {w w' B : Nat} {S v : Int} (h : Near w B S v) (hw : w ≤ w') : Near w' B S v :=
  ⟨h.1, Nat.le_trans h.2 (Nat.mul_le_mul_left 2 (Nat.mul_le_mul (Nat.succ_le_succ hw)
    (Nat.add_le_add_left (Nat.mul_le_mul_right _ hw) _)))⟩

/-- Two errors add up. -/
theorem natAbs_tri_mul {x y z : Int} {c p q r : Nat} (h1 : (x - y).natAbs * c ≤ p)
    (h2 : (y - z).natAbs * c ≤ q) (h : p + q ≤ r) : (x - z).natAbs * c ≤ r := by
  have : (x - z).natAbs ≤ (x - y).natAbs + (y - z).natAbs := by omega
  have := Nat.mul_le_mul_right c this
  rw [Nat.add_mul] at this
  omega

/-- The sums a nested `SUM` adds: doubles, or sums of the same kind. -/
inductive Nest where
  | leaves (cs : List Int)
  | sums (ns : List Nest)

mutual
/-- The innermost values. -/
def Nest.vals : Nest → List Int
  | .leaves cs => cs
  | .sums ns => Nest.valsL ns
def Nest.valsL : List Nest → List Int
  | [] => []
  | n :: ns => n.vals ++ Nest.valsL ns
end

mutual
/-- The weight the check counts: a plain sum's count, and `Σ (wᵢ + 3)` of a sum of sums. -/
def Nest.weight : Nest → Nat
  | .leaves cs => cs.length
  | .sums ns => Nest.weightL ns
def Nest.weightL : List Nest → Nat
  | [] => 0
  | n :: ns => n.weight + 3 + Nest.weightL ns
end

mutual
/-- The nest of the magnitudes, which the check's third column sums. -/
def Nest.abs : Nest → Nest
  | .leaves cs => .leaves (cs.map absCode)
  | .sums ns => .sums (Nest.absL ns)
def Nest.absL : List Nest → List Nest
  | [] => []
  | n :: ns => n.abs :: Nest.absL ns
end

mutual
/-- The reference's value: each sum correctly rounded. -/
def Nest.ref : Nest → Int
  | .leaves cs => floatSumCR (cs.map .float)
  | .sums ns => floatSumCR ((Nest.refL ns).map .float)
def Nest.refL : List Nest → List Int
  | [] => []
  | n :: ns => n.ref :: Nest.refL ns
end

mutual
/-- The values an engine may give: each sum in an order `SumOrder` allows, another in each
place, and any nest also as one sum of its innermost values, as an engine that merges the
aggregates adds them. -/
inductive Nest.Allowed : Nest → Int → Prop
  | flat {n : Nest} {b : Behaviour} {v : Int} : SumOrder b (n.vals.map .float) v → Nest.Allowed n v
  | sums {ns : List Nest} {vs : List Int} {b : Behaviour} {v : Int} :
    Nest.AllowedL ns vs → SumOrder b (vs.map .float) v → Nest.Allowed (.sums ns) v
inductive Nest.AllowedL : List Nest → List Int → Prop
  | nil : Nest.AllowedL [] []
  | cons {n : Nest} {ns : List Nest} {v : Int} {vs : List Int} :
    Nest.Allowed n v → Nest.AllowedL ns vs → Nest.AllowedL (n :: ns) (v :: vs)
end

theorem scaledAbsSum_app (as bs : List Int) : scaledAbsSum ((as ++ bs).map .float) =
    scaledAbsSum (as.map .float) + scaledAbsSum (bs.map .float) := by
  induction as with
  | nil => simp [scaledAbsSum]
  | cons c as ih => simp only [List.cons_append, List.map_cons, scaledAbsSum, ih]; omega

theorem exactSum_app (as bs : List Int) : exactSum ((as ++ bs).map .float) =
    exactSum (as.map .float) + exactSum (bs.map .float) := by
  induction as with
  | nil => simp [exactSum]
  | cons c as ih => simp only [List.cons_append, List.map_cons, exactSum, ih]; omega

mutual
theorem Nest.length_le : ∀ n : Nest, n.vals.length ≤ n.weight
  | .leaves cs => by simp [Nest.vals, Nest.weight]
  | .sums ns => by simpa [Nest.vals, Nest.weight] using Nest.lengthL_le ns
theorem Nest.lengthL_le : ∀ ns : List Nest, (Nest.valsL ns).length ≤ Nest.weightL ns
  | [] => by simp [Nest.valsL, Nest.weightL]
  | n :: ns => by
    have := Nest.length_le n; have := Nest.lengthL_le ns
    simp only [Nest.valsL, Nest.weightL, List.length_append]; omega
end

theorem Nest.three_length_le : ∀ ns : List Nest, 3 * ns.length ≤ Nest.weightL ns
  | [] => by simp
  | n :: ns => by
    have := Nest.three_length_le ns
    simp only [Nest.weightL, List.length_cons]; omega

/-- The outer additions on top of the inner errors, in numbers: `k` values whose magnitudes come
to `Q`, of weight `w` and magnitudes `T` in all. -/
theorem nest_arith {k w Q T : Nat} (hk : 1 ≤ k) (hw : 3 * k ≤ w)
    (hQ : 2 ^ 19 * Q ≤ (2 ^ 19 + 1) * T) :
    2 * ((k + 1) * Q) + 2 * ((w - 3 * k + 1) * T) ≤ 2 * ((w + 1) * T) := by
  have f1 : 2 ^ 19 * ((k + 1) * Q) ≤ (2 ^ 19 + 1) * ((k + 1) * T) := by
    have := Nat.mul_le_mul_left (k + 1) hQ
    calc 2 ^ 19 * ((k + 1) * Q) = (k + 1) * (2 ^ 19 * Q) := by ac_rfl
      _ ≤ (k + 1) * ((2 ^ 19 + 1) * T) := this
      _ = _ := by ac_rfl
  have f3 : (w - 3 * k + 1) * T + (3 * k) * T = (w + 1) * T := by
    rw [← Nat.add_mul]; congr 1; omega
  have f4 : (k + 1) * T = k * T + T := by rw [Nat.add_mul, Nat.one_mul]
  have f5 : (3 * k) * T = 3 * (k * T) := Nat.mul_assoc _ _ _
  have f6 : T ≤ k * T := Nat.le_mul_of_pos_left _ hk
  rw [f5] at f3
  generalize (w - 3 * k + 1) * T = x1 at *
  generalize (w + 1) * T = x2 at *
  generalize (k + 1) * T = x3 at *
  generalize (k + 1) * Q = x4 at *
  generalize k * T = x5 at *
  omega

mutual
/-- **A nested sum is near the exact sum of its innermost values**, at its weight. -/
theorem Nest.near : ∀ (n : Nest) {v : Int}, n.Allowed v → (∀ c ∈ n.vals, IsFin c) →
    n.weight ≤ 2 ^ 32 → 4 * (scaledAbsSum (n.vals.map .float) + n.weight * 2 ^ 52) ≤ maxMag →
    Near n.weight (scaledAbsSum (n.vals.map .float)) (exactSum (n.vals.map .float)) v
  | n, v, .flat h, hf, hw, hov => by
    have hl := Nest.length_le n
    have hl2 := Nat.mul_le_mul_right (2 ^ 52) hl
    obtain ⟨f, e⟩ := SumOrder.near h hf (by omega) (by omega)
    refine Near.mono ⟨f, ?_⟩ hl
    rw [Nat.add_mul, Nat.one_mul, Nat.mul_add 2]
    exact e
  | .sums ns, v, .sums (vs := vs) hvs h, hf, hw, hov => by
    simp only [Nest.vals, Nest.weight] at hf hw hov ⊢
    have h3 := Nest.three_length_le ns
    obtain ⟨hlen, hfv, herr, hmag⟩ := Nest.nearL ns (m := Nest.weightL ns - 3 * ns.length)
      hvs hf hw hov (by omega)
    generalize scaledAbsSum ((Nest.valsL ns).map .float) = B at hov herr hmag ⊢
    generalize exactSum ((Nest.valsL ns).map .float) = S at herr ⊢
    generalize Nest.weightL ns = w at *
    generalize hT : B + w * 2 ^ 52 = T at hov herr hmag ⊢
    generalize hQ : scaledAbsSum (vs.map .float) + vs.length * 2 ^ 52 = Q at hmag
    obtain ⟨f, e⟩ := SumOrder.near h hfv (by omega) (by omega)
    rw [hQ, ← Nat.mul_add 2] at e
    have e' : (scaled v - exactSum (vs.map .float)).natAbs * 2 ^ 53 ≤ 2 * ((vs.length + 1) * Q) := by
      rw [Nat.add_mul, Nat.one_mul]; exact e
    refine ⟨f, ?_⟩
    rw [hT]
    by_cases hk : vs.length = 0
    · have h0 : vs = [] := List.length_eq_zero_iff.1 hk
      subst h0
      have hw0 : ns = [] := List.length_eq_zero_iff.1 (by rw [← hlen]; rfl)
      refine natAbs_tri_mul e' herr ?_
      have : Q = 0 := by rw [← hQ]; simp [scaledAbsSum]
      subst this; subst hw0; simp
    · refine natAbs_tri_mul e' herr ?_
      rw [← hlen] at h3 ⊢
      exact nest_arith (Nat.one_le_iff_ne_zero.2 hk) h3 hmag
theorem Nest.nearL : ∀ (ns : List Nest) {vs : List Int} {m : Nat}, Nest.AllowedL ns vs →
    (∀ c ∈ Nest.valsL ns, IsFin c) → Nest.weightL ns ≤ 2 ^ 32 →
    4 * (scaledAbsSum ((Nest.valsL ns).map .float) + Nest.weightL ns * 2 ^ 52) ≤ maxMag →
    Nest.weightL ns ≤ m + 3 * ns.length →
    vs.length = ns.length ∧ (∀ c ∈ vs, IsFin c) ∧
      (exactSum (vs.map .float) - exactSum ((Nest.valsL ns).map .float)).natAbs * 2 ^ 53 ≤
        2 * ((m + 1) * (scaledAbsSum ((Nest.valsL ns).map .float) + Nest.weightL ns * 2 ^ 52)) ∧
      2 ^ 19 * (scaledAbsSum (vs.map .float) + vs.length * 2 ^ 52) ≤
        (2 ^ 19 + 1) * (scaledAbsSum ((Nest.valsL ns).map .float) + Nest.weightL ns * 2 ^ 52)
  | [], _, _, .nil, _, _, _, _ => by simp [Nest.valsL, exactSum, scaledAbsSum]
  | n :: ns, _, m, .cons (v := v) (vs := vs) hv hvs, hf, hw, hov, hm => by
    simp only [Nest.valsL, Nest.weightL, List.length_cons, scaledAbsSum_app, exactSum_app] at *
    have hfn : ∀ c ∈ n.vals, IsFin c := fun c hc => hf c (List.mem_append_left _ hc)
    have hfs : ∀ c ∈ Nest.valsL ns, IsFin c := fun c hc => hf c (List.mem_append_right _ hc)
    have h3 := Nest.three_length_le ns
    have hS := natAbs_exactSum_le hfn
    obtain ⟨fv, ev⟩ := Nest.near n hv hfn (by omega) (by omega)
    obtain ⟨hlen, hfv, herr, hmag⟩ := Nest.nearL ns (m := m) hvs hfs (by omega) (by omega) (by omega)
    simp only [List.map_cons, exactSum, scaledAbsSum, exact]
    rw [fin_canon fv]
    generalize scaledAbsSum (n.vals.map .float) = b at *
    generalize exactSum (n.vals.map .float) = s at *
    generalize scaledAbsSum ((Nest.valsL ns).map .float) = B at *
    generalize exactSum ((Nest.valsL ns).map .float) = S at *
    generalize exactSum (vs.map .float) = X at *
    generalize scaledAbsSum (vs.map .float) = A at *
    generalize Nest.weightL ns = W at *
    generalize n.weight = w at *
    generalize scaled v = x at *
    refine ⟨by omega, ?_, ?_, ?_⟩
    · intro c hc
      rcases List.mem_cons.1 hc with rfl | hc
      · exact fv
      · exact hfv c hc
    · have hwm : w ≤ m := by omega
      clear hmag hov hm hS hfv hfs hfn hf hv hvs fv
      have k1 : (w + 1) * (b + w * 2 ^ 52) ≤ (m + 1) * (b + (w + 3) * 2 ^ 52) :=
        Nat.mul_le_mul (Nat.succ_le_succ hwm) (by omega)
      have e : (m + 1) * (b + B + (w + 3 + W) * 2 ^ 52) =
          (m + 1) * (b + (w + 3) * 2 ^ 52) + (m + 1) * (B + W * 2 ^ 52) := by
        rw [← Nat.mul_add]; congr 1; omega
      rw [e]
      refine natAbs_tri_mul (y := s + X) (p := 2 * ((w + 1) * (b + w * 2 ^ 52))) ?_
        (q := 2 * ((m + 1) * (B + W * 2 ^ 52))) ?_ ?_
      · rw [Int.add_sub_add_right]; exact ev
      · rw [Int.add_sub_add_left]; exact herr
      · rw [Nat.mul_add 2]; exact Nat.add_le_add_right (Nat.mul_le_mul_left 2 k1) _
    · have k2 : (w + 1) * (b + w * 2 ^ 52) ≤ (2 ^ 32 + 1) * (b + w * 2 ^ 52) :=
        Nat.mul_le_mul_right _ (by omega)
      clear herr hov hm hfv hfs hfn hf hv hvs fv
      generalize (w + 1) * (b + w * 2 ^ 52) = P at ev k2
      omega
end

mutual
theorem Nest.vals_abs : ∀ n : Nest, n.abs.vals = n.vals.map absCode
  | .leaves cs => rfl
  | .sums ns => by simpa [Nest.abs, Nest.vals] using Nest.valsL_abs ns
theorem Nest.valsL_abs : ∀ ns : List Nest, Nest.valsL (Nest.absL ns) = (Nest.valsL ns).map absCode
  | [] => rfl
  | n :: ns => by simp [Nest.absL, Nest.valsL, Nest.vals_abs n, Nest.valsL_abs ns]
end

mutual
theorem Nest.weight_abs : ∀ n : Nest, n.abs.weight = n.weight
  | .leaves cs => by simp [Nest.abs, Nest.weight]
  | .sums ns => by simpa [Nest.abs, Nest.weight] using Nest.weightL_abs ns
theorem Nest.weightL_abs : ∀ ns : List Nest, Nest.weightL (Nest.absL ns) = Nest.weightL ns
  | [] => rfl
  | n :: ns => by simp [Nest.absL, Nest.weightL, Nest.weight_abs n, Nest.weightL_abs ns]
end

mutual
/-- The reference's value is one an engine may give (`EXACT` in every place). -/
theorem Nest.ref_allowed : ∀ n : Nest, n.Allowed n.ref
  | .leaves cs => .flat (b := "EXACT") (by simp [SumOrder, Nest.ref, Nest.vals])
  | .sums ns => .sums (b := "EXACT") (Nest.refL_allowed ns) (by simp [SumOrder, Nest.ref])
theorem Nest.refL_allowed : ∀ ns : List Nest, Nest.AllowedL ns (Nest.refL ns)
  | [] => .nil
  | n :: ns => .cons (Nest.ref_allowed n) (Nest.refL_allowed ns)
end

/-- **The margin check of a sum of sums, end to end, in codes** (#5223): `margin_sum` for a
nest, whose check reads any weight `w` from the nest's own on (`Nest.weight`) in the count's
place: an inner group without values adds to the weight and to nothing else. If the check
passes on one value `v₁` of the nest, with `a` the engine's nested sum of the magnitudes,
every value `v₂` an engine may give and the reference's lie strictly on one side of `t`. -/
theorem margin_nest {n : Nest} {w : Nat} {v₁ v₂ a t : Int} (hf : ∀ c ∈ n.vals, IsFin c)
    (hw1 : 1 ≤ w) (hnw : n.weight ≤ w) (hw : w ≤ 2 ^ 32)
    (hov : 4 * (scaledAbsSum (n.vals.map .float) + w * 2 ^ 52) ≤ maxMag)
    (h₁ : n.Allowed v₁) (h₂ : n.Allowed v₂) (hA : n.abs.Allowed a) (ht : IsFin t)
    (hpass : marginPass false w a v₁ t) :
    (t < v₂ ∧ t < n.ref) ∨ (v₂ < t ∧ n.ref < t) := by
  have hnw2 := Nat.mul_le_mul_right (2 ^ 52) hnw
  have hov' : 4 * (scaledAbsSum (n.vals.map .float) + n.weight * 2 ^ 52) ≤ maxMag :=
    Nat.le_trans (Nat.mul_le_mul_left 4 (Nat.add_le_add_left hnw2 _)) hov
  have near {v : Int} (h : n.Allowed v) := (Nest.near n h hf (Nat.le_trans hnw hw) hov').mono hnw
  obtain ⟨f1, e1⟩ := near h₁
  obtain ⟨-, e2⟩ := near h₂
  obtain ⟨-, er⟩ := near n.ref_allowed
  have hfa : ∀ c ∈ n.abs.vals, IsFin c := by
    rw [Nest.vals_abs]
    intro c hc
    obtain ⟨x, hx, rfl⟩ := List.mem_map.1 hc
    exact absCode_fin (hf x hx)
  obtain ⟨fa, ea⟩ := (Nest.near n.abs hA hfa (by rw [Nest.weight_abs]; exact Nat.le_trans hnw hw)
    (by rw [Nest.weight_abs, Nest.vals_abs, scaledAbsSum_abs]; exact hov')).mono
      (by rw [Nest.weight_abs]; exact hnw)
  rw [Nest.vals_abs, scaledAbsSum_abs, exactSum_abs hf] at ea
  generalize scaledAbsSum (n.vals.map .float) = B at *
  generalize exactSum (n.vals.map .float) = S at *
  have split (T : Nat) : 2 * ((w + 1) * T) = 2 * (w * T) + 2 * T := by
    rw [Nat.add_mul, Nat.one_mul, Nat.mul_add]
  rw [split] at e1 e2 er ea
  have hX := check_sum f1 ht fa hw1 hw hov ea hpass
  generalize B + w * 2 ^ 52 = T at e1 e2 er hX
  generalize w * T = W at e1 e2 er hX
  have key : (scaled t < scaled v₂ ∧ scaled t < scaled n.ref) ∨
      (scaled v₂ < scaled t ∧ scaled n.ref < scaled t) := by omega
  rcases key with ⟨k1, k2⟩ | ⟨k1, k2⟩
  · exact .inl ⟨lt_of_scaled_lt k1, lt_of_scaled_lt k2⟩
  · exact .inr ⟨lt_of_scaled_lt k1, lt_of_scaled_lt k2⟩

/-! ## `AVG` -/

/-- Dividing by a count `1 ≤ n ≤ 2⁵³`, rounded once: `n · y` within
`2⁻⁵³ (|a| + n · 2⁻¹⁰²²)` of `a`. -/
theorem div_n {a : Int} {n : Nat} (ha : IsFin a) (hn1 : 1 ≤ n) (hn : n ≤ 2 ^ 53)
    (h : (scaled a).natAbs ≤ 2 ^ 2097) :
    IsFin (canon (fdiv a (ofInt n))) ∧
      2 ^ 53 * ((n : Int) * scaled (canon (fdiv a (ofInt n))) - scaled a).natAbs ≤
        (scaled a).natAbs + n * 2 ^ 52 := by
  obtain ⟨fN, sN⟩ := ofInt_nat hn
  have hb0 : scaled (ofInt n) ≠ 0 := by rw [sN]; omega
  have hbn : (scaled (ofInt n)).natAbs = n * 2 ^ 1074 := by rw [sN]; omega
  have hsz : (scaled a).natAbs * 2 ^ 1074 ≤ 2 ^ 2097 * (n * 2 ^ 1074) := by
    have h1 := Nat.mul_le_mul_right (2 ^ 1074) h
    have h2 : 2 ^ 2097 * 2 ^ 1074 ≤ 2 ^ 2097 * (n * 2 ^ 1074) :=
      Nat.mul_le_mul_left _ (Nat.le_mul_of_pos_left _ hn1)
    exact Nat.le_trans h1 h2
  obtain ⟨hf, he⟩ := div_parts ha fN hb0 (by rw [hbn]; exact hsz)
  refine ⟨hf, ?_⟩
  rw [hbn, sN] at he
  have e : scaled (canon (fdiv a (ofInt n))) * ((n : Int) * 2 ^ 1074) - scaled a * 2 ^ 1074 =
      ((n : Int) * scaled (canon (fdiv a (ofInt n))) - scaled a) * 2 ^ 1074 := by grind
  rw [e, Int.natAbs_mul] at he
  have hm := Nat.max_le.2 ⟨Nat.le_add_right ((scaled a).natAbs * 2 ^ 1074) (n * 2 ^ 1074 * 2 ^ 52),
    Nat.le_add_left (n * 2 ^ 1074 * 2 ^ 52) ((scaled a).natAbs * 2 ^ 1074)⟩
  have e2 : (scaled a).natAbs * 2 ^ 1074 + n * 2 ^ 1074 * 2 ^ 52 =
      ((scaled a).natAbs + n * 2 ^ 52) * 2 ^ 1074 := by grind
  have e3 : 2 ^ 53 * (((n : Int) * scaled (canon (fdiv a (ofInt n))) - scaled a).natAbs *
      (2 ^ 1074 : Int).natAbs) = 2 ^ 53 * ((n : Int) * scaled (canon (fdiv a (ofInt n))) - scaled a).natAbs *
        2 ^ 1074 := by rw [show (2 ^ 1074 : Int).natAbs = 2 ^ 1074 from rfl, Nat.mul_assoc]
  rw [e3] at he
  have h4 := Nat.le_trans he hm
  rw [e2] at h4
  exact Nat.le_of_mul_le_mul_right h4 (Nat.two_pow_pos _)

theorem natAbs_tri (x y z : Int) : (x - z).natAbs ≤ (x - y).natAbs + (y - z).natAbs := by
  have := Int.natAbs_add_le (x - y) (y - z)
  rwa [show x - y + (y - z) = x - z by omega] at this

/-- The arithmetic of `AvgOrder.near`: a sum near the exact sum, divided and
rounded once more. -/
theorem avg_near_arith {T W B n : Nat} {x z S : Int} (hnT : W ≤ 2 ^ 32 * T)
    (es : (x - S).natAbs * 2 ^ 53 ≤ 2 * W + 2 * T) (hS : S.natAbs ≤ B)
    (ev : 2 ^ 53 * (z - x).natAbs ≤ x.natAbs + n * 2 ^ 52)
    (hT : B + n * 2 ^ 52 = T) : (z - S).natAbs * 2 ^ 53 ≤ 2 * W + 4 * T := by
  have h1 := natAbs_tri x S 0
  have h2 := natAbs_tri z x S
  simp only [Int.sub_zero] at h1
  generalize (x - S).natAbs = a at es h1 h2
  generalize (z - x).natAbs = b at ev h2
  generalize (z - S).natAbs = c at h2 ⊢
  have haT : a ≤ T := by
    have : a * 2 ^ 53 ≤ T * 2 ^ 53 := by clear ev h1 h2 hS hT; omega
    exact Nat.le_of_mul_le_mul_right this (Nat.two_pow_pos _)
  have h3 : c * 2 ^ 53 ≤ b * 2 ^ 53 + a * 2 ^ 53 := by
    rw [← Nat.add_mul]; exact Nat.mul_le_mul_right _ h2
  rw [Nat.mul_comm] at ev
  obtain ⟨C, hC⟩ : ∃ C, c * 2 ^ 53 = C := ⟨_, rfl⟩
  obtain ⟨Bb, hB⟩ : ∃ Bb, b * 2 ^ 53 = Bb := ⟨_, rfl⟩
  obtain ⟨A, hA⟩ : ∃ A, a * 2 ^ 53 = A := ⟨_, rfl⟩
  rw [hC, hB, hA] at h3; rw [hC]; rw [hB] at ev; rw [hA] at es
  clear h2 hnT hC hB hA
  omega

/-- **A mean `AvgOrder` allows is near the exact mean**: `n` times it is
within `(2(n + 1) + 2) · T · 2⁻⁵³` of the exact sum, on the conditions of
`SumOrder.near`. `EXACT` rounds the exact mean once; every other behaviour
divides a sum `SumOrder.near` bounds, rounding once more. -/
theorem AvgOrder.near {b : Behaviour} {cs : List Int} {v : Int}
    (h : AvgOrder b (cs.map .float) v) (hf : ∀ c ∈ cs, IsFin c) (hn1 : 1 ≤ cs.length)
    (hn : cs.length ≤ 2 ^ 32)
    (hov : 4 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) ≤ maxMag) :
    IsFin (canon v) ∧ ((cs.length : Int) * scaled (canon v) - exactSum (cs.map .float)).natAbs * 2 ^ 53 ≤
      2 * (cs.length * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52)) +
        4 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) := by
  have hS := natAbs_exactSum_le hf
  have hnT : cs.length * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) ≤
      2 ^ 32 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) := Nat.mul_le_mul_right _ hn
  have hmax : maxMag ≤ 2 ^ 2098 := by rw [maxMag_def]; omega
  by_cases hb : b = "EXACT"
  · simp only [AvgOrder, hb, ↓reduceIte] at h
    rw [h, floatAvgCR, nonFinite_of_fin (fun c hc => by rw [fin_canon (hf c hc)]; exact hf c hc), Option.getD_none, List.length_map]
    have hfin := ofExactDiv_fin (v := exactSum (cs.map .float)) (n := cs.length) (by omega)
      (Nat.le_trans (by omega) (Nat.le_mul_of_pos_left _ (by omega)))
    have he := ofExactDiv_err (by omega) hfin
    rw [fin_canon hfin]
    refine ⟨hfin, ?_⟩
    have := Nat.max_le.2 ⟨Nat.le_add_right (exactSum (cs.map .float)).natAbs (cs.length * 2 ^ 52),
      Nat.le_add_left (cs.length * 2 ^ 52) (exactSum (cs.map .float)).natAbs⟩
    omega
  · simp only [AvgOrder, hb, ↓reduceIte] at h
    obtain ⟨s, hs, rfl⟩ := h
    obtain ⟨fs, es⟩ := SumOrder.near hs hf hn (by omega)
    rw [List.length_map]
    generalize hT : scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52 = T at es hnT hov ⊢
    generalize cs.length * T = W at es hnT ⊢
    have hsz : (scaled s).natAbs ≤ 2 ^ 2097 := by
      have h1 := natAbs_tri (scaled s) (exactSum (cs.map .float)) 0
      simp only [Int.sub_zero] at h1
      have : (scaled s - exactSum (cs.map .float)).natAbs ≤ T := by
        have : (scaled s - exactSum (cs.map .float)).natAbs * 2 ^ 53 ≤ T * 2 ^ 53 := by
          clear h1 hS hT hf hs fs; omega
        exact Nat.le_of_mul_le_mul_right this (Nat.two_pow_pos _)
      clear es hnT hf hs fs; omega
    obtain ⟨fv, ev⟩ := div_n fs hn1 (by omega) hsz
    exact ⟨fv, avg_near_arith hnT es hS ev hT⟩

/-- The arithmetic of `check_avg`, with the products as atoms. -/
theorem avg_final {n c Y P M D X Wi Ti : Int} (hn1 : 1 ≤ n) (hn : n ≤ 2 ^ 32)
    (a1 : n * ((2 ^ 53 - 1) * (c * Y) - 2 ^ 1126) ≤ n * (2 ^ 53 * (2 ^ 1074 * M)))
    (a2 : c * ((2 ^ 53 - 1) * P - n * 2 ^ 52) ≤ c * (2 ^ 53 * (n * Y)))
    (a3 : (8 * n + 32) * (2 ^ 1021 * (2 ^ 53 - 4)) * P ≤ 2 ^ 53 * c * P)
    (a4 : n * c ≤ n * 2 ^ 1060) (a5 : n * Ti ≤ n * (2 * P)) (a6 : n * M ≤ n * D)
    (a7 : n * (2 ^ 53 * D) ≤ n * ((2 ^ 53 + 1) * X)) (hP2 : Ti ≤ 2 * P)
    (hWi : Wi = n * Ti) (hWT : Wi ≤ 2 ^ 32 * Ti) (hTn : n * 2 ^ 52 ≤ Ti) :
    4 * Wi + 8 * Ti < n * X * 2 ^ 53 := by
  -- Monomials as atoms.
  have e1 : n * ((2 ^ 53 - 1) * (c * Y) - 2 ^ 1126) = (2 ^ 53 - 1) * (n * c * Y) - 2 ^ 1126 * n := by grind
  have e2 : n * (2 ^ 53 * (2 ^ 1074 * M)) = 2 ^ 1127 * (n * M) := by grind
  have e3 : c * ((2 ^ 53 - 1) * P - n * 2 ^ 52) = (2 ^ 53 - 1) * (c * P) - 2 ^ 52 * (n * c) := by grind
  have e4 : c * (2 ^ 53 * (n * Y)) = 2 ^ 53 * (n * c * Y) := by grind
  have e5 : (8 * n + 32) * (2 ^ 1021 * (2 ^ 53 - 4)) * P =
      8 * (2 ^ 1021 * (2 ^ 53 - 4)) * (n * P) + 32 * (2 ^ 1021 * (2 ^ 53 - 4)) * P := by grind
  have e6 : 2 ^ 53 * c * P = 2 ^ 53 * (c * P) := by grind
  have e7 : n * (2 * P) = 2 * (n * P) := by grind
  have e8 : n * (2 ^ 53 * D) = 2 ^ 53 * (n * D) := by grind
  have e9 : n * ((2 ^ 53 + 1) * X) = (2 ^ 53 + 1) * (n * X) := by grind
  have e10 : n * X * 2 ^ 53 = 2 ^ 53 * (n * X) := by grind
  rw [e1, e2] at a1; rw [e3, e4] at a2; rw [e5, e6] at a3; rw [e7, ← hWi] at a5; rw [e8, e9] at a7
  rw [e10]
  obtain ⟨NCY, h1⟩ : ∃ z, n * c * Y = z := ⟨_, rfl⟩
  obtain ⟨NM, h2⟩ : ∃ z, n * M = z := ⟨_, rfl⟩
  obtain ⟨CP, h3⟩ : ∃ z, c * P = z := ⟨_, rfl⟩
  obtain ⟨NC, h4⟩ : ∃ z, n * c = z := ⟨_, rfl⟩
  obtain ⟨NP, h5⟩ : ∃ z, n * P = z := ⟨_, rfl⟩
  obtain ⟨ND, h6⟩ : ∃ z, n * D = z := ⟨_, rfl⟩
  obtain ⟨NX, h7⟩ : ∃ z, n * X = z := ⟨_, rfl⟩
  rw [h1, h2] at a1; rw [h3, h1, h4] at a2; rw [h5, h3] at a3; rw [h4] at a4; rw [h5] at a5
  rw [h2, h6] at a6; rw [h6, h7] at a7; rw [h7]
  clear h1 h2 h3 h4 h5 h6 h7 e1 e2 e3 e4 e5 e6 e7 e8 e9 e10 hWi
  -- `2⁵³ · c · P ≥ 4 C W + 16 C T`.
  have s1 : 4 * (2 ^ 1021 * (2 ^ 53 - 4)) * Wi + 16 * (2 ^ 1021 * (2 ^ 53 - 4)) * Ti ≤ 2 ^ 53 * CP := by
    omega
  -- `2¹⁰⁶ · n · c · y ≥ (2⁵³ − 1)(4 C W + 16 C T) − 2¹¹⁶⁵ n`.
  have s2 : (2 ^ 53 - 1) * (4 * (2 ^ 1021 * (2 ^ 53 - 4)) * Wi + 16 * (2 ^ 1021 * (2 ^ 53 - 4)) * Ti) -
      2 ^ 1165 * n ≤ 2 ^ 106 * NCY := by
    clear a1 a5 a6 a7 a3 hP2 hWT
    omega
  -- `n · m`.
  have s3 : (2 ^ 53 - 1) * ((2 ^ 53 - 1) * (4 * (2 ^ 1021 * (2 ^ 53 - 4)) * Wi +
      16 * (2 ^ 1021 * (2 ^ 53 - 4)) * Ti) - 2 ^ 1165 * n) - 2 ^ 1232 * n ≤ 2 ^ 1233 * NM := by
    clear a2 a4 a5 a6 a7 a3 hP2 hWT s1
    omega
  clear a1 a2 a3 a4 a5 s1 s2
  omega

/-- **The check of an `AVG`, in codes**: as `check_sum`, for a group whose
engine mean `v` passes the check with `c₀ = 32` and the margin divided by
`n`: `n · |v − t| > (4(n + 1) + 4) · T · 2⁻⁵³`, twice the distance
`AvgOrder.near` allows `n` times any mean from the exact sum. -/
theorem check_avg {v t a : Int} {n B : Nat} (hv : IsFin v) (ht : IsFin t) (ha : IsFin a)
    (hn1 : 1 ≤ n) (hn : n ≤ 2 ^ 32) (hov : 4 * (B + n * 2 ^ 52) ≤ maxMag)
    (hA : (scaled a - B).natAbs * 2 ^ 53 ≤ 2 * (n * (B + n * 2 ^ 52)) + 2 * (B + n * 2 ^ 52))
    (hpass : marginPass true n a v t) :
    4 * (n * (B + n * 2 ^ 52)) + 8 * (B + n * 2 ^ 52) <
      ((n : Int) * (scaled v - scaled t)).natAbs * 2 ^ 53 := by
  have hm := maxMag_def
  generalize hT : B + n * 2 ^ 52 = T at hov hA ⊢
  have hnT : n * T ≤ 2 ^ 32 * T := Nat.mul_le_mul_right T hn
  have hWi : ((n * T : Nat) : Int) = (n : Int) * (T : Int) := by push_cast; rfl
  generalize hW : n * T = W at hA hnT hWi ⊢
  obtain ⟨fN, sN⟩ := ofInt_nat (n := n) (by omega)
  obtain ⟨f8, s8⟩ := marginEight_eq
  obtain ⟨f32, s32⟩ := marginC0_eq true
  obtain ⟨fU, sU⟩ := marginUlp_eq
  obtain ⟨fT, sT⟩ := marginTiny_eq
  simp only [marginConst, ↓reduceIte] at s32
  simp only [marginPass, marginCode, ↓reduceIte] at hpass
  generalize hc1 : canon (fmul marginEight (ofInt n)) = c1 at hpass
  generalize hc2 : canon (fadd c1 (marginC0 true)) = c2 at hpass
  generalize hc3 : canon (fmul c2 marginUlp) = c3 at hpass
  generalize hq : canon (fmul (ofInt n) marginTiny) = q at hpass
  generalize hp : canon (fadd a q) = p at hpass
  generalize hy : canon (fdiv p (ofInt n)) = y at hpass
  generalize hmc : canon (fmul c3 y) = m at hpass
  generalize hd : canon (fsub v t) = d at hpass
  -- `cₙ`, with `c₀ = 32`.
  obtain ⟨f1, l1, u1⟩ := mul_le f8 fN (by omega) (by omega) (by rw [s8, sN]; omega)
  rw [hc1, s8, sN] at l1 u1; rw [hc1] at f1
  obtain ⟨f2, l2, u2⟩ := add_le f1 f32 (by omega) (by omega)
  rw [hc2] at f2 l2 u2
  obtain ⟨f3, l3, u3⟩ := mul_le f2 fU (by omega) (by omega) (by rw [sU]; omega)
  rw [hc3, sU] at l3 u3; rw [hc3] at f3
  have hc3lo : (8 * (n : Int) + 32) * (2 ^ 1021 * (2 ^ 53 - 4)) ≤ 2 ^ 53 * scaled c3 := by omega
  have hc3hi : scaled c3 ≤ 2 ^ 1060 := by omega
  clear l1 u1 l2 u2 l3 u3
  -- `p = fl(a + fl(n · 2⁻¹⁰²²))`, as for a `SUM`.
  obtain ⟨fq, lq, uq⟩ := mul_le fN fT (by omega) (by omega) (by rw [sN, sT]; omega)
  rw [hq, sN, sT] at lq uq; rw [hq] at fq
  obtain ⟨fp, lp, up⟩ := add_le ha fq (by omega) (by omega)
  rw [hp] at fp lp up
  have hP2 : (T : Int) ≤ 2 * scaled p := by omega
  have hP3 : 0 ≤ scaled p ∧ scaled p ≤ 2 ^ 2097 := by omega
  clear lq uq lp up
  -- `y = fl(p / n)`: `n · y` near `p`, and `0 ≤ y ≤ 2²⁰⁹⁸`.
  obtain ⟨fy, ey⟩ := div_n fp hn1 (by omega) (by omega)
  rw [hy] at fy ey
  have hNY : (2 ^ 53 - 1) * scaled p - n * 2 ^ 52 ≤ 2 ^ 53 * ((n : Int) * scaled y) := by omega
  have hNY2 : (n : Int) * scaled y ≤ 2 ^ 2098 := by omega
  have hy0 : 0 ≤ scaled y := by
    apply Classical.byContradiction; intro h
    have : (n : Int) * scaled y ≤ 0 :=
      Int.mul_nonpos_of_nonneg_of_nonpos (Int.natCast_nonneg n) (by omega)
    omega
  have hy1 : scaled y ≤ 2 ^ 2098 := by
    have : scaled y ≤ (n : Int) * scaled y := by
      have := Int.mul_le_mul_of_nonneg_right (show (1 : Int) ≤ n by omega) hy0
      rwa [Int.one_mul] at this
    omega
  clear ey
  -- `m = fl(cₙ · y)`.
  have hcy : scaled c3 * scaled y ≤ 2 ^ 3171 := by
    have := Int.mul_le_mul hc3hi hy1 hy0 (by omega)
    omega
  obtain ⟨-, lm, -⟩ := mul_le f3 fy (by omega) hy0 hcy
  rw [hmc] at lm
  have hc30 : 0 ≤ scaled c3 := by omega
  -- Times `n`, as integers.
  have nn : (0 : Int) ≤ n := Int.natCast_nonneg n
  have a1 := Int.mul_le_mul_of_nonneg_left lm nn
  have a2 := Int.mul_le_mul_of_nonneg_left hNY hc30
  have a3 := Int.mul_le_mul_of_nonneg_right hc3lo hP3.1
  have a4 := Int.mul_le_mul_of_nonneg_left hc3hi nn
  have a5 := Int.mul_le_mul_of_nonneg_left hP2 nn
  -- `d = fl(v − t)`.
  by_cases hbig : (scaled v - scaled t).natAbs ≤ 2 ^ 2097
  · obtain ⟨fd, hd'⟩ := sub_rel hv ht hbig
    rw [hd] at fd hd'
    have hmd := pass_le fd hpass
    have a6 := Int.mul_le_mul_of_nonneg_left hmd nn
    have hX : 2 ^ 53 * ((scaled d).natAbs : Int) ≤ (2 ^ 53 + 1) * (scaled v - scaled t).natAbs := by
      omega
    have a7 := Int.mul_le_mul_of_nonneg_left hX nn
    rw [Int.natAbs_mul, Int.natAbs_natCast]
    have hTn : (n : Int) * 2 ^ 52 ≤ T := by omega
    have hWT : (W : Int) ≤ 2 ^ 32 * T := by omega
    suffices h : 4 * (W : Int) + 8 * T < (n : Int) * ((scaled v - scaled t).natAbs : Int) * 2 ^ 53 by
      exact_mod_cast h
    exact avg_final (by omega) (by omega) a1 a2 a3 a4 a5 a6 a7 hP2 hWi hWT hTn
  · rw [Int.natAbs_mul, Int.natAbs_natCast]
    have : (scaled v - scaled t).natAbs ≤ n * (scaled v - scaled t).natAbs :=
      Nat.le_mul_of_pos_left _ hn1
    omega

/-- **The margin check of an `AVG`, end to end, in codes** (#929): as
`margin_sum`, for means: if the check of an `AVG` passes on one mean `v₁` an
engine's `sum_order` allows, every mean `v₂` any `sum_order` allows and the
reference's `floatAvgCR` lie strictly on one side of `t`. A mean may round to
`-0.0`, so it is read by its canonical code, as comparisons read it (D31). -/
theorem margin_avg {b₁ b₂ bA : Behaviour} {cs : List Int} {v₁ v₂ a t : Int}
    (hf : ∀ c ∈ cs, IsFin c) (hne : cs ≠ []) (hn : cs.length ≤ 2 ^ 32)
    (hov : 4 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) ≤ maxMag)
    (h₁ : AvgOrder b₁ (cs.map .float) v₁) (h₂ : AvgOrder b₂ (cs.map .float) v₂)
    (hA : SumOrder bA ((cs.map absCode).map .float) a) (ht : IsFin t)
    (hpass : marginPass true cs.length a v₁ t) :
    (t < canon v₂ ∧ t < floatAvgCR (cs.map .float)) ∨ (canon v₂ < t ∧ floatAvgCR (cs.map .float) < t) := by
  have hn1 : 1 ≤ cs.length := by
    cases cs with
    | nil => exact absurd rfl hne
    | cons => simp
  have hov2 : 2 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) ≤ maxMag := by omega
  have hr : AvgOrder "EXACT" (cs.map .float) (floatAvgCR (cs.map .float)) := by simp [AvgOrder]
  obtain ⟨f1, e1⟩ := AvgOrder.near h₁ hf hn1 hn hov
  obtain ⟨-, e2⟩ := AvgOrder.near h₂ hf hn1 hn hov
  obtain ⟨-, er⟩ := AvgOrder.near hr hf hn1 hn hov
  rw [canon_floatAvgCR] at er
  have hfa : ∀ c ∈ cs.map absCode, IsFin c := by
    intro c hc
    obtain ⟨x, hx, rfl⟩ := List.mem_map.1 hc
    exact absCode_fin (hf x hx)
  have hla : (cs.map absCode).length = cs.length := List.length_map _
  obtain ⟨fa, ea⟩ := SumOrder.near hA hfa (by rw [hla]; exact hn)
    (by rw [hla, scaledAbsSum_abs]; exact hov2)
  rw [hla, scaledAbsSum_abs, exactSum_abs hf] at ea
  have hX := check_avg f1 ht fa hn1 hn hov ea (marginPass_canon ht hpass)
  rw [Int.mul_sub] at hX
  generalize scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52 = T at e1 e2 er hX
  generalize cs.length * T = W at e1 e2 er hX
  generalize exactSum (cs.map .float) = S at e1 e2 er
  have hn0 : (0 : Int) ≤ cs.length := Int.natCast_nonneg _
  generalize (cs.length : Int) = n at e1 e2 er hX hn0
  obtain ⟨A1, h1⟩ : ∃ z, n * scaled (canon v₁) = z := ⟨_, rfl⟩
  obtain ⟨A2, h2⟩ : ∃ z, n * scaled (canon v₂) = z := ⟨_, rfl⟩
  obtain ⟨AR, h3⟩ : ∃ z, n * scaled (floatAvgCR (cs.map .float)) = z := ⟨_, rfl⟩
  obtain ⟨AT, h4⟩ : ∃ z, n * scaled t = z := ⟨_, rfl⟩
  rw [h1] at e1; rw [h2] at e2; rw [h3] at er; rw [h1, h4] at hX
  have key : (AT < A2 ∧ AT < AR) ∨ (A2 < AT ∧ AR < AT) := by
    clear h1 h2 h3 h4 hf hne hov hov2 hr hfa hla f1 fa ea hpass h₁ h₂ hA; omega
  rw [← h2, ← h3, ← h4] at key
  rcases key with ⟨k1, k2⟩ | ⟨k1, k2⟩
  · exact .inl ⟨lt_of_scaled_lt (Int.lt_of_mul_lt_mul_left k1 hn0),
      lt_of_scaled_lt (Int.lt_of_mul_lt_mul_left k2 hn0)⟩
  · exact .inr ⟨lt_of_scaled_lt (Int.lt_of_mul_lt_mul_left k1 hn0),
      lt_of_scaled_lt (Int.lt_of_mul_lt_mul_left k2 hn0)⟩

/-! ## The range of an engine's double `AVG` (D35) -/

/-- `N` values in `[lo, hi]` keep `AvgOrder.near`'s conditions. -/
def avgSafe (N : Nat) (lo hi : Int) : Bool := 4 * (N * (rangeMag lo hi + 2 ^ 52)) ≤ maxMag

/-- The least an engine's `AVG` of values in `[lo, hi]` may be. -/
def avgLo (lo hi : Int) : Int := lo - (rangeMag lo hi + 2 ^ 52 : Nat)

/-- The most an engine's `AVG` of values in `[lo, hi]` may be. -/
def avgHi (lo hi : Int) : Int := hi + (rangeMag lo hi + 2 ^ 52 : Nat)

/-- **The range of an engine's double `AVG`** (D35), for the abstract domain
(#925): under every `sum_order` behaviour, the mean of `1 ≤ n ≤ N ≤ 2³²`
finite doubles in `[lo, hi]` is finite and in `[avgLo lo hi, avgHi lo hi]`
whenever `avgSafe` holds, read by its canonical code (a mean may round to
`-0.0`). The range is crude, as `SumOrder.bound`'s is. -/
theorem AvgOrder.bound {b : Behaviour} {cs : List Int} {c : Int} {N : Nat} {lo hi : Int}
    (h : AvgOrder b (cs.map .float) c) (hne : cs ≠ []) (hN : cs.length ≤ N)
    (h32 : N ≤ 2 ^ 32) (hr : ∀ x ∈ cs, IsFin x ∧ lo ≤ scaled x ∧ scaled x ≤ hi)
    (hsafe : avgSafe N lo hi = true) :
    IsFin (canon c) ∧ avgLo lo hi ≤ scaled (canon c) ∧ scaled (canon c) ≤ avgHi lo hi := by
  have hb' : ∀ x ∈ cs, lo ≤ scaled x ∧ scaled x ≤ hi := fun x hx => (hr x hx).2
  have hA := scaledAbsSum_le hb'
  have hsafe' := of_decide_eq_true hsafe
  have hn1 : 1 ≤ cs.length := by
    cases cs with
    | nil => exact absurd rfl hne
    | cons => simp
  have hR : scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52 ≤
      cs.length * (rangeMag lo hi + 2 ^ 52) := by rw [Nat.mul_add]; omega
  have hRN : cs.length * (rangeMag lo hi + 2 ^ 52) ≤ N * (rangeMag lo hi + 2 ^ 52) :=
    Nat.mul_le_mul_right _ hN
  obtain ⟨hf, he⟩ := AvgOrder.near h (fun x hx => (hr x hx).1) hn1 (by omega) (by omega)
  refine ⟨hf, ?_⟩
  have ⟨s1, s2⟩ := exactSum_bounds (cs := cs) (lo := lo) (hi := hi) fun x hx => by rw [fin_canon (hr x hx).1]; exact hb' x hx
  have hnT : cs.length * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) ≤
      2 ^ 32 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) := Nat.mul_le_mul_right _ (by omega)
  generalize scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52 = T at he hnT hR
  generalize cs.length * T = W at he hnT
  have hd : ((cs.length : Int) * scaled (canon c) - exactSum (cs.map .float)).natAbs ≤ T := by
    have : ((cs.length : Int) * scaled (canon c) - exactSum (cs.map .float)).natAbs * 2 ^ 53 ≤ T * 2 ^ 53 := by
      clear hRN hR s1 s2 hsafe' hsafe hA; omega
    exact Nat.le_of_mul_le_mul_right this (Nat.two_pow_pos _)
  have hn0 : (0 : Int) < cs.length := by omega
  have hRi : ((cs.length * (rangeMag lo hi + 2 ^ 52) : Nat) : Int) =
      (cs.length : Int) * ((rangeMag lo hi + 2 ^ 52 : Nat) : Int) := Int.natCast_mul _ _
  have el : (cs.length : Int) * avgLo lo hi =
      cs.length * lo - (cs.length : Int) * ((rangeMag lo hi + 2 ^ 52 : Nat) : Int) := by
    unfold avgLo; rw [Int.mul_sub]
  have eh : (cs.length : Int) * avgHi lo hi =
      cs.length * hi + (cs.length : Int) * ((rangeMag lo hi + 2 ^ 52 : Nat) : Int) := by
    unfold avgHi; rw [Int.mul_add]
  have k1 : (cs.length : Int) * avgLo lo hi ≤ (cs.length : Int) * scaled (canon c) := by
    rw [el]; clear hRN hsafe' hsafe hA hnT he; omega
  have k2 : (cs.length : Int) * scaled (canon c) ≤ (cs.length : Int) * avgHi lo hi := by
    rw [eh]; clear hRN hsafe' hsafe hA hnT he; omega
  exact ⟨Int.le_of_mul_le_mul_left k1 hn0, Int.le_of_mul_le_mul_left k2 hn0⟩

/-! ## The check's columns, row by row -/

theorem fadd_congr {a b a' b' : Int} (ha : canon a = canon a') (hb : canon b = canon b') :
    canon (fadd a b) = canon (fadd a' b') := by
  rw [← fadd_canon a b, ← fadd_canon a' b', ha, hb]

theorem fmul_congr {a b a' b' : Int} (ha : canon a = canon a') (hb : canon b = canon b') :
    canon (fmul a b) = canon (fmul a' b') := by
  rw [← fmul_canon a b, ← fmul_canon a' b', ha, hb]

theorem fdiv_congr_left {a a' : Int} (b : Int) (ha : canon a = canon a') :
    canon (fdiv a b) = canon (fdiv a' b) := by
  rw [← fdiv_canon_left a b, ← fdiv_canon_left a' b, ha]

variable [Boxes.Ambient]

/-- On a group's row, the check's margin column is `marginCode`, up to
`canon`. -/
theorem marginExpr_eval {row : Row} {s : Nat} {avg : Bool} {n : Nat} {a : Int}
    (hn : row.getD (s + 1) .null = .int n) (ha : row.getD (s + 2) .null = .float a) :
    ∃ x, (marginExpr s avg).eval row = .float x ∧ canon x = marginCode avg n a := by
  have hc : canon (fmul (fadd (fmul marginEight (ofInt n)) (marginC0 avg)) marginUlp) =
      canon (canon (fmul (canon (fadd (canon (fmul marginEight (ofInt n))) (marginC0 avg))) marginUlp)) := by
    rw [canon_idem]; refine fmul_congr ?_ rfl; rw [canon_idem]; exact fadd_congr (by rw [canon_idem]) rfl
  have hp : canon (fadd a (fmul (ofInt n) marginTiny)) =
      canon (canon (fadd a (canon (fmul (ofInt n) marginTiny)))) := by
    rw [canon_idem]; exact fadd_congr rfl (by rw [canon_idem])
  cases avg <;> simp only [marginExpr, Expr.eval, hn, ha, Bool.false_eq_true, ↓reduceIte] <;>
    refine ⟨_, rfl, ?_⟩ <;> simp only [marginCode, Bool.false_eq_true, ↓reduceIte]
  · exact fmul_congr hc hp
  · refine fmul_congr hc ?_
    rw [canon_ofInt, canon_idem]
    exact fdiv_congr_left _ (by rw [hp, canon_idem])

/-- On a group's row, the check's `v − t` column is `fsub v t`. -/
theorem marginDiff_eval {row : Row} {s : Nat} {t : Expr} {v tc : Int}
    (hv : row.getD s .null = .float v) (ht : t.eval row = .float tc) :
    (marginDiff s t).eval row = .float (fsub v tc) := by
  simp only [marginDiff, Expr.eval, hv, ht]; rfl

/-- **A group the check does not flag passes it**: on a row of `k` columns
with `n ≥ 1` values, `v − t` and the margin appended, a flag that is not true
means the margin is below `|fl(v − t)|` and `n ≤ 2³²`. -/
theorem marginFlag_eval {row : Row} {k s : Nat} {n : Nat} {d m : Int} (hk : row.length = k)
    (hs : s + 1 < k) (hn : row.getD (s + 1) .null = .int n) (hn1 : 1 ≤ n)
    (h : ((marginFlag k s).eval (row ++ [.float d, .float m])).isTrue = false) :
    (canon m < canon d ∨ canon m < canon (negI d)) ∧ n ≤ 2 ^ 32 := by
  have g1 : (row ++ [Value.float d, .float m]).getD (s + 1) .null = .int n := by
    rw [List.getD_eq_getElem?_getD] at hn ⊢
    rw [List.getElem?_append_left (by omega)]; exact hn
  have g2 : (row ++ [Value.float d, .float m]).getD k .null = .float d := by
    rw [List.getD_eq_getElem?_getD, List.getElem?_append_right (by omega)]; simp [hk]
  have g3 : (row ++ [Value.float d, .float m]).getD (k + 1) .null = .float m := by
    rw [List.getD_eq_getElem?_getD, List.getElem?_append_right (by omega)]; simp [hk]
  simp only [marginFlag, Expr.eval, g1, g2, g3] at h
  change (or3 (and3 (.bool !(decide ((n : Int) < 1))) (UnFn.apply .not (or3
    (.bool (decide (canon m < canon d))) (.bool (decide (canon m < canon (negI d)))))))
    (.bool (decide ((2 : Int) ^ 32 < n)))).isTrue = false at h
  have h0 : decide ((n : Int) < 1) = false := by simp; omega
  rw [h0] at h
  generalize hb1 : decide (canon m < canon d) = b1 at h
  generalize hb2 : decide (canon m < canon (negI d)) = b2 at h
  generalize hb3 : decide ((2 : Int) ^ 32 < n) = b3 at h
  have hk : (b1 || b2) = true ∧ b3 = false := by
    revert h; cases b1 <;> cases b2 <;> cases b3 <;> simp [or3, and3, UnFn.apply, Value.isTrue]
  obtain ⟨k1, k2⟩ := hk
  subst hb1 hb2 hb3
  simp only [Bool.or_eq_true, decide_eq_true_eq, decide_eq_false_iff_not] at k1 k2
  exact ⟨k1, by omega⟩

/-- **The check's verdict on a group's row** (#929): on an aggregate's row
whose column `s` holds the group's sum or mean `v`, `s + 1` its count `n ≥ 1`
and `s + 2` its `SUM(ABS(x))` `a`, the row `marginCount` projects is not
flagged only if the group passes the check (`marginPass`) and `n ≤ 2³²`: the
premises `margin_sum` and `margin_avg` take. -/
theorem margin_row {row : Row} {k s : Nat} {t : Expr} {v a tc : Int} {n : Nat} {avg : Bool}
    (hk : row.length = k) (hs : s + 2 < k) (hv : row.getD s .null = .float v)
    (hn : row.getD (s + 1) .null = .int n) (ha : row.getD (s + 2) .null = .float a)
    (ht : t.eval row = .float tc) (hn1 : 1 ≤ n)
    (h : ((marginFlag k s).eval
      (row ++ [(marginDiff s t).eval row, (marginExpr s avg).eval row])).isTrue = false) :
    marginPass avg n a v tc ∧ n ≤ 2 ^ 32 := by
  obtain ⟨x, hx, hcx⟩ := marginExpr_eval (avg := avg) hn ha
  rw [marginDiff_eval hv ht, hx] at h
  obtain ⟨hp, hn32⟩ := marginFlag_eval hk (by omega) hn hn1 h
  refine ⟨?_, hn32⟩
  unfold marginPass
  rw [← hcx, ← canon_negI_neg]
  exact hp

/-- **The same of the row `marginCount` projects** (ruling 667 H): the flag of an infinity or a NaN
beside `marginFlag`, and `0.0` for `v − t` where it holds. -/
theorem margin_row_cols {row : Row} {k s : Nat} {t : Expr} {v a tc : Int} {n : Nat} {avg : Bool}
    (hk : row.length = k) (hs : s + 2 < k) (hv : row.getD s .null = .float v)
    (hn : row.getD (s + 1) .null = .int n) (ha : row.getD (s + 2) .null = .float a)
    (ht : t.eval row = .float tc) (hn1 : 1 ≤ n)
    (h : ((Expr.bin .or (.field (k + 2)) (marginFlag k s)).eval
      (row ++ (marginCols s t avg).map (·.eval row))).isTrue = false) :
    marginPass avg n a v tc ∧ n ≤ 2 ^ 32 := by
  have hlast : (row ++ (marginCols s t avg).map (·.eval row)).getD (k + 2) .null =
      (marginInf s t).eval row := by
    rw [List.getD_eq_getElem?_getD, List.getElem?_append_right (by omega)]
    simp [hk, marginCols]
  have hor : ∀ x y : Value, (or3 x y).isTrue = false → x.isTrue = false ∧ y.isTrue = false := by
    intro x y hxy
    have key : ∀ z : Value, z.isTrue = true → z = .bool true := by
      intro z hz
      cases z with
      | bool b => cases b <;> simp_all [Value.isTrue]
      | _ => simp [Value.isTrue] at hz
    constructor <;> refine Bool.eq_false_iff.mpr fun hz => ?_
    · rw [key x hz] at hxy
      simp [or3, Value.isTrue] at hxy
    · rw [key y hz] at hxy
      cases x with
      | bool b => cases b <;> simp [or3, Value.isTrue] at hxy
      | _ => simp [or3, Value.isTrue] at hxy
  obtain ⟨h1, h2⟩ := hor _ _ (show (or3 _ ((marginFlag k s).eval _)).isTrue = false from h)
  rw [show (Expr.field (k + 2)).eval (row ++ (marginCols s t avg).map (·.eval row)) = _ from hlast] at h1
  refine margin_row (avg := avg) hk hs hv hn ha ht hn1 ?_
  rw [← h2]
  congr 1
  refine Expr.eval_congr_cols _ fun i hi => ?_
  have hi' : i < k + 2 := by
    simp [marginFlag, Expr.cols] at hi; omega
  simp only [marginCols, List.map_cons, List.map_nil, Expr.eval, h1, Bool.false_eq_true, ite_false]
  rw [List.getD_eq_getElem?_getD, List.getD_eq_getElem?_getD]
  rcases Nat.lt_or_ge i k with hik | hik
  · rw [List.getElem?_append_left (by omega), List.getElem?_append_left (by omega)]
  · rw [List.getElem?_append_right (by omega), List.getElem?_append_right (by omega)]
    have : i = k ∨ i = k + 1 := by omega
    rcases this with rfl | rfl <;> simp [hk]

/-! ### The finish of a sum (#341, #6684)

A threshold may read a double sum through a `CASE` (`Expr.passes`), over a grouped sum or a
window's. The check bounds the sum itself, so the filter is decided as on the reference where the
`CASE` takes the same branch there: its conditions compare exact columns with constants. -/

/-- `=` and `<` of a scalar and any value read the scalar's canonical value. -/
theorem cmp_canonV_scalar {f : BinFn} (hf : f = .eq ∨ f = .lt) {w : Value} (hw : w.scalar = true)
    (v : Value) : BinFn.apply f w.canonV v = BinFn.apply f w v ∧
      BinFn.apply f v w.canonV = BinFn.apply f v w := by
  constructor <;> rcases hf with rfl | rfl <;> cases w <;> cases v <;>
    simp_all [Value.scalar, Value.canonV, BinFn.apply, FloatCode.canon_idem, Value.numPair]

/-- Two rows whose columns in `ex` are the same scalars, but for a zero's sign: a partition's or a
group's row on the reference and on an engine, with its extremes. -/
def SameExact (ex : Nat → Bool) (r₁ r₂ : Row) : Prop :=
  ∀ j, ex j = true → (r₁.getD j .null).scalar = true ∧ (r₂.getD j .null).scalar = true ∧
    (r₁.getD j .null).canonV = (r₂.getD j .null).canonV

theorem SameExact.cmp {ex : Nat → Bool} {r₁ r₂ : Row} (h : SameExact ex r₁ r₂) {f : BinFn}
    (hf : f = .eq ∨ f = .lt) {j : Nat} (hj : ex j = true) (v : Value) :
    BinFn.apply f (r₁.getD j .null) v = BinFn.apply f (r₂.getD j .null) v ∧
      BinFn.apply f v (r₁.getD j .null) = BinFn.apply f v (r₂.getD j .null) := by
  obtain ⟨h1, h2, h3⟩ := h j hj
  have a := cmp_canonV_scalar hf h1 v
  have b := cmp_canonV_scalar hf h2 v
  rw [h3] at a
  exact ⟨a.1.symm.trans b.1, a.2.symm.trans b.2⟩

/-- A condition of the finish's shape has one value on both rows. -/
theorem Expr.exactCond_eval {ex : Nat → Bool} {r₁ r₂ : Row} (h : SameExact ex r₁ r₂) (c : Expr)
    (hc : c.exactCond ex = true) : c.eval r₁ = c.eval r₂ := by
  fun_induction Expr.exactCond ex c <;> first
    | exact (h.cmp (.inr rfl) hc _).1
    | exact (h.cmp (.inr rfl) hc _).2
    | exact (h.cmp (.inl rfl) hc _).1
    | exact (h.cmp (.inl rfl) hc _).2
    | simp_all [Expr.eval]

/-- **What an expression passes it gives on both rows** (`Expr.passes`): the same constant, or the
column it passes. -/
theorem Expr.passes_eval {ex : Nat → Bool} {r₁ r₂ : Row} (h : SameExact ex r₁ r₂) (e : Expr) :
    ∀ {o : Option Nat}, e.passes ex = some o → e.eval r₁ = e.eval r₂ ∨
      ∃ j, o = some j ∧ e.eval r₁ = r₁.getD j .null ∧ e.eval r₂ = r₂.getD j .null := by
  induction e with
  | lit v => intro _ _; exact .inl rfl
  | field j =>
    intro o ho
    simp only [Expr.passes, Option.some.injEq] at ho
    exact .inr ⟨j, ho.symm, rfl, rfl⟩
  | ifThen c t e _ iht ihe =>
    intro o ho
    simp only [Expr.passes] at ho
    split at ho
    · rename_i hc
      have hce := Expr.exactCond_eval h c hc
      split at ho
      · rename_i a b ha hb
        have key : (∀ j, a = some j → o = some j) ∧ (∀ j, b = some j → o = some j) := by
          cases a <;> cases b <;> simp_all <;> grind
        simp only [Expr.eval, hce]
        split
        · rcases iht ha with h1 | ⟨j, hj, h1⟩
          · exact .inl h1
          · exact .inr ⟨j, key.1 j hj, h1⟩
        · rcases ihe hb with h1 | ⟨j, hj, h1⟩
          · exact .inl h1
          · exact .inr ⟨j, key.2 j hj, h1⟩
      · cases ho
    · cases ho
  | _ => intro o ho; simp [Expr.passes] at ho

/-- **A threshold on a finished sum is decided as the sum's** (#6684): where a comparison with the
sum in column `j` gives the same on both rows, as `margin_sum` and `margin_avg` show of a row the
check passes, so does the comparison with the expression that passes `j`. -/
theorem margin_finish {ex : Nat → Bool} {r₁ r₂ : Row} (h : SameExact ex r₁ r₂) {e : Expr} {j : Nat}
    (he : e.sumCol ex = some j) (cmp : Value → Value)
    (hs : cmp (r₁.getD j .null) = cmp (r₂.getD j .null)) : cmp (e.eval r₁) = cmp (e.eval r₂) := by
  unfold Expr.sumCol at he
  split at he
  · rename_i k hk
    simp only [Option.some.injEq] at he
    subst he
    rcases e.passes_eval h hk with h1 | ⟨i, hi, h1, h2⟩
    · rw [h1]
    · simp only [Option.some.injEq] at hi
      subst hi
      rw [h1, h2, hs]
  · cases he

/-! ### Exact on small integers (#1608 12b-1, D35 amended 2026-11-19)

Doubles that are integers, with `Σ |xᵢ| ≤ 2⁵³`: every partial sum is an
integer of at most `2⁵³`, which is a double, so every order adds exactly and
every engine's `SUM` is the exact sum. A mean divides that sum once by the
count, as the reference's rounds the exact mean once: the same double. -/

omit [Boxes.Ambient] in
theorem anyCode_canonV (p : Int → Bool) (vs : List Value) :
    anyCode p (vs.map Value.canonV) = anyCode p vs := by
  induction vs with
  | nil => rfl
  | cons v vs ih =>
    simp only [anyCode, List.map_cons, List.any_cons] at ih ⊢
    rw [ih]; cases v <;> simp [Value.canonV, canon_idem]

omit [Boxes.Ambient] in
theorem exactSum_canonV (vs : List Value) : exactSum (vs.map Value.canonV) = exactSum vs := by
  induction vs with
  | nil => rfl
  | cons v vs ih => cases v <;> simp [exactSum, Value.canonV, canon_idem, ih]

omit [Boxes.Ambient] in
theorem nonFinite_canonV (vs : List Value) : nonFinite (vs.map Value.canonV) = nonFinite vs := by
  simp only [nonFinite, anyCode_canonV]

omit [Boxes.Ambient] in
/-- The reference's `SUM` and `AVG` read the canonical codes only. -/
theorem floatSumCR_canonV (vs : List Value) : floatSumCR (vs.map Value.canonV) = floatSumCR vs := by
  simp only [floatSumCR, nonFinite_canonV, exactSum_canonV]

omit [Boxes.Ambient] in
theorem floatAvgCR_canonV (vs : List Value) : floatAvgCR (vs.map Value.canonV) = floatAvgCR vs := by
  simp only [floatAvgCR, nonFinite_canonV, exactSum_canonV, List.length_map]

/-- A double that is an integer: `k · 2¹⁰⁷⁴` in units of `2⁻¹⁰⁷⁴`. -/
def IntVal (v : Value) : Prop := ∃ c, v = .float c ∧ IsFin c ∧ ∃ k : Int, scaled c = k * unitK

omit [Boxes.Ambient] in
theorem scaledAbsSum_append (a b : List Value) :
    scaledAbsSum (a ++ b) = scaledAbsSum a + scaledAbsSum b := by
  induction a with
  | nil => simp [scaledAbsSum]
  | cons v a ih => cases v <;> simp only [List.cons_append, scaledAbsSum, ih] <;> omega

omit [Boxes.Ambient] in
theorem scaledAbsSum_perm {a b : List Value} (h : a.Perm b) : scaledAbsSum a = scaledAbsSum b := by
  induction h with
  | nil => rfl
  | cons v _ ih => cases v <;> simp [scaledAbsSum, ih]
  | swap v w l => cases v <;> cases w <;> simp only [scaledAbsSum] <;> omega
  | trans _ _ ih1 ih2 => rw [ih1, ih2]

omit [Boxes.Ambient] in
/-- An integer times `2¹⁰⁷⁴`, at most `2⁵³` of them, rounds to a finite
double of that value. -/
theorem ofExact_int_val {A : Int} (hA : ∃ k : Int, A = k * unitK) (hb : A.natAbs ≤ 2 ^ 53 * unitK) :
    IsFin (ofExact A) ∧ scaled (ofExact A) = A := by
  obtain ⟨k, rfl⟩ := hA
  have hk : k.natAbs ≤ 2 ^ 53 := by
    rw [Int.natAbs_mul, Int.natAbs_natCast] at hb
    exact Nat.le_of_mul_le_mul_right hb unitK_pos
  rw [ofExact_int hk, FloatCode.scaled_exactCode]
  exact ⟨by rw [← ofInt_exact hk]; exact ofInt_bounds k, rfl⟩

omit [Boxes.Ambient] in
/-- The exact sum of integers is an integer, at most their magnitudes. -/
theorem exactSum_int {vs : List Value} (h : ∀ v ∈ vs, IntVal v) :
    (∃ k : Int, exactSum vs = k * unitK) ∧ (exactSum vs).natAbs ≤ scaledAbsSum vs := by
  induction vs with
  | nil => exact ⟨⟨0, by simp [exactSum]⟩, by simp [exactSum]⟩
  | cons v vs ih =>
    obtain ⟨c, rfl, hc, j, hj⟩ := h v List.mem_cons_self
    obtain ⟨⟨k, hk⟩, hb⟩ := ih fun w hw => h w (List.mem_cons_of_mem _ hw)
    simp only [exactSum, scaledAbsSum, exact, fin_canon hc]
    refine ⟨⟨j + k, by rw [hj, hk, Int.add_mul]⟩, ?_⟩
    have := Int.natAbs_add_le (scaled c) (exactSum vs)
    omega

omit [Boxes.Ambient] in
/-- Integers have no non-finite double. -/
theorem nonFinite_int {vs : List Value} (h : ∀ v ∈ vs, IntVal v) : nonFinite vs = none := by
  obtain ⟨cs, rfl⟩ : ∃ cs : List Int, vs = cs.map .float := by
    refine ⟨floatsOf vs, ?_⟩
    induction vs with
    | nil => rfl
    | cons v vs ih =>
      obtain ⟨c, rfl, -, -⟩ := h v List.mem_cons_self
      rw [show floatsOf (Value.float c :: vs) = c :: floatsOf vs from rfl, List.map_cons,
        ← ih fun w hw => h w (List.mem_cons_of_mem _ hw)]
  exact nonFinite_of_fin fun c hc => by
    obtain ⟨c', he, hc', -⟩ := h (.float c) (List.mem_map_of_mem hc)
    cases he; rw [fin_canon hc']; exact hc'

omit [Boxes.Ambient] in
/-- A fold that adds doubles with `fadd`, over integers from an exact start,
stays exact. -/
theorem foldl_fadd_int {f : Int → Value → Int} (hf : ∀ acc c, f acc (.float c) = fadd acc c)
    {ws : List Value} (hw : ∀ v ∈ ws, IntVal v) {acc A : Int}
    (hacc : canon acc = ofExact A) (hA : ∃ k : Int, A = k * unitK)
    (hb : A.natAbs + scaledAbsSum ws ≤ 2 ^ 53 * unitK) :
    canon (ws.foldl f acc) = ofExact (A + exactSum ws) := by
  induction ws generalizing acc A with
  | nil => simpa [exactSum] using hacc
  | cons v ws ih =>
    obtain ⟨c, rfl, hc, j, hj⟩ := hw v List.mem_cons_self
    simp only [List.foldl_cons, scaledAbsSum, hf] at hb ⊢
    obtain ⟨hfA, hsA⟩ := ofExact_int_val hA (by omega)
    obtain ⟨k, hk⟩ := hA
    have hstep : canon (fadd acc c) = ofExact (A + scaled c) := by
      rw [← fadd_canon, hacc, fin_canon hc, fadd_fin hfA hc, hsA]
    have := Int.natAbs_add_le A (scaled c)
    rw [ih (fun w hw' => hw w (List.mem_cons_of_mem _ hw')) hstep ⟨k + j, by rw [hk, hj, Int.add_mul]⟩
      (by omega)]
    simp only [exactSum, exact, fin_canon hc, Int.add_assoc]

omit [Boxes.Ambient] in
/-- A sequential sum of integers is exact (`SEQUENTIAL`). -/
theorem floatSum_int {ws : List Value} (hw : ∀ v ∈ ws, IntVal v)
    (hb : scaledAbsSum ws ≤ 2 ^ 53 * unitK) : canon (floatSum ws) = ofExact (exactSum ws) := by
  have h0 : canon (ofInt 0) = ofExact 0 := by
    rw [ofInt_exact (by decide), show ofExact 0 = 0 from ofExactDiv_zero 1]; rfl
  unfold floatSum
  rw [foldl_fadd_int (fun _ _ => rfl) hw h0 ⟨0, by simp⟩ (by simpa using hb), Int.zero_add]

omit [Boxes.Ambient] in
/-- Every tree of additions of integers is exact (`ANY`, `PAIRWISE`). -/
theorem FloatSums.int_exact {vs : List Value} {c : Int} (h : FloatSums vs c)
    (hw : ∀ v ∈ vs, IntVal v) (hb : scaledAbsSum vs ≤ 2 ^ 53 * unitK) :
    canon c = ofExact (exactSum vs) := by
  induction h with
  | seq hp =>
    rw [floatSum_int (fun v hv => hw v (hp.mem_iff.mp hv)) (by rw [scaledAbsSum_perm hp]; exact hb),
      exactSum_perm hp]
  | @split vs xs ys a b hp _ _ iha ihb =>
    have hmem := fun v (hv : v ∈ xs ++ ys) => hw v (hp.mem_iff.mpr hv)
    have hbs := scaledAbsSum_perm hp
    rw [scaledAbsSum_append] at hbs
    have hx : ∀ v ∈ xs, IntVal v := fun v hv => hmem v (List.mem_append_left _ hv)
    have hy : ∀ v ∈ ys, IntVal v := fun v hv => hmem v (List.mem_append_right _ hv)
    have ha := iha hx (by omega)
    have hb' := ihb hy (by omega)
    obtain ⟨hkx, hex⟩ := exactSum_int hx
    obtain ⟨hky, hey⟩ := exactSum_int hy
    obtain ⟨hfa, hsa⟩ := ofExact_int_val hkx (by omega)
    obtain ⟨hfb, hsb⟩ := ofExact_int_val hky (by omega)
    rw [← fadd_canon, ha, hb', fadd_fin hfa hfb, hsa, hsb, exactSum_perm hp, exactSum_append]

omit [Boxes.Ambient] in
/-- Kahan's steps over integers, from a running sum `A` and no compensation,
stay exact: the sum adds each value, the compensation stays `0`. -/
theorem foldl_kahanStep_int {ws : List Value} (hw : ∀ v ∈ ws, IntVal v) {p : Int × Int} {A : Int}
    (hs : canon p.1 = ofExact A) (hc : canon p.2 = ofExact 0) (hA : ∃ k : Int, A = k * unitK)
    (hb : A.natAbs + scaledAbsSum ws ≤ 2 ^ 53 * unitK) :
    canon (ws.foldl kahanStep p).1 = ofExact (A + exactSum ws) ∧
      canon (ws.foldl kahanStep p).2 = ofExact 0 := by
  induction ws generalizing p A with
  | nil => simpa [exactSum] using ⟨hs, hc⟩
  | cons v ws ih =>
    obtain ⟨x, rfl, hx, j, hj⟩ := hw v List.mem_cons_self
    simp only [List.foldl_cons, scaledAbsSum] at hb ⊢
    have hjb : (scaled x).natAbs ≤ 2 ^ 53 * unitK := by omega
    obtain ⟨hfA, hsA⟩ := ofExact_int_val hA (by omega)
    obtain ⟨hfX, hsX⟩ := ofExact_int_val ⟨j, hj⟩ hjb
    obtain ⟨hf0, hs0⟩ := ofExact_int_val (A := 0) ⟨0, by simp⟩ (by simp)
    obtain ⟨k, hk⟩ := hA
    have hAx : ∃ k : Int, A + scaled x = k * unitK := ⟨k + j, by rw [hk, hj, Int.add_mul]⟩
    obtain ⟨hfT, hsT⟩ := ofExact_int_val hAx (by have := Int.natAbs_add_le A (scaled x); omega)
    -- `y = x − c`, `t = s + y`, `d = t − s` and `c' = d − y`, each exact.
    have hy : canon (fsub x p.2) = ofExact (scaled x) := by
      rw [← fsub_canon, fin_canon hx, hc, fsub_fin hx hf0, hs0, Int.sub_zero]
    have ht : canon (fadd p.1 (fsub x p.2)) = ofExact (A + scaled x) := by
      rw [← fadd_canon, hs, hy, fadd_fin hfA hfX, hsA, hsX]
    have hd : canon (fsub (fadd p.1 (fsub x p.2)) p.1) = ofExact (scaled x) := by
      rw [← fsub_canon, ht, hs, fsub_fin hfT hfA, hsT, hsA, show A + scaled x - A = scaled x by omega]
    have hc' : canon (fsub (fsub (fadd p.1 (fsub x p.2)) p.1) (fsub x p.2)) = ofExact 0 := by
      rw [← fsub_canon, hd, hy, fsub_fin hfX hfX, hsX, Int.sub_self]
    obtain ⟨r1, r2⟩ := ih (fun w hw' => hw w (List.mem_cons_of_mem _ hw'))
      (p := (fadd p.1 (fsub x p.2), fsub (fsub (fadd p.1 (fsub x p.2)) p.1) (fsub x p.2))) ht hc' hAx
      (by have := Int.natAbs_add_le A (scaled x); omega)
    have hstep : kahanStep p (.float x) = (fadd p.1 (fsub x p.2),
        fsub (fsub (fadd p.1 (fsub x p.2)) p.1) (fsub x p.2)) := rfl
    rw [hstep]
    refine ⟨?_, r2⟩
    rw [r1]; simp only [exactSum, exact, fin_canon hx, Int.add_assoc]

omit [Boxes.Ambient] in
/-- **Kahan's sum of integers is exact** (`COMPENSATED`): the compensation
stays `0` and each running sum is exact. -/
theorem KahanSums.int_exact {vs : List Value} {c : Int} (h : KahanSums vs c)
    (hw : ∀ v ∈ vs, IntVal v) (hb : scaledAbsSum vs ≤ 2 ^ 53 * unitK) :
    canon c = ofExact (exactSum vs) := by
  obtain ⟨-, ws, hp, rfl⟩ := h
  have h0 : canon 0 = ofExact 0 := by rw [show ofExact 0 = 0 from ofExactDiv_zero 1]; rfl
  have := (foldl_kahanStep_int (ws := ws) (p := (0, 0)) (fun v hv => hw v (hp.mem_iff.mp hv)) h0 h0
    ⟨0, by simp⟩ (by rw [scaledAbsSum_perm hp]; simpa using hb)).1
  rw [Int.zero_add, exactSum_perm hp] at this
  exact this

omit [Boxes.Ambient] in
/-- `k` copies of a double add up to `k` times it. -/
theorem exactSum_replicate (k : Nat) (x : Int) :
    exactSum (List.replicate k (.float x)) = k * exact (canon x) := by
  induction k with
  | zero => simp [exactSum]
  | succ k ih => rw [List.replicate_succ, exactSum, ih]; push_cast; rw [Int.add_mul, Int.one_mul, Int.add_comm]

omit [Boxes.Ambient] in
theorem scaledAbsSum_replicate (k : Nat) (x : Int) :
    scaledAbsSum (List.replicate k (.float x)) = k * (scaled x).natAbs := by
  induction k with
  | zero => simp [scaledAbsSum]
  | succ k ih => rw [List.replicate_succ, scaledAbsSum, ih, Nat.succ_mul, Nat.add_comm]

omit [Boxes.Ambient] in
/-- **Every tree of additions and constant runs of integers is exact**
(`SCALED_CONSTANT`): a run's product `k · x` is an integer within the bound. -/
theorem FloatSumsK.int_exact {vs : List Value} {c : Int} (h : FloatSumsK vs c)
    (hw : ∀ v ∈ vs, IntVal v) (hb : scaledAbsSum vs ≤ 2 ^ 53 * unitK) :
    canon c = ofExact (exactSum vs) := by
  induction h with
  | seq hp =>
    rw [floatSum_int (fun v hv => hw v (hp.mem_iff.mp hv)) (by rw [scaledAbsSum_perm hp]; exact hb),
      exactSum_perm hp]
  | @split vs xs ys a b hp _ _ iha ihb =>
    have hmem := fun v (hv : v ∈ xs ++ ys) => hw v (hp.mem_iff.mpr hv)
    have hbs := scaledAbsSum_perm hp
    rw [scaledAbsSum_append] at hbs
    have hx : ∀ v ∈ xs, IntVal v := fun v hv => hmem v (List.mem_append_left _ hv)
    have hy : ∀ v ∈ ys, IntVal v := fun v hv => hmem v (List.mem_append_right _ hv)
    have ha := iha hx (by omega)
    have hb' := ihb hy (by omega)
    obtain ⟨hkx, hex⟩ := exactSum_int hx
    obtain ⟨hky, hey⟩ := exactSum_int hy
    obtain ⟨hfa, hsa⟩ := ofExact_int_val hkx (by omega)
    obtain ⟨hfb, hsb⟩ := ofExact_int_val hky (by omega)
    rw [← fadd_canon, ha, hb', fadd_fin hfa hfb, hsa, hsb, exactSum_perm hp, exactSum_append]
  | const k x hk _ =>
    obtain ⟨x', he, hx, j, hj⟩ := hw (.float x) (List.mem_replicate.mpr ⟨by omega, rfl⟩)
    cases he
    rw [exactSum_replicate, fin_canon hx]
    have hfk : IsFin (ofInt k) := ofInt_bounds _
    rw [fmul_fin hfk hx]
    simp only [exact]
    by_cases hj0 : j = 0
    · subst hj0
      rw [hj, Int.zero_mul, Int.mul_zero, Int.mul_zero]
      exact ofExactDiv_zero _
    · have hU := unitK_pos
      have hbk := scaledAbsSum_replicate k x
      have hj1 : unitK ≤ (scaled x).natAbs := by
        rw [hj, Int.natAbs_mul, Int.natAbs_natCast]
        exact Nat.le_mul_of_pos_left _ (by omega)
      have hk53 : k ≤ 2 ^ 53 := by
        rw [hbk] at hb
        have := Nat.mul_le_mul_left k hj1
        exact Nat.le_of_mul_le_mul_right (Nat.le_trans this hb) hU
      rw [ofInt_exact (by simpa using hk53), FloatCode.scaled_exactCode,
        show (k : Int) * unitK * scaled x = unitK * (k * scaled x) by
          rw [Int.mul_comm (k : Int) unitK, Int.mul_assoc]]
      exact ofExactDiv_mul _ hU

omit [Boxes.Ambient] in
/-- **Every engine's `SUM` of small integers is exact**: whatever the
`sum_order` behaviour, a sum `SumOrder` allows is the exact sum, as the
reference's is. The shapes prove it; the shapeless behaviours state it
(D35, amended 2026-11-19). -/
theorem SumOrder.int_exact {b : Behaviour} {vs : List Value} {c : Int} (h : SumOrder b vs c)
    (hs : SmallInts vs) : canon c = canon (floatSumCR vs) := by
  by_cases hX : b = "EXACT"
  · simp only [SumOrder, hX, ↓reduceIte] at h
    rw [h]
  simp only [SumOrder, hX, ↓reduceIte] at h
  obtain ⟨-, h⟩ := h
  -- A sum of the values in some shape has the class of one of their canonical values.
  have shaped (h : FloatSums vs c) : canon c = canon (floatSumCR vs) := by
    obtain ⟨hw, hb⟩ := hs
    have hw' : ∀ v ∈ vs.map Value.canonV, IntVal v := hw
    obtain ⟨hk, hE⟩ := exactSum_int hw'
    obtain ⟨hfE, -⟩ := ofExact_int_val hk (Nat.le_trans hE hb)
    obtain ⟨c', h', e⟩ := h.canonV
    rw [← e, FloatSums.int_exact h' hw' hb, ← floatSumCR_canonV, floatSumCR, nonFinite_int hw',
      Option.getD_none, fin_canon hfE]
  split at h
  · exact shaped h
  · split at h
    · obtain ⟨ws, hp, rfl⟩ := h
      exact shaped (.seq hp)
    · exact h hs

omit [Boxes.Ambient] in
/-- **Every engine's `AVG` of small integers is the reference's**: the sum
is exact (`SumOrder.int_exact`), and dividing it once by the count rounds
the exact mean once, as the reference does. With `N` rows of values at most
`M`, `N · max M 1 ≤ 2⁵²` gives the conditions. -/
theorem AvgOrder.int_exact {b : Behaviour} {vs : List Value} {c : Int} (h : AvgOrder b vs c)
    (hs : SmallInts vs) (hn1 : 1 ≤ vs.length) (hn : vs.length ≤ 2 ^ 53) :
    canon c = canon (floatAvgCR vs) := by
  by_cases hX : b = "EXACT"
  · simp only [AvgOrder, hX, ↓reduceIte] at h; rw [h]
  simp only [AvgOrder, hX, ↓reduceIte] at h
  obtain ⟨s, hsum, rfl⟩ := h
  have hcs := SumOrder.int_exact hsum hs
  obtain ⟨hw, hb⟩ := hs
  have hw' : ∀ v ∈ vs.map Value.canonV, IntVal v := hw
  obtain ⟨hk, hEb⟩ := exactSum_int hw'
  have hnf := nonFinite_int hw'
  -- The exact sum and the non-finite cases read canonical codes already.
  rw [exactSum_canonV] at hk hEb
  rw [nonFinite_canonV] at hnf
  obtain ⟨hfE, hsE⟩ := ofExact_int_val hk (Nat.le_trans hEb hb)
  rw [floatSumCR, hnf, Option.getD_none, fin_canon hfE] at hcs
  have hb0 : ofInt vs.length = exactCode vs.length := ofInt_exact (by simpa using hn)
  have hfn : IsFin (ofInt vs.length) := ofInt_bounds _
  have hsn : scaled (ofInt vs.length) = vs.length * (unitK : Int) := by
    rw [hb0, FloatCode.scaled_exactCode]
  have hU := unitK_pos
  have hsn0 : scaled (ofInt vs.length) ≠ 0 := by
    rw [hsn]; exact Int.mul_ne_zero (by omega) (by omega)
  have hneg : ¬ scaled (ofInt vs.length) < 0 := by
    rw [hsn]; exact Int.not_lt.mpr (Int.mul_nonneg (by omega) (by omega))
  have hnat : (scaled (ofInt vs.length)).natAbs = unitK * vs.length := by
    rw [hsn, Int.natAbs_mul, Int.natAbs_natCast, Int.natAbs_natCast, Nat.mul_comm]
  have hfin : IsFin (ofExactDiv (exactSum vs) vs.length) := by
    apply ofExactDiv_fin (by omega)
    have h2 : 2 ^ 53 * unitK ≤ 2 ^ 2097 := by
      rw [show unitK = 2 ^ 1074 from rfl, ← Nat.pow_add]; exact Nat.pow_le_pow_right (by omega) (by omega)
    have h3 : 2 ^ 2097 ≤ vs.length * 2 ^ 2097 := Nat.le_mul_of_pos_left _ hn1
    omega
  rw [← fdiv_canon_left, hcs, fdiv_fin hfE hfn hsn0]
  simp only [hneg, ↓reduceIte]
  rw [hsE, hnat, Int.mul_comm (exactSum vs), ofExactDiv_mul_mul _ hU, floatAvgCR, hnf,
    Option.getD_none, fin_canon hfin]

/-! ## Sums of bounded doubles in every order (#1787 item 4, rulings 238 and 242)

Where every value of a group of at most `2³²` doubles has a finite canonical
code at most `M` in magnitude and `2 · (n · M + n · 2⁵²)` stays within the
largest double, no sum a `sum_order` behaviour allows overflows: its canonical
code is finite. With `4` in place of `2`, no mean overflows. This is L1 of
ruling 238 in ruling 242's form (K3′): the writer's check against `±∞` fires
on `±∞` and NaN, never on a zero's sign, so the canonical code is what it
reads. A `-0.0` among the values meets D35's canonical clause (`SumBound`). -/

omit [Boxes.Ambient] in
theorem scaledAbsSum_le_mul {cs : List Int} {M : Nat} (hM : ∀ c ∈ cs, (scaled c).natAbs ≤ M) :
    scaledAbsSum (cs.map .float) ≤ cs.length * M := by
  induction cs with
  | nil => simp [scaledAbsSum]
  | cons c cs ih =>
    simp only [List.map_cons, scaledAbsSum, List.length_cons, Nat.succ_mul]
    have := hM c List.mem_cons_self
    have := ih fun x hx => hM x (List.mem_cons_of_mem _ hx)
    omega

omit [Boxes.Ambient] in
/-- A group of doubles whose canonical codes are finite and at most `M` in
magnitude, as its list of canonical codes. -/
theorem canonV_codes {vs : List Value} {M : Nat}
    (hv : ∀ v ∈ vs, ∃ x, v = .float x ∧ IsFin (canon x) ∧ (scaled (canon x)).natAbs ≤ M) :
    ∃ cs : List Int, vs.map Value.canonV = cs.map .float ∧ cs.length = vs.length ∧
      ∀ c ∈ cs, IsFin c ∧ (scaled c).natAbs ≤ M := by
  induction vs with
  | nil => exact ⟨[], rfl, rfl, by simp⟩
  | cons v vs ih =>
    obtain ⟨x, rfl, hx, hm⟩ := hv _ List.mem_cons_self
    obtain ⟨cs, he, hl, hc⟩ := ih fun w hw => hv w (List.mem_cons_of_mem _ hw)
    refine ⟨canon x :: cs, by simp [Value.canonV, he], by simp [hl], ?_⟩
    intro c hc'
    rcases List.mem_cons.1 hc' with rfl | h
    · exact ⟨hx, hm⟩
    · exact hc c h

omit [Boxes.Ambient] in
/-- **A sum of bounded doubles is finite in every order** (rulings 238 and 242,
L1, K3′). -/
theorem SumOrder.canon_fin_of_bound {b : Behaviour} {vs : List Value} {c : Int} {M : Nat}
    (h : SumOrder b vs c)
    (hv : ∀ v ∈ vs, ∃ x, v = .float x ∧ IsFin (canon x) ∧ (scaled (canon x)).natAbs ≤ M)
    (hn : vs.length ≤ 2 ^ 32) (hov : 2 * (vs.length * M + vs.length * 2 ^ 52) ≤ maxMag) :
    IsFin (canon c) := by
  obtain ⟨cs, he, hl, hc⟩ := canonV_codes hv
  have hf : ∀ c ∈ cs, IsFin c := fun c h => (hc c h).1
  have hA := scaledAbsSum_le_mul fun c h => (hc c h).2
  rw [← hl] at hn hov
  have hov' : 2 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) ≤ maxMag := by omega
  by_cases hb : b = "EXACT"
  · simp only [SumOrder, hb, ↓reduceIte] at h
    have hr : SumOrder "EXACT" (cs.map .float) (floatSumCR (cs.map .float)) := by simp [SumOrder]
    have hfin := (SumOrder.near hr hf hn hov').1
    rw [h, ← floatSumCR_canonV, he, fin_canon hfin]
    exact hfin
  · simp only [SumOrder, hb, ↓reduceIte] at h
    have h2 := h.1.2
    rw [he] at h2
    exact (SumBoundRaw.near h2 hf hn hov').1

omit [Boxes.Ambient] in
/-- **A mean of bounded doubles is finite in every order** (rulings 238 and
242, L1, K3′ and K8): `AvgOrder.near`'s factor `4`. Outside `EXACT` the mean
is a sum `SumOrder` allows divided by the count, and its canonical code is
that of the canonical sum divided (`fdiv_canon_left`). -/
theorem AvgOrder.canon_fin_of_bound {b : Behaviour} {vs : List Value} {c : Int} {M : Nat}
    (h : AvgOrder b vs c)
    (hv : ∀ v ∈ vs, ∃ x, v = .float x ∧ IsFin (canon x) ∧ (scaled (canon x)).natAbs ≤ M)
    (hn1 : 1 ≤ vs.length) (hn : vs.length ≤ 2 ^ 32)
    (hov : 4 * (vs.length * M + vs.length * 2 ^ 52) ≤ maxMag) : IsFin (canon c) := by
  obtain ⟨cs, he, hl, hc⟩ := canonV_codes hv
  have hf : ∀ c ∈ cs, IsFin c := fun c h => (hc c h).1
  have hA := scaledAbsSum_le_mul fun c h => (hc c h).2
  by_cases hb : b = "EXACT"
  · simp only [AvgOrder, hb, ↓reduceIte] at h
    rw [← hl] at hn1 hn hov
    have hr : AvgOrder "EXACT" (cs.map .float) (floatAvgCR (cs.map .float)) := by simp [AvgOrder]
    have := (AvgOrder.near hr hf hn1 hn (by omega)).1
    rw [h, ← floatAvgCR_canonV, he]
    exact this
  · simp only [AvgOrder, hb, ↓reduceIte] at h
    obtain ⟨s, hs, rfl⟩ := h
    simp only [SumOrder, hb, ↓reduceIte] at hs
    have h2 := hs.1.2
    rw [he] at h2
    rw [← hl] at hn1 hn hov
    obtain ⟨fs, es⟩ := SumBoundRaw.near h2 hf hn (by omega)
    have hS := natAbs_exactSum_le hf
    have hmax := maxMag_le_2098
    have hnT : cs.length * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) ≤
        2 ^ 32 * (scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52) := Nat.mul_le_mul_right _ hn
    generalize hT : scaledAbsSum (cs.map .float) + cs.length * 2 ^ 52 = T at es hnT
    generalize cs.length * T = W at es hnT
    have hsz : (scaled (canon s)).natAbs ≤ 2 ^ 2097 := by
      have h1 := natAbs_tri (scaled (canon s)) (exactSum (cs.map .float)) 0
      simp only [Int.sub_zero] at h1
      have : (scaled (canon s) - exactSum (cs.map .float)).natAbs ≤ T := by
        have : (scaled (canon s) - exactSum (cs.map .float)).natAbs * 2 ^ 53 ≤ T * 2 ^ 53 := by
          clear h1 hS hf hs fs; omega
        exact Nat.le_of_mul_le_mul_right this (Nat.two_pow_pos _)
      clear es hnT hf hs fs; omega
    rw [← hl, ← fdiv_canon_left]
    exact (div_n fs hn1 (by omega) hsz).1

omit [Boxes.Ambient] in
/-- A non-NULL value of an abstract value holding doubles only is a double
whose canonical code the bound holds. -/
theorem AVal.float_of_kindOnly {a : AVal} {v : Value} (hk : a.kindOnly .float = true)
    (hm : a.Mem v) (hn : v ≠ .null) : ∃ x, v = .float x ∧ a.MemNum .float x := by
  simp only [AVal.kindOnly, AVal.intsOnly, AVal.nested, Bool.and_eq_true, Bool.not_eq_true',
    Bool.or_eq_false_iff, beq_iff_eq] at hk
  obtain ⟨⟨⟨⟨htt, hff⟩, hstr⟩, hl, hs⟩, hnk⟩ := hk
  cases v with
  | float x => exact ⟨x, rfl, hm⟩
  | null => exact absurd rfl hn
  | bool b => cases b <;> simp_all [AVal.Mem, AVal.MemR]
  | str _ => simp_all [AVal.Mem, AVal.MemR]
  | list _ => simp_all [AVal.Mem, AVal.MemR]
  | struct _ => simp_all [AVal.Mem, AVal.MemR]
  | _ => obtain ⟨_, _, _, h⟩ := hm; simp [hnk] at h

/-- `Measure.finiteAnyOrder`'s bound, read as the hypotheses of
`SumOrder.canon_fin_of_bound` and `AvgOrder.canon_fin_of_bound`. -/
theorem finiteSumBound_inputs {m : Measure} {abs : Expr → AVal} {grp : Relation}
    {lo hi : Int} {k c : Nat} (hsound : ∀ y ∈ grp, (abs m.arg).Mem (m.arg.eval y))
    (hk : (abs m.arg).kindOnly .float = true) (hint : (abs m.arg).int = some ⟨some lo, some hi⟩)
    (hb : finiteSumBound c lo hi k = true) (hlen : grp.length ≤ k) :
    ∃ M : Nat, (∀ v ∈ m.inputs grp, ∃ x, v = .float x ∧ IsFin (canon x) ∧
        (scaled (canon x)).natAbs ≤ M) ∧ (m.inputs grp).length ≤ 2 ^ 32 ∧
      c * ((m.inputs grp).length * M + (m.inputs grp).length * 2 ^ 52) ≤ maxMag := by
  simp only [finiteSumBound, Bool.and_eq_true, decide_eq_true_eq] at hb
  obtain ⟨⟨⟨hlo, hhi⟩, h32⟩, hov⟩ := hb
  have hl := Nat.le_trans (Measure.inputs_length_le m grp) hlen
  refine ⟨max (scaled lo).natAbs (scaled hi).natAbs, fun v hv => ?_, by omega,
    Nat.le_trans (Nat.mul_le_mul_left c (Nat.add_le_add (Nat.mul_le_mul_right _ hl)
      (Nat.mul_le_mul_right _ hl))) hov⟩
  obtain ⟨hnn, y, hy, rfl⟩ := Measure.mem_inputs hv
  obtain ⟨x, hx, b, hb', hmem, -⟩ := AVal.float_of_kindOnly hk (hsound y hy) hnn
  rw [hint] at hb'
  cases hb'
  rw [NumKind.norm_float] at hmem
  have h1 := hmem.1 lo rfl
  have h2 := hmem.2 hi rfl
  have s1 := scaled_mono h1
  have s2 := scaled_mono h2
  exact ⟨x, hx, ⟨by omega, by omega⟩, by omega⟩

/-- **A marked double `SUM` or `AVG` is finite in every order** (#1787 item 4,
rulings 238 and 242, K3′): where `Measure.finiteAnyOrder` holds of a group
whose argument values its abstract value holds, every sum and mean a
`sum_order` behaviour allows of its inputs has a finite canonical code. The
writer's check against `±∞` fires on nothing else, so a marked measure is
written without it. -/
theorem Measure.finiteAnyOrder_sound {m : Measure} {abs : Expr → AVal} {n : Option Nat}
    {grp : Relation} (hsound : ∀ y ∈ grp, (abs m.arg).Mem (m.arg.eval y))
    (hlen : ∀ k, n = some k → grp.length ≤ k) (h : m.finiteAnyOrder abs n = true) :
    (m.fn = .fsum → ∀ b c, SumOrder b (m.inputs grp) c → IsFin (canon c)) ∧
      (m.fn = .avg → m.inputs grp ≠ [] → ∀ b c, AvgOrder b (m.inputs grp) c → IsFin (canon c)) := by
  unfold Measure.finiteAnyOrder at h
  split at h
  next x0 lo hi k hfn hint =>
    simp only [Bool.and_eq_true] at h
    obtain ⟨M, hv, h32, hov⟩ := finiteSumBound_inputs hsound h.1 hint h.2 (hlen k rfl)
    refine ⟨fun _ b c hs => SumOrder.canon_fin_of_bound hs hv h32 hov, fun ha => ?_⟩
    rw [hfn] at ha; cases ha
  next x0 lo hi k hfn hint =>
    simp only [Bool.and_eq_true] at h
    obtain ⟨M, hv, h32, hov⟩ := finiteSumBound_inputs hsound h.1 hint h.2 (hlen k rfl)
    refine ⟨fun hs => ?_, fun _ hne b c hs => AvgOrder.canon_fin_of_bound hs hv
      (Nat.one_le_iff_ne_zero.2 fun h0 => hne (List.length_eq_zero_iff.1 h0)) h32 hov⟩
    rw [hfn] at hs; cases hs
  · cases h

omit [Boxes.Ambient] in
theorem okMeasures_some {ms : List Measure} {ok : Measure → Bool} {i : Nat} (h : i ∈ okMeasures ms ok)
    {m : Measure} (hm : ms[i]? = some m) : ok m = true := by
  simp only [okMeasures, List.mem_filter, hm] at h
  exact h.2

/-- **A measure `Rel.marks` marks is finite in every order** (#1787 item 4,
rulings 238 and 242, K3′): on every catalog that meets the preconditions,
for each group of an aggregate's rows, every sum and mean a `sum_order`
behaviour allows of a marked measure's inputs has a finite canonical code,
DuckDB's (`ANY`, `SCALED_CONSTANT`) among them. The writer's check against
`±∞` of that measure fires on nothing else, so a run writes it without. -/
theorem Rel.marks_measure_finite {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact} (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {caps : String → Option Nat} (hcap : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    {u : Bool} {r : Rel} {gs : List Expr} {ms : List Measure} (hwf : r.WF cat)
    (hsm : r.Small cat) (hs : r.looseSub = true) {i : Nat} {m : Measure}
    (hi : i + 1 ∈ ((Rel.aggregate r gs ms).marks cat A F T caps u).slots) (hm : ms[i]? = some m)
    {grp : Relation} (hg : grp ∈ aggGroups gs (r.eval cat)) :
    (m.fn = .fsum → ∀ b c, SumOrder b (m.inputs grp) c → IsFin (canon c)) ∧
      (m.fn = .avg → m.inputs grp ≠ [] → ∀ b c, AvgOrder b (m.inputs grp) c → IsFin (canon c)) := by
  simp only [Rel.marks, Marks.slots, List.mem_append, List.mem_map] at hi
  have hok : i ∈ okMeasures ms fun m => m.finiteAnyOrder
      (·.absD ((if u then r.loose cat else r).aeval cat A F T true)
        ((if u then r.loose cat else r).facts cat F T)) (r.capReads caps).maxRows := by
    rcases hi with h | ⟨j, hj, e⟩
    · split at h <;> simp at h
    · rw [Nat.add_right_cancel e] at hj; exact hj
  refine Measure.finiteAnyOrder_sound (fun y hy => ?_) (fun k hk => ?_) (okMeasures_some hok hm)
  · have hrow := Rel.mem_loose_if hs u (mem_of_mem_aggGroups hg hy)
    exact Expr.absD_sound
      (Rel.aeval_sound hcat hA hF hT (sz := true) (Rel.loose_if_wf hwf) (fun _ => Rel.loose_if_small hsm) y hrow)
      (Rel.facts_sound hcat hF hT (Rel.loose_if_wf hwf) y hrow) (KsHold.nil y) m.arg
  · have := Rel.maxRows_sound_all hk ((r.capReads caps).eval_orderAllowed cat)
    rw [Rel.capReads_eval hcap] at this
    exact Nat.le_trans (length_le_of_mem_aggGroups hg) this

end Substrait
