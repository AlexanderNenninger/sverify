import Sverify.Engines.LoweringView
import Sverify.Analysis.Contracts.Sound

/-!
# Exact where the operands' bounds say so (ruling 296)

A one-sided entry raises where the reference has a value, Polars's decimal product past
`2¹²⁶` (`Polars.dmulEntry`). Where Safety's abstract values (`Rel.aeval`, `Expr.abs`) bound
its operands below that, it cannot raise there: the plan is lowered exactly on the rows the
reference evaluates it on. `Rel.ExactOnAB` checks it per node, from the node's input's
description; the bound itself is the engine's (`safe`). The walk (`Rel.ExactOnABWith`) takes the
check of a projection's expressions, so an engine can accept more there.
-/

namespace Substrait

variable [Boxes.Ambient]

/-- `Expr.allCalls` of the exact entries, with the operands' abstract values under `env`: a binary
entry that is not exact counts as exact where `safe` holds of its operands' descriptions (ruling 296).
A lambda's body reads its own rows, so it must be exact as it is. -/
def Expr.exactOnA (V : LoweringView) (safe : BinFn → AVal → AVal → Bool) (env : List AVal) :
    Expr → Bool
  | .lit _ | .field _ => true
  | .un f a => V.exact (.un f) && a.exactOnA V safe env
  | .bin f a b =>
    (V.exact (.bin f) || ((V (.bin f)).isSome && safe f (a.abs env) (b.abs env))) &&
      a.exactOnA V safe env && b.exactOnA V safe env
  | .ifThen c t e => c.exactOnA V safe env && t.exactOnA V safe env && e.exactOnA V safe env
  | .hof _ l b => l.exactOnA V safe env && b.allCalls V.exact

