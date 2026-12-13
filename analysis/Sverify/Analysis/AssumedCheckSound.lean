import Sverify.Analysis.AssumedCheck

/-!
# The check of the assumed issues is sound at expression sites (#4020)

Where the check of an overflow to `±∞` passes, no such overflow occurs at an
expression site of the plan: a filter, a projection, a join condition, or an
aggregate's grouping expression, argument or filter (`assumedCheck_sound`).

* `Rel.ExprIssue`: the clauses of `Rel.HasIssue` an expression raises, through
  every operator. A window has none of its own; its input's count.
* `Rel.ExprIssue.hasIssue` and `Rel.HasIssue.exprIssue`: `ExprIssue` is
  `HasIssue` for an overflow to `±∞` whose expression is no measure's argument
  (`Rel.aggArgs`, ruling 444, amendment C).
* `Rel.assumedSites_of_exprIssue`: such an issue has a site whose flag holds
  on one of the site's rows (`Expr.assumedFlag_of_issue`).
* `assumedCheck_sound`: that site's verdict is `1`, so a check whose values
  are never `1` rules the issue out.

Not proved here, and named: an aggregate's or a window's own `±∞`
(`Measure.infCheck`, the frames) and the widths of the `SUM` sites
(`Measure.wide`). For `SUM(x * y)`, the issue `(.infinite, x * y)` is both the
row's overflow and the sum's. `assumedCheck_sound` covers the row's, and the
bridge `Rel.HasIssue.exprIssue` says nothing there, as `x * y` is a measure's
argument.

A window's frames show why they stay out. A window `SUM` over a frame of tied
rows sums the rows of one tie order, and another order's frame may hold other
rows. The check sees the frames of the order it runs in, and the run's own
`sumWraps` guard (on Spark, ANSI) stops an overflow under another.
-/

namespace Substrait

variable [Boxes.Ambient]

/-- **The issues an expression site raises**: `Rel.HasIssue`'s filter,
projection, join-condition and aggregate clauses for the expressions they
evaluate, without its measure clauses. -/
def Rel.ExprIssue (cat : Catalog) : Bool → Rel → Issue × Expr → Prop
  | _, .read _, _ | _, .values _ _, _ => False
  | _, .filter r c, p => r.ExprIssue cat true p ∨ ∃ row ∈ r.loose.eval cat, p ∈ c.issues row
  | u, .project r es, p => r.ExprIssue cat u p ∨
      ∃ row ∈ (if u then r.loose else r).eval cat, ∃ e ∈ es, p ∈ e.issues row
  | u, .emit r _, p | u, .fetch r _ _, p | u, .orderBy r _, p
  | u, .distinct r, p | u, .unnest r _, p | u, .window r _ _ _, p => r.ExprIssue cat u p
  | u, .cross a b, p | u, .unionAll a b, p => a.ExprIssue cat u p ∨ b.ExprIssue cat u p
  | _, .join a b _ on, p | _, .semi a b _ on, p => a.ExprIssue cat true p ∨ b.ExprIssue cat true p ∨
      ∃ x ∈ a.loose.eval cat, ∃ y ∈ b.loose.eval cat, p ∈ on.issues (x ++ y)
  | u, .aggregate r gs ms, p => r.ExprIssue cat u p ∨
      ∃ row ∈ (if u then r.loose else r).eval cat, ∃ e ∈ gs ++ ms.flatMap Measure.exprs,
        p ∈ e.issues row

/-- An expression site's issue is an issue. -/
theorem Rel.ExprIssue.hasIssue {cat : Catalog} :
    ∀ {u : Bool} {r : Rel} {p : Issue × Expr}, r.ExprIssue cat u p → r.HasIssue cat u p
  | _, .read _, _, h | _, .values _ _, _, h => h.elim
  | _, .filter _ _, _, h => h.imp Rel.ExprIssue.hasIssue id
  | _, .project _ _, _, h => h.imp Rel.ExprIssue.hasIssue id
  | _, .emit _ _, _, h | _, .fetch _ _ _, _, h | _, .orderBy _ _, _, h
  | _, .distinct _, _, h | _, .unnest _ _, _, h => Rel.ExprIssue.hasIssue h
  | _, .window _ _ _ _, _, h => .inl (Rel.ExprIssue.hasIssue h)
  | _, .cross _ _, _, h | _, .unionAll _ _, _, h =>
    h.imp Rel.ExprIssue.hasIssue Rel.ExprIssue.hasIssue
  | _, .join _ _ _ _, _, h | _, .semi _ _ _ _, _, h =>
    h.imp Rel.ExprIssue.hasIssue (Or.imp Rel.ExprIssue.hasIssue id)
  | _, .aggregate _ _ _, _, h => h.imp Rel.ExprIssue.hasIssue .inl

