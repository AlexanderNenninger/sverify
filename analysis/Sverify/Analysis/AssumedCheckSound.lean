import Sverify.Analysis.AssumedCheck

/-!
# The check of the assumed issues is sound at expression sites and `SUM`s (#4020, #3811)

Where the check of an overflow to `±∞` passes, no such overflow occurs at an
expression site of the plan: a filter, a projection, a join condition, or an
aggregate's grouping expression, argument or filter (`assumedCheck_sound`).
Where the check of a `SUM` passes, no aggregate's `SUM` of that argument leaves
its type (`Rel.assumedSites_of_sumWraps`).

* `Rel.ExprIssue`: the clauses of `Rel.HasIssue` an expression raises, through
  every operator. A window has none of its own; its input's count.
* `Rel.ExprIssue.hasIssue` and `Rel.HasIssue.exprIssue`: `ExprIssue` is
  `HasIssue` for an overflow to `±∞` whose expression is no measure's argument
  (`Rel.aggArgs`, ruling 444, amendment C).
* `Rel.assumedSites_of_exprIssue`: such an issue has a site whose flag holds
  on one of the site's rows (`Expr.assumedFlag_of_issue`).
* `assumedCheck_sound`: that site's verdict is `1`, so a check whose values
  are never `1` rules the issue out.
* `Measure.wide_sum`: the check's widened `SUM` adds the plan's own unscaled
  integers. A decimal cast keeps them (`UnFn.apply`), whether or not they fit
  its digits. So `Measure.sumOutE` holds on a group whose `SUM` leaves its
  type (`Measure.sumSite`).

* `Measure.winSite`: the same for a window's `SUM`, where the order of tied rows leaves each
  frame's rows as they are (`Rel.framesFixedAt`): a whole partition, a `RANGE` frame, or a key of
  the input in the partition and sort columns.

Not proved here, and named: an aggregate's or a window's own `±∞`
(`Measure.infCheck`, the frames), a window's `SUM` over other frames, and a `SUM(DISTINCT x)` of
anything but a decimal (`Rel.sumCovered`): the check sums an integer as a
decimal, where `DISTINCT` might merge values the plan keeps apart. For `SUM(x * y)`, the issue
`(.infinite, x * y)` is both the row's overflow and the sum's. `assumedCheck_sound` covers the
row's, and the bridge `Rel.HasIssue.exprIssue` says nothing there, as `x * y` is a measure's
argument.

A running `ROWS` frame over tied rows shows why the others stay out: another order of the ties
gives a frame other rows. The check sees the frames of the order it runs in, and the run's own
`sumWraps` guard (on Spark, ANSI) stops an overflow under another.

