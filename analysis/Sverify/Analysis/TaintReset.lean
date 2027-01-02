import Sverify.Analysis.Safety
import Sverify.Analysis.TaintSim
import Sverify.Core.NoDouble

/-!
# The reset table (ruling 384, #3175)

`TaintSources.ofReset_sim`: the table `u.refAt X`, which takes the reference's
choices at the options `X`, and the functions `I.reset u X`, which take Lean's
own at each call `u` gives an extra behaviour at one of them (`ExtraAt`), differ from `u` and `I` only at the
sources `TaintSources.ofReset u X`. So `Rel.taint_sim` gives, for each result
`u` allows, one `u.refAt X` allows that agrees with it on the clean columns.

The simulation needs a value at each tainted measure and an order at each
sort (ruling 384 C3). A tainted measure's interpreted options must be in `X`,
where the reference's value is one; a sort's NULL placement comes from
`ProfileTable.nullsTotal`, a check of the table, which every engine's passes.
-/

namespace Substrait

open Functions (Ctor)

variable [Boxes.Ambient]

/-! ## Orders -/

/-- Does `t` allow a NULL placement for every key, whatever the key asks
for? -/
def ProfileTable.nullsTotal (t : ProfileTable) : Bool :=
  [[], ["NULLS_FIRST"], ["NULLS_LAST"]].all fun ps =>
    (t.allows "rel.sort" "null_order" ps).any fun b => b == "NULLS_FIRST" || b == "NULLS_LAST"

omit [Boxes.Ambient] in
theorem SortKey.nullPrefs_mem (k : SortKey) :
    k.nullPrefs ∈ [[], ["NULLS_FIRST"], ["NULLS_LAST"]] := by
  unfold SortKey.nullPrefs
  cases k.nullsOpen <;> cases k.nullsFirst <;> simp

omit [Boxes.Ambient] in
theorem ProfileTable.nullOk_exists {t : ProfileTable} (h : t.nullsTotal = true) (k : SortKey) :
    ∃ nf, NullOk t k nf := by
  obtain ⟨b, hb, hbv⟩ := List.any_eq_true.mp (List.all_eq_true.mp h _ k.nullPrefs_mem)
  simp only [Bool.or_eq_true, beq_iff_eq] at hbv
  rcases hbv with rfl | rfl
  · exact ⟨true, by simpa [NullOk] using hb⟩
  · exact ⟨false, by simpa [NullOk] using hb⟩

omit [Boxes.Ambient] in
theorem reference_nullsTotal : Profile.reference.table.nullsTotal = true := by decide +kernel

omit [Boxes.Ambient] in
theorem ProfileTable.nullsTotal_refAt {t : ProfileTable} (h : t.nullsTotal = true)
    (X : List String) : (t.refAt X).nullsTotal = true := by
  by_cases hx : "null_order" ∈ X
  · unfold nullsTotal; simp only [refAt_allows_of_mem hx]; exact reference_nullsTotal
  · unfold nullsTotal; simp only [refAt_allows_of_not_mem hx]; exact h

omit [Boxes.Ambient] in
theorem SortKey.valWith_totalPre (k : SortKey) {cmp : Value → Value → Bool} (hc : TotalPre cmp) :
    TotalPre (k.valWith cmp) := by
  have e : k.valWith cmp =
      if k.clustered then (if k.desc then fun a b => cmp b a else cmp) else k.valLe := by
    funext a b; unfold SortKey.valWith; cases k.clustered <;> cases k.desc <;> rfl
  rw [e]
  split
  · split
    · exact hc.flip
    · exact hc
  · exact k.valLe_totalPre

omit [Boxes.Ambient] in
theorem sortLeWith_totalPre {cmp : Value → Value → Bool} (hc : TotalPre cmp) :
    ∀ ks : List (SortKey × Bool), TotalPre (sortLeWith cmp ks)
  | [] => ⟨fun _ _ _ _ _ => rfl, fun _ _ => rfl⟩
  | (k, _) :: ks => ((natLe_totalPre.comap _).lex
      ((k.valWith_totalPre hc).comap fun x : Row => x.getD k.col .null)).lex
      (sortLeWith_totalPre hc ks)

omit [Boxes.Ambient] in
/-- Some order of any rows meets any NULL placements. -/
theorem exists_sortedWith {cmp : Value → Value → Bool} (hc : TotalPre cmp)
    (ks : List (SortKey × Bool)) (rows : Relation) :
    ∃ s : Relation, s.Perm rows ∧ s.Pairwise (sortLeWith cmp ks · · = true) :=
  ⟨rows.mergeSort (sortLeWith cmp ks), List.mergeSort_perm _ _,
    List.pairwise_mergeSort (sortLeWith_totalPre hc ks).trans (sortLeWith_totalPre hc ks).total rows⟩

