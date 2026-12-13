import Sverify.Analysis.Guards
import Sverify.Analysis.ApproxIssues
import Sverify.Analysis.ProfileImpl

/-!
# Guard elimination over an engine's approximate choices (#2539 C2)

`Rel.guardFree_sound` runs a plan with unchecked functions and gets `Rel.eval`. Here the
same holds of every result an approximate table allows (`Rel.AllowedI t I`): where the
issue analysis over those results (`Rel.mayIssuesA … true`) reports only assumed issues,
a result `t` allows with faithful functions `I` is one it allows with Lean's.

A lowering also rewrites the plan's expressions (`Rel.mapExprs f`): `Rel.AllowedI.mapExprs`
is the theorem for a lowered plan run with functions `J`, where `f` computes each
expression's value with `J` on every row where the expression raises no unassumed issue
(`Expr.MapExact`, which each engine's lowering states, #2539 C3). `Rel.AllowedI.evalI` is its
instance without a lowering (#2539 C2b).
-/

namespace Substrait

variable [Boxes.Ambient]

/-! ## The loose plan has the rows -/

theorem Rel.AllowedI.filter_true {t : ProfileTable} {I : Impl} {cat : Catalog} {r : Rel}
    {i : Relation} (h : r.AllowedI t I cat i) :
    (Rel.filter r (.lit (.bool true))).AllowedI t I cat i :=
  ⟨i, h, (List.filter_eq_self.mpr fun _ _ => by simp [Expr.eval, Value.isTrue]).symm⟩

/-- `loose` of a plan `Rel.looseExact` admits has, for each result `t` allows, one with
the same rows. -/
theorem Rel.looseExact_memI {t : ProfileTable} {cat : Catalog} :
    ∀ {r : Rel}, r.looseExact = true → ∀ {i : Relation}, r.AllowedI t Impl.lean cat i →
      ∃ i', r.loose.AllowedI t Impl.lean cat i' ∧ ∀ row, row ∈ i' ↔ row ∈ i
  | .read _, _, _, h | .values _ _, _, _, h | .fetch _ _ _, _, _, h | .window _ _ _ _, _, _, h
  | .aggregate _ _ _, _, _, h => ⟨_, h, fun _ => .rfl⟩
  | .filter _ _, h, _, _ | .join _ _ .inner _, h, _, _ | .semi _ _ _ _, h, _, _
  | .unnest _ _, h, _, _ | .distinct _, h, _, _ => by simp [looseExact] at h
  | .project r es, h, _, ⟨i, hi, rfl⟩ => by
    obtain ⟨i', hi', he⟩ := looseExact_memI (r := r) h hi
    refine ⟨i'.map fun row => row ++ es.map (·.eval row), ⟨i', hi', rfl⟩, fun row => ?_⟩
    simp only [List.mem_map]
    exact ⟨fun ⟨x, hx, e⟩ => ⟨x, (he x).mp hx, e⟩, fun ⟨x, hx, e⟩ => ⟨x, (he x).mpr hx, e⟩⟩
  | .emit r m, h, _, ⟨i, hi, rfl⟩ => by
    obtain ⟨i', hi', he⟩ := looseExact_memI (r := r) h hi
    refine ⟨i'.map fun row => m.map (row.getD · .null), ⟨i', hi', rfl⟩, fun row => ?_⟩
    simp only [List.mem_map]
    exact ⟨fun ⟨x, hx, e⟩ => ⟨x, (he x).mp hx, e⟩, fun ⟨x, hx, e⟩ => ⟨x, (he x).mpr hx, e⟩⟩
  | .orderBy r _, h, _, ⟨i, hi, hp, _⟩ => by
    obtain ⟨i', hi', he⟩ := looseExact_memI (r := r) h hi
    exact ⟨i', hi', fun row => (he row).trans hp.mem_iff.symm⟩
  | .cross a b, h, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [looseExact, Bool.and_eq_true] at h
    obtain ⟨x', hx', hex⟩ := looseExact_memI h.1 hx
    obtain ⟨y', hy', hey⟩ := looseExact_memI h.2 hy
    refine ⟨crossRows x' y', ⟨x', y', hx', hy', .refl _⟩, fun row => ?_⟩
    rw [hp.mem_iff, mem_crossRows, mem_crossRows]
    exact ⟨fun ⟨u, hu, v, hv, e⟩ => ⟨u, (hex u).mp hu, v, (hey v).mp hv, e⟩,
      fun ⟨u, hu, v, hv, e⟩ => ⟨u, (hex u).mpr hu, v, (hey v).mpr hv, e⟩⟩
  | .unionAll a b, h, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [looseExact, Bool.and_eq_true] at h
    obtain ⟨x', hx', hex⟩ := looseExact_memI h.1 hx
    obtain ⟨y', hy', hey⟩ := looseExact_memI h.2 hy
    refine ⟨x' ++ y', ⟨x', y', hx', hy', .refl _⟩, fun row => ?_⟩
    rw [hp.mem_iff, List.mem_append, List.mem_append, hex, hey]
  | .join a b .left on, h, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [looseExact, Bool.and_eq_true] at h
    obtain ⟨x', hx', hex⟩ := looseExact_memI h.1 hx
    obtain ⟨y', hy', hey⟩ := looseExact_memI h.2 hy
    refine ⟨x'.flatMap fun row => leftJoinRow on (b.loose.arity cat) y' row,
      ⟨x', y', hx', hy'.filter_true, .refl _⟩, fun row => ?_⟩
    rw [hp.mem_iff]
    simp only [List.mem_flatMap, mem_leftJoinRow, loose_arity]
    have hy : ∀ (P : Row → Prop), (∀ z ∈ y', P z) ↔ ∀ z ∈ y, P z :=
      fun P => ⟨fun h z hz => h z ((hey z).mpr hz), fun h z hz => h z ((hey z).mp hz)⟩
    have hy' : ∀ (P : Row → Prop), (∃ z ∈ y', P z) ↔ ∃ z ∈ y, P z :=
      fun P => ⟨fun ⟨z, hz, h⟩ => ⟨z, (hey z).mp hz, h⟩, fun ⟨z, hz, h⟩ => ⟨z, (hey z).mpr hz, h⟩⟩
    constructor
    · rintro ⟨u, hu, hm⟩
      refine ⟨u, (hex u).mp hu, ?_⟩
      rwa [hy', hy] at hm
    · rintro ⟨u, hu, hm⟩
      refine ⟨u, (hex u).mpr hu, ?_⟩
      rwa [hy', hy]

/-! ## The hypothesis on the lowering -/

/-- **`f` is exact on `es` with the functions `J`**: each mapped expression gives, with
`J`, the expression's value with Lean's functions on every row where the expression
raises no unassumed issue. -/
def Expr.MapExact (f : Expr → Expr) (J : Impl) (es : List Expr) : Prop :=
  ∀ e ∈ es, ∀ row, (∀ p ∈ e.issues row, p.1.assumed = true) → (f e).eval row J = e.eval row

theorem Expr.MapExact.sub {f : Expr → Expr} {J : Impl} {es es' : List Expr}
    (h : Expr.MapExact f J es) (hs : ∀ e ∈ es', e ∈ es) : Expr.MapExact f J es' :=
  fun e he => h e (hs e he)

/-- Faithful functions are exact without a lowering. -/
theorem Expr.mapExact_id {I : Impl} (hI : I.Faithful) (es : List Expr) : Expr.MapExact id I es :=
  fun _ _ _ h => Expr.evalI_eq_of hI h

/-- A `SUM`'s result digits (`Measure.sumDigits`) count only where `t` gives an aggregate
an extra behaviour (`AggExtra`): `f` keeps them, or `t` gives none. The identity keeps
them, and an approximate table gives none (`ProfileTable.Approx.noAggExtra`). -/
def Measure.DigitsKept (t : ProfileTable) (f : Expr → Expr) : Prop :=
  (∀ m : Measure, (m.mapExpr f).sumDigits = m.sumDigits) ∨ ∀ fn q vs, ¬AggExtra t fn q vs

theorem Measure.digitsKept_id (t : ProfileTable) : Measure.DigitsKept t id :=
  .inl fun m => by rw [Measure.mapExpr_id]

/-! ## Rows -/

theorem leftJoinRow_mapExpr {J : Impl} {on on' : Expr} {n : Nat} {ys : Relation} {x : Row}
    (h : ∀ y ∈ ys, on'.eval (x ++ y) J = on.eval (x ++ y)) :
    leftJoinRow on' n ys x J = leftJoinRow on n ys x := by
  have : ((ys.map (x ++ ·)).filter fun row => (on'.eval row J).isTrue) =
      (ys.map (x ++ ·)).filter fun row => (on.eval row).isTrue :=
    List.filter_congr fun row hr => by
      obtain ⟨y, hy, rfl⟩ := List.mem_map.mp hr
      rw [h y hy]
  simp only [leftJoinRow, this]

theorem hasMatch_mapExpr {J : Impl} {on on' : Expr} {x : Row} :
    ∀ {ys : Relation}, (∀ y ∈ ys, on'.eval (x ++ y) J = on.eval (x ++ y)) →
      hasMatch on' ys x J = hasMatch on ys x
  | [], _ => rfl
  | y :: ys, h => by
    have ih := hasMatch_mapExpr (ys := ys) fun z hz => h z (by simp [hz])
    simp only [hasMatch, List.any_cons] at ih ⊢
    rw [h y (by simp), ih]

/-! ## Aggregates through a lowering -/

/-- A mapped measure keeps the measure's values, NULLs included, where `f` gives its
argument's and filter's values. -/
theorem Measure.keptVals_mapExpr {f : Expr → Expr} {J : Impl} {m : Measure} {rows : Relation}
    (h : ∀ row ∈ rows, ∀ e ∈ m.exprs, (f e).eval row J = e.eval row) :
    (m.mapExpr f).keptVals rows J = m.keptVals rows Impl.lean := by
  have hkept : (m.mapExpr f).kept rows J = m.kept rows := by
    cases hc : m.filter with
    | none => simp [Measure.kept, Measure.mapExpr, hc]
    | some c =>
      simp only [Measure.kept, Measure.mapExpr, hc, Option.map_some]
      exact List.filter_congr fun row hr => by
        rw [h row hr c (by simp [Measure.exprs, hc])]
  have hsub : ∀ row ∈ m.kept rows, row ∈ rows := fun row hr => by
    unfold Measure.kept at hr; split at hr
    · exact hr
    · exact (List.mem_filter.mp hr).1
  rw [Measure.keptVals, Measure.keptVals, hkept]
  exact List.map_congr_left fun row hr => h row (hsub row hr) m.arg (by simp [Measure.exprs])

/-- A mapped measure aggregates the measure's values, where `f` gives its argument's and
filter's values. -/
theorem Measure.inputs_mapExpr {f : Expr → Expr} {J : Impl} {m : Measure} {rows : Relation}
    (h : ∀ row ∈ rows, ∀ e ∈ m.exprs, (f e).eval row J = e.eval row) :
    (m.mapExpr f).inputs rows J = m.inputs rows := by
  have hkept : (m.mapExpr f).kept rows J = m.kept rows := by
    cases hc : m.filter with
    | none => simp [Measure.kept, Measure.mapExpr, hc]
    | some c =>
      simp only [Measure.kept, Measure.mapExpr, hc, Option.map_some]
      exact List.filter_congr fun row hr => by
        rw [h row hr c (by simp [Measure.exprs, hc])]
  have hsub : ∀ row ∈ m.kept rows, row ∈ rows := fun row hr => by
    unfold Measure.kept at hr; split at hr
    · exact hr
    · exact (List.mem_filter.mp hr).1
  rw [Measure.inputs, Measure.inputs, hkept]
  simp only [Measure.mapExpr]
  rw [List.map_congr_left fun row hr => h row (hsub row hr) m.arg (by simp [Measure.exprs])]
  rfl

theorem AggFn.allowedP_digitsKept {t : ProfileTable} {f : Expr → Expr} (hq : Measure.DigitsKept t f)
    {m : Measure} {vs : List Value} {v : Value} (h : m.fn.AllowedP t (m.mapExpr f).sumDigits vs v) :
    m.fn.AllowedP t m.sumDigits vs v := by
  rcases hq with hq | hq
  · rwa [hq m] at h
  · exact h.imp_right fun he => absurd he (hq _ _ _)

omit [Boxes.Ambient] in
/-- `Forall2` over a mapped list, back to the list. -/
theorem Forall2.of_map_left {α β : Type} {R : α → β → Prop} {S : α → β → Prop} {g : α → α} :
    ∀ {l : List α} {l' : List β}, (∀ a ∈ l, ∀ b, R (g a) b → S a b) →
      Forall2 R (l.map g) l' → Forall2 S l l'
  | [], _, _, .nil => .nil
  | _ :: _, _, h, .cons hab t =>
    .cons (h _ List.mem_cons_self _ hab) (of_map_left (fun a ha => h a (List.mem_cons_of_mem _ ha)) t)

/-- An aggregate `t` allows for the mapped keys and measures with functions `J` is one it
allows for the keys and measures with Lean's, where `f` gives their values on the input. -/
theorem aggAllowedP_mapExprs {t : ProfileTable} {J : Impl} {f : Expr → Expr}
    (hq : Measure.DigitsKept t f) {gs : List Expr} {ms : List Measure} {rows o : Relation}
    (h : ∀ row ∈ rows, ∀ e ∈ gs ++ ms.flatMap Measure.exprs, (f e).eval row J = e.eval row)
    (ha : aggAllowedP t J (gs.map f) (ms.map (Measure.mapExpr f)) rows o) :
    aggAllowedP t Impl.lean gs ms rows o := by
  have hk : ∀ row ∈ rows, groupKey (gs.map f) row J = groupKey gs row := fun row hr => by
    simp only [groupKey, List.map_map]
    exact List.map_congr_left fun g hg => h row hr g (List.mem_append_left _ hg)
  have hm : ∀ m ∈ ms, ∀ sub : Relation, (∀ row ∈ sub, row ∈ rows) → ∀ v,
      (m.mapExpr f).AllowedP t J sub v → m.AllowedP t Impl.lean sub v := by
    intro m hm sub hsub v ⟨s, hp, hs, hf⟩
    have hs' : ∀ row ∈ s, row ∈ rows := fun row hr => hsub row (hp.mem_iff.mp hr)
    have he : ∀ row ∈ s, ∀ e ∈ m.exprs, (f e).eval row J = e.eval row := fun row hr e he =>
      h row (hs' row hr) e (List.mem_append_right _ (List.mem_flatMap.mpr ⟨m, hm, he⟩))
    refine ⟨s, hp, hs, ?_⟩
    rcases hf with hf | hf
    · refine .inl (AggFn.allowedP_digitsKept hq ?_)
      rw [← Measure.inputs_mapExpr he]
      exact hf
    · refine .inr ?_
      unfold MeasureExtra at hf ⊢
      rwa [← Measure.keptVals_mapExpr he]
  unfold aggAllowedP at ha ⊢
  have he : (gs.map f).isEmpty = gs.isEmpty := by cases gs <;> rfl
  rw [he] at ha
  split at ha
  · next hg =>
    obtain ⟨vs, rfl, hv⟩ := ha
    simp only [hg, ite_true]
    exact ⟨vs, rfl, Forall2.of_map_left (fun m hmm v hmv => hm m hmm rows (fun _ h => h) v hmv) hv⟩
  · next hg =>
    simp only [hg, Bool.false_eq_true, ite_false]
    obtain ⟨ks, hks, hko⟩ := ha
    have hmap : rows.map (fun row => groupKey (gs.map f) row J) = rows.map (groupKey gs) :=
      List.map_congr_left hk
    have hgr : ∀ k, groupRows (gs.map f) rows k J = groupRows gs rows k := fun k =>
      List.filter_congr fun row hr => by rw [hk row hr]
    refine ⟨ks, hmap ▸ hks, Forall2.weaken (fun k row ⟨vs, he, hv⟩ => ⟨vs, he, ?_⟩) hko⟩
    rw [hgr k] at hv
    exact Forall2.of_map_left (fun m hmm v hmv => hm m hmm _
      (fun _ hr => (List.mem_filter.mp hr).1) v hmv) hv

/-! ## Guard elimination over the results a table allows -/

/-- `Rel.looseSub` without `DISTINCT`: on a result a table allows, `DISTINCT` may return a
row's canonical form, which no result of `loose` holds, so the issue analysis does not
cover an expression above it (`Rel.sub_looseI`). -/
def Rel.looseSubI : Rel → Bool
  | .read _ | .values _ _ => true
  | .fetch r _ _ | .window r _ _ _ | .aggregate r _ _ | .filter r _ | .project r _ | .emit r _
  | .orderBy r _ => r.looseSubI
  | .cross a b | .unionAll a b | .join a b .inner _ | .semi a b _ _ => a.looseSubI && b.looseSubI
  | .join a b .left _ => a.looseSubI && b.looseExact && b.looseSubI
  | .unnest _ _ | .distinct _ => false

/-- **A result `t` allows lies in one it allows `loose`.** -/
theorem Rel.sub_looseI {t : ProfileTable} {cat : Catalog} :
    ∀ {r : Rel}, r.looseSubI = true → ∀ {i : Relation}, r.AllowedI t Impl.lean cat i →
      ∃ i', r.loose.AllowedI t Impl.lean cat i' ∧ ∀ row ∈ i, row ∈ i'
  | .read _, _, _, h | .values _ _, _, _, h | .fetch _ _ _, _, _, h
  | .window _ _ _ _, _, _, h | .aggregate _ _ _, _, _, h => ⟨_, h, fun _ hr => hr⟩
  | .unnest _ _, hs, _, _ | .distinct _, hs, _, _ => by simp [looseSubI] at hs
  | .filter r _, hs, _, ⟨i, hi, rfl⟩ => by
    obtain ⟨i', hi', hsub⟩ := sub_looseI (r := r) hs hi
    exact ⟨i', hi', fun row hr => hsub row (List.mem_filter.mp hr).1⟩
  | .orderBy r _, hs, _, ⟨i, hi, hp, _⟩ => by
    obtain ⟨i', hi', hsub⟩ := sub_looseI (r := r) hs hi
    exact ⟨i', hi', fun row hr => hsub row (hp.mem_iff.mp hr)⟩
  | .project r es, hs, _, ⟨i, hi, rfl⟩ => by
    obtain ⟨i', hi', hsub⟩ := sub_looseI (r := r) hs hi
    refine ⟨_, ⟨i', hi', rfl⟩, fun row hr => ?_⟩
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hr
    exact List.mem_map.mpr ⟨x, hsub x hx, rfl⟩
  | .emit r m, hs, _, ⟨i, hi, rfl⟩ => by
    obtain ⟨i', hi', hsub⟩ := sub_looseI (r := r) hs hi
    refine ⟨_, ⟨i', hi', rfl⟩, fun row hr => ?_⟩
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hr
    exact List.mem_map.mpr ⟨x, hsub x hx, rfl⟩
  | .semi a _ _ _, hs, _, ⟨x, _, hx, _, hp⟩ => by
    simp only [looseSubI, Bool.and_eq_true] at hs
    obtain ⟨x', hx', hsub⟩ := sub_looseI hs.1 hx
    exact ⟨x', hx', fun row hr => hsub row (List.mem_filter.mp (hp.mem_iff.mp hr)).1⟩
  | .cross a b, hs, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [looseSubI, Bool.and_eq_true] at hs
    obtain ⟨x', hx', hsx⟩ := sub_looseI hs.1 hx
    obtain ⟨y', hy', hsy⟩ := sub_looseI hs.2 hy
    refine ⟨_, ⟨x', y', hx', hy', .refl _⟩, fun row hr => ?_⟩
    obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp (hp.mem_iff.mp hr)
    exact mem_crossRows.mpr ⟨u, hsx u hu, v, hsy v hv, rfl⟩
  | .join a b .inner _, hs, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [looseSubI, Bool.and_eq_true] at hs
    obtain ⟨x', hx', hsx⟩ := sub_looseI hs.1 hx
    obtain ⟨y', hy', hsy⟩ := sub_looseI hs.2 hy
    refine ⟨_, ⟨x', y', hx', hy', .refl _⟩, fun row hr => ?_⟩
    obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp (List.mem_filter.mp (hp.mem_iff.mp hr)).1
    exact mem_crossRows.mpr ⟨u, hsx u hu, v, hsy v hv, rfl⟩
  | .unionAll a b, hs, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [looseSubI, Bool.and_eq_true] at hs
    obtain ⟨x', hx', hsx⟩ := sub_looseI hs.1 hx
    obtain ⟨y', hy', hsy⟩ := sub_looseI hs.2 hy
    refine ⟨_, ⟨x', y', hx', hy', .refl _⟩, fun row hr => ?_⟩
    rcases List.mem_append.mp (hp.mem_iff.mp hr) with h | h
    · exact List.mem_append_left _ (hsx row h)
    · exact List.mem_append_right _ (hsy row h)
  | .join a b .left on, hs, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [looseSubI, Bool.and_eq_true] at hs
    obtain ⟨x', hx', hsx⟩ := sub_looseI hs.1.1 hx
    obtain ⟨y', hy', hey⟩ := looseExact_memI hs.1.2 hy
    refine ⟨_, ⟨x', y', hx', hy'.filter_true, .refl _⟩, fun row hr => ?_⟩
    obtain ⟨u, hu, h⟩ := List.mem_flatMap.mp (hp.mem_iff.mp hr)
    refine List.mem_flatMap.mpr ⟨u, hsx u hu, ?_⟩
    rw [arity_filter, loose_arity]
    rw [mem_leftJoinRow] at h ⊢
    rcases h with ⟨z, hz, ht, rfl⟩ | ⟨hn, rfl⟩
    · exact .inl ⟨z, (hey z).mpr hz, ht, rfl⟩
    · exact .inr ⟨fun z hz => hn z ((hey z).mp hz), rfl⟩

/-- `Rel.sub_looseI`, or the result itself where the input is not loosened (`u = false`). -/
theorem Rel.sub_looseI_if {t : ProfileTable} {cat : Catalog} {r : Rel} (hs : r.looseSubI = true)
    (u : Bool) {i : Relation} (hi : r.AllowedI t Impl.lean cat i) :
    ∃ i', (if u then r.loose else r).AllowedI t Impl.lean cat i' ∧ ∀ row ∈ i, row ∈ i' := by
  cases u
  · exact ⟨i, hi, fun _ h => h⟩
  · exact sub_looseI hs hi

/-- **Guard elimination through a lowering** (#2539 C2b): where every issue that can
happen on a result `t` allows (`Rel.HasIssueAllI`) is assumed, and `f` is exact with
`J` on the plan's expressions, a result `t` allows for the lowered plan with functions
`J` is one it allows for the plan with Lean's. -/
theorem Rel.AllowedI.mapExprs {t : ProfileTable} {J : Impl} {f : Expr → Expr}
    (hq : Measure.DigitsKept t f) {cat : Catalog} :
    ∀ {u : Bool} {r : Rel}, r.looseSubI = true →
      (∀ p, r.HasIssueAllI t cat u p → p.1.assumed = true) → Expr.MapExact f J r.mappedExprs →
      ∀ {out : Relation}, (r.mapExprs f).AllowedI t J cat out → r.AllowedI t Impl.lean cat out
  | _, .read _, _, _, _, _, h | _, .values _ _, _, _, _, _, h => h
  | _, .unnest _ _, hs, _, _, _, _ | _, .distinct _, hs, _, _, _, _ => by simp [looseSubI] at hs
  | _, .filter r c, hs, h, hx, _, ⟨i, hi, rfl⟩ => by
    have hi' := AllowedI.mapExprs hq (u := true) (r := r) hs (fun p hp => h p (.inl hp))
      (hx.sub fun e he => List.mem_cons_of_mem _ he) hi
    obtain ⟨i', hl, hsub⟩ := sub_looseI (r := r) hs hi'
    refine ⟨i, hi', List.filter_congr fun row hr => ?_⟩
    rw [hx c List.mem_cons_self row fun p hp => h p (.inr (.inl ⟨i', hl, row, hsub row hr, hp⟩))]
  | u, .project r es, hs, h, hx, _, ⟨i, hi, rfl⟩ => by
    have hi' := AllowedI.mapExprs hq (u := u) (r := r) hs (fun p hp => h p (.inl hp))
      (hx.sub fun e he => List.mem_append_right _ he) hi
    obtain ⟨i', hl, hsub⟩ := sub_looseI_if (r := r) hs u hi'
    refine ⟨i, hi', List.map_congr_left fun row hr => congrArg (row ++ ·) ?_⟩
    rw [List.map_map]
    exact List.map_congr_left fun e he => hx e (List.mem_append_left _ he) row fun p hp =>
      h p (.inr (.inl ⟨i', hl, row, hsub row hr, e, he, hp⟩))
  | u, .emit r _, hs, h, hx, _, ⟨i, hi, rfl⟩ =>
    ⟨i, AllowedI.mapExprs hq (u := u) (r := r) hs h hx hi, rfl⟩
  | u, .fetch r _ _, hs, h, hx, _, ⟨i, hi, ho⟩ =>
    ⟨i, AllowedI.mapExprs hq (u := u) (r := r) hs h hx hi, ho⟩
  | u, .orderBy r _, hs, h, hx, _, ⟨i, hi, hp, hso⟩ =>
    ⟨i, AllowedI.mapExprs hq (u := u) (r := r) hs h hx hi, hp, hso⟩
  | u, .window r _ _ _, hs, h, hx, _, ⟨i, hi, rest⟩ =>
    ⟨i, AllowedI.mapExprs hq (u := u) (r := r) hs (fun p hp => h p (.inl hp)) hx hi, rest⟩
  | u, .cross a b, hs, h, hx, _, ⟨x, y, hx', hy, hp⟩ => by
    simp only [looseSubI, Bool.and_eq_true] at hs
    exact ⟨x, y, AllowedI.mapExprs hq (u := u) hs.1 (fun p hp => h p (.inl hp))
        (hx.sub fun e he => List.mem_append_left _ he) hx',
      AllowedI.mapExprs hq (u := u) hs.2 (fun p hp => h p (.inr hp))
        (hx.sub fun e he => List.mem_append_right _ he) hy, hp⟩
  | u, .unionAll a b, hs, h, hx, _, ⟨x, y, hx', hy, hp⟩ => by
    simp only [looseSubI, Bool.and_eq_true] at hs
    exact ⟨x, y, AllowedI.mapExprs hq (u := u) hs.1 (fun p hp => h p (.inl hp))
        (hx.sub fun e he => List.mem_append_left _ he) hx',
      AllowedI.mapExprs hq (u := u) hs.2 (fun p hp => h p (.inr hp))
        (hx.sub fun e he => List.mem_append_right _ he) hy, hp⟩
  | _, .join a b .inner on, hs, h, hx, _, ⟨x, y, hx', hy, hp⟩ => by
    simp only [looseSubI, Bool.and_eq_true] at hs
    have hxa := AllowedI.mapExprs hq (u := true) hs.1 (fun p hp => h p (.inl hp))
      (hx.sub fun e he => List.mem_cons_of_mem _ (List.mem_append_left _ he)) hx'
    have hyb := AllowedI.mapExprs hq (u := true) hs.2 (fun p hp => h p (.inr (.inl hp)))
      (hx.sub fun e he => List.mem_cons_of_mem _ (List.mem_append_right _ he)) hy
    obtain ⟨x', hlx, hsx⟩ := sub_looseI hs.1 hxa
    obtain ⟨y', hly, hsy⟩ := sub_looseI hs.2 hyb
    refine ⟨x, y, hxa, hyb, ?_⟩
    have heq : (crossRows x y).filter (fun row => ((f on).eval row J).isTrue) =
        (crossRows x y).filter (fun row => (on.eval row).isTrue) :=
      List.filter_congr fun row hr => by
        obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp hr
        rw [hx on List.mem_cons_self _ fun p hp =>
          h p (.inr (.inr (.inl ⟨x', hlx, y', hly, u, hsx u hu, v, hsy v hv, hp⟩)))]
    rw [heq] at hp
    exact hp
  | _, .join a b .left on, hs, h, hx, _, ⟨x, y, hx', hy, hp⟩ => by
    simp only [looseSubI, Bool.and_eq_true] at hs
    have hxa := AllowedI.mapExprs hq (u := true) hs.1.1 (fun p hp => h p (.inl hp))
      (hx.sub fun e he => List.mem_cons_of_mem _ (List.mem_append_left _ he)) hx'
    have hyb := AllowedI.mapExprs hq (u := true) hs.2 (fun p hp => h p (.inr (.inl hp)))
      (hx.sub fun e he => List.mem_cons_of_mem _ (List.mem_append_right _ he)) hy
    obtain ⟨x', hlx, hsx⟩ := sub_looseI hs.1.1 hxa
    obtain ⟨y', hly, hsy⟩ := sub_looseI hs.2 hyb
    refine ⟨x, y, hxa, hyb, ?_⟩
    have heq : (x.flatMap fun row => leftJoinRow (f on) ((b.mapExprs f).arity cat) y row J) =
        x.flatMap fun row => leftJoinRow on (b.arity cat) y row := by
      rw [Rel.arity_mapExprs]
      exact flatMap_congr fun u hu => leftJoinRow_mapExpr fun v hv =>
        hx on List.mem_cons_self _ fun p hp =>
          h p (.inr (.inr (.inl ⟨x', hlx, y', hly, u, hsx u hu, v, hsy v hv, hp⟩)))
    rw [heq] at hp
    exact hp
  | _, .semi a b anti on, hs, h, hx, _, ⟨x, y, hx', hy, hp⟩ => by
    simp only [looseSubI, Bool.and_eq_true] at hs
    have hxa := AllowedI.mapExprs hq (u := true) hs.1 (fun p hp => h p (.inl hp))
      (hx.sub fun e he => List.mem_cons_of_mem _ (List.mem_append_left _ he)) hx'
    have hyb := AllowedI.mapExprs hq (u := true) hs.2 (fun p hp => h p (.inr (.inl hp)))
      (hx.sub fun e he => List.mem_cons_of_mem _ (List.mem_append_right _ he)) hy
    obtain ⟨x', hlx, hsx⟩ := sub_looseI hs.1 hxa
    obtain ⟨y', hly, hsy⟩ := sub_looseI hs.2 hyb
    refine ⟨x, y, hxa, hyb, ?_⟩
    have heq : (x.filter fun row => hasMatch (f on) y row J != anti) =
        x.filter fun row => hasMatch on y row != anti :=
      List.filter_congr fun u hu => by
        rw [hasMatch_mapExpr fun v hv => hx on List.mem_cons_self _ fun p hp =>
          h p (.inr (.inr (.inl ⟨x', hlx, y', hly, u, hsx u hu, v, hsy v hv, hp⟩)))]
    rw [heq] at hp
    exact hp
  | u, .aggregate r gs ms, hs, h, hx, _, ⟨i, hi, o, hp, ho⟩ => by
    have hi' := AllowedI.mapExprs hq (u := u) (r := r) hs (fun p hp => h p (.inl hp))
      (hx.sub fun e he => List.mem_append_right _ he) hi
    obtain ⟨i', hl, hsub⟩ := sub_looseI_if (r := r) hs u hi'
    exact ⟨i, hi', o, hp, aggAllowedP_mapExprs hq (fun row hr e he =>
      hx e (List.mem_append_left _ he) row fun p hp =>
        h p (.inr (.inl ⟨i', hl, row, hsub row hr, e, he, hp⟩))) ho⟩

/-- **A lowered plan keeps the size hypothesis** (ruling 340, W3): with Lean's functions,
each result of a lowered sub-plan is one of the sub-plan's (`Rel.AllowedI.mapExprs`), so
the bounds of `r` bound `r.mapExprs f`, under the same side conditions. -/
theorem Rel.SmallAllI.mapExprs {t : ProfileTable} {f : Expr → Expr} (hq : Measure.DigitsKept t f)
    {cat : Catalog} :
    ∀ {u : Bool} {r : Rel}, r.looseSubI = true →
      (∀ p, r.HasIssueAllI t cat u p → p.1.assumed = true) →
      Expr.MapExact f Impl.lean r.mappedExprs → r.SmallAllI t cat → (r.mapExprs f).SmallAllI t cat
  | _, .read _, _, _, _, _ | _, .values _ _, _, _, _, _ => trivial
  | _, .unnest _ _, hs, _, _, _ | _, .distinct _, hs, _, _, _ => by simp [looseSubI] at hs
  | _, .filter r _, hs, h, hx, hm =>
    SmallAllI.mapExprs hq (u := true) (r := r) hs (fun p hp => h p (.inl hp))
      (hx.sub fun e he => List.mem_cons_of_mem _ he) hm
  | u, .project r _, hs, h, hx, hm =>
    SmallAllI.mapExprs hq (u := u) (r := r) hs (fun p hp => h p (.inl hp))
      (hx.sub fun e he => List.mem_append_right _ he) hm
  | u, .emit r _, hs, h, hx, hm | u, .fetch r _ _, hs, h, hx, hm
  | u, .orderBy r _, hs, h, hx, hm => SmallAllI.mapExprs hq (u := u) (r := r) hs h hx hm
  | u, .cross a b, hs, h, hx, hm | u, .unionAll a b, hs, h, hx, hm => by
    simp only [looseSubI, Bool.and_eq_true] at hs
    exact ⟨SmallAllI.mapExprs hq (u := u) hs.1 (fun p hp => h p (.inl hp))
        (hx.sub fun e he => List.mem_append_left _ he) hm.1,
      SmallAllI.mapExprs hq (u := u) hs.2 (fun p hp => h p (.inr hp))
        (hx.sub fun e he => List.mem_append_right _ he) hm.2⟩
  | _, .join a b ty _, hs, h, hx, hm => by
    have hs' : a.looseSubI = true ∧ b.looseSubI = true := by
      cases ty <;> simp_all [looseSubI]
    exact ⟨SmallAllI.mapExprs hq (u := true) hs'.1 (fun p hp => h p (.inl hp))
        (hx.sub fun e he => List.mem_cons_of_mem _ (List.mem_append_left _ he)) hm.1,
      SmallAllI.mapExprs hq (u := true) hs'.2 (fun p hp => h p (.inr (.inl hp)))
        (hx.sub fun e he => List.mem_cons_of_mem _ (List.mem_append_right _ he)) hm.2⟩
  | _, .semi a b _ _, hs, h, hx, hm => by
    simp only [looseSubI, Bool.and_eq_true] at hs
    exact ⟨SmallAllI.mapExprs hq (u := true) hs.1 (fun p hp => h p (.inl hp))
        (hx.sub fun e he => List.mem_cons_of_mem _ (List.mem_append_left _ he)) hm.1,
      SmallAllI.mapExprs hq (u := true) hs.2 (fun p hp => h p (.inr (.inl hp)))
        (hx.sub fun e he => List.mem_cons_of_mem _ (List.mem_append_right _ he)) hm.2⟩
  | u, .window r _ _ _, hs, h, hx, hm =>
    ⟨fun i hi => hm.1 i (AllowedI.mapExprs hq (u := u) (r := r) hs (fun p hp => h p (.inl hp)) hx hi),
      SmallAllI.mapExprs hq (u := u) (r := r) hs (fun p hp => h p (.inl hp)) hx hm.2⟩
  | u, .aggregate r _ _, hs, h, hx, hm =>
    have hx' := hx.sub fun e he => List.mem_append_right _ he
    ⟨fun i hi => hm.1 i (AllowedI.mapExprs hq (u := u) (r := r) hs (fun p hp => h p (.inl hp)) hx' hi),
      SmallAllI.mapExprs hq (u := u) (r := r) hs (fun p hp => h p (.inl hp)) hx' hm.2⟩

/-- **Guard elimination over a table's results**: where every issue that can happen on a
result `t` allows (`Rel.HasIssueAllI`) is assumed, a result `t` allows with faithful
functions `I` is one it allows with Lean's: `Rel.AllowedI.mapExprs` without a lowering. -/
theorem Rel.AllowedI.evalI {t : ProfileTable} {I : Impl} (hI : I.Faithful) {cat : Catalog}
    {u : Bool} {r : Rel} (hs : r.looseSubI = true)
    (h : ∀ p, r.HasIssueAllI t cat u p → p.1.assumed = true) {out : Relation}
    (ho : r.AllowedI t I cat out) : r.AllowedI t Impl.lean cat out :=
  Rel.AllowedI.mapExprs (Measure.digitsKept_id t) hs h (Expr.mapExact_id hI _)
    (by rwa [Rel.mapExprs_id])

/-- **Guard elimination from contracts, on an approximate table** (#2539 C2): where the issue
analysis over `t`'s results (`Rel.mayIssuesA … true`) reports only assumed issues, on a
catalog that meets the preconditions and the size hypothesis on those results, every
result `t` allows the plan with faithful functions is one it allows with Lean's. -/
theorem Rel.AllowedI.guardFree {t : ProfileTable} (hap : t.Approx) {cat : Catalog} (hcat : cat.WF)
    {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys}
    (hT : T.SoundAllI t cat) {r : Rel} (hwf : r.WF cat) (hsm : r.SmallAllI t cat)
    (hs : r.looseSubI = true) (hm : (r.mayIssuesA cat A F T true false).all (·.1.assumed) = true)
    {I : Impl} (hI : I.Faithful) {out : Relation} (h : r.AllowedI t I cat out) :
    r.AllowedI t Impl.lean cat out :=
  Rel.AllowedI.evalI hI (u := false) hs (fun p hp => by
    have := List.all_eq_true.mp hm p (Rel.mayIssuesA_sound hap hcat hA hF hT hwf hsm p hp)
    simpa using this) h

end Substrait
