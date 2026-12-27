import Sverify.Analysis.ProfileImpl
import Sverify.Engines.LeanExact
import Sverify.Engines.Manifest

/-!
# What the per-plan answers read of a lowering (#5020)

Whether a plan is lowered exactly (`Rel.ExactOnB`) and whether it reaches only Lean-exact entries
(`Rel.leanB`) need two answers for each function: is its entry exact, and is its entry the engine's own
function? A `LoweringView` holds them, without a proof. A compiled lowering gives one (`Lowering.view`),
and so does a manifest's `lowering` section (`Manifest.LoweringTable.view`), for an engine that a running
checker loads.

No template is needed. On a plan that calls native entries only, the lowering writes every call as it is, so the
lowered plan is the plan (`Rel.mapExprs_lowerE_of_native`).

The two views of one entry agree in the direction that counts: what the printed one says yes to, the
compiled one does too (`Manifest.LoweringTable.exactOnV_of`, `nativeOnV_of`). A function that is refused, or
that the manifest doesn't state, is a no.
-/

namespace Substrait

/-- What a view says of a function that has an entry. -/
structure LoweringView.Entry where
  /-- The entry raises only where the reference does (`UnEntry.exact`). -/
  exact : Bool
  /-- The entry is the engine's own function (`Lowering.nativeUn`). -/
  native : Bool
  deriving Repr, DecidableEq

/-- **A lowering as the per-plan answers read it**: the entry of a function, or none. -/
abbrev LoweringView := Functions.Ctor → Option LoweringView.Entry

def LoweringView.exact (V : LoweringView) (c : Functions.Ctor) : Bool := (V c).any (·.exact)

def LoweringView.native (V : LoweringView) (c : Functions.Ctor) : Bool := (V c).any (·.native)

/-- Every scalar call of `e` is of a function in `P`. -/
def Expr.allCalls (P : Functions.Ctor → Bool) : Expr → Bool
  | .lit _ | .field _ => true
  | .un f a => P (.un f) && a.allCalls P
  | .bin f a b => P (.bin f) && a.allCalls P && b.allCalls P
  | .ifThen c t e => c.allCalls P && t.allCalls P && e.allCalls P
  | .hof _ l b => l.allCalls P && b.allCalls P

/-- Is the plan lowered, by exact entries alone? -/
def Rel.exactOnV (V : LoweringView) (r : Rel) : Bool := r.mappedExprs.all (·.allCalls V.exact)

/-- Is the plan lowered, by native entries alone? -/
def Rel.nativeOnV (V : LoweringView) (r : Rel) : Bool := r.mappedExprs.all (·.allCalls V.native)

theorem Expr.allCalls_mono {P Q : Functions.Ctor → Bool} (h : ∀ c, P c = true → Q c = true) :
    ∀ {e : Expr}, e.allCalls P = true → e.allCalls Q = true
  | .lit _, _ | .field _, _ => rfl
  | .un f a, he => by
    simp only [allCalls, Bool.and_eq_true] at he ⊢
    exact ⟨h _ he.1, allCalls_mono h he.2⟩
  | .bin f a b, he => by
    simp only [allCalls, Bool.and_eq_true] at he ⊢
    exact ⟨⟨h _ he.1.1, allCalls_mono h he.1.2⟩, allCalls_mono h he.2⟩
  | .ifThen c t e, he => by
    simp only [allCalls, Bool.and_eq_true] at he ⊢
    exact ⟨⟨allCalls_mono h he.1.1, allCalls_mono h he.1.2⟩, allCalls_mono h he.2⟩
  | .hof _ l b, he => by
    simp only [allCalls, Bool.and_eq_true] at he ⊢
    exact ⟨allCalls_mono h he.1, allCalls_mono h he.2⟩

/-! ## A compiled lowering's view -/

section
variable [Boxes.Ambient]

/-- What the per-plan answers read of `L`. -/
def Lowering.view {p : Profile} (L : Lowering p) : LoweringView
  | .un f => (L.un f).map fun e => ⟨e.exact, e.tmpl == .un f (.field 0)⟩
  | .bin f => (L.bin f).map fun e => ⟨e.exact, e.tmpl == .bin f (.field 0) (.field 1)⟩
  | .agg _ | .hof _ => none

theorem Lowering.view_native_un {p : Profile} (L : Lowering p) (f : UnFn) :
    L.view.native (.un f) = L.nativeUn f := by
  cases h : L.un f <;> simp [LoweringView.native, view, nativeUn, h]

theorem Lowering.view_native_bin {p : Profile} (L : Lowering p) (f : BinFn) :
    L.view.native (.bin f) = L.nativeBin f := by
  cases h : L.bin f <;> simp [LoweringView.native, view, nativeBin, h]

