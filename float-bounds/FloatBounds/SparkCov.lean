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

/-- The invariant's terms beside `cBoundC` are far below `1`. -/
theorem sTiny_le_one {ps : List (ℝ × ℝ)} {Tx Ty : ℝ} (hne : ps ≠ []) (hN : ps.length ≤ 2 ^ 32)
    (hB : Bounded (2 ^ 399) ps) (hTx0 : 0 ≤ Tx) (hTy0 : 0 ≤ Ty)
    (hTx : Tx ^ 2 ≤ 4770 * (ps.length : ℝ) ^ 3 * comoment (dupL (ps.map Prod.fst)))
    (hTy : Ty ^ 2 ≤ 4770 * (ps.length : ℝ) ^ 3 * comoment (dupL (ps.map Prod.snd))) :
    (1 + 3 * ps.length * u) * sTiny ps.length ((ps.map Prod.fst).map abs).sum
      ((ps.map Prod.snd).map abs).sum Tx Ty + sG ps.length ≤ 1 := by
  obtain ⟨hu, hu', ht, ht1, -⟩ := fpFacts
  obtain ⟨⟨-, hAx, -, -, -, hSx0, hSx⟩, ⟨-, hAy, -, -, -, hSy0, hSy⟩⟩ := pair_facts hne hN hB
  have hPx := le_trans (sum_abs_le_mag (ps.map Prod.fst)) hAx
  have hPy := le_trans (sum_abs_le_mag (ps.map Prod.snd)) hAy
  have hsum : ∀ g : ℝ × ℝ → ℝ, 0 ≤ ((ps.map g).map abs).sum := fun g =>
    List.sum_nonneg fun y hy => by obtain ⟨x, -, rfl⟩ := List.mem_map.mp hy; exact abs_nonneg x
  have hPx0 := hsum Prod.fst
  have hPy0 := hsum Prod.snd
  have hn : (ps.length : ℝ) ≤ 2 ^ 32 := by exact_mod_cast hN
  have hn0 : (0 : ℝ) ≤ ps.length := Nat.cast_nonneg _
  have root : ∀ {T S : ℝ}, 0 ≤ T → 0 ≤ S → S ≤ 2 ^ 830 →
      T ^ 2 ≤ 4770 * (ps.length : ℝ) ^ 3 * S → T ≤ 2 ^ 470 := by
    intro T S hT hS0 hS h
    refine le_of_sq_le_sq (le_trans h ?_) (by positivity)
    have h1 : (ps.length : ℝ) ^ 3 ≤ (2 ^ 32) ^ 3 := by gcongr
    have h2 := mul_le_mul h1 hS hS0 (by positivity)
    have h3 : 4770 * (((2 : ℝ) ^ 32) ^ 3 * 2 ^ 830) ≤ (2 ^ 470) ^ 2 := by norm_num
    linarith
  have hTx' := root hTx0 hSx0 hSx hTx
  have hTy' := root hTy0 hSy0 hSy hTy
  unfold sTiny sG
  generalize ((ps.map Prod.fst).map abs).sum = Px at *
  generalize ((ps.map Prod.snd).map abs).sum = Py at *
  generalize (ps.length : ℝ) = n at *
  have htt : tiny ≤ 1 / 2 ^ 1000 := by unfold tiny; norm_num
  have hn2 : n ^ 2 ≤ (2 ^ 32) ^ 2 := by gcongr
  have hn3 : n ^ 3 ≤ (2 ^ 32) ^ 3 := by gcongr
  have hu1 : u ≤ 1 := by linarith
  have hu2 : u ^ 2 ≤ 1 := pow_le_one₀ hu.le hu1
  have a1 : u * tiny * (Tx + Ty) ≤ 1 * (1 / 2 ^ 1000) * (2 ^ 470 + 2 ^ 470) := by gcongr
  have a2 : n ^ 2 * tiny * (Px + Py) ≤ (2 ^ 32) ^ 2 * (1 / 2 ^ 1000) * (2 ^ 432 + 2 ^ 432) := by
    gcongr
  have a3 : n ^ 3 * tiny ^ 2 ≤ (2 ^ 32) ^ 3 * (1 / 2 ^ 1000) ^ 2 := by gcongr
  have a4 : 3960 * u ^ 2 * (n ^ 2 * tiny * (Px + Py) + n ^ 3 * tiny ^ 2)
      ≤ 3960 * 1 * ((2 ^ 32) ^ 2 * (1 / 2 ^ 1000) * (2 ^ 432 + 2 ^ 432)
        + (2 ^ 32) ^ 3 * (1 / 2 ^ 1000) ^ 2) := by
    apply mul_le_mul _ (add_le_add a2 a3) (by positivity) (by norm_num)
    linarith
  have a5 : 2 * n ^ 2 * u * tiny ≤ 2 * (2 ^ 32) ^ 2 * 1 * (1 / 2 ^ 1000) := by gcongr
  have a6 : 1 + 3 * n * u ≤ 2 := by
    have : n * u ≤ 2 ^ 32 * (1 / 2 ^ 53) := mul_le_mul hn hu' hu.le (by norm_num)
    have : (2 : ℝ) ^ 32 * (1 / 2 ^ 53) ≤ 1 / 8 := by norm_num
    linarith
  have a7 := mul_le_mul a6 (add_le_add a1 a4) (by positivity) (by norm_num)
  refine le_trans (add_le_add a7 a5) ?_
  norm_num

