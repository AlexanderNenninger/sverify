module

public import FloatBounds.Tree
public import Mathlib.Analysis.Convex.SpecificFunctions.Basic
public import Mathlib.Analysis.Complex.ExponentialBounds

/-!
# How large an engine's sum and mean can get (#5230, ruling 532)

An engine's `AVG` of values of magnitude at most `B` is at most `3 · B` in magnitude, for any
tree of rounded additions of up to `2⁶⁴` values (`StdModel.FitSum.mean_size`), and its `SUM` of `n`
of them at most `3 · n · B` (`StdModel.FitSum.size`). Unlike the bounds on the distance to the
exact value (`TreeSum.error`), which need `n ≤ 2³²`, it takes no cap on the rows: `2⁶⁴` is what
an engine's counter holds. It is a size only: it gives no lower end, no sign and no distance.

The standard model alone gives no such constant. A rounding that goes up to the next power of
`1 + u` meets it, and a sum of ones then grows like `(1 + u)ⁿ`. Rounding to nearest
(`StdModel.Nearest`) adds what is missing: the sum of two doubles errs by at most the smaller of
them, since the larger is a double itself. So a merge of `q ≤ p` values errs by at most `u` of the
size of the whole and by at most the size of the smaller side, and `growth` bounds what that adds
up to over any tree (`growth_step`).
-/

@[expose] public section

namespace FloatBounds

/-- `M` rounds `z` without overflow: `z` is in range, or its rounding is no larger than `z`, as
where a value less than half a unit above `maxFinite` rounds to `maxFinite`. Every operation of a
run whose result is finite is of this kind. -/
def StdModel.Fits (M : StdModel) (z : ℝ) : Prop := |z| ≤ maxFinite ∨ |M.fl z| ≤ |z|

/-- The sums of `StdModel.TreeSum`, of doubles and with no addition that overflows. -/
inductive StdModel.FitSum (M : StdModel) : List ℝ → ℝ → Prop
  | nil : StdModel.FitSum M [] 0
  | leaf {x : ℝ} : M.fl x = x → OnGrid x → StdModel.FitSum M [x] x
  | node {zs xs ys : List ℝ} {a b : ℝ} : zs.Perm (xs ++ ys) → StdModel.FitSum M xs a →
      StdModel.FitSum M ys b → M.Fits (a + b) → StdModel.FitSum M zs (M.fl (a + b))
  | const (k : ℕ) {x : ℝ} : M.fl x = x → OnGrid x → M.Fits (k * x) →
      StdModel.FitSum M (List.replicate k x) (M.fl (k * x))

/-! ## The growth of a tree of sums -/

/-- `n · (1 + ln(1 + 2¹² · u · n) / 8)`: how large a sum of `n` values of size `1` can get. -/
noncomputable def growth (n : ℝ) : ℝ := n * (1 + Real.log (1 + n / 2 ^ 41) / 8)

theorem growth_zero : growth 0 = 0 := by simp [growth]

theorem log_nonneg_of {n : ℝ} (h : 0 ≤ n) : 0 ≤ Real.log (1 + n / 2 ^ 41) :=
  Real.log_nonneg (by have : 0 ≤ n / 2 ^ 41 := by positivity
                      linarith)

theorem le_growth {n : ℝ} (h : 0 ≤ n) : n ≤ growth n := by
  have := mul_nonneg h (log_nonneg_of h)
  unfold growth; linarith

theorem growth_nonneg {n : ℝ} (h : 0 ≤ n) : 0 ≤ growth n := h.trans (le_growth h)

/-- **Up to `2⁶⁴` values the growth is below `2.9929` a value.** -/
theorem growth_le {n : ℝ} (h : 0 ≤ n) (hn : n ≤ 2 ^ 64) : growth n ≤ 2.9929 * n := by
  have h2 := Real.log_two_lt_d9
  have h1 : Real.log (1 + n / 2 ^ 41) ≤ 23 * Real.log 2 + 1 / 2 ^ 23 := by
    have e : (1 : ℝ) + n / 2 ^ 41 ≤ 2 ^ 23 * (1 + 1 / 2 ^ 23) := by
      have : n / 2 ^ 41 ≤ 2 ^ 23 := by rw [div_le_iff₀ (by positivity)]; linarith
      linarith
    calc Real.log (1 + n / 2 ^ 41) ≤ Real.log (2 ^ 23 * (1 + 1 / 2 ^ 23)) :=
          Real.log_le_log (by positivity) e
      _ = 23 * Real.log 2 + Real.log (1 + 1 / 2 ^ 23) := by
          rw [Real.log_mul (by positivity) (by positivity), Real.log_pow]; norm_num
      _ ≤ _ := by
          have := Real.log_le_sub_one_of_pos (show (0 : ℝ) < 1 + 1 / 2 ^ 23 by positivity)
          linarith
  have : Real.log (1 + n / 2 ^ 41) ≤ 15.9431 := h1.trans (by linarith)
  unfold growth
  nlinarith

