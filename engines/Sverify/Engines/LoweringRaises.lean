import Sverify.Analysis.Contracts.Sound
import Sverify.Analysis.ProfileImpl
import Sverify.Engines.Lowering
import Sverify.Engines.Transfer

/-!
# Where a lowered plan raises

A lowered plan raises only where the reference may (`Lowering.lowerRel_raises`,
`Lowering.lowerRel?_raises` for a partial table), since each entry agrees with
the reference (`Lowering.lower_correct`). With `Rel.hasIssue_of_raises`
(`analysis/Sverify/Analysis/ProfileImpl.lean`), a report with only assumed issues
discharges an engine's no-raise side condition: DuckDB's (`Engine.duckdb_sound`)
and Polars's guard-free run (`Rel.polars_sound`).

The last section drops the guards of issues a plan never meets
(`Lowering.lowerRelWith_sound`, `Lowering.lowerRelWith_mayIssues_sound`): it
reads the checker's issues (`Rel.HasIssue`, `Rel.mayIssues`), so it is here and
not in `Lowering.lean`, which imports the core only.
-/

namespace Substrait

variable [Boxes.Ambient]

omit [Boxes.Ambient] in
theorem Measure.mem_mapExpr_exprs {f : Expr → Expr} (hf : ∀ i, f (.field i) = .field i)
    {m : Measure} {e' : Expr} (h : e' ∈ (m.mapExpr f).exprs) : ∃ e ∈ m.exprs, f e = e' := by
  rw [Measure.mapExpr_exprs] at h
  simp only [List.mem_cons, List.mem_append, List.mem_map] at h
  rcases h with (rfl | ⟨e, he, rfl⟩) | ⟨k, hk, rfl⟩
  · exact ⟨m.arg, List.mem_cons_self .., rfl⟩
  · exact ⟨e, List.mem_cons_of_mem _ (List.mem_append_left _ he), rfl⟩
  · exact ⟨.field k.col, List.mem_cons_of_mem _ (List.mem_append_right _ (List.mem_map_of_mem hk)), hf _⟩

/-- Functions that give every plan's rows where it does not raise give an expression's value
where it does not raise: the plan that projects it over the one row. -/
theorem Expr.eval_of_rel {q : Profile} {cat : Catalog}
    (hq : ∀ r : Rel, ¬r.Raises q cat → r.eval cat q.impl = r.eval cat) {e : Expr} {row : Row}
    (h : ¬e.RaisesOn q row) : e.eval row q.impl = e.eval row := by
  have := hq (.project (.values row.length [row]) [e]) (by simpa [Rel.Raises, Rel.eval] using h)
  simpa [Rel.eval] using this

