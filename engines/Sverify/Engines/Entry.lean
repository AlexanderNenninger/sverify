import Lean.Elab.Term
import Sverify.Engines.Sound
import Sverify.Engines.Tables
import Sverify.Engines.Lowered

/-!
# The checker's registry entry for an engine (#1443)

The checker is built over a list of `EngineEntry`s (`checkerMain`). An entry
holds the engine (`Engine`), the side condition its run is sound under, and
the proof `Engine.Sound` of that: a term, so an entry whose theorem does not
state its engine's soundness does not type-check. `engine_entry% thm` writes
an entry from the theorem alone: the engine and the side condition are read
off its type, `soundName`, the name the checker reports (`--realizability`'s
`"theorem"`), from the same identifier, so the name and the proof cannot
differ, and `sideName` (`"side"`) from the side condition, which must be a
named predicate. The side condition is part of what an entry states: every
engine is sound under some side (`fun _ _ => False`), so the checker prints
which one.

The tables the checker reports are derived from the entry once
(`EngineEntry.rows`): the engine's choices and its rows with what reruns
give (`withReruns`). An engine and its proofs hold for every black-box
catalogue (`Boxes.Ambient`); its tables do not depend on one, and are read at
`Boxes.Ambient.none`.

A package with an engine of its own requires this repository, proves its
engine sound, and builds a checker over `builtinEntries ++ [its entry]`
(`docs/templates/engine/SubstraitCheckExamples/DummyEngine.lean` is the file it copies).
Its entry answers the same question the built-in ones do: what two runs give at every
option a plan may read, in an observation row's `rerun` or in `reruns` (ruling 291).
Where it says nothing, a rerun on that engine is refused (`rerun_unknown`), the sinks'
default included.
-/

namespace Substrait

/-- **A theorem cited by name for the claim `P`.** `cited% t` is the only way to one: it reads the name off
the proof `t`, so a name never stands beside a proof that another theorem gave. -/
structure Cited (P : Prop) where
  private mk ::
  proof : P
  name : Lean.Name

open Lean Elab Term Meta in
/-- `cited% t`: the proof `t` of the claim, cited by the theorem that `t` applies to its arguments. -/
elab "cited% " t:term : term <= ty => do
  let .app (.const ``Cited _) P ← whnfR (← instantiateMVars ty)
    | throwError "cited%: a `Cited` is expected here"
  let proof ← elabTermEnsuringType t P
  synthesizeSyntheticMVarsNoPostponing
  let proof ← instantiateMVars proof
  let rec applied : Lean.Expr → Option Name
    | .lam _ _ b _ | .mdata _ b | .letE _ _ _ b _ => applied b
    | e => e.getAppFn.constName?
  let some n := applied proof | throwError "cited%: the proof applies no theorem"
  let .thmInfo _ ← getConstInfo n | throwError "cited%: {n} is no theorem"
  return mkApp3 (mkConst ``Cited.mk) P proof (toExpr n)

/-- The theorem by which an engine's writer leaves out the checks of the expressions the checker marked. -/
structure UncheckedMarks where
  /-- What the functions the writer writes compute. Taken as written, as the writer is. -/
  writes : ∀ [Boxes.Ambient], Profile
  cited : Cited (∀ [Boxes.Ambient], writes.MarksUnchecked)

