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
      r.HitsAllI vt cat (InScope os) → ∃ p, r.HasIssueAllI vt cat u p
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
  | _, .join a b _ on, hl, hab, h => by
    simp only [Rel.looseSubI, Rel.issueAbsorbs, Bool.and_eq_true] at hl hab
    obtain ⟨ha, hb⟩ := hl
    rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos true (r := a) ha hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos true (r := b) hb hab.2 h
      exact ⟨p, .inr (.inl hp)⟩
    · obtain ⟨x', hx', hxs⟩ := Rel.sub_looseI ha hx
      obtain ⟨y', hy', hys⟩ := Rel.sub_looseI hb hy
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
    rcases h with h | ⟨i, hi, hw⟩
    · obtain ⟨p, hp⟩ := hasIssueAllI_of_hitsAllI hos u (r := r) hl hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨m, ms, fr, hm, f, hf, s, hs, hh⟩ := hw
      rcases Measure.issue_of_scope (hab.2 m (List.mem_filterMap.mpr ⟨_, hm, rfl⟩)) hs hh with
        ⟨hsum, hok⟩ | hn
      · exact ⟨_, .inr ⟨i, hi, m, ms, fr, hm, f, hf, .inl ⟨hsum, rfl, hok⟩⟩⟩
      · exact ⟨_, .inr ⟨i, hi, m, ms, fr, hm, f, hf, .inr (.inl ⟨rfl, hn⟩)⟩⟩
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
    ¬r.HitsAllI vt cat (InScope os) := fun h => by
  obtain ⟨p, hp⟩ := Rel.hasIssueAllI_of_hitsAllI hos false hl hab h
  have := Rel.mayIssuesA_sound hap hcat hA hF hT hwf hsm p hp
  rw [hm] at this; exact absurd this (List.not_mem_nil)


/-! ## The no-double basis -/

/-- **The no-double basis over an approximate table's results**: a plan without doubles calls
nothing in a double option's scope, on any result `vt` allows its inputs
(`Rel.not_hitsAllI_of_doubleSite`, by sites). -/
theorem Rel.not_hitsAllI_of_noDouble {vt : ProfileTable} (hap : vt.Approx) {cat : Catalog}
    {tk : String → List Kind} (hcat : cat.WF) (hk : cat.HasKinds tk) {os : List String}
    (hos : ∀ o ∈ os, o ∈ doubleOptions) {r : Rel} (hwf : r.WF cat)
    (hd : r.mayDouble cat tk = false) : ¬r.HitsAllI vt cat (InScope os) :=
  Rel.not_hitsAllI_of_doubleSite hap.noAggExtra hap.noMeasureExtra hcat hk hos hwf
    fun o _ => Rel.doubleSite_of_mayDouble o hwf hd

/-! ## The non-empty basis -/

/-- `Rel.nonEmptyAbsorbs`, over the results an approximate table allows. -/
def Rel.nonEmptyAbsorbsA (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) : Rel → Bool
  | .read _ | .values _ _ => true
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ => r.nonEmptyAbsorbsA cat A F T
  | .window r _ _ fns => r.nonEmptyAbsorbsA cat A F T && fns.all fun
      | .agg m _ fr => m.nonEmptyAbsorbs (r.aeval cat A F T false true) (r.facts cat F T) fr.holdsSelf
      | _ => true
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ =>
      a.nonEmptyAbsorbsA cat A F T && b.nonEmptyAbsorbsA cat A F T
  | .aggregate r gs ms => r.nonEmptyAbsorbsA cat A F T &&
      ms.all (Measure.nonEmptyAbsorbs (r.aeval cat A F T false true) (r.facts cat F T) !gs.isEmpty)

