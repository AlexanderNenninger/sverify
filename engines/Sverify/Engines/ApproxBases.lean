import Sverify.Engines.ApproxBasis
import Sverify.Engines.ProfileReportCases
import Sverify.Engines.ApproxTable

/-!
# The bases of an unreached option, over an approximate table's results (#2539 C2b)

`Rel.allowed_of_basis` (ruling 309) shows an option unreached on every reference result
by one of three bases: the issue analysis reports no issue in its scope, the plan holds
no double, or no group is empty. Here the same bases are read on the results an
approximate table `vt` allows (`Rel.HitsAllI vt`), where an approximate `SUM` may make a
value the reference would not: the issue analysis is the one over those results
(`Rel.mayIssuesA_sound`).
-/

namespace Substrait

open Functions (Ctor)

variable [Boxes.Ambient]

/-! ## The issue basis -/

/-- **A call or aggregate in an issue option's scope is an issue** on the results `vt`
allows (`Rel.HasIssueAllI`), for a plan whose loose rows hold every row it runs on
(`Rel.looseSubI`). -/
theorem Rel.hasIssueAllI_of_hitsAllI {vt : ProfileTable} {cat : Catalog} {os : List String}
    (hos : ∀ o ∈ os, o ∈ issueOptions) :
    ∀ (u : Bool) {r : Rel}, r.looseSubI = true → r.issueAbsorbs os = true →
      r.HitsAllI vt cat os → ∃ p, r.HasIssueAllI vt cat u p
  | _, .read _, _, _, h | _, .values _ _, _, _, h => h.elim
  | _, .distinct _, hl, _, _ | _, .unnest _ _, hl, _, _ => by simp [Rel.looseSubI] at hl
  | _, .filter r c, hl, hab, h => by
    rcases h with h | ⟨i, hi, row, hrow, hh⟩
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos true (r := r) hl hab h
      exact ⟨p, .inl hp⟩
    · obtain ⟨i', hi', hsub⟩ := Rel.sub_looseI (r := r) hl hi
      obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      exact ⟨p, .inr (.inl ⟨i', hi', row, hsub row hrow, hp⟩)⟩
  | u, .project r es, hl, hab, h => by
    rcases h with h | ⟨i, hi, row, hrow, e, he, hh⟩
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos u (r := r) hl hab h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      cases u
      · exact ⟨p, .inr (.inl ⟨i, hi, row, hrow, e, he, hp⟩)⟩
      · obtain ⟨i', hi', hsub⟩ := Rel.sub_looseI (r := r) hl hi
        exact ⟨p, .inr (.inl ⟨i', hi', row, hsub row hrow, e, he, hp⟩)⟩
  | u, .emit r _, hl, hab, h | u, .fetch r _ _, hl, hab, h | u, .orderBy r _, hl, hab, h =>
    hasIssueAllI_of_hitsAllI hos u (r := r) hl hab h
  | u, .cross a b, hl, hab, h | u, .unionAll a b, hl, hab, h => by
    simp only [Rel.looseSubI, Rel.issueAbsorbs, Bool.and_eq_true] at hl hab
    rcases h with h | h
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos u (r := a) hl.1 hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos u (r := b) hl.2 hab.2 h
      exact ⟨p, .inr hp⟩
  | _, .join a b ty on, hl, hab, h => by
    simp only [Rel.issueAbsorbs, Bool.and_eq_true] at hab
    -- The right side's loose rows: all of them (inner), or the same set (left).
    have hb : b.looseSubI = true ∧ ∀ {y : Relation}, b.AllowedI vt Impl.lean cat y →
        ∃ y', b.loose.AllowedI vt Impl.lean cat y' ∧ ∀ row ∈ y, row ∈ y' := by
      cases ty
      · simp only [Rel.looseSubI, Bool.and_eq_true] at hl
        exact ⟨hl.2, fun hy => Rel.sub_looseI hl.2 hy⟩
      · simp only [Rel.looseSubI, Bool.and_eq_true] at hl
        exact ⟨hl.2, fun hy => by
          obtain ⟨y', hy', hiff⟩ := Rel.looseExact_memI hl.1.2 hy
          exact ⟨y', hy', fun row h => (hiff row).mpr h⟩⟩
    have ha : a.looseSubI = true := by cases ty <;> simp_all [Rel.looseSubI]
    rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos true (r := a) ha hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos true (r := b) hb.1 hab.2 h
      exact ⟨p, .inr (.inl hp)⟩
    · obtain ⟨x', hx', hxs⟩ := Rel.sub_looseI ha hx
      obtain ⟨y', hy', hys⟩ := hb.2 hy
      obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      exact ⟨p, .inr (.inr (.inl ⟨x', hx', y', hy', xr, hxs xr hxr, yr, hys yr hyr, hp⟩))⟩
  | _, .semi a b _ on, hl, hab, h => by
    simp only [Rel.looseSubI, Rel.issueAbsorbs, Bool.and_eq_true] at hl hab
    rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos true (r := a) hl.1 hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos true (r := b) hl.2 hab.2 h
      exact ⟨p, .inr (.inl hp)⟩
    · obtain ⟨x', hx', hxs⟩ := Rel.sub_looseI hl.1 hx
      obtain ⟨y', hy', hys⟩ := Rel.sub_looseI hl.2 hy
      obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      exact ⟨p, .inr (.inr (.inl ⟨x', hx', y', hy', xr, hxs xr hxr, yr, hys yr hyr, hp⟩))⟩
  | u, .window r _ _ fns, hl, hab, h => by
    simp only [Rel.issueAbsorbs, Bool.and_eq_true, List.all_eq_true] at hab
    rcases h with h | ⟨i, -, m, hm, s, -, ⟨rw, hr, gos, hg, o, ho, hoos, -⟩⟩
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos u (r := r) hl hab.1 h
      exact ⟨p, .inl hp⟩
    · have := hab.2 m hm o (by rw [AggFn.groupOptions_eq hr hg]; exact ho)
      simp at this
      exact absurd hoos this
  | u, .aggregate r gs ms, hl, hab, h => by
    simp only [Rel.issueAbsorbs, Bool.and_eq_true, List.all_eq_true] at hab
    rcases h with h | ⟨i, hi, ⟨row, hrow, e, he, hh⟩ | ⟨m, hm, s, ⟨grp, hgrp, hp⟩, hh⟩⟩
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos u (r := r) hl hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      cases u
      · exact ⟨p, .inr (.inl ⟨i, hi, row, hrow, e, he, hp⟩)⟩
      · obtain ⟨i', hi', hsub⟩ := Rel.sub_looseI (r := r) hl hi
        exact ⟨p, .inr (.inl ⟨i', hi', row, hsub row hrow, e, he, hp⟩)⟩
    · rcases Measure.issue_of_scope (hab.2 m hm) hp hh with ⟨hs, hok⟩ | hn
      · exact ⟨_, .inr (.inr (.inl ⟨i, hi, .inl ⟨m, hm, hs, rfl, grp, hgrp, hok⟩⟩))⟩
      · exact ⟨_, .inr (.inr (.inl ⟨i, hi, .inr (.inl ⟨m, hm, rfl, grp, hgrp, hn⟩)⟩))⟩