omit [Boxes.Ambient] in
theorem ProfileTable.nullsSorted_exists {t : ProfileTable} (h : t.nullsTotal = true)
    (keys : List SortKey) (rows : Relation) : ∃ s, s.Perm rows ∧ NullsSortedP t keys s := by
  obtain ⟨nfs, hn⟩ := forall2_of_exists keys fun k _ => t.nullOk_exists h k
  obtain ⟨s, hp, hs⟩ := exists_sortedWith Value.le_totalPre (keys.zip nfs) rows
  exact ⟨s, hp, nfs, hn, hs⟩

omit [Boxes.Ambient] in
/-- **A table that places every NULL and clusters has an order for any keys**: the clause of
`Rel.AllowedOpen` at an `ORDER BY` whose order is tainted, as a decidable check of the table
(ruling 631, amendment E4). -/
theorem ProfileTable.sortedP_nil {t : ProfileTable} (h : t.nullsTotal = true)
    (hc : t.clusters = true) (keys : List SortKey) : SortedP t keys [] := by
  obtain ⟨nfs, hn⟩ := forall2_of_exists keys fun k _ => t.nullOk_exists h k
  exact ⟨Value.le, Value.le_validCmp, nfs, hn, fun _ _ _ => by simpa [clusters] using hc, .nil⟩

/-! ## Calls and measures -/

/-- `I` with Lean's own function at each call that `u` gives an extra behaviour at an option
of `X`. -/
def Impl.reset (u : ProfileTable) (X : List String) (I : Impl) : Impl where
  un f v := if X.any (extraAtB u (.un f)) then f.apply v else I.un f v
  bin f v w := if X.any (extraAtB u (.bin f)) then f.apply v w else I.bin f v w

omit [Boxes.Ambient] in
/-- **The reset keeps a call's extra behaviours** where `X` holds none of them. -/
theorem ExtraAt.reset {t : ProfileTable} {X : List String} {c : Ctor}
    (hc : X.any (extraAtB t c) = false) {o : String} (h : ExtraAt t c o) :
    ExtraAt (t.refAt X) c o := by
  have hx : o ∉ X := fun hm => by
    have := List.any_eq_false.mp hc o hm
    exact this (extraAtB_iff.mpr h)
  obtain ⟨r, hr, os, hos, ho, hi, b, hb, hn⟩ := h
  exact ⟨r, hr, os, hos, ho, hi, b, by rwa [ProfileTable.refAt_allows_of_not_mem hx], hn⟩

theorem CallExtra.reset {t : ProfileTable} {X : List String} {c : Ctor}
    (hc : X.any (extraAtB t c) = false) {args : List Value} {q : Option Nat} :
    CallExtra t c args q → CallExtra (t.refAt X) c args q :=
  fun ⟨o, ho, hs⟩ => ⟨o, ho.reset hc, hs⟩

theorem MeasureExtra.reset {t : ProfileTable} {X : List String} {m : Measure}
    (hc : X.any (extraAtB t (.agg m.fn)) = false) {rows : Relation} {J : Impl} :
    MeasureExtra t m rows J → MeasureExtra (t.refAt X) m rows J := by
  rintro ⟨r, hr, os, hos, ho, hb, hs⟩
  obtain ⟨r', hr', os', hos', -, -, hb'⟩ :=
    ExtraAt.reset hc (o := "agg_nulls") ⟨r, hr, os, hos, ho, by simp [callInterpreted, aggInterpreted], hb⟩
  obtain rfl : r = r' := Option.some.inj (hr.symm.trans hr')
  exact ⟨r, hr, os, hos, ho, hb', hs⟩

theorem Impl.Within.reset {t : ProfileTable} {I : Impl} (h : I.Within t) (X : List String) :
    (I.reset t X).Within (t.refAt X) := by
  refine ⟨fun f v => ?_, fun f v w => ?_⟩
  · simp only [Impl.reset]
    split
    · exact .inl rfl
    · next hc => exact (h.1 f v).imp id (CallExtra.reset (by simpa using hc))
  · simp only [Impl.reset]
    split
    · exact .inl rfl
    · next hc => exact (h.2 f v w).imp id (CallExtra.reset (by simpa using hc))

