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
otherwise (`Expr.opaqueCall`), and `CallVal` says what is known of its value:

* a quotient on an engine that may multiply by the reciprocal: either way of dividing;
* a source mark (D52): the sign of the plan's value (`mark_sign`), since the source's is
  within a relative band of it;
* any other call: nothing.

`Expr.treeAbs` follows the expression, so the call in `CASE WHEN n > 0 THEN s / n END` is read
where `n > 0`. `Expr.cut` gives each outermost call a column of its own, which relates two uses
of one call. `Expr.engineAbs` takes both.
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

/-- `b`'s sign part, and whether `b` is away from `0`: above `0` (code `1` on) where `b` is,
below it where `b` is. -/
def Bound.zeroPart (b : Bound) : Bound :=
  ⟨b.lo.bind fun l => if 0 < l then some 1 else if 0 ≤ l then some 0 else none,
    b.hi.bind fun h => if h < 0 then some (-1) else if h ≤ 0 then some 0 else none⟩

omit [Boxes.Ambient] in
theorem Bound.mem_zeroPart {b : Bound} {v : Int} (h : b.Mem v) : b.zeroPart.Mem v := by
  constructor
  · intro l hl
    obtain ⟨x, hx, hl⟩ := Option.bind_eq_some_iff.mp hl
    have := h.1 x hx
    split at hl
    · cases hl; omega
    · split at hl
      · cases hl; omega
      · cases hl
  · intro l hl
    obtain ⟨x, hx, hl⟩ := Option.bind_eq_some_iff.mp hl
    have := h.2 x hx
    split at hl
    · cases hl; omega
    · split at hl
      · cases hl; omega
      · cases hl

/-- `Bound.zeroPart` of the numbers `a` describes. -/
def AVal.zeroPart (a : AVal) : Bound := a.int.elim Bound.top Bound.zeroPart

omit [Boxes.Ambient] in
theorem AVal.mem_zeroPart {a : AVal} {v : Int} (h : a.Mem (.float v)) :
    a.zeroPart.Mem (canon v) := by
  obtain ⟨b, hb, hm, _⟩ := h
  simp only [AVal.zeroPart, hb, Option.elim]
  exact Bound.mem_zeroPart hm

/-- The code of `2⁻⁹⁰⁰`: an average over fewer than `2⁶⁴` values at least that far from `0`
can't underflow to `0`. -/
def awayCode : Int := 2 * 2 ^ 174 + 1

#guard letI := Boxes.Ambient.none; awayCode == FloatCode.ofFloat (Float.scaleB 1.0 (-900))

/-- The ends of `a`'s doubles that a sum of one or more of them keeps: a lower end at least
`0`, an upper end at most `0`. -/
def AVal.sumEnds (a : AVal) : Bound :=
  if a.kindOnly .float then
    a.int.elim Bound.top fun b => ⟨b.lo.filter (0 ≤ ·), b.hi.filter (· ≤ 0)⟩
  else Bound.top

/-- What an average of one or more of `a`'s doubles keeps: their sign, and that they are away
from `0` where each is by `2⁻⁹⁰⁰`. -/
def AVal.avgEnds (a : AVal) : Bound :=
  if a.kindOnly .float then
    a.int.elim Bound.top fun b =>
      ⟨b.lo.bind fun l => if awayCode ≤ l then some 1 else if 0 ≤ l then some 0 else none,
        b.hi.bind fun h => if h ≤ -awayCode then some (-1) else if h ≤ 0 then some 0 else none⟩
  else Bound.top

omit [Boxes.Ambient] in
/-- **A sum in any order is in `sumEnds`.** `hp` and `hn` are what
`FloatBounds.StdModel.TreeSum.bound` gives of every order but Kahan's. -/
theorem AVal.mem_sumEnds {a : AVal} {cs : List Int} {s : Int} (h : ∀ c ∈ cs, a.Mem (.float c))
    (hp : ∀ l, 0 ≤ l → (∀ c ∈ cs, l ≤ canon c) → l ≤ canon s)
    (hn : ∀ l, l ≤ 0 → (∀ c ∈ cs, canon c ≤ l) → canon s ≤ l) : a.sumEnds.Mem (canon s) := by
  unfold AVal.sumEnds
  split
  · cases hb : a.int with
    | none => exact Bound.mem_top _
    | some b =>
      have hm : ∀ c ∈ cs, b.Mem (canon c) := fun c hc => by
        obtain ⟨b', hb', hm, _⟩ := h c hc
        rw [hb] at hb'; cases hb'; exact hm
      constructor
      · intro l hl
        obtain ⟨hl, h0⟩ := Option.filter_eq_some_iff.mp hl
        exact hp l (by simpa using h0) fun c hc => (hm c hc).1 l hl
      · intro l hl
        obtain ⟨hl, h0⟩ := Option.filter_eq_some_iff.mp hl
        exact hn l (by simpa using h0) fun c hc => (hm c hc).2 l hl
  · exact Bound.mem_top _

