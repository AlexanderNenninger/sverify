import Lean.Data.Json
import Sverify.Engines.Engine
import Sverify.Engines.ExactKind
import Sverify.Engines.Families
import Sverify.Engines.LeanExact
import Sverify.Engines.LoweringRaises
import Sverify.Frontend.Bind

/-!
# How an engine's plans are lowered, as its entry holds it (#3574)

`LoweredEntry` is what the checker's per-plan answers read of an engine beside its `Engine`: its
lowering, the entries flagged Lean-exact, and the theorems its translation may cite. The checker
folds over the entries it is built with, so an engine from outside gives the same answers by
filling in the same part, and no engine is named here or there.
-/

namespace Substrait

open Lean (Json toJson)

/-- An engine's lowering and what is proved of it. The entry that holds it proves that the engine lowers
by it (`Engine.LowersAs`). `renderings` and `asks` are taken as written, and an engine package answers for
them as it does for its translation (`docs/trusted-base.md`, plugins). `families` and `decision` hold their
proofs. -/
structure LoweredEntry where
  profile : ∀ [Boxes.Ambient], Profile
  lowering : ∀ [Boxes.Ambient], Lowering profile
  /-- The functions with a parameter, as cases. -/
  families : List Family
  /-- The cases are the lowering's own entries. -/
  familiesOf : ∀ [Boxes.Ambient], Family.Of families lowering
  /-- The writer's own data on a family's template (`Family.json`). -/
  mark : Family → Json → Json := fun _ => id
  /-- How each construct is lowered, as the generated table lists it (`--lowering-coverage-<engine>`). -/
  coverage : List (String × String × Nat) := []
  /-- The functions a writer hook renders, each with its facts and its test. -/
  renderings : List Rendering := []
  /-- What the engine's rendering of a function asks for, by the option: a call with a mode argument
  states a behaviour (`Polars.asks`). -/
  asks : List (Functions.Ctor × String × Behaviour) := []
  /-- Why the lowering has no entry for a function without a parameter. A manifest states a reason for
  each it refuses. -/
  refusals : List (Functions.Ctor × String) := []
  /-- The kind of exactness decision the engine selects, beside its exact entries (#5015), with the
  proof of what the kind claims of the engine. Without one a plan is lowered exactly by exact entries
  alone. -/
  decision : ∀ [Boxes.Ambient], Option lowering.ExactChoice := none

variable [Boxes.Ambient]

/-- The plan the lowering is given for `r`: `r` itself, or the selected kind's rewrite of it. -/
def Lowering.ExactChoice.planOf {p : Profile} {L : Lowering p} : Option L.ExactChoice → Rel → Rel
  | none, r => r
  | some d, r => d.kind.rewrite r

/-- The plan an engine that lowers by `l` runs for `r`, or none where the lowering refuses it. -/
def LoweredEntry.lower (l : LoweredEntry) (r : Rel) : Option Rel :=
  (l.lowering.lowerRel? (Lowering.ExactChoice.planOf l.decision r)).toOption

/-- The functions an engine writes with a template, and those its kind adds to the written plan
(`ExactKind.rows`), as `--lowering-table` prints them. -/
def LoweredEntry.tableJson (l : LoweredEntry) : Lean.Json :=
  .arr (LoweringExport.tableRows l.lowering ++ (l.decision.map (·.kind.rows)).getD []).toArray

/-- **The plan written for an engine is lowered as it stands** (ruling 585, amendment A): the kind's rewrite
is written before the shims, and `LoweredEntry.lower`'s own rewrite of the result changes nothing. So what
`Engine.RunsWritten` names for the written plan is what the engine's writer renders of it. -/
theorem LoweredEntry.lower_written (l : LoweredEntry) (t : ProfileTable) (cat : Catalog) (r : Rel) :
    l.lower ((Lowering.ExactChoice.planOf l.decision r).enginePlan t cat) =
      (l.lowering.lowerRel? ((Lowering.ExactChoice.planOf l.decision r).enginePlan t cat)).toOption := by
  unfold lower
  cases l.decision with
  | none => rfl
  | some d => simp only [Lowering.ExactChoice.planOf, d.kind.written]

/-- **`E` lowers every plan by `l?`**, where its entry states a lowering. So what the checker reads of the
entry's lowering, and what a manifest prints of it, is of the plan `E.lower` gives, which `E.Sound`
speaks of. -/
def Engine.LowersAs (E : Engine) : Option LoweredEntry → Prop
  | none => True
  | some l => ∀ r : Rel, E.lower r = l.lower r

/-- An engine whose `lower` is another's lowers by the other's entry. -/
theorem Engine.LowersAs.of_same {E B : Engine} (h : ∀ r, E.lower r = B.lower r) :
    ∀ {l? : Option LoweredEntry}, B.LowersAs l? → E.LowersAs l?
  | none, _ => trivial
  | some _, hb => fun r => (h r).trans (hb r)

/-- Is the plan lowered exactly: lowered by exact entries alone (`Rel.exactOnV`), or by the kind the engine
selects (`decision`)? Both read the lowering's view, as a loaded engine's answer does. -/
def LoweredEntry.exactly (l : LoweredEntry) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (r : Rel) : Bool :=
  r.exactOnV l.lowering.view || l.decision.any (·.kind.decide l.lowering.view cat A F T r)

/-- **What an entry's `guardFree` claims**: a plan that `E` lowers exactly by `l` gives the reference's rows
under `E`'s functions, its guards dropped, where every issue the plan may have is an assumed one. An engine
without a lowering claims it of nothing. -/
def Engine.GuardFree (E : Engine) : Option LoweredEntry → Prop
  | none => False
  | some l => ∀ {cat : Catalog} {A : String → List AVal} {F : String → List Fact} {T : WindowKeys}
      {r r' : Rel}, cat.WF → (∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row) →
      (∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) → T.SoundAll cat → l.lower r = some r' →
      r.WF cat → r.Small cat → r.looseSub = true →
      (r.mayIssues cat A F T false).all (·.1.assumed) = true → l.exactly cat A F T r = true →
      r'.eval cat E.impl = r.eval cat

/-- **`exactly` loses no plan that runs**: one that the engine lowers and whose entries are exact is
lowered by exact entries alone. A selected kind leaves it as it is (`ExactKind.fixed`). -/
theorem LoweredEntry.exactOnV_of_lower {l : LoweredEntry} {r r' : Rel} (hl : l.lower r = some r')
    (hx : r.ExactOnB l.lowering = true) : r.exactOnV l.lowering.view = true := by
  refine Rel.exactOnV_view.mpr ⟨hx, ?_⟩
  have hp : Lowering.ExactChoice.planOf l.decision r = r := by
    cases h : l.decision with
    | none => rfl
    | some d => exact d.kind.fixed d.needs hx
  simp only [lower, hp] at hl
  simp [hl]

/-- So `Engine.GuardFree` covers a plan of exact entries, whether or not they are said to be all there. -/
theorem Engine.GuardFree.of_exactOnB {E : Engine} {l : LoweredEntry} (h : E.GuardFree (some l))
    {cat : Catalog} {A : String → List AVal} {F : String → List Fact} {T : WindowKeys} {r r' : Rel}
    (hcat : cat.WF) (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) (hT : T.SoundAll cat)
    (hl : l.lower r = some r') (hw : r.WF cat) (hs : r.Small cat) (ho : r.looseSub = true)
    (hm : (r.mayIssues cat A F T false).all (·.1.assumed) = true)
    (hx : (r.ExactOnB l.lowering ||
      l.decision.any (·.kind.decide l.lowering.view cat A F T r)) = true) :
    r'.eval cat E.impl = r.eval cat := by
  refine h hcat hA hF hT hl hw hs ho hm ?_
  simp only [LoweredEntry.exactly, Bool.or_eq_true] at hx ⊢
  exact hx.imp (LoweredEntry.exactOnV_of_lower hl) id

/-- **What an entry's `marks` claims** of the functions `w` that its writer writes: a plan whose marked
expressions (`Rel.marks`) run without their checks gives the reference's rows, its arguments bound as
the writer binds them (`Rel.bindArgs`). -/
def Profile.MarksUnchecked (w : Profile) : Prop :=
  ∀ {cat : Catalog} {A : String → List AVal} {F : String → List Fact} {T : WindowKeys}
    {caps : String → Option Nat} {ok : Rel → Expr → Bool} {kinds : Rel → List Kind}
    {mask : List Kind → Expr → Bool} {u : Bool} {r : Rel}, cat.WF →
    (∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row) →
    (∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) → T.SoundAll cat → r.WF cat →
    (r.bindArgs cat kinds mask).Small cat → (r.bindArgs cat kinds mask).looseSub = true →
    (r.bindArgs cat kinds mask).evalG w.impl cat
      ((r.bindArgs cat kinds mask).marks cat A F T caps u ok) = r.eval cat

omit [Boxes.Ambient] in
/-- The engine's named exceptions (ruling 369, K1), from its renderings: the function's name and the
facts behind the writer's translation of it. The report says a plan that calls one rests on it (K3). -/
def Rendering.exceptions (rs : List Rendering) : List (String × List String) :=
  (rs.filter (·.exception)).map fun r => (r.construct, r.facts)

end Substrait
