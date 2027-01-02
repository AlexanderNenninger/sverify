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
  `1`, every assumed issue the plan may raise is among `ps`, and the check
  covers each assumed one of `ps` (`Rel.AssumedCovered`), the assumptions
  hold; `Rel.assumedHold_of_check_in` with a window's `SUM`, on the plan's
  tables (`Rel.AssumedCoveredIn`).
* `assumed_pass_reference`: the request-level form under the reference,
  where the report lists every issue the plan may raise
  (`check_issues_sound`). This is the premise `contract_sound_profile_assumed`
  takes (`hok`).
* `assumed_pass_standalone`: the same with the check plan's premises read
  from the report's `assumed_check.standalone` (`Request.assumedStandaloneIn`,
  D3), which the checker decides: the plan well-formed and without choices.
* `assumedCovered_of_in`: the report's `assumed_check.covered`
  (`Request.assumedCoveredIn`) gives the coverage both ask for (ruling 512).

Not here: the form over each site's own choice (ruling 482 amendment A,
`assumed_pass_determined`), which needs a choice-indexed `Rel.HasIssue` and
is left after 1.0 (amendment Q).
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
  induction r generalizing u <;> simp [Rel.assumedSites, Rel.arity_congr h, Rel.loose_congr h, *]

/-- The check's cover reads the catalog only through the tables' arities. -/
theorem Rel.sumCoveredIn_congr {c cat : Catalog} (h : ∀ t, (c t).arity = (cat t).arity)
    {A : String → List AVal} {F : String → List Fact} {K : TableCond} {e : Expr} (r : Rel) :
    r.sumCoveredIn c A F K e = r.sumCoveredIn cat A F K e := by
  unfold Rel.sumCoveredIn
  induction r <;> simp [Rel.sumCoveredBy, Rel.framesFixedAt, Rel.arity_congr h, Rel.keys_congr h, *]

theorem Rel.assumedCoveredIn_congr {c cat : Catalog} (h : ∀ t, (c t).arity = (cat t).arity)
    {A : String → List AVal} {F : String → List Fact} {K : TableCond} {r : Rel}
    {p : Issue × Expr} : r.AssumedCoveredIn c A F K p ↔ r.AssumedCoveredIn cat A F K p := by
  simp only [Rel.AssumedCoveredIn, Rel.sumCoveredIn_congr h]

omit [Boxes.Ambient] in
/-- The check of the issues reads the catalog only through the tables' arities. -/
theorem assumedCheck_congr {c cat : Catalog} (h : ∀ t, (c t).arity = (cat t).arity) (r : Rel)
    (ps : List (Issue × Expr)) : assumedCheck c r ps = assumedCheck cat r ps := by
  simp only [assumedCheck, Rel.assumedSites_congr h]

/-- Where every assumed issue `r` may raise is among `ps`, and none of `ps` occurs, no assumed
issue occurs. -/
theorem Rel.assumedHold_of_none {cat : Catalog} {r : Rel} {ps : List (Issue × Expr)}
    (hcover : ∀ p, r.HasIssue cat false p → p.1.assumed = true → p ∈ ps)
    (hno : ∀ p ∈ ps, p.1.assumed = true → ¬ r.HasIssue cat false p) : r.AssumedHold cat := by
  intro p hp
  cases ha : p.1.assumed
  · rfl
  · exact absurd hp (hno p (hcover p hp ha) ha)

/-- **A passing check gives the assumptions** (T7): where the check of the
issues `ps` gives no `1` on the reference evaluator's result, every assumed
issue `r` may raise is among `ps`, and the check covers each assumed issue of
`ps` (`Rel.AssumedCovered`: an overflow to `±∞` outside a measure's argument,
or a `SUM` that leaves its type at an aggregate), no assumed issue occurs. -/
theorem Rel.assumedHold_of_check {cat : Catalog} {r q : Rel} {ps : List (Issue × Expr)}
    {idx : List Nat} (hq : assumedCheck cat r ps = some (q, idx))
    (hpass : ∀ row ∈ q.eval cat, Value.int 1 ∉ row)
    (hcover : ∀ p, r.HasIssue cat false p → p.1.assumed = true → p ∈ ps)
    (hcov : ∀ p ∈ ps, p.1.assumed = true → r.AssumedCovered p) :
    r.AssumedHold cat :=
  assumedHold_of_none hcover fun p hp ha => assumedCheck_sound_hasIssue hq hpass hp (hcov p hp ha)

