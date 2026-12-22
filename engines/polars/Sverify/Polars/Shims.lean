import Sverify.Core.Order
import Sverify.Polars.Tables
import Sverify.Polars.Profile
import Sverify.Analysis.Guards
import Sverify.Engines.Shims
import Sverify.Core.StatProps

/-!
# The reference on Polars: the shims, proved (#444)

The translation from the reference to Polars 2.2.0 writes one small shim per
value choice Polars makes differently (`engines/polars/src/sverify_polars/shims.py`,
its `SHIMS`), and checks the preconditions it cannot drop on the data (its
`GUARDS`). This module states what Polars does natively for each of them, as
its facts record it (`engines/polars/facts/`), and proves once, per
shim, that the shimmed expression gives the reference's value. The lemmas are
named as the Python shims: `Polars.<name>`, or `Shim.<name>` for one another
engine writes the same way (`null_order`, `sum_empty_null`, `makes_infinite`).

**Trusted**: the model of Polars's own functions below (`Polars.floorDiv`,
`Polars.floorMod`, `Polars.round`, `Polars.find`, …), each from its fact,
and of the shims it shares with other engines (`Shim.sortWith`, … in
`engines/Sverify/Engines/Shims.lean`). The shims are then theorems, as `Rel.duckdb_shim_sound` is for
DuckDB.

* Value side (`SHIMS`): `round_half_away`,
  `sum_empty_null`, `avg_int_declared`, `strpos_chars`,
  `null_order`, `tie_order`, `decimal_round_half_away`,
  `decimal_div_half_away`, `max_nan_greatest` (and `min_ignore_nan`, which
  needs no shim: Polars's `min` is the reference's up to one zero).
* Guards (`GUARDS`): each flag holds exactly where the reference's issue
  does, so a guard refuses exactly the batches the precondition rules out
  (A3: `sum_leaves_i64`; A4: `makes_infinite`, `agg_makes_infinite`; B1:
  `sum_makes_nan`; and `int_overflows`, `div_overflows`, `zero_divisor`).
* Error side: Polars's own value where the reference raises (a wrapped
  integer, NULL for a zero divisor, NaN from `∞ - ∞`, IEEE `±∞`) needs no
  shim: a plan `verify` proves free of issues (up to the assumed ones, whose
  guards stay) never reaches it (`Rel.polars_sound`,
  `engines/polars/Sverify/Polars/Engine.lean`).

The truncating `//` and `%` are no shims here: the generated lowering writes
them (`Polars.idivTemplate`, `Polars.imodTemplate`, `Lowering.polars_exact`).
-/

namespace Substrait.Polars

open Shim

/-! ## Integers: Polars's `//` and `%` floor

Polars's own `//`, `%` and decimal rescale (`floorDiv`, `floorMod`,
`rescaleEven`) are stated with the profile (`Polars/Profile.lean`): a shim
compensates for what the engine computes, so it reads the profile's side. -/

/-! ## Doubles: `rounding` and `zero_sign` -/

/-- How Polars's `round(0, mode=…)` rounds a double's ties (polars-round). -/
inductive RoundMode | halfToEven | halfAwayFromZero
  deriving DecidableEq

/-- Polars's `round` to an integer. `half_to_even`, its default, is IEEE's
`roundeven`; `half_away_from_zero` is C's `round`, the reference's
`roundMag`. Trusted: polars-round. -/
def round : RoundMode → Int → Int
  | .halfToEven, c =>
    let x := FloatCode.toFloat c
    let f := x.floor
    let d := x - f
    let up := d > 0.5 || (d == 0.5 && (f / 2).floor * 2 != f)
    if x.isNaN || x.isInf then c else FloatCode.ofFloat (if up then f + 1 else f)
  | .halfAwayFromZero, c => FloatCode.round c

-- The ties where the modes differ (polars-round).
#guard round .halfToEven (FloatCode.ofFloat 2.5) == FloatCode.ofFloat 2.0
#guard round .halfAwayFromZero (FloatCode.ofFloat 2.5) == FloatCode.ofFloat 3.0
#guard round .halfToEven (FloatCode.ofFloat (-0.5)) == 0

/-- **`Polars.round_half_away`**: with `mode="half_away_from_zero"`, Polars
rounds as the reference (`UnFn.fround`). -/
theorem round_half_away (c : Int) : round .halfAwayFromZero c = FloatCode.round c := rfl

/-! ## Aggregates: `empty_group_aggregates` and `avg_int_result` -/

