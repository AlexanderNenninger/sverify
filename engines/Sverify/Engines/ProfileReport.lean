import Sverify.Engines.Transfer
import Sverify.Engines.NoDouble
import Sverify.Analysis.AllowedAnalysis

/-!
# The engine's own report (#2545, rulings 289, 308 to 310)

`verify(semantics="polars")` reads a plan under the engine's own profile. The
checker's report there rests on one theorem (ruling 309, S1): every result the
engine's table `u` allows for `r` is one the reference allows, where every
option `r` reads is

* transferred: `u`'s behaviours are within the reference's there
  (`ProfileTable.LeAt`), or
* unreached: no call or aggregate of `r`, on the rows of any result the
  reference allows for its inputs, is in the option's scope (`optionScope`).

Values upstream of a call differ from the reference's only where an option is
transferred, so they stay the reference's (`Expr.eval_eq_of_leanOff`), and the
reachability argument covers every evaluation the engine's table allows.

The induction is stated toward any table `vt` that allows the reference's
behaviours at the unreached options (`Unreached vt os`, #2539 C2b), such as
`ProfileTable.approx u`, which keeps the engine's own choices at the approximate
options; there the unreached scopes are read on the results `vt` allows
(`Rel.HitsAllI`). The reference's own table is one such `vt`
(`Unreached.reference`), and on it `Rel.HitsAllI` is `Rel.HitsAll`
(`Rel.hitsAllI_reference`), so S1 (`Rel.allowed_of_unreached`) is a corollary
(#4050).
-/

namespace Substrait
open Functions (Ctor)

variable [Boxes.Ambient]

/-! ## Calls in an option's scope -/

/-- A property of a call: its function, its arguments, and at an aggregate its measure's `SUM`
digits (`optionScope`). -/
abbrev CallPred := Ctor → List Value → Option Nat → Prop

/-- Does evaluating `e` on `row` with Lean's functions call `c` on arguments
`args` with `bad c args`? Only the branch a `CASE` takes, and a lambda on every
element, as `Expr.issues` reads them. -/
def Expr.Hits (bad : CallPred) (row : Row) : Expr → Prop
  | .lit _ | .field _ => False
  | .un f a => a.Hits bad row ∨ bad (.un f) [a.eval row] (some minSumDigits)
  | .bin f a b => a.Hits bad row ∨ b.Hits bad row ∨ bad (.bin f) [a.eval row, b.eval row] (some minSumDigits)
  | .ifThen c t e => c.Hits bad row ∨ if (c.eval row).isTrue then t.Hits bad row else e.Hits bad row
  | .hof _ l b => l.Hits bad row ∨ ∃ x ∈ (l.eval row).elems, b.Hits bad (x :: row)

/-- `I` is Lean's own at every call, except where `bad` holds. -/
def Impl.LeanOff (bad : CallPred) (I : Impl) : Prop :=
  (∀ f v, I.un f v = f.apply v ∨ bad (.un f) [v] (some minSumDigits)) ∧
    ∀ f v w, I.bin f v w = f.apply v w ∨ bad (.bin f) [v, w] (some minSumDigits)

/-- **Where no call is in scope, the engine's functions are Lean's.** -/
theorem Expr.eval_eq_of_leanOff {bad : CallPred} {I : Impl}
    (hI : I.LeanOff bad) : ∀ {e : Expr} {row : Row}, ¬e.Hits bad row → e.eval row I = e.eval row
  | .lit _, _, _ | .field _, _, _ => rfl
  | .un f a, row, h => by
    simp only [Expr.Hits, not_or] at h
    simp only [Expr.eval, eval_eq_of_leanOff hI h.1]
    exact (hI.1 f _).resolve_right h.2
  | .bin f a b, row, h => by
    simp only [Expr.Hits, not_or] at h
    simp only [Expr.eval, eval_eq_of_leanOff hI h.1, eval_eq_of_leanOff hI h.2.1]
    exact (hI.2 f _ _).resolve_right h.2.2
  | .ifThen c t e, row, h => by
    simp only [Expr.Hits, not_or] at h
    simp only [Expr.eval, eval_eq_of_leanOff hI h.1]
    split
    · next hc => simp only [hc, ↓reduceIte] at h; exact eval_eq_of_leanOff hI h.2
    · next hc => simp only [hc, Bool.false_eq_true, ↓reduceIte] at h; exact eval_eq_of_leanOff hI h.2
  | .hof f l b, row, h => by
    simp only [Expr.Hits, not_or, not_exists, not_and] at h
    simp only [Expr.eval, eval_eq_of_leanOff hI h.1]
    exact HoFn.apply_congr f _ fun x hx => eval_eq_of_leanOff hI (h.2 x hx)

/-! ## The options left unreached -/

/-- A call of `c` on `args` in the scope of an option of `os` that `c`'s group
has (`CallExtra`, `AggExtra`). -/
def InScope (os : List String) (c : Ctor) (args : List Value) (q : Option Nat) : Prop :=
  ∃ r, Functions.rowOf c = some r ∧ ∃ gos, Functions.groups.lookup r.group = some gos ∧
    ∃ o ∈ gos, o ∈ os ∧ optionScope o c args q = true

/-- A call of `c` on `args` in the scope of an option of `os` where `u` gives `c` an extra
behaviour (`ExtraAt`): the calls whose value `u` may move at `os` (ruling 517 I). A call in an
option's scope where `u` gives it nothing extra is not one: DuckDB's IEEE division of doubles by
a zero. -/
def ExtraIn (u : ProfileTable) (os : List String) (c : Ctor) (args : List Value) (q : Option Nat) :
    Prop :=
  ∃ o ∈ os, ExtraAt u c o ∧ optionScope o c args q = true

theorem ExtraIn.inScope {u : ProfileTable} {os : List String} {c : Ctor} {args : List Value}
    {q : Option Nat} : ExtraIn u os c args q → InScope os c args q :=
  fun ⟨o, hoo, ⟨r, hr, gos, hg, ho, _⟩, hs⟩ => ⟨r, hr, gos, hg, o, ho, hoo, hs⟩

/-- No option of `os` is one `AllowedP` reads a choice at: an aggregate's
(`aggInterpreted`), a sort's or a window sum's, or one read before a
measure's NULLs are dropped (`agg_nulls`, `MeasureExtra`), or for the member of a class
that `FIRST` and `LAST` give (`tie_pick`, `AggFn.TieOpen`). Those must be transferred. -/
def ScopedOnly (os : List String) : Prop :=
  ∀ o ∈ os, o ∉ aggInterpreted ∧ o ≠ "null_order" ∧ o ≠ "clustered" ∧ o ≠ "window_sum_algo" ∧
    o ≠ "agg_nulls" ∧ o ≠ "tie_pick"

omit [Boxes.Ambient] in
theorem sortReads_not_scoped {os : List String} (hos : ScopedOnly os) {keys : List SortKey} :
    ∀ p ∈ sortReads keys, p.2.1 ∉ os := by
  intro p hp ho
  simp only [sortReads, List.mem_append, List.mem_map] at hp
  rcases hp with ⟨k, -, rfl⟩ | hp
  · exact (hos _ ho).2.1 rfl
  · split at hp
    · rw [List.mem_singleton.mp hp] at ho; exact (hos _ ho).2.2.1 rfl
    · simp at hp

/-- The values a measure keeps are Lean's where none of its expressions is in scope. -/
theorem Measure.keptVals_eq_of_noHits {bad : CallPred} {I : Impl}
    (hI : I.LeanOff bad) {m : Measure} {rows : Relation}
    (h : ∀ row ∈ rows, ∀ e ∈ m.exprs, ¬e.Hits bad row) :
    m.keptVals rows I = m.keptVals rows Impl.lean := by
  have hk : m.kept rows I = m.kept rows := by
    unfold Measure.kept
    cases hc : m.filter with
    | none => rfl
    | some c =>
      exact List.filter_congr fun row hrow => by
        rw [Expr.eval_eq_of_leanOff hI (h row hrow c (by simp [Measure.exprs, hc]))]
  have hkr : ∀ row ∈ m.kept rows, row ∈ rows := fun row hr => by
    unfold Measure.kept at hr; split at hr
    · exact hr
    · exact (List.mem_filter.mp hr).1
  unfold Measure.keptVals
  simp only [hk, List.map_congr_left fun row hrow =>
    Expr.eval_eq_of_leanOff hI (h row (hkr row hrow) m.arg (by simp [Measure.exprs]))]

/-- A measure's inputs are Lean's where none of its expressions is in scope. -/
theorem Measure.inputs_eq_of_noHits {bad : CallPred} {I : Impl}
    (hI : I.LeanOff bad) {m : Measure} {rows : Relation}
    (h : ∀ row ∈ rows, ∀ e ∈ m.exprs, ¬e.Hits bad row) : m.inputs rows I = m.inputs rows := by
  have hv := Measure.keptVals_eq_of_noHits hI h
  unfold Measure.keptVals at hv
  unfold Measure.inputs
  simp only [hv]

/-- A group of a key the aggregate may emit is one of `aggGroups`. -/
theorem groupRows_mem_aggGroups {gs : List Expr} {rows : Relation} {ks : List Row}
    (hge : gs.isEmpty = false) (hreps : IsReps Row.canon (rows.map (groupKey gs)) ks) {k : Row}
    (hk : k ∈ ks) : groupRows gs rows k ∈ aggGroups gs rows := by
  obtain ⟨ky, hky, hc, -⟩ := hreps.2.1 k hk
  simp only [aggGroups, hge, Bool.false_eq_true, ↓reduceIte, List.mem_map]
  refine ⟨_, classRep_mem_canonReps hky, ?_⟩
  unfold groupRows
  rw [classRep_canon (c := Row.canon) (le := Row.leRaw) (rows.map (groupKey gs)) ky, ← hc]

/-- `v` allows the reference's behaviours at each option of `os`. -/
def ProfileTable.RefAt (v : ProfileTable) (os : List String) : Prop :=
  ∀ o ∈ os, ∀ g ps, v.allows g o ps = Profile.reference.table.allows g o ps

/-- `v` allows a function no behaviour beyond the reference's at an option its group
has, other than the ones that open no value of their own (`callInterpreted`): what `v` allows a call or an
aggregate there is the reference's, so neither is an extra (`CallExtra`, `AggExtra`). -/
def ProfileTable.ExtraFree (v : ProfileTable) : Prop :=
  ∀ (c : Ctor) (r : Functions.FnRow) (gos : List String), Functions.rowOf c = some r →
    Functions.groups.lookup r.group = some gos → ∀ o ∈ gos, o ∉ callInterpreted →
      ∀ b ∈ v.allows r.group o (c.asks o), b ∈ Profile.reference.table.allows r.group o (c.asks o)

/-- The options `os` may be left unreached toward `v`: no choice `AllowedP`
interprets (`ScopedOnly`), `v` the reference's there, and `v` adds no function a
behaviour (`ProfileTable.ExtraFree`). -/
def Unreached (v : ProfileTable) (os : List String) : Prop :=
  ScopedOnly os ∧ v.RefAt os ∧ v.ExtraFree

omit [Boxes.Ambient] in
/-- The reference's own table leaves unreached any options that are no choice
`AllowedP` interprets. -/
theorem Unreached.reference {os : List String} (hos : ScopedOnly os) :
    Unreached Profile.reference.table os :=
  ⟨hos, fun _ _ _ _ => rfl, fun _ _ _ _ _ _ _ _ _ hb => hb⟩

omit [Boxes.Ambient] in
/-- A read `v` is within, with the reference's rows at `os`, where `v` is the
reference's at `os`. -/
theorem ProfileTable.leAt_refAt_target {u v : ProfileTable} {os : List String} (hv : v.RefAt os)
    {p : Read} (h : p.2.1 ∉ os → u.LeAt v p) : (u.refAt os).LeAt v p := by
  by_cases hp : p.2.1 ∈ os
  · intro b hb
    rw [ProfileTable.refAt_allows_of_mem hp] at hb
    exact ⟨b, (hv _ hp _ _).symm ▸ hb, by simp [behaviourLe]⟩
  · intro b hb
    rw [ProfileTable.refAt_allows_of_not_mem hp] at hb
    exact h hp b hb

/-- **An aggregate whose values are in no unreached scope** allows what the
reference allows, where every other option it reads is transferred. -/
theorem AggFn.allowedP_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {f : AggFn} (hle : ∀ p ∈ f.reads, p.2.1 ∉ os → u.LeAt vt p)
    {q : Option Nat} {vs : List Value} (hn : ¬ExtraIn u os (.agg f) vs q) {v : Value} :
    f.AllowedP u q vs v → f.AllowedP vt q vs v := by
  have hw : f.AllowedP (u.refAt os) q vs v → f.AllowedP vt q vs v :=
    AggFn.AllowedP.monoOn fun p hp => ProfileTable.leAt_refAt_target hos.2.1 (hle p hp)
  rintro (hc | ⟨o, ⟨row, hr, os', hos', ho, hi, ⟨b, hb, hnb⟩⟩, hs⟩)
  · exact hw (.inl ((AggFn.allowedChoice_refAt (fun o h => (hos.1 o h).1) f vs v).mpr hc))
  · by_cases hoo : o ∈ os
    · exact absurd ⟨o, hoo, ⟨row, hr, os', hos', ho, hi, b, hb, hnb⟩, hs⟩ hn
    · have hp : (row.group, o, ([] : List Behaviour)) ∈ f.reads := by
        simp only [AggFn.reads, ctorReads, hr, hos', Option.getD_some, List.mem_append,
          List.mem_map, List.mem_filter]
        exact .inl ⟨o, ⟨ho, optionApplies_of_scope hs⟩, rfl⟩
      exact absurd (hos.2.2 _ _ _ hr hos' o ho hi _ (ProfileTable.LeAt.mem (hle _ hp hoo)
        (not_mem_aggInterpreted hi) hb)) hnb

/-- A table within `vt` at a measure's reads off `os` gives it no `MeasureExtra`:
`agg_nulls` is never in `os`, and `vt` adds no aggregate a behaviour. -/
theorem MeasureExtra.false_of_target {u vt : ProfileTable} {os : List String}
    (hos : Unreached vt os) {m : Measure} (hle : ∀ p ∈ m.reads, p.2.1 ∉ os → u.LeAt vt p)
    {rows : Relation} {I : Impl} : ¬MeasureExtra u m rows I := by
  rintro ⟨r, hr, gos, hgos, ho, ⟨b, hb, hn⟩, -⟩
  have hm : (r.group, "agg_nulls", ([] : List String)) ∈ m.reads :=
    List.mem_append_right _ (List.mem_append_left _
      (List.mem_append_left _ (MeasureExtra.mem_ctorReads hr hgos ho)))
  have hi : "agg_nulls" ∉ callInterpreted := by simp [callInterpreted, aggInterpreted]
  exact hn (hos.2.2 _ _ _ hr hgos _ ho hi _
    ((hle _ hm fun h => (hos.1 _ h).2.2.2.2.1 rfl).mem (not_mem_aggInterpreted hi) hb))

/-- A measure with Lean's functions whose inputs are in no unreached scope. -/
theorem Measure.allowedP_lean_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {m : Measure} (hle : ∀ p ∈ m.reads, p.2.1 ∉ os → u.LeAt vt p)
    {rows : Relation}
    (hgrp : ∀ s : Relation, s.Perm rows → ¬ExtraIn u os (.agg m.fn) (m.inputs s) m.sumDigits)
    {v : Value} (h : m.AllowedP u Impl.lean rows v) :
    m.AllowedP vt Impl.lean rows v := by
  obtain ⟨w, ⟨s, hs, hsort, ha⟩, hw⟩ := h
  refine ⟨w, ⟨s, hs, fun hso => NullsSortedP.monoOn (fun p hp => hle p ?_ ?_) (hsort hso), ?_⟩,
    hw.imp_right (And.imp_left fun ht => ht.of_leAt (hle _ (List.mem_append_right _
      (List.mem_append_left _ (List.mem_append_left _ ht.mem_ctorReads)))
      fun h => (hos.1 _ h).2.2.2.2.2 rfl))⟩
  · exact List.mem_append_right _ (List.mem_append_right _
      (List.mem_append_left _ (by simp only [Measure.sortReads, hso, ↓reduceIte]; exact hp)))
  · exact sortReads_not_scoped hos.1 p hp
  · exact .inl (AggFn.allowedP_target_of hos
      (fun p hp => hle p (List.mem_append_right _ (List.mem_append_left _ hp)))
      (hgrp s hs) (ha.resolve_right fun hk => MeasureExtra.false_of_target hos hle hk.1))

theorem Measure.allowedP_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {I : Impl} (hI : I.LeanOff (ExtraIn u os)) {m : Measure}
    (hle : ∀ p ∈ m.reads, p.2.1 ∉ os → u.LeAt vt p) {rows : Relation}
    (hrow : ∀ row ∈ rows, ∀ e ∈ m.exprs, ¬e.Hits (ExtraIn u os) row)
    (hgrp : ∀ s : Relation, s.Perm rows → ¬ExtraIn u os (.agg m.fn) (m.inputs s) m.sumDigits)
    {v : Value} (h : m.AllowedP u I rows v) : m.AllowedP vt Impl.lean rows v := by
  obtain ⟨w, ⟨s, hs, hsort, ha⟩, hw⟩ := h
  have ha := ha.resolve_right fun hk => MeasureExtra.false_of_target hos hle hk.1
  rw [Measure.inputs_eq_of_noHits hI fun row hr e he => hrow row (hs.mem_iff.mp hr) e he] at ha
  refine Measure.allowedP_lean_target_of hos hle hgrp ⟨w, ⟨s, hs, hsort, .inl ha⟩,
    hw.imp_right (And.imp_right fun hc => ?_)⟩
  unfold Measure.SameClass at hc ⊢
  rwa [← Measure.keptVals_eq_of_noHits hI hrow]

theorem WinFn.allowedP_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {f : WinFn} (hle : ∀ p ∈ f.reads, p.2.1 ∉ os → u.LeAt vt p)
    {pb pa : List Row} {x : Row}
    (hgrp : ∀ m ms fr, f = .agg m ms fr → ∀ s : Relation, s.Perm (fr.rows ms pb x pa) →
      ¬ExtraIn u os (.agg m.fn) (m.inputs s) m.sumDigits)
    {v : Value} (h : f.AllowedP u pb x pa v) : f.AllowedP vt pb x pa v := by
  cases f with
  | agg m sort fr =>
    simp only [WinFn.AllowedP] at h ⊢
    split at h
    · rename_i ho
      simp only [ho, ite_true]
      rcases h with h | ⟨hf, hb⟩
      · refine .inl (Measure.allowedP_lean_target_of hos (fun p hp => hle p (List.mem_append_left _ hp))
          (fun s hs => hgrp m sort fr rfl s hs) h)
      · have hp : ("win.agg", "window_sum_algo", ([] : List String)) ∈ (WinFn.agg m sort fr).reads := by
          simp only [WinFn.reads, List.mem_append]
          exact .inr (by simp only [hf, ↓reduceIte]; exact List.mem_singleton_self _)
        exact .inr ⟨hf, ProfileTable.LeAt.mem (hle _ hp fun h => (hos.1 _ h).2.2.2.1 rfl)
          (by simp [aggInterpreted]) hb⟩
    · rename_i ho
      simp only [ho, Bool.false_eq_true, ↓reduceIte]
      obtain ⟨w, hw, hv⟩ := h.resolve_right fun hx => by
        by_cases hoo : "empty_group_aggregates" ∈ os
        · exact hgrp m sort fr rfl _ (.refl _) ⟨_, hoo, hx⟩
        · obtain ⟨_, hr, _, hg, ho, hi, b, hb, hn⟩ := hx.1.monoOn (fun p hp he => hle p
            (List.mem_append_left _ (List.mem_append_right _ (List.mem_append_left _
              (List.mem_append_left _ hp)))) (he ▸ hoo)) hx.2
          exact hn (hos.2.2 _ _ _ hr hg _ ho hi _ hb)
      exact .inl ⟨w, .inl (hw.resolve_right fun hk =>
        MeasureExtra.false_of_target hos (fun p hp => hle p (List.mem_append_left _ hp)) hk.1),
        hv.imp_right (And.imp_left fun ht => ht.of_leAt (hle _ (List.mem_append_left _
          (List.mem_append_right _ (List.mem_append_left _
            (List.mem_append_left _ ht.mem_ctorReads))))
          fun h => (hos.1 _ h).2.2.2.2.2 rfl))⟩
  | _ => simp only [WinFn.AllowedP] at h ⊢; exact h

theorem windowRowsP_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {part : List Nat} {fns : List WinFn}
    (hle : ∀ p ∈ fns.flatMap WinFn.reads, p.2.1 ∉ os → u.LeAt vt p) :
    ∀ {before after : List Row} {out : Relation},
      (∀ m ms fr, WinFn.agg m ms fr ∈ fns → ∀ b x a, before ++ after = b ++ x :: a →
        ∀ s : Relation, s.Perm (fr.rows ms (b.filter (samePart part x)) x (a.filter (samePart part x))) →
        ¬ExtraIn u os (.agg m.fn) (m.inputs s) m.sumDigits) →
      windowRowsP u part fns before after out →
      windowRowsP vt part fns before after out
  | _, [], _, _, h => h
  | before, x :: after, _, hg, ⟨vs, rest, he, hv, hr⟩ => by
    refine ⟨vs, rest, he, Forall2.imp_mem (fun f hf v hfv => ?_) hv,
      windowRowsP_target_of hos hle (before := before ++ [x])
        (fun m ms fr hm b y a he => hg m ms fr hm b y a (by simpa using he)) hr⟩
    exact WinFn.allowedP_target_of hos (fun p hp => hle p (List.mem_flatMap.mpr ⟨f, hf, hp⟩))
      (fun m ms fr he => hg m ms fr (he ▸ hf) before x after rfl) hfv

theorem aggAllowedP_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {I : Impl} (hI : I.LeanOff (ExtraIn u os)) {gs : List Expr} {ms : List Measure}
    (hle : ∀ p ∈ ms.flatMap Measure.reads, p.2.1 ∉ os → u.LeAt vt p)
    {rows out : Relation}
    (hrows : ∀ row ∈ rows, ∀ e ∈ gs ++ ms.flatMap Measure.exprs, ¬e.Hits (ExtraIn u os) row)
    (hgrp : ∀ m ∈ ms, ∀ s : Relation, (∃ grp ∈ aggGroups gs rows, s.Perm grp) →
      ¬ExtraIn u os (.agg m.fn) (m.inputs s) m.sumDigits)
    (h : aggAllowedP u I gs ms rows out) :
    aggAllowedP vt Impl.lean gs ms rows out := by
  have hk : ∀ row ∈ rows, groupKey gs row I = groupKey gs row := fun row hrow =>
    List.map_congr_left fun e he => Expr.eval_eq_of_leanOff hI
      (hrows row hrow e (List.mem_append_left _ he))
  have hgr : ∀ k, groupRows gs rows k I = groupRows gs rows k := fun k => by
    unfold groupRows; exact List.filter_congr fun row hrow => by rw [hk row hrow]
  have hms : ∀ {rows'}, (∀ y ∈ rows', y ∈ rows) → rows' ∈ aggGroups gs rows → ∀ m ∈ ms, ∀ v,
      m.AllowedP u I rows' v → m.AllowedP vt Impl.lean rows' v :=
    fun {rows'} hsub hg m hmem v hv => Measure.allowedP_target_of hos hI
      (fun p hp => hle p (List.mem_flatMap.mpr ⟨m, hmem, hp⟩))
      (fun row hr e he => hrows row (hsub row hr) e
        (List.mem_append_right _ (List.mem_flatMap.mpr ⟨m, hmem, he⟩)))
      (fun s hs => hgrp m hmem s ⟨rows', hg, hs⟩) hv
  unfold aggAllowedP at h ⊢
  by_cases hge : gs.isEmpty = true
  · simp only [hge, ↓reduceIte] at h ⊢
    obtain ⟨vs, rfl, h2⟩ := h
    exact ⟨vs, rfl, Forall2.imp_mem (fun m hmem v hv => hms (fun _ h => h)
      (by simp [aggGroups, hge]) m hmem v hv) h2⟩
  · simp only [Bool.not_eq_true] at hge
    simp only [hge, Bool.false_eq_true, ↓reduceIte] at h ⊢
    obtain ⟨ks, hreps, h2⟩ := h
    rw [List.map_congr_left hk] at hreps
    refine ⟨ks, hreps, Forall2.imp_mem (fun k hk row h' => ?_) h2⟩
    obtain ⟨vs, hrow', hv⟩ := h'
    rw [hgr] at hv
    exact ⟨vs, hrow', Forall2.imp_mem (fun m hmem v hv' =>
      hms (fun _ h => (List.mem_filter.mp h).1) (groupRows_mem_aggGroups hge hreps hk) m hmem v hv')
      hv⟩

/-! ## The induction -/

/-- Is a window aggregate of `fns` a `bad` call on the rows of a frame of `i` (`FrameOf`), in
some order of them, as an aggregate reads its group's? -/
def WinFn.FrameHits (bad : CallPred) (P : List SortKey → Relation → Prop) (part : List Nat)
    (sort : List SortKey) (fns : List WinFn) (i : Relation) : Prop :=
  ∃ m ms fr, WinFn.agg m ms fr ∈ fns ∧ ∃ f, FrameOf P part sort ms fr i f ∧
    ∃ s : Relation, s.Perm f ∧ bad (.agg m.fn) (m.inputs s) m.sumDigits

/-- What a window aggregate reads there: rows of the input, at most as many as it has. -/
theorem WinFn.FrameHits.rows {bad : CallPred} {P : List SortKey → Relation → Prop}
    {part : List Nat} {sort : List SortKey} {fns : List WinFn} {i : Relation}
    (h : WinFn.FrameHits bad P part sort fns i) :
    ∃ m ∈ WinFn.aggs fns, ∃ s : Relation, ((∀ y ∈ s, y ∈ i) ∧ s.length ≤ i.length) ∧
      bad (.agg m.fn) (m.inputs s) m.sumDigits := by
  obtain ⟨m, ms, fr, hm, f, hf, s, hs, hh⟩ := h
  exact ⟨m, List.mem_filterMap.mpr ⟨_, hm, rfl⟩, s,
    ⟨fun y hy => hf.sub.1 y (hs.mem_iff.mp hy), hs.length_eq ▸ hf.sub.2⟩, hh⟩

/-- **Where `r` makes a `bad` call** (one in an unreached scope: `InScope os`,
`ExtraIn u os`): on the rows of a result the reference allows for an input, an expression of `r`
makes one (`Expr.Hits`), or an aggregate or a window aggregate is one on its values. -/
def Rel.HitsAll (cat : Catalog) (bad : CallPred) : Rel → Prop
  | .read _ | .values _ _ => False
  | .filter r c => r.HitsAll cat bad ∨ ∃ i, r.Allowed cat i ∧ ∃ row ∈ i, c.Hits bad row
  | .project r es => r.HitsAll cat bad ∨ ∃ i, r.Allowed cat i ∧ ∃ row ∈ i, ∃ e ∈ es, e.Hits bad row
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => r.HitsAll cat bad
  | .cross a b | .unionAll a b => a.HitsAll cat bad ∨ b.HitsAll cat bad
  | .join a b _ on | .semi a b _ on => a.HitsAll cat bad ∨ b.HitsAll cat bad ∨
      ∃ x y, a.Allowed cat x ∧ b.Allowed cat y ∧ ∃ xr ∈ x, ∃ yr ∈ y, on.Hits bad (xr ++ yr)
  | .window r part sort fns => r.HitsAll cat bad ∨ ∃ i, r.Allowed cat i ∧
      WinFn.FrameHits bad (fun k o => o.Pairwise (sortLe k · · = true)) part sort fns i
  | .aggregate r gs ms => r.HitsAll cat bad ∨ ∃ i, r.Allowed cat i ∧
      ((∃ row ∈ i, ∃ e ∈ gs ++ ms.flatMap Measure.exprs, e.Hits bad row) ∨
        ∃ m ∈ ms, ∃ s : Relation, (∃ grp ∈ aggGroups gs i, s.Perm grp) ∧ bad (.agg m.fn) (m.inputs s) m.sumDigits)

/-- `Rel.HitsAll`, with the calls read on the results `vt` allows rather than
the reference's. -/
def Rel.HitsAllI (vt : ProfileTable) (cat : Catalog) (bad : CallPred) : Rel → Prop
  | .read _ | .values _ _ => False
  | .filter r c => r.HitsAllI vt cat bad ∨ ∃ i, r.AllowedI vt Impl.lean cat i ∧ ∃ row ∈ i, c.Hits bad row
  | .project r es => r.HitsAllI vt cat bad ∨ ∃ i, r.AllowedI vt Impl.lean cat i ∧ ∃ row ∈ i, ∃ e ∈ es, e.Hits bad row
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => r.HitsAllI vt cat bad
  | .cross a b | .unionAll a b => a.HitsAllI vt cat bad ∨ b.HitsAllI vt cat bad
  | .join a b _ on | .semi a b _ on => a.HitsAllI vt cat bad ∨ b.HitsAllI vt cat bad ∨
      ∃ x y, a.AllowedI vt Impl.lean cat x ∧ b.AllowedI vt Impl.lean cat y ∧ ∃ xr ∈ x, ∃ yr ∈ y, on.Hits bad (xr ++ yr)
  | .window r part sort fns => r.HitsAllI vt cat bad ∨ ∃ i, r.AllowedI vt Impl.lean cat i ∧
      WinFn.FrameHits bad (NullsSortedP vt) part sort fns i
  | .aggregate r gs ms => r.HitsAllI vt cat bad ∨ ∃ i, r.AllowedI vt Impl.lean cat i ∧
      ((∃ row ∈ i, ∃ e ∈ gs ++ ms.flatMap Measure.exprs, e.Hits bad row) ∨
        ∃ m ∈ ms, ∃ s : Relation, (∃ grp ∈ aggGroups gs i, s.Perm grp) ∧ bad (.agg m.fn) (m.inputs s) m.sumDigits)

/-- **Toward the reference's own table, the scopes are `Rel.HitsAll`'s**: the
results it allows with Lean's functions are the reference's (`Rel.allowedI_reference`). -/
theorem Rel.hitsAllI_reference {cat : Catalog} {bad : CallPred}
    (r : Rel) : r.HitsAllI Profile.reference.table cat bad ↔ r.HitsAll cat bad := by
  induction r <;> simp only [Rel.HitsAllI, Rel.HitsAll, Rel.allowedI_reference, WinFn.FrameHits, FrameOf,
    NullsSortedP.reference, *]

/-- **S1 toward `vt`** (ruling 309): under the engine's table `u` and functions `I`
Lean's outside the unreached scopes, a result is one `vt` allows with Lean's
functions, where every option `r` reads is transferred to `vt` or in `os`, and no
call of `r` is in the scope of an option of `os` on any result `vt` allows for its
inputs. -/
theorem Rel.allowedI_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {I : Impl} (hI : I.LeanOff (ExtraIn u os)) {cat : Catalog} :
    ∀ {r : Rel}, (∀ p ∈ r.reads, p.2.1 ∉ os → u.LeAt vt p) →
      ¬r.HitsAllI vt cat (ExtraIn u os) → ∀ {out : Relation}, r.AllowedI u I cat out →
      r.AllowedI vt Impl.lean cat out
  | .read _, _, _, _, h | .values _ _, _, _, _, h => h
  | .filter r c, hl, hn, _, ⟨i, hi, ho⟩ => by
    have ih := allowedI_target_of hos hI (r := r) (fun p hp => hl p (List.mem_append_left _ hp))
      (fun h => hn (.inl h)) hi
    refine ⟨i, ih, ho.trans (List.filter_congr fun row hrow => ?_)⟩
    rw [Expr.eval_eq_of_leanOff hI fun h => hn (.inr ⟨i, ih, row, hrow, h⟩)]
  | .project r es, hl, hn, _, ⟨i, hi, ho⟩ => by
    have ih := allowedI_target_of hos hI (r := r) (fun p hp => hl p (List.mem_append_left _ hp))
      (fun h => hn (.inl h)) hi
    refine ⟨i, ih, ho.trans (List.map_congr_left fun row hrow => ?_)⟩
    rw [List.map_congr_left fun e he =>
      Expr.eval_eq_of_leanOff hI fun h => hn (.inr ⟨i, ih, row, hrow, e, he, h⟩)]
  | .emit r _, hl, hn, _, ⟨i, hi, ho⟩ | .fetch r _ _, hl, hn, _, ⟨i, hi, ho⟩
  | .unnest r _, hl, hn, _, ⟨i, hi, ho⟩ =>
    ⟨i, allowedI_target_of hos hI (r := r) (fun p hp => hl p (by simp only [Rel.reads]; exact hp))
      hn hi, ho⟩
  | .distinct r, hl, hn, _, ⟨i, hi, ho⟩ =>
    ⟨i, allowedI_target_of hos hI (r := r) (fun p hp => hl p (List.mem_append_left _ hp)) hn hi,
      ho⟩
  | .orderBy r _, hl, hn, _, ⟨i, hi, hp, hs⟩ =>
    ⟨i, allowedI_target_of hos hI (r := r) (fun p hp => hl p (List.mem_append_left _ hp)) hn hi,
      hp, SortedP.monoOn (fun p hp => hl p (List.mem_append_right _ hp)
        (sortReads_not_scoped hos.1 p hp)) hs⟩
  | .cross a b, hl, hn, _, ⟨x, y, hx, hy, ho⟩ | .unionAll a b, hl, hn, _, ⟨x, y, hx, hy, ho⟩ =>
    ⟨x, y, allowedI_target_of hos hI (r := a) (fun p hp => hl p (List.mem_append_left _ hp))
        (fun h => hn (.inl h)) hx,
      allowedI_target_of hos hI (r := b) (fun p hp => hl p (List.mem_append_right _ hp))
        (fun h => hn (.inr h)) hy, ho⟩
  | .join a b .inner on, hl, hn, _, ⟨x, y, hx, hy, ho⟩ => by
    have iha := allowedI_target_of hos hI (r := a) (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun h => hn (.inl h)) hx
    have ihb := allowedI_target_of hos hI (r := b) (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun h => hn (.inr (.inl h))) hy
    refine ⟨x, y, iha, ihb, ho.trans (.of_eq (List.filter_congr fun row hrow => ?_))⟩
    obtain ⟨xr, hxr, yr, hyr, rfl⟩ := mem_crossRows.mp hrow
    rw [Expr.eval_eq_of_leanOff hI fun h => hn (.inr (.inr ⟨x, y, iha, ihb, xr, hxr, yr, hyr, h⟩))]
  | .join a b .left on, hl, hn, _, ⟨x, y, hx, hy, ho⟩ => by
    have iha := allowedI_target_of hos hI (r := a) (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun h => hn (.inl h)) hx
    have ihb := allowedI_target_of hos hI (r := b) (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun h => hn (.inr (.inl h))) hy
    refine ⟨x, y, iha, ihb, ho.trans (.of_eq (flatMap_congr fun xr hxr => ?_))⟩
    unfold leftJoinRow
    have hf : ((y.map (xr ++ ·)).filter fun row => (on.eval row I).isTrue) =
        (y.map (xr ++ ·)).filter fun row => (on.eval row).isTrue :=
      List.filter_congr fun row hrow => by
        obtain ⟨yr, hyr, rfl⟩ := List.mem_map.mp hrow
        rw [Expr.eval_eq_of_leanOff hI fun h => hn (.inr (.inr ⟨x, y, iha, ihb, xr, hxr, yr, hyr, h⟩))]
    simp only [hf]
  | .semi a b _ on, hl, hn, _, ⟨x, y, hx, hy, ho⟩ => by
    have iha := allowedI_target_of hos hI (r := a) (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun h => hn (.inl h)) hx
    have ihb := allowedI_target_of hos hI (r := b) (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun h => hn (.inr (.inl h))) hy
    refine ⟨x, y, iha, ihb, ho.trans (.of_eq (List.filter_congr fun xr hxr => ?_))⟩
    unfold hasMatch
    rw [any_congr_mem fun yr hyr => by
      rw [Expr.eval_eq_of_leanOff hI fun h => hn (.inr (.inr ⟨x, y, iha, ihb, xr, hxr, yr, hyr, h⟩))]]
  | .window r part sort fns, hl, hn, _, ⟨i, hi, s, hs, hsort, o, hp, hw⟩ => by
    have ih := allowedI_target_of hos hI (r := r) (fun p hp => hl p (List.mem_append_left _ hp))
      (fun h => hn (.inl h)) hi
    have hsort := NullsSortedP.monoOn (fun p hp => hl p (List.mem_append_right _
      (List.mem_append_left _ (List.mem_append_right _ hp))) (sortReads_not_scoped hos.1 p hp)) hsort
    exact ⟨i, ih, s, hs, hsort, o, hp, windowRowsP_target_of hos (fun p hp => hl p
      (List.mem_append_right _ (List.mem_append_left _ (List.mem_append_left _ hp))))
      (fun m ms fr hm b x a he t ht h => hn (.inr ⟨i, ih, m, ms, fr, hm, _,
        ⟨s, hs, hsort, b, x, a, by simpa using he, rfl⟩, t, ht, h⟩)) hw⟩
  | .aggregate r gs ms, hl, hn, _, ⟨i, hi, o, hp, hag⟩ => by
    have ih := allowedI_target_of hos hI (r := r) (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun h => hn (.inl h)) hi
    exact ⟨i, ih, o, hp, aggAllowedP_target_of hos hI (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun row hrow e he h => hn (.inr ⟨i, ih, .inl ⟨row, hrow, e, he, h⟩⟩))
      (fun m hm t ht h => hn (.inr ⟨i, ih, .inr ⟨m, hm, t, ht, h⟩⟩)) hag⟩

/-- **The engine's table allows only results `vt` allows**, where every option the
plan reads is transferred to `vt` or left unreached toward it (`Unreached`). -/
theorem Rel.allowedI_target_of_unreached {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {cat : Catalog} {r : Rel}
    (hl : ∀ p ∈ r.reads, p.2.1 ∉ os → u.LeAt vt p)
    (hn : ¬r.HitsAllI vt cat (ExtraIn u os)) {out : Relation} (h : r.AllowedP u cat out) :
    r.AllowedI vt Impl.lean cat out := by
  obtain ⟨I, ⟨hun, hbin⟩, ho⟩ := h
  classical
  let J := Impl.restrict r.ctors I
  have hag : Impl.AgreeOn r.ctors I J :=
    ⟨fun f hf v => by simp [J, Impl.restrict, hf], fun f hf v w => by simp [J, Impl.restrict, hf]⟩
  have hx : ∀ c ∈ r.ctors, ∀ args, CallExtra u c args →
      ExtraIn u os c args (some minSumDigits) :=
    fun c hc args ⟨o, ⟨row, hr, os', hos', ho, hi, ⟨b, hb, hnb⟩⟩, hs⟩ => by
      by_cases hoo : o ∈ os
      · exact ⟨o, hoo, ⟨row, hr, os', hos', ho, hi, b, hb, hnb⟩, hs⟩
      · have hp : (row.group, o, c.asks o) ∈ r.reads := Rel.ctorReads_sub hc _ (by
          simp only [ctorReads, hr, hos', Option.getD_some, List.mem_map, List.mem_filter]
          exact ⟨o, ⟨ho, optionApplies_of_scope hs⟩, rfl⟩)
        exact absurd (hos.2.2 _ _ _ hr hos' o ho hi _ (ProfileTable.LeAt.mem (hl _ hp hoo)
          (not_mem_aggInterpreted hi) hb)) hnb
  have hJ : J.LeanOff (ExtraIn u os) := ⟨fun f v => ?_, fun f v w => ?_⟩
  · exact Rel.allowedI_target_of hos hJ hl hn ((Rel.allowedI_congr hag out).mp ho)
  · by_cases hf : Functions.Ctor.un f ∈ r.ctors
    · simp only [J, Impl.restrict, hf, ite_true]; exact (hun f v).imp_right (hx _ hf _)
    · left; simp [J, Impl.restrict, hf]
  · by_cases hf : Functions.Ctor.bin f ∈ r.ctors
    · simp only [J, Impl.restrict, hf, ite_true]; exact (hbin f v w).imp_right (hx _ hf _)
    · left; simp [J, Impl.restrict, hf]

/-- **The engine's table allows only reference results** (ruling 309, S1), where
every option the plan reads is transferred or in `os`, an option of `os` is no
choice `AllowedP` interprets, and no call is in the scope of an option of `os` on
any reference result of the plan's inputs. -/
theorem Rel.allowed_of_unreached {u : ProfileTable} {os : List String} (hos : ScopedOnly os)
    {cat : Catalog} {r : Rel}
    (hl : ∀ p ∈ r.reads, p.2.1 ∉ os → u.LeAt Profile.reference.table p)
    (hn : ¬r.HitsAll cat (ExtraIn u os)) {out : Relation} (h : r.AllowedP u cat out) :
    r.Allowed cat out :=
  (Rel.allowedI_reference cat r out).mp <| Rel.allowedI_target_of_unreached (Unreached.reference hos)
    hl (mt (Rel.hitsAllI_reference r).mp hn) h

end Substrait
