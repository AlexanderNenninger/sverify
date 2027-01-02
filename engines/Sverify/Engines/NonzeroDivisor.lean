import Sverify.Engines.ProfileReport
import Sverify.Analysis.Safety
import Sverify.Core.Check

/-!
# A nonzero second argument leaves `on_division_by_zero` and `zero_start` unreached

Two options are about a zero in a call's second argument (`nonzeroOptions`): a divisor
(`divisorZero`, ruling 458) and the start of a `substring` (`zero_start`, D83). A plan in which
every call that the engine's table gives an extra behaviour there (`extraAtB`) has a second
argument that is no zero makes no call the table moves there, on any row:
`Rel.not_hitsAll_of_nonzeroSecond`.

What shows an argument nonzero is a constant, an expression that reads no column (`Expr.isConst`)
and whose value is a nonzero integer or double; it needs nothing of the catalog, the data or the
kinds. A start also has the values the analysis gives it (`Rel.startNonzero`): one that `requires`
or a filter keeps from 0. An aggregate or a window aggregate with such a behaviour makes the check
false.

A constant decimal divisor gives no basis (ruling 458, amendment A): `divisorZero` has no
decimal case yet, so the check asks for an integer or a double, whose zeros the scope holds.
-/

namespace Substrait

open Functions (Ctor)

variable [Boxes.Ambient]

/-- The options whose scope is a zero in a call's second argument. -/
def nonzeroOptions : List String := ["on_division_by_zero", "zero_start"]

