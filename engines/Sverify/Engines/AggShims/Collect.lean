import Sverify.Engines.AggShims.Empty
import Sverify.Engines.AggShims.Nulls

/-!
# The `array_agg` shim (rulings 316 and 330)

`array_agg` reads two options: `empty_group_aggregates` (no values: the
reference's NULL, Spark's and Polars's `[]`) and `agg_nulls` (a NULL value: the
reference skips it, DuckDB and Polars keep it). Kinds do not stack, so
`AggShimKind.collect` decides both (ruling 330). Where a table opens either at
`array_agg`, the list without its NULLs (`Measure.skipNulls`) and its `COUNT`
(`Measure.counted`) are computed in place of it (ruling 365), and the result is
`CASE WHEN COUNT = 0 THEN NULL ELSE helper END` (`emptyGuard`). The `COUNT` counts exactly the
helper's values, so one lemma covers both scopes: the helper holds no NULL, and
where it is read it has a value.

Over a window's frame `array_agg` is not order-free, so every table allows the
helper, which keeps no NULL, the reference's value there (`WinFn.AllowedP`), and
the guard keeps that value.
-/

namespace Substrait
open Functions
variable [Boxes.Ambient]

/-- The options the kind decides. -/
def collectOptions : List String := ["empty_group_aggregates", "agg_nulls"]

/-- Is `f` `array_agg`, reading an option of `collectOptions` where `t` opens it? -/
def AggFn.collectOpen (t : ProfileTable) (f : AggFn) : Bool :=
  f == .collect && (ctorReads (.agg f)).any fun p => collectOptions.contains p.2.1 && t.opensAt p

omit [Boxes.Ambient] in
theorem AggFn.collect_of_collectOpen {t : ProfileTable} {f : AggFn} (h : f.collectOpen t = true) :
    f = .collect := by
  simp only [AggFn.collectOpen, Bool.and_eq_true, beq_iff_eq] at h
  exact h.1

/-- An aggregate of some values, none of them NULL, is no extra of
`t.refAt collectOptions` beyond `t`'s. -/
theorem AggExtra.refAt_collect {t : ProfileTable} {f : AggFn} {q : Option Nat} {vs : List Value}
    (hne : vs ≠ []) (hv : ∀ v ∈ vs, v ≠ .null) :
    AggExtra t f q vs → AggExtra (t.refAt collectOptions) f q vs := by
  rintro ⟨o, ⟨r, hr, os, hos, ho, hi, ⟨b, hb, hn⟩⟩, hs⟩
  have hno : o ∉ collectOptions := by
    simp only [collectOptions, List.mem_cons, List.not_mem_nil, or_false]
    rintro (rfl | rfl)
    · simp [optionScope, hne] at hs
    · simp only [optionScope, Bool.and_eq_true, List.any_eq_true, beq_iff_eq] at hs
      obtain ⟨-, x, hx, rfl⟩ := hs
      exact hv _ hx rfl
  exact ⟨o, ⟨r, hr, os, hos, ho, hi, ⟨b, by rwa [ProfileTable.refAt_allows_of_not_mem hno], hn⟩⟩, hs⟩

omit [Boxes.Ambient] in
theorem collectOptions_not_interpreted : ∀ o ∈ collectOptions, o ∉ aggInterpreted := by
  simp [collectOptions, aggInterpreted]

