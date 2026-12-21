import SubstraitLean.ContractCheck
import Sverify.Analysis.Compose

/-!
# The preconditions, checked on the data by the request's own plans (#4641, T8)

`DataMeets R d` asks each table's rows to meet its preconditions
(`DataMeets.pre`). Each precondition is a column of one of the request's
precondition plans, a selection of conditions from one table (`Rel.colExprs`;
`Rel.colExprs_pass_iff`). The checker gives one check plan per table instead
(`Request.tableCheck`, D4 of ruling 482, amendments K and L): the table's read
with all its preconditions as columns, `preOf t`, in the checker's order, and
`indices`, the position in `requires` of each column's plan. A run of each
plan on the data whose every value is TRUE is a check of them:
`checked_requires_rows` gives `DataMeets.pre` from such runs. The keys,
ranges, row caps and foreign keys of `DataMeets` stay premises of their own.
-/

namespace Substrait

/-- Every value of every row is TRUE (not FALSE, not NULL). -/
def AllTrue (out : Relation) : Prop := ∀ row ∈ out, ∀ v ∈ row, v.isTrue = true

/-- Column `j` is TRUE (not FALSE, not NULL) on every row. -/
def ColTrue (j : Nat) (out : Relation) : Prop := ∀ row ∈ out, (row.getD j .null).isTrue = true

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

/-- A result that is, up to order, each row's conditions has every value
TRUE exactly when every row meets every condition. -/
theorem allTrue_iff_of_perm {cs : List Expr} {rows out : Relation}
    (hp : out.Perm (rows.map fun row => cs.map (·.eval row))) :
    AllTrue out ↔ RowsSat cs rows := by
  unfold AllTrue RowsSat
  constructor
  · intro hall row hrow e he
    have hin : cs.map (·.eval row) ∈ out := hp.mem_iff.mpr (List.mem_map_of_mem hrow)
    exact hall _ hin _ (List.mem_map_of_mem he)
  · intro hsat row hrow v hv
    obtain ⟨row₀, hrow₀, rfl⟩ := List.mem_map.mp (hp.mem_iff.mp hrow)
    obtain ⟨e, he, rfl⟩ := List.mem_map.mp hv
    exact hsat row₀ hrow₀ e he