/-- **The issue basis over an approximate table**: where the issue analysis over the
results `vt` allows (`Rel.mayIssuesA … true`) reports no issue, no call of an absorbable
plan is in an issue option's scope on any of those results. -/
theorem Rel.not_hitsAllI_of_noIssues {vt : ProfileTable} (hap : vt.Approx) {cat : Catalog}
    (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys}
    (hT : T.SoundAllI vt cat) {os : List String} (hos : ∀ o ∈ os, o ∈ issueOptions) {r : Rel}
    (hwf : r.WF cat) (hsm : r.SmallAllI vt cat) (hl : r.looseSubI = true)
    (hab : r.issueAbsorbs os = true) (hm : r.mayIssuesA cat A F T true false = []) :
    ¬r.HitsAllI vt cat os := fun h => by
  obtain ⟨p, hp⟩ := Rel.hasIssueAllI_of_hitsAllI hos false hl hab h
  have := Rel.mayIssuesA_sound hap hcat hA hF hT hwf hsm p hp
  rw [hm] at this; exact absurd this (List.not_mem_nil)


/-! ## The no-double basis -/

/-- The results `vt` allows hold no double where the plan holds none and `vt` is near the
reference at its reads (`Rel.allowedI_noDouble`). -/
theorem Rel.noDoubles_of_allowedI {vt : ProfileTable} {cat : Catalog} {tk : String → List Kind}
    (hcat : cat.WF) (hk : cat.HasKinds tk) {r : Rel} (hd : r.mayDouble cat tk = false)
    (hn : ∀ p ∈ r.reads, NearRef vt p) {i : Relation} (h : r.AllowedI vt Impl.lean cat i) :
    NoDoubles i :=
  (Rel.allowedI_noDouble (Impl.lean_within vt) hcat hk hd hn h).2

/-- **The no-double basis over `vt`'s results**: a plan without doubles calls nothing in
a double option's scope, on any result `vt` allows its inputs, where `vt` with the
reference's choices at `floatOnlyOptions` is within the reference at its reads. -/
theorem Rel.not_hitsAllI_of_noDouble {vt : ProfileTable} {cat : Catalog} {tk : String → List Kind}
    (hcat : cat.WF) (hk : cat.HasKinds tk) {os : List String} (hos : ∀ o ∈ os, o ∈ doubleOptions) :
    ∀ {r : Rel}, r.mayDouble cat tk = false → (∀ p ∈ r.reads, NearRef vt p) →
      ¬r.HitsAllI vt cat os
  | .read _, _, _, h | .values _ _, _, _, h => h.elim
  | .filter r c, hd, hn, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    rcases h with h | ⟨i, hi, row, hrow, hh⟩
    · exact not_hitsAllI_of_noDouble hcat hk hos hd.1 (fun p hp => hn p (by simp [Rel.reads, hp])) h
    · exact Expr.not_hits_of_noDouble hos hd.2 (Rel.noDoubles_of_allowedI hcat hk hd.1 (fun p hp => hn p (by simp [Rel.reads, hp])) hi row hrow) hh
  | .project r es, hd, hn, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff, List.any_eq_false] at hd
    rcases h with h | ⟨i, hi, row, hrow, e, he, hh⟩
    · exact not_hitsAllI_of_noDouble hcat hk hos hd.1 (fun p hp => hn p (by simp [Rel.reads, hp])) h
    · exact Expr.not_hits_of_noDouble hos (by simpa using hd.2 e he)
        (Rel.noDoubles_of_allowedI hcat hk hd.1 (fun p hp => hn p (by simp [Rel.reads, hp])) hi row hrow) hh
  | .emit r _, hd, hn, h | .fetch r _ _, hd, hn, h | .orderBy r _, hd, hn, h | .distinct r, hd, hn, h
  | .unnest r _, hd, hn, h => not_hitsAllI_of_noDouble hcat hk hos (r := r) hd (fun p hp => hn p (by simp [Rel.reads, hp])) h
  | .cross a b, hd, hn, h | .unionAll a b, hd, hn, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    rcases h with h | h
    · exact not_hitsAllI_of_noDouble hcat hk hos hd.1 (fun p hp => hn p (by simp [Rel.reads, hp])) h
    · exact not_hitsAllI_of_noDouble hcat hk hos hd.2 (fun p hp => hn p (by simp [Rel.reads, hp])) h
  | .join a b _ on, hd, hn, h | .semi a b _ on, hd, hn, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
    · exact not_hitsAllI_of_noDouble hcat hk hos hd.1.1 (fun p hp => hn p (by simp [Rel.reads, hp])) h
    · exact not_hitsAllI_of_noDouble hcat hk hos hd.1.2 (fun p hp => hn p (by simp [Rel.reads, hp])) h
    · refine Expr.not_hits_of_noDouble hos hd.2 (fun v hv => ?_) hh
      rcases List.mem_append.mp hv with hv | hv
      · exact Rel.noDoubles_of_allowedI hcat hk hd.1.1 (fun p hp => hn p (by simp [Rel.reads, hp])) hx xr hxr v hv
      · exact Rel.noDoubles_of_allowedI hcat hk hd.1.2 (fun p hp => hn p (by simp [Rel.reads, hp])) hy yr hyr v hv
  | .window r _ _ fns, hd, hn, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff, List.any_eq_false] at hd
    rcases h with h | ⟨i, hi, m, hm, s, hs, hh⟩
    · exact not_hitsAllI_of_noDouble hcat hk hos hd.1 (fun p hp => hn p (by simp [Rel.reads, hp])) h
    · simp only [WinFn.aggs, List.mem_filterMap] at hm
      obtain ⟨f, hf, hfm⟩ := hm
      cases f <;> simp only [reduceCtorEq, Option.some.injEq] at hfm
      subst hfm
      exact Measure.not_inScope_of_noDouble hos (by simpa [WinFn.mayDouble] using hd.2 _ hf)
        (fun row hrow => Rel.noDoubles_of_allowedI hcat hk hd.1 (fun p hp => hn p (by simp [Rel.reads, hp])) hi row (hs row hrow)) hh
  | .aggregate r gs ms, hd, hn, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff, List.any_eq_false] at hd
    rcases h with h | ⟨i, hi, ⟨row, hrow, e, he, hh⟩ | ⟨m, hm, s, ⟨grp, hgrp, hp⟩, hh⟩⟩
    · exact not_hitsAllI_of_noDouble hcat hk hos hd.1.1 (fun p hp => hn p (by simp [Rel.reads, hp])) h
    · have hrow' := Rel.noDoubles_of_allowedI hcat hk hd.1.1 (fun p hp => hn p (by simp [Rel.reads, hp])) hi row hrow
      rcases List.mem_append.mp he with he | he
      · exact Expr.not_hits_of_noDouble hos (by simpa using hd.1.2 e he) hrow' hh
      · obtain ⟨m, hm, he⟩ := List.mem_flatMap.mp he
        have hmd := hd.2 m hm
        simp only [Measure.mayDouble, Bool.or_eq_false_iff, Bool.not_eq_true] at hmd
        simp only [Measure.exprs, List.mem_append, List.mem_cons, List.mem_map] at he
        rcases he with (rfl | he) | ⟨k, -, rfl⟩
        · exact Expr.not_hits_of_noDouble hos hmd.1.2 hrow' hh
        · cases hf : m.filter with
          | none => simp [hf] at he
          | some c =>
            simp only [hf, Option.toList_some, List.mem_singleton] at he
            subst he
            exact Expr.not_hits_of_noDouble hos (by simpa [hf] using hmd.2) hrow' hh
        · exact hh.elim
    · have hgs : ∀ row ∈ grp, row ∈ i := fun row h => mem_of_mem_aggGroups hgrp h
      exact Measure.not_inScope_of_noDouble hos (by simpa using hd.2 m hm)
        (fun row hrow => Rel.noDoubles_of_allowedI hcat hk hd.1.1 (fun p hp => hn p (by simp [Rel.reads, hp])) hi row (hgs row (hp.mem_iff.mp hrow))) hh

