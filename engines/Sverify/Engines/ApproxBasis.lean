import Sverify.Engines.ProfileReport
import Sverify.Analysis.ApproxGuards

/-!
# The unreached options, toward any table that is the reference's there (#2539 C2b)

`Rel.allowed_of_unreached` (ruling 309) moves a result of the engine's table `u` to
one the reference allows, where every option `u` moves off it is unreached. Here the
target is any table `v` that allows the reference's behaviours at the unreached
options (`Unreached v os`), such as `ProfileTable.approx u`, which keeps the engine's
own choices at the approximate options. The unreached scopes are read on the results
`v` allows (`Rel.HitsAllI v`), where the analysis over approximate results applies.
-/

namespace Substrait

open Functions (Ctor)

variable [Boxes.Ambient]

/-- `v` allows the reference's behaviours at each option of `os`. -/
def ProfileTable.RefAt (v : ProfileTable) (os : List String) : Prop :=
  ∀ o ∈ os, ∀ g ps, v.allows g o ps = Profile.reference.table.allows g o ps

/-- `v` allows a function no behaviour beyond the reference's at an option its group
has, other than the ones `AggFn.AllowedP` interprets: what `v` allows a call or an
aggregate there is the reference's, so neither is an extra (`CallExtra`, `AggExtra`). -/
def ProfileTable.ExtraFree (v : ProfileTable) : Prop :=
  ∀ (c : Ctor) (r : Functions.FnRow) (gos : List String), Functions.rowOf c = some r →
    Functions.groups.lookup r.group = some gos → ∀ o ∈ gos, o ∉ aggInterpreted →
      ∀ b ∈ v.allows r.group o [], b ∈ Profile.reference.table.allows r.group o []

