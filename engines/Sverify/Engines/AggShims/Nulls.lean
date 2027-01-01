import Sverify.Engines.AggShims.Kind

/-!
# The NULL-skipping shim (D78, rulings 329 and 330)

`AggShimKind.nulls` decides `agg_nulls`: where a table opens it at a measure's
function (`first`, `last`, and later a list aggregate), the measure is
computed with `AND NOT v IS NULL` in its `FILTER` (`Measure.skipNulls`) in
place of itself, and the plan reads that helper (ruling 365). Under the reference
the filter changes nothing, since `Measure.inputs` drops the NULLs already
(`Measure.inputs_skipNulls`), and the helper keeps no NULL, so it is outside
`MeasureExtra`'s scope.

The filter's calls are value-blind (`Ctor.valueBlind`): no option of their
group `cmp` is in scope at them (ruling 331), so they are exact under every
table (`Impl.Within.un_valueBlind`, `Impl.Within.bin_valueBlind`).
-/

namespace Substrait
open Functions
variable [Boxes.Ambient]

/-! ## The value-blind calls are exact -/

omit [Boxes.Ambient] in
theorem Functions.Ctor.group_of_valueBlind {c : Ctor} (hc : c.valueBlind = true) :
    (rowOf c).map (·.group) = some "cmp" := by
  cases c with
  | un f => cases f <;> simp [Ctor.valueBlind] at hc <;> decide +kernel
  | bin f => cases f <;> simp [Ctor.valueBlind] at hc <;> decide +kernel
  | _ => simp [Ctor.valueBlind] at hc

/-- **A value-blind call is no extra** of any table: none of `cmp`'s options
is in scope at it. -/
theorem CallExtra.false_of_valueBlind {t : ProfileTable} {c : Ctor} {args : List Value}
    (hc : c.valueBlind = true) : ¬CallExtra t c args := by
  rintro ⟨o, ⟨r, hr, os, hos, ho, -, -⟩, hs⟩
  have hg : r.group = "cmp" := by simpa [hr] using Ctor.group_of_valueBlind hc
  have hl : groups.lookup "cmp" = some ["nan_equality", "nan_order", "zero_sign"] := rfl
  rw [hg, hl, Option.some.injEq] at hos
  subst hos
  simp only [List.mem_cons, List.not_mem_nil, or_false] at ho
  rcases ho with rfl | rfl | rfl <;> simp [optionScope, hc] at hs

theorem Impl.Within.un_valueBlind {t : ProfileTable} {I : Impl} (hI : I.Within t) {f : UnFn}
    (hf : (Ctor.un f).valueBlind = true) (v : Value) : I.un f v = f.apply v :=
  (hI.1 f v).resolve_right (CallExtra.false_of_valueBlind hf)

theorem Impl.Within.bin_valueBlind {t : ProfileTable} {I : Impl} (hI : I.Within t) {f : BinFn}
    (hf : (Ctor.bin f).valueBlind = true) (a b : Value) : I.bin f a b = f.apply a b :=
  (hI.2 f a b).resolve_right (CallExtra.false_of_valueBlind hf)

/-! ## The measure without its NULLs -/

/-- `NOT e IS NULL`. -/
def Expr.notNull (e : Expr) : Expr := .un .not (.un .isNull e)

/-- The measure with `AND NOT v IS NULL` in its `FILTER`. -/
def Measure.skipNulls (m : Measure) : Measure :=
  { m with filter := some (match m.filter with
      | none => m.arg.notNull
      | some c => .bin .and c m.arg.notNull) }

theorem Expr.notNull_eval {t : ProfileTable} {I : Impl} (hI : I.Within t) (e : Expr) (row : Row) :
    e.notNull.eval row I = .bool (e.eval row I != .null) := by
  simp only [Expr.notNull, Expr.eval, hI.un_valueBlind (f := .not) rfl,
    hI.un_valueBlind (f := .isNull) rfl]
  cases e.eval row I <;> rfl

omit [Boxes.Ambient] in
private theorem isTrue_bool' (b : Bool) : (Value.bool b).isTrue = b := by cases b <;> rfl

omit [Boxes.Ambient] in
private theorem and3_bool_isTrue (a : Value) (b : Bool) : (and3 a (.bool b)).isTrue = (a.isTrue && b) := by
  cases b <;> cases a <;> (try (rename_i x; cases x)) <;> rfl

