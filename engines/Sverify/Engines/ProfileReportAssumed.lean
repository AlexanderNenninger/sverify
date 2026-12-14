import Sverify.Engines.ProfileReportCases
import Sverify.Analysis.AllowedAnalysis

/-!
# Assumed issues under an engine's profile (#2545, rulings 309 S3 and 341)

A1 (`Rel.not_hitsAll_of_noIssues`) absorbs an issue option where the issue
analysis reports no issue at all. A plan whose only possible issues are
assumed ones (`Issue.assumed`: a `SUM` that leaves its type, an operation on
finite doubles that gives `±∞`) is verified PROVED_WITH_CHECKS: the job checks
those issues on the data before it uses the result (`Rel.AssumedHold`,
`assumed_check`). Ruling 309 S3 counts them as unreached under the same
preconditions, and ruling 341 states it as a sibling of
`contract_sound_profile` with the precondition as a hypothesis.

* `Rel.hasIssue_of_hitsAll`: on a plan without choices (`Rel.detPlan`), every
  result the reference allows is a permutation of `Rel.eval`'s
  (`Rel.allowed_perm_eval`), so a call in an issue option's scope on one of
  them is an issue `Rel.HasIssue` reports on `Rel.eval`, the predicate the
  assumed check reads.
* `Rel.not_hitsAll_of_assumed`: where every issue the analysis reports is
  assumed and none occurs on the data (`Rel.AssumedHold`), no call is in an
  issue option's scope.
* `contract_sound_profile_assumed` and `keys_sound_profile_assumed`: the
  verdict under the engine's profile where the decision may also use that
  absorber (`Absorbers.basisAssumed`).
-/

namespace Substrait
open Functions (Ctor)

variable [Boxes.Ambient]

/-- A group of a permutation's aggregate is a permutation of a group of the
original's. -/
theorem aggGroups_perm {gs : List Expr} {i j : Relation} (hp : i.Perm j) {grp : Relation}
    (h : grp ∈ aggGroups gs i) : ∃ grp' ∈ aggGroups gs j, grp.Perm grp' := by
  unfold aggGroups at h ⊢
  split
  · next hg =>
    simp only [hg, ↓reduceIte, List.mem_singleton] at h
    subst h
    exact ⟨j, List.mem_singleton_self _, hp⟩
  · next hg =>
    simp only [hg, Bool.false_eq_true, ↓reduceIte, List.mem_map, distinctRows] at h
    obtain ⟨k, hk, rfl⟩ := h
    have hkj : k ∈ j.map (groupKey gs) := (hp.map _).mem_iff.mp (canonReps_sub hk)
    refine ⟨groupRows gs j k, List.mem_map.mpr ⟨_, classRep_mem_canonReps hkj, ?_⟩, hp.filter _⟩
    unfold groupRows
    rw [classRep_canon (c := Row.canon) (le := Row.leRaw) (j.map (groupKey gs)) k]