/-- **No list, over an approximate table's results** (ruling 361): a plan without lists or
structs, none of whose measures has an any-value choice under `vt`, calls nothing in a list
option's scope on any result `vt` allows its inputs, with Lean's functions
(`Rel.noLists_of_allowedI`). -/
theorem Rel.not_hitsAllI_of_noList {vt : ProfileTable} (hap : vt.Approx) {cat : Catalog}
    {tk : String → List Kind} (hcat : cat.WF) (hk : cat.HasKinds tk) {os : List String}
    (hos : ∀ o ∈ os, o ∈ listOptions) :
    ∀ {r : Rel}, r.mayList cat tk = false → r.anyValueIn vt = false → ¬r.HitsAllI vt cat (InScope os)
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
    rcases h with h | ⟨i, hi, hw⟩
    · exact not_hitsAllI_of_noList hap hcat hk hos hd.1 hav.1 h
    · obtain ⟨m, hm, s, hs, hh⟩ := hw.rows
      simp only [WinFn.aggs, List.mem_filterMap] at hm
      obtain ⟨f, hf, hfm⟩ := hm
      cases f <;> simp only [reduceCtorEq, Option.some.injEq] at hfm
      subst hfm
      have hmd := hd.2 _ hf
      simp only [WinFn.mayList, Measure.mayList, Bool.or_eq_false_iff, Bool.not_eq_true] at hmd
      exact InScope.false_of_noList hos (Measure.inputs_mayList hmd.1.2
        ((Rel.noLists_of_allowedI hap.noAggExtra hap.noMeasureExtra hcat hk hd.1 hav.1 hi).sub
          hs.1)) hh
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
    ∀ {r : Rel}, r.WF cat → r.nonEmptyAbsorbsA cat A F T = true → ¬r.HitsAllI vt cat (InScope os)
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
    rcases h with h | ⟨i, hi, m, ms, fr, hm, f, hf, s, hp, hh⟩
    · exact not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos hwf.1 hn.1 h
    · exact Measure.not_inScope_of_nonEmpty hos (hn.2 _ hm) (fun hs => hf.ne_nil hs)
        (fun row hrow =>
          ⟨Rel.aeval_sound_approx hap hcat hA hF hT (sz := false) hwf.1 (by simp) hi row (hf.sub.1 row hrow),
            Rel.facts_sound_allI hap hcat hF hT hwf.1 hi row (hf.sub.1 row hrow)⟩) hp hh
  | .aggregate r gs ms, hwf, hn, h => by
    simp only [Rel.nonEmptyAbsorbsA, Bool.and_eq_true, List.all_eq_true] at hn
    rcases h with h | ⟨i, hi, ⟨_, -, _, -, hh⟩ | ⟨m, hm, s, ⟨grp, hgrp, hp⟩, hh⟩⟩
    · exact not_hitsAllI_of_nonEmpty hap hcat hA hF hT hos hwf.1 hn.1 h
    · exact Expr.not_hits_emptyGroup hos hh
    · exact Measure.not_inScope_of_nonEmpty hos (hn.2 m hm)
        (fun hg => aggGroups_ne_nil (by simpa using hg) hgrp)
        (fun row hrow =>
          ⟨Rel.aeval_sound_approx hap hcat hA hF hT (sz := false) hwf.1 (by simp) hi row (mem_of_mem_aggGroups hgrp hrow),
            Rel.facts_sound_allI hap hcat hF hT hwf.1 hi row (mem_of_mem_aggGroups hgrp hrow)⟩) hp hh


theorem Rel.mem_nonzeroAtA {r : Rel} {cat : Catalog} {A : String → List AVal}
    {F : String → List Fact} {T : WindowKeys} {u : ProfileTable} {os : List String} {o : String}
    (h : o ∈ r.nonzeroAtA cat A F T u os) : o ∈ nonzeroOptions ∧ r.nonzeroSecond u o
      (Rel.showsNonzero o (·.checkWF cat) (·.aeval cat A F T false true) (·.facts cat F T)) = true := by
  simpa only [Rel.nonzeroAtA, List.mem_filter, Bool.and_eq_true, decide_eq_true_eq] using
    (List.mem_filter.mp h).2