/-! ## The non-empty basis -/

/-- Does (c) absorb `empty_group_aggregates` at `r`'s aggregates (ruling 309): each
aggregate whose group has the option groups its rows, has no `FILTER`, and its
argument is proved NOT NULL on its input; no window aggregate has the option. -/
def Rel.nonEmptyAbsorbsA (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) : Rel → Bool
  | .read _ | .values _ _ => true
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ => r.nonEmptyAbsorbsA cat A F T
  | .window r _ _ fns => r.nonEmptyAbsorbsA cat A F T &&
      (WinFn.aggs fns).all fun m => !m.fn.groupOptions.contains "empty_group_aggregates"
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ =>
      a.nonEmptyAbsorbsA cat A F T && b.nonEmptyAbsorbsA cat A F T
  | .aggregate r gs ms => r.nonEmptyAbsorbsA cat A F T && ms.all fun m =>
      !m.fn.groupOptions.contains "empty_group_aggregates" ||
        (!gs.isEmpty && m.filter.isNone &&
          !(m.arg.absD (r.aeval cat A F T false true) (r.facts cat F T)).null)

/-- **No list, over an approximate table's results** (ruling 361): a plan without lists or
structs, none of whose measures has an any-value choice under `vt`, calls nothing in a list
option's scope on any result `vt` allows its inputs, with Lean's functions
(`Rel.noLists_of_allowedI`). -/
theorem Rel.not_hitsAllI_of_noList {vt : ProfileTable} (hap : vt.Approx) {cat : Catalog}
    {tk : String → List Kind} (hcat : cat.WF) (hk : cat.HasKinds tk) {os : List String}
    (hos : ∀ o ∈ os, o ∈ listOptions) :
    ∀ {r : Rel}, r.mayList cat tk = false → r.anyValueIn vt = false → ¬r.HitsAllI vt cat os
  | .read _, _, _, h | .values _ _, _, _, h => h.elim
  | .filter r c, hd, hav, h => by
    simp only [Rel.mayList, Bool.or_eq_false_iff] at hd
    rcases h with h | ⟨i, hi, row, hrow, hh⟩
    · exact not_hitsAllI_of_noList hap hcat hk hos hd.1 hav h
    · exact Expr.not_hits_of_noList hos hd.2
        (Rel.noLists_of_allowedI hap.noAggExtra hap.noMeasureExtra hcat hk hd.1 hav hi row hrow) hh
  | .project r es, hd, hav, h => by
    simp only [Rel.mayList, Bool.or_eq_false_iff, List.any_eq_false] at hd
    rcases h with h | ⟨i, hi, row, hrow, e, he, hh⟩
    · exact not_hitsAllI_of_noList hap hcat hk hos hd.1 hav h
    · exact Expr.not_hits_of_noList hos (by simpa using hd.2 e he)
        (Rel.noLists_of_allowedI hap.noAggExtra hap.noMeasureExtra hcat hk hd.1 hav hi row hrow) hh
  | .emit r _, hd, hav, h | .fetch r _ _, hd, hav, h | .orderBy r _, hd, hav, h
  | .distinct r, hd, hav, h | .unnest r _, hd, hav, h =>
    not_hitsAllI_of_noList hap hcat hk hos (r := r) hd hav h
  | .cross a b, hd, hav, h | .unionAll a b, hd, hav, h => by
    simp only [Rel.mayList, Rel.anyValueIn, Bool.or_eq_false_iff] at hd hav
    rcases h with h | h
    · exact not_hitsAllI_of_noList hap hcat hk hos hd.1 hav.1 h
    · exact not_hitsAllI_of_noList hap hcat hk hos hd.2 hav.2 h
  | .join a b _ on, hd, hav, h | .semi a b _ on, hd, hav, h => by
    simp only [Rel.mayList, Rel.anyValueIn, Bool.or_eq_false_iff] at hd hav
    rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
    · exact not_hitsAllI_of_noList hap hcat hk hos hd.1.1 hav.1 h
    · exact not_hitsAllI_of_noList hap hcat hk hos hd.1.2 hav.2 h
    · exact Expr.not_hits_of_noList hos hd.2 (NoLists.append_row
        (Rel.noLists_of_allowedI hap.noAggExtra hap.noMeasureExtra hcat hk hd.1.1 hav.1 hx xr hxr)
        (Rel.noLists_of_allowedI hap.noAggExtra hap.noMeasureExtra hcat hk hd.1.2 hav.2 hy yr hyr))
        hh
  | .window r _ _ fns, hd, hav, h => by
    simp only [Rel.mayList, Rel.anyValueIn, Bool.or_eq_false_iff, List.any_eq_false] at hd hav
    rcases h with h | ⟨i, hi, m, hm, s, hs, hh⟩
    · exact not_hitsAllI_of_noList hap hcat hk hos hd.1 hav.1 h
    · simp only [WinFn.aggs, List.mem_filterMap] at hm
      obtain ⟨f, hf, hfm⟩ := hm
      cases f <;> simp only [reduceCtorEq, Option.some.injEq] at hfm
      subst hfm
      have hmd := hd.2 _ hf
      simp only [WinFn.mayList, Measure.mayList, Bool.or_eq_false_iff, Bool.not_eq_true] at hmd
      exact InScope.false_of_noList hos (Measure.inputs_mayList hmd.1.2
        ((Rel.noLists_of_allowedI hap.noAggExtra hap.noMeasureExtra hcat hk hd.1 hav.1 hi).sub
          hs)) hh
  | .aggregate r gs ms, hd, hav, h => by
    simp only [Rel.mayList, Rel.anyValueIn, Bool.or_eq_false_iff, List.any_eq_false] at hd hav
    rcases h with h | ⟨i, hi, ⟨row, hrow, e, he, hh⟩ | ⟨m, hm, s, ⟨grp, hgrp, hp⟩, hh⟩⟩
    · exact not_hitsAllI_of_noList hap hcat hk hos hd.1.1 hav.1 h
    · have hrow' := Rel.noLists_of_allowedI hap.noAggExtra hap.noMeasureExtra hcat hk hd.1.1
        hav.1 hi row hrow
      rcases List.mem_append.mp he with he | he
      · exact Expr.not_hits_of_noList hos (by simpa using hd.1.2 e he) hrow' hh
      · obtain ⟨m, hm, he⟩ := List.mem_flatMap.mp he
        have hmd := hd.2 m hm
        simp only [Measure.mayList, Bool.or_eq_false_iff, Bool.not_eq_true] at hmd
        simp only [Measure.exprs, List.mem_append, List.mem_cons, List.mem_map] at he
        rcases he with (rfl | he) | ⟨k, -, rfl⟩
        · exact Expr.not_hits_of_noList hos hmd.1.2 hrow' hh
        · cases hf : m.filter with
          | none => simp [hf] at he
          | some c =>
            simp only [hf, Option.toList_some, List.mem_singleton] at he
            subst he
            exact Expr.not_hits_of_noList hos (by simpa [hf] using hmd.2) hrow' hh
        · exact hh.elim
    · have hmd := hd.2 m hm
      simp only [Measure.mayList, Bool.or_eq_false_iff, Bool.not_eq_true] at hmd
      exact InScope.false_of_noList hos (Measure.inputs_mayList hmd.1.2
        ((Rel.noLists_of_allowedI hap.noAggExtra hap.noMeasureExtra hcat hk hd.1.1 hav.1 hi).sub
          fun row hrow => mem_of_mem_aggGroups hgrp (hp.mem_iff.mp hrow))) hh

