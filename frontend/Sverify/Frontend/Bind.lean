import Sverify.Frontend.Parse
import Sverify.Analysis.Partition
import Sverify.Core.AllowedP
import Sverify.Core.Profile

/-!
# Binding shared arguments to columns (#821)

The SQL writers guard a function by testing its argument and computing it in
the same `CASE`: a date shim reads its argument four times or more, an
overflow guard three times. SQL has no `LET`, so a call nested in such a
function is written out at each reading, and nested shims multiply: a date
truncated, moved by a month and by a day was 51 kB of Spark SQL.

`Rel.bindArgs` binds such arguments to columns before the plan is written. A
projection computes an argument that its function would copy (`f (g x)`,
where `f` copies `g x` and `g x` is large enough, `Expr.worthBinding`) as a
column of a projection below it, and reads that column instead; an emit
keeps the columns as they were. It repeats this, innermost arguments first,
so each written function reads columns or small expressions. Equal arguments
share one column. An aggregate's measure arguments move into a projection
below it first (`Rel.pullArgs`), which is then bound the same way. A filtered
measure's argument moves under its filter `c`, as `CASE WHEN c THEN a END`
(`Expr.mask`), and so does each part of it that is bound: the projection would
otherwise evaluate it on the rows the filter rejects (ruling 531).
A term computed in several places, `CASE` branches among them, is bound
too when one of the places evaluates it on every row (`Expr.repeated`).

The pass only moves expressions that every evaluation of the projection
evaluates anyway (`Expr.eager`): arguments of calls, never a `CASE`'s
branches or a lambda's body, but for a masked argument's parts, which stay under
the same mask. It checks each step when it runs: substituting
the bound arguments back gives the original expressions, up to a mask within the
same mask (`Rel.bindStep`), or the projection stays as it was. The theorems state that the plan computes
the same rows with any functions (`Rel.evalI_bindArgs`, so on every engine,
and `Rel.eval_bindArgs` for the reference), and raises exactly where the
original raises, under any profile (`Rel.raises_bindArgs`).
-/

namespace Substrait

/-! ## Expressions -/

-- `Expr.eager`, the subexpressions evaluating an expression always
-- evaluates, is `core/Sverify/Core/Issue.lean`'s.

/-- An expression raises where one it always evaluates raises. -/
theorem Expr.raises_of_eager {p : Profile} {row : Row} :
    ∀ {e s : Expr}, s ∈ e.eager → s.RaisesOn p row → e.RaisesOn p row
  | .lit _, _, h, _ | .field _, _, h, _ => by simp [eager] at h
  | .un f a, s, h, hs => by
    have ha : a.RaisesOn p row := by
      simp only [eager, List.mem_cons] at h
      rcases h with rfl | h
      · exact hs
      · exact raises_of_eager h hs
    simp only [RaisesOn, evalP]; exact Outcome.bind_error ha
  | .bin f a b, s, h, hs => by
    simp only [eager, List.mem_cons, List.mem_append] at h
    have hab : a.RaisesOn p row ∨ b.RaisesOn p row := by
      rcases h with rfl | rfl | h | h
      · exact .inl hs
      · exact .inr hs
      · exact .inl (raises_of_eager h hs)
      · exact .inr (raises_of_eager h hs)
    simp only [RaisesOn, evalP]
    rcases hab with ha | hb
    · exact Outcome.bind_error ha
    · cases a.evalP p row with
      | error k => rfl
      | ok x => rw [Outcome.ok_bind]; exact Outcome.bind_error hb
  | .ifThen c t e, s, h, hs => by
    have hc : c.RaisesOn p row := by
      simp only [eager, List.mem_cons] at h
      rcases h with rfl | h
      · exact hs
      · exact raises_of_eager h hs
    simp only [RaisesOn, evalP]; exact Outcome.bind_error hc
  | .hof f l b, s, h, hs => by
    have hl : l.RaisesOn p row := by
      simp only [eager, List.mem_cons] at h
      rcases h with rfl | h
      · exact hs
      · exact raises_of_eager h hs
    simp only [RaisesOn, evalP]; exact Outcome.bind_error hl

variable [Boxes.Ambient]
theorem Expr.evalI_subst {I : Impl} (σ : List Expr) (row : Row) :
    ∀ e : Expr, (e.subst σ).eval row I = e.eval (σ.map (·.eval row I)) I
  | .lit _ => rfl
  | .field i => by
    simp only [subst, eval, List.getD_eq_getElem?_getD, List.getElem?_map]
    cases σ[i]? <;> rfl
  | .un f a => by simp [subst, eval, Expr.evalI_subst σ row a]
  | .bin f a b => by simp [subst, eval, Expr.evalI_subst σ row a, Expr.evalI_subst σ row b]
  | .ifThen c t e => by
    simp [subst, eval, Expr.evalI_subst σ row c, Expr.evalI_subst σ row t,
      Expr.evalI_subst σ row e]
  | .hof f l b => by
    simp only [subst, eval, Expr.evalI_subst σ row l]
    congr 1; funext x
    rw [Expr.evalI_subst _ (x :: row) b]
    simp [eval, List.map_map, Function.comp_def, Expr.eval_shift_cons]

/-! ### An expression under a filter

A filtered measure evaluates its argument on the rows its filter keeps (`Measure.Evaluates`).
Below the aggregate that is `CASE WHEN c THEN e END`, and so for each part of `e`: on a row `c`
rejects the parts are NULL and raise nothing, and on a row it keeps they are what they were. -/

/-- `e` where `c` is true, NULL elsewhere: `CASE WHEN c THEN e END`. -/
def Expr.mask (c e : Expr) : Expr := .ifThen c e (.lit .null)

/-- `e` with the masks by `c` in it taken off: what it is where `c` is true. -/
def Expr.dropMask : Expr → Expr → Expr
  | .lit v, _ => .lit v
  | .field i, _ => .field i
  | .un f a, c => .un f (a.dropMask c)
  | .bin f a b, c => .bin f (a.dropMask c) (b.dropMask c)
  | .ifThen c' t e, c =>
    if c' = c ∧ e = .lit .null then t.dropMask c
    else .ifThen (c'.dropMask c) (t.dropMask c) (e.dropMask c)
  | .hof f l b, c => .hof f (l.dropMask c) b

/-- A masked expression without the same mask inside; another as it is. -/
def Expr.flattenMask : Expr → Expr
  | .ifThen c e (.lit .null) => .mask c (e.dropMask c)
  | e => e

/-- Is `s` a part of the masked `e`, under `e`'s mask, that `e` always evaluates where the mask
holds? -/
def Expr.hasPart : Expr → Expr → Bool
  | .ifThen c e (.lit .null), .ifThen c' s (.lit .null) => decide (c = c' ∧ s ∈ e.eager)
  | _, _ => false

