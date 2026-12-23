module

public import FloatBounds.CorrSG
public import FloatBounds.ChanCorr

/-!
# Spark's `VAR`, `STDDEV`, `COVAR` and `CORR` (#5240)

Spark 4.3 (`CentralMomentAgg`, `Covariance`, `Corr`) keeps a count, the means and the co-moments,
as DuckDB does, and differs in two places:

* the variance's update adds `d · (d − d/n)` where DuckDB's adds `d · (x − m')` (`sStep`);
* a merge of the partial states `l` and `r` divides before it multiplies:
  `m = m_l + (Δ/n) · n_r` and `C = C_l + C_r + Δx · (Δy/n) · n_l · n_r` (`sMean`, `sCom`).

**The merges are stages.** An aggregate starts from the empty state and merges the partial states
that reach it one after the other, so a run is a left fold (`SVRun`). A partial state may itself be
the result of a stage, which nests. Where `Δ/n` is subnormal it loses up to `u · tiny`, and the
count multiplies the loss. Over a left fold the lost parts stay within `u · n · tiny` of the mean
per stage; over a tree nested to the right they do not, and `COVAR`'s tolerance would be wrong. So
the theorems are about at most 5 nested stages: an update's own loss and 5 stages' fit the
`6 u · n · tiny` the invariants allow a mean (`sMean_err`).

The bounds and their constants are the ones of DuckDB's functions: `core_var_spark`,
`core_cov_spark`, `core_corr_spark`, and against the reference `epsilon_var_spark`,
`epsilon_stddev_spark`, `epsilon_cov_spark`.
-/

@[expose] public section

set_option exponentiation.threshold 2100

namespace FloatBounds

variable (M : StdModel)

/-! ## The merged mean -/

theorem OnGrid.mul_nat {a : ℝ} (n : ℕ) : OnGrid a → OnGrid (a * n)
  | ⟨m, hm⟩ => ⟨m * n, by rw [hm]; push_cast; ring⟩

theorem OnGrid.sub {a b : ℝ} (ha : OnGrid a) (hb : OnGrid b) : OnGrid (a - b) := by
  rw [sub_eq_add_neg]; exact ha.add hb.neg

/-- Spark's merged mean, `m_l + (Δ/n) · n_r` with `Δ = m_r − m_l`. -/
noncomputable def StdModel.sMean (na nb : ℕ) (ma mb : ℝ) : ℝ :=
  M.fl (ma + M.fl (M.fl (M.fl (mb - ma) / ((na : ℝ) + nb)) * nb))

/-- The arithmetic of `sMean_err`: `R` is `n` times the roundings' error, and `c` counts the
right side's stages. -/
theorem smean_arith {N v c Pa Pb a b R t : ℝ} (hN : 1 ≤ N) (hv : 1 ≤ v) (hc : 0 ≤ c)
    (hPa : 0 ≤ Pa) (hPb : 0 ≤ Pb) (ht : 0 ≤ t)
    (fa : N * a ≤ 1.001 * Pa + 1 / 2 ^ 17 * (N * t)) (fb : v * b ≤ 1.001 * Pb + 1 / 2 ^ 17 * (v * t))
    (hR : R ≤ u * (N * a + v * b) + 3.02 * u * (v * a + v * b) + u * ((N + v) * v * t)
      + 1 / 2 ^ 19 * u * (v * t)) :
    R + (N * (6 * u * Pa + (c + 1) * u * (N * t)) + v * (6 * u * Pb + c * u * (v * t)))
      ≤ (N + v) * (6 * u * (Pa + Pb) + (c + 1) * u * ((N + v) * t)) := by
  have hu := u_pos
  have a1 : a ≤ 1.001 * Pa + 1 / 2 ^ 17 * t := by
    by_contra h; push Not at h
    have h1 : 0 < a - 1 / 2 ^ 17 * t := by linarith
    have := mul_le_mul_of_nonneg_right hN h1.le
    linarith
  have hv0 : 0 ≤ v := by linarith
  have va := mul_le_mul_of_nonneg_left a1 (mul_nonneg hu.le hv0)
  have fa' := mul_le_mul_of_nonneg_left fa hu.le
  have fb' := mul_le_mul_of_nonneg_left fb hu.le
  have hut : 0 ≤ u * t := mul_nonneg hu.le ht
  have p1 : 0 ≤ u * Pa * (v - 1) := mul_nonneg (mul_nonneg hu.le hPa) (by linarith)
  have p2 : 0 ≤ u * Pb * (N - 1) := mul_nonneg (mul_nonneg hu.le hPb) (by linarith)
  have p1' : 0 ≤ u * Pa * v := by positivity
  have p2' : 0 ≤ u * Pb * (N - 1 + 1) := mul_nonneg (mul_nonneg hu.le hPb) (by linarith)
  have p3 : 0 ≤ u * t * ((N - 1) * v) := mul_nonneg hut (mul_nonneg (by linarith) hv0)
  have p4 : 0 ≤ u * t * (N * (v - 1)) := mul_nonneg hut (mul_nonneg (by linarith) (by linarith))
  have p5 : 0 ≤ c * (u * t * (N * v)) :=
    mul_nonneg hc (mul_nonneg hut (mul_nonneg (by linarith) hv0))
  have p6 : 0 ≤ u * t * (N * v) := mul_nonneg hut (mul_nonneg (by linarith) hv0)
  nlinarith

