import Sverify.Analysis.Semantic
import Sverify.Analysis.Refines

/-!
# Replaying a rewrite script (#2245, rulings 428 and 429)

An optimizer outside sverify (a search, an e-graph, an agent) proposes a
rewrite of a plan as a script: the rules it applied, each at a position in
the plan. The optimizer is untrusted. The checker replays the script here and
accepts its result only where every step applies, so the plan it accepts
refines the plan as written up to the order of rows (`Rel.replay_sound`), by
construction.

A step names a rule of `Rel.rule` (`Rule`): the rewrites that rest on facts
of the data, such as a join a foreign key removes or a `DISTINCT` on a key,
which plan equivalence (#958) does not know. A step applies where `Rel.rule`
returns that rule at that node (ruling 428, Q1: a rule an earlier one shadows
at the same node cannot be named). Its theorem is `Same` (`Rel.rule_sound`),
and the step asks that the rewritten subplan leave no choices (`Rel.detPlan`),
so it refines the subplan up to the order of rows (`Rel.refines_of_same`).

`Rel.replaceAt` carries a step's refinement up to the whole plan with the
operators' lemmas of `Refines.lean`. It refuses a step under a `FETCH` whose
input refines only up to the order of rows, and one in a left join's right
input whose arity changes.
-/

namespace Substrait

variable [Boxes.Ambient]

/-! ## A step at a position -/

/-- `q` refines `r` exactly (`true`) or up to the order of rows (`false`). -/
def Rel.RefinesAs (cat : Catalog) : Bool → Rel → Rel → Prop
  | true, q, r => q.Refines cat r
  | false, q, r => q.RefinesBag cat r

theorem Rel.RefinesAs.bag {cat : Catalog} {ex : Bool} {q r : Rel} (h : q.RefinesAs cat ex r) :
    q.RefinesBag cat r := by
  cases ex
  · exact h
  · exact Rel.Refines.bag h

/-- The input at position `i`: `0` for an operator's one input or a binary
operator's left one, `1` for the right one. -/
def Rel.child : Rel → Nat → Option Rel
  | .filter r _, 0 | .project r _, 0 | .emit r _, 0 | .fetch r _ _, 0
  | .window r _ _ _, 0 | .orderBy r _, 0 | .distinct r, 0 | .unnest r _, 0
  | .aggregate r _ _, 0 => some r
  | .cross a _, 0 | .join a _ _ _, 0 | .unionAll a _, 0 | .semi a _ _ _, 0 => some a
  | .cross _ b, 1 | .join _ b _ _, 1 | .unionAll _ b, 1 | .semi _ b _ _, 1 => some b
  | _, _ => none

/-- The plan with its input at position `i` replaced by `q`. -/
def Rel.withChild : Rel → Nat → Rel → Rel
  | .filter _ c, 0, q => .filter q c
  | .project _ es, 0, q => .project q es
  | .emit _ m, 0, q => .emit q m
  | .fetch _ off cnt, 0, q => .fetch q off cnt
  | .window _ part sort fns, 0, q => .window q part sort fns
  | .orderBy _ keys, 0, q => .orderBy q keys
  | .distinct _, 0, q => .distinct q
  | .unnest _ c, 0, q => .unnest q c
  | .aggregate _ gs ms, 0, q => .aggregate q gs ms
  | .cross _ b, 0, q => .cross q b
  | .join _ b ty on, 0, q => .join q b ty on
  | .unionAll _ b, 0, q => .unionAll q b
  | .semi _ b anti on, 0, q => .semi q b anti on
  | .cross a _, 1, q => .cross a q
  | .join a _ ty on, 1, q => .join a q ty on
  | .unionAll a _, 1, q => .unionAll a q
  | .semi a _ anti on, 1, q => .semi a q anti on
  | r, _, _ => r

/-- How a refinement of the input at position `i` climbs past the operator:
exact (`some true`), up to the order of rows (`some false`), or not at all
(`none`). `ex` says whether the input's refinement is exact and `q` is the new
input. `FILTER`, `PROJECT` and `EMIT` keep the input's kind, `FETCH` needs an
exact one, a left join's right input keeps its arity, and every other
operator makes it exact (`Refines.lean`). -/
def Rel.climb (cat : Catalog) : Rel → Nat → Bool → Rel → Option Bool
  | .filter _ _, 0, ex, _ | .project _ _, 0, ex, _ | .emit _ _, 0, ex, _ => some ex
  | .fetch _ _ _, 0, ex, _ => if ex then some true else none
  | .join _ b .left _, 1, _, q => if q.arity cat = b.arity cat then some true else none
  | _, _, _, _ => some true

theorem Rel.climb_sound {cat : Catalog} {r c q : Rel} {i : Nat} {ex ex' : Bool}
    (hc : r.child i = some c) (hq : q.RefinesAs cat ex c) (h : r.climb cat i ex q = some ex') :
    (r.withChild i q).RefinesAs cat ex' r := by
  have refl : ∀ x : Rel, x.RefinesBag cat x := fun x => Rel.RefinesUpTo.refl .default cat x
  cases r with
  | read t => simp [Rel.child] at hc
  | values n rows => simp [Rel.child] at hc
  | filter r0 c' =>
    rcases i with _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      cases ex
      · exact Rel.RefinesBag.filter hq c'
      · exact Rel.Refines.filter hq c'
    · simp [Rel.child] at hc
  | project r0 es =>
    rcases i with _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      cases ex
      · exact Rel.RefinesBag.project hq es
      · exact Rel.Refines.project hq es
    · simp [Rel.child] at hc
  | emit r0 m =>
    rcases i with _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      cases ex
      · exact Rel.RefinesBag.emit hq m
      · exact Rel.Refines.emit hq m
    · simp [Rel.child] at hc
  | fetch r0 off cnt =>
    rcases i with _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      cases ex
      · simp [Rel.climb] at h
      · simp only [Rel.climb, ite_true, Option.some.injEq] at h; subst h
        exact Rel.Refines.fetch hq off cnt
    · simp [Rel.child] at hc
  | window r0 part sort fns =>
    rcases i with _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      exact Rel.RefinesBag.window hq.bag part sort fns
    · simp [Rel.child] at hc
  | orderBy r0 keys =>
    rcases i with _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      exact Rel.RefinesBag.orderBy hq.bag keys
    · simp [Rel.child] at hc
  | distinct r0 =>
    rcases i with _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      exact Rel.RefinesBag.distinct hq.bag
    · simp [Rel.child] at hc
  | unnest r0 c' =>
    rcases i with _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      exact Rel.RefinesBag.unnest hq.bag c'
    · simp [Rel.child] at hc
  | aggregate r0 gs ms =>
    rcases i with _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      exact Rel.RefinesBag.aggregate hq.bag gs ms
    · simp [Rel.child] at hc
  | cross a b =>
    rcases i with _ | _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      exact Rel.RefinesBag.cross hq.bag (refl b)
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      exact Rel.RefinesBag.cross (refl a) hq.bag
    · simp [Rel.child] at hc
  | unionAll a b =>
    rcases i with _ | _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      exact Rel.RefinesBag.unionAll hq.bag (refl b)
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      exact Rel.RefinesBag.unionAll (refl a) hq.bag
    · simp [Rel.child] at hc
  | semi a b anti on =>
    rcases i with _ | _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      exact Rel.RefinesBag.semi hq.bag (refl b) anti on
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      exact Rel.RefinesBag.semi (refl a) hq.bag anti on
    · simp [Rel.child] at hc
  | join a b ty on =>
    rcases i with _ | _ | i
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      simp only [Rel.climb, Option.some.injEq] at h; subst h
      exact Rel.RefinesBag.join hq.bag (refl b) (fun _ => rfl) on
    · simp only [Rel.child, Option.some.injEq] at hc; subst hc
      cases ty with
      | inner =>
        simp only [Rel.climb, Option.some.injEq] at h; subst h
        exact Rel.RefinesBag.join (ty := .inner) (refl a) hq.bag (fun h => JoinType.noConfusion h) on
      | left =>
        simp only [Rel.climb] at h
        split at h
        · rename_i har
          simp only [Option.some.injEq] at h; subst h
          exact Rel.RefinesBag.join (ty := .left) (refl a) hq.bag (fun _ => har) on
        · cases h
    · simp [Rel.child] at hc

def Rel.replaceAt (cat : Catalog) (f : Rel → Option Rel) : Rel → List Nat → Option (Rel × Bool)
  | r, [] => (f r).map (·, false)
  | r, i :: path =>
    match r.child i with
    | none => none
    | some c => match c.replaceAt cat f path with
      | none => none
      | some (q, ex) => (r.climb cat i ex q).map (r.withChild i q, ·)

theorem Rel.replaceAt_sound {cat : Catalog} {f : Rel → Option Rel}
    (hf : ∀ {r q}, f r = some q → q.RefinesBag cat r) :
    ∀ {path : List Nat} {r q : Rel} {ex : Bool}, r.replaceAt cat f path = some (q, ex) →
      q.RefinesAs cat ex r
  | [], r, q, ex, h => by
    simp only [Rel.replaceAt, Option.map_eq_some_iff, Prod.mk.injEq] at h
    obtain ⟨q', hq', rfl, rfl⟩ := h
    exact hf hq'
  | i :: path, r, q, ex, h => by
    simp only [Rel.replaceAt] at h
    split at h
    · cases h
    · rename_i c hc
      split at h
      · cases h
      · rename_i q' ex' hrep
        simp only [Option.map_eq_some_iff, Prod.mk.injEq] at h
        obtain ⟨ex'', hcl, rfl, rfl⟩ := h
        exact Rel.climb_sound hc (Rel.replaceAt_sound hf hrep) hcl

/-! ## Scripts -/

/-- A step of a script: a rule (`Rule`) at a position, the path from the root
in `Rel.child` positions. -/
structure ScriptStep where
  path : List Nat
  rule : Rule

/-- Apply the rule `n` at the root of `r`: where `r` is well-formed, `Rel.rule`
returns `n` at it, and the rewritten subplan leaves no choices. -/
def Rule.applyAt (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (R : ForeignKeys) (n : Rule) (r : Rel) : Option Rel :=
  if r.checkWF cat then
    match r.rule cat A F K R with
    | some (n', s) => if n' = n ∧ s.detPlan cat A F K = true then some s else none
    | none => none
  else none

/-- **Replay a script**: each step at its position, in order. `none` where a
step does not apply. -/
def Rel.replay (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (R : ForeignKeys) : List ScriptStep → Rel → Option Rel
  | [], r => some r
  | st :: sc, r =>
    match r.replaceAt cat (st.rule.applyAt cat A F K R) st.path with
    | some (s, _) => Rel.replay cat A F K R sc s
    | none => none

section
variable {cat : Catalog} (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
  (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
  (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
  (hK : K.Hold cat) {R : ForeignKeys} (hR : R.Hold cat)
include hcat hA hF hK hR

/-- A step refines the subplan it applies to, up to the order of rows. -/
theorem Rule.applyAt_sound {n : Rule} {r s : Rel} (h : n.applyAt cat A F K R r = some s) :
    s.RefinesBag cat r := by
  unfold Rule.applyAt at h
  split at h
  · rename_i hwf
    split at h
    · rename_i n' s' hrule
      split at h
      · rename_i hd
        cases h
        exact Rel.refines_of_same hcat hA hF hK
          (Rel.rule_sound hcat hA hF hK hR (Rel.checkWF_iff.1 hwf) hrule) hd.2
      · cases h
    · cases h
  · cases h

/-- **A replayed script refines the plan** up to the order of rows, on every
catalog that meets the preconditions: whatever an optimizer proposes, the plan
the checker accepts is a result the plan as written allows, rows in any
order. -/
theorem Rel.replay_sound {sc : List ScriptStep} {r s : Rel}
    (h : r.replay cat A F K R sc = some s) : s.RefinesBag cat r := by
  induction sc generalizing r with
  | nil =>
    simp only [Rel.replay, Option.some.injEq] at h
    subst h
    exact Rel.RefinesUpTo.refl .default cat r
  | cons st sc ih =>
    simp only [Rel.replay] at h
    split at h
    · rename_i s' ex hrep
      exact (ih h).trans (Rel.replaceAt_sound
        (fun hq => Rule.applyAt_sound hcat hA hF hK hR hq) hrep).bag
    · cases h

end

end Substrait
