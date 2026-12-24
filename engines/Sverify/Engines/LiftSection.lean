import Lean
import Sverify.Engines.LiftSearch
import Sverify.Engines.Manifest

/-!
# A lift table as its engine's manifest states it (#5014)

`LiftSurface.Table.manifest` gives a generated lift table as the manifest's rows
(`Manifest.LiftTable`), each with the name of the entry that proves it (`lift_entries%`).
`liftTableJson` is the view of those rows that Python reads (`substrait-check --lift-table`).
-/

namespace Substrait

open Lean (Json toJson)

open Lean Elab Term Meta in
/-- `lift_entries% tbl.field over fs`: for each function of the list `fs`, the name of the entry
the generated table `tbl` gives it, or none. Read off the table by reduction, so a name is the
entry's own. -/
elab "lift_entries% " entry:term:max " over " fs:term:max : term => do
  let entry ← elabTerm entry none
  synthesizeSyntheticMVarsNoPostponing
  let fs ← elabTerm fs none
  synthesizeSyntheticMVarsNoPostponing
  let mut l ← whnf (← instantiateMVars fs)
  let mut names : Array Lean.Expr := #[]
  while l.isAppOfArity ``List.cons 3 do
    let f := l.getArg! 1
    let e ← whnf (mkApp (← instantiateMVars entry) f)
    let name? : Option Name :=
      if e.isAppOfArity ``Option.some 2 then e.appArg!.getAppFn.constName? else none
    if e.isAppOfArity ``Option.some 2 && name?.isNone then
      throwError "lift_entries%: the entry of {f} is no constant"
    names := names.push (toExpr (name?.map fun n => (n.replacePrefix `Substrait .anonymous).toString))
    l ← whnf (l.getArg! 2)
  unless l.isAppOfArity ``List.nil 1 do throwError "lift_entries%: {fs} is no list of constructors"
  mkListLit (mkApp (.const ``Option [.zero]) (.const ``String [])) names.toList

variable {Fn Ty Agg Sem : Type} {L : LiftSurface Fn Ty Agg Sem} {boxes : Boxes.Ambient} {s : Sem}

/-- A generated table's rows for the manifest. For each function in `fns`, the row has its argument
and result types and the Substrait expression it lifts to, over its arguments as field references
`0`, `1`, … whose `functionReference`s are `functionsJson`'s anchors, or why the lift refuses it
(`refused`). For each aggregate in `aggs`, its measures and the expression that finishes them.
`names` and `aggNames` are the entries' names, in the same order (`lift_entries%`). -/
def LiftSurface.Table.manifest (T : L.Table (boxes := boxes) s) (fns : List Fn) (sql : Fn → String)
    (refused : Fn → Option String) (names : List (Option String))
    (aggs : List Agg) (aggSql : Agg → String) (aggNames : List (Option String)) :
    Manifest.LiftTable :=
  let form (json? : Option String) (why? : Option String) : Manifest.LiftForm :=
    match json?.bind fun j => (Json.parse j).toOption, why? with
    | some j, _ => .template j
    | none, some why => .refused why
    | none, none => .refused "no generated lift yet"
  let scalar (f : Fn) (name? : Option String) : Manifest.LiftRow :=
    { construct := sql f, args := (L.args f).map L.substrait, result := L.substrait (L.result f)
      form := form ((T.entry f).map (·.json)) (refused f), «proved» := name? }
  let agg (g : Agg) (name? : Option String) : Manifest.LiftRow :=
    { construct := aggSql g, args := [L.substrait (L.aggArg g)]
      result := L.substrait (L.aggResult g)
      form := form ((T.agg g).map (·.json)) none, «proved» := name? }
  { scalars := fns.zipWith scalar names, aggregates := aggs.zipWith agg aggNames }

/-- `substrait-check --lift-table`: every engine's rows, with the function anchors the templates
name. A row's `semantics` is the engine's name for its own meaning, and `<engine>-portable` for the
portable one. -/
def liftTableJson (lifts : List (String × Manifest.Lift)) : Json :=
  let tables := lifts.flatMap fun (engine, l) => [(engine, l.own), (s!"{engine}-portable", l.portable)]
  let base (sem : String) (r : Manifest.LiftRow) : List (String × Json) :=
    [("semantics", toJson sem), ("construct", toJson r.construct), ("args", toJson r.args),
      ("result", toJson r.result)]
  let scalar (sem : String) (r : Manifest.LiftRow) : Json :=
    Json.mkObj (base sem r ++ match r.form with
      | .template j => [("template", j)]
      | .refused why => [("refused", toJson why)])
  let agg (sem : String) (r : Manifest.LiftRow) : Json :=
    Json.mkObj (base sem r ++ [("aggregate", match r.form with
      | .template j => j
      | .refused _ => .null)])
  Json.mkObj [("functions", SubstraitJson.functionsJson),
    ("lift", Json.arr (tables.flatMap fun (sem, t) => t.scalars.map (scalar sem)).toArray),
    ("aggregates", Json.arr (tables.flatMap fun (sem, t) => t.aggregates.map (agg sem)).toArray)]

end Substrait
