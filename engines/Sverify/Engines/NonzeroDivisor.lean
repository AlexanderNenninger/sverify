import Sverify.Engines.ProfileReport
import Sverify.Analysis.Safety

/-!
# Nonzero divisors leave `on_division_by_zero` unreached (ruling 458)

`on_division_by_zero`'s scope is a zero divisor (`divisorZero`). A plan in which every call
that the engine's table gives an extra behaviour there (`extraAtB`) divides by a constant, an
expression that reads no column (`Expr.isConst`) and whose value is a nonzero integer or
double, makes no call the table moves there, on any row: `Rel.not_hitsAll_of_divisorsNonzero`. It
needs nothing of the catalog, the data or the kinds. An aggregate or a window aggregate
with such a behaviour makes the check false.

A constant decimal divisor gives no basis (ruling 458, amendment A): `divisorZero` has no
decimal case yet, so the check asks for an integer or a double, whose zeros the scope holds.
-/

namespace Substrait

variable [Boxes.Ambient]

/-- A divisor that is no zero in `divisorZero`'s sense: a nonzero integer, or a double
other than `0.0` and `-0.0`. A decimal gives no basis until `divisorZero` has its decimal
case (ruling 458, amendment A): the scope misses a zero decimal divisor today, and the
1.0 fix that adds the case (#4187) lifts this exclusion. -/
def Value.nonzeroDivisor : Value → Bool
  | .int n => n != 0
  | .float c => FloatCode.canon c != 0
  | _ => false

omit [Boxes.Ambient] in
theorem divisorZero_of_nonzeroDivisor {v : Value} (h : v.nonzeroDivisor = true) (x : Value) :
    divisorZero [x, v] = false := by
  cases v <;> simp_all [Value.nonzeroDivisor, divisorZero]

/-- A table that may give any behaviour by a zero divisor: of no engine, but the one to read
where the question is about the plan alone, whether it divides by anything but a nonzero
constant (`Rel.divisorsNonzero`). -/
def ProfileTable.anyByZero : ProfileTable :=
  { Profile.reference.table with choices := [(none, "on_division_by_zero", .any)] }

-- It gives every function whose group lists the option an extra behaviour there, and an IEEE
-- division none: that one asks for its behaviour (`Functions.Ctor.asks`) and gets it.
#guard ((Functions.all ++ Functions.casts).filterMap (·.ctor)).all fun c =>
  extraAtB .anyByZero c "on_division_by_zero" ==
    ((Functions.rowOf c).bind fun r => Functions.groups.lookup r.group).any
      (·.contains "on_division_by_zero")
#guard !extraAtB .anyByZero (.bin .fdivIeee) "on_division_by_zero"

/-- **Every divisor a nonzero constant**: each binary call `u` gives an extra
behaviour at `on_division_by_zero` has a constant second argument, a nonzero integer or double. -/
def Expr.divisorsNonzero (u : ProfileTable) : Expr → Bool
  | .lit _ | .field _ => true
  | .un _ a => a.divisorsNonzero u
  | .bin f a b => a.divisorsNonzero u && b.divisorsNonzero u &&
      (!extraAtB u (.bin f) "on_division_by_zero" || (b.isConst && b.evaluable && (b.eval []).nonzeroDivisor))
  | .ifThen c t e => c.divisorsNonzero u && t.divisorsNonzero u && e.divisorsNonzero u
  | .hof _ l b => l.divisorsNonzero u && b.divisorsNonzero u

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
      (call.constIssues, call.evaluable, quotient.divisorsNonzero .anyByZero)
    | false => ([], false, false)
  says row == ([(.domain, call)], false, false) &&
    says { row with evaluates := fun _ => true, raises? := fun _ => false } == ([], true, true)

/-- The check over a plan: every expression, and no aggregate or window aggregate `u`
gives an extra behaviour there. -/
def Rel.divisorsNonzero (u : ProfileTable) : Rel → Bool
  | .read _ | .values _ _ => true
  | .filter r c => r.divisorsNonzero u && c.divisorsNonzero u
  | .project r es => r.divisorsNonzero u && es.all (Expr.divisorsNonzero u)
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => r.divisorsNonzero u
  | .window r _ _ fns => r.divisorsNonzero u && (WinFn.aggs fns).all (fun m => !extraAtB u (.agg m.fn) "on_division_by_zero")
  | .aggregate r gs ms => r.divisorsNonzero u && gs.all (Expr.divisorsNonzero u) &&
      (ms.flatMap Measure.exprs).all (Expr.divisorsNonzero u) && ms.all (fun m => !extraAtB u (.agg m.fn) "on_division_by_zero")
  | .cross a b | .unionAll a b => a.divisorsNonzero u && b.divisorsNonzero u
  | .join a b _ on | .semi a b _ on => a.divisorsNonzero u && b.divisorsNonzero u && on.divisorsNonzero u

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

theorem Expr.divisorsNonzero_mono {u v : ProfileTable}
    (h : ∀ c, extraAtB v c "on_division_by_zero" = true → extraAtB u c "on_division_by_zero" = true) :
    ∀ {e : Expr}, e.divisorsNonzero u = true → e.divisorsNonzero v = true
  | .lit _, _ | .field _, _ => rfl
  | .un _ a, he => divisorsNonzero_mono h (e := a) he
  | .bin f a b, he => by
    simp only [Expr.divisorsNonzero, Bool.and_eq_true, Bool.or_eq_true, Bool.not_eq_true'] at he ⊢
    refine ⟨⟨divisorsNonzero_mono h he.1.1, divisorsNonzero_mono h he.1.2⟩, he.2.imp_left fun hn => ?_⟩
    exact Bool.eq_false_iff.mpr (mt (h _) (Bool.eq_false_iff.mp hn))
  | .ifThen c t e, he => by
    simp only [Expr.divisorsNonzero, Bool.and_eq_true] at he ⊢
    exact ⟨⟨divisorsNonzero_mono h he.1.1, divisorsNonzero_mono h he.1.2⟩, divisorsNonzero_mono h he.2⟩
  | .hof _ l b, he => by
    simp only [Expr.divisorsNonzero, Bool.and_eq_true] at he ⊢
    exact ⟨divisorsNonzero_mono h he.1, divisorsNonzero_mono h he.2⟩

theorem Rel.divisorsNonzero_mono {u v : ProfileTable}
    (h : ∀ c, extraAtB v c "on_division_by_zero" = true → extraAtB u c "on_division_by_zero" = true) :
    ∀ {r : Rel}, r.divisorsNonzero u = true → r.divisorsNonzero v = true
  | .read _, _ | .values _ _, _ => rfl
  | .filter r c, hd => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true] at hd ⊢
    exact ⟨divisorsNonzero_mono h hd.1, Expr.divisorsNonzero_mono h hd.2⟩
  | .project r es, hd => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true, List.all_eq_true] at hd ⊢
    exact ⟨divisorsNonzero_mono h hd.1, fun e he => Expr.divisorsNonzero_mono h (hd.2 e he)⟩
  | .emit r _, hd | .fetch r _ _, hd | .orderBy r _, hd | .distinct r, hd | .unnest r _, hd =>
    divisorsNonzero_mono h (r := r) hd
  | .cross a b, hd | .unionAll a b, hd => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true] at hd ⊢
    exact ⟨divisorsNonzero_mono h hd.1, divisorsNonzero_mono h hd.2⟩
  | .join a b _ on, hd | .semi a b _ on, hd => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true] at hd ⊢
    exact ⟨⟨divisorsNonzero_mono h hd.1.1, divisorsNonzero_mono h hd.1.2⟩,
      Expr.divisorsNonzero_mono h hd.2⟩
  | .window r _ _ fns, hd => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true, List.all_eq_true, Bool.not_eq_true'] at hd ⊢
    exact ⟨divisorsNonzero_mono h hd.1, fun m hm =>
      Bool.eq_false_iff.mpr (mt (h _) (Bool.eq_false_iff.mp (hd.2 m hm)))⟩
  | .aggregate r gs ms, hd => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true, List.all_eq_true, Bool.not_eq_true'] at hd ⊢
    exact ⟨⟨⟨divisorsNonzero_mono h hd.1.1.1, fun e he => Expr.divisorsNonzero_mono h (hd.1.1.2 e he)⟩,
      fun e he => Expr.divisorsNonzero_mono h (hd.1.2 e he)⟩, fun m hm =>
      Bool.eq_false_iff.mpr (mt (h _) (Bool.eq_false_iff.mp (hd.2 m hm)))⟩

