import Sverify.Core.Conversions
import Sverify.Core.Order
import Sverify.Core.Dedup
import Sverify.Core.FloatMoments

/-!
# Aggregation

`AggregateRel` with one grouping set: the output has one row per distinct
value of the grouping expressions (in order of first occurrence), holding
those values followed by one value per measure. Without grouping
expressions there is exactly one output row, even for an empty input.

A measure is `COUNT`, `SUM`, `MIN`, `MAX`, `AVG` or `ARRAY_AGG` (`collect`,
whose rows may be ordered) of an expression, over the
rows that pass its `FILTER` (if any), skipping NULLs, and over distinct
values only for `COUNT(DISTINCT …)` and friends. On no values `COUNT` is 0
and the others are NULL:

* `SUM` of integers wraps around modulo 2⁶⁴; since wrapping addition is
  associative, the result is the true sum unless that leaves 64 bits.
  `SUM` here is the true sum, and `analysis/Sverify/Analysis/Safety.lean` warns.
* `SUM` and `AVG` of doubles round, in an order SQL does not promise;
  here they are the exact sum rounded once, whatever the order (D25).
  `AVG` of integers is the
  `AVG` of their conversions to double, which the parser makes explicit.
* `MIN` and `MAX` use the same order as `ORDER BY` (`Value.le`).
* Grouping compares values exactly; doubles have one zero and one NaN
  (`core/Sverify/Core/Float.lean`), so -0.0 and 0.0 are one group, and NULLs
  group together.
-/

namespace Substrait
variable [Boxes.Ambient]

/-! ## Measures -/