/-- `avg_int_declared`: the exact 128-bit sum truncated by the count (the
generated lowering's `//`, `Polars.idivTemplate`), NULL for no values.
Polars's own `mean` is a `Float64` (polars-avg-int). -/
def avgIntDeclared (vs : List Int) : Value :=
  if vs.length = 0 then .null else .int (vs.sum.tdiv vs.length)

variable [Boxes.Ambient]
/-- **`Polars.avg_int_declared`**: the shimmed `AVG` of integers is the
reference's (`AggFn.iavg`): the truncated quotient is `Shim.avg_trunc`'s
mean. -/
theorem avg_int_declared (vs : List Int) : avgIntDeclared vs = AggFn.iavg.apply (vs.map .int) := by
  rw [← Shim.avg_trunc]
  unfold avgIntDeclared Shim.avgTrunc
  split <;> rfl

/-! ## `MIN` and `MAX` of doubles: `nan_order` = `GREATEST`, up to one zero

Of two zeros Polars keeps either (polars-min-max-zero), a member of the class (D47 rule 1,
as amended): the lemmas state the result after `canon`. -/

section MinMax
open FloatCode

/-- The codes a column of doubles holds on Polars: the reference's, `-0.0`
or the negative NaN, whose sign Polars keeps (`nan_kind`). -/
def DoubleCode (c : Int) : Prop := IsRef c ∨ c = negZero ∨ c = negNan

omit [Boxes.Ambient] in
theorem canon_le_nan {c : Int} (h : DoubleCode c) : canon c ≤ nan :=
  (fp64.isRef_canon_of_isRef_or h).2

/-- A double up to its zero's sign and its NaN's (`canon`). -/
def canonV : Value → Value
  | .float c => .float (canon c)
  | v => v

/-- Polars's `min` of a group's doubles (polars-min-max-nan,
polars-min-max-zero): NULL without values, else one of them that is at most
each value that is not NaN, so NaN only when every value is. Which of two
zeros it keeps is the platform's (`f64::min`), so the order is up to the sign
of zero. Trusted. -/
def MinIgnoreNan (vs : List Int) (r : Value) : Prop :=
  match vs with
  | [] => r = .null
  | _ :: _ => ∃ c ∈ vs, r = .float c ∧ ∀ x ∈ vs, canon x ≠ nan → canon c ≤ canon x

/-- Polars's `max`: as `min`, at least each value that is not NaN. Trusted. -/
def MaxIgnoreNan (vs : List Int) (r : Value) : Prop :=
  match vs with
  | [] => r = .null
  | _ :: _ => ∃ c ∈ vs, r = .float c ∧ ∀ x ∈ vs, canon x ≠ nan → canon x ≤ canon c

/-- `max_nan_greatest`: NaN where the group holds one, else Polars's `max`. -/
def maxNanGreatest (vs : List Int) (r : Value) : Value :=
  if vs.any (fun x => decide (canon x = nan)) then .float nan else r

omit [Boxes.Ambient] in
/-- `Value.le` of two canonical doubles compares their codes. -/
theorem le_canon_float {a b : Int} (h : (Value.float (canon a)).le (.float (canon b)) = true) :
    canon a ≤ canon b := by
  rw [Value.le_float, canon_idem, canon_idem] at h; exact of_decide_eq_true h

omit [Boxes.Ambient] in
theorem map_canon_cons (v : Int) (vs : List Int) :
    (Value.float (canon v) :: vs.map fun c => Value.float (canon c)) =
      (v :: vs).map fun c => Value.float (canon c) := rfl

/-- **`Polars.min_ignore_nan`**: Polars's `min` is the reference's `MIN` (`AggFn.min`) up to
one zero: NaN is the greatest double there, so a `min` that skips NaN agrees. -/
theorem min_ignore_nan {vs : List Int} {r : Value} (hv : ∀ x ∈ vs, DoubleCode x)
    (h : MinIgnoreNan vs r) : canonV r = AggFn.min.apply (vs.map fun c => .float (canon c)) := by
  cases vs with
  | nil => simp only [MinIgnoreNan] at h; subst h; rfl
  | cons v vs =>
    obtain ⟨c, hc, rfl, hle⟩ := h
    simp only [List.map_cons, AggFn.apply]
    have hmem := pickFold_mem (fun a b => !a.leT b) (.float (canon v)) (vs.map fun c => .float (canon c))
    have hlo := pickFold_min_le (.float (canon v)) (vs.map fun c => .float (canon c))
    generalize pickFold (fun a b => !a.leT b) (.float (canon v)) (vs.map fun c => .float (canon c)) = m
      at hmem hlo ⊢
    rw [map_canon_cons] at hmem hlo
    obtain ⟨y, hy, rfl⟩ := List.mem_map.mp hmem
    have h1 : canon y ≤ canon c := le_canon_float (hlo _ (List.mem_map.mpr ⟨c, hc, rfl⟩))
    have h2 : canon c ≤ canon y := by
      by_cases hn : canon y = nan
      · rw [hn]; exact canon_le_nan (hv c hc)
      · exact hle y hy hn
    show Value.float (canon c) = Value.float (canon y)
    rw [Int.le_antisymm h2 h1]

/-- **`Polars.max_nan_greatest`**: the shimmed `max` is the reference's `MAX`
(`AggFn.max`) up to one zero: NaN where the group holds one, as NaN is the
greatest double, else Polars's `max`. -/
theorem max_nan_greatest {vs : List Int} {r : Value} (hv : ∀ x ∈ vs, DoubleCode x)
    (h : MaxIgnoreNan vs r) :
    canonV (maxNanGreatest vs r) = AggFn.max.apply (vs.map fun c => .float (canon c)) := by
  cases vs with
  | nil => simp only [MaxIgnoreNan] at h; subst h; rfl
  | cons v vs =>
    obtain ⟨c, hc, rfl, hge⟩ := h
    simp only [List.map_cons, AggFn.apply]
    have hmem := pickFold_mem (fun a b => !a.geT b) (.float (canon v)) (vs.map fun c => .float (canon c))
    have hhi := pickFold_max_ge (.float (canon v)) (vs.map fun c => .float (canon c))
    generalize pickFold (fun a b => !a.geT b) (.float (canon v)) (vs.map fun c => .float (canon c)) = m
      at hmem hhi ⊢
    rw [map_canon_cons] at hmem hhi
    obtain ⟨y, hy, rfl⟩ := List.mem_map.mp hmem
    unfold maxNanGreatest
    split
    · rename_i hany
      obtain ⟨z, hz, hzn⟩ := List.any_eq_true.mp hany
      have h1 : canon z ≤ canon y := le_canon_float (hhi _ (List.mem_map.mpr ⟨z, hz, rfl⟩))
      have h2 := canon_le_nan (hv y hy)
      have hzn : canon z = nan := of_decide_eq_true hzn
      show Value.float (canon nan) = Value.float (canon y)
      rw [canon_nan]; congr 1; omega
    · rename_i hnone
      have hy' : canon y ≠ nan := fun e =>
        hnone (List.any_eq_true.mpr ⟨y, hy, decide_eq_true e⟩)
      have h1 : canon c ≤ canon y := le_canon_float (hhi _ (List.mem_map.mpr ⟨c, hc, rfl⟩))
      have h2 := hge y hy hy'
      show Value.float (canon c) = Value.float (canon y)
      rw [Int.le_antisymm h1 h2]

end MinMax

/-! ## `CORR` and `COVAR_*`: `stat_degenerate` = `NULL` (ruling 291)

Ungrouped, Polars's `corr` of pairs with a side whose values are all equal
gives NaN, `0` or a number, by thread count and morsel size
(polars-corr-degenerate-ungrouped); the reference gives NULL (D30). The run
decides the case itself, exactly: NULL for fewer than two pairs or a side
whose values are all equal (`flatSide`, from Polars's `min` and `max`), NaN
where a value is NaN, else Polars's own `corr` (`Polars.corr_degenerate_null`).
`COVAR_*` take the NULL and NaN cases the same way (`covGuard_covStat`). -/

section Stats
open FloatCode Stat

/-- The code of a double of the reference: the one zero `0`, or `±(2m + 1)`
for a magnitude `m ≥ 1` (`FloatFormat.ofMag`). `canon` gives one for each
code a column holds. -/
def IsValueCode (c : Int) : Prop := c = 0 ∨ (c % 2 = 1 ∧ 3 ≤ c.natAbs)

omit [Boxes.Ambient] in
/-- Distinct doubles have distinct scaled values. -/
theorem scaled_inj {c d : Int} (hc : IsValueCode c) (hd : IsValueCode d)
    (h : scaled c = scaled d) : c = d := by
  unfold IsValueCode at hc hd
  unfold scaled at h
  rcases Int.natAbs_eq c with hc' | hc' <;> rcases Int.natAbs_eq d with hd' | hd' <;>
    split at h <;> split at h <;> omega

omit [Boxes.Ambient] in
/-- Lagrange's identity read backwards: `Σ (x − c)² = 0` makes every scaled
value `c`'s. -/
theorem scaled_eq_of_devSq_zero (c : Int) :
    ∀ cs : List Int, devSq c cs = 0 → ∀ x ∈ cs, scaled x = scaled c
  | [], _ => by simp
  | y :: cs, h => by
    have hn := devSq_nonneg c cs
    have hsq : 0 ≤ (scaled y - scaled c) * (scaled y - scaled c) := by
      rcases Int.le_total 0 (scaled y - scaled c) with h | h
      · exact Int.mul_nonneg h h
      · rw [← Int.neg_mul_neg]; exact Int.mul_nonneg (by omega) (by omega)
    have hs : devSq c (y :: cs) = (scaled y - scaled c) * (scaled y - scaled c) + devSq c cs := by
      simp only [devSq, List.map_cons, List.foldr_cons]
    rw [hs] at h
    have h0 : (scaled y - scaled c) * (scaled y - scaled c) = 0 := by omega
    have hy : scaled y = scaled c := by
      rcases Int.mul_eq_zero.mp h0 with h' | h' <;> omega
    intro x hx
    rcases List.mem_cons.mp hx with rfl | hx
    · exact hy
    · exact scaled_eq_of_devSq_zero c cs (by omega) x hx

omit [Boxes.Ambient] in
/-- **A side's numerator is `0` only where its doubles are all equal.** -/
theorem all_eq_of_comomentNum_zero {cs : List Int} (hc : ∀ x ∈ cs, IsValueCode x)
    (h : comomentNum cs = 0) : cs.all (· == cs.headD 0) = true := by
  cases cs with
  | nil => rfl
  | cons c cs =>
    rw [comomentNum_cons] at h
    have := comomentNum_nonneg cs
    have := devSq_nonneg c cs
    have hs := scaled_eq_of_devSq_zero c cs (by omega)
    simp only [List.headD_cons, List.all_cons, beq_self_eq_true, Bool.true_and, List.all_eq_true,
      beq_iff_eq]
    intro x hx
    exact scaled_inj (hc x (List.mem_cons_of_mem _ hx)) (hc c (List.mem_cons_self ..)) (hs x hx)

set_option exponentiation.threshold 2100 in
omit [Boxes.Ambient] in
/-- A NaN is past `fits`'s range. -/
theorem fits_false_of_nan {cs : List Int} (h : nan ∈ cs) : fits cs = false := by
  have hM : 2 ^ 1472 < maxMag := by
    rw [maxMag_def]
    exact Nat.lt_of_lt_of_le (Nat.pow_lt_pow_right (by decide) (by decide))
      (Nat.le_mul_of_pos_left _ (by decide))
  have hnan := nan_eq
  have hs : ¬ (scaled nan).natAbs ≤ 2 ^ 1472 := by
    unfold scaled
    generalize (2 : Nat) ^ 1472 = A at hM ⊢
    generalize nan = q at hnan ⊢
    generalize maxMag = M at hM hnan
    split <;> omega
  simp only [fits, Bool.and_eq_false_iff, List.all_eq_false]
  exact .inr ⟨nan, h, by simpa using hs⟩

/-- Is every value of a side the same double, as the run tests it: every
value NaN, or none NaN and Polars's `min` equal to its `max` (`==` of two
doubles that are not NaN: one zero). Polars's `min` and `max` skip NaN, so
`min = max` alone would call `[NaN, 1, 1]` flat. -/
def flatSide (rs : List Int) (mn mx : Value) : Bool :=
  rs.all (fun c => decide (canon c = nan)) ||
    (!rs.any (fun c => decide (canon c = nan)) && canonV mn == canonV mx)

omit [Boxes.Ambient] in
/-- **`min = max` holds exactly when the values are all equal up to `canon`**
(ruling 291), NaN read as the reference reads it: one NaN, equal to itself
and to nothing else. -/
theorem flatSide_iff {rs : List Int} {mn mx : Value} (hv : ∀ x ∈ rs, DoubleCode x)
    (hmn : MinIgnoreNan rs mn) (hmx : MaxIgnoreNan rs mx) :
    flatSide rs mn mx = (rs.map canon).all (· == (rs.map canon).headD 0) := by
  cases rs with
  | nil => rfl
  | cons r rs =>
    obtain ⟨c, hc, rfl, hlo⟩ := hmn
    obtain ⟨d, hd, rfl, hhi⟩ := hmx
    have hrhs : ((r :: rs).map canon).all (· == ((r :: rs).map canon).headD 0) = true ↔
        ∀ x ∈ r :: rs, canon x = canon r := by
      rw [List.all_eq_true]
      constructor
      · intro h x hx
        exact beq_iff_eq.mp (h _ (List.mem_map_of_mem hx))
      · intro h y hy
        obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hy
        exact beq_iff_eq.mpr (h x hx)
    apply Bool.eq_iff_iff.mpr
    rw [hrhs]
    simp only [flatSide, canonV, Bool.or_eq_true, Bool.and_eq_true, Bool.not_eq_true',
      List.all_eq_true, List.any_eq_false, decide_eq_true_eq, beq_iff_eq, Value.float.injEq]
    constructor
    · rintro (hall | ⟨hnone, hcd⟩) x hx
      · rw [hall x hx, hall r (List.mem_cons_self ..)]
      · have e : ∀ y ∈ r :: rs, canon y = canon c := fun y hy =>
          Int.le_antisymm (hcd ▸ hhi y hy (hnone y hy)) (hlo y hy (hnone y hy))
        rw [e x hx, e r (List.mem_cons_self ..)]
    · intro heq
      by_cases hr : canon r = nan
      · exact .inl fun x hx => (heq x hx).trans hr
      · exact .inr ⟨fun x hx e => hr ((heq x hx).symm.trans e), by rw [heq c hc, heq d hd]⟩

/-- `CORR` as the run writes it: NULL for fewer than two pairs or a flat side
(`flatSide`, of the codes `xs` and `ys` Polars holds on each side, with its
`min` and `max` of them), NaN where a value is NaN, else Polars's `body`. -/
def corrGuard (vs : List Value) (xs ys : List Int) (mnx mxx mny mxy body : Value) : Value :=
  if decide ((pairsOf vs).length < 2) || flatSide xs mnx mxx || flatSide ys mny mxy then .null
  else if anyCode (fun c => decide (nan ≤ c)) (pairCodes (pairsOf vs)) then .float nan
  else body

omit [Boxes.Ambient] in
theorem canon_pairsOf {vs : List Value} {p : Int × Int} (hp : p ∈ pairsOf vs) :
    canon p.1 = p.1 ∧ canon p.2 = p.2 := by
  simp only [pairsOf, List.mem_filterMap] at hp
  obtain ⟨v, -, hv⟩ := hp
  match v, hv with
  | .list [.float a, .float b], hv =>
    simp only [Option.some.injEq] at hv
    subst hv
    exact ⟨canon_idem a, canon_idem b⟩

omit [Boxes.Ambient] in
/-- A NaN among the pairs' codes is one of the sides' codes, `nan` itself. -/
theorem nan_mem_of_anyCode {ps : List (Int × Int)}
    (hle : ∀ p ∈ ps, p.1 ≤ nan ∧ p.2 ≤ nan) (hcan : ∀ p ∈ ps, canon p.1 = p.1 ∧ canon p.2 = p.2)
    (h : anyCode (fun c => decide (nan ≤ c)) (pairCodes ps) = true) :
    nan ∈ ps.map (·.1) ++ ps.map (·.2) := by
  simp only [anyCode, pairCodes, List.any_flatMap, List.any_eq_true, List.any_cons, List.any_nil,
    Bool.or_false, Bool.or_eq_true, decide_eq_true_eq] at h
  obtain ⟨p, hp, h⟩ := h
  simp only [List.mem_append, List.mem_map]
  rcases h with h | h
  · rw [(hcan p hp).1] at h; exact .inl ⟨p, hp, by have := (hle p hp).1; omega⟩
  · rw [(hcan p hp).2] at h; exact .inr ⟨p, hp, by have := (hle p hp).2; omega⟩

omit [Boxes.Ambient] in
theorem nonFinite_of_anyCode {vs : List Value}
    (h : anyCode (fun c => decide (nan ≤ c)) vs = true) : nonFinite vs = some nan := by
  simp [nonFinite, h]

set_option exponentiation.threshold 2200 in
/-- **`Polars.corr_degenerate_null`**: the written `CORR` gives what `corrStat`
allows on every input without an infinity (where the written plan raises,
#257), wherever Polars's own `body` does on pairs without a NaN: NULL exactly
where the reference says, by `flatSide_iff`, and the reference's NaN. -/
theorem corr_degenerate_null {t : StatTol} {vs : List Value} {xs ys : List Int}
    {mnx mxx mny mxy body : Value}
    (hdx : ∀ x ∈ xs, DoubleCode x) (hdy : ∀ y ∈ ys, DoubleCode y)
    (hx : xs.map canon = (pairsOf vs).map (·.1)) (hy : ys.map canon = (pairsOf vs).map (·.2))
    (hmnx : MinIgnoreNan xs mnx) (hmxx : MaxIgnoreNan xs mxx)
    (hmny : MinIgnoreNan ys mny) (hmxy : MaxIgnoreNan ys mxy)
    (hcode : ∀ p ∈ pairsOf vs, IsValueCode p.1 ∧ IsValueCode p.2)
    (hfin : anyCode (fun c => decide (nan ≤ c)) (pairCodes (pairsOf vs)) = false →
      corrStat t vs body) :
    corrStat t vs (corrGuard vs xs ys mnx mxx mny mxy body) := by
  have hfx := flatSide_iff hdx hmnx hmxx
  have hfy := flatSide_iff hdy hmny hmxy
  rw [hx] at hfx
  rw [hy] at hfy
  have hle : ∀ p ∈ pairsOf vs, p.1 ≤ nan ∧ p.2 ≤ nan := fun p hp => by
    have h1 : p.1 ∈ xs.map canon := hx ▸ List.mem_map_of_mem hp
    have h2 : p.2 ∈ ys.map canon := hy ▸ List.mem_map_of_mem hp
    obtain ⟨x, hxm, ex⟩ := List.mem_map.mp h1
    obtain ⟨y, hym, ey⟩ := List.mem_map.mp h2
    constructor
    · rw [← ex]; exact canon_le_nan (hdx x hxm)
    · rw [← ey]; exact canon_le_nan (hdy y hym)
  have hap : AggFn.corr.apply vs = corrOf vs := by cases vs <;> rfl
  unfold corrGuard
  rw [hfx, hfy]
  by_cases hD : (pairsOf vs).length < 2 ∨
      ((pairsOf vs).map (·.1)).all (· == ((pairsOf vs).map (·.1)).headD 0) = true ∨
      ((pairsOf vs).map (·.2)).all (· == ((pairsOf vs).map (·.2)).headD 0) = true
  · have hg : (decide ((pairsOf vs).length < 2) ||
        ((pairsOf vs).map (·.1)).all (· == ((pairsOf vs).map (·.1)).headD 0) ||
        ((pairsOf vs).map (·.2)).all (· == ((pairsOf vs).map (·.2)).headD 0)) = true := by
      rw [Bool.or_eq_true, Bool.or_eq_true]
      rcases hD with h | h | h
      · exact .inl (.inl (decide_eq_true h))
      · exact .inl (.inr h)
      · exact .inr h
    simp only [hg, ↓reduceIte]
    unfold corrStat
    simp only [hD, ↓reduceIte]
  · obtain ⟨hlen, hrest⟩ := not_or.mp hD
    obtain ⟨hflx, hfly⟩ := not_or.mp hrest
    have hg : (decide ((pairsOf vs).length < 2) ||
        ((pairsOf vs).map (·.1)).all (· == ((pairsOf vs).map (·.1)).headD 0) ||
        ((pairsOf vs).map (·.2)).all (· == ((pairsOf vs).map (·.2)).headD 0)) = false := by
      rw [Bool.or_eq_false_iff, Bool.or_eq_false_iff]
      exact ⟨⟨decide_eq_false hlen, Bool.eq_false_iff.mpr hflx⟩, Bool.eq_false_iff.mpr hfly⟩
    simp only [hg, Bool.false_eq_true, ↓reduceIte]
    by_cases hn : anyCode (fun c => decide (nan ≤ c)) (pairCodes (pairsOf vs)) = true
    · simp only [hn, ↓reduceIte]
      have hnf := nonFinite_of_anyCode hn
      have hfit := fits_false_of_nan (nan_mem_of_anyCode hle (fun p hp => canon_pairsOf hp) hn)
      have hnx : comomentNum ((pairsOf vs).map (·.1)) ≠ 0 := fun h0 =>
        hflx (all_eq_of_comomentNum_zero (fun c hc => by
          obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hc; exact (hcode p hp).1) h0)
      have hny : comomentNum ((pairsOf vs).map (·.2)) ≠ 0 := fun h0 =>
        hfly (all_eq_of_comomentNum_zero (fun c hc => by
          obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hc; exact (hcode p hp).2) h0)
      have hc : (decide ((pairsOf vs).length < 2) || comomentNum ((pairsOf vs).map (·.1)) == 0 ||
          comomentNum ((pairsOf vs).map (·.2)) == 0) = false := by
        simp [hlen, hnx, hny]
      unfold corrStat
      simp only [hD, hfit, hnf, Bool.false_eq_true, reduceCtorEq, ↓reduceIte, hap]
      unfold corrOf
      simp only [hc, Bool.false_eq_true, ↓reduceIte, hnf]
    · simp only [Bool.not_eq_true] at hn
      simp only [hn, Bool.false_eq_true, ↓reduceIte]
      exact hfin hn

/-- `COVAR_SAMP` (`sample`) and `COVAR_POP` as the run writes them: NULL
without pairs or for a sample of one, NaN where a value is NaN, else Polars's
`body`. -/
def covGuard (sample : Bool) (vs : List Value) (body : Value) : Value :=
  if (pairsOf vs).isEmpty || (sample && (pairsOf vs).length == 1) then .null
  else if anyCode (fun c => decide (nan ≤ c)) (pairCodes (pairsOf vs)) then .float nan
  else body

set_option exponentiation.threshold 2200 in
/-- **The written `COVAR_*` is sound** (`nan_through` on Polars's `cov`): it gives what `covStat`
allows on every input without an infinity, wherever Polars's own `body` does
on pairs without a NaN. -/
theorem covGuard_covStat {t : StatTol} {sample : Bool} {vs : List Value} {body : Value}
    (hle : ∀ p ∈ pairsOf vs, p.1 ≤ nan ∧ p.2 ≤ nan)
    (hfin : anyCode (fun c => decide (nan ≤ c)) (pairCodes (pairsOf vs)) = false →
      covStat t sample vs body) :
    covStat t sample vs (covGuard sample vs body) := by
  have hap : (AggFn.cov sample).apply vs = covOf sample vs := by cases vs <;> rfl
  unfold covGuard
  by_cases hD : (pairsOf vs).isEmpty = true ∨ (sample = true ∧ (pairsOf vs).length = 1)
  · have hg : ((pairsOf vs).isEmpty || (sample && (pairsOf vs).length == 1)) = true := by
      rcases hD with h | ⟨h1, h2⟩
      · simp [h]
      · simp [h1, h2]
    simp only [hg, ↓reduceIte]
    unfold covStat
    simp only [hD, ↓reduceIte]
  · have hg : ((pairsOf vs).isEmpty || (sample && (pairsOf vs).length == 1)) = false := by
      rw [Bool.or_eq_false_iff]
      refine ⟨Bool.eq_false_iff.mpr fun h => hD (.inl h), ?_⟩
      cases sample
      · rfl
      · exact beq_eq_false_iff_ne.mpr fun h => hD (.inr ⟨rfl, h⟩)
    simp only [hg, Bool.false_eq_true, ↓reduceIte]
    by_cases hn : anyCode (fun c => decide (nan ≤ c)) (pairCodes (pairsOf vs)) = true
    · simp only [hn, ↓reduceIte]
      have hnf := nonFinite_of_anyCode hn
      have hfit := fits_false_of_nan (nan_mem_of_anyCode hle (fun p hp => canon_pairsOf hp) hn)
      unfold covStat
      simp only [hD, hfit, hnf, Bool.false_eq_true, reduceCtorEq, ↓reduceIte, hap]
      unfold covOf
      simp only [hg, Bool.false_eq_true, ↓reduceIte, hnf]
    · simp only [Bool.not_eq_true] at hn
      simp only [hn, Bool.false_eq_true, ↓reduceIte]
      exact hfin hn

end Stats

/-! ## Decimals: `decimal_rescale` = `TIE_AWAY_FROM_ZERO` -/

/-- `decimal_round_half_away`: `(|u| + 5·10ᵏ⁻¹) // 10ᵏ`, with `u`'s sign. -/
def decimalRoundHalfAway (k : Nat) (u : Int) : Int :=
  let q : Int := ((u.natAbs + 5 * 10 ^ (k - 1)) / 10 ^ k : Nat)
  if u < 0 then -q else q

omit [Boxes.Ambient] in
/-- **`Polars.decimal_round_half_away`**: the shimmed rescale is the
reference's (`roundDiv10`, `UnFn.dround`), on 128 bits: `|u| < 10³⁸`, so
`|u| + 5·10ᵏ⁻¹` fits. -/
theorem decimal_round_half_away {k : Nat} (hk : 0 < k) (u : Int) :
    decimalRoundHalfAway k u = roundDiv10 k u := by
  have h : 10 ^ k / 2 = 5 * 10 ^ (k - 1) := by
    obtain ⟨j, rfl⟩ : ∃ j, k = j + 1 := ⟨k - 1, by omega⟩
    rw [Nat.pow_succ, Nat.add_sub_cancel]
    omega
  simp only [decimalRoundHalfAway, roundDiv10, h]

/-- `decimal_div_half_away`: with `|x| = a·|n| + b`, `a·10ᵏ + ⌊(2b·10ᵏ + |n|) / 2|n|⌋`,
negated where `x` and `n` differ in sign. -/
def decimalDivHalfAway (x n : Int) (k : Nat) : Int :=
  let an := n.natAbs
  let ax := x.natAbs
  let q : Int := ((ax / an) * 10 ^ k + (2 * (ax % an) * 10 ^ k + an) / (2 * an) : Nat)
  if (x < 0) = (n < 0) then q else -q

omit [Boxes.Ambient] in
/-- **`Polars.decimal_div_half_away`**: the shimmed quotient is the
reference's (`roundDivInt?`, `BinFn.ddiv`) of the dividend at `k` more
places, a decimal `AVG` (`decimalAvgs`) or `sverify_decimal_div`. The
split keeps every step within 128 bits (`_polars_shims.decimal_div_half_away`). -/
theorem decimal_div_half_away {n : Int} (hn : n ≠ 0) (x : Int) (k : Nat) :
    roundDivInt? (x * 10 ^ k) n = some (decimalDivHalfAway x n k) := by
  have hT : (0 : Int) < 10 ^ k := Int.pow_pos (by decide)
  have han : 0 < n.natAbs := Int.natAbs_pos.2 hn
  have habs : (x * 10 ^ k).natAbs = x.natAbs * 10 ^ k := by
    rw [Int.natAbs_mul, Int.natAbs_pow]; rfl
  have hsign : (x * 10 ^ k < 0) = (x < 0) := by
    apply propext; constructor
    · intro h; exact Int.lt_of_not_ge fun h0 => absurd h (Int.not_lt.2 (Int.mul_nonneg h0 (Int.le_of_lt hT)))
    · intro h; exact Int.mul_neg_of_neg_of_pos h hT
  have key : (2 * (x.natAbs * 10 ^ k) + n.natAbs) / (2 * n.natAbs)
      = (x.natAbs / n.natAbs) * 10 ^ k
        + (2 * (x.natAbs % n.natAbs) * 10 ^ k + n.natAbs) / (2 * n.natAbs) := by
    generalize x.natAbs = ax, n.natAbs = an at *
    generalize hA : ax / an = A
    generalize hR : ax % an = R
    have hd : an * A + R = ax := by rw [← hA, ← hR]; exact Nat.div_add_mod ax an
    subst hd
    have : 2 * ((an * A + R) * 10 ^ k) + an
        = (2 * R * 10 ^ k + an) + 2 * an * (A * 10 ^ k) := by
      simp only [Nat.add_mul, Nat.mul_add, Nat.mul_assoc]
      omega
    rw [this, Nat.add_mul_div_left _ _ (by omega), Nat.add_comm]
  unfold roundDivInt? decimalDivHalfAway
  simp only [hn, ite_false, habs, hsign, key]

/-! ## Strings: `string_positions` -/

/-- Does `t` occur in `cs`? What `str.find` being not NULL says
(polars-strpos-2). -/
def occurs (t : List Char) : List Char → Bool
  | [] => t.isPrefixOf []
  | c :: cs => t.isPrefixOf (c :: cs) || occurs t cs

/-- The characters of the first part of `s.str.split(t)`: those before the
first `t`, or all of them (polars-strpos-2). -/
def splitFirstLen (t : List Char) : List Char → Nat
  | [] => 0
  | c :: cs => if t.isPrefixOf (c :: cs) then 0 else splitFirstLen t cs + 1

/-- `strpos_chars`: 1 for an empty `t`, 0 where `t` does not occur, else one
more than the characters before it. -/
def strposChars (s t : String) : Int :=
  if t.toList = [] then 1
  else if !occurs t.toList s.toList then 0
  else splitFirstLen t.toList s.toList + 1

omit [Boxes.Ambient] in
theorem findFrom_eq (t : List Char) : ∀ (cs : List Char) (i : Nat),
    Text.findFrom t cs i = if occurs t cs then some (i + splitFirstLen t cs) else none
  | [], i => by
    unfold Text.findFrom
    by_cases hp : t.isPrefixOf [] <;> simp [occurs, splitFirstLen, hp]
  | c :: cs, i => by
    unfold Text.findFrom
    by_cases hp : t.isPrefixOf (c :: cs)
    · simp [occurs, splitFirstLen, hp]
    · simp only [hp, ite_false, Bool.false_eq_true, occurs, splitFirstLen, Bool.false_or]
      rw [findFrom_eq t cs (i + 1)]
      split <;> simp; omega

omit [Boxes.Ambient] in
/-- **`Polars.strpos_chars`**: the shimmed position is the reference's
(`Text.strpos`), up to the size cap every position stays below. -/
theorem strpos_chars (s t : String) : Text.strpos s t = Text.capped (strposChars s t) := by
  unfold Text.strpos strposChars
  rw [findFrom_eq]
  by_cases he : t.toList = []
  · rw [he]
    cases hs : s.toList <;> simp [occurs, List.isPrefixOf, splitFirstLen]
  · simp only [he, ite_false]
    by_cases ho : occurs t.toList s.toList
    · simp [ho, Int.add_comm]
    · simp [ho]

/-! ## Sorts: `null_order` and `tie_order` -/

omit [Boxes.Ambient] in
/-- **`Polars.tie_order`**: Polars's sort with `maintain_order=True` is
stable (polars-sort-stability-streaming): its rows, each with its input position, are a
permutation of the input sorted by the keys and, among ties, by position
(`zipIdxLE`). Any such result is `Rel.eval`'s, `List.mergeSort`, for a total
preorder of the keys (`sortLe`'s, `sortLe_totalPre`). -/
theorem tie_order (le : Row → Row → Bool) (htrans : ∀ a b c, le a b → le b c → le a c)
    (htotal : ∀ a b, le a b || le b a) (rows : List Row) (out : List (Row × Nat))
    (hperm : out.Perm rows.zipIdx) (hsorted : out.Pairwise fun a b => List.zipIdxLE le a b) :
    out.map (·.1) = rows.mergeSort le := by
  rw [← List.mergeSort_zipIdx]
  congr 1
  have hs := List.pairwise_mergeSort (List.zipIdxLE_trans htrans) (List.zipIdxLE_total htotal)
    rows.zipIdx (le := List.zipIdxLE le)
  have hp := List.mergeSort_perm rows.zipIdx (List.zipIdxLE le)
  refine List.Perm.eq_of_pairwise (fun a b ha hb hab hba => ?_) hsorted hs (hperm.trans hp.symm)
  -- Two entries that tie both ways have one position, hence are one entry.
  have ha' := List.mem_zipIdx' (hperm.mem_iff.mp ha)
  have hb' := List.mem_zipIdx' (hp.mem_iff.mp hb)
  obtain ⟨a1, a2⟩ := a
  obtain ⟨b1, b2⟩ := b
  simp only [List.zipIdxLE] at hab hba
  have h12 : a2 = b2 := by
    by_cases h1 : le a1 b1 <;> by_cases h2 : le b1 a1 <;> simp [h1, h2] at hab hba <;> omega
  subst h12
  simp only [Prod.mk.injEq, and_true]
  exact ha'.2.trans hb'.2.symm

/-! ## Guards: a precondition checked on the data -/

/-- `int_overflows`: the exact (128-bit) result leaves 64 bits. -/
def intOverflows (w : Int) : Bool := decide (w < FloatCode.minI64) || decide (FloatCode.maxI64 < w)

omit [Boxes.Ambient] in
/-- **`Polars.int_overflows`**: the flag is the reference's `wraps` issue of
`+`, `-`, `*` (`BinFn.issue`). -/
theorem intOverflows_eq (w : Int) : intOverflows w = !inI64 w := by
  simp only [intOverflows, inI64, between]
  by_cases h1 : FloatCode.minI64 ≤ w <;> by_cases h2 : w ≤ FloatCode.maxI64 <;> simp [h1, h2] <;> omega

theorem int_overflows (f : BinFn) (hf : f = .add ∨ f = .sub ∨ f = .mul) (a b : Int) :
    intOverflows (match f with | .add => a + b | .sub => a - b | _ => a * b) =
      (f.issue (.int a) (.int b)).isSome := by
  rcases hf with rfl | rfl | rfl <;>
    simp only [BinFn.issue, wrapNum, BinFn.apply, Value.numOf?, wrapIf, intOverflows_eq,
      Bool.false_eq_true, ↓reduceIte] <;>
    split <;> simp_all

/-- `div_overflows`: `MIN / -1`. -/
def divOverflows (a b : Int) : Bool := a == FloatCode.minI64 && b == -1

/-- **`Polars.div_overflows`**: on 64-bit integers and a divisor that is not
zero, the flag is the reference's overflow of `/`. -/
theorem div_overflows {a b : Int} (ha : inI64 a = true) (hb : b ≠ 0) :
    divOverflows a b = (BinFn.idiv.issue (.int a) (.int b)).isSome := by
  simp only [inI64, between, Bool.and_eq_true, decide_eq_true_eq] at ha
  have hmin : FloatCode.minI64 = -(2 ^ 63) := rfl
  have hmax : FloatCode.maxI64 = 2 ^ 63 - 1 := rfl
  simp only [divOverflows, BinFn.issue, hb, ite_false]
  by_cases h : a = FloatCode.minI64 ∧ b = -1
  · obtain ⟨rfl, rfl⟩ := h
    decide
  · have hfit : inI64 (a.tdiv b) = true := by
      simp only [inI64, between, Bool.and_eq_true, decide_eq_true_eq]
      rw [hmin, hmax] at ha ⊢
      have hq := Int.natAbs_tdiv a b
      by_cases hb1 : b.natAbs = 1
      · rcases Int.natAbs_eq b with e | e <;> rw [hb1] at e <;> subst e
        · simp; omega
        · have : a ≠ -(2 ^ 63) := fun e => h ⟨by rw [hmin]; exact e, rfl⟩
          simp; omega
      · have h2 : 2 ≤ b.natAbs := by omega
        have : a.natAbs.div b.natAbs ≤ a.natAbs / 2 := Nat.div_le_div_left h2 (by omega)
        have : (a.tdiv b).natAbs ≤ 2 ^ 62 := by
          rw [hq]; change a.natAbs / b.natAbs ≤ _ at *; omega
        omega
    have hne : ¬ (a == FloatCode.minI64 && b == -1) = true := by simpa using h
    simp [hfit, hne]

/-- `zero_divisor`: a divisor of 0 for a value that is not NULL. -/
def zeroDivisor (v : Value) (b : Int) : Bool := v != .null && b == 0

/-- **`Polars.zero_divisor`**: the flag is the reference's division by zero of
integers (`BinFn.issue`). -/
theorem zero_divisor (f : BinFn) (hf : f = .idiv ∨ f = .imod) (a b : Int) :
    zeroDivisor (.int a) b = (f.issue (.int a) (.int b) == some .divByZero) := by
  rcases hf with rfl | rfl <;> by_cases h : b = 0 <;> simp [zeroDivisor, BinFn.issue, h] <;>
    split <;> simp [show (b == 0) = false from by simpa using h] <;> decide

/-- `sum_leaves_i64` of the exact (128-bit) sum. -/
def sumLeavesI64 (total : Int) : Bool := intOverflows total

omit [Boxes.Ambient] in
/-- **`Polars.sum_leaves_i64`** (A3): the guard flags a group exactly where
the reference's integer `SUM` leaves 64 bits (`Measure.sumOk`, `sumWraps`). -/
theorem sum_leaves_i64 (m : Measure) (hm : m.sumDigits = none) (vs : List Int) :
    sumLeavesI64 (sum0 vs) = !m.sumOk (intSum (vs.map .int)) := by
  simp only [sumLeavesI64, intOverflows_eq, sum0, Measure.sumOk, sumFits, hm, intSum_map_int]

/-- `sum_makes_nan`: a group holds both `+∞` and `-∞`. -/
def sumMakesNan (vs : List Value) : Bool :=
  vs.contains (.float FloatCode.posInf) && vs.contains (.float FloatCode.negInf)

/-- **`Polars.sum_makes_nan`** (B1): the guard flags a group exactly where the
reference's double `SUM` or `AVG` would make a NaN (`AggFn.makesNan`), which
it raises on; Polars gives NaN (polars-nonfinite-aggregates). -/
theorem sum_makes_nan (f : AggFn) (hf : f = .fsum ∨ f = .avg) (vs : List Value) :
    sumMakesNan vs = f.makesNan vs := by
  rcases hf with rfl | rfl <;> rfl

/-- `fractional_power_of_negative`: a negative base, `-∞` included, to a
finite power that is not a whole number (`-∞ ≤ x < 0`, `y` finite, `floor y ≠ y`).
The codes below `-∞` (`-0.0` and the negative NaN) are not negative bases, as the
Python guard's `x < 0.0` has it (#4441 W18). -/
def fractionalPowerOfNegative (x y : Int) : Bool :=
  decide (FloatCode.negInf ≤ x) && decide (x < 0) && decide (FloatCode.negInf < y) &&
    decide (y < FloatCode.posInf) && FloatCode.floor y != y

/-- **`Polars.fractional_power_of_negative`**: on every code, the guard flags a row
exactly where the reference's `power` raises a domain error: a finite negative base
(`nanCase`) or `-∞` (`negInfPow`) to a finite non-integer power. Polars computes
`x ** 0.5` as `sqrt(x)`, NaN for `-∞`, where IEEE's `pow` gives `+∞`. -/
theorem fractional_power_of_negative (a b : Int) :
    fractionalPowerOfNegative a b = (BinFn.fpow.issue (.float a) (.float b) == some .domain) := by
  simp only [fractionalPowerOfNegative, BinFn.issue, negInfPow, nanIssue, nanCase]
  by_cases hlt : a < FloatCode.negInf
  · -- `-0.0` and the negative NaN: neither a finite negative base nor `-∞`.
    have h1 : ¬a = FloatCode.negInf := by omega
    have h2 : ¬FloatCode.negInf < a := by omega
    have h3 : ¬FloatCode.negInf ≤ a := by omega
    simp [*]
  by_cases h1 : a = FloatCode.negInf
  · subst h1
    have : FloatCode.negInf < 0 := fp64.negInf_lt_zero
    by_cases hb1 : FloatCode.negInf < b <;> by_cases hb2 : b < FloatCode.posInf <;>
      by_cases hf : FloatCode.floor b = b <;> simp [*]
  · have h2 : FloatCode.negInf < a := by omega
    have h3 : FloatCode.negInf ≤ a := by omega
    by_cases h0 : a < 0 <;> by_cases hb1 : FloatCode.negInf < b <;>
      by_cases hb2 : b < FloatCode.posInf <;> by_cases hf : FloatCode.floor b = b <;> simp [*]

/-- `agg_makes_infinite`: finite values, an infinite aggregate. -/
def aggMakesInfinite (result : Value) (vs : List Value) : Bool :=
  vs.all finiteValue && Value.isInf result

/-- **`Polars.agg_makes_infinite`** (A4): on the aggregate the reference
computes, the guard flags a group exactly where `Measure.makesInf` does.
Polars sums in its own order (`sum_order = ANY`, polars-sum-float-streaming), so on
Polars it flags the groups whose own sum overflows: the same groups but at
the edge, where one order's rounding overflows and another's does not. -/
theorem agg_makes_infinite (m : Measure) (hm : m.fn.infAgg = true) (grp : Relation) :
    aggMakesInfinite (m.eval grp) (m.inputs grp) = m.makesInf grp := by
  simp [aggMakesInfinite, Measure.makesInf, hm]

/-! ## The error side: no shim for a verified plan -/

/-- Polars's integer `+`, `-`, `*` wrap around (polars-int-arith). -/
def wrap64 (x : Int) : Int := (x + 2 ^ 63) % 2 ^ 64 - 2 ^ 63

omit [Boxes.Ambient] in
theorem wrap64_of_inI64 {x : Int} (h : inI64 x = true) : wrap64 x = x := by
  simp only [inI64, between, Bool.and_eq_true, decide_eq_true_eq] at h
  have hmin : FloatCode.minI64 = -(2 ^ 63) := rfl
  have hmax : FloatCode.maxI64 = 2 ^ 63 - 1 := rfl
  unfold wrap64; omega

/-- Polars's `Int128` `*` wraps around past `2¹²⁷` too (polars-int-arith). -/
def wrap128 (x : Int) : Int := (x + 2 ^ 127) % 2 ^ 128 - 2 ^ 127

omit [Boxes.Ambient] in
theorem wrap128_of_lt {x : Int} (h1 : -2 ^ 127 ≤ x) (h2 : x < 2 ^ 127) : wrap128 x = x := by
  unfold wrap128; omega

end Substrait.Polars