/-- **A plan whose expressions raise only where the originals do raises only where the
original does**, with `f` exact on each expression at each row `P` holds of, and `P` holding
of every row the plan evaluates each expression on (`Rel.ExprRowsAt`, ruling 296). With
`q`'s functions giving `Rel.eval`'s rows where `q` does not raise, the rows each translated
expression is evaluated on are rows the original one is evaluated on. -/
theorem Rel.raises_mapExprs_at {p q : Profile} {f : Expr → Expr} {P : Expr → Row → Prop}
    (hx : ∀ e row, P e row → Expr.ExactAt p (f e) e row)
    (hr : ∀ e row, P e row → (f e).RaisesOn p row → e.RaisesOn q row) {cat : Catalog}
    (hq : ∀ r : Rel, ¬r.Raises q cat → r.eval cat q.impl = r.eval cat) :
    ∀ {r : Rel}, r.ExprRowsAt P cat → (r.mapExprs f).Raises p cat → r.Raises q cat
  | .read _, _, h | .values _ _, _, h => h.elim
  | .filter r c, hR, h => by
    simp only [mapExprs, Raises] at h ⊢
    have ih := raises_mapExprs_at hx hr hq hR.1
    by_cases h0 : r.Raises q cat
    · exact .inl h0
    · refine .inr ?_
      rcases h with h | ⟨row, hrow, hc⟩
      · exact absurd (ih h) h0
      · rw [evalI_mapExprs_at hx hR.1 (fun h' => h0 (ih h'))] at hrow
        exact ⟨row, by rw [hq r h0]; exact hrow,
          hr c row (hR.2 row hrow) hc⟩
  | .project r es, hR, h => by
    simp only [mapExprs, Raises] at h ⊢
    have ih := raises_mapExprs_at hx hr hq hR.1
    by_cases h0 : r.Raises q cat
    · exact .inl h0
    · refine .inr ?_
      rcases h with h | ⟨row, hrow, e', he', hc⟩
      · exact absurd (ih h) h0
      · rw [evalI_mapExprs_at hx hR.1 (fun h' => h0 (ih h'))] at hrow
        obtain ⟨e, he, rfl⟩ := List.mem_map.mp he'
        exact ⟨row, by rw [hq r h0]; exact hrow, e, he,
          hr e row (hR.2 row hrow e he) hc⟩
  | .emit r _, hR, h | .orderBy r _, hR, h | .distinct r, hR, h
  | .unnest r _, hR, h | .window r _ _ _, hR, h | .fetch r _ _, hR, h => by
    simp only [mapExprs, Raises] at h ⊢
    exact raises_mapExprs_at hx hr hq hR h
  | .cross a b, hR, h | .unionAll a b, hR, h => by
    simp only [mapExprs, Raises] at h ⊢
    exact h.imp (raises_mapExprs_at hx hr hq hR.1)
      (raises_mapExprs_at hx hr hq hR.2)
  | .join a b _ on, hR, h | .semi a b _ on, hR, h => by
    simp only [mapExprs, Raises] at h ⊢
    have iha := raises_mapExprs_at hx hr hq hR.1
    have ihb := raises_mapExprs_at hx hr hq hR.2.1
    by_cases ha : a.Raises q cat
    · exact .inl ha
    · by_cases hb : b.Raises q cat
      · exact .inr (.inl hb)
      · refine .inr (.inr ?_)
        rcases h with h | h | ⟨x, hx', y, hy, hc⟩
        · exact absurd (iha h) ha
        · exact absurd (ihb h) hb
        · rw [evalI_mapExprs_at hx hR.1 (fun h' => ha (iha h'))] at hx'
          rw [evalI_mapExprs_at hx hR.2.1 (fun h' => hb (ihb h'))] at hy
          exact ⟨x, by rw [hq a ha]; exact hx', y, by rw [hq b hb]; exact hy,
            hr on _ (hR.2.2 x hx' y hy) hc⟩
  | .aggregate r gs ms, hR, h => by
    simp only [mapExprs, Raises] at h ⊢
    have ih := raises_mapExprs_at hx hr hq hR.1
    by_cases h0 : r.Raises q cat
    · exact .inl h0
    · refine .inr ?_
      rcases h with h | ⟨row, hrow, e', he', hc⟩
      · exact absurd (ih h) h0
      · rw [evalI_mapExprs_at hx hR.1 (fun h' => h0 (ih h'))] at hrow
        refine ⟨row, by rw [hq r h0]; exact hrow, ?_⟩
        rcases he' with he' | ⟨m', hm', he'⟩
        · obtain ⟨e, he, rfl⟩ := List.mem_map.mp he'
          exact ⟨e, .inl he, hr e row (hR.2 row hrow e (List.mem_append_left _ he)) hc⟩
        · obtain ⟨m, hm, rfl⟩ := List.mem_map.mp hm'
          have hP : ∀ e ∈ m.exprs, P e row := fun e he =>
            hR.2 row hrow e (List.mem_append_right _ (List.mem_flatMap.mpr ⟨m, hm, he⟩))
          rcases he' with he' | ⟨rfl, hk⟩
          · obtain ⟨c, hcm, rfl⟩ := Measure.mem_mapExpr_filter.mp he'
            exact ⟨c, .inr ⟨m, hm, .inl hcm⟩, hr c row (hP c (Measure.filter_mem_exprs hcm)) hc⟩
          · -- The argument raises on a row the mapped filter keeps: the filter raises there
            -- under `q`, or keeps the row there too.
            by_cases hfr : ∃ c ∈ m.filter, c.RaisesOn q row
            · obtain ⟨c, hcm, hcr⟩ := hfr
              exact ⟨c, .inr ⟨m, hm, .inl hcm⟩, hcr⟩
            · refine ⟨m.arg, .inr ⟨m, hm, .inr ⟨rfl, fun c hcm => ?_⟩⟩,
                hr m.arg row (hP _ m.arg_mem_exprs) hc⟩
              have hcr : ¬c.RaisesOn q row := fun h => hfr ⟨c, hcm, h⟩
              have hPc := hP c (Measure.filter_mem_exprs hcm)
              rw [Expr.eval_of_rel hq hcr, ← (hx c row hPc).eq fun h => hcr (hr c row hPc h)]
              exact hk (f c) (Measure.mem_mapExpr_filter.mpr ⟨c, hcm, rfl⟩)

/-- **A plan whose expressions raise only where the originals do raises only
where the original does.** With `q`'s functions giving `Rel.eval`'s rows
where `q` does not raise, the rows each translated expression is evaluated on
are rows the original one is evaluated on. `f` need only be exact on the
plan's own expressions (`Q`), as for a partial table, and only on the rows
they are evaluated on (`R`, `Rel.ExprRows`), as for entries stated on doubles
(`Rel.evalI_mapExprs_rows`). -/
theorem Rel.raises_mapExprs_rows {p q : Profile} {f : Expr → Expr} {Q : Expr → Prop}
    {R : Row → Prop} (hx : ∀ e, Q e → ∀ row, R row → Expr.ExactAt p (f e) e row)
    (hr : ∀ e row, Q e → R row → (f e).RaisesOn p row → e.RaisesOn q row) {cat : Catalog}
    (hq : ∀ r : Rel, ¬r.Raises q cat → r.eval cat q.impl = r.eval cat) {r : Rel}
    (hR : r.ExprRows R cat) (hQ : ∀ e ∈ r.mappedExprs, Q e) (h : (r.mapExprs f).Raises p cat) :
    r.Raises q cat :=
  raises_mapExprs_at (P := fun e row => Q e ∧ R row) (fun e row h => hx e h.1 row h.2)
    (fun e row h => hr e row h.1 h.2) hq (Rel.exprRowsAt_of hR hQ) h

