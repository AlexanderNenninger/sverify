module

public import FloatBounds.SparkStats
public import FloatBounds.CorrSG

/-!
# Spark's `COVAR_*` and `CORR` (#5240)

Spark 4.3's `Covariance` and `Corr` make DuckDB's update of each co-moment and merge partial states
as its variance does (`SparkStats.lean`): `C = C_l + C_r + Δx · (Δy/n) · n_l · n_r`.

**The depth of the merges.** Where `Δ/n` is subnormal it loses up to `u · tiny`, and the count
multiplies the loss. For a covariance the lost part of `x̄` meets the spread of `y`, which may be
of any size, so over any tree of merges the tolerance of `COVAR_*` would be wrong: by the formula,
`x`s a few subnormal steps apart and a tree nested to the right leave it from about 1,000 pairs on.
Folded to the left the same pairs are far within it, and Spark folds: an aggregate starts from the
empty state and merges the partial states that reach it one after the other (a stage). Merges nest
only where a partial state is itself a stage's result. So a run here has a number of nested stages
(`SCRun`), and the theorems take at most 59 of them.

A stage costs a mean at most `u · n · tiny` (`SMean`). The co-moment keeps those losses apart from
the rest of its error (`sTiny`), since what they grow with, `n³ S`, is far below what the
tolerance allows (`SCov.near`).

`core_cov_spark` and `core_corr_spark` have the bounds and the constants of DuckDB's functions,
and `epsilon_cov_spark` is `COVAR_*`'s distance to the reference.
-/

@[expose] public section

set_option exponentiation.threshold 2100

namespace FloatBounds

variable (M : StdModel)

/-- Spark's constants: the invariant's `8.5` is DuckDB's (`CConst.chan`), and a merge adds up to
`8.5` where DuckDB's adds 7.3, for the underflow of `Δy/n`. -/
def CConst.spark : CConst := ⟨8.5, 8.5, by norm_num, by norm_num, by norm_num⟩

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

/-! ## The losses of the means -/

/-- What the subnormal losses of the means add to a co-moment of `n` pairs whose absolute values
sum to `Px` and `Py`, with `Tx² ≤ 4770 n³ S_xx` and `Ty² ≤ 4770 n³ S_yy`. -/
noncomputable def sTiny (n Px Py Tx Ty : ℝ) : ℝ :=
  u * tiny * (Tx + Ty) + 3960 * u ^ 2 * (n ^ 2 * tiny * (Px + Py) + n ^ 3 * tiny ^ 2)

/-- The invariant of Spark's runs over pairs: the means within `6 u Σ|x| + c u n tiny`, and the
co-moment within `cBoundC` for the sums of the absolute values, `sTiny` and `sG`. -/
def SCov (c : ℝ) (ps : List (ℝ × ℝ)) (s : WState) : Prop :=
  s.n = ps.length ∧ SMean c (ps.map Prod.fst) s.mx ∧ SMean c (ps.map Prod.snd) s.my ∧
    ∃ Tx Ty : ℝ, 0 ≤ Tx ∧ 0 ≤ Ty ∧
      Tx ^ 2 ≤ 4770 * (ps.length : ℝ) ^ 3 * comoment (dupL (ps.map Prod.fst)) ∧
      Ty ^ 2 ≤ 4770 * (ps.length : ℝ) ^ 3 * comoment (dupL (ps.map Prod.snd)) ∧
      CCom CConst.spark ((ps.map Prod.fst).map abs).sum ((ps.map Prod.snd).map abs).sum
        ((1 + 3 * ps.length * u) * sTiny ps.length ((ps.map Prod.fst).map abs).sum
          ((ps.map Prod.snd).map abs).sum Tx Ty + sG ps.length) ps s.c