The check speaks of the reference evaluator's choices: `assumedCheck_sound`'s
`hpass` is about `q.eval cat`, and its conclusion about `r`'s own evaluation.
Where the plan leaves rows open below a site (a `FETCH` without a total order,
a pick, a window over ties), an engine's run of the check and its run of the
plan choose apart, and the check may pass on rows the run does not keep
(#4261, ruling 463). The run's guard against `±∞` still stops an overflow in a
value the run reads; it does not see one in a value nothing reads, which an
engine skips. `SELECT y FROM (SELECT x * x AS z, y FROM (SELECT * FROM t LIMIT 1))`
over `(1e308, 7)` and `(1.0, 5)` is such a plan: the multiplication is above the `LIMIT`,
so the check sees only the row its own run of the `LIMIT` keeps, and the reference
allows `[5]` only.
So a run refuses such a check on a runner whose rows are open
(`Report._refuse_open_rows`), as it does the margin check, below a `FETCH` or a
pick. A window over ties leaves the rows a site evaluates the same under every
tie order, and only values on tied rows differ: the gap is a value nothing reads
that overflows under one tie order alone, a stated limit, and the run warns
(ruling 463, amendment A).
-/

namespace Substrait

variable [Boxes.Ambient]

/-- **The issues an expression site raises**: `Rel.HasIssue`'s filter,
projection, join-condition and aggregate clauses for the expressions they
evaluate, without its measure clauses. -/
def Rel.ExprIssue (cat : Catalog) : Bool → Rel → Issue × Expr → Prop
  | _, .read _, _ | _, .values _ _, _ => False
  | _, .filter r c, p => r.ExprIssue cat true p ∨ ∃ row ∈ (r.loose cat).eval cat, p ∈ c.issues row
  | u, .project r es, p => r.ExprIssue cat u p ∨
      ∃ row ∈ (if u then r.loose cat else r).eval cat, ∃ e ∈ es, p ∈ e.issues row
  | u, .emit r _, p | u, .fetch r _ _, p | u, .orderBy r _, p
  | u, .distinct r, p | u, .unnest r _, p | u, .window r _ _ _, p => r.ExprIssue cat u p
  | u, .cross a b, p | u, .unionAll a b, p => a.ExprIssue cat u p ∨ b.ExprIssue cat u p
  | _, .join a b _ on, p | _, .semi a b _ on, p => a.ExprIssue cat true p ∨ b.ExprIssue cat true p ∨
      ∃ x ∈ (a.loose cat).eval cat, ∃ y ∈ (b.loose cat).eval cat, p ∈ on.issues (x ++ y)
  | u, .aggregate r gs ms, p => r.ExprIssue cat u p ∨
      ∃ row ∈ (if u then r.loose cat else r).eval cat, ∃ e ∈ gs ++ ms.flatMap Measure.exprs,
        p ∈ e.issues row

/-- An expression site's issue is an issue. -/
theorem Rel.ExprIssue.hasIssue {cat : Catalog} {u : Bool} {r : Rel} {p : Issue × Expr}
    (h : r.ExprIssue cat u p) : r.HasIssue cat u p := by
  induction r generalizing u <;> simp only [Rel.ExprIssue, Rel.HasIssue] at h ⊢
  case filter ih => exact h.imp (ih (u := true)) id
  case project ih => exact h.imp (ih (u := _)) id
  case emit ih | fetch ih | orderBy ih | distinct ih | unnest ih => exact ih (u := _) h
  case window ih => exact .inl (ih (u := _) h)
  case cross iha ihb | unionAll iha ihb => exact h.imp (iha (u := _)) (ihb (u := _))
  case join iha ihb | semi iha ihb => exact h.imp (iha (u := true)) (Or.imp (ihb (u := true)) id)
  case aggregate ih => exact h.imp (ih (u := _)) .inl

/-- **The bridge**: an overflow to `±∞` whose expression is no measure's
argument is an expression site's issue. A measure clause of `Rel.HasIssue`
names a measure's argument, or an issue other than `.infinite`. -/
theorem Rel.HasIssue.exprIssue {cat : Catalog} {u : Bool} {r : Rel} {p : Issue × Expr}
    (h : r.HasIssue cat u p) (hp : p.1 = .infinite) (ha : p.2 ∉ r.aggArgs) :
    r.ExprIssue cat u p := by
  induction r generalizing u <;>
    simp only [Rel.ExprIssue, Rel.HasIssue, Rel.aggArgs, List.mem_append, not_or, List.mem_map]
      at h ha ⊢
  case filter ih => exact h.imp (fun h => ih (u := true) h ha) id
  case project ih => exact h.imp (fun h => ih (u := _) h ha) id
  case emit ih | fetch ih | orderBy ih | distinct ih | unnest ih => exact ih (u := _) h ha
  case window ih =>
    rcases h with h | h
    · exact ih (u := _) h ha.1
    · obtain ⟨m, hm, _, -, ⟨-, hpe, -⟩ | ⟨hpe, -⟩ | ⟨hpe, -⟩⟩ := h.rows
      · rw [hpe] at hp; cases hp
      · rw [hpe] at hp; cases hp
      · exact (ha.2 ⟨m, hm, by rw [hpe]⟩).elim
  case cross iha ihb | unionAll iha ihb =>
    exact h.imp (fun h => iha (u := _) h ha.1) (fun h => ihb (u := _) h ha.2)
  case join iha ihb | semi iha ihb =>
    exact h.imp (fun h => iha (u := true) h ha.1) (Or.imp (fun h => ihb (u := true) h ha.2) id)
  case aggregate ih =>
    rcases h with h | h | ⟨_, _, _, hpe, _⟩ | ⟨_, _, hpe, _⟩ | ⟨m, hm, hpe, _⟩
    · exact .inl (ih (u := _) h ha.1)
    · exact .inr h
    · rw [hpe] at hp; cases hp
    · rw [hpe] at hp; cases hp
    · exact (ha.2 ⟨m, hm, by rw [hpe]⟩).elim

/-! ## Sites -/

/-- Folding the flags of `es` onto `acc` gives a flag that holds where `acc`
or one of theirs does. -/
theorem foldl_orFlag {p : Issue × Expr} {row : Row} :
    ∀ (es : List Expr) (acc : Option Expr),
      ((∃ g, acc = some g ∧ (g.eval row).isTrue = true) ∨
        ∃ e ∈ es, ∃ g, e.assumedFlag p = some g ∧ (g.eval row).isTrue = true) →
      ∃ f, es.foldl (fun acc e => orFlag acc (e.assumedFlag p)) acc = some f ∧
        (f.eval row).isTrue = true
  | [], _, .inl h => h
  | [], _, .inr ⟨_, he, _⟩ => by simp at he
  | e :: es, acc, h => by
    rw [List.foldl_cons]
    apply foldl_orFlag es
    rcases h with ⟨g, hg, ht⟩ | ⟨e', he', g, hg, ht⟩
    · exact .inl (orFlag_left hg ht)
    · rcases List.mem_cons.mp he' with rfl | he'
      · exact .inl (orFlag_right hg ht)
      · exact .inr ⟨e', he', g, hg, ht⟩

/-- An expression whose flag holds on a row of `r` gives `exprSite` a site on
`r` whose flag holds there. -/
theorem mem_exprSite {p : Issue × Expr} {r : Rel} {es : List Expr} {e : Expr} (he : e ∈ es)
    {row : Row} {g : Expr} (hg : e.assumedFlag p = some g) (ht : (g.eval row).isTrue = true) :
    ∃ f, (r, f) ∈ exprSite p r es ∧ (f.eval row).isTrue = true := by
  obtain ⟨f, hf, hft⟩ := foldl_orFlag es none (.inr ⟨e, he, g, hg, ht⟩)
  exact ⟨f, by simp [exprSite, hf], hft⟩

/-- **An expression site's overflow has a site whose flag holds** on one of
the site's rows. -/
theorem Rel.assumedSites_of_exprIssue {cat : Catalog} {p : Issue × Expr} (hp : p.1 = .infinite)
    {u : Bool} {r : Rel} (h : r.ExprIssue cat u p) :
    ∃ s ∈ r.assumedSites cat p u, ∃ row ∈ s.1.eval cat, (s.2.eval row).isTrue = true := by
  induction r generalizing u <;> simp only [Rel.ExprIssue] at h
  case filter r c ih =>
    rcases h with h | ⟨row, hrow, hi⟩
    · obtain ⟨s, hs, hrest⟩ := ih (u := true) h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨g, hg, ht⟩ := Expr.assumedFlag_of_issue hp c hi
      obtain ⟨f, hf, hft⟩ := mem_exprSite (r := r.loose cat) (List.mem_singleton_self c) hg ht
      exact ⟨(r.loose cat, f), by simp [Rel.assumedSites, hf], row, hrow, hft⟩
  case project r es ih =>
    rcases h with h | ⟨row, hrow, e, he, hi⟩
    · obtain ⟨s, hs, hrest⟩ := ih (u := _) h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨g, hg, ht⟩ := Expr.assumedFlag_of_issue hp e hi
      obtain ⟨f, hf, hft⟩ := mem_exprSite (r := if u then r.loose cat else r) he hg ht
      exact ⟨((if u then r.loose cat else r), f),
        by simp only [Rel.assumedSites, List.mem_append]; exact .inr hf, row, hrow, hft⟩
  case emit ih | fetch ih | orderBy ih | distinct ih | unnest ih | window ih =>
    obtain ⟨s, hs, hrest⟩ := ih (u := _) h
    exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
  case cross iha ihb | unionAll iha ihb =>
    rcases h with h | h
    · obtain ⟨s, hs, hrest⟩ := iha (u := _) h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨s, hs, hrest⟩ := ihb (u := _) h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
  case join a b _ on iha ihb | semi a b _ on iha ihb =>
    rcases h with h | h | ⟨x, hx, y, hy, hi⟩
    · obtain ⟨s, hs, hrest⟩ := iha (u := true) h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨s, hs, hrest⟩ := ihb (u := true) h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨g, hg, ht⟩ := Expr.assumedFlag_of_issue hp on hi
      obtain ⟨f, hf, hft⟩ :=
        mem_exprSite (r := .cross (a.loose cat) (b.loose cat)) (List.mem_singleton_self on) hg ht
      exact ⟨(.cross (a.loose cat) (b.loose cat), f),
        by simp only [Rel.assumedSites, List.mem_append]; exact .inr hf, x ++ y,
        by simp only [Rel.eval]; exact mem_crossRows.mpr ⟨x, hx, y, hy, rfl⟩, hft⟩
  case aggregate r _ _ ih =>
    rcases h with h | ⟨row, hrow, e, he, hi⟩
    · obtain ⟨s, hs, hrest⟩ := ih (u := _) h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨g, hg, ht⟩ := Expr.assumedFlag_of_issue hp e hi
      obtain ⟨f, hf, hft⟩ := mem_exprSite (r := if u then r.loose cat else r) he hg ht
      exact ⟨((if u then r.loose cat else r), f),
        by simp only [Rel.assumedSites, List.mem_append]; exact .inl (.inr hf), row, hrow, hft⟩

/-! ## A `SUM`'s site

`Measure.wide` casts the argument to a decimal, and a decimal cast keeps the
unscaled integer (`UnFn.apply`), so the widened `SUM` is the plan's own, as a
decimal of a known scale. -/

omit [Boxes.Ambient] in
/-- The widened argument is a decimal cast at the argument's scale. -/
theorem Measure.wide_arg (m : Measure) :
    ∃ p x, m.wide.arg = .un (.decimal p m.unscaledArg.1) x := by
  unfold Measure.wide
  split
  · exact ⟨38, _, rfl⟩
  next h =>
    unfold Measure.widens Measure.sumDigits at h
    unfold Measure.unscaledArg
    split at h
    next q hq =>
      split at hq
      next p sc x harg => exact ⟨p, x, by rw [harg]⟩
      · cases hq
    · simp at h

/-- The widened argument has the argument's unscaled integer on every row. -/
theorem Measure.wide_unscaled (m : Measure) (row : Row) :
    (m.wide.arg.eval row).unscaled? = (m.arg.eval row).unscaled? := by
  unfold Measure.wide
  split
  · simp only [Measure.unscaledArg]
    split
    next p sc x harg =>
      rw [harg]
      simp only [Expr.eval, UnFn.apply]
    · simp only [Expr.eval, UnFn.apply]
      cases m.arg.eval row <;> rfl
  · rfl

/-- A decimal measure's widened argument is the argument on every row. -/
theorem Measure.wide_eval {m : Measure} (hd : m.sumDigits.isSome = true) (row : Row) :
    m.wide.arg.eval row = m.arg.eval row := by
  unfold Measure.wide
  split
  · unfold Measure.sumDigits at hd
    simp only [Measure.unscaledArg]
    split at hd
    next p sc x harg =>
      rw [harg]
      simp only [Expr.eval, UnFn.apply]
    · cases hd
  · rfl

theorem Measure.wide_kept (m : Measure) (rows : Relation) : m.wide.kept rows = m.kept rows := by
  unfold Measure.wide; split <;> rfl

omit [Boxes.Ambient] in
theorem Measure.wide_fn (m : Measure) : m.wide.fn = m.fn := by
  unfold Measure.wide; split <;> rfl

omit [Boxes.Ambient] in
theorem Measure.wide_distinct (m : Measure) : m.wide.distinct = m.distinct := by
  unfold Measure.wide; split <;> rfl

omit [Boxes.Ambient] in
/-- `intSum` reads the unscaled integers alone, and a NULL adds nothing. -/
theorem intSum_map_congr {f g : Row → Value} :
    ∀ {l : Relation}, (∀ row ∈ l, (f row).unscaled? = (g row).unscaled?) →
      intSum ((l.map f).filter (· != .null)) = intSum ((l.map g).filter (· != .null))
  | [], _ => rfl
  | row :: l, h => by
    have key : ∀ (k : Row → Value), intSum (((row :: l).map k).filter (· != .null)) =
        (k row).unscaled?.getD 0 + intSum ((l.map k).filter (· != .null)) := by
      intro k
      rw [List.map_cons]
      by_cases hn : k row = .null
      · simp [hn]
      · rw [List.filter_cons_of_pos (by simpa using hn), intSum_cons]
    rw [key f, key g, h row (List.mem_cons_self ..),
      intSum_map_congr fun r hr => h r (List.mem_cons_of_mem _ hr)]

/-- **The widened `SUM` adds the plan's own unscaled integers**: without
`DISTINCT`, or for a decimal, whose values the widening keeps. -/
theorem Measure.wide_sum {m : Measure} (h : m.distinct = false ∨ m.sumDigits.isSome = true)
    (rows : Relation) : intSum (m.wide.inputs rows) = intSum (m.inputs rows) := by
  rcases h with h | h
  · simp only [Measure.inputs, m.wide_distinct, h, m.wide_kept, Bool.false_eq_true, ↓reduceIte]
    exact intSum_map_congr fun row _ => m.wide_unscaled row
  · simp only [Measure.inputs, m.wide_distinct, m.wide_kept, funext (Measure.wide_eval h)]

/-- The widened `SUM` over at least one value is a decimal at the argument's
scale. -/
theorem Measure.wide_eval_sum {m : Measure} (hf : m.fn = .sum) {rows : Relation}
    (hne : m.wide.inputs rows ≠ []) :
    m.wide.eval rows = .dec m.unscaledArg.1 (intSum (m.wide.inputs rows)) := by
  obtain ⟨p, x, harg⟩ := m.wide_arg
  have hall : ∀ v ∈ m.wide.inputs rows, v.isDecOf m.unscaledArg.1 = true := by
    intro v hv
    obtain ⟨hn, row, -, he⟩ := Measure.mem_inputs hv
    rw [harg] at he
    simp only [Expr.eval, UnFn.apply] at he
    split at he
    · rw [← he]; simp [Value.isDecOf]
    · exact absurd he.symm hn
  have hw : m.wide.fn = .sum := m.wide_fn.trans hf
  rw [Measure.eval_eq (by rw [hw]; rfl), hw]
  cases hi : m.wide.inputs rows with
  | nil => exact absurd hi hne
  | cons v vs =>
    rw [hi] at hall
    show sumOf (v :: vs) = _
    have hv := hall v (List.mem_cons_self ..)
    cases v with
    | dec t i =>
      have ht : t = m.unscaledArg.1 := by simpa [Value.isDecOf] using hv
      subst ht
      simp only [sumOf, List.all_eq_true.mpr hall, ↓reduceIte]
    | _ => simp [Value.isDecOf] at hv

/-- **`Measure.sumOutE` holds where the sum leaves the type.** -/
theorem Measure.sumOutE_isTrue {m : Measure} {i : Int} (h : m.sumOk i = false) {s : Expr}
    {row : Row} (hs : s.eval row = .dec m.unscaledArg.1 i) :
    ((m.sumOutE s).eval row).isTrue = true := by
  have hout : i < m.sumMin ∨ m.sumMax < i := by
    apply Classical.byContradiction
    intro hc
    rw [Measure.sumOk_iff.mpr ⟨by omega, by omega⟩] at h
    cases h
  have key : ∀ a b : Bool, a = true ∨ b = true → (or3 (.bool a) (.bool b)).isTrue = true := by
    intro a b; cases a <;> cases b <;> simp [or3, Value.isTrue]
  simp only [Measure.sumOutE, Expr.eval, hs, BinFn.apply, Value.numPair, ↓reduceIte]
  exact key _ _ (hout.imp decide_eq_true decide_eq_true)

/-- A group's row of the aggregate: its keys, then its measures. -/
theorem exists_row_of_mem_aggGroups {gs : List Expr} {ms : List Measure} {rows grp : Relation}
    (h : grp ∈ aggGroups gs rows) :
    ∃ k : Row, k.length = gs.length ∧ k ++ ms.map (·.eval grp) ∈ aggregateEval gs ms rows := by
  unfold aggGroups at h
  unfold aggregateEval
  split at h
  next hg =>
    rw [ite_eq_left hg]
    rw [List.mem_singleton.mp h]
    exact ⟨[], by simp [List.isEmpty_iff.mp hg], by simp⟩
  next hg =>
    rw [ite_eq_right hg]
    obtain ⟨k, hk, rfl⟩ := List.mem_map.mp h
    obtain ⟨row, -, hrow⟩ := List.mem_map.mp (canonReps_sub hk)
    exact ⟨k, by rw [← hrow]; simp [groupKey], List.mem_map.mpr ⟨k, hk, rfl⟩⟩

/-- **A group's `SUM` that leaves its type has a row of its site whose flag
holds.** -/
theorem Measure.sumSite {cat : Catalog} {r : Rel} {gs : List Expr} {m : Measure}
    (hf : m.fn = .sum) (hd : m.distinct = false ∨ m.sumDigits.isSome = true) {grp : Relation}
    (hg : grp ∈ aggGroups gs (r.eval cat)) (h : m.sumOk (intSum (m.inputs grp)) = false) :
    ∃ row ∈ (Rel.aggregate r gs [m.wide]).eval cat,
      ((m.sumOutE (.field gs.length)).eval row).isTrue = true := by
  obtain ⟨k, hk, hrow⟩ := exists_row_of_mem_aggGroups (ms := [m.wide]) hg
  have hsum := Measure.wide_sum hd grp
  have hne : m.wide.inputs grp ≠ [] := by
    intro hnil
    have h0 : m.sumOk 0 = true :=
      Measure.sumOk_of_le (by have := m.sumMax_nonneg; omega) m.sumMax_nonneg
    rw [← hsum, hnil, show intSum [] = 0 from rfl, h0] at h
    cases h
  refine ⟨_, by simpa only [Rel.eval] using hrow, Measure.sumOutE_isTrue h ?_⟩
  have hget : ∀ v : Value, (k ++ [v]).getD k.length .null = v := fun v => by
    simp [List.getD_eq_getElem?_getD]
  simp only [Expr.eval, List.map_cons, List.map_nil]
  rw [← hk, hget, Measure.wide_eval_sum hf hne, hsum]

/-! ## A window's `SUM`

The check's window runs over the plan's input with the argument as one more column, which none of
the window's own columns is. So its frames are the plan's, where the order of tied rows leaves
them as they are (`Rel.framesFixedAt`). -/

omit [Boxes.Ambient] in
/-- A frame of rows that compare as their images is the frame of the images. -/
theorem Frame.rows_map {g : Row → Row} {fr : Frame} {ms : List SortKey} {b a : List Row} {x : Row}
    (h : ∀ y ∈ b ++ x :: a, fr.inRange ms (g x) (g y) = fr.inRange ms x y) :
    fr.rows ms (b.map g) (g x) (a.map g) = (fr.rows ms b x a).map g := by
  have hall : b.map g ++ g x :: a.map g = (b ++ x :: a).map g := by simp
  unfold Frame.rows
  simp only [hall, List.length_map]
  split
  · rw [List.filter_map]
    exact congrArg _ (List.filter_congr fun y hy => h y hy)
  · rw [List.zipIdx_map, List.filter_map, List.map_map, List.map_map]
    rfl

omit [Boxes.Ambient] in
theorem Frame.inRange_congr {fr : Frame} {ms : List SortKey} {x x' y y' : Row}
    (hx : ∀ k ∈ ms, x'.getD k.col .null = x.getD k.col .null)
    (hy : ∀ k ∈ ms, y'.getD k.col .null = y.getD k.col .null) :
    fr.inRange ms x' y' = fr.inRange ms x y := by
  have hf : ∀ k ∈ ms, ∀ d, rangeFrom k d x' y' = rangeFrom k d x y := fun k hk d => by
    simp only [rangeFrom, hx k hk, hy k hk]
  have ht : ∀ k ∈ ms, ∀ d, rangeTo k d x' y' = rangeTo k d x y := fun k hk d => by
    simp only [rangeTo, hx k hk, hy k hk]
  obtain ⟨range, lo, hi⟩ := fr
  unfold Frame.inRange
  rw [sortLe_congr hx hy, sortLe_congr hy hx]
  refine congr (congrArg _ ?_) ?_
  · dsimp only
    repeat' split
    all_goals first | rfl | simp_all
  · dsimp only
    repeat' split
    all_goals first | rfl | simp_all

/-- The row of `x`, with the rows before and after it. -/
theorem windowRows_mem_at {part : List Nat} {fns : List WinFn} :
    ∀ {pre b a : List Row} {x : Row},
      x ++ fns.map (·.value part (pre ++ b) a x) ∈ windowRows part fns pre (b ++ x :: a)
  | pre, [], a, x => by simp [windowRows]
  | pre, y :: b, a, x => by
    simp only [List.cons_append, windowRows]
    have h := windowRows_mem_at (fns := fns) (part := part) (pre := pre ++ [y]) (b := b) (a := a) (x := x)
    exact List.mem_cons_of_mem _ (by simpa using h)

/-- **A frame whose `SUM` leaves its type has a row of its site whose flag holds**, where the order
of tied rows leaves the frames as they are (#6960). -/
theorem Measure.winSite {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact} (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {r : Rel} {part : List Nat} {sort : List SortKey} {fns : List WinFn}
    (hwf : (Rel.window r part sort fns).WF cat) {m : Measure} {ms : List SortKey} {fr : Frame}
    (hm : WinFn.agg m ms fr ∈ fns) (hf : m.fn = .sum)
    (hd : m.distinct = false ∨ m.sumDigits.isSome = true)
    (hfix : r.framesFixedAt cat A F K part sort ms fr = true) {f : Relation}
    (hfr : FrameOf (fun k o => o.Pairwise (sortLe k · · = true)) part sort ms fr (r.eval cat) f)
    (h : m.sumOk (intSum (m.inputs f)) = false) :
    ∃ row ∈ (Rel.window (.project r [m.wide.arg]) part sort
        [.agg { m with arg := .field (r.arity cat) } ms fr]).eval cat,
      ((m.sumOutE (.field (r.arity cat + 1))).eval row).isTrue = true := by
  obtain ⟨o, hp, ho, b, x, a, rfl, hfe⟩ := hfr
  obtain ⟨hwr, hpart, hsort, hfns⟩ := hwf
  simp only [Rel.framesFixedAt, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq] at hfix
  obtain ⟨hms, hfix⟩ := hfix
  generalize hk : r.arity cat = k at hpart hsort hfns hms ⊢
  have hlen : ∀ y ∈ b ++ x :: a, y.length = k := fun y hy =>
    hk ▸ Rel.eval_arity hcat hwr y (hp.mem_iff.mp hy)
  have hx : x ∈ b ++ x :: a := by simp
  let g : Row → Row := fun y => y ++ [m.wide.arg.eval y]
  have hget : ∀ y ∈ b ++ x :: a, ∀ c < k, (g y).getD c .null = y.getD c .null := fun y hy c hc => by
    simp only [g, List.getD_eq_getElem?_getD, List.getElem?_append_left (hlen y hy ▸ hc)]
  let fn : WinFn := .agg { m with arg := .field k } ms fr
  have hp' : ((b ++ x :: a).map g).Perm ((Rel.project r [m.wide.arg]).eval cat) := hp.map g
  have hs' : ((b ++ x :: a).map g).Pairwise (sortLe sort · · = true) :=
    List.pairwise_map.mpr <| ho.imp_of_mem fun hy hz hyz =>
      (sortLe_congr (fun c hc => hget _ hy _ (hsort c hc)) fun c hc => hget _ hz _ (hsort c hc)).trans hyz
  -- The check's window gives the rows of this order.
  have hperm : (windowRows part [fn] [] ((b ++ x :: a).map g)).Perm
      ((Rel.window (.project r [m.wide.arg]) part sort [fn]).eval cat) := by
    have hof : (fr.range = true ∨ fr.lo = .unboundedPreceding ∧ fr.hi = .unboundedFollowing) →
        (windowRows part [fn] [] ((b ++ x :: a).map g)).Perm
          ((Rel.window (.project r [m.wide.arg]) part sort [fn]).eval cat) := fun hfr =>
      window_orderFree (by simp [fn, WinFn.orderFree, Measure.orderFree, hf, AggFn.orderFree, AggFn.decomposable, hfr]) hp'
    simp only [Bool.or_eq_true, decide_eq_true_eq] at hfix
    rcases hfix with hfix | hfix
    · exact hof hfix
    · obtain ⟨c, hc, hsub⟩ := List.any_eq_true.mp hfix
      simp only [List.all_eq_true, decide_eq_true_eq] at hsub
      have hkey := ((Rel.keys_sound hcat hA hF hK hwr c hc).superset hsub).perm hp.symm
        fun h => Ne.symm h
      have hcols : ∀ i ∈ part ++ sort.map (·.col), i < k := fun i hi => by
        rcases List.mem_append.mp hi with hi | hi
        · exact hpart i hi
        · obtain ⟨s, hs, rfl⟩ := List.mem_map.mp hi
          exact hsort s hs
      have hkg : KeyOn (part ++ sort.map (·.col)) ((b ++ x :: a).map g) :=
        List.pairwise_map.mpr <| List.Pairwise.imp_of_mem (S := fun y z => keyOf _ (g y) ≠ keyOf _ (g z)) (fun {y z} hy hz hne heq => hne <| by
          have e : ∀ w ∈ b ++ x :: a, keyOf (part ++ sort.map (·.col)) (g w) =
              keyOf (part ++ sort.map (·.col)) w := fun w hw =>
            List.map_congr_left fun i hi => by rw [hget w hw i (hcols i hi)]
          rw [← e y hy, ← e z hz, heq]) hkey
      exact window_tiebreak (hkg.perm hp' fun h => Ne.symm h) hp' hs'
  have hmem : g x ++ [fn.value part (b.map g) (a.map g) (g x)] ∈
      windowRows part [fn] [] ((b ++ x :: a).map g) := by
    have := windowRows_mem_at (part := part) (fns := [fn]) (pre := []) (b := b.map g)
      (a := a.map g) (x := g x)
    simpa using this
  refine ⟨_, hperm.subset hmem, Measure.sumOutE_isTrue h ?_⟩
  -- Its value: the widened sum of the plan's frame.
  have hpartOf : ∀ l : List Row, (∀ y ∈ l, y ∈ b ++ x :: a) →
      (l.map g).filter (samePart part (g x)) = (l.filter (samePart part x)).map g := fun l hl => by
    rw [List.filter_map]
    refine congrArg _ (List.filter_congr fun y hy => ?_)
    have e : ∀ w ∈ b ++ x :: a, part.map (fun c => ((g w).getD c .null).canonV) =
        part.map fun c => (w.getD c .null).canonV := fun w hw =>
      List.map_congr_left fun i hi => by rw [hget w hw i (hpart i hi)]
    simp only [Function.comp_apply, samePart, e x hx, e y (hl y hy)]
  have hframe : fr.rows ms ((b.map g).filter (samePart part (g x))) (g x)
      ((a.map g).filter (samePart part (g x))) = f.map g := by
    rw [hpartOf b fun y hy => List.mem_append_left _ hy,
      hpartOf a fun y hy => List.mem_append_right _ (List.mem_cons_of_mem _ hy), hfe]
    refine Frame.rows_map fun y hy => ?_
    have hy' : y ∈ b ++ x :: a := by
      simp only [List.mem_append, List.mem_cons, List.mem_filter] at hy ⊢
      exact hy.imp (·.1) (Or.imp id (·.1))
    exact Frame.inRange_congr (fun c hc => hget x hx _ (hms c hc)) fun c hc => hget y hy' _ (hms c hc)
  have hsub : ∀ y ∈ f, y ∈ b ++ x :: a := fun y hy => by
    have := Frame.mem_rows (hfe ▸ hy)
    simp only [List.mem_append, List.mem_cons, List.mem_filter] at this ⊢
    exact this.imp (·.1) (Or.imp id (·.1))
  have hrefs := hfns _ hm
  simp only [WinFn.refsLt, Bool.and_eq_true] at hrefs
  have hkept : ({ m with arg := .field k } : Measure).kept (f.map g) = (m.kept f).map g := by
    unfold Measure.kept
    cases hfil : m.filter with
    | none => rfl
    | some c =>
      have hc : c.refsLt k := Expr.refsLtB_iff.mp (by simpa [hfil] using hrefs.2)
      simp only [List.filter_map]
      exact congrArg _ (List.filter_congr fun y hy => by
        simp only [Function.comp_apply, g, Expr.eval_append _ hc (hlen y (hsub y hy))])
  have hin : ({ m with arg := .field k } : Measure).inputs (f.map g) = m.wide.inputs f := by
    simp only [Measure.inputs, hkept, m.wide_kept, m.wide_distinct, List.map_map]
    have hv : (m.kept f).map ((fun row => (Expr.field k).eval row) ∘ g) =
        (m.kept f).map fun row => m.wide.arg.eval row := List.map_congr_left fun y hy => by
      have hl := hlen y (hsub y (Measure.mem_kept.mp hy |>.1))
      simp [Expr.eval, g, List.getD_eq_getElem?_getD, ← hl]
    rw [hv]
  have hsum := Measure.wide_sum hd f
  have hne : m.wide.inputs f ≠ [] := by
    intro hnil
    have h0 : m.sumOk 0 = true :=
      Measure.sumOk_of_le (by have := m.sumMax_nonneg; omega) m.sumMax_nonneg
    rw [← hsum, hnil, show intSum [] = 0 from rfl, h0] at h
    cases h
  have hval : fn.value part (b.map g) (a.map g) (g x) = m.wide.eval f := by
    simp only [fn, WinFn.value, WinFn.valueIn, hframe]
    rw [Measure.eval_eq (by simp [hf, AggFn.sorts]), Measure.eval_eq (by simp [m.wide_fn, hf, AggFn.sorts]),
      hin, m.wide_fn]
  have hgl : (g x).length = k + 1 := by simp [g, hlen x hx]
  have hlast : ∀ v : Value, (g x ++ [v]).getD (k + 1) .null = v := fun v => by
    simp [List.getD_eq_getElem?_getD, ← hgl]
  simp only [Expr.eval]
  rw [hlast, hval, Measure.wide_eval_sum hf hne, hsum]

omit [Boxes.Ambient] in
/-- A window's `SUM` has its site (`winSites`). -/
theorem mem_winSites_sum {r : Rel} {k : Nat} {part : List Nat} {sort : List SortKey} {m : Measure}
    {ms : List SortKey} {fr : Frame} {e : Expr} (hf : m.fn = .sum) (he : e = m.arg) :
    ∀ {fns : List WinFn}, WinFn.agg m ms fr ∈ fns →
      (Rel.window (.project r [m.wide.arg]) part sort [.agg { m with arg := .field k } ms fr],
        m.sumOutE (.field (k + 1))) ∈ winSites (.sumWraps, e) r k part sort fns
  | _, .head _ => by simp [winSites, hf, he]
  | f :: _, .tail _ h => by
    have := mem_winSites_sum (r := r) (k := k) (part := part) (sort := sort) hf he h
    cases f <;> simp [winSites, this]

/-- A `SUM` that leaves its type has a site whose flag holds on one of the site's rows, where the
check covers it (`Rel.sumCoveredBy`) and `hw` gives the site of a window's. `P` is what `hw` needs
of the plan: that it is well-formed, or nothing. -/
theorem Rel.assumedSites_of_sumWraps_by {cat : Catalog} {P : Prop}
    {w : Rel → List Nat → List SortKey → Measure → List SortKey → Frame → Bool}
    (hw : ∀ {r : Rel} {part : List Nat} {sort : List SortKey} {fns : List WinFn} {m : Measure}
      {ms : List SortKey} {fr : Frame} {f : Relation}, (P → (Rel.window r part sort fns).WF cat) →
      WinFn.agg m ms fr ∈ fns → m.fn = .sum → w r part sort m ms fr = true →
      FrameOf (fun k o => o.Pairwise (sortLe k · · = true)) part sort ms fr (r.eval cat) f →
      m.sumOk (intSum (m.inputs f)) = false →
      ∃ row ∈ (Rel.window (.project r [m.wide.arg]) part sort
          [.agg { m with arg := .field (r.arity cat) } ms fr]).eval cat,
        ((m.sumOutE (.field (r.arity cat + 1))).eval row).isTrue = true)
    {e : Expr} {u : Bool} {r : Rel} (hwf : P → r.WF cat) (hc : r.sumCoveredBy w e = true)
    (h : r.HasIssue cat u (.sumWraps, e)) :
    ∃ s ∈ r.assumedSites cat (.sumWraps, e) u, ∃ row ∈ s.1.eval cat,
      (s.2.eval row).isTrue = true := by
  induction r generalizing u <;>
    simp only [Rel.HasIssue, Rel.sumCoveredBy, Bool.and_eq_true] at h hc
  case filter ih =>
    rcases h with h | ⟨_, _, hi⟩
    · obtain ⟨s, hs, hrest⟩ := ih (u := true) (fun p => (hwf p).1) hc h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · exact absurd rfl (Expr.issues_ne_sumWraps hi)
  case project ih =>
    rcases h with h | ⟨_, _, _, _, hi⟩
    · obtain ⟨s, hs, hrest⟩ := ih (u := _) (fun p => (hwf p).1) hc h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · exact absurd rfl (Expr.issues_ne_sumWraps hi)
  case emit ih | orderBy ih | unnest ih =>
    obtain ⟨s, hs, hrest⟩ := ih (u := _) (fun p => (hwf p).1) hc h
    exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
  case fetch ih | distinct ih =>
    obtain ⟨s, hs, hrest⟩ := ih (u := _) hwf hc h
    exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
  case window r part sort fns ih =>
    rcases h with h | ⟨m, ms, fr, hm, f, hfr, ⟨hf, hpe, hs⟩ | ⟨hpe, -⟩ | ⟨hpe, -⟩⟩
    · obtain ⟨s, hs, hrest⟩ := ih (u := _) (fun p => (hwf p).1) hc.1 h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · have hcm := List.all_eq_true.mp hc.2 _ hm
      simp only [Prod.mk.injEq, true_and] at hpe
      have hcw : w r part sort m ms fr = true := by simpa [hf, hpe] using hcm
      refine ⟨(.window (.project r [m.wide.arg]) part sort
        [.agg { m with arg := .field (r.arity cat) } ms fr], m.sumOutE (.field (r.arity cat + 1))), ?_,
        hw hwf hm hf hcw hfr hs⟩
      simp only [Rel.assumedSites, List.mem_append]
      exact .inr (mem_winSites_sum hf hpe hm)
    · simp at hpe
    · simp at hpe
  case cross iha ihb =>
    rcases h with h | h
    · obtain ⟨s, hs, hrest⟩ := iha (u := _) (fun p => (hwf p).1) hc.1 h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨s, hs, hrest⟩ := ihb (u := _) (fun p => (hwf p).2) hc.2 h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
  case unionAll iha ihb =>
    rcases h with h | h
    · obtain ⟨s, hs, hrest⟩ := iha (u := _) (fun p => (hwf p).1) hc.1 h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨s, hs, hrest⟩ := ihb (u := _) (fun p => (hwf p).2.1) hc.2 h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
  case join iha ihb | semi iha ihb =>
    rcases h with h | h | ⟨_, _, _, _, hi⟩
    · obtain ⟨s, hs, hrest⟩ := iha (u := true) (fun p => (hwf p).1) hc.1 h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨s, hs, hrest⟩ := ihb (u := true) (fun p => (hwf p).2.1) hc.2 h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · exact absurd rfl (Expr.issues_ne_sumWraps hi)
  case aggregate r gs ms ih =>
    rcases h with h | ⟨_, _, _, _, hi⟩ | ⟨m, hm, hf, hpe, grp, hg, hs⟩ | ⟨_, _, hpe, _⟩ |
      ⟨_, _, hpe, _⟩
    · obtain ⟨s, hs, hrest⟩ := ih (u := _) (fun p => (hwf p).1) hc.1 h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · exact absurd rfl (Expr.issues_ne_sumWraps hi)
    · have hcm := List.all_eq_true.mp hc.2 m hm
      simp only [Prod.mk.injEq, true_and] at hpe
      have hd : m.distinct = false ∨ m.sumDigits.isSome = true := by
        simpa [hf, hpe, Measure.sumSeen] using hcm
      refine ⟨(.aggregate r gs [m.wide], m.sumOutE (.field gs.length)), ?_, Measure.sumSite hf hd hg hs⟩
      simp only [Rel.assumedSites, List.mem_append]
      refine .inr (List.mem_flatMap.mpr ⟨m, hm, List.mem_append_left _ ?_⟩)
      simp [hf, hpe]
    · simp at hpe
    · simp at hpe

/-- **A `SUM` that leaves its type has a site whose flag holds** on one of the
site's rows, where the check covers it (`Rel.sumCovered`). -/
theorem Rel.assumedSites_of_sumWraps {cat : Catalog} {e : Expr} {u : Bool} {r : Rel}
    (hc : r.sumCovered e = true) (h : r.HasIssue cat u (.sumWraps, e)) :
    ∃ s ∈ r.assumedSites cat (.sumWraps, e) u, ∃ row ∈ s.1.eval cat,
      (s.2.eval row).isTrue = true :=
  assumedSites_of_sumWraps_by (P := False) (w := fun _ _ _ _ _ _ => false)
    (fun _ _ _ h => absurd h Bool.false_ne_true) False.elim hc h

/-- **A window's `SUM` that leaves its type has one too**, where the order of tied rows changes no
frame (`Rel.sumCoveredIn`): `Rel.assumedSites_of_sumWraps` with the window case, which reads the
tables' columns, facts and keys. -/
theorem Rel.assumedSites_of_sumWraps_in {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact} (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {e : Expr} {u : Bool} {r : Rel} (hwf : r.WF cat)
    (hc : r.sumCoveredIn cat A F K e = true) (h : r.HasIssue cat u (.sumWraps, e)) :
    ∃ s ∈ r.assumedSites cat (.sumWraps, e) u, ∃ row ∈ s.1.eval cat,
      (s.2.eval row).isTrue = true :=
  assumedSites_of_sumWraps_by (P := True)
    (w := fun r part sort m ms fr => m.sumSeen && r.framesFixedAt cat A F K part sort ms fr)
    (fun hwf hm hf hw hfr hs => by
    simp only [Measure.sumSeen, Bool.and_eq_true, Bool.or_eq_true, Bool.not_eq_true'] at hw
    exact Measure.winSite hcat hA hF hK (hwf trivial) hm hf hw.1 hw.2 hfr hs) (fun _ => hwf) hc h

/-! ## The verdict -/

omit [Boxes.Ambient] in
/-- `MAX` of zeros and ones, at least one of them a one, is one. -/
theorem pickFold_max_one :
    ∀ (v : Value) (vs : List Value), (∀ w ∈ v :: vs, w = .int 0 ∨ w = .int 1) →
      Value.int 1 ∈ v :: vs → pickFold (fun a b => !a.geT b) v vs = .int 1
  | v, [], hall, h1 => by
    simp only [List.mem_singleton] at h1
    simp [pickFold, h1]
  | v, w :: vs, hall, h1 => by
    have h01 : (Value.int 0).le (.int 1) = true := Value.le_int.mpr (by omega)
    have h10 : (Value.int 1).le (.int 0) = false := by
      cases h : (Value.int 1).le (.int 0)
      · rfl
      · exact absurd (Value.le_int.mp h) (by omega)
    have g00 : (Value.int 0).geT (.int 0) = true := Value.geT_totalPre.refl _
    have g01 : (Value.int 0).geT (.int 1) = false := by simp [Value.geT, lexLe, h10]
    have g10 : (Value.int 1).geT (.int 0) = true := by simp [Value.geT, lexLe, h01, h10]
    have g11 : (Value.int 1).geT (.int 1) = true := Value.geT_totalPre.refl _
    have rest : ∀ x ∈ vs, x = .int 0 ∨ x = .int 1 := fun x hx => hall x (by simp [hx])
    show List.foldl _ (if !v.geT w then w else v) vs = _
    rcases hall v (by simp) with rfl | rfl <;> rcases hall w (by simp) with rfl | rfl
    · rw [show (if (!(Value.int 0).geT (.int 0)) = true then Value.int 0 else .int 0) = .int 0 from
        by rw [g00]; rfl]
      exact pickFold_max_one _ vs (by simpa using rest) (by simpa using h1)
    · rw [show (if (!(Value.int 0).geT (.int 1)) = true then Value.int 1 else .int 0) = .int 1 from
        by rw [g01]; rfl]
      exact pickFold_max_one _ vs (by simpa using rest) (by simp)
    · rw [show (if (!(Value.int 1).geT (.int 0)) = true then Value.int 0 else .int 1) = .int 1 from
        by rw [g10]; rfl]
      exact pickFold_max_one _ vs (by simpa using rest) (by simp)
    · rw [show (if (!(Value.int 1).geT (.int 1)) = true then Value.int 1 else .int 1) = .int 1 from
        by rw [g11]; rfl]
      exact pickFold_max_one _ vs (by simpa using rest) (by simp)

/-- A verdict is one row. -/
theorem Site.verdict_eval_single (cat : Catalog) (s : Site) :
    ∃ v, s.verdict.eval cat = [[v]] :=
  ⟨_, rfl⟩

/-- **A site whose flag holds on one of its rows has the verdict `1`.** -/
theorem Site.verdict_eval_one {cat : Catalog} {s : Site} {row : Row} (hrow : row ∈ s.1.eval cat)
    (ht : (s.2.eval row).isTrue = true) : s.verdict.eval cat = [[.int 1]] := by
  let g : Row → Value := fun r => if (s.2.eval r).isTrue then .int 1 else .int 0
  have hin : (Measure.inputs { fn := .max, arg := .ifThen s.2 (.lit (.int 1)) (.lit (.int 0)) }
      (s.1.eval cat)) = (s.1.eval cat).map g := by
    simp only [Measure.inputs, Measure.kept, Bool.false_eq_true, ↓reduceIte]
    rw [List.filter_eq_self.mpr]
    · rfl
    · intro w hw
      obtain ⟨r, -, rfl⟩ := List.mem_map.mp hw
      simp only [Expr.eval]
      split <;> rfl
  have h1 : Value.int 1 ∈ (s.1.eval cat).map g := List.mem_map.mpr ⟨row, hrow, by simp [g, ht]⟩
  have hall : ∀ w ∈ (s.1.eval cat).map g, w = .int 0 ∨ w = .int 1 := by
    intro w hw
    obtain ⟨r, -, rfl⟩ := List.mem_map.mp hw
    simp only [g]; split <;> simp
  simp only [Site.verdict, Rel.eval, aggregateEval, List.isEmpty_nil, ↓reduceIte, List.map_cons,
    List.map_nil, Measure.eval, hin]
  cases hm : (s.1.eval cat).map g with
  | nil => rw [hm] at h1; simp at h1
  | cons v vs =>
    rw [hm] at h1 hall
    simp only [AggFn.apply]
    rw [pickFold_max_one v vs hall h1]

/-! ## The check -/

omit [Boxes.Ambient] in
theorem crossProd_ne_nil : ∀ {xs : List Relation}, (∀ x ∈ xs, x ≠ []) → crossProd xs ≠ []
  | [], _ => by simp [crossProd]
  | x :: xs, h => by
    obtain ⟨a, ha⟩ := List.exists_mem_of_ne_nil x (h x (by simp))
    obtain ⟨b, hb⟩ := List.exists_mem_of_ne_nil _ (crossProd_ne_nil (xs := xs) fun y hy => h y (List.mem_cons_of_mem _ hy))
    exact List.ne_nil_of_mem (mem_crossRows.mpr ⟨a, ha, b, hb, rfl⟩)

omit [Boxes.Ambient] in
/-- A row of one of the relations is part of a row of their cross, where
none of them is empty. -/
theorem crossProd_sub : ∀ {xs : List Relation}, (∀ x ∈ xs, x ≠ []) →
    ∀ x ∈ xs, ∀ w ∈ x, ∃ row ∈ crossProd xs, ∀ v ∈ w, v ∈ row
  | [], _, _, hx, _, _ => by simp at hx
  | y :: ys, hne, x, hx, w, hw => by
    have hne' : ∀ z ∈ ys, z ≠ [] := fun z hz => hne z (by simp [hz])
    rcases List.mem_cons.mp hx with rfl | hx
    · obtain ⟨b, hb⟩ := List.exists_mem_of_ne_nil _ (crossProd_ne_nil hne')
      exact ⟨w ++ b, mem_crossRows.mpr ⟨w, hw, b, hb, rfl⟩, fun v hv => List.mem_append_left _ hv⟩
    · obtain ⟨a, ha⟩ := List.exists_mem_of_ne_nil y (hne y (by simp))
      obtain ⟨row, hrow, hsub⟩ := crossProd_sub hne' x hx w hw
      exact ⟨a ++ row, mem_crossRows.mpr ⟨a, ha, row, hrow, rfl⟩,
        fun v hv => List.mem_append_right _ (hsub v hv)⟩

omit [Boxes.Ambient] in
theorem exists_mem_zipIdx {α : Type} {p : α} :
    ∀ {l : List α} {n : Nat}, p ∈ l → ∃ i, (p, i) ∈ l.zipIdx n
  | [], _, h => by simp at h
  | _ :: _, n, h => by
    rcases List.mem_cons.mp h with rfl | h
    · exact ⟨n, by simp [List.zipIdx_cons]⟩
    · obtain ⟨i, hi⟩ := exists_mem_zipIdx (n := n + 1) h
      exact ⟨i, by simp [List.zipIdx_cons, hi]⟩

/-- **A passing check has no site whose flag holds** on one of its rows. -/
theorem assumedCheck_no_site {cat : Catalog} {r : Rel} {ps : List (Issue × Expr)} {q : Rel}
    {idx : List Nat} (hq : assumedCheck cat r ps = some (q, idx))
    (hpass : ∀ row ∈ q.eval cat, Value.int 1 ∉ row) {p : Issue × Expr} (hp : p ∈ ps) :
    ¬ ∃ s ∈ r.assumedSites cat p false, ∃ row ∈ s.1.eval cat, (s.2.eval row).isTrue = true := by
  rintro ⟨s, hs, row, hrow, ht⟩
  obtain ⟨i, hi⟩ := exists_mem_zipIdx (n := 0) hp
  have hmem : (s, i) ∈ ps.zipIdx.flatMap fun (p, i) => (r.assumedSites cat p false).map (·, i) :=
    List.mem_flatMap.mpr ⟨(p, i), hi, List.mem_map.mpr ⟨s, hs, rfl⟩⟩
  unfold assumedCheck at hq
  split at hq
  · simp at hq
  next s0 i0 rest hcons =>
    rw [hcons] at hmem
    simp only [Option.some.injEq, Prod.mk.injEq] at hq
    obtain ⟨rfl, -⟩ := hq
    rw [eval_crossTree] at hpass
    have hne : ∀ x ∈ (((s0, i0) :: rest).map (·.1.verdict)).map (·.eval cat), x ≠ [] := by
      intro x hx
      obtain ⟨w, hw, rfl⟩ := List.mem_map.mp hx
      obtain ⟨a, -, rfl⟩ := List.mem_map.mp hw
      obtain ⟨v, hv⟩ := Site.verdict_eval_single cat a.1
      rw [hv]; simp
    have hx : [[Value.int 1]] ∈ (((s0, i0) :: rest).map (·.1.verdict)).map (·.eval cat) :=
      List.mem_map.mpr ⟨s.verdict, List.mem_map.mpr ⟨(s, i), hmem, rfl⟩,
        Site.verdict_eval_one hrow ht⟩
    obtain ⟨row', hrow', hsub⟩ := crossProd_sub hne _ hx [.int 1] (by simp)
    exact hpass row' hrow' (hsub _ (by simp))

/-- **The check is sound at expression sites.** Where the check of the issues
`ps` gives no `1`, no issue of `ps` that is an overflow to `±∞` occurs at an
expression site of `r`. -/
theorem assumedCheck_sound {cat : Catalog} {r : Rel} {ps : List (Issue × Expr)} {q : Rel}
    {idx : List Nat} (hq : assumedCheck cat r ps = some (q, idx))
    (hpass : ∀ row ∈ q.eval cat, Value.int 1 ∉ row) {p : Issue × Expr} (hp : p ∈ ps)
    (hinf : p.1 = .infinite) : ¬ r.ExprIssue cat false p :=
  fun h => assumedCheck_no_site hq hpass hp (Rel.assumedSites_of_exprIssue hinf h)

/-- **The check rules out an issue it covers**, stated on `Rel.HasIssue`: an
overflow to `±∞` whose expression is no measure's argument (`Rel.aggArgs`),
or a `SUM` that leaves its type at an aggregate (`Rel.sumCovered`). -/
theorem assumedCheck_sound_hasIssue {cat : Catalog} {r : Rel} {ps : List (Issue × Expr)} {q : Rel}
    {idx : List Nat} (hq : assumedCheck cat r ps = some (q, idx))
    (hpass : ∀ row ∈ q.eval cat, Value.int 1 ∉ row) {p : Issue × Expr} (hp : p ∈ ps)
    (hcov : r.AssumedCovered p) : ¬ r.HasIssue cat false p := by
  intro h
  rcases hcov with ⟨hinf, harg⟩ | ⟨hsum, hc⟩
  · exact assumedCheck_sound hq hpass hp hinf (h.exprIssue hinf harg)
  · obtain ⟨i, e⟩ := p
    cases hsum
    exact assumedCheck_no_site hq hpass hp (Rel.assumedSites_of_sumWraps hc h)

/-- **The check rules out a window's `SUM` too**, on the plan's tables: `assumedCheck_sound_hasIssue`
over `Rel.AssumedCoveredIn`. -/
theorem assumedCheck_sound_hasIssue_in {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact} (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {r : Rel} (hwf : r.WF cat) {ps : List (Issue × Expr)} {q : Rel}
    {idx : List Nat} (hq : assumedCheck cat r ps = some (q, idx))
    (hpass : ∀ row ∈ q.eval cat, Value.int 1 ∉ row) {p : Issue × Expr} (hp : p ∈ ps)
    (hcov : r.AssumedCoveredIn cat A F K p) : ¬ r.HasIssue cat false p := by
  rcases hcov with hinf | ⟨hsum, hc⟩
  · exact assumedCheck_sound_hasIssue hq hpass hp (.inl hinf)
  · obtain ⟨i, e⟩ := p
    cases hsum
    exact fun h =>
      assumedCheck_no_site hq hpass hp (Rel.assumedSites_of_sumWraps_in hcat hA hF hK hwf hc h)

end Substrait
