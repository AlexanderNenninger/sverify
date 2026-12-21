import SubstraitLean.ContractCheck
import Sverify.Analysis.Compose

/-!
# The preconditions, checked on the data by the request's own plans (#4641, T8)

`DataMeets R d` asks each table's rows to meet its preconditions
(`DataMeets.pre`). Each precondition is a column of one of the request's
precondition plans, a selection of conditions from one table (`Rel.colExprs`),
and the checker lists those plans in its report (`Request.inputChecks`, the
`--contract` answer's `input_checks`, D4 of ruling 482). A run of each plan on
the data whose every value is TRUE is a check of them:
`checked_requires_rows` gives `DataMeets.pre` from such runs. An empty list
discharges nothing, and the keys, ranges, row caps and foreign keys of
`DataMeets` stay premises of their own.
-/

namespace Substrait

/-- Every value of every row is TRUE (not FALSE, not NULL). -/
def AllTrue (out : Relation) : Prop := ∀ row ∈ out, ∀ v ∈ row, v.isTrue = true

/-- A selection of conditions reads its catalog only through the tables'
arities. -/
theorem Rel.colExprs_congr {cat cat' : Catalog} (h : ∀ t, (cat t).arity = (cat' t).arity)
    (r : Rel) : r.colExprs cat = r.colExprs cat' := by
  induction r <;> simp_all [Rel.colExprs]

variable [Boxes.Ambient]

/-- A selection of conditions allows its evaluation's rows, in any order. -/
theorem Rel.colExprs_allowed_perm {cat cat' : Catalog} :
    ∀ {r : Rel} {t : String} {cs : List Expr} {out : Relation},
      r.colExprs cat' = some (t, cs) → r.Allowed cat out → out.Perm (r.eval cat)
  | .read _, _, _, _, _, h => by simpa only [Rel.Allowed, Rel.eval] using h
  | .project r _, _, _, _, hc, h => by
      simp only [Rel.colExprs, Option.map_eq_some_iff] at hc
      obtain ⟨⟨_, _⟩, hr, -⟩ := hc
      simp only [Rel.Allowed] at h
      obtain ⟨i, hi, rfl⟩ := h
      simp only [Rel.eval]
      exact (colExprs_allowed_perm hr hi).map _
  | .emit r _, _, _, _, hc, h => by
      simp only [Rel.colExprs, Option.map_eq_some_iff] at hc
      obtain ⟨⟨_, _⟩, hr, -⟩ := hc
      simp only [Rel.Allowed] at h
      obtain ⟨i, hi, rfl⟩ := h
      simp only [Rel.eval]
      exact (colExprs_allowed_perm hr hi).map _
  | .values _ _, _, _, _, hc, _ | .filter _ _, _, _, _, hc, _ | .cross _ _, _, _, _, hc, _
  | .join _ _ _ _, _, _, _, hc, _ | .fetch _ _ _, _, _, _, hc, _
  | .unionAll _ _, _, _, _, hc, _ | .window _ _ _ _, _, _, _, hc, _
  | .semi _ _ _ _, _, _, _, hc, _ | .orderBy _ _, _, _, _, hc, _ | .distinct _, _, _, _, hc, _
  | .aggregate _ _ _, _, _, _, hc, _ | .unnest _ _, _, _, _, hc, _ => by
      simp [Rel.colExprs] at hc

/-- **A precondition plan passes exactly when its table meets its
conditions**: on a catalog with the arities the plan was read against, a
result the reference allows for a selection of conditions from table `t` has
every value TRUE exactly when every row of `t` meets every condition. -/
theorem Rel.colExprs_pass_iff {cat cat' : Catalog} (hcat : cat.WF)
    (har : ∀ t, (cat t).arity = (cat' t).arity) {r : Rel} {t : String} {cs : List Expr}
    (hr : r.colExprs cat' = some (t, cs)) {out : Relation} (h : r.Allowed cat out) :
    AllTrue out ↔ RowsSat cs (cat t).rows := by
  have hr' : r.colExprs cat = some (t, cs) := (Rel.colExprs_congr har r).trans hr
  have hp := (Rel.colExprs_allowed_perm hr h).trans (List.Perm.of_eq (Rel.colExprs_eval hcat hr'))
  unfold AllTrue RowsSat
  constructor
  · intro hall row hrow e he
    have hin : cs.map (·.eval row) ∈ out := hp.mem_iff.mpr (List.mem_map_of_mem hrow)
    exact hall _ hin _ (List.mem_map_of_mem he)
  · intro hsat row hrow v hv
    obtain ⟨row₀, hrow₀, rfl⟩ := List.mem_map.mp (hp.mem_iff.mp hrow)
    obtain ⟨e, he, rfl⟩ := List.mem_map.mp hv
    exact hsat row₀ hrow₀ e he

namespace ContractCheck

/-- **The checker's precondition plans check the preconditions** (D4, T8): on
data with the request's arities, where each plan `input_checks` lists has a
result the reference allows whose every value is TRUE, every table meets its
preconditions, `DataMeets.pre`. -/
theorem checked_requires_rows {R : Request} {data : Catalog} (hwf : data.WF)
    (har : ∀ t, (data t).arity = (R.cat t).arity)
    (hok : ∀ c ∈ R.inputChecks, ∃ p out, R.requires[c.1]? = some p ∧
      p.root.Allowed data out ∧ AllTrue out) :
    ∀ t, RowsSat (R.preOf t) (data t).rows := by
  intro t
  unfold RowsSat
  intro row hrow e he
  simp only [Request.preOf, List.mem_flatMap, List.mem_filter, beq_iff_eq] at he
  obtain ⟨⟨t', cs⟩, ⟨hpre, rfl⟩, he⟩ := he
  simp only [Request.pre, List.mem_reverse, List.mem_filterMap] at hpre
  obtain ⟨p, hp, hcol⟩ := hpre
  obtain ⟨i, hi⟩ := List.mem_iff_getElem?.mp hp
  have hc : (i, t', cs.length) ∈ R.inputChecks := by
    simp only [Request.inputChecks, List.mem_filterMap]
    exact ⟨(p, i), List.mem_zipIdx_iff_getElem?.mpr hi, by simp [hcol]⟩
  obtain ⟨p', out, hp', hal, hall⟩ := hok _ hc
  obtain rfl : p' = p := Option.some.inj (hp'.symm.trans hi)
  exact (Rel.colExprs_pass_iff hwf har hcol hal).mp hall row hrow e he

end ContractCheck

end Substrait

namespace Substrait.ContractCheck.Worked

open Lean (Json)

/-- `tests/contracts/int_division.json`: three precondition plans on `t`, one
condition each. -/
def intDivisionRequest : String := include_str "../tests/contracts/int_division.json"

/-- The report on `intDivisionRequest`, by the compiled checker. -/
def intDivisionReport : Except String Report :=
  letI : Boxes.Ambient := Boxes.Ambient.none
  Json.parse intDivisionRequest >>= check

-- The answer lists each precondition plan by its place in `requires`, its
-- table and its one column, as `input_checks`.
#guard match intDivisionReport with
  | .ok rep => rep.inputChecks == [(0, "t", 1), (1, "t", 1), (2, "t", 1)] &&
      ((rep.json.getObjVal? "input_checks").toOption.bind (·.getArr?.toOption)).map (·.size) ==
        some 3
  | .error _ => false

end Substrait.ContractCheck.Worked