/-- A run of updates meets the invariant, from DuckDB's (`CInv`). -/
theorem sCov_of_cInv {ps : List (ℝ × ℝ)} {s : WState} {c : ℝ} (hN : ps.length ≤ 2 ^ 32)
    (h : CInv ps s) (hx : SMean c (ps.map Prod.fst) s.mx) (hy : SMean c (ps.map Prod.snd) s.my) :
    SCov c ps s := by
  obtain ⟨hu, -, ht, -, -⟩ := fpFacts
  obtain ⟨hn, -, -, Dx, Dy, hDx0, hDy0, hDx, hDy, hC⟩ := h
  have hL := Lw_le hN
  have hL0 := Lw_nonneg ps.length
  have hSx := comoment_dupL_nonneg (ps.map Prod.fst)
  have hSy := comoment_dupL_nonneg (ps.map Prod.snd)
  have hsum : ∀ g : ℝ × ℝ → ℝ, 0 ≤ ((ps.map g).map abs).sum := fun g =>
    List.sum_nonneg fun y hy => by obtain ⟨x, -, rfl⟩ := List.mem_map.mp hy; exact abs_nonneg x
  have hPx := hsum Prod.fst
  have hPy := hsum Prod.snd
  have hG := sG_nonneg ps.length
  rw [mag_eq_sum_abs, mag_eq_sum_abs, List.length_map, List.length_map] at hC
  refine ⟨hn, hx, hy, 8.5 * ps.length * Dx, 8.5 * ps.length * Dy, by positivity, by positivity,
    ?_, ?_, Dx, Dy, hDx0, hDy0, hDx, hDy, le_trans hC ?_⟩
  · have h1 := mul_le_mul_of_nonneg_right hL hSx
    have h2 := mul_le_mul_of_nonneg_left (le_trans hDx h1)
      (by positivity : 0 ≤ 72.25 * (ps.length : ℝ) ^ 2)
    have h3 : 0 ≤ (ps.length : ℝ) ^ 3 * comoment (dupL (ps.map Prod.fst)) := by positivity
    linarith
  · have h1 := mul_le_mul_of_nonneg_right hL hSy
    have h2 := mul_le_mul_of_nonneg_left (le_trans hDy h1)
      (by positivity : 0 ≤ 72.25 * (ps.length : ℝ) ^ 2)
    have h3 : 0 ≤ (ps.length : ℝ) ^ 3 * comoment (dupL (ps.map Prod.snd)) := by positivity
    linarith
  · generalize ((ps.map Prod.fst).map abs).sum = Px at *
    generalize ((ps.map Prod.snd).map abs).sum = Py at *
    generalize √(comoment (dupL (ps.map Prod.fst)) * comoment (dupL (ps.map Prod.snd))) = R
    generalize sG ps.length = G at *
    generalize Lw ps.length = L at *
    have hn0 : (0 : ℝ) ≤ ps.length := Nat.cast_nonneg _
    generalize (ps.length : ℝ) = n at *
    unfold cBound cBoundC CConst.spark sTiny
    dsimp only
    have h1 := mul_le_mul_of_nonneg_right hL
      (by positivity : 0 ≤ 60 * u ^ 2 * (n * tiny * (Px + Py) + n ^ 2 * tiny ^ 2))
    have h2 : 8.5 * u * ((Px + n * tiny) * Dy + (Py + n * tiny) * Dx) + 10 * u * n * R
        + 60 * u ^ 2 * L * ((Px + n * tiny) * (Py + n * tiny)) + 12 * u * tiny * L
        ≤ (8.5 * u * (Px * Dy + Py * Dx) + 10 * u * n * R + 60 * u ^ 2 * L * (Px * Py)
          + 12 * u * tiny * L) + (u * tiny * (8.5 * n * Dx + 8.5 * n * Dy)
          + 3960 * u ^ 2 * (n ^ 2 * tiny * (Px + Py) + n ^ 3 * tiny ^ 2)) := by linarith
    have h3 := mul_le_mul_of_nonneg_left h2 (by positivity : 0 ≤ 1 + 3 * n * u)
    linarith