/-- An expression reaches exact entries alone where the lowering has them all and each is exact. -/
theorem Expr.allCalls_exact {p : Profile} (L : Lowering p) :
    ∀ e : Expr, e.allCalls L.view.exact = true ↔ L.exactOn e = true ∧ (L.lower e).isSome = true
  | .lit _ | .field _ => by simp [allCalls, Lowering.exactOn, Lowering.lower, Lowering.lowerWith]
  | .un f a => by
    have ha := allCalls_exact L a
    simp only [Lowering.lower] at ha ⊢
    simp only [allCalls, Bool.and_eq_true, ha, Lowering.exactOn, Lowering.lowerWith]
    cases h : L.un f <;> cases h' : L.lowerWith (fun _ => true) a <;>
      simp [LoweringView.exact, Lowering.view, h]
  | .bin f a b => by
    have ha := allCalls_exact L a
    have hb := allCalls_exact L b
    simp only [Lowering.lower] at ha hb ⊢
    simp only [allCalls, Bool.and_eq_true, ha, hb, Lowering.exactOn, Lowering.lowerWith]
    cases h : L.bin f <;> cases h₁ : L.lowerWith (fun _ => true) a <;>
      cases h₂ : L.lowerWith (fun _ => true) b <;>
      simp [LoweringView.exact, Lowering.view, h]
  | .ifThen c t e => by
    have hc := allCalls_exact L c
    have ht := allCalls_exact L t
    have he := allCalls_exact L e
    simp only [Lowering.lower] at hc ht he ⊢
    simp only [allCalls, Bool.and_eq_true, hc, ht, he, Lowering.exactOn, Lowering.lowerWith]
    cases L.lowerWith (fun _ => true) c <;> cases L.lowerWith (fun _ => true) t <;>
      cases L.lowerWith (fun _ => true) e <;> simp
  | .hof _ l b => by
    have hl := allCalls_exact L l
    have hb := allCalls_exact L b
    simp only [Lowering.lower] at hl hb ⊢
    simp only [allCalls, Bool.and_eq_true, hl, hb, Lowering.exactOn, Lowering.lowerWith]
    cases L.lowerWith (fun _ => true) l <;> cases L.lowerWith (fun _ => true) b <;> simp

/-- **`Rel.exactOnV` of a compiled lowering is `Rel.ExactOnB`**, of a plan the lowering lowers. -/
theorem Rel.exactOnV_view {p : Profile} {L : Lowering p} {r : Rel} :
    r.exactOnV L.view = true ↔
      r.ExactOnB L = true ∧ (L.lowerRel? r).toOption.isSome = true := by
  have hl : (L.lowerRel? r).toOption.isSome = true ↔
      ∀ e ∈ r.mappedExprs, (L.lower e).isSome = true := by
    unfold Lowering.lowerRel?
    split <;> rename_i h <;> simp only [List.all_eq_true] at h
    · simpa [Except.toOption] using h
    · simpa [Except.toOption] using h
  rw [hl]
  simp only [Rel.exactOnV, Rel.ExactOnB, List.all_eq_true, Expr.allCalls_exact]
  exact ⟨fun h => ⟨fun e he => (h e he).1, fun e he => (h e he).2⟩, fun h e he => ⟨h.1 e he, h.2 e he⟩⟩

/-- An expression that calls native entries alone is its own lowering. -/
theorem Lowering.lower_of_native {p : Profile} (L : Lowering p) :
    ∀ {e : Expr}, e.allCalls L.view.native = true → L.lower e = some e
  | .lit _, _ | .field _, _ => rfl
  | .un f a, h => by
    simp only [Expr.allCalls, Bool.and_eq_true, view_native_un, nativeUn] at h
    have ha := lower_of_native L h.2
    simp only [lower] at ha ⊢
    cases hf : L.un f with
    | none => simp [hf] at h
    | some e =>
      have ht : e.tmpl = .un f (.field 0) := by simpa [hf] using h.1
      simp [lowerWith, hf, ha, ht, Expr.keepGuards, Expr.subst]
  | .bin f a b, h => by
    simp only [Expr.allCalls, Bool.and_eq_true, view_native_bin, nativeBin] at h
    have ha := lower_of_native L h.1.2
    have hb := lower_of_native L h.2
    simp only [lower] at ha hb ⊢
    cases hf : L.bin f with
    | none => simp [hf] at h
    | some e =>
      have ht : e.tmpl = .bin f (.field 0) (.field 1) := by simpa [hf] using h.1.1
      simp [lowerWith, hf, ha, hb, ht, Expr.keepGuards, Expr.subst]
  | .ifThen c t e, h => by
    simp only [Expr.allCalls, Bool.and_eq_true] at h
    have hc := lower_of_native L h.1.1
    have ht := lower_of_native L h.1.2
    have he := lower_of_native L h.2
    simp only [lower] at hc ht he ⊢
    simp [lowerWith, hc, ht, he]
  | .hof _ l b, h => by
    simp only [Expr.allCalls, Bool.and_eq_true] at h
    have hl := lower_of_native L h.1
    have hb := lower_of_native L h.2
    simp only [lower] at hl hb ⊢
    simp [lowerWith, hl, hb]