set_option maxHeartbeats 1000000 in
/-- **Spark's merge keeps the invariant**, the left side's `c` one above the right side's. -/
theorem StdModel.sCov_merge (hg : M.Grid) {c : ℝ} (hc : 0 ≤ c) (hc59 : c ≤ 59)
    {a b : List (ℝ × ℝ)} (ha : a ≠ []) (hb : b ≠ [])
    (hN : a.length + b.length ≤ 2 ^ 32) (hBa : Bounded (2 ^ 399) a) (hBb : Bounded (2 ^ 399) b)
    {t s : WState} (ht : SCov (c + 1) a t) (hs : SCov c b s) :
    SCov (c + 1) (a ++ b) (M.sCov t s) := by
  obtain ⟨hu, hu', htn, ht1, -⟩ := fpFacts
  obtain ⟨hta, axm, aym, Txa, Tya, hTxa0, hTya0, hTxa, hTya, hCa⟩ := ht
  obtain ⟨hsb, bxm, bym, Txb, Tyb, hTxb0, hTyb0, hTxb, hTyb, hCb⟩ := hs
  have hla : 1 ≤ a.length := List.length_pos_iff.mpr ha
  have hlb : 1 ≤ b.length := List.length_pos_iff.mpr hb
  have hna1 : (1 : ℝ) ≤ a.length := by exact_mod_cast hla
  have hnb1 : (1 : ℝ) ≤ b.length := by exact_mod_cast hlb
  have hn32 : (a.length : ℝ) + b.length ≤ 2 ^ 32 := by exact_mod_cast hN
  have bd : ∀ {ps : List (ℝ × ℝ)}, Bounded (2 ^ 399) ps →
      (∀ x ∈ ps.map Prod.fst, |x| ≤ 2 ^ 399) ∧ ∀ y ∈ ps.map Prod.snd, |y| ≤ 2 ^ 399 := by
    intro ps hB
    constructor <;> intro x hx <;> obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hx
    · exact (hB p hp).1
    · exact (hB p hp).2
  have hmx := M.sMean_merge hg hc (by linarith) (by simpa using ha) (by simpa using hb)
    (by simpa using hN) (bd hBa).1 (bd hBb).1 axm bxm
  have hmy := M.sMean_merge hg hc (by linarith) (by simpa using ha) (by simpa using hb)
    (by simpa using hN) (bd hBa).2 (bd hBb).2 aym bym
  rw [← List.map_append, List.length_map, List.length_map] at hmx hmy
  rw [StdModel.sCov, ite_eq_right (by rw [hta]; omega), ite_eq_right (by rw [hsb]; omega), hta, hsb]
  -- the exact merge
  obtain ⟨-, -, -, hsxe, hsye⟩ := exact_pair_merge ha hb
  have hSxa := comoment_dupL_nonneg (a.map Prod.fst)
  have hSya := comoment_dupL_nonneg (a.map Prod.snd)
  have hSxb := comoment_dupL_nonneg (b.map Prod.fst)
  have hSyb := comoment_dupL_nonneg (b.map Prod.snd)
  have hsum : ∀ (ps : List (ℝ × ℝ)) (g : ℝ × ℝ → ℝ), 0 ≤ ((ps.map g).map abs).sum := fun ps g =>
    List.sum_nonneg fun y hy => by obtain ⟨x, -, rfl⟩ := List.mem_map.mp hy; exact abs_nonneg x
  have hh0 : 0 ≤ (a.length : ℝ) * b.length / ((a.length : ℝ) + b.length) := by positivity
  have hnu : ((a.length : ℝ) + b.length) * u ≤ 1 / 2 ^ 21 := by
    calc ((a.length : ℝ) + b.length) * u ≤ 2 ^ 32 * (1 / 2 ^ 53) :=
          mul_le_mul hn32 hu' hu.le (by norm_num)
      _ = 1 / 2 ^ 21 := by norm_num
  refine ⟨by rw [List.length_append], hmx, hmy,
    Txa + Txb + 85 * ((a.length : ℝ) + b.length)
      * ((a.length : ℝ) * b.length / ((a.length : ℝ) + b.length) * |mx a - mx b|),
    Tya + Tyb + 85 * ((a.length : ℝ) + b.length)
      * ((a.length : ℝ) * b.length / ((a.length : ℝ) + b.length) * |my a - my b|),
    by positivity, by positivity, ?_, ?_, ?_⟩
  · rw [hsxe, List.length_append, Nat.cast_add]
    exact sT_sq hna1 hnb1 rfl hTxa0 hTxb0 hSxa hSxb hTxa hTxb
  · rw [hsye, List.length_append, Nat.cast_add]
    exact sT_sq hna1 hnb1 rfl hTya0 hTyb0 hSya hSyb hTya hTyb
  -- a side for the merge: its magnitudes `P + 10 n tiny` take the means' losses
  have side : ∀ {ps : List (ℝ × ℝ)} {mxh myh ch c' E : ℝ}, ps ≠ [] → ps.length ≤ 2 ^ 32 →
      Bounded (2 ^ 399) ps → c' ≤ 60 → SMean c' (ps.map Prod.fst) mxh →
      SMean c' (ps.map Prod.snd) myh → |ch - comoment ps| ≤ E → E ≤ 2 ^ 900 →
      CMergeSide ps.length mxh myh (mx ps) (my ps)
        (((ps.map Prod.fst).map abs).sum + 10 * (ps.length * tiny))
        (((ps.map Prod.snd).map abs).sum + 10 * (ps.length * tiny)) (comoment ps) ch E := by
    intro ps mxh myh ch c' E hne hN hB hc' hx hy hE hE'
    have hn : (ps.length : ℝ) ≤ 2 ^ 32 := by exact_mod_cast hN
    have hnt : 0 ≤ (ps.length : ℝ) * tiny := by positivity
    have hnt' : (ps.length : ℝ) * tiny ≤ 2 ^ 32 * 1 := mul_le_mul hn ht1 htn.le (by norm_num)
    have mg : ∀ g : ℝ × ℝ → ℝ, (∀ x ∈ ps.map g, |x| ≤ 2 ^ 399) →
        mag (ps.map g) ≤ ((ps.map g).map abs).sum + 10 * (ps.length * tiny) ∧
          ((ps.map g).map abs).sum + 10 * (ps.length * tiny) ≤ 2 ^ 432 := by
      intro g hb
      have h1 := mag_eq_sum_abs (ps.map g)
      have h2 := mag_le_of_bound hb
      rw [List.length_map] at h1 h2
      have h3 : (ps.length : ℝ) * (2 ^ 399 + tiny) ≤ 2 ^ 32 * (2 ^ 399 + 1) :=
        mul_le_mul hn (by linarith) (by positivity) (by norm_num)
      constructor <;> linarith
    have mean : ∀ {g : ℝ × ℝ → ℝ} {m : ℝ}, SMean c' (ps.map g) m → |m - mx (dupL (ps.map g))|
        ≤ 6 * u * (((ps.map g).map abs).sum + 10 * (ps.length * tiny)) := by
      intro g m h
      have := (h.mono hc').2
      rw [List.length_map] at this
      linarith
    have ex := mean hx
    have ey := mean hy
    rw [mx_dupL_fst] at ex
    rw [mx_dupL_snd] at ey
    exact cMergeSide_of hne hN hB (mg _ (bd hB).1).1 (mg _ (bd hB).1).2 (mg _ (bd hB).2).1
      (mg _ (bd hB).2).2 ex ey hE hE'
  have hP : ∀ {ps : List (ℝ × ℝ)}, ps ≠ [] → ps.length ≤ 2 ^ 32 → Bounded (2 ^ 399) ps →
      ((ps.map Prod.fst).map abs).sum ≤ 2 ^ 432 ∧ ((ps.map Prod.snd).map abs).sum ≤ 2 ^ 432 := by
    intro ps hne hN hB
    obtain ⟨⟨-, h1, -⟩, ⟨-, h2, -⟩⟩ := pair_facts hne hN hB
    exact ⟨le_trans (sum_abs_le_mag _) h1, le_trans (sum_abs_le_mag _) h2⟩
  have hsG := sG_merge hla hlb hN
  have hsT := sTiny_merge (Δx := |mx a - mx b|) (Δy := |my a - my b|) hna1 hnb1 rfl hnu
    (hsum a Prod.fst) (hsum b Prod.fst) (hsum a Prod.snd) (hsum b Prod.snd) hTxa0 hTxb0 hTya0 hTyb0
    (abs_nonneg _) (abs_nonneg _)
  have e : ∀ g : ℝ × ℝ → ℝ, (((a ++ b).map g).map abs).sum
      = ((a.map g).map abs).sum + ((b.map g).map abs).sum := by
    intro g; rw [List.map_append, List.map_append, List.sum_append]
  rw [e, e, List.length_append, Nat.cast_add]
  refine cCom_merge (T0 := 85 * u * ((((a.length : ℝ) + b.length) * tiny)
        * ((a.length : ℝ) * b.length / ((a.length : ℝ) + b.length) * |my a - my b|)
      + (((a.length : ℝ) + b.length) * tiny)
        * ((a.length : ℝ) * b.length / ((a.length : ℝ) + b.length) * |mx a - mx b|))
    + 105 * u ^ 2 * ((a.length : ℝ) * b.length / ((a.length : ℝ) + b.length))
      * (10 * (((a.length : ℝ) + b.length) * tiny) * (((a.map Prod.fst).map abs).sum
        + ((b.map Prod.fst).map abs).sum + (((a.map Prod.snd).map abs).sum
          + ((b.map Prod.snd).map abs).sum)) + 100 * (((a.length : ℝ) + b.length) * tiny) ^ 2)
    + 3.2 * u * ((a.length : ℝ) * b.length * tiny))
    (hsum a Prod.fst) (hsum a Prod.snd) (hsum b Prod.fst) (hsum b Prod.snd)
    (hP ha (by omega) hBa).1 (hP ha (by omega) hBa).2 (hP hb (by omega) hBb).1
    (hP hb (by omega) hBb).2 (sTiny_le_one ha (by omega) hBa hTxa0 hTya0 hTxa hTya)
    (sTiny_le_one hb (by omega) hBb hTxb0 hTyb0 hTxb hTyb) ?_ ha hb hN hBa hBb hCa hCb ?_
  · linarith
  · intro Ea Eb hEa hEb hEa' hEb' R h1 h2 h3
    have := M.sCov_com hN (side ha (by omega) hBa (by linarith) axm aym hEa hEa')
      (side hb (by omega) hBb (by linarith) bxm bym hEb hEb') h1 h2 h3
    refine le_trans this (le_of_eq ?_)
    unfold cMergeNew CConst.spark
    dsimp only
    ring

set_option maxHeartbeats 1000000 in
/-- **The invariant's bound, to first order in the spread**: DuckDB's, `CovNear 70`. -/
theorem SCov.near {c : ℝ} {ps : List (ℝ × ℝ)} {s : WState} (h : SCov c ps s) (hne : ps ≠ [])
    (hN : ps.length ≤ 2 ^ 32) : CovNear 70 ps s.c := by
  obtain ⟨hu, hu', ht, -, -⟩ := fpFacts
  obtain ⟨-, -, -, Tx, Ty, hTx0, hTy0, hTx, hTy, Dx, Dy, hDx0, hDy0, hDx, hDy, hC⟩ := h
  have hL := Lw_le hN
  have hL0 := Lw_nonneg ps.length
  have hSx0 := comoment_dupL_nonneg (ps.map Prod.fst)
  have hSy0 := comoment_dupL_nonneg (ps.map Prod.snd)
  have hsum : ∀ g : ℝ × ℝ → ℝ, 0 ≤ ((ps.map g).map abs).sum := fun g =>
    List.sum_nonneg fun y hy => by obtain ⟨x, -, rfl⟩ := List.mem_map.mp hy; exact abs_nonneg x
  have hPx0 := hsum Prod.fst
  have hPy0 := hsum Prod.snd
  have hAx : (((ps.map Prod.fst).map abs).sum + ps.length * tiny) ^ 2
      ≤ ps.length * (ps.map fun p => (|p.1| + tiny) ^ 2).sum := by
    simpa [mag_eq_sum_abs, List.map_map, Function.comp_def] using mag_sq_le (ps.map Prod.fst)
  have hAy : (((ps.map Prod.snd).map abs).sum + ps.length * tiny) ^ 2
      ≤ ps.length * (ps.map fun p => (|p.2| + tiny) ^ 2).sum := by
    simpa [mag_eq_sum_abs, List.map_map, Function.comp_def] using mag_sq_le (ps.map Prod.snd)
  have hQx0 : 0 ≤ (ps.map fun p => (|p.1| + tiny) ^ 2).sum :=
    List.sum_nonneg fun y hy => by obtain ⟨x, -, rfl⟩ := List.mem_map.mp hy; positivity
  have hQy0 : 0 ≤ (ps.map fun p => (|p.2| + tiny) ^ 2).sum :=
    List.sum_nonneg fun y hy => by obtain ⟨x, -, rfl⟩ := List.mem_map.mp hy; positivity
  have hn1 : (1 : ℝ) ≤ ps.length := by exact_mod_cast List.length_pos_iff.mpr hne
  have hn : (ps.length : ℝ) ≤ 2 ^ 32 := by exact_mod_cast hN
  unfold sG cBoundC CConst.spark sTiny at hC
  dsimp only at hC
  unfold CovNear
  generalize ((ps.map Prod.fst).map abs).sum = Px at *
  generalize ((ps.map Prod.snd).map abs).sum = Py at *
  generalize (ps.map fun p => (|p.1| + tiny) ^ 2).sum = Qx at *
  generalize (ps.map fun p => (|p.2| + tiny) ^ 2).sum = Qy at *
  generalize comoment (dupL (ps.map Prod.fst)) = Sx at *
  generalize comoment (dupL (ps.map Prod.snd)) = Sy at *
  generalize Lw ps.length = L at *
  generalize (ps.length : ℝ) = n at *
  have hn0 : 0 ≤ n := by linarith
  have hnu : n * u ≤ 1 / 2 ^ 21 := by
    calc n * u ≤ 2 ^ 32 * (1 / 2 ^ 53) := by gcongr
      _ = 1 / 2 ^ 21 := by norm_num
  -- `8.5 P D + tiny T ≤ 69.1 n √(Q S)`: both are within `69.1 √(n S)` of their share of `A`
  have cross : ∀ {P D T Q S : ℝ}, 0 ≤ P → 0 ≤ D → 0 ≤ T → 0 ≤ Q → 0 ≤ S →
      (P + n * tiny) ^ 2 ≤ n * Q → D ^ 2 ≤ L * S → T ^ 2 ≤ 4770 * n ^ 3 * S →
      8.5 * (P * D) + tiny * T ≤ 69.1 * n * √(Q * S) := by
    intro P D T Q S hP hD hT hQ hS hA hD2 hT2
    have hnS : 0 ≤ n * S := mul_nonneg hn0 hS
    have h1 : 8.5 * D ≤ 69.1 * √(n * S) := by
      refine le_of_sq_le_sq ?_ (by positivity)
      rw [mul_pow, mul_pow, Real.sq_sqrt hnS]
      have := mul_le_mul_of_nonneg_right hL hS
      linarith
    have h2 : T ≤ 69.1 * n * √(n * S) := by
      refine le_of_sq_le_sq ?_ (by positivity)
      rw [mul_pow, Real.sq_sqrt hnS]
      have : 0 ≤ n ^ 3 * S := by positivity
      linarith
    have h3 := mul_le_mul_of_nonneg_left h1 hP
    have h4 := mul_le_mul_of_nonneg_left h2 ht.le
    have h5 : P + n * tiny ≤ √(n * Q) := Real.le_sqrt_of_sq_le hA
    have h6 := mul_le_mul_of_nonneg_right h5 (Real.sqrt_nonneg (n * S))
    have h7 : √(n * Q) * √(n * S) = n * √(Q * S) := by
      rw [← Real.sqrt_mul (by positivity), show n * Q * (n * S) = n ^ 2 * (Q * S) by ring,
        Real.sqrt_mul (by positivity), Real.sqrt_sq hn0]
    linarith
  have k1 := cross hPx0 hDy0 hTy0 hQx0 hSy0 hAx hDy hTy
  have k2 := cross hPy0 hDx0 hTx0 hQy0 hSx0 hAy hDx hTx
  have hnt : 0 ≤ n * tiny := by positivity
  have k3 := aa_le hn0 hQx0 hQy0 (add_nonneg hPx0 hnt) (add_nonneg hPy0 hnt) hAx hAy
  generalize √(Qx * Sy) = X at *
  generalize √(Qy * Sx) = Y at *
  have hR0 := Real.sqrt_nonneg (Sx * Sy)
  have hW0 := Real.sqrt_nonneg (Qx * Qy)
  generalize √(Sx * Sy) = R at *
  generalize √(Qx * Qy) = W at *
  have hX0 : 0 ≤ X + Y := by
    have h1 : 0 ≤ 8.5 * (Px * Dy) + tiny * Ty := by positivity
    have h2 : 0 ≤ 8.5 * (Py * Dx) + tiny * Tx := by positivity
    by_contra hneg
    push Not at hneg
    have := mul_neg_of_pos_of_neg (by linarith : 0 < 69.1 * n) hneg
    linarith
  have t1 := mul_le_mul_of_nonneg_left (add_le_add k1 k2) hu.le
  have t2 := mul_le_mul_of_nonneg_left k3 (by positivity : 0 ≤ 3960 * u ^ 2 * n)
  have t3 := mul_le_mul_of_nonneg_right hL (by positivity : 0 ≤ 60 * u ^ 2 * (Px * Py))
  have t4 := mul_le_mul_of_nonneg_right hL (by positivity : 0 ≤ 12 * u * tiny)
  obtain ⟨B, hB⟩ : ∃ B, B = 69.1 * (n * u * (X + Y)) + 10 * (n * u * R)
      + 3960 * (n ^ 2 * u ^ 2 * W) + 792 * (n * u * tiny) := ⟨_, rfl⟩
  have p1 : 0 ≤ n * u * (X + Y) := by positivity
  have p2 : 0 ≤ n * u * R := by positivity
  have p3 : 0 ≤ n ^ 2 * u ^ 2 * W := by positivity
  have p4 : 0 ≤ n * u * tiny := by positivity
  have hB0 : 0 ≤ B := by rw [hB]; positivity
  have hT : 8.5 * u * (Px * Dy + Py * Dx) + 10 * u * n * R + 60 * u ^ 2 * L * (Px * Py)
      + 12 * u * tiny * L + (u * tiny * (Tx + Ty)
        + 3960 * u ^ 2 * (n ^ 2 * tiny * (Px + Py) + n ^ 3 * tiny ^ 2)) ≤ B := by
    rw [hB]; linarith
  have h1 := mul_le_mul_of_nonneg_left hT (by positivity : 0 ≤ 1 + 3 * n * u)
  have h2 : (1 + 3 * n * u) * B ≤ B + B / 2 ^ 19 := by
    have := mul_le_mul_of_nonneg_right (by linarith : 3 * n * u ≤ 1 / 2 ^ 19) hB0
    linarith
  have p5 : n * u * tiny ≤ n ^ 2 * u * tiny := by
    have := mul_le_mul_of_nonneg_right hn1 p4
    linarith
  rw [hB] at h1 h2
  linarith

/-! ## The runs -/

/-- **Spark's runs of a covariance** over the pairs `ps`, with `d` nested stages of merges. With no
stage it is a run of updates (`welfordStep`, DuckDB's). A stage starts from the empty state and
merges states of the stages below it, one after the other. -/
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
/-- **Every run of at most 59 stages keeps the invariant**, for `n ≤ 2³²` pairs of doubles at most
`2³⁹⁹` in magnitude. -/
theorem StdModel.SCRun.inv (hg : M.Grid) {d : ℕ} {ps : List (ℝ × ℝ)} {s : WState}
    (h : M.SCRun d ps s) :
    d ≤ 59 → ps ≠ [] → ps.length ≤ 2 ^ 32 → Bounded (2 ^ 399) ps →
      (∀ p ∈ ps, (OnGrid p.1 ∧ M.fl p.1 = p.1) ∧ OnGrid p.2 ∧ M.fl p.2 = p.2) →
      (d = 0 → CInv ps s) ∧ SCov ((d : ℝ) + 1) ps s := by
  induction h with
  | nil => intro _ hne; exact absurd rfl hne
  | start d => intro _ hne; exact absurd rfl hne
  | @snoc qs s p hs ih =>
    intro _ _ hN hB hx
    obtain ⟨⟨hxg, hxf⟩, hyg, hyf⟩ := hx p (by simp)
    obtain ⟨x, y⟩ := p
    simp only at hxg hxf hyg hyf
    have hN' := hN
    simp only [List.length_append, List.length_singleton] at hN
    have hBq := (Bounded.append.mp hB).1
    have hBp := (Bounded.append.mp hB).2 (x, y) (by simp)
    rcases eq_or_ne qs [] with rfl | hqs
    · rw [hs.empty rfl, show M.welfordStep .empty (x, y) = ⟨1, x, y, 0⟩ from
        M.welfordStep_first M.termRound_fl hxf hyf]
      have hw : CInv [(x, y)] ⟨1, x, y, 0⟩ := by
        have := M.cInv_one M.termRound_fl hxf hyf
        rwa [M.welfordStep_first M.termRound_fl hxf hyf] at this
      exact ⟨fun _ => hw, sCov_of_cInv (by norm_num) hw (sMean_one hxg (by norm_num))
        (sMean_one hyg (by norm_num))⟩
    · obtain ⟨hw, -, hmx, hmy, -⟩ := ih (by norm_num) hqs (by omega) hBq
        fun y hy => hx y (by simp [hy])
      have hw' : CInv (qs ++ [(x, y)]) (M.welfordStep s (x, y)) :=
        M.cInv_snoc M.termRound_fl hqs hN hB (hw rfl)
      have bx : ∀ g : ℝ × ℝ → ℝ, (∀ p ∈ qs, |g p| ≤ 2 ^ 399) → ∀ x ∈ qs.map g, |x| ≤ 2 ^ 399 := by
        intro g hg x hx; obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hx; exact hg p hp
      refine ⟨fun _ => hw', sCov_of_cInv hN' hw' ?_ ?_⟩
      · have := M.sMean_snoc hg (by simpa using hqs) (by simpa using hN)
          (bx Prod.fst fun p hp => (hBq p hp).1) hBp.1 hxg (by simpa using hmx)
        simpa [StdModel.welfordStep, (hw rfl).1] using this
      · have := M.sMean_snoc hg (by simpa using hqs) (by simpa using hN)
          (bx Prod.snd fun p hp => (hBq p hp).2) hBp.2 hyg (by simpa using hmy)
        simpa [StdModel.welfordStep, (hw rfl).1] using this
  | @merge d a b t s ht hs iht ihs =>
    intro hd hne hN hB hx
    refine ⟨fun h => absurd h (by omega), ?_⟩
    simp only [List.length_append, List.mem_append] at hN hx
    have hBa := (Bounded.append.mp hB).1
    have hBb := (Bounded.append.mp hB).2
    have hd59 : (d : ℝ) + 1 ≤ 59 := by exact_mod_cast hd
    rcases eq_or_ne a [] with rfl | ha
    · have hb : b ≠ [] := by simpa using hne
      obtain ⟨-, h1, h2, h3, h4⟩ := ihs (by omega) hb (by omega) hBb fun y hy => hx y (Or.inr hy)
      rw [ht.empty rfl, show M.sCov .empty s = s by simp [StdModel.sCov, WState.empty],
        List.nil_append]
      exact ⟨h1, h2.mono (by push_cast; linarith), h3.mono (by push_cast; linarith), h4⟩
    obtain ⟨-, hA⟩ := iht hd ha (by omega) hBa fun y hy => hx y (Or.inl hy)
    rcases eq_or_ne b [] with rfl | hb
    · have hta : t.n ≠ 0 := by
        have := List.length_pos_iff.mpr ha; rw [hA.1]; omega
      rw [hs.empty rfl, show M.sCov t .empty = t by simp [StdModel.sCov, WState.empty, hta],
        List.append_nil]
      exact hA
    obtain ⟨-, hS⟩ := ihs (by omega) hb (by omega) hBb fun y hy => hx y (Or.inr hy)
    push_cast at hA ⊢
    exact M.sCov_merge hg (by positivity) hd59 ha hb hN hBa hBb hA hS

variable {M} in
/-- **Spark's co-moment of pairs, to first order in the spread**, with DuckDB's constant. -/
theorem StdModel.SCRun.near (hg : M.Grid) {k : ℕ} (hk : k ≤ 59) {ps : List (ℝ × ℝ)} {s : WState}
    (h : M.SCRun k ps s) (hne : ps ≠ []) (hN : ps.length ≤ 2 ^ 32) (hB : Bounded (2 ^ 398) ps)
    (hx : ∀ p ∈ ps, (OnGrid p.1 ∧ M.fl p.1 = p.1) ∧ OnGrid p.2 ∧ M.fl p.2 = p.2) :
    CovNear 70 ps s.c :=
  (h.inv hg hk hne hN (fun p hp => ⟨le_trans (hB p hp).1 (by norm_num),
    le_trans (hB p hp).2 (by norm_num)⟩) hx).2.near hne hN

/-- **Spark's `COVAR_*`** (`covOf_props` of the reference, for Spark's algorithm): a run of at most
59 stages, `fl(C / d)`, is within `covTol` of `C / d`, as DuckDB's is (`core_cov_chan`). -/
theorem StdModel.core_cov_spark (hg : M.Grid) {k : ℕ} (hk : k ≤ 59) {ps : List (ℝ × ℝ)} {s : WState}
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
theorem StdModel.epsilon_cov_spark (hg : M.Grid) {k : ℕ} (hk : k ≤ 59) {ps : List (ℝ × ℝ)}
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
/-- A state of Spark's `CORR` is a variance's on each side, by plans of the update `wStep`, and a
covariance's. -/
theorem StdModel.SPRun.proj {d : ℕ} {ps : List (ℝ × ℝ)} {s : PState} (h : M.SPRun d ps s) :
    (∃ p : VPlan, p.vals = ps.map Prod.fst ∧ M.sEval M.wStep p = s.xs ∧
      (d = 0 → p = .leaf (ps.map Prod.fst))) ∧
    (∃ p : VPlan, p.vals = ps.map Prod.snd ∧ M.sEval M.wStep p = s.ys ∧
      (d = 0 → p = .leaf (ps.map Prod.snd))) ∧ M.SCRun d ps s.cov := by
  induction h with
  | nil => exact ⟨⟨.leaf [], rfl, rfl, fun _ => rfl⟩, ⟨.leaf [], rfl, rfl, fun _ => rfl⟩, .nil⟩
  | start d => exact ⟨⟨.leaf [], rfl, rfl, fun _ => rfl⟩, ⟨.leaf [], rfl, rfl, fun _ => rfl⟩,
      .start d⟩
  | @snoc ps s p _ ih =>
    obtain ⟨⟨px, -, ex, hx⟩, ⟨py, -, ey, hy⟩, hc⟩ := ih
    rw [hx rfl, StdModel.sEval] at ex
    rw [hy rfl, StdModel.sEval] at ey
    refine ⟨⟨.leaf _, rfl, ?_, fun _ => rfl⟩, ⟨.leaf _, rfl, ?_, fun _ => rfl⟩, .snoc p hc⟩
    · rw [StdModel.sEval, List.map_append, List.foldl_append, ex]; rfl
    · rw [StdModel.sEval, List.map_append, List.foldl_append, ey]; rfl
  | @merge d ps qs t s _ _ iht ihs =>
    obtain ⟨⟨px, vx, ex, -⟩, ⟨py, vy, ey, -⟩, hc⟩ := iht
    obtain ⟨⟨qx, wx, fx, -⟩, ⟨qy, wy, fy, -⟩, hc'⟩ := ihs
    have h3 := StdModel.SCRun.merge hc hc'
    refine ⟨⟨.merge px qx, by simp [VPlan.vals, vx, wx], ?_, fun h => absurd h (by omega)⟩,
      ⟨.merge py qy, by simp [VPlan.vals, vy, wy], ?_, fun h => absurd h (by omega)⟩, ?_⟩
    · rw [StdModel.sEval, ex, fx]
      by_cases ht : t.n = 0 <;> by_cases hs : s.n = 0 <;>
        simp [StdModel.sMerge, PState.xs, ht, hs]
    · rw [StdModel.sEval, ey, fy]
      by_cases ht : t.n = 0 <;> by_cases hs : s.n = 0 <;>
        simp [StdModel.sMerge, PState.ys, ht, hs]
    · by_cases ht : t.n = 0 <;> by_cases hs : s.n = 0 <;>
        simpa [StdModel.sCov, PState.cov, ht, hs] using h3

/-- **Spark's `CORR`** (`corrOf_props` of the reference, for Spark's algorithm): a run of at most 59
stages, `ck / √(xMk · yMk)`, takes the root of a positive product and is at most
`1 + 3 corrErr / L + 8u` in magnitude, under the hypotheses of Polars's (`core_corr_polars`). -/
theorem StdModel.core_corr_spark (hg : M.Grid) {k : ℕ} (hk : k ≤ 59) {ps : List (ℝ × ℝ)} {s : PState}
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
  obtain ⟨⟨px, vx, ex, -⟩, ⟨py, vy, ey, -⟩, hc⟩ := h.proj
  have side : ∀ {g : ℝ × ℝ → ℝ} {p : VPlan}, p.vals = ps.map g →
      (∀ q ∈ ps, |g q| ≤ 2 ^ 398 ∧ OnGrid (g q) ∧ M.fl (g q) = g q) →
      VarNear (ps.map g) (M.sEval M.wStep p).2.2 := by
    intro g p hv hg'
    rw [← hv]
    refine M.sEval_near hg (.inr rfl) (by rw [hv]; simpa using hne) (by rw [hv]; simpa using hN)
      ?_ ?_ <;> intro x hx <;> rw [hv] at hx <;> obtain ⟨q, hq, rfl⟩ := List.mem_map.mp hx
    · exact (hg' q hq).1
    · exact (hg' q hq).2
  have hxs := side vx fun p hp => ⟨(hB p hp).1, (hx p hp).1⟩
  have hys := side vy fun p hp => ⟨(hB p hp).2, (hx p hp).2⟩
  rw [ex] at hxs
  rw [ey] at hys
  obtain ⟨hEc, hEx, hEy⟩ := corr_errs (k := 70) (by norm_num) hN hB hR (hc.near hg hk hne hN hB hx)
    hxs hys
  exact M.corr_pl_le (sq_comoment_le ps) hEc hEx hEy (le_trans (abs_nonneg _) hEc) hL hSx hSy hLt
    hSS

end FloatBounds

end

/-! The theorems the core's Spark rows name (`floatBoundsTheorems` in
`engines/Sverify/Engines/Tables.lean`) are these. -/
open Lean in
run_cmd do
  for thm in ["FloatBounds.StdModel.core_cov_spark", "FloatBounds.StdModel.core_corr_spark",
      "FloatBounds.StdModel.epsilon_cov_spark"] do
    unless (← getEnv).contains thm.toName do
      throwError "no theorem {thm}"