omit [Boxes.Ambient] in
/-- **An average is in `avgEnds`.** `hp` and `hn` are `FloatBounds.StdModel.TreeSum.avg_sign`,
`hp'` and `hn'` `FloatBounds.StdModel.TreeSum.avg_away`. -/
theorem AVal.mem_avgEnds {a : AVal} {cs : List Int} {s : Int} (h : ∀ c ∈ cs, a.Mem (.float c))
    (hp : (∀ c ∈ cs, 0 ≤ canon c) → 0 ≤ canon s) (hn : (∀ c ∈ cs, canon c ≤ 0) → canon s ≤ 0)
    (hp' : (∀ c ∈ cs, awayCode ≤ canon c) → 0 < canon s)
    (hn' : (∀ c ∈ cs, canon c ≤ -awayCode) → canon s < 0) : a.avgEnds.Mem (canon s) := by
  unfold AVal.avgEnds
  split
  · cases hb : a.int with
    | none => exact Bound.mem_top _
    | some b =>
      have hm : ∀ c ∈ cs, b.Mem (canon c) := fun c hc => by
        obtain ⟨b', hb', hm, _⟩ := h c hc
        rw [hb] at hb'; cases hb'; exact hm
      constructor
      · intro l hl
        obtain ⟨x, hx, hl⟩ := Option.bind_eq_some_iff.mp hl
        split at hl
        · next h0 => cases hl; exact hp' fun c hc => Int.le_trans h0 ((hm c hc).1 x hx)
        · split at hl
          · next h0 => cases hl; exact hp fun c hc => Int.le_trans h0 ((hm c hc).1 x hx)
          · cases hl
      · intro l hl
        obtain ⟨x, hx, hl⟩ := Option.bind_eq_some_iff.mp hl
        split at hl
        · next h0 =>
          cases hl
          have := hn' fun c hc => Int.le_trans ((hm c hc).2 x hx) h0
          omega
        · split at hl
          · next h0 => cases hl; exact hn fun c hc => Int.le_trans ((hm c hc).2 x hx) h0
          · cases hl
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

/-- The outermost opaque calls of `e`. -/
def Expr.opaqueCalls (recip : Bool) : Expr → List Expr
  | .lit _ | .field _ => []
  | e@(.un _ a) => if e.opaqueCall recip then [e] else a.opaqueCalls recip
  | e@(.bin _ a b) =>
    if e.opaqueCall recip then [e] else a.opaqueCalls recip ++ b.opaqueCalls recip
  | .ifThen c t e => c.opaqueCalls recip ++ t.opaqueCalls recip ++ e.opaqueCalls recip
  | e@(.hof _ _ _) => [e]

/-- The outermost calls of `e` that an engine may compute otherwise, each once. -/
def Expr.calls (recip : Bool) (e : Expr) : List Expr := (e.opaqueCalls recip).eraseDups

/-- The value of `e` on the row `x`, where each opaque call has the value `w` gives it: the
engine's, with `w` its own values. -/
def Expr.evalW (recip : Bool) (w : Expr → Value) (x : Row) : Expr → Value
  | .lit v => v
  | .field i => x.getD i .null
  | e@(.un f a) => if e.opaqueCall recip then w e else f.apply (a.evalW recip w x)
  | e@(.bin f a b) =>
    if e.opaqueCall recip then w e else f.apply (a.evalW recip w x) (b.evalW recip w x)
  | .ifThen c t e =>
    if (c.evalW recip w x).isTrue then t.evalW recip w x else e.evalW recip w x
  | e@(.hof _ _ _) => w e

/-- `1.0`. -/
def Expr.oneF : Value := .float FloatCode.one

/-- Is `f` a division of doubles? -/
def BinFn.isFdiv : BinFn → Bool
  | .fdiv | .fdivIeee => true
  | _ => false

/-- What is known of an engine's value `w e` of an opaque call `e`: a source mark is within its
band (D52), a quotient is computed one way or the other, any other call may give anything. -/
def CallVal (recip : Bool) (w : Expr → Value) (x : Row) (e : Expr) : Prop :=
  match e with
  | .un (.approx k) a =>
    (a.evalW recip w x = .null ∧ w e = .null) ∨ ∃ p q, a.evalW recip w x = .float p ∧
      w e = .float q ∧ Dbl q ∧
      2 ^ 53 * (scaled (canon q) - scaled (canon p)).natAbs ≤ k * (scaled (canon p)).natAbs
  | .bin f a b =>
    let y := a.evalW recip w x
    let z := b.evalW recip w x
    f.isFdiv = true → w e = f.apply y z ∨ w e = BinFn.fmul.apply y (f.apply Expr.oneF z)
  | _ => True

/-- `CallVal` of each opaque call in `e`, those among another's operands included: what the
theorems below assume of the engine's own values `w`. -/
def Expr.CallsOk (recip : Bool) (w : Expr → Value) (x : Row) : Expr → Prop
  | .lit _ | .field _ | .hof _ _ _ => True
  | e@(.un _ a) => a.CallsOk recip w x ∧ (e.opaqueCall recip = true → CallVal recip w x e)
  | e@(.bin _ a b) => a.CallsOk recip w x ∧ b.CallsOk recip w x ∧
      (e.opaqueCall recip = true → CallVal recip w x e)
  | .ifThen c t e => c.CallsOk recip w x ∧ t.CallsOk recip w x ∧ e.CallsOk recip w x

-- Values meet it: a mark that is off by nothing, and a quotient computed by the reciprocal,
-- under a mark.
example : (Expr.un (.approx 17) (.field 0)).CallsOk true (fun _ => Expr.oneF) [Expr.oneF] :=
  ⟨trivial, fun _ => .inr ⟨FloatCode.one, FloatCode.one, rfl, rfl, by decide +kernel, by simp⟩⟩

example (y z : Value) (w : Expr → Value)
    (h : w (.bin .fdiv (.field 0) (.field 1)) =
      BinFn.fmul.apply y (BinFn.fdiv.apply Expr.oneF z)) :
    (Expr.bin .fdiv (.field 0) (.field 1)).CallsOk true w [y, z] :=
  ⟨trivial, trivial, fun _ _ => .inr h⟩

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

/-- What an engine's value of `e` may be, from a description `env` of its own columns, along
`e`'s structure: a branch of a `CASE` is read where its condition holds, if the engine computes
the condition as the reference does. -/
def Expr.treeAbs (recip : Bool) (env : List AVal) (e : Expr) : AVal :=
  if (e.opaqueCalls recip).isEmpty then e.absD env [] else
  match e with
  | .un (.approx k) a =>
    let d := a.treeAbs recip env
    if k < 2 ^ 53 then { null := d.null, int := some d.sign, nk := some .float } else AVal.top
  | .un f a => if f.listed then f.abs (a.treeAbs recip env) else AVal.top
  | .bin f a b =>
    let y := a.treeAbs recip env
    let z := b.treeAbs recip env
    if f.isFdiv then
      if recip then (f.abs y z).join (BinFn.fmul.abs y (f.abs (AVal.ofValue Expr.oneF) z))
      else f.abs y z
    else if f.listed then f.abs y z else AVal.top
  | .ifThen c t e =>
    if (c.opaqueCalls recip).isEmpty then
      (t.treeAbs recip (c.refine env)).join (e.treeAbs recip (c.refineNeg env))
    else (t.treeAbs recip env).join (e.treeAbs recip env)
  | _ => AVal.top

theorem Expr.evalW_of_noCalls {recip : Bool} {w : Expr → Value} {x : Row} :
    ∀ {e : Expr}, e.opaqueCalls recip = [] → e.evalW recip w x = e.eval x
  | .lit _, _ | .field _, _ => rfl
  | .un f a, h => by
    simp only [Expr.opaqueCalls] at h
    split at h
    · cases h
    · next hn => simp only [Expr.evalW, hn, Bool.false_eq_true, ite_false, Expr.eval, Expr.evalW_of_noCalls h]
  | .bin f a b, h => by
    simp only [Expr.opaqueCalls] at h
    split at h
    · cases h
    · next hn =>
      obtain ⟨h1, h2⟩ := List.append_eq_nil_iff.mp h
      simp only [Expr.evalW, hn, Bool.false_eq_true, ite_false, Expr.eval,
        Expr.evalW_of_noCalls h1, Expr.evalW_of_noCalls h2]
  | .ifThen c t e, h => by
    simp only [Expr.opaqueCalls, List.append_eq_nil_iff] at h
    obtain ⟨⟨h1, h2⟩, h3⟩ := h
    simp only [Expr.evalW, Expr.eval, Expr.evalW_of_noCalls h1, Expr.evalW_of_noCalls h2,
      Expr.evalW_of_noCalls h3]
  | .hof _ _ _, h => by simp [Expr.opaqueCalls] at h

omit [Boxes.Ambient] in
theorem Expr.opaqueCall_of_mem {recip : Bool} {b : Expr} :
    ∀ {e : Expr}, b ∈ e.opaqueCalls recip → b.opaqueCall recip = true
  | .lit _, h | .field _, h => by simp [Expr.opaqueCalls] at h
  | .un _ a, h => by
    simp only [Expr.opaqueCalls] at h
    split at h
    · next ho => rw [List.mem_singleton.mp h]; exact ho
    · exact Expr.opaqueCall_of_mem h
  | .bin _ a b, h => by
    simp only [Expr.opaqueCalls] at h
    split at h
    · next ho => rw [List.mem_singleton.mp h]; exact ho
    · rcases List.mem_append.mp h with h | h <;> exact Expr.opaqueCall_of_mem h
  | .ifThen _ _ _, h => by
    simp only [Expr.opaqueCalls, List.mem_append] at h
    rcases h with (h | h) | h <;> exact Expr.opaqueCall_of_mem h
  | .hof _ _ _, h => by
    simp only [Expr.opaqueCalls, List.mem_singleton] at h; rw [h]; rfl

/-- The calls of an outermost call of `e` are among those of `e`. -/
theorem Expr.CallsOk.of_mem {recip : Bool} {w : Expr → Value} {x : Row} {b : Expr} :
    ∀ {e : Expr}, e.CallsOk recip w x → b ∈ e.opaqueCalls recip → b.CallsOk recip w x
  | .lit _, _, h | .field _, _, h => by simp [Expr.opaqueCalls] at h
  | .un _ a, hw, h => by
    simp only [Expr.opaqueCalls] at h
    split at h
    · rw [List.mem_singleton.mp h]; exact hw
    · exact Expr.CallsOk.of_mem hw.1 h
  | .bin _ a b, hw, h => by
    simp only [Expr.opaqueCalls] at h
    split at h
    · rw [List.mem_singleton.mp h]; exact hw
    · rcases List.mem_append.mp h with h | h
      · exact Expr.CallsOk.of_mem hw.1 h
      · exact Expr.CallsOk.of_mem hw.2.1 h
  | .ifThen _ _ _, hw, h => by
    simp only [Expr.opaqueCalls, List.mem_append] at h
    rcases h with (h | h) | h
    · exact Expr.CallsOk.of_mem hw.1 h
    · exact Expr.CallsOk.of_mem hw.2.1 h
    · exact Expr.CallsOk.of_mem hw.2.2 h
  | .hof _ _ _, _, h => by
    simp only [Expr.opaqueCalls, List.mem_singleton] at h; rw [h]; trivial

/-- **`treeAbs` describes the engine's value of `e`** on a row `x` of its own values, with its
own value `w` of each opaque call in `e`. -/
theorem Expr.treeAbs_mem {recip : Bool} {w : Expr → Value} {x : Row} :
    ∀ (e : Expr), e.CallsOk recip w x →
      ∀ {env : List AVal}, EnvMem env x → (e.treeAbs recip env).Mem (e.evalW recip w x) := by
  intro e
  induction e with
  | lit v => intro _ env h; simpa [Expr.treeAbs, Expr.opaqueCalls, Expr.evalW, Expr.eval] using
      Expr.absD_mem h (.lit v)
  | field i => intro _ env h; simpa [Expr.treeAbs, Expr.opaqueCalls, Expr.evalW, Expr.eval] using
      Expr.absD_mem h (.field i)
  | hof f l b _ _ =>
    intro _ env _
    simp only [Expr.treeAbs, Expr.opaqueCalls, List.isEmpty_cons, Bool.false_eq_true, ite_false]
    exact AVal.mem_top _
  | un f a iha =>
    intro hw env h
    unfold Expr.treeAbs
    split
    · next hc => rw [Expr.evalW_of_noCalls (List.isEmpty_iff.mp hc)]; exact Expr.absD_mem h _
    · have ha := iha hw.1 h
      split
      · rename_i k a' heq
        cases heq
        simp only
        split
        · next hk =>
          have ho : (Expr.un (.approx k) a).opaqueCall recip = true := rfl
          simp only [Expr.evalW, ho, ite_true]
          rcases hw.2 ho with ⟨hr, hv⟩ | ⟨p, q, hr, hv, hd, hn⟩
          · rw [hr] at ha; rw [hv]; exact ha
          · rw [hr] at ha; rw [hv]
            obtain ⟨b, hb, hm, _⟩ := ha
            obtain ⟨h1, h2⟩ := mark_sign hk hd hn
            refine ⟨_, rfl, ?_, rfl⟩
            simp only [AVal.sign, hb, Option.elim]
            exact Bound.signPart_of_sign hm h1 h2
        · exact AVal.mem_top _
      · rename_i heq
        cases heq
        split
        · next hl =>
          simp only [Expr.evalW, Expr.opaqueCall, hl, Bool.not_true, Bool.false_eq_true, ite_false]
          exact UnFn.abs_sound _ ha
        · exact AVal.mem_top _
      all_goals first | exact AVal.mem_top _ | (rename_i heq; cases heq)
  | bin f a b iha ihb =>
    intro hw env h
    unfold Expr.treeAbs
    split
    · next hc => rw [Expr.evalW_of_noCalls (List.isEmpty_iff.mp hc)]; exact Expr.absD_mem h _
    · have ha := iha hw.1 h
      have hb := ihb hw.2.1 h
      simp only
      split
      · next hf =>
        have hl : f.listed = true := by cases f <;> first | rfl | cases hf
        have hq : (f == .fdiv || f == .fdivIeee) = true := by cases f <;> first | rfl | cases hf
        split
        · next hr =>
          have ho : (Expr.bin f a b).opaqueCall recip = true := by
            simp only [Expr.opaqueCall, hr, hq, Bool.and_self, Bool.or_true]
          simp only [Expr.evalW, ho, ite_true]
          rcases hw.2.2 ho hf with hv | hv <;> rw [hv]
          · exact AVal.mem_join_left (BinFn.abs_sound f ha hb)
          · exact AVal.mem_join_right
              (BinFn.abs_sound _ ha (BinFn.abs_sound f (AVal.mem_ofValue _) hb))
        · next hr =>
          have ho : (Expr.bin f a b).opaqueCall recip = false := by
            simp only [Bool.not_eq_true] at hr
            simp only [Expr.opaqueCall, hr, hl, Bool.not_true, Bool.false_and, Bool.or_self]
          simp only [Expr.evalW, ho, Bool.false_eq_true, ite_false]
          exact BinFn.abs_sound f ha hb
      · next hf =>
        have hq : (f == .fdiv || f == .fdivIeee) = false := by
          cases f <;> first | rfl | exact absurd rfl hf
        split
        · next hl =>
          have ho : (Expr.bin f a b).opaqueCall recip = false := by
            simp only [Expr.opaqueCall, hq, hl, Bool.not_true, Bool.and_false, Bool.or_self]
          simp only [Expr.evalW, ho, Bool.false_eq_true, ite_false]
          exact BinFn.abs_sound f ha hb
        · exact AVal.mem_top _
  | ifThen c t e ihc iht ihe =>
    intro hw env h
    unfold Expr.treeAbs
    split
    · next hc => rw [Expr.evalW_of_noCalls (List.isEmpty_iff.mp hc)]; exact Expr.absD_mem h _
    · simp only
      split
      · next hc =>
        have hc := Expr.evalW_of_noCalls (w := w) (x := x) (List.isEmpty_iff.mp hc)
        simp only [Expr.evalW, hc]
        split
        · next ht => exact AVal.mem_join_left (iht hw.2.1 (Expr.refine_sound env c h ht))
        · next ht =>
          exact AVal.mem_join_right (ihe hw.2.2 (Expr.refineNeg_sound env c h (by simpa using ht)))
      · simp only [Expr.evalW]
        split
        · exact AVal.mem_join_left (iht hw.2.1 h)
        · exact AVal.mem_join_right (ihe hw.2.2 h)

/-- `e` reading the value of each call of `bs` from a column of its own, from column `n` on. -/
def Expr.cut (n : Nat) (bs : List Expr) (e : Expr) : Expr :=
  match bs.idxOf? e with
  | some i => .field (n + i)
  | none => match e with
    | .field i => if i < n then .field i else .lit .null
    | .un f a => .un f (a.cut n bs)
    | .bin f a b => .bin f (a.cut n bs) (b.cut n bs)
    | .ifThen c t e => .ifThen (c.cut n bs) (t.cut n bs) (e.cut n bs)
    | e => e

/-- **The cut expression, on the row with the calls' values, has `e`'s value.** -/
theorem Expr.eval_cut {recip : Bool} {w : Expr → Value} {x : Row} {bs : List Expr}
    (ho : ∀ b ∈ bs, b.opaqueCall recip = true) :
    ∀ {e : Expr}, (∀ b ∈ e.opaqueCalls recip, b ∈ bs) →
      (e.cut x.length bs).eval (x ++ bs.map w) = e.evalW recip w x := by
  have hin : ∀ {e : Expr} {i : Nat}, bs.idxOf? e = some i →
      (Expr.field (x.length + i)).eval (x ++ bs.map w) = e.evalW recip w x := by
    intro e i hi
    obtain ⟨hlt, he⟩ := List.idxOf?_eq_some_iff.mp hi |>.imp fun h he => he.1
    have hmem : e ∈ bs := by
      have := List.getElem_mem hlt; rwa [he] at this
    have hop := ho e hmem
    have hw : e.evalW recip w x = w e := by
      cases e <;> simp_all [Expr.evalW, Expr.opaqueCall]
    rw [hw]
    simp only [Expr.eval, List.getD_eq_getElem?_getD]
    rw [List.getElem?_append_right (by omega), Nat.add_sub_cancel_left]
    simp [hlt, he]
  have hnot : ∀ {e : Expr}, bs.idxOf? e = none → (∀ b ∈ e.opaqueCalls recip, b ∈ bs) →
      e.opaqueCall recip = false := by
    intro e hn hs
    cases hb : e.opaqueCall recip with
    | false => rfl
    | true =>
      have : e ∈ e.opaqueCalls recip := by
        cases e <;> simp_all [Expr.opaqueCalls, Expr.opaqueCall]
      exact absurd (hs e this) (List.idxOf?_eq_none_iff.mp hn)
  intro e
  induction e with
  | lit v => intro hs; unfold Expr.cut; split
             · next h => exact hin h
             · rfl
  | field i =>
    intro hs; unfold Expr.cut; split
    · next h => exact hin h
    · show Expr.eval _ (if i < x.length then .field i else .lit .null) = x.getD i .null
      split
      · next hlt => simp [Expr.eval, List.getElem?_append_left hlt]
      · next hlt => simp [Expr.eval, Nat.not_lt.mp hlt]
  | hof f l b _ _ =>
    intro hs; unfold Expr.cut; split
    · next h => exact hin h
    · next h => exact absurd (hnot h hs) (by simp [Expr.opaqueCall])
  | un f a iha =>
    intro hs; unfold Expr.cut; split
    · next h => exact hin h
    · next h =>
      have hn := hnot h hs
      simp only [Expr.opaqueCalls, hn, Bool.false_eq_true, ite_false] at hs
      simp only [Expr.eval, Expr.evalW, hn, Bool.false_eq_true, ite_false, iha hs]
  | bin f a b iha ihb =>
    intro hs; unfold Expr.cut; split
    · next h => exact hin h
    · next h =>
      have hn := hnot h hs
      simp only [Expr.opaqueCalls, hn, Bool.false_eq_true, ite_false, List.mem_append] at hs
      simp only [Expr.eval, Expr.evalW, hn, Bool.false_eq_true, ite_false,
        iha fun b hb => hs b (.inl hb), ihb fun b hb => hs b (.inr hb)]
  | ifThen c t e ihc iht ihe =>
    intro hs; unfold Expr.cut; split
    · next h => exact hin h
    · simp only [Expr.opaqueCalls, List.mem_append] at hs
      simp only [Expr.eval, Expr.evalW, ihc fun b hb => hs b (.inl (.inl hb)),
        iht fun b hb => hs b (.inl (.inr hb)), ihe fun b hb => hs b (.inr hb)]

/-- `a`, its numbers in `b`'s interval as well. -/
def AVal.meetInt (a b : AVal) : AVal :=
  match a.int, b.int with
  | some x, some y => { a with int := some (x.meet y) }
  | _, _ => a

omit [Boxes.Ambient] in
theorem AVal.mem_meetInt {a b : AVal} {v : Value} (ha : a.Mem v) (hb : b.Mem v) :
    (a.meetInt b).Mem v := by
  unfold AVal.meetInt
  split
  · rename_i x y hx hy
    cases v
    case int | float | date | ts | tod | dec =>
      obtain ⟨p, hp, hm, hk⟩ := ha
      obtain ⟨q, hq, hn, _⟩ := hb
      rw [hx] at hp; rw [hy] at hq; cases hp; cases hq
      exact ⟨_, rfl, Bound.mem_meet hm hn, hk⟩
    all_goals exact ha
  · exact ha

/-- What an engine's value of `e` may be, from a description `env` of its own columns: along
`e`'s structure (`treeAbs`), and by `Expr.absD` with a column for each outermost opaque call,
which relates two uses of one call, as `ABS` has them. A lower
end of `0` says that the value is at least `0` in the order of `canon`, where every NaN is above
`+∞`: it doesn't say that the value is a number. An upper end below NaN's code does. -/
def Expr.engineAbs (recip : Bool) (env : List AVal) (e : Expr) : AVal :=
  let bs := e.calls recip
  if bs.isEmpty then e.absD env [] else
    (e.treeAbs recip env).meetInt
      ((e.cut env.length bs).absD (env ++ bs.map (·.treeAbs recip env)) [])

/-- **`engineAbs` describes the engine's value of `e`** on a row `x` of its own values, with its
own value `w` of each opaque call in `e`. -/
theorem Expr.engineAbs_mem {recip : Bool} {env : List AVal} {w : Expr → Value} {x : Row} {e : Expr}
    (hw : e.CallsOk recip w x) (h : EnvMem env x) (hl : env.length = x.length) :
    (e.engineAbs recip env).Mem (e.evalW recip w x) := by
  have hs : ∀ b, b ∈ e.calls recip ↔ b ∈ e.opaqueCalls recip := fun b => by
    simp [Expr.calls]
  unfold Expr.engineAbs
  simp only
  split
  · next hc =>
    have : e.opaqueCalls recip = [] := by
      rw [List.eq_nil_iff_forall_not_mem]
      intro b hb
      have := (hs b).mpr hb
      rw [List.isEmpty_iff.mp hc] at this
      cases this
    rw [Expr.evalW_of_noCalls this]
    exact Expr.absD_mem h _
  · refine AVal.mem_meetInt (Expr.treeAbs_mem e hw h) ?_
    have hop : ∀ b ∈ e.calls recip, b.opaqueCall recip = true := fun b hb =>
      Expr.opaqueCall_of_mem ((hs b).mp hb)
    rw [← Expr.eval_cut hop fun b hb => (hs b).mpr hb, hl]
    refine Expr.absD_mem (EnvMem.append h (fun j => ?_) hl) _
    simp only [List.getD_eq_getElem?_getD, List.getElem?_map]
    cases hj : (e.calls recip)[j]? with
    | none => simp [AVal.mem_top]
    | some b =>
      have ho := hop b (List.mem_of_getElem? hj)
      have := Expr.treeAbs_mem b
        (hw.of_mem ((hs b).mp (List.mem_of_getElem? hj))) h
      have hv : b.evalW recip w x = w b := by cases b <;> simp_all [Expr.evalW, Expr.opaqueCall]
      simpa [hv] using this

end Substrait
