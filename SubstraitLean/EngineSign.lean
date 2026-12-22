import Sverify.Analysis.Contracts.Sound
import Sverify.Core.StatProps

/-!
# What an engine's own doubles keep (#5205)

The analysis of a plan (`Rel.aeval`) describes the reference's values. An engine's double
`SUM` or `AVG` is near the reference's, not equal to it, so an expression over one is
described from what the engine's own value keeps: `Expr.engineAbs` evaluates `Expr.absD`
over a description of the engine's columns, which `Epsilon.engineEnv` gives.
`0.1 - AVG(x)` has no sign there where only `0 ≤ AVG(x)` is known, though the exact mean is
at most `0.1`.

`Expr.absD_sound` is the lemma of every listed step: negation, `+`, `-`, `*` and `/`,
`GREATEST` and `LEAST`, and `CASE`, which writes `ABS`, `COALESCE` and `NULLIF`. The engine
computes these as the reference does from the same operands. It may compute the other calls
otherwise (`Expr.opaqueCall`). Each of those becomes a column of its own (`Expr.cut`), with
what is known of the engine's value (`callVal`):

* a quotient on an engine that may multiply by the reciprocal: either way of dividing;
* a source mark (D52): the sign of the plan's value (`mark_sign`), since the source's is
  within a relative band of it;
* any other call: nothing.
-/

namespace Substrait

open FloatCode

/-- The sign of `b`: at least `0` where `b` is, at most `0` where it is. -/
def Bound.signPart (b : Bound) : Bound :=
  ⟨b.lo.bind fun l => if 0 ≤ l then some 0 else none,
    b.hi.bind fun h => if h ≤ 0 then some 0 else none⟩

/-- A value that keeps the sign `b` gives is in its sign part. -/
theorem Bound.signPart_mem {b : Bound} {v : Int} (hlo : ∀ l, b.lo = some l → 0 ≤ l → 0 ≤ v)
    (hhi : ∀ h, b.hi = some h → h ≤ 0 → v ≤ 0) : b.signPart.Mem v := by
  constructor
  · intro l hl
    obtain ⟨x, hx, hl⟩ := Option.bind_eq_some_iff.mp hl
    split at hl
    · next h0 => cases hl; exact hlo x hx h0
    · cases hl
  · intro l hl
    obtain ⟨x, hx, hl⟩ := Option.bind_eq_some_iff.mp hl
    split at hl
    · next h0 => cases hl; exact hhi x hx h0
    · cases hl

/-- A value with the signs that a value of `b` has is in `b`'s sign part. -/
theorem Bound.signPart_of_sign {b : Bound} {v w : Int} (h : b.Mem v) (hp : 0 ≤ v → 0 ≤ w)
    (hn : v ≤ 0 → w ≤ 0) : b.signPart.Mem w :=
  signPart_mem (fun l hl h0 => hp (Int.le_trans h0 (h.1 l hl)))
    fun l hl h0 => hn (Int.le_trans (h.2 l hl) h0)

/-- `b` widened by `t` units of `2⁻¹⁰⁷⁴` (`scaled`) on both sides. -/
def Bound.widen (t : Nat) (b : Bound) : Bound :=
  ⟨b.lo.map fun l => codeLo (scaled l - t),
   b.hi.map fun h => codeHi (scaled h + t)⟩

/-- **A value within `t` of one of `b` is in `b` widened by `t`.** -/
theorem Bound.widen_mem {b : Bound} {t : Nat} {r v : Int} (hr : b.Mem r)
    (hv : (scaled v - scaled r).natAbs ≤ t) : (b.widen t).Mem v := by
  obtain ⟨lo, hi⟩ := b
  obtain ⟨hlo, hhi⟩ := hr
  constructor
  · intro l hl
    cases lo with
    | none => simp [widen] at hl
    | some x =>
      simp only [Bound.widen, Option.map_some, Option.some.injEq] at hl
      subst hl
      have := scaled_mono (hlo x rfl)
      exact codeLo_le (by omega)
  · intro h hh
    cases hi with
    | none => simp [widen] at hh
    | some x =>
      simp only [Bound.widen, Option.map_some, Option.some.injEq] at hh
      subst hh
      have := scaled_mono (hhi x rfl)
      exact le_codeHi (by omega)

