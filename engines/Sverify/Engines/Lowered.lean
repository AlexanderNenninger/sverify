import Lean.Data.Json
import Sverify.Engines.ExactKind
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

/-- An engine's lowering and what is proved of it. All of it is taken as written: nothing ties the
lowering, `guardFree` or `marks` to the entry's `Engine`, and an engine package answers for them as it
does for its translation (`docs/trusted-base.md`, plugins). What is checked is that each name is a
theorem's, and that `decision` proves its claim of this lowering (`#check_engine_profiles`). Nothing
ties `decision` to `Engine.lower` either: an engine that selects a kind must lower the plan the kind
rewrites (`ExactKind.rewrite`), not the plan as written, or the checker calls a plan exact that the
engine never runs. -/
structure LoweredEntry where
  profile : ∀ [Boxes.Ambient], Profile
  lowering : ∀ [Boxes.Ambient], Lowering profile
  /-- The entries proved Lean-exact, which branch (i) of D77 and the exact route read. -/
  flags : ∀ [Boxes.Ambient], lowering.LeanFlags
  /-- The functions with a parameter, as cases (`Family.Of` proves them the lowering's). -/
  families : List Family := []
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

/-- Is the plan lowered exactly: by exact entries (`Rel.ExactOnB`), or by the kind the engine
selects (`decision`)? -/
def LoweredEntry.exactly (l : LoweredEntry) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (r : Rel) : Bool :=
  r.ExactOnB l.lowering || l.decision.any (·.kind.decide l.lowering cat A F T r)

omit [Boxes.Ambient] in
/-- The engine's named exceptions (ruling 369, K1): the function's name and the facts behind the
writer's translation of it. The report says a plan that calls one rests on it (K3). -/
def LoweredEntry.exceptions (l : LoweredEntry) : List (String × List String) :=
  (l.renderings.filter (·.exception)).map fun r => (r.construct, r.facts)

end Substrait