/-- `Rel.not_hitsAll_of_nonzero`, over the results an approximate table allows. -/
theorem Rel.not_hitsAllI_of_nonzero {vt : ProfileTable} (hap : vt.Approx) {cat : Catalog}
    (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys}
    (hT : T.SoundAllI vt cat) {u : ProfileTable} {r : Rel} {os : List String}
    (h : ∀ o ∈ os, o ∈ nonzeroOptions ∧ r.nonzeroSecond u o
      (Rel.showsNonzero o (·.checkWF cat) (·.aeval cat A F T false true) (·.facts cat F T)) = true) :
    ¬r.HitsAllI vt cat (ExtraIn u os) :=
  Rel.not_hitsAllI_each fun o ho => Rel.not_hitsAllI_of_nonzeroSecond (h o ho).1
    (fun hi row hrow => Rel.showsNonzero_clear (h o ho).1 fun hw =>
      have hwf := Rel.checkWF_iff.mp hw
      ⟨Rel.aeval_sound_approx hap hcat hA hF hT (sz := false) hwf (by simp) hi row hrow,
        Rel.facts_sound_allI hap hcat hF hT hwf hi row hrow⟩) (h o ho).2

/-! ## The decision, toward the approximate table -/

/-- The options `r` reads at which `u` allows a behaviour `approx u` does not, or refuses the read
(`ProfileTable.withinB`). -/
def Rel.untransferredA (u : ProfileTable) (r : Rel) : List String :=
  ((r.reads.filter fun p => !u.withinB u.approx p).map (·.2.1)).eraseDups

