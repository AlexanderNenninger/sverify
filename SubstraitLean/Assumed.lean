import Sverify.Analysis.AssumedCheckSound
import SubstraitLean.Statements

/-!
# The assumed check beside the run (#4641, ruling 482, T7)

A report that is PROVED_WITH_CHECKS rests on its assumed issues not
occurring on the data (`Rel.AssumedHold`): no `SUM` leaves its type, and no
operation on finite doubles gives `±∞`. The job checks them with the plan
the report gives (`assumedCheck`, `Request.assumedCheckJson`), whose one row
has a flag per site. `assumedCheck_sound` speaks of the reference
evaluator's one result of that plan, and an engine runs the check as its own
statement, beside the run, so the check's result is one the reference
allows, not necessarily `Rel.eval`'s.

* `Rel.allowed_pair_perm`: two results the reference allows for a plan
  without choices (`Rel.detPlan`) are permutations of each other. The check
  and the reference evaluator then see the same rows.
* `Rel.assumedHold_of_check`: where the check of the issues `ps` gives no
  `1`, every assumed issue the plan may raise is among `ps`, and each
  assumed one of `ps` is an overflow to `±∞` outside a measure's argument,
  the assumptions hold.
* `assumed_pass_reference`: the request-level form under the reference,
  where the report lists every issue the plan may raise
  (`check_issues_sound`). This is the premise `contract_sound_profile_assumed`
  takes (`hok`).

Not here: the checker's field that decides the check may run as its own
statement (D3, `assumed_check.standalone`), and the form over each site's own
choice (ruling 482 amendment A, `assumed_pass_determined`), which needs a
choice-indexed `Rel.HasIssue` and is left after 1.0 (amendment Q).
-/

namespace Substrait

variable [Boxes.Ambient]

/-- **Two results of a plan without choices are permutations** (T7): where
`r` has no choice (`Rel.detPlan`), every result the reference allows is
`Rel.eval`'s up to row order (`Rel.allowed_perm_eval`), so any two are. -/
theorem Rel.allowed_pair_perm {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact} (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {r : Rel} (hwf : r.WF cat) (hd : r.detPlan cat A F K = true) {u v : Relation}
    (hu : r.Allowed cat u) (hv : r.Allowed cat v) : u.Perm v :=
  (Rel.allowed_perm_eval hcat hA hF hK hwf hd hu).trans
    (Rel.allowed_perm_eval hcat hA hF hK hwf hd hv).symm

omit [Boxes.Ambient] in
/-- The sites of an issue read the catalog only through the tables' arities. -/
theorem Rel.assumedSites_congr {c cat : Catalog} (h : ∀ t, (c t).arity = (cat t).arity)
    (p : Issue × Expr) (r : Rel) (u : Bool) : r.assumedSites c p u = r.assumedSites cat p u := by
  induction r generalizing u <;> simp [Rel.assumedSites, Rel.arity_congr h, *]

omit [Boxes.Ambient] in
/-- The check of the issues reads the catalog only through the tables' arities. -/
theorem assumedCheck_congr {c cat : Catalog} (h : ∀ t, (c t).arity = (cat t).arity) (r : Rel)
    (ps : List (Issue × Expr)) : assumedCheck c r ps = assumedCheck cat r ps := by
  simp only [assumedCheck, Rel.assumedSites_congr h]

/-- **A passing check gives the assumptions** (T7): where the check of the
issues `ps` gives no `1` on the reference evaluator's result, every assumed
issue `r` may raise is among `ps`, and each assumed issue of `ps` is an
overflow to `±∞` outside a measure's argument (`assumedCheck_sound_hasIssue`
covers those), no assumed issue occurs. -/
theorem Rel.assumedHold_of_check {cat : Catalog} {r q : Rel} {ps : List (Issue × Expr)}
    {idx : List Nat} (hq : assumedCheck cat r ps = some (q, idx))
    (hpass : ∀ row ∈ q.eval cat, Value.int 1 ∉ row)
    (hcover : ∀ p, r.HasIssue cat false p → p.1.assumed = true → p ∈ ps)
    (hinf : ∀ p ∈ ps, p.1.assumed = true → p.1 = .infinite ∧ p.2 ∉ r.aggArgs) :
    r.AssumedHold cat := by
  intro p hp
  cases ha : p.1.assumed
  · rfl
  · have hps := hcover p hp ha
    obtain ⟨hi, harg⟩ := hinf p hps ha
    exact absurd hp (assumedCheck_sound_hasIssue hq hpass hps hi harg)

namespace ContractCheck

open Lean (Json)
open Parse

/-- **The assumed check, run beside the plan, gives the assumptions under the
reference** (#4641, T7, first leg). A checked request under the reference,
whose assumed issues are each an overflow to `±∞` outside a measure's
argument; its check plan `q` (`Request.assumedCheckJson`) well-formed and
without choices (`Rel.detPlan`); and some result the reference allows for
`q` with no `1`, such as an engine's run of it: then no assumed issue occurs
on the data (`Rel.AssumedHold`), the premise of `contract_sound_profile_assumed`.
The premises beside the check come from `check_issues_sound`, which gives
the report's issues their reach: the data meets the request, its bounds per
key (`rows_per`) and the size hypothesis (`Rel.Small`), and the request is
under the reference. Off the reference the report lists no scalar overflow to
`±∞` (`Request.keepIssue`), so there the check has nothing to cover and the
theorem says nothing (ruling 482, amendment Q). -/
theorem assumed_pass_reference {input : Json} {R : Request} {rep : Report} {T : Plan}
    (h : Checked input R rep T) {data : Catalog} (hD : DataMeets R data)
    (hP : ∀ t, ∀ kn ∈ R.perKeyOf t, RowsPer kn.1 kn.2 (data t).rows)
    (hsm : T.root.Small data) (href : R.underReference = true)
    (hinf : ∀ p ∈ rep.issues, p.1.assumed = true → p.1 = .infinite ∧ p.2 ∉ T.root.aggArgs)
    {q : Rel} {idx : List Nat} (hq : assumedCheck R.cat T.root rep.issues = some (q, idx))
    (hqwf : q.WF data) (hdet : q.detPlan R.cat R.kenv.cols R.kenv.facts R.kenv.keys = true)
    {u : Relation} (hu : q.Allowed data u) (hpass : ∀ row ∈ u, Value.int 1 ∉ row) :
    T.root.AssumedHold data := by
  have hK : R.kenv.Sound data :=
    R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
  have hd : q.detPlan data R.kenv.cols R.kenv.facts R.kenv.keys = true := by
    rw [Rel.detPlan_congr hD.arity]
    exact hdet
  have hp := Rel.allowed_pair_perm hD.wf hK.cols hK.facts hK.keys hqwf hd hu
    (Rel.eval_allowed data q)
  refine Rel.assumedHold_of_check (q := q) (idx := idx)
    (by rw [assumedCheck_congr hD.arity]; exact hq)
    (fun row hrow => hpass row (hp.mem_iff.mpr hrow)) (fun p hi _ => ?_) hinf
  rcases check_issues_sound h.parsed h.checked hD h.transform hP hsm p hi with hm | ⟨-, hr, -⟩
  · exact hm
  · simp [href] at hr

end ContractCheck

end Substrait