/-- `sTiny` of a merge takes the sides' and what the means' losses add to the merge's term, for
losses of at most `60 u n tiny`. -/
theorem sTiny_merge {na nb h Pxa Pxb Pya Pyb Txa Txb Tya Tyb Δx Δy : ℝ} (hna : 1 ≤ na)
    (hnb : 1 ≤ nb) (hh : h = na * nb / (na + nb)) (hn : (na + nb) * u ≤ 1 / 2 ^ 21)
    (hPxa : 0 ≤ Pxa) (hPxb : 0 ≤ Pxb) (hPya : 0 ≤ Pya) (hPyb : 0 ≤ Pyb)
    (hTxa : 0 ≤ Txa) (hTxb : 0 ≤ Txb) (hTya : 0 ≤ Tya) (hTyb : 0 ≤ Tyb) (hx : 0 ≤ Δx)
    (hy : 0 ≤ Δy) :
    (1 + u) ^ 2 * ((1 + 3 * na * u) * sTiny na Pxa Pya Txa Tya
        + (1 + 3 * nb * u) * sTiny nb Pxb Pyb Txb Tyb)
      + (85 * u * (((na + nb) * tiny) * (h * Δy) + ((na + nb) * tiny) * (h * Δx))
        + 105 * u ^ 2 * h * (10 * ((na + nb) * tiny) * (Pxa + Pxb + (Pya + Pyb))
          + 100 * ((na + nb) * tiny) ^ 2))
      ≤ (1 + 3 * (na + nb) * u) * sTiny (na + nb) (Pxa + Pxb) (Pya + Pyb)
          (Txa + Txb + 85 * (na + nb) * (h * Δx)) (Tya + Tyb + 85 * (na + nb) * (h * Δy)) := by
  obtain ⟨hu, -, ht, -, -⟩ := fpFacts
  have hna0 : 0 ≤ na := by linarith
  have hnb0 : 0 ≤ nb := by linarith
  have hn0 : 0 < na + nb := by linarith
  have hhn : h * (na + nb) = na * nb := by rw [hh]; field_simp
  have hh0 : 0 ≤ h := by rw [hh]; positivity
  have fa := fac_merge hna0 (by linarith : na + 1 ≤ na + nb) hn
  have fb := fac_merge hnb0 (by linarith : nb + 1 ≤ na + nb) hn
  have ta : 0 ≤ sTiny na Pxa Pya Txa Tya := by unfold sTiny; positivity
  have tb : 0 ≤ sTiny nb Pxb Pyb Txb Tyb := by unfold sTiny; positivity
  have k1 := mul_le_mul_of_nonneg_right fa ta
  have k2 := mul_le_mul_of_nonneg_right fb tb
  -- the merge's own terms
  obtain ⟨X, hX⟩ : ∃ X, X = 85 * u * (((na + nb) * tiny) * (h * Δy) + ((na + nb) * tiny) * (h * Δx))
      + 105 * u ^ 2 * h * (10 * ((na + nb) * tiny) * (Pxa + Pxb + (Pya + Pyb))
        + 100 * ((na + nb) * tiny) ^ 2) := ⟨_, rfl⟩
  have hX0 : 0 ≤ X := by rw [hX]; positivity
  have key : sTiny na Pxa Pya Txa Tya + sTiny nb Pxb Pyb Txb Tyb + X
      ≤ sTiny (na + nb) (Pxa + Pxb) (Pya + Pyb)
          (Txa + Txb + 85 * (na + nb) * (h * Δx)) (Tya + Tyb + 85 * (na + nb) * (h * Δy)) := by
    have e1 : 105 * u ^ 2 * h * (10 * ((na + nb) * tiny) * (Pxa + Pxb + (Pya + Pyb))
        + 100 * ((na + nb) * tiny) ^ 2)
        = 1050 * u ^ 2 * (na * nb) * tiny * (Pxa + Pxb + (Pya + Pyb))
          + 10500 * u ^ 2 * (na * nb) * (na + nb) * tiny ^ 2 := by rw [← hhn]; ring
    rw [hX, e1]
    unfold sTiny
    have p1 : 0 ≤ u ^ 2 * tiny * (na * nb) * (Pxa + Pxb + (Pya + Pyb)) := by positivity
    have p2 : 0 ≤ u ^ 2 * tiny * nb ^ 2 * (Pxa + Pya) := by positivity
    have p3 : 0 ≤ u ^ 2 * tiny * na ^ 2 * (Pxb + Pyb) := by positivity
    have p4 : 0 ≤ u ^ 2 * tiny ^ 2 * (na * nb * (na + nb)) := by positivity
    linarith
  have k3 : X ≤ (1 + 3 * (na + nb) * u) * X := le_mul_of_one_le_left hX0 (by
    have : 0 ≤ 3 * (na + nb) * u := by positivity
    linarith)
  have k4 := mul_le_mul_of_nonneg_left key (by positivity : 0 ≤ 1 + 3 * (na + nb) * u)
  rw [← hX]
  linarith

/-- The square of a merge's `T` stays within `4770 n³ S`. -/
theorem sT_sq {na nb h Ta Tb Sa Sb Δ : ℝ} (hna : 1 ≤ na) (hnb : 1 ≤ nb)
    (hh : h = na * nb / (na + nb)) (hTa : 0 ≤ Ta) (hTb : 0 ≤ Tb) (hSa : 0 ≤ Sa) (hSb : 0 ≤ Sb)
    (ha : Ta ^ 2 ≤ 4770 * na ^ 3 * Sa) (hb : Tb ^ 2 ≤ 4770 * nb ^ 3 * Sb) :
    (Ta + Tb + 85 * (na + nb) * (h * |Δ|)) ^ 2 ≤ 4770 * (na + nb) ^ 3 * (Sa + Sb + Δ ^ 2 * h) := by
  have hna0 : 0 ≤ na := by linarith
  have hnb0 : 0 ≤ nb := by linarith
  have hn0 : 0 < na + nb := by linarith
  have hhn : h * (na + nb) = na * nb := by rw [hh]; field_simp
  have hh0 : 0 ≤ h := by rw [hh]; positivity
  have hc : (85 * (na + nb) * (h * |Δ|)) ^ 2
      ≤ (4770 * (3 * (na * nb) * (na + nb))) * (Δ ^ 2 * h) := by
    have e : (85 * (na + nb) * (h * |Δ|)) ^ 2
        = 7225 * (h * (na + nb)) * (na + nb) * (Δ ^ 2 * h) := by rw [← sq_abs Δ]; ring
    rw [e, hhn]
    have : 0 ≤ na * nb * (na + nb) * (Δ ^ 2 * h) := by positivity
    linarith
  have := cs3 hTa hTb (by positivity) (by positivity) (by positivity) (by positivity) hSa hSb
    (by positivity) ha hb hc
  have e : 4770 * na ^ 3 + 4770 * nb ^ 3 + 4770 * (3 * (na * nb) * (na + nb))
      = 4770 * (na + nb) ^ 3 := by ring
  rwa [e] at this

end FloatBounds

end