/-- **The bridge**: an overflow to `±∞` whose expression is no measure's
argument is an expression site's issue. A measure clause of `Rel.HasIssue`
names a measure's argument, or an issue other than `.infinite`. -/
theorem Rel.HasIssue.exprIssue {cat : Catalog} :
    ∀ {u : Bool} {r : Rel} {p : Issue × Expr}, r.HasIssue cat u p → p.1 = .infinite →
      p.2 ∉ r.aggArgs → r.ExprIssue cat u p
  | _, .read _, _, h, _, _ | _, .values _ _, _, h, _, _ => h.elim
  | _, .filter _ _, _, h, hp, ha => h.imp (Rel.HasIssue.exprIssue · hp ha) id
  | _, .project _ _, _, h, hp, ha => h.imp (Rel.HasIssue.exprIssue · hp ha) id
  | _, .emit _ _, _, h, hp, ha | _, .fetch _ _ _, _, h, hp, ha | _, .orderBy _ _, _, h, hp, ha
  | _, .distinct _, _, h, hp, ha | _, .unnest _ _, _, h, hp, ha => Rel.HasIssue.exprIssue h hp ha
  | _, .window _ _ _ _, _, h, hp, ha => by
    simp only [Rel.aggArgs, List.mem_append, not_or, List.mem_map] at ha
    rcases h with h | ⟨_, _, _, rfl, _⟩ | ⟨_, _, rfl, _⟩ | ⟨m, hm, rfl, _⟩
    · exact Rel.HasIssue.exprIssue h hp ha.1
    · cases hp
    · cases hp
    · exact (ha.2 ⟨m, hm, rfl⟩).elim
  | _, .cross _ _, _, h, hp, ha | _, .unionAll _ _, _, h, hp, ha => by
    simp only [Rel.aggArgs, List.mem_append, not_or] at ha
    exact h.imp (Rel.HasIssue.exprIssue · hp ha.1) (Rel.HasIssue.exprIssue · hp ha.2)
  | _, .join _ _ _ _, _, h, hp, ha | _, .semi _ _ _ _, _, h, hp, ha => by
    simp only [Rel.aggArgs, List.mem_append, not_or] at ha
    exact h.imp (Rel.HasIssue.exprIssue · hp ha.1) (Or.imp (Rel.HasIssue.exprIssue · hp ha.2) id)
  | _, .aggregate _ _ _, _, h, hp, ha => by
    simp only [Rel.aggArgs, List.mem_append, not_or, List.mem_map] at ha
    rcases h with h | h | ⟨_, _, _, rfl, _⟩ | ⟨_, _, rfl, _⟩ | ⟨m, hm, rfl, _⟩
    · exact .inl (Rel.HasIssue.exprIssue h hp ha.1)
    · exact .inr h
    · cases hp
    · cases hp
    · exact (ha.2 ⟨m, hm, rfl⟩).elim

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
theorem Rel.assumedSites_of_exprIssue {cat : Catalog} {p : Issue × Expr} (hp : p.1 = .infinite) :
    ∀ {u : Bool} {r : Rel}, r.ExprIssue cat u p →
      ∃ s ∈ r.assumedSites cat p u, ∃ row ∈ s.1.eval cat, (s.2.eval row).isTrue = true
  | _, .read _, h | _, .values _ _, h => h.elim
  | _, .filter r c, h => by
    rcases h with h | ⟨row, hrow, hi⟩
    · obtain ⟨s, hs, hrest⟩ := Rel.assumedSites_of_exprIssue hp h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨g, hg, ht⟩ := Expr.assumedFlag_of_issue hp c hi
      obtain ⟨f, hf, hft⟩ := mem_exprSite (r := r.loose) (List.mem_singleton_self c) hg ht
      exact ⟨(r.loose, f), by simp [Rel.assumedSites, hf], row, hrow, hft⟩
  | u, .project r es, h => by
    rcases h with h | ⟨row, hrow, e, he, hi⟩
    · obtain ⟨s, hs, hrest⟩ := Rel.assumedSites_of_exprIssue hp h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨g, hg, ht⟩ := Expr.assumedFlag_of_issue hp e hi
      obtain ⟨f, hf, hft⟩ := mem_exprSite (r := if u then r.loose else r) he hg ht
      exact ⟨((if u then r.loose else r), f), by simp only [Rel.assumedSites, List.mem_append]; exact .inr hf,
        row, hrow, hft⟩
  | _, .emit _ _, h | _, .fetch _ _ _, h | _, .orderBy _ _, h | _, .distinct _, h
  | _, .unnest _ _, h => by
    obtain ⟨s, hs, hrest⟩ := Rel.assumedSites_of_exprIssue hp h
    exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
  | _, .window _ _ _ _, h => by
    obtain ⟨s, hs, hrest⟩ := Rel.assumedSites_of_exprIssue hp h
    exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
  | _, .cross _ _, h | _, .unionAll _ _, h => by
    rcases h with h | h
    · obtain ⟨s, hs, hrest⟩ := Rel.assumedSites_of_exprIssue hp h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨s, hs, hrest⟩ := Rel.assumedSites_of_exprIssue hp h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
  | _, .join a b _ on, h | _, .semi a b _ on, h => by
    rcases h with h | h | ⟨x, hx, y, hy, hi⟩
    · obtain ⟨s, hs, hrest⟩ := Rel.assumedSites_of_exprIssue hp h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨s, hs, hrest⟩ := Rel.assumedSites_of_exprIssue hp h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨g, hg, ht⟩ := Expr.assumedFlag_of_issue hp on hi
      obtain ⟨f, hf, hft⟩ := mem_exprSite (r := .cross a.loose b.loose) (List.mem_singleton_self on) hg ht
      exact ⟨(.cross a.loose b.loose, f), by simp only [Rel.assumedSites, List.mem_append]; exact .inr hf, x ++ y,
        by simp only [Rel.eval]; exact mem_crossRows.mpr ⟨x, hx, y, hy, rfl⟩, hft⟩
  | u, .aggregate r _ _, h => by
    rcases h with h | ⟨row, hrow, e, he, hi⟩
    · obtain ⟨s, hs, hrest⟩ := Rel.assumedSites_of_exprIssue hp h
      exact ⟨s, by simp [Rel.assumedSites, hs], hrest⟩
    · obtain ⟨g, hg, ht⟩ := Expr.assumedFlag_of_issue hp e hi
      obtain ⟨f, hf, hft⟩ := mem_exprSite (r := if u then r.loose else r) he hg ht
      exact ⟨((if u then r.loose else r), f), by simp only [Rel.assumedSites, List.mem_append]; exact .inl (.inr hf),
        row, hrow, hft⟩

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
    have g00 : (Value.int 0).geT (.int 0) = true := by decide
    have g01 : (Value.int 0).geT (.int 1) = false := by decide
    have g10 : (Value.int 1).geT (.int 0) = true := by decide
    have g11 : (Value.int 1).geT (.int 1) = true := by decide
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
    obtain ⟨b, hb⟩ := List.exists_mem_of_ne_nil _ (crossProd_ne_nil fun y hy => h y (by simp [hy]))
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

