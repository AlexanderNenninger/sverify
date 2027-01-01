import Sverify.Analysis.Incremental
import Sverify.Analysis.Partition
import Sverify.Analysis.Retention
import Sverify.Core.AllowedP

/-!
# The store without the columns a plan never reads, for every profile

`Rel.zeval_prune` (`Incremental.lean`) is about the weights of an incremental plan's rows. This
module is about the results a profile allows (`Rel.AllowedI`), so it covers plans with a choice:
aggregates, `DISTINCT`, semi and anti joins (`Rel.prunable`, #6584, ruling 658).

* `Rel.AllowedI.agreeOn`: over two catalogs whose rows of table `t` agree on the columns `r` reads
  for its output columns `N` (`Rel.colsOf`), `r` allows results that agree row by row on `N`.
* `Rel.allowedI_mask`: with the columns that `r` doesn't read set to NULL, `r` allows the same
  results. The view is then maintained over the masked table, and each rule's own theorem
  (`aggregate_maintained`, `distinct_maintained`, `extreme_maintained`, `semi_maintained`)
  applies to it as it stands.
* `Rel.allowedI_prune`: the same for a store that holds only the columns read, in any row order.
* `ZSet.expand_prune_perm`: the pruned store's rows, each as often as its weight, are the table's
  rows cut to the kept columns.
* `Rel.masked_change`: over the store and the batch, both masked, a strategy's input goes from the
  old masked input to the new one, by weights. `ZSet.applyBatch_perm` gives the same as a batch of
  deletes and inserts, and `Rel.aggregate_of_mask`, `distinct_of_mask` and `semi_of_mask` lead from
  the maintained result back to the table.

All of this speaks of the results of `r`. A check that another plan makes over the same table, such
as the one of a report's assumed preconditions, reads its own columns, and over a table masked for
`r` alone it can pass where it fails over the whole one (#6969). So the store keeps the columns that
the view's checks read too (`_reads` in `incremental.py`).
-/

namespace Substrait
variable [Boxes.Ambient]

/-! ### Lists of rows that agree -/

omit [Boxes.Ambient] in
/-- A permutation of a list has a partner that permutes the related list. -/
theorem Forall2.ofPerm {α β : Type} {R : α → β → Prop} {out o : List α} {o' : List β}
    (hp : out.Perm o) (h : Forall2 R o o') : ∃ out', out'.Perm o' ∧ Forall2 R out out' :=
  let ⟨l, h₁, h₂⟩ := Forall2.perm hp.symm h
  ⟨l, h₁.symm, h₂⟩

omit [Boxes.Ambient] in
theorem Forall2.agreeOn_eq {k : Nat} : ∀ {a b : Relation},
    Forall2 (Row.AgreeOn (List.range k)) a b → (∀ x ∈ a, x.length = k) → a = b
  | _, _, .nil, _ => rfl
  | _, _, .cons h t, hl => by
    rw [h.eq (hl _ (List.mem_cons_self ..)),
      Forall2.agreeOn_eq t fun x hx => hl x (List.mem_cons_of_mem _ hx)]

omit [Boxes.Ambient] in
theorem Forall2.agreeOn_mono {N N' : List Nat} {a b : Relation}
    (h : Forall2 (Row.AgreeOn N) a b) (hN : ∀ i ∈ N', i ∈ N) : Forall2 (Row.AgreeOn N') a b :=
  h.weaken fun _ _ h => h.mono hN

/-! ### Sorts and measures read their own columns -/

omit [Boxes.Ambient] in
/-- Rows that agree on the sort columns sort alike under any order of the values. -/
theorem sortLeWith_congr {cmp : Value → Value → Bool} : ∀ {ks : List (SortKey × Bool)}
    {x x' y y' : Row}, (∀ k ∈ ks, x.getD k.1.col .null = x'.getD k.1.col .null) →
      (∀ k ∈ ks, y.getD k.1.col .null = y'.getD k.1.col .null) →
      sortLeWith cmp ks x y = sortLeWith cmp ks x' y'
  | [], _, _, _, _, _, _ => rfl
  | (k, nf) :: ks, x, x', y, y', hx, hy => by
    simp only [List.mem_cons, forall_eq_or_imp] at hx hy
    simp only [sortLeWith, lexLe, SortKey.leWith, hx.1, hy.1, sortLeWith_congr hx.2 hy.2]

omit [Boxes.Ambient] in
theorem sortLeWith_pairwise {N : List Nat} {cmp : Value → Value → Bool} {keys : List SortKey}
    {nfs : List Bool} (hN : ∀ k ∈ keys, k.col ∈ N) {a b : Relation}
    (h : Forall2 (Row.AgreeOn N) a b)
    (ha : a.Pairwise (sortLeWith cmp (keys.zip nfs) · · = true)) :
    b.Pairwise (sortLeWith cmp (keys.zip nfs) · · = true) := by
  refine Forall2.pairwise (fun x y x' y' hx hy hxy => ?_) h ha
  rw [← hxy]
  exact (sortLeWith_congr (fun k hk => hx.2 _ (hN _ (List.of_mem_zip hk).1))
    fun k hk => hy.2 _ (hN _ (List.of_mem_zip hk).1)).symm

/-- A measure keeps the same values of rows that agree on the columns it reads (`Measure.cols`). -/
theorem Measure.keptVals_agreeOn {I : Impl} {m : Measure} {rows rows' : Relation}
    (h : Forall2 (Row.AgreeOn m.cols) rows rows') : m.keptVals rows I = m.keptVals rows' I := by
  have he : ∀ e ∈ m.exprs, ∀ x y, Row.AgreeOn m.cols x y → e.eval x I = e.eval y I :=
    fun e he x y hxy => Expr.eval_congr_cols e fun i hi =>
      hxy.2 i (List.mem_flatMap.mpr ⟨e, he, hi⟩)
  have hk : Forall2 (Row.AgreeOn m.cols) (m.kept rows I) (m.kept rows' I) := by
    unfold Measure.kept
    cases hf : m.filter with
    | none => exact h
    | some c => exact Forall2.filter (fun x y hxy => congrArg Value.isTrue
        (he c (by simp [Measure.exprs, hf]) x y hxy)) h
  exact Forall2.map_eq (he m.arg (by simp [Measure.exprs])) hk

/-- A measure picks the same values on rows that agree on the columns it reads: its values come
from its filter and argument, their order from its keys. -/
theorem Measure.PickP.agreeOn {t : ProfileTable} {I : Impl} {m : Measure} {rows rows' : Relation}
    {v : Value} (h : Forall2 (Row.AgreeOn m.cols) rows rows') (hv : m.PickP t I rows v) :
    m.PickP t I rows' v := by
  obtain ⟨s, hs, ho, hval⟩ := hv
  obtain ⟨s', hs', hag⟩ := Forall2.ofPerm hs h
  have hvals : m.keptVals s I = m.keptVals s' I := Measure.keptVals_agreeOn hag
  refine ⟨s', hs', fun hsort => ?_, ?_⟩
  · obtain ⟨nfs, hn, hp⟩ := ho hsort
    refine ⟨nfs, hn, sortLeWith_pairwise (fun k hk => ?_) hag hp⟩
    exact List.mem_flatMap.mpr ⟨.field k.col, by
      simp only [Measure.exprs, List.mem_cons, List.mem_append, List.mem_map]
      exact .inr ⟨k, hk, rfl⟩, List.mem_singleton_self _⟩
  · have hin : m.inputs s I = m.inputs s' I := by
      unfold Measure.inputs; unfold Measure.keptVals at hvals; rw [hvals]
    simpa only [Measure.KeptP, MeasureExtra, Measure.keptInputs, hin, hvals] using hval

/-- A measure allows the same values on rows that agree on the columns it reads. -/
theorem Measure.AllowedP.agreeOn {t : ProfileTable} {I : Impl} {m : Measure} {rows rows' : Relation}
    {v : Value} (h : Forall2 (Row.AgreeOn m.cols) rows rows') (hv : m.AllowedP t I rows v) :
    m.AllowedP t I rows' v := by
  obtain ⟨w, hw, hc⟩ := hv
  refine ⟨w, hw.agreeOn h, hc.imp_right fun ⟨ht, hc⟩ => ⟨ht, ?_⟩⟩
  simpa only [Measure.SameClass, Measure.keptVals_agreeOn h] using hc

/-- An aggregate allows the same rows on inputs that agree on its keys' and measures' columns. -/
theorem aggAllowedP_agreeOn {t : ProfileTable} {I : Impl} {gs : List Expr} {ms : List Measure}
    {rows rows' out : Relation}
    (h : Forall2 (Row.AgreeOn (gs.flatMap Expr.cols ++ ms.flatMap Measure.cols)) rows rows')
    (ho : aggAllowedP t I gs ms rows out) : aggAllowedP t I gs ms rows' out := by
  have hkey : ∀ x y, Row.AgreeOn (gs.flatMap Expr.cols ++ ms.flatMap Measure.cols) x y →
      groupKey gs x I = groupKey gs y I := fun x y hxy =>
    List.map_congr_left fun g hg => Expr.eval_congr_cols g fun i hi =>
      hxy.2 i (List.mem_append_left _ (List.mem_flatMap.mpr ⟨g, hg, hi⟩))
  have hm : ∀ {a b : Relation} {vs : Row},
      Forall2 (Row.AgreeOn (gs.flatMap Expr.cols ++ ms.flatMap Measure.cols)) a b →
      Forall2 (fun m v => m.AllowedP t I a v) ms vs →
        Forall2 (fun m v => m.AllowedP t I b v) ms vs := fun hab hvs =>
    Forall2.imp_mem (fun m hm _ hv => hv.agreeOn (hab.agreeOn_mono fun i hi =>
      List.mem_append_right _ (List.mem_flatMap.mpr ⟨m, hm, hi⟩))) hvs
  unfold aggAllowedP at ho ⊢
  by_cases hg : gs.isEmpty = true
  · rw [ite_eq_left hg] at ho ⊢
    obtain ⟨vs, rfl, hvs⟩ := ho
    exact ⟨vs, rfl, hm h hvs⟩
  · rw [ite_eq_right hg] at ho ⊢
    obtain ⟨ks, hks, hrows⟩ := ho
    refine ⟨ks, by rwa [← Forall2.map_eq hkey h], hrows.weaken fun k row ⟨vs, hrow, hvs⟩ =>
      ⟨vs, hrow, hm (Forall2.filter (fun x y hxy => ?_) h) hvs⟩⟩
    rw [hkey x y hxy]

/-! ### Results that agree on the columns read -/

/-- `cat'` is `cat` with other rows in table `t`: rows of the same arity that agree with `cat`'s,
in some order, on the columns `S`. -/
structure Catalog.AgreeOn (t : String) (S : List Nat) (cat cat' : Catalog) : Prop where
  arity : ∀ u, (cat' u).arity = (cat u).arity
  other : ∀ u, u ≠ t → (cat' u).rows = (cat u).rows
  rows : ∃ l, l.Perm (cat' t).rows ∧ Forall2 (Row.AgreeOn S) (cat t).rows l

omit [Boxes.Ambient] in
theorem Catalog.AgreeOn.symm {t : String} {S : List Nat} {cat cat' : Catalog}
    (h : Catalog.AgreeOn t S cat cat') : Catalog.AgreeOn t S cat' cat := by
  obtain ⟨l, hl, hag⟩ := h.rows
  obtain ⟨m, hm, hf⟩ := Forall2.perm hl hag.flip
  exact ⟨fun u => (h.arity u).symm, fun u hu => (h.other u hu).symm, m, hm.symm,
    hf.weaken fun _ _ h => ⟨h.1.symm, fun i hi => (h.2 i hi).symm⟩⟩

/-- **Results that agree on the columns read** (ruling 658, R3): where `r` reads only the columns
`S` of table `t` to give its columns `N`, each result a profile allows over `cat` has one it allows
over `cat'` that agrees with it on `N`, row by row. -/
theorem Rel.AllowedI.agreeOn {tb : ProfileTable} {I : Impl} {t : String} {S : List Nat}
    {cat cat' : Catalog} (hcat : cat.WF) (hc : Catalog.AgreeOn t S cat cat') :
    ∀ {r : Rel} {N : List Nat} {out : Relation}, r.prunable = true → r.WF cat →
      (∀ i ∈ r.colsOf cat t N, i ∈ S) → r.AllowedI tb I cat out →
        ∃ out', r.AllowedI tb I cat' out' ∧ Forall2 (Row.AgreeOn N) out out'
  | .read u, N, out, _, _, hS, h => by
    by_cases hut : u = t
    · subst hut
      obtain ⟨l, hl, hag⟩ := hc.rows
      simp only [colsOf, ite_true, List.mem_filter, decide_eq_true_eq] at hS
      have hN : Forall2 (Row.AgreeOn N) (cat u).rows l := by
        refine Forall2.imp_mem (fun a ha b hab => ⟨hab.1, fun i hi => ?_⟩) hag
        by_cases hlt : i < (cat u).arity
        · exact hab.2 i (hS i ⟨hi, hlt⟩)
        · have h1 := hcat u a ha
          simp only [List.getD_eq_getElem?_getD]
          rw [List.getElem?_eq_none (by omega), List.getElem?_eq_none (by rw [← hab.1]; omega)]
      obtain ⟨out', hp, ha⟩ := Forall2.ofPerm h hN
      exact ⟨out', hp.trans hl, ha⟩
    · refine ⟨out, ?_, Forall2.refl fun _ _ => Row.agreeOn_refl _ _⟩
      simp only [AllowedI] at h ⊢
      rwa [hc.other u hut]
  | .values _ _, _, out, _, _, _, h =>
    ⟨out, h, Forall2.refl fun _ _ => Row.agreeOn_refl _ _⟩
  | .filter r c, N, _, hp, hwf, hS, ⟨i, hi, ho⟩ => by
    obtain ⟨i', hi', hag⟩ := agreeOn hcat hc (r := r) (N := N ++ c.cols) hp hwf.1 hS hi
    refine ⟨_, ⟨i', hi', rfl⟩, ?_⟩
    rw [ho]
    exact (Forall2.filter (fun a b hab => congrArg Value.isTrue (Expr.eval_congr_cols c fun j hj =>
      hab.2 j (List.mem_append_right _ hj))) hag).agreeOn_mono fun j hj => List.mem_append_left _ hj
  | .project r es, N, _, hp, hwf, hS, ⟨i, hi, ho⟩ => by
    obtain ⟨i', hi', hag⟩ :=
      agreeOn hcat hc (r := r) (N := N ++ colsAt N (r.arity cat) es) hp hwf.1 hS hi
    refine ⟨_, ⟨i', hi', rfl⟩, ?_⟩
    rw [ho]
    exact Forall2.map_mem hag fun a ha b hab =>
      Row.AgreeOn.append (AllowedI.arity hcat hwf.1 hi a ha)
        (hab.mono fun j hj => List.mem_append_left _ (List.mem_filter.mp hj).1)
        (Row.agreeOn_shift_eval fun j hj => hab.2 j (List.mem_append_right _ hj))
  | .emit r m, N, _, hp, hwf, hS, ⟨i, hi, ho⟩ => by
    obtain ⟨i', hi', hag⟩ :=
      agreeOn hcat hc (r := r) (N := colsAt N 0 (m.map .field)) hp hwf.1 hS hi
    refine ⟨_, ⟨i', hi', rfl⟩, ?_⟩
    rw [ho]
    refine Forall2.map_mem hag fun a _ b hab => ?_
    have hm : ∀ x : Row, m.map (x.getD · .null) = (m.map Expr.field).map (·.eval x) := by
      intro x; simp [Function.comp_def, Expr.eval]
    show Row.AgreeOn N (m.map (a.getD · .null)) (m.map (b.getD · .null))
    rw [hm, hm]
    exact ⟨by simp, fun j hj => colsAt_eval hab.2 j (by simpa using hj)⟩
  | .orderBy r keys, N, _, hp, hwf, hS, ⟨i, hi, ho, hs⟩ => by
    obtain ⟨i', hi', hag⟩ :=
      agreeOn hcat hc (r := r) (N := N ++ keys.map (·.col)) hp hwf.1 hS hi
    obtain ⟨out', hp', ha⟩ := Forall2.ofPerm ho hag
    obtain ⟨cmp, hcmp, nfs, hn, hcl, hsort⟩ := hs
    exact ⟨out', ⟨i', hi', hp', cmp, hcmp, nfs, hn, hcl, sortLeWith_pairwise
      (fun k hk => List.mem_append_right _ (List.mem_map_of_mem hk)) ha hsort⟩,
      ha.agreeOn_mono fun j hj => List.mem_append_left _ hj⟩
  | .cross a b, N, _, hp, hwf, hS, ⟨x, y, hx, hy, ho⟩ => by
    simp only [prunable, Bool.and_eq_true] at hp
    simp only [colsOf, List.mem_append] at hS
    obtain ⟨x', hx', hxa⟩ := agreeOn hcat hc hp.1 hwf.1 (fun i hi => hS i (.inl hi)) hx
    obtain ⟨y', hy', hya⟩ := agreeOn hcat hc hp.2 hwf.2 (fun i hi => hS i (.inr hi)) hy
    obtain ⟨out', hp', ha⟩ := Forall2.ofPerm ho (crossRows_agreeOn
      (AllowedI.arity hcat hwf.1 hx) hxa hya)
    exact ⟨out', ⟨x', y', hx', hy', hp'⟩, ha⟩
  | .join a b .inner on, N, _, hp, hwf, hS, ⟨x, y, hx, hy, ho⟩ => by
    simp only [prunable, Bool.and_eq_true] at hp
    simp only [colsOf, List.mem_append] at hS
    obtain ⟨x', hx', hxa⟩ := agreeOn hcat hc hp.1 hwf.1 (fun i hi => hS i (.inl hi)) hx
    obtain ⟨y', hy', hya⟩ := agreeOn hcat hc hp.2 hwf.2.1 (fun i hi => hS i (.inr hi)) hy
    obtain ⟨out', hp', ha⟩ := Forall2.ofPerm ho (Forall2.filter
      (fun p q hpq => congrArg Value.isTrue (Expr.eval_congr_cols on fun j hj =>
        hpq.2 j (List.mem_append_right N hj)))
      (crossRows_agreeOn (AllowedI.arity hcat hwf.1 hx) hxa hya))
    exact ⟨out', ⟨x', y', hx', hy', hp'⟩, ha.agreeOn_mono fun j hj => List.mem_append_left _ hj⟩
  | .unionAll a b, N, _, hp, hwf, hS, ⟨x, y, hx, hy, ho⟩ => by
    simp only [prunable, Bool.and_eq_true] at hp
    simp only [colsOf, List.mem_append] at hS
    obtain ⟨x', hx', hxa⟩ := agreeOn hcat hc hp.1 hwf.1 (fun i hi => hS i (.inl hi)) hx
    obtain ⟨y', hy', hya⟩ := agreeOn hcat hc hp.2 hwf.2.1 (fun i hi => hS i (.inr hi)) hy
    obtain ⟨out', hp', ha⟩ := Forall2.ofPerm ho (Forall2.append hxa hya)
    exact ⟨out', ⟨x', y', hx', hy', hp'⟩, ha⟩
  | .semi a b anti on, N, _, hp, hwf, hS, ⟨x, y, hx, hy, ho⟩ => by
    simp only [prunable, Bool.and_eq_true] at hp
    simp only [colsOf, List.mem_append] at hS
    obtain ⟨x', hx', hxa⟩ := agreeOn hcat hc hp.1 hwf.1 (fun i hi => hS i (.inl hi)) hx
    obtain ⟨y', hy', hya⟩ := agreeOn hcat hc hp.2 hwf.2.1 (fun i hi => hS i (.inr hi)) hy
    have hlen := AllowedI.arity hcat hwf.1 hx
    -- A left row and its partner have the same matches.
    have hmatch : ∀ u u', Row.AgreeOn ((N ++ on.cols).filter (· < a.arity cat)) u u' ∧
        u.length = a.arity cat → hasMatch on y u I = hasMatch on y' u' I := fun u u' hu => by
      refine Forall2.any_eq (fun v v' hv => congrArg Value.isTrue
        (Expr.eval_congr_cols on fun j hj => ?_)) hya
      refine (Row.AgreeOn.append (N := on.cols) hu.2 (hu.1.mono fun i hi => ?_) hv).2 j hj
      rw [List.mem_filter] at hi ⊢
      exact ⟨List.mem_append_right _ hi.1, hi.2⟩
    have hf := Forall2.filter (p := fun row => hasMatch on y row I != anti)
      (p' := fun row => hasMatch on y' row I != anti) (fun u u' hu => by rw [hmatch u u' hu])
      (Forall2.imp_mem (fun u hu u' h => And.intro h (hlen u hu)) hxa)
    obtain ⟨out', hp', ha⟩ := Forall2.ofPerm ho hf
    refine ⟨out', ⟨x', y', hx', hy', hp'⟩, ha.weaken fun u u' hu => ⟨hu.1.1, fun j hj => ?_⟩⟩
    by_cases hlt : j < a.arity cat
    · exact hu.1.2 j (List.mem_filter.mpr ⟨List.mem_append_left _ hj, by simpa using hlt⟩)
    · have h1 := hu.1.1; have h2 := hu.2
      simp only [List.getD_eq_getElem?_getD]
      rw [List.getElem?_eq_none (by omega), List.getElem?_eq_none (by omega)]
  | .distinct r, N, out, hp, hwf, hS, ⟨i, hi, ho⟩ => by
    obtain ⟨i', hi', hag⟩ := agreeOn hcat hc (r := r) (N := List.range (r.arity cat)) hp hwf hS hi
    obtain rfl := Forall2.agreeOn_eq hag (AllowedI.arity (r := r) hcat hwf hi)
    exact ⟨out, ⟨i, hi', ho⟩, Forall2.refl fun _ _ => Row.agreeOn_refl _ _⟩
  | .aggregate r gs ms, N, out, hp, hwf, hS, ⟨i, hi, o, ho, ha⟩ => by
    obtain ⟨i', hi', hag⟩ := agreeOn hcat hc (r := r)
      (N := gs.flatMap Expr.cols ++ ms.flatMap Measure.cols) hp hwf.1 hS hi
    exact ⟨out, ⟨i', hi', o, ho, aggAllowedP_agreeOn hag ha⟩,
      Forall2.refl fun _ _ => Row.agreeOn_refl _ _⟩
  | .join _ _ .left _, _, _, hp, _, _, _ | .fetch _ _ _, _, _, hp, _, _, _
  | .window _ _ _ _, _, _, hp, _, _, _ | .unnest _ _, _, _, hp, _, _, _ => by
    simp [prunable] at hp
where
  crossRows_agreeOn {N : List Nat} {k : Nat} {x x' y y' : Relation} (hk : ∀ u ∈ x, u.length = k)
      (hx : Forall2 (Row.AgreeOn (N.filter (· < k))) x x')
      (hy : Forall2 (Row.AgreeOn (shiftCols k N)) y y') :
      Forall2 (Row.AgreeOn N) (crossRows x y) (crossRows x' y') :=
    Forall2.flatMap_mem hx fun u hu _ huu => Forall2.map_mem hy fun _ _ _ hvv =>
      Row.AgreeOn.append (hk u hu) huu hvv

/-! ### The masked and the pruned store -/

omit [Boxes.Ambient] in
theorem Rel.colsOf_congr {c c' : Catalog} (h : ∀ u, (c u).arity = (c' u).arity) (t : String) :
    ∀ (r : Rel) (N : List Nat), r.colsOf c t N = r.colsOf c' t N := by
  intro r
  induction r with
  | join a b ty on iha ihb => cases ty <;> intro N <;> simp only [colsOf, arity_congr h, h, iha, ihb]
  | _ => intro N; simp only [colsOf, arity_congr h, *]

/-- `r` allows the same results over two catalogs that agree on the columns it reads. -/
theorem Rel.allowedI_iff_of_agreeOn {tb : ProfileTable} {I : Impl} {t : String} {S : List Nat}
    {cat cat' : Catalog} (hcat : cat.WF) (hcat' : cat'.WF) (hc : Catalog.AgreeOn t S cat cat')
    {r : Rel} (hr : r.prunable = true) (hwf : r.WF cat) (hS : r.readsOnly cat t S = true)
    (out : Relation) : r.AllowedI tb I cat' out ↔ r.AllowedI tb I cat out := by
  have one : ∀ {c c' : Catalog}, c.WF → Catalog.AgreeOn t S c c' → r.WF c →
      r.readsOnly c t S = true → r.AllowedI tb I c out → r.AllowedI tb I c' out := by
    intro c c' hw hag hwf hS h
    obtain ⟨out', ho', ha⟩ := AllowedI.agreeOn hw hag (N := List.range (r.arity c)) hr hwf
      (by simpa [readsOnly, List.all_eq_true] using hS) h
    rwa [Forall2.agreeOn_eq ha (AllowedI.arity hw hwf h)]
  refine ⟨one hcat' hc.symm (wf_congr hc.arity hwf) ?_, one hcat hc hwf hS⟩
  rwa [readsOnly, colsOf_congr hc.arity, arity_congr hc.arity]

/-- The catalog with the columns of table `t` outside `S` set to NULL. -/
def Catalog.mask (cat : Catalog) (t : String) (S : List Nat) : Catalog := fun u =>
  if u = t then ⟨(cat t).arity, (cat t).rows.map (Row.mask S (cat t).arity)⟩ else cat u

omit [Boxes.Ambient] in
theorem Catalog.mask_wf {cat : Catalog} (h : cat.WF) (t : String) (S : List Nat) :
    (cat.mask t S).WF := by
  intro u row hrow
  by_cases hu : u = t
  · subst hu
    simp only [mask, ↓reduceIte, List.mem_map] at hrow ⊢
    obtain ⟨x, _, rfl⟩ := hrow
    simp [Row.mask]
  · simp only [mask, hu, ↓reduceIte] at hrow ⊢
    exact h u row hrow

omit [Boxes.Ambient] in
theorem Catalog.agreeOn_mask {cat : Catalog} (h : cat.WF) (t : String) (S : List Nat) :
    Catalog.AgreeOn t S cat (cat.mask t S) where
  arity u := by by_cases hu : u = t <;> simp [mask, hu]
  other u hu := by simp [mask, hu]
  rows := ⟨_, .refl _, by
    simp only [mask, ↓reduceIte]
    exact forall₂_map_self _ fun x hx => Row.agreeOn_mask (h t x hx)⟩

/-- **The masked table gives the same results**, under every profile (#6584, ruling 658): where `r`
reads only the columns `S` of table `t`, setting the others to NULL changes no result it allows. -/
theorem Rel.allowedI_mask {tb : ProfileTable} {I : Impl} {t : String} {S : List Nat}
    {cat : Catalog} (hcat : cat.WF) {r : Rel} (hr : r.prunable = true) (hwf : r.WF cat)
    (hS : r.readsOnly cat t S = true) (out : Relation) :
    r.AllowedI tb I (cat.mask t S) out ↔ r.AllowedI tb I cat out :=
  allowedI_iff_of_agreeOn hcat (Catalog.mask_wf hcat t S) (Catalog.agreeOn_mask hcat t S) hr hwf hS out

/-- Replacing the reads of `t` by a plan `q` allows what `r` allows where `t`'s table is `q`'s
result. -/
theorem Rel.allowedI_substRead {tb : ProfileTable} {I : Impl} {t : String} {q : Rel}
    {cat cat' : Catalog} (hu : ∀ u, u ≠ t → (cat' u).rows = (cat u).rows)
    (ht : ∀ out, q.AllowedI tb I cat' out ↔ out.Perm (cat t).rows) :
    ∀ {r : Rel}, r.prunable = true → ∀ out,
      (r.substRead t q).AllowedI tb I cat' out ↔ r.AllowedI tb I cat out := by
  intro r
  induction r with
  | read u =>
    intro _ out
    by_cases h : u = t
    · subst h; simp only [substRead, ↓reduceIte, ht, AllowedI]
    · simp only [substRead, h, ↓reduceIte, AllowedI, hu u h]
  | values _ _ => intro _ out; rfl
  | join a b ty on iha ihb =>
    intro hp out
    cases ty with
    | left => simp [prunable] at hp
    | inner =>
      simp only [prunable, Bool.and_eq_true] at hp
      simp only [substRead, AllowedI, iha hp.1, ihb hp.2]
  | cross a b iha ihb | unionAll a b iha ihb | semi a b _ _ iha ihb =>
    intro hp out
    simp only [prunable, Bool.and_eq_true] at hp
    simp only [substRead, AllowedI, iha hp.1, ihb hp.2]
  | fetch _ _ _ _ | window _ _ _ _ _ | unnest _ _ _ => intro hp; simp [prunable] at hp
  | filter _ _ ih | project _ _ ih | emit _ _ ih | orderBy _ _ ih | distinct _ ih
  | aggregate _ _ _ ih =>
    intro hp out
    simp only [prunable] at hp
    simp only [substRead, AllowedI, ih hp]

/-- **The pruned store gives the same results**, under every profile (#6584, ruling 658). `cat'` is
`cat` but for table `t`, which holds `cat`'s rows cut to the columns `S`, in any order. Where `r`
reads only those columns, `r` with each read of `t` widened back (`Rel.pruneRead`) allows over
`cat'` exactly what `r` allows over `cat`. -/
theorem Rel.allowedI_prune {tb : ProfileTable} {I : Impl} {t : String} {S : List Nat}
    {cat cat' : Catalog} (hcat : cat.WF) {r : Rel} (hr : r.prunable = true) (hwf : r.WF cat)
    (hS : r.readsOnly cat t S = true) (hu : ∀ u, u ≠ t → (cat' u).rows = (cat u).rows)
    (ht : (cat' t).rows.Perm ((cat t).rows.map (Row.project S))) (out : Relation) :
    (r.pruneRead t S (cat t).arity).AllowedI tb I cat' out ↔ r.AllowedI tb I cat out := by
  rw [← allowedI_mask hcat hr hwf hS out]
  refine allowedI_substRead (fun u h => by simp [Catalog.mask, h, hu u h]) (fun out => ?_) hr out
  have he : ((cat t).rows.map (Row.project S)).map
      (fun row => (widen S (cat t).arity).map (row.getD · .null)) = (cat.mask t S t).rows := by
    simp only [Catalog.mask, ↓reduceIte, List.map_map]
    exact List.map_congr_left fun x _ => widen_project S _ x
  rw [← he]
  constructor
  · rintro ⟨i, hi, rfl⟩
    exact (List.Perm.trans hi ht).map _
  · intro h
    obtain ⟨i, hi, hag⟩ := Forall2.ofPerm h (Forall2.flip (forall₂_map_self (R := fun x y =>
      y = (widen S (cat t).arity).map (x.getD · .null)) _ fun _ _ => rfl))
    exact ⟨i, hi.trans ht.symm, eq_map_of_forall₂ hag.flip⟩

/-- `Rel.allowedI_prune` for a profile's results. -/
theorem Rel.allowedP_prune {tb : ProfileTable} {t : String} {S : List Nat} {cat cat' : Catalog}
    (hcat : cat.WF) {r : Rel} (hr : r.prunable = true) (hwf : r.WF cat)
    (hS : r.readsOnly cat t S = true) (hu : ∀ u, u ≠ t → (cat' u).rows = (cat u).rows)
    (ht : (cat' t).rows.Perm ((cat t).rows.map (Row.project S))) (out : Relation) :
    (r.pruneRead t S (cat t).arity).AllowedP tb cat' out ↔ r.AllowedP tb cat out :=
  exists_congr fun _ => and_congr_right fun _ => allowedI_prune hcat hr hwf hS hu ht out

/-- `Rel.allowedI_prune` for the reference's results. -/
theorem Rel.allowed_prune {t : String} {S : List Nat} {cat cat' : Catalog}
    (hcat : cat.WF) {r : Rel} (hr : r.prunable = true) (hwf : r.WF cat)
    (hS : r.readsOnly cat t S = true) (hu : ∀ u, u ≠ t → (cat' u).rows = (cat u).rows)
    (ht : (cat' t).rows.Perm ((cat t).rows.map (Row.project S))) (out : Relation) :
    (r.pruneRead t S (cat t).arity).Allowed cat' out ↔ r.Allowed cat out := by
  rw [← allowedI_reference, ← allowedI_reference]
  exact allowedI_prune hcat hr hwf hS hu ht out

/-! ### The store's weights and the table's rows -/

/-- The rows of a Z-set without negative weights, each as often as its weight. -/
def ZSet.expand (z : ZSet) : Relation := z.flatMap fun x => List.replicate x.2.toNat x.1

omit [Boxes.Ambient] in
theorem ZSet.count_expand (row : Row) : ∀ {z : ZSet}, (∀ x ∈ z, 0 ≤ x.2) →
    ((expand z).count row : Int) = z.weight row
  | [], _ => by simp [expand, WSet.weight_nil]
  | x :: z, h => by
    have ih := count_expand row (z := z) fun y hy => h y (List.mem_cons_of_mem _ hy)
    have hx := h x (List.mem_cons_self ..)
    simp only [expand, List.flatMap_cons, List.count_append, List.count_replicate] at ih ⊢
    rw [WSet.weight_cons]
    by_cases he : x.1 = row
    · simp only [he, beq_self_eq_true, ↓reduceIte]; omega
    · simp only [beq_iff_eq, he, ↓reduceIte]; omega

omit [Boxes.Ambient] in
/-- Where a Z-set weighs each row as often as a table holds it, its consolidated rows are the
table's, in some order. -/
theorem ZSet.expand_consolidate_perm {z : ZSet} {rows : Relation}
    (h : ∀ row, z.weight row = (ZSet.lift rows).weight row) : (consolidate z).expand.Perm rows := by
  have hcount : ∀ row, (ZSet.lift rows).weight row = rows.count row := by
    intro row
    rw [← count_expand row fun x hx => by
      obtain ⟨_, _, rfl⟩ := List.mem_map.mp hx; exact Int.one_nonneg]
    congr 2
    simp only [expand, lift, List.flatMap_map]
    induction rows <;> simp_all
  have hentry : ∀ x ∈ consolidate z, x.2 = z.weight x.1 := by
    intro x hx
    simp only [consolidate, List.mem_filter, List.mem_map] at hx
    obtain ⟨⟨row, _, rfl⟩, _⟩ := hx
    exact sum_filter z row
  refine List.perm_iff_count.mpr fun row => ?_
  have hp : ∀ x ∈ consolidate z, 0 ≤ x.2 := fun x hx => by
    rw [hentry x hx, h, hcount]; omega
  have := count_expand row hp
  rw [ZSet.weight_consolidate, h, hcount] at this
  exact_mod_cast this

omit [Boxes.Ambient] in
/-- **The store holds the cut table** (ruling 658, R5): where the store's Z-set of `t` weighs each
row as often as the table holds it, after any batch, the pruned store's rows are the table's rows
cut to the kept columns. That is the hypothesis `Rel.allowedI_prune` has on table `t`. -/
theorem ZSet.expand_prune_perm {cat : ZCatalog} {t : String} {S : List Nat} {rows : Relation}
    (h : ∀ row, (cat t).weight row = (ZSet.lift rows).weight row) :
    ((cat.prune t S) t).expand.Perm (rows.map (Row.project S)) := by
  simp only [ZCatalog.prune, ↓reduceIte]
  refine expand_consolidate_perm fun row => ?_
  rw [ZSet.weight_map_congr _ h]
  simp [ZSet.lift, WSet.map, List.map_map, Function.comp_def]

/-! ### A batch over the masked store -/

/-- A change with the columns of table `t` outside `S`, of its `n`, set to NULL. -/
def ZCatalog.mask (Δ : ZCatalog) (t : String) (S : List Nat) (n : Nat) : ZCatalog := fun u =>
  if u = t then WSet.map (Row.mask S n) (Δ t) else Δ u

omit [Boxes.Ambient] in
/-- Masking adds up over a change (ruling 658, A3): a change that moves table `u` from `cat` to
`cat'` moves the masked table to the new masked one, once it is masked too. -/
theorem Catalog.mask_moves {cat cat' : Catalog} {Δ : ZCatalog} {t : String} {S : List Nat}
    (ha : (cat' t).arity = (cat t).arity) {u : String}
    (hΔ : ∀ row, (ZSet.lift (cat u).rows ++ Δ u).weight row = (ZSet.lift (cat' u).rows).weight row)
    (row : Row) :
    (ZSet.lift (cat.mask t S u).rows ++ Δ.mask t S (cat t).arity u).weight row =
      (ZSet.lift (cat'.mask t S u).rows).weight row := by
  by_cases h : u = t
  · subst h
    have hl : ∀ rows : Relation, ZSet.lift (rows.map (Row.mask S (cat u).arity)) =
        WSet.map (Row.mask S (cat u).arity) (ZSet.lift rows) := fun rows => by
      simp [ZSet.lift, WSet.map, List.map_map, Function.comp_def]
    simp only [Catalog.mask, ZCatalog.mask, ↓reduceIte, ha, hl]
    rw [← ZSet.weight_map_congr _ hΔ row]
    simp only [WSet.map, List.map_append]
  · simp only [Catalog.mask, ZCatalog.mask, h, ↓reduceIte]
    exact hΔ row

/-- **A batch moves the masked input to the new masked input** (ruling 658, amendment A). `q` is a
strategy's input, `C` the engine's catalog: the old tables under their own names and the changes
under `δ`, each with the weights of the masked table and the masked batch, however its rows are
stored. Then the old masked input and the delta plan's output weigh each row as the new masked
input does, which is what `aggregate_maintained`, `distinct_maintained` and `semi_maintained` ask
of a change.

It masks one table. For a view over two pruned tables, apply it to the catalogs and the change
with the other table masked already: `Catalog.mask_moves` is `hΔ` for these, and `cat` is any
catalog here and in `Rel.allowedI_mask`, which is applied twice in the same way
(`Catalog.mask_wf`). -/
theorem Rel.masked_change {cat cat' : Catalog} {Δ C : ZCatalog} {δ : String → String} {t : String}
    {S : List Nat} {q : Rel} (hq : q.Incremental) (ha : (cat' t).arity = (cat t).arity)
    (hΔ : ∀ u ∈ q.tables, ∀ row,
      (ZSet.lift (cat u).rows ++ Δ u).weight row = (ZSet.lift (cat' u).rows).weight row)
    (hold : C.SameWeights (fun u => ZSet.lift (cat.mask t S u).rows) q.tables)
    (hδ : ZCatalog.SameWeights (fun u => C (δ u)) (Δ.mask t S (cat t).arity) q.tables) (row : Row) :
    (ZSet.lift (q.eval (cat.mask t S)) ++ (q.delta δ).zeval C).weight row =
      (ZSet.lift (q.eval (cat'.mask t S))).weight row := by
  have hnew : ZCatalog.SameWeights (C + fun u => C (δ u))
      (fun u => ZSet.lift (cat'.mask t S u).rows) q.tables := by
    intro u hu row
    rw [ZCatalog.add_apply, WSet.weight_append, hold u hu, hδ u hu]
    rw [← WSet.weight_append]
    exact Catalog.mask_moves ha (hΔ u hu) row
  rw [← zeval_lift hq, ← zeval_lift hq, WSet.weight_append, ← zeval_weight_congr hq hold row,
    ← WSet.weight_append, ← zeval_weight_congr hq hnew row]
  exact (WSet.weight_perm (incremental_sound hq (fun _ _ => rfl) fun _ _ => rfl) row).symm

omit [Boxes.Ambient] in
/-- A change that deletes `dels`, each a row the table holds, and inserts `ins` gives the batch
that `touched_sound` and `extreme_maintained` are about, in some order. -/
theorem ZSet.applyBatch_perm {rows rows' dels ins : Relation}
    (hd : ∀ row, dels.count row ≤ rows.count row)
    (h : ∀ row, (rows.count row : Int) - dels.count row + ins.count row = rows'.count row) :
    (Retention.applyBatch rows dels ins).Perm rows' := by
  refine List.perm_iff_count.mpr fun row => ?_
  have h1 := hd row
  have h2 := h row
  rw [Retention.applyBatch, List.count_append, count_erased]
  omega
where
  count_erased {row : Row} : ∀ {dels rows : Relation},
      (dels.foldl List.erase rows).count row = rows.count row - dels.count row
    | [], _ => rfl
    | d :: dels, rows => by
      rw [List.foldl_cons, count_erased, List.count_erase, List.count_cons]; omega

/-- **From the masked input back to the table**: what the reference allows an aggregate over the
masked input, it allows over the table. The new output that a strategy gives is such a one. -/
theorem Rel.aggregate_of_mask {cat : Catalog} {t : String} {S : List Nat} (hcat : cat.WF) {q : Rel}
    {gs : List Expr} {ms : List Measure} (hr : (Rel.aggregate q gs ms).prunable = true)
    (hwf : (Rel.aggregate q gs ms).WF cat)
    (hS : (Rel.aggregate q gs ms).readsOnly cat t S = true) {out : Relation}
    (h : aggAllowed gs ms (q.eval (cat.mask t S)) out) : (Rel.aggregate q gs ms).Allowed cat out := by
  rw [← allowedI_reference, ← allowedI_mask hcat hr hwf hS, allowedI_reference]
  exact ⟨_, eval_allowed _ q, _, .refl _, h⟩

/-- `Rel.aggregate_of_mask` for a `DISTINCT`. -/
theorem Rel.distinct_of_mask {cat : Catalog} {t : String} {S : List Nat} (hcat : cat.WF) {q : Rel}
    (hr : (Rel.distinct q).prunable = true) (hwf : (Rel.distinct q).WF cat)
    (hS : (Rel.distinct q).readsOnly cat t S = true) {out : Relation}
    (h : IsReps Row.canon (q.eval (cat.mask t S)) out) : (Rel.distinct q).Allowed cat out := by
  rw [← allowedI_reference, ← allowedI_mask hcat hr hwf hS, allowedI_reference]
  exact ⟨_, eval_allowed _ q, _, h, .refl _⟩

/-- `Rel.aggregate_of_mask` for a semi or anti join. -/
theorem Rel.semi_of_mask {cat : Catalog} {t : String} {S : List Nat} (hcat : cat.WF) {a b : Rel}
    {anti : Bool} {on : Expr} (hr : (Rel.semi a b anti on).prunable = true)
    (hwf : (Rel.semi a b anti on).WF cat)
    (hS : (Rel.semi a b anti on).readsOnly cat t S = true) {out : Relation}
    (h : out.Perm ((a.eval (cat.mask t S)).filter
      fun x => hasMatch on (b.eval (cat.mask t S)) x != anti)) :
    (Rel.semi a b anti on).Allowed cat out := by
  rw [← allowedI_reference, ← allowedI_mask hcat hr hwf hS, allowedI_reference]
  exact ⟨_, _, eval_allowed _ a, eval_allowed _ b, h⟩

end Substrait