/-- Tables that agree at `f`'s interpreted options agree on its choice. -/
theorem AggFn.allowedChoice_congr {t t' : ProfileTable} {f : AggFn}
    (h : ∀ o ∈ f.interp, ∀ g, t'.allows g o [] = t.allows g o []) (vs : List Value) (v : Value) :
    f.AllowedChoice t' vs v ↔ f.AllowedChoice t vs v := by
  cases f with
  | quantile c n s => cases c <;> simp_all [AggFn.AllowedChoice, AggFn.interp]
  | _ => simp_all [AggFn.AllowedChoice, AggFn.interp]

theorem AggFn.allowedChoice_reference_apply (f : AggFn) (vs : List Value) :
    f.AllowedChoice Profile.reference.table vs (f.apply vs) := by
  rcases (AggFn.allowedP_reference f none vs (f.apply vs)).mpr
      (AggFn.allowed_of_picks (AggFn.picks_apply f vs)) with h | h
  · exact h
  · exact absurd h (AggExtra.not_reference f none vs)

/-- A measure whose interpreted options are all in `X` has a value under the
reset table on any rows: the reference's. -/
theorem Measure.allowedP_refAt_exists {u : ProfileTable} (hu : u.nullsTotal = true)
    {X : List String} {m : Measure} (hm : ∀ o ∈ m.fn.interp, o ∈ X) (J : Impl) (rows : Relation) :
    ∃ v, m.AllowedP (u.refAt X) J rows v := by
  obtain ⟨s, hs, hns⟩ := ProfileTable.nullsSorted_exists (u.nullsTotal_refAt hu X) m.sort rows
  refine ⟨m.fn.apply (m.inputs s J), Measure.PickP.allowed ⟨s, hs, fun _ => hns, .inl (.inl ?_)⟩⟩
  exact (AggFn.allowedChoice_congr (fun o ho g => ProfileTable.refAt_allows_of_mem (hm o ho) g [])
    _ _).mpr (AggFn.allowedChoice_reference_apply _ _)

/-! ## The simulation's hypotheses -/

/-- **The reset differs from `u` and `I` only at its sources**, where `u`
allows every key a NULL placement and the measures `P` holds of have their
interpreted options in `X`. -/
theorem TaintSources.ofReset_sim {u : ProfileTable} (hu : u.nullsTotal = true) (X : List String)
    (I : Impl) :
    (ofReset u X).Sim (fun m => ∀ o ∈ m.fn.interp, o ∈ X) u (u.refAt X) I (I.reset u X) where
  call c hc := by
    cases c <;> simp_all [CallAgree, Impl.reset, TaintSources.ofReset]
  nullOk keys hs k hk nf h := by
    have hx : "null_order" ∉ X := fun hm => by
      have hne : keys.isEmpty = false := List.isEmpty_eq_false_iff.mpr (List.ne_nil_of_mem hk)
      simp [TaintSources.ofReset, hne, hm] at hs
    simpa [NullOk, ProfileTable.refAt_allows_of_not_mem hx] using h
  clustered keys hs k hk hc h := by
    have hx : "clustered" ∉ X := fun hm => by
      have hany : keys.any (·.clustered) = true := List.any_eq_true.mpr ⟨k, hk, hc⟩
      simp [TaintSources.ofReset, hany, hm] at hs
    rwa [ProfileTable.refAt_allows_of_not_mem hx]
  agg m hs vs v h := by
    simp only [TaintSources.ofReset, Bool.or_eq_false_iff] at hs
    have hi : ∀ o ∈ m.fn.interp, ∀ g, (u.refAt X).allows g o [] = u.allows g o [] :=
      fun o ho g => ProfileTable.refAt_allows_of_not_mem (fun hm => by
        have := List.any_eq_false.mp hs.1.2 o ho; simp_all) g []
    rcases h with h | h
    · exact .inl ((AggFn.allowedChoice_congr hi _ _).mpr h)
    · exact .inr (CallExtra.reset hs.1.1 h)
  extra m hs rows J h := by
    simp only [TaintSources.ofReset, Bool.or_eq_false_iff] at hs
    exact MeasureExtra.reset hs.1.1 h
  tie m hs h := by
    have hx : "tie_pick" ∉ X := fun hm => by
      simp [TaintSources.ofReset, hm, AggFn.tieOpenB_iff.mpr h] at hs
    exact ⟨h.1, by rw [ProfileTable.refAt_allows_of_not_mem hx]; exact h.2⟩
  winSum hs m h := ⟨h.1, by
    rw [ProfileTable.refAt_allows_of_not_mem (by simpa [TaintSources.ofReset] using hs)]; exact h.2⟩
  sorted keys rows out h := by
    obtain ⟨_, _, _, _, hcl, _⟩ := h
    obtain ⟨nfs, hn⟩ := forall2_of_exists keys fun k _ => ProfileTable.nullOk_exists (u.nullsTotal_refAt hu X) k
    obtain ⟨s, hp, hs⟩ := exists_sortedWith Value.le_totalPre (keys.zip nfs) rows
    refine ⟨s, hp, Value.le, Value.le_validCmp, nfs, hn, fun k hk hc => ?_, hs⟩
    by_cases hx : "clustered" ∈ X
    · rw [ProfileTable.refAt_allows_of_mem hx, reference_allows_clustered]; simp
    · rw [ProfileTable.refAt_allows_of_not_mem hx]; exact hcl k hk hc
  nullsSorted keys rows := ProfileTable.nullsSorted_exists (u.nullsTotal_refAt hu X) keys rows
  measure m hm J rows := Measure.allowedP_refAt_exists hu hm J rows

/-- **Every site where a `SUM` may leave its type is a source** (`TaintSources.orSums`): where the
issue analysis can list a `sumWraps`, the plan has a `SUM` of that argument among the measures the
simulation finds a value for (ruling 631, amendment D3). -/
theorem Rel.HasIssue.sumWraps_source {S : TaintSources} {cat : Catalog} {e : Expr} :
    ∀ {r : Rel} {u : Bool}, r.HasIssue cat u (.sumWraps, e) →
      ∃ m ∈ r.taintedMeasures (S.orSums true) cat, m.fn = .sum ∧ m.arg = e
  | .filter r _, _, h => h.elim (Rel.HasIssue.sumWraps_source (r := r))
      fun ⟨_, _, hp⟩ => absurd rfl (Expr.issues_ne_sumWraps hp)
  | .project r _, _, h => h.elim (Rel.HasIssue.sumWraps_source (r := r))
      fun ⟨_, _, _, _, hp⟩ => absurd rfl (Expr.issues_ne_sumWraps hp)
  | .emit r _, _, h | .fetch r _ _, _, h | .orderBy r _, _, h | .distinct r, _, h
  | .unnest r _, _, h => Rel.HasIssue.sumWraps_source (r := r) h
  | .cross _ _, _, h | .unionAll _ _, _, h => h.elim
      (fun h => (Rel.HasIssue.sumWraps_source h).imp fun _ => And.imp (List.mem_append_left _) id)
      fun h => (Rel.HasIssue.sumWraps_source h).imp fun _ => And.imp (List.mem_append_right _) id
  | .join _ _ _ _, _, h | .semi _ _ _ _, _, h => by
    rcases h with h | h | ⟨_, _, _, _, hp⟩
    · exact (Rel.HasIssue.sumWraps_source h).imp fun _ => And.imp (List.mem_append_left _) id
    · exact (Rel.HasIssue.sumWraps_source h).imp fun _ => And.imp (List.mem_append_right _) id
    · exact absurd rfl (Expr.issues_ne_sumWraps hp)
  | .window _ _ _ fns, _, h => by
    rcases h with h | h
    · exact (Rel.HasIssue.sumWraps_source h).imp fun _ => And.imp (List.mem_append_left _) id
    obtain ⟨m, hm, _, -, ⟨hf, hp, -⟩ | ⟨hp, -⟩ | ⟨hp, -⟩⟩ := h.rows
    · obtain ⟨f, hfm, hfa⟩ := List.mem_filterMap.mp hm
      refine ⟨m, List.mem_append_right _ (List.mem_filterMap.mpr ⟨f, hfm, ?_⟩), hf,
        (congrArg Prod.snd hp).symm⟩
      cases f <;> simp_all [WinFn.tainted, TaintSources.orSums]
    · cases hp
    · cases hp
  | .aggregate _ _ _, _, h => by
    rcases h with h | ⟨_, _, _, _, hp⟩ | ⟨m, hm, hf, hp, -⟩ | ⟨_, _, hp, -⟩ | ⟨_, _, hp, -⟩
    · exact (Rel.HasIssue.sumWraps_source h).imp fun _ => And.imp (List.mem_append_left _) id
    · exact absurd rfl (Expr.issues_ne_sumWraps hp)
    · exact ⟨m, List.mem_append_right _ (List.mem_filter.mpr
        ⟨hm, by simp [Measure.tainted, TaintSources.orSums, hf]⟩), hf, (congrArg Prod.snd hp).symm⟩
    · cases hp
    · cases hp

end Substrait
