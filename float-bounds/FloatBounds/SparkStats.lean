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

/-! ## The merged co-moment -/

/-- Spark's merged co-moment, `C_l + C_r + Δx · (Δy/n) · n_l · n_r`, from the two rounded
differences. The variance's is `Dx = Dy`. -/
noncomputable def StdModel.sCom (na nb : ℕ) (ca cb Dx Dy : ℝ) : ℝ :=
  M.fl (M.fl (ca + cb) + M.fl (M.fl (M.fl (Dx * M.fl (Dy / ((na : ℝ) + nb))) * na) * nb))

/-- What the underflow of `Δy/n` and of its product, multiplied by the counts, adds to a merge. -/
noncomputable def sUnder (na nb Dx : ℝ) : ℝ :=
  1.01 * u * (|Dx| * (na * nb * tiny)) + 3.1 * u * (na * nb * tiny)

/-- A value within `a + b` of `q` is within `b` of one within `a` of `q`. -/
theorem near_split {x q a b : ℝ} (ha : 0 ≤ a) (hb : 0 ≤ b) (h : |x - q| ≤ a + b) :
    ∃ y, |y - q| ≤ a ∧ |x - y| ≤ b := by
  obtain ⟨h1, h2⟩ := abs_le.mp h
  rcases le_total (x - q) a with h3 | h3
  · rcases le_total (-a) (x - q) with h4 | h4
    · exact ⟨x, abs_le.mpr ⟨h4, h3⟩, by simpa using hb⟩
    · exact ⟨q - a, by rw [show q - a - q = -a by ring, abs_neg, abs_of_nonneg ha],
        abs_le.mpr ⟨by linarith, by linarith⟩⟩
  · exact ⟨q + a, by rw [show q + a - q = a by ring, abs_of_nonneg ha],
      abs_le.mpr ⟨by linarith, by linarith⟩⟩