/-- An engine as the checker is built with it: the engine, the side
condition under which its run is sound, and the proof of that. -/
structure EngineEntry where
  engine : ∀ [Boxes.Ambient], Engine
  side : ∀ [Boxes.Ambient], Catalog → Rel → Prop
  sound : ∀ [Boxes.Ambient], engine.Sound side
  /-- The theorem `sound` is, by name: written by `engine_entry%` from the
  same identifier as the term. -/
  soundName : Lean.Name
  /-- The named predicate `side` is, applied or not (`Engine.NoRaiseSide`,
  `Engine.GuardFreeSide`): written by `engine_entry%` from `sound`'s type. -/
  sideName : Lean.Name
  /-- The relational options at which the engine's table says more than
  `Rel.AllowedI` reads (`ProfileTable.unmodelled`), each pending a fact or a
  shim (ruling 289 N2). It only shrinks: `modelled` fails on a new one and on
  one fixed. -/
  unmodelled : List (String × String)
  /-- `unmodelled` is the table's list, decided when the entry is built, at
  `Boxes.Ambient.none` as `EngineEntry.rows` reads the table. -/
  modelled : (letI := Boxes.Ambient.none; engine.table.unmodelled) = unmodelled
  /-- Each shim of the engine's rows, by name, with its cost. -/
  shims : List (String × ShimCost) := []
  /-- Where the engine executes, as `--options` reports it (`"streaming"`,
  `"batch"`), or empty. -/
  executes : String := ""
  /-- Later versions the engine's profile holds at (`EngineProfile.alsoProbed`). -/
  alsoProbed : List String := []
  /-- The versions the engine's profile holds at (`EngineProfile.versionRange`). -/
  versionRange : Option (String × String) := none
  /-- What the engine's clock gives (`EngineProfile.context`). -/
  context : Option ContextFact := none
  /-- The functions it runs or refuses beside its lowering (`EngineProfile.functions`). -/
  functions : EngineFunctions := {}
  /-- The settings its facts hold under (`EngineProfile.settings`). -/
  settings : List EngineSetting := []
  /-- Functions the engine has no expression for (`EngineProfile.missing`). -/
  missing : List (String × List String) := []
  /-- The facts that the engine's doubles call the reference's `libm` (`EngineProfile.sameLibm`).
  No default: `engine_entry%` writes `[]`, so an entry that states nothing has no bound
  on an elementary function (ruling 409). -/
  sameLibm : List String
  /-- The theorem that covers the engine's exact run (a plan on `Request.exactRoute`, as written).
  (`EngineProfile.exactRuns`) No default: `engine_entry%` writes `none`. -/
  exactRuns : Option Lean.Name
  /-- The theorem that covers the keys of such a run (`EngineProfile.exactKeys`). -/
  exactKeys : Option Lean.Name := none
  /-- Does a verdict under the engine's own semantics stand for its own run?
  (`EngineProfile.ownVerdict`) No default: `engine_entry%` writes `false`. -/
  ownVerdict : Bool
  /-- The engine's elementary functions that are not the reference's, S + R in ulps
  (`EngineProfile.elemUlps`). No default, as for `sameLibm`. -/
  elemUlps : List (String × Rat)
  /-- What reruns give at options without an observation row (`EngineProfile.reruns`,
  ruling 291). An engine's entry states what two runs give at every option a plan may
  read: where neither a row's `rerun` nor this list says, the rerun check refuses the plan
  under every lens (`rerun_unknown`). -/
  reruns : RerunTable := []
  /-- How the engine's plans are lowered, for the checker's per-plan answers and the engine's
  manifest (`LoweredEntry`). Without it each of them is the cautious one: no plan is lowered
  exactly, none takes branch (i) of D77 or the exact route, and every check is written. -/
  lowered : Option LoweredEntry := none
  /-- The engine lowers every plan by `lowered`. -/
  lowers : ∀ [Boxes.Ambient], engine.LowersAs lowered := by intro _; exact True.intro
  /-- The theorem by which the engine's translation runs a plan whose report is `guard_free`
  without its other guards, keeping the assumed issues'. Without one it keeps every guard. -/
  guardFree : Option (Cited (∀ [Boxes.Ambient], engine.GuardFree lowered)) := none
  /-- The theorem by which the engine's translation runs the expressions the checker marked
  (`Rel.marks`) without their checks, the one against `±∞` included, on a checked run (ruling
  223). Without one it keeps every check of every expression. -/
  marks : Option UncheckedMarks := none