theorem Expr.allCalls_native {p : Profile} (L : Lowering p) :
    ∀ e : Expr, e.allCalls L.view.native = e.leanB (.native L)
  | .lit _ | .field _ => rfl
  | .un f a => by
    simp only [allCalls, leanB, L.view_native_un, allCalls_native L a, Lowering.LeanFlags.native]
  | .bin f a b => by
    simp only [allCalls, leanB, L.view_native_bin, allCalls_native L a, allCalls_native L b,
      Lowering.LeanFlags.native]
  | .ifThen c t e => by
    simp only [allCalls, leanB, allCalls_native L c, allCalls_native L t, allCalls_native L e]
  | .hof _ l b => by simp only [allCalls, leanB, allCalls_native L l, allCalls_native L b]

/-- **`Rel.nativeOnV` of a compiled lowering is `Rel.leanB`** at its native entries. -/
theorem Rel.nativeOnV_view {p : Profile} (L : Lowering p) (r : Rel) :
    r.nativeOnV L.view = r.leanB (.native L) := by
  rw [Bool.eq_iff_iff]
  simp only [Rel.nativeOnV, Rel.leanB, List.all_eq_true, Bool.and_eq_true, ← Expr.allCalls_native]
  exact ⟨fun h e he => ⟨by rw [L.lower_of_native (h e he)]; rfl, h e he⟩, fun h e he => (h e he).2⟩

/-- **A plan that calls native entries alone is its own lowering.** -/
theorem Rel.mapExprs_lowerE_of_native {p : Profile} {L : Lowering p} {r : Rel}
    (h : r.nativeOnV L.view = true) : r.mapExprs L.lowerE = r := by
  refine (Rel.mapExprs_congr fun e he => ?_).trans r.mapExprs_id
  simp only [Rel.nativeOnV, List.all_eq_true] at h
  simp [Lowering.lowerE, L.lower_of_native (h e he)]

end

/-! ## A manifest's view -/

/-- An entry, as a manifest states it, of the function that `call` calls natively. -/
def Form.view (call : Expr) : Form Expr → Option LoweringView.Entry
  | .native exact _ => some ⟨exact, true⟩
  | .template t exact _ => some ⟨exact, t == call⟩
  | .refused _ => none

/-- A function's scale is one the families are proved for (`Family.Of`). -/
def UnFn.familyStated : UnFn → Bool
  | .dtrunc k | .dround k => decide (k ≤ Family.maxScale)
  | _ => true

/-- An entry of a family, of the function that `call` calls natively. -/
def Family.Stated.view (call : Expr) (s : Family.Stated) : LoweringView.Entry := ⟨s.2.1, s.1 == call⟩

namespace Manifest

/-- **What the per-plan answers read of a manifest's lowering.** A function that it refuses, or that it
doesn't state, has no entry. -/
def LoweringTable.view (l : LoweringTable) : LoweringView
  | .un f => match Family.un l.families f with
    | some s => if f.familyStated then s.map (·.view (.un f (.field 0))) else none
    | none => (l.un.lookup f).bind (·.view (.un f (.field 0)))
  | .bin f => match Family.bin l.families f with
    | some s => s.map (·.view (.bin f (.field 0) (.field 1)))
    | none => (l.bin.lookup f).bind (·.view (.bin f (.field 0) (.field 1)))
  | .agg _ | .hof _ => none

theorem lookup_map_self {α β : Type} [BEq α] [LawfulBEq α] {g : α → β} {a : α} {b : β} :
    ∀ {xs : List α}, (xs.map fun x => (x, g x)).lookup a = some b → b = g a
  | [], h => by simp at h
  | x :: xs, h => by
    simp only [List.map_cons, List.lookup_cons] at h
    split at h
    · rename_i hx
      rw [← Option.some.inj h, eq_of_beq hx]
    · exact lookup_map_self h

variable [Boxes.Ambient]