set_option maxHeartbeats 1000000 in
/-- Spark's `T = Δx · (Δy/n) · n_l · n_r` against `Δx Δy h`: DuckDB's bound (`T_chain2`) and
`sUnder`. -/
theorem StdModel.sT_chain {na nb : ℕ} (hna : 1 ≤ na) (hnb : 1 ≤ nb) (hN : na + nb ≤ 2 ^ 32)
    {Dx Dy : ℝ} (hx : |Dx| ≤ 2 ^ 403) (hy : |Dy| ≤ 2 ^ 403) :
    |M.fl (M.fl (M.fl (Dx * M.fl (Dy / ((na : ℝ) + nb))) * na) * nb)
        - Dx * Dy * ((na : ℝ) * nb / ((na : ℝ) + nb))|
      ≤ 5 * u * (|Dx * Dy| * ((na : ℝ) * nb / ((na : ℝ) + nb))
          + (1 + (na : ℝ) * nb / ((na : ℝ) + nb)) * tiny) + sUnder na nb Dx := by
  obtain ⟨hu, hu', ht, ht1, hmax⟩ := fpFacts
  have hN1 : (1 : ℝ) ≤ na := by exact_mod_cast hna
  have hv1 : (1 : ℝ) ≤ nb := by exact_mod_cast hnb
  have hn32 : (na : ℝ) + nb ≤ 2 ^ 32 := by exact_mod_cast hN
  unfold sUnder
  generalize (na : ℝ) = N at *
  generalize (nb : ℝ) = v at *
  obtain ⟨n, hn⟩ : ∃ n, n = N + v := ⟨_, rfl⟩
  rw [← hn]
  have hn0 : 0 < n := by linarith
  have hn1 : 1 ≤ n := by linarith
  have hx0 := abs_nonneg Dx
  have hy0 := abs_nonneg Dy
  have hu1 : u ≤ 1 := by linarith
  have hYn : |Dy / n| = |Dy| / n := by rw [abs_div, abs_of_pos hn0]
  have hYn' : |Dy| / n ≤ |Dy| := div_le_self hy0 hn1
  have hYn0 : 0 ≤ |Dy| / n := by positivity
  have r0 := M.err (Dy / n) (by rw [hYn]; linarith)
  rw [hYn] at r0
  generalize M.fl (Dy / n) = q at *
  -- the product `Δx · (Δy/n)`
  obtain ⟨Z, hZ⟩ : ∃ Z, Z = Dx * (Dy / n) := ⟨_, rfl⟩
  have hZa : |Z| = |Dx| * (|Dy| / n) := by rw [hZ, abs_mul, hYn]
  have hZ0 := abs_nonneg Z
  have hZb : |Z| ≤ 2 ^ 806 := by
    rw [hZa]
    have := mul_le_mul hx (le_trans hYn' hy) hYn0 (by norm_num)
    have : (2 : ℝ) ^ 403 * 2 ^ 403 = 2 ^ 806 := by norm_num
    linarith
  have hxt : |Dx| * tiny ≤ 2 ^ 403 * 1 := mul_le_mul hx ht1 ht.le (by norm_num)
  have hxt0 : 0 ≤ |Dx| * tiny := by positivity
  have e0 : |Dx * q - Z| ≤ u * |Z| + u * (|Dx| * tiny) := by
    rw [hZ, show Dx * q - Dx * (Dy / n) = Dx * (q - Dy / n) by ring, abs_mul]
    have := mul_le_mul_of_nonneg_left r0 hx0
    rw [← hZ, hZa]; linarith
  have hu1Z : u * |Z| ≤ 1 * |Z| := mul_le_mul_of_nonneg_right hu1 hZ0
  have hu1x : u * (|Dx| * tiny) ≤ 1 * (|Dx| * tiny) := mul_le_mul_of_nonneg_right hu1 hxt0
  have hqa : |Dx * q| ≤ (1 + u) * |Z| + u * (|Dx| * tiny) := by
    have := abs_sub_abs_le_abs_sub (Dx * q) Z; linarith
  have r1 := M.err (Dx * q) (by
    have : (2 : ℝ) ^ 806 * 2 + 2 ^ 403 * 1 ≤ 2 ^ 1023 := by norm_num
    linarith)
  obtain ⟨ε1, hε1⟩ : ∃ ε, ε = (2 * u + u * u) * |Z| + (u + u * u) * (|Dx| * tiny) + u * tiny :=
    ⟨_, rfl⟩
  have e1 : |M.fl (Dx * q) - Z| ≤ ε1 := by
    rw [show M.fl (Dx * q) - Z = (M.fl (Dx * q) - Dx * q) + (Dx * q - Z) by ring]
    have := abs_add_le (M.fl (Dx * q) - Dx * q) (Dx * q - Z)
    have := mul_le_mul_of_nonneg_left hqa hu.le
    rw [hε1]; linarith
  have huu : u * u ≤ u := by nlinarith
  have hε1b : ε1 ≤ 2 ^ 808 := by
    have k1 : (2 * u + u * u) * |Z| ≤ 1 * |Z| := mul_le_mul_of_nonneg_right (by linarith) hZ0
    have k2 : (u + u * u) * (|Dx| * tiny) ≤ 1 * (|Dx| * tiny) :=
      mul_le_mul_of_nonneg_right (by linarith) hxt0
    have k3 : u * tiny ≤ 1 * 1 := mul_le_mul hu1 ht1 ht.le (by norm_num)
    have : (2 : ℝ) ^ 806 + 2 ^ 403 * 1 + 1 * 1 ≤ 2 ^ 808 := by norm_num
    rw [hε1]; linarith
  have hε10 : 0 ≤ ε1 := le_trans (abs_nonneg _) e1
  have hN0 : 0 ≤ N := by linarith
  have hv0 : 0 ≤ v := by linarith
  have scale : ∀ {e E ε c B : ℝ}, |e - E| ≤ ε → 0 ≤ c → c ≤ 2 ^ 32 → |E| ≤ B → ε ≤ B →
      B ≤ 2 ^ 950 → |e * c| ≤ maxFinite := by
    intro e E ε c B he hc hc' hE hε hB
    have h1 : |e| ≤ 2 * B := by have := abs_sub_abs_le_abs_sub e E; linarith
    rw [abs_mul, abs_of_nonneg hc]
    have := mul_le_mul h1 hc' hc (le_trans (abs_nonneg _) h1)
    have : (2 : ℝ) * 2 ^ 950 * 2 ^ 32 ≤ 2 ^ 1023 := by norm_num
    linarith
  have e2 := M.rnd_scale e1 hN0
    (scale (B := 2 ^ 808) e1 hN0 (by linarith) (by linarith) hε1b (by norm_num))
  obtain ⟨ε2, hε2⟩ : ∃ ε, ε = (1 + u) * (N * ε1) + u * (N * |Z|) + u * tiny := ⟨_, rfl⟩
  rw [← hε2] at e2
  have hNZ : |Z * N| ≤ 2 ^ 842 := by
    rw [abs_mul, abs_of_nonneg hN0]
    have := mul_le_mul hZb (by linarith : N ≤ 2 ^ 32) hN0 (by norm_num)
    have : (2 : ℝ) ^ 806 * 2 ^ 32 ≤ 2 ^ 842 := by norm_num
    linarith
  have hε2b : ε2 ≤ 2 ^ 842 := by
    have k1 := mul_le_mul (by linarith : N ≤ 2 ^ 32) hε1b hε10 (by norm_num)
    have k2 := mul_le_mul (by linarith : N ≤ 2 ^ 32) hZb hZ0 (by norm_num)
    have k3 : (1 + u) * (N * ε1) ≤ 2 * (N * ε1) :=
      mul_le_mul_of_nonneg_right (by linarith) (mul_nonneg hN0 hε10)
    have k4 : u * (N * |Z|) ≤ 1 * (N * |Z|) :=
      mul_le_mul_of_nonneg_right hu1 (mul_nonneg hN0 hZ0)
    have k5 : u * tiny ≤ 1 * 1 := mul_le_mul hu1 ht1 ht.le (by norm_num)
    have : 2 * ((2 : ℝ) ^ 32 * 2 ^ 808) + 1 * (2 ^ 32 * 2 ^ 806) + 1 * 1 ≤ 2 ^ 842 := by norm_num
    rw [hε2]; linarith
  have e3 := M.rnd_scale e2 hv0
    (scale (B := 2 ^ 842) e2 hv0 (by linarith) hNZ hε2b (by norm_num))
  have hZh : Z * N * v = Dx * Dy * (N * v / n) := by rw [hZ]; field_simp
  have hZh' : |Z| * (N * v) = |Dx * Dy| * (N * v / n) := by
    rw [hZa, abs_mul]; field_simp
  have hh0 : 0 ≤ N * v / n := by positivity
  rw [hZh] at e3
  refine le_trans e3 ?_
  rw [← hZh', hε2, hε1, show |Z * N| = |Z| * N by rw [abs_mul, abs_of_nonneg hN0]]
  obtain ⟨f4, -, f3, f2⟩ := u_pows
  have hNv : v ≤ N * v := le_mul_of_one_le_left hv0 hN1
  have hNv1 : 1 ≤ N * v := by nlinarith
  have hZN : 0 ≤ u * (|Z| * (N * v)) := by positivity
  have hxN : 0 ≤ u * (|Dx| * (N * v * tiny)) := by positivity
  have hut : 0 ≤ u * tiny := by positivity
  have e : (1 + u) * (v * ((1 + u) * (N * ((2 * u + u * u) * |Z| + (u + u * u) * (|Dx| * tiny)
        + u * tiny)) + u * (N * |Z|) + u * tiny)) + u * (v * (|Z| * N)) + u * tiny
      = ((1 + u) ^ 2 * (2 + u) + (1 + u) + 1) * (u * (|Z| * (N * v)))
        + (1 + u) ^ 3 * (u * (|Dx| * (N * v * tiny)))
        + (1 + u) ^ 2 * (N * v * (u * tiny)) + (1 + u) * (v * (u * tiny)) + u * tiny := by ring
  rw [e]
  have k1 : ((1 + u) ^ 2 * (2 + u) + (1 + u) + 1) * (u * (|Z| * (N * v)))
      ≤ 5 * (u * (|Z| * (N * v))) := by
    apply mul_le_mul_of_nonneg_right _ hZN
    have := mul_le_mul_of_nonneg_right f2 (by linarith : 0 ≤ 2 + u)
    linarith
  have k2 := mul_le_mul_of_nonneg_right f3 hxN
  have k3 := mul_le_mul_of_nonneg_right f2 (by positivity : 0 ≤ N * v * (u * tiny))
  have k4 : (1 + u) * (v * (u * tiny)) ≤ 1.01 * (N * v * (u * tiny)) :=
    mul_le_mul (by linarith) (mul_le_mul_of_nonneg_right hNv hut) (by positivity) (by norm_num)
  have k5 := mul_le_mul_of_nonneg_right hNv1 hut
  have k6 : 0 ≤ 5 * u * ((1 + N * v / n) * tiny) := by positivity
  linarith

set_option maxHeartbeats 1000000 in
/-- Spark's merged co-moment is within `1.001 · sUnder` of one that DuckDB's error analysis covers:
a sum `S₁` of the sides' and a term `T` within `5 u (|Δx Δy| h + (1 + h) tiny)`, each rounded. -/
theorem StdModel.sCom_near {na nb : ℕ} (hna : 1 ≤ na) (hnb : 1 ≤ nb) (hN : na + nb ≤ 2 ^ 32)
    {ca cb Dx Dy : ℝ} (hx : |Dx| ≤ 2 ^ 403) (hy : |Dy| ≤ 2 ^ 403) (hc : |ca + cb| ≤ 2 ^ 902) :
    ∃ S1 T r, |S1 - (ca + cb)| ≤ u * (|ca + cb| + tiny) ∧
      |T - Dx * Dy * ((na : ℝ) * nb / ((na : ℝ) + nb))|
        ≤ 5 * u * (|Dx * Dy| * ((na : ℝ) * nb / ((na : ℝ) + nb))
          + (1 + (na : ℝ) * nb / ((na : ℝ) + nb)) * tiny) ∧
      |r - (S1 + T)| ≤ u * (|S1 + T| + tiny) ∧
      |M.sCom na nb ca cb Dx Dy - r| ≤ 1.001 * sUnder na nb Dx := by
  obtain ⟨hu, hu', ht, ht1, hmax⟩ := fpFacts
  have hN1 : (1 : ℝ) ≤ na := by exact_mod_cast hna
  have hv1 : (1 : ℝ) ≤ nb := by exact_mod_cast hnb
  have hn32 : (na : ℝ) + nb ≤ 2 ^ 32 := by exact_mod_cast hN
  have eT := M.sT_chain hna hnb hN hx hy
  have e1 := M.err (ca + cb) (by linarith)
  unfold StdModel.sCom
  generalize M.fl (M.fl (M.fl (Dx * M.fl (Dy / ((na : ℝ) + nb))) * na) * nb) = T' at eT ⊢
  have hh0 : 0 ≤ (na : ℝ) * nb / ((na : ℝ) + nb) := by positivity
  have hh32 : (na : ℝ) * nb / ((na : ℝ) + nb) ≤ 2 ^ 32 := by
    rw [div_le_iff₀ (by positivity)]
    have := mul_le_mul_of_nonneg_left (by linarith : (nb : ℝ) ≤ 2 ^ 32) (by linarith : 0 ≤ (na : ℝ))
    linarith
  have hτ0 : 0 ≤ sUnder na nb Dx := by unfold sUnder; positivity
  have hnn : (na : ℝ) * nb * tiny ≤ 2 ^ 64 := by
    have h1 := mul_le_mul (by linarith : (na : ℝ) ≤ 2 ^ 32) (by linarith : (nb : ℝ) ≤ 2 ^ 32)
      (by linarith) (by norm_num)
    have := mul_le_mul h1 ht1 ht.le (by norm_num)
    norm_num at this ⊢; linarith
  have hτb : sUnder na nb Dx ≤ 2 ^ 470 := by
    unfold sUnder
    have h0 : 0 ≤ (na : ℝ) * nb * tiny := by positivity
    have h1 := mul_le_mul hx hnn h0 (by norm_num)
    have h2 := mul_le_mul_of_nonneg_right (by linarith : 1.01 * u ≤ 1)
      (mul_nonneg (abs_nonneg Dx) h0)
    have h3 := mul_le_mul_of_nonneg_right (by linarith : 3.1 * u ≤ 1) h0
    have : (2 : ℝ) ^ 403 * 2 ^ 64 + 2 ^ 64 ≤ 2 ^ 470 := by norm_num
    linarith
  generalize sUnder na nb Dx = τ at *
  generalize (na : ℝ) * nb / ((na : ℝ) + nb) = h at *
  obtain ⟨T, hT, hTT⟩ := near_split (by positivity) hτ0 eT
  have hP : |Dx * Dy| * h ≤ 2 ^ 838 := by
    have h1 : |Dx * Dy| ≤ 2 ^ 403 * 2 ^ 403 := by
      rw [abs_mul]; exact mul_le_mul hx hy (abs_nonneg _) (by norm_num)
    have := mul_le_mul h1 hh32 hh0 (by norm_num)
    norm_num at this ⊢; linarith
  have hTb : |T'| ≤ 2 ^ 840 := by
    have h1 := abs_sub_abs_le_abs_sub T' (Dx * Dy * h)
    rw [abs_mul (Dx * Dy) h, abs_of_nonneg hh0] at h1
    have h2 : (1 + h) * tiny ≤ (1 + 2 ^ 32) * 1 := mul_le_mul (by linarith) ht1 ht.le (by norm_num)
    have h3 : 0 ≤ |Dx * Dy| * h + (1 + h) * tiny := by positivity
    have h4 := mul_le_mul_of_nonneg_right (by linarith : 5 * u ≤ 1) h3
    have : (2 : ℝ) ^ 838 * 2 + (1 + 2 ^ 32) * 1 + 2 ^ 470 ≤ 2 ^ 840 := by norm_num
    linarith
  generalize M.fl (ca + cb) = S1 at e1 ⊢
  have hS1 : |S1| ≤ 2 ^ 904 := by
    have := abs_sub_abs_le_abs_sub S1 (ca + cb)
    have : u * (|ca + cb| + tiny) ≤ 1 * (2 ^ 902 + 1) :=
      mul_le_mul (by linarith) (by linarith) (by positivity) (by norm_num)
    have : (2 : ℝ) ^ 902 * 2 + 1 ≤ 2 ^ 904 := by norm_num
    linarith
  have hz : |S1 + T'| ≤ maxFinite := by
    have := abs_add_le S1 T'
    have : (2 : ℝ) ^ 904 + 2 ^ 840 ≤ 2 ^ 1023 := by norm_num
    linarith
  have e2 := M.err (S1 + T') hz
  have hzz : |S1 + T'| ≤ |S1 + T| + τ := by
    have := abs_sub_abs_le_abs_sub (S1 + T') (S1 + T)
    rw [show S1 + T' - (S1 + T) = T' - T by ring] at this; linarith
  have e3 : |M.fl (S1 + T') - (S1 + T)| ≤ u * (|S1 + T| + tiny) + 1.001 * τ := by
    rw [show M.fl (S1 + T') - (S1 + T) = (M.fl (S1 + T') - (S1 + T')) + (T' - T) by ring]
    have := abs_add_le (M.fl (S1 + T') - (S1 + T')) (T' - T)
    have := mul_le_mul_of_nonneg_left hzz hu.le
    have := mul_le_mul_of_nonneg_right (by linarith : u ≤ 0.001) hτ0
    linarith
  obtain ⟨r, hr, hrr⟩ := near_split (by positivity) (by positivity) e3
  exact ⟨S1, T, r, e1, hT, hr, hrr⟩

/-- `sUnder` in the terms of a merge: `X = h |Δ|` for the difference `Δ` that `Dx` rounds, `A` a
magnitude of the other side and `A'` of its own. -/
theorem sUnder_le {na nb Dx Δ A A' : ℝ} (hna : 1 ≤ na) (hnb : 1 ≤ nb)
    (hA : (na + nb) * tiny ≤ A) (hA' : 0 ≤ A') (hD : |Dx - Δ| ≤ 7.1 * u * A' + u * |Δ|) :
    1.001 * sUnder na nb Dx ≤ 1.1 * u * (A * (na * nb / (na + nb) * |Δ|))
      + 8 * u ^ 2 * (na * nb / (na + nb)) * (A * A') + 3.2 * u * (na * nb * tiny) := by
  obtain ⟨hu, hu', ht, -, -⟩ := fpFacts
  obtain ⟨h, hh⟩ : ∃ h, h = na * nb / (na + nb) := ⟨_, rfl⟩
  have hn0 : 0 < na + nb := by linarith
  have hh0 : 0 ≤ h := by rw [hh]; exact div_nonneg (mul_nonneg (by linarith) (by linarith)) hn0.le
  have e : na * nb * tiny = h * ((na + nb) * tiny) := by rw [hh]; field_simp
  have hA0 : 0 ≤ A := le_trans (mul_nonneg hn0.le ht.le) hA
  rw [← hh]
  have h1 : na * nb * tiny ≤ h * A := by rw [e]; exact mul_le_mul_of_nonneg_left hA hh0
  have h0 : 0 ≤ na * nb * tiny := mul_nonneg (mul_nonneg (by linarith) (by linarith)) ht.le
  have h2 : |Dx| ≤ 1.001 * |Δ| + 7.1 * u * A' := by
    have := abs_sub_abs_le_abs_sub Dx Δ
    have := mul_le_mul_of_nonneg_right (by linarith : u ≤ 0.001) (abs_nonneg Δ)
    linarith
  have h3 := mul_le_mul h2 h1 h0 (by positivity)
  have h4 := mul_le_mul_of_nonneg_left h3 hu.le
  have p1 : 0 ≤ u * (|Δ| * (h * A)) := by positivity
  have p2 : 0 ≤ u * (u * A' * (h * A)) := by positivity
  have p3 := mul_nonneg hu.le h0
  unfold sUnder
  linarith

/-- Spark's merge of two states of a variance. With no values on one side it is the other's. -/
noncomputable def StdModel.sMerge (t s : ℕ × ℝ × ℝ) : ℕ × ℝ × ℝ :=
  if t.1 = 0 then s else if s.1 = 0 then t else
    (t.1 + s.1, M.sMean t.1 s.1 t.2.1 s.2.1,
      M.sCom t.1 s.1 t.2.2 s.2.2 (M.fl (s.2.1 - t.2.1)) (M.fl (s.2.1 - t.2.1)))

set_option maxHeartbeats 1000000 in
/-- **Spark's merged co-moment of a variance** is within what a merge may add (`mergeNew`) and the
underflow `3.2 u n_l n_r tiny`. -/
theorem StdModel.sMerge_com {na nb : ℕ} {ma mb Ma Mb Pa Pb Sa Sb Sha Shb Ea Eb : ℝ}
    (hN : na + nb ≤ 2 ^ 32) (sa : MergeSide na ma Ma Pa Sa Sha Ea)
    (sb : MergeSide nb mb Mb Pb Sb Shb Eb) :
    |M.sCom na nb Sha Shb (M.fl (mb - ma)) (M.fl (mb - ma))
        - (Sa + Sb + (Mb - Ma) ^ 2 * ((na : ℝ) * nb / ((na : ℝ) + nb)))|
      ≤ (1 + u) ^ 2 * (Ea + Eb) + mergeNew ((na : ℝ) + nb) (Pa + na * tiny + (Pb + nb * tiny))
          ((na : ℝ) * nb / ((na : ℝ) + nb) * |Mb - Ma|) (Sa + Sb)
          ((Mb - Ma) ^ 2 * ((na : ℝ) * nb / ((na : ℝ) + nb))) ((na : ℝ) * nb / ((na : ℝ) + nb))
        + 3.2 * u * ((na : ℝ) * nb * tiny) := by
  obtain ⟨hu, hu', ht, ht1, hmax⟩ := fpFacts
  have hla := sa.one
  have hlb := sb.one
  have hna1 : (1 : ℝ) ≤ na := by exact_mod_cast hla
  have hnb1 : (1 : ℝ) ≤ nb := by exact_mod_cast hlb
  have hnab : (na : ℝ) + nb ≤ 2 ^ 32 := by exact_mod_cast hN
  have hat : 0 ≤ (na : ℝ) * tiny := by positivity
  have hbt : 0 ≤ (nb : ℝ) * tiny := by positivity
  have hPa := sa.P0
  have hPb := sb.P0
  obtain ⟨-, hmab, hMaA⟩ := mean_mag (A := Pa + na * tiny) hna1 (by linarith) (by linarith)
    sa.Pb (by have := sa.MP; linarith) sa.Mb sa.mean
  obtain ⟨-, hmbb, hMbA⟩ := mean_mag (A := Pb + nb * tiny) hnb1 (by linarith) (by linarith)
    sb.Pb (by have := sb.MP; linarith) sb.Mb sb.mean
  have hdb : |mb - ma| ≤ 2 ^ 402 := by have := abs_sub mb ma; linarith
  have eD := M.err (mb - ma) (by linarith)
  have hD := (M.err_le hdb (by norm_num) (by norm_num)).2
  rw [show (2 : ℝ) * 2 ^ 402 = 2 ^ 403 by norm_num] at hD
  generalize M.fl (mb - ma) = D at *
  have hSS : |Sha + Shb| ≤ 2 ^ 902 := by
    have := abs_add_le Sha Shb
    have := abs_sub_abs_le_abs_sub Sha Sa
    have := abs_sub_abs_le_abs_sub Shb Sb
    have := sa.com; have := sb.com; have := sa.Eb; have := sb.Eb; have := sa.Sb; have := sb.Sb
    rw [abs_of_nonneg sa.S0] at *; rw [abs_of_nonneg sb.S0] at *
    linarith
  obtain ⟨S1, T, r, h1, hT, h2, hr⟩ := M.sCom_near hla hlb hN hD hD hSS
  obtain ⟨A, hA⟩ : ∃ A, A = Pa + na * tiny + (Pb + nb * tiny) := ⟨_, rfl⟩
  have hA0 : 0 ≤ A := by linarith
  have htA : tiny ≤ A := by
    have := mul_le_mul_of_nonneg_right hna1 ht.le; linarith
  have hΔA : |Mb - Ma| ≤ A := by have := abs_sub Mb Ma; linarith
  have h1' : |(mb - ma) - (Mb - Ma)| ≤ 6 * u * A := by
    rw [show (mb - ma) - (Mb - Ma) = (mb - Mb) - (ma - Ma) by ring]
    have := abs_sub (mb - Mb) (ma - Ma); have := sa.mean; have := sb.mean
    rw [hA]; linarith
  have hd := delta_err htA h1' eD
  have hτ := sUnder_le (A := A) (A' := A) hna1 hnb1 (by linarith) hA0 hd
  have hh2 := h_ge_half hla hlb
  rw [← hA]
  generalize (na : ℝ) * nb / ((na : ℝ) + nb) = h at *
  have hh0 : 0 ≤ h := by linarith
  have hs := sq_err hh0 hA0 hΔA hd
  have hX : 0 ≤ h * |Mb - Ma| := by positivity
  have hΔS : 0 ≤ (Mb - Ma) ^ 2 * h := by positivity
  have hQ : |D * D * h - (Mb - Ma) ^ 2 * h| ≤ 14.2 * u * A * (h * |Mb - Ma|)
      + 2 * u * ((Mb - Ma) ^ 2 * h) + 103 * u ^ 2 * h * A ^ 2 := by
    rw [show D * D * h - (Mb - Ma) ^ 2 * h = h * (D ^ 2 - (Mb - Ma) ^ 2) by ring, abs_mul,
      abs_of_nonneg hh0]
    exact hs
  rw [abs_mul_self] at hT
  have hT' := T_err hX hΔS hh0 hA0 hQ hT
  have hc := merge_com sa.S0 sb.S0 hΔS hX hA0 hh0 sa.com sb.com hT' h1 h2
  have htri := abs_add_le (M.sCom na nb Sha Shb D D - r)
    (r - (Sa + Sb + (Mb - Ma) ^ 2 * h))
  rw [show M.sCom na nb Sha Shb D D - r + (r - (Sa + Sb + (Mb - Ma) ^ 2 * h))
    = M.sCom na nb Sha Shb D D - (Sa + Sb + (Mb - Ma) ^ 2 * h) by ring] at htri
  have hSab : 0 ≤ Sa + Sb := add_nonneg sa.S0 sb.S0
  have p1 : 0 ≤ u * (Sa + Sb) := by positivity
  have p2 : 0 ≤ u * ((Mb - Ma) ^ 2 * h) := by positivity
  have p3 := mul_le_mul_of_nonneg_right (by linarith : 1 ≤ (na : ℝ) + nb) p2
  have p4 : 0 ≤ u ^ 2 * h * A ^ 2 := by positivity
  have p5 : 0 ≤ u * A * (h * |Mb - Ma|) := by positivity
  have p6 := mul_le_mul_of_nonneg_right hh2 (mul_nonneg hu.le ht.le)
  have p7 : 0 ≤ u * tiny := by positivity
  unfold mergeNew
  linarith

/-- Spark's constants: the invariant's `8.5` is DuckDB's (`CConst.chan`), and a merge adds up to
`8.5` where DuckDB's adds 7.3, for the underflow of `Δy/n`. -/
def CConst.spark : CConst := ⟨8.5, 8.5, by norm_num, by norm_num, by norm_num⟩

theorem cInvG_spark {G : ℝ} (hG : 0 ≤ G) {ps : List (ℝ × ℝ)} {s : WState} (h : CInv ps s) :
    CInvG CConst.spark G ps s := by
  obtain ⟨h1, h2, h3, Dx, Dy, h4, h5, h6, h7, h8⟩ := h
  exact ⟨h1, h2, h3, Dx, Dy, h4, h5, h6, h7, le_trans h8 (le_add_of_nonneg_right hG)⟩

/-- Spark's merge of two states of a covariance. With no pairs on one side it is the other's. -/
noncomputable def StdModel.sCov (t s : WState) : WState :=
  if t.n = 0 then s else if s.n = 0 then t else
    ⟨t.n + s.n, M.sMean t.n s.n t.mx s.mx, M.sMean t.n s.n t.my s.my,
      M.sCom t.n s.n t.c s.c (M.fl (s.mx - t.mx)) (M.fl (s.my - t.my))⟩

set_option maxHeartbeats 1000000 in
/-- **Spark's merged co-moment of pairs** is within what a merge may add (`cMergeNew`) and the
underflow `3.2 u n_l n_r tiny`. -/
theorem StdModel.sCov_com {na nb : ℕ}
    {mxa mya mxb myb Mxa Mya Mxb Myb Axa Aya Axb Ayb Ca Cb Sha Shb Ea Eb R : ℝ}
    (hN : na + nb ≤ 2 ^ 32) (sa : CMergeSide na mxa mya Mxa Mya Axa Aya Ca Sha Ea)
    (sb : CMergeSide nb mxb myb Mxb Myb Axb Ayb Cb Shb Eb) (hR1 : |Ca| + |Cb| ≤ R)
    (hR2 : |Ca + Cb + (Mxa - Mxb) * (Mya - Myb) * ((na : ℝ) * nb / ((na : ℝ) + nb))| ≤ R)
    (hY : (na : ℝ) * nb / ((na : ℝ) + nb) * (|Mxa - Mxb| * |Mya - Myb|) ≤ R) :
    |M.sCom na nb Sha Shb (M.fl (mxb - mxa)) (M.fl (myb - mya))
        - (Ca + Cb + (Mxa - Mxb) * (Mya - Myb) * ((na : ℝ) * nb / ((na : ℝ) + nb)))|
      ≤ (1 + u) ^ 2 * (Ea + Eb) + cMergeNew CConst.spark ((na : ℝ) + nb)
          ((na : ℝ) * nb / ((na : ℝ) + nb)) (Axa + Axb) (Aya + Ayb) |Mxa - Mxb| |Mya - Myb| R
        + 3.2 * u * ((na : ℝ) * nb * tiny) := by
  obtain ⟨hu, hu', ht, ht1, hmax⟩ := fpFacts
  have hla := sa.one
  have hlb := sb.one
  have hna1 : (1 : ℝ) ≤ na := by exact_mod_cast hla
  have hnb1 : (1 : ℝ) ≤ nb := by exact_mod_cast hlb
  have hnab : (na : ℝ) + nb ≤ 2 ^ 32 := by exact_mod_cast hN
  have hat : 0 ≤ (na : ℝ) * tiny := by positivity
  have hbt : 0 ≤ (nb : ℝ) * tiny := by positivity
  obtain ⟨-, hmxab, hMxaA⟩ := mean_mag hna1 (by linarith) sa.Ax0 sa.Axb
    (by have := sa.MxA; linarith) sa.Mxb sa.ex
  obtain ⟨-, hmxbb, hMxbA⟩ := mean_mag hnb1 (by linarith) sb.Ax0 sb.Axb
    (by have := sb.MxA; linarith) sb.Mxb sb.ex
  obtain ⟨-, hmyab, hMyaA⟩ := mean_mag hna1 (by linarith) sa.Ay0 sa.Ayb
    (by have := sa.MyA; linarith) sa.Myb sa.ey
  obtain ⟨-, hmybb, hMybA⟩ := mean_mag hnb1 (by linarith) sb.Ay0 sb.Ayb
    (by have := sb.MyA; linarith) sb.Myb sb.ey
  have hdx : |mxb - mxa| ≤ 2 ^ 402 := by have := abs_sub mxb mxa; linarith
  have hdy : |myb - mya| ≤ 2 ^ 402 := by have := abs_sub myb mya; linarith
  have eDx := M.err (mxb - mxa) (by linarith)
  have eDy := M.err (myb - mya) (by linarith)
  have hDx := (M.err_le hdx (by norm_num) (by norm_num)).2
  have hDy := (M.err_le hdy (by norm_num) (by norm_num)).2
  rw [show (2 : ℝ) * 2 ^ 402 = 2 ^ 403 by norm_num] at hDx hDy
  generalize M.fl (mxb - mxa) = Dx at *
  generalize M.fl (myb - mya) = Dy at *
  have hSS : |Sha + Shb| ≤ 2 ^ 902 := by
    have := abs_add_le Sha Shb
    have := abs_sub_abs_le_abs_sub Sha Ca
    have := abs_sub_abs_le_abs_sub Shb Cb
    have := sa.com; have := sb.com; have := sa.Eb; have := sb.Eb; have := sa.Cb; have := sb.Cb
    linarith
  obtain ⟨S1, T, r, h1, hT, h2, hr⟩ := M.sCom_near hla hlb hN hDx hDy hSS
  have hAxa := sa.Ax0
  have hAxb := sb.Ax0
  have hAya := sa.Ay0
  have hAyb := sb.Ay0
  have h1t := mul_le_mul_of_nonneg_right hna1 ht.le
  have htx : tiny ≤ Axa + Axb := by have := sa.Axt; linarith
  have hty : tiny ≤ Aya + Ayb := by have := sa.Ayt; linarith
  -- the differences the other way round, as DuckDB takes them
  have ex : |(-Dx) - (mxa - mxb)| ≤ u * (|mxa - mxb| + tiny) := by
    rw [show (-Dx) - (mxa - mxb) = -(Dx - (mxb - mxa)) by ring, abs_neg, abs_sub_comm mxa]
    exact eDx
  have ey : |(-Dy) - (mya - myb)| ≤ u * (|mya - myb| + tiny) := by
    rw [show (-Dy) - (mya - myb) = -(Dy - (myb - mya)) by ring, abs_neg, abs_sub_comm mya]
    exact eDy
  rw [← neg_mul_neg Dx Dy] at hT
  have hd := delta_err (A := Axa + Axb) (Δ := Mxa - Mxb) htx (by
    rw [show (mxa - mxb) - (Mxa - Mxb) = (mxa - Mxa) - (mxb - Mxb) by ring]
    have := abs_sub (mxa - Mxa) (mxb - Mxb); have := sa.ex; have := sb.ex; linarith) ex
  have hτ := sUnder_le (A := Aya + Ayb) (A' := Axa + Axb) hna1 hnb1
    (by have := sa.Ayt; have := sb.Ayt; linarith) (by linarith) hd
  have hτe : sUnder na nb (-Dx) = sUnder na nb Dx := by unfold sUnder; rw [abs_neg]
  rw [hτe] at hτ
  have hh0 : 0 ≤ (na : ℝ) * nb / ((na : ℝ) + nb) := by positivity
  generalize (na : ℝ) * nb / ((na : ℝ) + nb) = h at *
  have hc := cmerge_step_com hh0 hAxa hAxb hAya hAyb htx hty hMxaA hMxbA hMyaA hMybA sa.ex sb.ex
    sa.ey sb.ey ex ey hT (le_trans (abs_add_le _ _) hR1) hR2 hY sa.com sb.com h1 h2
  have htri := abs_add_le (M.sCom na nb Sha Shb Dx Dy - r)
    (r - (Ca + Cb + (Mxa - Mxb) * (Mya - Myb) * h))
  rw [show M.sCom na nb Sha Shb Dx Dy - r + (r - (Ca + Cb + (Mxa - Mxb) * (Mya - Myb) * h))
    = M.sCom na nb Sha Shb Dx Dy - (Ca + Cb + (Mxa - Mxb) * (Mya - Myb) * h) by ring] at htri
  have p1 : 0 ≤ 4 * u * ((na : ℝ) + nb) * (h * (|Mxa - Mxb| * |Mya - Myb|)) := by positivity
  have p2 : 0 ≤ u ^ 2 * h * ((Axa + Axb) * (Aya + Ayb)) := by positivity
  have p3 : 0 ≤ u * ((Axa + Axb) * (h * |Mya - Myb|)) := by positivity
  have p4 : 0 ≤ u * ((Aya + Ayb) * (h * |Mxa - Mxb|)) := by positivity
  unfold cMergeNew CConst.spark
  dsimp only
  linarith

/-! ## A mean over the stages -/

/-- The mean of a run over `xs`: a double within `6 u Σ|x| + c u n tiny` of the exact one, where
`c` counts the updates' own underflow and one more for each stage. -/
def SMean (c : ℝ) (xs : List ℝ) (m : ℝ) : Prop :=
  OnGrid m ∧ |m - mx (dupL xs)| ≤ 6 * u * (xs.map abs).sum + c * u * (xs.length * tiny)

theorem SMean.mono {c c' : ℝ} (hc : c ≤ c') {xs : List ℝ} {m : ℝ} (h : SMean c xs m) :
    SMean c' xs m := by
  have hu := u_pos
  have ht := tiny_pos
  have := mul_le_mul_of_nonneg_right hc (by positivity : 0 ≤ u * (xs.length * tiny))
  exact ⟨h.1, by linarith [h.2]⟩

/-- Up to `c = 6` the mean is within the bound the co-moments' invariants take. -/
theorem SMean.mag {c : ℝ} (hc : c ≤ 6) {xs : List ℝ} {m : ℝ} (h : SMean c xs m) :
    |m - mx (dupL xs)| ≤ 6 * u * mag xs := by
  have := (h.mono hc).2
  rw [mag_eq_sum_abs]; linarith

theorem sum_abs_facts {xs : List ℝ} (hN : xs.length ≤ 2 ^ 32) (hB : ∀ x ∈ xs, |x| ≤ 2 ^ 399) :
    0 ≤ (xs.map abs).sum ∧ (xs.map abs).sum ≤ 2 ^ 432 := by
  refine ⟨List.sum_nonneg fun y hy => ?_, le_trans (sum_abs_le_mag xs) (mag_le_432 hN hB)⟩
  obtain ⟨x, -, rfl⟩ := List.mem_map.mp hy; exact abs_nonneg x

theorem StdModel.sMean_merge (hg : M.Grid) {c : ℝ} (hc : 0 ≤ c) (hc5 : c ≤ 5) {xa xb : List ℝ}
    (ha : xa ≠ []) (hb : xb ≠ []) (hN : xa.length + xb.length ≤ 2 ^ 32)
    (hBa : ∀ x ∈ xa, |x| ≤ 2 ^ 399) (hBb : ∀ x ∈ xb, |x| ≤ 2 ^ 399) {ma mb : ℝ}
    (hma : SMean (c + 1) xa ma) (hmb : SMean c xb mb) :
    SMean (c + 1) (xa ++ xb) (M.sMean xa.length xb.length ma mb) := by
  obtain ⟨hPa, hPa'⟩ := sum_abs_facts (by omega) hBa
  obtain ⟨hPb, hPb'⟩ := sum_abs_facts (by omega) hBb
  refine ⟨hg.on_grid _, ?_⟩
  rw [(exact_merge ha hb).1, List.map_append, List.sum_append, List.length_append, Nat.cast_add]
  exact M.sMean_err hg (List.length_pos_iff.mpr ha) (List.length_pos_iff.mpr hb) hN hc hc5 hma.1
    hmb.1 hPa hPb hPa' hPb' (length_mul_abs_mx_le xa) (length_mul_abs_mx_le xb) hma.2 hmb.2

theorem sMean_one {x : ℝ} (hx : OnGrid x) (c : ℝ) (hc : 0 ≤ c) : SMean c [x] x := by
  have hu := u_pos
  have ht := tiny_pos
  refine ⟨hx, ?_⟩
  rw [show mx (dupL [x]) = x by simp [mx, sx, dupL], sub_self, abs_zero]
  simp only [List.map_cons, List.map_nil, List.sum_cons, List.sum_nil, add_zero]
  positivity

/-- An update's new mean is the merge with the one value. -/
theorem StdModel.sMean_snoc (hg : M.Grid) {xs : List ℝ} {x m : ℝ} (hne : xs ≠ [])
    (hN : xs.length + 1 ≤ 2 ^ 32) (hB : ∀ y ∈ xs, |y| ≤ 2 ^ 399) (hx : |x| ≤ 2 ^ 399)
    (hxg : OnGrid x) (hm : SMean 1 xs m) :
    SMean 1 (xs ++ [x]) (M.fl (m + M.fl (M.fl (x - m) / ((xs.length : ℝ) + 1)))) := by
  have h := M.sMean_merge hg (c := 0) le_rfl (by norm_num) hne (List.cons_ne_nil x []) (by simpa)
    hB (by simpa using hx) (by simpa using hm) (sMean_one hxg 0 le_rfl)
  simpa [StdModel.sMean, M.idem] using h

/-! ## Spark's runs of a variance -/

/-- **Spark's update of a variance**, `M₂ + d · (d − d/n)`. -/
noncomputable def StdModel.sStep (s : ℕ × ℝ × ℝ) (x : ℝ) : ℕ × ℝ × ℝ :=
  (s.1 + 1, M.fl (s.2.1 + M.fl (M.fl (x - s.2.1) / ((s.1 : ℝ) + 1))),
    M.fl (s.2.2 + M.fl (M.fl (x - s.2.1)
      * M.fl (M.fl (x - s.2.1) - M.fl (M.fl (x - s.2.1) / ((s.1 : ℝ) + 1))))))

/-- Spark's updates of a variance: `VAR_*`'s own (`sStep`), and `CORR`'s of each side, which is
DuckDB's `d · (x − m')` (`wStep`). -/
def StdModel.SStep (st : ℕ × ℝ × ℝ → ℝ → ℕ × ℝ × ℝ) : Prop := st = M.sStep ∨ st = M.wStep

/-- **Spark's second deviation**, `fl(d − fl(d/n))`, is as near `x − m'` as DuckDB's `fl(x − m̂')`
(`wdev_step`). -/
theorem StdModel.sdev_step {K : ℕ} (hK1 : 1 ≤ K) (hK : K + 1 ≤ 2 ^ 32) {m mh x A : ℝ}
    (hm : |m| * K ≤ A) (hAt : K * tiny ≤ A) (hAb : A ≤ 2 ^ 432) (hx : |x| ≤ 2 ^ 399)
    (hε : |mh - m| ≤ 6 * u * A) :
    |M.fl (M.fl (x - mh) - M.fl (M.fl (x - mh) / ((K : ℝ) + 1)))
        - (x - (m + (x - m) / ((K : ℝ) + 1)))|
      ≤ 8 * u * (A + |x| + tiny) + u * |x - m| := by
  obtain ⟨hu, hu', ht, ht1, hmax⟩ := fpFacts
  obtain ⟨h1, -⟩ := M.wmean_step hK1 hK hm hAt hAb hx hε
  obtain ⟨-, hD, hA'⟩ := wdev_facts hK1 hm hAb hx
  have hkA : ((K : ℝ) + 1) * tiny ≤ A + |x| + tiny := by linarith [abs_nonneg x]
  have hk1 : (1 : ℝ) ≤ K := by exact_mod_cast hK1
  have hk32 : (K : ℝ) + 1 ≤ 2 ^ 32 := by exact_mod_cast hK
  generalize A + |x| + tiny = A' at *
  generalize M.fl (x - mh) = d at *
  obtain ⟨D, hDe⟩ : ∃ D, D = x - m := ⟨_, rfl⟩
  rw [← hDe] at h1 hD ⊢
  obtain ⟨k, hk⟩ : ∃ k, k = (K : ℝ) + 1 := ⟨_, rfl⟩
  rw [← hk] at hkA hk32 ⊢
  have hk2 : 2 ≤ k := by linarith
  have hk0 : 0 < k := by linarith
  have hA0 : 0 ≤ A' := le_trans (abs_nonneg _) hD
  -- the shares `w = 1/k` of the terms
  obtain ⟨w, hw⟩ : ∃ w, w = 1 / k := ⟨_, rfl⟩
  have hw0 : 0 < w := by rw [hw]; positivity
  have hw1 : w ≤ 1 / 2 := by rw [hw, div_le_div_iff₀ hk0 (by norm_num)]; linarith
  have hwk : w * k = 1 := by rw [hw]; field_simp
  have hwt : tiny ≤ w * A' := by
    have := mul_le_mul_of_nonneg_left hkA hw0.le
    rw [← mul_assoc, hwk, one_mul] at this; exact this
  have hwu : 2 ^ 20 * u ≤ w := by
    have h2 : 1 / 2 ^ 32 ≤ w := by
      rw [hw]; exact one_div_le_one_div_of_le hk0 hk32
    have : (2 : ℝ) ^ 20 * (1 / 2 ^ 53) ≤ 1 / 2 ^ 32 := by norm_num
    linarith
  have hD0 := abs_nonneg D
  have hda : |d| ≤ |D| + (7 * u * A' + u * |D|) := by
    have := abs_sub_abs_le_abs_sub d D; linarith
  have huA : 0 ≤ u * A' := by positivity
  have huD := mul_le_mul_of_nonneg_left hD hu.le
  have huA1 : u * A' ≤ 1 / 2 ^ 53 * A' := mul_le_mul_of_nonneg_right hu' hA0
  have hdb : |d| ≤ 2 ^ 434 := by linarith
  have hdk : |d / k| = |d| * w := by rw [abs_div, abs_of_pos hk0, hw]; ring
  have hdw : |d| * w ≤ |d| := mul_le_of_le_one_right (abs_nonneg _) (by linarith)
  have r1 := M.err (d / k) (by rw [hdk]; linarith)
  rw [hdk] at r1
  generalize M.fl (d / k) = q at *
  have hz : |(d - q) - D * (1 - w)| ≤ (7 * u * A' + u * |D|) * (1 - w) + u * (|d| * w + tiny) := by
    have e : (d - q) - D * (1 - w) = (d - D) * (1 - w) - (q - d / k) := by rw [hw]; ring
    rw [e]
    have h2 := abs_sub ((d - D) * (1 - w)) (q - d / k)
    rw [abs_mul, abs_of_nonneg (by linarith : 0 ≤ 1 - w)] at h2
    have := mul_le_mul_of_nonneg_right h1 (by linarith : 0 ≤ 1 - w)
    linarith
  have hza : |d - q| ≤ |d| * (1 - w) + u * (|d| * w + tiny) := by
    have e : d - q = d * (1 - w) - (q - d / k) := by rw [hw]; ring
    rw [e]
    have h2 := abs_sub (d * (1 - w)) (q - d / k)
    rw [abs_mul, abs_of_nonneg (by linarith : 0 ≤ 1 - w)] at h2
    linarith
  have hd0 := abs_nonneg d
  have hdw1 : |d| * (1 - w) ≤ |d| := mul_le_of_le_one_right hd0 (by linarith)
  have hub : u * (|d| * w + tiny) ≤ 1 * (2 ^ 434 + 1) :=
    mul_le_mul (by linarith) (by linarith) (by positivity) (by norm_num)
  have r2 := M.err (d - q) (by
    have : (2 : ℝ) ^ 434 + 1 * (2 ^ 434 + 1) ≤ 2 ^ 1023 := by norm_num
    linarith)
  rw [show x - (m + D / k) = D * (1 - w) by rw [hw, hDe]; ring]
  rw [show M.fl (d - q) - D * (1 - w) = (M.fl (d - q) - (d - q)) + ((d - q) - D * (1 - w)) by ring]
  refine le_trans (abs_add_le _ _) ?_
  -- first order: `7 u A' (1 − w) + 2 u |D| + 2 u tiny`; the rest is of order `u² A'`
  have s1 := mul_le_mul_of_nonneg_left hza hu.le
  have s2 := mul_le_mul_of_nonneg_left hda hu.le
  have s3 : u * (u * A') ≤ 1 / 2 ^ 20 * (u * (w * A')) := by
    have := mul_le_mul_of_nonneg_right hwu huA
    linarith
  have s4 := mul_le_mul_of_nonneg_left huD hu.le
  have s5 := mul_le_mul_of_nonneg_left hwt hu.le
  have s6 : u * (u * (|d| * w + tiny)) ≤ u * (u * (2 * A')) := by
    apply mul_le_mul_of_nonneg_left _ hu.le
    apply mul_le_mul_of_nonneg_left _ hu.le
    have : |d| * w ≤ |d| * (1 / 2) := mul_le_mul_of_nonneg_left hw1 hd0
    have : w * A' ≤ 1 / 2 * A' := mul_le_mul_of_nonneg_right hw1 hA0
    linarith
  have s7 : 0 ≤ u * |D| * w := by positivity
  have s8 : 0 ≤ u * (w * A') := by positivity
  linarith

variable {M} in
theorem StdModel.SStep.first {st : ℕ × ℝ × ℝ → ℝ → ℕ × ℝ × ℝ} (hst : M.SStep st) {x : ℝ}
    (hx : M.fl x = x) : st (0, 0, 0) x = (1, x, 0) := by
  rcases hst with rfl | rfl
  · simp [StdModel.sStep, hx, M.zero]
  · exact M.wStep_first M.termRound_fl hx

variable {M} in
theorem StdModel.SStep.mean {st : ℕ × ℝ × ℝ → ℝ → ℕ × ℝ × ℝ} (hst : M.SStep st)
    (s : ℕ × ℝ × ℝ) (x : ℝ) :
    (st s x).2.1 = M.fl (s.2.1 + M.fl (M.fl (x - s.2.1) / ((s.1 : ℝ) + 1))) := by
  rcases hst with rfl | rfl <;> rfl

variable {M} in
theorem StdModel.SStep.wInv_snoc {st : ℕ × ℝ × ℝ → ℝ → ℕ × ℝ × ℝ} (hst : M.SStep st)
    {xs : List ℝ} {x : ℝ} (hne : xs ≠ []) (hN : xs.length + 1 ≤ 2 ^ 32)
    (hB : ∀ y ∈ xs, |y| ≤ 2 ^ 399) (hx : |x| ≤ 2 ^ 399) {s : ℕ × ℝ × ℝ} (hs : WInv xs s) :
    WInv (xs ++ [x]) (st s x) := by
  rcases hst with rfl | rfl
  · refine M.wInv_snoc_of M.termRound_fl hne hN hB hx hs ?_
    rw [hs.1]
    exact M.sdev_step (List.length_pos_iff.mpr hne) hN (abs_mx_dupL xs)
      (length_mul_tiny_le_mag xs) (mag_le_432 (by omega) hB) hx hs.2.1
  · exact M.wInv_snoc M.termRound_fl hne hN hB hx hs

/-- **Spark's runs of a variance** over the values `xs`, with `d` nested stages of merges. With no
stage it is a run of updates. A stage starts from the empty state and merges states of the stages
below it, one after the other. -/
inductive StdModel.SVRun (M : StdModel) (st : ℕ × ℝ × ℝ → ℝ → ℕ × ℝ × ℝ) :
    ℕ → List ℝ → ℕ × ℝ × ℝ → Prop
  | nil : StdModel.SVRun M st 0 [] (0, 0, 0)
  | snoc {xs : List ℝ} {s : ℕ × ℝ × ℝ} (x : ℝ) : StdModel.SVRun M st 0 xs s →
      StdModel.SVRun M st 0 (xs ++ [x]) (st s x)
  | start (d : ℕ) : StdModel.SVRun M st (d + 1) [] (0, 0, 0)
  | merge {d : ℕ} {xs ys : List ℝ} {t s : ℕ × ℝ × ℝ} : StdModel.SVRun M st (d + 1) xs t →
      StdModel.SVRun M st d ys s → StdModel.SVRun M st (d + 1) (xs ++ ys) (M.sMerge t s)

variable {M} in
theorem StdModel.SVRun.empty {st : ℕ × ℝ × ℝ → ℝ → ℕ × ℝ × ℝ} {d : ℕ} {xs : List ℝ}
    {s : ℕ × ℝ × ℝ} (h : M.SVRun st d xs s) : xs = [] → s = (0, 0, 0) := by
  induction h with
  | nil => intro _; rfl
  | snoc x _ _ => intro h; simp at h
  | start d => intro _; rfl
  | merge _ _ iht ihs =>
    intro h
    obtain ⟨h1, h2⟩ := List.append_eq_nil_iff.mp h
    rw [iht h1, ihs h2]; simp [StdModel.sMerge]

/-- The underflow of the merges' products by two counts, over a run of `n` values. -/
noncomputable def sG (n : ℕ) : ℝ := 2 * (n : ℝ) ^ 2 * u * tiny

theorem sG_nonneg (n : ℕ) : 0 ≤ sG n := by
  have hu := u_pos
  have ht := tiny_pos
  unfold sG; positivity

theorem sG_le_one {n : ℕ} (hn : n ≤ 2 ^ 32) : sG n ≤ 1 := by
  obtain ⟨hu, hu', ht, -, -⟩ := fpFacts
  have h1 : (n : ℝ) ≤ 2 ^ 32 := by exact_mod_cast hn
  have h2 : (n : ℝ) ^ 2 ≤ (2 ^ 32) ^ 2 := by gcongr
  have ht' : tiny ≤ 1 / 2 ^ 64 := by unfold tiny; norm_num
  have h3 := mul_le_mul h2 ht' ht.le (by norm_num)
  have h4 := mul_le_mul_of_nonneg_left h3 (by linarith : (0 : ℝ) ≤ 2 * u)
  have : (2 : ℝ) * (1 / 2 ^ 53) * ((2 ^ 32) ^ 2 * (1 / 2 ^ 64)) ≤ 1 := by norm_num
  have h5 : 2 * u * (((2 : ℝ) ^ 32) ^ 2 * (1 / 2 ^ 64)) ≤ 2 * (1 / 2 ^ 53) * 1 := by
    have e : ((2 : ℝ) ^ 32) ^ 2 * (1 / 2 ^ 64) = 1 := by norm_num
    rw [e]; linarith
  have : (2 : ℝ) * (1 / 2 ^ 53) * 1 ≤ 1 := by norm_num
  unfold sG
  linarith

theorem sG_merge {a b : ℕ} (ha : 1 ≤ a) (hb : 1 ≤ b) (hN : a + b ≤ 2 ^ 32) :
    (1 + u) ^ 2 * (sG a + sG b) + 3.2 * u * ((a : ℝ) * b * tiny) ≤ sG (a + b) := by
  obtain ⟨hu, hu', ht, -, -⟩ := fpFacts
  have ha1 : (1 : ℝ) ≤ a := by exact_mod_cast ha
  have hb1 : (1 : ℝ) ≤ b := by exact_mod_cast hb
  have hn : (a : ℝ) + b ≤ 2 ^ 32 := by exact_mod_cast hN
  unfold sG
  push_cast
  generalize (a : ℝ) = a at *
  generalize (b : ℝ) = b at *
  have hnu : (a + b) * u ≤ 1 / 2 ^ 21 := by
    calc (a + b) * u ≤ 2 ^ 32 * (1 / 2 ^ 53) := mul_le_mul hn hu' hu.le (by norm_num)
      _ = 1 / 2 ^ 21 := by norm_num
  have hab : a + b ≤ 2 * (a * b) := by nlinarith
  have h1 : ((1 + u) ^ 2 - 1) * (a ^ 2 + b ^ 2) ≤ 0.1 * (a * b) := by
    have k1 : (1 + u) ^ 2 - 1 ≤ 3 * u := by nlinarith
    have k2 : a ^ 2 + b ^ 2 ≤ (a + b) * (a + b) := by nlinarith
    have k3 := mul_le_mul k1 k2 (by positivity) (by positivity)
    have k4 := mul_le_mul_of_nonneg_right hnu (by linarith : 0 ≤ a + b)
    linarith
  have h2 := mul_le_mul_of_nonneg_right h1 (by positivity : 0 ≤ 2 * (u * tiny))
  have h3 : 0 ≤ a * b * (u * tiny) := by
    have : 0 ≤ a * b := mul_nonneg (by linarith) (by linarith)
    positivity
  linarith

variable {M} in
/-- **Every run of at most 5 stages keeps the tree invariant**, for `n ≤ 2³²` doubles at most
`2³⁹⁹` in magnitude. -/
theorem StdModel.SVRun.inv (hg : M.Grid) {st : ℕ × ℝ × ℝ → ℝ → ℕ × ℝ × ℝ} (hst : M.SStep st)
    {d : ℕ} {xs : List ℝ} {s : ℕ × ℝ × ℝ} (h : M.SVRun st d xs s) :
    d ≤ 5 → xs ≠ [] → xs.length ≤ 2 ^ 32 → (∀ x ∈ xs, |x| ≤ 2 ^ 399) →
      (∀ x ∈ xs, OnGrid x ∧ M.fl x = x) →
      (d = 0 → WInv xs s) ∧ TInvG (sG xs.length) xs s ∧ SMean ((d : ℝ) + 1) xs s.2.1 := by
  have weak : ∀ {xs : List ℝ} {s : ℕ × ℝ × ℝ}, WInv xs s → TInvG (sG xs.length) xs s := by
    intro xs s h
    obtain ⟨h1, h2, D, h3, h4, h5⟩ := tInv_of_wInv h
    exact ⟨h1, h2, D, h3, h4, le_trans h5 (le_add_of_nonneg_right (sG_nonneg _))⟩
  induction h with
  | nil => intro _ hne; exact absurd rfl hne
  | start d => intro _ hne; exact absurd rfl hne
  | @snoc ys s x hs ih =>
    intro _ _ hN hB hx
    obtain ⟨hxg, hxf⟩ := hx x (by simp)
    simp only [List.length_append, List.length_singleton] at hN
    rcases eq_or_ne ys [] with rfl | hys
    · rw [hs.empty rfl, hst.first hxf]
      have hw : WInv [x] (1, x, 0) := by
        have := M.wInv_one M.termRound_fl hxf
        rwa [M.wStep_first M.termRound_fl hxf] at this
      exact ⟨fun _ => hw, weak hw, sMean_one hxg _ (by norm_num)⟩
    · obtain ⟨hw, -, hm⟩ := ih (by norm_num) hys (by omega) (fun y hy => hB y (by simp [hy]))
        fun y hy => hx y (by simp [hy])
      have hBy : ∀ y ∈ ys, |y| ≤ 2 ^ 399 := fun y hy => hB y (by simp [hy])
      have hw' := hst.wInv_snoc hys hN hBy (hB x (by simp)) (hw rfl)
      refine ⟨fun _ => hw', weak hw', ?_⟩
      rw [hst.mean, (hw rfl).1]
      simp only [Nat.cast_zero, zero_add] at hm ⊢
      exact M.sMean_snoc hg hys hN hBy (hB x (by simp)) hxg hm
  | @merge d xa xb t s ht hs iht ihs =>
    intro hd hne hN hB hx
    refine ⟨fun h => absurd h (by omega), ?_⟩
    simp only [List.length_append, List.mem_append] at hN hB hx
    have hd5 : (d : ℝ) + 1 ≤ 5 := by exact_mod_cast hd
    rcases eq_or_ne xa [] with rfl | ha
    · have hb : xb ≠ [] := by simpa using hne
      obtain ⟨-, h1, h2⟩ := ihs (by omega) hb (by omega) (fun y hy => hB y (Or.inr hy))
        fun y hy => hx y (Or.inr hy)
      rw [ht.empty rfl, show M.sMerge (0, 0, 0) s = s by simp [StdModel.sMerge], List.nil_append]
      exact ⟨h1, h2.mono (by push_cast; linarith)⟩
    obtain ⟨-, a1, a2⟩ := iht hd ha (by omega) (fun y hy => hB y (Or.inl hy))
      fun y hy => hx y (Or.inl hy)
    have hla : 1 ≤ xa.length := List.length_pos_iff.mpr ha
    have hta : t.1 ≠ 0 := by rw [a1.1]; omega
    rcases eq_or_ne xb [] with rfl | hb
    · rw [hs.empty rfl, show M.sMerge t (0, 0, 0) = t by simp [StdModel.sMerge, hta],
        List.append_nil]
      exact ⟨a1, a2⟩
    obtain ⟨-, b1, b2⟩ := ihs (by omega) hb (by omega) (fun y hy => hB y (Or.inr hy))
      fun y hy => hx y (Or.inr hy)
    have hlb : 1 ≤ xb.length := List.length_pos_iff.mpr hb
    have hsb : s.1 ≠ 0 := by rw [b1.1]; omega
    have hBa : ∀ y ∈ xa, |y| ≤ 2 ^ 399 := fun y hy => hB y (Or.inl hy)
    have hBb : ∀ y ∈ xb, |y| ≤ 2 ^ 399 := fun y hy => hB y (Or.inr hy)
    have hm : SMean ((d : ℝ) + 1 + 1) (xa ++ xb)
        (M.sMean xa.length xb.length t.2.1 s.2.1) :=
      M.sMean_merge hg (by positivity) hd5 ha hb hN hBa hBb (by push_cast at a2; exact a2) b2
    have e : M.sMerge t s = (xa.length + xb.length, M.sMean xa.length xb.length t.2.1 s.2.1,
        M.sCom xa.length xb.length t.2.2 s.2.2 (M.fl (s.2.1 - t.2.1)) (M.fl (s.2.1 - t.2.1))) := by
      rw [StdModel.sMerge, ite_eq_right hta, ite_eq_right hsb, a1.1, b1.1]
    rw [e]
    refine ⟨?_, by push_cast; exact hm⟩
    rw [List.length_append]
    exact tInvG_merge (sG_le_one (by omega)) (sG_le_one (by omega)) (sG_merge hla hlb hN) ha hb hN
      hBa hBb a1 b1 rfl (hm.mag (by linarith)) fun ea eb => M.sMerge_com hN ea eb

variable {M} in
/-- **Every run's co-moment is `≥ 0`**: `d` and `d − d/n` have one sign, as rounding is monotone. -/
theorem StdModel.SVRun.nonneg (hmo : M.Mono) {d : ℕ} {xs : List ℝ} {s : ℕ × ℝ × ℝ}
    (h : M.SVRun M.sStep d xs s) : 0 ≤ s.2.2 := by
  induction h with
  | nil => exact le_rfl
  | start d => exact le_rfl
  | @snoc ys s x _ ih =>
    refine M.nonneg _ (add_nonneg ih (M.nonneg _ ?_))
    have hk : (1 : ℝ) ≤ (s.1 : ℝ) + 1 := by linarith [(Nat.cast_nonneg s.1 : (0 : ℝ) ≤ s.1)]
    have hid := M.idem (x - s.2.1)
    generalize M.fl (x - s.2.1) = d at hid ⊢
    rcases le_total 0 d with hd | hd
    · have := hmo.mono _ _ (div_le_self hd hk)
      rw [hid] at this
      exact mul_nonneg hd (M.nonneg _ (by linarith))
    · have h1 : d ≤ d / ((s.1 : ℝ) + 1) := by
        have := div_le_self (neg_nonneg.mpr hd) hk
        rw [neg_div] at this; linarith
      have := hmo.mono _ _ h1
      rw [hid] at this
      exact mul_nonneg_of_nonpos_of_nonpos hd (M.nonpos _ (by linarith))
  | merge _ _ iht ihs =>
    unfold StdModel.sMerge
    split
    · exact ihs
    split
    · exact iht
    refine M.nonneg _ (add_nonneg (M.nonneg _ (add_nonneg iht ihs)) (M.nonneg _ (mul_nonneg
      (M.nonneg _ (mul_nonneg (M.nonneg _ ?_) (Nat.cast_nonneg _))) (Nat.cast_nonneg _))))
    generalize M.fl _ = D
    rcases le_total 0 D with hD | hD
    · exact mul_nonneg hD (M.nonneg _ (div_nonneg hD (by positivity)))
    · exact mul_nonneg_of_nonpos_of_nonpos hD
        (M.nonpos _ (div_nonpos_of_nonpos_of_nonneg hD (by positivity)))

variable {M} in
/-- **Spark's co-moment of a variance, to first order in the spread.** -/
theorem StdModel.SVRun.near (hg : M.Grid) {st : ℕ × ℝ × ℝ → ℝ → ℕ × ℝ × ℝ} (hst : M.SStep st)
    {k : ℕ} (hk : k ≤ 5) {xs : List ℝ} {s : ℕ × ℝ × ℝ} (h : M.SVRun st k xs s) (hne : xs ≠ [])
    (hN : xs.length ≤ 2 ^ 32) (hB : ∀ x ∈ xs, |x| ≤ 2 ^ 398)
    (hx : ∀ x ∈ xs, OnGrid x ∧ M.fl x = x) : VarNear xs s.2.2 :=
  .of le_rfl (TInvG.rel hne hN
    (h.inv hg hst hk hne hN (fun x h => le_trans (hB x h) (by norm_num)) hx).2.1)

/-- An engine's `a` within `T` of the exact `e`, against the reference's `v`, which rounds `e`. -/
theorem near_ref {a e v T : ℝ} (h : |a - e| ≤ T) (hv : |v - e| ≤ u * |e|) :
    |a - v| ≤ T + u * |e| := by
  rw [show a - v = (a - e) - (v - e) by ring]
  have := abs_sub (a - e) (v - e); linarith

/-- **Spark's `VAR_*`** (`varOf_props` of the reference, for Spark's algorithm): a run of at most 5
stages, `fl(M₂ / d)`, is `≥ 0` and within `varTol` of `S / d`, for every `r ≥ √(Q' S)`. -/
theorem StdModel.core_var_spark (hg : M.Grid) (hmo : M.Mono) {k : ℕ} (hk : k ≤ 5) {xs : List ℝ}
    {s : ℕ × ℝ × ℝ} (h : M.SVRun M.sStep k xs s) (hne : xs ≠ []) (hN : xs.length ≤ 2 ^ 32)
    (hB : ∀ x ∈ xs, |x| ≤ 2 ^ 398) (hx : ∀ x ∈ xs, OnGrid x ∧ M.fl x = x)
    {d : ℕ} (hd1 : 1 ≤ d) (hdn : d ≤ xs.length)
    {r : ℝ} (hr : √((xs.map fun x => (|x| + tiny) ^ 2).sum) * √(comoment (dupL xs)) ≤ r) :
    0 ≤ M.fl (s.2.2 / d) ∧
      |M.fl (s.2.2 / d) - comoment (dupL xs) / d|
        ≤ varTol xs.length d r (xs.map fun x => (|x| + tiny) ^ 2).sum :=
  ⟨M.nonneg _ (div_nonneg (h.nonneg hmo) (by positivity)),
    M.var_of_rel hne hN hB (h.near hg (.inl rfl) hk hne hN hB hx) hd1 hdn hr⟩

/-- **`"abs"` of Spark's `VAR_*` against the reference (D30)** (`epsilon_var_cr`). -/
theorem StdModel.epsilon_var_spark (hg : M.Grid) (hmo : M.Mono) {k : ℕ} (hk : k ≤ 5) {xs : List ℝ}
    {s : ℕ × ℝ × ℝ} (h : M.SVRun M.sStep k xs s) (hne : xs ≠ []) (hN : xs.length ≤ 2 ^ 32)
    (hB : ∀ x ∈ xs, |x| ≤ 2 ^ 398) (hx : ∀ x ∈ xs, OnGrid x ∧ M.fl x = x)
    {d : ℕ} (hd1 : 1 ≤ d) (hdn : d ≤ xs.length)
    {r : ℝ} (hr : √((xs.map fun x => (|x| + tiny) ^ 2).sum) * √(comoment (dupL xs)) ≤ r)
    {v : ℝ} (hv : |v - comoment (dupL xs) / d| ≤ u * |comoment (dupL xs) / d|) :
    |M.fl (s.2.2 / d) - v|
      ≤ varTol xs.length d r (xs.map fun x => (|x| + tiny) ^ 2).sum
        + u * |comoment (dupL xs) / d| :=
  near_ref (M.core_var_spark hg hmo hk h hne hN hB hx hd1 hdn hr).2 hv

/-- **`"abs"` of Spark's `STDDEV_*` against the reference (D30)** (`stddev_of_var`). -/
theorem StdModel.epsilon_stddev_spark (hg : M.Grid) (hmo : M.Mono) {k : ℕ} (hk : k ≤ 5)
    {xs : List ℝ} {s : ℕ × ℝ × ℝ} (h : M.SVRun M.sStep k xs s) (hne : xs ≠ [])
    (hN : xs.length ≤ 2 ^ 32) (hB : ∀ x ∈ xs, |x| ≤ 2 ^ 398)
    (hx : ∀ x ∈ xs, OnGrid x ∧ M.fl x = x) {d : ℕ} (hd1 : 1 ≤ d) (hdn : d ≤ xs.length)
    {r : ℝ} (hr : √((xs.map fun x => (|x| + tiny) ^ 2).sum) * √(comoment (dupL xs)) ≤ r)
    {w : ℝ} (hw : |w - √(comoment (dupL xs) / d)| ≤ u * (√(comoment (dupL xs) / d) + tiny)) :
    |M.fl √(M.fl (s.2.2 / d)) - w|
      ≤ √(varTol xs.length d r (xs.map fun x => (|x| + tiny) ^ 2).sum)
        + u * (√(comoment (dupL xs) / d)
          + √(varTol xs.length d r (xs.map fun x => (|x| + tiny) ^ 2).sum))
        + 2 * u * tiny + u * √(comoment (dupL xs) / d) :=
  M.stddev_of_var hN hB hd1 (M.core_var_spark hg hmo hk h hne hN hB hx hd1 hdn hr).1
    (fun _ hr => (M.core_var_spark hg hmo hk h hne hN hB hx hd1 hdn hr).2) hr hw

/-! ## Spark's covariance -/

/-- **Spark's runs of a covariance** over the pairs `ps`, with `d` nested stages, as `SVRun`: its
update is DuckDB's (`welfordStep`), its merge its own (`sCov`). -/
inductive StdModel.SCRun (M : StdModel) : ℕ → List (ℝ × ℝ) → WState → Prop
  | nil : StdModel.SCRun M 0 [] .empty
  | snoc {ps : List (ℝ × ℝ)} {s : WState} (p : ℝ × ℝ) : StdModel.SCRun M 0 ps s →
      StdModel.SCRun M 0 (ps ++ [p]) (M.welfordStep s p)
  | start (d : ℕ) : StdModel.SCRun M (d + 1) [] .empty
  | merge {d : ℕ} {ps qs : List (ℝ × ℝ)} {t s : WState} : StdModel.SCRun M (d + 1) ps t →
      StdModel.SCRun M d qs s → StdModel.SCRun M (d + 1) (ps ++ qs) (M.sCov t s)

variable {M} in
theorem StdModel.SCRun.empty {d : ℕ} {ps : List (ℝ × ℝ)} {s : WState} (h : M.SCRun d ps s) :
    ps = [] → s = .empty := by
  induction h with
  | nil => intro _; rfl
  | snoc x _ _ => intro h; simp at h
  | start d => intro _; rfl
  | merge _ _ iht ihs =>
    intro h
    obtain ⟨h1, h2⟩ := List.append_eq_nil_iff.mp h
    rw [iht h1, ihs h2]; simp [StdModel.sCov, WState.empty]

variable {M} in
/-- **Every run of at most 5 stages keeps the covariance invariant**, for `n ≤ 2³²` pairs of
doubles at most `2³⁹⁹` in magnitude. -/
theorem StdModel.SCRun.inv (hg : M.Grid) {d : ℕ} {ps : List (ℝ × ℝ)} {s : WState}
    (h : M.SCRun d ps s) :
    d ≤ 5 → ps ≠ [] → ps.length ≤ 2 ^ 32 → Bounded (2 ^ 399) ps →
      (∀ p ∈ ps, (OnGrid p.1 ∧ M.fl p.1 = p.1) ∧ OnGrid p.2 ∧ M.fl p.2 = p.2) →
      (d = 0 → CInv ps s) ∧ CInvG CConst.spark (sG ps.length) ps s ∧
        SMean ((d : ℝ) + 1) (ps.map Prod.fst) s.mx ∧
        SMean ((d : ℝ) + 1) (ps.map Prod.snd) s.my := by
  have bx : ∀ {qs : List (ℝ × ℝ)}, Bounded (2 ^ 399) qs →
      (∀ x ∈ qs.map Prod.fst, |x| ≤ 2 ^ 399) ∧ ∀ y ∈ qs.map Prod.snd, |y| ≤ 2 ^ 399 := by
    intro qs hB
    constructor <;> intro x hx <;> obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hx
    · exact (hB p hp).1
    · exact (hB p hp).2
  have ne : ∀ {qs : List (ℝ × ℝ)} {g : ℝ × ℝ → ℝ}, qs ≠ [] → qs.map g ≠ [] := by
    intro qs g h; simpa using h
  induction h with
  | nil => intro _ hne; exact absurd rfl hne
  | start d => intro _ hne; exact absurd rfl hne
  | @snoc qs s p hs ih =>
    intro _ _ hN hB hx
    obtain ⟨⟨hxg, hxf⟩, hyg, hyf⟩ := hx p (by simp)
    obtain ⟨x, y⟩ := p
    simp only at hxg hxf hyg hyf
    simp only [List.length_append, List.length_singleton] at hN
    have hBq := (Bounded.append.mp hB).1
    have hBp := (Bounded.append.mp hB).2 (x, y) (by simp)
    rcases eq_or_ne qs [] with rfl | hqs
    · rw [hs.empty rfl, show M.welfordStep .empty (x, y) = ⟨1, x, y, 0⟩ from
        M.welfordStep_first M.termRound_fl hxf hyf]
      have hw : CInv [(x, y)] ⟨1, x, y, 0⟩ := by
        have := M.cInv_one M.termRound_fl hxf hyf
        rwa [M.welfordStep_first M.termRound_fl hxf hyf] at this
      exact ⟨fun _ => hw, cInvG_spark (sG_nonneg _) hw, sMean_one hxg _ (by norm_num),
        sMean_one hyg _ (by norm_num)⟩
    · obtain ⟨hw, -, hmx, hmy⟩ := ih (by norm_num) hqs (by omega) hBq
        fun y hy => hx y (by simp [hy])
      have hw' : CInv (qs ++ [(x, y)]) (M.welfordStep s (x, y)) :=
        M.cInv_snoc M.termRound_fl hqs hN hB (hw rfl)
      refine ⟨fun _ => hw', cInvG_spark (sG_nonneg _) hw', ?_, ?_⟩
      · have := M.sMean_snoc hg (ne hqs) (by simpa using hN) (bx hBq).1 hBp.1 hxg
          (by simpa using hmx)
        simpa [StdModel.welfordStep, (hw rfl).1] using this
      · have := M.sMean_snoc hg (ne hqs) (by simpa using hN) (bx hBq).2 hBp.2 hyg
          (by simpa using hmy)
        simpa [StdModel.welfordStep, (hw rfl).1] using this
  | @merge d a b t s ht hs iht ihs =>
    intro hd hne hN hB hx
    refine ⟨fun h => absurd h (by omega), ?_⟩
    simp only [List.length_append, List.mem_append] at hN hx
    have hBa := (Bounded.append.mp hB).1
    have hBb := (Bounded.append.mp hB).2
    have hd5 : (d : ℝ) + 1 ≤ 5 := by exact_mod_cast hd
    rcases eq_or_ne a [] with rfl | ha
    · have hb : b ≠ [] := by simpa using hne
      obtain ⟨-, h1, h2, h3⟩ := ihs (by omega) hb (by omega) hBb fun y hy => hx y (Or.inr hy)
      rw [ht.empty rfl, show M.sCov .empty s = s by simp [StdModel.sCov, WState.empty],
        List.nil_append]
      exact ⟨h1, h2.mono (by push_cast; linarith), h3.mono (by push_cast; linarith)⟩
    obtain ⟨-, a1, a2, a3⟩ := iht hd ha (by omega) hBa fun y hy => hx y (Or.inl hy)
    have hla : 1 ≤ a.length := List.length_pos_iff.mpr ha
    have hta : t.n ≠ 0 := by rw [a1.1]; omega
    rcases eq_or_ne b [] with rfl | hb
    · rw [hs.empty rfl, show M.sCov t .empty = t by simp [StdModel.sCov, WState.empty, hta],
        List.append_nil]
      exact ⟨a1, a2, a3⟩
    obtain ⟨-, b1, b2, b3⟩ := ihs (by omega) hb (by omega) hBb fun y hy => hx y (Or.inr hy)
    have hlb : 1 ≤ b.length := List.length_pos_iff.mpr hb
    have hsb : s.n ≠ 0 := by rw [b1.1]; omega
    push_cast at a2 a3 ⊢
    have hmx := M.sMean_merge hg (by positivity) hd5 (ne ha) (ne hb) (by simpa using hN)
      (bx hBa).1 (bx hBb).1 a2 b2
    have hmy := M.sMean_merge hg (by positivity) hd5 (ne ha) (ne hb) (by simpa using hN)
      (bx hBa).2 (bx hBb).2 a3 b3
    rw [← List.map_append, List.length_map, List.length_map] at hmx hmy
    rw [StdModel.sCov, ite_eq_right hta, ite_eq_right hsb, a1.1, b1.1, List.length_append]
    refine ⟨cInvG_merge (sG_le_one (by omega)) (sG_le_one (by omega)) (sG_merge hla hlb hN) ha hb
      hN hBa hBb a1 b1 rfl ?_ ?_ fun ea eb R h1 h2 h3 => M.sCov_com hN ea eb h1 h2 h3, hmx, hmy⟩
    · have := hmx.mag (by linarith); rwa [mx_dupL_fst] at this
    · have := hmy.mag (by linarith); rwa [mx_dupL_snd] at this

variable {M} in
/-- **Spark's co-moment of pairs, to first order in the spread**, with DuckDB's constant. -/
theorem StdModel.SCRun.near (hg : M.Grid) {k : ℕ} (hk : k ≤ 5) {ps : List (ℝ × ℝ)} {s : WState}
    (h : M.SCRun k ps s) (hne : ps ≠ []) (hN : ps.length ≤ 2 ^ 32) (hB : Bounded (2 ^ 398) ps)
    (hx : ∀ p ∈ ps, (OnGrid p.1 ∧ M.fl p.1 = p.1) ∧ OnGrid p.2 ∧ M.fl p.2 = p.2) :
    CovNear 70 ps s.c := by
  have hc := covRel_of_cInvG (h.inv hg hk hne hN (fun p hp =>
    ⟨le_trans (hB p hp).1 (by norm_num), le_trans (hB p hp).2 (by norm_num)⟩) hx).2.1 hne hN
  refine .of le_rfl (le_trans hc ?_)
  have e : 8.14 * CConst.spark.ad ≤ 70 := by norm_num [CConst.spark]
  have hu := u_pos
  unfold sG
  gcongr

/-- **Spark's `COVAR_*`** (`covOf_props` of the reference, for Spark's algorithm): a run of at most
5 stages, `fl(C / d)`, is within `covTol` of `C / d`, as DuckDB's is (`core_cov_chan`). -/
theorem StdModel.core_cov_spark (hg : M.Grid) {k : ℕ} (hk : k ≤ 5) {ps : List (ℝ × ℝ)} {s : WState}
    (h : M.SCRun k ps s) (hne : ps ≠ []) (hN : ps.length ≤ 2 ^ 32) (hB : Bounded (2 ^ 398) ps)
    (hx : ∀ p ∈ ps, (OnGrid p.1 ∧ M.fl p.1 = p.1) ∧ OnGrid p.2 ∧ M.fl p.2 = p.2)
    {d : ℕ} (hd1 : 1 ≤ d) (hdn : d ≤ ps.length) {r1 r2 rs rq : ℝ}
    (h1 : √((ps.map fun p => (|p.1| + tiny) ^ 2).sum)
      * √(comoment (ps.map fun p => (p.2, p.2))) ≤ r1)
    (h2 : √((ps.map fun p => (|p.2| + tiny) ^ 2).sum)
      * √(comoment (ps.map fun p => (p.1, p.1))) ≤ r2)
    (hs : √(comoment (ps.map fun p => (p.1, p.1)))
      * √(comoment (ps.map fun p => (p.2, p.2))) ≤ rs)
    (hq : √((ps.map fun p => (|p.1| + tiny) ^ 2).sum)
      * √((ps.map fun p => (|p.2| + tiny) ^ 2).sum) ≤ rq) :
    |M.fl (s.c / d) - comoment ps / d| ≤ covTol ps.length d r1 r2 rs rq := by
  have hc := M.core_cov_of (k := 70) (by norm_num) (by norm_num) hne hN hB
    (h.near hg hk hne hN hB hx) hd1 hdn h1 h2 hs hq
  rwa [show (70 : ℝ) + 1 = 71 by norm_num] at hc

/-- **`"abs"` of Spark's `COVAR_*` against the reference (D30)** (`epsilon_cov_cr`). -/
theorem StdModel.epsilon_cov_spark (hg : M.Grid) {k : ℕ} (hk : k ≤ 5) {ps : List (ℝ × ℝ)}
    {s : WState} (h : M.SCRun k ps s) (hne : ps ≠ []) (hN : ps.length ≤ 2 ^ 32)
    (hB : Bounded (2 ^ 398) ps)
    (hx : ∀ p ∈ ps, (OnGrid p.1 ∧ M.fl p.1 = p.1) ∧ OnGrid p.2 ∧ M.fl p.2 = p.2)
    {d : ℕ} (hd1 : 1 ≤ d) (hdn : d ≤ ps.length) {r1 r2 rs rq : ℝ}
    (h1 : √((ps.map fun p => (|p.1| + tiny) ^ 2).sum)
      * √(comoment (ps.map fun p => (p.2, p.2))) ≤ r1)
    (h2 : √((ps.map fun p => (|p.2| + tiny) ^ 2).sum)
      * √(comoment (ps.map fun p => (p.1, p.1))) ≤ r2)
    (hs : √(comoment (ps.map fun p => (p.1, p.1)))
      * √(comoment (ps.map fun p => (p.2, p.2))) ≤ rs)
    (hq : √((ps.map fun p => (|p.1| + tiny) ^ 2).sum)
      * √((ps.map fun p => (|p.2| + tiny) ^ 2).sum) ≤ rq)
    {v : ℝ} (hv : |v - comoment ps / d| ≤ u * |comoment ps / d|) :
    |M.fl (s.c / d) - v| ≤ covTol ps.length d r1 r2 rs rq + u * |comoment ps / d| :=
  near_ref (M.core_cov_spark hg hk h hne hN hB hx hd1 hdn h1 h2 hs hq) hv

/-! ## Spark's `CORR` -/

/-- **Spark's runs of a `CORR`** over the pairs `ps`, with `d` nested stages, on one shared state
(`PearsonCorrelation`: `ck`, `xMk`, `yMk`). Its update is DuckDB's for each co-moment, and its
merge is the variance's and the covariance's, term for term. -/
inductive StdModel.SPRun (M : StdModel) : ℕ → List (ℝ × ℝ) → PState → Prop
  | nil : StdModel.SPRun M 0 [] ⟨0, 0, 0, 0, 0, 0⟩
  | snoc {ps : List (ℝ × ℝ)} {s : PState} (p : ℝ × ℝ) : StdModel.SPRun M 0 ps s →
      StdModel.SPRun M 0 (ps ++ [p]) ⟨s.n + 1, (M.wStep s.xs p.1).2.1, (M.wStep s.ys p.2).2.1,
        (M.wStep s.xs p.1).2.2, (M.welfordStep s.cov p).c, (M.wStep s.ys p.2).2.2⟩
  | start (d : ℕ) : StdModel.SPRun M (d + 1) [] ⟨0, 0, 0, 0, 0, 0⟩
  | merge {d : ℕ} {ps qs : List (ℝ × ℝ)} {t s : PState} : StdModel.SPRun M (d + 1) ps t →
      StdModel.SPRun M d qs s → StdModel.SPRun M (d + 1) (ps ++ qs)
        (if t.n = 0 then s else if s.n = 0 then t else
          ⟨t.n + s.n, M.sMean t.n s.n t.mx s.mx, M.sMean t.n s.n t.my s.my,
            (M.sMerge t.xs s.xs).2.2, (M.sCov t.cov s.cov).c, (M.sMerge t.ys s.ys).2.2⟩)

variable {M} in
/-- A state of Spark's `CORR` is a variance's on each side and a covariance's. -/
theorem StdModel.SPRun.proj {d : ℕ} {ps : List (ℝ × ℝ)} {s : PState} (h : M.SPRun d ps s) :
    M.SVRun M.wStep d (ps.map Prod.fst) s.xs ∧ M.SVRun M.wStep d (ps.map Prod.snd) s.ys ∧
      M.SCRun d ps s.cov := by
  induction h with
  | nil => exact ⟨.nil, .nil, .nil⟩
  | start d => exact ⟨.start d, .start d, .start d⟩
  | snoc p _ ih =>
    rw [List.map_append, List.map_append]
    exact ⟨.snoc p.1 ih.1, .snoc p.2 ih.2.1, .snoc p ih.2.2⟩
  | @merge d ps qs t s _ _ iht ihs =>
    have h1 := StdModel.SVRun.merge iht.1 ihs.1
    have h2 := StdModel.SVRun.merge iht.2.1 ihs.2.1
    have h3 := StdModel.SCRun.merge iht.2.2 ihs.2.2
    rw [← List.map_append] at h1 h2
    by_cases ht : t.n = 0
    · simpa [StdModel.sMerge, StdModel.sCov, PState.xs, PState.ys, PState.cov, ht] using
        And.intro h1 (And.intro h2 h3)
    by_cases hs : s.n = 0
    · simpa [StdModel.sMerge, StdModel.sCov, PState.xs, PState.ys, PState.cov, ht, hs] using
        And.intro h1 (And.intro h2 h3)
    · simpa [StdModel.sMerge, StdModel.sCov, PState.xs, PState.ys, PState.cov, ht, hs] using
        And.intro h1 (And.intro h2 h3)

/-- **Spark's `CORR`** (`corrOf_props` of the reference, for Spark's algorithm): a run of at most 5
stages, `ck / √(xMk · yMk)`, takes the root of a positive product and is at most
`1 + 3 corrErr / L + 8u` in magnitude, under the hypotheses of Polars's (`core_corr_polars`). -/
theorem StdModel.core_corr_spark (hg : M.Grid) {k : ℕ} (hk : k ≤ 5) {ps : List (ℝ × ℝ)} {s : PState}
    (h : M.SPRun k ps s) (hne : ps ≠ []) (hN : ps.length ≤ 2 ^ 32) (hB : Bounded (2 ^ 398) ps)
    (hx : ∀ p ∈ ps, (OnGrid p.1 ∧ M.fl p.1 = p.1) ∧ OnGrid p.2 ∧ M.fl p.2 = p.2)
    {R L : ℝ}
    (hR : ∀ a ∈ [(ps.map fun p => (|p.1| + tiny) ^ 2).sum,
        (ps.map fun p => (|p.2| + tiny) ^ 2).sum,
        comoment (ps.map fun p => (p.1, p.1))],
      ∀ b ∈ [comoment (ps.map fun p => (p.1, p.1)), comoment (ps.map fun p => (p.2, p.2))],
        √a * √b ≤ R)
    (hL : 8 * corrErr ps.length R ((ps.map fun p => (|p.1| + tiny) ^ 2).sum
      + (ps.map fun p => (|p.2| + tiny) ^ 2).sum) ≤ L)
    (hLt : (2 : ℝ)⁻¹ ^ 500 ≤ L)
    (hSx : L ≤ comoment (ps.map fun p => (p.1, p.1)))
    (hSy : L ≤ comoment (ps.map fun p => (p.2, p.2)))
    (hSS : comoment (ps.map fun p => (p.1, p.1)) * comoment (ps.map fun p => (p.2, p.2))
      ≤ 2 ^ 1000) :
    0 < M.fl (s.sxx * s.syy) ∧
      |M.fl (s.sxy / M.fl √(M.fl (s.sxx * s.syy)))|
        ≤ 1 + 3 * corrErr ps.length R ((ps.map fun p => (|p.1| + tiny) ^ 2).sum
          + (ps.map fun p => (|p.2| + tiny) ^ 2).sum) / L + 8 * u := by
  obtain ⟨hxs, hys, hc⟩ := h.proj
  have side : ∀ {g : ℝ × ℝ → ℝ} {v : ℕ × ℝ × ℝ}, M.SVRun M.wStep k (ps.map g) v →
      (∀ p ∈ ps, |g p| ≤ 2 ^ 398 ∧ OnGrid (g p) ∧ M.fl (g p) = g p) →
      VarNear (ps.map g) v.2.2 := by
    intro g v hv hg'
    refine hv.near hg (.inr rfl) hk (by simpa using hne) (by simpa using hN) ?_ ?_ <;>
      intro x hx <;> obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hx
    · exact (hg' p hp).1
    · exact (hg' p hp).2
  obtain ⟨hEc, hEx, hEy⟩ := corr_errs (k := 70) (by norm_num) hN hB hR (hc.near hg hk hne hN hB hx)
    (side hxs fun p hp => ⟨(hB p hp).1, (hx p hp).1⟩)
    (side hys fun p hp => ⟨(hB p hp).2, (hx p hp).2⟩)
  exact M.corr_pl_le (sq_comoment_le ps) hEc hEx hEy (le_trans (abs_nonneg _) hEc) hL hSx hSy hLt
    hSS

end FloatBounds

end

/-! The theorems the core's Spark rows name (`floatBoundsTheorems` in
`SubstraitLean/EngineTables.lean`) are these. -/
open Lean in
run_cmd do
  for thm in ["FloatBounds.StdModel.core_var_spark", "FloatBounds.StdModel.core_cov_spark",
      "FloatBounds.StdModel.core_corr_spark", "FloatBounds.StdModel.epsilon_var_spark",
      "FloatBounds.StdModel.epsilon_stddev_spark", "FloatBounds.StdModel.epsilon_cov_spark"] do
    unless (← getEnv).contains thm.toName do
      throwError "no theorem {thm}"
