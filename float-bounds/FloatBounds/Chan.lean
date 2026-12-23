module

public import FloatBounds.MergeRel
public import FloatBounds.CoreKappa
public import FloatBounds.Kahan

/-!
# DuckDB's statistical aggregates meet `StatProps` (#444)

DuckDB computes `VAR_*`, `STDDEV_*` with Welford's update in each thread and
Chan's merge of the threads' states (duckdb-var-stddev), modelled as
`StdModel.vEval` of a `VPlan`, or any state of `VComputes`. `chanVar_rel` bounds its co-moment. What
`StatProps` (`core/Sverify/Core/StatProps.lean`) also asks is that the variance
is `≥ 0`, which Welford's update keeps only because rounding is monotone:
the new mean lies between the old one and the value, so `(x − m)` and
`(x − m')` have one sign. The standard model does not say rounding is
monotone; IEEE 754's rounding to nearest is (`StdModel.Mono`).

* `StdModel.VComputes.nonneg`: with `Mono` and `Grid`, the co-moment of every
  plan is `≥ 0`;
* `StdModel.core_var_chan`: `fl(M₂ / d)` is `≥ 0` and within `varTol` of
  `S / d`, the property `varOf_props` states of the reference's two-pass
  (`core_var_k`).
-/

@[expose] public section

set_option exponentiation.threshold 2100

namespace FloatBounds

theorem eta_pos : 0 < eta := by unfold eta; positivity

theorem u_tiny_eq : u * tiny = eta / 2 := by
  rw [u_val]; unfold tiny eta; norm_num

/-- A multiple of `2⁻¹⁰⁷⁴` below another plus `2⁻¹⁰⁷⁴` is at most it. -/
theorem OnGrid.le_of_lt_add {a b : ℝ} (ha : OnGrid a) (hb : OnGrid b) (h : a < b + eta) :
    a ≤ b := by
  obtain ⟨m, rfl⟩ := ha
  obtain ⟨n, rfl⟩ := hb
  have he := eta_pos
  have h1 : ((m : ℝ) - n - 1) * eta < 0 := by nlinarith
  have h2 : (m : ℝ) - n - 1 < 0 := by
    by_contra hc; push Not at hc; nlinarith
  have h3 : m ≤ n := by
    have : (m : ℝ) < n + 1 := by linarith
    have : m < n + 1 := by exact_mod_cast this
    omega
  exact mul_le_mul_of_nonneg_right (by exact_mod_cast h3) he.le

variable (M : StdModel)

/-- **Welford's new mean lies between the old one and the value**, for a
count `k ≥ 1`: the step `fl(fl(x − m) / (k + 1))` is at most `x − m` in
magnitude, by the grid. -/
theorem StdModel.welford_between (hg : M.Grid) (hmo : M.Mono) {m x : ℝ} {k : ℕ} (hk : 1 ≤ k)
    (hmg : OnGrid m) (hxg : OnGrid x) (hmf : M.fl m = m) (hxf : M.fl x = x)
    (hbig : |x - m| ≤ 2 ^ 1000) :
    (m ≤ x → m ≤ M.fl (m + M.fl (M.fl (x - m) / ((k : ℝ) + 1))) ∧
        M.fl (m + M.fl (M.fl (x - m) / ((k : ℝ) + 1))) ≤ x) ∧
      (x ≤ m → x ≤ M.fl (m + M.fl (M.fl (x - m) / ((k : ℝ) + 1))) ∧
        M.fl (m + M.fl (M.fl (x - m) / ((k : ℝ) + 1))) ≤ m) := by
  obtain ⟨hu, hu', ht, -, -⟩ := fpFacts
  have hu1 : u ≤ 1 / 2 ^ 53 := hu'
  have hmax : (2 : ℝ) ^ 1000 ≤ maxFinite := two_pow_le_maxFinite
  have hk0 : (1 : ℝ) ≤ k := by exact_mod_cast hk
  have hk1 : (2 : ℝ) ≤ (k : ℝ) + 1 := by linarith
  have hgxm : OnGrid (x - m) := by rw [sub_eq_add_neg]; exact hxg.add hmg.neg
  have hd := hg.rel (x - m) hgxm (le_trans hbig hmax)
  set d := M.fl (x - m) with hd_def
  set t := d / ((k : ℝ) + 1) with ht_def
  have hdabs : |d| ≤ (1 + u) * |x - m| := by
    have := abs_sub_abs_le_abs_sub d (x - m); nlinarith [abs_nonneg (x - m)]
  have htabs : |t| ≤ |d| / 2 := by
    rw [ht_def, abs_div, abs_of_pos (by linarith : (0 : ℝ) < (k : ℝ) + 1)]
    exact div_le_div_of_nonneg_left (abs_nonneg _) (by norm_num) hk1
  have htM : |t| ≤ maxFinite := by nlinarith [abs_nonneg (x - m)]
  have hq := M.err t htM
  set q := M.fl t with hq_def
  have hqg : OnGrid q := hg.on_grid t
  have hqabs : |q| ≤ |t| * (1 + u) + u * tiny := by
    have := abs_sub_abs_le_abs_sub q t; nlinarith [abs_nonneg t]
  -- `|q| < |x − m| + η`, so `|q| ≤ |x − m|` on the grid
  have hlt : |q| < |x - m| + eta := by
    rw [u_tiny_eq] at hqabs
    have he := eta_pos
    have : |t| * (1 + u) ≤ |x - m| := by
      have h1 : |t| ≤ (1 + u) * |x - m| / 2 := by linarith
      have h2 : (1 + u) * (1 + u) ≤ 2 := by nlinarith
      nlinarith [abs_nonneg (x - m), abs_nonneg t]
    linarith
  constructor
  · intro hmx
    have hxm0 : 0 ≤ x - m := by linarith
    have hd0 : 0 ≤ d := M.nonneg _ hxm0
    have ht0 : 0 ≤ t := div_nonneg hd0 (by linarith)
    have hq0 : 0 ≤ q := M.nonneg _ ht0
    rw [abs_of_nonneg hq0, abs_of_nonneg hxm0] at hlt
    have hqle : q ≤ x - m := OnGrid.le_of_lt_add hqg hgxm hlt
    constructor
    · have := hmo.mono m (m + q) (by linarith); rwa [hmf] at this
    · have := hmo.mono (m + q) x (by linarith); rwa [hxf] at this
  · intro hxm
    have hxm0 : x - m ≤ 0 := by linarith
    have hd0 : d ≤ 0 := M.nonpos _ hxm0
    have ht0 : t ≤ 0 := div_nonpos_of_nonpos_of_nonneg hd0 (by linarith)
    have hq0 : q ≤ 0 := M.nonpos _ ht0
    rw [abs_of_nonpos hq0, abs_of_nonpos hxm0] at hlt
    have hqle : -q ≤ -(x - m) := OnGrid.le_of_lt_add hqg.neg hgxm.neg hlt
    constructor
    · have := hmo.mono x (m + q) (by linarith); rwa [hxf] at this
    · have := hmo.mono (m + q) m (by linarith); rwa [hmf] at this

