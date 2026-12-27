import Sverify.Polars.Engine
import Sverify.Engines.LoweredRuns

/-!
# Polars's run, both branches (#2539 C3, D77, rulings 342 and 343)

Branch (i): Polars runs the plan the checker writes for its table, lowered by
`Lowering.polars`; where the plan clause holds and the lowered expressions reach only
Lean-exact entries (here the native ones), its result is one Polars's approximate table
allows (`Engine.polars_soundRuns`). Branch (ii) is `Engine.polars_sound`, unchanged. The
two are joined by `Engine.sound_join` (`Engine.polars_sound_join`).
-/

namespace Substrait

variable [Boxes.Ambient]

/-- `e` with every decimal product written as a difference: no `dmul` is left. -/
def Expr.noDmul : Expr → Expr
  | .lit v => .lit v
  | .field i => .field i
  | .un f a => .un f a.noDmul
  | .bin .dmul a b => .bin .dsub a.noDmul b.noDmul
  | .bin f a b => .bin f a.noDmul b.noDmul
  | .ifThen c t e => .ifThen c.noDmul t.noDmul e.noDmul
  | .hof f l b => .hof f l.noDmul b.noDmul

omit [Boxes.Ambient] in
theorem Expr.noDmul_ne_avg (e : Expr) (k : UnFn) (s c : Nat) :
    e.noDmul ≠ .un k (.bin .ddiv (.bin .dmul (.field s) (.lit (.int 10000))) (.field c)) := by
  intro h
  cases e with
  | un f a =>
    cases a with
    | bin g x y =>
      cases g <;> simp [Expr.noDmul] at h
      obtain ⟨-, h, -⟩ := h
      cases x with
      | bin g' _ _ => cases g' <;> simp [Expr.noDmul] at h
      | _ => simp [Expr.noDmul] at h
    | _ => simp [Expr.noDmul] at h
  | bin g _ _ => cases g <;> simp [Expr.noDmul] at h
  | _ => simp [Expr.noDmul] at h

/-- Polars's table entries proved Lean-exact: the native ones. -/
abbrev Lowering.polarsFlags : Lowering.polars.LeanFlags := Lowering.LeanFlags.native _

theorem Expr.noDmul_of_leanB : ∀ {e : Expr}, e.leanB Lowering.polarsFlags = true → e.noDmul = e
  | .lit _, _ | .field _, _ => rfl
  | .un _ a, h => by
    simp only [Expr.leanB, Bool.and_eq_true] at h
    simp only [noDmul, noDmul_of_leanB h.2]
  | .bin f a b, h => by
    simp only [Expr.leanB, Bool.and_eq_true] at h
    have hf : f ≠ .dmul := by
      rintro rfl
      have := h.1.1
      simp [Lowering.polarsFlags, Lowering.LeanFlags.native, Lowering.nativeBin, Lowering.polars,
        polarsOn, Polars.dmulEntry, Polars.dmulTemplate] at this
    cases f <;> first | exact absurd rfl hf |
      simp only [noDmul, noDmul_of_leanB h.1.2, noDmul_of_leanB h.2]
  | .ifThen c t e, h => by
    simp only [Expr.leanB, Bool.and_eq_true] at h
    simp only [noDmul, noDmul_of_leanB h.1.1, noDmul_of_leanB h.1.2, noDmul_of_leanB h.2]
  | .hof _ l b, h => by
    simp only [Expr.leanB, Bool.and_eq_true] at h
    simp only [noDmul, noDmul_of_leanB h.1, noDmul_of_leanB h.2]

theorem Lowering.polars_blindNative : Lowering.polars.BlindNative :=
  ⟨fun u hu => by cases u <;> simp [Functions.Ctor.valueBlind] at hu <;> rfl,
    fun b hb => by cases b <;> simp [Functions.Ctor.valueBlind] at hb <;> rfl⟩

/-- Dividing first leaves alone a plan that reaches only native entries: it multiplies no decimals (ruling
355, S5). So the plan the checker writes for Polars, `(divideFirst r).enginePlan`, is the one
`Engine.RunsWritten` names, `r.enginePlan` (ruling 585, A4). -/
theorem Rel.divideFirst_of_leanB {r : Rel} (h : r.leanB Lowering.polarsFlags = true) :
    DecimalAvg.divideFirst r = r := Rel.divideFirst_eq_self fun e he r0 => by
    have hl := List.all_eq_true.mp h e he
    simp only [Bool.and_eq_true] at hl
    unfold DecimalAvg.divided
    cases ha : DecimalAvg.avg? r0 e with
    | none => rfl
    | some p =>
      obtain ⟨k, s, c⟩ := p
      obtain ⟨-, he⟩ := DecimalAvg.avg?_some ha
      exact absurd (Expr.noDmul_of_leanB hl.2 |>.trans he) (Expr.noDmul_ne_avg e k s c)

/-- So it leaves alone that plan as it is written, whose shims and sorts add nothing to divide
(`DecimalAvg.divideFirst_written`). -/
theorem Rel.divideFirst_enginePlan {r : Rel} (h : r.leanB Lowering.polarsFlags = true)
    (t : ProfileTable) (cat : Catalog) :
    DecimalAvg.divideFirst (r.enginePlan t cat) = r.enginePlan t cat := by
  have := DecimalAvg.divideFirst_written t cat r
  rwa [Rel.divideFirst_of_leanB h] at this

/-- **Branch (i) for Polars** (D77). -/
theorem Engine.polars_soundRuns :
    Engine.polars.SoundRuns (Engine.LoweredSide Engine.polars Lowering.polars Lowering.polarsFlags) :=
  Engine.soundRuns_of_table
    (ProfileTable.honoursNulls_of_honoursNullsB rfl)
    (fun b hb => by
      have h : Engine.polars.table.allows "agg.quant" "quantile_interp" [] = ["LINEAR_DIFF"] := rfl
      rw [h, List.mem_singleton] at hb
      simp [hb])
    rfl Lowering.polars_blindNative _
    fun r cat h => by
      show (Lowering.polars.lowerRel? (DecimalAvg.divideFirst (r.enginePlan _ cat))).toOption = _
      rw [Rel.divideFirst_enginePlan h]

/-- **Polars's run, on the branch the checker decides** (ruling 343 J1). -/
theorem Engine.polars_sound_join {cat : Catalog} {r : Rel} (d : Bool)
    (hs : Engine.BranchSide (Engine.LoweredSide Engine.polars Lowering.polars Lowering.polarsFlags)
      Engine.PolarsSide cat r d) : Engine.polars.BranchClaim cat r d :=
  Engine.sound_join Engine.polars_soundRuns Engine.polars_sound d hs

end Substrait