/-- **What a printed lowering states of a function is the compiled entry's.** -/
theorem LoweringTable.view_of {l : LoweredEntry} {missing : List (String × List String)}
    {c : Functions.Ctor} {x : LoweringView.Entry} (h : (LoweringTable.of l missing).view c = some x) :
    l.lowering.view c = some x := by
  match c with
  | .agg _ | .hof _ => cases h
  | .un f =>
    simp only [LoweringTable.view] at h
    split at h
    · rename_i s hs
      split at h
      · rename_i hk
        rw [Lowering.view]
        have := l.familiesOf.un f s
          (fun k hf => by rcases hf with rfl | rfl <;> simpa [UnFn.familyStated] using hk) hs
        rw [← this] at h
        simpa [Family.Stated.view, Option.map_map, Function.comp_def] using h
      · cases h
    · obtain ⟨y, hy, hx⟩ := Option.bind_eq_some_iff.mp h
      have hy := lookup_map_self hy
      subst hy
      rw [Lowering.view]
      cases hm : missingReason missing (.un f) with
      | some _ => simp [hm, Form.view] at hx
      | none =>
        cases he : l.lowering.un f with
        | none => simp [hm, he, Form.view] at hx
        | some e =>
          simp only [hm, he] at hx
          split at hx <;> rename_i ht <;> simpa [Form.view, ht] using hx
  | .bin f =>
    simp only [LoweringTable.view] at h
    split at h
    · rename_i s hs
      rw [Lowering.view]
      have := l.familiesOf.bin f s hs
      rw [← this] at h
      simpa [Family.Stated.view, Option.map_map, Function.comp_def] using h
    · obtain ⟨y, hy, hx⟩ := Option.bind_eq_some_iff.mp h
      have hy := lookup_map_self hy
      subst hy
      rw [Lowering.view]
      cases hm : missingReason missing (.bin f) with
      | some _ => simp [hm, Form.view] at hx
      | none =>
        cases he : l.lowering.bin f with
        | none => simp [hm, he, Form.view] at hx
        | some e =>
          simp only [hm, he] at hx
          split at hx <;> rename_i ht <;> simpa [Form.view, ht] using hx

/-- A plan that the printed lowering says is lowered exactly, the compiled one lowers exactly. -/
theorem LoweringTable.exactOnV_of {l : LoweredEntry} {missing : List (String × List String)} {r : Rel}
    (h : r.exactOnV (LoweringTable.of l missing).view = true) : r.exactOnV l.lowering.view = true := by
  simp only [Rel.exactOnV, List.all_eq_true] at h ⊢
  refine fun e he => Expr.allCalls_mono (fun c hc => ?_) (h e he)
  obtain ⟨x, hx, hb⟩ := (Option.any_eq_true ..).mp hc
  exact (Option.any_eq_true ..).mpr ⟨x, view_of hx, hb⟩

/-- A plan of native calls alone by the printed lowering is one by the compiled one. -/
theorem LoweringTable.nativeOnV_of {l : LoweredEntry} {missing : List (String × List String)} {r : Rel}
    (h : r.nativeOnV (LoweringTable.of l missing).view = true) :
    r.nativeOnV l.lowering.view = true := by
  simp only [Rel.nativeOnV, List.all_eq_true] at h ⊢
  refine fun e he => Expr.allCalls_mono (fun c hc => ?_) (h e he)
  obtain ⟨x, hx, hb⟩ := (Option.any_eq_true ..).mp hc
  exact (Option.any_eq_true ..).mpr ⟨x, view_of hx, hb⟩

end Manifest

/-- **What an engine's verdict reads beside its rows** (ruling 584): the theorems by which a run there may
leave out checks, by name, and the exceptions its writer's translation rests on. A compiled entry gives
one (`EngineEntry.engineClaims`), and so does a manifest (`Manifest.engineClaims`). -/
structure EngineClaims where
  /-- The theorem of `EngineEntry.guardFree`. -/
  guardFree : Option String := none
  /-- The theorem of `EngineEntry.marks`. -/
  marks : Option String := none
  /-- `Rendering.exceptions` of the engine's lowering. -/
  exceptions : List (String × List String) := []
  deriving BEq

def EngineEntry.engineClaims (e : EngineEntry) : EngineClaims where
  guardFree := e.guardFreeName?.map reportedName
  marks := e.marksName?.map reportedName
  exceptions := (e.lowered.map (Rendering.exceptions ·.renderings)).getD []

/-- A manifest's claims, once it is `Manifest.capped`. The guard-free theorem speaks of the engine's
lowering, so a manifest without one has none. It covers a run only of a plan that `exact_lowering` says yes
to, by exact entries alone for a loaded engine. A kind in `lowering.decisions` would leave such a plan as it is
(`ExactKind.fixed`), so a kind is no reason to withhold the name. A manifest from outside that selects one is
refused at load until #5482 (`Manifest.decisionProblem?`). -/
def Manifest.engineClaims (m : Manifest) : EngineClaims where
  guardFree := m.lowering.bind fun _ => m.theorems.bind (·.guardFree)
  marks := m.theorems.bind (·.marks)
  exceptions := (m.lowering.map (Rendering.exceptions ·.renderings)).getD []

/-- What a checker answers for a loaded engine from (#5012): its rows, its lowering where its manifest
states one, and its claims. -/
structure LoadedEngine where
  rows : EngineProfile
  view : Option LoweringView
  claims : EngineClaims

end Substrait