set_option maxHeartbeats 1000000 in
/-- **Spark's merged mean**: from means within `6 u P + (c + 1) u n_l tiny` and
`6 u P + c u n_r tiny` of the exact ones, `P` the sum of the absolute values, the merged one is
within `6 u P + (c + 1) u n tiny`, for `c ≤ 5`. -/
theorem StdModel.sMean_err (hg : M.Grid) {na nb : ℕ} (hna : 1 ≤ na) (hnb : 1 ≤ nb)
    (hN : na + nb ≤ 2 ^ 32) {ma mb Ma Mb Pa Pb c : ℝ} (hc : 0 ≤ c) (hc5 : c ≤ 5)
    (ga : OnGrid ma) (gb : OnGrid mb) (hPa : 0 ≤ Pa) (hPb : 0 ≤ Pb) (hPa' : Pa ≤ 2 ^ 432)
    (hPb' : Pb ≤ 2 ^ 432) (hMa : na * |Ma| ≤ Pa) (hMb : nb * |Mb| ≤ Pb)
    (ea : |ma - Ma| ≤ 6 * u * Pa + (c + 1) * u * (na * tiny))
    (eb : |mb - Mb| ≤ 6 * u * Pb + c * u * (nb * tiny)) :
    |M.sMean na nb ma mb - ((na : ℝ) * Ma + nb * Mb) / ((na : ℝ) + nb)|
      ≤ 6 * u * (Pa + Pb) + (c + 1) * u * (((na : ℝ) + nb) * tiny) := by
  obtain ⟨hu, hu', ht, ht1, hmax⟩ := fpFacts
  have hN1 : (1 : ℝ) ≤ na := by exact_mod_cast hna
  have hv1 : (1 : ℝ) ≤ nb := by exact_mod_cast hnb
  have hn32 : (na : ℝ) + nb ≤ 2 ^ 32 := by exact_mod_cast hN
  unfold StdModel.sMean
  have gq := hg.on_grid (M.fl (mb - ma) / ((na : ℝ) + nb))
  have gp := hg.on_grid (M.fl (M.fl (mb - ma) / ((na : ℝ) + nb)) * nb)
  obtain ⟨n, hn⟩ : ∃ n : ℝ, n = (na : ℝ) + nb := ⟨_, rfl⟩
  have gqv := gq.mul_nat nb
  generalize (na : ℝ) = N at *
  generalize (nb : ℝ) = v at *
  rw [← hn] at gq gp gqv ⊢
  have hn0 : 0 < n := by linarith
  have hnu : n * u ≤ 1 / 2 ^ 21 := by
    calc n * u ≤ 2 ^ 32 * (1 / 2 ^ 53) := mul_le_mul (by linarith) hu' hu.le (by norm_num)
      _ = 1 / 2 ^ 21 := by norm_num
  -- the sides' magnitudes
  have side : ∀ {k P X m c' : ℝ}, 1 ≤ k → k ≤ n → 0 ≤ P → c' ≤ 6 → k * |X| ≤ P →
      |m - X| ≤ 6 * u * P + c' * u * (k * tiny) →
      k * |m| ≤ 1.001 * P + 1 / 2 ^ 17 * (k * tiny) := by
    intro k P X m c' hk hkn hP hc' hX he
    have hku : k * u ≤ 1 / 2 ^ 21 := le_trans (mul_le_mul_of_nonneg_right hkn hu.le) hnu
    have h1 : |m| ≤ |X| + (6 * u * P + c' * u * (k * tiny)) := by
      have := abs_sub_abs_le_abs_sub m X; linarith
    have h2 := mul_le_mul_of_nonneg_left h1 (by linarith : 0 ≤ k)
    have h3 := mul_le_mul_of_nonneg_right hku hP
    have hkt : 0 ≤ k * tiny := mul_nonneg (by linarith) ht.le
    have h4 := mul_le_mul_of_nonneg_right hku hkt
    have h5 : c' * (k * u * (k * tiny)) ≤ 6 * (k * u * (k * tiny)) :=
      mul_le_mul_of_nonneg_right hc' (mul_nonneg (mul_nonneg (by linarith) hu.le) hkt)
    linarith
  have fa := side hN1 (by linarith) hPa (by linarith) hMa ea
  have fb := side hv1 (by linarith) hPb (by linarith) hMb eb
  have big : ∀ {k P m : ℝ}, 1 ≤ k → k ≤ n → P ≤ 2 ^ 432 →
      k * |m| ≤ 1.001 * P + 1 / 2 ^ 17 * (k * tiny) → |m| ≤ 2 ^ 433 := by
    intro k P m hk hkn hP h
    have h1 : |m| ≤ k * |m| := le_mul_of_one_le_left (abs_nonneg _) hk
    have h2 : k * tiny ≤ 2 ^ 32 * 1 := mul_le_mul (by linarith) ht1 ht.le (by norm_num)
    linarith
  have hma := big hN1 (by linarith) hPa' fa
  have hmb := big hv1 (by linarith) hPb' fb
  -- the roundings
  obtain ⟨δ, hδ⟩ : ∃ δ, δ = |mb - ma| := ⟨_, rfl⟩
  have hδ0 : 0 ≤ δ := by rw [hδ]; exact abs_nonneg _
  have hδb : δ ≤ 2 ^ 434 := by rw [hδ]; have := abs_sub mb ma; linarith
  have r1 := hg.rel (mb - ma) (gb.sub ga) (by rw [← hδ]; linarith)
  rw [← hδ] at r1
  generalize M.fl (mb - ma) = D at *
  have hD : |D| ≤ (1 + u) * δ := by
    have := abs_sub_abs_le_abs_sub D (mb - ma); rw [← hδ] at this; linarith
  have hDb : |D| ≤ 2 ^ 435 := by
    have := mul_le_mul (by linarith : 1 + u ≤ 2) hδb hδ0 (by norm_num); linarith
  have hDn : |D / n| = |D| / n := by rw [abs_div, abs_of_pos hn0]
  have hDn' : |D| / n ≤ |D| := div_le_self (abs_nonneg _) (by linarith)
  have r2 := M.err (D / n) (by rw [hDn]; linarith)
  rw [hDn] at r2
  generalize M.fl (D / n) = q at *
  have r2' : |n * q - D| ≤ u * |D| + u * (n * tiny) := by
    rw [show n * q - D = n * (q - D / n) by field_simp, abs_mul, abs_of_pos hn0]
    have := mul_le_mul_of_nonneg_left r2 hn0.le
    have e : n * (u * (|D| / n + tiny)) = u * |D| + u * (n * tiny) := by field_simp
    linarith
  have hut : 0 ≤ u * (n * tiny) := by positivity
  have hX : |n * q - (mb - ma)| ≤ (2 * u + u * u) * δ + u * (n * tiny) := by
    rw [show n * q - (mb - ma) = (n * q - D) + (D - (mb - ma)) by ring]
    have := abs_add_le (n * q - D) (D - (mb - ma))
    have := mul_le_mul_of_nonneg_left hD hu.le
    linarith
  have hXa : |n * q| ≤ (1 + 2 * u + u * u) * δ + u * (n * tiny) := by
    have := abs_sub_abs_le_abs_sub (n * q) (mb - ma); rw [← hδ] at this; linarith
  have hv0 : 0 ≤ v := by linarith
  have hqv : n * |q * v| = v * |n * q| := by
    rw [abs_mul, abs_mul, abs_of_pos hn0, abs_of_nonneg hv0]; ring
  have huδ : (1 + 2 * u + u * u) * δ ≤ 2 * δ :=
    mul_le_mul_of_nonneg_right (by nlinarith) hδ0
  have hnt : n * tiny ≤ 2 ^ 32 * 1 := mul_le_mul (by linarith) ht1 ht.le (by norm_num)
  have hunt : u * (n * tiny) ≤ 1 * (2 ^ 32 * 1) :=
    mul_le_mul (by linarith) hnt (by positivity) (by norm_num)
  have hqvb : |q * v| ≤ 2 ^ 468 := by
    have h1 : |q * v| ≤ n * |q * v| := le_mul_of_one_le_left (abs_nonneg _) (by linarith)
    have h2 := mul_le_mul (by linarith : v ≤ 2 ^ 32) (by linarith : |n * q| ≤ 2 ^ 435 + 2 ^ 32)
      (abs_nonneg _) (by norm_num)
    have : (2 : ℝ) ^ 32 * (2 ^ 435 + 2 ^ 32) ≤ 2 ^ 468 := by norm_num
    linarith
  have r3 := hg.rel (q * v) gqv (by linarith)
  generalize M.fl (q * v) = p at *
  have hpb : |p| ≤ 2 ^ 469 := by
    have := abs_sub_abs_le_abs_sub p (q * v)
    have := mul_le_mul_of_nonneg_right (by linarith : u ≤ 1) (abs_nonneg (q * v))
    linarith
  -- `n p` against `n_r Δ`
  obtain ⟨W, hW⟩ : ∃ W, W = 3.01 * u * (v * δ) + (1 + u) * (u * (n * v * tiny)) := ⟨_, rfl⟩
  have hvδ : 0 ≤ v * δ := mul_nonneg hv0 hδ0
  have hnvt : 0 ≤ u * (n * v * tiny) := by positivity
  have hnp : |n * p - v * (mb - ma)| ≤ W := by
    have e : n * p - v * (mb - ma) = n * (p - q * v) + v * (n * q - (mb - ma)) := by ring
    rw [e]
    have h1 := abs_add_le (n * (p - q * v)) (v * (n * q - (mb - ma)))
    rw [abs_mul n, abs_mul v, abs_of_pos hn0, abs_of_nonneg hv0] at h1
    have h2 := mul_le_mul_of_nonneg_left r3 hn0.le
    have h3 := mul_le_mul_of_nonneg_left hX hv0
    have h4 := mul_le_mul_of_nonneg_left hXa (mul_nonneg hu.le hv0)
    have h5 : n * (u * |q * v|) = u * v * |n * q| := by
      rw [show n * (u * |q * v|) = u * (n * |q * v|) by ring, hqv]; ring
    have h6 : (u * (1 + 2 * u + u * u) + (2 * u + u * u)) * (v * δ) ≤ 3.01 * u * (v * δ) :=
      mul_le_mul_of_nonneg_right (by nlinarith) hvδ
    rw [hW]
    linarith
  have hW0 : 0 ≤ W := le_trans (abs_nonneg _) hnp
  obtain ⟨y, hy⟩ : ∃ y, y = N * ma + v * mb := ⟨_, rfl⟩
  have hya : |y| ≤ N * |ma| + v * |mb| := by
    have := abs_add_le (N * ma) (v * mb)
    rw [abs_mul, abs_mul, abs_of_nonneg (by linarith : 0 ≤ N), abs_of_nonneg hv0] at this
    rw [hy]; exact this
  have hz : |n * (ma + p) - y| ≤ W := by
    rw [show n * (ma + p) - y = n * p - v * (mb - ma) by rw [hy, hn]; ring]; exact hnp
  have hza : n * |ma + p| ≤ |y| + W := by
    have := abs_sub_abs_le_abs_sub (n * (ma + p)) y
    rw [abs_mul n, abs_of_pos hn0] at this; linarith
  have r4 := hg.rel (ma + p) (ga.add gp) (by have := abs_add_le ma p; linarith)
  generalize M.fl (ma + p) = m at *
  have hR : |n * m - y| ≤ u * |y| + (1 + u) * W := by
    rw [show n * m - y = n * (m - (ma + p)) + (n * (ma + p) - y) by ring]
    have h1 := abs_add_le (n * (m - (ma + p))) (n * (ma + p) - y)
    rw [abs_mul n, abs_of_pos hn0] at h1
    have h2 := mul_le_mul_of_nonneg_left r4 hn0.le
    have h3 := mul_le_mul_of_nonneg_left hza hu.le
    linarith
  -- in the sides' terms
  have hδab : v * δ ≤ v * |ma| + v * |mb| := by
    have := mul_le_mul_of_nonneg_left (by rw [hδ]; have := abs_sub mb ma; linarith :
      δ ≤ |ma| + |mb|) hv0
    linarith
  have hR' : |n * m - y| ≤ u * (N * |ma| + v * |mb|) + 3.02 * u * (v * |ma| + v * |mb|)
      + u * ((N + v) * v * tiny) + 1 / 2 ^ 19 * u * (v * tiny) := by
    have h1 := mul_le_mul_of_nonneg_left hya hu.le
    have h2 : (1 + u) * (3.01 * u * (v * δ)) ≤ 3.02 * u * (v * δ) := by
      have := mul_le_mul_of_nonneg_right (by linarith : (1 + u) * 3.01 ≤ 3.02)
        (mul_nonneg hu.le hvδ)
      linarith
    have h3 := mul_le_mul_of_nonneg_left hδab (by positivity : 0 ≤ 3.02 * u)
    have h4 : (1 + u) * ((1 + u) * (u * (n * v * tiny)))
        ≤ u * (n * v * tiny) + 1 / 2 ^ 19 * u * (v * tiny) := by
      have hvt : 0 ≤ u * (v * tiny) := by positivity
      have k1 := mul_le_mul_of_nonneg_right hnu hvt
      have k2 := mul_le_mul_of_nonneg_right (by nlinarith : 2 * u + u * u ≤ 3 * u) hnvt
      linarith
    rw [← hn]
    have e : (1 + u) * W = (1 + u) * (3.01 * u * (v * δ))
        + (1 + u) * ((1 + u) * (u * (n * v * tiny))) := by rw [hW]; ring
    linarith
  have key := smean_arith hN1 hv1 hc hPa hPb ht.le fa fb hR'
  have hY : |y - (N * Ma + v * Mb)| ≤ N * (6 * u * Pa + (c + 1) * u * (N * tiny))
      + v * (6 * u * Pb + c * u * (v * tiny)) := by
    rw [show y - (N * Ma + v * Mb) = N * (ma - Ma) + v * (mb - Mb) by rw [hy]; ring]
    have h1 := abs_add_le (N * (ma - Ma)) (v * (mb - Mb))
    rw [abs_mul, abs_mul, abs_of_nonneg (by linarith : 0 ≤ N), abs_of_nonneg hv0] at h1
    have := mul_le_mul_of_nonneg_left ea (by linarith : 0 ≤ N)
    have := mul_le_mul_of_nonneg_left eb hv0
    linarith
  rw [show m - (N * Ma + v * Mb) / n = (n * m - (N * Ma + v * Mb)) / n by field_simp, abs_div,
    abs_of_pos hn0, div_le_iff₀ hn0]
  have h1 := abs_add_le (n * m - y) (y - (N * Ma + v * Mb))
  rw [show n * m - y + (y - (N * Ma + v * Mb)) = n * m - (N * Ma + v * Mb) by ring] at h1
  rw [← hn] at key
  linarith

end FloatBounds

end