/-- The sign of the numbers `a` describes. -/
def AVal.sign (a : AVal) : Bound := a.int.elim Bound.top Bound.signPart

variable [Boxes.Ambient]

omit [Boxes.Ambient] in
theorem AVal.mem_sign {a : AVal} {v : Int} (h : a.Mem (.float v)) : a.sign.Mem (canon v) := by
  obtain ⟨b, hb, hm, _⟩ := h
  simp only [AVal.sign, hb, Option.elim]
  exact Bound.signPart_of_sign hm id id

/-- The sign of a `SUM` or `AVG` of values `a` describes: theirs, where each is a double. -/
def AVal.sumSign (a : AVal) : Bound := if a.kindOnly .float then a.sign else Bound.top

omit [Boxes.Ambient] in
/-- **A sum that keeps the sign of its values is in `sumSign`.** `hp` and `hn` are what
`FloatBounds.StdModel.TreeSum.sign` gives of every order but Kahan's. -/
theorem AVal.mem_sumSign {a : AVal} {cs : List Int} {s : Int}
    (h : ∀ c ∈ cs, a.Mem (.float c)) (hp : (∀ c ∈ cs, 0 ≤ canon c) → 0 ≤ canon s)
    (hn : (∀ c ∈ cs, canon c ≤ 0) → canon s ≤ 0) : a.sumSign.Mem (canon s) := by
  unfold AVal.sumSign
  split
  · unfold AVal.sign
    cases hb : a.int with
    | none => exact Bound.mem_top _
    | some b =>
      simp only [Option.elim]
      have hm : ∀ c ∈ cs, b.Mem (canon c) := fun c hc => by
        obtain ⟨b', hb', hm, _⟩ := h c hc
        rw [hb] at hb'; cases hb'; exact hm
      exact Bound.signPart_mem (fun l hl h0 => hp fun c hc => Int.le_trans h0 ((hm c hc).1 l hl))
        fun l hl h0 => hn fun c hc => Int.le_trans ((hm c hc).2 l hl) h0
  · exact Bound.mem_top _

/-! ### The calls an engine may compute otherwise -/

/-- The functions of one argument every engine computes as the reference does from the same
argument: exact, or rounded once correctly. A new one is opaque until it is listed. -/
def UnFn.listed : UnFn → Bool
  | .not | .isNull | .neg | .fneg | .itof | .ffloor | .fceil | .fround | .froundEven
  | .widen | .raise _ => true
  | _ => false

/-- `UnFn.listed` for two arguments. -/
def BinFn.listed : BinFn → Bool
  | .add | .sub | .mul | .eq | .lt | .and | .or | .fadd | .fsub | .fmul | .fdiv | .fdivIeee
  | .greatest | .least => true
  | _ => false

/-- May the engine compute this call otherwise than the reference does from the same
operands? `recip`: it may divide by multiplying with the reciprocal (`Epsilon.divRecip`). -/
def Expr.opaqueCall (recip : Bool) : Expr → Bool
  | .lit _ | .field _ | .ifThen _ _ _ => false
  | .un f _ => !f.listed
  | .bin f _ _ => !f.listed || (recip && (f == .fdiv || f == .fdivIeee))
  | .hof _ _ _ => true

/-- The opaque calls of `e`, each after those among its operands. A lambda's body is not
entered: it reads another row. -/
def Expr.opaqueCalls (recip : Bool) : Expr → List Expr
  | .lit _ | .field _ => []
  | e@(.un _ a) => a.opaqueCalls recip ++ if e.opaqueCall recip then [e] else []
  | e@(.bin _ a b) =>
    a.opaqueCalls recip ++ b.opaqueCalls recip ++ if e.opaqueCall recip then [e] else []
  | .ifThen c t e => c.opaqueCalls recip ++ t.opaqueCalls recip ++ e.opaqueCalls recip
  | e@(.hof _ _ _) => [e]