/-- **The non-empty basis over `vt`'s results**: where the analysis over those results
absorbs `empty_group_aggregates` (`Rel.nonEmptyAbsorbsA`), no aggregate of `r` is in its
scope on any result `vt` allows its inputs. -/
theorem Rel.not_hitsAllI_of_nonEmpty {vt : ProfileTable} (hap : vt.Approx) {cat : Catalog}
    (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys}
    (hT : T.SoundAllI vt cat) {os : List String} (hos : ∀ o ∈ os, o = "empty_group_aggregates") :
    ∀ {r : Rel}, r.WF cat → r.nonEmptyAbsorbsA cat A F T = true → ¬r.HitsAllI vt cat os
  | .read _, _, _, h | .values _ _, _, _, h => h.elim
  | .filter r _, hwf, hn, h => by
    rcases h with h | ⟨_, -, _, -, hh⟩
    · exact not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos hwf.1 hn h
    · exact Expr.not_hits_emptyGroup hos hh
  | .project r _, hwf, hn, h => by
    rcases h with h | ⟨_, -, _, -, _, -, hh⟩
    · exact not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos hwf.1 hn h
    · exact Expr.not_hits_emptyGroup hos hh
  | .emit r _, hwf, hn, h | .orderBy r _, hwf, hn, h =>
    not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos (r := r) hwf.1 hn h
  | .fetch r _ _, hwf, hn, h | .distinct r, hwf, hn, h =>
    not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos (r := r) hwf hn h
  | .unnest r _, hwf, hn, h => not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos (r := r) hwf.1 hn h
  | .cross a b, hwf, hn, h => by
    simp only [Rel.nonEmptyAbsorbsA, Bool.and_eq_true] at hn
    rcases h with h | h
    · exact not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos hwf.1 hn.1 h
    · exact not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos hwf.2 hn.2 h
  | .unionAll a b, hwf, hn, h => by
    simp only [Rel.nonEmptyAbsorbsA, Bool.and_eq_true] at hn
    rcases h with h | h
    · exact not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos hwf.1 hn.1 h
    · exact not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos hwf.2.1 hn.2 h
  | .join a b _ _, hwf, hn, h | .semi a b _ _, hwf, hn, h => by
    simp only [Rel.nonEmptyAbsorbsA, Bool.and_eq_true] at hn
    rcases h with h | h | ⟨_, _, -, -, _, -, _, -, hh⟩
    · exact not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos hwf.1 hn.1 h
    · exact not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos hwf.2.1 hn.2 h
    · exact Expr.not_hits_emptyGroup hos hh
  | .window r _ _ fns, hwf, hn, h => by
    simp only [Rel.nonEmptyAbsorbsA, Bool.and_eq_true, List.all_eq_true] at hn
    rcases h with h | ⟨_, -, m, hm, _, -, ⟨rw, hr, gos, hg, o, ho, hoos, -⟩⟩
    · exact not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos hwf.1 hn.1 h
    · have := hn.2 m hm
      rw [AggFn.groupOptions_eq hr hg] at this
      rw [hos o hoos] at ho
      simp at this
      exact this ho
  | .aggregate r gs ms, hwf, hn, h => by
    simp only [Rel.nonEmptyAbsorbsA, Bool.and_eq_true, List.all_eq_true] at hn
    rcases h with h | ⟨i, hi, ⟨_, -, _, -, hh⟩ | ⟨m, hm, s, ⟨grp, hgrp, hp⟩, hh⟩⟩
    · exact not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos hwf.1 hn.1 h
    · exact Expr.not_hits_emptyGroup hos hh
    · obtain ⟨rw, hr, gos, hg, o, ho, hoos, hs⟩ := hh
      rw [hos o hoos] at ho hs
      have hab := hn.2 m hm
      simp only [AggFn.groupOptions_eq hr hg, List.contains_iff_mem.mpr ho, Bool.not_true,
        Bool.false_or, Bool.and_eq_true, Bool.not_eq_true', Option.isNone_iff_eq_none,
        List.isEmpty_eq_false_iff] at hab
      obtain ⟨⟨hge, hf⟩, hnull⟩ := hab
      have hnn : ∀ row ∈ grp, m.arg.eval row ≠ .null := fun row hrow he => by
        have hy := mem_of_mem_aggGroups hgrp hrow
        have hmem := Expr.absD_sound
          (Rel.aeval_sound_approx hap hcat hA hF hT (sz := false) hwf.1 (by simp) hi row hy)
          (Rel.facts_sound_allI hap hcat hF hT hwf.1 hi row hy) (KsHold.nil row) m.arg
        rw [he] at hmem
        simp [AVal.Mem, AVal.MemR, hnull] at hmem
      have hne := Measure.inputs_ne_nil_of_notNull hf hnn (aggGroups_ne_nil (by simpa using hge) hgrp)
      have hne' : m.inputs s ≠ [] := fun h0 =>
        hne (List.Perm.eq_nil ((Measure.inputs_perm m hp).symm.trans (h0 ▸ .refl _)))
      simp [optionScope, List.isEmpty_iff, hne'] at hs


/-! ## A plan without doubles reads no `window_sum_algo` -/

omit [Boxes.Ambient] in
theorem ctorReads_ne_windowSumAlgo (c : Ctor) : ∀ p ∈ ctorReads c, p.2.1 ≠ "window_sum_algo" := by
  intro p hp
  unfold ctorReads at hp
  split at hp
  · rename_i r hr
    simp only [List.mem_map, List.mem_filter] at hp
    obtain ⟨o, ⟨ho, -⟩, rfl⟩ := hp
    cases hg : Functions.groups.lookup r.group with
    | none => simp [hg] at ho
    | some gos =>
      simp only [hg, Option.getD_some] at ho
      exact fun h => Functions.not_windowSumAlgo_of_rowOf hr hg (h ▸ ho)
  · simp at hp

omit [Boxes.Ambient] in
theorem Expr.reads_ne_windowSumAlgo (e : Expr) : ∀ p ∈ e.reads, p.2.1 ≠ "window_sum_algo" := by
  intro p hp
  obtain ⟨c, -, hc⟩ := List.mem_flatMap.mp hp
  exact ctorReads_ne_windowSumAlgo c p hc

omit [Boxes.Ambient] in
theorem sortReads_ne_windowSumAlgo (keys : List SortKey) :
    ∀ p ∈ sortReads keys, p.2.1 ≠ "window_sum_algo" := by
  intro p hp
  simp only [sortReads, List.mem_append, List.mem_map] at hp
  rcases hp with ⟨k, -, rfl⟩ | hp
  · simp
  · split at hp
    · rw [List.mem_singleton.mp hp]; decide
    · simp at hp

omit [Boxes.Ambient] in
theorem Measure.reads_ne_windowSumAlgo (m : Measure) :
    ∀ p ∈ m.reads, p.2.1 ≠ "window_sum_algo" := by
  intro p hp
  simp only [Measure.reads, List.mem_append] at hp
  rcases hp with (hp | hp) | hp | hp
  · exact Expr.reads_ne_windowSumAlgo _ p hp
  · cases hf : m.filter with
    | none => simp [hf] at hp
    | some c => simp only [hf, Option.map_some, Option.getD_some] at hp; exact Expr.reads_ne_windowSumAlgo c p hp
  · simp only [AggFn.reads, List.mem_append] at hp
    rcases hp with hp | hp
    · exact ctorReads_ne_windowSumAlgo _ p hp
    · split at hp <;> simp at hp <;> (subst hp; decide)
  · simp only [Measure.sortReads] at hp
    split at hp
    · exact sortReads_ne_windowSumAlgo _ p hp
    · simp at hp

omit [Boxes.Ambient] in
theorem WinFn.reads_ne_windowSumAlgo {f : WinFn} (hd : f.mayDouble = false) :
    ∀ p ∈ f.reads, p.2.1 ≠ "window_sum_algo" := by
  intro p hp
  cases f with
  | agg m sort fr =>
    simp only [WinFn.reads, List.mem_append] at hp
    rcases hp with hp | hp
    · exact Measure.reads_ne_windowSumAlgo m p hp
    · split at hp
      · next hf =>
        simp only [WinFn.mayDouble, Measure.mayDouble, Bool.or_eq_false_iff] at hd
        rcases hf with hf | hf <;> simp [hf, AggFn.mayDouble] at hd
      · simp at hp
  | _ => simp [WinFn.reads] at hp

omit [Boxes.Ambient] in
/-- **A plan without doubles reads no `window_sum_algo`**: only a window's double `SUM`
or `AVG` reads it. -/
theorem Rel.reads_ne_windowSumAlgo {cat : Catalog} {tk : String → List Kind} :
    ∀ {r : Rel}, r.mayDouble cat tk = false → ∀ p ∈ r.reads, p.2.1 ≠ "window_sum_algo"
  | .read _, _, _, hp | .values _ _, _, _, hp => by simp [Rel.reads] at hp
  | .filter r c, hd, p, hp => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    simp only [Rel.reads, List.mem_append] at hp
    rcases hp with hp | hp
    · exact reads_ne_windowSumAlgo hd.1 p hp
    · exact Expr.reads_ne_windowSumAlgo c p hp
  | .project r es, hd, p, hp => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    simp only [Rel.reads, List.mem_append, List.mem_flatMap] at hp
    rcases hp with hp | ⟨e, -, hp⟩
    · exact reads_ne_windowSumAlgo hd.1 p hp
    · exact Expr.reads_ne_windowSumAlgo e p hp
  | .emit r _, hd, p, hp | .fetch r _ _, hd, p, hp | .unnest r _, hd, p, hp =>
    reads_ne_windowSumAlgo (r := r) hd p (by simpa [Rel.reads] using hp)
  | .distinct r, hd, p, hp => by
    simp only [Rel.reads, List.mem_append] at hp
    rcases hp with hp | hp
    · exact reads_ne_windowSumAlgo (r := r) hd p hp
    · simp only [keyReads, List.mem_cons, List.not_mem_nil, or_false] at hp
      rcases hp with rfl | rfl <;> decide
  | .orderBy r keys, hd, p, hp => by
    simp only [Rel.reads, List.mem_append] at hp
    rcases hp with hp | hp
    · exact reads_ne_windowSumAlgo (r := r) hd p hp
    · exact sortReads_ne_windowSumAlgo keys p hp
  | .cross a b, hd, p, hp | .unionAll a b, hd, p, hp => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    simp only [Rel.reads, List.mem_append] at hp
    rcases hp with hp | hp
    · exact reads_ne_windowSumAlgo hd.1 p hp
    · exact reads_ne_windowSumAlgo hd.2 p hp
  | .join a b _ on, hd, p, hp | .semi a b _ on, hd, p, hp => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    simp only [Rel.reads, List.mem_append] at hp
    rcases hp with ((hp | hp) | hp) | hp
    · exact reads_ne_windowSumAlgo hd.1.1 p hp
    · exact reads_ne_windowSumAlgo hd.1.2 p hp
    · exact Expr.reads_ne_windowSumAlgo on p hp
    · simp only [joinReads, keyReads, List.mem_cons, List.not_mem_nil, or_false] at hp
      rcases hp with rfl | rfl <;> decide
  | .window r part sort fns, hd, p, hp => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff, List.any_eq_false] at hd
    simp only [Rel.reads, windowReads, List.mem_append, List.mem_flatMap] at hp
    rcases hp with hp | ((⟨f, hf, hp⟩ | hp) | hp)
    · exact reads_ne_windowSumAlgo hd.1 p hp
    · exact WinFn.reads_ne_windowSumAlgo (by simpa using hd.2 f hf) p hp
    · exact sortReads_ne_windowSumAlgo sort p hp
    · split at hp
      · simp at hp
      · simp only [keyReads, List.mem_cons, List.not_mem_nil, or_false] at hp
        rcases hp with rfl | rfl <;> decide
  | .aggregate r gs ms, hd, p, hp => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    simp only [Rel.reads, List.mem_append, List.mem_flatMap] at hp
    rcases hp with ((hp | ⟨e, -, hp⟩) | ⟨m, -, hp⟩) | hp
    · exact reads_ne_windowSumAlgo hd.1.1 p hp
    · exact Expr.reads_ne_windowSumAlgo e p hp
    · exact Measure.reads_ne_windowSumAlgo m p hp
    · split at hp
      · simp at hp
      · simp only [keyReads, List.mem_cons, List.not_mem_nil, or_false] at hp
        rcases hp with rfl | rfl <;> decide