/-- `Rel.raises_mapExprs_rows` on every row: `f` exact on the plan's own
expressions. -/
theorem Rel.raises_mapExprs_on {p q : Profile} {f : Expr → Expr} {Q : Expr → Prop}
    (hx : ∀ e, Q e → Expr.Exact p (f e) e)
    (hr : ∀ e row, Q e → (f e).RaisesOn p row → e.RaisesOn q row) {cat : Catalog}
    (hq : ∀ r : Rel, ¬r.Raises q cat → r.eval cat q.impl = r.eval cat) {r : Rel}
    (hQ : ∀ e ∈ r.mappedExprs, Q e) (h : (r.mapExprs f).Raises p cat) : r.Raises q cat :=
  raises_mapExprs_rows (R := fun _ => True) (fun e he row _ v hv => hx e he row v hv)
    (fun e row he _ => hr e row he) hq (Rel.exprRows_true cat r) hQ h

theorem Rel.raises_mapExprs {p q : Profile} {f : Expr → Expr} (hx : ∀ e, Expr.Exact p (f e) e)
    (hr : ∀ e row, (f e).RaisesOn p row → e.RaisesOn q row) {cat : Catalog}
    (hq : ∀ r : Rel, ¬r.Raises q cat → r.eval cat q.impl = r.eval cat) {r : Rel}
    (h : (r.mapExprs f).Raises p cat) : r.Raises q cat :=
  raises_mapExprs_on (Q := fun _ => True) (fun e _ => hx e) (fun e row _ => hr e row) hq
    (fun _ _ => trivial) h

/-- A lowered expression raises only where the reference does (`agree`), for a
table whose entries are exact (ruling 252). -/
theorem Lowering.lowerE_raises {p : Profile} {L : Lowering p} (hL : L.Total) (hX : L.AllExact)
    (hN : L.NoneOnDbl) (e : Expr) (row : Row)
    (h : (L.lowerE e).RaisesOn p row) : e.RaisesOn Profile.reference row := by
  obtain ⟨t, ht⟩ := Option.isSome_iff_exists.mp (lower_isSome hL e)
  have hc := L.lower_correct e t ht row (exactOn_of_allExact hX e) (.inl (dblFree_of_noneOnDbl hN e))
  simp only [lowerE, ht, Option.getD_some, Expr.RaisesOn] at h ⊢
  revert h hc
  cases t.evalP p row <;> cases e.evalP Profile.reference row <;>
    simp [Outcome.Agree, Outcome.err?]

/-- **A lowered plan raises only where the reference may.** -/
theorem Lowering.lowerRel_raises {p : Profile} {L : Lowering p} (hL : L.Total) (hX : L.AllExact)
    (hN : L.NoneOnDbl) {cat : Catalog} {r : Rel} (h : (L.lowerRel r).Raises p cat) :
    r.Raises Profile.reference cat :=
  Rel.raises_mapExprs (lowerE_exact hL hN) (lowerE_raises hL hX hN)
    (fun _ h => Rel.evalI_reference h) h

/-- A lowered expression raises only where the reference does, wherever the
partial table lowers it and its entries agree on the row's values (`Lowering.ExactRow`,
ruling 296). -/
theorem Lowering.lowerE_raises_row {p : Profile} (L : Lowering p) {e : Expr}
    (he : (L.lower e).isSome) {row : Row} (hX : L.ExactRow e row) (hD : L.ArgsOk e row)
    (h : (L.lowerE e).RaisesOn p row) : e.RaisesOn Profile.reference row := by
  obtain ⟨t, ht⟩ := Option.isSome_iff_exists.mp he
  have hc := L.lower_correct_row e t ht row hX hD
  simp only [lowerE, ht, Option.getD_some, Expr.RaisesOn] at h ⊢
  revert h hc
  cases t.evalP p row <;> cases e.evalP Profile.reference row <;>
    simp [Outcome.Agree, Outcome.err?]

/-- A lowered expression raises only where the reference does, wherever the
partial table lowers it and its entries are exact. -/
theorem Lowering.lowerE_raises_of {p : Profile} (L : Lowering p) {e : Expr}
    (he : (L.lower e).isSome) (hX : L.exactOn e = true) (row : Row) (hD : L.ArgsOk e row)
    (h : (L.lowerE e).RaisesOn p row) : e.RaisesOn Profile.reference row :=
  L.lowerE_raises_row he (exactRow_of_exactOn hX row) hD h