/-- `e` reading the value of each call of `bs` from a column of its own, from column `n` on. -/
def Expr.cut (n : Nat) (bs : List Expr) (e : Expr) : Expr :=
  match bs.idxOf? e with
  | some i => .field (n + i)
  | none => match e with
    | .un f a => .un f (a.cut n bs)
    | .bin f a b => .bin f (a.cut n bs) (b.cut n bs)
    | .ifThen c t e => .ifThen (c.cut n bs) (t.cut n bs) (e.cut n bs)
    | e => e

/-- `1.0`. -/
def Expr.oneF : Value := .float FloatCode.one

/-- What an engine may give for the opaque call `e`, from the row `x` that holds its columns
and the values of the calls `bs` before it. -/
def CallVal (n : Nat) (bs : List Expr) (x : Row) (e : Expr) (v : Value) : Prop :=
  match e with
  | .un (.approx k) a =>
    ((a.cut n bs).eval x = .null ∧ v = .null) ∨ ∃ p q, (a.cut n bs).eval x = .float p ∧
      v = .float q ∧ Dbl q ∧
      2 ^ 53 * (scaled (canon q) - scaled (canon p)).natAbs ≤ k * (scaled (canon p)).natAbs
  | .bin f a b =>
    let y := (a.cut n bs).eval x
    let z := (b.cut n bs).eval x
    f == .fdiv || f == .fdivIeee → v = f.apply y z ∨ v = BinFn.fmul.apply y (f.apply Expr.oneF z)
  | _ => True

/-- The description of `CallVal`'s values. -/
def callVal (n : Nat) (bs : List Expr) (env : List AVal) : Expr → AVal
  | .un (.approx k) a =>
    let d := (a.cut n bs).absD env []
    if k < 2 ^ 53 then { null := d.null, int := some d.sign, nk := some .float } else AVal.top
  | .bin f a b =>
    if f == .fdiv || f == .fdivIeee then
      let y := (a.cut n bs).absD env []
      let z := (b.cut n bs).absD env []
      (f.abs y z).join (BinFn.fmul.abs y (f.abs (AVal.ofValue Expr.oneF) z))
    else AVal.top
  | _ => AVal.top

