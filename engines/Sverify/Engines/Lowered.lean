import Lean.Data.Json
import Sverify.Engines.Engine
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

/-- An engine's lowering and what is proved of it. The entry that holds it proves that the engine lowers
by it (`Engine.LowersAs`). `guardFree` and `marks` are taken as written: that each is a theorem's name is
checked (`#check_engine_profiles`), not that the theorem is about this engine, and an engine package
answers for them as it does for its translation (`docs/trusted-base.md`, plugins), and so for `renderings` and
`asks`. `families` and `decision` hold their proofs. -/
structure LoweredEntry where
  profile : ∀ [Boxes.Ambient], Profile
  lowering : ∀ [Boxes.Ambient], Lowering profile
  /-- The entries proved Lean-exact, which branch (i) of D77 and the exact route read. -/
  flags : ∀ [Boxes.Ambient], lowering.LeanFlags
  /-- The functions with a parameter, as cases. -/
  families : List Family
  /-- The cases are the lowering's own entries. -/
  familiesOf : ∀ [Boxes.Ambient], Family.Of families lowering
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

/-- The plan the lowering is given for `r`: `r` itself, or the selected kind's rewrite of it. -/
def Lowering.ExactChoice.planOf {p : Profile} {L : Lowering p} : Option L.ExactChoice → Rel → Rel
  | none, r => r
  | some d, r => d.kind.rewrite r

/-- The plan an engine that lowers by `l` runs for `r`, or none where the lowering refuses it. -/
def LoweredEntry.lower (l : LoweredEntry) (r : Rel) : Option Rel :=
  (l.lowering.lowerRel? (Lowering.ExactChoice.planOf l.decision r)).toOption

/-- **`E` lowers every plan by `l?`**, where its entry states a lowering. So what the checker reads of the
entry's lowering, and what a manifest prints of it, is of the plan `E.lower` gives, which `E.Sound`
speaks of. -/
def Engine.LowersAs (E : Engine) : Option LoweredEntry → Prop
  | none => True
  | some l => ∀ r : Rel, E.lower r = l.lower r

/-- An engine whose `lower` is another's lowers by the other's entry, the two theorems aside, which
are about the other engine. -/
theorem Engine.LowersAs.of_same {E B : Engine} (h : ∀ r, E.lower r = B.lower r) :
    ∀ {l? : Option LoweredEntry}, B.LowersAs l? →
      E.LowersAs (l?.map fun l => { l with guardFree := none, marks := none })
  | none, _ => trivial
  | some _, hb => fun r => (h r).trans (hb r)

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

/-! ## The renderings a plan reaches (ruling 576, Q4) -/

/-- What a plan calls: a function, a window function, or what a measure adds to its aggregate
(`measureNames`). -/
inductive Callee where
  | fn (f : Functions.Ctor)
  | win (f : WinFn)
  | modifier (name : String)

/-- A function's constructor without its parameters, `BinFn.substr` for every length. -/
def Functions.Ctor.construct (f : Functions.Ctor) : String :=
  (Functions.ctorName f).takeWhile (!·.isWhitespace) |>.toString

/-- The callee as a rendering names it. -/
def Callee.construct : Callee → String
  | .fn (.agg f) => f.construct
  | .fn f => f.construct
  | .win f => f.construct
  | .modifier name => name

/-- The number the callee takes (`froundTo`'s digits, `LAG`'s offset, 1 for `QUANTILE_CONT` and 0
for `QUANTILE_DISC`), where it takes one. -/
def Callee.param : Callee → Option Int
  | .fn (.un f) => f.family?.bind (·.2)
  | .fn (.bin f) => f.family?.bind (·.2.2)
  | .fn (.agg (.quantile cont _ _)) => some (if cont then 1 else 0)
  | .win (.lag _ n _) | .win (.lead _ n _) => some n
  | _ => none

/-- A call of a plan: its callee, its operands, and the kinds of the columns they read. -/
structure Call where
  callee : Callee
  args : List Expr
  env : Thunk (List Kind)

/-- May the expression be such an operand (`Operand.mayBe`)? One of a kind that is not known may. A
`NULL` is none, and a `CASE` is one where a branch is: a lifted `AND` compares a `CASE` of `1`, `0`
and `NULL` (`Expr.andG`). -/
def Expr.mayHold (o : Operand) (env : List Kind) : Expr → Bool
  | .lit .null => false
  | .ifThen _ t e => t.mayHold o env || e.mayHold o env
  | e => (e.kindT env).all fun
    | .kind k => o.mayBe k
    | .num => false