omit [Boxes.Ambient] in
/-- **`approx u` is near the reference at a plan without doubles' reads**: it moves
only `floatOnlyOptions` and `window_sum_algo`, which such a plan does not read. -/
theorem ProfileTable.approx_nearRef {u : ProfileTable} {cat : Catalog} {tk : String → List Kind}
    {r : Rel} (hd : r.mayDouble cat tk = false) : ∀ p ∈ r.reads, NearRef u.approx p := by
  intro p hp
  by_cases hf : p.2.1 ∈ floatOnlyOptions
  · intro b hb
    rw [ProfileTable.refAt_allows_of_mem hf] at hb
    exact ⟨b, hb, by simp [behaviourLe]⟩
  · intro b hb
    rw [ProfileTable.refAt_allows_of_not_mem hf] at hb
    have ho : p.2.1 ∉ approxOptions := by
      simp only [approxOptions, List.mem_append, List.mem_singleton, not_or]
      exact ⟨fun h => hf (List.mem_append_left _ h), Rel.reads_ne_windowSumAlgo hd p hp⟩
    rw [ProfileTable.approx_allows_of_not_mem ho] at hb
    exact ⟨b, hb, by simp [behaviourLe]⟩

/-! ## No hits, together -/

theorem Rel.not_hitsAllI_append {vt : ProfileTable} {cat : Catalog} {os os' : List String} :
    ∀ {r : Rel}, ¬r.HitsAllI vt cat os → ¬r.HitsAllI vt cat os' →
      ¬r.HitsAllI vt cat (os ++ os')
  | .read _, _, _, h | .values _ _, _, _, h => h.elim
  | .filter r _, h1, h2, h | .project r _, h1, h2, h => by
    rcases h with h | ⟨i, hi, rest⟩
    · exact not_hitsAllI_append (r := r) (fun h' => h1 (.inl h')) (fun h' => h2 (.inl h')) h
    · first
      | (obtain ⟨row, hrow, hh⟩ := rest
         rcases Expr.hits_append hh with hh | hh
         · exact h1 (.inr ⟨i, hi, row, hrow, hh⟩)
         · exact h2 (.inr ⟨i, hi, row, hrow, hh⟩))
      | (obtain ⟨row, hrow, e, he, hh⟩ := rest
         rcases Expr.hits_append hh with hh | hh
         · exact h1 (.inr ⟨i, hi, row, hrow, e, he, hh⟩)
         · exact h2 (.inr ⟨i, hi, row, hrow, e, he, hh⟩))
  | .emit r _, h1, h2, h | .fetch r _ _, h1, h2, h | .orderBy r _, h1, h2, h
  | .distinct r, h1, h2, h | .unnest r _, h1, h2, h => not_hitsAllI_append (r := r) h1 h2 h
  | .cross a b, h1, h2, h | .unionAll a b, h1, h2, h => by
    rcases h with h | h
    · exact not_hitsAllI_append (r := a) (fun h' => h1 (.inl h')) (fun h' => h2 (.inl h')) h
    · exact not_hitsAllI_append (r := b) (fun h' => h1 (.inr h')) (fun h' => h2 (.inr h')) h
  | .join a b _ _, h1, h2, h | .semi a b _ _, h1, h2, h => by
    rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
    · exact not_hitsAllI_append (r := a) (fun h' => h1 (.inl h')) (fun h' => h2 (.inl h')) h
    · exact not_hitsAllI_append (r := b) (fun h' => h1 (.inr (.inl h'))) (fun h' => h2 (.inr (.inl h'))) h
    · rcases Expr.hits_append hh with hh | hh
      · exact h1 (.inr (.inr ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩))
      · exact h2 (.inr (.inr ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩))
  | .window r _ _ _, h1, h2, h => by
    rcases h with h | ⟨i, hi, m, hm, s, hs, hh⟩
    · exact not_hitsAllI_append (r := r) (fun h' => h1 (.inl h')) (fun h' => h2 (.inl h')) h
    · rcases InScope.append hh with hh | hh
      · exact h1 (.inr ⟨i, hi, m, hm, s, hs, hh⟩)
      · exact h2 (.inr ⟨i, hi, m, hm, s, hs, hh⟩)
  | .aggregate r _ _, h1, h2, h => by
    rcases h with h | ⟨i, hi, ⟨row, hrow, e, he, hh⟩ | ⟨m, hm, s, hg, hh⟩⟩
    · exact not_hitsAllI_append (r := r) (fun h' => h1 (.inl h')) (fun h' => h2 (.inl h')) h
    · rcases Expr.hits_append hh with hh | hh
      · exact h1 (.inr ⟨i, hi, .inl ⟨row, hrow, e, he, hh⟩⟩)
      · exact h2 (.inr ⟨i, hi, .inl ⟨row, hrow, e, he, hh⟩⟩)
    · rcases InScope.append hh with hh | hh
      · exact h1 (.inr ⟨i, hi, .inr ⟨m, hm, s, hg, hh⟩⟩)
      · exact h2 (.inr ⟨i, hi, .inr ⟨m, hm, s, hg, hh⟩⟩)