/-- **A precondition plan passes exactly when its table meets its
conditions**: on a catalog with the arities the plan was read against, a
result the reference allows for a selection of conditions from table `t` has
every value TRUE exactly when every row of `t` meets every condition. -/
theorem Rel.colExprs_pass_iff {cat cat' : Catalog} (hcat : cat.WF)
    (har : ∀ t, (cat t).arity = (cat' t).arity) {r : Rel} {t : String} {cs : List Expr}
    (hr : r.colExprs cat' = some (t, cs)) {out : Relation} (h : r.Allowed cat out) :
    AllTrue out ↔ RowsSat cs (cat t).rows :=
  allTrue_iff_of_perm ((Rel.colExprs_allowed_perm hr h).trans
    (List.Perm.of_eq (Rel.colExprs_eval hcat ((Rel.colExprs_congr har r).trans hr))))

namespace ContractCheck

/-- A table's check plan allows, up to order, each row's preconditions. -/
theorem Request.tableCheck_allowed_perm {R : Request} {data : Catalog} (hwf : data.WF)
    (har : ∀ t, (data t).arity = (R.cat t).arity) {t : String} {out : Relation}
    (h : (R.tableCheck t).Allowed data out) :
    out.Perm ((data t).rows.map fun row => (R.preOf t).map (·.eval row)) := by
  simp only [Request.tableCheck, Rel.Allowed] at h
  obtain ⟨i, ⟨i₀, hi₀, rfl⟩, rfl⟩ := h
  rw [List.map_map]
  refine (hi₀.map _).trans (List.Perm.of_eq (List.map_congr_left fun row hrow => ?_))
  have hlen : row.length = (R.cat t).arity := (hwf t row hrow).trans (har t)
  simp only [Function.comp_def, List.map_map]
  apply List.ext_getElem (by simp)
  intro j _ h₂
  have hj : j < (R.preOf t).length := by simpa using h₂
  simp only [List.getElem_map, List.getElem_range]
  rw [← hlen, getD_append_right']
  simp [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem hj]

/-- **A table's check plan passes exactly when the table meets its
preconditions** (T8): on well-formed data with the request's arities, a result
the reference allows for `tableCheck t` has every value TRUE exactly when
every row of `t` meets every condition of `preOf t`. -/
theorem Request.tableCheck_pass_iff {R : Request} {data : Catalog} (hwf : data.WF)
    (har : ∀ t, (data t).arity = (R.cat t).arity) {t : String} {out : Relation}
    (h : (R.tableCheck t).Allowed data out) :
    AllTrue out ↔ RowsSat (R.preOf t) (data t).rows :=
  allTrue_iff_of_perm (Request.tableCheck_allowed_perm hwf har h)

/-- **The checker's precondition check plans check the preconditions** (D4,
T8): on data with the request's arities, where each table's plan that
`input_checks` lists has a result the reference allows whose every value is
TRUE, every table meets its preconditions, `DataMeets.pre`. -/
theorem checked_requires_rows {R : Request} {data : Catalog} (hwf : data.WF)
    (har : ∀ t, (data t).arity = (R.cat t).arity)
    (hok : ∀ c ∈ R.inputChecks, ∃ out, c.2.1.Allowed data out ∧ AllTrue out) :
    ∀ t, RowsSat (R.preOf t) (data t).rows := by
  intro t
  by_cases ht : t ∈ R.preTables
  · obtain ⟨out, hal, hall⟩ := hok (t, R.tableCheck t, R.preIndicesOf t) (List.mem_map_of_mem ht)
    exact (Request.tableCheck_pass_iff hwf har hal).mp hall
  · have hnil : R.preOf t = [] := by
      simp only [Request.preOf, List.flatMap_eq_nil_iff, List.mem_filter, beq_iff_eq, and_imp]
      intro x hx hxt
      exact absurd (List.mem_eraseDups.mpr (hxt ▸ List.mem_map_of_mem hx)) ht
    simp [hnil, RowsSat]

omit [Boxes.Ambient] in
/-- `input_checks` names, for each column of a table's plan, one position in
`requires`. -/
theorem Request.preIndicesOf_length (R : Request) (t : String) :
    (R.preIndicesOf t).length = (R.preOf t).length := by
  simp only [Request.preIndicesOf, Request.preOf, Request.pre]
  generalize R.preIdx = L
  induction L with
  | nil => rfl
  | cons x xs ih =>
    by_cases hx : x.2.1 = t <;> simp_all

/-- **One column of a table's check plan checks one condition** (#4641, amendment N):
column `j` of a result the reference allows for `tableCheck t` is TRUE on every row
exactly when every row of `t` meets the `j`-th condition of `preOf t`. -/
theorem Request.tableCheck_column_iff {R : Request} {data : Catalog} (hwf : data.WF)
    (har : ∀ t, (data t).arity = (R.cat t).arity) {t : String} {out : Relation}
    (h : (R.tableCheck t).Allowed data out) {j : Nat} (hj : j < (R.preOf t).length) :
    ColTrue j out ↔ RowsSat [(R.preOf t)[j]] (data t).rows := by
  have hp := Request.tableCheck_allowed_perm hwf har h
  unfold ColTrue RowsSat
  constructor
  · intro hc row hrow e he
    rw [List.mem_singleton] at he
    subst he
    simpa [List.getD_eq_getElem?_getD, hj] using
      hc _ (hp.mem_iff.mpr (List.mem_map_of_mem hrow))
  · intro hs row hrow
    obtain ⟨row₀, hrow₀, rfl⟩ := List.mem_map.mp (hp.mem_iff.mp hrow)
    simpa [List.getD_eq_getElem?_getD, hj] using hs row₀ hrow₀ _ (List.mem_singleton_self _)

omit [Boxes.Ambient] in
private theorem zip_map_const {α β : Type} (i : α) (cs : List β) :
    (cs.map fun _ => i).zip cs = cs.map (i, ·) := by
  induction cs <;> simp_all

omit [Boxes.Ambient] in
/-- `input_checks`' indices beside the conditions they index: each precondition plan
of `t`, its position in `requires` beside each of its conditions. -/
theorem Request.preIndicesOf_zip (R : Request) (t : String) :
    (R.preIndicesOf t).zip (R.preOf t) =
      (R.preIdx.filter (·.2.1 == t)).flatMap fun x => x.2.2.map (x.1, ·) := by
  simp only [Request.preIndicesOf, Request.preOf, Request.pre]
  generalize R.preIdx = L
  induction L with
  | nil => rfl
  | cons x xs ih =>
    by_cases hx : x.2.1 = t
    · simp_all [List.zip_append, zip_map_const]
    · simp_all

omit [Boxes.Ambient] in
/-- A precondition plan's entry is the plan at its position in `requires`. -/
theorem Request.mem_preIdx (R : Request) {i : Nat} {t : String} {cs : List Expr} :
    (i, t, cs) ∈ R.preIdx ↔
      ∃ p, R.requires[i]? = some p ∧ p.root.colExprs R.cat = some (t, cs) := by
  simp only [Request.preIdx, List.mem_reverse, List.mem_filterMap, Option.map_eq_some_iff,
    Prod.exists, List.mem_zipIdx_iff_getElem?]
  constructor
  · rintro ⟨p, i', hp, t', cs', hc, rfl, rfl, rfl⟩
    exact ⟨p, hp, hc⟩
  · rintro ⟨p, hp, hc⟩
    exact ⟨p, i, hp, t, cs, hc, by simp⟩

omit [Boxes.Ambient] in
/-- **Column `j` of a table's check plan is a condition of the plan at
`requires[indices[j]]`** (#4641, amendment N). -/
theorem Request.preIndicesOf_getElem (R : Request) (t : String) {j : Nat}
    (hj : j < (R.preOf t).length) :
    ∃ cs, ((R.preIndicesOf t)[j]'(by rw [R.preIndicesOf_length]; exact hj), t, cs) ∈ R.preIdx ∧
      (R.preOf t)[j] ∈ cs := by
  have hz : ((R.preIndicesOf t)[j]'(by rw [R.preIndicesOf_length]; exact hj), (R.preOf t)[j]) ∈
      (R.preIndicesOf t).zip (R.preOf t) := by
    rw [← List.getElem_zip (h := by simp [R.preIndicesOf_length, hj])]
    exact List.getElem_mem _
  rw [R.preIndicesOf_zip] at hz
  simp only [List.mem_flatMap, List.mem_filter, beq_iff_eq, List.mem_map, Prod.mk.injEq] at hz
  obtain ⟨x, ⟨hmem, hxt⟩, e, he, hi, he'⟩ := hz
  refine ⟨x.2.2, ?_, he' ▸ he⟩
  rw [← hi, ← hxt]
  exact hmem

/-- **A table's check plan checks each precondition plan by its index** (#4641,
amendment N): for the plan at `requires[i]`, which selects `cs` from `t`, the columns
of `tableCheck t` whose index is `i` are TRUE on every row exactly when every row of
`t` meets `cs`. So every condition of the plan stands under some column with its
index, and a reader that picks columns by index checks the plan it names. -/
theorem Request.tableCheck_requires_iff {R : Request} {data : Catalog} (hwf : data.WF)
    (har : ∀ t, (data t).arity = (R.cat t).arity) {t : String} {out : Relation}
    (h : (R.tableCheck t).Allowed data out) {i : Nat} {cs : List Expr}
    (hi : (i, t, cs) ∈ R.preIdx) :
    (∀ j, (R.preIndicesOf t)[j]? = some i → ColTrue j out) ↔ RowsSat cs (data t).rows := by
  constructor
  · intro hc row hrow e he
    have hz : (i, e) ∈ (R.preIndicesOf t).zip (R.preOf t) := by
      rw [R.preIndicesOf_zip]
      simp only [List.mem_flatMap, List.mem_filter, beq_iff_eq, List.mem_map]
      exact ⟨(i, t, cs), ⟨hi, rfl⟩, e, he, rfl⟩
    obtain ⟨j, hjz, hzj⟩ := List.mem_iff_getElem.mp hz
    rw [List.getElem_zip, Prod.mk.injEq] at hzj
    obtain ⟨hij, hej⟩ := hzj
    have hj : j < (R.preOf t).length := by simp at hjz; omega
    have hcol := (Request.tableCheck_column_iff hwf har h hj).mp
      (hc j ((List.getElem?_eq_getElem (by rw [R.preIndicesOf_length]; exact hj)).trans
        (congrArg some hij)))
    exact hcol row hrow e (by rw [List.mem_singleton]; exact hej.symm)
  · intro hs j hji
    have hj : j < (R.preOf t).length := by
      rw [← R.preIndicesOf_length]; exact (List.getElem?_eq_some_iff.mp hji).1
    obtain ⟨cs', hmem, he⟩ := R.preIndicesOf_getElem t hj
    rw [List.getElem?_eq_getElem (by rw [R.preIndicesOf_length]; exact hj), Option.some_inj]
      at hji
    rw [hji] at hmem
    obtain ⟨p, hp, hc⟩ := R.mem_preIdx.mp hi
    obtain ⟨p', hp', hc'⟩ := R.mem_preIdx.mp hmem
    rw [hp, Option.some_inj] at hp'
    subst hp'
    rw [hc, Option.some_inj, Prod.mk.injEq] at hc'
    obtain ⟨-, rfl⟩ := hc'
    refine (Request.tableCheck_column_iff hwf har h hj).mpr fun row hrow e he' => ?_
    rw [List.mem_singleton] at he'
    exact hs row hrow e (he' ▸ he)

end ContractCheck

end Substrait

namespace Substrait.ContractCheck.Worked

open Lean (Json)

/-- `tests/contracts/int_division.json`: three precondition plans on `t`
(`k, a, b, x, s`): `a` in [0, 1000], `b` in [1, 100], `x` in [0, 1]. -/
def intDivisionRequest : String := include_str "../tests/contracts/int_division.json"

/-- The request and the report on `intDivisionRequest`, by the compiled checker. -/
def checkedIntDivision : Except String (Request × Report) :=
  letI : Boxes.Ambient := Boxes.Ambient.none
  match Json.parse intDivisionRequest with
  | .ok j => do return (← parse j, ← check j)
  | .error e => .error e

/-- One row of `t` that meets the first precondition, breaks the second and
leaves the third NULL. -/
def oneRow : Catalog := fun t =>
  if t == "t" then ⟨5, [[.int 1, .int 5, .int 0, .null, .str "s"]]⟩ else ⟨0, []⟩

/-- The positions in `requires` whose own plan has a value that is not TRUE on
`oneRow`, and the columns of `t`'s check plan that have one. -/
def broken (R : Request) : List Nat × List Nat :=
  letI : Boxes.Ambient := Boxes.Ambient.none
  let notTrue (rows : Relation) (k : Nat) := rows.any fun row => !(row.getD k .null).isTrue
  (R.requires.zipIdx.filterMap fun (p, i) =>
      if (List.range (p.root.arity R.cat)).any (notTrue (p.root.eval oneRow)) then some i else none,
    (List.range (R.preOf "t").length).filter (notTrue ((R.tableCheck "t").eval oneRow)))

-- One check plan, for `t`, whose columns are the preconditions last first:
-- `indices` names the plan each column checks. The data breaks the second
-- and third preconditions; the check plan's broken columns are its first and
-- second, so a reading by position would name the wrong two, and a reading
-- through `indices` names the right ones (ruling 482 L, N4).
#guard match checkedIntDivision with
  | .ok (R, rep) =>
    let (direct, cols) := broken R
    R.inputChecks.map (·.1) == ["t"] && R.preIndicesOf "t" == [2, 1, 0] &&
      direct == [1, 2] && cols == [0, 1] &&
      (cols.map ((R.preIndicesOf "t").getD · 0)).mergeSort == direct &&
      (rep.inputChecks.getArr?.toOption.map (·.size)) == some 1
  | .error _ => false

end Substrait.ContractCheck.Worked
