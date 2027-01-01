import Sverify.Engines.ProfileReportCases
import Sverify.Analysis.AllowedAnalysis
import Sverify.Analysis.Rows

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

/-- **A call in scope depends only on the columns the expression reads.** -/
theorem Expr.hits_congr_cols {bad : CallPred} :
    ∀ (e : Expr) {r r' : Row}, (∀ i ∈ e.cols, r.getD i .null = r'.getD i .null) →
      (e.Hits bad r ↔ e.Hits bad r')
  | .lit _, _, _, _ | .field _, _, _, _ => Iff.rfl
  | .un f a, r, r', h => by
    simp only [Expr.Hits, Expr.hits_congr_cols a h, Expr.eval_congr_cols a h]
  | .bin f a b, r, r', h => by
    simp only [Expr.cols, List.mem_append] at h
    simp only [Expr.Hits, Expr.hits_congr_cols a fun i hi => h i (.inl hi),
      Expr.hits_congr_cols b fun i hi => h i (.inr hi),
      Expr.eval_congr_cols a fun i hi => h i (.inl hi),
      Expr.eval_congr_cols b fun i hi => h i (.inr hi)]
  | .ifThen c t e, r, r', h => by
    simp only [Expr.cols, List.mem_append] at h
    simp only [Expr.Hits, Expr.hits_congr_cols c fun i hi => h i (.inl (.inl hi)),
      Expr.hits_congr_cols t fun i hi => h i (.inl (.inr hi)),
      Expr.hits_congr_cols e fun i hi => h i (.inr hi),
      Expr.eval_congr_cols c fun i hi => h i (.inl (.inl hi))]
  | .hof _ l b, r, r', h => by
    simp only [Expr.cols, List.mem_append, List.mem_filterMap] at h
    simp only [Expr.Hits, Expr.hits_congr_cols l fun i hi => h i (.inl hi),
      Expr.eval_congr_cols l fun i hi => h i (.inl hi)]
    refine or_congr Iff.rfl (exists_congr fun x => and_congr Iff.rfl
      (Expr.hits_congr_cols b fun i hi => ?_))
    cases i with
    | zero => rfl
    | succ i => exact h i (.inr ⟨i + 1, hi, by simp⟩)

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

/-- **A1's mapping at a credited as-of site** (#4675, ruling 488 C): a call in
an issue option's scope on rows the reference allows at a layer of the site
is one on rows `Rel.eval` gives there, which agree on the columns it reads. -/
theorem Rel.asofCredit_hasIssue {os : List String} (hos : ∀ o ∈ os, o ∈ issueOptions) (u : Bool)
    {l : Rel} {lsort : List SortKey} {les : List Expr} {lm : List Nat} {rt : Rel} {ty : JoinType}
    {on : Expr} {c : Nat} {kk : SortKey} {ps : List Expr} {em : List Nat} {cond : Expr}
    {m : List Nat}
    (hwf : (Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m).WF cat)
    (hc : Rel.asofCredit cat A F K (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m = true)
    (hdl : l.detPlan cat A F K = true) (hdr : rt.detPlan cat A F K = true)
    (hls : (Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m).looseSub = true)
    (ihl : l.HitsAll cat (InScope os) → ∃ p, l.HasIssue cat true p)
    (ihr : rt.HitsAll cat (InScope os) → ∃ p, rt.HasIssue cat true p)
    (h : (Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m).HitsAll cat (InScope os)) :
    ∃ p, (Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m).HasIssue cat u p := by
  obtain ⟨h0, hfree, hcl, hon, -, hcond, -, hles, hps⟩ := Rel.asofCredit_facts hc
  obtain ⟨hwfl, hwfr⟩ := Rel.asofChain_wf hwf.1
  have hl : ∀ {x}, l.Allowed cat x → x.Perm (l.eval cat) := fun hx =>
    Rel.allowed_perm_eval hcat hA hF hK hwfl hdl hx
  have hr : ∀ {y}, rt.Allowed cat y → y.Perm (rt.eval cat) := fun hy =>
    Rel.allowed_perm_eval hcat hA hF hK hwfr hdr hy
  have hlr : l.looseSub = true ∧ rt.looseSub = true := by
    simpa only [Rel.looseSub, Bool.and_eq_true] using hls
  have hW1s : (Rel.window l [] lsort [.rowNumber]).looseSub = true := hlr.1
  have hE1s : (Rel.emit (.project (.window l [] lsort [.rowNumber]) les) lm).looseSub = true :=
    hlr.1
  have hWs : (Rel.window (.join (.emit (.project (.window l [] lsort [.rowNumber]) les) lm)
      rt ty on) [c] [kk] [.rowNumber]).looseSub = true := hls
  have hXs : (Rel.emit (.project (.window (.join (.emit (.project (.window l [] lsort
      [.rowNumber]) les) lm) rt ty on) [c] [kk] [.rowNumber]) ps) em).looseSub = true := hls
  -- The filter's condition reads no column the number reaches.
  rcases h with h | ⟨i, hi, row, hrow, hh⟩
  rotate_left
  · obtain ⟨row', hrow', hag⟩ := Rel.asofX_agree hcat hA hF hK hwf hc hl hr hi hrow
    obtain ⟨p, hp⟩ := Expr.issues_of_hits hos
      ((Expr.hits_congr_cols cond fun j hj => hag j (hcond j hj)).mp hh)
    exact ⟨p, .inr ⟨row', Rel.mem_loose hXs row' hrow', hp⟩⟩
  -- The projection `ps`: the bare number, which calls nothing, or none of it.
  rcases h with h | ⟨i, hi, row, hrow, e, he, hh⟩
  rotate_left
  · obtain ⟨row', hrow', -, v, rfl⟩ := Rel.asofW_agree hcat hA hF hK hwf hc hl hr hi hrow
    by_cases hce : c ∈ e.cols
    · obtain rfl := hps e he hce
      exact False.elim hh
    · obtain ⟨p, hp⟩ := Expr.issues_of_hits hos
        ((Expr.hits_congr_cols e fun j hj => getD_set_ne (by rintro rfl; exact hce hj)).mp hh)
      exact ⟨p, .inl (.inr ⟨row', Rel.mem_loose_if hWs true hrow', e, he, hp⟩)⟩
  -- The ranking computes no aggregate.
  rcases h with h | ⟨-, -, _, _, _, hmm, -⟩
  rotate_left
  · simp at hmm
  -- The join: its left rows, its right rows or its condition.
  rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
  · rcases h with h | ⟨i, hi, row, hrow, e, he, hh⟩
    · rcases h with h | ⟨-, -, _, _, _, hmm, -⟩
      · obtain ⟨p, hp⟩ := ihl h
        exact ⟨p, .inl (.inl (.inl (.inl (.inl (.inl hp)))))⟩
      · simp at hmm
    · -- The numbered rows' projection `les`: the number alone, or none of it.
      obtain ⟨⟨r1, hr1, hag1⟩, r2, hr2, hag2⟩ := Rel.asofW1_agree hcat hwfl hl hi hrow
      by_cases hn : l.arity cat ∈ e.cols
      · obtain ⟨p, hp⟩ := Expr.issues_of_hits hos ((Expr.hits_congr_cols e (r' := r2) fun j hj => by
          rw [hles e he hn j hj]; exact hag2).mp hh)
        exact ⟨p, .inl (.inl (.inl (.inl (.inr ⟨r2, Rel.mem_loose_if hW1s true hr2, e, he,
          hp⟩))))⟩
      · obtain ⟨p, hp⟩ := Expr.issues_of_hits hos ((Expr.hits_congr_cols e fun j hj =>
          hag1 j (by rintro rfl; exact hn hj)).mp hh)
        exact ⟨p, .inl (.inl (.inl (.inl (.inr ⟨r1, Rel.mem_loose_if hW1s true hr1, e, he,
          hp⟩))))⟩
  · obtain ⟨p, hp⟩ := ihr h
    exact ⟨p, .inl (.inl (.inl (.inr (.inl hp))))⟩
  · -- The join's condition reads no number.
    obtain ⟨xr', hxr', hxl, v, rfl⟩ := Rel.asofE1_agree hcat hwfl h0 hfree hl hx hxr
    have hcx : c < xr'.length := by rw [hxl]; exact hcl
    obtain ⟨p, hp⟩ := Expr.issues_of_hits hos ((Expr.hits_congr_cols on (r' := xr' ++ yr) fun j hj => by
      rw [← List.set_append_left _ _ hcx]
      exact getD_set_ne (by rintro rfl; exact hon hj)).mp hh)
    exact ⟨p, .inl (.inl (.inl (.inr (.inr ⟨xr', Rel.mem_loose hE1s xr' hxr', yr,
      Rel.mem_loose hlr.2 yr ((hr hy).mem_iff.mp hyr), hp⟩))))⟩

/-- **A1's mapping on `Rel.eval`** (ruling 341): on a plan without choices, a
call or aggregate of an absorbable plan in the scope of an issue option is an
issue `Rel.HasIssue` reports. -/
theorem Rel.hasIssue_of_hitsAll {os : List String} (hos : ∀ o ∈ os, o ∈ issueOptions) :
    ∀ (u : Bool) {r : Rel}, r.WF cat → r.detPlan cat A F K = true → r.looseSub = true →
      r.issueAbsorbs os = true → r.HitsAll cat (InScope os) → ∃ p, r.HasIssue cat u p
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
  | u, .emit r m, hwf, hd, hl, hab, h => by
    rw [Rel.detPlan_emit, Bool.or_eq_true] at hd
    rcases hd with hd | hd
    · exact hasIssue_of_hitsAll hos u (r := r) hwf.1 hd hl hab h
    · -- A credited as-of site (#4675): its inputs by this induction, its
      -- layers by agreement with `Rel.eval`'s rows.
      obtain ⟨l, lsort, les, lm, rt, ty, on, c, kk, ps, em, cond, rfl, hc, hdl, hdr⟩ :=
        Rel.asofDet_spec hd
      have hs := Rel.sizeOf_lt_asofChain l lsort les lm rt ty on c kk ps em cond m
      have hwlr := Rel.asofChain_wf hwf.1
      have hlr : l.looseSub = true ∧ rt.looseSub = true := by
        simpa only [Rel.looseSub, Bool.and_eq_true] using hl
      have hab' := hab
      simp only [Rel.issueAbsorbs, Bool.and_eq_true] at hab'
      exact Rel.asofCredit_hasIssue hcat hA hF hK hos u hwf hc hdl hdr hl
        (hasIssue_of_hitsAll hos true (r := l) hwlr.1 hdl hlr.1 hab'.1.1.1)
        (hasIssue_of_hitsAll hos true (r := rt) hwlr.2 hdr hlr.2 hab'.1.2) h
  | u, .orderBy r _, hwf, hd, hl, hab, h =>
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
    rcases h with h | ⟨i, hi, hw⟩
    · obtain ⟨p, hp⟩ := hasIssue_of_hitsAll hos u (r := r) hwf.1 hd.1.1 hl hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨m, hm, s, ⟨hs, hlen⟩, hh⟩ := hw.rows
      have hpe := Rel.allowed_perm_eval hcat hA hF hK hwf.1 hd.1.1 hi
      have hs' := fun y hy => hpe.mem_iff.mp (hs y hy)
      rcases Measure.issue_of_scope (hab.2 m hm) (.refl s) hh with ⟨hsum, hok⟩ | hn
      · exact ⟨_, .inr (.inl ⟨m, hm, hsum, rfl, s, hs', hpe.length_eq ▸ hlen, hok⟩)⟩
      · exact ⟨_, .inr (.inr (.inl ⟨m, hm, rfl, s, hs', hn⟩))⟩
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
termination_by _ r => sizeOf r

/-- **A1 over assumed issues** (ruling 341): where every issue that may happen
while the `SUM`s fit (`Rel.mayIssuesFit`) is assumed and none occurs on the data (`Rel.AssumedHold`), no call of
an absorbable plan without choices is in an issue option's scope on any
reference result. -/
theorem Rel.not_hitsAll_of_assumed {T : WindowKeys} (hT : T.SoundAll cat) {os : List String}
    (hos : ∀ o ∈ os, o ∈ issueOptions) {r : Rel} (hwf : r.WF cat) (hsm : r.SmallAll cat)
    (hd : r.detPlan cat A F K = true) (hl : r.looseSub = true) (hab : r.issueAbsorbs os = true)
    (hm : (r.mayIssuesFit cat A F T).all (·.1.assumed) = true) (hok : r.AssumedHold cat) :
    ¬r.HitsAll cat (InScope os) := fun h => by
  obtain ⟨p, hp⟩ := Rel.hasIssue_of_hitsAll hcat hA hF hK hos false hwf hd hl hab h
  exact Rel.noIssue_of_assumedHold hcat hA hF hT hwf hsm.small hm hok p hp

end

/-! ## The decision -/

/-- Does no window aggregate of the plan read an option of `os`? For a window, `Rel.AssumedHold` speaks
of every list of the input's rows, repeats included, and the job checks the sums of the real frames:
of `2⁶²` and `2⁶² - 1` the sum fits, and of `2⁶²` twice it doesn't. So an assumed issue of a window's
`SUM` leaves its option open.

This is about the window's own options, and not about the whole premise. Where the profile closes
them, as Spark's does `overflow`, a plan that rests on another assumed issue still takes
`Rel.AssumedHold` of the window's sum too. That part stands on the run's check and on tests (ruling
684, amendment H) until a theorem speaks of the real frames (#6960). -/
def Rel.windowsApart (os : List String) : Rel → Bool
  | .read _ | .values _ _ => true
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ | .aggregate r _ _ => r.windowsApart os
  | .window r _ _ fns => r.windowsApart os &&
      (WinFn.aggs fns).all fun m => m.fn.groupOptions.all (!os.contains ·)
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ => a.windowsApart os && b.windowsApart os

/-- **The assumed absorber** (ruling 341): an issue option is open, every
issue that may happen while the `SUM`s fit (`Rel.mayIssuesFit`) is assumed, the plan has no choices (`Rel.detPlan`
on the tables' keys `K`), keeps its rows under `loose`, maps each open
issue option of its aggregates onto the issue analysis, and has none in a window (`Rel.windowsApart`). -/
def Rel.assumedAbsorbs (r : Rel) (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (K : TableCond) (os : List String) : Bool :=
  os.any (· ∈ issueOptions) && (r.mayIssuesFit cat A F T).all (·.1.assumed) &&
    r.detPlan cat A F K && r.looseSub &&
    (r.issueAbsorbs (os.filter (· ∈ issueOptions)) && r.windowsApart (os.filter (· ∈ issueOptions)))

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

/-- `Absorbers.readBasis` with the assumed absorber, which gives no basis at an option the
model does not read the engine's table at (ruling 289 N2). -/
def Absorbers.readBasisAssumed (a : Absorbers) (u : ProfileTable) (assumed : Bool) (g o : String) :
    Option String :=
  if u.unmodelled.contains (g, o) then a.unmodelledBasis o else a.basisAssumed assumed o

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
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (hb : (r.untransferred u).all (fun o => ((r.absorbers cat A F T tk u (r.untransferred u) caps).basisAssumed
      (r.assumedAbsorbs cat A F T K (r.untransferred u)) o).isSome) = true)
    {out : Relation} (h : r.AllowedP u cat out) : r.Allowed cat out := by
  let os := r.untransferred u
  let x := if r.assumedAbsorbs cat A F T K os then os.filter (· ∈ issueOptions) else []
  refine Rel.allowed_of_basisWith hcat hA hF hT hk hwf hsm (extra := x) (fun o ho => ?_) ?_ hcaps ?_ h
  · simp only [x] at ho; split at ho <;> simp_all
  · simp only [x]
    split
    · next ha =>
      simp only [Rel.assumedAbsorbs, Bool.and_eq_true] at ha
      obtain ⟨⟨⟨⟨-, hm⟩, hd⟩, hl⟩, hab⟩ := ha
      exact Rel.not_hitsAll_of_assumed hcat hA hF hK hT
        (fun o ho => by simpa using (List.mem_filter.mp ho).2) hwf hsm hd hl hab.1 hm hok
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
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (hb : (T.untransferred u).all (fun o => ((T.absorbers cat A F T' tk u (T.untransferred u) caps).basisAssumed
      (T.assumedAbsorbs cat A F T' K (T.untransferred u)) o).isSome) = true)
    {t : Relation} (ht : T.AllowedP u cat t) :
    ∀ row ∈ (t.map fun row => row ++ es.map (·.eval row)).map (fun row => mp.map (row.getD · .null)),
      ∀ v ∈ row, v = .bool true :=
  contract_sound_allowed hcat hS hpre hT hq hsafe hsh hrob hQ hW hproved
    ⟨_, ⟨t, Rel.allowed_of_basisAssumed hcat hA hF hK hT' hk hT hsm hok hcaps hb ht, rfl⟩, rfl⟩

/-- **Keys under an engine's profile, with checks** (ruling 341): as
`keys_sound_profile`, with the assumed absorber's hypotheses. -/
theorem keys_sound_profile_assumed {Kc : TableCond} (hKc : Kc.Hold cat)
    {T' : WindowKeys} (hT' : T'.SoundAll cat) {tk : String → List Kind} (hk : cat.HasKinds tk)
    {u : ProfileTable} {r : Rel} (hwf : r.WF cat) (hsm : r.SmallAll cat) (hc : r.closedB = true)
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (hok : r.AssumedHold cat)
    (hb : (r.untransferred u).all (fun o => ((r.absorbers cat A F T' tk u (r.untransferred u) caps).basisAssumed
      (r.assumedAbsorbs cat A F T' K (r.untransferred u)) o).isSome) = true)
    {out : Relation} (h : r.AllowedP u cat out) :
    ∀ k ∈ (r.capReads caps).keys cat A F Kc, KeyOn k out :=
  fun k hkey => Rel.keys_sound_all hcat hA hF hKc (Rel.capReads_wf hwf) k hkey
    (Rel.orderAllowed_capReads hcaps (Rel.allowed_orderAllowed hc
      (Rel.allowed_of_basisAssumed hcat hA hF hK hT' hk hwf hsm hok hcaps hb h)))

end

/-! A window's `SUM` is apart (ruling 684, amendment G): each frame of `2⁶²` and `2⁶² - 1` has a sum
that fits, and `2⁶²` twice is a list of the same rows whose sum doesn't. Where `overflow` is the only
open option, a grouped `SUM` has the assumed basis and a window's has none, on every frame, also below
another operator. -/
#guard letI := Boxes.Ambient.none
  let m : Measure := { fn := .sum, arg := .field 0 }
  let credit (r : Rel) : Bool := r.assumedAbsorbs (fun _ => ⟨1, []⟩) (fun _ => []) (fun _ => [])
    WindowKeys.none ⟨fun _ => [], fun _ => []⟩ ["overflow"]
  let t : Rel := .read "t"
  let windows : List Rel := [.all, ⟨true, .unboundedPreceding, .preceding 0⟩].map fun fr =>
    .window t [0] [] [.agg m [] fr]
  m.sumOk (2 ^ 62 + (2 ^ 62 - 1)) && !m.sumOk (2 ^ 62 + 2 ^ 62) &&
    credit (.aggregate t [] [m]) && windows.all fun r => !credit r && !credit (.filter r (.lit (.bool true))) &&
      -- Nothing else withholds it.
      r.detPlan (fun _ => ⟨1, []⟩) (fun _ => []) (fun _ => []) ⟨fun _ => [], fun _ => []⟩ &&
      r.looseSub && r.issueAbsorbs ["overflow"]

end Substrait
