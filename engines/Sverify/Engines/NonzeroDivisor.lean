import Sverify.Engines.ProfileReport
import Sverify.Analysis.Safety

/-!
# Nonzero divisors leave `on_division_by_zero` unreached (ruling 458)

`on_division_by_zero`'s scope is a zero divisor (`divisorZero`). A plan in which every call
whose function's group lists the option (`Functions.groups`) divides by a constant, an
expression that reads no column (`Expr.isConst`) and whose value is a nonzero integer or
double, calls nothing in that scope, on any row: `Rel.not_hitsAll_of_divisorsNonzero`. It
needs nothing of the catalog, the data or the kinds. An aggregate or a window aggregate
whose group lists the option makes the check false.

A constant decimal divisor gives no basis (ruling 458, amendment A): `divisorZero` has no
decimal case yet, so the check asks for an integer or a double, whose zeros the scope holds.
-/

namespace Substrait

variable [Boxes.Ambient]

/-- Does the group of `c`'s function list `on_division_by_zero` (`Functions.groups`)? -/
def Functions.Ctor.readsDivZero (c : Functions.Ctor) : Bool :=
  match Functions.rowOf c with
  | some r => match Functions.groups.lookup r.group with
    | some gos => gos.contains "on_division_by_zero"
    | none => false
  | none => false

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

/-- **Every divisor a nonzero constant**: each binary call whose group lists
`on_division_by_zero` has a constant second argument, a nonzero integer or double. -/
def Expr.divisorsNonzero : Expr → Bool
  | .lit _ | .field _ => true
  | .un _ a => a.divisorsNonzero
  | .bin f a b => a.divisorsNonzero && b.divisorsNonzero &&
      (!(Functions.Ctor.bin f).readsDivZero || (b.isConst && (b.eval []).nonzeroDivisor))
  | .ifThen c t e => c.divisorsNonzero && t.divisorsNonzero && e.divisorsNonzero
  | .hof _ l b => l.divisorsNonzero && b.divisorsNonzero

/-- The check over a plan: every expression, and no aggregate or window aggregate whose
group lists the option. -/
def Rel.divisorsNonzero : Rel → Bool
  | .read _ | .values _ _ => true
  | .filter r c => r.divisorsNonzero && c.divisorsNonzero
  | .project r es => r.divisorsNonzero && es.all Expr.divisorsNonzero
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => r.divisorsNonzero
  | .window r _ _ fns => r.divisorsNonzero && (WinFn.aggs fns).all (fun m => !(Functions.Ctor.agg m.fn).readsDivZero)
  | .aggregate r gs ms => r.divisorsNonzero && gs.all Expr.divisorsNonzero &&
      (ms.flatMap Measure.exprs).all Expr.divisorsNonzero && ms.all (fun m => !(Functions.Ctor.agg m.fn).readsDivZero)
  | .cross a b | .unionAll a b => a.divisorsNonzero && b.divisorsNonzero
  | .join a b _ on | .semi a b _ on => a.divisorsNonzero && b.divisorsNonzero && on.divisorsNonzero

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

/-- A call in `on_division_by_zero`'s scope is one of a function whose group lists the
option, with a zero divisor. -/
theorem InScope.divZero {os : List String} (hos : ∀ o ∈ os, o = "on_division_by_zero")
    {c : Functions.Ctor} {args : List Value} {q : Option Nat} (h : InScope os c args q) :
    c.readsDivZero = true ∧ divisorZero args = true := by
  obtain ⟨r, hr, gos, hg, o, ho, hmem, hs⟩ := h
  obtain rfl := hos o hmem
  refine ⟨?_, by simpa [optionScope] using hs⟩
  simp only [Functions.Ctor.readsDivZero, hr, hg]
  exact List.elem_eq_true_of_mem ho