/-- `Rel.absorbers`, with the analysis over the approximate results: the issue analysis
with `approx := true` and C2's loose rows (`Rel.looseSubI`), and the non-empty
absorber's (`Rel.nonEmptyAbsorbsA`), the no-list basis for a plan none of whose measures
may take any value (`Rel.anyValueFree`, ruling 361), and the basis of a nonzero divisor or start
(`Rel.nonzeroAtA`). -/
def Rel.absorbersA (r : Rel) (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (tk : String → List Kind) (u : ProfileTable) (os : List String) : Absorbers where
  issues := r.mayIssuesA cat A F T true false == [] && r.looseSubI &&
    r.issueAbsorbs (os.filter (· ∈ issueOptions))
  noDouble := r.noDoubleOptions cat tk os
  nonEmpty := r.nonEmptyAbsorbsA cat A F T
  noList := !r.mayList cat tk && r.anyValueFree
  nonzero := r.nonzeroAtA cat A F T u os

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
      (fun o => ((r.absorbersA cat A F T tk u (r.untransferredA u)).basis o).isSome) = true)
    {out : Relation} (h : r.AllowedP u cat out) : r.AllowedI u.approx Impl.lean cat out := by
  have hap := ProfileTable.approx_approx hq
  let os := r.untransferredA u
  let a := r.absorbersA cat A F T tk u os
  let osI := a.byIssues os
  let osD := a.byNoDouble os
  let osE := a.byNonEmpty os
  let osL := a.byNoList os
  let osZ := a.byNonzero os
  have hD : ∀ o ∈ osD, o ∈ r.noDoubleOptions cat tk os := fun o ho => by
    have h : o ∈ a.noDouble := by simpa using (List.mem_filter.mp ho).2
    exact h
  have hZ : ∀ o ∈ osZ, o ∈ r.nonzeroAtA cat A F T u os := fun o ho => by
    have h : o ∈ a.nonzero := by simpa using (List.mem_filter.mp ho).2
    exact h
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
    by_cases h2 : o ∈ a.noDouble
    · exact List.mem_append_right _ (List.mem_append_left _
        (List.mem_filter.mpr ⟨ho, by simpa using h2⟩))
    rw [ite_eq_right h2] at hs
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
    by_cases h5 : o ∈ a.nonzero
    · exact List.mem_append_right _ (List.mem_append_right _ (List.mem_append_right _
        (List.mem_append_right _ (List.mem_filter.mpr ⟨ho, by simpa using h5⟩))))
    rw [ite_eq_right h5] at hs; simp at hs
  have hos : ScopedOnly (osI ++ (osD ++ (osE ++ (osL ++ osZ)))) := fun o ho => by
    simp only [osI, osD, osE, osL, osZ, Absorbers.byIssues, Absorbers.byNoDouble,
      Absorbers.byNonEmpty, Absorbers.byNoList, Absorbers.byNonzero, List.mem_append] at ho
    have key : o ∈ issueOptions ∨ o ∈ doubleOptions ∨ o = "empty_group_aggregates" ∨
        o ∈ listOptions ∨ o ∈ nonzeroOptions := by
      rcases ho with ho | ho | ho | ho | ho
      · split at ho <;> simp_all
      · exact .inr (.inl (Rel.mem_noDoubleOptions (hD o ho)).1)
      · split at ho <;> simp_all
      · split at ho <;> simp_all
      · exact .inr (.inr (.inr (.inr (Rel.mem_nonzeroAtA (hZ o ho)).1)))
    rcases key with h | h | rfl | h | h <;>
      (try simp only [issueOptions, doubleOptions, listOptions, nonzeroOptions, List.mem_cons, List.not_mem_nil,
        or_false] at h) <;>
      (try rcases h with rfl | rfl | rfl | rfl | rfl | rfl) <;> (try subst h) <;> decide
  have hl : ∀ p ∈ r.reads, p.2.1 ∉ osI ++ (osD ++ (osE ++ (osL ++ osZ))) → u.LeAt u.approx p :=
    fun p hp hn => by
      by_cases hle : u.withinB u.approx p = true
      · exact ProfileTable.leAt_of_withinB hle
      · exact absurd (hsub _ (List.mem_eraseDups.mpr (List.mem_map.mpr
          ⟨p, List.mem_filter.mpr ⟨hp, by simpa using hle⟩, rfl⟩))) hn
  have hnI : ¬r.HitsAllI u.approx cat (InScope osI) := by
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
  have hnD : ¬r.HitsAllI u.approx cat (InScope osD) :=
    Rel.not_hitsAllI_of_doubleSite hap.noAggExtra hap.noMeasureExtra hcat hk
      (fun o ho => (Rel.mem_noDoubleOptions (hD o ho)).1) hwf
      fun o ho => (Rel.mem_noDoubleOptions (hD o ho)).2
  have hnE : ¬r.HitsAllI u.approx cat (InScope osE) := by
    by_cases he : a.nonEmpty = true
    · simp only [a, Rel.absorbersA] at he
      have hosE : osE = os.filter (· == "empty_group_aggregates") := by
        simp only [osE, Absorbers.byNonEmpty, a, Rel.absorbersA, he, ↓reduceIte]
      rw [hosE]
      exact Rel.not_hitsAllI_of_nonEmpty hap hcat hA hF hT
        (fun o ho => by simpa using (List.mem_filter.mp ho).2) hwf he
    · have : osE = [] := by simp [osE, Absorbers.byNonEmpty, he]
      rw [this]; exact Rel.not_hitsAllI_nil
  have hnL : ¬r.HitsAllI u.approx cat (InScope osL) := by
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
  have hnZ : ¬r.HitsAllI u.approx cat (ExtraIn u osZ) :=
    Rel.not_hitsAllI_of_nonzero hap hcat hA hF hT fun o ho => Rel.mem_nonzeroAtA (hZ o ho)
  exact Rel.allowedI_target_of_unreached (ProfileTable.approx_unreached hos) hl
    (Rel.not_hitsAllI_append (Rel.not_hitsAllI_extra u hnI)
      (Rel.not_hitsAllI_append (Rel.not_hitsAllI_extra u hnD)
        (Rel.not_hitsAllI_append (Rel.not_hitsAllI_extra u hnE)
          (Rel.not_hitsAllI_append (Rel.not_hitsAllI_extra u hnL) hnZ)))) h

end Substrait
