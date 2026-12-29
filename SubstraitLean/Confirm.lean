import SubstraitLean.RunPlan
import Sverify.Analysis.Replay
import Sverify.Analysis.Normal

/-!
# The checker's confirm mode (#2245, ruling 428)

`substrait-check --confirm` takes a contract request (`ContractCheck.parse`)
and a proposal, and answers whether the checker confirms it. A proposer is
outside the trusted base: the checker confirms, and the plan it returns is the
one it accepted or the transformation as written (O2), so Python never
chooses between the two.

One kind is confirmed here so far, `rewrite` (rulings 428, 429 and 433). A
proposal carries a script, a plan or both; no script is the empty script. The
checker replays the script on the transformation first (`Rel.replay`), so the
plan `s` it gives refines the transformation up to the order of rows on data
that meets the request (`Rel.replay_sound`). Where the proposal also carries a
plan `p`, the checker compares the two:

* `p == s`: the answer is `s`, proved by the replay;
* otherwise by #958's normal form (`Rel.samePlan`, ruling 429): `p` refines
  `s` as a bag (`Rel.samePlan_refinesBag`, with `Rel.samePlan_congr` to carry
  it from the request's catalog to the data's), so `p` refines the
  transformation, and the answer is `p`, proved by `normal-form`. Before the
  comparison `p` must be well-formed (`checkWF`) and determine its rows up to
  their order (`detPlan`), and neither the transformation nor `p` may have an
  issue (the run gate's raise gate, ruling 429's question 4).

It refuses:

* a request under a profile other than the reference's, as the run gate does;
* an observation that keeps the order of rows (ruling 428, Q3);
* a script past `maxScript` steps (O4), or with a rule it does not know;
* a step that does not apply (the answer names it);
* a proposed plan that reads a table with another schema than the request's
  plans (`schemaConflict`, #5997);
* a proposed plan that declares another type for a `VALUES` column, a typed
  `NULL` or a column of its result than the transformation (`typeConflict`,
  #6088);
* a proposed plan the replay does not give and the normal form does not
  match, naming why, or the limit it hit.

The answer is JSON: `kind`, `verdict` (`confirmed` or `refused` here; the
proposal kinds share `confirmed`, `refuted`, `unconfirmed` and `refused`),
`proved_by` (what confirmed it, or empty), `reason` (words, or null), `plan`
(the plan it accepted or the transformation as written, written as
`--contract` writes its plan to run), `steps` and `bound` (null here).
`proved_by` is `["replay"]` where the answer is the replay's plan, also an
empty script's (the transformation itself); `["normal-form"]` where the
normal form matched after an empty script; and both after a script.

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
    .error "a rewrite is confirmed under the portable semantics only"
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

/-- Where the plan `P` declares another type than `T`, in words. `Rel.values`
has no schema and `Value.null` no type, so equal relations may differ in what
their plans declare (#6088). Compared are the parser's own entries
(`isInternalKey`) that both plans have, with the widths within a list or a struct, and the
types of the result's columns, as a run gives them (`Rel.kinds`, `Rel.outBits`). Equal
expressions may have several entries under one key (`recordConstants`): these state the same
types in the same order, or all of them one type, however many there are (#6306). `Rel.outBits` has no width for a list's or a struct's doubles, so
theirs are the parser's (`Rel.bits`), where both plans have one (#6188). -/
def typeConflict (T P : Plan) : Option String :=
  let types := fun (p : Plan) (t : String) => p.tables.filterMap fun (t', _, s) =>
    if t' == t then some (schemaKinds s, (columnTypes s).map fun ty => (leafTypes ty).map intBits)
    else none
  let result := fun (p : Plan) => (p.root.kinds p.tables, p.root.outBits p.tables)
  if P.tables.any fun (t, _, _) => isInternalKey t &&
      let (ts, ts') := (types T t, types P t)
      ts != ts' && ts.head?.any fun ty => (ts ++ ts').any (· != ty) then
    some "a constant"
  else if result T != result P ||
      ((T.root.bits T.tables).zip (P.root.bits P.tables)).any fun (w, w') =>
        w > 100 && w' > 100 && w != w' then
    some "a column of the result"
  else none

/-- `--confirm`'s answer to a request with a `proposal`. -/
def confirmJson (input : Json) : Except String Json := do
  let R ← parse input
  let proposal ← input.getObjVal? "proposal"
  let kind ← proposal.getObjValAs? String "kind"
  if kind != "rewrite" then throw s!"the checker confirms rewrites only, not {kind}"
  let some T := R.transform | throw "a rewrite needs the transformation (\"transform\")"
  let K := Request.memoKnowledge R.knowsTable R.know
  let json := fun (verdict : String) (by_ : List String) (plan : Json) (n : Nat)
      (why : Option String) =>
    Json.mkObj [("kind", Json.str "rewrite"), ("verdict", Json.str verdict),
      ("proved_by", Json.arr (by_.map Json.str).toArray),
      ("reason", match why with | some w => Json.str w | none => .null),
      ("plan", plan), ("steps", Lean.toJson n), ("bound", .null)]
  let refused := fun (why : String) => json "refused" []
    (Write.writePlan (Write.planSchemas T) R.cat T.root.writeSorts T.names) 0 (some why)
  -- The plan confirmed must read back as itself from the JSON it is answered
  -- in (#4260).
  let answer := fun (verdict : String) (by_ : List String) (s : Rel) (n : Nat)
      (why : Option String) =>
    match Write.writeReadBack (Write.planSchemas T) R.cat s.writeSorts T.names with
    | some j => json verdict by_ j n why
    | none => refused "the writer cannot write the confirmed plan so that it reads back as itself"
  let script := (proposal.getObjVal? "script").toOption
  let planJ := (proposal.getObjVal? "plan").toOption
  if script.isNone && planJ.isNone then return refused "the proposal has no script and no plan"
  match (match script with | some sj => parseScript sj | none => .ok []) with
  | .error e => return refused e
  | .ok sc =>
    if !T.root.checkWF R.cat then return refused "the transformation is not well-formed"
    match R.confirmRewrite K T sc with
    | .error why => return refused why
    | .ok s =>
      let replayed := if sc.isEmpty then [] else ["replay"]
      let some pj := planJ | return answer "confirmed" ["replay"] s sc.length none
      -- A proposer may answer with a plan the checker wrote.
      match parseJsonPlan pj .either with
      | .error e => return refused s!"the proposed plan: {e}"
      | .ok P =>
        -- A read names its table only, so the plans below compare tables by
        -- name: the schemas are compared here, as `parse` does (#5997).
        if let some t := schemaConflict R.tables P.tables then
          return refused s!"the proposed plan reads table {t} with another schema than the request"
        if let some what := typeConflict T P then
          return refused s!"the proposed plan declares another type for {what} than the transformation"
        let p := P.root
        -- Equal plans: the replay's plan, proved by the replay (P5).
        if p == s then return answer "confirmed" ["replay"] s sc.length none
        -- The normal form: `p` must be well-formed, determine its rows up to
        -- their order, and raise nowhere, and the transformation neither
        -- (P3, P6); then `p` is the answer (P2, P4).
        if !p.checkWF R.cat then return refused "the proposed plan is not well-formed"
        if !p.detPlan R.cat K.cols K.facts K.keys then
          return refused "the proposed plan does not determine its rows up to their order"
        if !((R.issuesIn K).isEmpty && ((R.withRoot p).issuesIn K).isEmpty) then
          return refused "the transformation or the proposed plan may raise"
        match Rel.samePlan R.cat p s with
        | .error why =>
          return refused s!"the script gives another plan than the one proposed: {why}"
        | .ok () => return answer "confirmed" (replayed ++ ["normal-form"]) p sc.length none

end ContractCheck

end Substrait