/-- **The check is sound at expression sites.** Where the check of the issues
`ps` gives no `1`, no issue of `ps` that is an overflow to `±∞` occurs at an
expression site of `r`. -/
theorem assumedCheck_sound {cat : Catalog} {r : Rel} {ps : List (Issue × Expr)} {q : Rel}
    {idx : List Nat} (hq : assumedCheck cat r ps = some (q, idx))
    (hpass : ∀ row ∈ q.eval cat, Value.int 1 ∉ row) {p : Issue × Expr} (hp : p ∈ ps)
    (hinf : p.1 = .infinite) : ¬ r.ExprIssue cat false p := by
  intro h
  obtain ⟨s, hs, row, hrow, ht⟩ := Rel.assumedSites_of_exprIssue hinf h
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
      obtain ⟨_, -, rfl⟩ := List.mem_map.mp hx
      obtain ⟨v, hv⟩ := Site.verdict_eval_single cat _
      simp [hv]
    have hx : [[Value.int 1]] ∈ (((s0, i0) :: rest).map (·.1.verdict)).map (·.eval cat) :=
      List.mem_map.mpr ⟨s.verdict, List.mem_map.mpr ⟨(s, i), hmem, rfl⟩,
        Site.verdict_eval_one hrow ht⟩
    obtain ⟨row', hrow', hsub⟩ := crossProd_sub hne _ hx [.int 1] (by simp)
    exact hpass row' hrow' (hsub _ (by simp))

/-- **The check rules out an issue at an expression site**, stated on
`Rel.HasIssue`: for an overflow to `±∞` whose expression is no measure's
argument (`Rel.aggArgs`). -/
theorem assumedCheck_sound_hasIssue {cat : Catalog} {r : Rel} {ps : List (Issue × Expr)} {q : Rel}
    {idx : List Nat} (hq : assumedCheck cat r ps = some (q, idx))
    (hpass : ∀ row ∈ q.eval cat, Value.int 1 ∉ row) {p : Issue × Expr} (hp : p ∈ ps)
    (hinf : p.1 = .infinite) (harg : p.2 ∉ r.aggArgs) : ¬ r.HasIssue cat false p :=
  fun h => assumedCheck_sound hq hpass hp hinf (h.exprIssue hinf harg)

end Substrait