/-- The invariant of Welford's states: the count, a mean that is a double
between the values' bounds, a co-moment `≥ 0`. -/
def WNon (M : StdModel) (B : ℝ) (n : ℕ) (s : ℕ × ℝ × ℝ) : Prop :=
  s.1 = n ∧ 0 ≤ s.2.2 ∧ OnGrid s.2.1 ∧ M.fl s.2.1 = s.2.1 ∧ |s.2.1| ≤ B ∧ (n = 0 → s.2.1 = 0)

/-- One step keeps the invariant. -/
theorem StdModel.wStep_non {f : ℝ → ℝ} (hf : M.TermRound f) (hg : M.Grid) (hmo : M.Mono) {B : ℝ} (hB : B ≤ 2 ^ 998) {n : ℕ}
    {s : ℕ × ℝ × ℝ} (hs : WNon M B n s) {x : ℝ} (hxg : OnGrid x) (hxf : M.fl x = x)
    (hxB : |x| ≤ B) : WNon M B (n + 1) (M.wStepBy f s x) := by
  obtain ⟨hn, h2, hmg, hmf, hmB, h0⟩ := hs
  obtain ⟨s1, m, S⟩ := s
  simp only at hn h2 hmg hmf hmB h0
  subst hn
  rcases Nat.eq_zero_or_pos s1 with rfl | hk
  · -- the first value: the mean is the value, the co-moment `0`
    have hm0 := h0 rfl
    subst hm0
    have e : M.wStepBy f (0, 0, S) x = (1, x, M.fl S) := by
      simp [StdModel.wStepBy, hxf, M.zero, hf.zero]
    rw [e]
    exact ⟨rfl, M.nonneg _ h2, hxg, hxf, hxB, fun h => absurd h (by omega)⟩
  · have hbig : |x - m| ≤ 2 ^ 1000 := by
      have := abs_sub_le_add x m
      have : (2 : ℝ) * 2 ^ 998 ≤ 2 ^ 1000 := by norm_num
      linarith
    obtain ⟨hup, hdown⟩ := M.welford_between hg hmo hk hmg hxg hmf hxf hbig
    set m' := M.fl (m + M.fl (M.fl (x - m) / ((s1 : ℝ) + 1)))
    have hm'g : OnGrid m' := hg.on_grid _
    have hm'f : M.fl m' = m' := M.idem _
    -- the two differences have one sign, so their product is `≥ 0`
    have hprod : 0 ≤ f (M.fl (x - m) * M.fl (x - m')) := by
      rcases le_total m x with hmx | hxm
      · obtain ⟨-, h2'⟩ := hup hmx
        exact hf.nonneg (mul_nonneg (M.nonneg _ (by linarith)) (M.nonneg _ (by linarith)))
      · obtain ⟨h1', -⟩ := hdown hxm
        exact hf.nonneg (mul_nonneg_of_nonpos_of_nonpos (M.nonpos _ (by linarith))
          (M.nonpos _ (by linarith)))
    have hm'B : |m'| ≤ B := by
      rcases le_total m x with hmx | hxm
      · obtain ⟨a, b⟩ := hup hmx
        rw [abs_le] at hmB hxB ⊢; constructor <;> linarith
      · obtain ⟨a, b⟩ := hdown hxm
        rw [abs_le] at hmB hxB ⊢; constructor <;> linarith
    refine ⟨rfl, M.nonneg _ (by linarith), hm'g, hm'f, hm'B, fun h => absurd h (by omega)⟩

variable {M} in
/-- **Every plan's co-moment is `≥ 0`.** -/
theorem StdModel.VComputes.nonneg (hg : M.Grid) (hmo : M.Mono) {B : ℝ} (hB0 : 0 ≤ B)
    (hB : B ≤ 2 ^ 998) {p : VPlan} {s : ℕ × ℝ × ℝ} (h : M.VComputes p s) :
    (∀ x ∈ p.vals, OnGrid x ∧ M.fl x = x ∧ |x| ≤ B) → 0 ≤ s.2.2 := by
  have leaf : ∀ {p : VPlan} {s : ℕ × ℝ × ℝ}, M.VComputes p s → ∀ xs, p = .leaf xs →
      (∀ x ∈ xs, OnGrid x ∧ M.fl x = x ∧ |x| ≤ B) → WNon M B xs.length s := by
    intro p s h
    induction h with
    | nil =>
      intro xs he _; cases he
      exact ⟨rfl, le_rfl, ⟨0, by simp⟩, M.zero, by simpa using hB0, fun _ => rfl⟩
    | @snoc ys s y f hf _ ih =>
      intro xs he hx; cases he
      obtain ⟨hyg, hyf, hyB⟩ := hx y (by simp)
      simpa using M.wStep_non hf hg hmo hB (ih ys rfl fun x h => hx x (by simp [h])) hyg hyf hyB
    | merge _ _ _ _ => intro xs he; cases he
  induction h with
  | nil => intro _; exact le_rfl
  | snoc hf hs _ => exact fun hx => (leaf (.snoc hf hs) _ rfl hx).2.1
  | merge _ _ iht ihs =>
    intro hx
    have ht := iht fun x h => hx x (by simp [VPlan.vals, h])
    have hs := ihs fun x h => hx x (by simp [VPlan.vals, h])
    simp only [StdModel.dMerge]
    split
    · exact hs
    split
    · exact ht
    dsimp only
    apply M.nonneg
    refine add_nonneg (M.nonneg _ (by linarith)) (M.nonneg _ (div_nonneg ?_ (by positivity)))
    refine M.nonneg _ (mul_nonneg (M.nonneg _ (mul_nonneg (M.nonneg _ ?_) (by positivity)))
      (by positivity))
    exact mul_self_nonneg _

/-- `C` is a variance's co-moment of `xs` to first order in the spread: what every engine's
algorithm meets (`chanVar_rel`, `plVar_rel`, `sparkVar_rel`) and `VAR_*`'s tolerance takes. -/
def VarNear (xs : List ℝ) (C : ℝ) : Prop :=
  |C - comoment (dupL xs)|
      ≤ 149 * xs.length * u * √((xs.map fun x => (|x| + tiny) ^ 2).sum * comoment (dupL xs))
        + 3962 * xs.length ^ 2 * u ^ 2 * (xs.map fun x => (|x| + tiny) ^ 2).sum
        + 796 * xs.length ^ 2 * u * tiny

/-- `c` is a co-moment of the pairs `ps` to first order in the spread, with the leading constant
`k` (`chanCov_rel`, `plCov_rel`, `sparkCov_rel`). -/
def CovNear (k : ℝ) (ps : List (ℝ × ℝ)) (c : ℝ) : Prop :=
  |c - comoment ps|
      ≤ k * ps.length * u
          * (√((ps.map fun p => (|p.1| + tiny) ^ 2).sum * comoment (dupL (ps.map Prod.snd)))
            + √((ps.map fun p => (|p.2| + tiny) ^ 2).sum * comoment (dupL (ps.map Prod.fst))))
        + 11 * ps.length * u
          * √(comoment (dupL (ps.map Prod.fst)) * comoment (dupL (ps.map Prod.snd)))
        + 3961 * ps.length ^ 2 * u ^ 2
          * √((ps.map fun p => (|p.1| + tiny) ^ 2).sum * (ps.map fun p => (|p.2| + tiny) ^ 2).sum)
        + 795 * ps.length ^ 2 * u * tiny

/-- The underflow of `n` roundings, and of the merges' products by two counts, `G`. -/
theorem underflow_le (n : ℕ) {G : ℝ} (hG : G ≤ 2 * n ^ 2 * u * tiny) :
    793 * n * u * tiny + G ≤ 795 * n ^ 2 * u * tiny := by
  have h : (n : ℝ) ≤ n ^ 2 := by exact_mod_cast Nat.le_self_pow (by norm_num) n
  have := mul_le_mul_of_nonneg_right h (mul_nonneg u_pos.le tiny_pos.le)
  linarith

theorem VarNear.of {xs : List ℝ} {C G : ℝ} (hG : G ≤ 2 * xs.length ^ 2 * u * tiny)
    (h : |C - comoment (dupL xs)|
      ≤ 148 * xs.length * u * √((xs.map fun x => (|x| + tiny) ^ 2).sum * comoment (dupL xs))
        + 3961 * xs.length ^ 2 * u ^ 2 * (xs.map fun x => (|x| + tiny) ^ 2).sum
        + 793 * xs.length * u * tiny + G) : VarNear xs C := by
  have h1 := underflow_le xs.length hG
  have hu := u_pos
  have ht := tiny_pos
  have hQ : 0 ≤ (xs.map fun x => (|x| + tiny) ^ 2).sum :=
    List.sum_nonneg (fun y hy => by obtain ⟨x, -, rfl⟩ := List.mem_map.mp hy; positivity)
  have p1 : 0 ≤ xs.length * u * √((xs.map fun x => (|x| + tiny) ^ 2).sum * comoment (dupL xs)) := by
    positivity
  have p2 : 0 ≤ (xs.length : ℝ) ^ 2 * u ^ 2 * (xs.map fun x => (|x| + tiny) ^ 2).sum := by
    positivity
  have p3 : 0 ≤ (xs.length : ℝ) ^ 2 * u * tiny := by positivity
  unfold VarNear; linarith

theorem CovNear.of {k : ℝ} {ps : List (ℝ × ℝ)} {c G : ℝ} (hG : G ≤ 2 * ps.length ^ 2 * u * tiny)
    (h : |c - comoment ps|
      ≤ k * ps.length * u
          * (√((ps.map fun p => (|p.1| + tiny) ^ 2).sum * comoment (dupL (ps.map Prod.snd)))
            + √((ps.map fun p => (|p.2| + tiny) ^ 2).sum * comoment (dupL (ps.map Prod.fst))))
        + 11 * ps.length * u
          * √(comoment (dupL (ps.map Prod.fst)) * comoment (dupL (ps.map Prod.snd)))
        + 3961 * ps.length ^ 2 * u ^ 2
          * √((ps.map fun p => (|p.1| + tiny) ^ 2).sum * (ps.map fun p => (|p.2| + tiny) ^ 2).sum)
        + 793 * ps.length * u * tiny + G) : CovNear k ps c := by
  have := underflow_le ps.length hG
  unfold CovNear; linarith

set_option maxHeartbeats 1000000 in
/-- **A co-moment within the tree invariant's bound, as a `VAR_*`**: `fl(Ĉ / d)`
is within `varTol` of `S / d`, for every `r ≥ √(Q' S)`, when `Ĉ` is within
`TInv.rel`'s bound of `S`. -/
theorem StdModel.var_of_rel {xs : List ℝ} (hne : xs ≠ []) (hN : xs.length ≤ 2 ^ 32)
    (hB : ∀ x ∈ xs, |x| ≤ 2 ^ 398) {C : ℝ}
    (hC : VarNear xs C)
    {d : ℕ} (hd1 : 1 ≤ d) (hdn : d ≤ xs.length)
    {r : ℝ} (hr : √((xs.map fun x => (|x| + tiny) ^ 2).sum) * √(comoment (dupL xs)) ≤ r) :
    |M.fl (C / d) - comoment (dupL xs) / d|
      ≤ varTol xs.length d r (xs.map fun x => (|x| + tiny) ^ 2).sum := by
  obtain ⟨hu, hu', ht, -, -⟩ := fpFacts
  have hu1 : u ≤ 1 / 2 ^ 53 := hu'
  set n : ℕ := xs.length with hn_def
  set Q := (xs.map fun x => (|x| + tiny) ^ 2).sum with hQ_def
  set S := comoment (dupL xs) with hS_def
  obtain ⟨hS0, hSQ, hQbig⟩ := SQ_facts (qs := xs) (fun x => x) hN hB
  have hdup : (xs.map fun x => (x, x)) = dupL xs := rfl
  rw [hdup] at hS0 hSQ
  have hQ0 : 0 ≤ Q := le_trans hS0 hSQ
  have hn1 : (1 : ℝ) ≤ n := by exact_mod_cast List.length_pos_iff.mpr hne
  have hd' : (1 : ℝ) ≤ d := by exact_mod_cast hd1
  have hdn' : (d : ℝ) ≤ n := by exact_mod_cast hdn
  have hnN : (n : ℝ) ≤ 2 ^ 32 := by exact_mod_cast hN
  -- the co-moment's error
  have hE := hC
  unfold VarNear at hE
  rw [Real.sqrt_mul hQ0] at hE
  set R := √Q * √S with hR_def
  have hR0 : 0 ≤ R := by positivity
  have hRr : R ≤ r := hr
  have hsS : √S ≤ √Q := Real.sqrt_le_sqrt hSQ
  have hSR : S ≤ R := by
    have : √S * √S = S := Real.mul_self_sqrt hS0
    have := mul_le_mul_of_nonneg_right hsS (Real.sqrt_nonneg S)
    linarith
  have hRQ : R ≤ Q := by
    have : √Q * √Q = Q := Real.mul_self_sqrt hQ0
    have := mul_le_mul_of_nonneg_left hsS (Real.sqrt_nonneg Q)
    linarith
  set E := 149 * n * u * R + 3962 * n ^ 2 * u ^ 2 * Q + 796 * n ^ 2 * u * tiny with hE_def
  have hE0 : 0 ≤ E := by positivity
  -- far from overflow
  have hbig : R + E + n * tiny ≤ 2 ^ 999 := by
    have hnu : (n : ℝ) * u ≤ 1 / 2 ^ 21 := by
      calc (n : ℝ) * u ≤ 2 ^ 32 * (1 / 2 ^ 53) := mul_le_mul hnN hu1 hu.le (by norm_num)
        _ = 1 / 2 ^ 21 := by norm_num
    have htiny : tiny ≤ 1 := by unfold tiny; exact pow_le_one₀ (by norm_num) (by norm_num)
    have h1 : 149 * n * u * R ≤ R := by nlinarith
    have hnu0 : 0 ≤ (n : ℝ) * u := by positivity
    have h2 : 3962 * n ^ 2 * u ^ 2 * Q ≤ Q := by
      have hsq : ((n : ℝ) * u) * ((n : ℝ) * u) ≤ (1 / 2 ^ 21) * (1 / 2 ^ 21) :=
        mul_le_mul hnu hnu hnu0 (by norm_num)
      have := mul_le_mul_of_nonneg_right hsq hQ0
      have : (3962 : ℝ) * ((1 / 2 ^ 21) * (1 / 2 ^ 21)) ≤ 1 := by norm_num
      nlinarith
    have h3 : 796 * n ^ 2 * u * tiny ≤ 2 ^ 32 := by
      have := mul_le_mul hnu hnN (Nat.cast_nonneg n) (by norm_num : (0 : ℝ) ≤ 1 / 2 ^ 21)
      have := mul_le_mul_of_nonneg_left htiny (by positivity : 0 ≤ (n : ℝ) * u * n)
      linarith
    have h4 : (n : ℝ) * tiny ≤ 2 ^ 32 := by nlinarith
    have : (2 : ℝ) ^ 830 * 3 + 2 ^ 32 + 2 ^ 32 ≤ 2 ^ 999 := by norm_num
    nlinarith
  have hdiv := M.div_kappa (C := S) (Ch := C) (E := E) (rs := R) (n := n) (d := d)
    hE (by rw [abs_of_nonneg hS0]; exact hSR) hE0 hR0 hn1 hd' hdn' hbig
  refine le_trans hdiv ?_
  unfold varTol
  apply div_le_div_of_nonneg_right _ (by linarith)
  have hr0 : 0 ≤ r := le_trans hR0 hRr
  have hu3 : 3 * u ≤ 1 / 2 ^ 50 := by
    calc 3 * u ≤ 3 * (1 / 2 ^ 53) := by linarith
      _ ≤ 1 / 2 ^ 50 := by norm_num
  have a1 : 149 * n * u * R ≤ 149 * n * u * r := by gcongr
  have a2 : 3 * u * R ≤ 3 * n * u * r := by
    have := mul_le_mul_of_nonneg_left hRr (by positivity : (0 : ℝ) ≤ 3 * u)
    nlinarith [mul_nonneg (sub_nonneg.mpr hn1) (mul_nonneg hu.le hr0)]
  have hnut : 0 ≤ (n : ℝ) * u * tiny := by positivity
  have a3 : (n : ℝ) * u * tiny ≤ n ^ 2 * u * tiny := by nlinarith
  have hEu : 3 * u * E ≤ 1 / 2 ^ 50 * E := mul_le_mul_of_nonneg_right hu3 hE0
  have a4 : 0 ≤ (n : ℝ) * u * r := by positivity
  have a5 : 0 ≤ (n : ℝ) ^ 2 * u ^ 2 * Q := by positivity
  linarith

/-- **DuckDB's `VAR_*`** (`varOf_props` of the reference, for DuckDB's
algorithm): `fl(M₂ / d)` is `≥ 0` and within `varTol` of `S / d`, for every
`r ≥ √(Q' S)` (`var_of_rel`, `chanVar_rel`). -/
theorem StdModel.core_var_chan (hg : M.Grid) (hmo : M.Mono) {p : VPlan} {s : ℕ × ℝ × ℝ}
    (hc : M.VComputes p s) (hne : p.vals ≠ [])
    (hN : p.vals.length ≤ 2 ^ 32) (hB : ∀ x ∈ p.vals, |x| ≤ 2 ^ 398)
    (hx : ∀ x ∈ p.vals, OnGrid x ∧ M.fl x = x) {d : ℕ} (hd1 : 1 ≤ d) (hdn : d ≤ p.vals.length)
    {r : ℝ} (hr : √((p.vals.map fun x => (|x| + tiny) ^ 2).sum) * √(comoment (dupL p.vals)) ≤ r) :
    0 ≤ M.fl (s.2.2 / d) ∧
      |M.fl (s.2.2 / d) - comoment (dupL p.vals) / d|
        ≤ varTol p.vals.length d r (p.vals.map fun x => (|x| + tiny) ^ 2).sum := by
  have hv0 : 0 ≤ s.2.2 :=
    hc.nonneg hg hmo (B := 2 ^ 398) (by positivity) (by norm_num)
      (fun x h => ⟨(hx x h).1, (hx x h).2, hB x h⟩)
  refine ⟨M.nonneg _ (div_nonneg hv0 (by positivity)), M.var_of_rel hne hN hB ?_ hd1 hdn hr⟩
  exact .of (G := 0) (by have := u_pos; have := tiny_pos; positivity) (by
    simpa using M.chanVar_rel hc hne hN (fun x h => le_trans (hB x h) (by norm_num))
      fun x h => (hx x h).2)

theorem sqrt_mul_le_pow {a b : ℝ} (ha' : a ≤ 2 ^ 830) (hb' : b ≤ 2 ^ 830) :
    √a * √b ≤ 2 ^ 830 := by
  have h1 : √a ≤ √(2 ^ 830) := Real.sqrt_le_sqrt ha'
  have h2 : √b ≤ √(2 ^ 830) := Real.sqrt_le_sqrt hb'
  have h3 : √((2 : ℝ) ^ 830) * √(2 ^ 830) = 2 ^ 830 := Real.mul_self_sqrt (by positivity)
  have := mul_le_mul h1 h2 (Real.sqrt_nonneg _) (Real.sqrt_nonneg _)
  linarith

set_option maxHeartbeats 2000000 in
/-- **`COVAR_*` from a co-moment bound** with the leading constant `k`
(`chanCov_rel`'s form): `fl(Ĉ / d)` is within `covTolK (k + 1)` of `C / d`
for witnesses `r₁ ≥ √(Q'_x S_yy)`, `r₂ ≥ √(Q'_y S_xx)`, `r_s ≥ √(S_xx S_yy)`,
`r_q ≥ √(Q'_x Q'_y)`. -/
theorem StdModel.core_cov_of {ps : List (ℝ × ℝ)} {c k : ℝ} (hk0 : 0 ≤ k) (hk : k ≤ 1000)
    (hne : ps ≠ []) (hN : ps.length ≤ 2 ^ 32) (hB : Bounded (2 ^ 398) ps)
    (hE : CovNear k ps c)
    {d : ℕ} (hd1 : 1 ≤ d) (hdn : d ≤ ps.length) {r1 r2 rs rq : ℝ}
    (h1 : √((ps.map fun p => (|p.1| + tiny) ^ 2).sum)
      * √(comoment (ps.map fun p => (p.2, p.2))) ≤ r1)
    (h2 : √((ps.map fun p => (|p.2| + tiny) ^ 2).sum)
      * √(comoment (ps.map fun p => (p.1, p.1))) ≤ r2)
    (hs : √(comoment (ps.map fun p => (p.1, p.1)))
      * √(comoment (ps.map fun p => (p.2, p.2))) ≤ rs)
    (hq : √((ps.map fun p => (|p.1| + tiny) ^ 2).sum)
      * √((ps.map fun p => (|p.2| + tiny) ^ 2).sum) ≤ rq) :
    |M.fl (c / d) - comoment ps / d| ≤ covTolK (k + 1) ps.length d r1 r2 rs rq := by
  unfold CovNear at hE
  obtain ⟨hu, hu', ht, -, -⟩ := fpFacts
  have hu1 : u ≤ 1 / 2 ^ 53 := hu'
  set n : ℕ := ps.length with hn_def
  set Qx := (ps.map fun p => (|p.1| + tiny) ^ 2).sum
  set Qy := (ps.map fun p => (|p.2| + tiny) ^ 2).sum
  set Sxx := comoment (ps.map fun p => (p.1, p.1))
  set Syy := comoment (ps.map fun p => (p.2, p.2))
  obtain ⟨hSx0, hSxQ, hQxb⟩ := SQ_facts (qs := ps) (fun p => p.1) hN (fun p h => (hB p h).1)
  obtain ⟨hSy0, hSyQ, hQyb⟩ := SQ_facts (qs := ps) (fun p => p.2) hN (fun p h => (hB p h).2)
  have hQx0 : 0 ≤ Qx := le_trans hSx0 hSxQ
  have hQy0 : 0 ≤ Qy := le_trans hSy0 hSyQ
  have hdx : dupL (ps.map Prod.fst) = ps.map fun p => (p.1, p.1) := by
    simp [dupL, List.map_map, Function.comp_def]
  have hdy : dupL (ps.map Prod.snd) = ps.map fun p => (p.2, p.2) := by
    simp [dupL, List.map_map, Function.comp_def]
  rw [hdx, hdy, Real.sqrt_mul hQx0, Real.sqrt_mul hQy0, Real.sqrt_mul hSx0,
    Real.sqrt_mul hQx0] at hE
  set R1 := √Qx * √Syy
  set R2 := √Qy * √Sxx
  set RS := √Sxx * √Syy
  set RQ := √Qx * √Qy
  have hR1 : R1 ≤ 2 ^ 830 := sqrt_mul_le_pow hQxb (le_trans hSyQ hQyb)
  have hR2 : R2 ≤ 2 ^ 830 := sqrt_mul_le_pow hQyb (le_trans hSxQ hQxb)
  have hRS : RS ≤ 2 ^ 830 := sqrt_mul_le_pow (le_trans hSxQ hQxb) (le_trans hSyQ hQyb)
  have hRQ : RQ ≤ 2 ^ 830 := sqrt_mul_le_pow hQxb hQyb
  have hR10 : 0 ≤ R1 := by positivity
  have hR20 : 0 ≤ R2 := by positivity
  have hRS0 : 0 ≤ RS := by positivity
  have hRQ0 : 0 ≤ RQ := by positivity
  set E := k * n * u * (R1 + R2) + 11 * n * u * RS + 3961 * n ^ 2 * u ^ 2 * RQ
    + 795 * n ^ 2 * u * tiny with hE_def
  have hE0 : 0 ≤ E := by positivity
  -- `|C| ≤ √(S_xx S_yy)`
  have hC : |comoment ps| ≤ RS := by
    have hsq := sq_comoment_le ps
    have e : RS = √(Sxx * Syy) := (Real.sqrt_mul hSx0 Syy).symm
    rw [e]
    calc |comoment ps| = √(comoment ps ^ 2) := (Real.sqrt_sq_eq_abs _).symm
      _ ≤ √(Sxx * Syy) := Real.sqrt_le_sqrt hsq
  have hn1 : (1 : ℝ) ≤ n := by exact_mod_cast List.length_pos_iff.mpr hne
  have hd' : (1 : ℝ) ≤ d := by exact_mod_cast hd1
  have hdn' : (d : ℝ) ≤ n := by exact_mod_cast hdn
  have hnN : (n : ℝ) ≤ 2 ^ 32 := by exact_mod_cast hN
  have hnu : (n : ℝ) * u ≤ 1 / 2 ^ 21 := by
    calc (n : ℝ) * u ≤ 2 ^ 32 * (1 / 2 ^ 53) := mul_le_mul hnN hu1 hu.le (by norm_num)
      _ = 1 / 2 ^ 21 := by norm_num
  have hnu0 : 0 ≤ (n : ℝ) * u := by positivity
  have hbig : RS + E + n * tiny ≤ 2 ^ 999 := by
    have htiny : tiny ≤ 1 := by unfold tiny; exact pow_le_one₀ (by norm_num) (by norm_num)
    have hknu : k * n * u ≤ 1 := by
      have := mul_le_mul hk hnu hnu0 (by norm_num)
      have e : k * (n * u) = k * n * u := by ring
      have : (1000 : ℝ) * (1 / 2 ^ 21) ≤ 1 := by norm_num
      linarith
    have a1 : k * n * u * (R1 + R2) ≤ R1 + R2 :=
      mul_le_of_le_one_left (by positivity) hknu
    have a2 : 11 * n * u * RS ≤ RS := by nlinarith
    have hsq : ((n : ℝ) * u) * ((n : ℝ) * u) ≤ (1 / 2 ^ 21) * (1 / 2 ^ 21) :=
      mul_le_mul hnu hnu hnu0 (by norm_num)
    have a3 : 3961 * n ^ 2 * u ^ 2 * RQ ≤ RQ := by
      have := mul_le_mul_of_nonneg_right hsq hRQ0
      have : (3961 : ℝ) * ((1 / 2 ^ 21) * (1 / 2 ^ 21)) ≤ 1 := by norm_num
      nlinarith
    have a4 : 795 * n ^ 2 * u * tiny ≤ 2 ^ 32 := by
      have := mul_le_mul hnu hnN (Nat.cast_nonneg n) (by norm_num : (0 : ℝ) ≤ 1 / 2 ^ 21)
      have := mul_le_mul_of_nonneg_left htiny (by positivity : 0 ≤ (n : ℝ) * u * n)
      linarith
    have a5 : (n : ℝ) * tiny ≤ 2 ^ 32 := by nlinarith
    have : (2 : ℝ) ^ 830 * 5 + 2 ^ 32 + 2 ^ 32 ≤ 2 ^ 999 := by norm_num
    linarith
  have hdiv := M.div_kappa (C := comoment ps) (Ch := c) (E := E) (rs := RS) (n := n)
    (d := d) hE hC hE0 hRS0 hn1 hd' hdn' hbig
  refine le_trans hdiv ?_
  unfold covTolK
  apply div_le_div_of_nonneg_right _ (by linarith)
  have hu3 : 3 * u ≤ 1 / 2 ^ 50 := by
    calc 3 * u ≤ 3 * (1 / 2 ^ 53) := by linarith
      _ ≤ 1 / 2 ^ 50 := by norm_num
  have hEu : 3 * u * E ≤ 1 / 2 ^ 50 * E := mul_le_mul_of_nonneg_right hu3 hE0
  have b1 : k * n * u * (R1 + R2) ≤ k * n * u * (r1 + r2) :=
    mul_le_mul_of_nonneg_left (add_le_add h1 h2) (by positivity)
  have b2 : 11 * n * u * RS ≤ 11 * n * u * rs := by gcongr
  have b3 : 3961 * n ^ 2 * u ^ 2 * RQ ≤ 3961 * n ^ 2 * u ^ 2 * rq := by gcongr
  have hrs0 : 0 ≤ rs := le_trans hRS0 hs
  have b4 : 3 * u * RS ≤ 3 * n * u * rs := by
    have := mul_le_mul_of_nonneg_left hs (by positivity : (0 : ℝ) ≤ 3 * u)
    nlinarith [mul_nonneg (sub_nonneg.mpr hn1) (mul_nonneg hu.le hrs0)]
  have hnut : 0 ≤ (n : ℝ) * u * tiny := by positivity
  have b5 : (n : ℝ) * u * tiny ≤ n ^ 2 * u * tiny := by nlinarith
  have hr10 : 0 ≤ r1 := le_trans hR10 h1
  have hr20 : 0 ≤ r2 := le_trans hR20 h2
  have hrq0 : 0 ≤ rq := le_trans hRQ0 hq
  -- `E (1 + 3u) + 3u r_s + 3 n u tiny` within the tolerance's numerator
  have c1 : 1 / 2 ^ 50 * (k * n * u * (r1 + r2)) ≤ n * u * (r1 + r2) := by
    have : 0 ≤ (n : ℝ) * u * (r1 + r2) := by positivity
    have := mul_le_mul_of_nonneg_right hk this
    have e : k * n * u * (r1 + r2) = k * ((n : ℝ) * u * (r1 + r2)) := by ring
    rw [e]
    have : (1 : ℝ) / 2 ^ 50 * 1000 ≤ 1 := by norm_num
    nlinarith
  have c2 : 1 / 2 ^ 50 * (11 * n * u * rs) ≤ n * u * rs := by
    have : 0 ≤ (n : ℝ) * u * rs := by positivity
    nlinarith
  have c3 : 1 / 2 ^ 50 * (3961 * n ^ 2 * u ^ 2 * rq) ≤ 9 * n ^ 2 * u ^ 2 * rq := by
    have : 0 ≤ (n : ℝ) ^ 2 * u ^ 2 * rq := by positivity
    nlinarith
  have c4 : 1 / 2 ^ 50 * (795 * n ^ 2 * u * tiny) ≤ n ^ 2 * u * tiny := by nlinarith
  have hEle : E ≤ k * n * u * (r1 + r2) + 11 * n * u * rs + 3961 * n ^ 2 * u ^ 2 * rq
      + 795 * n ^ 2 * u * tiny := by linarith
  have hEu' : 1 / 2 ^ 50 * E ≤ n * u * (r1 + r2) + n * u * rs + 9 * n ^ 2 * u ^ 2 * rq
      + n ^ 2 * u * tiny := by
    have := mul_le_mul_of_nonneg_left hEle (by norm_num : (0 : ℝ) ≤ 1 / 2 ^ 50)
    linarith
  nlinarith

/-- **The three co-moments of a `CORR` within its budget**: `corrErr` for one `R` at least
`√(Q' S)` of each side, `√(Q'_x S_yy)`, `√(Q'_y S_xx)` and `√(S_xx S_yy)`. -/
theorem corr_errs {ps : List (ℝ × ℝ)} {k c vx vy R : ℝ} (hk : k ≤ 106)
    (hN : ps.length ≤ 2 ^ 32) (hB : Bounded (2 ^ 398) ps)
    (hR : ∀ a ∈ [(ps.map fun p => (|p.1| + tiny) ^ 2).sum,
        (ps.map fun p => (|p.2| + tiny) ^ 2).sum,
        comoment (ps.map fun p => (p.1, p.1))],
      ∀ b ∈ [comoment (ps.map fun p => (p.1, p.1)), comoment (ps.map fun p => (p.2, p.2))],
        √a * √b ≤ R)
    (hc : CovNear k ps c) (hx : VarNear (ps.map Prod.fst) vx) (hy : VarNear (ps.map Prod.snd) vy) :
    |c - comoment ps| ≤ corrErr ps.length R ((ps.map fun p => (|p.1| + tiny) ^ 2).sum
        + (ps.map fun p => (|p.2| + tiny) ^ 2).sum) ∧
      |vx - comoment (ps.map fun p => (p.1, p.1))| ≤ corrErr ps.length R
        ((ps.map fun p => (|p.1| + tiny) ^ 2).sum + (ps.map fun p => (|p.2| + tiny) ^ 2).sum) ∧
      |vy - comoment (ps.map fun p => (p.2, p.2))| ≤ corrErr ps.length R
        ((ps.map fun p => (|p.1| + tiny) ^ 2).sum + (ps.map fun p => (|p.2| + tiny) ^ 2).sum) := by
  obtain ⟨hu, -, ht, -, -⟩ := fpFacts
  unfold CovNear at hc
  unfold VarNear at hx hy
  have hdx : dupL (ps.map Prod.fst) = ps.map fun p => (p.1, p.1) := by
    simp [dupL, List.map_map, Function.comp_def]
  have hdy : dupL (ps.map Prod.snd) = ps.map fun p => (p.2, p.2) := by
    simp [dupL, List.map_map, Function.comp_def]
  rw [hdx, hdy] at hc
  rw [hdx] at hx
  rw [hdy] at hy
  simp only [List.map_map, Function.comp_def, List.length_map] at hx hy
  obtain ⟨hSx0, hSxQ, -⟩ := SQ_facts (qs := ps) (fun p => p.1) hN (fun p h => (hB p h).1)
  obtain ⟨hSy0, hSyQ, -⟩ := SQ_facts (qs := ps) (fun p => p.2) hN (fun p h => (hB p h).2)
  set n : ℕ := ps.length
  set Qx := (ps.map fun p => (|p.1| + tiny) ^ 2).sum
  set Qy := (ps.map fun p => (|p.2| + tiny) ^ 2).sum
  set Sxx := comoment (ps.map fun p => (p.1, p.1))
  set Syy := comoment (ps.map fun p => (p.2, p.2))
  have hQx0 : 0 ≤ Qx := le_trans hSx0 hSxQ
  have hQy0 : 0 ≤ Qy := le_trans hSy0 hSyQ
  have r1 : √Qx * √Syy ≤ R := hR _ (by simp) _ (by simp)
  have r2 : √Qy * √Sxx ≤ R := hR _ (by simp) _ (by simp)
  have rs : √Sxx * √Syy ≤ R := hR _ (by simp) _ (by simp)
  have rx : √Qx * √Sxx ≤ R := hR _ (by simp) _ (by simp)
  have ry : √Qy * √Syy ≤ R := hR _ (by simp) _ (by simp)
  have hR0 : 0 ≤ R := le_trans (by positivity) rs
  have hRQ : √Qx * √Qy ≤ Qx + Qy := by
    have := Real.mul_self_sqrt hQx0; have := Real.mul_self_sqrt hQy0
    nlinarith [sq_nonneg (√Qx - √Qy)]
  have hnu0 : 0 ≤ (n : ℝ) * u := by positivity
  have hnu2 : 0 ≤ (n : ℝ) ^ 2 * u ^ 2 := by positivity
  have p1 : 0 ≤ (n : ℝ) * u * R := by positivity
  have p2 : 0 ≤ (n : ℝ) ^ 2 * u * tiny := by positivity
  have p3 : 0 ≤ (n : ℝ) ^ 2 * u ^ 2 * (Qx + Qy) := by positivity
  rw [Real.sqrt_mul hQx0, Real.sqrt_mul hQy0, Real.sqrt_mul hSx0, Real.sqrt_mul hQx0] at hc
  rw [Real.sqrt_mul hQx0] at hx
  rw [Real.sqrt_mul hQy0] at hy
  unfold corrErr
  refine ⟨le_trans hc ?_, le_trans hx ?_, le_trans hy ?_⟩
  · have a0 : 0 ≤ √Qx * √Syy + √Qy * √Sxx := by positivity
    have a1 : k * (√Qx * √Syy + √Qy * √Sxx) ≤ 106 * (R + R) :=
      le_trans (mul_le_mul_of_nonneg_right hk a0) (by linarith)
    have a1 := mul_le_mul_of_nonneg_left a1 hnu0
    have a2 := mul_le_mul_of_nonneg_left rs hnu0
    have a3 := mul_le_mul_of_nonneg_left hRQ hnu2
    linarith
  · have a1 := mul_le_mul_of_nonneg_left rx hnu0
    have a2 := mul_le_mul_of_nonneg_left (by linarith : Qx ≤ Qx + Qy) hnu2
    linarith
  · have a1 := mul_le_mul_of_nonneg_left ry hnu0
    have a2 := mul_le_mul_of_nonneg_left (by linarith : Qy ≤ Qx + Qy) hnu2
    linarith

/-- **DuckDB's `COVAR_*`** (`covOf_props` of the reference, for DuckDB's
algorithm, `chanCov_rel`): `fl(C / d)` is within `covTol` of `C / d` for
witnesses `r₁ ≥ √(Q'_x S_yy)`, `r₂ ≥ √(Q'_y S_xx)`, `r_s ≥ √(S_xx S_yy)`,
`r_q ≥ √(Q'_x Q'_y)`. -/
theorem StdModel.core_cov_chan {P : Plan} {s : WState} (hc : M.Computes P s) (hne : P.pairs ≠ [])
    (hN : P.pairs.length ≤ 2 ^ 32)
    (hB : Bounded (2 ^ 398) P.pairs) (hrep : ∀ p ∈ P.pairs, M.fl p.1 = p.1 ∧ M.fl p.2 = p.2)
    {d : ℕ} (hd1 : 1 ≤ d) (hdn : d ≤ P.pairs.length) {r1 r2 rs rq : ℝ}
    (h1 : √((P.pairs.map fun p => (|p.1| + tiny) ^ 2).sum)
      * √(comoment (P.pairs.map fun p => (p.2, p.2))) ≤ r1)
    (h2 : √((P.pairs.map fun p => (|p.2| + tiny) ^ 2).sum)
      * √(comoment (P.pairs.map fun p => (p.1, p.1))) ≤ r2)
    (hs : √(comoment (P.pairs.map fun p => (p.1, p.1)))
      * √(comoment (P.pairs.map fun p => (p.2, p.2))) ≤ rs)
    (hq : √((P.pairs.map fun p => (|p.1| + tiny) ^ 2).sum)
      * √((P.pairs.map fun p => (|p.2| + tiny) ^ 2).sum) ≤ rq) :
    |M.fl (s.c / d) - comoment P.pairs / d| ≤ covTol P.pairs.length d r1 r2 rs rq := by
  have h := M.core_cov_of (k := 70) (by norm_num) (by norm_num) hne hN hB
    (.of (G := 0) (by have := u_pos; have := tiny_pos; positivity) (by
      simpa using M.chanCov_rel hc hne hN (fun p h => ⟨le_trans (hB p h).1 (by norm_num),
        le_trans (hB p h).2 (by norm_num)⟩) hrep)) hd1 hdn h1 h2 hs hq
  have e : covTol P.pairs.length d r1 r2 rs rq = covTolK (70 + 1) P.pairs.length d r1 r2 rs rq := by
    unfold covTol; norm_num
  rw [e]; exact h

end FloatBounds

end