inductive AggFn where
  /-- `COUNT` of the non-NULL values (`COUNT(*)` counts a literal). -/
  | count
  /-- `SUM` of integers, exactly. -/
  | sum
  /-- `SUM` and `AVG` of doubles: the exact sum rounded once (`floatSumCR`,
  `floatAvgCR`; D25), a function of the multiset of values. -/
  | fsum | avg
  /-- `MIN` and `MAX` by `Value.le`. -/
  | min | max
  /-- `ARRAY_AGG`: the list of the values, in the measure's `sort` order. -/
  | collect
  /-- `AVG` of integers with an integer result (Substrait's `avg` of `i64`,
  #209): the exact mean, truncated toward zero. It always fits, and lies
  between the smallest and largest value (`clampInts` changes nothing for
  integers; it spares the contract checker the division, #237). -/
  | iavg
  /-- `BIT_AND`, `BIT_OR`, `BIT_XOR` of 64-bit integers (#53): the operation
  folded over the values (the parser gives only these three). -/
  | bit (op : BitOp)
  /-- `VARIANCE` (`sqrt := false`) and `STDDEV` of doubles, of a sample
  (`n - 1`) or a population (`n`), #54: the exact moments rounded once
  (`varOf`; D30), and NULL where the definition has no value: no values, or a
  sample of one. Engines keep their own algorithms and stay within the plan's
  bound of that value. -/
  | var (sample sqrt : Bool)
  /-- `FIRST` (`last := false`) and `LAST` of the values in the measure's
  `sort` order (#55), as `ARRAY_AGG(x ORDER BY …)[1]` and its last element:
  NULLs skipped, NULL without values. Ties make it depend on the engine, as
  for `collect`, which `Rel.windowsTotal` reports; without a sort every row
  ties (an engine may even pick each measure's value from another row), so
  contracts see only the values' range (`Measure.abs`). -/
  | pick (last : Bool)
  /-- `COVAR_SAMP`/`COVAR_POP` and `CORR` of pairs of doubles (#54), whose
  argument is `pair x y` (rows with a NULL skipped): the exact moments rounded
  once (`covOf`, `corrOf`; D30), or NULL where the definition has no value.
  Engines keep their own algorithms and stay within the plan's bound of that
  value. `CORR` is NULL, as the SQL standard says, for fewer than two
  pairs or a side whose values are all equal (some engines give NaN there). -/
  | cov (sample : Bool)
  | corr
  /-- `STRING_AGG(x, sep ORDER BY …)` (Ibis's `group_concat`, #55): the strings
  in the measure's `sort` order, joined by the constant `sep`; NULLs skipped,
  NULL without values. Ties make it depend on the engine, as for `pick`. -/
  | concat (sep : String)
  /-- An aggregate black box (`core/Sverify/Core/BlackBox.lean`, #325): the
  table's row `name`, its `empty` value without values. -/
  | bbox (name : String)
  /-- `QUANTILE_DISC(x, q)` (`cont := false`) and `QUANTILE_CONT(x, q)` of the
  values (#53), for the exact decimal `q = num / 10 ^ scale` in `[0, 1]`
  (the parser refuses others); `MEDIAN` is `QUANTILE_CONT(x, 0.5)`. NULLs
  skipped, NULL without values. Of the `n` values in order (`sortVals`), the
  discrete one is the one at position `⌈n·q⌉` (counting from 1, at least the
  first), and the continuous one, of doubles, interpolates linearly between
  the neighbours at `⌊(n−1)·q⌋` and `⌈(n−1)·q⌉` (`contValue`). Engines round
  the interpolation their own way, so the reference allows any double
  between the two neighbours (`contAllowed`). -/
  | quantile (cont : Bool) (num scale : Nat)
  /-- `MODE(x ORDER BY …)` (#53): the most frequent value, and of the values
  that tie, the first in the measure's `sort` order (by first occurrence). NULLs skipped, NULL without values. Ties in the sort
  order make it depend on the engine, as for `pick`. -/
  | mode
  deriving Repr, DecidableEq

structure Measure where
  fn : AggFn
  arg : Expr
  /-- `fn(DISTINCT arg)` -/
  distinct : Bool := false
  /-- `fn(arg) FILTER (WHERE cond)` -/
  filter : Option Expr := none
  /-- `fn(arg ORDER BY …)`: the order of the rows, for `collect`. -/
  sort : List SortKey := []
  deriving Repr, DecidableEq

def Measure.refsLt (n : Nat) (m : Measure) : Prop :=
  m.arg.refsLt n ∧ ∀ c ∈ m.filter, c.refsLt n

/-- The expressions of a measure (its filter, and its argument on the rows the filter
keeps, `Measure.Evaluates`), and the columns it orders the rows by. -/
def Measure.exprs (m : Measure) : List Expr :=
  m.arg :: m.filter.toList ++ m.sort.map (.field ·.col)

/-- The columns a measure reads: those of its argument, its filter and its sort keys. -/
def Measure.cols (m : Measure) : List Nat := m.exprs.flatMap Expr.cols

/-- The rows a measure looks at: those passing its filter. -/
def Measure.kept (m : Measure) (rows : Relation) (I : Impl := Impl.lean) : Relation :=
  match m.filter with
  | none => rows
  | some c => rows.filter fun row => (c.eval row I).isTrue

/-- `m` evaluates `e` on an input row: its filter on every row, and its argument where the
filter keeps the row. -/
def Measure.Evaluates (m : Measure) (row : Row) (I : Impl) (e : Expr) : Prop :=
  e ∈ m.filter ∨ e = m.arg ∧ ∀ c ∈ m.filter, (c.eval row I).isTrue = true

/-- An aggregation evaluates `e` on an input row: its grouping expressions on every row, and
what its measures evaluate there (`Measure.Evaluates`). -/
def AggEvaluates (gs : List Expr) (ms : List Measure) (row : Row) (I : Impl) (e : Expr) : Prop :=
  e ∈ gs ∨ ∃ m ∈ ms, m.Evaluates row I e

/-- The values a measure aggregates: its argument on the kept rows, without
NULLs, and without repetitions for `DISTINCT` (up to canonical codes,
`distinctVals`). It compares so under every table: a measure's read of `rel.keys`
(`Measure.reads`) keeps the statements to tables where that is right (ruling 550). -/
def Measure.inputs (m : Measure) (rows : Relation) (I : Impl := Impl.lean) : List Value :=
  let vs := ((m.kept rows I).map fun row => m.arg.eval row I).filter (· != .null)
  if m.distinct then distinctVals vs else vs

/-- The sum of the integers among `vs`, and of the unscaled values of its
decimals (a column has one scale). -/
def intSum : List Value → Int
  | [] => 0
  | .int i :: vs | .dec _ i :: vs => i + intSum vs
  | _ :: vs => intSum vs

omit [Boxes.Ambient] in
theorem intSum_cons (v : Value) (vs : List Value) :
    intSum (v :: vs) = v.unscaled?.getD 0 + intSum vs := by
  cases v <;> simp [intSum]

/-- Is the value a decimal of scale `s`? -/
def Value.isDecOf (s : Nat) : Value → Bool
  | .dec t _ => t == s
  | _ => false

/-- Is `vs` a non-empty list of decimals of scale `s`? -/
def allDecOf (s : Nat) (vs : List Value) : Bool := !vs.isEmpty && vs.all (Value.isDecOf s)

/-- `SUM` of integers, or of decimals of one scale at that scale. A mix of
decimals with other values or other scales has no type; it adds the
unscaled integers, whatever the order of the values (#923). -/
def sumOf (vs : List Value) : Value :=
  match vs with
  | .dec s _ :: _ => if vs.all (Value.isDecOf s) then .dec s (intSum vs) else .int (intSum vs)
  | _ => .int (intSum vs)

omit [Boxes.Ambient] in
theorem intSum_perm {l l' : List Value} (h : l.Perm l') : intSum l = intSum l' := by
  induction h with
  | nil => rfl
  | cons x _ ih => cases x <;> simp [intSum, ih]
  | swap x y l => cases x <;> cases y <;> simp [intSum] <;> omega
  | trans _ _ ih₁ ih₂ => exact ih₁.trans ih₂

omit [Boxes.Ambient] in
/-- A `SUM`'s two outcomes: a decimal when all values are decimals of one
scale, an integer otherwise. -/
theorem sumOf_cases (vs : List Value) :
    (∃ s, allDecOf s vs = true ∧ sumOf vs = .dec s (intSum vs)) ∨
    ((∀ s, allDecOf s vs = false) ∧ sumOf vs = .int (intSum vs)) := by
  match vs with
  | [] => exact .inr ⟨fun _ => rfl, rfl⟩
  | .dec s x :: ws =>
    by_cases hall : (Value.dec s x :: ws).all (Value.isDecOf s) = true
    · exact .inl ⟨s, by simp only [allDecOf, hall]; rfl, by simp only [sumOf, hall, ite_true]⟩
    · refine .inr ⟨fun t => ?_, by simp [sumOf, hall]⟩
      by_cases hts : t = s
      · subst hts; simpa [allDecOf] using hall
      · simp [allDecOf, Value.isDecOf, Ne.symm hts]
  | .null :: ws | .bool _ :: ws | .int _ :: ws | .float _ :: ws | .date _ :: ws | .ts _ :: ws
  | .tod _ :: ws | .str _ :: ws | .list _ :: ws | .struct _ :: ws =>
    exact .inr ⟨fun t => by simp [allDecOf, Value.isDecOf], rfl⟩

omit [Boxes.Ambient] in
theorem allDecOf_perm {vs ws : List Value} (h : vs.Perm ws) (s : Nat) :
    allDecOf s vs = allDecOf s ws := by
  have hall : vs.all (Value.isDecOf s) = ws.all (Value.isDecOf s) := by
    apply Bool.eq_iff_iff.mpr
    simp only [List.all_eq_true]
    exact ⟨fun h' x hx => h' x (h.mem_iff.mpr hx), fun h' x hx => h' x (h.mem_iff.mp hx)⟩
  have hl := h.length_eq
  have he : vs.isEmpty = ws.isEmpty := by
    cases vs <;> cases ws <;> simp_all
  simp only [allDecOf, hall, he]

omit [Boxes.Ambient] in
/-- Two lists of decimals of scales `s` and `t` with a value in common: `s = t`. -/
theorem allDecOf_scale {vs : List Value} {s t : Nat} (hs : allDecOf s vs = true)
    (ht : allDecOf t vs = true) : s = t := by
  simp only [allDecOf, Bool.and_eq_true, Bool.not_eq_true', List.isEmpty_eq_false_iff] at hs ht
  obtain ⟨w, hw⟩ := List.exists_mem_of_ne_nil vs hs.1
  have a := List.all_eq_true.mp hs.2 w hw
  have b := List.all_eq_true.mp ht.2 w hw
  cases w <;> simp_all [Value.isDecOf]

omit [Boxes.Ambient] in
/-- Two lists with the same unscaled sum and the same scales have one `SUM`. -/
theorem sumOf_eq_of {vs ws : List Value} (hi : intSum vs = intSum ws)
    (hd : ∀ s, allDecOf s vs = allDecOf s ws) : sumOf vs = sumOf ws := by
  rcases sumOf_cases vs with ⟨s, h1, e1⟩ | ⟨h1, e1⟩ <;>
    rcases sumOf_cases ws with ⟨t, g1, f1⟩ | ⟨g1, f1⟩ <;> rw [e1, f1, hi]
  · have hs : allDecOf s ws = true := by rw [← hd s]; exact h1
    rw [allDecOf_scale hs g1]
  · rw [hd s, g1] at h1; cases h1
  · rw [← hd t, h1] at g1; cases g1

omit [Boxes.Ambient] in
@[simp] theorem sumOf_ne_null (vs : List Value) : sumOf vs ≠ .null := by
  rcases sumOf_cases vs with ⟨_, _, e⟩ | ⟨_, e⟩ <;> rw [e] <;> simp

omit [Boxes.Ambient] in
theorem sumOf_unscaled_eq (vs : List Value) : (sumOf vs).unscaled? = some (intSum vs) := by
  rcases sumOf_cases vs with ⟨_, _, e⟩ | ⟨_, e⟩ <;> rw [e] <;> rfl

omit [Boxes.Ambient] in
/-- A non-empty list's `SUM` is a decimal of scale `s` when all its values are. -/
theorem isDecOf_sumOf {vs : List Value} (hne : vs ≠ []) (s : Nat) :
    (sumOf vs).isDecOf s = vs.all (Value.isDecOf s) := by
  have ha : allDecOf s vs = vs.all (Value.isDecOf s) := by
    simp [allDecOf, List.isEmpty_eq_false_iff.mpr hne]
  rcases sumOf_cases vs with ⟨t, h1, e⟩ | ⟨h1, e⟩ <;> rw [e]
  · by_cases hts : t = s
    · subst hts; rw [← ha, h1]; simp [Value.isDecOf]
    · have : allDecOf s vs = false := by
        cases h : allDecOf s vs
        · rfl
        · exact absurd (allDecOf_scale h1 h) hts
      rw [← ha, this]; simp [Value.isDecOf, hts]
  · rw [← ha, h1]; rfl

omit [Boxes.Ambient] in
/-- `SUM` does not depend on the order of its values. -/
theorem sumOf_perm {vs ws : List Value} (h : vs.Perm ws) : sumOf vs = sumOf ws := by
  have hsum := intSum_perm h
  rcases sumOf_cases vs with ⟨s, h1, e1⟩ | ⟨h1, e1⟩ <;>
    rcases sumOf_cases ws with ⟨t, g1, f1⟩ | ⟨g1, f1⟩ <;> rw [e1, f1, hsum]
  · have hs : allDecOf s ws = true := by rw [← allDecOf_perm h s]; exact h1
    rw [allDecOf_scale hs g1]
  · rw [allDecOf_perm h s, g1] at h1; cases h1
  · rw [← allDecOf_perm h t, h1] at g1; cases g1

def floatSum (vs : List Value) : Int :=
  vs.foldl (fun acc v => match v with
    | .float c => FloatCode.fadd acc c
    | _ => acc) (FloatCode.ofInt 0)

/-- The integers among `vs`. -/
def intsOf (vs : List Value) : List Int := vs.filterMap fun | .int c => some c | _ => none

/-- The doubles among `vs`. -/
def floatsOf (vs : List Value) : List Int := vs.filterMap fun | .float c => some c | _ => none

omit [Boxes.Ambient] in
theorem mem_floatsOf {vs : List Value} {c : Int} : c ∈ floatsOf vs ↔ .float c ∈ vs := by
  simp only [floatsOf, List.mem_filterMap]
  constructor
  · rintro ⟨v, hv, h⟩; cases v <;> simp_all
  · intro h; exact ⟨_, h, rfl⟩

omit [Boxes.Ambient] in
theorem floats_map_floatsOf : ∀ {vs : List Value}, (∀ w ∈ vs, ∃ i, w = .float i) →
    vs = (floatsOf vs).map .float
  | [], _ => rfl
  | v :: vs, h => by
    obtain ⟨i, rfl⟩ := h v (by simp)
    simp only [floatsOf, List.filterMap_cons, List.map_cons]
    exact congrArg _ (floats_map_floatsOf fun w hw => h w (by simp [hw]))

/-- `c` kept between the smallest and largest integer among `vs`, or `c`
without integers. -/
def clampInts (vs : List Value) (c : Int) : Int :=
  match intsOf vs with
  | [] => c
  | x :: xs => min (max c (xs.foldl min x)) (xs.foldl max x)

omit [Boxes.Ambient] in
theorem min?_perm {l l' : List Int} (h : l.Perm l') : l.min? = l'.min? := by
  cases hm : l.min? with
  | none => rw [List.min?_eq_none_iff] at hm; subst hm; rw [← h.nil_eq]; rfl
  | some a =>
    rw [List.min?_eq_some_iff] at hm
    symm; rw [List.min?_eq_some_iff]
    exact ⟨h.mem_iff.mp hm.1, fun b hb => hm.2 b (h.mem_iff.mpr hb)⟩

omit [Boxes.Ambient] in
theorem max?_perm {l l' : List Int} (h : l.Perm l') : l.max? = l'.max? := by
  cases hm : l.max? with
  | none => rw [List.max?_eq_none_iff] at hm; subst hm; rw [← h.nil_eq]; rfl
  | some a =>
    rw [List.max?_eq_some_iff] at hm
    symm; rw [List.max?_eq_some_iff]
    exact ⟨h.mem_iff.mp hm.1, fun b hb => hm.2 b (h.mem_iff.mpr hb)⟩

omit [Boxes.Ambient] in
/-- The clamp reads the integers among `vs` as a multiset: their least and
greatest. -/
theorem clampInts_perm {vs ws : List Value} (h : vs.Perm ws) (c : Int) :
    clampInts vs c = clampInts ws c := by
  have hp : (intsOf vs).Perm (intsOf ws) := h.filterMap _
  have hmin := min?_perm hp
  have hmax := max?_perm hp
  unfold clampInts
  generalize intsOf vs = a at hp hmin hmax ⊢
  generalize intsOf ws = b at hp hmin hmax ⊢
  cases a with
  | nil => rw [← hp.nil_eq]
  | cons x xs =>
    cases b with
    | nil => exact absurd hp.length_eq (by simp)
    | cons y ys =>
      simp only [List.min?, List.max?, Option.some.injEq] at hmin hmax
      simp only [hmin, hmax]

/-- `op` folded over the integers among `vs`, from `op`'s identity (`-1`,
all bits set, for `and`; `0` for `or` and `xor`). -/
def bitFold (op : BitOp) (vs : List Value) : Int :=
  vs.foldl (fun acc v => match v with
    | .int b => (op.apply acc b).getD acc
    | _ => acc) (if op == .and then -1 else 0)

/-- The codes of the pairs `ps`, flattened: what `nonFinite` reads. -/
def pairCodes (ps : List (Int × Int)) : List Value := ps.flatMap fun p => [.float p.1, .float p.2]

/-! ### Where a statistic has no value (D30, ruling 295)

The reference's NULL branches, stated once: `varOf`, `covOf` and `corrOf`
branch on them, and `stat_degenerate`'s scope is built from them
(`AggFn.degenerate`). -/

/-- `VAR_SAMP` and `STDDEV_SAMP` of one value. -/
abbrev varNull (sample : Bool) (vs : List Value) : Bool := sample && vs.length == 1

/-- `COVAR_SAMP` and `COVAR_POP` without pairs, and `COVAR_SAMP` of one pair. -/
abbrev covNull (sample : Bool) (ps : List (Int × Int)) : Bool :=
  ps.isEmpty || (sample && ps.length == 1)

/-- `CORR` of fewer than two pairs, or with a side whose co-moment is `0`: a
side whose values are all equal (`corrNull_iff`). -/
abbrev corrNull (ps : List (Int × Int)) : Bool :=
  decide (ps.length < 2) || comomentNum (ps.map (·.1)) == 0 || comomentNum (ps.map (·.2)) == 0

/-- `AggFn.var` of the doubles `vs` (at least one), D30: the exact moments
rounded once. `S = Σx² − (Σx)²/n` is exact (`comomentNum = n · S`), the
variance is `S / d` rounded to the nearest double (`d = n − 1` for a sample,
`n` for the population), and the deviation its correctly rounded square
root (`sqrtMag`). NULL for a sample of one; a NaN or an infinity among the
values gives NaN, as IEEE's deviations `∞ − ∞` do (the checker raises on an
infinity, #257). -/
def varOf (sample sqrt : Bool) (vs : List Value) : Value :=
  if varNull sample vs then .null else
    match nonFinite vs with
    | some _ => .float FloatCode.nan
    | none =>
      -- The doubles by their canonical codes (D31).
      let cs := (floatsOf vs).map FloatCode.canon
      let d := if sample then cs.length - 1 else cs.length
      let N := comomentNum cs
      if sqrt then .float (FloatCode.posCode (FloatCode.sqrtMag N.toNat (cs.length * d)))
      else .float (FloatCode.ofExactDiv N (cs.length * d * 2 ^ 1074))

/-- The pairs of doubles among `vs` (`BinFn.pair`'s lists). -/
def pairsOf (vs : List Value) : List (Int × Int) :=
  vs.filterMap fun | .list [.float a, .float b] => some (FloatCode.canon a, FloatCode.canon b) | _ => none

/-- `COVAR_SAMP` / `COVAR_POP` of the pairs among `vs`, D30: the exact
co-moment `C = Σxy − Σx·Σy/n` over `d`, rounded once; NULL without pairs
or for a sample of one; NaN for a NaN or an infinity. -/
def covOf (sample : Bool) (vs : List Value) : Value :=
  let ps := pairsOf vs
  if covNull sample ps then .null else
    match nonFinite (pairCodes ps) with
    | some _ => .float FloatCode.nan
    | none =>
      let d := if sample then ps.length - 1 else ps.length
      .float (FloatCode.ofExactDiv (coComomentNum ps) (ps.length * d * 2 ^ 1074))

/-- `CORR` of the pairs among `vs`, D30: `C / √(Sxx · Syy)` rounded once,
with `C`'s sign: its magnitude is `√(C² / (Sxx · Syy))` rounded to the grid
(`sqrtMag`, which compares squares, no square root computed), at most `1`
(Cauchy–Schwarz; the `min` states it). NULL for fewer than two pairs or a
side whose values are all equal (its co-moment is `0`, as `corrOf` gave
before D30); NaN for a NaN or an infinity. -/
def corrOf (vs : List Value) : Value :=
  let ps := pairsOf vs
  let nx := comomentNum (ps.map (·.1))
  let ny := comomentNum (ps.map (·.2))
  if corrNull ps then .null else
    match nonFinite (pairCodes ps) with
    | some _ => .float FloatCode.nan
    | none =>
      let c := coComomentNum ps
      let m := min (FloatCode.sqrtMag (c.natAbs * c.natAbs * 2 ^ 2148) (nx * ny).toNat) (2 ^ 1074)
      .float (if c < 0 then -FloatCode.posCode m else FloatCode.posCode m)

/-- `stat_degenerate`'s scope (D34, ruling 295): the reference's NULL branches
(`varNull`, `covNull`, `corrNull`), and the one input a fact shows engines
differing on beside them, `VAR_POP` or `STDDEV_POP` of exactly one value that
is NaN or infinite, where engines give `0` (duckdb-var-pop-one-value,
polars-var-pop-one-nan) and `varOf` gives NaN (`varOf_one_nonFinite`). Other aggregates do not read the
option, and for them it stays every call. -/
def AggFn.degenerate : AggFn → List Value → Bool
  | .var sample _, vs =>
    varNull sample vs || (!sample && vs.length == 1 && (nonFinite vs).isSome)
  | .cov sample, vs => covNull sample (pairsOf vs)
  | .corr, vs => corrNull (pairsOf vs)
  | _, _ => true

omit [Boxes.Ambient] in
/-- On `stat_degenerate`'s one extra input, the reference's population
variance or deviation is NaN (ruling 295 T2). -/
theorem varOf_one_nonFinite {sqrt : Bool} {vs : List Value} (h : (nonFinite vs).isSome) :
    varOf false sqrt vs = .float FloatCode.nan := by
  obtain ⟨c, hc⟩ := Option.isSome_iff_exists.mp h
  simp [varOf, hc]

omit [Boxes.Ambient] in
theorem pairsOf_perm {vs ws : List Value} (h : vs.Perm ws) : (pairsOf vs).Perm (pairsOf ws) :=
  h.filterMap _

omit [Boxes.Ambient] in
/-- D30: a variance is a function of the multiset of values. -/
theorem varOf_perm (sample sqrt : Bool) {vs ws : List Value} (h : vs.Perm ws) :
    varOf sample sqrt vs = varOf sample sqrt ws := by
  have hi : ((floatsOf vs).map FloatCode.canon).Perm ((floatsOf ws).map FloatCode.canon) :=
    (h.filterMap _).map _
  simp only [varOf, varNull, h.length_eq, nonFinite_perm h, comomentNum_perm hi, hi.length_eq]

omit [Boxes.Ambient] in
theorem covOf_perm (sample : Bool) {vs ws : List Value} (h : vs.Perm ws) :
    covOf sample vs = covOf sample ws := by
  have hp := pairsOf_perm h
  have hc : (pairCodes (pairsOf vs)).Perm (pairCodes (pairsOf ws)) := hp.flatMap_right _
  simp only [covOf, covNull, hp.length_eq, hp.isEmpty_eq, nonFinite_perm hc, coComomentNum_perm hp]

omit [Boxes.Ambient] in
theorem corrOf_perm {vs ws : List Value} (h : vs.Perm ws) : corrOf vs = corrOf ws := by
  have hp := pairsOf_perm h
  have hc : (pairCodes (pairsOf vs)).Perm (pairCodes (pairsOf ws)) := hp.flatMap_right _
  simp only [corrOf, corrNull, hp.length_eq, nonFinite_perm hc, coComomentNum_perm hp,
    comomentNum_perm (hp.map _)]

/-- The element `pick` keeps from each pair, from the left. -/
def pickFold (pick : Value → Value → Bool) (v : Value) (vs : List Value) : Value :=
  vs.foldl (fun a b => if pick a b then b else a) v

/-- The values in the order of `ORDER BY` (`Value.le`), tied doubles by
their codes (`Value.leT`), so the order doesn't depend on the input's. -/
def sortVals (vs : List Value) : List Value := vs.mergeSort fun a b => a.leT b

/-- The 0-based position of `QUANTILE_DISC`'s value among `n` values in order,
for `q = num / 10 ^ scale`: `⌈n·q⌉ − 1`, and the first for `n·q ≤ 1`. -/
def discIndex (n num scale : Nat) : Nat := (n * num + 10 ^ scale - 1) / 10 ^ scale - 1

/-- The code at position `i` of `s`, if it is a double. -/
def intAt (s : List Value) (i : Nat) : Option Int :=
  match s[i]? with
  | some (.float c) => some c
  | _ => none

/-- `QUANTILE_CONT`'s neighbours among the doubles `s` in order, for
`q = num / 10 ^ scale`: the codes at positions `⌊(n−1)·q⌋` and `⌈(n−1)·q⌉`
(the same one where `(n−1)·q` is a whole number), and the weight of the
upper one, `frac((n−1)·q)`, as a double. None if either is not a double. -/
def contNeighbours (num scale : Nat) (s : List Value) : Option (Int × Int × Int) :=
  let d := 10 ^ scale
  let p := (s.length - 1) * num
  (intAt s (p / d)).bind fun l =>
    if p % d == 0 then some (l, l, 0) else
    (intAt s (p / d + 1)).map fun h =>
      (l, h, FloatCode.fdiv (FloatCode.ofInt (p % d)) (FloatCode.ofInt d))

/-- The integer part of a finite nonnegative double's code (`0` for any other). -/
def FloatCode.floorNat (c : Int) : Nat :=
  if 0 ≤ c ∧ c < FloatCode.posInf then (FloatCode.sv c).toNat / FloatCode.unitK else 0

/-- The next integer at or above a finite nonnegative double's code. -/
def FloatCode.ceilNat (c : Int) : Nat :=
  if (FloatCode.sv c).toNat % FloatCode.unitK = 0 then FloatCode.floorNat c
  else FloatCode.floorNat c + 1

/-- The spacing at a magnitude (in units of `2⁻¹⁰⁷⁴`): `1` below `2⁵²`, else
`2^(⌊log₂ m⌋ − 52)`. -/
def FloatCode.ulpMag (m : Nat) : Nat := if m < 2 ^ 52 then 1 else 2 ^ (m.log2 - 52)

/-- The magnitude one spacing above `m`, and below it (`m − ulp(m − 1)`, the
spacing below a power of two being the finer one). -/
def FloatCode.upMag (m : Nat) : Nat := m + FloatCode.ulpMag m
def FloatCode.downMag (m : Nat) : Nat := m - FloatCode.ulpMag (m - 1)

/-- The code of magnitude `m`, negative (`0` for the magnitude `0`). -/
def FloatCode.negCode (m : Nat) : Int := if m = 0 then 0 else -FloatCode.posCode m

/-- The next double above a code, for a finite one (`0` steps to the smallest
subnormal; past the largest, `+∞`; `±∞` and NaN stay). Both zeros have the
same neighbours, so the code is read canonically (#4441 W10). -/
def FloatCode.nextUp (c : Int) : Int :=
  let c := FloatCode.canon c
  if c = 0 then FloatCode.posCode 1
  else if 0 < c ∧ c < FloatCode.posInf then FloatCode.posCode (FloatCode.upMag ((c.toNat - 1) / 2))
  else if FloatCode.negInf < c ∧ c < 0 then FloatCode.negCode (FloatCode.downMag (((-c).toNat - 1) / 2))
  else c

/-- The next double below a code, for a finite one, read as `nextUp` reads it. -/
def FloatCode.nextDown (c : Int) : Int :=
  let c := FloatCode.canon c
  if c = 0 then -FloatCode.posCode 1
  else if 0 < c ∧ c < FloatCode.posInf then FloatCode.posCode (FloatCode.downMag ((c.toNat - 1) / 2))
  else if FloatCode.negInf < c ∧ c < 0 then FloatCode.negCode (FloatCode.upMag (((-c).toNat - 1) / 2))
  else c

-- Against `Float`'s neighbours.
#guard FloatCode.nextUp (FloatCode.ofFloat 1.0) = FloatCode.ofFloat 1.0000000000000002
#guard FloatCode.nextUp (FloatCode.ofFloat (-1.0)) = FloatCode.ofFloat (-0.9999999999999999)
#guard FloatCode.nextUp (FloatCode.ofFloat 0.0) = FloatCode.ofFloat 5e-324
#guard FloatCode.nextUp FloatCode.negZero = FloatCode.ofFloat 5e-324
#guard FloatCode.nextDown FloatCode.negZero = FloatCode.ofFloat (-5e-324)
#guard FloatCode.nextDown (FloatCode.ofFloat 1.0) = FloatCode.ofFloat 0.9999999999999999
#guard FloatCode.nextDown (FloatCode.ofFloat 2.0) = FloatCode.ofFloat 1.9999999999999998
#guard FloatCode.nextDown (FloatCode.ofFloat (-2.0)) = FloatCode.ofFloat (-2.0000000000000004)
#guard FloatCode.nextUp (FloatCode.ofFloat 1.7976931348623157e308) = FloatCode.posInf
#guard FloatCode.nextDown (FloatCode.ofFloat 5e-324) = FloatCode.ofFloat 0.0
#guard FloatCode.nextDown (FloatCode.ofFloat (-1.7976931348623157e308)) = FloatCode.negInf

/-- An engine's position `(n − 1)·q` in doubles, for `q = num / 10 ^ scale`
read as the double nearest to it (`ofDecimal`, correctly rounded at every
scale; `fdiv num 10^scale` would equal it only while both operands are exact,
`num < 2⁵³` and `scale ≤ 22`): `float_idx = (n − 1.0) · q`
(polars-quantile, spark-quantile). It misses a whole
exact position by an ulp for some `q` (`n = 26`, `q = 0.28`).

With the null count added inside the sum (polars-quantile), `float_idx = (n − 1)·q + nulls`,
over the array that holds the nulls first. This is the position over the
values without nulls: the rounded sum is `(n − 1)·q` rounded then shifted by
the whole number `nulls` and rounded again, and rounding is monotone with the
whole numbers below `2⁵³` doubles, so the engine's pair is `(m, m)`, `(m, m + 1)` or
`(m + 1, m + 1)` for `m = ⌊(n − 1)·q⌋`, all inside `[s[m], s[m + 1]]`, which this
pair's `contAllowedOf` covers (`n = 26`, `q = 0.28` with a null: the sum is
`8.0`, the pair `(7, 7)`). -/
def contPosD (num scale n : Nat) : Int :=
  FloatCode.fmul (FloatCode.ofInt ((n - 1 : Nat) : Int)) (FloatCode.ofDecimal (num : Int) scale)

/-- `contNeighbours` at the double position of `contPosD`: the codes at
`⌊f⌋` and `⌈f⌉` (the same one where `f` is whole), and the weight
`f − ⌊f⌋` as a double. Both codes are drawn from the group (`intAt s`), the
fact the between-members lemma of `QuantInterp` will rest on (the #900 proof
step: no theorem reads it yet). -/
def contNeighboursD (num scale : Nat) (s : List Value) : Option (Int × Int × Int) :=
  let f := contPosD num scale s.length
  (intAt s (FloatCode.floorNat f)).bind fun l =>
    if FloatCode.ceilNat f = FloatCode.floorNat f then some (l, l, 0) else
    (intAt s (FloatCode.floorNat f + 1)).map fun h =>
      (l, h, FloatCode.fsub f (FloatCode.ofInt ((FloatCode.floorNat f : Nat) : Int)))

/-- `l·(1 − w) + h·w` with native doubles
(duckdb-quantile-cont-interpolation), kept between `l` and `h` in the order of canonical codes (`ORDER BY`'s,
D31): rounding may leave them by an ulp. `−∞` with `+∞` gives NaN, which
the clamp makes `+∞`; the reference raises there (`AggFn.makesNan`, #561),
so no verified plan sees that value
(fact `duckdb-quantile-cont-interpolation`). -/
def interpolate (l h w : Int) : Int :=
  let r := FloatCode.fadd (FloatCode.fmul l (FloatCode.fsub (FloatCode.ofInt 1) w))
    (FloatCode.fmul h w)
  if FloatCode.canon r < FloatCode.canon l then l
  else if FloatCode.canon h < FloatCode.canon r then h else r

/-- `QUANTILE_CONT` of the doubles `s` in order. -/
def contValue (num scale : Nat) (s : List Value) : Value :=
  match contNeighbours num scale s with
  | some (l, h, w) => if l == h then .float l else .float (interpolate l h w)
  | none => .null

/-- What `QUANTILE_CONT` may give with the neighbours `nb`: NULL without
them, else a double between them. -/
def contAllowedOf (nb : Option (Int × Int × Int)) (v : Value) : Prop :=
  match nb with
  | some (l, h, _) => ∃ c, v = .float c ∧
      (c = l ∨ c = h ∨ (FloatCode.canon l ≤ FloatCode.canon c ∧ FloatCode.canon c ≤ FloatCode.canon h))
  | none => v = .null

/-- What `QUANTILE_CONT` of the doubles `s` in order may give: NULL without
neighbours, else a double between the neighbours of the exact position. -/
def contAllowed (num scale : Nat) (s : List Value) (v : Value) : Prop :=
  contAllowedOf (contNeighbours num scale s) v

/-- How many of `vs` are `a`, as comparisons read values (`Value.canonV`): the
two zeros are one value (D31). -/
def countCanon (a : Value) (vs : List Value) : Nat := vs.countP (·.canonV == a.canonV)

/-- The most frequent of `vs`, counted by `countCanon` (#4441 W2), the first of
those that tie. -/
def modeOf (v : Value) (vs : List Value) : Value :=
  pickFold (fun a b => countCanon a (v :: vs) < countCanon b (v :: vs)) v (dedup (v :: vs))

def AggFn.apply : AggFn → List Value → Value
  | .count, vs => .int vs.length
  | .bbox n, vs => BlackBox.callAgg Boxes.Ambient.boxes n vs
  | _, [] => .null
  | .sum, vs => sumOf vs
  -- D25: the exact sum, and the exact mean, rounded once (`FloatExact.lean`).
  | .fsum, vs => .float (floatSumCR vs)
  | .avg, vs => .float (floatAvgCR vs)
  | .iavg, vs => .int (clampInts vs ((intSum vs).tdiv vs.length))
  | .bit op, vs => .int (bitFold op vs)
  | .var sample sqrt, vs => varOf sample sqrt vs
  | .cov sample, vs => covOf sample vs
  | .corr, vs => corrOf vs
  | .min, v :: vs => pickFold (fun a b => !a.leT b) v vs
  | .max, v :: vs => pickFold (fun a b => !a.geT b) v vs
  | .collect, vs => .list vs
  | .pick last, v :: vs => if last then (v :: vs).getLast (List.cons_ne_nil _ _) else v
  | .concat sep, vs => .str (sep.intercalate (vs.map fun | .str s => s | _ => ""))
  | .quantile false num scale, vs =>
    (sortVals vs).getD (discIndex vs.length num scale) .null
  | .quantile true num scale, vs => contValue num scale (sortVals vs)
  | .mode, v :: vs => modeOf v vs

-- `array_agg` of no values is NULL (ruling 316).
#guard letI := Boxes.Ambient.none; AggFn.collect.apply [] == .null

/-- `collect` takes the rows in its sort order (a stable sort, so without
one in list order: one of the orders an engine may choose). -/
def Measure.eval (rows : Relation) (m : Measure) (I : Impl := Impl.lean) : Value :=
  match m.fn with
  | .collect => AggFn.collect.apply (m.inputs (rows.mergeSort (sortLe m.sort)) I)
  | .pick last => (AggFn.pick last).apply (m.inputs (rows.mergeSort (sortLe m.sort)) I)
  | .concat sep => (AggFn.concat sep).apply (m.inputs (rows.mergeSort (sortLe m.sort)) I)
  | .mode => AggFn.mode.apply (m.inputs (rows.mergeSort (sortLe m.sort)) I)
  | f => f.apply (m.inputs rows I)

/-- Does the aggregate take its rows in the measure's `sort` order? -/
def AggFn.sorts : AggFn → Bool
  | .collect | .pick _ | .concat _ | .mode => true
  | _ => false

theorem Measure.eval_eq {m : Measure} (h : m.fn.sorts = false) (rows : Relation) :
    m.eval rows = m.fn.apply (m.inputs rows) := by
  unfold Measure.eval; split <;> simp_all [AggFn.sorts]

/-! ## Groups -/

def groupKey (gs : List Expr) (row : Row) (I : Impl := Impl.lean) : Row := gs.map (·.eval row I)

/-- The rows of the group with key `k`: keys are equal up to canonical codes
(D31). -/
def groupRows (gs : List Expr) (rows : Relation) (k : Row) (I : Impl := Impl.lean) : Relation :=
  rows.filter fun row => (groupKey gs row I).canon == k.canon

/-- `GROUP BY gs` with the measures `ms`, the functions of `I` (Lean's by
default) in the keys and the measures' arguments. -/
def aggregateEval (gs : List Expr) (ms : List Measure) (rows : Relation)
    (I : Impl := Impl.lean) : Relation :=
  if gs.isEmpty then [ms.map (·.eval rows I)]
  else (distinctRows (rows.map fun row => groupKey gs row I)).map fun k =>
    k ++ ms.map (·.eval (groupRows gs rows k I) I)

/-- The groups, one per output row. -/
def aggGroups (gs : List Expr) (rows : Relation) : List Relation :=
  if gs.isEmpty then [rows] else (distinctRows (rows.map (groupKey gs))).map (groupRows gs rows)

/-! ## Lemmas -/

theorem Measure.mem_kept {m : Measure} {rows : Relation} {I : Impl} {row : Row} :
    row ∈ m.kept rows I ↔ row ∈ rows ∧ ∀ c ∈ m.filter, (c.eval row I).isTrue = true := by
  cases h : m.filter <;> simp [Measure.kept, h]

omit [Boxes.Ambient] in
theorem Measure.arg_mem_exprs (m : Measure) : m.arg ∈ m.exprs := List.mem_cons_self ..

omit [Boxes.Ambient] in
theorem Measure.filter_mem_exprs {m : Measure} {c : Expr} (h : c ∈ m.filter) : c ∈ m.exprs :=
  List.mem_cons_of_mem _ (List.mem_append_left _ (Option.mem_toList.mpr h))

theorem Measure.Evaluates.mem {m : Measure} {row : Row} {I : Impl} {e : Expr}
    (h : m.Evaluates row I e) : e ∈ m.exprs :=
  h.elim Measure.filter_mem_exprs fun h => h.1 ▸ m.arg_mem_exprs

theorem AggEvaluates.mem {gs : List Expr} {ms : List Measure} {row : Row} {I : Impl} {e : Expr}
    (h : AggEvaluates gs ms row I e) : e ∈ gs ++ ms.flatMap Measure.exprs :=
  List.mem_append.mpr (h.imp_right fun ⟨m, hm, he⟩ => List.mem_flatMap.mpr ⟨m, hm, he.mem⟩)

/-! ### An aggregation under other functions, its expressions mapped

One lemma for each level: the kept rows, a measure's inputs, and the aggregation. `f` need
only give an expression's values where the aggregation evaluates it. -/

/-- `f` applied to a measure's argument and filter. -/
def Measure.mapExpr (f : Expr → Expr) (m : Measure) : Measure :=
  { m with arg := f m.arg, filter := m.filter.map f }

omit [Boxes.Ambient] in
theorem Measure.mapExpr_id (m : Measure) : m.mapExpr id = m := by
  cases m; simp [Measure.mapExpr]

omit [Boxes.Ambient] in
theorem Measure.mem_mapExpr_filter {f : Expr → Expr} {m : Measure} {e : Expr} :
    e ∈ (m.mapExpr f).filter ↔ ∃ c ∈ m.filter, f c = e :=
  Option.map_eq_some_iff

theorem Measure.kept_mapExpr {I J : Impl} {f : Expr → Expr} {m : Measure} {rows : Relation}
    (h : ∀ row ∈ rows, ∀ c ∈ m.filter, (f c).eval row I = c.eval row J) :
    (m.mapExpr f).kept rows I = m.kept rows J := by
  cases hc : m.filter with
  | none => simp only [Measure.kept, Measure.mapExpr, hc, Option.map_none]
  | some c =>
    simp only [Measure.kept, Measure.mapExpr, hc, Option.map_some]
    exact List.filter_congr fun row hr => by rw [h row hr c hc]

theorem Measure.inputs_mapExpr {I J : Impl} {f : Expr → Expr} {m : Measure} {rows : Relation}
    (h : ∀ row ∈ rows, ∀ e, m.Evaluates row J e → (f e).eval row I = e.eval row J) :
    (m.mapExpr f).inputs rows I = m.inputs rows J := by
  have ha : ((m.mapExpr f).kept rows I).map (fun row => (m.mapExpr f).arg.eval row I) =
      (m.kept rows J).map fun row => m.arg.eval row J := by
    rw [Measure.kept_mapExpr fun row hr c hc => h row hr c (.inl hc)]
    exact List.map_congr_left fun row hr =>
      have hk := Measure.mem_kept.mp hr
      h row hk.1 m.arg (.inr ⟨rfl, hk.2⟩)
  simp only [Measure.inputs, ha]
  rfl

/-- **An aggregation whose mapped expressions have the original's values where it evaluates
them gives the original's rows.** -/
theorem aggregateEval_mapExpr {I J : Impl} {f : Expr → Expr} {gs : List Expr} {ms : List Measure}
    {rows : Relation}
    (h : ∀ row ∈ rows, ∀ e, AggEvaluates gs ms row J e → (f e).eval row I = e.eval row J) :
    aggregateEval (gs.map f) (ms.map (Measure.mapExpr f)) rows I = aggregateEval gs ms rows J := by
  have hk : ∀ row ∈ rows, groupKey (gs.map f) row I = groupKey gs row J := fun row hr => by
    simp only [groupKey, List.map_map]
    exact List.map_congr_left fun g hg => h row hr g (.inl hg)
  have hin : ∀ m ∈ ms, ∀ sub : Relation, (∀ row ∈ sub, row ∈ rows) →
      (m.mapExpr f).inputs sub I = m.inputs sub J := fun m hm sub hsub =>
    Measure.inputs_mapExpr fun row hr e he => h row (hsub row hr) e (.inr ⟨m, hm, he⟩)
  have hm : ∀ m ∈ ms, ∀ sub : Relation, (∀ row ∈ sub, row ∈ rows) →
      (m.mapExpr f).eval sub I = m.eval sub J := by
    intro m hm sub hsub
    have hfn : (m.mapExpr f).fn = m.fn := rfl
    have hsort : (m.mapExpr f).sort = m.sort := rfl
    cases hf : m.fn
    all_goals simp only [Measure.eval, hfn, hsort, hf]
    case collect => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    case pick => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    case concat => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    case mode => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    all_goals rw [hin m hm sub hsub]
  unfold aggregateEval
  simp only [List.isEmpty_map]
  split
  · simp only [List.map_map]
    exact congrArg (fun x => [x]) (List.map_congr_left fun m hmm => hm m hmm rows fun _ h => h)
  · rw [List.map_congr_left hk]
    refine List.map_congr_left fun k _ => ?_
    have hf : groupRows (gs.map f) rows k I = groupRows gs rows k J :=
      List.filter_congr fun row hr => by rw [hk row hr]
    rw [hf, List.map_map]
    exact congrArg (k ++ ·) (List.map_congr_left fun m hmm =>
      hm m hmm _ fun _ hr => (List.mem_filter.mp hr).1)

/-- `aggregateEval` under two functions that agree on every expression where it evaluates
it. -/
theorem aggregateEval_congr {I J : Impl} {gs : List Expr} {ms : List Measure} {rows : Relation}
    (h : ∀ row ∈ rows, ∀ e, AggEvaluates gs ms row J e → e.eval row I = e.eval row J) :
    aggregateEval gs ms rows I = aggregateEval gs ms rows J := by
  have := aggregateEval_mapExpr (f := id) h
  rwa [List.map_id,
    (List.map_congr_left fun m _ => Measure.mapExpr_id m).trans (List.map_id ms)] at this

omit [Boxes.Ambient] in
theorem pickFold_mem (pick : Value → Value → Bool) :
    ∀ (v : Value) (vs : List Value), pickFold pick v vs ∈ v :: vs
  | v, [] => by simp [pickFold]
  | v, w :: vs => by
    have := pickFold_mem pick (if pick v w then w else v) vs
    simp only [pickFold, List.foldl_cons, List.mem_cons] at this ⊢
    by_cases hp : pick v w = true
    · simp only [hp, ↓reduceIte] at this ⊢; rcases this with h | h <;> simp [h]
    · simp only [hp, Bool.false_eq_true, ↓reduceIte] at this ⊢; rcases this with h | h <;> simp [h]

theorem Measure.mem_inputs {m : Measure} {rows : Relation} {v : Value} (h : v ∈ m.inputs rows) :
    v ≠ .null ∧ ∃ row ∈ rows, m.arg.eval row = v := by
  have h' : v ∈ ((m.kept rows).map m.arg.eval).filter (· != .null) := by
    unfold inputs at h; split at h
    · exact canonReps_sub h
    · exact h
  simp only [List.mem_filter, List.mem_map, bne_iff_ne, ne_eq] at h'
  obtain ⟨⟨row, hrow, rfl⟩, hn⟩ := h'
  refine ⟨hn, row, ?_, rfl⟩
  unfold kept at hrow; split at hrow
  · exact hrow
  · exact (List.mem_filter.mp hrow).1

/-- `MIN` and `MAX` give one of the values (or NULL). -/
theorem AggFn.apply_pick (last : Bool) (vs : List Value) :
    (AggFn.pick last).apply vs = .null ∨ (AggFn.pick last).apply vs ∈ vs := by
  cases vs with
  | nil => exact .inl rfl
  | cons v vs =>
    refine .inr ?_
    cases last
    · simp [apply]
    · simp only [apply, ite_true]; exact List.getLast_mem _

theorem AggFn.apply_minmax {f : AggFn} (hf : f = .min ∨ f = .max) {vs : List Value} :
    f.apply vs = .null ∨ f.apply vs ∈ vs := by
  rcases hf with rfl | rfl <;> cases vs <;>
    first | (simp [apply]; done) | (simp only [apply]; exact .inr (pickFold_mem _ _ _))

omit [Boxes.Ambient] in
theorem intAt_mem {s : List Value} {i : Nat} {c : Int} (h : intAt s i = some c) :
    .float c ∈ s := by
  unfold intAt at h
  split at h
  · rename_i c' heq; cases h; exact List.mem_of_getElem? heq
  · cases h

omit [Boxes.Ambient] in
theorem contNeighbours_mem {num scale : Nat} {s : List Value} {l h w : Int}
    (hn : contNeighbours num scale s = some (l, h, w)) : .float l ∈ s ∧ .float h ∈ s := by
  unfold contNeighbours at hn
  cases h1 : intAt s ((s.length - 1) * num / 10 ^ scale) with
  | none => simp [h1] at hn
  | some l' =>
    simp only [h1, Option.bind_some] at hn
    split at hn
    · cases hn; exact ⟨intAt_mem h1, intAt_mem h1⟩
    · cases h2 : intAt s ((s.length - 1) * num / 10 ^ scale + 1) with
      | none => simp [h2] at hn
      | some h' =>
        simp only [h2, Option.map_some, Option.some.injEq, Prod.mk.injEq] at hn
        obtain ⟨rfl, rfl, -⟩ := hn
        exact ⟨intAt_mem h1, intAt_mem h2⟩

omit [Boxes.Ambient] in
theorem interpolate_between (l h w : Int) :
    interpolate l h w = l ∨ interpolate l h w = h ∨
      (FloatCode.canon l ≤ FloatCode.canon (interpolate l h w) ∧
        FloatCode.canon (interpolate l h w) ≤ FloatCode.canon h) := by
  unfold interpolate
  generalize FloatCode.fadd _ _ = r
  by_cases h1 : FloatCode.canon r < FloatCode.canon l
  · exact .inl (by simp only [h1, ↓reduceIte])
  · by_cases h2 : FloatCode.canon h < FloatCode.canon r
    · exact .inr (.inl (by simp only [h1, h2, ↓reduceIte]))
    · refine .inr (.inr ?_)
      simp only [h1, h2, ↓reduceIte]; omega

omit [Boxes.Ambient] in
theorem contValue_allowed (num scale : Nat) (s : List Value) :
    contAllowed num scale s (contValue num scale s) := by
  unfold contAllowed contAllowedOf contValue
  cases contNeighbours num scale s with
  | none => rfl
  | some t =>
    obtain ⟨l, h, w⟩ := t
    dsimp only
    split
    · exact ⟨l, rfl, .inl rfl⟩
    · exact ⟨_, rfl, interpolate_between l h w⟩

/-- `QUANTILE_CONT` gives NULL or a double between two of the values. -/
theorem AggFn.apply_cont (num scale : Nat) (vs : List Value) :
    (AggFn.quantile true num scale).apply vs = .null ∨ ∃ c l h,
      (AggFn.quantile true num scale).apply vs = .float c ∧ .float l ∈ vs ∧ .float h ∈ vs ∧
        (c = l ∨ c = h ∨ (FloatCode.canon l ≤ FloatCode.canon c ∧ FloatCode.canon c ≤ FloatCode.canon h)) := by
  cases vs with
  | nil => exact .inl rfl
  | cons v vs =>
    have hp := List.mergeSort_perm (v :: vs) (fun a b => a.leT b)
    have ha := contValue_allowed num scale (sortVals (v :: vs))
    show contValue num scale (sortVals (v :: vs)) = .null ∨ ∃ c l h,
      contValue num scale (sortVals (v :: vs)) = .float c ∧ _
    unfold contAllowed at ha
    cases hn : contNeighbours num scale (sortVals (v :: vs)) with
    | none => rw [hn] at ha; exact .inl ha
    | some t =>
      obtain ⟨l, h, w⟩ := t
      rw [hn] at ha
      obtain ⟨c, hc, hb⟩ := ha
      obtain ⟨hl, hh⟩ := contNeighbours_mem hn
      exact .inr ⟨c, l, h, hc, hp.mem_iff.mp hl, hp.mem_iff.mp hh, hb⟩

/-- `QUANTILE_DISC` gives one of the values (or NULL). -/
theorem AggFn.apply_disc (num scale : Nat) (vs : List Value) :
    (AggFn.quantile false num scale).apply vs = .null ∨
      (AggFn.quantile false num scale).apply vs ∈ vs := by
  cases vs with
  | nil => exact .inl rfl
  | cons v vs =>
    show (sortVals (v :: vs)).getD _ .null = .null ∨ (sortVals (v :: vs)).getD _ .null ∈ v :: vs
    rw [List.getD_eq_getElem?_getD]
    cases h : (sortVals (v :: vs))[discIndex (v :: vs).length num scale]? with
    | none => exact .inl rfl
    | some w =>
      exact .inr ((List.mergeSort_perm (v :: vs) (fun a b => a.leT b)).mem_iff.mp
        (List.mem_of_getElem? h))

/-- `MODE` gives one of the values (or NULL). -/
theorem AggFn.apply_mode (vs : List Value) : AggFn.mode.apply vs = .null ∨ AggFn.mode.apply vs ∈ vs := by
  cases vs with
  | nil => exact .inl rfl
  | cons v vs =>
    refine .inr ?_
    show modeOf v vs ∈ v :: vs
    have hm : modeOf v vs ∈ v :: dedup (v :: vs) := pickFold_mem _ _ _
    rcases List.mem_cons.mp hm with h | h
    · rw [h]; exact List.mem_cons_self ..
    · exact mem_dedup.mp h

omit [Boxes.Ambient] in
theorem foldl_min_le : ∀ (x : Int) (xs : List Int), ∀ y ∈ x :: xs, xs.foldl min x ≤ y
  | x, [], y, hy => by simp at hy; subst hy; exact Int.le_refl _
  | x, z :: zs, y, hy => by
    simp only [List.foldl_cons]
    have ih := foldl_min_le (min x z) zs
    simp only [List.mem_cons] at hy
    rcases hy with rfl | rfl | hy
    · exact Int.le_trans (ih _ (List.mem_cons_self ..)) (Int.min_le_left _ _)
    · exact Int.le_trans (ih _ (List.mem_cons_self ..)) (Int.min_le_right _ _)
    · exact ih y (by simp [hy])

omit [Boxes.Ambient] in
theorem foldl_max_ge : ∀ (x : Int) (xs : List Int), ∀ y ∈ x :: xs, y ≤ xs.foldl max x
  | x, [], y, hy => by simp at hy; subst hy; exact Int.le_refl _
  | x, z :: zs, y, hy => by
    simp only [List.foldl_cons]
    have ih := foldl_max_ge (max x z) zs
    simp only [List.mem_cons] at hy
    rcases hy with rfl | rfl | hy
    · exact Int.le_trans (Int.le_max_left _ _) (ih _ (List.mem_cons_self ..))
    · exact Int.le_trans (Int.le_max_right _ _) (ih _ (List.mem_cons_self ..))
    · exact ih y (by simp [hy])

omit [Boxes.Ambient] in
theorem foldl_min_mem : ∀ (x : Int) (xs : List Int), xs.foldl min x ∈ x :: xs
  | x, [] => by simp
  | x, z :: zs => by
    simp only [List.foldl_cons]
    have := foldl_min_mem (min x z) zs
    simp only [List.mem_cons] at this ⊢
    rcases this with h | h
    · rw [h]; rcases Int.le_total x z with hxz | hxz
      · exact .inl (Int.min_eq_left hxz)
      · exact .inr (.inl (Int.min_eq_right hxz))
    · exact .inr (.inr h)

omit [Boxes.Ambient] in
theorem foldl_max_mem : ∀ (x : Int) (xs : List Int), xs.foldl max x ∈ x :: xs
  | x, [] => by simp
  | x, z :: zs => by
    simp only [List.foldl_cons]
    have := foldl_max_mem (max x z) zs
    simp only [List.mem_cons] at this ⊢
    rcases this with h | h
    · rw [h]; rcases Int.le_total x z with hxz | hxz
      · exact .inr (.inl (Int.max_eq_right hxz))
      · exact .inl (Int.max_eq_left hxz)
    · exact .inr (.inr h)

omit [Boxes.Ambient] in
theorem mem_intsOf {vs : List Value} {c : Int} : c ∈ intsOf vs ↔ .int c ∈ vs := by
  simp only [intsOf, List.mem_filterMap]
  constructor
  · rintro ⟨v, hv, h⟩; cases v <;> simp_all
  · intro h; exact ⟨_, h, rfl⟩

omit [Boxes.Ambient] in
/-- A clamped value lies between two of the integers. -/
theorem clampInts_between {vs : List Value} (hne : intsOf vs ≠ []) (c : Int) :
    (∃ l ∈ intsOf vs, l ≤ clampInts vs c) ∧ (∃ h ∈ intsOf vs, clampInts vs c ≤ h) := by
  unfold clampInts
  split
  · contradiction
  · rename_i x xs hx
    rw [hx]
    have hl := foldl_min_le x xs (xs.foldl max x) (foldl_max_mem x xs)
    refine ⟨⟨_, foldl_min_mem x xs, ?_⟩, ⟨_, foldl_max_mem x xs, Int.min_le_right _ _⟩⟩
    exact Int.le_min.2 ⟨Int.le_max_right _ _, hl⟩

/-- `AVG` of integers with an integer result, of values with an integer among
them, lies between two of them. -/
theorem AggFn.apply_iavg_between {vs : List Value} (hne : intsOf vs ≠ []) :
    ∃ a, AggFn.iavg.apply vs = .int a ∧
      (∃ l ∈ intsOf vs, l ≤ a) ∧ (∃ h ∈ intsOf vs, a ≤ h) := by
  cases vs with
  | nil => simp [intsOf] at hne
  | cons v vs => exact ⟨_, rfl, clampInts_between hne _⟩

omit [Boxes.Ambient] in
theorem Value.le_refl (a : Value) : a.le a = true := by
  rcases Value.le_total a a with h | h <;> exact h

/-- `m` is the least element of `l` in the order `le`. -/
def IsLeast {α : Type} (le : α → α → Bool) (m : α) (l : List α) : Prop :=
  m ∈ l ∧ ∀ w ∈ l, le m w = true

omit [Boxes.Ambient] in
theorem pickFold_least {le : Value → Value → Bool} (hle : TotalPre le) :
    ∀ (v : Value) (vs : List Value), IsLeast le (pickFold (fun a b => !le a b) v vs) (v :: vs)
  | v, [] => ⟨by simp [pickFold], fun w hw => by simp at hw; subst hw; exact hle.refl _⟩
  | v, w :: vs => by
    show IsLeast le (pickFold (fun a b => !le a b) (if (!le v w) = true then w else v) vs) (v :: w :: vs)
    by_cases hp : le v w = true
    · simp only [hp, Bool.not_true, Bool.false_eq_true, ↓reduceIte]
      obtain ⟨hm, hl⟩ := pickFold_least hle v vs
      refine ⟨?_, fun x hx => ?_⟩
      · rcases List.mem_cons.mp hm with h | h
        · rw [h]; exact List.mem_cons_self
        · exact List.mem_cons_of_mem _ (List.mem_cons_of_mem _ h)
      · simp only [List.mem_cons] at hx
        rcases hx with rfl | rfl | hx
        · exact hl _ (by simp)
        · exact hle.trans _ _ _ (hl v (by simp)) hp
        · exact hl x (by simp [hx])
    · have hwv : le w v = true := by
        have := hle.total v w; simp only [hp, Bool.false_or] at this; exact this
      have hp' : le v w = false := by simpa using hp
      simp only [hp', Bool.not_false, ↓reduceIte]
      obtain ⟨hm, hl⟩ := pickFold_least hle w vs
      refine ⟨List.mem_cons_of_mem _ hm, fun x hx => ?_⟩
      simp only [List.mem_cons] at hx
      rcases hx with rfl | rfl | hx
      · exact hle.trans _ _ _ (hl w (by simp)) hwv
      · exact hl _ (by simp)
      · exact hl x (by simp [hx])

omit [Boxes.Ambient] in
theorem pickFold_min_le (v : Value) (vs : List Value) : ∀ x ∈ v :: vs,
    (pickFold (fun a b => !a.leT b) v vs).le x = true := fun x hx =>
  Value.le_of_leT ((pickFold_least Value.leT_totalPre v vs).2 x hx)

omit [Boxes.Ambient] in
theorem pickFold_max_ge (v : Value) (vs : List Value) : ∀ x ∈ v :: vs,
    x.le (pickFold (fun a b => !a.geT b) v vs) = true := fun x hx =>
  Value.le_of_geT ((pickFold_least Value.geT_totalPre v vs).2 x hx)

/-- `MIN` of values is one of them, and at most each of them. -/
theorem AggFn.apply_min {vs : List Value} {m : Value} (h : AggFn.min.apply vs = m) (hm : m ≠ .null) :
    m ∈ vs ∧ ∀ x ∈ vs, m.le x = true := by
  cases vs with
  | nil => simp [apply] at h; exact absurd h.symm hm
  | cons v vs =>
    simp only [apply] at h; subst h
    exact ⟨pickFold_mem _ _ _, pickFold_min_le v vs⟩

/-- `MAX` of values is one of them, and at least each of them. -/
theorem AggFn.apply_max {vs : List Value} {m : Value} (h : AggFn.max.apply vs = m) (hm : m ≠ .null) :
    m ∈ vs ∧ ∀ x ∈ vs, x.le m = true := by
  cases vs with
  | nil => simp [apply] at h; exact absurd h.symm hm
  | cons v vs =>
    simp only [apply] at h; subst h
    exact ⟨pickFold_mem _ _ _, pickFold_max_ge v vs⟩

/-- The aggregates that select a class of their values: `MIN`, `MAX` (D31) and
`QUANTILE_DISC` (D45) by comparison, and `MODE` by count, which takes equal values
as one (ruling 655, amendment D). -/
def AggFn.classPick : AggFn → Bool
  | .min | .max | .mode | .quantile false _ _ => true
  | _ => false

/-- The aggregates that give one of their values, so a value of their argument's type: those that
select a class of them, and `FIRST` and `LAST`. The one list of them (#5576),
without a default, so that a new aggregate is placed by hand. -/
def AggFn.selects : AggFn → Bool
  | .min | .max | .pick _ | .mode | .quantile false _ _ => true
  | .count | .sum | .fsum | .avg | .iavg | .collect | .bit _ | .var _ _ | .cov _ | .corr
  | .concat _ | .bbox _ | .quantile true _ _ => false

omit [Boxes.Ambient] in
theorem AggFn.selects_of_classPick {f : AggFn} (hf : f.classPick = true) : f.selects = true := by
  unfold classPick at hf; split at hf <;> simp_all [selects]

/-- An aggregate that selects gives one of its values, or NULL. -/
theorem AggFn.apply_mem_of_selects {f : AggFn} (hf : f.selects = true) (vs : List Value) :
    f.apply vs ∈ vs ∨ f.apply vs = .null := by
  cases vs with
  | nil => cases f <;> simp_all [selects, apply]
  | cons w ws =>
    cases f with
    | min | max => exact .inl (pickFold_mem _ _ _)
    | pick last =>
      simp only [apply]; split
      · exact .inl (List.getLast_mem _)
      · exact .inl (List.mem_cons_self ..)
    | mode =>
      simp only [apply, modeOf]
      rcases List.mem_cons.mp (pickFold_mem _ _ _) with h | h
      · rw [h]; exact .inl (List.mem_cons_self ..)
      · exact .inl (mem_dedup.mp h)
    | quantile cont num scale =>
      cases cont
      · simp only [apply, List.getD_eq_getElem?_getD]
        cases h : (sortVals (w :: ws))[discIndex (w :: ws).length num scale]? with
        | none => exact .inr rfl
        | some v =>
          exact .inl ((List.mergeSort_perm _ _).subset (List.mem_of_getElem? h))
      · simp [selects] at hf
    | _ => simp [selects] at hf

/-- What the reference allows an aggregate to give on `vs`: its value, or for
a function that selects a class (`AggFn.classPick`: `MIN`, `MAX`, `MODE`,
`QUANTILE_DISC`) another value of the selected value's class (`-0.0` for
`0.0`, the negative NaN for the NaN, D31, D45): a member of `vs`, or the
class's canonical value, which engines emit. `AggFn.apply` keeps its own
pick. -/
def AggFn.Picks (f : AggFn) (vs : List Value) (v : Value) : Prop :=
  v = f.apply vs ∨ (f.classPick = true ∧ v.canonV = (f.apply vs).canonV ∧
    (v ∈ vs ∨ v = (f.apply vs).canonV))

theorem AggFn.picks_apply (f : AggFn) (vs : List Value) : f.Picks vs (f.apply vs) := .inl rfl

theorem AggFn.Picks.canon {f : AggFn} {vs : List Value} {v : Value} (h : f.Picks vs v) :
    v.canonV = (f.apply vs).canonV := by
  rcases h with rfl | ⟨-, h, -⟩
  · rfl
  · exact h

/-- On values alone in their classes, a function that selects a class
has one allowed value. -/
theorem AggFn.Picks.eq {f : AggFn} {vs : List Value} {v : Value} (h : f.Picks vs v)
    (hlone : ∀ w ∈ vs, w.Lone) : v = f.apply vs := by
  rcases h with h | ⟨hf, hc, -⟩
  · exact h
  · rcases AggFn.apply_mem_of_selects (AggFn.selects_of_classPick hf) vs with hmem | hn
    · exact hlone _ hmem v hc
    · rw [hn] at hc ⊢
      exact Value.lone_of_ne (by simp) (by simp) (by simp) v hc

omit [Boxes.Ambient] in
theorem Value.le_int {x y : Int} : (Value.int x).le (.int y) = true ↔ x ≤ y :=
  Value.le_val .int

/-- Two measures of the same argument and filter aggregate the same values,
up to canonical codes (`DISTINCT` keeps one member of each class). -/
theorem Measure.mem_inputs_canon {m m' : Measure} (ha : m.arg = m'.arg) (hf : m.filter = m'.filter)
    {rows : Relation} {v : Value} (hv : v ∈ m.inputs rows) :
    ∃ w ∈ m'.inputs rows, w.canonV = v.canonV := by
  have hk : m.kept rows = m'.kept rows := by simp only [Measure.kept, hf]
  have hv' : v ∈ ((m'.kept rows).map m'.arg.eval).filter (· != .null) := by
    unfold Measure.inputs at hv; rw [hk, ha] at hv; split at hv
    · exact canonReps_sub hv
    · exact hv
  unfold Measure.inputs; split
  · exact ⟨_, classRep_mem_canonReps hv', classRep_canon _ _⟩
  · exact ⟨v, hv', rfl⟩

theorem mem_aggregateEval {gs : List Expr} {ms : List Measure} {rows : Relation} {row : Row}
    (h : row ∈ aggregateEval gs ms rows) :
    ∃ k grp, row = k ++ ms.map (·.eval grp) ∧ (∀ y ∈ grp, y ∈ rows) ∧
      ((gs = [] ∧ k = []) ∨ ∃ x ∈ rows, k = groupKey gs x) := by
  unfold aggregateEval at h
  split at h
  · rename_i hg
    simp only [List.mem_singleton] at h
    exact ⟨[], rows, by simp [h], fun _ hy => hy, .inl ⟨List.isEmpty_iff.mp hg, rfl⟩⟩
  · simp only [List.mem_map] at h
    obtain ⟨k, hk, rfl⟩ := h
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp (canonReps_sub hk)
    exact ⟨_, _, rfl, fun y hy => (List.mem_filter.mp hy).1, .inr ⟨x, hx, rfl⟩⟩

/-- `mem_aggregateEval`, and with a grouping, the group has a row. -/
theorem mem_aggregateEval_nonempty {gs : List Expr} {ms : List Measure} {rows : Relation}
    {row : Row} (h : row ∈ aggregateEval gs ms rows) :
    ∃ k grp, row = k ++ ms.map (·.eval grp) ∧ (∀ y ∈ grp, y ∈ rows) ∧
      ((gs = [] ∧ k = []) ∨ ∃ x ∈ rows, k = groupKey gs x) ∧ (gs ≠ [] → grp ≠ []) := by
  unfold aggregateEval at h
  split at h
  · rename_i hg
    simp only [List.mem_singleton] at h
    exact ⟨[], rows, by simp [h], fun _ hy => hy, .inl ⟨List.isEmpty_iff.mp hg, rfl⟩,
      fun hne => absurd (List.isEmpty_iff.mp hg) hne⟩
  · simp only [List.mem_map] at h
    obtain ⟨k, hk, rfl⟩ := h
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp (canonReps_sub hk)
    refine ⟨_, _, rfl, fun y hy => (List.mem_filter.mp hy).1, .inr ⟨x, hx, rfl⟩, fun _ => ?_⟩
    exact List.ne_nil_of_mem (a := x) (List.mem_filter.mpr ⟨hx, by simp⟩)

/-- `mem_aggregateEval_nonempty`, with the group no longer than the input. -/
theorem mem_aggregateEval_len {gs : List Expr} {ms : List Measure} {rows : Relation}
    {row : Row} (h : row ∈ aggregateEval gs ms rows) :
    ∃ k grp, row = k ++ ms.map (·.eval grp) ∧ (∀ y ∈ grp, y ∈ rows) ∧
      ((gs = [] ∧ k = []) ∨ ∃ x ∈ rows, k = groupKey gs x) ∧ (gs ≠ [] ∨ rows ≠ [] → grp ≠ []) ∧
      grp.length ≤ rows.length := by
  unfold aggregateEval at h
  split at h
  · rename_i hg
    simp only [List.mem_singleton] at h
    exact ⟨[], rows, by simp [h], fun _ hy => hy, .inl ⟨List.isEmpty_iff.mp hg, rfl⟩,
      fun hne => hne.elim (absurd (List.isEmpty_iff.mp hg)) id, Nat.le_refl _⟩
  · simp only [List.mem_map] at h
    obtain ⟨k, hk, rfl⟩ := h
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp (canonReps_sub hk)
    refine ⟨_, _, rfl, fun y hy => (List.mem_filter.mp hy).1, .inr ⟨x, hx, rfl⟩, fun _ => ?_,
      List.length_filter_le _ _⟩
    exact List.ne_nil_of_mem (a := x) (List.mem_filter.mpr ⟨hx, by simp⟩)

omit [Boxes.Ambient] in
theorem ints_map_intsOf : ∀ {vs : List Value}, (∀ w ∈ vs, ∃ i, w = .int i) →
    vs = (intsOf vs).map .int
  | [], _ => rfl
  | v :: vs, h => by
    obtain ⟨i, rfl⟩ := h v (by simp)
    simp only [intsOf, List.filterMap_cons, List.map_cons]
    exact congrArg _ (ints_map_intsOf fun w hw => h w (by simp [hw]))

theorem Measure.inputs_length_le (m : Measure) (rows : Relation) :
    (m.inputs rows).length ≤ rows.length := by
  have hk : (m.kept rows).length ≤ rows.length := by
    unfold Measure.kept; split
    · exact Nat.le_refl _
    · exact List.length_filter_le _ _
  have hf : (((m.kept rows).map m.arg.eval).filter (· != .null)).length ≤ rows.length :=
    Nat.le_trans (List.length_filter_le _ _) (by simpa using hk)
  unfold Measure.inputs; split
  · exact Nat.le_trans (canonReps_length_le _) hf
  · exact hf

theorem aggregateEval_length {gs : List Expr} {ms : List Measure} {rows : Relation} {row : Row}
    (h : row ∈ aggregateEval gs ms rows) : row.length = gs.length + ms.length := by
  obtain ⟨k, grp, rfl, _, hk⟩ := mem_aggregateEval h
  rcases hk with ⟨rfl, rfl⟩ | ⟨x, _, rfl⟩ <;> simp [groupKey]

end Substrait