/-- The options `os` may be left unreached toward `v`: no choice `AllowedP`
interprets (`ScopedOnly`), `v` the reference's there, and `v` adds no function a
behaviour (`ProfileTable.ExtraFree`). -/
def Unreached (v : ProfileTable) (os : List String) : Prop :=
  ScopedOnly os ∧ v.RefAt os ∧ v.ExtraFree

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
    {q : Option Nat} {vs : List Value} (hn : ¬InScope os (.agg f) vs q) {v : Value} :
    f.AllowedP u q vs v → f.AllowedP vt q vs v := by
  have hw : f.AllowedP (u.refAt os) q vs v → f.AllowedP vt q vs v :=
    AggFn.AllowedP.monoOn fun p hp => ProfileTable.leAt_refAt_target hos.2.1 (hle p hp)
  rintro (hc | ⟨row, hr, os', hos', o, ho, hi, ⟨b, hb, hnb⟩, hs⟩)
  · exact hw (.inl ((AggFn.allowedChoice_refAt (fun o h => (hos.1 o h).1) f vs v).mpr hc))
  · by_cases hoo : o ∈ os
    · exact absurd ⟨row, hr, os', hos', o, ho, hoo, hs⟩ hn
    · have hp : (row.group, o, ([] : List Behaviour)) ∈ f.reads := by
        simp only [AggFn.reads, ctorReads, hr, hos', Option.getD_some, List.mem_append,
          List.mem_map, List.mem_filter]
        exact .inl ⟨o, ⟨ho, optionApplies_of_scope hs⟩, rfl⟩
      exact absurd (hos.2.2 _ _ _ hr hos' o ho hi _ (ProfileTable.LeAt.mem (hle _ hp hoo) hi hb)) hnb

/-- A table within `vt` at a measure's reads off `os` gives it no `MeasureExtra`:
`agg_nulls` is never in `os`, and `vt` adds no aggregate a behaviour. -/
theorem MeasureExtra.false_of_target {u vt : ProfileTable} {os : List String}
    (hos : Unreached vt os) {m : Measure} (hle : ∀ p ∈ m.reads, p.2.1 ∉ os → u.LeAt vt p)
    {rows : Relation} {I : Impl} : ¬MeasureExtra u m rows I := by
  rintro ⟨r, hr, gos, hgos, ho, ⟨b, hb, hn⟩, -⟩
  have hm : (r.group, "agg_nulls", ([] : List String)) ∈ m.reads :=
    List.mem_append_right _ (List.mem_append_left _
      (List.mem_append_left _ (MeasureExtra.mem_ctorReads hr hgos ho)))
  have hi : "agg_nulls" ∉ aggInterpreted := by simp [aggInterpreted]
  exact hn (hos.2.2 _ _ _ hr hgos _ ho hi _
    ((hle _ hm fun h => (hos.1 _ h).2.2.2.2 rfl).mem hi hb))

/-- A measure with Lean's functions whose inputs are in no unreached scope. -/
theorem Measure.allowedP_lean_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {m : Measure} (hle : ∀ p ∈ m.reads, p.2.1 ∉ os → u.LeAt vt p)
    {rows : Relation}
    (hgrp : ∀ s : Relation, s.Perm rows → ¬InScope os (.agg m.fn) (m.inputs s) m.sumDigits)
    {v : Value} (h : m.AllowedP u Impl.lean rows v) :
    m.AllowedP vt Impl.lean rows v := by
  obtain ⟨s, hs, hsort, ha⟩ := h
  refine ⟨s, hs, fun hso => NullsSortedP.monoOn (fun p hp => hle p ?_ ?_) (hsort hso), ?_⟩
  · exact List.mem_append_right _ (List.mem_append_right _
      (by simp only [Measure.sortReads, hso, ↓reduceIte]; exact hp))
  · exact sortReads_not_scoped hos.1 p hp
  · exact .inl (AggFn.allowedP_target_of hos
      (fun p hp => hle p (List.mem_append_right _ (List.mem_append_left _ hp)))
      (hgrp s hs) (ha.resolve_right (MeasureExtra.false_of_target hos hle)))

theorem Measure.allowedP_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {I : Impl} (hI : I.LeanOff (InScope os)) {m : Measure}
    (hle : ∀ p ∈ m.reads, p.2.1 ∉ os → u.LeAt vt p) {rows : Relation}
    (hrow : ∀ row ∈ rows, ∀ e ∈ m.exprs, ¬e.Hits (InScope os) row)
    (hgrp : ∀ s : Relation, s.Perm rows → ¬InScope os (.agg m.fn) (m.inputs s) m.sumDigits)
    {v : Value} (h : m.AllowedP u I rows v) : m.AllowedP vt Impl.lean rows v := by
  obtain ⟨s, hs, hsort, ha⟩ := h
  have ha := ha.resolve_right (MeasureExtra.false_of_target hos hle)
  rw [Measure.inputs_eq_of_noHits hI fun row hr e he => hrow row (hs.mem_iff.mp hr) e he] at ha
  exact Measure.allowedP_lean_target_of hos hle hgrp ⟨s, hs, hsort, .inl ha⟩

theorem WinFn.allowedP_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {f : WinFn} (hle : ∀ p ∈ f.reads, p.2.1 ∉ os → u.LeAt vt p)
    {pb pa : List Row} {x : Row}
    (hgrp : ∀ m ∈ WinFn.aggs [f], ∀ s : Relation, (∀ y ∈ s, y ∈ pb ++ x :: pa) →
      ¬InScope os (.agg m.fn) (m.inputs s) m.sumDigits)
    {v : Value} (h : f.AllowedP u pb x pa v) : f.AllowedP vt pb x pa v := by
  cases f with
  | agg m sort fr =>
    simp only [WinFn.AllowedP] at h ⊢
    split at h
    · rename_i ho
      simp only [ho, ite_true]
      rcases h with h | ⟨hf, hb⟩
      · refine .inl (Measure.allowedP_lean_target_of hos (fun p hp => hle p (List.mem_append_left _ hp))
          (fun s hs => hgrp m (by simp [WinFn.aggs]) s fun y hy =>
            Frame.mem_rows (hs.mem_iff.mp hy)) h)
      · have hp : ("win.agg", "window_sum_algo", ([] : List String)) ∈ (WinFn.agg m sort fr).reads := by
          simp only [WinFn.reads, List.mem_append]
          exact .inr (by simp only [hf, ↓reduceIte]; exact List.mem_singleton_self _)
        exact .inr ⟨hf, ProfileTable.LeAt.mem (hle _ hp fun h => (hos.1 _ h).2.2.2.1 rfl)
          (by simp [aggInterpreted]) hb⟩
    · rename_i ho
      simp only [ho]
      exact h
  | _ => simp only [WinFn.AllowedP] at h ⊢; exact h

theorem windowRowsP_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {part : List Nat} {fns : List WinFn}
    (hle : ∀ p ∈ fns.flatMap WinFn.reads, p.2.1 ∉ os → u.LeAt vt p) :
    ∀ {before after : List Row} {out : Relation},
      (∀ m ∈ WinFn.aggs fns, ∀ s : Relation, (∀ y ∈ s, y ∈ before ++ after) →
        ¬InScope os (.agg m.fn) (m.inputs s) m.sumDigits) →
      windowRowsP u part fns before after out →
      windowRowsP vt part fns before after out
  | _, [], _, _, h => h
  | before, x :: after, _, hg, ⟨vs, rest, he, hv, hr⟩ => by
    refine ⟨vs, rest, he, Forall2.imp_mem (fun f hf v hfv => ?_) hv,
      windowRowsP_target_of hos hle (before := before ++ [x]) (fun m hm s hs => hg m hm s fun y hy => by
        rcases List.mem_append.mp (hs y hy) with h | h
        · rcases List.mem_append.mp h with h | h
          · exact List.mem_append_left _ h
          · rw [List.mem_singleton.mp h]; exact List.mem_append_right _ (List.mem_cons_self ..)
        · exact List.mem_append_right _ (List.mem_cons_of_mem _ h)) hr⟩
    refine WinFn.allowedP_target_of hos (fun p hp => hle p (List.mem_flatMap.mpr ⟨f, hf, hp⟩))
      (fun m hm s hs => hg m ?_ s fun y hy => ?_) hfv
    · simp only [WinFn.aggs, List.mem_filterMap] at hm ⊢
      obtain ⟨g, hg', hgm⟩ := hm
      rw [List.mem_singleton.mp hg'] at hgm
      exact ⟨f, hf, hgm⟩
    · simp only [List.mem_append, List.mem_cons, List.mem_filter] at hs ⊢
      rcases hs y hy with ⟨h, -⟩ | rfl | ⟨h, -⟩
      · exact .inl h
      · exact .inr (.inl rfl)
      · exact .inr (.inr h)

theorem aggAllowedP_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {I : Impl} (hI : I.LeanOff (InScope os)) {gs : List Expr} {ms : List Measure}
    (hle : ∀ p ∈ ms.flatMap Measure.reads, p.2.1 ∉ os → u.LeAt vt p)
    {rows out : Relation}
    (hrows : ∀ row ∈ rows, ∀ e ∈ gs ++ ms.flatMap Measure.exprs, ¬e.Hits (InScope os) row)
    (hgrp : ∀ m ∈ ms, ∀ s : Relation, (∃ grp ∈ aggGroups gs rows, s.Perm grp) →
      ¬InScope os (.agg m.fn) (m.inputs s) m.sumDigits)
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

/-- **Where `r`'s calls are in an unreached scope**: on the rows of a result the
reference allows for an input, an expression of `r` calls a function in it
(`Expr.Hits`), or an aggregate or a window aggregate reads values in it. -/
def Rel.HitsAllI (vt : ProfileTable) (cat : Catalog) (os : List String) : Rel → Prop
  | .read _ | .values _ _ => False
  | .filter r c => r.HitsAllI vt cat os ∨ ∃ i, r.AllowedI vt Impl.lean cat i ∧ ∃ row ∈ i, c.Hits (InScope os) row
  | .project r es => r.HitsAllI vt cat os ∨ ∃ i, r.AllowedI vt Impl.lean cat i ∧ ∃ row ∈ i, ∃ e ∈ es, e.Hits (InScope os) row
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => r.HitsAllI vt cat os
  | .cross a b | .unionAll a b => a.HitsAllI vt cat os ∨ b.HitsAllI vt cat os
  | .join a b _ on | .semi a b _ on => a.HitsAllI vt cat os ∨ b.HitsAllI vt cat os ∨
      ∃ x y, a.AllowedI vt Impl.lean cat x ∧ b.AllowedI vt Impl.lean cat y ∧ ∃ xr ∈ x, ∃ yr ∈ y, on.Hits (InScope os) (xr ++ yr)
  | .window r _ _ fns => r.HitsAllI vt cat os ∨ ∃ i, r.AllowedI vt Impl.lean cat i ∧ ∃ m ∈ WinFn.aggs fns,
      ∃ s : Relation, (∀ y ∈ s, y ∈ i) ∧ InScope os (.agg m.fn) (m.inputs s) m.sumDigits
  | .aggregate r gs ms => r.HitsAllI vt cat os ∨ ∃ i, r.AllowedI vt Impl.lean cat i ∧
      ((∃ row ∈ i, ∃ e ∈ gs ++ ms.flatMap Measure.exprs, e.Hits (InScope os) row) ∨
        ∃ m ∈ ms, ∃ s : Relation, (∃ grp ∈ aggGroups gs i, s.Perm grp) ∧ InScope os (.agg m.fn) (m.inputs s) m.sumDigits)

/-- **S1** (ruling 309): under the engine's table `u` and functions `I` Lean's
outside the unreached scopes, a result is one the reference allows, where every
option `r` reads is transferred or in `os`, and no call of `r` is in the scope of
an option of `os` on any reference result of its inputs. -/
theorem Rel.allowedI_target_of {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {I : Impl} (hI : I.LeanOff (InScope os)) {cat : Catalog} :
    ∀ {r : Rel}, (∀ p ∈ r.reads, p.2.1 ∉ os → u.LeAt vt p) →
      ¬r.HitsAllI vt cat os → ∀ {out : Relation}, r.AllowedI u I cat out →
      r.AllowedI vt Impl.lean cat out
  | .read _, _, _, _, h | .values _ _, _, _, _, h => h
  | .filter r c, hl, hn, _, ⟨i, hi, ho⟩ => by
    have ih := allowedI_target_of hos hI (r := r) (fun p hp => hl p (List.mem_append_left _ hp))
      (fun h => hn (.inl h)) hi
    have ha := ih
    refine ⟨i, ih, ho.trans (List.filter_congr fun row hrow => ?_)⟩
    rw [Expr.eval_eq_of_leanOff hI fun h => hn (.inr ⟨i, ha, row, hrow, h⟩)]
  | .project r es, hl, hn, _, ⟨i, hi, ho⟩ => by
    have ih := allowedI_target_of hos hI (r := r) (fun p hp => hl p (List.mem_append_left _ hp))
      (fun h => hn (.inl h)) hi
    have ha := ih
    refine ⟨i, ih, ho.trans (List.map_congr_left fun row hrow => ?_)⟩
    rw [List.map_congr_left fun e he =>
      Expr.eval_eq_of_leanOff hI fun h => hn (.inr ⟨i, ha, row, hrow, e, he, h⟩)]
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
    have hxa := iha
    have hyb := ihb
    refine ⟨x, y, iha, ihb, ho.trans (.of_eq (List.filter_congr fun row hrow => ?_))⟩
    obtain ⟨xr, hxr, yr, hyr, rfl⟩ := mem_crossRows.mp hrow
    rw [Expr.eval_eq_of_leanOff hI fun h => hn (.inr (.inr ⟨x, y, hxa, hyb, xr, hxr, yr, hyr, h⟩))]
  | .join a b .left on, hl, hn, _, ⟨x, y, hx, hy, ho⟩ => by
    have iha := allowedI_target_of hos hI (r := a) (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun h => hn (.inl h)) hx
    have ihb := allowedI_target_of hos hI (r := b) (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun h => hn (.inr (.inl h))) hy
    have hxa := iha
    have hyb := ihb
    refine ⟨x, y, iha, ihb, ho.trans (.of_eq (flatMap_congr fun xr hxr => ?_))⟩
    unfold leftJoinRow
    have hf : ((y.map (xr ++ ·)).filter fun row => (on.eval row I).isTrue) =
        (y.map (xr ++ ·)).filter fun row => (on.eval row).isTrue :=
      List.filter_congr fun row hrow => by
        obtain ⟨yr, hyr, rfl⟩ := List.mem_map.mp hrow
        rw [Expr.eval_eq_of_leanOff hI fun h => hn (.inr (.inr ⟨x, y, hxa, hyb, xr, hxr, yr, hyr, h⟩))]
    simp only [hf]
  | .semi a b _ on, hl, hn, _, ⟨x, y, hx, hy, ho⟩ => by
    have iha := allowedI_target_of hos hI (r := a) (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun h => hn (.inl h)) hx
    have ihb := allowedI_target_of hos hI (r := b) (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun h => hn (.inr (.inl h))) hy
    have hxa := iha
    have hyb := ihb
    refine ⟨x, y, iha, ihb, ho.trans (.of_eq (List.filter_congr fun xr hxr => ?_))⟩
    unfold hasMatch
    rw [any_congr_mem fun yr hyr => by
      rw [Expr.eval_eq_of_leanOff hI fun h => hn (.inr (.inr ⟨x, y, hxa, hyb, xr, hxr, yr, hyr, h⟩))]]
  | .window r part sort fns, hl, hn, _, ⟨i, hi, s, hs, hsort, o, hp, hw⟩ => by
    have ih := allowedI_target_of hos hI (r := r) (fun p hp => hl p (List.mem_append_left _ hp))
      (fun h => hn (.inl h)) hi
    have ha := ih
    refine ⟨i, ih, s, hs, NullsSortedP.monoOn (fun p hp => hl p (List.mem_append_right _
        (List.mem_append_left _ (List.mem_append_right _ hp))) (sortReads_not_scoped hos.1 p hp)) hsort,
      o, hp, windowRowsP_target_of hos (fun p hp => hl p (List.mem_append_right _
        (List.mem_append_left _ (List.mem_append_left _ hp)))) (fun m hm t ht h => hn (.inr
          ⟨i, ha, m, hm, t, fun y hy => hs.mem_iff.mp (by simpa using ht y hy), h⟩)) hw⟩
  | .aggregate r gs ms, hl, hn, _, ⟨i, hi, o, hp, hag⟩ => by
    have ih := allowedI_target_of hos hI (r := r) (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun h => hn (.inl h)) hi
    have ha := ih
    exact ⟨i, ih, o, hp, aggAllowedP_target_of hos hI (fun p hp => hl p (by simp [Rel.reads, hp]))
      (fun row hrow e he h => hn (.inr ⟨i, ha, .inl ⟨row, hrow, e, he, h⟩⟩))
      (fun m hm t ht h => hn (.inr ⟨i, ha, .inr ⟨m, hm, t, ht, h⟩⟩)) hag⟩

/-- **The engine's table allows only reference results** (ruling 309, S1), where
every option the plan reads is transferred or in `os`, an option of `os` is no
choice `AllowedP` interprets, and no call is in the scope of an option of `os` on
any reference result of the plan's inputs. -/
theorem Rel.allowedI_target_of_unreached {u vt : ProfileTable} {os : List String} (hos : Unreached vt os)
    {cat : Catalog} {r : Rel}
    (hl : ∀ p ∈ r.reads, p.2.1 ∉ os → u.LeAt vt p)
    (hn : ¬r.HitsAllI vt cat os) {out : Relation} (h : r.AllowedP u cat out) :
    r.AllowedI vt Impl.lean cat out := by
  obtain ⟨I, ⟨hun, hbin⟩, ho⟩ := h
  classical
  let J := Impl.restrict r.ctors I
  have hag : Impl.AgreeOn r.ctors I J :=
    ⟨fun f hf v => by simp [J, Impl.restrict, hf], fun f hf v w => by simp [J, Impl.restrict, hf]⟩
  have hx : ∀ c ∈ r.ctors, ∀ args, CallExtra u c args → InScope os c args :=
    fun c hc args ⟨row, hr, os', hos', o, ho, hi, ⟨b, hb, hnb⟩, hs⟩ => by
      by_cases hoo : o ∈ os
      · exact ⟨row, hr, os', hos', o, ho, hoo, hs⟩
      · have hp : (row.group, o, ([] : List Behaviour)) ∈ r.reads := Rel.ctorReads_sub hc _ (by
          simp only [ctorReads, hr, hos', Option.getD_some, List.mem_map, List.mem_filter]
          exact ⟨o, ⟨ho, optionApplies_of_scope hs⟩, rfl⟩)
        exact absurd (hos.2.2 _ _ _ hr hos' o ho hi _ (ProfileTable.LeAt.mem (hl _ hp hoo) hi hb)) hnb
  have hJ : J.LeanOff (InScope os) := ⟨fun f v => ?_, fun f v w => ?_⟩
  · exact Rel.allowedI_target_of hos hJ hl hn ((Rel.allowedI_congr hag out).mp ho)
  · by_cases hf : Functions.Ctor.un f ∈ r.ctors
    · simp only [J, Impl.restrict, hf, ite_true]; exact (hun f v).imp_right (hx _ hf _)
    · left; simp [J, Impl.restrict, hf]
  · by_cases hf : Functions.Ctor.bin f ∈ r.ctors
    · simp only [J, Impl.restrict, hf, ite_true]; exact (hbin f v w).imp_right (hx _ hf _)
    · left; simp [J, Impl.restrict, hf]

end Substrait