/-- **A plan the partial table lowers raises only where the reference may**,
as `Lowering.lowerRel_raises` for a table that need not be total, nor exact but
on the rows the plan evaluates its own expressions on (`Lowering.ExactRow`, ruling
296): for a table whose every entry is exact, `Lowering.exactOn_of_allExact`; for
the plan's expressions, `Lowering.lowerRel?_raises`; for operands an analysis bounds,
`Lowering.lowerRel?_raises_bounds`. -/
theorem Lowering.lowerRel?_raises_at {p : Profile} {L : Lowering p}
    (hN : L.NoneOnDbl) {cat : Catalog} {r r' : Rel}
    (hx : r.ExprRowsAt (fun e row => L.ExactRow e row) cat) (hr : L.lowerRel? r = .ok r')
    (h : r'.Raises p cat) : r.Raises Profile.reference cat := by
  unfold lowerRel? at hr
  split at hr
  · rename_i hall
    cases hr
    exact Rel.raises_mapExprs_at (P := fun e row => (L.lower e).isSome = true ∧ L.ExactRow e row)
      (fun e _ he => L.lowerE_exactAt_of he.1 (.inl (dblFree_of_noneOnDbl hN e)))
      (fun e _ he => L.lowerE_raises_row he.1 he.2 (.inl (dblFree_of_noneOnDbl hN e)))
      (fun _ h => Rel.evalI_reference h)
      (hx.imp_mapped (fun _ _ hs hX => ⟨hs, hX⟩) fun e he => List.all_eq_true.mp hall e he) h
  · cases hr

/-- **A plan the partial table lowers raises only where the reference may**, its own
expressions lowered by exact entries (`exactOn`, ruling 277). -/
theorem Lowering.lowerRel?_raises {p : Profile} {L : Lowering p}
    (hN : L.NoneOnDbl) {cat : Catalog} {r r' : Rel}
    (hx : ∀ e ∈ r.mappedExprs, L.exactOn e = true) (hr : L.lowerRel? r = .ok r')
    (h : r'.Raises p cat) : r.Raises Profile.reference cat :=
  L.lowerRel?_raises_at hN (((Rel.exprRowsAt_of (Rel.exprRows_true cat r) hx).imp_mapped
    (Q := fun _ => True) fun _ row _ h => exactRow_of_exactOn h.1 row) fun _ _ => trivial) hr h

/-- Every expression of the plan is lowered by exact entries (`Lowering.exactOn`):
decidable, and for Spark's table false exactly where the plan calls IEEE
division, whose entry is one-sided (ruling 277). -/
def Rel.ExactOnB {p : Profile} (r : Rel) (L : Lowering p) : Bool := r.mappedExprs.all L.exactOn

theorem Rel.exactOn_of_exactOnB {p : Profile} {L : Lowering p} {r : Rel}
    (h : r.ExactOnB L = true) : ∀ e ∈ r.mappedExprs, L.exactOn e = true :=
  List.all_eq_true.mp h

/-- `Rel.ConstsDbl` as a check: the checker runs it on every plan (ruling 277 Q2). -/
def Rel.constsDblB (r : Rel) : Bool := r.litDbl && r.mappedExprs.all Expr.litDbl

omit [Boxes.Ambient] in
/-- The first constant of an expression that is not a double's code: the
checker's error names it. -/
def Expr.nonDblLit? : Expr → Option Value
  | .lit v => if v.dbl then none else some v
  | .field _ => none
  | .un _ a => a.nonDblLit?
  | .bin _ a b => a.nonDblLit? <|> b.nonDblLit?
  | .ifThen c t e => c.nonDblLit? <|> t.nonDblLit? <|> e.nonDblLit?
  | .hof _ l b => l.nonDblLit? <|> b.nonDblLit?

omit [Boxes.Ambient] in
/-- Where `Rel.constsDblB` fails, the constant that fails it, as text. -/
def Rel.nonDblLit (r : Rel) : String :=
  if !r.litDbl then "a VALUES row or a window default"
  else ((r.mappedExprs.findSome? Expr.nonDblLit?).map reprStr).getD "none"

omit [Boxes.Ambient] in
theorem Rel.constsDbl_of_constsDblB {r : Rel} (h : r.constsDblB = true) : r.ConstsDbl := by
  simp only [Rel.constsDblB, Bool.and_eq_true, List.all_eq_true] at h
  exact h

/-- **A plan the partial table lowers raises only where the reference may, on
doubles**: `Lowering.lowerRel?_raises` for a table whose entries need not all
be exact or stated on every value. The plan's own expressions are exact
(`exactOn`), and on a catalog of doubles a plan with doubles for constants is
evaluated on rows of doubles only (`Rel.exprRows_dbl`), where every entry
agrees (ruling 277). -/
theorem Lowering.lowerRel?_raises_dbl {p : Profile} {L : Lowering p} {cat : Catalog}
    (hcat : cat.Dbl) {r r' : Rel} (hc : r.ConstsDbl)
    (hx : ∀ e ∈ r.mappedExprs, L.exactOn e = true) (hr : L.lowerRel? r = .ok r')
    (h : r'.Raises p cat) : r.Raises Profile.reference cat := by
  unfold lowerRel? at hr
  split at hr
  · rename_i hall
    cases hr
    exact Rel.raises_mapExprs_rows
      (Q := fun e => (L.lower e).isSome = true ∧ e.litDbl = true ∧ L.exactOn e = true)
      (R := Row.Dbl) (fun _ he _ hrow => L.lowerE_exactAt_of he.1 (.inr ⟨hrow, he.2.1⟩))
      (fun e row he hrow => L.lowerE_raises_of he.1 he.2.2 row (.inr ⟨hrow, he.2.1⟩))
      (fun _ h => Rel.evalI_reference h) (Rel.exprRows_dbl hcat r hc.1)
      (fun e he => ⟨List.all_eq_true.mp hall e he, hc.2 e he, hx e he⟩) h
  · cases hr

omit [Boxes.Ambient] in
/-- Each expression of a mapped plan is the map of one of the plan's own (a
measure's sort keys stay columns). -/
theorem Rel.mem_mappedExprs_mapExprs {f : Expr → Expr} (hf : ∀ i, f (.field i) = .field i) :
    ∀ (r : Rel) {e' : Expr}, e' ∈ (r.mapExprs f).mappedExprs → ∃ e ∈ r.mappedExprs, f e = e'
  | .read _, _, h | .values _ _, _, h => by simp [mapExprs, mappedExprs] at h
  | .filter r c, _, h => by
    simp only [mapExprs, mappedExprs, List.mem_cons] at h
    rcases h with rfl | h
    · exact ⟨c, List.mem_cons_self .., rfl⟩
    · obtain ⟨e, he, rfl⟩ := mem_mappedExprs_mapExprs hf r h
      exact ⟨e, List.mem_cons_of_mem _ he, rfl⟩
  | .project r es, _, h => by
    simp only [mapExprs, mappedExprs, List.mem_append, List.mem_map] at h
    rcases h with ⟨e, he, rfl⟩ | h
    · exact ⟨e, List.mem_append_left _ he, rfl⟩
    · obtain ⟨e, he, rfl⟩ := mem_mappedExprs_mapExprs hf r h
      exact ⟨e, List.mem_append_right _ he, rfl⟩
  | .emit r _, _, h | .fetch r _ _, _, h | .orderBy r _, _, h | .distinct r, _, h
  | .unnest r _, _, h | .window r _ _ _, _, h => by
    simp only [mapExprs, mappedExprs] at h
    exact mem_mappedExprs_mapExprs hf r h
  | .cross a b, _, h | .unionAll a b, _, h => by
    simp only [mapExprs, mappedExprs, List.mem_append] at h
    rcases h with h | h
    · obtain ⟨e, he, rfl⟩ := mem_mappedExprs_mapExprs hf a h
      exact ⟨e, List.mem_append_left _ he, rfl⟩
    · obtain ⟨e, he, rfl⟩ := mem_mappedExprs_mapExprs hf b h
      exact ⟨e, List.mem_append_right _ he, rfl⟩
  | .join a b _ on, _, h | .semi a b _ on, _, h => by
    simp only [mapExprs, mappedExprs, List.mem_cons, List.mem_append] at h
    rcases h with rfl | h | h
    · exact ⟨on, List.mem_cons_self .., rfl⟩
    · obtain ⟨e, he, rfl⟩ := mem_mappedExprs_mapExprs hf a h
      exact ⟨e, List.mem_cons_of_mem _ (List.mem_append_left _ he), rfl⟩
    · obtain ⟨e, he, rfl⟩ := mem_mappedExprs_mapExprs hf b h
      exact ⟨e, List.mem_cons_of_mem _ (List.mem_append_right _ he), rfl⟩
  | .aggregate r gs ms, _, h => by
    simp only [mapExprs, mappedExprs, List.mem_append, List.mem_flatMap, List.mem_map] at h
    rcases h with (⟨e, he, rfl⟩ | ⟨m', ⟨m, hm, rfl⟩, he'⟩) | h
    · exact ⟨e, List.mem_append_left _ (List.mem_append_left _ he), rfl⟩
    · obtain ⟨e, he, rfl⟩ := Measure.mem_mapExpr_exprs hf he'
      exact ⟨e, List.mem_append_left _ (List.mem_append_right _ (List.mem_flatMap.mpr ⟨m, hm, he⟩)),
        rfl⟩
    · obtain ⟨e, he, rfl⟩ := mem_mappedExprs_mapExprs hf r h
      exact ⟨e, List.mem_append_right _ he, rfl⟩

/-- The expressions of a plan the partial table lowers are lowered ones. -/
theorem Lowering.mem_lowerRel? {p : Profile} {L : Lowering p} {r r' : Rel}
    (hr : L.lowerRel? r = .ok r') {e' : Expr} (he' : e' ∈ r'.mappedExprs) :
    ∃ e t, L.lower e = some t ∧ e' = t := by
  unfold lowerRel? at hr
  split at hr
  · rename_i hall
    cases hr
    obtain ⟨e, he, rfl⟩ := Rel.mem_mappedExprs_mapExprs (f := L.lowerE) (fun _ => rfl) _ he'
    obtain ⟨t, ht⟩ := Option.isSome_iff_exists.mp (List.all_eq_true.mp hall e he)
    exact ⟨e, t, ht, by simp [lowerE, ht]⟩
  · cases hr

/-! ## The functions a lowered expression calls -/

omit [Boxes.Ambient] in
theorem Expr.ctors_shift (n : Nat) : ∀ e : Expr, (e.shift n).ctors = e.ctors
  | .lit _ | .field _ => rfl
  | .un f a => by simp [Expr.shift, Expr.ctors, Expr.ctors_shift n a]
  | .bin f a b => by simp [Expr.shift, Expr.ctors, Expr.ctors_shift n a, Expr.ctors_shift n b]
  | .ifThen c t e => by
    simp [Expr.shift, Expr.ctors, Expr.ctors_shift n c, Expr.ctors_shift n t, Expr.ctors_shift n e]
  | .hof f l b => by simp [Expr.shift, Expr.ctors, Expr.ctors_shift n l, Expr.ctors_shift (n + 1) b]

omit [Boxes.Ambient] in
/-- A substitution calls only its template's functions and its arguments'. -/
theorem Expr.not_mem_ctors_subst {c : Functions.Ctor} :
    ∀ {t : Expr} {σ : List Expr}, c ∉ t.ctors → (∀ s ∈ σ, c ∉ s.ctors) → c ∉ (t.subst σ).ctors
  | .lit _, _, _, _ => by simp [Expr.subst, Expr.ctors]
  | .field i, σ, _, hσ => by
    simp only [Expr.subst, List.getD_eq_getElem?_getD]
    cases hi : σ[i]? with
    | none => simp [Expr.ctors]
    | some s => exact hσ s (List.mem_of_getElem? hi)
  | .un f a, σ, ht, hσ => by
    simp only [Expr.ctors, List.mem_cons, not_or] at ht
    simp only [Expr.subst, Expr.ctors, List.mem_cons, not_or]
    exact ⟨ht.1, not_mem_ctors_subst ht.2 hσ⟩
  | .bin f a b, σ, ht, hσ => by
    simp only [Expr.ctors, List.mem_cons, List.mem_append, not_or] at ht
    simp only [Expr.subst, Expr.ctors, List.mem_cons, List.mem_append, not_or]
    exact ⟨ht.1, not_mem_ctors_subst ht.2.1 hσ, not_mem_ctors_subst ht.2.2 hσ⟩
  | .ifThen c' t e, σ, ht, hσ => by
    simp only [Expr.ctors, List.mem_append, not_or] at ht
    simp only [Expr.subst, Expr.ctors, List.mem_append, not_or]
    exact ⟨⟨not_mem_ctors_subst ht.1.1 hσ, not_mem_ctors_subst ht.1.2 hσ⟩,
      not_mem_ctors_subst ht.2 hσ⟩
  | .hof f l b, σ, ht, hσ => by
    simp only [Expr.ctors, List.mem_append, not_or] at ht
    simp only [Expr.subst, Expr.ctors, List.mem_append, not_or]
    refine ⟨not_mem_ctors_subst ht.1 hσ, not_mem_ctors_subst ht.2 fun s hs => ?_⟩
    simp only [List.mem_cons, List.mem_map] at hs
    rcases hs with rfl | ⟨s0, hs0, rfl⟩
    · simp [Expr.ctors]
    · rw [Expr.ctors_shift]; exact hσ s0 hs0

/-- **A lowered expression calls a function only where an entry's template
does**: a call `c` that no template makes is in no lowered expression. -/
theorem Lowering.lower_not_mem_ctors {p : Profile} {L : Lowering p} {c : Functions.Ctor}
    (hu : ∀ f en, L.un f = some en → c ∉ en.tmpl.ctors)
    (hb : ∀ f en, L.bin f = some en → c ∉ en.tmpl.ctors) :
    ∀ {e t : Expr}, L.lower e = some t → c ∉ t.ctors
  | .lit _, t, h | .field _, t, h => by
    simp only [lower, lowerWith, Option.some.injEq] at h; subst h; simp [Expr.ctors]
  | .un f a, t, h => by
    simp only [lower, lowerWith, Expr.keepGuards_all] at h
    cases hen : L.un f with
    | none => simp [hen] at h
    | some en =>
      cases ha : L.lowerWith (fun _ => true) a with
      | none => simp [hen, ha] at h
      | some a' =>
        simp [hen, ha] at h
        subst h
        exact Expr.not_mem_ctors_subst (hu f en hen)
          (by simpa using lower_not_mem_ctors hu hb (e := a) ha)
  | .bin f a b, t, h => by
    simp only [lower, lowerWith, Expr.keepGuards_all] at h
    cases hen : L.bin f with
    | none => simp [hen] at h
    | some en =>
      cases ha : L.lowerWith (fun _ => true) a with
      | none => simp [hen, ha] at h
      | some a' =>
        cases hb' : L.lowerWith (fun _ => true) b with
        | none => simp [hen, ha, hb'] at h
        | some b' =>
          simp [hen, ha, hb'] at h
          subst h
          refine Expr.not_mem_ctors_subst (hb f en hen) fun s hs => ?_
          simp only [List.mem_cons, List.mem_nil_iff, or_false] at hs
          rcases hs with rfl | rfl
          · exact lower_not_mem_ctors hu hb (e := a) ha
          · exact lower_not_mem_ctors hu hb (e := b) hb'
  | .ifThen c' t' e', t, h => by
    simp only [lower, lowerWith] at h
    cases hc : L.lowerWith (fun _ => true) c' with
    | none => simp [hc] at h
    | some c1 =>
      cases ht : L.lowerWith (fun _ => true) t' with
      | none => simp [hc, ht] at h
      | some t1 =>
        cases he : L.lowerWith (fun _ => true) e' with
        | none => simp [hc, ht, he] at h
        | some e1 =>
          simp [hc, ht, he] at h
          subst h
          simp only [Expr.ctors, List.mem_append, not_or]
          exact ⟨⟨lower_not_mem_ctors hu hb (e := c') hc, lower_not_mem_ctors hu hb (e := t') ht⟩,
            lower_not_mem_ctors hu hb (e := e') he⟩
  | .hof f l b, t, h => by
    simp only [lower, lowerWith] at h
    cases hl : L.lowerWith (fun _ => true) l with
    | none => simp [hl] at h
    | some l1 =>
      cases hb' : L.lowerWith (fun _ => true) b with
      | none => simp [hl, hb'] at h
      | some b1 =>
        simp [hl, hb'] at h
        subst h
        simp only [Expr.ctors, List.mem_append, not_or]
        exact ⟨lower_not_mem_ctors hu hb (e := l) hl, lower_not_mem_ctors hu hb (e := b) hb'⟩

/-! ## Dropping guards in a plan -/

/-- `Rel.evalI_mapExprs` where `f` is exact only on rows whose issues satisfy
`P`: when every issue the plan meets (`Rel.HasIssue`, on the rows of
`Rel.loose`) satisfies `P`, and the mapped plan does not raise, it computes
`Rel.eval`. -/
theorem Rel.evalI_mapExprs_of {p : Profile} {f : Expr → Expr} {P : Issue → Prop}
    (hx : ∀ e row, (∀ q ∈ e.issues row, P q.1) → Expr.ExactAt p (f e) e row)
    {cat : Catalog} :
    ∀ {u : Bool} {r : Rel}, r.looseSub = true → (∀ q, r.HasIssue cat u q → P q.1) →
      ¬(r.mapExprs f).Raises p cat → (r.mapExprs f).eval cat p.impl = r.eval cat
  | _, .read _, _, _, _ | _, .values _ _, _, _, _ => rfl
  | _, .unnest _ _, hs, _, _ => by simp [looseSub] at hs
  | _, .filter r c, hs, hP, h => by
    simp only [mapExprs, Raises, not_or, not_exists, not_and] at h
    have ih := evalI_mapExprs_of hx (u := true) (r := r) hs (fun q hq => hP q (.inl hq)) h.1
    have h2 := h.2; rw [ih] at h2
    simp only [mapExprs, eval, ih]
    exact List.filter_congr fun row hr => by
      rw [(hx c row fun q hq => hP q (.inr ⟨row, mem_loose (r := r) hs row hr, hq⟩)).eq (h2 row hr)]
  | u, .project r es, hs, hP, h => by
    simp only [mapExprs, Raises, not_or, not_exists, not_and] at h
    have ih := evalI_mapExprs_of hx (u := u) (r := r) hs (fun q hq => hP q (.inl hq)) h.1
    have h2 := h.2; rw [ih] at h2
    simp only [mapExprs, eval, ih, List.map_map]
    exact List.map_congr_left fun row hr => congrArg (row ++ ·) (List.map_congr_left fun e he =>
      (hx e row fun q hq => hP q (.inr ⟨row, mem_loose_if (r := r) hs u hr, e, he, hq⟩)).eq
        (h2 row hr (f e) (List.mem_map_of_mem he)))
  | u, .emit r _, hs, hP, h | u, .orderBy r _, hs, hP, h | u, .distinct r, hs, hP, h => by
    simp only [mapExprs, Raises] at h
    simp only [mapExprs, eval, evalI_mapExprs_of hx (u := u) (r := r) hs hP h]
  | u, .window r _ _ _, hs, hP, h => by
    simp only [looseSub] at hs
    simp only [mapExprs, Raises] at h
    simp only [mapExprs, eval, evalI_mapExprs_of hx (u := u) (r := r) hs (fun q hq => hP q (.inl hq)) h]
  | u, .fetch r _ cnt, hs, hP, h => by
    simp only [looseSub] at hs
    simp only [mapExprs, Raises] at h
    have ih := evalI_mapExprs_of hx (u := u) (r := r) hs hP h
    cases cnt <;> simp only [mapExprs, eval, ih]
  | u, .cross a b, hs, hP, h | u, .unionAll a b, hs, hP, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [mapExprs, Raises, not_or] at h
    simp only [mapExprs, eval,
      evalI_mapExprs_of hx (u := u) (r := a) hs.1 (fun q hq => hP q (.inl hq)) h.1,
      evalI_mapExprs_of hx (u := u) (r := b) hs.2 (fun q hq => hP q (.inr hq)) h.2]
  | _, .join a b .inner on, hs, hP, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [mapExprs, Raises, not_or, not_exists, not_and] at h
    have iha := evalI_mapExprs_of hx (u := true) (r := a) hs.1 (fun q hq => hP q (.inl hq)) h.1
    have ihb := evalI_mapExprs_of hx (u := true) (r := b) hs.2
      (fun q hq => hP q (.inr (.inl hq))) h.2.1
    have h2 := h.2.2; rw [iha, ihb] at h2
    simp only [mapExprs, eval, iha, ihb]
    exact List.filter_congr fun row hr => by
      obtain ⟨x, hx', y, hy, rfl⟩ := mem_crossRows.mp hr
      rw [(hx on (x ++ y) fun q hq => hP q (.inr (.inr
        ⟨x, mem_loose hs.1 x hx', y, mem_loose hs.2 y hy, hq⟩))).eq (h2 x hx' y hy)]
  | _, .join a b .left on, hs, hP, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [mapExprs, Raises, not_or, not_exists, not_and] at h
    have iha := evalI_mapExprs_of hx (u := true) (r := a) hs.1 (fun q hq => hP q (.inl hq)) h.1
    have ihb := evalI_mapExprs_of hx (u := true) (r := b) hs.2
      (fun q hq => hP q (.inr (.inl hq))) h.2.1
    have h2 := h.2.2; rw [iha, ihb] at h2
    simp only [mapExprs, eval, iha, ihb, arity_mapExprs]
    exact flatMap_congr fun x hx' => leftJoinRowI_map fun y hy =>
      (hx on (x ++ y) fun q hq => hP q (.inr (.inr
        ⟨x, mem_loose hs.1 x hx', y, mem_loose hs.2 y hy, hq⟩))).eq (h2 x hx' y hy)
  | _, .semi a b _ on, hs, hP, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [mapExprs, Raises, not_or, not_exists, not_and] at h
    have iha := evalI_mapExprs_of hx (u := true) (r := a) hs.1 (fun q hq => hP q (.inl hq)) h.1
    have ihb := evalI_mapExprs_of hx (u := true) (r := b) hs.2
      (fun q hq => hP q (.inr (.inl hq))) h.2.1
    have h2 := h.2.2; rw [iha, ihb] at h2
    simp only [mapExprs, eval, iha, ihb]
    exact List.filter_congr fun x hx' => by
      rw [hasMatchI_map fun y hy => (hx on (x ++ y) fun q hq => hP q (.inr (.inr
        ⟨x, mem_loose hs.1 x hx', y, mem_loose hs.2 y hy, hq⟩))).eq (h2 x hx' y hy)]
  | u, .aggregate r gs ms, hs, hP, h => by
    simp only [looseSub] at hs
    simp only [mapExprs, Raises, not_or, not_exists, not_and] at h
    have ih := evalI_mapExprs_of hx (u := u) (r := r) hs (fun q hq => hP q (.inl hq)) h.1
    have h2 := h.2; rw [ih] at h2
    simp only [mapExprs, eval, ih]
    exact aggregateEval_mapExpr_of_exact (fun row hr e he => hx e row fun q hq =>
      hP q (.inr (.inl ⟨row, mem_loose_if (r := r) hs u hr, e, he, hq⟩))) h2

/-- **Dropping the guards of issues a plan never meets is sound.** Where
every issue the plan meets (`Rel.HasIssue`) is assumed or has its guard kept,
and the lowered plan does not raise, the engine's functions give `Rel.eval`'s
rows, on every catalog. With the guards of the issues the checker cannot rule
out kept, data that breaks a precondition makes the run raise, as the
reference does, rather than return the engine's own value. -/
theorem Lowering.lowerRelWith_sound {p : Profile} {L : Lowering p} (hL : L.Total)
    (hX : L.AllExact) (hN : L.NoneOnDbl)
    {keep : String → Bool} (hG : L.GuardsFor keep) {cat : Catalog} {r : Rel}
    (hs : r.looseSub = true)
    (hk : ∀ q, r.HasIssue cat false q → q.1.assumed = true ∨ keep q.1.name = true)
    (h : ¬(L.lowerRelWith keep r).Raises p cat) :
    (L.lowerRelWith keep r).eval cat p.impl = r.eval cat :=
  Rel.evalI_mapExprs_of (P := fun i => i.assumed = true ∨ keep i.name = true)
    (fun e row he => lowerEWith_exactAt hL hG e row he (exactOn_of_allExact hX e)
      (.inl (dblFree_of_noneOnDbl hN e))) hs hk h

/-- **`Lowering.lowerRelWith_sound` from the checker's report**, in the shape of
`Rel.guardFree_sound`: on a catalog that satisfies the preconditions, a guard
may be dropped for every issue `Rel.mayIssues` does not report. -/
theorem Lowering.lowerRelWith_mayIssues_sound {p : Profile} {L : Lowering p} (hL : L.Total)
    (hX : L.AllExact) (hN : L.NoneOnDbl) {keep : String → Bool} (hG : L.GuardsFor keep) {cat : Catalog} (hcat : cat.WF)
    {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {r : Rel} (hwf : r.WF cat) (hsmall : r.Small cat) (hs : r.looseSub = true)
    (hm : (r.mayIssues cat A F T false).all (fun q => q.1.assumed || keep q.1.name) = true)
    (h : ¬(L.lowerRelWith keep r).Raises p cat) :
    (L.lowerRelWith keep r).eval cat p.impl = r.eval cat :=
  lowerRelWith_sound hL hX hN hG hs (fun q hq => by
    have := List.all_eq_true.mp hm q (Rel.mayIssues_sound hcat hA hF hT hwf hsmall q hq)
    simpa only [Bool.or_eq_true] using this) h

end Substrait