/-- `ln(1 + x + y) - ln(1 + x) ≥ y / (1 + x + y)`. -/
theorem log_gain {x y : ℝ} (hx : 0 ≤ x) (hy : 0 ≤ y) :
    y / (1 + (x + y)) ≤ Real.log (1 + (x + y)) - Real.log (1 + x) := by
  have h1 : (0 : ℝ) < 1 + x := by linarith
  have h2 : (0 : ℝ) < 1 + (x + y) := by linarith
  rw [← Real.log_div h2.ne' h1.ne']
  have := Real.one_sub_inv_le_log_of_pos (div_pos h2 h1)
  refine le_trans (le_of_eq ?_) this
  field_simp; ring

/-- `ln` lies above its chord from `1` to `2048`. -/
theorem log_chord {x : ℝ} (h0 : 0 ≤ x) (h1 : x ≤ 2047) : 0.0037247 * x ≤ Real.log (1 + x) := by
  have hc := strictConcaveOn_log_Ioi.concaveOn.2 (show (1 : ℝ) ∈ Set.Ioi 0 by simp)
    (show (2048 : ℝ) ∈ Set.Ioi 0 by simp) (show 0 ≤ 1 - x / 2047 by
      rw [sub_nonneg, div_le_one (by norm_num)]; exact h1)
    (show 0 ≤ x / 2047 by positivity) (by ring)
  simp only [smul_eq_mul, Real.log_one, mul_zero, zero_add] at hc
  have e : (1 - x / 2047) * 1 + x / 2047 * 2048 = 1 + x := by ring
  rw [e, show (2048 : ℝ) = 2 ^ 11 by norm_num, Real.log_pow] at hc
  have := Real.log_two_gt_d9
  push_cast at hc
  nlinarith