theorem Expr.dropMask_evalI {I : Impl} {c : Expr} {row : Row}
    (hc : (c.eval row I).isTrue = true) :
    ∀ e : Expr, (e.dropMask c).eval row I = e.eval row I
  | .lit _ | .field _ => rfl
  | .un _ a => by simp only [dropMask, eval, dropMask_evalI hc a]
  | .bin _ a b => by simp only [dropMask, eval, dropMask_evalI hc a, dropMask_evalI hc b]
  | .ifThen c' t e => by
    by_cases h : c' = c ∧ e = .lit .null
    · rw [dropMask, ite_eq_left h, h.1, h.2]
      simp only [eval, hc, ↓reduceIte, dropMask_evalI hc t]
    · rw [dropMask, ite_eq_right h]
      simp only [eval, dropMask_evalI hc c', dropMask_evalI hc t, dropMask_evalI hc e]
  | .hof _ l _ => by simp only [dropMask, eval, dropMask_evalI hc l]

omit [Boxes.Ambient] in
theorem Expr.dropMask_evalP {p : Profile} {c : Expr} {row : Row} {v : Value}
    (hc : c.evalP p row = .ok v) (hv : v.isTrue = true) :
    ∀ e : Expr, (e.dropMask c).evalP p row = e.evalP p row
  | .lit _ | .field _ => rfl
  | .un _ a => by simp only [dropMask, evalP, dropMask_evalP hc hv a]
  | .bin _ a b => by simp only [dropMask, evalP, dropMask_evalP hc hv a, dropMask_evalP hc hv b]
  | .ifThen c' t e => by
    by_cases h : c' = c ∧ e = .lit .null
    · rw [dropMask, ite_eq_left h, h.1, h.2]
      simp only [evalP, hc, Outcome.ok_bind, hv, ↓reduceIte, dropMask_evalP hc hv t]
    · rw [dropMask, ite_eq_right h]
      simp only [evalP, dropMask_evalP hc hv c', dropMask_evalP hc hv t, dropMask_evalP hc hv e]
  | .hof _ l _ => by simp only [dropMask, evalP, dropMask_evalP hc hv l]

/-- A mask within the same mask changes no value. -/
theorem Expr.flattenMask_evalI {I : Impl} {row : Row} (e : Expr) :
    e.flattenMask.eval row I = e.eval row I := by
  unfold flattenMask
  split
  · rename_i c x
    by_cases h : (c.eval row I).isTrue = true
    · simp only [mask, eval, h, ↓reduceIte, dropMask_evalI h]
    · simp only [mask, eval, h, Bool.false_eq_true, ↓reduceIte]
  · rfl

omit [Boxes.Ambient] in
/-- A mask within the same mask changes no outcome. -/
theorem Expr.flattenMask_evalP {p : Profile} {row : Row} (e : Expr) :
    e.flattenMask.evalP p row = e.evalP p row := by
  unfold flattenMask
  split
  · rename_i c x
    cases hc : c.evalP p row with
    | error k => simp only [mask, evalP, hc]; rfl
    | ok v =>
      by_cases h : v.isTrue = true
      · simp only [mask, evalP, hc, Outcome.ok_bind, h, ↓reduceIte, dropMask_evalP hc h]
      · simp only [mask, evalP, hc, Outcome.ok_bind, h, Bool.false_eq_true, ↓reduceIte]
  · rfl

/-- A masked expression raises where the mask does, or where it holds and the expression does. -/
theorem Expr.raisesOn_mask {p : Profile} {row : Row} {c e : Expr} :
    (Expr.mask c e).RaisesOn p row ↔
      c.RaisesOn p row ∨ (c.eval row p.impl).isTrue = true ∧ e.RaisesOn p row := by
  cases hc : c.evalP p row with
  | error k =>
    have h : c.RaisesOn p row := by simp [RaisesOn, hc, Outcome.err?]
    exact ⟨fun _ => .inl h, fun _ => by
      simp only [RaisesOn, mask, evalP]; exact Outcome.bind_error h⟩
  | ok v =>
    have h : ¬c.RaisesOn p row := by simp [RaisesOn, hc, Outcome.err?]
    rw [Expr.evalI_of_evalP hc]
    simp only [h, false_or]
    by_cases hv : v.isTrue = true
    · simp only [RaisesOn, mask, evalP, hc, Outcome.ok_bind, hv, ↓reduceIte, true_and]
    · simp [RaisesOn, mask, evalP, hc, Outcome.ok_bind, hv, Outcome.err?]

theorem Expr.raises_of_hasPart {p : Profile} {row : Row} {e s : Expr} (h : e.hasPart s = true)
    (hs : s.RaisesOn p row) : e.RaisesOn p row := by
  unfold hasPart at h
  split at h
  · obtain ⟨rfl, hse⟩ := of_decide_eq_true h
    exact raisesOn_mask.mpr ((raisesOn_mask.mp hs).imp_right fun ⟨hc, hr⟩ =>
      ⟨hc, raises_of_eager hse hr⟩)
  · cases h

/-- A call of a function. -/
def Expr.isCall : Expr → Bool
  | .un _ _ | .bin _ _ _ => true
  | _ => false

/-! ### Which arguments to bind

The pass is sound for any choice (`Rel.bindStep` checks it); the choice
only decides the written SQL's size. A column costs a level of subquery,
which passes every column through, so the pass binds an argument where the
writers would copy more than that: where its function copies it (`copies`)
times its estimated size (`Expr.cost`) reaches `bindCost`. The copies are
measured on the writers (`sverify_dev.plan_size`, #821): a double's
operation guards for overflow and NaN, a date's for its range, an integer's
for overflow. -/

/-- About how often the SQL writers write a function's argument. -/
def UnFn.copies : UnFn → Nat
  | .ffloor | .fceil | .fround | .froundEven | .froundTo _ | .ftoi | .narrow _ | .fmath _ | .fneg => 5
  | .dateTrunc _ | .dayTrunc _ | .addMonths _ _ | .bucket _ _ | .dayPart _ | .strftime _ => 6
  | .neg | .upper | .lower | .reverse | .ascii | .timeOfDay | .datePart _ => 3
  | _ => 1

def BinFn.copies : BinFn → Nat
  | .fadd | .fsub | .fmul | .fdiv | .fmod | .fpow | .fatan2 | .flogb => 8
  | .dateAdd | .ipow | .strRepeat | .levenshtein | .ilike => 5
  | .add | .sub | .mul | .idiv | .imod | .bit _ | .substr _ _ => 3
  | _ => 1

/-- An estimate of the size of `e`'s SQL. -/
def Expr.cost : Expr → Nat
  | .lit _ | .field _ => 1
  | .un f a => f.copies * a.cost + 1
  | .bin f a b => f.copies * (a.cost + b.cost) + 1
  | .ifThen c t e => c.cost + t.cost + e.cost + 1
  | .hof _ l b => l.cost + b.cost + 1

/-- The size a copy must reach for a column to pay off. -/
def bindCost : Nat := 40

/-- An argument of a function copying it `k` times worth a column of its own:
a call reading a column, large enough. A `CASE` stays where it is, with what
it reads; constants (`Expr.readsField`) too, as the writers fold them. -/
def Expr.worthBinding (k : Nat) (e : Expr) : Bool :=
  e.isCall && e.readsField && bindCost ≤ k * e.cost

/-- Functions whose argument `Write.writeExpr` writes as one Substrait call
with them: an overflow check around the arithmetic it checks, a decimal's
type around its arithmetic, a time of day around the addition it wraps.
Their argument stays in place; its own arguments may be bound. -/
def UnFn.pinsArg : UnFn → Bool
  | .wrap _ | .fit _ _ | .decimal _ _ | .dkind _ _ | .narrow _ | .timeOfDay => true
  | _ => false

/-- Decimal arithmetic, which the writer reads together with its context. -/
def Expr.pinnedArg : Expr → Bool
  | .bin .dadd _ _ | .bin .dsub _ _ | .bin .dmul _ _ | .bin .ddiv _ _ | .bin .dmod _ _ => true
  | _ => false

mutual
/-- The arguments to bind in `e`: the innermost arguments of calls that are
worth binding (`Expr.worthBinding`). Arguments inside them come first, so
an argument is bound before the calls that read it. -/
def Expr.toBind : Expr → List Expr
  | .un f a => if f.pinsArg then a.toBind else Expr.argToBind f.copies a
  | .bin f a b => Expr.argToBind f.copies a ++ Expr.argToBind f.copies b
  | _ => []

def Expr.argToBind (k : Nat) (a : Expr) : List Expr :=
  match a.toBind with
  | [] => if a.worthBinding k && !a.pinnedArg then [a] else []
  | inner => inner
end

/-- `e` with the arguments `ss` replaced by the columns `base`, `base + 1`, …,
where `free` (the argument of a function that does not pin it). -/
def Expr.bindTo (ss : List Expr) (base : Nat) (free : Bool := true) : Expr → Expr
  | e@(.un f a) =>
    match if free then ss.idxOf? e else none with
    | some j => .field (base + j)
    | none => .un f (a.bindTo ss base !f.pinsArg)
  | e@(.bin f a b) =>
    match if free && !e.pinnedArg then ss.idxOf? e else none with
    | some j => .field (base + j)
    | none => .bin f (a.bindTo ss base) (b.bindTo ss base)
  | e@(.ifThen c t x) =>
    match if free then ss.idxOf? e else none with
    | some j => .field (base + j)
    | none => .ifThen (c.bindTo ss base) (t.bindTo ss base) (x.bindTo ss base)
  | e@(.hof f l b) =>
    match if free then ss.idxOf? e else none with
    | some j => .field (base + j)
    | none => .hof f (l.bindTo ss base) b
  | e => e

/-! ### Repeated subexpressions (#821, step 2)

A term an expression computes in several places, `CASE` branches among
them, is computed once as a column. Evaluating it on every row is safe where
the expressions evaluate it on every row anyway: in an eager position of one
of them (`Expr.eager`; `Rel.bindStep` checks it). A `CASE` chain over the
same value (`CASE WHEN x = 0 THEN … WHEN x = 1 THEN …`) has it in its first
condition. Terms only under a `CASE`'s branches stay: hoisting them could
raise where the `CASE` guards them (`x / y` under `y <> 0`). -/

/-- The terms `e` is built from, outside lambdas' bodies, `e` among them. -/
def Expr.terms : Expr → List Expr
  | .lit _ | .field _ => []
  | e@(.un _ a) => e :: a.terms
  | e@(.bin _ a b) => e :: (a.terms ++ b.terms)
  | e@(.ifThen c t x) => e :: (c.terms ++ t.terms ++ x.terms)
  | e@(.hof _ l _) => e :: l.terms

/-- Is `e` a boolean, as far as its functions tell (`UnFn.out`)? -/
def Expr.isBool : Expr → Bool
  | .lit (.bool _) | .hof .anyMatch _ _ | .hof .allMatch _ _ => true
  | .un f _ => f.out == .bool
  | .bin f _ _ => f.out == .bool
  | .ifThen _ t e => t.isBool || e.isBool
  | _ => false

/-- Is `e` a call or a `CASE` whose value can go under a filter's mask? The parser reads a
boolean `CASE` as evaluating its branches on every row (`Parse.eagerly`), so a masked boolean
wouldn't parse back as it was written. `ok` rules out more: a value whose kind the parser
doesn't let stand beside a NULL (`Parse.Plan.boundRoot`, #5493). -/
def Expr.canMask (ok : Expr → Bool) (e : Expr) : Bool :=
  !e.terms.isEmpty && !e.isBool && ok e

/-- The repeated terms of `es` worth a column: read a column, occur at least
twice, at least once eagerly, and copy enough (`Expr.cost`); the innermost
of them that are `ok`, so a step binds before what reads them. -/
def Expr.repeated (es : List Expr) (ok : Expr → Bool := fun _ => true) : List Expr :=
  let all := es.flatMap Expr.terms
  let eager := es.flatMap Expr.eager
  let cands := all.eraseDups.filter fun s =>
    ok s && s.readsField && !s.pinnedArg && bindCost ≤ all.count s * s.cost && 2 ≤ all.count s &&
      eager.contains s
  cands.filter fun s => !cands.any fun t => t != s && s.terms.contains t

/-! ## One step on a projection -/

/-- The columns of a row of length `n`, then `ss`. -/
def bindSubst (n : Nat) (ss : List Expr) : List Expr :=
  (List.range n).map .field ++ ss

/-- The filters of `es`, the arguments of measures where there is a `mask`: the conditions of masks
(`Expr.mask`) that are expressions of `es` too, as `Measure.pulled` puts them there. A `CASE`
that is part of an argument isn't a mask, and a projection (`mask = none`) has no filters. -/
def Rel.filtersIn (mask : Option (Expr → Bool)) (es : List Expr) : List Expr :=
  (es.filterMap fun
    | .ifThen c _ (.lit .null) => if mask.isSome && es.contains c then some c else none
    | _ => none).eraseDups

/-- `e`, or the filter alone where `e` is masked by one of `cs`: what it shares with the other
expressions, so that no part is shared across masks (ruling 531, C2). -/
def Expr.maskOnly (cs : List Expr) : Expr → Expr
  | e@(.ifThen c _ (.lit .null)) => if cs.contains c then c else e
  | e => e

/-- What `s` masks by `c`, if it does. -/
def Expr.under? (c : Expr) : Expr → Option Expr
  | .ifThen c' s (.lit .null) => if c' = c then some s else none
  | _ => none

/-- `Expr.bindTo`, but an expression masked by one of `cs` reads the columns of the parts under
its own mask. -/
def Expr.bindIn (cs ss : List Expr) (base : Nat) (e : Expr) : Expr :=
  match e with
  | .ifThen c x (.lit .null) =>
    if cs.contains c then
      .mask (c.bindTo ss base) (x.bindTo (ss.map fun s => (Expr.under? c s).getD (.lit .null)) base)
    else e.bindTo ss base
  | _ => e.bindTo ss base

/-- The arguments to bind in `es` and the repeated terms, those that are `ok`, without a term that
holds another or is held by one: one step would write what they share twice. -/
def Rel.apartTerms (es : List Expr) (ok : Expr → Bool := fun _ => true) : List Expr :=
  let args := (es.flatMap Expr.toBind).filter ok
  args ++ (Expr.repeated es ok).filter fun t =>
    !args.any fun s => s.terms.contains t || t.terms.contains s

/-- What one step binds in `es`: the arguments their functions copy and the repeated terms.
With `mask`, for the arguments of measures (`Rel.pullArgs`), also those under each filter's
mask, once the filters bind nothing more: a long filter becomes a column before the parts are
written with it. -/
def Rel.bindTerms (mask : Option (Expr → Bool)) (es : List Expr) : List Expr :=
  let cs := Rel.filtersIn mask es
  if cs.isEmpty then (es.flatMap Expr.toBind ++ Expr.repeated es).eraseDups else
  let shared := Rel.apartTerms (es.map (Expr.maskOnly cs))
  let more := cs.any fun c => shared.any (c.terms.contains ·)
  let parts := if more then [] else
    cs.flatMap fun c => (Rel.apartTerms (es.filterMap (Expr.under? c))
      (Expr.canMask (mask.getD fun _ => true))).map (.mask c)
  (shared ++ parts).eraseDups

/-- One step of the pass on a projection of `es` over rows of `n` columns:
the arguments to bind, `ss`, and the expressions reading them as columns
`n`, `n + 1`, …, if the step checks out: substituting `ss` back gives `es` up to a mask
within the same mask, and every expression of `ss` is one some expression of `es` always
evaluates, or a part of one under its mask. -/
def Rel.bindStep (mask : Option (Expr → Bool)) (n : Nat) (es : List Expr) : Option
    (List Expr × List Expr) :=
  let ss := Rel.bindTerms mask es
  if ss.isEmpty then none else
  let es' := es.map (·.bindIn (Rel.filtersIn mask es) ss n)
  if es'.map (fun e => (e.subst (bindSubst n ss)).flattenMask) == es.map Expr.flattenMask &&
      ss.all (fun s => es.any fun e => s ∈ e.eager || e.hasPart s) then
    some (ss, es')
  else none

omit [Boxes.Ambient] in
theorem Rel.bindStep_spec {mask : Option (Expr → Bool)} {n : Nat} {es ss es' : List Expr}
    (h : Rel.bindStep mask n es = some (ss, es')) :
    es'.map (fun e => (e.subst (bindSubst n ss)).flattenMask) = es.map Expr.flattenMask ∧
      ∀ s ∈ ss, ∃ e ∈ es, s ∈ e.eager ∨ e.hasPart s = true := by
  unfold Rel.bindStep at h
  simp only at h
  split at h
  · cases h
  · split at h
    · rename_i hc
      simp only [Option.some.injEq, Prod.mk.injEq] at h
      obtain ⟨rfl, rfl⟩ := h
      simp only [Bool.and_eq_true, beq_iff_eq, List.all_eq_true, List.any_eq_true,
        Bool.or_eq_true, decide_eq_true_eq] at hc
      exact hc
    · cases h

/-- The emit after a step: the input's `n` columns, then the projection's. -/
def bindEmit (n k m : Nat) : List Nat := List.range n ++ (List.range m).map (n + k + ·)

/-! ### Emits over emits

The writer writes an emit over an emit as one (`Write.writeRel`), so the pass
fuses them, and the written plan parses back as the plan it bound. -/

/-- `emit (emit r m₁) m₂` as one emit, where `m₂` reads only columns `m₁` has. -/
def Rel.fuseEmit (r : Rel) (m : List Nat) : Rel :=
  match r with
  | .emit r' m₁ => if m.all (· < m₁.length) then .emit r' (m.map (m₁.getD · 0)) else .emit r m
  | _ => .emit r m

omit [Boxes.Ambient] in
theorem fuseEmit_row {m₁ m : List Nat} (h : m.all (· < m₁.length) = true) (row : Row) :
    m.map ((m₁.map (row.getD · .null)).getD · .null) = (m.map (m₁.getD · 0)).map (row.getD · .null) := by
  rw [List.map_map]
  refine List.map_congr_left fun i hi => ?_
  have hi' : i < m₁.length := by simpa using List.all_eq_true.mp h i hi
  simp [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem hi']

theorem Rel.evalI_fuseEmit {I : Impl} {cat : Catalog} (r : Rel) (m : List Nat) :
    (Rel.fuseEmit r m).eval cat I = (Rel.emit r m).eval cat I := by
  unfold fuseEmit
  split
  · rename_i r' m₁
    split
    · rename_i h
      simp only [eval, List.map_map]
      exact List.map_congr_left fun row _ => by simpa [List.map_map] using (fuseEmit_row h row).symm
    · rfl
  · rfl

theorem Rel.raises_fuseEmit {p : Profile} {cat : Catalog} (r : Rel) (m : List Nat) :
    (Rel.fuseEmit r m).Raises p cat ↔ (Rel.emit r m).Raises p cat := by
  unfold fuseEmit
  split
  · split <;> simp [Raises]
  · exact Iff.rfl

omit [Boxes.Ambient] in
theorem Rel.arity_fuseEmit {cat : Catalog} (r : Rel) (m : List Nat) :
    (Rel.fuseEmit r m).arity cat = m.length := by
  unfold fuseEmit
  split
  · split <;> simp [arity]
  · rfl

/-- A projection of `es` over `r`, whose rows have `n` columns, with its
arguments bound, step by step (`fuel` of them at most). -/
def Rel.bindProject (mask : Option (Expr → Bool)) (n : Nat) : Nat → Rel → List Expr → Rel
  | 0, r, es => .project r es
  | fuel + 1, r, es =>
    match Rel.bindStep mask n es with
    | none => .project r es
    | some (ss, es') =>
      Rel.fuseEmit (Rel.bindProject mask (n + ss.length) fuel (.project r ss) es')
        (bindEmit n ss.length es.length)

/-! ### The rows of one step -/

omit [Boxes.Ambient] in
theorem range_map_getD {row : Row} {n : Nat} (h : row.length = n) :
    (List.range n).map (row.getD · .null) = row := by
  subst h
  apply List.ext_getElem (by simp)
  intro i h1 h2
  simp [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem h2]

theorem bindSubst_evalI {I : Impl} {row : Row} {n : Nat} (h : row.length = n) (ss : List Expr) :
    (bindSubst n ss).map (·.eval row I) = row ++ ss.map (·.eval row I) := by
  simp only [bindSubst, List.map_append, List.map_map]
  congr 1
  exact range_map_getD h

omit [Boxes.Ambient] in
/-- Reading the emit's columns from the row the step computes. -/
theorem bindEmit_getD {row xs ys : Row} {n : Nat} (h : row.length = n) :
    (bindEmit n xs.length ys.length).map ((row ++ xs ++ ys).getD · .null) = row ++ ys := by
  simp only [bindEmit, List.map_append, List.map_map]
  congr 1
  · apply List.ext_getElem (by simp [h])
    intro i h1 h2
    have hi : i < row.length := h2
    simp [List.getD_eq_getElem?_getD, List.append_assoc, List.getElem?_append_left hi,
      List.getElem?_eq_getElem hi]
  · apply List.ext_getElem (by simp)
    intro i h1 h2
    simp only [List.getElem_map, List.getElem_range, Function.comp_apply,
      List.getD_eq_getElem?_getD, List.append_assoc]
    rw [List.getElem?_append_right (by omega), List.getElem?_append_right (by omega)]
    simp only [h]
    rw [show n + xs.length + i - n - xs.length = i by omega]
    simp [List.getElem?_eq_getElem h2]

/-- One step's projection, for rows of `n` columns: the bound arguments,
then the expressions reading them, give the original values. -/
theorem bindStep_row {I : Impl} {n : Nat} {es ss es' : List Expr}
    (h : es'.map (fun e => (e.subst (bindSubst n ss)).flattenMask) = es.map Expr.flattenMask) {row : Row} (hl : row.length = n) :
    (bindEmit n ss.length es.length).map
      ((row ++ ss.map (·.eval row I) ++ es'.map (·.eval (row ++ ss.map (·.eval row I)) I)).getD · .null) =
      row ++ es.map (·.eval row I) := by
  have hes : es'.map (·.eval (row ++ ss.map (·.eval row I)) I) = es.map (·.eval row I) := by
    have h' := congrArg (List.map (·.eval row I)) h
    simp only [List.map_map, Function.comp_def, Expr.flattenMask_evalI, Expr.evalI_subst,
      bindSubst_evalI hl] at h'
    exact h'
  rw [hes]
  have := bindEmit_getD (xs := ss.map (·.eval row I)) (ys := es.map (·.eval row I)) hl
  simpa using this

/-- One step raises on a row exactly where the projection does. -/
theorem bindStep_raises {p : Profile} {n : Nat} {es ss es' : List Expr}
    (h : es'.map (fun e => (e.subst (bindSubst n ss)).flattenMask) = es.map Expr.flattenMask)
    (he : ∀ s ∈ ss, ∃ e ∈ es, s ∈ e.eager ∨ e.hasPart s = true)
    {row : Row} (hl : row.length = n) :
    ((∃ s ∈ ss, s.RaisesOn p row) ∨
      ∃ e ∈ es', e.RaisesOn p (row ++ ss.map (·.eval row p.impl))) ↔
      ∃ e ∈ es, e.RaisesOn p row := by
  by_cases hs : ∃ s ∈ ss, s.RaisesOn p row
  · obtain ⟨s, hs, hr⟩ := hs
    obtain ⟨e, hee, hse⟩ := he s hs
    exact ⟨fun _ => ⟨e, hee, hse.elim (Expr.raises_of_eager · hr) (Expr.raises_of_hasPart · hr)⟩,
      fun _ => .inl ⟨s, hs, hr⟩⟩
  · -- No bound argument raises: each evaluates to its column's value.
    have hσ : ∀ i, ((bindSubst n ss).getD i (.lit .null)).evalP p row =
        .ok ((row ++ ss.map (·.eval row p.impl)).getD i .null) := by
      intro i
      simp only [bindSubst, List.getD_eq_getElem?_getD]
      by_cases hi : i < n
      · rw [List.getElem?_append_left (by simpa using hi), List.getElem?_append_left (by omega)]
        simp [List.getElem?_range hi, Expr.evalP]
      · rw [List.getElem?_append_right (by simp; omega), List.getElem?_append_right (by omega)]
        simp only [List.length_map, List.length_range, List.getElem?_map, hl]
        cases hj : ss[i - n]? with
        | none => rfl
        | some s =>
          have hm : s ∈ ss := List.mem_of_getElem? hj
          have hnr : ¬s.RaisesOn p row := fun hr => hs ⟨s, hm, hr⟩
          obtain ⟨v, hv⟩ := Expr.ok_of_not_raises hnr
          simp only [Option.map_some, Option.getD_some, hv, Expr.evalI_of_evalP hv]
    have hraise : ∀ e' : Expr, (e'.subst (bindSubst n ss)).flattenMask.RaisesOn p row ↔
        e'.RaisesOn p (row ++ ss.map (·.eval row p.impl)) := fun e' => by
      simp only [Expr.RaisesOn, Expr.flattenMask_evalP, Expr.evalP_subst hσ e']
    have hflat : ∀ e : Expr, e.flattenMask.RaisesOn p row ↔ e.RaisesOn p row := fun e => by
      simp only [Expr.RaisesOn, Expr.flattenMask_evalP]
    constructor
    · rintro (h' | ⟨e', he', hr⟩)
      · exact absurd h' hs
      · have hm : (e'.subst (bindSubst n ss)).flattenMask ∈ es.map Expr.flattenMask :=
          h ▸ List.mem_map_of_mem he'
        obtain ⟨e, hee, heq⟩ := List.mem_map.mp hm
        exact ⟨e, hee, (hflat e).mp (heq ▸ (hraise e').mpr hr)⟩
    · rintro ⟨e, hee, hr⟩
      have hm : e.flattenMask ∈ es'.map fun e => (e.subst (bindSubst n ss)).flattenMask :=
        h ▸ List.mem_map_of_mem hee
      obtain ⟨e', he', heq⟩ := List.mem_map.mp hm
      exact .inr ⟨e', he', (hraise e').mp (heq ▸ (hflat e).mpr hr)⟩

/-! ### Rows have the plan's arity, with any functions -/

theorem aggregateEvalI_length {I : Impl} {gs : List Expr} {ms : List Measure} {rows : Relation}
    {row : Row} (h : row ∈ aggregateEval gs ms rows I) : row.length = gs.length + ms.length := by
  unfold aggregateEval at h
  split at h
  · rename_i hg
    simp only [List.mem_singleton] at h; subst h
    simp [List.isEmpty_iff.mp hg]
  · simp only [List.mem_map] at h
    obtain ⟨k, hk, rfl⟩ := h
    obtain ⟨x, _, rfl⟩ := List.mem_map.mp (canonReps_sub hk)
    simp [groupKey]

/-- **`Rel.eval cat I` has the plan's arity**, as `Rel.eval_arity`, with any functions. -/
theorem Rel.evalI_arity {I : Impl} {cat : Catalog} (hcat : cat.WF) :
    ∀ {r : Rel}, r.WF cat → ∀ row ∈ r.eval cat I, row.length = r.arity cat
  | .read t, _, row, h => hcat t row h
  | .values _ _, hwf, row, h => hwf row h
  | .filter r _, hwf, row, h => by
      simp only [eval, List.mem_filter] at h
      exact evalI_arity hcat hwf.1 row h.1
  | .project r es, hwf, row, h => by
      simp only [eval, List.mem_map] at h
      obtain ⟨x, hx, rfl⟩ := h
      simp [arity, evalI_arity hcat hwf.1 x hx]
  | .emit _ _, _, row, h => by
      simp only [eval, List.mem_map] at h
      obtain ⟨x, _, rfl⟩ := h
      simp [arity]
  | .cross a b, hwf, row, h => by
      simp only [eval, mem_crossRows] at h
      obtain ⟨x, hx, y, hy, rfl⟩ := h
      simp [arity, evalI_arity hcat hwf.1 x hx, evalI_arity hcat hwf.2 y hy]
  | .join a b .inner _, hwf, row, h => by
      simp only [eval, List.mem_filter, mem_crossRows] at h
      obtain ⟨⟨x, hx, y, hy, rfl⟩, _⟩ := h
      simp [arity, evalI_arity hcat hwf.1 x hx, evalI_arity hcat hwf.2.1 y hy]
  | .join a b .left on, hwf, row, h => by
      simp only [eval, List.mem_flatMap] at h
      obtain ⟨x, hx, h⟩ := h
      have hxl := evalI_arity hcat hwf.1 x hx
      unfold leftJoinRow at h
      simp only [] at h
      split at h
      · simp only [List.mem_singleton] at h
        subst h
        simp [arity, hxl]
      · simp only [List.mem_filter, List.mem_map] at h
        obtain ⟨⟨y, hy, rfl⟩, _⟩ := h
        simp [arity, hxl, evalI_arity hcat hwf.2.1 y hy]
  | .fetch r off cnt, hwf, row, h => by
      simp only [eval] at h
      have := evalI_arity (I := I) hcat (r := r) hwf
      split at h
      · exact this row (List.mem_of_mem_drop h)
      · exact this row (List.mem_of_mem_drop (List.mem_of_mem_take h))
  | .unionAll a b, hwf, row, h => by
      simp only [eval, List.mem_append] at h
      rcases h with h | h
      · exact evalI_arity hcat hwf.1 row h
      · simp only [arity, hwf.2.2]; exact evalI_arity hcat hwf.2.1 row h
  | .window r _ _ _, hwf, row, h => by
      obtain ⟨_, x, _, _, hx, rfl⟩ := mem_windowEval h
      simp [arity, evalI_arity hcat hwf.1 x hx]
  | .semi a _ _ _, hwf, row, h => by
      simp only [eval, List.mem_filter] at h
      exact evalI_arity hcat hwf.1 row h.1
  | .orderBy r _, hwf, row, h => by
      simp only [eval, List.mem_mergeSort] at h
      exact evalI_arity hcat hwf.1 row h
  | .distinct r, hwf, row, h => by
      simp only [eval] at h
      replace h := canonReps_sub h
      exact evalI_arity hcat (r := r) hwf row h
  | .aggregate _ _ _, _, _, h => aggregateEvalI_length h
  | .unnest r _, hwf, row, h => by
      simp only [eval, List.mem_flatMap] at h
      obtain ⟨x, hx, h⟩ := h
      obtain ⟨_, _, _, _, rfl⟩ := mem_unnestRow h
      simp [arity, evalI_arity hcat hwf.1 x hx]

/-! ### A projection, step by step -/

omit [Boxes.Ambient] in
theorem Rel.arity_bindProject {mask : Option (Expr → Bool)} {cat : Catalog} :
    ∀ (fuel : Nat) {n : Nat} {r : Rel} {es : List Expr}, r.arity cat = n →
      (Rel.bindProject mask n fuel r es).arity cat = n + es.length
  | 0, _, _, _, h => by simp [bindProject, arity, h]
  | fuel + 1, n, r, es, h => by
    unfold bindProject
    split
    · simp [arity, h]
    · simp [arity_fuseEmit, bindEmit]

theorem Rel.evalI_bindProject {mask : Option (Expr → Bool)} {I : Impl} {cat : Catalog} :
    ∀ (fuel : Nat) {n : Nat} {r : Rel} {es : List Expr}, (∀ row ∈ r.eval cat I, row.length = n) →
      (Rel.bindProject mask n fuel r es).eval cat I = (Rel.project r es).eval cat I
  | 0, _, _, _, _ => rfl
  | fuel + 1, n, r, es, hl => by
    unfold bindProject
    split
    · rfl
    · rename_i ss es' hs
      have h := (bindStep_spec hs).1
      have hl' : ∀ row ∈ (Rel.project r ss).eval cat I, row.length = n + ss.length := by
        intro row hr
        simp only [eval, List.mem_map] at hr
        obtain ⟨x, hx, rfl⟩ := hr
        simp [hl x hx]
      rw [evalI_fuseEmit]
      simp only [eval]
      rw [evalI_bindProject fuel hl']
      simp only [eval, List.map_map]
      exact List.map_congr_left fun row hr => bindStep_row h (hl row hr)

theorem Rel.raises_bindProject {mask : Option (Expr → Bool)} {p : Profile} {cat : Catalog} :
    ∀ (fuel : Nat) {n : Nat} {r : Rel} {es : List Expr}, (∀ row ∈ r.eval cat p.impl, row.length = n) →
      ((Rel.bindProject mask n fuel r es).Raises p cat ↔ (Rel.project r es).Raises p cat)
  | 0, _, _, _, _ => Iff.rfl
  | fuel + 1, n, r, es, hl => by
    unfold bindProject
    split
    · exact Iff.rfl
    · rename_i ss es' hs
      obtain ⟨h, he⟩ := bindStep_spec hs
      have hl' : ∀ row ∈ (Rel.project r ss).eval cat p.impl, row.length = n + ss.length := by
        intro row hr
        simp only [eval, List.mem_map] at hr
        obtain ⟨x, hx, rfl⟩ := hr
        simp [hl x hx]
      rw [raises_fuseEmit]
      simp only [Raises]
      rw [raises_bindProject fuel hl']
      simp only [Raises, eval]
      constructor
      · rintro ((hr | ⟨row, hrow, s, hs, hsr⟩) | ⟨row', hrow', e', he', her⟩)
        · exact .inl hr
        · exact .inr ⟨row, hrow, (bindStep_raises h he (hl row hrow)).mp (.inl ⟨s, hs, hsr⟩)⟩
        · obtain ⟨row, hrow, rfl⟩ := List.mem_map.mp hrow'
          exact .inr ⟨row, hrow, (bindStep_raises h he (hl row hrow)).mp (.inr ⟨e', he', her⟩)⟩
      · rintro (hr | ⟨row, hrow, hx⟩)
        · exact .inl (.inl hr)
        · rcases (bindStep_raises h he (hl row hrow)).mpr hx with ⟨s, hs, hsr⟩ | ⟨e', he', her⟩
          · exact .inl (.inr ⟨row, hrow, s, hs, hsr⟩)
          · exact .inr ⟨_, List.mem_map_of_mem hrow, e', he', her⟩


/-! ## Aggregates

The argument of a measure without a filter is computed on every input row, as a
projection's expressions are, and so is a filter. `Rel.pullArgs` moves them into a projection
below the aggregate, which `Rel.bindProject` then binds: `SUM(a + b * c)`
over `r` becomes `SUM(#n)` over `r` projected with `a + b * c`. A filtered measure's
argument is computed on the kept rows only (`Measure.Evaluates`), so it moves under its
filter: `SUM(a) FILTER (WHERE c)` becomes `SUM(#n+1) FILTER (WHERE #n)` over `r` projected with
`c` and `CASE WHEN c THEN a END`. A filtered measure of a column, a boolean or a value the
parser doesn't let stand beside a NULL stays as it is (`Expr.canMask`). -/

theorem Expr.evalI_append {I : Impl} {e : Expr} {n : Nat} {row : Row} (extra : Row)
    (he : e.refsLt n) (hlen : row.length = n) :
    e.eval (row ++ extra) I = e.eval row I := by
  induction e generalizing n row with
  | lit => rfl
  | field i =>
    simp only [refsLt] at he
    simp [eval, List.getD, List.getElem?_append_left (hlen ▸ he)]
  | un f a ih => simp [eval, ih he hlen]
  | bin f a b iha ihb => simp [eval, iha he.1 hlen, ihb he.2 hlen]
  | ifThen c t e ihc iht ihe => simp [eval, ihc he.1 hlen, iht he.2.1 hlen, ihe he.2.2 hlen]
  | hof f l b ihl ihb =>
    simp only [eval, ihl he.1 hlen]
    congr 1; funext x
    exact ihb (row := x :: row) he.2 (by simp [hlen])

/-- Two lists related element by element. -/
def AllPulled {α β : Type} (R : α → β → Prop) : List α → List β → Prop
  | [], [] => True
  | a :: as, b :: bs => R a b ∧ AllPulled R as bs
  | _, _ => False

/-- What a projection below the aggregate computes for a measure: its argument, or its filter and
its argument under the filter; nothing where a filtered argument can't be masked or is a column. -/
def Measure.pulled (ok : Expr → Bool) (m : Measure) : List Expr :=
  match m.filter with
  | none => [m.arg]
  | some c => if m.arg.canMask ok then [c, .mask c m.arg] else []

/-- `Measure.pulled` of each measure. -/
def pulledArgs (ok : Expr → Bool) (ms : List Measure) : List Expr := ms.flatMap (Measure.pulled ok)

/-- The measure reading what `Measure.pulled` gives from the columns `base` on. -/
def Measure.readPulled (ok : Expr → Bool) (m : Measure) (base : Nat) : Measure :=
  match m.filter with
  | none => { m with arg := .field base }
  | some _ =>
    if m.arg.canMask ok then { m with filter := some (.field base), arg := .field (base + 1) } else m

/-- The measures reading `pulledArgs` from columns `base`, `base + 1`, … -/
def pullMeasures (ok : Expr → Bool) (base : Nat) : List Measure → List Measure
  | [] => []
  | m :: ms => m.readPulled ok base :: pullMeasures ok (base + (m.pulled ok).length) ms

omit [Boxes.Ambient] in
/-- A pulled measure's expressions are columns; another measure is as it was. -/
theorem Measure.readPulled_field {ok : Expr → Bool} {m : Measure} {base : Nat} :
    m.readPulled ok base = m ∨ (∃ j, (m.readPulled ok base).arg = .field j) ∧
      ∀ c ∈ (m.readPulled ok base).filter, ∃ j, c = .field j := by
  unfold readPulled
  split
  · rename_i h
    exact .inr ⟨⟨_, rfl⟩, fun c hc => by simp [h] at hc⟩
  · split
    · exact .inr ⟨⟨_, rfl⟩, fun c hc => ⟨base, (Option.some.inj hc).symm⟩⟩
    · exact .inl rfl

omit [Boxes.Ambient] in
theorem mem_pullMeasures {ok : Expr → Bool} : ∀ {base : Nat} {ms : List Measure} {m' : Measure},
    m' ∈ pullMeasures ok base ms → ∃ m ∈ ms, ∃ b : Nat, m' = m.readPulled ok b
  | _, [], _, h => by simp [pullMeasures] at h
  | base, m :: ms, m', h => by
    rcases List.mem_cons.mp h with rfl | h
    · exact ⟨m, by simp, base, rfl⟩
    · obtain ⟨m₀, hm₀, h⟩ := mem_pullMeasures h
      exact ⟨m₀, by simp [hm₀], h⟩

omit [Boxes.Ambient] in
theorem mem_pullMeasures_of_stay {ok : Expr → Bool} {m : Measure} (h : ∀ b, m.readPulled ok b = m) :
    ∀ {base : Nat} {ms : List Measure}, m ∈ ms → m ∈ pullMeasures ok base ms
  | _, [], hm => by simp at hm
  | base, m₀ :: ms, hm => by
    rcases List.mem_cons.mp hm with rfl | hm
    · simp [pullMeasures, h]
    · exact List.mem_cons_of_mem _ (mem_pullMeasures_of_stay h hm)

/-- What a measure evaluates reads the columns the measure reads. -/
theorem Measure.Evaluates.refsLt {m : Measure} {row : Row} {I : Impl} {e : Expr} {n : Nat}
    (h : m.Evaluates row I e) (hm : m.refsLt n) : e.refsLt n := by
  rcases h with h | ⟨rfl, _⟩
  · exact hm.2 e h
  · exact hm.1

/-- A measure `m'` that is `m` reading its filter and its argument from columns of the
rows `g` extends: the filter's value on every row, the argument's where the filter keeps the
row, which is where a measure reads it (`Measure.inputs`). -/
def PulledFrom (I : Impl) (g : Row → Row) (rows : Relation) (m' m : Measure) : Prop :=
  m' = { m with arg := m'.arg, filter := m'.filter } ∧ ∀ row ∈ rows,
    m'.filter.map (·.eval (g row) I) = m.filter.map (·.eval row I) ∧
      ((∀ c ∈ m.filter, (c.eval row I).isTrue = true) →
        m'.arg.eval (g row) I = m.arg.eval row I)

theorem pullMeasures_pulled {ok : Expr → Bool} {I : Impl} {n : Nat} {rows : Relation}
    (hl : ∀ row ∈ rows, row.length = n) :
    ∀ (pre : List Expr) (ms : List Measure), (∀ m ∈ ms, m.refsLt n) →
      AllPulled (PulledFrom I (fun row => row ++ (pre ++ pulledArgs ok ms).map (·.eval row I)) rows)
        (pullMeasures ok (n + pre.length) ms) ms
  | _, [], _ => trivial
  | pre, m :: ms, hms => by
    refine ⟨?_, ?_⟩
    · cases hf : m.filter with
      | none =>
        have hr : m.readPulled ok (n + pre.length) = { m with arg := .field (n + pre.length) } := by
          simp only [Measure.readPulled, hf]
        have hp : pulledArgs ok (m :: ms) = m.arg :: pulledArgs ok ms := by
          simp only [pulledArgs, List.flatMap_cons, Measure.pulled, hf, List.cons_append,
            List.nil_append]
        rw [hr, hp]
        refine ⟨rfl, fun row hrow => ⟨by simp only [hf, Option.map_none], fun _ => ?_⟩⟩
        simp [Expr.eval, List.getD, hl row hrow]
      | some c =>
        by_cases hm : m.arg.canMask ok = true
        · have hr : m.readPulled ok (n + pre.length) =
              { m with filter := some (.field (n + pre.length)), arg := .field (n + pre.length + 1) } := by
            simp only [Measure.readPulled, hf, hm, ↓reduceIte]
          have hp : pulledArgs ok (m :: ms) = c :: Expr.mask c m.arg :: pulledArgs ok ms := by
            simp only [pulledArgs, List.flatMap_cons, Measure.pulled, hf, hm, ↓reduceIte,
              List.cons_append, List.nil_append]
          rw [hr, hp]
          refine ⟨rfl, fun row hrow => ⟨?_, fun hk => ?_⟩⟩
          · simp [hf, Expr.eval, List.getD, hl row hrow]
          · have hv : (Expr.mask c m.arg).eval row I = m.arg.eval row I := by
              simp only [Expr.mask, Expr.eval, hk c hf, ↓reduceIte]
            rw [← hv]
            simp [Expr.eval, List.getD, hl row hrow, Nat.add_assoc]
        · -- The measure stays as it is, over rows with more columns.
          have hr : m.readPulled ok (n + pre.length) = m := by
            simp only [Measure.readPulled, hf, hm, Bool.false_eq_true, ↓reduceIte]
          have hlt := hms m (by simp)
          rw [hr]
          refine ⟨rfl, fun row hrow => ⟨?_, fun _ => ?_⟩⟩
          · simp only [hf, Option.map_some, Expr.evalI_append _ (hlt.2 c hf) (hl row hrow)]
          · exact Expr.evalI_append _ hlt.1 (hl row hrow)
    · have := pullMeasures_pulled (ok := ok) (I := I) hl (pre ++ m.pulled ok) ms
        fun m' hm' => hms m' (by simp [hm'])
      simpa [pullMeasures, pulledArgs, Nat.add_assoc] using this

/-- The rows a measure keeps, by its filter's values. -/
theorem Measure.kept_eq_filter (m : Measure) (rows : Relation) (I : Impl) :
    m.kept rows I =
      rows.filter fun row => (m.filter.map (·.eval row I)).all (·.isTrue) := by
  cases h : m.filter with
  | none =>
    simp only [Measure.kept, h, Option.map_none, Option.all_none]
    exact (List.filter_eq_self.mpr fun _ _ => rfl).symm
  | some c => simp [Measure.kept, h]

/-- A pulled measure computes the measure's value on rows `g` extends. -/
theorem PulledFrom.evalI {I : Impl} {g : Row → Row} {rows : Relation} {m' m : Measure}
    (h : PulledFrom I g rows m' m) {n : Nat} (hl : ∀ row ∈ rows, row.length = n)
    (hg : ∀ row ∈ rows, ∃ extra, g row = row ++ extra)
    (hs : ∀ k ∈ m.sort, k.col < n) {sub : Relation} (hsub : ∀ row ∈ sub, row ∈ rows) :
    m'.eval (sub.map g) I = m.eval sub I := by
  obtain ⟨hm', harg⟩ := h
  -- The filter keeps the rows it kept.
  have hkept : ∀ sub' : Relation, (∀ row ∈ sub', row ∈ rows) →
      m'.kept (sub'.map g) I = (m.kept sub' I).map g := by
    intro sub' hs'
    rw [Measure.kept_eq_filter, Measure.kept_eq_filter, List.filter_map]
    congr 1
    exact List.filter_congr fun row hr => by
      simp only [Function.comp_apply, (harg row (hs' row hr)).1]
  have hin : ∀ sub' : Relation, (∀ row ∈ sub', row ∈ rows) →
      m'.inputs (sub'.map g) I = m.inputs sub' I := by
    intro sub' hs'
    have hd : m'.distinct = m.distinct := by rw [hm']
    unfold Measure.inputs
    rw [hkept sub' hs', hd, List.map_map,
      List.map_congr_left (f := (fun row => m'.arg.eval row I) ∘ g)
        (g := fun row => m.arg.eval row I) fun row hr =>
          have hk := Measure.mem_kept.mp hr
          (harg row (hs' row hk.1)).2 hk.2]
  -- Sorting commutes with extending the rows.
  have hsort : (sub.map g).mergeSort (sortLe m'.sort) = (sub.mergeSort (sortLe m.sort)).map g := by
    have : m'.sort = m.sort := by rw [hm']
    rw [this]
    refine (List.map_mergeSort fun a ha b hb => ?_).symm
    obtain ⟨xa, hxa⟩ := hg a (hsub a ha)
    obtain ⟨xb, hxb⟩ := hg b (hsub b hb)
    rw [hxa, hxb, sortLe_append (fun k hk => (hl a (hsub a ha)) ▸ hs k hk)
      (fun k hk => (hl b (hsub b hb)) ▸ hs k hk)]
  have hsorted : ∀ row ∈ sub.mergeSort (sortLe m.sort), row ∈ rows :=
    fun row hr => hsub row (List.mem_mergeSort.mp hr)
  have hfn : m'.fn = m.fn := by rw [hm']
  unfold Measure.eval
  rw [hfn]
  split
  all_goals first
    | (rw [hsort, hin _ hsorted])
    | (rw [hin _ hsub])

omit [Boxes.Ambient] in
theorem AllPulled.map_eq {α β γ : Type} {R : α → β → Prop} {f : α → γ} {g : β → γ}
    (h : ∀ a b, R a b → f a = g b) : ∀ {as : List α} {bs : List β}, AllPulled R as bs →
      as.map f = bs.map g
  | [], [], _ => rfl
  | _ :: _, _ :: _, ⟨hab, hr⟩ => by simp [h _ _ hab, AllPulled.map_eq h hr]
  | [], _ :: _, h' | _ :: _, [], h' => h'.elim

omit [Boxes.Ambient] in
theorem AllPulled.map_eq_mem {α β γ : Type} {R : α → β → Prop} {f : α → γ} {g : β → γ} :
    ∀ {as : List α} {bs : List β}, AllPulled R as bs → (∀ a b, R a b → b ∈ bs → f a = g b) →
      as.map f = bs.map g
  | [], [], _, _ => rfl
  | _ :: _, _ :: _, ⟨hab, hr⟩, h => by
    simp only [List.map_cons, h _ _ hab (by simp),
      AllPulled.map_eq_mem hr fun a b hr' hb => h a b hr' (by simp [hb])]
  | [], _ :: _, h', _ | _ :: _, [], h', _ => h'.elim

/-- An aggregate over rows `g` extends, with pulled measures, is the aggregate. -/
theorem aggregateEvalI_pull {I : Impl} {g : Row → Row} {rows : Relation} {n : Nat}
    {gs : List Expr} {ms ms' : List Measure}
    (hl : ∀ row ∈ rows, row.length = n) (hg : ∀ row ∈ rows, ∃ extra, g row = row ++ extra)
    (hgs : ∀ e ∈ gs, e.refsLt n) (hms : ∀ m ∈ ms, ∀ k ∈ m.sort, k.col < n)
    (hp : AllPulled (PulledFrom I g rows) ms' ms) :
    aggregateEval gs ms' (rows.map g) I = aggregateEval gs ms rows I := by
  have hk : ∀ row ∈ rows, groupKey gs (g row) I = groupKey gs row I := fun row hr => by
    obtain ⟨extra, he⟩ := hg row hr
    simp only [groupKey, he]
    exact List.map_congr_left fun e he' => Expr.evalI_append extra (hgs e he') (hl row hr)
  have hm : ∀ sub : Relation, (∀ row ∈ sub, row ∈ rows) →
      ms'.map (·.eval (sub.map g) I) = ms.map (·.eval sub I) := fun sub hsub =>
    hp.map_eq_mem fun m' m h hm => h.evalI hl hg (hms m hm) hsub
  unfold aggregateEval
  split
  · rw [hm rows fun _ h => h]
  · rw [List.map_map, List.map_congr_left (f := (fun row => groupKey gs row I) ∘ g)
      (g := fun row => groupKey gs row I)
      fun row hr => hk row hr]
    refine List.map_congr_left fun k _ => ?_
    have hf : groupRows gs (rows.map g) k I = (groupRows gs rows k I).map g := by
      rw [groupRows, groupRows, List.filter_map]
      congr 1
      exact List.filter_congr fun row hr => by simp only [Function.comp_apply, hk row hr]
    rw [hf, hm (groupRows gs rows k I) fun _ hr => (List.mem_filter.mp hr).1]

/-- An aggregate whose measures read their arguments and filters from columns of a
projection below it (`pullMeasures`), when binding the arguments binds something and the
measures sort by columns of the input. -/
def Rel.pullArgs (ok : Expr → Bool) (n fuel : Nat) (r : Rel) (gs : List Expr) (ms : List Measure)
    : Rel :=
  if ms.all (·.sort.all (·.col < n)) && (Rel.bindStep none n (ms.map (·.arg))).isSome then
    .aggregate (Rel.bindProject (some ok) n fuel r (pulledArgs ok ms)) gs (pullMeasures ok n ms)
  else .aggregate r gs ms

omit [Boxes.Ambient] in
theorem pullArgs_sorts {n : Nat} {ms : List Measure} (h : ms.all (·.sort.all (·.col < n)) = true) :
    ∀ m ∈ ms, ∀ k ∈ m.sort, k.col < n := fun m hm k hk => by
  have := List.all_eq_true.mp (List.all_eq_true.mp h m hm) k hk
  simpa using this

theorem Rel.evalI_pullArgs {ok : Expr → Bool} {I : Impl} {cat : Catalog} {n fuel : Nat} {r : Rel}
    {gs : List Expr}
    {ms : List Measure} (hl : ∀ row ∈ r.eval cat I, row.length = n)
    (hgs : ∀ e ∈ gs, e.refsLt n) (hms : ∀ m ∈ ms, m.refsLt n) :
    (Rel.pullArgs ok n fuel r gs ms).eval cat I = (Rel.aggregate r gs ms).eval cat I := by
  unfold pullArgs
  split
  · rename_i h
    simp only [Bool.and_eq_true] at h
    simp only [eval]
    rw [evalI_bindProject fuel hl]
    simp only [eval]
    have hp := pullMeasures_pulled (ok := ok) (I := I) hl [] ms hms
    simp only [List.nil_append, List.length_nil, Nat.add_zero] at hp
    exact aggregateEvalI_pull hl (fun row _ => ⟨_, rfl⟩) hgs
      (pullArgs_sorts h.1) hp
  · rfl

theorem Rel.raises_pullArgs {ok : Expr → Bool} {p : Profile} {cat : Catalog} {n fuel : Nat}
    {r : Rel} {gs : List Expr}
    {ms : List Measure} (hl : ∀ row ∈ r.eval cat p.impl, row.length = n)
    (hgs : ∀ e ∈ gs, e.refsLt n) (hms : ∀ m ∈ ms, m.refsLt n) :
    (Rel.pullArgs ok n fuel r gs ms).Raises p cat ↔ (Rel.aggregate r gs ms).Raises p cat := by
  unfold pullArgs
  split
  · simp only [Raises]
    rw [raises_bindProject fuel hl, evalI_bindProject fuel hl]
    simp only [Raises, eval, List.mem_map]
    -- Row by row: what the pulled aggregate raises on an extended row.
    have hstep : ∀ row ∈ r.eval cat p.impl,
        ((∃ a, a ∈ pulledArgs ok ms ∧ a.RaisesOn p row) ∨
          ∃ e, AggEvaluates gs (pullMeasures ok n ms)
              (row ++ (pulledArgs ok ms).map (·.eval row p.impl)) p.impl e ∧
            e.RaisesOn p (row ++ (pulledArgs ok ms).map (·.eval row p.impl))) ↔
        ∃ e, AggEvaluates gs ms row p.impl e ∧ e.RaisesOn p row := by
      intro row hr
      have happ : ∀ e : Expr, e.refsLt n →
          (e.RaisesOn p (row ++ (pulledArgs ok ms).map (·.eval row p.impl)) ↔ e.RaisesOn p row) :=
        fun e he => by simp only [Expr.RaisesOn, Expr.evalP_append _ he (hl row hr)]
      have heval : ∀ m ∈ ms, ∀ e, m.Evaluates (row ++ (pulledArgs ok ms).map (·.eval row p.impl)) p.impl e ↔
          m.Evaluates row p.impl e := fun m hm e =>
        or_congr Iff.rfl (and_congr Iff.rfl (forall_congr' fun c => forall_congr' fun hc => by
          rw [Expr.evalI_append _ ((hms m hm).2 c hc) (hl row hr)]))
      constructor
      · rintro (⟨a, ha, har⟩ | ⟨e, he | ⟨m', hm', he⟩, hr'⟩)
        · obtain ⟨m, hm, ha⟩ := List.mem_flatMap.mp ha
          cases hf : m.filter with
          | none =>
            simp only [Measure.pulled, hf, List.mem_singleton] at ha
            subst ha
            exact ⟨m.arg, .inr ⟨m, hm, .inr ⟨rfl, fun c h => by simp [hf] at h⟩⟩, har⟩
          | some c =>
            simp only [Measure.pulled, hf, List.mem_ite_nil_right, List.mem_cons, List.not_mem_nil,
              or_false] at ha
            rcases ha.2 with rfl | rfl
            · exact ⟨_, .inr ⟨m, hm, .inl hf⟩, har⟩
            · rcases Expr.raisesOn_mask.mp har with hc | ⟨hc, hr'⟩
              · exact ⟨c, .inr ⟨m, hm, .inl hf⟩, hc⟩
              · exact ⟨m.arg, .inr ⟨m, hm, .inr ⟨rfl, fun c' h => by
                  rw [hf] at h; cases h; exact hc⟩⟩, hr'⟩
        · exact ⟨e, .inl he, (happ e (hgs e he)).mp hr'⟩
        · obtain ⟨m, hm, b, rfl⟩ := mem_pullMeasures hm'
          rcases Measure.readPulled_field (ok := ok) (m := m) (base := b) with hs | hcol
          · -- A measure that stays reads the columns it read.
            rw [hs] at he
            exact ⟨e, .inr ⟨m, hm, (heval m hm e).mp he⟩, (happ e (he.refsLt (hms m hm))).mp hr'⟩
          · -- What a pulled measure evaluates is a column: it does not raise.
            have : ∃ j, e = .field j := by
              rcases he with h | ⟨rfl, _⟩
              · exact hcol.2 e h
              · exact hcol.1
            obtain ⟨j, rfl⟩ := this
            simp [Expr.RaisesOn, Expr.evalP, Outcome.err?] at hr'
      · rintro ⟨e, he | ⟨m, hm, he⟩, hr'⟩
        · exact .inr ⟨e, .inl he, (happ e (hgs e he)).mpr hr'⟩
        · have hmem : ∀ a ∈ m.pulled ok, a ∈ pulledArgs ok ms := fun a ha =>
            List.mem_flatMap.mpr ⟨m, hm, ha⟩
          cases hf : m.filter with
          | none =>
            rcases he with h | ⟨rfl, _⟩
            · simp [hf] at h
            · exact .inl ⟨m.arg, hmem _ (by simp [Measure.pulled, hf]), hr'⟩
          | some c =>
            by_cases hmask : m.arg.canMask ok = true
            · rcases he with h | ⟨rfl, hk⟩
              · rw [hf] at h
                cases h
                exact .inl ⟨e, hmem _ (by simp [Measure.pulled, hf, hmask]), hr'⟩
              · exact .inl ⟨.mask c m.arg, hmem _ (by simp [Measure.pulled, hf, hmask]),
                  Expr.raisesOn_mask.mpr (.inr ⟨hk c hf, hr'⟩)⟩
            · have hstay : ∀ b, m.readPulled ok b = m := fun b => by
                simp only [Measure.readPulled, hf, hmask, Bool.false_eq_true, ↓reduceIte]
              exact .inr ⟨e, .inr ⟨m, mem_pullMeasures_of_stay hstay hm, (heval m hm e).mpr he⟩,
                (happ e (he.refsLt (hms m hm))).mpr hr'⟩
    constructor
    · rintro ((hr | ⟨row, hrow, h⟩) | ⟨_, ⟨row, hrow, rfl⟩, h⟩)
      · exact .inl hr
      · exact .inr ⟨row, hrow, (hstep row hrow).mp (.inl h)⟩
      · exact .inr ⟨row, hrow, (hstep row hrow).mp (.inr h)⟩
    · rintro (hr | ⟨row, hrow, h⟩)
      · exact .inl (.inl hr)
      · exact ((hstep row hrow).mpr h).elim (fun h => .inl (.inr ⟨row, hrow, h⟩))
          fun h => .inr ⟨_, ⟨row, hrow, rfl⟩, h⟩
  · exact Iff.rfl

/-! ## The pass -/

/-- At most this many steps per projection: each binds a level of nesting. -/
def bindFuel : Nat := 64

/-- `Rel.pullArgs` over an input of the kinds `kinds`, worked out once and only if a filtered
measure asks: a plan may have many candidates to ask about (#5602). -/
def Rel.pullArgsOver (kinds : Thunk (List Kind)) (ok : List Kind → Expr → Bool) (n fuel : Nat)
    (r : Rel) (gs : List Expr) (ms : List Measure) : Rel :=
  Rel.pullArgs (fun e => ok kinds.get e) n fuel r gs ms

/-- Bind the arguments of every projection of the plan (`Rel.bindProject`). `ok (kinds r)` says
which arguments of a filtered measure over `r` can go under the filter's mask (`Expr.canMask`). -/
def Rel.bindArgs (cat : Catalog) (kinds : Rel → List Kind)
    (ok : List Kind → Expr → Bool) : Rel → Rel
  | .read t => .read t
  | .values n rows => .values n rows
  | .filter r c => .filter (r.bindArgs cat kinds ok) c
  | .project r es => Rel.bindProject none (r.arity cat) bindFuel (r.bindArgs cat kinds ok) es
  | .emit r m => Rel.fuseEmit (r.bindArgs cat kinds ok) m
  | .cross a b => .cross (a.bindArgs cat kinds ok) (b.bindArgs cat kinds ok)
  | .join a b ty on => .join (a.bindArgs cat kinds ok) (b.bindArgs cat kinds ok) ty on
  | .fetch r o c => .fetch (r.bindArgs cat kinds ok) o c
  | .unionAll a b => .unionAll (a.bindArgs cat kinds ok) (b.bindArgs cat kinds ok)
  | .window r part sort fns => .window (r.bindArgs cat kinds ok) part sort fns
  | .semi a b anti on => .semi (a.bindArgs cat kinds ok) (b.bindArgs cat kinds ok) anti on
  | .orderBy r keys => .orderBy (r.bindArgs cat kinds ok) keys
  | .distinct r => .distinct (r.bindArgs cat kinds ok)
  | .aggregate r gs ms =>
    Rel.pullArgsOver (Thunk.mk fun _ => kinds r) ok (r.arity cat) bindFuel (r.bindArgs cat kinds ok)
      gs ms
  | .unnest r c => .unnest (r.bindArgs cat kinds ok) c

omit [Boxes.Ambient] in
theorem pullMeasures_length {ok : Expr → Bool} : ∀ {base : Nat} {ms : List Measure},
    (pullMeasures ok base ms).length = ms.length
  | _, [] => rfl
  | _, _ :: _ => by simp [pullMeasures, pullMeasures_length]

omit [Boxes.Ambient] in
theorem Rel.arity_pullArgs {ok : Expr → Bool} {cat : Catalog} {n fuel : Nat} {r : Rel}
    {gs : List Expr} {ms : List Measure} :
    (Rel.pullArgs ok n fuel r gs ms).arity cat = gs.length + ms.length := by
  unfold pullArgs; split <;> simp [arity, pullMeasures_length]

omit [Boxes.Ambient] in
theorem Rel.arity_bindArgs {kinds : Rel → List Kind}
    {ok : List Kind → Expr → Bool} {cat : Catalog} : ∀ r : Rel,
    (r.bindArgs cat kinds ok).arity cat = r.arity cat
  | .read _ | .values _ _ => rfl
  | .aggregate _ _ _ => by simp only [bindArgs, pullArgsOver, arity_pullArgs, arity]
  | .emit r m => by simp only [bindArgs, arity_fuseEmit, arity]
  | .project r es => by
    simp only [bindArgs, arity]
    exact arity_bindProject bindFuel (arity_bindArgs r)
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ | .semi r _ _ _ => by
    simp [bindArgs, arity, arity_bindArgs r]
  | .window r _ _ fns => by simp [bindArgs, arity, arity_bindArgs r]
  | .cross a b | .join a b _ _ => by simp [bindArgs, arity, arity_bindArgs a, arity_bindArgs b]
  | .unionAll a _ => by simp [bindArgs, arity, arity_bindArgs a]

/-- **The pass computes the same rows**, with any functions: on every engine. -/
theorem Rel.evalI_bindArgs {kinds : Rel → List Kind}
    {ok : List Kind → Expr → Bool} {I : Impl} {cat : Catalog} (hcat : cat.WF) :
    ∀ {r : Rel}, r.WF cat → (r.bindArgs cat kinds ok).eval cat I = r.eval cat I
  | .read _, _ | .values _ _, _ => rfl
  | .project r es, hwf => by
    have ih := evalI_bindArgs (kinds := kinds) (ok := ok) hcat (I := I) hwf.1
    simp only [bindArgs]
    rw [evalI_bindProject bindFuel (by rw [ih]; exact evalI_arity hcat hwf.1)]
    simp only [eval, ih]
  | .filter r _, hwf | .orderBy r _, hwf | .unnest r _, hwf => by
    simp only [bindArgs, eval, evalI_bindArgs hcat hwf.1]
  | .distinct r, hwf | .fetch r _ _, hwf => by
    simp only [bindArgs, eval, evalI_bindArgs hcat (r := r) hwf]
  | .emit r m, hwf => by
    simp only [bindArgs, evalI_fuseEmit, eval, evalI_bindArgs hcat (r := r) hwf.1]
  | .window r _ _ _, hwf => by simp only [bindArgs, eval, evalI_bindArgs hcat hwf.1]
  | .aggregate r gs ms, hwf => by
    have ih := evalI_bindArgs (kinds := kinds) (ok := ok) hcat (I := I) hwf.1
    simp only [bindArgs, pullArgsOver]
    rw [evalI_pullArgs (by rw [ih]; exact evalI_arity hcat hwf.1) hwf.2.1 hwf.2.2]
    simp only [eval, ih]
  | .cross a b, hwf => by simp only [bindArgs, eval, evalI_bindArgs hcat hwf.1, evalI_bindArgs hcat hwf.2]
  | .unionAll a b, hwf => by
    simp only [bindArgs, eval, evalI_bindArgs hcat hwf.1, evalI_bindArgs hcat hwf.2.1]
  | .join a b ty _, hwf | .semi a b ty _, hwf => by
    cases ty <;> simp only [bindArgs, eval, evalI_bindArgs hcat hwf.1, evalI_bindArgs hcat hwf.2.1,
      arity_bindArgs]

/-- **The pass computes the same rows** in the reference. -/
theorem Rel.eval_bindArgs {kinds : Rel → List Kind}
    {ok : List Kind → Expr → Bool} {cat : Catalog} (hcat : cat.WF) {r : Rel}
    (hwf : r.WF cat) :
    (r.bindArgs cat kinds ok).eval cat = r.eval cat :=
  evalI_bindArgs hcat hwf

/-- **The pass raises exactly where the plan raises**, under any profile. -/
theorem Rel.raises_bindArgs {kinds : Rel → List Kind}
    {ok : List Kind → Expr → Bool} {p : Profile} {cat : Catalog} (hcat : cat.WF) :
    ∀ {r : Rel}, r.WF cat → ((r.bindArgs cat kinds ok).Raises p cat ↔ r.Raises p cat)
  | .read _, _ | .values _ _, _ => Iff.rfl
  | .project r es, hwf => by
    have ih := raises_bindArgs (kinds := kinds) (ok := ok) (p := p) hcat hwf.1
    have he := evalI_bindArgs (kinds := kinds) (ok := ok) (I := p.impl) hcat hwf.1
    simp only [bindArgs]
    rw [raises_bindProject bindFuel (by rw [he]; exact evalI_arity hcat hwf.1)]
    simp only [Raises, ih, he]
  | .filter r _, hwf => by
    simp only [bindArgs, Raises, raises_bindArgs hcat hwf.1, evalI_bindArgs hcat hwf.1]
  | .orderBy r _, hwf | .unnest r _, hwf | .window r _ _ _, hwf => by
    simp only [bindArgs, Raises, raises_bindArgs hcat hwf.1]
  | .distinct r, hwf | .fetch r _ _, hwf => by
    simp only [bindArgs, Raises, raises_bindArgs hcat (r := r) hwf]
  | .emit r m, hwf => by
    simp only [bindArgs, raises_fuseEmit, Raises, raises_bindArgs hcat (r := r) hwf.1]
  | .aggregate r gs ms, hwf => by
    have ih := raises_bindArgs (kinds := kinds) (ok := ok) (p := p) hcat hwf.1
    have he := evalI_bindArgs (kinds := kinds) (ok := ok) (I := p.impl) hcat hwf.1
    simp only [bindArgs, pullArgsOver]
    rw [raises_pullArgs (by rw [he]; exact evalI_arity hcat hwf.1) hwf.2.1 hwf.2.2]
    simp only [Raises, ih, he]
  | .cross a b, hwf => by
    simp only [bindArgs, Raises, raises_bindArgs hcat hwf.1, raises_bindArgs hcat hwf.2]
  | .unionAll a b, hwf => by
    simp only [bindArgs, Raises, raises_bindArgs hcat hwf.1, raises_bindArgs hcat hwf.2.1]
  | .join a b _ _, hwf | .semi a b _ _, hwf => by
    simp only [bindArgs, Raises, raises_bindArgs hcat hwf.1, raises_bindArgs hcat hwf.2.1,
      evalI_bindArgs hcat hwf.1, evalI_bindArgs hcat hwf.2.1]

/-! ### The pass keeps the plan well formed -/

omit [Boxes.Ambient] in
/-- What evaluating `e` always evaluates reads only columns `e` reads. -/
theorem Expr.refsLt_of_eager {n : Nat} : ∀ {e d : Expr}, d ∈ e.eager → e.refsLt n → d.refsLt n
  | .lit _, _, hd, _ | .field _, _, hd, _ => by simp [Expr.eager] at hd
  | .un _ a, _, hd, he => by
    simp only [Expr.eager, List.mem_cons] at hd
    rcases hd with rfl | hd
    · exact he
    · exact refsLt_of_eager hd he
  | .bin _ a b, _, hd, he => by
    simp only [Expr.eager, List.mem_cons, List.mem_append] at hd
    rcases hd with rfl | rfl | hd | hd
    · exact he.1
    · exact he.2
    · exact refsLt_of_eager hd he.1
    · exact refsLt_of_eager hd he.2
  | .ifThen c _ _, _, hd, he => by
    simp only [Expr.eager, List.mem_cons] at hd
    rcases hd with rfl | hd
    · exact he.1
    · exact refsLt_of_eager hd he.1
  | .hof _ l _, _, hd, he => by
    simp only [Expr.eager, List.mem_cons] at hd
    rcases hd with rfl | hd
    · exact he.1
    · exact refsLt_of_eager hd he.1

omit [Boxes.Ambient] in
/-- A bound expression reads the row's `base` columns and the bound ones after them. -/
theorem Expr.refsLt_bindTo {ss : List Expr} {base : Nat} :
    ∀ (e : Expr) (free : Bool), e.refsLt base → (e.bindTo ss base free).refsLt (base + ss.length)
  | .lit _, _, _ => trivial
  | .field _, _, h => Nat.lt_of_lt_of_le h (Nat.le_add_right _ _)
  | .un _ a, free, h => by
    simp only [Expr.bindTo]
    split
    next j hj =>
      have : j < ss.length := by
        split at hj
        · exact (List.idxOf?_eq_some_iff.mp hj).1
        · cases hj
      simp only [Expr.refsLt]; omega
    next => exact refsLt_bindTo a _ h
  | .bin _ a b, free, h => by
    simp only [Expr.bindTo]
    split
    next j hj =>
      have : j < ss.length := by
        split at hj
        · exact (List.idxOf?_eq_some_iff.mp hj).1
        · cases hj
      simp only [Expr.refsLt]; omega
    next => exact And.intro (refsLt_bindTo a _ h.1) (refsLt_bindTo b _ h.2)
  | .ifThen c t x, free, h => by
    simp only [Expr.bindTo]
    split
    next j hj =>
      have : j < ss.length := by
        split at hj
        · exact (List.idxOf?_eq_some_iff.mp hj).1
        · cases hj
      simp only [Expr.refsLt]; omega
    next =>
      exact And.intro (refsLt_bindTo c _ h.1)
        (And.intro (refsLt_bindTo t _ h.2.1) (refsLt_bindTo x _ h.2.2))
  | .hof _ l b, free, h => by
    simp only [Expr.bindTo]
    split
    next j hj =>
      have : j < ss.length := by
        split at hj
        · exact (List.idxOf?_eq_some_iff.mp hj).1
        · cases hj
      simp only [Expr.refsLt]; omega
    next =>
      exact And.intro (refsLt_bindTo l _ h.1)
        (Expr.refsLt_mono b (by omega) h.2)

omit [Boxes.Ambient] in
theorem Expr.refsLt_bindIn {cs ss : List Expr} {base : Nat} (e : Expr)
    (h : e.refsLt base) : (e.bindIn cs ss base).refsLt (base + ss.length) := by
  unfold bindIn
  split
  · rename_i c x
    split
    · have hx := refsLt_bindTo (ss := ss.map fun s => (Expr.under? c s).getD (.lit .null)) x true h.2.1
      rw [List.length_map] at hx
      exact ⟨refsLt_bindTo _ true h.1, hx, trivial⟩
    · exact refsLt_bindTo _ true h
  · exact refsLt_bindTo e true h

omit [Boxes.Ambient] in
theorem Expr.refsLt_of_hasPart {n : Nat} {e s : Expr} (h : e.hasPart s = true)
    (he : e.refsLt n) : s.refsLt n := by
  unfold hasPart at h
  split at h
  · obtain ⟨rfl, hse⟩ := of_decide_eq_true h
    exact ⟨he.1, refsLt_of_eager hse he.2.1, trivial⟩
  · cases h

omit [Boxes.Ambient] in
/-- A step's expressions are the projection's, bound (`Expr.bindIn`). -/
theorem Rel.bindStep_bound {mask : Option (Expr → Bool)} {n : Nat} {es ss es' : List Expr}
    (h : Rel.bindStep mask n es = some (ss, es')) :
    es' = es.map (·.bindIn (Rel.filtersIn mask es) ss n) := by
  unfold Rel.bindStep at h
  simp only at h
  split at h
  · cases h
  · split at h
    · simp only [Option.some.injEq, Prod.mk.injEq] at h
      obtain ⟨rfl, rfl⟩ := h
      rfl
    · cases h

omit [Boxes.Ambient] in
theorem Rel.WF_fuseEmit {cat : Catalog} {r : Rel} {m : List Nat} (hr : r.WF cat)
    (hm : ∀ i ∈ m, i < r.arity cat) : (Rel.fuseEmit r m).WF cat := by
  cases r
  case emit r' m₁ =>
    simp only [fuseEmit]
    split
    next h =>
      refine And.intro hr.1 fun j hj => ?_
      obtain ⟨i, hi, rfl⟩ := List.mem_map.mp hj
      have hi' : i < m₁.length := by simpa using List.all_eq_true.mp h i hi
      rw [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem hi', Option.getD_some]
      exact hr.2 _ (List.getElem_mem hi')
    next => exact And.intro hr hm
  all_goals exact And.intro hr hm

omit [Boxes.Ambient] in
theorem Rel.WF_bindProject {mask : Option (Expr → Bool)} {cat : Catalog} :
    ∀ (fuel : Nat) {n : Nat} {r : Rel} {es : List Expr}, r.WF cat → r.arity cat = n →
      (∀ e ∈ es, e.refsLt n) → (Rel.bindProject mask n fuel r es).WF cat
  | 0, _, _, _, hr, h, hes => And.intro hr (by rw [h]; exact hes)
  | fuel + 1, n, r, es, hr, h, hes => by
    unfold bindProject
    split
    · exact And.intro hr (by rw [h]; exact hes)
    · rename_i ss es' hs
      have hss : ∀ s ∈ ss, s.refsLt n := fun s hs' => by
        obtain ⟨e, he, hse⟩ := (bindStep_spec hs).2 s hs'
        exact hse.elim (Expr.refsLt_of_eager · (hes e he)) (Expr.refsLt_of_hasPart · (hes e he))
      have hes' : ∀ e ∈ es', e.refsLt (n + ss.length) := by
        rw [bindStep_bound hs]
        intro e he
        obtain ⟨e₀, he₀, rfl⟩ := List.mem_map.mp he
        exact Expr.refsLt_bindIn e₀ (hes e₀ he₀)
      have hp : (Rel.project r ss).arity cat = n + ss.length := by simp [arity, h]
      refine WF_fuseEmit (WF_bindProject fuel (And.intro hr (by rw [h]; exact hss)) hp hes') ?_
      have hlen : es'.length = es.length := by rw [bindStep_bound hs, List.length_map]
      rw [arity_bindProject fuel hp]
      intro i hi
      simp only [bindEmit, List.mem_append, List.mem_range, List.mem_map] at hi
      rcases hi with hi | ⟨a, ha, rfl⟩ <;> omega

omit [Boxes.Ambient] in
theorem pullMeasures_refsLt {ok : Expr → Bool} {N : Nat} : ∀ {base : Nat} {ms : List Measure},
    base + (pulledArgs ok ms).length ≤ N → (∀ m ∈ ms, m.refsLt N) →
      ∀ m' ∈ pullMeasures ok base ms, m'.refsLt N
  | _, [], _, _, _, h => by simp [pullMeasures] at h
  | base, m :: ms, hl, hms, m', h => by
    have hlen : (pulledArgs ok (m :: ms)).length = (m.pulled ok).length + (pulledArgs ok ms).length := by
      simp [pulledArgs]
    rw [hlen] at hl
    rcases List.mem_cons.mp h with rfl | h
    · unfold Measure.readPulled Measure.pulled at *
      cases hf : m.filter with
      | none =>
        simp only [hf, List.length_singleton] at hl ⊢
        exact ⟨show base < N by omega, fun c hc => by simp at hc⟩
      | some c =>
        by_cases hm : m.arg.canMask ok = true
        · simp only [hf, hm, ↓reduceIte, List.length_cons, List.length_nil] at hl ⊢
          exact ⟨show base + 1 < N by omega, fun c hc => by
            cases hc; exact show base < N by omega⟩
        · simp only [hm, Bool.false_eq_true, ↓reduceIte]
          exact hms m (by simp)
    · exact pullMeasures_refsLt (by omega) (fun m₀ h₀ => hms m₀ (by simp [h₀])) m' h

omit [Boxes.Ambient] in
theorem Rel.WF_pullArgs {ok : Expr → Bool} {cat : Catalog} {n fuel : Nat} {r : Rel}
    {gs : List Expr} {ms : List Measure}
    (hr : r.WF cat) (h : r.arity cat = n) (hgs : ∀ e ∈ gs, e.refsLt n) (hms : ∀ m ∈ ms, m.refsLt n) :
    (Rel.pullArgs ok n fuel r gs ms).WF cat := by
  unfold pullArgs
  split
  · have hb := WF_bindProject (mask := some ok) fuel (es := pulledArgs ok ms) hr h fun e he => by
      obtain ⟨m, hm, he⟩ := List.mem_flatMap.mp he
      cases hf : m.filter with
      | none =>
        simp only [Measure.pulled, hf, List.mem_singleton] at he
        exact he ▸ (hms m hm).1
      | some c =>
        simp only [Measure.pulled, hf, List.mem_ite_nil_right, List.mem_cons, List.not_mem_nil,
          or_false] at he
        rcases he.2 with rfl | rfl
        · exact (hms m hm).2 _ hf
        · exact ⟨(hms m hm).2 c hf, (hms m hm).1, trivial⟩
    have ha : (Rel.bindProject (some ok) n fuel r (pulledArgs ok ms)).arity cat = n + (pulledArgs ok ms).length :=
      arity_bindProject fuel h
    refine And.intro hb (And.intro ?_ ?_) <;> rw [ha]
    · exact fun g hg => Expr.refsLt_mono g (Nat.le_add_right n _) (hgs g hg)
    · exact pullMeasures_refsLt (Nat.le_refl _) fun m hm =>
        ⟨Expr.refsLt_mono _ (Nat.le_add_right n _) (hms m hm).1, fun c hc =>
          Expr.refsLt_mono c (Nat.le_add_right n _) ((hms m hm).2 c hc)⟩
  · exact And.intro hr (And.intro (by rw [h]; exact hgs) (by rw [h]; exact hms))

omit [Boxes.Ambient] in
/-- **The pass keeps the plan well formed.** -/
theorem Rel.WF_bindArgs {kinds : Rel → List Kind}
    {ok : List Kind → Expr → Bool} {cat : Catalog} : ∀ {r : Rel}, r.WF cat →
    (r.bindArgs cat kinds ok).WF cat
  | .read _, h | .values _ _, h => h
  | .project r es, h => by
    simp only [bindArgs]
    exact WF_bindProject bindFuel (WF_bindArgs h.1) (arity_bindArgs r) h.2
  | .aggregate r gs ms, h => by
    simp only [bindArgs, pullArgsOver]
    exact WF_pullArgs (WF_bindArgs h.1) (arity_bindArgs r) h.2.1 h.2.2
  | .emit r m, h => by
    simp only [bindArgs]
    exact WF_fuseEmit (WF_bindArgs h.1) (by rw [arity_bindArgs]; exact h.2)
  | .filter r _, h | .orderBy r _, h | .unnest r _, h => by
    simp only [bindArgs, WF, arity_bindArgs]
    exact ⟨WF_bindArgs h.1, h.2⟩
  | .fetch r _ _, h | .distinct r, h => by
    simp only [bindArgs, WF]
    exact WF_bindArgs (r := r) h
  | .window r _ _ _, h => by
    simp only [bindArgs, WF, arity_bindArgs]
    exact ⟨WF_bindArgs h.1, h.2⟩
  | .cross a b, h => by
    simp only [bindArgs, WF]
    exact ⟨WF_bindArgs h.1, WF_bindArgs h.2⟩
  | .unionAll a b, h | .join a b _ _, h | .semi a b _ _, h => by
    simp only [bindArgs, WF, arity_bindArgs]
    exact ⟨WF_bindArgs h.1, WF_bindArgs h.2.1, h.2.2⟩

omit [Boxes.Ambient] in
/-- The pass reads the catalog's arities only (`Rel.arity_congr`). -/
theorem Rel.bindArgs_congr {kinds : Rel → List Kind}
    {ok : List Kind → Expr → Bool} {c₁ c₂ : Catalog}
    (h : ∀ t, (c₁ t).arity = (c₂ t).arity) :
    ∀ r : Rel, r.bindArgs c₁ kinds ok = r.bindArgs c₂ kinds ok
  | .read _ | .values _ _ => rfl
  | .project r es => by simp only [bindArgs, arity_congr h r, bindArgs_congr h r]
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ | .emit r _
  | .window r _ _ _ => by simp only [bindArgs, bindArgs_congr h r]
  | .aggregate r _ _ => by simp only [bindArgs, arity_congr h r, bindArgs_congr h r]
  | .cross a b | .join a b _ _ | .semi a b _ _ | .unionAll a b => by
    simp only [bindArgs, bindArgs_congr h a, bindArgs_congr h b]

end Substrait