/-- **One shimmed `array_agg`**: the helper's value `b`, as `t` allows it, and
the `COUNT`'s `k` give a value `t.refAt collectOptions` allows. -/
theorem Measure.collect_allowedP {t : ProfileTable} {I : Impl} {m : Measure} {rows : Relation}
    {b : Value} {k : Int} (hI : I.Within t) (hm : m.fn = .collect)
    (hb : m.skipNulls.AllowedP t I rows b) (hc : m.counted.AllowedP t I rows (.int k)) :
    m.AllowedP (t.refAt collectOptions) I rows (if k = 0 then .null else b) := by
  obtain ⟨s', hs', hk⟩ := Measure.counted_allowedP hc
  simp only [Value.int.injEq] at hk
  subst hk
  obtain ⟨s, hs, hsort, hf⟩ := hb.pick fun ⟨⟨_, h⟩, _⟩ => by simp [Measure.skipNulls, hm] at h
  refine Measure.PickP.allowed ?_
  have hf := hf.resolve_right fun hk => MeasureExtra.false_skipNulls hI hk.1
  rw [Measure.inputs_skipNulls hI] at hf
  have hp := m.inputs_perm' I (hs.trans hs'.symm)
  have hsort' : m.fn.sorts = true → NullsSortedP (t.refAt collectOptions) m.sort s := fun hso =>
    NullsSortedP.monoOn (fun p hp => ProfileTable.leAt_self_refAt fun ho => by
      rcases sortReads_opt hp with h | h <;> simp [collectOptions, h] at ho) (hsort hso)
  by_cases hv : m.inputs s I = []
  · have hn : (m.inputs s' I).length = 0 := by rw [← hp.length_eq, hv]; rfl
    have h0 : ((m.inputs s' I).length : Int) = 0 := by simp [hn]
    simp only [h0, ↓reduceIte]
    refine ⟨s, hs, hsort', .inl (.inl ?_)⟩
    rw [hv, hm]
    simp [AggFn.AllowedChoice, AggFn.Picks, AggFn.apply]
  · have hn : ((m.inputs s' I).length : Int) ≠ 0 := by
      have : 0 < (m.inputs s I).length := by
        cases h : m.inputs s I with
        | nil => exact absurd h hv
        | cons _ _ => simp
      rw [hp.length_eq] at this
      omega
    simp only [hn, ↓reduceIte]
    exact ⟨s, hs, hsort', .inl (hf.imp
      (AggFn.allowedChoice_refAt collectOptions_not_interpreted _ _ _).mpr
      (AggExtra.refAt_collect hv fun _ hx => mem_inputs_ne_null hx))⟩

theorem Measure.collect_sound {t : ProfileTable} {I : Impl} {m : Measure} {rows : Relation}
    {vs : List Value} {row : Row} {c : Nat} (hI : I.Within t) (hm : m.fn.collectOpen t = true)
    (hb : Forall2 (fun n x => n.AllowedP t I rows x) [m.skipNulls, m.counted] vs)
    (hh : ∀ i, i < vs.length → row.getD (c + i) .null = vs.getD i .null) :
    m.AllowedP (t.refAt collectOptions) I rows ((emptyGuard c (c + 1)).eval row I) := by
  match vs, hb, hh with
  | [b, n], .cons hb (.cons hc .nil), hh =>
    obtain ⟨s', -, rfl⟩ := Measure.counted_allowedP hc
    have hr : row.getD c .null = b := by simpa using hh 0 (by simp)
    have hn : row.getD (c + 1) .null = .int (m.inputs s' I).length := by simpa using hh 1 (by simp)
    rw [emptyGuard_eval hI hn, hr]
    exact Measure.collect_allowedP hI (AggFn.collect_of_collectOpen hm) hb hc

/-- Over a window's frame: `array_agg` is not order-free, so without its NULLs
(`MeasureExtra.false_skipNulls`) the value is the reference's under every table, and
the guard keeps it, NULL for a frame of no values. -/
theorem WinFn.collect_sound {t : ProfileTable} {I : Impl} {m : Measure} {sort : List SortKey}
    {fr : Frame} {pb : List Row} {x : Row} {pa : List Row} {vs : List Value}
    {row : Row} {c : Nat} (hI : I.Within t) (hm : m.fn.collectOpen t = true)
    (hb : Forall2 (fun f y => WinFn.AllowedP t pb x pa f y)
      ([m.skipNulls, m.counted].map (WinFn.agg · sort fr)) vs)
    (hh : ∀ i, i < vs.length → row.getD (c + i) .null = vs.getD i .null) :
    WinFn.AllowedP (t.refAt collectOptions) pb x pa (.agg m sort fr)
      ((emptyGuard c (c + 1)).eval row I) := by
  have hc := AggFn.collect_of_collectOpen hm
  have hof : m.orderFree = false := by simp [Measure.orderFree, hc]; decide
  simp only [List.map_cons, List.map_nil] at hb
  match vs, hb, hh with
  | [b, n], .cons hb (.cons hcnt .nil), hh =>
    have hcnt' : m.counted.AllowedP t Impl.lean (fr.rows sort pb x pa) n := by
      have ho : m.counted.orderFree = true := by simp [Measure.orderFree, Measure.counted]; decide
      simp only [WinFn.AllowedP, ho, ↓reduceIte] at hcnt
      exact hcnt.resolve_right (fun ⟨h, _⟩ => by rcases h with h | h <;> simp [Measure.counted] at h)
    obtain ⟨s', hs', rfl⟩ := Measure.counted_allowedP hcnt'
    have hr : row.getD c .null = b := by simpa using hh 0 (by simp)
    have hn : row.getD (c + 1) .null = .int (m.inputs s' Impl.lean).length := by
      simpa using hh 1 (by simp)
    rw [emptyGuard_eval hI hn, hr]
    have hl := Impl.lean_within t
    have hof' : m.skipNulls.orderFree = false := hof
    simp only [WinFn.AllowedP, hof, hof', Bool.false_eq_true, ↓reduceIte, WinFn.Allowed] at hb ⊢
    have hcp : m.fn.classPick = false := by rw [hc]; rfl
    replace hb : b = m.skipNulls.eval (fr.rows sort pb x pa) := by
      obtain ⟨w, hw, hv⟩ := hb
      obtain rfl := hv.resolve_right fun h => by
        obtain ⟨⟨⟨_, h⟩, _⟩, _⟩ := h
        simp [Measure.skipNulls, hc] at h
      exact (Measure.picks_of_not_classPick (m := m.skipNulls) hcp).mp
        (hw.resolve_right fun hk => MeasureExtra.false_skipNulls hl hk.1)
    refine ⟨_, .inl ((Measure.picks_of_not_classPick hcp).mpr ?_), .inl rfl⟩
    have he : m.skipNulls.eval (fr.rows sort pb x pa) = m.eval (fr.rows sort pb x pa) := by
      unfold Measure.eval
      simp only [show m.skipNulls.fn = m.fn from rfl, show m.skipNulls.sort = m.sort from rfl,
        Measure.inputs_skipNulls hl]
    split
    · rename_i h0
      have hnil : m.inputs ((fr.rows sort pb x pa).mergeSort (sortLe m.sort)) = [] := by
        have hp := m.inputs_perm' Impl.lean
          ((List.mergeSort_perm (fr.rows sort pb x pa) (sortLe m.sort)).trans hs'.symm)
        exact List.eq_nil_of_length_eq_zero (by rw [hp.length_eq]; omega)
      simp only [Measure.eval, hc, hnil, AggFn.apply]
    · rw [hb, he]

/-- **`array_agg`'s kind** (rulings 316 and 330): where the table opens
`empty_group_aggregates` or `agg_nulls` at it, grouped or over a window's
frame, the list without its NULLs, NULL where its `COUNT` is 0. -/
def AggShimKind.collect : AggShimKind where
  options := collectOptions
  applies t f := f.collectOpen t
  cols m := [m.skipNulls, m.counted]
  guard c := emptyGuard c (c + 1)
  sound := Measure.collect_sound
  windows := true
  winSound _ := WinFn.collect_sound

end Substrait