theorem Rel.not_hitsAllI_nil {vt : ProfileTable} {cat : Catalog} : ∀ {r : Rel}, ¬r.HitsAllI vt cat []
  | .read _, h | .values _ _, h => h.elim
  | .filter r _, h => by
    rcases h with h | ⟨_, -, _, -, hh⟩
    · exact not_hitsAllI_nil (r := r) h
    · exact Expr.not_hits_nil hh
  | .project r _, h => by
    rcases h with h | ⟨_, -, _, -, _, -, hh⟩
    · exact not_hitsAllI_nil (r := r) h
    · exact Expr.not_hits_nil hh
  | .emit r _, h | .fetch r _ _, h | .orderBy r _, h | .distinct r, h | .unnest r _, h =>
    not_hitsAllI_nil (r := r) h
  | .cross a b, h | .unionAll a b, h => by
    rcases h with h | h
    · exact not_hitsAllI_nil (r := a) h
    · exact not_hitsAllI_nil (r := b) h
  | .join a b _ _, h | .semi a b _ _, h => by
    rcases h with h | h | ⟨_, _, -, -, _, -, _, -, hh⟩
    · exact not_hitsAllI_nil (r := a) h
    · exact not_hitsAllI_nil (r := b) h
    · exact Expr.not_hits_nil hh
  | .window r _ _ _, h => by
    rcases h with h | ⟨_, -, _, -, _, -, ⟨_, -, _, -, _, -, ho, -⟩⟩
    · exact not_hitsAllI_nil (r := r) h
    · exact List.not_mem_nil ho
  | .aggregate r _ _, h => by
    rcases h with h | ⟨_, -, ⟨_, -, _, -, hh⟩ | ⟨_, -, _, -, ⟨_, -, _, -, _, -, ho, -⟩⟩⟩
    · exact not_hitsAllI_nil (r := r) h
    · exact Expr.not_hits_nil hh
    · exact List.not_mem_nil ho