theorem Measure.kept_skipNulls {t : ProfileTable} {I : Impl} (hI : I.Within t) (m : Measure)
    (rows : Relation) :
    m.skipNulls.kept rows I = (m.kept rows I).filter fun row => m.arg.eval row I != .null := by
  unfold Measure.kept Measure.skipNulls
  cases hf : m.filter with
  | none => simp only [Expr.notNull_eval hI, isTrue_bool']
  | some c =>
    simp only [Expr.eval, hI.bin_valueBlind (f := .and) rfl, BinFn.apply, Expr.notNull_eval hI,
      and3_bool_isTrue]
    rw [List.filter_filter]
    congr 1
    funext row
    exact Bool.and_comm _ _

theorem Measure.keptVals_skipNulls {t : ProfileTable} {I : Impl} (hI : I.Within t) (m : Measure)
    (rows : Relation) :
    m.skipNulls.keptVals rows I = (m.keptVals rows I).filter (· != .null) := by
  unfold Measure.keptVals
  rw [Measure.kept_skipNulls hI, List.filter_map]
  rfl

/-- **Under the reference the filter changes nothing**: `Measure.inputs`
drops the NULLs already. -/
theorem Measure.inputs_skipNulls {t : ProfileTable} {I : Impl} (hI : I.Within t) (m : Measure)
    (rows : Relation) : m.skipNulls.inputs rows I = m.inputs rows I := by
  have hv := Measure.keptVals_skipNulls hI m rows
  unfold Measure.keptVals at hv
  simp only [show m.skipNulls.arg = m.arg from rfl] at hv
  unfold Measure.inputs
  simp only [show m.skipNulls.arg = m.arg from rfl, show m.skipNulls.distinct = m.distinct from rfl]
  rw [hv, List.filter_filter]
  simp

/-- The helper keeps no NULL, so it has no `MeasureExtra`. -/
theorem MeasureExtra.false_skipNulls {t u : ProfileTable} {I : Impl} (hI : I.Within t)
    {m : Measure} {rows : Relation} : ¬MeasureExtra u m.skipNulls rows I := by
  rintro ⟨-, -, -, -, -, -, hs⟩
  rw [Measure.keptVals_skipNulls hI] at hs
  simp [optionScope, List.any_filter] at hs

theorem mem_inputs_ne_null {m : Measure} {rows : Relation} {I : Impl} {v : Value}
    (hv : v ∈ m.inputs rows I) : v ≠ .null := by
  unfold Measure.inputs at hv
  split at hv
  · have := canonReps_sub hv
    simp only [List.mem_filter] at this
    simpa using this.2
  · simp only [List.mem_filter] at hv
    simpa using hv.2

/-! ## The kind -/

/-- Does `f`, other than `array_agg`, read `agg_nulls` where `t` opens it? `array_agg`
reads it too, and `AggShimKind.collect` shims it there (ruling 330). -/
def AggFn.nullsOpen (t : ProfileTable) (f : AggFn) : Bool :=
  f != .collect && (ctorReads (.agg f)).any fun p => p.2.1 == "agg_nulls" && t.opensAt p

/-- An aggregate of values without a NULL is no extra of `t.refAt
["agg_nulls"]` beyond `t`'s. -/
theorem AggExtra.refAt_aggNulls {t : ProfileTable} {f : AggFn} {q : Option Nat} {vs : List Value}
    (hv : ∀ v ∈ vs, v ≠ .null) :
    AggExtra t f q vs → AggExtra (t.refAt ["agg_nulls"]) f q vs := by
  rintro ⟨o, hx, hs⟩
  have hno : o ∉ ["agg_nulls"] := by
    simp only [List.mem_singleton]
    rintro rfl
    simp only [optionScope, Bool.and_eq_true, List.any_eq_true, beq_iff_eq] at hs
    obtain ⟨-, x, hx, rfl⟩ := hs
    exact hv _ hx rfl
  exact ⟨o, hx.refAt hno, hs⟩

theorem Measure.nulls_sound {t : ProfileTable} {I : Impl} {m : Measure} {rows : Relation}
    {b : Value} (hI : I.Within t) (hb : m.skipNulls.AllowedP t I rows b) :
    m.AllowedP (t.refAt ["agg_nulls"]) I rows b := by
  obtain ⟨w, ⟨s, hs, hsort, hf⟩, hw⟩ := hb
  have hf := hf.resolve_right fun hk => MeasureExtra.false_skipNulls hI hk.1
  rw [Measure.inputs_skipNulls hI] at hf
  refine ⟨w, ⟨s, hs, fun hso => NullsSortedP.monoOn (fun p hp => ProfileTable.leAt_self_refAt fun ho => ?_)
    (hsort hso), .inl ?_⟩, hw.imp_right fun ⟨ht, hc, hv⟩ => ⟨⟨ht.1, ?_⟩, hc,
      hv.imp_left fun h => (List.mem_filter.mp (Measure.keptVals_skipNulls hI m rows ▸ h)).1⟩⟩
  · rcases sortReads_opt hp with h | h <;> simp [h] at ho
  · refine hf.imp (AggFn.allowedChoice_refAt (fun o ho hi => ?_) _ _ _).mpr
      (AggExtra.refAt_aggNulls fun _ hv => mem_inputs_ne_null hv)
    simp only [List.mem_singleton] at ho
    subst ho
    simp [aggInterpreted] at hi
  · rw [ProfileTable.refAt_allows_of_not_mem (by simp)]; exact ht.2

theorem Measure.nulls_sound_kind {t : ProfileTable} {I : Impl} {m : Measure} {rows : Relation}
    {vs : List Value} {row : Row} {c : Nat} (hI : I.Within t) (_ : m.fn.nullsOpen t = true)
    (hb : Forall2 (fun n x => n.AllowedP t I rows x) [m.skipNulls] vs)
    (hh : ∀ i, i < vs.length → row.getD (c + i) .null = vs.getD i .null) :
    m.AllowedP (t.refAt ["agg_nulls"]) I rows ((Expr.field c).eval row I) := by
  match vs, hb, hh with
  | [b], .cons hb .nil, hh =>
    have hr : row.getD c .null = b := by simpa using hh 0 (by simp)
    simp only [Expr.eval, hr]
    exact Measure.nulls_sound hI hb

/-- Over a window's frame: the helper's value is one the reference allows the
measure, since its inputs are the measure's and it keeps no NULL for the table to
choose about (`MeasureExtra.false_skipNulls`). -/
theorem WinFn.nulls_sound_kind {t : ProfileTable} {I : Impl} {m : Measure} {sort : List SortKey}
    {fr : Frame} {pb : List Row} {x : Row} {pa : List Row} {vs : List Value}
    {row : Row} {c : Nat} (_ : I.Within t) (_ : m.fn.nullsOpen t = true)
    (hb : Forall2 (fun f y => WinFn.AllowedP t pb x pa f y) ([m.skipNulls].map (WinFn.agg · sort fr)) vs)
    (hh : ∀ i, i < vs.length → row.getD (c + i) .null = vs.getD i .null) :
    WinFn.AllowedP (t.refAt ["agg_nulls"]) pb x pa (.agg m sort fr) ((Expr.field c).eval row I) := by
  simp only [List.map_cons, List.map_nil] at hb
  match vs, hb, hh with
  | [b], .cons hb .nil, hh =>
    have hr : row.getD c .null = b := by simpa using hh 0 (by simp)
    simp only [Expr.eval, hr]
    have hl := Impl.lean_within t
    have ho : m.skipNulls.orderFree = m.orderFree := rfl
    simp only [WinFn.AllowedP, ho] at hb ⊢
    split at hb
    · rename_i hof
      simp only [hof, ↓reduceIte]
      refine hb.imp (Measure.nulls_sound hl) fun ⟨hf, hs⟩ => ⟨hf, ?_⟩
      rwa [ProfileTable.refAt_allows_of_not_mem (by simp)]
    · rename_i hof
      simp only [hof, Bool.false_eq_true, ↓reduceIte]
      refine hb.imp ?_ fun hx => ⟨hx.1.refAt (by simp), by
        have hs := hx.2; rwa [Measure.inputs_skipNulls hl] at hs⟩
      rintro ⟨w, hw, hv⟩
      replace hb := hw.resolve_right fun hk => MeasureExtra.false_skipNulls hl hk.1
      refine ⟨w, .inl ?_, hv.imp_right fun ⟨ht, hc, hv⟩ => ⟨⟨ht.1, by
        rw [ProfileTable.refAt_allows_of_not_mem (by simp)]; exact ht.2⟩, hc,
        hv.imp_left fun h => (List.mem_filter.mp (Measure.keptVals_skipNulls hl m _ ▸ h)).1⟩⟩
      simp only [WinFn.Allowed, Measure.Picks] at hb ⊢
      have hi : ∀ rows, m.skipNulls.inputs rows = m.inputs rows := Measure.inputs_skipNulls hl m
      have he : ∀ rows, m.skipNulls.eval rows = m.eval rows := fun rows => by
        unfold Measure.eval; simp only [show m.skipNulls.fn = m.fn from rfl,
          show m.skipNulls.sort = m.sort from rfl, hi]
      simpa only [show m.skipNulls.fn = m.fn from rfl, hi, he] using hb

/-- **`agg_nulls`' kind**: a measure that reads it where the table opens it
(`first`, `last`), grouped or over a window's frame, through the same measure
without its NULLs. -/
def AggShimKind.nulls : AggShimKind where
  options := ["agg_nulls"]
  applies t f := f.nullsOpen t
  cols m := [m.skipNulls]
  guard c := .field c
  sound := Measure.nulls_sound_kind
  windows := true
  winSound _ := WinFn.nulls_sound_kind

end Substrait