/-- The input of a plan without choices under a `FETCH` has none either. -/
theorem Rel.detPlan_fetch {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
    {K : TableCond} {r : Rel} {off : Nat} {cnt : Option Nat}
    (h : (Rel.fetch r off cnt).detPlan cat A F K = true) : r.detPlan cat A F K = true := by
  cases r <;> simp_all [Rel.detPlan]

section
variable {cat : Catalog} (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
  (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
  (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
include hcat hA hF hK

/-- A row of a result the reference allows for a plan without choices is one of
`Rel.eval`'s. -/
theorem Rel.mem_eval_of_allowed {r : Rel} (hwf : r.WF cat) (hd : r.detPlan cat A F K = true)
    {i : Relation} (hi : r.Allowed cat i) {row : Row} (h : row ∈ i) : row ∈ r.eval cat :=
  (Rel.allowed_perm_eval hcat hA hF hK hwf hd hi).mem_iff.mp h

/-- **A1's mapping on `Rel.eval`** (ruling 341): on a plan without choices, a
call or aggregate of an absorbable plan in the scope of an issue option is an
issue `Rel.HasIssue` reports. -/
theorem Rel.hasIssue_of_hitsAll {os : List String} (hos : ∀ o ∈ os, o ∈ issueOptions) :
    ∀ (u : Bool) {r : Rel}, r.WF cat → r.detPlan cat A F K = true → r.looseSub = true →
      r.issueAbsorbs os = true → r.HitsAll cat os → ∃ p, r.HasIssue cat u p
  | _, .read _, _, _, _, _, h | _, .values _ _, _, _, _, _, h => h.elim
  | _, .unnest _ _, _, _, hl, _, _ => by simp [Rel.looseSub] at hl
  | u, .distinct r, hwf, hd, hl, hab, h => by
    simp only [Rel.detPlan, Bool.and_eq_true] at hd
    exact hasIssue_of_hitsAll hos u (r := r) hwf hd.1 hl hab h
  | _, .filter r c, hwf, hd, hl, hab, h => by
    rcases h with h | ⟨i, hi, row, hrow, hh⟩
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos true (r := r) hwf.1 hd hl hab h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      exact ⟨p, .inr ⟨row, Rel.mem_loose (r := r) hl row
        (Rel.mem_eval_of_allowed hcat hA hF hK hwf.1 hd hi hrow), hp⟩⟩
  | u, .project r es, hwf, hd, hl, hab, h => by
    rcases h with h | ⟨i, hi, row, hrow, e, he, hh⟩
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos u (r := r) hwf.1 hd hl hab h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      exact ⟨p, .inr ⟨row, Rel.mem_loose_if (r := r) hl u
        (Rel.mem_eval_of_allowed hcat hA hF hK hwf.1 hd hi hrow), e, he, hp⟩⟩
  | u, .emit r _, hwf, hd, hl, hab, h | u, .orderBy r _, hwf, hd, hl, hab, h =>
    hasIssue_of_hitsAll hos u (r := r) hwf.1 hd hl hab h
  | u, .fetch r _ _, hwf, hd, hl, hab, h =>
    hasIssue_of_hitsAll hos u (r := r) hwf (Rel.detPlan_fetch hd) hl hab h
  | u, .cross a b, hwf, hd, hl, hab, h => by
    simp only [Rel.detPlan, Rel.looseSub, Rel.issueAbsorbs, Bool.and_eq_true] at hd hl hab
    rcases h with h | h
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos u (r := a) hwf.1 hd.1 hl.1 hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos u (r := b) hwf.2 hd.2 hl.2 hab.2 h
      exact ⟨p, .inr hp⟩
  | u, .unionAll a b, hwf, hd, hl, hab, h => by
    simp only [Rel.detPlan, Rel.looseSub, Rel.issueAbsorbs, Bool.and_eq_true] at hd hl hab
    rcases h with h | h
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos u (r := a) hwf.1 hd.1 hl.1 hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos u (r := b) hwf.2.1 hd.2 hl.2 hab.2 h
      exact ⟨p, .inr hp⟩
  | _, .join a b ty on, hwf, hd, hl, hab, h => by
    simp only [Rel.detPlan, Rel.issueAbsorbs, Bool.and_eq_true] at hd hab
    have hlab : a.looseSub = true ∧ b.looseSub = true := by
      simp only [Rel.looseSub, Bool.and_eq_true] at hl; exact hl
    rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos true (r := a) hwf.1 hd.1 hlab.1 hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos true (r := b) hwf.2.1 hd.2 hlab.2 hab.2 h
      exact ⟨p, .inr (.inl hp)⟩
    · obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      exact ⟨p, .inr (.inr ⟨xr, Rel.mem_loose hlab.1 xr
        (Rel.mem_eval_of_allowed hcat hA hF hK hwf.1 hd.1 hx hxr), yr, Rel.mem_loose hlab.2 yr
        (Rel.mem_eval_of_allowed hcat hA hF hK hwf.2.1 hd.2 hy hyr), hp⟩)⟩
  | _, .semi a b _ on, hwf, hd, hl, hab, h => by
    simp only [Rel.detPlan, Rel.looseSub, Rel.issueAbsorbs, Bool.and_eq_true] at hd hl hab
    rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos true (r := a) hwf.1 hd.1 hl.1 hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos true (r := b) hwf.2.1 hd.2 hl.2 hab.2 h
      exact ⟨p, .inr (.inl hp)⟩
    · obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      exact ⟨p, .inr (.inr ⟨xr, Rel.mem_loose hl.1 xr
        (Rel.mem_eval_of_allowed hcat hA hF hK hwf.1 hd.1 hx hxr), yr, Rel.mem_loose hl.2 yr
        (Rel.mem_eval_of_allowed hcat hA hF hK hwf.2.1 hd.2 hy hyr), hp⟩)⟩
  | u, .window r _ _ fns, hwf, hd, hl, hab, h => by
    simp only [Rel.detPlan, Rel.issueAbsorbs, Bool.and_eq_true, List.all_eq_true] at hd hab
    rcases h with h | ⟨i, -, m, hm, s, -, ⟨rw, hr, gos, hg, o, ho, hoos, -⟩⟩
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos u (r := r) hwf.1 hd.1.1 hl hab.1 h
      exact ⟨p, .inl hp⟩
    · have := hab.2 m hm o (by rw [AggFn.groupOptions_eq hr hg]; exact ho)
      simp at this
      exact absurd hoos this
  | u, .aggregate r gs ms, hwf, hd, hl, hab, h => by
    simp only [Rel.detPlan, Rel.issueAbsorbs, Bool.and_eq_true, List.all_eq_true] at hd hab
    have hdr := hd.1.1.1
    rcases h with h | ⟨i, hi, ⟨row, hrow, e, he, hh⟩ | ⟨m, hm, s, ⟨grp, hgrp, hp⟩, hh⟩⟩
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos u (r := r) hwf.1 hdr hl hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      exact ⟨p, .inr (.inl ⟨row, Rel.mem_loose_if (r := r) hl u
        (Rel.mem_eval_of_allowed hcat hA hF hK hwf.1 hdr hi hrow), e, he, hp⟩)⟩
    · obtain ⟨grp', hgrp', hpg⟩ :=
        aggGroups_perm (Rel.allowed_perm_eval hcat hA hF hK hwf.1 hdr hi) hgrp
      rcases Measure.issue_of_scope (hab.2 m hm) (hp.trans hpg) hh with ⟨hs, hok⟩ | hn
      · exact ⟨_, .inr (.inr (.inl ⟨m, hm, hs, rfl, grp', hgrp', hok⟩))⟩
      · exact ⟨_, .inr (.inr (.inr (.inl ⟨m, hm, rfl, grp', hgrp', hn⟩)))⟩

/-- **A1 over assumed issues** (ruling 341): where every issue the analysis
reports is assumed and none occurs on the data (`Rel.AssumedHold`), no call of
an absorbable plan without choices is in an issue option's scope on any
reference result. -/
theorem Rel.not_hitsAll_of_assumed {T : WindowKeys} (hT : T.SoundAll cat) {os : List String}
    (hos : ∀ o ∈ os, o ∈ issueOptions) {r : Rel} (hwf : r.WF cat) (hsm : r.SmallAll cat)
    (hd : r.detPlan cat A F K = true) (hl : r.looseSub = true) (hab : r.issueAbsorbs os = true)
    (hm : (r.mayIssues cat A F T false).all (·.1.assumed) = true) (hok : r.AssumedHold cat) :
    ¬r.HitsAll cat os := fun h => by
  obtain ⟨p, hp⟩ := Rel.hasIssue_of_hitsAll hcat hA hF hK hos false hwf hd hl hab h
  exact Rel.noIssue_of_assumedHold hcat hA hF hT hwf hsm.small hm hok p hp

end

/-! ## The decision -/

/-- **The assumed absorber** (ruling 341): an issue option is open, every
issue the analysis reports is assumed, the plan has no choices (`Rel.detPlan`
on the tables' keys `K`), keeps its rows under `loose`, and maps each open
issue option of its aggregates onto the issue analysis. -/
def Rel.assumedAbsorbs (r : Rel) (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (K : TableCond) (os : List String) : Bool :=
  os.any (· ∈ issueOptions) && (r.mayIssues cat A F T false).all (·.1.assumed) &&
    r.detPlan cat A F K && r.looseSub && r.issueAbsorbs (os.filter (· ∈ issueOptions))

theorem Rel.assumedAbsorbs_detPlan {r : Rel} {cat : Catalog} {A : String → List AVal}
    {F : String → List Fact} {T : WindowKeys} {K : TableCond} {os : List String}
    (h : r.assumedAbsorbs cat A F T K os = true) : r.detPlan cat A F K = true := by
  simp only [Rel.assumedAbsorbs, Bool.and_eq_true] at h
  exact h.1.1.2

/-- The basis of an option the assumed absorber leaves unreached: the verdict
rests on the job's check of the assumed issues. -/
def assumedBasis : String := "unreached: issue (assumed, checked on the data)"

/-- `Absorbers.basis`, or the assumed absorber's where `assumed` holds and the
option is an issue option. -/
def Absorbers.basisAssumed (a : Absorbers) (assumed : Bool) (o : String) : Option String :=
  match a.basis o with
  | some b => some b
  | none => if assumed && o ∈ issueOptions then some assumedBasis else none

/-- `Absorbers.readBasis` with the assumed absorber: none at an option the
model does not read the engine's table at (ruling 289 N2). -/
def Absorbers.readBasisAssumed (a : Absorbers) (u : ProfileTable) (assumed : Bool) (g o : String) :
    Option String :=
  if u.unmodelled.contains (g, o) then none else a.basisAssumed assumed o

section
variable {cat : Catalog} (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
  (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
  (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
include hcat hA hF hK

/-- **The decision with the assumed absorber is sound** where no assumed issue
occurs on the data (`Rel.AssumedHold`). -/
theorem Rel.allowed_of_basisAssumed {T : WindowKeys} (hT : T.SoundAll cat)
    {tk : String → List Kind} (hk : cat.HasKinds tk) {u : ProfileTable} {r : Rel}
    (hwf : r.WF cat) (hsm : r.SmallAll cat) (hok : r.AssumedHold cat)
    (hb : (r.untransferred u).all (fun o => ((r.absorbers cat A F T tk (r.untransferred u)).basisAssumed
      (r.assumedAbsorbs cat A F T K (r.untransferred u)) o).isSome) = true)
    {out : Relation} (h : r.AllowedP u cat out) : r.Allowed cat out := by
  let os := r.untransferred u
  let x := if r.assumedAbsorbs cat A F T K os then os.filter (· ∈ issueOptions) else []
  refine Rel.allowed_of_basisWith hcat hA hF hT hk hwf hsm (extra := x) (fun o ho => ?_) ?_ ?_ h
  · simp only [x] at ho; split at ho <;> simp_all
  · simp only [x]
    split
    · next ha =>
      simp only [Rel.assumedAbsorbs, Bool.and_eq_true] at ha
      obtain ⟨⟨⟨⟨-, hm⟩, hd⟩, hl⟩, hab⟩ := ha
      exact Rel.not_hitsAll_of_assumed hcat hA hF hK hT
        (fun o ho => by simpa using (List.mem_filter.mp ho).2) hwf hsm hd hl hab hm hok
    · exact Rel.not_hitsAll_nil
  · refine List.all_eq_true.mpr fun o ho => ?_
    have hs := List.all_eq_true.mp hb o ho
    simp only [Absorbers.basisAssumed] at hs
    split at hs
    · next hb' => simp [hb']
    · split at hs
      · next hc =>
        simp only [Bool.and_eq_true, decide_eq_true_eq] at hc
        simp [x, os, hc.1, ho, hc.2]
      · simp at hs

/-- **The contract under an engine's profile, with checks** (ruling 341): as
`contract_sound_profile`, where the decision may also use the assumed absorber,
on data on which no assumed issue occurs (`Rel.AssumedHold`), which the job
checks before it uses the result (PROVED_WITH_CHECKS). Where the decision uses
the assumed absorber, the plan has no choices: `hb` decides `Rel.detPlan`
(`Rel.assumedAbsorbs_detPlan`). -/
theorem contract_sound_profile_assumed {S : String → List AVal}
    {pre : String → List Expr} {T : Rel} {es : List Expr} {mp : List Nat}
    (hS : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (S t) row)
    (hpre : ∀ t, ∀ row ∈ (cat t).rows, ∀ e ∈ pre t, (e.eval row).isTrue = true)
    (hT : T.WF cat) {q : Obs} {ctx : ObsCtx} (hq : q.rows = .multiset)
    (hsafe : T.FloatOpenSafe q ctx cat) {sh : Nat → Option Shift}
    (hsh : ∀ i s, sh i = some s → s.Sound q ctx i)
    (hrob : ∀ j ∈ mp, (postExpr (T.arity cat) es j).robustB q ctx sh = true)
    (hQ : (Rel.emit (.project T (es.map (·.narrow sh))) mp).WF cat) {W : WindowKeys}
    (hW : W.SoundAll cat)
    (hproved : ((Rel.emit (.project T (es.map (·.narrow sh))) mp).aeval cat
      (fun t => tableEnv (S t) (pre t)) (fun t => (pre t).flatMap Expr.factsOf) W).all
        AVal.certainlyTrue = true)
    {T' : WindowKeys} (hT' : T'.SoundAll cat)
    {tk : String → List Kind} (hk : cat.HasKinds tk) (hsm : T.SmallAll cat)
    (hok : T.AssumedHold cat) {u : ProfileTable}
    (hb : (T.untransferred u).all (fun o => ((T.absorbers cat A F T' tk (T.untransferred u)).basisAssumed
      (T.assumedAbsorbs cat A F T' K (T.untransferred u)) o).isSome) = true)
    {t : Relation} (ht : T.AllowedP u cat t) :
    ∀ row ∈ (t.map fun row => row ++ es.map (·.eval row)).map (fun row => mp.map (row.getD · .null)),
      ∀ v ∈ row, v = .bool true :=
  contract_sound_allowed hcat hS hpre hT hq hsafe hsh hrob hQ hW hproved
    ⟨_, ⟨t, Rel.allowed_of_basisAssumed hcat hA hF hK hT' hk hT hsm hok hb ht, rfl⟩, rfl⟩

/-- **Keys under an engine's profile, with checks** (ruling 341): as
`keys_sound_profile`, with the assumed absorber's hypotheses. -/
theorem keys_sound_profile_assumed {Kc : TableCond} (hKc : Kc.Hold cat)
    {T' : WindowKeys} (hT' : T'.SoundAll cat) {tk : String → List Kind} (hk : cat.HasKinds tk)
    {u : ProfileTable} {r : Rel} (hwf : r.WF cat) (hsm : r.SmallAll cat) (hc : r.closedB = true)
    (hok : r.AssumedHold cat)
    (hb : (r.untransferred u).all (fun o => ((r.absorbers cat A F T' tk (r.untransferred u)).basisAssumed
      (r.assumedAbsorbs cat A F T' K (r.untransferred u)) o).isSome) = true)
    {out : Relation} (h : r.AllowedP u cat out) : ∀ k ∈ r.keys cat A F Kc, KeyOn k out :=
  fun k hkey => Rel.keys_sound_all hcat hA hF hKc hwf k hkey
    (Rel.allowed_orderAllowed hc (Rel.allowed_of_basisAssumed hcat hA hF hK hT' hk hwf hsm hok hb h))

end

end Substrait
