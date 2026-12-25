import Sverify.Frontend.Bind

/-!
# Columns that are NULL by their form (#5630)

A NULL has no type of its own in the model, and a written plan must state one.
A `NULL` that stands beside another value is written with that value's type.
A column of nothing but `NULL`s had an integer's, so an engine that met it
beside the text `'007'` read the text as the number 7.

`Rel.nullCols` finds the columns that hold nothing but NULLs, by the form of
the plan: a bare `NULL`, a `CASE` whose branches are such, and what filters,
joins, unions, groupings, aggregates and windows make of such a column.
`Rel.fillNulls` replaces each reference to one that no other type was given by the
`NULL` itself, which the writer then types by its place (ruling 556). It computes
the plan's rows (`Rel.evalI_fillNulls`) and raises where the plan does
(`Rel.raises_fillNulls`).
-/

namespace Substrait

/-- Is column `i` marked in `ns`? -/
def nullIn (ns : List Bool) (i : Nat) : Bool := ns.getD i false

/-- The marks of the first `n` columns, unmarked where `ns` says nothing. -/
def marksTo (n : Nat) (ns : List Bool) : List Bool := (List.range n).map (nullIn ns)

/-- The columns `ns` marks are NULL in `row`. -/
def NullOn (ns : List Bool) (row : Row) : Prop :=
  ∀ i, nullIn ns i = true → row.getD i .null = .null

theorem nullIn_map_range {n i : Nat} {f : Nat → Bool}
    (h : nullIn ((List.range n).map f) i = true) : i < n ∧ f i = true := by
  simp only [nullIn, List.getD_eq_getElem?_getD, List.getElem?_map] at h
  by_cases hi : i < n
  · rw [List.getElem?_range hi] at h
    exact ⟨hi, by simpa using h⟩
  · rw [List.getElem?_eq_none (by simpa using hi)] at h
    simp at h

theorem nullIn_map {α : Type} {l : List α} {f : α → Bool} {i : Nat}
    (h : nullIn (l.map f) i = true) : ∃ a, l[i]? = some a ∧ f a = true := by
  simp only [nullIn, List.getD_eq_getElem?_getD, List.getElem?_map] at h
  cases ha : l[i]? with
  | none => simp [ha] at h
  | some a => exact ⟨a, rfl, by simpa [ha] using h⟩

theorem getD_map_null {α : Type} {l : List α} {f : α → Value} {i : Nat} {a : α}
    (h : l[i]? = some a) : (l.map f).getD i .null = f a := by
  simp [List.getD_eq_getElem?_getD, h]