omit [Boxes.Ambient] in
/-- **A double within a relative band narrower than 1 keeps the sign.** -/
theorem mark_sign {k : Nat} {p q : Int} (hk : k < 2 ^ 53) (hq : Dbl q)
    (h : 2 ^ 53 * (scaled (canon q) - scaled (canon p)).natAbs ≤ k * (scaled (canon p)).natAbs) :
    (0 ≤ canon p → 0 ≤ canon q) ∧ (canon p ≤ 0 → canon q ≤ 0) := by
  have hc := Substrait.Dbl.odd_or_zero (FloatCode.dbl_canon hq) (FloatCode.canon_idem q)
  generalize canon p = a at *
  generalize canon q = b at *
  have hlt : (scaled b - scaled a).natAbs ≤ (scaled a).natAbs ∧
      ((scaled a).natAbs ≠ 0 → (scaled b - scaled a).natAbs < (scaled a).natAbs) := by
    have h1 := Nat.mul_le_mul_right (scaled a).natAbs (Nat.le_of_lt hk)
    refine ⟨Nat.le_of_mul_le_mul_left (Nat.le_trans h h1) (by decide), fun h0 => ?_⟩
    exact Nat.lt_of_mul_lt_mul_left (a := 2 ^ 53)
      (Nat.lt_of_le_of_lt h (Nat.mul_lt_mul_of_pos_right hk (by omega)))
  unfold scaled at hlt
  constructor
  · intro h0
    have ha : ¬ a < 0 := by omega
    rcases Int.lt_or_le b 0 with hb | hb
    · exfalso; simp only [ha, hb, ite_true, ite_false] at hlt; omega
    · exact hb
  · intro h0
    rcases Int.lt_or_le 0 b with hb | hb
    · exfalso
      have hb' : ¬ b < 0 := by omega
      simp only [hb', ite_false] at hlt
      split at hlt <;> omega
    · exact hb

theorem Expr.absD_mem {env : List AVal} {x : Row} (h : EnvMem env x) (e : Expr) :
    (e.absD env []).Mem (e.eval x) :=
  Expr.absD_sound h (by simp [FactsHold]) (ks := []) (by simp [KsHold]) e

/-- **`callVal` describes every value an engine may give for an opaque call.** -/
theorem callVal_mem {n : Nat} {bs : List Expr} {env : List AVal} {x : Row} {e : Expr} {v : Value}
    (h : EnvMem env x) (hv : CallVal n bs x e v) : (callVal n bs env e).Mem v := by
  unfold callVal
  split
  · rename_i k a
    simp only
    split
    · next hk =>
      have hm := Expr.absD_mem h (a.cut n bs)
      rcases hv with ⟨hr, rfl⟩ | ⟨p, q, hr, rfl, hd, hn⟩
      · rw [hr] at hm; exact hm
      · rw [hr] at hm
        obtain ⟨b, hb, hm, _⟩ := hm
        obtain ⟨h1, h2⟩ := mark_sign hk hd hn
        refine ⟨_, rfl, ?_, rfl⟩
        simp only [AVal.sign, hb, Option.elim]
        exact Bound.signPart_of_sign hm h1 h2
    · exact AVal.mem_top _
  · rename_i f a b
    split
    · next hf =>
      have hy := Expr.absD_mem h (a.cut n bs)
      have hz := Expr.absD_mem h (b.cut n bs)
      rcases hv hf with rfl | rfl
      · exact AVal.mem_join_left (BinFn.abs_sound f hy hz)
      · exact AVal.mem_join_right
          (BinFn.abs_sound _ hy (BinFn.abs_sound f (AVal.mem_ofValue _) hz))
    · exact AVal.mem_top _
  · exact AVal.mem_top _

/-- A row `x` and the engine's values for the calls `es`, each computed from the ones before
it (`done`): the row `y`. -/
inductive CallRow (n : Nat) : List Expr → List Expr → Row → Row → Prop
  | nil {done x} : CallRow n done [] x x
  | cons {done e es x v y} : CallVal n done x e v → CallRow n (done ++ [e]) es (x ++ [v]) y →
      CallRow n done (e :: es) x y

/-- `env` with a description of each call of `es`. -/
def callEnv (n : Nat) : List Expr → List Expr → List AVal → List AVal
  | _, [], env => env
  | done, e :: es, env => callEnv n (done ++ [e]) es (env ++ [callVal n done env e])

theorem callEnv_mem {n : Nat} {done es : List Expr} {x y : Row} (hr : CallRow n done es x y) :
    ∀ {env : List AVal}, EnvMem env x → env.length = x.length → EnvMem (callEnv n done es env) y := by
  induction hr with
  | nil => intro env h _; exact h
  | cons hv _ ih =>
    intro env h hl
    refine ih (EnvMem.append h (fun i => ?_) hl) (by simp [hl])
    cases i with
    | zero => exact callVal_mem h hv
    | succ i => simp [AVal.mem_top]

/-- The calls of `e` that an engine may compute otherwise, each once. -/
def Expr.calls (recip : Bool) (e : Expr) : List Expr := (e.opaqueCalls recip).eraseDups

/-- What an engine's value of `e` may be, from a description `env` of its own columns. -/
def Expr.engineAbs (recip : Bool) (env : List AVal) (e : Expr) : AVal :=
  let bs := e.calls recip
  (e.cut env.length bs).absD (callEnv env.length [] bs env) []

/-- **`engineAbs` describes the engine's value of `e`**: on a row `x` of its own values, with
its own value of each opaque call (`y`). -/
theorem Expr.engineAbs_mem {recip : Bool} {env : List AVal} {x y : Row} {e : Expr}
    (h : EnvMem env x) (hl : env.length = x.length)
    (hr : CallRow env.length [] (e.calls recip) x y) :
    (e.engineAbs recip env).Mem ((e.cut env.length (e.calls recip)).eval y) :=
  Expr.absD_mem (callEnv_mem hr h hl) _

end Substrait