/-- The walk of `Rel.ExactOnAB`, with `proj` checking a projection's expressions, given the
projection's input and its description: a filter's condition and an aggregate's keys and
measures by `Expr.exactOnA`, a join's condition by its exact entries alone. -/
def Rel.ExactOnABWith (V : LoweringView) (safe : BinFn → AVal → AVal → Bool)
    (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (proj : Rel → List AVal → Expr → Bool) : Rel → Bool
  | .read _ | .values _ _ => true
  | .filter r c =>
    c.exactOnA V safe (r.aeval cat A F T) && r.ExactOnABWith V safe cat A F T proj
  | .project r es =>
    es.all (proj r (r.aeval cat A F T)) && r.ExactOnABWith V safe cat A F T proj
  | .aggregate r gs ms =>
    (gs ++ ms.flatMap Measure.exprs).all (·.exactOnA V safe (r.aeval cat A F T)) &&
      r.ExactOnABWith V safe cat A F T proj
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ | .window r _ _ _ =>
    r.ExactOnABWith V safe cat A F T proj
  | .cross a b | .unionAll a b =>
    a.ExactOnABWith V safe cat A F T proj && b.ExactOnABWith V safe cat A F T proj
  | .join a b _ on | .semi a b _ on =>
    on.allCalls V.exact && a.ExactOnABWith V safe cat A F T proj &&
      b.ExactOnABWith V safe cat A F T proj

/-- **Every expression of the plan is lowered exactly on the rows it is evaluated on**, by
its node's input's description (`Rel.aeval`): a filter's condition, a projection's
expressions and an aggregate's keys and measures by `Expr.exactOnA`, a join's
condition by its exact entries alone (ruling 296 keeps the check to the nodes the contracts
need). It reads a lowering by its view, so a compiled and a loaded one are decided alike. -/
def Rel.ExactOnAB (V : LoweringView) (safe : BinFn → AVal → AVal → Bool)
    (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (r : Rel) : Bool :=
  r.ExactOnABWith V safe cat A F T fun _ env e => e.exactOnA V safe env

/-- `V` states no more than `W`: what it says of a function, `W` says too. -/
def LoweringView.Within (V W : LoweringView) : Prop := ∀ c x, V c = some x → W c = some x

omit [Boxes.Ambient] in
theorem LoweringView.Within.exact {V W : LoweringView} (h : V.Within W) (c : Functions.Ctor)
    (hc : V.exact c = true) : W.exact c = true := by
  obtain ⟨x, hx, hb⟩ := (Option.any_eq_true ..).mp hc
  exact (Option.any_eq_true ..).mpr ⟨x, h c x hx, hb⟩

/-- A view that states no more says yes to no more expressions. -/
theorem Expr.exactOnA_mono {V W : LoweringView} (h : V.Within W) {safe : BinFn → AVal → AVal → Bool}
    {env : List AVal} : ∀ {e : Expr}, e.exactOnA V safe env = true → e.exactOnA W safe env = true
  | .lit _, _ | .field _, _ => rfl
  | .un f a, he => by
    simp only [exactOnA, Bool.and_eq_true] at he ⊢
    exact ⟨h.exact _ he.1, exactOnA_mono h he.2⟩
  | .bin f a b, he => by
    simp only [exactOnA, Bool.and_eq_true, Bool.or_eq_true] at he ⊢
    refine ⟨⟨he.1.1.imp (h.exact _) fun ⟨hs, hf⟩ => ⟨?_, hf⟩, exactOnA_mono h he.1.2⟩,
      exactOnA_mono h he.2⟩
    obtain ⟨x, hx⟩ := Option.isSome_iff_exists.mp hs
    exact Option.isSome_iff_exists.mpr ⟨x, h _ x hx⟩
  | .ifThen c t e, he => by
    simp only [exactOnA, Bool.and_eq_true] at he ⊢
    exact ⟨⟨exactOnA_mono h he.1.1, exactOnA_mono h he.1.2⟩, exactOnA_mono h he.2⟩
  | .hof _ l b, he => by
    simp only [exactOnA, Bool.and_eq_true] at he ⊢
    exact ⟨exactOnA_mono h he.1, Expr.allCalls_mono h.exact he.2⟩

/-- A view that states no more says yes to no more plans. -/
theorem Rel.ExactOnABWith_mono {V W : LoweringView} (h : V.Within W)
    {safe : BinFn → AVal → AVal → Bool} {cat : Catalog} {A : String → List AVal}
    {F : String → List Fact} {T : WindowKeys} {pV pW : Rel → List AVal → Expr → Bool}
    (hp : ∀ r env e, pV r env e = true → pW r env e = true) :
    ∀ {r : Rel}, r.ExactOnABWith V safe cat A F T pV = true →
      r.ExactOnABWith W safe cat A F T pW = true := by
  intro r
  induction r with
  | read _ | values _ _ => exact fun _ => rfl
  | filter r c ih =>
    simp only [ExactOnABWith, Bool.and_eq_true]
    exact fun hx => ⟨Expr.exactOnA_mono h hx.1, ih hx.2⟩
  | project r es ih =>
    simp only [ExactOnABWith, Bool.and_eq_true, List.all_eq_true]
    exact fun hx => ⟨fun e he => hp _ _ _ (hx.1 e he), ih hx.2⟩
  | aggregate r gs ms ih =>
    simp only [ExactOnABWith, Bool.and_eq_true, List.all_eq_true]
    exact fun hx => ⟨fun e he => Expr.exactOnA_mono h (hx.1 e he), ih hx.2⟩
  | emit r _ ih | fetch r _ _ ih | orderBy r _ ih | distinct r ih | unnest r _ ih | window r _ _ _ ih =>
    exact fun hx => ih hx
  | cross a b iha ihb | unionAll a b iha ihb =>
    simp only [ExactOnABWith, Bool.and_eq_true]
    exact fun hx => ⟨iha hx.1, ihb hx.2⟩
  | join a b _ _ iha ihb | semi a b _ _ iha ihb =>
    simp only [ExactOnABWith, Bool.and_eq_true]
    exact fun hx => ⟨⟨Expr.allCalls_mono h.exact hx.1.1, iha hx.1.2⟩, ihb hx.2⟩

/-- **What `safe` promises** (ruling 296): an entry agrees with the reference on operands the
abstract values `safe` accepts describe. The engine proves it of its own `safe`. -/
def Lowering.SafeAgrees {p : Profile} (L : Lowering p) (safe : BinFn → AVal → AVal → Bool) :
    Prop :=
  ∀ f en ea eb x y, L.bin f = some en → safe f ea eb = true → ea.Mem x → eb.Mem y →
    (en.onDbl = true → x.dbl = true ∧ y.dbl = true) →
    (en.tmpl.evalP p [x, y]).Agree (Profile.reference.bin f x y)

/-- A unary entry the view calls exact is. -/
theorem Lowering.exact_un_of_view {p : Profile} (L : Lowering p) {f : UnFn}
    (h : L.view.exact (.un f) = true) : (L.un f).all (·.exact) = true := by
  cases hf : L.un f <;> simp_all [LoweringView.exact, view]

/-- An expression `exactOnA` accepts under `env` is exact on every row `env` describes:
each operand's value lies in its abstract value (`Expr.abs_sound`). -/
theorem Lowering.exactRow_of_exactOnA {p : Profile} {L : Lowering p}
    {safe : BinFn → AVal → AVal → Bool} (hs : L.SafeAgrees safe) {env : List AVal} {row : Row}
    (hm : EnvMem env row) : ∀ {e : Expr}, e.exactOnA L.view safe env = true → L.ExactRow e row
  | .lit _, _ | .field _, _ => trivial
  | .un _ _, h => by
    simp only [Expr.exactOnA, Bool.and_eq_true] at h
    exact ⟨L.exact_un_of_view h.1, exactRow_of_exactOnA hs hm h.2⟩
  | .bin f a b, h => by
    simp only [Expr.exactOnA, Bool.and_eq_true, Bool.or_eq_true] at h
    refine ⟨fun en hen hd => ?_, exactRow_of_exactOnA hs hm h.1.2, exactRow_of_exactOnA hs hm h.2⟩
    rcases h.1.1 with hx | ⟨_, hsf⟩
    · exact en.agree_exact (by simpa [LoweringView.exact, view, hen] using hx) _ _ hd
    · exact hs f en _ _ _ _ hen hsf (Expr.abs_sound hm a) (Expr.abs_sound hm b) hd
  | .ifThen _ _ _, h => by
    simp only [Expr.exactOnA, Bool.and_eq_true] at h
    exact ⟨exactRow_of_exactOnA hs hm h.1.1, exactRow_of_exactOnA hs hm h.1.2,
      exactRow_of_exactOnA hs hm h.2⟩
  | .hof _ _ _, h => by
    simp only [Expr.exactOnA, Bool.and_eq_true] at h
    exact ⟨exactRow_of_exactOnA hs hm h.1, ((Expr.allCalls_exact L _).mp h.2).1⟩

/-- **A plan `Rel.ExactOnAB` accepts is exact on the rows it evaluates each expression on**:
each node's input rows are described by its abstract values (`Rel.aeval_sound`), where the
inputs are described by `A` and `F` and the windows by `T`. -/
theorem Rel.exprRowsAt_of_exactOnAB {p : Profile} {L : Lowering p}
    {safe : BinFn → AVal → AVal → Bool} (hs : L.SafeAgrees safe) {cat : Catalog} (hcat : cat.WF)
    {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat) :
    ∀ {r : Rel}, r.WF cat → r.ExactOnAB L.view safe cat A F T = true →
      r.ExprRowsAt (fun e row => L.ExactRow e row) cat
  | .read _, _, _ | .values _ _, _, _ => trivial
  | .filter r _, hw, h => by
    simp only [Rel.ExactOnAB, Rel.ExactOnABWith, Bool.and_eq_true] at h
    exact ⟨exprRowsAt_of_exactOnAB hs hcat hA hF hT hw.1 h.2, fun row hr =>
      L.exactRow_of_exactOnA hs (Rel.aeval_sound (sz := false) hcat hA hF hT hw.1 (by simp) row hr) h.1⟩
  | .project r _, hw, h => by
    simp only [Rel.ExactOnAB, Rel.ExactOnABWith, Bool.and_eq_true, List.all_eq_true] at h
    exact ⟨exprRowsAt_of_exactOnAB hs hcat hA hF hT hw.1 h.2, fun row hr e he =>
      L.exactRow_of_exactOnA hs (Rel.aeval_sound (sz := false) hcat hA hF hT hw.1 (by simp) row hr) (h.1 e he)⟩
  | .aggregate r _ _, hw, h => by
    simp only [Rel.ExactOnAB, Rel.ExactOnABWith, Bool.and_eq_true, List.all_eq_true] at h
    exact ⟨exprRowsAt_of_exactOnAB hs hcat hA hF hT hw.1 h.2, fun row hr e he =>
      L.exactRow_of_exactOnA hs (Rel.aeval_sound (sz := false) hcat hA hF hT hw.1 (by simp) row hr) (h.1 e he)⟩
  | .emit r _, hw, h | .orderBy r _, hw, h | .unnest r _, hw, h | .window r _ _ _, hw, h =>
    exprRowsAt_of_exactOnAB (r := r) hs hcat hA hF hT hw.1 h
  | .distinct r, hw, h | .fetch r _ _, hw, h => exprRowsAt_of_exactOnAB (r := r) hs hcat hA hF hT hw h
  | .cross a b, hw, h => by
    simp only [Rel.ExactOnAB, Rel.ExactOnABWith, Bool.and_eq_true] at h
    exact ⟨exprRowsAt_of_exactOnAB hs hcat hA hF hT hw.1 h.1,
      exprRowsAt_of_exactOnAB hs hcat hA hF hT hw.2 h.2⟩
  | .unionAll a b, hw, h => by
    simp only [Rel.ExactOnAB, Rel.ExactOnABWith, Bool.and_eq_true] at h
    exact ⟨exprRowsAt_of_exactOnAB hs hcat hA hF hT hw.1 h.1,
      exprRowsAt_of_exactOnAB hs hcat hA hF hT hw.2.1 h.2⟩
  | .join a b _ _, hw, h | .semi a b _ _, hw, h => by
    simp only [Rel.ExactOnAB, Rel.ExactOnABWith, Bool.and_eq_true] at h
    exact ⟨exprRowsAt_of_exactOnAB hs hcat hA hF hT hw.1 h.1.2,
      exprRowsAt_of_exactOnAB hs hcat hA hF hT hw.2.1 h.2,
      fun _ _ _ _ => L.exactRow_of_exactOn ((Expr.allCalls_exact L _).mp h.1.1).1 _⟩

/-- **A plan the partial table lowers raises only where the reference may**, where its
one-sided entries' operands are bounded by Safety's abstract values (`Rel.ExactOnAB`, ruling
296): `Lowering.lowerRel?_raises_at` on the rows the reference evaluates each expression on. -/
theorem Lowering.lowerRel?_raises_bounds {p : Profile} {L : Lowering p} (hN : L.NoneOnDbl)
    {safe : BinFn → AVal → AVal → Bool} (hs : L.SafeAgrees safe) {cat : Catalog} (hcat : cat.WF)
    {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {r r' : Rel} (hw : r.WF cat) (hx : r.ExactOnAB L.view safe cat A F T = true)
    (hr : L.lowerRel? r = .ok r') (h : r'.Raises p cat) : r.Raises Profile.reference cat :=
  L.lowerRel?_raises_at hN (Rel.exprRowsAt_of_exactOnAB hs hcat hA hF hT hw hx) hr h

end Substrait