/-- A second argument that is no zero in `divisorZero`'s sense: a nonzero integer, or a double
other than `0.0` and `-0.0`. A decimal gives no basis until `divisorZero` has its decimal
case (ruling 458, amendment A): the scope misses a zero decimal divisor today, and the
1.0 fix that adds the case (#4187) lifts this exclusion. -/
def Value.nonzeroArg : Value → Bool
  | .int n => n != 0
  | .float c => FloatCode.canon c != 0
  | _ => false

/-- No call whose second argument is `v` is in `o`'s scope. -/
def Value.ClearOf (o : String) (v : Value) : Prop :=
  ∀ (f : BinFn) (x : Value) (q : Option Nat), optionScope o (.bin f) [x, v] q = false

theorem Value.clearOf_of_nonzero {o : String} (ho : o ∈ nonzeroOptions) {v : Value}
    (h : v.nonzeroArg = true) : v.ClearOf o := fun f x q => by
  simp only [nonzeroOptions, List.mem_cons, List.not_mem_nil, or_false] at ho
  rcases ho with rfl | rfl
  · cases v <;> simp_all [Value.nonzeroArg, optionScope, divisorZero]
  · simp only [optionScope]
    split
    · next hv => cases hv; simpa [Value.nonzeroArg] using h
    · rfl

/-- A start that isn't the integer 0 is outside `zero_start`'s scope. -/
theorem Value.clearOf_zeroStart {v : Value} (h : v ≠ .int 0) : v.ClearOf "zero_start" := fun f x q => by
  simp only [optionScope]
  split
  · next hv => cases hv; simpa using fun h0 => h (by rw [h0])
  · rfl

/-- A table that may give any behaviour by a zero divisor: of no engine, but the one to read
where the question is about the plan alone, whether it divides by anything but a nonzero
constant (`Rel.nonzeroSecond`). -/
def ProfileTable.anyByZero : ProfileTable :=
  { Profile.reference.table with choices := [(none, "on_division_by_zero", .any)] }

-- It gives every function whose group lists the option an extra behaviour there, and an IEEE
-- division none: that one asks for its behaviour (`Functions.Ctor.asks`) and gets it.
#guard ((Functions.all ++ Functions.casts).filterMap (·.ctor)).all fun c =>
  extraAtB .anyByZero c "on_division_by_zero" ==
    ((Functions.rowOf c).bind fun r => Functions.groups.lookup r.group).any
      (·.contains "on_division_by_zero")
#guard !extraAtB .anyByZero (.bin .fdivIeee) "on_division_by_zero"

/-- A nonzero constant. -/
def Expr.nonzeroConst (e : Expr) : Bool := e.isConst && e.evaluable && (e.eval []).nonzeroArg

/-- **Every second argument no zero**: each binary call `u` gives an extra behaviour at `o` has one
that `ok` shows nonzero. In a function of a list's elements only a constant counts: what `ok`
knows is about the rows. -/
def Expr.nonzeroSecond (u : ProfileTable) (o : String) (ok : Expr → Bool) : Expr → Bool
  | .lit _ | .field _ => true
  | .un _ a => a.nonzeroSecond u o ok
  | .bin f a b => a.nonzeroSecond u o ok && b.nonzeroSecond u o ok &&
      (!extraAtB u (.bin f) o || ok b)
  | .ifThen c t e => c.nonzeroSecond u o ok && t.nonzeroSecond u o ok && e.nonzeroSecond u o ok
  | .hof _ l b => l.nonzeroSecond u o ok && b.nonzeroSecond u o Expr.nonzeroConst

-- A row of a catalogue that doesn't say where the checker computes it: a constant call may raise, and
-- isn't a nonzero divisor, whatever its `eval` gives (#6852). One that says so is computed.
#guard
  let row : BlackBox.Scalar :=
    { name := "f", sql := "f({0})", args := [.int], result := .int, raises := .sometimes,
      sample := .int 7, eval := fun _ => .int 7 }
  let call : Expr := .un (.bbox "f") (.lit (.int 1))
  let quotient : Expr := .bin .idiv (.field 0) call
  let says (row : BlackBox.Scalar) : List (Issue × Expr) × Bool × Bool :=
    match h : Boxes.check { scalars := [row] } with
    | true =>
      letI : Boxes.Ambient := ⟨{ scalars := [row] }, Boxes.wf_of_check h⟩
      (call.constIssues, call.evaluable, quotient.nonzeroSecond .anyByZero "on_division_by_zero" Expr.nonzeroConst)
    | false => ([], false, false)
  says row == ([(.domain, call)], false, false) &&
    says { row with evaluates := fun _ => true, raises? := fun _ => false } == ([], true, true)

/-- The check over a plan: every expression, by what `ok` shows on the rows it reads, and no
aggregate or window aggregate `u` gives an extra behaviour there. In the condition of a join only
a constant counts. -/
def Rel.nonzeroSecond (u : ProfileTable) (o : String) (ok : Rel → Expr → Bool) : Rel → Bool
  | .read _ | .values _ _ => true
  | .filter r c => r.nonzeroSecond u o ok && c.nonzeroSecond u o (ok r)
  | .project r es => r.nonzeroSecond u o ok && es.all (Expr.nonzeroSecond u o (ok r))
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => r.nonzeroSecond u o ok
  | .window r _ _ fns => r.nonzeroSecond u o ok &&
      (WinFn.aggs fns).all (fun m => !extraAtB u (.agg m.fn) o)
  | .aggregate r gs ms => r.nonzeroSecond u o ok &&
      (gs ++ ms.flatMap Measure.exprs).all (Expr.nonzeroSecond u o (ok r)) &&
      ms.all (fun m => !extraAtB u (.agg m.fn) o)
  | .cross a b | .unionAll a b => a.nonzeroSecond u o ok && b.nonzeroSecond u o ok
  | .join a b _ on | .semi a b _ on =>
      a.nonzeroSecond u o ok && b.nonzeroSecond u o ok && on.nonzeroSecond u o Expr.nonzeroConst

/-- A constant's value is the same on every row. -/
theorem Expr.eval_of_isConst : ∀ {e : Expr}, e.isConst = true → ∀ row : Row, e.eval row = e.eval []
  | .lit _, _, _ => rfl
  | .field _, h, _ => by simp [Expr.isConst] at h
  | .un _ a, h, row => by
    simp only [Expr.isConst] at h
    simp only [Expr.eval, eval_of_isConst h row]
  | .bin _ a b, h, row => by
    simp only [Expr.isConst, Bool.and_eq_true] at h
    simp only [Expr.eval, eval_of_isConst h.1 row, eval_of_isConst h.2 row]
  | .ifThen c t e, h, row => by
    simp only [Expr.isConst, Bool.and_eq_true] at h
    simp only [Expr.eval, eval_of_isConst h.1.1 row, eval_of_isConst h.1.2 row,
      eval_of_isConst h.2 row]
  | .hof _ _ _, h, _ => by simp [Expr.isConst] at h

omit [Boxes.Ambient] in
/-- The reset table gives no call an extra behaviour that `u` does not. -/
theorem extraAtB_of_refAt {u : ProfileTable} {X : List String} {c : Functions.Ctor} {o : String}
    (h : extraAtB (u.refAt X) c o = true) : extraAtB u c o = true := by
  obtain ⟨r, hr, os, hos, ho, hi, b, hb, hn⟩ := extraAtB_iff.mp h
  by_cases hx : o ∈ X
  · rw [ProfileTable.refAt_allows_of_mem hx] at hb; exact absurd hb hn
  · rw [ProfileTable.refAt_allows_of_not_mem hx] at hb
    exact extraAtB_iff.mpr ⟨r, hr, os, hos, ho, hi, b, hb, hn⟩

theorem Expr.nonzeroSecond_mono {u v : ProfileTable} {o : String}
    (h : ∀ c, extraAtB v c o = true → extraAtB u c o = true) :
    ∀ {e : Expr} {ok : Expr → Bool}, e.nonzeroSecond u o ok = true → e.nonzeroSecond v o ok = true
  | .lit _, _, _ | .field _, _, _ => rfl
  | .un _ a, _, he => nonzeroSecond_mono h (e := a) he
  | .bin f a b, _, he => by
    simp only [Expr.nonzeroSecond, Bool.and_eq_true, Bool.or_eq_true, Bool.not_eq_true'] at he ⊢
    refine ⟨⟨nonzeroSecond_mono h he.1.1, nonzeroSecond_mono h he.1.2⟩, he.2.imp_left fun hn => ?_⟩
    exact Bool.eq_false_iff.mpr (mt (h _) (Bool.eq_false_iff.mp hn))
  | .ifThen c t e, _, he => by
    simp only [Expr.nonzeroSecond, Bool.and_eq_true] at he ⊢
    exact ⟨⟨nonzeroSecond_mono h he.1.1, nonzeroSecond_mono h he.1.2⟩, nonzeroSecond_mono h he.2⟩
  | .hof _ l b, _, he => by
    simp only [Expr.nonzeroSecond, Bool.and_eq_true] at he ⊢
    exact ⟨nonzeroSecond_mono h he.1, nonzeroSecond_mono h he.2⟩

theorem Rel.nonzeroSecond_mono {u v : ProfileTable} {o : String} {ok : Rel → Expr → Bool}
    (h : ∀ c, extraAtB v c o = true → extraAtB u c o = true) :
    ∀ {r : Rel}, r.nonzeroSecond u o ok = true → r.nonzeroSecond v o ok = true
  | .read _, _ | .values _ _, _ => rfl
  | .filter r c, hd => by
    simp only [Rel.nonzeroSecond, Bool.and_eq_true] at hd ⊢
    exact ⟨nonzeroSecond_mono h hd.1, Expr.nonzeroSecond_mono h hd.2⟩
  | .project r es, hd => by
    simp only [Rel.nonzeroSecond, Bool.and_eq_true, List.all_eq_true] at hd ⊢
    exact ⟨nonzeroSecond_mono h hd.1, fun e he => Expr.nonzeroSecond_mono h (hd.2 e he)⟩
  | .emit r _, hd | .fetch r _ _, hd | .orderBy r _, hd | .distinct r, hd | .unnest r _, hd =>
    nonzeroSecond_mono h (r := r) hd
  | .cross a b, hd | .unionAll a b, hd => by
    simp only [Rel.nonzeroSecond, Bool.and_eq_true] at hd ⊢
    exact ⟨nonzeroSecond_mono h hd.1, nonzeroSecond_mono h hd.2⟩
  | .join a b _ on, hd | .semi a b _ on, hd => by
    simp only [Rel.nonzeroSecond, Bool.and_eq_true] at hd ⊢
    exact ⟨⟨nonzeroSecond_mono h hd.1.1, nonzeroSecond_mono h hd.1.2⟩,
      Expr.nonzeroSecond_mono h hd.2⟩
  | .window r _ _ fns, hd => by
    simp only [Rel.nonzeroSecond, Bool.and_eq_true, List.all_eq_true, Bool.not_eq_true'] at hd ⊢
    exact ⟨nonzeroSecond_mono h hd.1, fun m hm =>
      Bool.eq_false_iff.mpr (mt (h _) (Bool.eq_false_iff.mp (hd.2 m hm)))⟩
  | .aggregate r gs ms, hd => by
    simp only [Rel.nonzeroSecond, Bool.and_eq_true, List.all_eq_true, Bool.not_eq_true'] at hd ⊢
    exact ⟨⟨nonzeroSecond_mono h hd.1.1, fun e he => Expr.nonzeroSecond_mono h (hd.1.2 e he)⟩,
      fun m hm => Bool.eq_false_iff.mpr (mt (h _) (Bool.eq_false_iff.mp (hd.2 m hm)))⟩

/-- A call that `u` moves at the one option `o` is one it gives an extra behaviour there, in the
option's scope. -/
theorem ExtraIn.single {u : ProfileTable} {o : String} {c : Ctor} {args : List Value}
    {q : Option Nat} (h : ExtraIn u [o] c args q) :
    extraAtB u c o = true ∧ optionScope o c args q = true := by
  obtain ⟨o', hoo, hx, hs⟩ := h
  obtain rfl := List.mem_singleton.mp hoo
  exact ⟨extraAtB_iff.mpr hx, hs⟩

/-- `ok` shows, on `row`, a second argument outside `o`'s scope. -/
def ShowsClear (o : String) (ok : Expr → Bool) (row : Row) : Prop :=
  ∀ e, ok e = true → (e.eval row).ClearOf o

theorem ShowsClear.const {o : String} (ho : o ∈ nonzeroOptions) (row : Row) :
    ShowsClear o Expr.nonzeroConst row := fun e he => by
  simp only [Expr.nonzeroConst, Bool.and_eq_true] at he
  rw [Expr.eval_of_isConst he.1.1 row]
  exact Value.clearOf_of_nonzero ho he.2

/-- **An expression whose second arguments are shown nonzero** calls nothing in `o`'s scope that `u`
moves. -/
theorem Expr.not_hits_of_nonzeroSecond {u : ProfileTable} {o : String} (ho : o ∈ nonzeroOptions) :
    ∀ {e : Expr} {ok : Expr → Bool}, e.nonzeroSecond u o ok = true → ∀ {row : Row},
      ShowsClear o ok row → ¬e.Hits (ExtraIn u [o]) row
  | .lit _, _, _, _, _, h | .field _, _, _, _, _, h => h.elim
  | .un _ a, _, he, row, hok, h => by
    simp only [Expr.nonzeroSecond] at he
    rcases h with h | h
    · exact not_hits_of_nonzeroSecond ho he hok h
    · have hs := h.single.2
      simp only [nonzeroOptions, List.mem_cons, List.not_mem_nil, or_false] at ho
      rcases ho with rfl | rfl <;> simp [optionScope, divisorZero] at hs
  | .bin f a b, _, he, row, hok, h => by
    simp only [Expr.nonzeroSecond, Bool.and_eq_true, Bool.or_eq_true, Bool.not_eq_true'] at he
    rcases h with h | h | h
    · exact not_hits_of_nonzeroSecond ho he.1.1 hok h
    · exact not_hits_of_nonzeroSecond ho he.1.2 hok h
    · obtain ⟨hr, hz⟩ := h.single
      rcases he.2 with hn | hv
      · rw [hn] at hr; exact Bool.false_ne_true hr
      · rw [hok b hv] at hz; exact Bool.false_ne_true hz
  | .ifThen c t e, _, he, row, hok, h => by
    simp only [Expr.nonzeroSecond, Bool.and_eq_true] at he
    simp only [Expr.Hits] at h
    rcases h with h | h
    · exact not_hits_of_nonzeroSecond ho he.1.1 hok h
    · split at h
      · exact not_hits_of_nonzeroSecond ho he.1.2 hok h
      · exact not_hits_of_nonzeroSecond ho he.2 hok h
  | .hof _ l b, _, he, row, hok, h => by
    simp only [Expr.nonzeroSecond, Bool.and_eq_true] at he
    rcases h with h | ⟨x, -, h⟩
    · exact not_hits_of_nonzeroSecond ho he.1 hok h
    · exact not_hits_of_nonzeroSecond ho he.2 (.const ho _) h

/-- An aggregate `u` gives nothing extra at `o` is in no such call. -/
theorem ExtraIn.false_of_agg {u : ProfileTable} {o : String}
    {m : Measure} (hm : (!extraAtB u (.agg m.fn) o) = true) {args : List Value}
    {q : Option Nat} : ¬ExtraIn u [o] (.agg m.fn) args q := fun h => by
  simp [h.single.1] at hm

/-- **Nonzero second arguments** (ruling 458, D83): a plan whose calls that `u` moves at `o` have a
second argument `ok` shows nonzero makes no call `u` moves in `o`'s scope, on the results a table
`vt` allows. -/
theorem Rel.not_hitsAllI_of_nonzeroSecond {u vt : ProfileTable} {cat : Catalog} {o : String}
    (ho : o ∈ nonzeroOptions) {ok : Rel → Expr → Bool}
    (hok : ∀ {r : Rel} {i : Relation}, r.AllowedI vt Impl.lean cat i → ∀ row ∈ i,
      ShowsClear o (ok r) row) :
    ∀ {r : Rel}, r.nonzeroSecond u o ok = true → ¬r.HitsAllI vt cat (ExtraIn u [o])
  | .read _, _, h | .values _ _, _, h => h.elim
  | .filter r c, hd, h => by
    simp only [Rel.nonzeroSecond, Bool.and_eq_true] at hd
    rcases h with h | ⟨_, hi, _, hrow, hh⟩
    · exact not_hitsAllI_of_nonzeroSecond ho hok hd.1 h
    · exact Expr.not_hits_of_nonzeroSecond ho hd.2 (hok hi _ hrow) hh
  | .project r es, hd, h => by
    simp only [Rel.nonzeroSecond, Bool.and_eq_true, List.all_eq_true] at hd
    rcases h with h | ⟨_, hi, _, hrow, e, he, hh⟩
    · exact not_hitsAllI_of_nonzeroSecond ho hok hd.1 h
    · exact Expr.not_hits_of_nonzeroSecond ho (hd.2 e he) (hok hi _ hrow) hh
  | .emit r _, hd, h | .fetch r _ _, hd, h | .orderBy r _, hd, h | .distinct r, hd, h
  | .unnest r _, hd, h => not_hitsAllI_of_nonzeroSecond ho hok (r := r) hd h
  | .cross a b, hd, h | .unionAll a b, hd, h => by
    simp only [Rel.nonzeroSecond, Bool.and_eq_true] at hd
    rcases h with h | h
    · exact not_hitsAllI_of_nonzeroSecond ho hok hd.1 h
    · exact not_hitsAllI_of_nonzeroSecond ho hok hd.2 h
  | .join a b _ on, hd, h | .semi a b _ on, hd, h => by
    simp only [Rel.nonzeroSecond, Bool.and_eq_true] at hd
    rcases h with h | h | ⟨_, _, _, _, _, _, _, _, hh⟩
    · exact not_hitsAllI_of_nonzeroSecond ho hok hd.1.1 h
    · exact not_hitsAllI_of_nonzeroSecond ho hok hd.1.2 h
    · exact Expr.not_hits_of_nonzeroSecond ho hd.2 (.const ho _) hh
  | .window r _ _ fns, hd, h => by
    simp only [Rel.nonzeroSecond, Bool.and_eq_true, List.all_eq_true] at hd
    rcases h with h | ⟨_, _, hw⟩
    · exact not_hitsAllI_of_nonzeroSecond ho hok hd.1 h
    · obtain ⟨m, hm, _, _, hh⟩ := hw.rows
      exact ExtraIn.false_of_agg (hd.2 m hm) hh
  | .aggregate r gs ms, hd, h => by
    simp only [Rel.nonzeroSecond, Bool.and_eq_true, List.all_eq_true] at hd
    rcases h with h | ⟨_, hi, ⟨_, hrow, e, he, hh⟩ | ⟨m, hm, _, _, hh⟩⟩
    · exact not_hitsAllI_of_nonzeroSecond ho hok hd.1.1 h
    · exact Expr.not_hits_of_nonzeroSecond ho (hd.1.2 e he) (hok hi _ hrow) hh
    · exact ExtraIn.false_of_agg (hd.2 m hm) hh

/-! ## What shows an argument nonzero -/

/-- Is the second argument `e` at `o`, on the rows of `r`, a nonzero constant, or a start that `env`
and `fs` keep from 0? The analysis is right on a plan that is well formed, which `wf` says. -/
def Rel.showsNonzero (o : String) (wf : Rel → Bool) (env : Rel → List AVal) (fs : Rel → List Fact)
    (r : Rel) (e : Expr) : Bool :=
  e.nonzeroConst || (o == "zero_start" && wf r && !(e.absD (env r) (fs r)).mayZero)

theorem Rel.showsNonzero_clear {o : String} (ho : o ∈ nonzeroOptions) {wf : Rel → Bool}
    {env : Rel → List AVal} {fs : Rel → List Fact} {r : Rel} {row : Row}
    (h : wf r = true → EnvMem (env r) row ∧ FactsHold (fs r) row) :
    ShowsClear o (Rel.showsNonzero o wf env fs r) row := fun e he => by
  simp only [Rel.showsNonzero, Bool.or_eq_true, Bool.and_eq_true, beq_iff_eq,
    Bool.not_eq_true'] at he
  rcases he with he | ⟨⟨rfl, hw⟩, hz⟩
  · exact ShowsClear.const ho row e he
  · refine Value.clearOf_zeroStart fun h0 => ?_
    have hm := Expr.absD_sound (h hw).1 (h hw).2 (KsHold.nil row) e
    rw [h0] at hm
    obtain ⟨b, hb, hi, -⟩ := hm
    simp only [AVal.mayZero, hb, Option.all_some] at hz
    exact Bound.ne_zero hi hz rfl

/-- The options of `os` at which every call `u` moves has a second argument shown nonzero on the
reference's results. -/
def Rel.nonzeroAt (r : Rel) (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (u : ProfileTable) (os : List String) : List String :=
  os.filter fun o => o ∈ nonzeroOptions && r.nonzeroSecond u o
    (Rel.showsNonzero o (fun r => r.checkWF cat && r.closedB) (·.aeval cat A F T false) (·.facts cat F T))

/-- `Rel.nonzeroAt`, on the results an approximate table allows. -/
def Rel.nonzeroAtA (r : Rel) (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (u : ProfileTable) (os : List String) : List String :=
  os.filter fun o => o ∈ nonzeroOptions && r.nonzeroSecond u o
    (Rel.showsNonzero o (·.checkWF cat) (·.aeval cat A F T false true) (·.facts cat F T))

end Substrait