/-! ## The decision, toward the approximate table -/

/-- The options `r` reads at which `u` allows a behaviour `approx u` does not. -/
def Rel.untransferredA (u : ProfileTable) (r : Rel) : List String :=
  ((r.reads.filter fun p => !u.leAtB u.approx p).map (·.2.1)).eraseDups

/-- `Rel.absorbers`, with the analysis over the approximate results: the issue analysis
with `approx := true` and C2's loose rows (`Rel.looseSubI`), and the non-empty
absorber's (`Rel.nonEmptyAbsorbsA`), the no-list basis for a plan none of whose measures
may take any value (`Rel.anyValueFree`, ruling 361), and the nonzero-divisor basis, which
reads no result (ruling 458). -/
def Rel.absorbersA (r : Rel) (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (tk : String → List Kind) (os : List String) : Absorbers where
  issues := r.mayIssuesA cat A F T true false == [] && r.looseSubI &&
    r.issueAbsorbs (os.filter (· ∈ issueOptions))
  noDouble := !r.mayDouble cat tk
  nonEmpty := r.nonEmptyAbsorbsA cat A F T
  noList := !r.mayList cat tk && r.anyValueFree
  nonzeroDiv := os.contains "on_division_by_zero" && r.divisorsNonzero

/-- **The decision is sound, toward the approximate table**: where every option `r` reads
that `u` moves off `approx u` has a basis read on `approx u`'s results, a result `u` allows
(with functions it allows) is one `approx u` allows with Lean's functions. -/
theorem Rel.allowedI_approx_of_basis {u : ProfileTable}
    (hq : ∀ b ∈ u.allows "agg.quant" "quantile_interp" [],
      b = "BETWEEN" ∨ b = "LINEAR" ∨ b = "LINEAR_DIFF")
    {cat : Catalog} (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys}
    (hT : T.SoundAllI u.approx cat) {tk : String → List Kind} (hk : cat.HasKinds tk) {r : Rel}
    (hwf : r.WF cat) (hsm : r.SmallAllI u.approx cat)
    (hb : (r.untransferredA u).all
      (fun o => ((r.absorbersA cat A F T tk (r.untransferredA u)).basis o).isSome) = true)
    {out : Relation} (h : r.AllowedP u cat out) : r.AllowedI u.approx Impl.lean cat out := by
  have hap := ProfileTable.approx_approx hq
  let os := r.untransferredA u
  let a := r.absorbersA cat A F T tk os
  let osI := a.byIssues os
  let osD := a.byNoDouble os
  let osE := a.byNonEmpty os
  let osL := a.byNoList os
  let osZ := a.byNonzeroDiv os
  have hsub : ∀ o ∈ os, o ∈ osI ++ (osD ++ (osE ++ (osL ++ osZ))) := fun o ho => by
    have hs := List.all_eq_true.mp hb o ho
    unfold Absorbers.basis at hs
    by_cases h1 : a.issues = true ∧ o ∈ issueOptions
    · refine List.mem_append_left _ ?_
      simp only [osI, Absorbers.byIssues, h1.1, ↓reduceIte]
      exact List.mem_filter.mpr ⟨ho, by simpa using h1.2⟩
    have e1 : (a.issues && decide (o ∈ issueOptions)) = false := by
      cases h : a.issues <;> simp_all
    rw [e1] at hs; simp only [Bool.false_eq_true, ↓reduceIte] at hs
    by_cases h2 : a.noDouble = true ∧ o ∈ doubleOptions
    · refine List.mem_append_right _ (List.mem_append_left _ ?_)
      simp only [osD, Absorbers.byNoDouble, h2.1, ↓reduceIte]
      exact List.mem_filter.mpr ⟨ho, by simpa using h2.2⟩
    have e2 : (a.noDouble && decide (o ∈ doubleOptions)) = false := by
      cases h : a.noDouble <;> simp_all
    rw [e2] at hs; simp only [Bool.false_eq_true, ↓reduceIte] at hs
    by_cases h3 : a.nonEmpty = true ∧ o = "empty_group_aggregates"
    · refine List.mem_append_right _ (List.mem_append_right _ (List.mem_append_left _ ?_))
      simp only [osE, Absorbers.byNonEmpty, h3.1, ↓reduceIte]
      exact List.mem_filter.mpr ⟨ho, by simp [h3.2]⟩
    have e3 : (a.nonEmpty && o == "empty_group_aggregates") = false := by
      cases h : a.nonEmpty <;> simp_all
    rw [e3] at hs; simp only [Bool.false_eq_true, ↓reduceIte] at hs
    by_cases h4 : a.noList = true ∧ o ∈ listOptions
    · refine List.mem_append_right _ (List.mem_append_right _ (List.mem_append_right _
        (List.mem_append_left _ ?_)))
      simp only [osL, Absorbers.byNoList, h4.1, ↓reduceIte]
      exact List.mem_filter.mpr ⟨ho, by simpa using h4.2⟩
    have e4 : (a.noList && decide (o ∈ listOptions)) = false := by
      cases h : a.noList <;> simp_all
    rw [e4] at hs; simp only [Bool.false_eq_true, ↓reduceIte] at hs
    by_cases h5 : a.nonzeroDiv = true ∧ o = "on_division_by_zero"
    · refine List.mem_append_right _ (List.mem_append_right _ (List.mem_append_right _
        (List.mem_append_right _ ?_)))
      simp only [osZ, Absorbers.byNonzeroDiv, h5.1, ↓reduceIte]
      exact List.mem_filter.mpr ⟨ho, by simp [h5.2]⟩
    have e5 : (a.nonzeroDiv && o == "on_division_by_zero") = false := by
      cases h : a.nonzeroDiv <;> simp_all
    rw [e5] at hs; simp at hs
  have hos : ScopedOnly (osI ++ (osD ++ (osE ++ (osL ++ osZ)))) := fun o ho => by
    simp only [osI, osD, osE, osL, osZ, Absorbers.byIssues, Absorbers.byNoDouble,
      Absorbers.byNonEmpty, Absorbers.byNoList, Absorbers.byNonzeroDiv, List.mem_append] at ho
    have key : o ∈ issueOptions ∨ o ∈ doubleOptions ∨ o = "empty_group_aggregates" ∨
        o ∈ listOptions ∨ o = "on_division_by_zero" := by
      rcases ho with ho | ho | ho | ho | ho <;> split at ho <;> simp_all
    rcases key with h | h | rfl | h | rfl <;>
      (try simp only [issueOptions, doubleOptions, listOptions, List.mem_cons, List.not_mem_nil,
        or_false] at h) <;>
      (try rcases h with rfl | rfl | rfl | rfl | rfl | rfl) <;> (try subst h) <;> decide
  have hl : ∀ p ∈ r.reads, p.2.1 ∉ osI ++ (osD ++ (osE ++ (osL ++ osZ))) → u.LeAt u.approx p :=
    fun p hp hn => by
      by_cases hle : u.leAtB u.approx p = true
      · exact ProfileTable.leAt_of_leAtB hle
      · exact absurd (hsub _ (List.mem_eraseDups.mpr (List.mem_map.mpr
          ⟨p, List.mem_filter.mpr ⟨hp, by simpa using hle⟩, rfl⟩))) hn
  have hnI : ¬r.HitsAllI u.approx cat osI := by
    by_cases hi : a.issues = true
    · simp only [a, Rel.absorbersA, Bool.and_eq_true, beq_iff_eq] at hi
      obtain ⟨⟨hm, hl'⟩, hab⟩ := hi
      have hosI : osI = os.filter (· ∈ issueOptions) := by
        simp [osI, Absorbers.byIssues, a, Rel.absorbersA, hm, hl', hab]
      rw [hosI]
      exact Rel.not_hitsAllI_of_noIssues hap hcat hA hF hT
        (fun o ho => by simpa using (List.mem_filter.mp ho).2) hwf hsm hl' hab hm
    · have : osI = [] := by simp [osI, Absorbers.byIssues, hi]
      rw [this]; exact Rel.not_hitsAllI_nil
  have hnD : ¬r.HitsAllI u.approx cat osD := by
    by_cases hd : a.noDouble = true
    · have hosD : osD = os.filter (· ∈ doubleOptions) := by simp [osD, Absorbers.byNoDouble, hd]
      rw [hosD]
      have hd' : r.mayDouble cat tk = false := by simpa [a, Rel.absorbersA] using hd
      exact Rel.not_hitsAllI_of_noDouble hcat hk (fun o ho => by simpa using (List.mem_filter.mp ho).2)
        hd' (ProfileTable.approx_nearRef hd')
    · have : osD = [] := by simp [osD, Absorbers.byNoDouble, hd]
      rw [this]; exact Rel.not_hitsAllI_nil
  have hnE : ¬r.HitsAllI u.approx cat osE := by
    by_cases he : a.nonEmpty = true
    · simp only [a, Rel.absorbersA] at he
      have hosE : osE = os.filter (· == "empty_group_aggregates") := by
        simp only [osE, Absorbers.byNonEmpty, a, Rel.absorbersA, he, ↓reduceIte]
      rw [hosE]
      exact Rel.not_hitsAllI_of_nonEmpty hap hcat hA hF hT
        (fun o ho => by simpa using (List.mem_filter.mp ho).2) hwf he
    · have : osE = [] := by simp [osE, Absorbers.byNonEmpty, he]
      rw [this]; exact Rel.not_hitsAllI_nil
  have hnL : ¬r.HitsAllI u.approx cat osL := by
    by_cases hlst : a.noList = true
    · simp only [a, Rel.absorbersA, Bool.and_eq_true, Bool.not_eq_true'] at hlst
      have hosL : osL = os.filter (· ∈ listOptions) := by
        simp [osL, Absorbers.byNoList, a, Rel.absorbersA, hlst.1, hlst.2]
      rw [hosL]
      exact Rel.not_hitsAllI_of_noList hap hcat hk
        (fun o ho => by simpa using (List.mem_filter.mp ho).2) hlst.1
        (Rel.anyValueIn_of_free _ hlst.2)
    · have : osL = [] := by simp [osL, Absorbers.byNoList, hlst]
      rw [this]; exact Rel.not_hitsAllI_nil
  have hnZ : ¬r.HitsAllI u.approx cat osZ := by
    by_cases hz : a.nonzeroDiv = true
    · simp only [a, Rel.absorbersA, Bool.and_eq_true] at hz
      exact Rel.not_hitsAllI_of_divisorsNonzero
        (fun o ho => by simp [osZ, Absorbers.byNonzeroDiv, a, Rel.absorbersA, hz] at ho; exact ho.2.2) hz.2
    · have : osZ = [] := by simp [osZ, Absorbers.byNonzeroDiv, hz]
      rw [this]; exact Rel.not_hitsAllI_nil
  exact Rel.allowedI_target_of_unreached (ProfileTable.approx_unreached hos) hl
    (Rel.not_hitsAllI_append hnI (Rel.not_hitsAllI_append hnD
      (Rel.not_hitsAllI_append hnE (Rel.not_hitsAllI_append hnL hnZ)))) h

end Substrait
