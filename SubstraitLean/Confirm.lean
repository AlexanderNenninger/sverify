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

/-! ### The types a plan states for its result (#6306)

`Rel` keeps no type of a list's elements or a struct's fields beside their kinds, so
`NULL::BIGINT[]` and `NULL::INT[]` are one expression. These read the types from the plan's JSON,
after the parser has read it: a column's from its table, a constant's own and a cast's target. A
call that returns, picks or collects its arguments' values has their type, whatever its
`outputType` says, as in a run (`callType`). `.null` is a type the plan doesn't state, and `{}`
that of a `CASE` or a union whose inputs have none in common. -/

/-- The values of the array `key`. -/
def arrayOf (j : Json) (key : String) : List Json :=
  (((field? j key).bind (·.getArr?.toOption)).getD #[]).toList

/-- The struct or schema of columns of `types`. -/
def structType (types : List Json) : Json :=
  Json.mkObj [("struct", Json.mkObj [("types", Json.arr types.toArray)])]

def listType (elem : Json) : Json := Json.mkObj [("list", Json.mkObj [("type", elem)])]

def elementType (ty : Json) : Json := ((field? ty "list").bind (field? · "type")).getD .null

/-- The type two values have together: the wider of two integers or doubles, also within a list
or a struct. -/
partial def commonType (a b : Json) : Json :=
  if a.isNull || b.isNull then .null
  else match typeKind a, typeKind b with
    | .list _, .list _ => listType (commonType (elementType a) (elementType b))
    | .struct ks, .struct ks' =>
      if ks.length != ks'.length then Json.mkObj []
      else structType (((columnTypes a).zip (columnTypes b)).map fun (x, y) => commonType x y)
    | k, k' => if k != k' then Json.mkObj [] else if intBits a < intBits b then b else a

def commonTypes : List Json → Json
  | [] => .null
  | t :: ts => ts.foldl commonType t

/-- A literal's type. A plain one stands for its type, whose tag it has but for two. -/
partial def literalType (l : Json) : Json :=
  if let some ty := field? l "null" then ty
  else if let some ty := field? l "emptyList" then Json.mkObj [("list", ty)]
  else if let some vs := field? l "list" then
    listType (commonTypes ((arrayOf vs "values").map literalType))
  else if let some vs := field? l "struct" then structType ((arrayOf vs "fields").map literalType)
  else if (field? l "boolean").isSome then kindSchemaType .bool
  else if (field? l "varChar").isSome then kindSchemaType .str
  else l

/-- The type of the part of a value of type `ty` that a reference names. -/
partial def referenceType (ty seg : Json) : Json :=
  let child := fun (ty s : Json) => ((field? s "child").map (referenceType ty)).getD ty
  if let some s := field? seg "structField" then
    child ((columnTypes ty).getD ((natD s "field").toOption.getD 0) .null) s
  else if let some s := field? seg "listElement" then child (elementType ty) s
  else .null

/-- The type of a call of `name` whose arguments have the types `args`. Where they don't give it,
it is the one the call states, which the parser reads for arithmetic. -/
def callType (name : String) (args : List Json) (stated : Json) : Json :=
  let given := match name, args with
    | "nullif", a :: _ | "min", a :: _ | "max", a :: _ | "first", a :: _ | "last", a :: _
    | "any_value", a :: _ | "mode", a :: _ | "arg_min", a :: _ | "arg_max", a :: _
    | "quantile_disc", a :: _ | "first_value", a :: _ | "last_value", a :: _
    | "nth_value", a :: _ | "filter", a :: _ | "lag", [a] | "lag", [a, _] | "lead", [a]
    | "lead", [a, _] => a
    | "lag", [a, _, d] | "lead", [a, _, d] => commonType a d
    | "array_agg", a :: _ => listType a
    | "list_prepend", [a, l] => listType (commonType a (elementType l))
    | "list_concat", as => commonTypes as
    | "flatten", [l] => elementType l
    | "transform", [_, body] => listType body
    | n, as => if returnsOperandFns.contains n then commonTypes as else .null
  -- An element's type that isn't given leaves the whole one to what the call states.
  if (leafTypes given).any (·.isNull) then stated else given

mutual

/-- The type of an expression over columns of the types `cols`, where `fns` names the plan's
functions. -/
partial def exprType (fns : List (Nat × String)) (cols : List Json) (j : Json) : Json :=
  if let some l := field? j "literal" then literalType l
  else if let some c := field? j "cast" then (field? c "type").getD .null
  else if let some c := field? j "ifThen" then
    commonTypes (((arrayOf c "ifs").filterMap (field? · "then") ++ (field? c "else").toList).map
      (exprType fns cols))
  else if let some s := field? j "selection" then
    let base := ((field? s "expression").map (exprType fns cols)).getD (structType cols)
    ((field? s "directReference").map (referenceType base)).getD .null
  else if let some s := field? j "subquery" then
    -- One value of the query's one column; the other kinds are conditions.
    match (field? s "scalar").bind (field? · "input") with
    | some q => (relTypes fns q).headD .null
    | none => kindSchemaType .bool
  else
    let f := ((field? j "scalarFunction").or (field? j "windowFunction")).getD j
    let args := (arrayOf f "arguments").filterMap (field? · "value")
    let types := args.map fun a =>
      match (field? a "lambda").bind (field? · "body") with
      -- The body reads its parameter, an element of the first argument, before the row (D28).
      | some body => match openBody 0 body with
        | .ok b =>
          exprType fns (elementType ((args.head?.map (exprType fns cols)).getD .null) :: cols) b
        | .error _ => .null
      | none => exprType fns cols a
    let name := (fns.lookup ((natD f "functionReference").toOption.getD 0)).map baseName
    callType (name.getD "") types ((field? f "outputType").getD .null)

/-- The types of a relation's columns, where `fns` names the plan's functions. -/
partial def relTypes (fns : List (Nat × String)) (j : Json) : List Json :=
  let input := fun (r : Json) (key : String) => ((field? r key).map (relTypes fns)).getD []
  let (r, types) : Json × List Json :=
    if let some r := field? j "read" then
      let cols := columnTypes ((field? r "baseSchema").getD .null)
      let mask := (field? r "projection").bind (parseMask · |>.toOption)
      (r, (mask.map fun is => is.map (cols.getD · .null)).getD cols)
    else if let some r := field? j "project" then
      let cols := input r "input"
      (r, cols ++ (arrayOf r "expressions").map (exprType fns cols))
    else if let some r := field? j "cross" then (r, input r "left" ++ input r "right")
    else if let some r := field? j "join" then
      let ty := ((field? r "type").bind (·.getStr?.toOption)).getD ""
      (r, if ["JOIN_TYPE_LEFT_SEMI", "JOIN_TYPE_LEFT_ANTI"].contains ty then input r "left"
        else if ["JOIN_TYPE_RIGHT_SEMI", "JOIN_TYPE_RIGHT_ANTI"].contains ty then input r "right"
        else input r "left" ++ input r "right")
    else if let some r := field? j "set" then
      (r, match (arrayOf r "inputs").map (relTypes fns) with
        | [] => []
        | ts :: tss => tss.foldl (List.zipWith commonType) ts)
    else if let some r := field? j "aggregate" then
      let cols := input r "input"
      let top := arrayOf r "groupingExpressions"
      let groups := (arrayOf r "groupings").flatMap fun g =>
        let at_ := fun (i : Json) => top.getD (i.getNat?.toOption.getD 0) .null
        (arrayOf g "expressionReferences").map at_ ++ arrayOf g "groupingExpressions"
      let measures := (arrayOf r "measures").map fun m =>
        ((field? m "measure").map (exprType fns cols)).getD .null
      -- Without either it is a `DISTINCT` of every column.
      (r, if groups.isEmpty && measures.isEmpty then cols
        else groups.map (exprType fns cols) ++ measures)
    else if let some r := field? j "extensionSingle" then
      let cols := input r "input"
      let c := ((field? r "detail").bind (natD · "column" |>.toOption)).getD 0
      (r, cols.set c (elementType (cols.getD c .null)))
    else match ["filter", "fetch", "sort"].findSome? (field? j ·) with
      | some r => (r, input r "input")
      | none => (.null, [])
  match (field? r "common").bind (field? · "emit") with
  | some e => (arrayOf e "outputMapping").map fun i => types.getD (i.getNat?.toOption.getD 0) .null
  | none => types

end

/-- The types of a plan's result. -/
def planTypes (j : Json) : List Json :=
  let root := ((arrayOf j "relations").findSome? (field? · "root")).bind (field? · "input")
  root.elim [] (relTypes ((parseExtensions j).toOption.getD []))

/-- Do two plans state other types, `a` and `b`, for a column of kind `k`, where both state one?
Only a kind that leaves the type open asks: a list, a struct, a double, or none, as of the first
element of a `NULL` list. `Rel.outBits` has an integer's width, and the other kinds are types.
Values without a common type (`{}`) differ from any type: the parser reads a `CASE`'s kind from
one branch. -/
def statesOther (k : Kind) (a b : Json) : Bool :=
  let shape := fun (ty : Json) => (typeKind ty, (leafTypes ty).map intBits)
  let none_ := Json.mkObj []
  ((k matches .list _ | .struct _ | .float | .other) || a == none_ || b == none_) &&
    !a.isNull && !b.isNull && shape a != shape b

#guard
  let o (k : String) (v : Json) := Json.mkObj [(k, v)]
  let ty (t : String) := o t (Json.mkObj [])
  let list (t : Json) := o "list" (o "type" t)
  let null (t : Json) := o "literal" (o "null" t)
  let case_ (a b : Json) := o "ifThen" (Json.mkObj [("ifs", Json.arr #[o "then" a]), ("else", b)])
  let fns := [(1, "coalesce:any"), (2, "transform")]
  let call (f : Nat) (args : List Json) (out : Json) := o "scalarFunction" (Json.mkObj
    [("functionReference", Lean.toJson f), ("arguments", Json.arr (args.map (o "value")).toArray),
     ("outputType", out)])
  let same (a b : Json) :=
    !statesOther .other (exprType fns [list (ty "i64")] a) (exprType fns [] b)
  let wide := null (list (ty "i64"))
  let narrow := null (list (ty "i32"))
  let field := o "selection" (o "directReference" (o "structField" (Json.mkObj [])))
  let first (a : Json) := o "selection" (Json.mkObj
    [("expression", a), ("directReference", o "listElement" (Json.mkObj []))])
  let int := null (ty "i64")
  let mixed := case_ int (null (ty "string"))
  statesOther .int (exprType fns [] (case_ int int)) (exprType fns [] mixed) &&
  same field wide && !same field narrow && same field (case_ narrow wide) &&
    !same wide (case_ wide (null (ty "string"))) &&
    !same (first (null (list (list (ty "i64"))))) (first (null (list (list (ty "i32"))))) &&
    -- The arguments decide, whatever the call states.
    !same wide (call 1 [narrow, narrow] (list (ty "i64"))) &&
    same wide (call 1 [wide, wide] (list (ty "i32"))) &&
    !same wide (call 2 [wide, o "lambda" (o "body" (null (ty "i32")))] (list (ty "i64"))) &&
    -- A scalar subquery has its query's type, and a masked read its mask's columns.
    (let read := o "read" (Json.mkObj
      [("baseSchema", o "struct" (o "types" (Json.arr #[ty "i64", ty "string", list (ty "i32")]))),
       ("projection", o "select" (o "structItems" (Json.arr #[o "field" 2, o "field" 0])))])
     relTypes fns read == [list (ty "i32"), ty "i64"] &&
       !same wide (o "subquery" (o "scalar" (o "input" read)))) &&
    -- A call that states no type isn't compared.
    same wide (o "scalarFunction" (Json.mkObj []))

/-- Where the plan `P` declares another type than `T`, in words. `Rel.values`
has no schema and `Value.null` no type, so equal relations may differ in what
their plans declare (#6088). Compared are the parser's own entries
(`isInternalKey`) that both plans have, and the types of the result's columns,
as a run gives them (`Rel.kinds`, `Rel.outBits`). `Rel.outBits` has the width of a list's
integers (#6737) and none for a list's or a struct's doubles, so theirs are the parser's
(`Rel.bits`), where both plans have one (#6188). The
types within a list or a struct, and that of a `NULL` or a double taken from one, are those that
the plans state, `T`'s in `Tj` and `P`'s in `Pj` (`planTypes`, #6306); those of a constant that
the result doesn't hold, such as one under a `COUNT`, aren't compared. -/
def typeConflict (T P : Plan) (Tj Pj : Json) : Option String :=
  let types := fun (s : Json) =>
    (schemaKinds s, (columnTypes s).map fun ty => (leafTypes ty).map intBits)
  let result := fun (p : Plan) => (p.root.kinds p.tables, p.root.outBits p.tables)
  if P.tables.any fun (t, _, _) => isInternalKey t &&
      match T.tables.lookup t, P.tables.lookup t with
      | some (_, s), some (_, s') => types s != types s'
      | _, _ => false then
    some "a constant"
  else if result T != result P ||
      ((T.root.bits T.tables).zip (P.root.bits P.tables)).any (fun (w, w') =>
        w > 100 && w' > 100 && w != w') ||
      ((T.root.kinds T.tables).zip ((planTypes Tj).zip (planTypes Pj))).any
        (fun (k, t, t') => statesOther k t t') then
    some "a column of the result"
  else none

/-- `--confirm`'s answer to a request with a `proposal`. -/
def confirmJson (input : Json) : Except String Json := do
  let R ← parse input
  let proposal ← input.getObjVal? "proposal"
  let kind ← proposal.getObjValAs? String "kind"
  if kind != "rewrite" then throw s!"the checker confirms rewrites only, not {kind}"
  let some T := R.transform | throw "a rewrite needs the transformation (\"transform\")"
  let Tj ← input.getObjVal? "transform"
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
  -- in (#4260). It has the types of the plan `D`, which declares those of its constants.
  let answer := fun (by_ : List String) (D : Plan) (s : Rel) (n : Nat) =>
    match Write.writeReadBack (Write.planSchemas D) R.cat s.writeSorts T.names with
    | some j => json "confirmed" by_ j n none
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
      let some pj := planJ | return answer ["replay"] T s sc.length
      -- A proposer may answer with a plan the checker wrote.
      match parseJsonPlan pj .either with
      | .error e => return refused s!"the proposed plan: {e}"
      | .ok P =>
        -- A read names its table only, so the plans below compare tables by
        -- name: the schemas are compared here, as `parse` does (#5997).
        if let some t := schemaConflict R.tables P.tables then
          return refused s!"the proposed plan reads table {t} with another schema than the request"
        if let some what := typeConflict T P Tj pj then
          return refused
            s!"the proposed plan declares another type for {what} than the transformation"
        let p := P.root
        -- Equal plans: the replay's plan, proved by the replay (P5).
        if p == s then return answer ["replay"] T s sc.length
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
        | .ok () => return answer (replayed ++ ["normal-form"]) P p sc.length

end ContractCheck

end Substrait
