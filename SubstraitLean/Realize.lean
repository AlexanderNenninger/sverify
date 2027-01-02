import SubstraitLean.Epsilon
import Sverify.Polars.Engine
import Sverify.DuckDB.Profile
import SubstraitLean.RunPlan
import Sverify.Engines.ProfileReportCases

/-!
# How each engine realizes a plan (#1166, theme 3)

The verdict a `--contract` report gives per engine, as `"engines"`: the class
of the plan on the engine's translation from the reference (D22), its
evidence and where that comes from, the shims the translation writes, the
options it realizes only up to an observation, and what refuses it. Python's
`sverify.routes` reads it and words it; before this module it computed the
same from the tables itself.

Each option the proof depends on (`Epsilon.dependsReads`, as `deps`) reads the
engine's observation row there (`ObsTable.row?`, D15):

* the class is `refused` for a refused row, `observed` for a row equal to the
  reference's only up to its observation, `shim` for a refinement after a
  shim, `exact` otherwise; a shim is not needed where every read states a
  preference the engine gives as stated (`givesAsStated`, #444 step 3b);
* the plan's class is the worst over the options, and its evidence `proved`
  only where every row's is (`Evidence.proved`); a test, a probe or a row
  without evidence is `tested`;
* a filter, key or sort on a double the engine computes only within a bound
  may keep other rows (#568's threshold rule): where `Epsilon.rowsExact` does
  not show it keeps the same rows, the plan is refused there.

A row the plan cannot reach leaves the class (#4930, ruling 511): where the
absorbers give its option a basis (`Rel.absorbers`, `Absorbers.basis`, proved by
`Rel.allowed_of_basisOn`), a row without a shim, or with one the engine's writer
does not write under that basis (`shimsUnwrittenUnder`), is not read, and the
verdict names that theorem, by which such a dependency counts as proved (ruling
511 amendment A). A row whose shim is written whatever the plan
reaches stays, since the run goes through it, and so does a refused row.
`"unreached"` lists every dependency with a basis, and why a kept one stays.

The evidence says whether the plan's guarantees follow from its preconditions on this
engine, with the engine's profile given and sverify's own translation assumed correct
(the maintainer's definition of 2026-12-27). It is `tested` where the profile states
nothing for an option the plan reads (`"without_row"`), where nothing vouches for a manifest from
outside (`"unvouched"`), where a row has no evidence for what it
claims (`"row_without_facts"`), or where a bound or a step of the plan's own proof has no
theorem; `"tested_because"` names each. Whether a row names a theorem of ours changes
nothing there: `--options` lists each row's own evidence. `"class_basis"` and
`"sorted_basis"` are `"computed"`: no theorem connects the class to the
engine's refinement yet (#900). `"guard_free_theorem"` names the theorem by
which the engine's translation runs a `guard_free` plan without its other
guards (`EngineClaims.guardFree`), or is null where it keeps every guard.
`"marks_theorem"` names the theorem by which it runs the expressions the
checker marked without their checks on a checked run (`EngineClaims.marks`,
ruling 223), or is null where it keeps every check. A loaded engine's are those its
manifest names (ruling 584). `"transfer"` gives, per other profile a plan may be verified under,
the options where the engine allows a behaviour that profile does not
(`transferB`, which `Rel.transfer_of_transferB` proves sound). `"sorted"`
says whether the plan's result comes out of a sort.

`"translated_evidence"` is the evidence a translated run from the reference
carries: `"proved"` only where `"evidence"` is and nothing in
`"tested_because"` (`testedBecause`) makes it rest on a test. An engine the
request names (`"engines"`) without a profile here gets a verdict too
(`unprofiledJson`, `"profile": false`), so every engine a route may reach has
one.

What the postcondition observes (the observation it states, a tolerance the
plan's `ε` must meet, the columns it reads) is met against the rows here
(`realizeJson`, `"realized"`). `"rerun"` says whether a rerun reproduces the
result up to the sinks' default lenses, or the request's `"rerun_lenses"`
(`rerunCheck`, ruling 281).
-/

namespace Substrait.Realize

open Lean (Json toJson)

/-- A plan's class on an engine (D22), best first. -/
inductive RouteClass | exact | observed | shim | refused
  deriving Repr, DecidableEq

def RouteClass.rank : RouteClass → Nat
  | .exact => 0 | .observed => 1 | .shim => 2 | .refused => 3

def RouteClass.name : RouteClass → String
  | .exact => "exact" | .observed => "observed" | .shim => "shim" | .refused => "refused"

/-- The worse of two classes. -/
def RouteClass.max (a b : RouteClass) : RouteClass := if a.rank < b.rank then b else a

/-- Does an engine whose choice at `d` is `c` give the behaviours the plan
states there, as stated? Only where every read states one, and the choice
delivers the first preference it supports. -/
def givesAsStated : Option Choice → Dep → Bool
  | some (.oneOf bs), d | some (.asked bs _), d =>
    d.stated && !d.behaviours.isEmpty && d.behaviours.all bs.contains
  | _, _ => false

/-- An engine row's class at `d`. -/
def rowClass (E : EngineProfile) (d : Dep) (r : ObsRow) : RouteClass :=
  if r.shim.isSome && givesAsStated (E.table.choice? d.group d.option) d then .exact
  else match r.cls, r.shim with
    | .refused, _ => .refused
    | .refinesUpTo, _ | .approx, _ => .observed
    | .refines, some _ => .shim
    | .refines, none => .exact

def _root_.Substrait.Evidence.theorem? : Evidence → Option String
  | .proved thm _ => some thm
  | _ => none

/-- The engine's rows at the plan's dependencies. -/
def rowsAt (E : EngineProfile) (ds : List Dep) : List (Dep × ObsRow) :=
  ds.filterMap fun d => (E.obs.row? d.group d.option).map (d, ·)

/-- The options the plan reads that `E`'s table does not state. Sverify's own engines state every one
(`EngineProfile.answersAll`); a manifest may leave one out, and nothing is known of the engine there. -/
def unstatedAt (E : EngineProfile) (ds : List Dep) : List Dep :=
  ds.filter fun d => d.option != "base" && (E.table.choice? d.group d.option).isNone

/-- The plan's class on `E`: refused where it reads an option `E` does not state, else the worst over
its rows, `exact` without any. -/
def planClass (E : EngineProfile) (ds : List Dep) (rows : List (Dep × ObsRow)) (rowsExact : Bool) :
    RouteClass :=
  let worst := rows.foldl (fun c (d, r) => c.max (rowClass E d r)) .exact
  if threshold E rows rowsExact || !(unstatedAt E ds).isEmpty then .refused else worst
where
  /-- #568: a double the engine computes only within a bound, under a filter,
  key or sort that may keep other rows. -/
  threshold (E : EngineProfile) (rows : List (Dep × ObsRow)) (rowsExact : Bool) : Bool :=
    !rowsExact && rows.any fun (d, r) =>
      rowClass E d r == .observed && r.q.floats != .exact

-- An engine that leaves an option out is refused a plan that reads it, and no other; sverify's own
-- engines state every option a function reads.
#guard builtinEngines.all fun E =>
  let ds : List Dep := [⟨"int.arith", "overflow", [], true⟩]
  let silent := { E with table := { E.table with choices := E.table.choices.filter (·.2.1 != "overflow") } }
  planClass silent ds (rowsAt silent ds) true == .refused &&
    planClass silent [] [] true == .exact &&
    Functions.groups.all fun (g, os) => (unstatedAt E (os.map (⟨g, ·, [], true⟩))).isEmpty

/-- The dependencies without a row, at which nothing says what the engine does. A
call's base entry (`(g, "base")`, D34: the group's, where its options may be
dead) stands for the call, not an option: without a row of its own it adds
nothing. -/
def withoutRow (ds : List Dep) (rows : List (Dep × ObsRow)) : List Dep :=
  ds.filter fun d => d.option != "base" &&
    !(rows.any fun (d', _) => d'.option == d.option && d'.group == d.group)

/-- A base entry without a row adds nothing; an option without one is named. -/
example : (withoutRow [⟨"g", "base", [], true⟩] []).isEmpty = true := by decide
example : (withoutRow [⟨"g", "overflow", [], true⟩] []).length = 1 := by decide

/-- Why the profile of `E` does not carry the plan, empty where it does: nothing vouches for the
profile, an option without a row, or a row whose evidence does not say what the engine does
(`Evidence.given`). -/
def profileGaps (E : EngineProfile) (ds : List Dep) (rows : List (Dep × ObsRow)) : List String :=
  (if E.unvouched then ["unvouched"] else []) ++
  (if (withoutRow ds rows).isEmpty then [] else ["without_row"]) ++
  (if rows.all fun (_, r) => r.evidence.given then [] else ["row_without_facts"])

-- A plan that reads no option has nothing to ask of the engine; one that reads an option
-- without a row, or a row without evidence, does. On an engine nothing vouches for, neither the
-- first nor a row with facts of its own is enough (ruling 576, M12).
#guard
  let d : Dep := ⟨"int.arith", "overflow", [], true⟩
  let row : ObsRow := .native ["f"]
  builtinEngines.all fun E =>
    let outside := { E with unvouched := true }
    profileGaps E [] [] == [] && profileGaps E [d] [] == ["without_row"] &&
      profileGaps E [d] [(d, .native [])] == ["row_without_facts"] && profileGaps E [d] [(d, row)] == [] &&
      profileGaps outside [] [] == ["unvouched"] && profileGaps outside [d] [(d, row)] == ["unvouched"]

def where_ (d : Dep) : List (String × Json) := [("group", toJson d.group), ("option", toJson d.option)]

/-- The options where `E` allows a behaviour `P` does not, or supports none the plan asks for
(`ProfileTable.refuses`; `"to"` is then what `E` gives unasked), among `reads`: a proof under
`P` carries over to `E` where there are none (`transferB`). -/
def transferFailures (P E : EngineProfile) (reads : List Read) : List Json :=
  reads.eraseDups.filter (fun p => !E.table.withinB P.table p) |>.map fun (g, o, ps) =>
    Json.mkObj [("group", toJson g), ("option", toJson o), ("preferences", toJson ps),
      ("from", toJson (P.table.allows g o ps)), ("to", toJson (E.table.allows g o (if E.table.refuses (g, o, ps) then [] else ps))),
      ("facts", toJson (E.obs.factsAt (some g) o))]

/-- The profiles besides the reference that a plan may be verified under. -/
def sources (es : List EngineProfile) : List EngineProfile :=
  -- The YAMLs say nothing of `libm`: no bound on an elementary function (ruling 409). Only
  -- the table is read here (`transferFailures`).
  { table := Profile.substrait.table, obs := Profile.substrait.obs, sameLibm := [],
    exactRuns := none, ownVerdict := false } :: es

/-- One engine's verdict, as JSON. -/
def engineJson (es : List EngineProfile) (E : EngineProfile) (ds : List Dep) (reads : List Read)
    (rowsExact : Bool) (claims : EngineClaims := {})
    (floorsReciprocal : Unit → Bool := fun _ => false) (basisTheorems : List String := []) :
    Json :=
  let rows := rowsAt E ds
  let cls := planClass E ds rows rowsExact
  let facts := (rows.flatMap fun (_, r) => r.evidence.facts).eraseDups
  let theorems := ((rows.filterMap fun (_, r) => r.evidence.theorem?) ++ basisTheorems).eraseDups
  let shims := rows.filterMap fun (d, r) =>
    if rowClass E d r == .shim then
      r.shim.map fun s => Json.mkObj (where_ d ++ [("shim", toJson s), ("text", toJson r.shimText)])
    else none
  let observed := rows.filterMap fun (d, r) =>
    if rowClass E d r == .observed then
      some (Json.mkObj (where_ d ++ [("observation", r.q.sparseJson), ("shim", toJson r.shim),
        ("facts", toJson r.evidence.facts)]))
    else none
  let refused := rows.filterMap fun (d, r) =>
    if rowClass E d r == .refused then
      some (Json.mkObj ([("code", toJson "option_refused")] ++ where_ d ++
        [("facts", toJson r.evidence.facts)]))
    else none
  let unstated := (unstatedAt E ds).map fun d =>
    Json.mkObj ([("code", toJson "option_unstated")] ++ where_ d)
  -- A floor of a quotient the engine divides through the reciprocal (ruling 441) is the
  -- threshold's cause the report names; computed only where the threshold refuses.
  let threshold := if planClass.threshold E rows rowsExact
    then [Json.mkObj [("code", toJson (if floorsReciprocal () then "scalar_divisor" else "threshold"))]]
    else []
  Json.mkObj [
    ("class", toJson cls.name),
    -- The class is computed from the rows; no theorem connects it to the
    -- engine's refinement yet (#900).
    ("class_basis", toJson "computed"),
    ("evidence", toJson (if (profileGaps E ds rows).isEmpty then "proved" else "tested")),
    ("rows", toJson rows.length),
    ("without_row", Json.arr ((withoutRow ds rows).map fun d => Json.mkObj (where_ d)).toArray),
    ("theorems", toJson theorems), ("facts", toJson facts),
    -- The facts of the rows a proof takes as given: the engine's model, which they say the
    -- engine is (#900's per-plan Refines).
    ("proved_facts", toJson (rows.flatMap fun (_, r) =>
      if r.evidence.given then r.evidence.facts else []).eraseDups),
    ("issues", toJson (rows.filterMap fun (_, r) =>
      if r.evidence.given then none else r.evidence.issue?).eraseDups),
    ("guard_free_theorem", toJson claims.guardFree),
    ("marks_theorem", toJson claims.marks),
    ("version", toJson E.table.version),
    ("shims", Json.arr shims.toArray), ("observed", Json.arr observed.toArray),
    ("problems", Json.arr (refused ++ unstated ++ threshold).toArray),
    ("transfer", Json.mkObj ((sources es).filter (·.name != E.name) |>.map fun P =>
      let fs := transferFailures P E reads
      (P.name, Json.mkObj [("ok", toJson fs.isEmpty), ("failures", Json.arr fs.toArray)])))]

/-- The shims an engine's writer leaves out of a plan whose dependency has the
basis named (#4930, ruling 511 A3), each shown by a test on the written plan:
Polars writes `max_nan_greatest` for a `MAX` of doubles only
(`sverify_polars.engine`, `test_a_max_over_no_double_writes_no_nan_shim`). Every
other shim is written whatever the plan reaches. -/
def shimsUnwrittenUnder : List (String × String) := [("max_nan_greatest", "no double")]

/-- Why a dependency with a basis `b` stays where it is, or `none` where its row
leaves `E`'s class: a refused row stays (ruling 511 A7), and so does a row whose
shim the writer still writes. A dependency without a row has none to leave, and
stays among those the evidence counts as lacking one (amendment A, B1). -/
def keptAt (E : EngineProfile) (d : Dep) (b : String) : Option String :=
  match E.obs.row? d.group d.option with
  | none => some "no row"
  | some r =>
    if rowClass E d r == .refused then some "refused"
    else match r.shim with
      | some s => if shimsUnwrittenUnder.contains (s, b) then none else some s!"shim written: {s}"
      | none => none

/-- The theorem by which an option with a basis is not reached. -/
def basisTheorem : String := "Rel.allowed_of_basisOn"

/-- The absorbers' theorem is the one the verdict names for an unreached row. -/
example := @Rel.allowed_of_basisOn

/-- A double `MAX`'s shim is the one a basis leaves out; Spark's integer `SUM` is
written whatever the plan reaches. -/
example : shimsUnwrittenUnder.contains ("max_nan_greatest", "no double") = true ∧
    shimsUnwrittenUnder.contains ("int_sum_decimal", "unreached: issue") = false := by decide

/-- Whether the plan's result comes out of a sort: its root, under projections,
is a sort or a fetch of one. -/
def sortedRoot : Rel → Bool
  | .emit r _ | .project r _ => sortedRoot r
  | .orderBy _ _ => true
  | .fetch (.orderBy _ _) _ _ => true
  | _ => false

/-- Why a translated run on `E` of a plan proved under the reference rests on
tests, beside the rows (`profileGaps`): `"robust_by_facts"` where, under
the plan's bound, a postcondition holds on the engine's doubles by a step without a theorem (`"robust"`'s `"proved_on"`, #1045:
Kahan sums, whose sign `TreeSum.sign` does not cover), or by the sign of a
double computed from a measure (`Epsilon.ownCols`, #5205). A proved
postcondition holds on every result the reference allows
(`check_proved_allowed`), so no run rests on tests for its orders alone.
`"domain_by_rule"` where a root, a logarithm or another function with a domain reads a
double the engine rounds, and its argument stays inside by a step no theorem covers
(`byRule`, `Epsilon.domainsByRule`). -/
def testedBecause (E : EngineProfile) (input : Json) (rep : ContractCheck.Report)
    (robust : Json) (byRule : Bool) : List String :=
  let obs := (input.getObjVal? "observation").toOption
  let floatsPlan := (obs.bind (·.getObjValAs? Bool "floats_plan" |>.toOption)).getD false
  let approxs : List Bool :=
    ((obs.bind (·.getObjValAs? (Array Bool) "approx" |>.toOption)).getD #[]).toList
  let rob : List Json := ((robust.getArr?).toOption.getD #[]).toList
  let proved := rep.ensures.flatten.map (·.2.1)
  let byFacts := floatsPlan && (List.range proved.length).any fun i =>
    let r := rob.getD i .null
    proved.getD i false && !approxs.getD i false &&
      (r.getObjValAs? Bool "robust").toOption.getD false &&
      !(((r.getObjValAs? (Array String) "proved_on").toOption.getD #[]).contains E.name)
  (if byFacts then ["robust_by_facts"] else []) ++ if byRule then ["domain_by_rule"] else []

/-- The verdict on an engine without a profile in this checker: no option has
a row, so nothing says what the engine does, and the plan is tested where its doubles are
not in play. `enginesJson` adds the problems where they are
(`unprofiledProblems`, #4171). -/
def unprofiledJson : Json := Json.mkObj [
  ("class", toJson "exact"), ("class_basis", toJson "computed"),
  ("evidence", toJson "tested"), ("translated_evidence", toJson "tested"),
  ("tested_because", toJson ["no_profile"]), ("profile", toJson false),
  ("rows", toJson (0 : Nat)), ("without_row", Json.arr #[]),
  ("theorems", Json.arr #[]), ("facts", Json.arr #[]), ("proved_facts", Json.arr #[]),
  ("issues", Json.arr #[]), ("guard_free_theorem", .null), ("version", .null),
  ("shims", Json.arr #[]), ("observed", Json.arr #[]), ("problems", Json.arr #[]),
  ("transfer", Json.mkObj [])]

/-! ### Each column's `ε`, normalised (#1166)

`Epsilon.epsilon` writes a double column's bound in several shapes: a kind's
value as a number or as `{"value", "proved"}`, `"proved"` as one flag or one
per kind, `"proved_on"` naming the engines a statistic's bound is proved on
(D30). `epsBounds` reads them into one shape, per engine where one is named:
`{"bounds": {kind: {"value", "proved"}}, "unbounded", "why"}`, with a group's
own bound (`"per_group"`, `"theorem"`, #929) where the checker gives one. -/

/-- The kinds of bound a tolerance compares (`sv.within`). -/
def epsKinds : List String := ["abs", "rel", "ulps"]

/-- A column's `ε`, normalised; `proved` per kind, on `engine` where given (a
bound with `"proved_on"` is proved there only). -/
def epsBounds (engine : Option String) (eps : Json) : Json :=
  let flag (k : String) : Bool :=
    match eps.getObjVal? "proved" with
    | .ok (.bool b) => b
    | .ok j => (j.getObjValAs? Bool k).toOption.getD false
    | .error _ => false
  let on : Option (List String) := (eps.getObjValAs? (List String) "proved_on").toOption
  let provedAt (k : String) : Bool := match engine, on with
    | some e, some es => if k == "abs" then es.contains e else flag k
    | _, _ => flag k
  let bounds := epsKinds.filterMap fun k =>
    match eps.getObjVal? k with
    | .ok (.num n) => some (k, Json.mkObj [("value", .num n), ("proved", toJson (provedAt k))])
    | .ok j@(.obj _) => match j.getObjVal? "value" with
      | .ok (.num n) => some (k, Json.mkObj [("value", .num n),
          ("proved", toJson ((j.getObjValAs? Bool "proved").toOption.getD (provedAt k)))])
      | _ => none
    | _ => none
  let named := epsKinds.any fun k => (eps.getObjVal? k).isOk
  -- A group's own bound (#929, no row cap) and the theorem behind it pass through.
  let extra := ["per_group", "theorem"].filterMap fun k =>
    (eps.getObjVal? k).toOption.map (k, ·)
  Json.mkObj ([("bounds", Json.mkObj bounds), ("unbounded", toJson (named && bounds.isEmpty)),
    ("why", (eps.getObjVal? "why").toOption.getD .null)] ++ extra)

/-- Every column's `ε` of `Epsilon.epsilon`'s answer, normalised (`epsBounds`). -/
def epsilonBounds (engine : Option String) (eps : Json) : Json :=
  match eps with
  | .obj kvs => Json.mkObj (kvs.toList.map fun (c, e) => (c, epsBounds engine e))
  | _ => Json.mkObj []

-- A column the checker names no finite bound for is unbounded; a statistic's
-- bound is proved only on the engines `"proved_on"` names.
#guard epsBounds none (Json.mkObj [("abs", .null), ("why", toJson "no cap")]) ==
  Json.mkObj [("bounds", Json.mkObj []), ("unbounded", toJson true), ("why", toJson "no cap")]
#guard epsBounds (some "spark") (Json.mkObj [("abs", toJson (0.5 : Float)),
    ("proved", Json.mkObj [("abs", toJson true)]), ("proved_on", toJson ["duckdb"])]) ==
  Json.mkObj [("bounds", Json.mkObj [("abs", Json.mkObj [("value", toJson (0.5 : Float)),
    ("proved", toJson false)])]), ("unbounded", toJson false), ("why", .null)]
-- `"proved"` as one flag, and a kind's value with its own flag.
#guard epsBounds none (Json.mkObj [("abs", toJson (2.0 : Float)), ("proved", toJson true),
    ("rel", Json.mkObj [("value", toJson (0.5 : Float)), ("proved", toJson false)])]) ==
  Json.mkObj [("bounds", Json.mkObj [("abs", Json.mkObj [("value", toJson (2.0 : Float)),
    ("proved", toJson true)]), ("rel", Json.mkObj [("value", toJson (0.5 : Float)),
    ("proved", toJson false)])]), ("unbounded", toJson false), ("why", .null)]

/-- Every column's `ε` on an engine without a profile, which states nothing that a bound could rest
on (rulings 409 and 456, #6327): a column of stored doubles keeps its zero, as no proof, and any
other, each of `computed` (`Epsilon.computedOn`) among them, has no bound. -/
def unstatedBounds (engine : String) (computed : List String) (eps : Json) : Json :=
  let bare (c : String) (e : Json) : Json := match e.getObjVal? "bounds" with
    | .ok (.obj kvs) =>
      let zeros := kvs.toList.filter fun (_, b) => match b.getObjVal? "value" with
        | .ok (.num n) => n.mantissa == 0
        | _ => false
      if computed.contains c || zeros.isEmpty || zeros.length != kvs.toList.length then
        Json.mkObj [("bounds", Json.mkObj []), ("unbounded", toJson true),
          ("why", toJson s!"sverify has no profile of {engine}")]
      else e.setObjVal! "bounds"
        (Json.mkObj (zeros.map fun (k, b) => (k, b.setObjVal! "proved" (toJson false))))
    | _ => e
  match epsilonBounds none eps with
  | .obj kvs => Json.mkObj (kvs.toList.map fun (c, e) => (c, bare c e))
  | j => j

/-! ### What a postcondition observes of a realization (#1071, ruling 265)

The class, the shims and the problems above describe what the engine's rows say. A
postcondition states what it observes (`sv.equivalent`), and the rows that hold only up to an
observation are met against it here: a row whose observation the postcondition's refines gives
the plan as it is, one that does not is shimmed or refuses the plan, and a row that bounds the
doubles per plan is met against the plan's `ε` and the tolerance the postcondition states.
Tolerances compare exactly: a stated tolerance arrives as the exact decimal of the double the
user passed, `ε` as the checker's own rounded-up decimal, and both are read as rationals. The
numeric tolerance is a type of this module's own; `FloatObs` and `Obs.le` are unchanged.
Python words the problems (`sverify.routes`), from the codes and data here. -/

/-- A tolerance on doubles (`sv.within`): at most `abs` apart, `rel` of the larger magnitude
apart, or `ulps` units in the last place apart. A bound is its exact decimal. -/
structure Tol where
  abs : Option Lean.JsonNumber := none
  rel : Option Lean.JsonNumber := none
  ulps : Option Nat := none
  deriving BEq

/-- The exact value of a decimal JSON number. -/
def _root_.Lean.JsonNumber.toRat (n : Lean.JsonNumber) : Rat :=
  (n.mantissa : Rat) / ((10 ^ n.exponent : Nat) : Rat)

/-- The bound of kind `k` (`"abs"`, `"rel"`, `"ulps"`), as a rational. -/
def Tol.get (t : Tol) : String → Option Rat
  | "abs" => t.abs.map (·.toRat)
  | "rel" => t.rel.map (·.toRat)
  | "ulps" => t.ulps.map fun n => (n : Rat)
  | _ => none

/-- Every pair this tolerance accepts, `b` accepts: each bound given here is given in `b`, at
least as large (`Within.refines`). -/
def Tol.refines (a b : Tol) : Bool :=
  epsKinds.all fun k => match a.get k with
    | none => true
    | some x => (b.get k).any (x ≤ ·)

/-- How a postcondition observes doubles: exactly, within the plan's own bound, or within a
tolerance. -/
inductive Fl | exact | plan | within (t : Tol)
  deriving BEq

/-- `x` refines `y` on doubles (`Observation.coarser_than`'s floats rule): exact refines every
level, a level refines itself, a tolerance refines a larger one. -/
def Fl.refines : Fl → Fl → Bool
  | .exact, _ => true
  | .plan, .plan => true
  | .within a, .within b => a.refines b
  | _, _ => false

/-- The coarser of two levels on doubles (`_coarsest`). -/
def Fl.coarsest (x y : Fl) : Fl := if x.refines y then y else x

/-- A stated observation: the components but the doubles (`Obs.floats` is exact here), and the
doubles. -/
structure Seen where
  q : Obs := Obs.exact
  floats : Fl := .exact

/-- The components of `a` that are coarser than `b`'s, but the doubles (`coarser_than`),
in the order Python names them. -/
def _root_.Substrait.Obs.coarserThan (a b : Obs) : List String :=
  [("rows", !a.rows.le b.rows), ("elements", !a.elements.le b.elements),
   ("zeros", !a.zeros.le b.zeros), ("timestamps", !a.times.le b.times),
   ("strings", !(a.strings.rank ≤ b.strings.rank)), ("decimals", !a.decimals.le b.decimals),
   ("errors", !(a.errors.rank ≤ b.errors.rank))].filterMap fun (n, c) => if c then some n else none

/-- The coarser of two observations on each component but the doubles. -/
def _root_.Substrait.Obs.coarsest (a b : Obs) : Obs where
  rows := if a.rows.le b.rows then b.rows else a.rows
  elements := if a.elements.le b.elements then b.elements else a.elements
  zeros := if a.zeros.le b.zeros then b.zeros else a.zeros
  times := if a.times.le b.times then b.times else a.times
  strings := if a.strings.rank ≤ b.strings.rank then b.strings else a.strings
  decimals := if a.decimals.le b.decimals then b.decimals else a.decimals
  errors := if a.errors.rank ≤ b.errors.rank then b.errors else a.errors

/-- A double column's `ε` as `epsBounds` gives it: its bounds by kind with whether each is
proved, whether it has none, and why. -/
structure EpsCol where
  bounds : List (String × Lean.JsonNumber × Bool) := []
  unbounded : Bool := false
  why : Option String := none

def EpsCol.ofJson (j : Json) : EpsCol :=
  let bs := match j.getObjVal? "bounds" with
    | .ok (.obj kvs) => kvs.toList.filterMap fun (k, b) =>
      match b.getObjVal? "value", (b.getObjValAs? Bool "proved").toOption with
      | .ok (.num n), some p => some (k, n, p)
      | _, _ => none
    | _ => []
  { bounds := bs, unbounded := (j.getObjValAs? Bool "unbounded").toOption.getD false
    why := (j.getObjValAs? String "why").toOption }

/-- The columns' `ε` as `epsilonBounds` gives them. -/
def epsCols (eps : Json) : List (String × EpsCol) :=
  match eps with
  | .obj kvs => kvs.toList.map fun (c, e) => (c, EpsCol.ofJson e)
  | _ => []

#guard
  let col (v : Float) : Json := Json.mkObj [("abs", toJson v), ("proved", toJson true)]
  let got := unstatedBounds "x" ["c"] (Json.mkObj [("a", col 0.5), ("b", col 0.0), ("c", col 0.0)])
  (epsCols got).map (fun (c, e) => (c, e.unbounded, e.bounds.map (·.2.2))) ==
    [("a", true, []), ("b", false, [false]), ("c", true, [])]

/-- A column with a bound above zero. -/
def EpsCol.positive (e : EpsCol) : Bool := e.bounds.any fun (_, v, _) => v.mantissa != 0

/-- What a bound that rows give per plan (`"floats": {"bound": "plan"}`) meets or misses of
the postcondition (`_plan_bound`): the problems, as data for Python to word. -/
inductive PProb
  /-- A column with no bound, under a stated tolerance or exact doubles (#2486). -/
  | unbounded (col : String) (why : Option String)
  /-- A column a postcondition reads, held to the reference's exact value: the condition's index. -/
  | held (col : String) (cond : Nat)
  /-- A column with no bound that a postcondition reads: the condition's index. -/
  | heldUnbounded (col : String) (cond : Nat) (why : Option String)
  /-- A column whose bounds meet none of the stated tolerance's kinds. -/
  | notMet (col : String)
  deriving BEq

/-- The plan-bound problems of the columns, and whether the bound that meets the stated one
rests on an unproved bound (`_plan_bound`). A column with no bound rests on none: nothing is
claimed of its distance, and what needs one is a problem. -/
def planBound (stated : Fl) (eps : List (String × EpsCol)) (held : List (String × Nat)) :
    List (PProb × EpsCol) × Bool :=
  eps.foldl (init := ([], false)) fun (ps, unp) (col, e) =>
    if e.unbounded then
      -- A tolerance is not met; a postcondition that reads the column is held to a value
      -- the engine's is only near (#1045), as for a column with a bound.
      let ps := match stated with | .plan => ps | _ => ps ++ [(.unbounded col e.why, e)]
      (match held.lookup col with | some i => ps ++ [(.heldUnbounded col i e.why, e)] | none => ps, unp)
    else if !e.positive then (ps, unp)
    else match held.lookup col with
      | some i => (ps ++ [(.held col i, e)], unp)
      | none =>
        let met : List Bool := e.bounds.filterMap fun (k, v, pr) =>
          match stated with
          | .plan => some pr
          | .within t => (t.get k).bind fun s => if v.toRat ≤ s then some pr else none
          | .exact => none
        if met.isEmpty then (ps ++ [(.notMet col, e)], unp)
        else if met.any id then (ps, unp) else (ps, true)

/-- The tolerance the plan's `ε` gives (`_with_bound`): per kind every bounded column has, the
largest. `plan` where none does. -/
def planTol (eps : List (String × EpsCol)) : Fl :=
  let found := (eps.map (·.2)).filter (·.positive)
  let kinds := if eps.any (·.2.unbounded) then [] else epsKinds.filter fun k => !found.isEmpty && found.all fun e => e.bounds.any (·.1 == k)
  if kinds.isEmpty then .plan
  else
    let most (k : String) : Option Lean.JsonNumber :=
      (found.filterMap fun e => (e.bounds.find? (·.1 == k)).map (·.2.1)).foldl
        (fun (m : Option Lean.JsonNumber) v => match m with
          | none => some v | some w => if w.toRat < v.toRat then some v else some w) none
    .within { abs := if kinds.contains "abs" then most "abs" else none
              rel := if kinds.contains "rel" then most "rel" else none
              ulps := if kinds.contains "ulps" then (most "ulps").map fun n => n.toRat.ceil.toNat
                else none }

/-- Every bound of every column is proved, and there is a column (`_all_proved`). -/
def allProved (eps : List (String × EpsCol)) : Bool :=
  !eps.isEmpty && eps.all fun (_, e) => e.bounds.all (·.2.2)

def Tol.json (t : Tol) : Json :=
  Json.mkObj ([("abs", t.abs.map Json.num), ("rel", t.rel.map Json.num),
    ("ulps", t.ulps.map fun n => toJson n)].filterMap fun (k, v) => v.map (k, ·))

def Fl.json : Fl → Json
  | .exact => toJson "exact" | .plan => toJson "plan" | .within t => t.json

/-- An observation as Python reads it (`from_json`): the components that are not exact, and
the doubles where they are not. -/
def Seen.json (s : Seen) : Json :=
  let comps := s.q.sparseJson
  match s.floats with
  | .exact => comps
  | .plan => comps.setObjVal! "floats" (Json.mkObj [("bound", toJson "plan")])
  | .within t => comps.setObjVal! "floats" t.json

/-- The problem as data. -/
def PProb.json : PProb × EpsCol → Json
  | (p, e) =>
    let bounds := Json.arr (e.bounds.map fun (k, v, pr) =>
      Json.mkObj [("kind", toJson k), ("value", .num v), ("proved", toJson pr)]).toArray
    match p with
    | .unbounded col why => Json.mkObj [("code", toJson "unbounded"), ("column", toJson col),
        ("why", toJson why)]
    | .heldUnbounded col i why => Json.mkObj [("code", toJson "held_unbounded"),
        ("column", toJson col), ("condition", toJson i), ("why", toJson why)]
    | .held col i => Json.mkObj [("code", toJson "held"), ("column", toJson col),
        ("condition", toJson i), ("bounds", bounds)]
    | .notMet col => Json.mkObj [("code", toJson "not_met"), ("column", toJson col),
        ("bounds", bounds)]

/-- Where the plan realizes the options, met against what the postcondition observes
(`realization`). `v` is the engine's verdict (`engineJson`): its class, evidence, shims and
problems are the start. `"observation"` is the coarsest over the observed rows whatever the
class, so a shim beside one doesn't hide its tolerance (#6427); a row that a shim repairs here
adds its doubles only. -/
def realizeJson (E : EngineProfile) (rows : List (Dep × ObsRow))
    (v : Json) (stated : Seen) (eps : List (String × EpsCol)) (held : List (String × Nat)) :
    Json × List Json := Id.run do
  let cls0 := match (v.getObjValAs? String "class").toOption with
    | some "refused" => RouteClass.refused | some "shim" => .shim
    | some "observed" => .observed | _ => .exact
  let mut worst := cls0
  let mut bounded := true
  let mut shims : List Json := ((v.getObjValAs? (Array Json) "shims").toOption.getD #[]).toList
  let mut problems : List Json := ((v.getObjValAs? (Array Json) "problems").toOption.getD #[]).toList
  let mut seen : List Seen := []
  let mut boundProved : List Bool := []
  let mut told : List PProb := []
  for (d, r) in rows do
    if rowClass E d r == .observed then
      let planRow := r.q.floats != .exact
      let rest := { r.q with floats := .exact }
      let (pb, untested) := if planRow then planBound stated.floats eps held else ([], false)
      if untested then bounded := false
      let missed := rest.coarserThan stated.q
      let repaired := !missed.isEmpty && r.shim.isSome
      let gives : Seen := { q := if repaired then Obs.exact else rest
                            floats := if planRow then planTol eps else .exact }
      if !repaired || planRow then seen := seen ++ [gives]
      if gives.floats != .exact && gives.floats != .plan then
        boundProved := boundProved ++ [!untested && allProved eps]
      let loc := where_ d ++ [("facts", toJson r.evidence.facts)]
      if !missed.isEmpty then
        match r.shim with
        | some s =>
          if worst.rank < RouteClass.shim.rank then worst := .shim
          shims := shims ++ [Json.mkObj (where_ d ++ [("shim", toJson s), ("text", toJson r.shimText)])]
        | none =>
          problems := problems ++ [Json.mkObj ([("code", toJson "observation_missed"),
            ("components", toJson missed), ("observed", rest.sparseJson)] ++ loc)]
      for p in pb do
        if !told.contains p.1 then
          told := told ++ [p.1]
          problems := problems ++ [(PProb.json p).mergeObj (Json.mkObj loc)]
  let gives : Option Seen := seen.head?.map fun x => seen.tail.foldl
    (fun a b => { q := a.q.coarsest b.q, floats := a.floats.coarsest b.floats }) x
  let proved := bounded && (v.getObjValAs? String "evidence").toOption == some "proved"
  let out := Json.mkObj [("class", toJson worst.name),
    ("evidence", toJson (if proved then "proved" else "tested")),
    -- A bound by a rule no theorem covers: a single-precision column, a computed magnitude.
    ("tested_because", toJson (if bounded then ([] : List String) else ["bound"])),
    ("shims", Json.arr shims.toArray), ("problems", Json.arr problems.toArray),
    ("observation", match gives with | some g => g.json | none => .null),
    ("bound_proved", if boundProved.isEmpty then .null else toJson (boundProved.all id))]
  return (out, problems)

/-- A component's level from its name, as `Obs.json` writes it. -/
def Seen.ofJson? (j : Json) : Option Seen := do
  let str (k : String) : Option String := (j.getObjValAs? String k).toOption
  let rows ← match str "rows" with
    | some "sequence" => some RowsObs.sequence | some "ties permuted" => some .tiesPermuted
    | some "multiset" => some .multiset | _ => none
  let elements ← match str "elements" with
    | some "sequence" => some ElemsObs.sequence | some "multiset" => some .multiset | _ => none
  let zeros ← match str "zeros" with
    | some "exact" => some ZeroNaNObs.exact | some "canon" => some .canon | _ => none
  let times ← match str "timestamps" with
    | some "ns" => some TimeObs.exact | some "us" => some (.truncated .us)
    | some "ms" => some (.truncated .ms) | some "s" => some (.truncated .s) | _ => none
  let strings ← match str "strings" with
    | some "exact" => some StringObs.exact | some "nfc" => some .nfc
    | some "casefold" => some .casefold | some "ascii" => some .ascii | _ => none
  let decimals ← match str "decimals" with
    | some "exact" => some DecObs.exact | some "value" => some .value | _ => none
  let errors ← match str "errors" with
    | some "exact" => some ErrorObs.exact | some "kind" => some .kind
    | some "raises" => some .raises | _ => none
  let num (k : String) (t : Json) : Option Lean.JsonNumber :=
    match t.getObjVal? k with
    | .ok (.str s) => (match Json.parse s with | .ok (.num n) => some n | _ => none)
    | _ => none
  let floats ← match j.getObjVal? "floats" with
    | .ok (.str "exact") => some Fl.exact
    | .ok (.str "plan") => some Fl.plan
    | .ok t@(.obj _) =>
      let tol : Tol := { abs := num "abs" t, rel := num "rel" t, ulps := (t.getObjValAs? Nat "ulps").toOption }
      some (Fl.within tol)
    | _ => none
  let q : Obs := { rows := rows, elements := elements, zeros := zeros, times := times, strings := strings, errors := errors, decimals := decimals }
  return { q := q, floats := floats }

/-- The double columns a postcondition holds to the reference's exact value under the plan's
bound (`observed`): those it reads, where it is proved, not `approx` and not robust, by the
index of the first such condition. `conds` is each condition's `{"kind", "approx", "reads"}`
(`"reads"` null: every column), `proved` and `robust` those of the expression conditions in
order, `keys` the proofs of the `unique` conditions. -/
def heldCols (doubles : List Nat) (names : List String) (conds : List Json) (proved robust keys : List Bool) :
    List (String × Nat) := Id.run do
  let mut held : List (String × Nat) := []
  let mut ei := 0
  let mut ki := 0
  let mut i := 0
  for m in conds do
    let kind := (m.getObjValAs? String "kind").toOption.getD "other"
    let approx := (m.getObjValAs? Bool "approx").toOption.getD false
    let (p, rb) := if kind == "expr" then (proved.getD ei false, robust.getD ei false)
      else if kind == "unique" then (keys.getD ki false, false) else (false, false)
    if kind == "expr" then ei := ei + 1
    if kind == "unique" then ki := ki + 1
    if !approx && p && !rb then
      let reads : List Nat := match m.getObjVal? "reads" with
        | .ok (.arr a) => a.toList.filterMap fun x => x.getNat?.toOption
        | _ => doubles
      for c in reads do
        if doubles.contains c then
          if let some n := names[c]? then
            if (held.lookup n).isNone then held := held ++ [(n, i)]
    i := i + 1
  return held

/-! ### What a rerun reproduces (#1071, ruling 281)

A stored node's sink commits each epoch once, so a rerun of the plan must reproduce its result
up to the lenses the consumer requires (`reproducible=`, D20). `rerunCheck` decides it, and
Python only words its problems (`sverify.routes.reproducibility`):

* the result must be determined up to row order and the member of each class of doubles (D48):
  otherwise no rerun reproduces it (`"not_determined"`);
* where the plan picks a member of a class of doubles (a `-0.0` or a `0.0`, a NaN), lenses that
  read the members (exact doubles and exact zeros) are not met (`"class_picks"`);
* on each option the plan depends on, the engine's run-to-run variation (its observation row's
  `rerun`, or its rerun statement, `EngineProfile.rerunAt?`, ruling 291) must refine the
  lenses on every component but the doubles (`"rerun_missed"`), and a variation that bounds the
  doubles per plan is met against the plan's `ε` as a postcondition's is (`planBound`, with no
  column held);
* an option where a rerun may give another kind of value (`RerunStmt`'s `open`) is met by no lens
  (`"rerun_open"`);
* an option the engine states nothing for is met by no lens either, the sinks' default included
  (`"rerun_unknown"`, ruling 291): an engine's entry must say what two runs give at every option
  a plan may read. An engine without a profile here states nothing, so its reruns are refused
  the same way, as one problem with `"profile": false`;
* where a row decision of the plan reads a double (`Epsilon.rowsExact` fails: a filter, key,
  sort or rounding near its threshold) and the engine's doubles vary between runs, a rerun may
  keep, order or number other rows, which no lens absorbs (`"threshold"`). An output column's
  `ε` does not show it: a rank by a double sum has no double column.

The evidence is `proved` only where every option has a statement, each is given
(`Evidence.given`), and the bound that meets the lenses is proved. -/

-- Only `Epsilon.lean` makes a `PairwiseRel`: its constructor is private there (Q1), so no
-- other module can pass a relative bound of another kind as one.
#check_failure (⟨1⟩ : Epsilon.PairwiseRel)
#check_failure ({ value := 1 } : Epsilon.PairwiseRel)
#check_failure Epsilon.PairwiseRel.mk 1

/-- A column's run-to-run bound, from its `ε` (ruling 281 Z6, #2631): what two runs of the
engine may differ by, which a stated tolerance must meet (D20: `q_det` holds between runs).

* `abs` is each run's distance to the reference (`StdModel.epsilon_sum_cr`, `_avg_cr`), so two
  runs are within twice it (`FloatBounds.rerun_abs`).
* `rel` is already the bound between any two runs, relative to either
  (`StdModel.epsilon_sum_rel`, `epsilon_avg_rel`), which is at most the lens's distance
  relative to the larger value: `"epsilon"`'s relative bounds are `Epsilon.PairwiseRel`s.
  A relative bound per run against the reference (`epsilonByEngine`'s) would become
  `2ρ/(1 − ρ)` by `FloatBounds.rerun_rel_of_ref`; the rerun check does not read one.
* `ulps`: no bound of that kind is proved between runs, so it is dropped, and a tolerance in
  ulps alone is not met. -/
def rerunBound (e : EpsCol) : EpsCol :=
  { e with bounds := e.bounds.filterMap fun (k, v, p) =>
      if k == "abs" then some (k, ⟨2 * v.mantissa, v.exponent⟩, p)
      else if k == "rel" then some (k, v, p) else none }

/-- The lenses a rerun must reproduce by default, the sinks' (`PLAN_BOUND`): rows and list
elements as multisets, one zero and one NaN, doubles within the plan's bound. -/
def Seen.planBound : Seen :=
  { q := { rows := .multiset, elements := .multiset, zeros := .canon }, floats := .plan }

/-- Whether `s` reads the members of a class of doubles (`Lenses.reads_members`, D48): exact
doubles and exact zeros. -/
def Seen.readsMembers (s : Seen) : Bool := s.floats == .exact && s.q.zeros == .exact

/-- The problem of a plan that picks a member of a class of doubles (`exact` false), under lenses
that read the members. -/
def classPicks (exact : Bool) (required : Seen) : List Json :=
  if !exact && required.readsMembers then [Json.mkObj [("code", toJson "class_picks")]] else []

/-- The problem of a dependency where the engine gives one value only up to `v`, coarser than
`required` on some component but the doubles. -/
def rerunMissed (required : Seen) (d : Dep) (v : Obs) : Option Json :=
  let rest := { v with floats := .exact }
  let missed := rest.coarserThan required.q
  if missed.isEmpty then none else some (Json.mkObj ([("code", toJson "rerun_missed"),
    ("components", toJson missed), ("observed", rest.sparseJson)] ++ where_ d))

/-- Does every call of the function `c` return a boolean? -/
def returnsBool : Functions.Ctor → Bool
  | .un f => f.out == .bool
  | .bin f => f.out == .bool
  | _ => false

#guard returnsBool (.bin .eq) && !returnsBool (.bin .greatest) && !returnsBool (.bin .fadd)

/-- Do the calls `cs` meet the group `g` only through functions that return a boolean? A
relation's group (`rel.keys`) has no function. -/
def onlyBools (cs : List Functions.Ctor) (g : String) : Bool :=
  let cs := cs.filter fun c => (Functions.rowOf c).any (·.group == g)
  !cs.isEmpty && cs.all returnsBool

-- `GREATEST` in a window's aggregate counts, beside a comparison in a filter too.
#guard
  let positive : Expr := .bin .lt (.lit (.float 0)) (.field 0)
  let greatest : Measure := { fn := .max, arg := .bin .greatest (.field 0) (.field 1) }
  let plan (m : Measure) : Rel := .window (.filter (.read "t") positive) [] [] [.agg m [] .all]
  onlyBools (plan { fn := .max, arg := .field 0 }).calls "cmp" &&
    !onlyBools (plan greatest).calls "cmp" && !onlyBools [] "rel.keys"

/-- The problem of a dependency at which the engine states nothing about reruns. -/
def rerunUnknown (d : Dep) : Json := Json.mkObj ([("code", toJson "rerun_unknown")] ++ where_ d)

/-- The problem of a dependency where a rerun may give another kind of value. -/
def rerunOpen (d : Dep) (ev : Evidence) : Json :=
  Json.mkObj ([("code", toJson "rerun_open"), ("facts", toJson ev.facts)] ++ where_ d)

/-- **Where the engine leaves open which member of a class of doubles it returns**, under lenses
that read the members: a class pick, a dependency whose zeros the engine's rerun statement
gives only up to their class, and one on an option that chooses a member (`choosesMember`) where
the engine states nothing, or a value of another kind: silence is no statement (ruling 517, L).
No route carries such a plan as exact (ruling 517, J3): the statement is a fact of the engine,
whichever profile the verdict is under. The rerun check words the same problems, beside those
about two runs. -/
def openMembers (exact : Bool) (required : Seen)
    (rows : List (Dep × Option (RerunStmt × Evidence))) : List Json :=
  if !required.readsMembers then [] else
    classPicks exact required ++ rows.filterMap fun
      | (d, some (.upTo v, _)) => if v.zeros == .exact then none else rerunMissed required d v
      | (d, some (.open, ev)) => if choosesMember d.option then some (rerunOpen d ev) else none
      | (d, none) => if choosesMember d.option then some (rerunUnknown d) else none

/-- **May the engine's picks change what the plan does with them?** Where an operator above a pick
may tell the members of a class apart (`upToClass` false, `Epsilon.picksUpToClass`) and `stated`,
the engine's statement about a pick's member, isn't exact: a filter, a join or an arithmetic step
then reads a value that no row of the group need hold, and the rows may differ whatever the
postcondition reads (ruling 655, F3). -/
def picksRead (upToClass : Bool) (stated : Option (RerunStmt × Evidence)) : Bool :=
  !upToClass && match stated with
    | some (.upTo v, _) => v.zeros != .exact
    | _ => true

/-- The rerun check's problems, as data, and whether its answer is proved. `det` is the
report's `class_determined`, `exact` its `deterministic`, `rowsExact` whether every row
decision reads the reference's value on the engine (`Epsilon.rowsExact`); `rows` pairs each
dependency with what the engine's reruns give there, with its evidence, where something says. -/
def rerunCheck (det exact rowsExact : Bool) (required : Seen) (eps : List (String × EpsCol))
    (rows : List (Dep × Option (RerunStmt × Evidence))) : List Json × Bool := Id.run do
  let mut problems : List Json :=
    if !det then [Json.mkObj [("code", toJson "not_determined")]]
    else classPicks exact required
  let varies := rows.any fun (_, s?) => match s? with
    | some (.upTo v, _) => v.floats != .exact
    | _ => false
  if !rowsExact && varies then
    problems := problems ++ [Json.mkObj [("code", toJson "threshold")]]
  let mut proved := true
  let runs := eps.map fun (c, e) => (c, rerunBound e)
  for (d, s?) in rows do
    let some (s, ev) := s?
      | proved := false
        problems := problems ++ [rerunUnknown d]
        continue
    let .upTo v := s
      | proved := false
        problems := problems ++ [rerunOpen d ev]
        continue
    let (pb, unproved) :=
      if v.floats != .exact then planBound required.floats runs [] else ([], false)
    if unproved || !ev.given then proved := false
    problems := problems ++ (rerunMissed required d v).toList ++ pb.map fun p => (PProb.json p).mergeObj (Json.mkObj (where_ d))
  return (problems, proved)

/-- `rerunCheck` as the request's `"rerun"` per engine. An engine without a profile here
states no reruns, so a rerun on it is refused under every lens (`"rerun_unknown"`,
`"profile": false`, ruling 291); a single run is tested. -/
def rerunJson (E : Option EngineProfile) (ds : List Dep) (det exact rowsExact : Bool)
    (required : Seen) (eps : List (String × EpsCol)) : Json :=
  let (problems, proved) := match E with
    | some E =>
        let (ps, proved) := rerunCheck det exact rowsExact required eps
          (ds.map fun d => (d, E.rerunAt? d.group d.option))
        (ps, proved && !E.unvouched)
    | none => ((rerunCheck det exact rowsExact required eps []).1 ++
        [Json.mkObj [("code", toJson "rerun_unknown"), ("profile", toJson false)]], false)
  Json.mkObj [("problems", Json.arr problems.toArray),
    ("evidence", toJson (if proved then "proved" else "tested"))]

section rerunExamples
/-- A Polars `sum_order` dependency, with a row whose reruns give `rerun` on `ev`. -/
private def sumDep : Dep := ⟨"", "sum_order", [], false⟩
private def sumRow (rerun : Option Obs) (ev : Evidence := .proved "t" []) :
    Option (RerunStmt × Evidence) :=
  rerun.map (.upTo ·, ev)
private def codes (x : List Json × Bool) : List String × Bool :=
  (x.1.map fun j => (j.getObjValAs? String "code").toOption.getD "", x.2)
/-- A column within `abs` of the reference on `pa` and `rel` on `pr`. -/
private def col (abs rel : Lean.JsonNumber) (pa pr : Bool) : List (String × EpsCol) :=
  [("total", { bounds := [("abs", abs, pa), ("rel", rel, pr)] })]
private def eps : List (String × EpsCol) := col ⟨1, 3⟩ ⟨1, 10⟩ true false
private def within (t : Tol) : Seen := { Seen.planBound with floats := .within t }
/-- `sv.equivalent()`: rows as a multiset, everything else exact. -/
private def equivalent : Seen := { q := { rows := .multiset } }
private def planVaries : Option (RerunStmt × Evidence) := sumRow (some { floats := .within "plan" })
/-- The check of a sum whose order varies between runs, under `s`. -/
private def sums (s : Seen) : List String × Bool :=
  codes (rerunCheck true true true s eps [(sumDep, planVaries)])

-- Two runs are within twice the absolute bound (ε = 0.001), the relative one as it is
-- (#2631): a tolerance with ε ≤ τ < 2ε is not met, τ = 2ε is; the relative bound meets
-- what it met per run; a tolerance in ulps alone is not met.
#guard sums (within { abs := some ⟨15, 4⟩ }) == (["not_met"], true)
#guard sums (within { abs := some ⟨2, 3⟩ }) == ([], true)
#guard sums (within { rel := some ⟨1, 10⟩ }) == ([], false)
#guard sums (within { ulps := some 1000 }) == (["not_met"], true)
#guard (eps.map fun (_, e) => (rerunBound e).bounds) ==
  [[("abs", ⟨2, 3⟩, true), ("rel", ⟨1, 10⟩, false)]]
-- A summation order that varies between runs (`test_a_float_sum_on_polars_streaming`): a
-- tolerance the proved absolute bound meets is proved, one only the tested relative bound
-- meets is tested, and exact doubles are refused.
#guard sums (within { abs := some ⟨1, 2⟩ }) == ([], true)
#guard sums (within { rel := some ⟨1, 9⟩ }) == ([], false)
#guard sums equivalent == (["not_met"], true)
-- Ruling 281's pair: a stated tolerance stricter than the plan's bound is refused, a looser
-- one met; the plan's own bound (the sinks' default) is met.
#guard sums (within { abs := some ⟨1, 4⟩ }) == (["not_met"], true)
#guard sums (within { abs := some ⟨1, 0⟩ }) == ([], true)
#guard sums Seen.planBound == ([], true)
-- A column without a bound: nothing is claimed of it under the plan's own bound, and a
-- tolerance or exact doubles are not met (`test_a_sink_states_what_a_rerun_must_reproduce`).
#guard codes (rerunCheck true true true Seen.planBound [("m", { unbounded := true })]
  [(sumDep, planVaries)]) == ([], true)
#guard codes (rerunCheck true true true equivalent [("m", { unbounded := true })]
  [(sumDep, planVaries)]) == (["unbounded"], true)
-- A variation fixed on rows (`test_a_fixed_variation`, on rows alone): a rerun that must give
-- the rows in sequence is refused.
#guard codes (rerunCheck true true true { q := { rows := .sequence } } eps
  [(sumDep, sumRow (some { rows := .multiset }))]) == (["rerun_missed"], true)
#guard codes (rerunCheck true true true equivalent eps
  [(sumDep, sumRow (some { rows := .multiset }))]) ==
  ([], true)
-- Ties permuted sits between sequence and multiset (`test_ties_permuted_sits_between…`).
#guard codes (rerunCheck true true true equivalent eps
  [(sumDep, sumRow (some { rows := .tiesPermuted }))]) ==
  ([], true)
#guard codes (rerunCheck true true true { q := { rows := .sequence } } eps
  [(sumDep, sumRow (some { rows := .tiesPermuted }))]) == (["rerun_missed"], true)
-- An option without a statement is met by no lens, the sinks' default included (ruling 291).
#guard codes (rerunCheck true true true equivalent eps [(sumDep, none)]) ==
  (["rerun_unknown"], false)
#guard codes (rerunCheck true true true Seen.planBound eps [(sumDep, sumRow none)]) ==
  (["rerun_unknown"], false)
-- An exact variation carries its own evidence (`test_an_exact_variation_with_its_evidence`).
#guard codes (rerunCheck true true true equivalent eps [(sumDep, sumRow (some {}))]) ==
  ([], true)
#guard codes (rerunCheck true true true equivalent eps
  [(sumDep, sumRow (some {}) (.tested [] none))]) == ([], false)
#guard codes (rerunCheck true true true equivalent eps [(sumDep, sumRow (some {}) .none)]) ==
  ([], false)
-- A recorded fact is given, as a theorem is.
#guard codes (rerunCheck true true true equivalent eps
  [(sumDep, sumRow (some {}) (.tested ["f"] (some 1)))]) == ([], true)
-- A route is refused for an open member and for nothing else the rerun check finds: not for a
-- summation order, a row order or an option without a statement that chooses no member, and
-- under no lens that reads one zero.
#guard (openMembers true equivalent
    [(sumDep, sumRow (some { zeros := .canon })), (sumDep, planVaries), (sumDep, none),
      (sumDep, sumRow (some { rows := .multiset }))]).map
  (fun j => (j.getObjValAs? String "code").toOption) == [some "rerun_missed"]
#guard (openMembers false equivalent [(sumDep, sumRow (some {}))]).length == 1
-- An option that chooses a member, at which the engine states nothing or an open value (#5558).
#guard
  let zero : Dep := ⟨"fp.arith", "zero_sign", [], false⟩
  let codes (s : Seen) := (openMembers true s [(zero, none),
      (zero, some (RerunStmt.«open», .tested ["f"] none)), (zero, sumRow (some {}))]).map fun j =>
    (j.getObjValAs? String "code").toOption
  codes equivalent == [some "rerun_unknown", some "rerun_open"] &&
    codes { equivalent with q := { equivalent.q with zeros := .canon } } == []
#guard (openMembers false Seen.planBound [(sumDep, sumRow (some { zeros := .canon }))]).isEmpty &&
  (openMembers false { equivalent with q := { equivalent.q with zeros := .canon } }
    [(sumDep, sumRow (some { zeros := .canon }))]).isEmpty
-- Rows ranked by a double sum: no output column has a bound, and two runs may rank otherwise,
-- under every lens; doubles that are one on every run decide the same rows.
#guard codes (rerunCheck true true false equivalent [] [(sumDep, planVaries)]) ==
  (["threshold"], true)
#guard codes (rerunCheck true true false Seen.planBound [] [(sumDep, planVaries)]) ==
  (["threshold"], true)
#guard codes (rerunCheck true true false equivalent [] [(sumDep, sumRow (some {}))]) == ([], true)
-- A result not determined up to row order fails every requirement; a class pick fails lenses
-- that read the members only.
#guard codes (rerunCheck false false true (within { abs := some ⟨1, 0⟩ }) eps []) ==
  (["not_determined"], true)
#guard codes (rerunCheck true false true equivalent eps []) == (["class_picks"], true)
-- A rerun that may give another kind of value is met by no lens, the sinks' default included
-- (ruling 291).
#guard codes (rerunCheck true true true Seen.planBound eps
  [(sumDep, some (RerunStmt.«open», .tested ["f"]))]) ==
  (["rerun_open"], false)
#guard codes (rerunCheck true true true (within { abs := some ⟨1, 9⟩ }) eps
  [(sumDep, some (RerunStmt.«open», .proved "t" []))]) == (["rerun_open"], false)
#guard codes (rerunCheck true false true Seen.planBound eps []) == ([], true)
-- An engine's entry answers for every option a plan may read: one it states nothing for is
-- refused (ruling 291), and so is an engine without a profile here, which states nothing:
-- one problem, `"profile": false`, under every lens.
private def unstated : Dep := ⟨"no.group", "no_option", [], false⟩
private def rerunCodes (j : Json) : List String × String :=
  (((j.getObjValAs? (Array Json) "problems").toOption.getD #[]).toList.map fun p =>
    (p.getObjValAs? String "code").toOption.getD "",
   (j.getObjValAs? String "evidence").toOption.getD "")
#guard rerunCodes (rerunJson (some polarsRows) [unstated] true true true Seen.planBound eps) ==
  (["rerun_unknown"], "tested")
#guard rerunCodes (rerunJson none [unstated] true true true Seen.planBound eps) ==
  (["rerun_unknown"], "tested")
#guard rerunCodes (rerunJson none [] true true true (within { abs := some ⟨1, 0⟩ }) eps) ==
  (["rerun_unknown"], "tested")
end rerunExamples

/-- The problems of an engine without a profile (ruling 456, #4171), with one code,
`no_profile_doubles`, over the columns the plan computes (`computed`, `Epsilon.computedOn`): each
that a postcondition holds to the reference's value (`held`), each double under a stated tolerance
or exact doubles (`stated`), and rows that depend on a computed double (`decides`). -/
def unprofiledProblems (engine : String) (computed : List (Nat × String × Kind))
    (held : List (String × Nat)) (stated decides : Bool) : List Json :=
  let problem (reason : String) (more : List (String × Json)) : Json :=
    Json.mkObj ([("code", toJson "no_profile_doubles"), ("profile", toJson false),
      ("engine", toJson engine), ("reason", toJson reason)] ++ more)
  (held.filter fun h => computed.any (·.2.1 == h.1)).map (fun (c, i) =>
    problem "held" [("column", toJson c), ("condition", toJson i)]) ++
  (computed.filter fun c => stated && c.2.2.mayDouble).map (fun (_, c, _) =>
    problem "stated" [("column", toJson c)]) ++
  if decides then [problem "threshold" []] else []

variable [Boxes.Ambient]
/-- `"engines"` and `"sorted"` of a `--contract` request, given its
`"rows_exact"` (`Epsilon.rowsExactByEngine`), its report and `"robust"`
(`EngineRobust.robust`). An engine the request names (`"engines"`) without a
profile here gets `unprofiledJson`. -/
def enginesJson (es : List EngineProfile) (P : Epsilon.Parsed) (rowsExact : Json)
    (rep : ContractCheck.Report) (robust : Json) (eps : Json)
    (claimsOf : String → EngineClaims := fun _ => {}) :
    Except String (List (String × Json)) := do
  let some reads ← Epsilon.dependsReads P | return []
  let some plan := P.R.transform | return []
  let input := P.R.input
  let all := plan.root.reads
  let ds := deps reads
  -- Without the threshold analysis's answer, the rows may differ.
  let exact (e : String) : Bool := (rowsExact.getObjValAs? Bool e).toOption.getD false
  let floors (e : String) : Bool := (Epsilon.floorsReciprocalOn es P e).getD false
  -- What the postcondition observes (#1071): `seen`, the double columns it holds to the
  -- reference's exact value, and each engine's rows met against both.
  let obs := (input.getObjVal? "observation").toOption
  let stated? : Option Seen := obs.bind fun o => (o.getObjVal? "lenses").toOption.bind Seen.ofJson?
  -- What the plan still reads under a tie-down above each output column: an open member of
  -- another read has a tie-down as its way out. Asked only where a member can be open.
  let tied ← if stated?.any (·.readsMembers) then
      (fun r => deps (r.getD [])) <$> Epsilon.dependsReads P (tied := true)
    else pure []
  let doubles : List Nat := (rep.outputKinds.zipIdx.filter fun (k, _) =>
    (k.getObjValAs? String "kind").toOption == some "float").map (·.2)
  let conds : List Json := ((obs.bind (·.getObjValAs? (Array Json) "ensures_meta" |>.toOption)).getD #[]).toList
  let robustFlags : List Bool := (((robust.getArr?).toOption.getD #[]).toList.map fun r =>
    (r.getObjValAs? Bool "robust").toOption.getD false)
  let held : List (String × Nat) := match stated? with
    | some st => if st.floats == .plan then
        heldCols doubles plan.names conds (rep.ensures.flatten.map (·.2.1)) robustFlags
          (rep.keys.map (·.2))
      else []
    | none => []
  -- What a rerun must reproduce (ruling 281): the sinks' default, or the lenses a run states.
  let rerunLenses : Seen := ((input.getObjVal? "rerun_lenses").toOption.bind Seen.ofJson?).getD
    Seen.planBound
  let rerunEps := epsCols (epsilonBounds none eps)
  let rerunOf (E : Option EngineProfile) :=
    rerunJson E ds rep.classDetermined rep.deterministic (E.any fun E => exact E.name)
      rerunLenses rerunEps
  -- The dependencies the absorbers show the plan cannot reach (#4930, ruling 511), with
  -- their basis; the plan as written, as `Rel.nativeLost` reads it.
  -- Each table's knowledge once: `P.R.kenv` would compute it again at each read (#2873, #5420).
  let K := ContractCheck.Request.memoKnowledge P.R.knowsTable P.R.know
  let ab := plan.root.absorbers P.R.cat K.cols K.facts (K.windows P.R.cat)
    P.R.tableKinds .anyByZero (ds.map (·.option)) P.R.caps
  -- `Rel.listSite` asks at the calls. How a sort or `<` orders a list is no call's option
  -- (`kindOptions`), so there "no list" holds only where the whole plan has none (ruling
  -- 642, amendment A).
  let listsOrdered (d : Dep) : Bool := listOptions.contains d.option &&
    kindOptions.any (·.1 == d.group) && plan.root.mayList P.R.cat P.R.tableKinds
  -- A pick's member is no call's option either, and the plan names it only where the kind of what
  -- it picks leaves it open (`Epsilon.pickReads`), so no basis drops it.
  let picked (d : Dep) : Bool := pickMemberOptions.any fun (g, o, _) => g == d.group && o == d.option
  let based : List (Dep × String) := (ds.filter fun d => !listsOrdered d && !picked d).filterMap fun d =>
    (ab.basis d.option).map (d, ·)
  -- Whether a tie-down above each output column closes the plan's picks: a `LIMIT` beside one
  -- keeps it open (`Rel.fixedCols`), wherever the tie-down stands.
  let tiedPicks : Thunk Bool := Thunk.mk fun _ =>
    let cols := List.range (plan.root.arity P.R.cat)
    (Rel.emit (.project plan.root (cols.map Expr.tieDown)) (cols.map (· + cols.length))).allFixed
      P.R.cat K.cols K.facts K.keys
  -- The report's places that leave a member open, beside ties of rows, which every
  -- route carries: a place tied down is dropped only where all are.
  let picks := rep.tiePlaces.any fun (_, _, kind, _) => kind == "class" || kind == "zero"
  -- A comparison returns no double: its `zero_sign` says whether the zeros are equal, so the
  -- group `cmp` chooses a member only where the plan calls another function of it (`GREATEST`).
  let boolOnly := (ds.map (·.group)).eraseDups.filter (onlyBools plan.root.calls.eraseDups)
  let membersOf (ds : List Dep) (stated : Dep → Option (RerunStmt × Evidence)) : List Json :=
    let rows := (ds.filter (!boolOnly.contains ·.group)).map fun d => (d, stated d)
    (stated?.map fun st => openMembers (!picks) st rows).getD [] |>.map fun p =>
      p.setObjVal! "tie_down" (toJson <|
        if (p.getObjValAs? String "code").toOption == some "class_picks" then tiedPicks.get
        else !tied.any fun d => (p.getObjValAs? String "group").toOption == some d.group &&
          (p.getObjValAs? String "option").toOption == some d.option)
  let upToClass := Epsilon.picksUpToClass plan
  let readPicks (stated : String → String → Option (RerunStmt × Evidence)) : Json :=
    toJson (pickMemberOptions.any fun (g, o, _) => picksRead upToClass (stated g o))
  let profiled := es.map fun E =>
    let gone := based.filter fun (d, b) => (keptAt E d b).isNone
    let ds := ds.filter fun d => !gone.any fun (g, _) => g.group == d.group && g.option == d.option
    let unreached := based.map fun (d, b) =>
      Json.mkObj (where_ d ++ [("basis", toJson b), ("kept", toJson (keptAt E d b))])
    let because := testedBecause E input rep robust (Epsilon.domainsByRuleOn es P E.name)
    let v := engineJson es E ds all (exact E.name) (claimsOf E.name) (fun _ => floors E.name)
      (if gone.isEmpty then [] else [basisTheorem])
    let proved := (v.getObjValAs? String "evidence").toOption == some "proved"
    let epsE := epsilonBounds (some E.name) eps
    let v := v.setObjVal! "profile" (toJson true)
      |>.setObjVal! "epsilon" epsE
      |>.setObjVal! "tested_because" (toJson (profileGaps E ds (rowsAt E ds) ++ because))
      |>.setObjVal! "translated_evidence"
        (toJson (if proved && because.isEmpty then "proved" else "tested"))
      |>.setObjVal! "rerun" (rerunOf (some E))
      |>.setObjVal! "picks_read" (readPicks E.rerunAt?)
      |>.setObjVal! "unreached" (Json.arr unreached.toArray)
    let v := match stated? with
      | some st =>
        let rows := rowsAt E ds
        let own := epsCols epsE
        -- A list of doubles that may differ here has no bound, which only stated doubles ask.
        let nested := if st.floats == .plan then [] else Epsilon.openNested es P E.name
        let cols := own.filter (!nested.contains ·.1) ++ nested.map fun c =>
          (c, { unbounded := true, why := some "no bound is stated for a list or struct as a whole" })
        let (realized, asked) := realizeJson E rows v st cols held
        -- The problems the stated doubles meet that the plan's own bound does not.
        let added : List Json := if st.floats == .plan then [] else
          let (_, base) := realizeJson E rows v { st with floats := .plan } cols []
          asked.filter (!base.contains ·)
        let members := membersOf ds fun d => E.rerunAt? d.group d.option
        v.setObjVal! "realized" realized |>.setObjVal! "floats_added" (Json.arr added.toArray)
          |>.setObjVal! "open_members" (Json.arr members.toArray)
      | none => v
    (E.name, v)
  let named : List String :=
    ((input.getObjValAs? (Array String) "engines").toOption.getD #[]).toList
  -- An engine without a profile has no bound on its doubles and no exactness of its rows
  -- (ruling 456): a held double the plan computes, or rows that depend on one, refuse it.
  let (computed, decides) := Epsilon.computedOn P
  let heldNone := heldCols (computed.map (·.1)) plan.names conds
    (rep.ensures.flatten.map (·.2.1)) (robustFlags.map fun _ => false) (rep.keys.map (·.2))
  let statedDoubles := stated?.any (·.floats != .plan)
  let others := named.eraseDups.filter (fun n => !es.any (·.name == n)) |>.map fun n =>
    let epsN := unstatedBounds n (computed.map (·.2.1)) eps
    let probs := unprofiledProblems n computed heldNone statedDoubles decides
    (n, unprofiledJson.setObjVal! "epsilon" epsN
      |>.setObjVal! "problems" (Json.arr probs.toArray)
      |>.setObjVal! "rerun" (rerunOf none)
      |>.setObjVal! "picks_read" (readPicks fun _ _ => none)
      |>.setObjVal! "open_members" (Json.arr (membersOf ds fun _ => none).toArray))
  return [("engines", Json.mkObj (profiled ++ others)),
    ("seen", Json.mkObj [("held", Json.mkObj (held.map fun (c, i) => (c, toJson i)))]),
    ("epsilon_bounds", epsilonBounds none eps),
    ("sorted", toJson (sortedRoot plan.root)), ("sorted_basis", toJson "computed")]

end Substrait.Realize
