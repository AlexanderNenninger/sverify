import Lean.Data.Json
import Sverify.Engines.Families
import Sverify.Engines.LeanExact
import Sverify.Engines.LoweringRaises

/-!
# How an engine's plans are lowered, as its entry holds it (#3574)

`LoweredEntry` is what the checker's per-plan answers read of an engine beside its `Engine`: its
lowering, the entries flagged Lean-exact, and the theorems its translation may cite. The checker
folds over the entries it is built with, so an engine from outside gives the same answers by
filling in the same part, and no engine is named here or there.
-/

namespace Substrait

open Lean (Json toJson)

/-- An engine's lowering and what is proved of it. -/
structure LoweredEntry where
  profile : ∀ [Boxes.Ambient], Profile
  lowering : ∀ [Boxes.Ambient], Lowering profile
  /-- The entries proved Lean-exact, which branch (i) of D77 and the exact route read. -/
  flags : ∀ [Boxes.Ambient], lowering.LeanFlags
  /-- The functions with a parameter, as cases (`Family.Of` proves them the lowering's). -/
  families : List Family := []
  /-- The functions a writer hook renders, each with its facts and its test. -/
  renderings : List Rendering := []
  /-- Whether a plan that is not lowered by exact entries alone is still lowered exactly, given its
  inputs' descriptions: the engine's own decision, under a theorem of its soundness. The answer
  without one is no. -/
  exactAlso : ∀ [Boxes.Ambient], Catalog → (String → List AVal) → (String → List Fact) →
    WindowKeys → Rel → Bool := fun _ _ _ _ _ => false
  /-- The theorem by which the engine's translation runs a plan whose report is `guard_free`
  without its other guards, keeping the assumed issues'. Without one it keeps every guard. -/
  guardFree : Option Lean.Name := none
  /-- The theorem by which the engine's translation runs the expressions the checker marked
  (`Rel.marks`) without their checks, the one against `±∞` included, on a checked run (ruling
  223). Without one it keeps every check of every expression. -/
  marks : Option Lean.Name := none

variable [Boxes.Ambient]

/-- Has the lowering an entry that is right on part of the arguments only and raises elsewhere
(ruling 277 Q2)? Where it has none, every plan is lowered exactly, and there is no question to
answer. -/
def LoweredEntry.oneSided (l : LoweredEntry) : Bool :=
  (LoweringExport.unFns.any fun f => (l.lowering.un f).any (!·.exact)) ||
    LoweringExport.binFns.any fun f => (l.lowering.bin f).any (!·.exact)

/-- Is the plan lowered exactly: by exact entries (`Rel.ExactOnB`), or by the engine's own decision
(`exactAlso`)? -/
def LoweredEntry.exactly (l : LoweredEntry) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (r : Rel) : Bool :=
  r.ExactOnB l.lowering || l.exactAlso cat A F T r

omit [Boxes.Ambient] in
/-- The engine's named exceptions (ruling 369, K1): the function's name and the facts behind the
writer's translation of it. The report says a plan that calls one rests on it (K3). -/
def LoweredEntry.exceptions (l : LoweredEntry) : List (String × List String) :=
  (l.renderings.filter (·.exception)).map fun r => (r.construct, r.facts)

end Substrait