#guard !(Expr.ifThen (.field 0) (.lit (.int 1)) (.lit .null)).mayHold .decimal [.bool]
#guard (Expr.ifThen (.field 0) (.field 1) (.lit .null)).mayHold .decimal [.bool, .dec 10 2]
#guard [Kind.other, .dec 10 2, .str].map (fun k => (Expr.field 0).mayHold .decimal [k]) ==
  [true, true, false]
#guard [Kind.time, .int, .date, .list .int].map (fun k => (Expr.field 0).mayHold .timestamp [k]) ==
  [true, false, false, false]

/-- May an operand of the call be of the kind? -/
def Call.mayHold (c : Call) (o : Operand) : Bool := c.args.any (·.mayHold o c.env.get)

/-- The calls of an expression, before `acc`. -/
def Expr.callsOver (env : Thunk (List Kind)) : Expr → List Call → List Call
  | .lit _, acc | .field _, acc => acc
  | .un f a, acc => ⟨.fn (.un f), [a], env⟩ :: a.callsOver env acc
  | .bin f a b, acc => ⟨.fn (.bin f), [a, b], env⟩ :: a.callsOver env (b.callsOver env acc)
  | .ifThen c t e, acc => c.callsOver env (t.callsOver env (e.callsOver env acc))
  | .hof f l b, acc =>
    let elem := Thunk.mk fun _ => (((l.kindT env.get).bind KT.elem?).getD .other) :: env.get
    ⟨.fn (.hof f), [l], env⟩ :: l.callsOver env (b.callsOver elem acc)

/-- What a measure adds to its aggregate over the rows of a group. -/
def Measure.modifiers (m : Measure) : List String :=
  (if m.filter.isSome then ["Measure.filter"] else []) ++
    if !m.distinct then [] else if m.fn == .count then ["Measure.countDistinct"] else ["Measure.distinct"]

/-- The calls of a plan: of its expressions, its measures and its window functions. A window's
measure takes no `DISTINCT`, and its one filter is `IGNORE NULLS`, so it has no modifier. -/
def Rel.callsOver (cat : Catalog) (tk : String → List Kind) : Rel → List Call
  | .read _ | .values _ _ => []
  | .filter r c => over (kinds r) [c] ++ r.callsOver cat tk
  | .project r es => over (kinds r) es ++ r.callsOver cat tk
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => r.callsOver cat tk
  | .cross a b | .unionAll a b => a.callsOver cat tk ++ b.callsOver cat tk
  | .join a b _ on | .semi a b _ on =>
    over (Thunk.mk fun _ => (kinds a).get ++ (kinds b).get) [on] ++ a.callsOver cat tk ++ b.callsOver cat tk
  | .aggregate r gs ms => over (kinds r) (gs ++ ms.flatMap inputs) ++
      ms.flatMap (fun m => measure (kinds r) m ++ m.modifiers.map (⟨.modifier ·, [m.arg], kinds r⟩)) ++
      r.callsOver cat tk
  | .window r _ _ fns => over (kinds r) ((WinFn.aggs fns).flatMap inputs) ++
      (WinFn.aggs fns).flatMap (measure (kinds r)) ++ fns.map (⟨.win ·, [], kinds r⟩) ++ r.callsOver cat tk
where
  kinds (r : Rel) : Thunk (List Kind) := Thunk.mk fun _ => (r.inferKinds cat tk).getD []
  inputs (m : Measure) : List Expr := m.arg :: m.filter.toList
  measure (env : Thunk (List Kind)) (m : Measure) : List Call := [⟨.fn (.agg m.fn), [m.arg], env⟩]
  over (env : Thunk (List Kind)) (es : List Expr) : List Call :=
    es.foldr (fun e acc => e.callsOver env acc) []

/-- **The renderings a plan with the calls `cs` reaches**: what runs there is a composition the
writer holds by hand, which no theorem covers, so the plan is tested on the engine. A family is
reached at the numbers its hook renders, and a hook for one kind of operand by a call that may hold
one. An exception is the report's own line (`exceptions`). -/
def LoweredEntry.rendered (l : LoweredEntry) (cs : List Call) : List Rendering :=
  let named := cs.map fun c => (c.callee.construct, c.callee.param, c)
  l.renderings.filter fun r => !r.exception && named.any fun (name, k?, c) => name == r.construct &&
    (r.params.all fun (lo, hi) => k?.all fun k => lo ≤ k && k ≤ hi) &&
    (r.operands.isEmpty || r.operands.any c.mayHold)

end Substrait