/-- **One merge**: the growth of the whole holds that of the two sides and the merge's error, at
most `u` of both sides' and at most the smaller side's. -/
theorem growth_step {p q : ℝ} (hq : 1 ≤ q) (hqp : q ≤ p) (hn : p + q ≤ 2 ^ 64) :
    growth p + growth q + min (u * (growth p + growth q)) (growth q) ≤ growth (p + q) := by
  have hp : 1 ≤ p := hq.trans hqp
  -- `x = p · 2⁻⁴¹`, `y = q · 2⁻⁴¹`.
  obtain ⟨x, hx⟩ : ∃ x : ℝ, x = p / 2 ^ 41 := ⟨_, rfl⟩
  obtain ⟨y, hy⟩ : ∃ y : ℝ, y = q / 2 ^ 41 := ⟨_, rfl⟩
  have hx' : p = x * 2 ^ 41 := by rw [hx]; field_simp
  have hy' : q = y * 2 ^ 41 := by rw [hy]; field_simp
  have hx0 : 0 < x := by rw [hx]; positivity
  have hy0 : 0 < y := by rw [hy]; positivity
  have hyx : y ≤ x := by rw [hx, hy]; gcongr
  have hu : u = 1 / 2 ^ 12 / 2 ^ 41 := by rw [u_val]; norm_num
  have hxy : (p + q) / 2 ^ 41 = x + y := by rw [hx, hy]; ring
  have g1 := log_gain hx0.le hy0.le
  have g2 := log_gain hy0.le hx0.le
  rw [add_comm y x] at g2
  have hs : 0 < 1 + (x + y) := by linarith
  -- What the merge gains, `8 · (growth (p + q) - growth p - growth q)`.
  have gain : growth (p + q) - growth p - growth q =
      (p * (Real.log (1 + (x + y)) - Real.log (1 + x))
        + q * (Real.log (1 + (x + y)) - Real.log (1 + y))) / 8 := by
    unfold growth; rw [hxy, ← hx, ← hy]; ring
  have pq : p * (y / (1 + (x + y))) = q * (x / (1 + (x + y))) := by rw [hx', hy']; ring
  have g1' : q * (x / (1 + (x + y))) ≤ p * (Real.log (1 + (x + y)) - Real.log (1 + x)) := by
    rw [← pq]; exact mul_le_mul_of_nonneg_left g1 (by linarith)
  have hR : 0 ≤ x / (1 + (x + y)) := by positivity
  have lx := log_nonneg_of (show 0 ≤ p by linarith)
  have lxy : Real.log (1 + x) ≤ Real.log (1 + (x + y)) :=
    Real.log_le_log (by linarith) (by linarith)
  have lyx : Real.log (1 + y) ≤ Real.log (1 + x) := Real.log_le_log (by linarith) (by linarith)
  have ly : Real.log (1 + y) ≤ y := by
    have := Real.log_le_sub_one_of_pos (show 0 < 1 + y by linarith); linarith
  rw [← hx] at lx
  -- Both sides together are at most `3 · (p + q)`.
  have sides : growth p + growth q ≤ 6 * p := by
    have h1 := growth_le (show 0 ≤ p by linarith) (by linarith)
    have h2 := growth_le (show 0 ≤ q by linarith) (by linarith)
    linarith
  have usides : u * (growth p + growth q) ≤ 6 * x / 2 ^ 12 := by
    calc u * (growth p + growth q) ≤ u * (6 * p) := by
          have := u_pos; gcongr
      _ = 6 * x / 2 ^ 12 := by rw [hu, hx']; field_simp
  suffices h : min (u * (growth p + growth q)) (growth q) ≤ growth (p + q) - growth p - growth q by
    linarith
  rw [gain]
  by_cases hsmall : x + y ≤ 1
  · -- Few values: `u` of the sides, against `2 · q · x / (1 + x + y)`.
    refine (min_le_left _ _).trans (usides.trans ?_)
    have h1 : x / 2 ≤ x / (1 + (x + y)) := by gcongr; linarith
    have h2 : q * (x / (1 + (x + y))) ≤ q * (Real.log (1 + (x + y)) - Real.log (1 + y)) :=
      mul_le_mul_of_nonneg_left g2 (by linarith)
    have h3 : 1 * (x / 2) ≤ q * (x / (1 + (x + y))) := by gcongr
    linarith
  · have hsum : x + y ≤ 2 ^ 23 := by
      rw [← hxy, div_le_iff₀ (by positivity)]; linarith
    by_cases hbig : (2 : ℝ) ^ 18 ≤ q
    · -- The smaller side is large: `u` of the sides again.
      refine (min_le_left _ _).trans (usides.trans ?_)
      have h1 : x / 2 ^ 24 ≤ x / (1 + (x + y)) := by gcongr; linarith
      have h2 : (2 : ℝ) ^ 18 * (x / 2 ^ 24) ≤ q * (x / (1 + (x + y))) := by gcongr
      have h3 : 0 ≤ q * (Real.log (1 + (x + y)) - Real.log (1 + y)) :=
        mul_nonneg (by linarith) (by linarith)
      have h4 : 6 * x / 2 ^ 12 ≤ (2 : ℝ) ^ 18 * (x / 2 ^ 24) / 8 := by linarith
      linarith
    · push Not at hsmall hbig
      have hy1 : y ≤ 1 / 2 ^ 23 := by rw [hy, div_le_iff₀ (by positivity)]; linarith
      have key : q * (x / (1 + (x + y)) + (Real.log (1 + x) - y)) ≤
          p * (Real.log (1 + (x + y)) - Real.log (1 + x))
            + q * (Real.log (1 + (x + y)) - Real.log (1 + y)) := by
        rw [mul_add]
        exact add_le_add g1' (mul_le_mul_of_nonneg_left (by linarith) (by linarith))
      by_cases hmid : x ≤ 2047
      · -- `u` of the sides, against the chord.
        refine (min_le_left _ _).trans ?_
        have hy2 : y ≤ 0.0000002 := hy1.trans (by norm_num)
        have l11 : Real.log (1 + x) ≤ 7.6247 := by
          have := Real.log_two_lt_d9
          calc Real.log (1 + x) ≤ Real.log (2 ^ 11) :=
                Real.log_le_log (by linarith) (by norm_num; linarith)
            _ = 11 * Real.log 2 := by rw [Real.log_pow]; norm_num
            _ ≤ 7.6247 := by linarith
        have gp : growth p ≤ p * 1.9531 := by
          unfold growth; rw [← hx]; gcongr; linarith
        have gq : growth q ≤ q * 1.9531 := by
          unfold growth; rw [← hy]; gcongr; linarith
        have hub : u * (growth p + growth q) ≤ 1.9531 * (x + y) / 2 ^ 12 := by
          calc u * (growth p + growth q) ≤ u * ((p + q) * 1.9531) := by
                have := u_pos; gcongr; linarith
            _ = 1.9531 * (x + y) / 2 ^ 12 := by rw [hu, hx', hy']; field_simp
        have r : 0.000488 * x ≤ x / (1 + (x + y)) := by
          rw [le_div_iff₀ hs]
          have : 0.000488 * (1 + (x + y)) ≤ 1 := by linarith
          nlinarith
        have c := log_chord hx0.le hmid
        have h1 : 1 * (0.0042127 * x - y) ≤ q * (x / (1 + (x + y)) + (Real.log (1 + x) - y)) :=
          mul_le_mul hq (by linarith) (by linarith) (by linarith)
        linarith
      · -- The smaller side.
        push Not at hmid
        refine (min_le_right _ _).trans ?_
        have l11 : 7.6246 ≤ Real.log (1 + x) := by
          have := Real.log_two_gt_d9
          calc (7.6246 : ℝ) ≤ 11 * Real.log 2 := by linarith
            _ = Real.log (2 ^ 11) := by rw [Real.log_pow]; norm_num
            _ ≤ _ := Real.log_le_log (by positivity) (by norm_num; linarith)
        have r : 0.999 ≤ x / (1 + (x + y)) := by
          rw [le_div_iff₀ hs]; linarith
        have : q * 8.62 ≤ q * (x / (1 + (x + y)) + (Real.log (1 + x) - y)) := by
          have hy2 : y ≤ 0.001 := hy1.trans (by norm_num)
          gcongr; linarith
        have gq : growth q ≤ q * 1.01 := by
          unfold growth; rw [← hy]
          have hy2 : y ≤ 0.001 := hy1.trans (by norm_num)
          gcongr; linarith
        linarith

/-! ## Sums and means -/

variable (M : StdModel)

theorem OnGrid.nat_mul {x : ℝ} (k : ℕ) : OnGrid x → OnGrid (k * x)
  | ⟨m, hm⟩ => ⟨k * m, by rw [hm]; push_cast; ring⟩

set_option exponentiation.threshold 2200 in
/-- An integer is a multiple of `2⁻¹⁰⁷⁴`. -/
theorem onGrid_nat (n : ℕ) : OnGrid n := by
  refine ⟨(n * 2 ^ 1074 : ℕ), ?_⟩
  rw [Int.cast_natCast, Nat.cast_mul, Nat.cast_pow, eta, mul_assoc, Nat.cast_ofNat, ← mul_pow,
    mul_inv_cancel₀ two_ne_zero, one_pow, mul_one]

variable {M}

theorem StdModel.FitSum.dbl (hg : M.Grid) {xs : List ℝ} {s : ℝ} (h : M.FitSum xs s) :
    M.fl s = s ∧ OnGrid s := by
  cases h with
  | nil => exact ⟨M.zero, 0, by simp⟩
  | leaf h1 h2 => exact ⟨h1, h2⟩
  | node _ _ _ _ => exact ⟨M.idem _, hg.on_grid _⟩
  | const k _ _ _ => exact ⟨M.idem _, hg.on_grid _⟩

/-- A `FitSum` is a `TreeSum`. -/
theorem StdModel.FitSum.treeSum {xs : List ℝ} {s : ℝ} (h : M.FitSum xs s) : M.TreeSum xs s := by
  induction h with
  | nil => exact .seq (ws := []) (List.Perm.refl _)
  | @leaf x h1 _ =>
    have := StdModel.TreeSum.seq (M := M) (List.Perm.refl [x])
    simpa [StdModel.sum, StdModel.sumFrom, StdModel.add, h1] using this
  | node hp _ _ _ iha ihb => exact .split hp iha ihb
  | const k _ _ _ => exact .const k _

/-- **A sequential sum** of doubles, in any order, is a `FitSum` where no addition overflows. -/
theorem StdModel.FitSum.seq {xs ws : List ℝ} (hp : ws.Perm xs)
    (hd : ∀ w ∈ ws, M.fl w = w ∧ OnGrid w)
    (hf : ∀ ys y, (ys ++ [y]) <+: ws → M.Fits (M.sum ys + y)) : M.FitSum xs (M.sum ws) := by
  induction ws using List.reverseRecOn generalizing xs with
  | nil => rw [hp.nil_eq.symm]; exact .nil
  | append_singleton ys y ih =>
    have e : M.sum (ys ++ [y]) = M.fl (M.sum ys + y) := by
      simp [StdModel.sum, StdModel.sumFrom, StdModel.add]
    have hy := hd y (by simp)
    rw [e]
    exact .node hp.symm (ih (List.Perm.refl _) (fun w hw => hd w (by simp [hw]))
      fun zs z hz => hf zs z (hz.trans (List.prefix_append _ _))) (.leaf hy.1 hy.2)
      (hf ys y (List.prefix_refl _))

/-- One rounded addition of doubles is at most their exact sum, and `u` of it or the smaller of the
two, whichever is less. -/
theorem StdModel.add_size (hg : M.Grid) (hn : M.Nearest) {a b A B : ℝ} (ha : M.fl a = a ∧ OnGrid a)
    (hb : OnGrid b) (hf : M.Fits (a + b)) (hA : |a| ≤ A) (hB : |b| ≤ B) :
    |M.fl (a + b)| ≤ A + B + min (u * (A + B)) B := by
  have hs : |a + b| ≤ A + B := (abs_add_le a b).trans (add_le_add hA hB)
  have h0 : 0 ≤ A + B := (abs_nonneg _).trans hs
  have hB0 : 0 ≤ B := (abs_nonneg _).trans hB
  have hu := u_pos
  rcases hf with hf | hf
  · have e1 := hg.rel _ (ha.2.add hb) hf
    have e2 := hn.near _ a (ha.2.add hb) hf ha.1
    rw [show a - (a + b) = -b by ring, abs_neg] at e2
    have h1 : |M.fl (a + b)| ≤ |M.fl (a + b) - (a + b)| + |a + b| := by
      have := abs_add_le (M.fl (a + b) - (a + b)) (a + b)
      rwa [sub_add_cancel] at this
    have h2 : |M.fl (a + b) - (a + b)| ≤ min (u * (A + B)) B :=
      le_min (e1.trans (by gcongr)) (e2.trans hB)
    linarith
  · have : 0 ≤ min (u * (A + B)) B := le_min (by positivity) hB0
    linarith

/-- `growth_step` for counts, either side the smaller or empty. -/
theorem growth_step_nat {p q : ℕ} (hn : p + q ≤ 2 ^ 64) (hqp : q ≤ p) :
    growth p + growth q + min (u * (growth p + growth q)) (growth q) ≤ growth (p + q : ℕ) := by
  rcases Nat.eq_zero_or_pos q with rfl | hq
  · simp only [Nat.cast_zero, growth_zero, add_zero]
    linarith [min_le_right (u * growth p) 0]
  · push_cast
    exact growth_step (by exact_mod_cast hq) (by exact_mod_cast hqp) (by exact_mod_cast hn)

/-- `add_size` of two sums whose sizes are `growth`s of their counts. -/
theorem StdModel.node_size (hg : M.Grid) (hn : M.Nearest) {a b B : ℝ} {p q : ℕ} (hB : 0 ≤ B)
    (ha : M.fl a = a ∧ OnGrid a) (hb : OnGrid b) (hf : M.Fits (a + b))
    (hA : |a| ≤ growth p * B) (hB' : |b| ≤ growth q * B) (hqp : q ≤ p) (hpq : p + q ≤ 2 ^ 64) :
    |M.fl (a + b)| ≤ growth (p + q : ℕ) * B := by
  refine (M.add_size hg hn ha hb hf hA hB').trans ?_
  rw [← add_mul, ← mul_assoc, ← min_mul_of_nonneg _ _ hB, ← add_mul]
  exact mul_le_mul_of_nonneg_right (growth_step_nat hpq hqp) hB

/-- A sum of `n ≤ 2⁶⁴` doubles of magnitude at most `B` is at most `growth n · B`. -/
theorem StdModel.FitSum.growth_size (hg : M.Grid) (hn : M.Nearest) {B : ℝ} (hB : 0 ≤ B)
    {xs : List ℝ} {s : ℝ} (h : M.FitSum xs s) :
    (∀ x ∈ xs, |x| ≤ B) → xs.length ≤ 2 ^ 64 → |s| ≤ growth xs.length * B := by
  induction h with
  | nil => intro _ _; simp [growth_zero]
  | @leaf x _ _ =>
    intro hx _
    have h1 : (1 : ℝ) ≤ growth 1 := le_growth zero_le_one
    simpa using (hx x (by simp)).trans (le_mul_of_one_le_left hB h1)
  | @node zs xs ys a b hp ha hb hf iha ihb =>
    intro hx hl
    have hlen : zs.length = xs.length + ys.length := by rw [hp.length_eq, List.length_append]
    have ha' := iha (fun x h => hx x (hp.symm.subset (by simp [h]))) (by omega)
    have hb' := ihb (fun x h => hx x (hp.symm.subset (by simp [h]))) (by omega)
    rw [hlen]
    rcases Nat.le_total ys.length xs.length with hle | hle
    · exact M.node_size hg hn hB (ha.dbl hg) (hb.dbl hg).2 hf ha' hb' hle (by omega)
    · rw [add_comm a b, Nat.add_comm]
      exact M.node_size hg hn hB (hb.dbl hg) (ha.dbl hg).2 (by rwa [add_comm]) hb' ha' hle
        (by omega)
  | @const k x h1 h2 hf =>
    intro hx hl
    rw [List.length_replicate] at hl ⊢
    rcases Nat.eq_zero_or_pos k with rfl | hk
    · simp [M.zero, growth_zero]
    have hk1 : (1 : ℝ) ≤ k := by exact_mod_cast hk
    have hxB := hx x (List.mem_replicate.mpr ⟨by omega, rfl⟩)
    have hkx : |(k : ℝ) * x| ≤ k * B := by rw [abs_mul, Nat.abs_cast]; gcongr
    have hu := u_pos
    -- `fl` adds at most `u`, and the growth of `k` values holds it.
    have hr : |M.fl (k * x)| ≤ (1 + u) * (k * B) := by
      rcases hf with hf | hf
      · have e := hg.rel _ (h2.nat_mul k) hf
        have := abs_add_le (M.fl (k * x) - k * x) (k * x)
        rw [sub_add_cancel] at this
        nlinarith
      · nlinarith [mul_nonneg hu.le (mul_nonneg (by linarith : (0 : ℝ) ≤ k) hB)]
    refine hr.trans ?_
    have hy : (1 : ℝ) / 2 ^ 41 ≤ k / 2 ^ 41 := by gcongr
    have hl : (8 : ℝ) * u ≤ Real.log (1 + k / 2 ^ 41) := by
      have g := log_gain le_rfl (show (0 : ℝ) ≤ 1 / 2 ^ 41 by positivity)
      rw [zero_add, add_zero, Real.log_one, sub_zero] at g
      refine le_trans ?_ (g.trans (Real.log_le_log (by positivity) (by linarith)))
      rw [u_val]; norm_num
    calc (1 + u) * (k * B) = k * (1 + 8 * u / 8) * B := by ring
      _ ≤ growth k * B := by unfold growth; gcongr

/-- **A sum of `n ≤ 2⁶⁴` doubles of magnitude at most `B` is at most `3 · n · B`**, over every tree
of additions (`TreeSum`) none of which overflows. -/
theorem StdModel.FitSum.size (hg : M.Grid) (hn : M.Nearest) {B : ℝ} (hB : 0 ≤ B) {xs : List ℝ}
    {s : ℝ} (h : M.FitSum xs s) (hx : ∀ x ∈ xs, |x| ≤ B) (hl : xs.length ≤ 2 ^ 64) :
    |s| ≤ 3 * xs.length * B := by
  refine (h.growth_size hg hn hB hx hl).trans ?_
  have := growth_le (Nat.cast_nonneg xs.length) (by exact_mod_cast hl)
  have h0 : (0 : ℝ) ≤ xs.length := Nat.cast_nonneg _
  gcongr; linarith

/-- The addition of two sums that did not overflow does not overflow either, where `3 · 2⁶⁴ · B` is
in range and they hold at most `2⁶⁴` values together. -/
theorem StdModel.FitSum.fits_add (hg : M.Grid) (hn : M.Nearest) {B : ℝ} (hB : 0 ≤ B)
    (hmax : 3 * 2 ^ 64 * B ≤ maxFinite) {xs ys : List ℝ} {a b : ℝ} (ha : M.FitSum xs a)
    (hb : M.FitSum ys b) (hx : ∀ x ∈ xs, |x| ≤ B) (hy : ∀ y ∈ ys, |y| ≤ B)
    (hl : xs.length + ys.length ≤ 2 ^ 64) : M.Fits (a + b) := by
  have h1 := ha.size hg hn hB hx (by omega)
  have h2 := hb.size hg hn hB hy (by omega)
  have hl' : (xs.length : ℝ) + ys.length ≤ 2 ^ 64 := by exact_mod_cast hl
  refine .inl ((abs_add_le a b).trans ((add_le_add h1 h2).trans (le_trans ?_ hmax)))
  calc 3 * (xs.length : ℝ) * B + 3 * ys.length * B = 3 * (xs.length + ys.length) * B := by ring
    _ ≤ 3 * 2 ^ 64 * B := by gcongr

/-- **A sum of at most `2⁶⁴` small doubles does not overflow** (ruling 536): where their magnitude is
at most `B` and `3 · 2⁶⁴ · B` is in range, every sum of theirs (`TreeSum`) is a `FitSum`. So the
sizes `FitSum.size` and `FitSum.mean_size` need no check of the sum itself there. -/
theorem StdModel.TreeSum.fitSum (hg : M.Grid) (hn : M.Nearest) {B : ℝ} (hB : 0 ≤ B)
    (hmax : 3 * 2 ^ 64 * B ≤ maxFinite) {xs : List ℝ} {s : ℝ} (h : M.TreeSum xs s) :
    (∀ x ∈ xs, M.fl x = x ∧ OnGrid x) → (∀ x ∈ xs, |x| ≤ B) → xs.length ≤ 2 ^ 64 →
      M.FitSum xs s := by
  induction h with
  | @seq xs ws hp =>
    intro hd hx hl
    rw [← hp.length_eq] at hl
    replace hd := fun w hw => hd w (hp.subset hw)
    replace hx := fun w hw => hx w (hp.subset hw)
    refine .seq hp hd ?_
    -- Each prefix's sum is a `FitSum`, by induction on the prefix.
    have pre : ∀ ys : List ℝ, ys <+: ws → M.FitSum ys (M.sum ys) := by
      intro ys
      induction ys using List.reverseRecOn with
      | nil => exact fun _ => .nil
      | append_singleton ys y ih =>
        intro hz
        have hs := hz.subset
        have hl' := hz.length_le
        rw [List.length_append] at hl'
        have hy := hd y (hs (by simp))
        have e : M.sum (ys ++ [y]) = M.fl (M.sum ys + y) := by
          simp [StdModel.sum, StdModel.sumFrom, StdModel.add]
        have h1 := ih ((List.prefix_append _ _).trans hz)
        have h2 : M.FitSum [y] y := .leaf hy.1 hy.2
        rw [e]
        exact .node (List.Perm.refl _) h1 h2
          (h1.fits_add hg hn hB hmax h2 (fun x hm => hx x (hs (by simp [hm])))
            (fun x hm => hx x (hs (by simp_all))) (by omega))
    intro ys y hz
    have hs := hz.subset
    have hl' := hz.length_le
    rw [List.length_append] at hl'
    have hy := hd y (hs (by simp))
    exact (pre ys ((List.prefix_append _ _).trans hz)).fits_add hg hn hB hmax (.leaf hy.1 hy.2)
      (fun x hm => hx x (hs (by simp [hm]))) (fun x hm => hx x (hs (by simp_all))) (by omega)
  | @split zs xs ys a b hp _ _ iha ihb =>
    intro hd hx hl
    have hlen : zs.length = xs.length + ys.length := by rw [hp.length_eq, List.length_append]
    have l : ∀ x ∈ xs, x ∈ zs := fun x h => hp.symm.subset (by simp [h])
    have r : ∀ x ∈ ys, x ∈ zs := fun x h => hp.symm.subset (by simp [h])
    have ha := iha (fun x h => hd x (l x h)) (fun x h => hx x (l x h)) (by omega)
    have hb := ihb (fun x h => hd x (r x h)) (fun x h => hx x (r x h)) (by omega)
    exact .node hp ha hb (ha.fits_add hg hn hB hmax hb (fun x h => hx x (l x h))
      (fun x h => hx x (r x h)) (by omega))
  | const k x =>
    intro hd hx hl
    rw [List.length_replicate] at hl
    rcases Nat.eq_zero_or_pos k with rfl | hk
    · -- No copy: `x` is no value of the sum, which is `0`.
      simpa [M.zero] using StdModel.FitSum.nil (M := M)
    have hm : x ∈ List.replicate k x := List.mem_replicate.mpr ⟨by omega, rfl⟩
    refine .const k (hd x hm).1 (hd x hm).2 (.inl (le_trans ?_ hmax))
    have hk' : (k : ℝ) ≤ 2 ^ 64 := by exact_mod_cast hl
    have hxB := hx x hm
    rw [abs_mul, Nat.abs_cast]
    calc (k : ℝ) * |x| ≤ 2 ^ 64 * B := by gcongr
      _ ≤ 3 * 2 ^ 64 * B := by nlinarith

/-- Values that fit an integer type or a `DECIMAL(38, s)` are below `2¹²⁸`, far inside
`TreeSum.fitSum`'s bound. -/
theorem three_mul_two_pow_le : 3 * 2 ^ 64 * (2 : ℝ) ^ 128 ≤ maxFinite :=
  (show 3 * 2 ^ 64 * (2 : ℝ) ^ 128 ≤ 2 ^ 200 by norm_num).trans
    ((pow_le_pow_right₀ (by norm_num : (1 : ℝ) ≤ 2) (by norm_num : 200 ≤ 1023)).trans fpFacts.max_ge)

/-- **A mean of `n ≤ 2⁶⁴` doubles of magnitude at most `B` is at most `3 · B`**, up to half the
least positive double: the rounded sum over the count as a double. The quotient is no multiple of
`2⁻¹⁰⁷⁴`, so it may underflow, which `u · tiny` covers. -/
theorem StdModel.FitSum.mean_size (hg : M.Grid) (hn : M.Nearest) {B : ℝ} (hB : 0 ≤ B)
    {xs : List ℝ} {s : ℝ} (h : M.FitSum xs s) (hne : xs ≠ []) (hx : ∀ x ∈ xs, |x| ≤ B)
    (hl : xs.length ≤ 2 ^ 64) (hf : M.Fits (s / M.fl xs.length)) :
    |M.fl (s / M.fl xs.length)| ≤ 3 * B + u * tiny := by
  obtain ⟨hu, hu1, ht, -, hmax⟩ := fpFacts
  have hs := h.growth_size hg hn hB hx hl
  have hn1 : (1 : ℝ) ≤ xs.length := by exact_mod_cast List.length_pos_iff.mpr hne
  have hn2 : (xs.length : ℝ) ≤ 2 ^ 64 := by exact_mod_cast hl
  have hc := (abs_le.mp (hg.rel _ (onGrid_nat xs.length) (by
    rw [Nat.abs_cast]
    exact (hn2.trans (pow_le_pow_right₀ (by norm_num) (by norm_num))).trans hmax))).1
  rw [Nat.abs_cast] at hc
  have hsz := growth_le (Nat.cast_nonneg xs.length) hn2
  generalize (xs.length : ℝ) = n at *
  generalize M.fl n = m at *
  -- The count as a double is at least `(1 - u) · n`.
  have hm : 0.9999 * n ≤ m := by
    have : u * n ≤ 0.0001 * n := by gcongr; exact hu1.trans (by norm_num)
    linarith
  have hm0 : 0 < m := by linarith
  have hq : |s / m| ≤ 2.9933 * B := by
    rw [abs_div, abs_of_pos hm0, div_le_iff₀ hm0]
    calc |s| ≤ 2.9929 * n * B := hs.trans (by gcongr)
      _ ≤ 2.9933 * B * (0.9999 * n) := by nlinarith [mul_nonneg hB (by linarith : (0 : ℝ) ≤ n)]
      _ ≤ 2.9933 * B * m := by gcongr
  have ht0 : 0 ≤ u * tiny := by positivity
  rcases hf with hf | hf
  · have e := M.err _ hf
    have := abs_add_le (M.fl (s / m) - s / m) (s / m)
    rw [sub_add_cancel] at this
    have h2 : u * |s / m| ≤ 0.001 * (2.9933 * B) := by
      gcongr; exact hu1.trans (by norm_num)
    linarith
  · linarith

end FloatBounds