open Lean Elab Term Meta in
/-- The entry whose proof is the constant `thm`, with `ps` its unmodelled list. -/
def elabEngineEntry (thm : Ident) (ps : TSyntax `term) : TermElabM Lean.Expr := do
  let n ← realizeGlobalConstNoOverloadWithInfo thm
  let side? ← forallTelescope (← getConstInfo n).type fun _ body => do
    let body ← whnfR body
    unless body.isAppOf ``Engine.Sound do
      throwError "engine_entry%: {n} does not state `Engine.Sound`"
    return body.getAppArgs.back!.getAppFn.constName?
  let some side := side? | throwError
    "engine_entry%: the side condition of {n} is no named predicate; state it as a definition"
  let stx ← `(EngineEntry.mk _ _ @$(mkCIdent n) $(quote n) $(quote side) $ps
    (by decide +kernel) [] "" [] none none {} [] [] [] none none false [] [] none trivial none none)
  elabTermEnsuringType stx (some (mkConst ``EngineEntry))

/-- `engine_entry% thm`: the entry whose proof is `thm`, with `soundName` the
constant `thm` resolves to and `sideName` the head of the side condition in
its type, which must be a named predicate. The engine and the side condition
are unified from `thm`'s type. Its table says more than the model reads at no
relational option (`ProfileTable.unmodelled`); where it does,
`engine_entry% thm unmodelled ps` names them, and the entry type-checks only
where `ps` is the table's list. -/
elab "engine_entry% " thm:ident : term => do
  elabEngineEntry thm (← `(([] : List (String × String))))

@[inherit_doc elabEngineEntry]
elab "engine_entry% " thm:ident " unmodelled " ps:term:max : term => elabEngineEntry thm ps

/-- The tables the checker reports for `e`: the engine's choices, and its
observation rows with what reruns give. They are read at
`Boxes.Ambient.none`: an engine's table and rows do not depend on the
black-box catalogue (the built-in ones' do not), while its proof holds for
every catalogue. -/
def EngineEntry.rows (e : EngineEntry) : EngineProfile :=
  letI := Boxes.Ambient.none
  { table := e.engine.table, obs := withReruns e.engine.obs, shims := e.shims,
    executes := e.executes, alsoProbed := e.alsoProbed, versionRange := e.versionRange,
    context := e.context, functions := e.functions, settings := e.settings, missing := e.missing,
    sameLibm := e.sameLibm, exactRuns := e.exactRuns, exactKeys := e.exactKeys,
    ownVerdict := e.ownVerdict, elemUlps := e.elemUlps, reruns := e.reruns }

def EngineEntry.name (e : EngineEntry) : String := e.rows.name

/-- The theorem of `guardFree`, by name. -/
def EngineEntry.guardFreeName? (e : EngineEntry) : Option Lean.Name := e.guardFree.map (·.name)

/-- The theorem of `marks`, by name. -/
def EngineEntry.marksName? (e : EngineEntry) : Option Lean.Name := e.marks.map (·.cited.name)

/-- The entry with the parts of `r` the engine's proof does not fix: its shims, where it
executes, the versions it was also probed at or holds at, what its clock gives, the functions it
runs, refuses or lacks, its settings, its elementary
functions' bounds and what reruns give. An engine's rows are
written once, and its entry takes them from there. -/
def EngineEntry.withRows (e : EngineEntry) (r : EngineProfile) : EngineEntry :=
  { e with shims := r.shims, executes := r.executes, alsoProbed := r.alsoProbed,
           versionRange := r.versionRange, context := r.context, functions := r.functions,
           settings := r.settings,
           missing := r.missing, sameLibm := r.sameLibm, exactRuns := r.exactRuns, exactKeys := r.exactKeys,
           ownVerdict := r.ownVerdict,
           elemUlps := r.elemUlps, reruns := r.reruns }

/-- **The entry of an engine that runs on `base`** (ruling 447): `e` lowered as `base` is, given that the
two engines lower every plan alike (`fun _ => rfl` for an engine that is `base`'s under another name).
The theorems by which `base`'s translation leaves out checks stay behind, and so do those of its exact runs,
which `withRows` may have copied: they are about `base`. -/
def EngineEntry.runsOn (e base : EngineEntry)
    (h : ∀ [Boxes.Ambient] (r : Rel), e.engine.lower r = base.engine.lower r) : EngineEntry :=
  { e with
    exactRuns := if e.exactRuns == base.exactRuns then none else e.exactRuns
    exactKeys := if e.exactRuns == base.exactRuns then none else e.exactKeys
    lowered := base.lowered
    lowers := Engine.LowersAs.of_same h base.lowers
    guardFree := none
    marks := none }

/-- **The entry of an engine from outside that runs on `base` under its own `name`** (ruling 683), sound for
every name (`Engine.renamed_sound`). It keeps what `EngineEntry.runsOn` keeps, and no verdict of its own,
since nobody compared its SQL. -/
def EngineEntry.renamed (base : EngineEntry) (name : String) : EngineEntry :=
  EngineEntry.runsOn { base with
    engine := base.engine.renamed name
    sound := Engine.renamed_sound base.sound name
    soundName := ``Engine.renamed_sound
    modelled := base.modelled
    ownVerdict := false
    lowered := none
    lowers := trivial
    guardFree := none
    marks := none } base fun _ => rfl

end Substrait