/-- A call that `u` moves in `on_division_by_zero`'s scope is one it gives an extra behaviour
there, with a zero divisor. -/
theorem ExtraIn.divZero {u : ProfileTable} {os : List String}
    (hos : ∀ o ∈ os, o = "on_division_by_zero") {c : Functions.Ctor} {args : List Value}
    {q : Option Nat} (h : ExtraIn u os c args q) :
    extraAtB u c "on_division_by_zero" = true ∧ divisorZero args = true := by
  obtain ⟨o, hoo, hx, hs⟩ := h
  obtain rfl := hos o hoo
  exact ⟨extraAtB_iff.mpr hx, by simpa [optionScope] using hs⟩

/-- **An expression whose divisors are nonzero constants** calls nothing in
`on_division_by_zero`'s scope, on any row. -/
theorem Expr.not_hits_of_divisorsNonzero {u : ProfileTable} {os : List String}
    (hos : ∀ o ∈ os, o = "on_division_by_zero") :
    ∀ {e : Expr}, e.divisorsNonzero u = true → ∀ {row : Row}, ¬e.Hits (ExtraIn u os) row
  | .lit _, _, _, h | .field _, _, _, h => h.elim
  | .un _ a, he, row, h => by
    simp only [Expr.divisorsNonzero] at he
    rcases h with h | h
    · exact not_hits_of_divisorsNonzero hos he h
    · have := (ExtraIn.divZero hos h).2
      simp [divisorZero] at this
  | .bin f a b, he, row, h => by
    simp only [Expr.divisorsNonzero, Bool.and_eq_true, Bool.or_eq_true, Bool.not_eq_true'] at he
    rcases h with h | h | h
    · exact not_hits_of_divisorsNonzero hos he.1.1 h
    · exact not_hits_of_divisorsNonzero hos he.1.2 h
    · obtain ⟨hr, hz⟩ := ExtraIn.divZero hos h
      rcases he.2 with hn | ⟨⟨hc, _⟩, hv⟩
      · rw [hn] at hr; exact Bool.false_ne_true hr
      · rw [Expr.eval_of_isConst hc row, divisorZero_of_nonzeroDivisor hv] at hz
        exact Bool.false_ne_true hz
  | .ifThen c t e, he, row, h => by
    simp only [Expr.divisorsNonzero, Bool.and_eq_true] at he
    simp only [Expr.Hits] at h
    rcases h with h | h
    · exact not_hits_of_divisorsNonzero hos he.1.1 h
    · split at h
      · exact not_hits_of_divisorsNonzero hos he.1.2 h
      · exact not_hits_of_divisorsNonzero hos he.2 h
  | .hof _ l b, he, row, h => by
    simp only [Expr.divisorsNonzero, Bool.and_eq_true] at he
    rcases h with h | ⟨x, -, h⟩
    · exact not_hits_of_divisorsNonzero hos he.1 h
    · exact not_hits_of_divisorsNonzero hos he.2 h

/-- An aggregate `u` gives nothing extra there is in no such call. -/
theorem ExtraIn.false_of_agg {u : ProfileTable} {os : List String} (hos : ∀ o ∈ os, o = "on_division_by_zero")
    {m : Measure} (hm : (!extraAtB u (.agg m.fn) "on_division_by_zero") = true) {args : List Value}
    {q : Option Nat} : ¬ExtraIn u os (.agg m.fn) args q := fun h => by
  simp [(ExtraIn.divZero hos h).1] at hm

/-- **Nonzero divisors** (ruling 458): a plan whose divisors are nonzero constants, where `u`
gives a zero one an extra behaviour, makes no call `u` moves in `on_division_by_zero`'s scope,
on the results a table `vt` allows. It needs nothing of the catalog, the data or the kinds. -/
theorem Rel.not_hitsAllI_of_divisorsNonzero {u vt : ProfileTable} {cat : Catalog} {os : List String}
    (hos : ∀ o ∈ os, o = "on_division_by_zero") :
    ∀ {r : Rel}, r.divisorsNonzero u = true → ¬r.HitsAllI vt cat (ExtraIn u os)
  | .read _, _, h | .values _ _, _, h => h.elim
  | .filter r c, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true] at hd
    rcases h with h | ⟨_, _, _, _, hh⟩
    · exact not_hitsAllI_of_divisorsNonzero hos hd.1 h
    · exact Expr.not_hits_of_divisorsNonzero hos hd.2 hh
  | .project r es, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true, List.all_eq_true] at hd
    rcases h with h | ⟨_, _, _, _, e, he, hh⟩
    · exact not_hitsAllI_of_divisorsNonzero hos hd.1 h
    · exact Expr.not_hits_of_divisorsNonzero hos (hd.2 e he) hh
  | .emit r _, hd, h | .fetch r _ _, hd, h | .orderBy r _, hd, h | .distinct r, hd, h
  | .unnest r _, hd, h => not_hitsAllI_of_divisorsNonzero hos (r := r) hd h
  | .cross a b, hd, h | .unionAll a b, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true] at hd
    rcases h with h | h
    · exact not_hitsAllI_of_divisorsNonzero hos hd.1 h
    · exact not_hitsAllI_of_divisorsNonzero hos hd.2 h
  | .join a b _ on, hd, h | .semi a b _ on, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true] at hd
    rcases h with h | h | ⟨_, _, _, _, _, _, _, _, hh⟩
    · exact not_hitsAllI_of_divisorsNonzero hos hd.1.1 h
    · exact not_hitsAllI_of_divisorsNonzero hos hd.1.2 h
    · exact Expr.not_hits_of_divisorsNonzero hos hd.2 hh
  | .window r _ _ fns, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true, List.all_eq_true] at hd
    rcases h with h | ⟨_, _, hw⟩
    · exact not_hitsAllI_of_divisorsNonzero hos hd.1 h
    · obtain ⟨m, hm, _, _, hh⟩ := hw.rows
      exact ExtraIn.false_of_agg hos (hd.2 m hm) hh
  | .aggregate r gs ms, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true, List.all_eq_true] at hd
    rcases h with h | ⟨_, _, ⟨_, _, e, he, hh⟩ | ⟨m, hm, _, _, hh⟩⟩
    · exact not_hitsAllI_of_divisorsNonzero hos hd.1.1.1 h
    · rcases List.mem_append.mp he with he | he
      · exact Expr.not_hits_of_divisorsNonzero hos (hd.1.1.2 e he) hh
      · exact Expr.not_hits_of_divisorsNonzero hos (hd.1.2 e he) hh
    · exact ExtraIn.false_of_agg hos (hd.2 m hm) hh

/-- `Rel.not_hitsAllI_of_divisorsNonzero`, on the reference's results. -/
theorem Rel.not_hitsAll_of_divisorsNonzero {u : ProfileTable} {cat : Catalog} {os : List String}
    (hos : ∀ o ∈ os, o = "on_division_by_zero") {r : Rel} (h : r.divisorsNonzero u = true) :
    ¬r.HitsAll cat (ExtraIn u os) :=
  mt (Rel.hitsAllI_reference r).mpr (Rel.not_hitsAllI_of_divisorsNonzero hos h)

end Substrait