/-- Rows side by side: a join's, or a projection's columns after its input's. -/
theorem NullOn.append {ns ms : List Bool} {x y : Row} (hx : NullOn ns x) (hy : NullOn ms y) :
    NullOn (marksTo x.length ns ++ ms) (x ++ y) := by
  intro i h
  have hl : (marksTo x.length ns).length = x.length := by simp [marksTo]
  by_cases hi : i < x.length
  · have h' : nullIn (marksTo x.length ns) i = true := by
      simpa only [nullIn, List.getD_eq_getElem?_getD,
        List.getElem?_append_left (show i < (marksTo x.length ns).length by omega)] using h
    have := hx i (nullIn_map_range h').2
    simpa only [List.getD_eq_getElem?_getD, List.getElem?_append_left hi] using this
  · have h' : nullIn ms (i - x.length) = true := by
      simpa only [nullIn, List.getD_eq_getElem?_getD,
        List.getElem?_append_right (show (marksTo x.length ns).length ≤ i by omega), hl] using h
    have := hy _ h'
    simpa only [List.getD_eq_getElem?_getD,
      List.getElem?_append_right (show x.length ≤ i by omega)] using this

/-- `e` is NULL on every row whose columns `ns` are NULL, by its form. -/
def Expr.nullForm (ns : List Bool) : Expr → Bool
  | .lit v => v == .null
  | .field i => nullIn ns i
  | .ifThen _ t e => t.nullForm ns && e.nullForm ns
  | _ => false

/-- A measure over such an expression: every aggregate but a count, and those of a
black box, gives NULL for no values (`AggFn.apply`). -/
def Measure.nullForm (ns : List Bool) (m : Measure) : Bool :=
  match m.fn with
  | .count | .bbox _ => false
  | _ => m.arg.nullForm ns

/-- A window function that reads such a column. -/
def WinFn.nullForm (ns : List Bool) : WinFn → Bool
  | .lag c _ d | .lead c _ d => nullIn ns c && d == .null
  | .firstValue c _ _ | .lastValue c _ _ | .nthValue c _ _ _ => nullIn ns c
  | .agg m _ _ => m.nullForm ns
  | _ => false

/-- **The columns of a plan that hold nothing but NULLs**, by its form. -/
def Rel.nullCols (cat : Catalog) : Rel → List Bool
  | .read _ | .values _ _ => []
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .semi r _ _ _ => r.nullCols cat
  | .project r es =>
    let ns := r.nullCols cat
    marksTo (r.arity cat) ns ++ es.map (·.nullForm ns)
  | .emit r m => let ns := r.nullCols cat; m.map (nullIn ns)
  | .cross a b | .join a b _ _ => marksTo (a.arity cat) (a.nullCols cat) ++ b.nullCols cat
  | .unionAll a b =>
    let nb := b.nullCols cat
    let na := a.nullCols cat
    (List.range na.length).map fun i => nullIn na i && nullIn nb i
  | .window r _ _ fns =>
    let ns := r.nullCols cat
    marksTo (r.arity cat) ns ++ fns.map (·.nullForm ns)
  | .aggregate r gs ms =>
    let ns := r.nullCols cat
    gs.map (·.nullForm ns) ++ ms.map (·.nullForm ns)
  | .unnest r c =>
    let ns := r.nullCols cat
    (List.range ns.length).map fun i => i != c && nullIn ns i

variable [Boxes.Ambient]

theorem Expr.eval_nullForm {I : Impl} {ns : List Bool} {row : Row} (h : NullOn ns row) :
    ∀ {e : Expr}, e.nullForm ns = true → e.eval row I = .null
  | .lit v, he => by simpa [nullForm, eval] using he
  | .field i, he => h i he
  | .ifThen c t e, he => by
    simp only [nullForm, Bool.and_eq_true] at he
    simp only [eval, eval_nullForm h he.1, eval_nullForm h he.2, ite_self]
  | .un _ _, he | .bin _ _ _, he | .hof _ _ _, he => by simp [nullForm] at he

theorem Measure.inputs_nullForm {I : Impl} {ns : List Bool} {rows : Relation} {m : Measure}
    (h : ∀ row ∈ rows, NullOn ns row) (hm : m.arg.nullForm ns = true) : m.inputs rows I = [] := by
  have hk : ∀ row ∈ m.kept rows I, row ∈ rows := by
    intro row hr
    unfold kept at hr
    split at hr
    · exact hr
    · exact (List.mem_filter.mp hr).1
  have hv : ((m.kept rows I).map fun row => m.arg.eval row I).filter (· != .null) = [] := by
    rw [List.filter_eq_nil_iff]
    intro v hv
    obtain ⟨row, hr, rfl⟩ := List.mem_map.mp hv
    simp [Expr.eval_nullForm (h row (hk row hr)) hm]
  have hd : distinctVals [] = [] := List.eq_nil_iff_forall_not_mem.mpr fun v hv => by
    simpa using canonReps_sub hv
  simp only [inputs, hv, hd, ite_self]

theorem Measure.eval_nullForm {I : Impl} {ns : List Bool} {rows : Relation} {m : Measure}
    (h : ∀ row ∈ rows, NullOn ns row) (hm : m.nullForm ns = true) : m.eval rows I = .null := by
  have hs : ∀ row ∈ rows.mergeSort (sortLe m.sort), NullOn ns row := fun row hr =>
    h row (List.mem_mergeSort.mp hr)
  unfold nullForm at hm
  cases hf : m.fn <;> simp only [hf, Bool.false_eq_true] at hm <;>
    simp only [eval, hf, inputs_nullForm h hm, inputs_nullForm hs hm] <;> rfl

theorem WinFn.valueIn_nullForm {ns : List Bool} {pb pa : List Row} {x : Row} {f : WinFn}
    (h : ∀ y ∈ pb ++ x :: pa, NullOn ns y) (hf : f.nullForm ns = true) :
    f.valueIn pb x pa = .null := by
  have col {c : Nat} (hc : nullIn ns c = true) {o : Option Row} (ho : ∀ y ∈ o, y ∈ pb ++ x :: pa) :
      o.elim Value.null (·.getD c .null) = .null := by
    cases o with
    | none => rfl
    | some y => exact h y (ho y rfl) c hc
  cases f <;> simp only [nullForm, Bool.false_eq_true, Bool.and_eq_true, beq_iff_eq] at hf
  case lag c k d =>
    obtain ⟨hc, rfl⟩ := hf
    refine col hc fun y hy => ?_
    have := List.mem_of_getElem? hy
    simp only [List.mem_cons, List.mem_reverse] at this
    rcases this with rfl | this <;> simp [*]
  case lead c k d =>
    obtain ⟨hc, rfl⟩ := hf
    refine col hc fun y hy => ?_
    exact List.mem_append_right _ (List.mem_of_getElem? hy)
  case firstValue c sort fr =>
    exact col hf fun y hy => Frame.mem_rows (List.mem_of_head? hy)
  case lastValue c sort fr =>
    exact col hf fun y hy => Frame.mem_rows (List.mem_of_getLast? hy)
  case nthValue c n sort fr =>
    exact col hf fun y hy => Frame.mem_rows (List.mem_of_getElem? hy)
  case agg m sort fr =>
    exact Measure.eval_nullForm (fun y hy => h y (Frame.mem_rows hy)) hf

omit [Boxes.Ambient] in
theorem NullOn.map {α : Type} {l : List α} {f : α → Bool} {g : α → Value}
    (h : ∀ a ∈ l, f a = true → g a = .null) : NullOn (l.map f) (l.map g) := by
  intro i hi
  obtain ⟨a, ha, hf⟩ := nullIn_map hi
  rw [getD_map_null ha]
  exact h a (List.mem_of_getElem? ha) hf

/-- **A column that is NULL by its form holds NULL in every row** the plan
computes, with any functions. -/
theorem Rel.nullCols_sound {I : Impl} {cat : Catalog} (hcat : cat.WF) :
    ∀ {r : Rel}, r.WF cat → ∀ row ∈ r.eval cat I, NullOn (r.nullCols cat) row
  | .read _, _, _, _ | .values _ _, _, _, _ => fun i h => by simp [nullCols, nullIn] at h
  | .filter r _, hwf, row, h | .semi r _ _ _, hwf, row, h => by
    simp only [eval, List.mem_filter] at h
    exact nullCols_sound hcat hwf.1 row h.1
  | .orderBy r _, hwf, row, h => by
    simp only [eval, List.mem_mergeSort] at h
    exact nullCols_sound hcat hwf.1 row h
  | .distinct r, hwf, row, h => by
    simp only [eval] at h
    replace h := canonReps_sub h
    exact nullCols_sound hcat (r := r) hwf row h
  | .fetch r off cnt, hwf, row, h => by
    simp only [eval] at h
    have := nullCols_sound (I := I) hcat (r := r) hwf
    split at h
    · exact this row (List.mem_of_mem_drop h)
    · exact this row (List.mem_of_mem_drop (List.mem_of_mem_take h))
  | .project r es, hwf, row, h => by
    simp only [eval, List.mem_map] at h
    obtain ⟨x, hx, rfl⟩ := h
    have hn := nullCols_sound hcat hwf.1 x hx
    simp only [nullCols, ← evalI_arity hcat hwf.1 x hx]
    exact hn.append (.map fun e _ he => Expr.eval_nullForm hn he)
  | .emit r m, hwf, row, h => by
    simp only [eval, List.mem_map] at h
    obtain ⟨x, hx, rfl⟩ := h
    have hn := nullCols_sound hcat hwf.1 x hx
    exact .map fun i _ hi => hn i hi
  | .cross a b, hwf, row, h => by
    simp only [eval, mem_crossRows] at h
    obtain ⟨x, hx, y, hy, rfl⟩ := h
    simp only [nullCols, ← evalI_arity hcat hwf.1 x hx]
    exact (nullCols_sound hcat hwf.1 x hx).append (nullCols_sound hcat hwf.2 y hy)
  | .join a b .inner _, hwf, row, h => by
    simp only [eval, List.mem_filter, mem_crossRows] at h
    obtain ⟨⟨x, hx, y, hy, rfl⟩, _⟩ := h
    simp only [nullCols, ← evalI_arity hcat hwf.1 x hx]
    exact (nullCols_sound hcat hwf.1 x hx).append (nullCols_sound hcat hwf.2.1 y hy)
  | .join a b .left on, hwf, row, h => by
    simp only [eval, List.mem_flatMap] at h
    obtain ⟨x, hx, h⟩ := h
    have hn := nullCols_sound hcat hwf.1 x hx
    simp only [nullCols, ← evalI_arity hcat hwf.1 x hx]
    unfold leftJoinRow at h
    simp only [] at h
    split at h
    · simp only [List.mem_singleton] at h
      subst h
      refine hn.append fun i _ => ?_
      simp only [List.getD_eq_getElem?_getD, List.getElem?_replicate]
      split <;> rfl
    · simp only [List.mem_filter, List.mem_map] at h
      obtain ⟨⟨y, hy, rfl⟩, _⟩ := h
      exact hn.append (nullCols_sound hcat hwf.2.1 y hy)
  | .unionAll a b, hwf, row, h => by
    simp only [eval, List.mem_append] at h
    intro i hi
    have hi := (nullIn_map_range hi).2
    simp only [Bool.and_eq_true] at hi
    rcases h with h | h
    · exact nullCols_sound hcat hwf.1 row h i hi.1
    · exact nullCols_sound hcat hwf.2.1 row h i hi.2
  | .window r part sort fns, hwf, row, h => by
    obtain ⟨b, x, a, he, hx, rfl⟩ := mem_windowEval h
    have hall : ∀ y ∈ b ++ x :: a, NullOn (r.nullCols cat) y := fun y hy =>
      nullCols_sound hcat hwf.1 y (List.mem_mergeSort.mp (he ▸ hy))
    simp only [nullCols, ← evalI_arity hcat hwf.1 x hx]
    refine (nullCols_sound hcat hwf.1 x hx).append (.map fun f _ hf => ?_)
    refine WinFn.valueIn_nullForm (fun y hy => hall y ?_) hf
    simp only [List.mem_append, List.mem_cons, List.mem_filter] at hy ⊢
    rcases hy with hy | hy | hy
    · exact .inl hy.1
    · exact .inr (.inl hy)
    · exact .inr (.inr hy.1)
  | .aggregate r gs ms, hwf, row, h => by
    have hr := nullCols_sound (I := I) hcat hwf.1
    have hms : ∀ grp : Relation, (∀ y ∈ grp, y ∈ r.eval cat I) →
        NullOn (ms.map (·.nullForm (r.nullCols cat))) (ms.map (·.eval grp I)) := fun grp hg =>
      .map fun m _ hm => Measure.eval_nullForm (fun y hy => hr y (hg y hy)) hm
    simp only [eval, aggregateEval] at h
    simp only [nullCols]
    split at h
    · rename_i hg
      simp only [List.mem_singleton] at h
      subst h
      rw [List.isEmpty_iff.mp hg]
      exact hms _ fun _ hy => hy
    · simp only [List.mem_map] at h
      obtain ⟨k, hk, rfl⟩ := h
      obtain ⟨x, hx, rfl⟩ := List.mem_map.mp (canonReps_sub hk)
      have hgs : NullOn (gs.map (·.nullForm (r.nullCols cat))) (groupKey gs x I) :=
        .map fun g _ hg => Expr.eval_nullForm (hr x hx) hg
      have := hgs.append (hms (groupRows gs (r.eval cat I) (groupKey gs x I) I)
        fun y hy => (List.mem_filter.mp hy).1)
      have hl : marksTo (groupKey gs x I).length (gs.map (·.nullForm (r.nullCols cat))) =
          gs.map (·.nullForm (r.nullCols cat)) := by
        apply List.ext_getElem (by simp [marksTo, groupKey])
        intro i h1 h2
        simp [marksTo, nullIn, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem h2]
      rwa [hl] at this
  | .unnest r c, hwf, row, h => by
    simp only [eval, List.mem_flatMap] at h
    obtain ⟨x, hx, h⟩ := h
    obtain ⟨_, v, _, _, rfl⟩ := mem_unnestRow h
    intro i hi
    have hi := (nullIn_map_range hi).2
    simp only [Bool.and_eq_true, bne_iff_ne, ne_eq] at hi
    have := nullCols_sound hcat hwf.1 x hx i hi.2
    simpa only [List.getD_eq_getElem?_getD, List.getElem?_set_ne (Ne.symm hi.1)] using this

/-! ## The rewrite -/

/-- The substitution of `NULL` for the columns among `n` that `ns` marks and whose kind
`ks` is an integer's or unknown: the front ends state a `NULL` without a type as an integer,
and the writer writes the unknown kind as one, so no type is lost. A column of another kind
keeps it. -/
def nullSubst (n : Nat) (ns : List Bool) (ks : List Kind) : List Expr :=
  (List.range n).map fun i =>
    if nullIn ns i && [Kind.int, .other].contains (ks.getD i .other) then .lit .null
    else .field i

/-- `e` over the columns of `r`, its references to such a NULL column (`nullSubst`) replaced by
`NULL`. A bare reference stays: it is the column, and the writer has its place there too. -/
def Rel.fill (cat : Catalog) (kinds : Rel → List Kind) (r : Rel) (e : Expr) : Expr :=
  match e with
  | .field i => .field i
  | e =>
    let ns := r.nullCols cat
    if ns.any id then e.subst (nullSubst (r.arity cat) ns (kinds r)) else e

/-- **Each reference to such a NULL column becomes the `NULL`**, in every condition,
projection, grouping and measure of the plan. A join's condition reads the columns of the
two sides' cross product. -/
def Rel.fillNulls (cat : Catalog) (kinds : Rel → List Kind) : Rel → Rel
  | .read t => .read t
  | .values n rows => .values n rows
  | .filter r c => .filter (r.fillNulls cat kinds) (r.fill cat kinds c)
  | .project r es => .project (r.fillNulls cat kinds) (es.map (r.fill cat kinds))
  | .emit r m => .emit (r.fillNulls cat kinds) m
  | .cross a b => .cross (a.fillNulls cat kinds) (b.fillNulls cat kinds)
  | .join a b ty on =>
    .join (a.fillNulls cat kinds) (b.fillNulls cat kinds) ty ((Rel.cross a b).fill cat kinds on)
  | .fetch r o c => .fetch (r.fillNulls cat kinds) o c
  | .unionAll a b => .unionAll (a.fillNulls cat kinds) (b.fillNulls cat kinds)
  | .window r part sort fns => .window (r.fillNulls cat kinds) part sort fns
  | .semi a b anti on =>
    .semi (a.fillNulls cat kinds) (b.fillNulls cat kinds) anti ((Rel.cross a b).fill cat kinds on)
  | .orderBy r keys => .orderBy (r.fillNulls cat kinds) keys
  | .distinct r => .distinct (r.fillNulls cat kinds)
  | .aggregate r gs ms => .aggregate (r.fillNulls cat kinds) (gs.map (r.fill cat kinds))
      (ms.map (Measure.mapExpr (r.fill cat kinds)))
  | .unnest r c => .unnest (r.fillNulls cat kinds) c

omit [Boxes.Ambient] in
/-- On a row whose marked columns are NULL, the substitution reads the row itself. -/
theorem nullSubst_evalP {p : Profile} {n : Nat} {ns : List Bool} {ks : List Kind} {row : Row}
    (hl : row.length = n) (h : NullOn ns row) (i : Nat) :
    ((nullSubst n ns ks).getD i (.lit .null)).evalP p row = .ok (row.getD i .null) := by
  simp only [nullSubst, List.getD_eq_getElem?_getD, List.getElem?_map]
  by_cases hi : i < n
  · simp only [List.getElem?_range hi, Option.map_some, Option.getD_some]
    split
    · rename_i hc
      simp only [Bool.and_eq_true] at hc
      simpa [Expr.evalP, List.getD_eq_getElem?_getD] using (h i hc.1).symm
    · simp [Expr.evalP, List.getD_eq_getElem?_getD]
  · rw [List.getElem?_eq_none (by simpa using hi), List.getElem?_eq_none (by omega)]
    rfl

theorem nullSubst_evalI {I : Impl} {n : Nat} {ns : List Bool} {ks : List Kind} {row : Row}
    (hl : row.length = n) (h : NullOn ns row) :
    (nullSubst n ns ks).map (·.eval row I) = row := by
  apply List.ext_getElem (by simp [nullSubst, hl])
  intro i h1 h2
  simp only [nullSubst, List.getElem_map, List.getElem_range]
  split
  · rename_i hc
    simp only [Bool.and_eq_true] at hc
    simpa [Expr.eval, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem h2] using
      (h i hc.1).symm
  · simp [Expr.eval, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem h2]

variable {kinds : Rel → List Kind} {cat : Catalog}

/-- The filled expression has the same value on the rows of the plan it reads. -/
theorem Rel.evalI_fill {I : Impl} (hcat : cat.WF) {r : Rel} (hwf : r.WF cat) {row : Row}
    (hr : row ∈ r.eval cat I) (e : Expr) : (r.fill cat kinds e).eval row I = e.eval row I := by
  unfold fill
  split
  · rfl
  · simp only []
    split
    · rw [Expr.evalI_subst,
        nullSubst_evalI (evalI_arity hcat hwf row hr) (nullCols_sound hcat hwf row hr)]
    · rfl

/-- It raises there where the expression does. -/
theorem Rel.raisesOn_fill {p : Profile} (hcat : cat.WF) {r : Rel} (hwf : r.WF cat) {row : Row}
    (hr : row ∈ r.eval cat p.impl) (e : Expr) :
    (r.fill cat kinds e).RaisesOn p row ↔ e.RaisesOn p row := by
  unfold fill
  split
  · rfl
  · simp only []
    split
    · simp only [Expr.RaisesOn, Expr.evalP_subst
        (nullSubst_evalP (evalI_arity hcat hwf row hr) (nullCols_sound hcat hwf row hr))]
    · rfl

omit [Boxes.Ambient] in
theorem Rel.arity_fillNulls : ∀ r : Rel, (r.fillNulls cat kinds).arity cat = r.arity cat
  | .read _ | .values _ _ | .emit _ _ => rfl
  | .aggregate _ _ _ => by simp [fillNulls, arity]
  | .project r _ | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _
  | .semi r _ _ _ | .window r _ _ _ | .unionAll r _ => by simp [fillNulls, arity, arity_fillNulls r]
  | .cross a b | .join a b _ _ => by simp [fillNulls, arity, arity_fillNulls a, arity_fillNulls b]

/-- **The rewrite computes the same rows**, with any functions: on every engine. -/
theorem Rel.evalI_fillNulls {I : Impl} (hcat : cat.WF) :
    ∀ {r : Rel}, r.WF cat → (r.fillNulls cat kinds).eval cat I = r.eval cat I
  | .read _, _ | .values _ _, _ => rfl
  | .filter r c, hwf => by
    simp only [fillNulls, eval, evalI_fillNulls hcat hwf.1]
    exact List.filter_congr fun row hr => by rw [evalI_fill hcat hwf.1 hr]
  | .project r es, hwf => by
    simp only [fillNulls, eval, evalI_fillNulls hcat hwf.1, List.map_map]
    exact List.map_congr_left fun row hr => congrArg (row ++ ·)
      (List.map_congr_left fun e _ => evalI_fill hcat hwf.1 hr e)
  | .emit r _, hwf | .orderBy r _, hwf | .unnest r _, hwf | .window r _ _ _, hwf => by
    simp only [fillNulls, eval, evalI_fillNulls hcat hwf.1]
  | .distinct r, hwf | .fetch r _ _, hwf => by
    simp only [fillNulls, eval, evalI_fillNulls hcat (r := r) hwf]
  | .cross a b, hwf => by
    simp only [fillNulls, eval, evalI_fillNulls hcat hwf.1, evalI_fillNulls hcat hwf.2]
  | .unionAll a b, hwf => by
    simp only [fillNulls, eval, evalI_fillNulls hcat hwf.1, evalI_fillNulls hcat hwf.2.1]
  | .join a b .inner on, hwf => by
    simp only [fillNulls, eval, evalI_fillNulls hcat hwf.1, evalI_fillNulls hcat hwf.2.1]
    exact List.filter_congr fun row hr => by
      rw [evalI_fill hcat (r := .cross a b) ⟨hwf.1, hwf.2.1⟩ (by simpa only [eval] using hr)]
  | .join a b .left on, hwf => by
    simp only [fillNulls, eval, evalI_fillNulls hcat hwf.1, evalI_fillNulls hcat hwf.2.1,
      arity_fillNulls]
    refine flatMap_congr fun x hx => ?_
    have : ((b.eval cat I).map (x ++ ·)).filter
          (fun row => (((Rel.cross a b).fill cat kinds on).eval row I).isTrue) =
        ((b.eval cat I).map (x ++ ·)).filter fun row => (on.eval row I).isTrue :=
      List.filter_congr fun row hr => by
        obtain ⟨y, hy, rfl⟩ := List.mem_map.mp hr
        rw [evalI_fill hcat (r := .cross a b) ⟨hwf.1, hwf.2.1⟩
          (by simpa only [eval] using mem_crossRows.mpr ⟨x, hx, y, hy, rfl⟩)]
    simp only [leftJoinRow, this]
  | .semi a b _ on, hwf => by
    simp only [fillNulls, eval, evalI_fillNulls hcat hwf.1, evalI_fillNulls hcat hwf.2.1]
    refine List.filter_congr fun x hx => ?_
    have : hasMatch ((Rel.cross a b).fill cat kinds on) (b.eval cat I) x I =
        hasMatch on (b.eval cat I) x I := by
      unfold hasMatch
      rw [Bool.eq_iff_iff, List.any_eq_true, List.any_eq_true]
      refine exists_congr fun y => and_congr_right fun hy => ?_
      rw [evalI_fill hcat (r := .cross a b) ⟨hwf.1, hwf.2.1⟩
        (by simpa only [eval] using mem_crossRows.mpr ⟨x, hx, y, hy, rfl⟩)]
    rw [this]
  | .aggregate r gs ms, hwf => by
    simp only [fillNulls, eval, evalI_fillNulls hcat hwf.1]
    exact aggregateEval_mapExpr fun row hr e _ => evalI_fill hcat hwf.1 hr e

/-- **The rewrite computes the same rows** in the reference. -/
theorem Rel.eval_fillNulls (hcat : cat.WF) {r : Rel} (hwf : r.WF cat) :
    (r.fillNulls cat kinds).eval cat = r.eval cat :=
  evalI_fillNulls hcat hwf

/-- **The rewrite raises exactly where the plan raises**, under any profile. -/
theorem Rel.raises_fillNulls {p : Profile} (hcat : cat.WF) :
    ∀ {r : Rel}, r.WF cat → ((r.fillNulls cat kinds).Raises p cat ↔ r.Raises p cat)
  | .read _, _ | .values _ _, _ => Iff.rfl
  | .filter r c, hwf => by
    simp only [fillNulls, Raises, raises_fillNulls hcat hwf.1, evalI_fillNulls hcat hwf.1]
    exact or_congr_right (exists_congr fun row => and_congr_right fun hr =>
      raisesOn_fill hcat hwf.1 hr c)
  | .project r es, hwf => by
    simp only [fillNulls, Raises, raises_fillNulls hcat hwf.1, evalI_fillNulls hcat hwf.1]
    refine or_congr_right (exists_congr fun row => and_congr_right fun hr => ?_)
    constructor
    · rintro ⟨_, h, hre⟩
      obtain ⟨e, he, rfl⟩ := List.mem_map.mp h
      exact ⟨e, he, (raisesOn_fill hcat hwf.1 hr e).mp hre⟩
    · rintro ⟨e, he, hre⟩
      exact ⟨_, List.mem_map_of_mem he, (raisesOn_fill hcat hwf.1 hr e).mpr hre⟩
  | .emit r _, hwf | .orderBy r _, hwf | .unnest r _, hwf | .window r _ _ _, hwf => by
    simp only [fillNulls, Raises, raises_fillNulls hcat hwf.1]
  | .distinct r, hwf | .fetch r _ _, hwf => by
    simp only [fillNulls, Raises, raises_fillNulls hcat (r := r) hwf]
  | .cross a b, hwf => by
    simp only [fillNulls, Raises, raises_fillNulls hcat hwf.1, raises_fillNulls hcat hwf.2]
  | .unionAll a b, hwf => by
    simp only [fillNulls, Raises, raises_fillNulls hcat hwf.1, raises_fillNulls hcat hwf.2.1]
  | .join a b _ on, hwf | .semi a b _ on, hwf => by
    simp only [fillNulls, Raises, raises_fillNulls hcat hwf.1, raises_fillNulls hcat hwf.2.1,
      evalI_fillNulls hcat hwf.1, evalI_fillNulls hcat hwf.2.1]
    refine or_congr_right (or_congr_right (exists_congr fun x => and_congr_right fun hx =>
      exists_congr fun y => and_congr_right fun hy => ?_))
    exact raisesOn_fill hcat (r := .cross a b) ⟨hwf.1, hwf.2.1⟩
      (by simpa only [eval] using mem_crossRows.mpr ⟨x, hx, y, hy, rfl⟩) on
  | .aggregate r gs ms, hwf => by
    simp only [fillNulls, Raises, raises_fillNulls hcat hwf.1, evalI_fillNulls hcat hwf.1]
    refine or_congr_right (exists_congr fun row => and_congr_right fun hr => ?_)
    have hv := fun e => evalI_fill (kinds := kinds) hcat hwf.1 hr e
    have hx := fun e => raisesOn_fill (kinds := kinds) (p := p) hcat hwf.1 hr e
    constructor
    · rintro ⟨e, he | ⟨m', hm', he⟩, hre⟩
      · obtain ⟨g, hg, rfl⟩ := List.mem_map.mp he
        exact ⟨g, .inl hg, (hx g).mp hre⟩
      · obtain ⟨m, hm, rfl⟩ := List.mem_map.mp hm'
        rcases he with he | ⟨rfl, hk⟩
        · obtain ⟨c, hc, rfl⟩ := Measure.mem_mapExpr_filter.mp he
          exact ⟨c, .inr ⟨m, hm, .inl hc⟩, (hx c).mp hre⟩
        · refine ⟨m.arg, .inr ⟨m, hm, .inr ⟨rfl, fun c hc => ?_⟩⟩, (hx m.arg).mp hre⟩
          rw [← hv c]
          exact hk _ (Measure.mem_mapExpr_filter.mpr ⟨c, hc, rfl⟩)
    · rintro ⟨e, he | ⟨m, hm, he⟩, hre⟩
      · exact ⟨_, .inl (List.mem_map_of_mem he), (hx e).mpr hre⟩
      · refine ⟨_, .inr ⟨_, List.mem_map_of_mem hm, ?_⟩, (hx e).mpr hre⟩
        rcases he with he | ⟨rfl, hk⟩
        · exact .inl (Measure.mem_mapExpr_filter.mpr ⟨e, he, rfl⟩)
        · refine .inr ⟨rfl, fun c' hc' => ?_⟩
          obtain ⟨c, hc, rfl⟩ := Measure.mem_mapExpr_filter.mp hc'
          rw [hv c]
          exact hk c hc

end Substrait