/-- **An expression whose divisors are nonzero constants** calls nothing in
`on_division_by_zero`'s scope, on any row. -/
theorem Expr.not_hits_of_divisorsNonzero {os : List String}
    (hos : ∀ o ∈ os, o = "on_division_by_zero") :
    ∀ {e : Expr}, e.divisorsNonzero = true → ∀ {row : Row}, ¬e.Hits (InScope os) row
  | .lit _, _, _, h | .field _, _, _, h => h.elim
  | .un _ a, he, row, h => by
    simp only [Expr.divisorsNonzero] at he
    rcases h with h | h
    · exact not_hits_of_divisorsNonzero hos he h
    · have := (InScope.divZero hos h).2
      simp [divisorZero] at this
  | .bin f a b, he, row, h => by
    simp only [Expr.divisorsNonzero, Bool.and_eq_true, Bool.or_eq_true, Bool.not_eq_true'] at he
    rcases h with h | h | h
    · exact not_hits_of_divisorsNonzero hos he.1.1 h
    · exact not_hits_of_divisorsNonzero hos he.1.2 h
    · obtain ⟨hr, hz⟩ := InScope.divZero hos h
      rcases he.2 with hn | ⟨hc, hv⟩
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

/-- An aggregate whose group does not list the option is in no call of its scope. -/
theorem InScope.false_of_agg {os : List String} (hos : ∀ o ∈ os, o = "on_division_by_zero")
    {m : Measure} (hm : (!(Functions.Ctor.agg m.fn).readsDivZero) = true) {args : List Value}
    {q : Option Nat} : ¬InScope os (.agg m.fn) args q := fun h => by
  simp [(InScope.divZero hos h).1] at hm

/-- **Nonzero divisors** (ruling 458): a plan whose divisors are nonzero constants calls
nothing in `on_division_by_zero`'s scope, with no hypothesis on the catalog, the data or
the kinds. -/
theorem Rel.not_hitsAll_of_divisorsNonzero {cat : Catalog} {os : List String}
    (hos : ∀ o ∈ os, o = "on_division_by_zero") :
    ∀ {r : Rel}, r.divisorsNonzero = true → ¬r.HitsAll cat os
  | .read _, _, h | .values _ _, _, h => h.elim
  | .filter r c, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true] at hd
    rcases h with h | ⟨_, _, _, _, hh⟩
    · exact not_hitsAll_of_divisorsNonzero hos hd.1 h
    · exact Expr.not_hits_of_divisorsNonzero hos hd.2 hh
  | .project r es, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true, List.all_eq_true] at hd
    rcases h with h | ⟨_, _, _, _, e, he, hh⟩
    · exact not_hitsAll_of_divisorsNonzero hos hd.1 h
    · exact Expr.not_hits_of_divisorsNonzero hos (hd.2 e he) hh
  | .emit r _, hd, h | .fetch r _ _, hd, h | .orderBy r _, hd, h | .distinct r, hd, h
  | .unnest r _, hd, h => not_hitsAll_of_divisorsNonzero hos (r := r) hd h
  | .cross a b, hd, h | .unionAll a b, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true] at hd
    rcases h with h | h
    · exact not_hitsAll_of_divisorsNonzero hos hd.1 h
    · exact not_hitsAll_of_divisorsNonzero hos hd.2 h
  | .join a b _ on, hd, h | .semi a b _ on, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true] at hd
    rcases h with h | h | ⟨_, _, _, _, _, _, _, _, hh⟩
    · exact not_hitsAll_of_divisorsNonzero hos hd.1.1 h
    · exact not_hitsAll_of_divisorsNonzero hos hd.1.2 h
    · exact Expr.not_hits_of_divisorsNonzero hos hd.2 hh
  | .window r _ _ fns, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true, List.all_eq_true] at hd
    rcases h with h | ⟨_, _, m, hm, _, _, hh⟩
    · exact not_hitsAll_of_divisorsNonzero hos hd.1 h
    · exact InScope.false_of_agg hos (hd.2 m hm) hh
  | .aggregate r gs ms, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true, List.all_eq_true] at hd
    rcases h with h | ⟨_, _, ⟨_, _, e, he, hh⟩ | ⟨m, hm, _, _, hh⟩⟩
    · exact not_hitsAll_of_divisorsNonzero hos hd.1.1.1 h
    · rcases List.mem_append.mp he with he | he
      · exact Expr.not_hits_of_divisorsNonzero hos (hd.1.1.2 e he) hh
      · exact Expr.not_hits_of_divisorsNonzero hos (hd.1.2 e he) hh
    · exact InScope.false_of_agg hos (hd.2 m hm) hh

/-- `Rel.not_hitsAll_of_divisorsNonzero`, on the results a table `vt` allows. -/
theorem Rel.not_hitsAllI_of_divisorsNonzero {vt : ProfileTable} {cat : Catalog} {os : List String}
    (hos : ∀ o ∈ os, o = "on_division_by_zero") :
    ∀ {r : Rel}, r.divisorsNonzero = true → ¬r.HitsAllI vt cat os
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
    rcases h with h | ⟨_, _, m, hm, _, _, hh⟩
    · exact not_hitsAllI_of_divisorsNonzero hos hd.1 h
    · exact InScope.false_of_agg hos (hd.2 m hm) hh
  | .aggregate r gs ms, hd, h => by
    simp only [Rel.divisorsNonzero, Bool.and_eq_true, List.all_eq_true] at hd
    rcases h with h | ⟨_, _, ⟨_, _, e, he, hh⟩ | ⟨m, hm, _, _, hh⟩⟩
    · exact not_hitsAllI_of_divisorsNonzero hos hd.1.1.1 h
    · rcases List.mem_append.mp he with he | he
      · exact Expr.not_hits_of_divisorsNonzero hos (hd.1.1.2 e he) hh
      · exact Expr.not_hits_of_divisorsNonzero hos (hd.1.2 e he) hh
    · exact InScope.false_of_agg hos (hd.2 m hm) hh

end Substrait