/-- **So it does for a window's `SUM`**, on the plan's tables: `Rel.assumedHold_of_check` over
`Rel.AssumedCoveredIn`. -/
theorem Rel.assumedHold_of_check_in {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact} (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {r q : Rel} (hwf : r.WF cat) {ps : List (Issue × Expr)}
    {idx : List Nat} (hq : assumedCheck cat r ps = some (q, idx))
    (hpass : ∀ row ∈ q.eval cat, Value.int 1 ∉ row)
    (hcover : ∀ p, r.HasIssue cat false p → p.1.assumed = true → p ∈ ps)
    (hcov : ∀ p ∈ ps, p.1.assumed = true → r.AssumedCoveredIn cat A F K p) :
    r.AssumedHold cat :=
  assumedHold_of_none hcover fun p hp ha =>
    assumedCheck_sound_hasIssue_in hcat hA hF hK hwf hq hpass hp (hcov p hp ha)

namespace ContractCheck

open Lean (Json)
open Parse

/-- **The assumed check, run beside the plan, gives the assumptions under the
reference** (#4641, T7, first leg). A checked request under the reference,
whose assumed issues the check covers (`Rel.AssumedCoveredIn`); its check plan `q` (`Request.assumedCheckJson`) well-formed and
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
    (hcov : ∀ p ∈ rep.issues, p.1.assumed = true →
      T.root.AssumedCoveredIn R.cat R.kenv.cols R.kenv.facts R.kenv.keys p)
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
  refine Rel.assumedHold_of_check_in hD.wf hK.cols hK.facts hK.keys
    (check_transform_wf h.parsed h.checked hD h.transform) (q := q) (idx := idx)
    (by rw [assumedCheck_congr hD.arity]; exact hq)
    (fun row hrow => hpass row (hp.mem_iff.mpr hrow)) (fun p hi _ => ?_)
    fun p hm ha => (Rel.assumedCoveredIn_congr hD.arity).mpr (hcov p hm ha)
  rcases check_issues_sound h.parsed h.checked hD h.transform hP hsm p hi with hm | ⟨-, hr, -⟩
  · exact hm
  · simp [href] at hr

/-- **The report's `covered` is the theorems' condition** (ruling 512, A2):
where the checker prints it true (`Request.assumedCoveredIn`), the check
covers each assumed issue of the report (`Rel.AssumedCoveredIn`). -/
theorem assumedCovered_of_in {input : Json} {R : Request} {rep : Report} {T : Plan}
    (h : Checked input R rep T) (hc : R.assumedCoveredIn R.kenv = true) :
    ∀ p ∈ rep.issues, p.1.assumed = true →
      T.root.AssumedCoveredIn R.cat R.kenv.cols R.kenv.facts R.kenv.keys p := by
  intro p hp ha
  rw [show rep.issues = R.issuesIn R.kenv from
    (Request.check_ok (check_parse h.parsed h.checked)).issues] at hp
  simp only [Request.assumedCoveredIn, h.transform, List.all_eq_true] at hc
  simpa [ha] using hc p hp

/-- **The report's `standalone` gives the assumptions under the reference**
(#4641, T7, D3 of ruling 482, amendment Q W2 and W4): `assumed_pass_reference`
with the check plan's premises decided by the checker. Where the report's
`assumed_check` is the plan `q` (`Request.assumedCheckIn`) and its
`standalone` is true (`Request.assumedStandaloneIn`: `q` well-formed and
without choices), any result the reference allows for `q` with no `1` gives
`Rel.AssumedHold`. The other premises are `assumed_pass_reference`'s. -/
theorem assumed_pass_standalone {input : Json} {R : Request} {rep : Report} {T : Plan}
    (h : Checked input R rep T) {data : Catalog} (hD : DataMeets R data)
    (hP : ∀ t, ∀ kn ∈ R.perKeyOf t, RowsPer kn.1 kn.2 (data t).rows)
    (hsm : T.root.Small data) (href : R.underReference = true)
    (hcov : ∀ p ∈ rep.issues, p.1.assumed = true →
      T.root.AssumedCoveredIn R.cat R.kenv.cols R.kenv.facts R.kenv.keys p)
    {q : Rel} {idx : List Nat} (hq : R.assumedCheckIn R.kenv = some (q, idx))
    (hst : R.assumedStandaloneIn R.kenv = true)
    {u : Relation} (hu : q.Allowed data u) (hpass : ∀ row ∈ u, Value.int 1 ∉ row) :
    T.root.AssumedHold data := by
  simp only [Request.assumedStandaloneIn, hq, Bool.and_eq_true] at hst
  have hiss : rep.issues = R.issuesIn R.kenv :=
    (Request.check_ok (check_parse h.parsed h.checked)).issues
  have hq' : assumedCheck R.cat T.root rep.issues = some (q, idx) := by
    simp only [Request.assumedCheckIn, h.transform] at hq
    rw [hiss]
    split at hq
    · exact hq
    · cases hq
  exact assumed_pass_reference h hD hP hsm href hcov hq'
    (Rel.wf_congr hD.arity (Rel.checkWF_iff.mp hst.1)) hst.2 hu hpass

/-- `tests/contracts/overflow_to_infinity.json`: a product of doubles whose
overflow to `±∞` is assumed (W9). -/
def overflowToInfinity : String := include_str "../tests/contracts/overflow_to_infinity.json"

/-- `tests/contracts/row_number_choice.json`: ruling 480's plan, a filter
`ROW_NUMBER() OVER (ORDER BY k) = 1` over ties with a product of doubles
above it, whose overflow is assumed (W9). -/
def rowNumberChoice : String := include_str "../tests/contracts/row_number_choice.json"

/-- `tests/contracts/int_sum_unbounded.json`: an integer `SUM` nothing bounds. -/
def intSumUnbounded : String := include_str "../tests/contracts/int_sum_unbounded.json"

/-- A request's check of the assumed issues, its `standalone` and its
`covered`, by the compiled checker. -/
def standaloneOf (s : String) : Except String (Bool × Bool × Bool) :=
  letI : Boxes.Ambient := Boxes.Ambient.none
  match Lean.Json.parse s with
  | .ok j => do
    let R ← parse j
    let K := Request.memoKnowledge R.knowsTable R.know
    return ((R.assumedCheckIn K).isSome, R.assumedStandaloneIn K, R.assumedCoveredIn K)
  | .error e => .error e

-- A scalar product with no choice: the check runs as its own statement.
#guard match standaloneOf overflowToInfinity with | .ok (c, st, cv) => c && st && cv | .error _ => false
-- A row choice below the site: the check is there, and not standalone.
#guard match standaloneOf rowNumberChoice with | .ok (c, st, cv) => c && !st && cv | .error _ => false
-- An aggregate's integer `SUM`: standalone, and covered (ruling 512).
#guard match standaloneOf intSumUnbounded with | .ok (c, st, cv) => c && st && cv | .error _ => false

/-! `Rel.sumCoveredIn` leaves out a non-decimal `SUM(DISTINCT x)`, and a window's `SUM` over `ROWS`
whose frames the order of tied rows decides. -/

private def sumOver (m : Measure) : Rel := .aggregate (.read "t") [] [m]

/-- Is the `SUM` of `e` covered, over a table `t` of two columns with the keys `keys`? -/
private def sumCoveredOf (keys : List (List Nat)) (r : Rel) (e : Expr) : Bool :=
  letI := Boxes.Ambient.none
  r.sumCoveredIn (fun _ => ⟨2, []⟩) (fun _ => []) (fun _ => []) ⟨fun _ => keys, fun _ => []⟩ e

#guard sumCoveredOf [] (sumOver { fn := .sum, arg := .field 0 }) (.field 0)
#guard !sumCoveredOf [] (sumOver { fn := .sum, arg := .field 0, distinct := true }) (.field 0)
#guard sumCoveredOf [] (sumOver { fn := .sum, arg := .un (.decimal 10 2) (.field 0), distinct := true })
  (.un (.decimal 10 2) (.field 0))
#guard
  let over (fr : Frame) : Rel :=
    .window (.read "t") [] [{ col := 1 }] [.agg { fn := .sum, arg := .field 0 } [{ col := 1 }] fr]
  let running : Frame := ⟨false, .unboundedPreceding, .preceding 0⟩
  sumCoveredOf [] (over .all) (.field 0) && sumCoveredOf [] (over { running with range := true }) (.field 0) &&
    sumCoveredOf [[1]] (over running) (.field 0) && !sumCoveredOf [] (over running) (.field 0)

end ContractCheck

end Substrait
