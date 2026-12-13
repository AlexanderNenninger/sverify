import Sverify.Analysis.AsofTolerance
import Sverify.Analysis.KindsAllowed
import Sverify.Analysis.Refines
import Sverify.Analysis.Normal

/-!
# A tolerance's native form refines the as-of join it stands for (#3833)

`AsofSite.tolerated` is the form an engine runs an as-of join with a
tolerance in: its own as-of join of the plain site, then the tolerance's
conjunct on the matched pair (ruling 424). `AsofSite.tolerated_refines` proves
that every result the reference allows for that form, it allows for the site
(`Rel.Refines`), and `Rel.tolerateSites_refines` that the same holds of a whole
plan with every ranked, kinded site in the form.

The argument is ruling 424's L2. The site ranks each left row's candidates by
the right `on` column, latest first, and keeps the first (`ROW_NUMBER`, `firstsOf`).
The candidates of one left row that pass the bound are an upper part of them,
since the bound is the left row's and the `on` values are numbers of one kind
(`AsofSite.toleranceKinded`). So filtering them by the bound before the ranking
keeps the first one when it passes and none otherwise (`firstsOf_filter`). For
a left join, a left row whose candidates all fail keeps its row padded with
NULLs, which the native form gets by setting the right columns to NULL.

Errors are outside this theorem: `Rel.Allowed` is about results, and the
checker decides issues apart from them (#2006, ruling 424 amendments E and F).
-/

namespace Substrait

variable [Boxes.Ambient]

/-! ## The first row of each partition -/

omit [Boxes.Ambient] in
theorem samePart_trans {part : List Nat} {x y z : Row} (h₁ : samePart part x y = true)
    (h₂ : samePart part y z = true) : samePart part x z = true := by
  simp only [samePart_eq_keyOf, decide_eq_true_eq] at *; exact h₁.trans h₂

/-- The rows `ROW_NUMBER` numbers 1, its number being the row's last value. -/
def rankOne (r : Row) : Bool := r.getLast? == some (.int 1)

/-- The rows of `s` that come first in their partition, after the rows `pre`:
the rows `ROW_NUMBER` numbers 1. -/
def firstsOf (part : List Nat) : List Row → List Row → List Row
  | _, [] => []
  | pre, x :: s =>
    (if (pre.filter (samePart part x)).isEmpty then [x] else []) ++ firstsOf part (pre ++ [x]) s

/-- **`ROW_NUMBER` numbers 1 the first row of each partition.** -/
theorem windowRows_rowNumber_firsts (part : List Nat) :
    ∀ (pre s : List Row), (windowRows part [.rowNumber] pre s).filter rankOne =
      (firstsOf part pre s).map (· ++ [.int 1])
  | _, [] => rfl
  | pre, x :: s => by
    have ih := windowRows_rowNumber_firsts part (pre ++ [x]) s
    simp only [windowRows, List.map_cons, List.map_nil, List.filter_cons, rankOne, List.getLast?_append,
      List.getLast?_singleton, Option.some_or, WinFn.value, WinFn.valueIn]
    rw [ih]
    simp only [firstsOf, List.map_append]
    cases hf : List.filter (samePart part x) pre with
    | nil => simp
    | cons y ys =>
      have hv : (some (Value.int (((y :: ys).length : Int) + 1)) == some (Value.int 1)) = false := by
        simp only [beq_eq_false_iff_ne, ne_eq, Option.some.injEq, Value.int.injEq,
          List.length_cons]
        omega
      rw [hv]
      simp

omit [Boxes.Ambient] in
theorem firstsOf_append (part : List Nat) :
    ∀ (pre a b : List Row),
      firstsOf part pre (a ++ b) = firstsOf part pre a ++ firstsOf part (pre ++ a) b
  | pre, [], b => by simp [firstsOf]
  | pre, x :: a, b => by
    simp only [List.cons_append, firstsOf, firstsOf_append part (pre ++ [x]) a b,
      List.append_assoc, List.nil_append]

omit [Boxes.Ambient] in
theorem List.isEmpty_append' {α : Type} : ∀ a b : List α, (a ++ b).isEmpty = (a.isEmpty && b.isEmpty)
  | [], _ => rfl
  | _ :: _, _ => rfl

omit [Boxes.Ambient] in
/-- `firstsOf` reads the rows before only through their partitions. -/
theorem firstsOf_congr (part : List Nat) :
    ∀ {p q : List Row} (s : List Row),
      (∀ x ∈ s, (p.filter (samePart part x)).isEmpty = (q.filter (samePart part x)).isEmpty) →
      firstsOf part p s = firstsOf part q s
  | _, _, [], _ => rfl
  | p, q, x :: s, h => by
    simp only [firstsOf, h x List.mem_cons_self]
    congr 1
    refine firstsOf_congr part s fun y hy => ?_
    simp only [List.filter_append, List.isEmpty_append', h y (List.mem_cons_of_mem _ hy)]

omit [Boxes.Ambient] in
/-- Rows of partitions of their own are all first. -/
theorem firstsOf_fresh (part : List Nat) :
    ∀ {pre : List Row} (s : List Row), (∀ x ∈ s, ∀ u ∈ pre, samePart part x u = false) →
      s.Pairwise (fun u v => samePart part v u = false) → firstsOf part pre s = s
  | _, [], _, _ => rfl
  | pre, x :: s, h, hp => by
    have he : (pre.filter (samePart part x)).isEmpty = true := by
      rw [List.isEmpty_iff, List.filter_eq_nil_iff]
      intro u hu
      simp [h x List.mem_cons_self u hu]
    rw [firstsOf, he, ite_eq_left rfl, firstsOf_fresh part s ?_ (List.pairwise_cons.mp hp).2]
    · rfl
    · intro y hy u hu
      rcases List.mem_append.mp hu with hu | hu
      · exact h y (List.mem_cons_of_mem _ hy) u hu
      · rw [List.mem_singleton.mp hu]; exact (List.pairwise_cons.mp hp).1 y hy

omit [Boxes.Ambient] in
/-- A first row is a row of `s`, in no partition of the rows before. -/
theorem firstsOf_mem (part : List Nat) :
    ∀ {pre s : List Row} {u : Row}, u ∈ firstsOf part pre s →
      u ∈ s ∧ ∀ w ∈ pre, samePart part u w = false
  | _, [], _, h => by simp [firstsOf] at h
  | pre, x :: s, u, h => by
    simp only [firstsOf, List.mem_append] at h
    rcases h with h | h
    · split at h
      · rename_i he
        rw [List.mem_singleton.mp h]
        refine ⟨List.mem_cons_self, fun w hw => ?_⟩
        have := List.filter_eq_nil_iff.mp (List.isEmpty_iff.mp he) w hw
        simpa using this
      · simp at h
    · obtain ⟨hs, hw⟩ := firstsOf_mem part h
      exact ⟨List.mem_cons_of_mem _ hs, fun w hw' => hw w (List.mem_append_left _ hw')⟩

omit [Boxes.Ambient] in
/-- First rows are in different partitions. -/
theorem firstsOf_pairwise (part : List Nat) :
    ∀ (pre s : List Row), (firstsOf part pre s).Pairwise (fun u v => samePart part v u = false)
  | _, [] => List.Pairwise.nil
  | pre, x :: s => by
    simp only [firstsOf]
    refine List.pairwise_append.mpr ⟨?_, firstsOf_pairwise part (pre ++ [x]) s, fun u hu v hv => ?_⟩
    · split <;> simp
    · have hux : u = x := by split at hu <;> simp_all
      rw [hux]
      exact (firstsOf_mem part hv).2 x (List.mem_append_right _ (List.mem_singleton.mpr rfl))

omit [Boxes.Ambient] in
/-- **A predicate that holds of the earlier rows of a partition once it holds
of a later one keeps the first row of each partition** (ruling 424 L2):
filtering by it before or after taking the first rows gives the same rows. -/
theorem firstsOf_filter (part : List Nat) (b : Row → Bool) :
    ∀ (pre s : List Row),
      (pre ++ s).Pairwise (fun u v => samePart part u v = true → b v = true → b u = true) →
      (firstsOf part pre s).filter b = firstsOf part (pre.filter b) (s.filter b)
  | _, [], _ => by simp [firstsOf]
  | pre, x :: s, hp => by
    have hp' : ((pre ++ [x]) ++ s).Pairwise
        (fun u v => samePart part u v = true → b v = true → b u = true) := by
      simpa only [List.append_assoc, List.singleton_append] using hp
    have ih := firstsOf_filter part b (pre ++ [x]) s hp'
    simp only [firstsOf, List.filter_append]
    rw [ih]
    cases hb : b x
    · rw [List.filter_cons_of_neg (by simp [hb])]
      simp only [List.filter_append, List.filter_cons, hb, Bool.false_eq_true, ite_false,
        List.filter_nil, List.append_nil]
      split <;> simp [hb]
    · have hpre : ∀ u ∈ pre, samePart part u x = true → b u = true := fun u hu hs =>
        (List.pairwise_append.mp hp).2.2 u hu x List.mem_cons_self hs hb
      have he : (pre.filter b).filter (samePart part x) = pre.filter (samePart part x) := by
        rw [List.filter_filter]
        refine List.filter_congr fun u hu => ?_
        cases hs : samePart part x u
        · rfl
        · simp [hpre u hu (samePart_comm hs)]
      rw [List.filter_cons_of_pos hb]
      simp only [firstsOf, he, List.filter_append, List.filter_cons, hb, ite_true,
        List.filter_nil]
      split <;> simp [hb]

omit [Boxes.Ambient] in
/-- A first row passes a predicate that holds of the earlier rows of a
partition once it holds of a later one, when a row of its partition does. -/
theorem firstsOf_first (part : List Nat) (b : Row → Bool) :
    ∀ {pre s : List Row},
      s.Pairwise (fun u v => samePart part u v = true → b v = true → b u = true) →
      ∀ {u : Row}, u ∈ firstsOf part pre s → ∀ v ∈ s, samePart part u v = true →
        b v = true → b u = true
  | _, [], _, _, h, _, _, _, _ => by simp [firstsOf] at h
  | pre, x :: s, hp, u, h, v, hv, hs, hb => by
    simp only [firstsOf, List.mem_append] at h
    rcases h with h | h
    · have hux : u = x := by split at h <;> simp_all
      rw [hux] at hs ⊢
      rcases List.mem_cons.mp hv with hvx | hv
      · rw [hvx] at hb; exact hb
      · exact (List.pairwise_cons.mp hp).1 v hv hs hb
    · obtain ⟨-, hpre⟩ := firstsOf_mem part h
      rcases List.mem_cons.mp hv with hvx | hv
      · have := hpre x (List.mem_append_right _ (List.mem_singleton.mpr rfl))
        rw [← hvx, hs] at this; cases this
      · exact firstsOf_first part b (List.pairwise_cons.mp hp).2 h v hv hs hb

omit [Boxes.Ambient] in
/-- Every partition has a first row. -/
theorem firstsOf_cover (part : List Nat) :
    ∀ {pre s : List Row} {v : Row}, v ∈ s →
      (∃ u ∈ firstsOf part pre s, samePart part u v = true) ∨ ∃ w ∈ pre, samePart part w v = true
  | _, [], _, h => by simp at h
  | pre, x :: s, v, hv => by
    have hfx : (∃ w ∈ pre, samePart part w x = true) ∨ x ∈ firstsOf part pre (x :: s) := by
      by_cases hx : ∃ w ∈ pre, samePart part w x = true
      · exact .inl hx
      · refine .inr ?_
        have he : (pre.filter (samePart part x)).isEmpty = true := by
          rw [List.isEmpty_iff, List.filter_eq_nil_iff]
          intro w hw hs; exact hx ⟨w, hw, samePart_comm hs⟩
        simp [firstsOf, he]
    rcases List.mem_cons.mp hv with hvx | hv
    · rw [hvx]
      rcases hfx with hx | hx
      · exact .inr hx
      · exact .inl ⟨x, hx, samePart_refl part x⟩
    · rcases firstsOf_cover part (pre := pre ++ [x]) hv with ⟨u, hu, hs⟩ | ⟨w, hw, hs⟩
      · exact .inl ⟨u, by simp only [firstsOf, List.mem_append]; exact .inr hu, hs⟩
      · rcases List.mem_append.mp hw with hw | hw
        · exact .inr ⟨w, hw, hs⟩
        · rw [List.mem_singleton.mp hw] at hs
          rcases hfx with ⟨w', hw', hs'⟩ | hx
          · exact .inr ⟨w', hw', samePart_trans hs' hs⟩
          · exact .inl ⟨x, hx, hs⟩

/-- **The first rows of a ranking filtered by a monotone predicate**: the
first rows of the filtered input. -/
theorem windowRows_filter_firsts {part : List Nat} {β : Row → Bool} {s : List Row}
    (hβ : ∀ z ∈ s, ∀ v : Value, β (z ++ [v]) = β z)
    (hmono : s.Pairwise fun u v => samePart part u v = true → β v = true → β u = true) :
    ((windowRows part [.rowNumber] [] s).filter β).filter rankOne =
      (windowRows part [.rowNumber] [] (s.filter β)).filter rankOne := by
  have hc : ((windowRows part [.rowNumber] [] s).filter β).filter rankOne =
      ((windowRows part [.rowNumber] [] s).filter rankOne).filter β := by
    simp only [List.filter_filter, Bool.and_comm]
  rw [hc, windowRows_rowNumber_firsts, windowRows_rowNumber_firsts, List.filter_map]
  have hf : (firstsOf part [] s).filter (β ∘ (· ++ [Value.int 1])) = (firstsOf part [] s).filter β :=
    List.filter_congr fun z hz => hβ z (firstsOf_mem part hz).1 _
  rw [hf, firstsOf_filter part β [] s (by rw [List.nil_append]; exact hmono)]
  rfl

omit [Boxes.Ambient] in
/-- Rows that pass `P`, as many as `o` has, and `o`'s other rows: a
reordering of `o` whose rows that pass `P` are `L`. -/
theorem perm_filter_split {α : Type} (P : α → Bool) {L o : List α} (hP : ∀ a ∈ L, P a = true)
    (h : List.Perm L (o.filter P)) :
    List.Perm (L ++ o.filter (fun a => !P a)) o ∧ (L ++ o.filter (fun a => !P a)).filter P = L := by
  refine ⟨(h.append (List.Perm.refl _)).trans (List.filter_append_perm P o), ?_⟩
  rw [List.filter_append, List.filter_eq_self.mpr hP, List.filter_filter]
  have h2 : (o.filter fun a => P a && !P a) = [] := List.filter_eq_nil_iff.mpr fun a _ => by simp
  rw [h2, List.append_nil]

/-! ## Relations -/

omit [Boxes.Ambient] in
/-- Two rows of a keyed relation that agree on the key are the same row:
`KeyOn.eq_of_keyOf` of `FunctionalDeps.lean`, which imports all of
`Contracts`; private here so the two never meet in one environment. -/
private theorem KeyOn.eq_of_keyOf' {k : List Nat} :
    ∀ {xs : Relation}, KeyOn k xs → ∀ {a b : Row}, a ∈ xs → b ∈ xs → keyOf k a = keyOf k b → a = b
  | [], _, _, _, ha, _, _ => by simp at ha
  | x :: xs, h, a, b, ha, hb, he => by
    unfold KeyOn at h
    rw [List.pairwise_cons] at h
    rcases List.mem_cons.mp ha with hax | ha <;> rcases List.mem_cons.mp hb with hbx | hb
    · rw [hax, hbx]
    · rw [hax] at he; exact absurd he (h.1 b hb)
    · rw [hbx] at he; exact absurd he.symm (h.1 a ha)
    · exact KeyOn.eq_of_keyOf' h.2 ha hb he

/-- An exact refinement climbs through the layers above a site. -/
theorem AsofLayer.apply_refines {cat : Catalog} {q r : Rel} (h : q.Refines cat r) :
    ∀ ls : List AsofLayer, (AsofLayer.apply ls q).Refines cat (AsofLayer.apply ls r)
  | [] => h
  | .emit m :: ls => (AsofLayer.apply_refines h ls).emit m
  | .project es :: ls => (AsofLayer.apply_refines h ls).project es
  | .filter c :: ls => (AsofLayer.apply_refines h ls).filter c
  | .window p s f :: ls => (AsofLayer.apply_refines h ls).bag.window p s f

omit [Boxes.Ambient] in
theorem AsofLayer.apply_arity_congr {cat : Catalog} {q r : Rel} (h : q.arity cat = r.arity cat) :
    ∀ ls : List AsofLayer, (AsofLayer.apply ls q).arity cat = (AsofLayer.apply ls r).arity cat
  | [] => h
  | l :: ls => by
    cases l <;> simp only [AsofLayer.apply, Rel.arity, AsofLayer.apply_arity_congr h ls]

omit [Boxes.Ambient] in
theorem AsofLayer.apply_wf_congr {cat : Catalog} {q r : Rel} (h : q.arity cat = r.arity cat)
    (hq : q.WF cat) : ∀ ls : List AsofLayer, (AsofLayer.apply ls r).WF cat →
      (AsofLayer.apply ls q).WF cat
  | [], _ => hq
  | l :: ls, hw => by
    cases l <;> simp only [AsofLayer.apply, Rel.WF] at hw ⊢ <;>
      rw [AsofLayer.apply_arity_congr h ls] <;> exact ⟨AsofLayer.apply_wf_congr h hq ls hw.1, hw.2⟩

omit [Boxes.Ambient] in
theorem AsofLayer.apply_closedB_congr {q r : Rel} (h : q.closedB = r.closedB) :
    ∀ ls : List AsofLayer, (AsofLayer.apply ls q).closedB = (AsofLayer.apply ls r).closedB
  | [] => h
  | l :: ls => by
    cases l <;> simp only [AsofLayer.apply, Rel.closedB, AsofLayer.apply_closedB_congr h ls]

/-! ## Conditions -/

theorem Expr.andList_isTrue (row : Row) :
    ∀ L : List Expr, ((Expr.andList L).eval row).isTrue = L.all fun c => (c.eval row).isTrue
  | [] => rfl
  | [e] => by simp [Expr.andList]
  | e :: e' :: es => by
    simp only [Expr.andList, Expr.eval, BinFn.apply, isTrue_and3, List.all_cons,
      Expr.andList_isTrue row (e' :: es)]

omit [Boxes.Ambient] in
theorem List.all_filter_split {α : Type} (p f : α → Bool) :
    ∀ L : List α, L.all f = ((L.filter p).all f && (L.filter fun a => !p a).all f)
  | [] => rfl
  | a :: L => by
    have ih := List.all_filter_split p f L
    cases hp : p a <;> cases hf : f a <;>
      simp only [List.all_cons, List.filter_cons, hp, hf, ih, Bool.not_false, Bool.not_true,
        ite_true, ite_false, Bool.false_eq_true, Bool.true_and, Bool.false_and, Bool.and_comm]

omit [Boxes.Ambient] in
theorem List.all_filter_beq {α : Type} [DecidableEq α] (f : α → Bool) (c : α) :
    ∀ L : List α, c ∈ L → (L.filter fun a => decide (a = c)).all f = f c
  | [], h => by simp at h
  | a :: L, h => by
    by_cases ha : a = c
    · subst ha
      by_cases hL : a ∈ L
      · simp [List.all_filter_beq f a L hL]
      · have : (L.filter fun b => decide (b = a)) = [] :=
          List.filter_eq_nil_iff.mpr fun b hb he => hL (of_decide_eq_true he ▸ hb)
        simp [this]
    · have hL : c ∈ L := by
        rcases List.mem_cons.mp h with h | h
        · exact absurd h.symm ha
        · exact h
      simp [ha, List.all_filter_beq f c L hL]

/-- The site's condition is TRUE exactly where its plain condition and the
tolerance's conjunct are. -/
theorem AsofSite.on_isTrue {s : AsofSite} {ct : Expr} (hr : s.rest = [ct])
    (hm : ct ∈ s.on.conjuncts) (row : Row) :
    (s.on.eval row).isTrue = ((s.plainOn.eval row).isTrue && (ct.eval row).isTrue) := by
  rw [← Expr.all_conjuncts row s.on, AsofSite.plainOn, Expr.andList_isTrue,
    List.all_filter_split (fun c => !s.rest.contains c) _ s.on.conjuncts]
  congr 1
  rw [hr]
  have : (s.on.conjuncts.filter fun a => !!([ct].contains a)) =
      s.on.conjuncts.filter fun a => decide (a = ct) := List.filter_congr fun a _ => by simp
  rw [this, List.all_filter_beq _ ct _ hm]

omit [Boxes.Ambient] in
/-- What a site's condition says: its other conjuncts, and its `on` conjunct. -/
theorem Rel.asofSite_conjuncts {cat : Catalog} {r : Rel} {s : AsofSite}
    (hs : r.asofSite cat = some s) :
    s.rest = s.on.conjuncts.filter (fun c => (c.asofKey (s.numbered.arity cat)).isNone &&
      (c.asofOn (s.numbered.arity cat)).isNone) ∧
    ∃ c₀ ∈ s.on.conjuncts, c₀.asofOn (s.numbered.arity cat) = some (s.lon, s.ron) := by
  unfold Rel.asofSite at hs
  split at hs
  · rename_i layers l rt ty on _
    obtain ⟨⟨keys, lon, ron, rest⟩, hpa, rfl⟩ := Option.map_eq_some_iff.1 hs
    simp only [asofParts, guard, Option.bind_eq_bind, Option.pure_def] at hpa
    split at hpa
    · split at hpa
      · simp only [Option.bind_some] at hpa
        split at hpa
        · rename_i p hp
          obtain ⟨plon, pron⟩ := p
          simp only [Option.some.injEq, Prod.mk.injEq] at hpa
          obtain ⟨-, rfl, rfl, rfl⟩ := hpa
          refine ⟨rfl, ?_⟩
          have : (plon, pron) ∈ on.conjuncts.filterMap (Expr.asofOn (l.arity cat)) := by
            rw [hp]; exact List.mem_singleton.mpr rfl
          simpa using List.mem_filterMap.mp this
        · simp at hpa
      · cases hpa
    · cases hpa
  · simp at hs

omit [Boxes.Ambient] in
theorem Expr.asofBound_eq {n ron : Nat} {c e : Expr} (h : c.asofBound n ron = some e) :
    c = .un .not (.bin .lt (.field (n + ron)) e) ∧ e.refsLtB n = true := by
  unfold Expr.asofBound at h
  split at h
  · rename_i r e'
    split at h
    · rename_i hc
      simp only [Option.some.injEq] at h
      subst h
      simp only [Bool.and_eq_true, beq_iff_eq] at hc
      exact ⟨by rw [hc.1], hc.2⟩
    · cases h
  · cases h

omit [Boxes.Ambient] in
theorem Expr.asofOn_eq {n : Nat} {c : Expr} {lon ron : Nat} (h : c.asofOn n = some (lon, ron)) :
    c = .un .not (.bin .lt (.field lon) (.field (n + ron))) := by
  unfold Expr.asofOn at h
  split at h
  · rename_i a b
    split at h
    · rename_i hc
      simp only [Option.some.injEq, Prod.mk.injEq] at h
      obtain ⟨rfl, rfl⟩ := h
      simp only [Bool.and_eq_true, decide_eq_true_eq] at hc
      have : n + (b - n) = b := by omega
      rw [this]
    · cases h
  · cases h

/-! ## Values -/

theorem Value.not_lt_null_isTrue (v : Value) :
    (UnFn.apply .not (BinFn.apply .lt v .null)).isTrue = false := by
  cases v <;> rfl

theorem Value.notBelow_of_null (e : Value) : e.notBelow .null = false := by
  cases e <;> rfl

theorem Value.not_isNull_isTrue (v : Value) :
    (UnFn.apply .not (UnFn.apply .isNull v)).isTrue = (v != .null) := by
  cases v <;> rfl

omit [Boxes.Ambient] in
theorem Value.eq_val_of_hasKind {k : Kind} {nk : NumKind} (hk : k.numKind? = some nk) {v : Value}
    (hv : v.hasKind k = true) (hn : v ≠ .null) : ∃ i, v = nk.val i := by
  cases k <;> simp only [Kind.numKind?, Option.some.injEq, reduceCtorEq] at hk <;> subst hk <;>
    cases v <;> simp_all [Value.hasKind, NumKind.val]

omit [Boxes.Ambient] in
theorem sortLe_single (k : SortKey) (a b : Row) : sortLe [k] a b = k.le a b := by
  simp [sortLe, lexLe]

omit [Boxes.Ambient] in
/-- A row whose key is NULL sorts after every row where NULLs go last, and
before every row where they go first. -/
theorem sortLe_null {k : SortKey} {a b : Row} :
    (b.getD k.col .null = .null → k.firstNulls = false → sortLe [k] a b = true) ∧
      (a.getD k.col .null = .null → k.firstNulls = true → sortLe [k] a b = true) := by
  have hr := Value.le_totalPre.refl
  constructor
  · intro hb hf
    rw [sortLe_single]
    simp only [SortKey.le, lexLe, hb, SortKey.nullRank, hf, Bool.false_eq_true, ite_false,
      SortKey.valLe]
    cases ha : a.getD k.col .null <;> simp [natLe, hr]
  · intro ha hf
    rw [sortLe_single]
    simp only [SortKey.le, lexLe, ha, SortKey.nullRank, hf, ite_true, SortKey.valLe]
    cases hb : b.getD k.col .null <;> simp [natLe, hr]

/-- The tolerance's conjunct `NOT (right.on < e)` over a join's row, the left
side `n` columns wide (`AsofSite.boundConj`). -/
def tolConj (n ron : Nat) (e : Expr) : Expr := .un .not (.bin .lt (.field (n + ron)) e)

/-- The tolerance's conjunct on a row that starts with a left row `xr`: the
bound is `xr`'s. -/
theorem boundConj_isTrue {e : Expr} {n ron : Nat} (he : e.refsLtB n = true) {xr : Row}
    (hx : xr.length = n) (t : Row) :
    ((tolConj n ron e).eval (xr ++ t)).isTrue =
      (e.eval xr).notBelow ((xr ++ t).getD (n + ron) .null) := by
  simp only [tolConj, Expr.eval]
  rw [Expr.eval_append t (Expr.refsLtB_iff.mp he) hx]
  rfl

/-- **The bound passes an earlier candidate once it passes a later one**:
two candidates of one left row, numbers of one kind in the right `on`
column, the earlier at least the later. -/
theorem bound_mono {e : Expr} {n ron : Nat} {k : SortKey} {nk : NumKind} {kl kr : List Kind}
    (hkc : k.col = n + ron) (hd : k.desc = true) (hnk : (kr.getD ron .other).numKind? = some nk)
    (hek : (e.kindT (kl ++ kr)).map KT.toKind = some (kr.getD ron .other)) (he : e.refsLtB n = true)
    (hkl : kl.length = n) {xr yu yv : Row} (hx : xr.length = n) (hxk : Row.HasKinds kl xr)
    (huk : Row.HasKinds kr yu) (hvk : Row.HasKinds kr yv)
    (hun : (xr ++ yu).getD (n + ron) .null ≠ .null) (hvn : (xr ++ yv).getD (n + ron) .null ≠ .null)
    (hs : sortLe [k] (xr ++ yu) (xr ++ yv) = true)
    (hb : (e.eval xr).notBelow ((xr ++ yv).getD (n + ron) .null) = true) :
    (e.eval xr).notBelow ((xr ++ yu).getD (n + ron) .null) = true := by
  have hgu : (xr ++ yu).getD (n + ron) .null = yu.getD ron .null := by
    simp [List.getD_eq_getElem?_getD, List.getElem?_append_right, hx]
  have hgv : (xr ++ yv).getD (n + ron) .null = yv.getD ron .null := by
    simp [List.getD_eq_getElem?_getD, List.getElem?_append_right, hx]
  rw [hgu] at hun ⊢
  rw [hgv] at hvn hb
  obtain ⟨a, ha⟩ := Value.eq_val_of_hasKind hnk (huk ron) hun
  obtain ⟨b, hb'⟩ := Value.eq_val_of_hasKind hnk (hvk ron) hvn
  obtain ⟨t, ht, htk⟩ := Option.map_eq_some_iff.mp hek
  have hxu : Row.HasKinds (kl ++ kr) (xr ++ yu) := Row.HasKinds.append hxk huk (by rw [hkl, hx])
  have hte := Expr.kindT_sound hxu ht
  rw [Expr.eval_append yu (Expr.refsLtB_iff.mp he) hx] at hte
  simp only [KT.has, htk] at hte
  by_cases hen : e.eval xr = .null
  · rw [hen, Value.notBelow_null] at hb; cases hb
  obtain ⟨j, hj⟩ := Value.eq_val_of_hasKind hnk hte hen
  rw [ha, hj, Value.notBelow_val, decide_eq_true_eq]
  rw [hb', hj, Value.notBelow_val, decide_eq_true_eq] at hb
  rw [sortLe_single] at hs
  have hle := SortKey.le_val hs (by rw [hkc, hgu, ha]) (by rw [hkc, hgv, hb'])
  rw [hd, ite_eq_left rfl] at hle
  exact Int.le_trans hb hle

/-! ## The ranking above the join -/

/-- The layers above the ranking (`asof.py`'s): the rows `ROW_NUMBER`
numbers 1, each read through the projection and the emit. -/
theorem asofTop_eq {n m j : Nat} {em : List Nat} {ps : List Expr}
    (hem : emitsRowNum0 (n + m) j em ps = true) {L : Relation}
    (hL : ∀ r ∈ L, ∃ z : Row, ∃ t : Nat, z.length = n + m ∧ r = z ++ [.int t]) :
    ((L.map fun row => row ++ ps.map (·.eval row)).map fun row => em.map (row.getD · .null)).filter
        (fun row => ((Expr.bin .eq (.field j) (.lit (.int 0))).eval row).isTrue) =
      (L.filter rankOne).map fun row => em.map ((row ++ ps.map (·.eval row)).getD · .null) := by
  rw [List.map_map, List.filter_map]
  congr 1
  refine List.filter_congr fun r hr => ?_
  obtain ⟨z, t, hz, rfl⟩ := hL r hr
  have hv := emitsRowNum0_spec hem hz t
  simp only [Function.comp_def, Expr.eval] at hv ⊢
  rw [hv]
  simp only [rankOne, List.getLast?_append, List.getLast?_singleton, Option.some_or]
  by_cases ht : t = 1
  · subst ht; simp [BinFn.apply, Value.isTrue]
  · have : (t : Int) - 1 ≠ 0 := by omega
    have : (t : Int) ≠ 1 := by omega
    simp [BinFn.apply, Value.isTrue, *]

/-- The left join's step (`AsofSite.toleranceLayers`): each right column kept
where the row has a match that passes the bound, NULL otherwise. -/
def tolMasks (n m ron : Nat) (b : Expr) : List Expr :=
  (List.range m).map fun j =>
    .ifThen (.ifThen (.un .not (.un .isNull (.field (n + ron)))) b (.lit (.bool false)))
      (.field (n + j)) (.lit .null)

/-- The step's emit: the left columns, the masked right ones, the number. -/
def tolEmit (n m : Nat) : List Nat := List.range n ++ (List.range m).map (n + m + 1 + ·) ++ [n + m]

/-- A ranked row through the left join's step. -/
def maskRow (n m ron : Nat) (b : Expr) (r : Row) : Row :=
  (tolEmit n m).map ((r ++ (tolMasks n m ron b).map (·.eval r)).getD · .null)

theorem asofMask_eq {n m ron : Nat} {b : Expr} {z : Row} (hz : z.length = n + m) (t : Nat)
    (hb : ∀ v : Value, (b.eval (z ++ [v])).isTrue = (b.eval z).isTrue)
    (hron : ron < m) :
    maskRow n m ron b (z ++ [.int t]) =
      z.take n ++ (if (z.getD (n + ron) .null != .null) && (b.eval z).isTrue then z.drop n
        else List.replicate m .null) ++ [.int t] := by
  unfold maskRow tolEmit tolMasks
  generalize hT : ((z.getD (n + ron) .null != .null) && (b.eval z).isTrue) = T
  have hg : (z ++ [Value.int t]).getD (n + ron) .null = z.getD (n + ron) .null := by
    simp [List.getD_eq_getElem?_getD, List.getElem?_append_left (show n + ron < z.length by omega)]
  -- The match test, in the form `Expr.eval` unfolds to.
  have htest : (if (UnFn.apply .not (UnFn.apply .isNull ((z ++ [Value.int t]).getD (n + ron) .null))).isTrue
      then b.eval (z ++ [Value.int t]) else Value.bool false).isTrue = T := by
    rw [hg, ← hT, Value.not_isNull_isTrue]
    cases (z.getD (n + ron) .null != .null)
    · simp [Value.isTrue]
    · simp [hb]
  have hC : ((Expr.ifThen (.un .not (.un .isNull (.field (n + ron)))) b
      (.lit (.bool false))).eval (z ++ [.int t])).isTrue = T := htest
  have hM : ((List.range m).map fun j =>
      Expr.ifThen (.ifThen (.un .not (.un .isNull (.field (n + ron)))) b (.lit (.bool false)))
        (.field (n + j)) (.lit .null)).map (·.eval (z ++ [.int t])) =
      if T then z.drop n else List.replicate m .null := by
    rw [List.map_map]
    simp only [Function.comp_def]
    have hpt : ∀ j ∈ List.range m, (Expr.ifThen (.ifThen (.un .not (.un .isNull (.field (n + ron)))) b
        (.lit (.bool false))) (.field (n + j)) (.lit .null)).eval (z ++ [.int t]) =
        if T then (z ++ [Value.int t]).getD (n + j) .null else .null := by
      intro j _
      show (if ((Expr.ifThen (.un .not (.un .isNull (.field (n + ron)))) b
        (.lit (.bool false))).eval (z ++ [.int t])).isTrue then _ else _) = _
      rw [hC]
      rfl
    rw [List.map_congr_left hpt]
    cases T
    · simp
    · simp only [↓reduceIte]
      rw [map_range_getD_off (z ++ [Value.int t]) n m (by simp; omega),
        List.drop_append_of_le_length (by omega), List.take_append_of_le_length (by simp; omega),
        List.take_of_length_le (by simp; omega)]
  rw [hM]
  have hlen : (z ++ [Value.int t]).length = n + m + 1 := by simp [hz]
  have hMl : (if T then z.drop n else List.replicate m .null).length = m := by
    split <;> simp; omega
  simp only [List.map_append]
  congr 1
  · congr 1
    · have := map_range_getD (z ++ [Value.int t] ++ (if T then z.drop n else
        List.replicate m .null)) n (by rw [List.length_append, hlen, hMl]; omega)
      rw [this, List.take_append_of_le_length (by simp; omega),
        List.take_append_of_le_length (by omega)]
    · rw [List.map_map]
      have := map_range_getD_off (z ++ [Value.int t] ++ (if T then z.drop n else
        List.replicate m .null)) (n + m + 1) m (by rw [List.length_append, hlen, hMl]; omega)
      simp only [Function.comp_def]
      rw [this, List.drop_left' hlen, List.take_of_length_le (by omega)]
  · simp only [List.map_cons, List.map_nil, List.cons.injEq, and_true]
    rw [getD_append_left' (by simp; omega), ← hz, ← Nat.add_zero z.length, getD_append_right'] <;> rfl

/-! ## Lists -/

omit [Boxes.Ambient] in
theorem flatMap_congr_mem {α β : Type} {f g : α → List β} :
    ∀ {l : List α}, (∀ a ∈ l, f a = g a) → l.flatMap f = l.flatMap g
  | [], _ => rfl
  | a :: l, h => by
    rw [List.flatMap_cons, List.flatMap_cons, h a List.mem_cons_self,
      flatMap_congr_mem fun b hb => h b (List.mem_cons_of_mem _ hb)]

omit [Boxes.Ambient] in
theorem flatMap_append_perm {α β : Type} (f g : α → List β) :
    ∀ l : List α, List.Perm (l.flatMap fun a => f a ++ g a) (l.flatMap f ++ l.flatMap g)
  | [] => by simp
  | a :: l => by
    simp only [List.flatMap_cons, List.append_assoc]
    exact (((flatMap_append_perm f g l).append_left (g a)).trans
      (List.perm_append_comm_assoc _ _ _)).append_left (f a)

omit [Boxes.Ambient] in
theorem flatMap_ite_singletonB {α β : Type} (p : α → Bool) (f : α → β) :
    ∀ l : List α, (l.flatMap fun a => if p a then [f a] else []) = (l.filter p).map f
  | [] => rfl
  | a :: l => by
    rw [List.flatMap_cons, flatMap_ite_singletonB p f l, List.filter_cons]
    cases h : p a <;> simp

omit [Boxes.Ambient] in
/-- Filtering rows of a ranking by `rankOne` after a map that keeps each row's
number. -/
theorem map_filter_rankOne {g : Row → Row} {L : List Row}
    (hg : ∀ r ∈ L, rankOne (g r) = rankOne r) :
    (L.map g).filter rankOne = (L.filter rankOne).map g := by
  rw [List.filter_map]
  congr 1
  exact List.filter_congr fun r hr => hg r hr

/-- The rows of an inner join: a left row and a right row, the condition TRUE. -/
theorem mem_innerRows {on : Expr} {x y : Relation} {z : Row}
    (h : z ∈ (crossRows x y).filter fun row => (on.eval row).isTrue) :
    ∃ xr ∈ x, ∃ yr ∈ y, z = xr ++ yr ∧ (on.eval z).isTrue = true := by
  obtain ⟨hz, ho⟩ := List.mem_filter.mp h
  unfold crossRows at hz
  obtain ⟨xr, hxr, hz⟩ := List.mem_flatMap.mp hz
  obtain ⟨yr, hyr, rfl⟩ := List.mem_map.mp hz
  exact ⟨xr, hxr, yr, hyr, rfl, ho⟩

theorem boundConj_append {e : Expr} {n ron : Nat} (he : e.refsLtB n = true) {xr yr : Row}
    (hx : xr.length = n) (hy : ron < yr.length) (t : Row) :
    ((tolConj n ron e).eval (xr ++ yr ++ t)).isTrue = ((tolConj n ron e).eval (xr ++ yr)).isTrue := by
  rw [List.append_assoc, boundConj_isTrue he hx, boundConj_isTrue he hx]
  subst hx
  rw [getD_append_right', getD_append_right', getD_append_left' hy]

/-! ## A site's parts -/

/-- What a ranked, kinded tolerance site says of its join's inputs: `N` the
numbered left rows (the number from 0 in column `c`), `R` the right rows,
`n` and `m` their widths, the ranking's key the right `on` column `ron`
descending, the bound `e` over the left columns, its kind and the `on`
column's one numeric kind `nk`, and `plain` the condition without the
tolerance, TRUE only where the `on` column is not NULL. -/
structure AsofCtx (cat : Catalog) (tk : String → List Kind) (N R : Rel) (n m c ron : Nat)
    (k : SortKey) (e plain : Expr) (kl kr : List Kind) (nk : NumKind) : Prop where
  arN : N.arity cat = n
  arR : R.arity cat = m
  wfN : N.WF cat
  wfR : R.WF cat
  clN : N.closedB = true
  clR : R.closedB = true
  c_lt : c < n
  num : N.numberedAt cat c = true
  kcol : k.col = n + ron
  desc : k.desc = true
  ron_lt : ron < m
  kindsN : N.inferKinds cat tk = some kl
  kindsR : R.inferKinds cat tk = some kr
  numk : (kr.getD ron .other).numKind? = some nk
  ekind : (e.kindT (kl ++ kr)).map KT.toKind = some (kr.getD ron .other)
  erefs : e.refsLtB n = true
  plainOn : ∀ row, (plain.eval row).isTrue = true → row.getD (n + ron) .null ≠ .null

section Ctx

variable {cat : Catalog} {tk : String → List Kind} {N R : Rel} {n m c ron : Nat} {k : SortKey}
  {e plain : Expr} {kl kr : List Kind} {nk : NumKind}

theorem AsofCtx.rows (hC : AsofCtx cat tk N R n m c ron k e plain kl kr nk) (hcat : cat.WF)
    (hk : cat.HasKinds tk) {x y : Relation} (hx : N.Allowed cat x) (hy : R.Allowed cat y) :
    (∀ xr ∈ x, xr.length = n ∧ Row.HasKinds kl xr) ∧
      (∀ yr ∈ y, yr.length = m ∧ Row.HasKinds kr yr) ∧ KeyOn [c] x :=
  ⟨fun xr h => ⟨hC.arN ▸ Rel.orderAllowed_arity hcat hC.wfN (Rel.allowed_orderAllowed hC.clN hx) xr h,
      Rel.allowed_kinds hcat hk hC.wfN hC.kindsN hx xr h⟩,
    fun yr h => ⟨hC.arR ▸ Rel.orderAllowed_arity hcat hC.wfR (Rel.allowed_orderAllowed hC.clR hy) yr h,
      Rel.allowed_kinds hcat hk hC.wfR hC.kindsR hy yr h⟩,
    Rel.numberedAt_key hcat hC.num hC.wfN hC.clN hx⟩

/-- Rows in one partition of the ranking come from one left row. -/
theorem AsofCtx.samePart_eq (hC : AsofCtx cat tk N R n m c ron k e plain kl kr nk) {x : Relation}
    (hxr : ∀ xr ∈ x, xr.length = n ∧ Row.HasKinds kl xr) (hkey : KeyOn [c] x) {xu xv tu tv : Row}
    (hxu : xu ∈ x) (hxv : xv ∈ x) (h : samePart [c] (xu ++ tu) (xv ++ tv) = true) : xu = xv := by
  have hck : ∀ {xr : Row}, xr ∈ x → ∀ c' ∈ [c], c' < xr.length := fun hx' c' hc' => by
    rw [List.mem_singleton.mp hc', (hxr _ hx').1]; exact hC.c_lt
  rw [samePart_eq_keyOf, decide_eq_true_eq, keyOf_append_left (hck hxu),
    keyOf_append_left (hck hxv)] at h
  exact hkey.eq_of_keyOf' hxu hxv h

/-- **The bound holds of the earlier of two matches of one left row once it
holds of the later one** (ruling 424 L2). -/
theorem AsofCtx.mono (hC : AsofCtx cat tk N R n m c ron k e plain kl kr nk) {x y : Relation}
    (hxr : ∀ xr ∈ x, xr.length = n ∧ Row.HasKinds kl xr)
    (hyr : ∀ yr ∈ y, yr.length = m ∧ Row.HasKinds kr yr) {xr yu yv : Row} (hx : xr ∈ x)
    (hyu : yu ∈ y) (hyv : yv ∈ y) (hpu : (plain.eval (xr ++ yu)).isTrue = true)
    (hpv : (plain.eval (xr ++ yv)).isTrue = true) (hs : sortLe [k] (xr ++ yu) (xr ++ yv) = true)
    (hb : ((tolConj n ron e).eval (xr ++ yv)).isTrue = true) :
    ((tolConj n ron e).eval (xr ++ yu)).isTrue = true := by
  rw [boundConj_isTrue hC.erefs (hxr xr hx).1] at hb ⊢
  have hkl : kl.length = n := hC.arN ▸ Rel.inferKinds_length hC.wfN hC.kindsN
  exact bound_mono hC.kcol hC.desc hC.numk hC.ekind hC.erefs hkl (hxr xr hx).1 (hxr xr hx).2
    (hyr yu hyu).2 (hyr yv hyv).2 (hC.plainOn _ hpu) (hC.plainOn _ hpv) hs hb

/-! ## An inner join -/

/-- **An inner as-of join with a tolerance**: the ranking of the plain join's
matches, the tolerance's conjunct on the ranked rows, then the first, refines
the ranking of the matches that pass the conjunct. -/
theorem asofInner_refines (hcat : cat.WF) (hk : cat.HasKinds tk)
    (hC : AsofCtx cat tk N R n m c ron k e plain kl kr nk) {j : Nat} {ps : List Expr}
    {em : List Nat} {on : Expr} (hem : emitsRowNum0 (n + m) j em ps = true)
    (hon : ∀ row, (on.eval row).isTrue =
      ((plain.eval row).isTrue && ((tolConj n ron e).eval row).isTrue)) :
    (Rel.filter (.emit (.project (.filter (.window (.join N R .inner plain) [c] [k] [.rowNumber])
        (tolConj n ron e)) ps) em) (.bin .eq (.field j) (.lit (.int 0)))).Refines cat
      (Rel.filter (.emit (.project (.window (.join N R .inner on) [c] [k] [.rowNumber]) ps) em)
        (.bin .eq (.field j) (.lit (.int 0)))) := by
  refine Rel.refines_iff.2 fun out h => ?_
  obtain ⟨_, ⟨_, ⟨_, ⟨iN, ⟨w, ⟨x, y, hx, hy, hj⟩, s', hs', hsort, o, hpo, ho⟩, rfl⟩, rfl⟩, rfl⟩,
    rfl⟩ := h
  rw [windowRowsA_rowNumber ho] at hpo
  obtain ⟨hxr, hyr, hkey⟩ := hC.rows hcat hk hx hy
  have hs'm : ∀ z ∈ s', ∃ xr ∈ x, ∃ yr ∈ y, z = xr ++ yr ∧ (plain.eval z).isTrue = true :=
    fun z hz => mem_innerRows ((hs'.trans hj).mem_iff.mp hz)
  have hlen : ∀ z ∈ s', z.length = n + m := by
    intro z hz
    obtain ⟨xr, hx', yr, hy', rfl, -⟩ := hs'm z hz
    rw [List.length_append, (hxr xr hx').1, (hyr yr hy').1]
  have hβ : ∀ z ∈ s', ∀ v : Value, ((tolConj n ron e).eval (z ++ [v])).isTrue =
      ((tolConj n ron e).eval z).isTrue := by
    intro z hz v
    obtain ⟨xr, hx', yr, hy', rfl, -⟩ := hs'm z hz
    exact boundConj_append hC.erefs (hxr xr hx').1 (by rw [(hyr yr hy').1]; exact hC.ron_lt) [v]
  have hmono : s'.Pairwise fun u v => samePart [c] u v = true →
      ((tolConj n ron e).eval v).isTrue = true → ((tolConj n ron e).eval u).isTrue = true := by
    refine hsort.imp_of_mem fun {u v} hu hv hs hsp hbv => ?_
    obtain ⟨xu, hxu, yu, hyu, rfl, hpu⟩ := hs'm u hu
    obtain ⟨xv, hxv, yv, hyv, rfl, hpv⟩ := hs'm v hv
    have hxe := hC.samePart_eq hxr hkey hxu hxv hsp
    subst hxe
    exact hC.mono hxr hyr hxu hyu hyv hpu hpv hs hbv
  have hsO : (s'.filter fun z => ((tolConj n ron e).eval z).isTrue).Perm
      ((crossRows x y).filter fun row => (on.eval row).isTrue) := by
    have heq : ((crossRows x y).filter fun row => (on.eval row).isTrue) =
        ((crossRows x y).filter fun row => (plain.eval row).isTrue).filter
          fun z => ((tolConj n ron e).eval z).isTrue := by
      rw [List.filter_filter]
      exact List.filter_congr fun z _ => by rw [hon, Bool.and_comm]
    rw [heq]
    exact (hs'.trans hj).filter _
  have hrowsN : ∀ r ∈ iN, ∃ z : Row, ∃ t : Nat, z.length = n + m ∧ r = z ++ [.int t] := by
    intro r hr
    obtain ⟨z, hz, t, rfl⟩ := windowRows_rowNumber_mem [c] (hpo.mem_iff.mp hr)
    exact ⟨z, t, hlen z hz, rfl⟩
  have hfirst := windowRows_filter_firsts (β := fun z => ((tolConj n ron e).eval z).isTrue) hβ hmono
  obtain ⟨hpO, hfO⟩ := perm_filter_split rankOne
    (L := (iN.filter fun z => ((tolConj n ron e).eval z).isTrue).filter rankOne)
    (o := windowRows [c] [.rowNumber] [] (s'.filter fun z => ((tolConj n ron e).eval z).isTrue))
    (fun a ha => (List.mem_filter.mp ha).2)
    (((hpo.filter (fun z => ((tolConj n ron e).eval z).isTrue)).filter rankOne).trans
      (List.Perm.of_eq hfirst))
  have hrowsO : ∀ r ∈ (iN.filter fun z => ((tolConj n ron e).eval z).isTrue).filter rankOne ++
      (windowRows [c] [.rowNumber] [] (s'.filter fun z => ((tolConj n ron e).eval z).isTrue)).filter
        (fun a => !rankOne a), ∃ z : Row, ∃ t : Nat, z.length = n + m ∧ r = z ++ [.int t] := by
    intro r hr
    rcases List.mem_append.mp hr with hr | hr
    · exact hrowsN r (List.mem_filter.mp (List.mem_filter.mp hr).1).1
    · obtain ⟨z, hz, t, rfl⟩ := windowRows_rowNumber_mem [c] (List.mem_filter.mp hr).1
      exact ⟨z, t, hlen z (List.mem_filter.mp hz).1, rfl⟩
  refine ⟨_, ⟨_, ⟨_, ⟨_, ⟨x, y, hx, hy, List.Perm.refl _⟩, _, hsO, hsort.sublist List.filter_sublist,
    _, hpO, windowRows_windowRowsA _ _ _ _⟩, rfl⟩, rfl⟩, ?_⟩
  rw [asofTop_eq hem fun r hr => hrowsN r (List.mem_filter.mp hr).1, asofTop_eq hem hrowsO, hfO]

/-! ## A left join -/

/-- **A left as-of join with a tolerance**: the ranking of the plain join's
matches, each first row's right columns set to NULL where its match fails the
tolerance's conjunct, refines the ranking of the matches that pass it, a
left row with none padded with NULLs. -/
theorem asofLeft_refines (hcat : cat.WF) (hk : cat.HasKinds tk)
    (hC : AsofCtx cat tk N R n m c ron k e plain kl kr nk) {j : Nat} {ps : List Expr}
    {em : List Nat} {on : Expr} (hem : emitsRowNum0 (n + m) j em ps = true)
    (hon : ∀ row, (on.eval row).isTrue =
      ((plain.eval row).isTrue && ((tolConj n ron e).eval row).isTrue)) :
    (Rel.filter (.emit (.project (.emit (.project (.window (.join N R .left plain) [c] [k]
        [.rowNumber]) (tolMasks n m ron (tolConj n ron e))) (tolEmit n m)) ps) em)
        (.bin .eq (.field j) (.lit (.int 0)))).Refines cat
      (Rel.filter (.emit (.project (.window (.join N R .left on) [c] [k] [.rowNumber]) ps) em)
        (.bin .eq (.field j) (.lit (.int 0)))) := by
  refine Rel.refines_iff.2 fun out h => ?_
  obtain ⟨_, ⟨_, ⟨_, ⟨_, ⟨iN, ⟨w, ⟨x, y, hx, hy, hj⟩, s', hs', hsort, o, hpo, ho⟩, rfl⟩, rfl⟩,
    rfl⟩, rfl⟩, rfl⟩ := h
  rw [windowRowsA_rowNumber ho] at hpo
  rw [hC.arR] at hj
  obtain ⟨hxr, hyr, hkey⟩ := hC.rows hcat hk hx hy
  -- Names for the parts of the argument.
  obtain ⟨ms, hms⟩ : ∃ ms : Row → Relation, ∀ xr,
      ms xr = (y.map (xr ++ ·)).filter fun row => (plain.eval row).isTrue := ⟨_, fun _ => rfl⟩
  obtain ⟨nn, hnn⟩ : ∃ nn : Row → Bool, ∀ z, nn z = (z.getD (n + ron) .null != .null) :=
    ⟨_, fun _ => rfl⟩
  obtain ⟨β, hβd⟩ : ∃ β : Row → Bool, ∀ z, β z = ((tolConj n ron e).eval z).isTrue :=
    ⟨_, fun _ => rfl⟩
  obtain ⟨keep, hkeep⟩ : ∃ keep : Row → Bool, ∀ z, keep z = (!nn z || β z) := ⟨_, fun _ => rfl⟩
  obtain ⟨Q, hQ⟩ : ∃ Q : Row → Bool, ∀ xr,
      Q xr = (!(ms xr).isEmpty && ((ms xr).filter β).isEmpty) := ⟨_, fun _ => rfl⟩
  obtain ⟨mask0, hmask0⟩ : ∃ mask0 : Row → Row, ∀ z, mask0 z =
      z.take n ++ (if nn z && β z then z.drop n else List.replicate m .null) := ⟨_, fun _ => rfl⟩
  -- The rows of the plain join.
  have hljEq : ∀ xr, leftJoinRow plain m y xr =
      if (ms xr).isEmpty then [xr ++ List.replicate m .null] else ms xr := by
    intro xr; rw [hms]; rfl
  have hlj : ∀ {xr z : Row}, z ∈ leftJoinRow plain m y xr →
      (ms xr = [] ∧ z = xr ++ List.replicate m .null) ∨ z ∈ ms xr := by
    intro xr z h
    rw [hljEq] at h
    split at h
    · rename_i he
      exact .inl ⟨List.isEmpty_iff.mp he, List.mem_singleton.mp h⟩
    · exact .inr h
  have hljm : ∀ {xr v : Row}, v ∈ ms xr → v ∈ leftJoinRow plain m y xr := by
    intro xr v hv
    have hne : (ms xr).isEmpty = false := List.isEmpty_eq_false_iff.mpr (List.ne_nil_of_mem hv)
    rw [hljEq, hne, ite_eq_right Bool.false_ne_true]
    exact hv
  have hmsm : ∀ {xr z : Row}, z ∈ ms xr →
      ∃ yr ∈ y, z = xr ++ yr ∧ (plain.eval z).isTrue = true := by
    intro xr z h
    rw [hms] at h
    obtain ⟨hm', hp⟩ := List.mem_filter.mp h
    obtain ⟨yr, hy', rfl⟩ := List.mem_map.mp hm'
    exact ⟨yr, hy', rfl, hp⟩
  have hmsnn : ∀ {xr z : Row}, z ∈ ms xr → nn z = true := by
    intro xr z h
    obtain ⟨_, _, _, hp⟩ := hmsm h
    rw [hnn, bne_iff_ne]
    exact hC.plainOn _ hp
  have hpad : ∀ xr ∈ x, nn (xr ++ List.replicate m .null) = false := by
    intro xr h
    rw [hnn, ← (hxr xr h).1, getD_append_right']
    simp [List.getD_eq_getElem?_getD, List.getElem?_replicate, hC.ron_lt]
  have hshape : ∀ z ∈ s', ∃ xr ∈ x, ∃ t : Row, t.length = m ∧ z = xr ++ t ∧
      z ∈ leftJoinRow plain m y xr := by
    intro z hz
    obtain ⟨xr, hx', hz'⟩ := List.mem_flatMap.mp ((hs'.trans hj).mem_iff.mp hz)
    rcases hlj hz' with ⟨-, rfl⟩ | hm'
    · exact ⟨xr, hx', _, List.length_replicate, rfl, hz'⟩
    · obtain ⟨yr, hyr', rfl, -⟩ := hmsm hm'
      exact ⟨xr, hx', yr, (hyr yr hyr').1, rfl, hz'⟩
  have hjoin : ∀ {xr v : Row}, xr ∈ x → v ∈ ms xr → v ∈ s' := fun hx' hv =>
    (hs'.trans hj).mem_iff.mpr (List.mem_flatMap.mpr ⟨_, hx', hljm hv⟩)
  have hlen : ∀ z ∈ s', z.length = n + m := by
    intro z hz
    obtain ⟨xr, hx', t, ht, rfl, -⟩ := hshape z hz
    rw [List.length_append, (hxr xr hx').1, ht]
  have hβw : ∀ z ∈ s', ∀ v : Value, ((tolConj n ron e).eval (z ++ [v])).isTrue =
      ((tolConj n ron e).eval z).isTrue := by
    intro z hz v
    obtain ⟨xr, hx', t, ht, rfl, -⟩ := hshape z hz
    exact boundConj_append hC.erefs (hxr xr hx').1 (by rw [ht]; exact hC.ron_lt) [v]
  have hnnβ : ∀ z ∈ s', β z = true → nn z = true := by
    intro z hz hb
    obtain ⟨xr, hx', t, -, rfl, -⟩ := hshape z hz
    rw [hβd, boundConj_isTrue hC.erefs (hxr xr hx').1] at hb
    rw [hnn, bne_iff_ne]
    intro h0
    rw [h0, Value.notBelow_of_null] at hb
    cases hb
  -- Two rows of one partition, one of them a match: matches of one left row.
  have hpair : ∀ {u v : Row}, u ∈ s' → v ∈ s' → samePart [c] u v = true →
      nn u = true ∨ nn v = true → ∃ xr ∈ x, ∃ yu ∈ y, ∃ yv ∈ y, u = xr ++ yu ∧ v = xr ++ yv ∧
        (plain.eval (xr ++ yu)).isTrue = true ∧ (plain.eval (xr ++ yv)).isTrue = true := by
    intro u v hu hv hs hn'
    obtain ⟨xu, hxu, tu, -, rfl, hlu⟩ := hshape u hu
    obtain ⟨xv, hxv, tv, -, rfl, hlv⟩ := hshape v hv
    have hxe := hC.samePart_eq hxr hkey hxu hxv hs
    subst hxe
    rcases hlj hlu with ⟨he, hpu⟩ | hmu <;> rcases hlj hlv with ⟨he', hpv⟩ | hmv
    · rw [hpu, hpv, hpad _ hxu] at hn'
      simp at hn'
    · rw [he] at hmv; simp at hmv
    · rw [he'] at hmu; simp at hmu
    · obtain ⟨yu, hyu, hu', hpu⟩ := hmsm hmu
      obtain ⟨yv, hyv, hv', hpv⟩ := hmsm hmv
      refine ⟨xu, hxu, yu, hyu, yv, hyv, hu', hv', ?_, ?_⟩
      · rw [← hu']; exact hpu
      · rw [← hv']; exact hpv
  have hmonoβ : s'.Pairwise fun u v => samePart [c] u v = true → β v = true → β u = true := by
    refine hsort.imp_of_mem fun {u v} hu hv hs hsp hbv => ?_
    obtain ⟨xr, hx', yu, hyu, yv, hyv, rfl, rfl, hpu, hpv⟩ :=
      hpair hu hv hsp (.inr (hnnβ v hv hbv))
    rw [hβd] at hbv ⊢
    exact hC.mono hxr hyr hx' hyu hyv hpu hpv hs hbv
  have hmonoK : s'.Pairwise fun u v => samePart [c] u v = true → keep v = true →
      keep u = true := by
    refine hsort.imp_of_mem fun {u v} hu hv hs hsp hkv => ?_
    rw [hkeep] at hkv ⊢
    cases hnu : nn u
    · rfl
    · obtain ⟨xr, hx', yu, hyu, yv, hyv, rfl, rfl, hpu, hpv⟩ := hpair hu hv hsp (.inl hnu)
      have hnv : nn (xr ++ yv) = true := by
        rw [hnn, bne_iff_ne]; exact hC.plainOn _ hpv
      rw [hnv] at hkv
      simp only [Bool.not_true, Bool.false_or] at hkv ⊢
      rw [hβd] at hkv ⊢
      exact hC.mono hxr hyr hx' hyu hyv hpu hpv hs hkv
  -- The first rows of the plain ranking, and what the step makes of them.
  have hFsub : ∀ z ∈ firstsOf [c] [] s', z ∈ s' := fun z hz => (firstsOf_mem [c] hz).1
  have hkeepId : ∀ z ∈ s', keep z = true → mask0 z = z := by
    intro z hz hk'
    obtain ⟨xr, hx', t, -, rfl, hl⟩ := hshape z hz
    rw [hmask0, List.take_left' (hxr xr hx').1]
    rw [hkeep] at hk'
    cases hnz : nn (xr ++ t)
    · rcases hlj hl with ⟨-, hp⟩ | hm'
      · rw [ite_eq_right (by simp)]; exact hp.symm
      · rw [hmsnn hm'] at hnz; cases hnz
    · rw [hnz] at hk'
      simp only [Bool.not_true, Bool.false_or] at hk'
      rw [ite_eq_left (by rw [hk']; rfl), List.drop_left' (hxr xr hx').1]
  have hdropId : ∀ z, keep z = false → mask0 z = z.take n ++ List.replicate m .null := by
    intro z hk'
    have hc' : ¬ ((nn z && β z) = true) := by
      intro hc'
      simp only [Bool.and_eq_true] at hc'
      rw [hkeep, hc'.1, hc'.2] at hk'
      cases hk'
    rw [hmask0, ite_eq_right hc']
  -- The left rows whose matches all fail the bound.
  have hsing : ∀ c' ∈ [c], c' < n := fun c' hc' => by
    rw [List.mem_singleton.mp hc']; exact hC.c_lt
  have hT : List.Perm (((firstsOf [c] [] s').filter fun z => !keep z).map (·.take n)) (x.filter Q) := by
    refine (List.perm_ext_iff_of_nodup ?_ ?_).2 fun xr => ⟨fun h => ?_, fun h => ?_⟩
    · rw [List.Nodup, List.pairwise_map]
      refine ((firstsOf_pairwise [c] [] s').sublist List.filter_sublist).imp_of_mem
        fun {a b} ha hb hab heq => ?_
      have hal := hlen a (hFsub a (List.mem_filter.mp ha).1)
      have hbl := hlen b (hFsub b (List.mem_filter.mp hb).1)
      have hs : samePart [c] b a = true := by
        rw [samePart_eq_keyOf, decide_eq_true_eq, ← keyOf_take (row := b) hsing,
          ← keyOf_take (row := a) hsing, heq]
      rw [hs] at hab; cases hab
    · exact (hkey.sublist List.filter_sublist).imp fun h he => h (by rw [he])
    · obtain ⟨z, hz, rfl⟩ := List.mem_map.mp h
      obtain ⟨hzF, hkz⟩ := List.mem_filter.mp hz
      have hkz' : keep z = false := by simpa using hkz
      obtain ⟨xr, hx', t, -, rfl, hl⟩ := hshape z (hFsub z hzF)
      have hk2 := hkz'
      rw [hkeep] at hk2
      have hnz : nn (xr ++ t) = true := by
        cases h' : nn (xr ++ t)
        · rw [h'] at hk2; cases hk2
        · rfl
      have hbz : β (xr ++ t) = false := by
        rw [hnz] at hk2; simpa using hk2
      have hmz : xr ++ t ∈ ms xr := by
        rcases hlj hl with ⟨-, hp⟩ | hm'
        · rw [hp, hpad xr hx'] at hnz; cases hnz
        · exact hm'
      rw [List.take_left' (hxr xr hx').1]
      refine List.mem_filter.mpr ⟨hx', ?_⟩
      rw [hQ, List.isEmpty_eq_false_iff.mpr (List.ne_nil_of_mem hmz), Bool.not_false,
        Bool.true_and, List.isEmpty_iff, List.filter_eq_nil_iff]
      intro v hv hbv
      obtain ⟨yv, -, rfl, -⟩ := hmsm hv
      have hsp : samePart [c] (xr ++ t) (xr ++ yv) = true := by
        rw [samePart_eq_keyOf, decide_eq_true_eq, ← keyOf_take (row := xr ++ t) hsing,
          ← keyOf_take (row := xr ++ yv) hsing, List.take_left' (hxr xr hx').1,
          List.take_left' (hxr xr hx').1]
      have := firstsOf_first [c] β hmonoβ hzF _ (hjoin hx' hv) hsp hbv
      rw [this] at hbz; cases hbz
    · obtain ⟨hx', hq⟩ := List.mem_filter.mp h
      have hq1 : ms xr ≠ [] := by
        intro h0; rw [hQ, h0] at hq; simp at hq
      have hq2 : (ms xr).filter β = [] := by
        rw [hQ] at hq; simp only [Bool.and_eq_true] at hq; exact List.isEmpty_iff.mp hq.2
      obtain ⟨v, hv⟩ := List.exists_mem_of_ne_nil _ hq1
      rcases firstsOf_cover [c] (pre := []) (hjoin hx' hv) with ⟨u, hu, hsp⟩ | ⟨w, hw, _⟩
      · obtain ⟨xu, hxu, tu, -, rfl, hlu⟩ := hshape u (hFsub u hu)
        obtain ⟨yv, -, rfl, -⟩ := hmsm hv
        have hxe := hC.samePart_eq hxr hkey hxu hx' hsp
        subst hxe
        have hmu : xu ++ tu ∈ ms xu := by
          rcases hlj hlu with ⟨h0, -⟩ | h'
          · exact absurd h0 hq1
          · exact h'
        have hbu : β (xu ++ tu) = false := by
          cases hb : β (xu ++ tu)
          · rfl
          · have hm2 : xu ++ tu ∈ (ms xu).filter β := List.mem_filter.mpr ⟨hmu, hb⟩
            rw [hq2] at hm2; cases hm2
        refine List.mem_map.mpr ⟨xu ++ tu, List.mem_filter.mpr ⟨hu, ?_⟩,
          List.take_left' (hxr xu hxu).1⟩
        rw [hkeep, hmsnn hmu, hbu]; rfl
      · simp at hw
  have hmaskP : List.Perm ((firstsOf [c] [] s').map mask0)
      ((x.filter Q).map (· ++ List.replicate m .null) ++ (firstsOf [c] [] s').filter keep) := by
    have h1 := ((List.filter_append_perm keep (firstsOf [c] [] s')).map mask0).symm
    rw [List.map_append] at h1
    have h2 : ((firstsOf [c] [] s').filter keep).map mask0 = (firstsOf [c] [] s').filter keep := by
      conv_rhs => rw [← List.map_id ((firstsOf [c] [] s').filter keep)]
      exact List.map_congr_left fun z hz =>
        hkeepId z (hFsub z (List.mem_filter.mp hz).1) (List.mem_filter.mp hz).2
    have h3 : ((firstsOf [c] [] s').filter fun z => !keep z).map mask0 =
        (((firstsOf [c] [] s').filter fun z => !keep z).map (·.take n)).map
          (· ++ List.replicate m .null) := by
      rw [List.map_map]
      exact List.map_congr_left fun z hz => hdropId z (by simpa using (List.mem_filter.mp hz).2)
    rw [h2, h3] at h1
    exact h1.trans (((List.Perm.refl _).append (hT.map _)).trans List.perm_append_comm)
  -- The left rows whose matches all fail, and the other rows: in another partition.
  have hdisj : ∀ p ∈ (x.filter Q).map (· ++ List.replicate m .null), ∀ z ∈ s'.filter keep,
      samePart [c] z p = false := by
    intro p hp z hz
    obtain ⟨xa, hxa, rfl⟩ := List.mem_map.mp hp
    obtain ⟨hxa, hqa⟩ := List.mem_filter.mp hxa
    obtain ⟨hzs, hkz⟩ := List.mem_filter.mp hz
    cases hsp : samePart [c] z (xa ++ List.replicate m .null)
    · rfl
    · exfalso
      obtain ⟨xz, hxz, t, -, rfl, hl⟩ := hshape z hzs
      have hxe := hC.samePart_eq hxr hkey hxz hxa hsp
      subst hxe
      rw [hQ] at hqa
      simp only [Bool.and_eq_true, Bool.not_eq_true', List.isEmpty_eq_false_iff,
        List.isEmpty_iff] at hqa
      rcases hlj hl with ⟨h0, -⟩ | hm'
      · exact hqa.1 h0
      · rw [hkeep, hmsnn hm', Bool.not_true, Bool.false_or] at hkz
        have hm2 : xz ++ t ∈ (ms xz).filter β := List.mem_filter.mpr ⟨hm', hkz⟩
        rw [hqa.2] at hm2; cases hm2
  have hNp : ((x.filter Q).map (· ++ List.replicate m .null)).Pairwise
      fun u v => samePart [c] v u = false := by
    refine List.pairwise_map.mpr ((hkey.sublist List.filter_sublist).imp_of_mem
      fun {a b} ha hb hab => ?_)
    have hck : ∀ {xr : Row}, xr ∈ x.filter Q → ∀ c' ∈ [c], c' < xr.length := fun h' c' hc' => by
      rw [List.mem_singleton.mp hc', (hxr _ (List.mem_filter.mp h').1).1]; exact hC.c_lt
    rw [samePart_eq_keyOf, keyOf_append_left (hck hb), keyOf_append_left (hck ha)]
    exact decide_eq_false (Ne.symm hab)
  have hfS : firstsOf [c] [] (s'.filter keep) = (firstsOf [c] [] s').filter keep := by
    have := firstsOf_filter [c] keep [] s' (by rw [List.nil_append]; exact hmonoK)
    rw [List.filter_nil] at this
    exact this.symm
  -- The input of the reference's ranking.
  have hbase : List.Perm (s'.filter keep ++ (x.filter Q).map (· ++ List.replicate m .null))
      (x.flatMap (leftJoinRow on m y)) := by
    have hper : ∀ xr ∈ x, leftJoinRow on m y xr = (leftJoinRow plain m y xr).filter keep ++
        (if Q xr then [xr ++ List.replicate m .null] else []) := by
      intro xr hx'
      have hon' : ((y.map (xr ++ ·)).filter fun row => (on.eval row).isTrue) = (ms xr).filter β := by
        rw [hms, List.filter_filter]
        exact List.filter_congr fun z _ => by rw [hon, hβd, Bool.and_comm]
      have hlo : leftJoinRow on m y xr = if ((ms xr).filter β).isEmpty then
          [xr ++ List.replicate m .null] else (ms xr).filter β := by
        rw [← hon']; rfl
      have hmk : (ms xr).filter keep = (ms xr).filter β := List.filter_congr fun z hz => by
        rw [hkeep, hmsnn hz, Bool.not_true, Bool.false_or]
      rw [hlo, hljEq, hQ]
      cases he : (ms xr).isEmpty
      · simp only [Bool.not_false, Bool.true_and, Bool.false_eq_true, ite_false, hmk]
        cases hf2 : ((ms xr).filter β).isEmpty
        · simp
        · simp [List.isEmpty_iff.mp hf2]
      · rw [List.isEmpty_iff.mp he]
        simp [hkeep, hpad xr hx']
    rw [flatMap_congr_mem hper]
    refine List.Perm.trans ?_ (flatMap_append_perm _ _ x).symm
    rw [flatMap_ite_singletonB, ← List.filter_flatMap]
    exact ((hs'.trans hj).filter keep).append (List.Perm.refl _)
  have hNnull : ∀ p ∈ (x.filter Q).map (· ++ List.replicate m .null), p.getD k.col .null = .null := by
    intro p hp
    obtain ⟨xa, hxa, rfl⟩ := List.mem_map.mp hp
    rw [hC.kcol, ← (hxr xa (List.mem_filter.mp hxa).1).1, getD_append_right']
    simp [List.getD_eq_getElem?_getD, List.getElem?_replicate, hC.ron_lt]
  obtain ⟨sO, hsO, hsortO, hFO, hsOm⟩ : ∃ sO : List Row,
      List.Perm sO (x.flatMap (leftJoinRow on m y)) ∧ sO.Pairwise (sortLe [k] · · = true) ∧
      List.Perm ((firstsOf [c] [] s').map mask0) (firstsOf [c] [] sO) ∧
      ∀ z ∈ sO, z ∈ s'.filter keep ∨ z ∈ (x.filter Q).map (· ++ List.replicate m .null) := by
    have hsortS := hsort.sublist (List.filter_sublist (p := keep))
    cases hf : k.firstNulls
    · refine ⟨_, hbase, ?_, ?_, fun z hz => List.mem_append.mp hz⟩
      · refine List.pairwise_append.mpr ⟨hsortS, ?_, fun a _ b hb => sortLe_null.1 (hNnull b hb) hf⟩
        exact List.pairwise_of_forall_mem_list fun a _ b hb => sortLe_null.1 (hNnull b hb) hf
      · rw [firstsOf_append, List.nil_append, hfS, firstsOf_fresh [c] _ ?_ hNp]
        · exact hmaskP.trans List.perm_append_comm
        · intro p hp u hu
          have := hdisj p hp u hu
          cases h' : samePart [c] p u
          · rfl
          · rw [samePart_comm h'] at this; cases this
    · refine ⟨_, List.perm_append_comm.trans hbase, ?_, ?_,
        fun z hz => (List.mem_append.mp hz).symm⟩
      · refine List.pairwise_append.mpr ⟨?_, hsortS, fun a ha b _ => sortLe_null.2 (hNnull a ha) hf⟩
        exact List.pairwise_of_forall_mem_list fun a ha b _ => sortLe_null.2 (hNnull a ha) hf
      · rw [firstsOf_append, List.nil_append,
          firstsOf_fresh [c] (pre := []) _ (fun _ _ _ h' => by simp at h') hNp,
          firstsOf_congr [c] (q := []) _ ?_, hfS]
        · exact hmaskP
        · intro z hz
          rw [List.filter_nil]
          show _ = true
          rw [List.isEmpty_iff, List.filter_eq_nil_iff]
          intro p hp h'
          rw [hdisj p hp z hz] at h'
          cases h'
  -- The step on the ranked rows.
  have hmaskW : ∀ z ∈ s', ∀ t : Nat,
      maskRow n m ron (tolConj n ron e) (z ++ [.int t]) = mask0 z ++ [.int t] := by
    intro z hz t
    rw [asofMask_eq (hlen z hz) t (hβw z hz) hC.ron_lt, hmask0, hnn, hβd]
  have hmlen : ∀ z ∈ s', (mask0 z).length = n + m := by
    intro z hz
    have := hlen z hz
    rw [hmask0, List.length_append, List.length_take]
    split <;> simp <;> omega
  have hgW : ∀ r ∈ windowRows [c] [.rowNumber] [] s',
      rankOne (maskRow n m ron (tolConj n ron e) r) = rankOne r := by
    intro r hr
    obtain ⟨z, hz, t, rfl⟩ := windowRows_rowNumber_mem [c] hr
    rw [hmaskW z hz t]
    simp only [rankOne, List.getLast?_append, List.getLast?_singleton, Option.some_or]
  have hLp : List.Perm ((iN.map (maskRow n m ron (tolConj n ron e))).filter rankOne)
      ((windowRows [c] [.rowNumber] [] sO).filter rankOne) := by
    refine ((hpo.map _).filter _).trans ?_
    rw [map_filter_rankOne hgW, windowRows_rowNumber_firsts, windowRows_rowNumber_firsts]
    have h4 : ((firstsOf [c] [] s').map (· ++ [Value.int 1])).map (maskRow n m ron (tolConj n ron e)) =
        ((firstsOf [c] [] s').map mask0).map (· ++ [.int 1]) := by
      rw [List.map_map, List.map_map]
      exact List.map_congr_left fun z hz => hmaskW z (hFsub z hz) 1
    rw [h4]
    exact hFO.map _
  obtain ⟨hpO, hfO⟩ := perm_filter_split rankOne (fun a ha => (List.mem_filter.mp ha).2) hLp
  have hrowsM : ∀ r ∈ iN.map (maskRow n m ron (tolConj n ron e)),
      ∃ z : Row, ∃ t : Nat, z.length = n + m ∧ r = z ++ [.int t] := by
    intro r hr
    obtain ⟨r0, hr0, rfl⟩ := List.mem_map.mp hr
    obtain ⟨z, hz, t, rfl⟩ := windowRows_rowNumber_mem [c] (hpo.mem_iff.mp hr0)
    exact ⟨mask0 z, t, hmlen z hz, hmaskW z hz t⟩
  have hrowsO : ∀ r ∈ (iN.map (maskRow n m ron (tolConj n ron e))).filter rankOne ++
      (windowRows [c] [.rowNumber] [] sO).filter (fun a => !rankOne a),
      ∃ z : Row, ∃ t : Nat, z.length = n + m ∧ r = z ++ [.int t] := by
    intro r hr
    rcases List.mem_append.mp hr with hr | hr
    · exact hrowsM r (List.mem_filter.mp hr).1
    · obtain ⟨z, hz, t, rfl⟩ := windowRows_rowNumber_mem [c] (List.mem_filter.mp hr).1
      refine ⟨z, t, ?_, rfl⟩
      rcases hsOm z hz with hz | hz
      · exact hlen z (List.mem_filter.mp hz).1
      · obtain ⟨xa, hxa, rfl⟩ := List.mem_map.mp hz
        rw [List.length_append, (hxr xa (List.mem_filter.mp hxa).1).1, List.length_replicate]
  have hcomp : ((iN.map fun row => row ++ (tolMasks n m ron (tolConj n ron e)).map (·.eval row)).map
      fun row => (tolEmit n m).map (row.getD · .null)) = iN.map (maskRow n m ron (tolConj n ron e)) := by
    rw [List.map_map]; rfl
  refine ⟨_, ⟨_, ⟨_, ⟨_, ⟨x, y, hx, hy, List.Perm.refl _⟩, sO, by rw [hC.arR]; exact hsO, hsortO,
    _, hpO, windowRows_windowRowsA _ _ _ _⟩, rfl⟩, rfl⟩, ?_⟩
  rw [hcomp, asofTop_eq hem hrowsM, asofTop_eq hem hrowsO, hfO]

end Ctx

/-! ## The site -/

omit [Boxes.Ambient] in
theorem AsofLayer.apply_closedB_eq {r : Rel} :
    ∀ ls : List AsofLayer, (AsofLayer.apply ls r).closedB = r.closedB
  | [] => rfl
  | l :: ls => by
    cases l <;> simp only [AsofLayer.apply, Rel.closedB, AsofLayer.apply_closedB_eq ls]

omit [Boxes.Ambient] in
/-- A ranked site's layers, and its native form (`AsofSite.tolerated`) as the
same layers with the conjunct's step directly above the ranking. -/
theorem AsofSite.ranked_spec {cat : Catalog} {s : AsofSite} {e : Expr}
    (h : s.ranked cat = true) :
    ∃ (c : Nat) (k : SortKey) (ps : List Expr) (em : List Nat) (j : Nat) (pre : List AsofLayer),
      s.layers = pre.reverse ++ [.filter (.bin .eq (.field j) (.lit (.int 0))),
        .emit em, .project ps, .window [c] [k] [.rowNumber]] ∧
      s.tolerated cat e = AsofLayer.apply pre.reverse (AsofLayer.apply
        ([.filter (.bin .eq (.field j) (.lit (.int 0))), .emit em, .project ps] ++
          (s.toleranceLayers (s.numbered.arity cat) (s.right.arity cat) (s.boundConj cat e)).reverse ++
          [.window [c] [k] [.rowNumber]]) (.join s.numbered s.right s.type s.plainOn)) ∧
      c < s.numbered.arity cat ∧ s.numbered.numberedAt cat c = true ∧
      k.col = s.numbered.arity cat + s.ron ∧ k.desc = true ∧
      emitsRowNum0 (s.numbered.arity cat + s.right.arity cat) j em ps = true := by
  have h' := h
  unfold AsofSite.ranked at h'
  dsimp only at h'
  split at h'
  · rename_i c k ps em j pre hrev
    simp only [Bool.and_eq_true, decide_eq_true_eq, beq_iff_eq] at h'
    obtain ⟨⟨⟨⟨hc, hn⟩, hkc⟩, hd⟩, hem⟩ := h'
    have hlay : s.layers = pre.reverse ++ [.filter (.bin .eq (.field j) (.lit (.int 0))), .emit em,
        .project ps, .window [c] [k] [.rowNumber]] := by
      rw [← List.reverse_reverse s.layers, hrev]; simp
    refine ⟨c, k, ps, em, j, pre, hlay, ?_, hc, hn, hkc, hd, hem⟩
    unfold AsofSite.tolerated
    rw [ite_eq_left h]
    dsimp only
    rw [hrev, ← AsofLayer.apply_append]
    congr 1
    simp
  · cases h'

theorem asofOn_eval_null {a b : Nat} {row : Row} (h : row.getD b .null = .null) :
    ((Expr.un .not (.bin .lt (.field a) (.field b))).eval row).isTrue = false := by
  have : ((Expr.un .not (.bin .lt (.field a) (.field b))).eval row).isTrue =
      (UnFn.apply .not (BinFn.apply .lt (row.getD a .null) (row.getD b .null))).isTrue := rfl
  rw [this, h, Value.not_lt_null_isTrue]

/-- **What a ranked, kinded tolerance site says** (`AsofCtx`), its condition
split into the plain one and the conjunct, and its layers. -/
theorem AsofSite.ctx {cat : Catalog} {tk : String → List Kind} {r : Rel} {s : AsofSite}
    (hs : r.asofSite cat = some s) (hwf : r.WF cat) (hcl : r.closedB = true) {e : Expr}
    (he : s.tolerance cat = some e) (hr : s.ranked cat = true)
    (hkd : s.toleranceKinded cat tk = true) :
    ∃ (c : Nat) (k : SortKey) (ps : List Expr) (em : List Nat) (j : Nat) (pre : List AsofLayer)
      (kl kr : List Kind) (nk : NumKind),
      AsofCtx cat tk s.numbered s.right (s.numbered.arity cat) (s.right.arity cat) c s.ron k e
        s.plainOn kl kr nk ∧
      (∀ row, (s.on.eval row).isTrue = ((s.plainOn.eval row).isTrue &&
        ((tolConj (s.numbered.arity cat) s.ron e).eval row).isTrue)) ∧
      emitsRowNum0 (s.numbered.arity cat + s.right.arity cat) j em ps = true ∧
      s.layers = pre.reverse ++ [.filter (.bin .eq (.field j) (.lit (.int 0))),
        .emit em, .project ps, .window [c] [k] [.rowNumber]] ∧
      s.tolerated cat e = AsofLayer.apply pre.reverse (AsofLayer.apply
        ([.filter (.bin .eq (.field j) (.lit (.int 0))), .emit em, .project ps] ++
          (s.toleranceLayers (s.numbered.arity cat) (s.right.arity cat) (s.boundConj cat e)).reverse ++
          [.window [c] [k] [.rowNumber]]) (.join s.numbered s.right s.type s.plainOn)) := by
  obtain ⟨c, k, ps, em, j, pre, hlay, htol, hc, hnum, hkc, hd, hem⟩ :=
    AsofSite.ranked_spec (e := e) hr
  obtain ⟨hrest, c₀, hc₀, hc₀on⟩ := Rel.asofSite_conjuncts hs
  have hrs := Rel.asofSite_sound hs
  subst hrs
  have hwf' : (AsofLayer.apply s.layers (.join s.numbered s.right s.type s.on)).WF cat := hwf
  have hcl' : (AsofLayer.apply s.layers (.join s.numbered s.right s.type s.on)).closedB = true := hcl
  have hjwf := AsofLayer.apply_wf hwf'
  have hjcl := Bool.and_eq_true_iff.mp (AsofLayer.apply_closedB hcl')
  have he0 := he
  unfold AsofSite.tolerance at he
  split at he
  · rename_i ct hct
    obtain ⟨hctE, herefs⟩ := Expr.asofBound_eq he
    cases hkN : s.numbered.inferKinds cat tk with
    | none => simp [AsofSite.toleranceKinded, he0, hkN] at hkd
    | some kl =>
    cases hkR : s.right.inferKinds cat tk with
    | none => simp [AsofSite.toleranceKinded, he0, hkN, hkR] at hkd
    | some kr =>
    simp only [AsofSite.toleranceKinded, he0, hkN, hkR, Bool.and_eq_true, decide_eq_true_eq] at hkd
    obtain ⟨hnk0, hek⟩ := hkd
    obtain ⟨nk, hnk⟩ := Option.isSome_iff_exists.mp hnk0
    have hkrl : kr.length = s.right.arity cat := Rel.inferKinds_length hjwf.2.1 hkR
    have hron : s.ron < s.right.arity cat := by
      rw [← hkrl]
      apply Classical.byContradiction
      intro hge
      rw [List.getD_eq_getElem?_getD, List.getElem?_eq_none (by omega)] at hnk
      simp [Kind.numKind?] at hnk
    have hpl : ∀ row, (s.plainOn.eval row).isTrue = true →
        row.getD (s.numbered.arity cat + s.ron) .null ≠ .null := by
      intro row hp h0
      rw [AsofSite.plainOn, Expr.andList_isTrue, List.all_eq_true] at hp
      have hnot : (!s.rest.contains c₀) = true := by
        cases hcon : s.rest.contains c₀
        · rfl
        · exfalso
          rw [List.contains_iff_mem, hrest] at hcon
          have := (List.mem_filter.mp hcon).2
          rw [hc₀on] at this
          simp at this
      have hc0 := hp c₀ (List.mem_filter.mpr ⟨hc₀, hnot⟩)
      rw [Expr.asofOn_eq hc₀on, asofOn_eval_null h0] at hc0
      cases hc0
    have hm : ct ∈ s.on.conjuncts := by
      have h1 : ct ∈ s.rest := by rw [hct]; exact List.mem_singleton_self ct
      rw [hrest] at h1
      exact (List.mem_filter.mp h1).1
    refine ⟨c, k, ps, em, j, pre, kl, kr, nk, ⟨rfl, rfl, hjwf.1, hjwf.2.1, hjcl.1, hjcl.2, hc, hnum,
      hkc, hd, hron, hkN, hkR, hnk, hek, herefs, hpl⟩, fun row => ?_, hem, hlay, htol⟩
    rw [AsofSite.on_isTrue hct hm row, hctE]
    rfl
  · cases he

/-- **A tolerance's native form refines the site** (#3833, ruling 424 L2):
every result the reference allows for `AsofSite.tolerated`, it allows for the
as-of join with the tolerance in its condition. -/
theorem AsofSite.tolerated_refines {cat : Catalog} {tk : String → List Kind} (hcat : cat.WF)
    (hk : cat.HasKinds tk) {r : Rel} {s : AsofSite} (hs : r.asofSite cat = some s)
    (hwf : r.WF cat) (hcl : r.closedB = true) {e : Expr} (he : s.tolerance cat = some e)
    (hr : s.ranked cat = true) (hkd : s.toleranceKinded cat tk = true) :
    (s.tolerated cat e).Refines cat r := by
  obtain ⟨c, k, ps, em, j, pre, kl, kr, nk, hC, hon, hem, hlay, htol⟩ :=
    AsofSite.ctx hs hwf hcl he hr hkd
  rw [← Rel.asofSite_sound hs, htol, AsofSite.toRel, hlay, AsofLayer.apply_append pre.reverse]
  refine AsofLayer.apply_refines ?_ pre.reverse
  cases hty : s.type
  · simp only [AsofSite.toleranceLayers, hty, AsofSite.boundConj, List.reverse_cons,
      List.reverse_nil, List.nil_append, List.cons_append, List.singleton_append, AsofLayer.apply]
    exact asofInner_refines hcat hk hC hem hon
  · simp only [AsofSite.toleranceLayers, hty, AsofSite.boundConj, List.reverse_cons,
      List.reverse_nil, List.nil_append, List.cons_append, List.singleton_append, AsofLayer.apply]
    exact asofLeft_refines hcat hk hC hem hon

/-! ## The whole plan -/

omit [Boxes.Ambient] in
theorem Expr.refsLt_mono : ∀ {e : Expr} {n n' : Nat}, n ≤ n' → e.refsLt n → e.refsLt n'
  | .lit _, _, _, _, _ => trivial
  | .field _, _, _, h, h' => Nat.lt_of_lt_of_le h' h
  | .un _ a, _, _, h, h' => Expr.refsLt_mono (e := a) h h'
  | .bin _ a b, _, _, h, h' => ⟨Expr.refsLt_mono (e := a) h h'.1, Expr.refsLt_mono (e := b) h h'.2⟩
  | .ifThen a b c, _, _, h, h' =>
    ⟨Expr.refsLt_mono (e := a) h h'.1, Expr.refsLt_mono (e := b) h h'.2.1,
      Expr.refsLt_mono (e := c) h h'.2.2⟩
  | .hof _ l b, _, _, h, h' =>
    ⟨Expr.refsLt_mono (e := l) h h'.1, Expr.refsLt_mono (e := b) (Nat.add_le_add_right h 1) h'.2⟩

omit [Boxes.Ambient] in
theorem Expr.conjuncts_refsLt {n : Nat} :
    ∀ {e : Expr}, e.refsLt n → ∀ c ∈ e.conjuncts, c.refsLt n
  | .bin f p q, h, c, hc => by
    simp only [Expr.conjuncts] at hc
    split at hc
    · rcases List.mem_append.mp hc with hc | hc
      · exact Expr.conjuncts_refsLt (e := p) h.1 c hc
      · exact Expr.conjuncts_refsLt (e := q) h.2 c hc
    · rw [List.mem_singleton.mp hc]; exact h
  | .lit _, h, c, hc | .field _, h, c, hc | .un _ _, h, c, hc | .ifThen _ _ _, h, c, hc
  | .hof _ _ _, h, c, hc => by
    simp only [Expr.conjuncts, List.mem_singleton] at hc
    rw [hc]; exact h

omit [Boxes.Ambient] in
theorem Expr.andList_refsLt {n : Nat} :
    ∀ {L : List Expr}, (∀ c ∈ L, c.refsLt n) → (Expr.andList L).refsLt n
  | [], _ => trivial
  | [e], h => h e List.mem_cons_self
  | e :: _ :: _, h =>
    ⟨h e List.mem_cons_self, Expr.andList_refsLt fun c hc => h c (List.mem_cons_of_mem _ hc)⟩

/-- A site's native form reads what the site reads: as wide, well-formed and
closed as the site. -/
theorem AsofSite.tolerated_wf {cat : Catalog} {tk : String → List Kind} {r : Rel} {s : AsofSite}
    (hs : r.asofSite cat = some s) (hwf : r.WF cat) (hcl : r.closedB = true) {e : Expr}
    (he : s.tolerance cat = some e) (hr : s.ranked cat = true)
    (hkd : s.toleranceKinded cat tk = true) :
    (s.tolerated cat e).WF cat ∧ (s.tolerated cat e).arity cat = r.arity cat ∧
      (s.tolerated cat e).closedB = true := by
  obtain ⟨c, k, ps, em, j, pre, kl, kr, nk, hC, -, -, hlay, htol⟩ :=
    AsofSite.ctx (tk := tk) hs hwf hcl he hr hkd
  have hrs := Rel.asofSite_sound hs
  subst hrs
  have hwf' : (AsofLayer.apply pre.reverse (AsofLayer.apply [.filter (.bin .eq (.field j)
      (.lit (.int 0))), .emit em, .project ps, .window [c] [k] [.rowNumber]]
      (.join s.numbered s.right s.type s.on))).WF cat := by
    rw [← AsofLayer.apply_append, ← hlay]; exact hwf
  have hcore := AsofLayer.apply_wf hwf'
  have hplain : s.plainOn.refsLt (s.numbered.arity cat + s.right.arity cat) := by
    obtain ⟨⟨⟨⟨hJ, -⟩, -⟩, -⟩, -⟩ := hcore
    exact Expr.andList_refsLt fun c hc =>
      Expr.conjuncts_refsLt hJ.2.2 c (List.mem_filter.mp hc).1
  have hb : (tolConj (s.numbered.arity cat) s.ron e).refsLt
      (s.numbered.arity cat + s.right.arity cat + 1) := by
    have := hC.ron_lt
    simp only [tolConj, Expr.refsLt]
    exact ⟨by omega, Expr.refsLt_mono (by omega) (Expr.refsLtB_iff.mp hC.erefs)⟩
  rw [htol]
  refine ⟨?_, ?_, ?_⟩
  · refine AsofLayer.apply_wf_congr ?_ ?_ pre.reverse hwf'
    · cases s.type <;> rfl
    · obtain ⟨⟨⟨⟨hJ, hpart, hsort, hfns⟩, hps⟩, hem'⟩, hF⟩ := hcore
      have hJ' : (Rel.join s.numbered s.right s.type s.plainOn).WF cat := ⟨hJ.1, hJ.2.1, hplain⟩
      cases hty : s.type
      · simp only [AsofSite.toleranceLayers, hty, AsofSite.boundConj, List.reverse_cons,
          List.reverse_nil, List.nil_append, List.cons_append, AsofLayer.apply]
        rw [hty] at hJ'
        exact ⟨⟨⟨⟨⟨hJ', hpart, hsort, hfns⟩, hb⟩, hps⟩, hem'⟩, hF⟩
      · simp only [AsofSite.toleranceLayers, hty, AsofSite.boundConj, List.reverse_cons,
          List.reverse_nil, List.nil_append, List.cons_append, AsofLayer.apply]
        rw [hty] at hJ'
        have hl : (List.range (s.numbered.arity cat) ++ (List.range (s.right.arity cat)).map
            (s.numbered.arity cat + s.right.arity cat + 1 + ·) ++
            [s.numbered.arity cat + s.right.arity cat]).length =
            s.numbered.arity cat + s.right.arity cat + 1 := by
          simp; omega
        refine ⟨⟨⟨⟨⟨⟨hJ', hpart, hsort, hfns⟩, ?_⟩, ?_⟩, ?_⟩, ?_⟩, hF⟩
        · intro x hx
          obtain ⟨i, hi, rfl⟩ := List.mem_map.mp hx
          have := List.mem_range.mp hi
          have := hC.ron_lt
          simp only [Expr.refsLt, Rel.arity, List.length_cons, List.length_nil]
          exact ⟨⟨by omega, hb, trivial⟩, by omega, trivial⟩
        · intro i hi
          simp only [Rel.arity, List.length_map, List.length_range, List.length_cons,
            List.length_nil]
          simp only [List.mem_append, List.mem_range, List.mem_map, List.mem_singleton] at hi
          omega
        · intro x hx
          rw [Rel.arity, hl]
          exact hps x hx
        · intro i hi
          rw [Rel.arity, Rel.arity, hl]
          exact hem' i hi
  · rw [AsofSite.toRel, hlay, AsofLayer.apply_append pre.reverse]
    exact AsofLayer.apply_arity_congr (by cases s.type <;> rfl) pre.reverse
  · rw [AsofLayer.apply_closedB_eq, AsofLayer.apply_closedB_eq]
    exact Bool.and_eq_true_iff.mpr ⟨hC.clN, hC.clR⟩

omit [Boxes.Ambient] in
/-- `r` with its node's site in its native form, where it has one: as wide,
well-formed and closed as `r`, and a refinement of it. -/
theorem Rel.tolerateAt_cases {cat : Catalog} {tk : String → List Kind} {r : Rel}
    {P : Rel → Prop} (h0 : P r)
    (h1 : ∀ s e, r.asofSite cat = some s → s.tolerance cat = some e → s.ranked cat = true →
      s.toleranceKinded cat tk = true → P (s.tolerated cat e)) :
    P (r.tolerateAt cat tk) := by
  unfold Rel.tolerateAt
  split
  · rename_i s hs
    split
    · rename_i e he
      split
      · rename_i h
        simp only [Bool.and_eq_true] at h
        exact h1 s e hs he h.1 h.2
      · exact h0
    · exact h0
  · exact h0

theorem Rel.tolerateAt_wf {cat : Catalog} {tk : String → List Kind} {r : Rel} (hwf : r.WF cat)
    (hcl : r.closedB = true) :
    (r.tolerateAt cat tk).WF cat ∧ (r.tolerateAt cat tk).arity cat = r.arity cat ∧
      (r.tolerateAt cat tk).closedB = true :=
  Rel.tolerateAt_cases (P := fun q => q.WF cat ∧ q.arity cat = r.arity cat ∧ q.closedB = true)
    ⟨hwf, rfl, hcl⟩ fun _ _ hs he hr hkd => AsofSite.tolerated_wf hs hwf hcl he hr hkd

theorem Rel.tolerateAt_refines {cat : Catalog} {tk : String → List Kind} (hcat : cat.WF)
    (hk : cat.HasKinds tk) {r : Rel} (hwf : r.WF cat) (hcl : r.closedB = true) :
    (r.tolerateAt cat tk).Refines cat r :=
  Rel.tolerateAt_cases (P := fun q => q.Refines cat r) (Rel.Refines.refl cat r)
    fun _ _ hs he hr hkd => AsofSite.tolerated_refines hcat hk hs hwf hcl he hr hkd

theorem Rel.tolerateSites_wf {cat : Catalog} {tk : String → List Kind} :
    ∀ {r : Rel}, r.WF cat → r.closedB = true →
      (r.tolerateSites cat tk).WF cat ∧ (r.tolerateSites cat tk).arity cat = r.arity cat ∧
        (r.tolerateSites cat tk).closedB = true
  | .read _, hw, hc | .values _ _, hw, hc => ⟨hw, rfl, hc⟩
  | .filter r c, hw, hc => by
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw.1 hc
    obtain ⟨g1, g2, g3⟩ := Rel.tolerateAt_wf (tk := tk) (r := .filter (r.tolerateSites cat tk) c)
      ⟨h1, by rw [h2]; exact hw.2⟩ h3
    exact ⟨g1, g2.trans h2, g3⟩
  | .project r es, hw, hc => by
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw.1 hc
    obtain ⟨g1, g2, g3⟩ := Rel.tolerateAt_wf (tk := tk) (r := .project (r.tolerateSites cat tk) es)
      ⟨h1, by rw [h2]; exact hw.2⟩ h3
    exact ⟨g1, g2.trans (by simp only [Rel.arity, h2]), g3⟩
  | .emit r m, hw, hc => by
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw.1 hc
    obtain ⟨g1, g2, g3⟩ := Rel.tolerateAt_wf (tk := tk) (r := .emit (r.tolerateSites cat tk) m)
      ⟨h1, by rw [h2]; exact hw.2⟩ h3
    exact ⟨g1, g2, g3⟩
  | .window r p s f, hw, hc => by
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw.1 hc
    obtain ⟨g1, g2, g3⟩ := Rel.tolerateAt_wf (tk := tk) (r := .window (r.tolerateSites cat tk) p s f)
      ⟨h1, by rw [h2]; exact hw.2.1, by rw [h2]; exact hw.2.2.1, by rw [h2]; exact hw.2.2.2⟩ h3
    exact ⟨g1, g2.trans (by simp only [Rel.arity, h2]), g3⟩
  | .fetch r _ _, hw, hc => by
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw hc
    exact ⟨h1, h2, h3⟩
  | .orderBy r _, hw, hc => by
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw.1 hc
    exact ⟨⟨h1, by rw [h2]; exact hw.2⟩, h2, h3⟩
  | .distinct r, hw, hc => by
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw hc
    exact ⟨h1, h2, h3⟩
  | .unnest r _, hw, hc => by
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw.1 hc
    exact ⟨⟨h1, by rw [h2]; exact hw.2⟩, h2, h3⟩
  | .aggregate r _ _, hw, hc => by
    simp only [Rel.closedB, Bool.and_eq_true] at hc
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw.1 hc.1
    refine ⟨⟨h1, ?_⟩, rfl, ?_⟩
    · rw [h2]; exact hw.2
    · simp only [Rel.tolerateSites, Rel.closedB, Bool.and_eq_true]; exact ⟨h3, hc.2⟩
  | .cross a b, hw, hc => by
    simp only [Rel.closedB, Bool.and_eq_true] at hc
    obtain ⟨a1, a2, a3⟩ := Rel.tolerateSites_wf (tk := tk) (r := a) hw.1 hc.1
    obtain ⟨b1, b2, b3⟩ := Rel.tolerateSites_wf (tk := tk) (r := b) hw.2 hc.2
    refine ⟨⟨a1, b1⟩, by simp only [Rel.tolerateSites, Rel.arity, a2, b2], ?_⟩
    simp only [Rel.tolerateSites, Rel.closedB, a3, b3, Bool.and_self]
  | .join a b _ _, hw, hc => by
    simp only [Rel.closedB, Bool.and_eq_true] at hc
    obtain ⟨a1, a2, a3⟩ := Rel.tolerateSites_wf (tk := tk) (r := a) hw.1 hc.1
    obtain ⟨b1, b2, b3⟩ := Rel.tolerateSites_wf (tk := tk) (r := b) hw.2.1 hc.2
    refine ⟨⟨a1, b1, by rw [a2, b2]; exact hw.2.2⟩, by simp only [Rel.tolerateSites, Rel.arity, a2, b2], ?_⟩
    simp only [Rel.tolerateSites, Rel.closedB, a3, b3, Bool.and_self]
  | .unionAll a b, hw, hc => by
    simp only [Rel.closedB, Bool.and_eq_true] at hc
    obtain ⟨a1, a2, a3⟩ := Rel.tolerateSites_wf (tk := tk) (r := a) hw.1 hc.1
    obtain ⟨b1, b2, b3⟩ := Rel.tolerateSites_wf (tk := tk) (r := b) hw.2.1 hc.2
    refine ⟨⟨a1, b1, by rw [a2, b2]; exact hw.2.2⟩, a2, ?_⟩
    simp only [Rel.tolerateSites, Rel.closedB, a3, b3, Bool.and_self]
  | .semi a b _ _, hw, hc => by
    simp only [Rel.closedB, Bool.and_eq_true] at hc
    obtain ⟨a1, a2, a3⟩ := Rel.tolerateSites_wf (tk := tk) (r := a) hw.1 hc.1
    obtain ⟨b1, b2, b3⟩ := Rel.tolerateSites_wf (tk := tk) (r := b) hw.2.1 hc.2
    refine ⟨⟨a1, b1, by rw [a2, b2]; exact hw.2.2⟩, a2, ?_⟩
    simp only [Rel.tolerateSites, Rel.closedB, a3, b3, Bool.and_self]

/-- **Every ranked, kinded tolerance site of a plan in its native form refines
the plan** (#3833): the writers emit `Rel.tolerateSites`, and every result the
reference allows for what they emit, it allows for the plan. -/
theorem Rel.tolerateSites_refines {cat : Catalog} {tk : String → List Kind} (hcat : cat.WF)
    (hk : cat.HasKinds tk) :
    ∀ {r : Rel}, r.WF cat → r.closedB = true → (r.tolerateSites cat tk).Refines cat r
  | .read _, _, _ | .values _ _, _, _ => Rel.Refines.refl _ _
  | .filter r c, hw, hc => by
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw.1 hc
    exact (Rel.tolerateAt_refines (tk := tk) (r := .filter (r.tolerateSites cat tk) c) hcat hk
      ⟨h1, by rw [h2]; exact hw.2⟩ h3).trans ((Rel.tolerateSites_refines hcat hk hw.1 hc).filter c)
  | .project r es, hw, hc => by
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw.1 hc
    exact (Rel.tolerateAt_refines (tk := tk) (r := .project (r.tolerateSites cat tk) es) hcat hk
      ⟨h1, by rw [h2]; exact hw.2⟩ h3).trans ((Rel.tolerateSites_refines hcat hk hw.1 hc).project es)
  | .emit r m, hw, hc => by
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw.1 hc
    exact (Rel.tolerateAt_refines (tk := tk) (r := .emit (r.tolerateSites cat tk) m) hcat hk
      ⟨h1, by rw [h2]; exact hw.2⟩ h3).trans ((Rel.tolerateSites_refines hcat hk hw.1 hc).emit m)
  | .window r p s f, hw, hc => by
    obtain ⟨h1, h2, h3⟩ := Rel.tolerateSites_wf (tk := tk) (r := r) hw.1 hc
    exact (Rel.tolerateAt_refines (tk := tk) (r := .window (r.tolerateSites cat tk) p s f) hcat hk
      ⟨h1, by rw [h2]; exact hw.2.1, by rw [h2]; exact hw.2.2.1, by rw [h2]; exact hw.2.2.2⟩ h3).trans
      ((Rel.tolerateSites_refines hcat hk hw.1 hc).bag.window p s f)
  | .fetch r o n, hw, hc => (Rel.tolerateSites_refines hcat hk (r := r) hw hc).fetch o n
  | .orderBy r keys, hw, hc => (Rel.tolerateSites_refines hcat hk (r := r) hw.1 hc).bag.orderBy keys
  | .distinct r, hw, hc => (Rel.tolerateSites_refines hcat hk (r := r) hw hc).bag.distinct
  | .unnest r c, hw, hc => (Rel.tolerateSites_refines hcat hk (r := r) hw.1 hc).bag.unnest c
  | .aggregate r gs ms, hw, hc => by
    simp only [Rel.closedB, Bool.and_eq_true] at hc
    exact (Rel.tolerateSites_refines hcat hk (r := r) hw.1 hc.1).bag.aggregate gs ms
  | .cross a b, hw, hc => by
    simp only [Rel.closedB, Bool.and_eq_true] at hc
    exact (Rel.tolerateSites_refines hcat hk hw.1 hc.1).bag.cross
      (Rel.tolerateSites_refines hcat hk hw.2 hc.2).bag
  | .join a b t on, hw, hc => by
    simp only [Rel.closedB, Bool.and_eq_true] at hc
    exact (Rel.tolerateSites_refines hcat hk hw.1 hc.1).bag.join
      (Rel.tolerateSites_refines hcat hk hw.2.1 hc.2).bag
      (fun _ => (Rel.tolerateSites_wf (tk := tk) hw.2.1 hc.2).2.1) on
  | .unionAll a b, hw, hc => by
    simp only [Rel.closedB, Bool.and_eq_true] at hc
    exact (Rel.tolerateSites_refines hcat hk hw.1 hc.1).bag.unionAll
      (Rel.tolerateSites_refines hcat hk hw.2.1 hc.2).bag
  | .semi a b x on, hw, hc => by
    simp only [Rel.closedB, Bool.and_eq_true] at hc
    exact (Rel.tolerateSites_refines hcat hk hw.1 hc.1).bag.semi
      (Rel.tolerateSites_refines hcat hk hw.2.1 hc.2).bag x on

end Substrait
