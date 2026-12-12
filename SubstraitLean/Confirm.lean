import SubstraitLean.RunPlan
import Sverify.Analysis.Replay

/-!
# The checker's confirm mode (#2245, ruling 428)

`substrait-check --confirm` takes a contract request (`ContractCheck.parse`)
and a proposal, and answers whether the checker confirms it. A proposer is
outside the trusted base: the checker confirms, and the plan it returns is the
one it accepted or the transformation as written (O2), so Python never
chooses between the two.

One kind is confirmed here so far, `rewrite` (rulings 428 and 429). A proposal
carries a script, a plan or both. The checker replays the script on the
transformation first (`Rel.replay`), so the plan it accepts refines the
transformation up to the order of rows on data that meets the request
(`Rel.replay_sound`). Where the proposal also carries a plan, the checker
compares the replay's result with it (`samePlan`): today by equality, and by
#958's normal form once it lands. It refuses:

* a request under a profile other than the reference's, as the run gate does;
* an observation that keeps the order of rows (ruling 428, Q3);
* a plan with no script, until #958's normal form confirms one (Q5);
* a script past `maxScript` steps (O4), or with a rule it does not know;
* a step that does not apply (the answer names it);
* a proposed plan the replay does not give.

The answer is JSON: `kind`, `verdict` (`confirmed` or `refused` here; the
proposal kinds share `confirmed`, `refuted`, `unconfirmed` and `refused`),
`proved_by` (what confirmed it: `["replay"]`, or empty), `reason` (words, or
null), `plan` (the plan it accepted or the transformation as written, written
as `--contract` writes its plan to run), `steps` and `bound` (null here).

`confirmed` is a refinement of the rows only. `Rel.replay_sound` says nothing
about where the plan raises (#2006), so running the confirmed plan still
needs the run gate (`Request.gateOf`, `check_run_plan_sound`).
-/

namespace Substrait

variable [Boxes.Ambient]

namespace ContractCheck
open Lean (Json)
open Parse

/-- The longest script the checker replays (ruling 428, O4). -/
def maxScript : Nat := 256

/-- Read a script: `[{"path": [0, 1], "rule": "DISTINCT on a key"}, …]`, each
step a rule's name (`Rule.name`, `substrait-check --rules`). -/
def parseScript (j : Json) : Except String (List ScriptStep) := do
  let steps ← j.getArr?
  steps.toList.mapM fun s => do
    let path ← s.getObjValAs? (Array Nat) "path"
    let name ← s.getObjValAs? String "rule"
    match Rule.ofName? name with
    | some n => pure ⟨path.toList, n⟩
    | none => throw s!"unknown rule \"{name}\""

namespace Request

variable (R : Request)

/-- The rewrite the script gives of `T` under `K`, or why it is refused. -/
def confirmRewrite (K : KnowledgeEnv) (T : Plan) (sc : List ScriptStep) : Except String Rel :=
  let replay := fun (sc : List ScriptStep) =>
    T.root.replay R.cat K.cols K.facts K.keys R.foreignKeysOf sc
  if !R.underReference then
    .error "a rewrite is confirmed under the reference only"
  else if !R.rowsMultiset then
    .error "a script refines the plan up to the order of rows, and the observation keeps it"
  else if sc.length > maxScript then
    .error s!"the script has {sc.length} steps, past the limit of {maxScript}"
  else match replay sc with
    | none =>
      let k := ((List.range sc.length).find? fun k => (replay (sc.take (k + 1))).isNone).getD 0
      .error s!"step {k + 1} does not apply where the script puts it"
    | some s => .ok s

end Request

/-- Is the plan `s` the replay gave the plan `p` the proposal names? By
equality today; #958's normal form takes this place (ruling 429). The error
is the refusal's reason. A confirmed answer returns `s`, never `p`, so the
replay's theorem does not rest on this check. -/
def samePlan (s p : Rel) : Except String Unit :=
  if s == p then .ok () else .error "the script gives another plan than the one proposed"

/-- `--confirm`'s answer to a request with a `proposal`. -/
def confirmJson (input : Json) : Except String Json := do
  let R ← parse input
  let proposal ← input.getObjVal? "proposal"
  let kind ← proposal.getObjValAs? String "kind"
  if kind != "rewrite" then throw s!"the checker confirms rewrites only, not {kind}"
  let some T := R.transform | throw "a rewrite needs the transformation (\"transform\")"
  let K := Request.memoKnowledge R.knowsTable R.know
  let answer := fun (verdict : String) (s : Rel) (n : Nat) (why : Option String) =>
    Json.mkObj [("kind", Json.str "rewrite"), ("verdict", Json.str verdict),
      ("proved_by", Json.arr (if verdict == "confirmed" then #[Json.str "replay"] else #[])),
      ("reason", match why with | some w => Json.str w | none => .null),
      ("plan", Write.writePlan (Write.planSchemas T) R.cat s.writeSorts T.names),
      ("steps", Lean.toJson n), ("bound", .null)]
  let refused := fun (why : String) => answer "refused" T.root 0 (some why)
  let some sj := (proposal.getObjVal? "script").toOption
    | return refused "a plan with no script is confirmed only by a normal form, which is not built yet (#958)"
  match parseScript sj with
  | .error e => return refused e
  | .ok sc =>
    if !T.root.checkWF R.cat then return refused "the transformation is not well-formed"
    match R.confirmRewrite K T sc with
    | .error why => return refused why
    | .ok s =>
      if let some pj := (proposal.getObjVal? "plan").toOption then
        match parseJsonPlan pj with
        | .error e => return refused s!"the proposed plan: {e}"
        | .ok P => if let .error why := samePlan s P.root then return refused why
      return answer "confirmed" s sc.length none

end ContractCheck

end Substrait
