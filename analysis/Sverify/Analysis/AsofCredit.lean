import Sverify.Analysis.AsofExact
import Sverify.Analysis.KeysAllowed
import Sverify.Analysis.Partition

/-!
# An as-of join whose left rows collide (#4675, ruling 488)

`sv.asof_join` (`python/src/sverify/asof.py`) numbers the left rows with
`ROW_NUMBER() OVER (ORDER BY by, on)`, joins them with the right rows, ranks
each left row's matches with `ROW_NUMBER` partitioned by that number, keeps
the first and drops the number. Where two left rows agree on `by` and `on`,
the numbering's ties are open; `Rel.detPlan` refuses the plan there. The
number is a name only: no layer reads it but the ranking's partition, and the
output drops it. So every numbering gives the same rows.

`Rel.asofCredit` recognises that shape at the filter below the emit that drops
the number, and checks, each decidably:

* the number is the numbering's `ROW_NUMBER` from 0 in column `c`
  (`emitsRowNum0`), and every other column of the numbered rows reads none of
  it (`numFree`);
* the join's condition does not read column `c`, nor does the ranking's sort;
* a derived key of the join lies within the ranking's partition and sort, so
  the ranking has one result for every tie order (`window_tiebreak` over
  `Rel.keys_sound_allowed`, which holds on every allowed result, whatever the
  numbering);
* above the ranking, the column that holds the number reaches neither the
  filter's condition nor the output (`asofTaintEm`);
* an expression of the numbering's projection that reads the number reads
  nothing else, and one of the projection above the ranking that reads it is
  the bare column (ruling 488, amendment C). Then a call on an allowed row of
  an inner layer is a call on one of `Rel.eval`'s, whose numbers are the same
  values under every numbering: the assumed absorber's transfer.

`Rel.asofCredit_perm_eval`: given that every allowed result of the left rows
and of the right rows is `Rel.eval`'s up to order, so is every allowed result
of a credited site. The proof keeps the list-level core apart:

* `windowEval_flatMap`: a window partitioned by a key of the left rows splits
  the join into one window per left row;
* `numbered_set`, `asofJoinRow_set`, `windowEval_rowNumber_set`,
  `asofUpper_set`: changing a left row's number changes column `c` of its
  joined and ranked rows and nothing the output reads.
-/

namespace Substrait

variable [Boxes.Ambient]

/-! ## Lists -/

omit [Boxes.Ambient] in
theorem flatMap_congr_mem {α β : Type} {l : List α} {f g : α → List β}
    (h : ∀ a ∈ l, f a = g a) : l.flatMap f = l.flatMap g := by
  induction l with
  | nil => rfl
  | cons a l ih =>
    simp only [List.flatMap_cons, h a List.mem_cons_self,
      ih fun b hb => h b (List.mem_cons_of_mem _ hb)]

omit [Boxes.Ambient] in
theorem filterMap_congr_mem {α β : Type} {l : List α} {f g : α → Option β}
    (h : ∀ a ∈ l, f a = g a) : l.filterMap f = l.filterMap g := by
  induction l with
  | nil => rfl
  | cons a l ih =>
    simp only [List.filterMap_cons, h a List.mem_cons_self,
      ih fun b hb => h b (List.mem_cons_of_mem _ hb)]

omit [Boxes.Ambient] in
theorem sublist_flatMap_of_mem {α β : Type} {l : List α} {f : α → List β} {a : α} (ha : a ∈ l) :
    (f a).Sublist (l.flatMap f) := by
  obtain ⟨s, t, rfl⟩ := List.append_of_mem ha
  simp only [List.flatMap_append, List.flatMap_cons]
  exact (List.sublist_append_left _ _).trans (List.sublist_append_right _ _)

omit [Boxes.Ambient] in
theorem flatMap_ite_nil {α β : Type} (p : α → Bool) (f : α → List β) :
    ∀ l : List α, (l.flatMap fun a => if p a then f a else []) = (l.filter p).flatMap f
  | [] => rfl
  | a :: l => by
    by_cases hp : p a <;> simp [hp, flatMap_ite_nil p f l]

omit [Boxes.Ambient] in
/-- A list without duplicates whose members are all `a`, holding `a`, is `[a]`. -/
theorem eq_singleton_of_nodup {α : Type} {a : α} :
    ∀ {l : List α}, l.Nodup → (∀ b ∈ l, b = a) → a ∈ l → l = [a]
  | [], _, _, ha => absurd ha List.not_mem_nil
  | b :: l, hn, hall, _ => by
    obtain rfl := hall b List.mem_cons_self
    cases l with
    | nil => rfl
    | cons c l =>
      obtain rfl := hall c (by simp)
      exact absurd List.mem_cons_self (List.nodup_cons.mp hn).1

omit [Boxes.Ambient] in
theorem list_ext_getD {l l' : List Value} (hl : l.length = l'.length)
    (h : ∀ p < l.length, l.getD p .null = l'.getD p .null) : l = l' := by
  refine List.ext_getElem hl fun p h1 h2 => ?_
  have := h p h1
  simpa [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem h1,
    List.getElem?_eq_getElem h2] using this

omit [Boxes.Ambient] in
theorem getD_set_ne {r : Row} {c p : Nat} {v : Value} (h : p ≠ c) :
    (r.set c v).getD p .null = r.getD p .null := by
  simp [List.getD_eq_getElem?_getD, Ne.symm h]

omit [Boxes.Ambient] in
theorem getD_set_self {r : Row} {c : Nat} {v : Value} (h : c < r.length) :
    (r.set c v).getD c .null = v := by
  rw [List.getD_eq_getElem?_getD, List.getElem?_set_self h]; rfl

omit [Boxes.Ambient] in
theorem keyOf_set_self {r : Row} {c : Nat} {v : Value} (h : c < r.length) :
    keyOf [c] (r.set c v) = [v.canonV] := by
  simp only [keyOf, List.map_cons, List.map_nil]
  rw [getD_set_self h]

omit [Boxes.Ambient] in
/-- A row and one value after it agree at every column but the value's. -/
theorem getD_append_single_ne {b : Row} {t t' : Value} {i : Nat} (hi : i ≠ b.length) :
    (b ++ [t]).getD i .null = (b ++ [t']).getD i .null := by
  rcases Nat.lt_or_gt_of_ne hi with h | h
  · rw [getD_append_left' h, getD_append_left' h]
  · simp only [List.getD_eq_getElem?_getD]
    rw [List.getElem?_eq_none_iff.mpr (show (b ++ [t]).length ≤ i by simp; omega),
      List.getElem?_eq_none_iff.mpr (show (b ++ [t']).length ≤ i by simp; omega)]

omit [Boxes.Ambient] in
theorem keyOn_perm' {k : List Nat} {rows rows' : Relation} (h : KeyOn k rows)
    (hp : rows.Perm rows') : KeyOn k rows' :=
  List.Pairwise.perm h hp fun h => Ne.symm h

/-! ## `ROW_NUMBER` over one partition -/

/-- `ROW_NUMBER` over rows of one partition: each row and its number, from
`k + 1`. -/
def numberFrom : Nat → List Row → List Row
  | _, [] => []
  | k, x :: s => (x ++ [Value.int ((k + 1 : Nat) : Int)]) :: numberFrom (k + 1) s

/-- **`ROW_NUMBER` numbers the rows of one partition in order.** -/
theorem windowRows_rowNumber_one {part : List Nat} :
    ∀ {pre s : List Row}, (∀ x ∈ pre ++ s, ∀ y ∈ pre ++ s, samePart part x y = true) →
      windowRows part [.rowNumber] pre s = numberFrom pre.length s
  | _, [], _ => rfl
  | pre, x :: s, h => by
    have hf : pre.filter (samePart part x) = pre :=
      List.filter_eq_self.mpr fun y hy => h x (by simp) y (by simp [hy])
    have ih := windowRows_rowNumber_one (part := part) (pre := pre ++ [x]) (s := s)
      (fun a ha b hb => h a (by simpa using ha) b (by simpa using hb))
    simp only [windowRows, numberFrom, List.map_cons, List.map_nil, WinFn.value, WinFn.valueIn, hf,
      ih, List.length_append, List.length_singleton]
    simp

/-- The rows `ROW_NUMBER` gives over the whole input: each row and its number. -/
theorem windowRows_rowNumber_all (pre s : List Row) :
    windowRows [] [.rowNumber] pre s = numberFrom pre.length s :=
  windowRows_rowNumber_one fun _ _ _ _ => by simp [samePart]

omit [Boxes.Ambient] in
theorem mem_numberFrom : ∀ {k : Nat} {s : List Row} {r : Row}, r ∈ numberFrom k s →
    ∃ b ∈ s, ∃ t : Nat, k < t ∧ r = b ++ [.int t]
  | _, [], _, h => by simp [numberFrom] at h
  | k, x :: s, r, h => by
    simp only [numberFrom, List.mem_cons] at h
    rcases h with rfl | h
    · exact ⟨x, List.mem_cons_self, k + 1, by omega, rfl⟩
    · obtain ⟨b, hb, t, ht, rfl⟩ := mem_numberFrom h
      exact ⟨b, List.mem_cons_of_mem _ hb, t, by omega, rfl⟩

omit [Boxes.Ambient] in
theorem numberFrom_of_mem : ∀ {k : Nat} {s : List Row} {b : Row}, b ∈ s →
    ∃ t : Nat, b ++ [.int t] ∈ numberFrom k s
  | _, [], _, h => absurd h List.not_mem_nil
  | k, x :: s, b, h => by
    rcases List.mem_cons.mp h with rfl | h
    · exact ⟨k + 1, by simp [numberFrom]⟩
    · obtain ⟨t, ht⟩ := numberFrom_of_mem (k := k + 1) h
      exact ⟨t, List.mem_cons_of_mem _ ht⟩

omit [Boxes.Ambient] in
theorem numberFrom_map {c : Nat} {v : Value} :
    ∀ {k : Nat} {s : List Row}, (∀ r ∈ s, c < r.length) →
      numberFrom k (s.map (·.set c v)) = (numberFrom k s).map (·.set c v)
  | _, [], _ => rfl
  | k, x :: s, h => by
    simp only [List.map_cons, numberFrom, List.set_append_left _ _ (h x List.mem_cons_self),
      numberFrom_map (k := k + 1) fun r hr => h r (List.mem_cons_of_mem _ hr)]

omit [Boxes.Ambient] in
theorem numberFrom_flatMap {β : Type} {f : Row → List β} {g : Row → List β} :
    ∀ {k : Nat} {s : List Row}, (∀ b ∈ s, ∀ t : Nat, f (b ++ [.int t]) = g b) →
      (numberFrom k s).flatMap f = s.flatMap g
  | _, [], _ => rfl
  | k, x :: s, h => by
    simp only [numberFrom, List.flatMap_cons, h x List.mem_cons_self,
      numberFrom_flatMap (k := k + 1) fun b hb => h b (List.mem_cons_of_mem _ hb)]

omit [Boxes.Ambient] in
/-- Rows numbered in order have a key: their numbers, as a map `G` of them
gives each back. -/
theorem keyOn_numberFrom {k0 : List Nat} {G : Row → Row} :
    ∀ {s : List Row}, (∀ b ∈ s, ∀ t : Nat, keyOf k0 (G (b ++ [.int t])) = [.int ((t : Int) - 1)]) →
      ∀ {k : Nat}, KeyOn k0 ((numberFrom k s).map G)
  | [], _, _ => List.Pairwise.nil
  | x :: s, hG, k => by
    unfold KeyOn
    simp only [numberFrom, List.map_cons, List.pairwise_cons]
    refine ⟨fun r hr => ?_, keyOn_numberFrom (fun b hb => hG b (List.mem_cons_of_mem _ hb))⟩
    obtain ⟨r', hr', rfl⟩ := List.mem_map.mp hr
    obtain ⟨b, hb, t, ht, rfl⟩ := mem_numberFrom hr'
    rw [hG x List.mem_cons_self, hG b (List.mem_cons_of_mem _ hb)]
    simp only [ne_eq, List.cons.injEq, Value.int.injEq, and_true]
    omega

/-! ## A window partitioned by a key of the left rows -/

/-- **A window partitioned by a key of the left rows is one window per left
row**: over `X.flatMap M`, where each row of `M x` agrees with `x` on the
partition, and the partition and sort columns are a key of the whole. -/
theorem windowEval_flatMap {part : List Nat} {sort : List SortKey} {fns : List WinFn}
    {X : List Row} {M : Row → Relation} (hX : KeyOn part X)
    (hM : ∀ x ∈ X, ∀ r ∈ M x, keyOf part r = keyOf part x)
    (hk : KeyOn (part ++ sort.map (·.col)) (X.flatMap M)) :
    (windowEval part sort fns (X.flatMap M)).Perm
      (X.flatMap fun x => windowEval part sort fns (M x)) := by
  -- The rows of one partition, sorted, are one list: the partition and sort
  -- columns are a key.
  have huniq : ∀ {rows A B : List Row}, KeyOn (part ++ sort.map (·.col)) rows →
      A.Perm rows → B.Perm rows → A.Pairwise (sortLe sort · · = true) →
      B.Pairwise (sortLe sort · · = true) →
      (∀ y ∈ rows, ∀ z ∈ rows, keyOf part y = keyOf part z) → A = B := by
    intro rows A B hkr hA hB hsA hsB hpart
    refine eq_of_perm_of_pairwise (hA.trans hB.symm) hsA hsB fun y hy z hz hyz hzy => ?_
    have hy' := hA.mem_iff.mp hy
    have hz' := hA.mem_iff.mp hz
    refine KeyOn.eq_of_keyOf hkr hy' hz' ?_
    have hs := sortLe_antisymm hyz hzy
    have hp := hpart y hy' z hz'
    simp only [keyOf, List.map_append, List.map_map] at hp ⊢
    rw [hp]
    congr 1
  have hsorted : ∀ L : List Row, (L.mergeSort (sortLe sort)).Pairwise (sortLe sort · · = true) :=
    List.pairwise_mergeSort (sortLe_totalPre sort).trans (sortLe_totalPre sort).total
  have hS := List.mergeSort_perm (X.flatMap M) (sortLe sort)
  have hkS : KeyOn (part ++ sort.map (·.col)) ((X.flatMap M).mergeSort (sortLe sort)) :=
    keyOn_perm' hk hS.symm
  have hkM : ∀ x ∈ X, KeyOn (part ++ sort.map (·.col)) (M x) := fun x hx =>
    List.Pairwise.sublist (sublist_flatMap_of_mem hx) hk
  -- The rows of `X.flatMap M` in the partition of a row of `M x` are `M x`'s.
  have hfil : ∀ x ∈ X, ∀ r ∈ M x, (X.flatMap M).filter (samePart part r) = M x := by
    intro x hx r hr
    have hr' := hM x hx r hr
    rw [List.filter_flatMap]
    have hstep : ∀ x' ∈ X, (M x').filter (samePart part r) =
        if decide (keyOf part x' = keyOf part x) then M x' else [] := by
      intro x' hx'
      by_cases he : keyOf part x' = keyOf part x
      · simp only [he, decide_true, ↓reduceIte]
        exact List.filter_eq_self.mpr fun z hz => by
          rw [samePart_eq_keyOf, hr', hM x' hx' z hz, he]; simp
      · simp only [he, decide_false, Bool.false_eq_true, ↓reduceIte]
        exact List.filter_eq_nil_iff.mpr fun z hz => by
          rw [samePart_eq_keyOf, hr', hM x' hx' z hz]
          simp only [decide_eq_true_eq]
          exact fun h => he h.symm
    rw [flatMap_congr_mem hstep, flatMap_ite_nil]
    have hone : (X.filter fun x' => decide (keyOf part x' = keyOf part x)) = [x] :=
      eq_singleton_of_nodup (List.Pairwise.sublist (List.filter_sublist) (KeyOn.nodup hX))
        (fun b hb => by
          simp only [List.mem_filter, decide_eq_true_eq] at hb
          exact KeyOn.eq_of_keyOf hX hb.1 hx hb.2)
        (by simp [hx])
    rw [hone]
    simp
  unfold windowEval
  rw [windowRows_eq_map (KeyOn.nodup hkS) (List.nil_append _)]
  refine (hS.map _).trans ?_
  rw [List.map_flatMap]
  refine List.Perm.trans
    (l₂ := X.flatMap fun x => (M x).map (winRow part fns ((M x).mergeSort (sortLe sort))))
    (List.Perm.of_eq (flatMap_congr_mem fun x hx => List.map_congr_left fun r hr => ?_))
    (flatMap_perm_congr fun x hx => ?_)
  · -- `winRow` reads the row's partition, which is `M x`'s, sorted.
    have hsame : ∀ z ∈ M x, samePart part r z = true := fun z hz => by
      rw [samePart_eq_keyOf, hM x hx r hr, hM x hx z hz]; simp
    have hMs := List.mergeSort_perm (M x) (sortLe sort)
    have heq : ((X.flatMap M).mergeSort (sortLe sort)).filter (samePart part r) =
        ((M x).mergeSort (sortLe sort)).filter (samePart part r) :=
      huniq (hkM x hx) ((hS.filter _).trans (List.Perm.of_eq (hfil x hx r hr)))
        ((hMs.filter _).trans (List.Perm.of_eq (List.filter_eq_self.mpr hsame)))
        ((hsorted _).filter _) ((hsorted _).filter _)
        (fun y hy z hz => by rw [hM x hx y hy, hM x hx z hz])
    simp only [winRow, heq]
  · have hMs := List.mergeSort_perm (M x) (sortLe sort)
    rw [windowRows_eq_map (KeyOn.nodup (keyOn_perm' (hkM x hx) hMs.symm)) (List.nil_append _)]
    exact (hMs.map _).symm

/-! ## The numbered left rows -/

/-- The numbered left rows' emit over its projection, of a row `w` with its
number. -/
def asofGw (les : List Expr) (lm : List Nat) (w : Row) : Row :=
  lm.map ((w ++ les.map (·.eval w)).getD · .null)

/-- A column of the numbered rows' projection that reads none of the number,
in column `n`. -/
def numFree (n : Nat) (les : List Expr) (e : Nat) : Bool :=
  e != n && (decide (e < n) || (les[e - (n + 1)]?).all fun x => !x.cols.contains n)

theorem numFree_getD {n : Nat} {les : List Expr} {e : Nat} (hf : numFree n les e = true)
    {b : Row} (hb : b.length = n) (t t' : Value) :
    (b ++ [t] ++ les.map (·.eval (b ++ [t]))).getD e .null =
      (b ++ [t'] ++ les.map (·.eval (b ++ [t']))).getD e .null := by
  simp only [numFree, Bool.and_eq_true, bne_iff_ne, ne_eq, Bool.or_eq_true,
    decide_eq_true_eq] at hf
  obtain ⟨hen, hf⟩ := hf
  have hl : ∀ u : Value, (b ++ [u]).length = n + 1 := fun u => by simp [hb]
  by_cases hlt : e < n
  · rw [getD_append_left' (show e < (b ++ [t]).length by rw [hl]; omega),
      getD_append_left' (show e < (b ++ [t']).length by rw [hl]; omega)]
    exact getD_append_single_ne (by omega)
  · have hles := hf.resolve_left hlt
    simp only [List.getD_eq_getElem?_getD]
    rw [List.getElem?_append_right (show (b ++ [t]).length ≤ e by rw [hl]; omega),
      List.getElem?_append_right (show (b ++ [t']).length ≤ e by rw [hl]; omega), hl, hl,
      List.getElem?_map, List.getElem?_map]
    cases hx : les[e - (n + 1)]? with
    | none => rfl
    | some x =>
      have hn : n ∉ x.cols := by simpa [hx] using hles
      simp only [Option.map_some, Option.getD_some]
      exact Expr.eval_congr_cols x fun i hi => getD_append_single_ne (by
        rw [hb]; rintro rfl; exact hn hi)

/-- **A numbered row's number is in column `c` alone**: numbering it `t'`
instead of `t` sets column `c` and changes nothing else. -/
theorem numbered_set {n c : Nat} {les : List Expr} {lm : List Nat}
    (h0 : emitsRowNum0 n c lm les = true)
    (hfree : ∀ p < lm.length, p ≠ c → ∀ e, lm[p]? = some e → numFree n les e = true)
    {b : Row} (hb : b.length = n) (t t' : Nat) :
    asofGw les lm (b ++ [.int t']) = (asofGw les lm (b ++ [.int t])).set c (.int ((t' : Int) - 1)) := by
  have hc : c < lm.length := by
    unfold emitsRowNum0 at h0
    split at h0
    · rename_i e he; exact (List.getElem?_eq_some_iff.mp he).1
    · cases h0
  refine list_ext_getD (by simp [asofGw]) fun p hp => ?_
  simp only [asofGw, List.length_map] at hp
  by_cases hpc : p = c
  · rw [hpc, getD_set_self (show c < (asofGw les lm (b ++ [.int t])).length by
      simp [asofGw]; exact hc)]
    exact emitsRowNum0_spec h0 hb t'
  · rw [getD_set_ne hpc]
    obtain ⟨e, he⟩ : ∃ e, lm[p]? = some e := ⟨lm[p], List.getElem?_eq_getElem hp⟩
    simp only [asofGw, getD_map_getD he]
    exact numFree_getD (hfree p hp hpc e he) hb _ _

/-- The numbered rows' key: their numbers. -/
theorem keyOf_asofGw {n c : Nat} {les : List Expr} {lm : List Nat}
    (h0 : emitsRowNum0 n c lm les = true) {b : Row} (hb : b.length = n) (t : Nat) :
    keyOf [c] (asofGw les lm (b ++ [.int t])) = [.int ((t : Int) - 1)] := by
  show [((asofGw les lm (b ++ [.int t])).getD c .null).canonV] = _
  rw [show (asofGw les lm (b ++ [.int t])).getD c .null = .int ((t : Int) - 1) from
    emitsRowNum0_spec h0 hb t]
  simp only [Value.canonV]

/-! ## The join, one left row at a time -/

/-- The rows a join gives one left row `x`, inner or left. -/
def asofJoinRow (ty : JoinType) (on : Expr) (n : Nat) (ys : Relation) (x : Row) : Relation :=
  match ty with
  | .inner => (ys.map (x ++ ·)).filter fun row => (on.eval row).isTrue
  | .left => leftJoinRow on n ys x

theorem join_allowed {cat : Catalog} {a b : Rel} {ty : JoinType} {on : Expr} {out : Relation}
    (h : (Rel.join a b ty on).Allowed cat out) :
    ∃ x y, a.Allowed cat x ∧ b.Allowed cat y ∧
      out.Perm (x.flatMap (asofJoinRow ty on (b.arity cat) y)) := by
  cases ty with
  | inner =>
    obtain ⟨x, y, hx, hy, h⟩ := h
    have he : asofJoinRow .inner on (b.arity cat) y =
        fun a => (y.map (a ++ ·)).filter fun row => (on.eval row).isTrue := rfl
    refine ⟨x, y, hx, hy, ?_⟩
    rw [he]
    simpa [crossRows, List.filter_flatMap] using h
  | left =>
    obtain ⟨x, y, hx, hy, h⟩ := h
    exact ⟨x, y, hx, hy, h⟩

theorem asofJoinRow_mem {ty : JoinType} {on : Expr} {n : Nat} {ys : Relation} {x r : Row}
    (h : r ∈ asofJoinRow ty on n ys x) : ∃ y, r = x ++ y ∧ (y ∈ ys ∨ y = List.replicate n .null) := by
  cases ty with
  | inner =>
    obtain ⟨y, hy, rfl⟩ := List.mem_map.mp (List.mem_filter.mp h).1
    exact ⟨y, rfl, .inl hy⟩
  | left =>
    simp only [asofJoinRow, leftJoinRow] at h
    split at h
    · exact ⟨_, List.mem_singleton.mp h, .inr rfl⟩
    · obtain ⟨y, hy, rfl⟩ := List.mem_map.mp (List.mem_filter.mp h).1
      exact ⟨y, rfl, .inl hy⟩

theorem asofJoinRow_perm {ty : JoinType} {on : Expr} {n : Nat} {ys ys' : Relation}
    (h : ys.Perm ys') (x : Row) : (asofJoinRow ty on n ys x).Perm (asofJoinRow ty on n ys' x) := by
  cases ty with
  | inner => exact (h.map _).filter _
  | left => exact leftJoinRow_perm x h

/-- **Setting a column the condition does not read** sets it in every row the
join gives. -/
theorem asofJoinRow_set {ty : JoinType} {on : Expr} {n : Nat} {ys : Relation} {x : Row}
    {c : Nat} (hc : c < x.length) (hon : c ∉ on.cols) (v : Value) :
    asofJoinRow ty on n ys (x.set c v) = (asofJoinRow ty on n ys x).map (·.set c v) := by
  have hrow : ys.map ((x.set c v) ++ ·) = (ys.map (x ++ ·)).map (·.set c v) := by
    simp only [List.map_map]
    exact List.map_congr_left fun y _ => (List.set_append_left _ _ hc).symm
  have hon' : ∀ row : Row, (on.eval (row.set c v)).isTrue = (on.eval row).isTrue := fun row => by
    rw [Expr.eval_congr_cols on fun i hi => getD_set_ne (fun h => hon (by rw [← h]; exact hi))]
  have hms : (ys.map ((x.set c v) ++ ·)).filter (fun row => (on.eval row).isTrue) =
      ((ys.map (x ++ ·)).filter fun row => (on.eval row).isTrue).map (·.set c v) := by
    rw [hrow, List.filter_map]
    congr 1
    exact List.filter_congr fun row _ => by simp [hon' row]
  cases ty with
  | inner => exact hms
  | left =>
    simp only [asofJoinRow, leftJoinRow]
    rw [hms, List.isEmpty_map]
    by_cases he : ((ys.map (x ++ ·)).filter fun row => (on.eval row).isTrue).isEmpty = true
    · simp [he, List.set_append_left _ _ hc]
    · simp [he]

/-! ## The ranking -/

/-- **Setting the partition column of rows of one partition** sets it in the
ranked rows, when the sort does not read it. -/
theorem windowEval_rowNumber_set {c : Nat} {kk : SortKey} (hck : kk.col ≠ c) {L : Relation}
    (hlen : ∀ r ∈ L, c < r.length) (hshare : ∀ r ∈ L, ∀ r' ∈ L, keyOf [c] r = keyOf [c] r')
    (v : Value) :
    windowEval [c] [kk] [.rowNumber] (L.map (·.set c v)) =
      (windowEval [c] [kk] [.rowNumber] L).map (·.set c v) := by
  have hsort : ∀ a ∈ L, ∀ b ∈ L,
      sortLe [kk] a b = sortLe [kk] ((fun x : Row => x.set c v) a) ((fun x : Row => x.set c v) b) :=
    fun a _ b _ => (sortLe_congr (fun k hk => by rw [List.mem_singleton.mp hk]; exact getD_set_ne hck)
      (fun k hk => by rw [List.mem_singleton.mp hk]; exact getD_set_ne hck)).symm
  have hS := List.mergeSort_perm L (sortLe [kk])
  have h1 : ∀ x ∈ [] ++ L.mergeSort (sortLe [kk]), ∀ y ∈ [] ++ L.mergeSort (sortLe [kk]),
      samePart [c] x y = true := by
    intro a ha b hb
    simp only [List.nil_append] at ha hb
    rw [samePart_eq_keyOf, hshare a (hS.mem_iff.mp ha) b (hS.mem_iff.mp hb)]; simp
  have h2 : ∀ x ∈ [] ++ (L.mergeSort (sortLe [kk])).map (·.set c v),
      ∀ y ∈ [] ++ (L.mergeSort (sortLe [kk])).map (·.set c v), samePart [c] x y = true := by
    intro a ha b hb
    simp only [List.nil_append, List.mem_map] at ha hb
    obtain ⟨a', ha', rfl⟩ := ha
    obtain ⟨b', hb', rfl⟩ := hb
    rw [samePart_eq_keyOf, keyOf_set_self (hlen a' (hS.mem_iff.mp ha')),
      keyOf_set_self (hlen b' (hS.mem_iff.mp hb'))]; simp
  unfold windowEval
  rw [← List.map_mergeSort (f := fun x : Row => x.set c v) hsort, windowRows_rowNumber_one h2,
    windowRows_rowNumber_one h1]
  exact numberFrom_map fun r hr => hlen r (hS.mem_iff.mp hr)

/-! ## The layers above the ranking -/

/-- The layers above the ranking, of one ranked row `w`: the projection `ps`,
the emit `em`, the filter `cond` and the emit `m`. -/
def asofUpper (ps : List Expr) (em : List Nat) (cond : Expr) (m : List Nat) (w : Row) :
    Option Row :=
  if (cond.eval (em.map ((w ++ ps.map (·.eval w)).getD · .null))).isTrue then
    some (m.map ((em.map ((w ++ ps.map (·.eval w)).getD · .null)).getD · .null))
  else none

theorem upper_eq_filterMap (ps : List Expr) (em : List Nat) (cond : Expr) (m : List Nat) :
    ∀ w : Relation, ((((w.map fun row => row ++ ps.map (·.eval row)).map
      fun row => em.map (row.getD · .null)).filter fun row => (cond.eval row).isTrue).map
      fun row => m.map (row.getD · .null)) = w.filterMap (asofUpper ps em cond m)
  | [] => rfl
  | a :: w => by
    have ih := upper_eq_filterMap ps em cond m w
    by_cases hp : (cond.eval (em.map ((a ++ ps.map (·.eval a)).getD · .null))).isTrue = true
    · simp only [List.map_cons, List.filter_cons, hp, ite_true, List.filterMap_cons, asofUpper, ih]
    · simp only [List.map_cons, List.filter_cons, hp, Bool.false_eq_true, ite_false,
        List.filterMap_cons, asofUpper, ih]

/-- A column of the ranked rows, before the projection `ps`, that may hold the
number in column `c`: `c`, and a column of `ps` that reads it. `a` is the
joined rows' arity. -/
def asofTaint (a c : Nat) (ps : List Expr) (e : Nat) : Bool :=
  e == c || (decide (a + 1 ≤ e) && (ps[e - (a + 1)]?).any fun x => x.cols.contains c)

/-- A column of the emit `em` that may hold the number. -/
def asofTaintEm (a c : Nat) (ps : List Expr) (em : List Nat) (p : Nat) : Bool :=
  (em[p]?).any (asofTaint a c ps)

/-- The emit `em` over the projection `ps` of a ranked row, at a column the
number does not reach, is the same under any number. -/
theorem asofEm_set {a c : Nat} {ps : List Expr} {em : List Nat} {w : Row} (hw : w.length = a + 1)
    (v : Value) {p : Nat} (hp : asofTaintEm a c ps em p = false) :
    (em.map (((w.set c v) ++ ps.map (·.eval (w.set c v))).getD · .null)).getD p .null =
      (em.map ((w ++ ps.map (·.eval w)).getD · .null)).getD p .null := by
  have hP : ∀ e, asofTaint a c ps e = false →
      ((w.set c v) ++ ps.map (·.eval (w.set c v))).getD e .null =
        (w ++ ps.map (·.eval w)).getD e .null := by
    intro e he
    simp only [asofTaint, Bool.or_eq_false_iff, beq_eq_false_iff_ne, ne_eq] at he
    obtain ⟨hec, he⟩ := he
    by_cases hlt : e < a + 1
    · rw [getD_append_left' (show e < (w.set c v).length by simp only [List.length_set]; omega),
        getD_append_left' (show e < w.length by omega), getD_set_ne hec]
    · simp only [List.getD_eq_getElem?_getD]
      rw [List.getElem?_append_right
          (show (w.set c v).length ≤ e by simp only [List.length_set]; omega),
        List.getElem?_append_right (show w.length ≤ e by omega), List.length_set, hw,
        List.getElem?_map, List.getElem?_map]
      cases hx : ps[e - (a + 1)]? with
      | none => rfl
      | some x =>
        have hn : c ∉ x.cols := by simpa [hx, show a + 1 ≤ e by omega] using he
        simp only [Option.map_some, Option.getD_some]
        exact Expr.eval_congr_cols x fun i hi => getD_set_ne (fun h => hn (h ▸ hi))
  cases he : em[p]? with
  | none => simp [List.getD_eq_getElem?_getD, he]
  | some e =>
    rw [getD_map_getD he, getD_map_getD he]
    exact hP e (by simpa [asofTaintEm, he] using hp)

/-- **The layers above the ranking read no number** when it reaches neither
the condition nor the output. -/
theorem asofUpper_set {a c : Nat} {ps : List Expr} {em : List Nat} {cond : Expr} {m : List Nat}
    (hcond : ∀ p ∈ cond.cols, asofTaintEm a c ps em p = false)
    (hm : ∀ p ∈ m, asofTaintEm a c ps em p = false) {w : Row} (hw : w.length = a + 1)
    (v : Value) : asofUpper ps em cond m (w.set c v) = asofUpper ps em cond m w := by
  unfold asofUpper
  rw [Expr.eval_congr_cols cond fun i hi => asofEm_set hw v (hcond i hi),
    List.map_congr_left fun p hp => asofEm_set hw v (hm p hp)]

omit [Boxes.Ambient] in
/-- Setting a column of the partition key keeps a key of rows of one
partition. -/
theorem keyOn_map_set {c kcol : Nat} (hck : kcol ≠ c) {L : Relation}
    (hshare : ∀ r ∈ L, ∀ r' ∈ L, keyOf [c] r = keyOf [c] r') (h : KeyOn ([c] ++ [kcol]) L)
    (v : Value) : KeyOn ([c] ++ [kcol]) (L.map (·.set c v)) := by
  unfold KeyOn at h ⊢
  rw [List.pairwise_map]
  refine h.imp_of_mem fun {r r'} hr hr' hne he => hne ?_
  have hs := hshare r hr r' hr'
  simp only [keyOf, List.map_cons, List.map_nil, List.cons_append, List.nil_append,
    List.cons.injEq, and_true] at hs he ⊢
  rw [getD_set_ne hck, getD_set_ne hck] at he
  exact ⟨hs, he.2⟩

/-! ## The credited site -/

/-- The plan of an as-of site below the emit that drops the number: the left
rows `l` numbered by `ROW_NUMBER` (projection `les`, emit `lm`), joined with
`rt`, ranked by `ROW_NUMBER` partitioned by column `c` and sorted by `kk`,
the projection `ps`, the emit `em` and the filter `cond`. -/
abbrev Rel.asofChain (l : Rel) (lsort : List SortKey) (les : List Expr) (lm : List Nat) (rt : Rel)
    (ty : JoinType) (on : Expr) (c : Nat) (kk : SortKey) (ps : List Expr) (em : List Nat)
    (cond : Expr) : Rel :=
  .filter (.emit (.project (.window (.join (.emit (.project (.window l [] lsort [.rowNumber]) les) lm)
    rt ty on) [c] [kk] [.rowNumber]) ps) em) cond

/-- **Is the emit `m` over `r` an as-of join whose left numbering is a name
only** (#4675, ruling 488)? `r` is `Rel.asofChain`'s shape; the number is the
numbering's `ROW_NUMBER` from 0 in column `c` and no other column of the
numbered rows reads it; the join's condition and the ranking's sort do not
read it; a derived key of the join lies within the ranking's partition and
sort; above the ranking the number reaches neither the filter nor `m`; and an
expression that reads the number reads it alone, below the ranking, or is the
bare column above it. -/
def Rel.asofCredit (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) : Rel → List Nat → Bool
  | .filter (.emit (.project (.window (.join (.emit (.project (.window l [] lsort [.rowNumber]) les) lm)
      rt ty on) [c] [kk] [.rowNumber]) ps) em) cond, m =>
    emitsRowNum0 (l.arity cat) c lm les &&
      (List.range lm.length).all (fun p => p == c || (lm[p]?).all (numFree (l.arity cat) les)) &&
      !on.cols.contains c && kk.col != c &&
      ((Rel.join (.emit (.project (.window l [] lsort [.rowNumber]) les) lm) rt ty on).keys
        cat A F K).any (fun k => k.all (· ∈ [c] ++ [kk].map (·.col))) &&
      cond.cols.all (fun p => !asofTaintEm (lm.length + rt.arity cat) c ps em p) &&
      m.all (fun p => !asofTaintEm (lm.length + rt.arity cat) c ps em p) &&
      les.all (fun e => !e.cols.contains (l.arity cat) || e.cols.all (· == l.arity cat)) &&
      ps.all (fun e => !e.cols.contains c || e == .field c)
  | _, _ => false

/-- A credited emit's input has `Rel.asofChain`'s shape. -/
theorem Rel.asofCredit_shape {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
    {K : TableCond} {r : Rel} {m : List Nat} (h : Rel.asofCredit cat A F K r m = true) :
    ∃ l lsort les lm rt ty on c kk ps em cond,
      r = Rel.asofChain l lsort les lm rt ty on c kk ps em cond := by
  unfold Rel.asofCredit at h
  split at h
  · exact ⟨_, _, _, _, _, _, _, _, _, _, _, _, rfl⟩
  · cases h

/-- **The credited disjunct** at an emit `m` over `r`: `r` is a credited
as-of site whose left and right inputs pass `d` (`Rel.detPlan`'s, #4675). -/
def Rel.asofDet (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (d : Rel → Bool) (r : Rel) (m : List Nat) : Bool :=
  match r with
  | .filter (.emit (.project (.window (.join (.emit (.project (.window l [] _ [.rowNumber]) _) _)
      rt _ _) [_] [_] [.rowNumber]) _) _) _ => Rel.asofCredit cat A F K r m && d l && d rt
  | _ => false

theorem Rel.asofDet_chain {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
    {K : TableCond} {d : Rel → Bool} {l : Rel} {lsort : List SortKey} {les : List Expr}
    {lm : List Nat} {rt : Rel} {ty : JoinType} {on : Expr} {c : Nat} {kk : SortKey}
    {ps : List Expr} {em : List Nat} {cond : Expr} {m : List Nat} :
    Rel.asofDet cat A F K d (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m =
      (Rel.asofCredit cat A F K (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m &&
        d l && d rt) := rfl

theorem Rel.asofDet_spec {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
    {K : TableCond} {d : Rel → Bool} {r : Rel} {m : List Nat}
    (h : Rel.asofDet cat A F K d r m = true) :
    ∃ l lsort les lm rt ty on c kk ps em cond,
      r = Rel.asofChain l lsort les lm rt ty on c kk ps em cond ∧
        Rel.asofCredit cat A F K r m = true ∧ d l = true ∧ d rt = true := by
  unfold Rel.asofDet at h
  split at h
  · simp only [Bool.and_eq_true] at h
    exact ⟨_, _, _, _, _, _, _, _, _, _, _, _, rfl, h.1.1, h.1.2, h.2⟩
  · cases h

theorem Rel.asofDet_of_not {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
    {K : TableCond} {d : Rel → Bool} {r : Rel} {m : List Nat}
    (hc : Rel.asofCredit cat A F K r m = false) : Rel.asofDet cat A F K d r m = false := by
  cases h : Rel.asofDet cat A F K d r m
  · rfl
  · obtain ⟨_, _, _, _, _, _, _, _, _, _, _, _, -, hcr, -⟩ := Rel.asofDet_spec h
    rw [hc] at hcr; cases hcr

@[simp] theorem Rel.asofDet_project {cat : Catalog} {A : String → List AVal}
    {F : String → List Fact} {K : TableCond} {d : Rel → Bool} {x : Rel} {es : List Expr}
    {m : List Nat} : Rel.asofDet cat A F K d (.project x es) m = false := rfl

omit [Boxes.Ambient] in
/-- The site's left and right inputs are smaller than an emit over it: the
measure of the proofs that recurse into them (ruling 488, amendment D). -/
theorem Rel.sizeOf_lt_asofChain (l : Rel) (lsort : List SortKey) (les : List Expr)
    (lm : List Nat) (rt : Rel) (ty : JoinType) (on : Expr) (c : Nat) (kk : SortKey)
    (ps : List Expr) (em : List Nat) (cond : Expr) (m : List Nat) :
    sizeOf l < sizeOf (Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m) ∧
      sizeOf rt < sizeOf (Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m) := by
  constructor <;> simp only [Rel.asofChain, Rel.emit.sizeOf_spec, Rel.filter.sizeOf_spec,
    Rel.project.sizeOf_spec, Rel.window.sizeOf_spec, Rel.join.sizeOf_spec] <;> omega

/-- `Rel.asofDet` reads `d` only on the site's inputs, and the catalogue only
through the credit. -/
theorem Rel.asofDet_congr {cat cat' : Catalog} {A : String → List AVal} {F : String → List Fact}
    {K : TableCond} {d d' : Rel → Bool} {r : Rel} {m : List Nat}
    (hc : Rel.asofCredit cat A F K r m = Rel.asofCredit cat' A F K r m)
    (hd : ∀ x, sizeOf x < sizeOf (Rel.emit r m) → d x = d' x) :
    Rel.asofDet cat A F K d r m = Rel.asofDet cat' A F K d' r m := by
  rw [Bool.eq_iff_iff]
  constructor
  · intro h
    obtain ⟨l, lsort, les, lm, rt, ty, on, c', kk, ps, em, cond, rfl, hcr, hl, hr⟩ := Rel.asofDet_spec h
    have hs := Rel.sizeOf_lt_asofChain l lsort les lm rt ty on c' kk ps em cond m
    rw [Rel.asofDet_chain, ← hc, hcr, ← hd l hs.1, ← hd rt hs.2, hl, hr]; rfl
  · intro h
    obtain ⟨l, lsort, les, lm, rt, ty, on, c', kk, ps, em, cond, rfl, hcr, hl, hr⟩ := Rel.asofDet_spec h
    have hs := Rel.sizeOf_lt_asofChain l lsort les lm rt ty on c' kk ps em cond m
    rw [Rel.asofDet_chain, hc, hcr, hd l hs.1, hd rt hs.2, hl, hr]; rfl

omit [Boxes.Ambient] in
/-- The site's left and right inputs are well formed where it is. -/
theorem Rel.asofChain_wf {cat : Catalog} {l : Rel} {lsort : List SortKey} {les : List Expr}
    {lm : List Nat} {rt : Rel} {ty : JoinType} {on : Expr} {c : Nat} {kk : SortKey}
    {ps : List Expr} {em : List Nat} {cond : Expr}
    (h : (Rel.asofChain l lsort les lm rt ty on c kk ps em cond).WF cat) :
    l.WF cat ∧ rt.WF cat :=
  ⟨h.1.1.1.1.1.1.1.1, h.1.1.1.1.2.1⟩

/-! ## The layers of a credited site -/

omit [Boxes.Ambient] in
/-- Lists of one length are numbered with the same numbers. -/
theorem numberFrom_num : ∀ {k : Nat} {s s' : List Row}, s.length = s'.length →
    ∀ {b : Row} {t : Nat}, b ++ [Value.int (t : Int)] ∈ numberFrom k s →
      ∃ b' ∈ s', b' ++ [Value.int (t : Int)] ∈ numberFrom k s'
  | _, [], _, _, _, _, h => by simp [numberFrom] at h
  | _, _ :: _, [], hl, _, _, _ => by simp at hl
  | k, x :: s, x' :: s', hl, b, t, h => by
    simp only [numberFrom, List.mem_cons] at h
    rcases h with h | h
    · have ht := (List.append_inj' h rfl).2
      exact ⟨x', List.mem_cons_self, by rw [ht]; exact List.mem_cons_self⟩
    · obtain ⟨b', hb', ht⟩ := numberFrom_num (k := k + 1) (s := s) (s' := s') (by simpa using hl) h
      exact ⟨b', List.mem_cons_of_mem _ hb', List.mem_cons_of_mem _ ht⟩

/-- A left row's joined rows: the row, then a right row or its padding, so the
left row's key. -/
theorem asofJoinRow_rows {ty : JoinType} {on : Expr} {na c : Nat} {y : Relation}
    (hy : ∀ yr ∈ y, yr.length = na) {x : Row} (hcx : c < x.length) :
    ∀ r ∈ asofJoinRow ty on na y x, r.length = x.length + na ∧ keyOf [c] r = keyOf [c] x := by
  intro r hr
  obtain ⟨yr, rfl, hyr⟩ := asofJoinRow_mem hr
  refine ⟨?_, keyOf_append_left fun i hi => by rw [List.mem_singleton.mp hi]; exact hcx⟩
  rcases hyr with hyr | rfl
  · simp [hy yr hyr]
  · simp

/-- A left row's ranked rows: a joined row and its rank. -/
theorem asofWin_length {c na : Nat} {kk : SortKey} {ty : JoinType} {on : Expr} {y : Relation}
    (hy : ∀ yr ∈ y, yr.length = na) {x : Row} (hcx : c < x.length) :
    ∀ w ∈ windowEval [c] [kk] [.rowNumber] (asofJoinRow ty on na y x),
      w.length = x.length + na + 1 := by
  intro w hw
  have hrows := asofJoinRow_rows (ty := ty) (on := on) hy hcx
  have hp := List.mergeSort_perm (asofJoinRow ty on na y x) (sortLe [kk])
  have hshare : ∀ a ∈ [] ++ (asofJoinRow ty on na y x).mergeSort (sortLe [kk]),
      ∀ z ∈ [] ++ (asofJoinRow ty on na y x).mergeSort (sortLe [kk]), samePart [c] a z = true := by
    intro a ha z hz
    simp only [List.nil_append] at ha hz
    rw [samePart_eq_keyOf, (hrows a (hp.mem_iff.mp ha)).2, (hrows z (hp.mem_iff.mp hz)).2]; simp
  unfold windowEval at hw
  rw [windowRows_rowNumber_one hshare] at hw
  obtain ⟨r, hr, t', -, rfl⟩ := mem_numberFrom hw
  simp [(hrows r (hp.mem_iff.mp hr)).1]

/-- **A left row's ranked rows under another number** are its ranked rows under
the first, the number set. -/
theorem asofWin_set {n c : Nat} {les : List Expr} {lm : List Nat} {ty : JoinType} {on : Expr}
    {kk : SortKey} {na : Nat} {y : Relation}
    (h0 : emitsRowNum0 n c lm les = true)
    (hfree : ∀ p < lm.length, p ≠ c → ∀ e, lm[p]? = some e → numFree n les e = true)
    (hon : c ∉ on.cols) (hck : kk.col ≠ c) (hy : ∀ yr ∈ y, yr.length = na)
    {b : Row} (hb : b.length = n) (t t' : Nat) :
    windowEval [c] [kk] [.rowNumber] (asofJoinRow ty on na y (asofGw les lm (b ++ [.int t']))) =
      (windowEval [c] [kk] [.rowNumber]
        (asofJoinRow ty on na y (asofGw les lm (b ++ [.int t])))).map
        (·.set c (.int ((t' : Int) - 1))) := by
  have hcl : c < (asofGw les lm (b ++ [.int t])).length := by
    simp only [asofGw, List.length_map]
    unfold emitsRowNum0 at h0
    split at h0
    · rename_i e he; exact (List.getElem?_eq_some_iff.mp he).1
    · cases h0
  have hrows := asofJoinRow_rows (ty := ty) (on := on) hy hcl
  rw [numbered_set h0 hfree hb t t', asofJoinRow_set hcl hon,
    windowEval_rowNumber_set hck (fun r hr => by rw [(hrows r hr).1]; omega)
      (fun r hr r' hr' => by rw [(hrows r hr).2, (hrows r' hr').2])]

/-- What a credit checks, as facts. -/
theorem Rel.asofCredit_facts {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
    {K : TableCond} {l : Rel} {lsort : List SortKey} {les : List Expr} {lm : List Nat} {rt : Rel}
    {ty : JoinType} {on : Expr} {c : Nat} {kk : SortKey} {ps : List Expr} {em : List Nat}
    {cond : Expr} {m : List Nat}
    (hc : Rel.asofCredit cat A F K (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m = true) :
    emitsRowNum0 (l.arity cat) c lm les = true ∧
      (∀ p < lm.length, p ≠ c → ∀ e, lm[p]? = some e → numFree (l.arity cat) les e = true) ∧
      c < lm.length ∧ c ∉ on.cols ∧ kk.col ≠ c ∧
      (∀ p ∈ cond.cols, asofTaintEm (lm.length + rt.arity cat) c ps em p = false) ∧
      (∀ p ∈ m, asofTaintEm (lm.length + rt.arity cat) c ps em p = false) ∧
      (∀ e ∈ les, l.arity cat ∈ e.cols → ∀ i ∈ e.cols, i = l.arity cat) ∧
      ∀ e ∈ ps, c ∈ e.cols → e = .field c := by
  simp only [Rel.asofCredit, Bool.and_eq_true] at hc
  obtain ⟨⟨⟨⟨⟨⟨⟨⟨h0, hfree⟩, hon⟩, hck⟩, -⟩, hcond⟩, hm⟩, hles⟩, hps⟩ := hc
  refine ⟨h0, ?_, ?_, by simpa using hon, by simpa using hck,
    fun p hp => by simpa using List.all_eq_true.mp hcond p hp,
    fun p hp => by simpa using List.all_eq_true.mp hm p hp, ?_, ?_⟩
  · intro p hp hpc e he
    have := List.all_eq_true.mp hfree p (List.mem_range.mpr hp)
    simpa [hpc, he] using this
  · unfold emitsRowNum0 at h0
    split at h0
    · rename_i e he; exact (List.getElem?_eq_some_iff.mp he).1
    · cases h0
  · intro e he hn i hi
    have := List.all_eq_true.mp hles e he
    simp only [List.contains_iff_mem.mpr hn, Bool.not_true, Bool.false_or, List.all_eq_true,
      beq_iff_eq] at this
    exact this i hi
  · intro e he hn
    have := List.all_eq_true.mp hps e he
    simp only [List.contains_iff_mem.mpr hn, Bool.not_true, Bool.false_or, beq_iff_eq] at this
    exact this

/-- **The numbered left rows the reference allows**: the left rows in an order
it allows, numbered in it. -/
theorem Rel.asofW1_allowed {cat : Catalog} {l : Rel} {lsort : List SortKey}
    (hl : ∀ {x}, l.Allowed cat x → x.Perm (l.eval cat)) {xw : Relation}
    (h : (Rel.window l [] lsort [.rowNumber]).Allowed cat xw) :
    ∃ sl : List Row, sl.Perm (l.eval cat) ∧ xw.Perm (numberFrom 0 sl) := by
  obtain ⟨li, hli, sl, hsl, -, o2, hpo2, ho2⟩ := h
  rw [windowRowsA_rowNumber ho2, windowRows_rowNumber_all] at hpo2
  exact ⟨sl, hsl.trans (hl hli), hpo2⟩

/-- **The ranked rows the reference allows** at a credited site: the left rows
in an order it allows, numbered in it, each with its ranked joined rows. -/
theorem Rel.asofW_allowed {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {l : Rel} {lsort : List SortKey} {les : List Expr} {lm : List Nat} {rt : Rel} {ty : JoinType}
    {on : Expr} {c : Nat} {kk : SortKey} {ps : List Expr} {em : List Nat} {cond : Expr}
    {m : List Nat}
    (hwf : (Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m).WF cat)
    (hc : Rel.asofCredit cat A F K (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m = true)
    (hl : ∀ {x}, l.Allowed cat x → x.Perm (l.eval cat))
    (hr : ∀ {y}, rt.Allowed cat y → y.Perm (rt.eval cat)) {w : Relation}
    (h : (Rel.window (.join (.emit (.project (.window l [] lsort [.rowNumber]) les) lm) rt ty on)
      [c] [kk] [.rowNumber]).Allowed cat w) :
    ∃ sl : List Row, sl.Perm (l.eval cat) ∧ w.Perm (((numberFrom 0 sl).map (asofGw les lm)).flatMap
      fun x => windowEval [c] [kk] [.rowNumber] (asofJoinRow ty on (rt.arity cat) (rt.eval cat) x)) := by
  obtain ⟨h0, -, hcl, -⟩ := Rel.asofCredit_facts hc
  have hc' := hc
  simp only [Rel.asofCredit, Bool.and_eq_true] at hc'
  obtain ⟨⟨⟨⟨⟨-, hkey⟩, -⟩, -⟩, -⟩, -⟩ := hc'
  obtain ⟨k, hk, hsub⟩ := List.any_eq_true.mp hkey
  have hwfJ := hwf.1.1.1.1.1
  obtain ⟨hwfl, hwfr⟩ := Rel.asofChain_wf hwf.1
  have hkJ : ∀ {s}, (Rel.join (.emit (.project (.window l [] lsort [.rowNumber]) les) lm)
      rt ty on).Allowed cat s → KeyOn ([c] ++ [kk].map (·.col)) s := fun hs =>
    (Rel.keys_sound_allowed hcat hA hF hK hwfJ k hk hs).superset fun i hi => by
      simpa using List.all_eq_true.mp hsub i hi
  have hbl : ∀ b ∈ l.eval cat, b.length = l.arity cat := fun b hb => Rel.eval_arity hcat hwfl b hb
  have hGl : ∀ w, (asofGw les lm w).length = lm.length := fun w => by simp [asofGw]
  -- The window over rows that are permutations of one another, keyed.
  have hperm_win : ∀ {L L' : Relation}, KeyOn ([c] ++ [kk].map (·.col)) L' → L.Perm L' →
      (windowEval [c] [kk] [.rowNumber] L).Perm (windowEval [c] [kk] [.rowNumber] L') :=
    fun hk' hp => window_tiebreak hk' ((List.mergeSort_perm _ _).trans hp)
      (List.pairwise_mergeSort (sortLe_totalPre _).trans (sortLe_totalPre _).total _)
  obtain ⟨s0, hs0, s', hs', hsort, o', hwo, ho'⟩ := h
  rw [windowRowsA_rowNumber ho'] at hwo
  obtain ⟨x, y, hx, hy, hs0j⟩ := join_allowed hs0
  obtain ⟨xi, ⟨xw, hxw, rfl⟩, rfl⟩ := hx
  obtain ⟨sl, hsE, hpo2⟩ := Rel.asofW1_allowed hl hxw
  refine ⟨sl, hsE, ?_⟩
  have hyE : y.Perm (rt.eval cat) := hr hy
  have hyl : ∀ yr ∈ y, yr.length = rt.arity cat := fun yr h =>
    Rel.eval_arity hcat hwfr yr (hyE.mem_iff.mp h)
  have hsl' : ∀ b ∈ sl, b.length = l.arity cat := fun b hb => hbl b (hsE.mem_iff.mp hb)
  -- The numbered rows.
  have hX : ((xw.map fun row => row ++ les.map (·.eval row)).map
      fun row => lm.map (row.getD · .null)).Perm ((numberFrom 0 sl).map (asofGw les lm)) := by
    rw [List.map_map]
    exact hpo2.map (asofGw les lm)
  generalize hXdef : ((xw.map fun row => row ++ les.map (·.eval row)).map
      fun row => lm.map (row.getD · .null)) = X at hX hs0j
  have hXl : ∀ x' ∈ X, x'.length = lm.length := fun x' hx' => by
    obtain ⟨w', -, rfl⟩ := List.mem_map.mp (hX.mem_iff.mp hx')
    exact hGl w'
  have hXk : KeyOn [c] X :=
    keyOn_perm' (keyOn_numberFrom fun b hb t => keyOf_asofGw h0 (hsl' b hb) t) hX.symm
  have hk0 := hkJ hs0
  have hk1 : KeyOn ([c] ++ [kk].map (·.col)) (X.flatMap (asofJoinRow ty on (rt.arity cat) y)) :=
    keyOn_perm' hk0 hs0j
  -- The ranking, one left row at a time, over the right rows `Rel.eval` gives.
  refine (hwo.trans (window_tiebreak hk0 hs' hsort)).trans ?_
  refine (hperm_win hk1 hs0j).trans ?_
  refine (windowEval_flatMap (part := [c]) (sort := [kk]) (fns := [.rowNumber])
    (M := asofJoinRow ty on (rt.arity cat) y) hXk
    (fun x' hx' r hr => (asofJoinRow_rows hyl
      (show c < x'.length by rw [hXl x' hx']; exact hcl) r hr).2) hk1).trans ?_
  refine (hX.flatMap_right _).trans (flatMap_perm_congr fun x hx => ?_)
  have hkx : KeyOn ([c] ++ [kk].map (·.col)) (asofJoinRow ty on (rt.arity cat) y x) :=
    List.Pairwise.sublist (sublist_flatMap_of_mem (hX.mem_iff.mpr hx)) hk1
  exact hperm_win (keyOn_perm' hkx (asofJoinRow_perm hyE _)) (asofJoinRow_perm hyE _)

/-- **A credited as-of site allows only `Rel.eval`'s rows**, in any order,
when its left and right rows do (#4675, ruling 488). -/
theorem Rel.asofCredit_perm_eval {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {l : Rel} {lsort : List SortKey} {les : List Expr} {lm : List Nat} {rt : Rel} {ty : JoinType}
    {on : Expr} {c : Nat} {kk : SortKey} {ps : List Expr} {em : List Nat} {cond : Expr}
    {m : List Nat}
    (hwf : (Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m).WF cat)
    (hc : Rel.asofCredit cat A F K (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m = true)
    (hl : ∀ {x}, l.Allowed cat x → x.Perm (l.eval cat))
    (hr : ∀ {y}, rt.Allowed cat y → y.Perm (rt.eval cat)) {out : Relation}
    (h : (Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m).Allowed cat out) :
    out.Perm ((Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m).eval cat) := by
  obtain ⟨h0, hfree, hcl, hon, hck, hcond, hm, -⟩ := Rel.asofCredit_facts hc
  obtain ⟨hwfl, hwfr⟩ := Rel.asofChain_wf hwf.1
  have hbl : ∀ b ∈ l.eval cat, b.length = l.arity cat := fun b hb => Rel.eval_arity hcat hwfl b hb
  have hyEl : ∀ yr ∈ rt.eval cat, yr.length = rt.arity cat := fun yr h =>
    Rel.eval_arity hcat hwfr yr h
  have hGl : ∀ w, (asofGw les lm w).length = lm.length := fun w => by simp [asofGw]
  -- Each left row's result.
  obtain ⟨Ψ, hΨdef⟩ : ∃ Ψ : Row → Relation, ∀ x, Ψ x =
      (windowEval [c] [kk] [.rowNumber] (asofJoinRow ty on (rt.arity cat) (rt.eval cat) x)).filterMap
        (asofUpper ps em cond m) := ⟨_, fun _ => rfl⟩
  -- Its number is a name only.
  have hΨ : ∀ b : Row, b.length = l.arity cat → ∀ t : Nat,
      Ψ (asofGw les lm (b ++ [.int t])) = Ψ (asofGw les lm (b ++ [.int (1 : Nat)])) := by
    intro b hb t
    have hx1 : c < (asofGw les lm (b ++ [.int (1 : Nat)])).length := by rw [hGl]; exact hcl
    rw [hΨdef, hΨdef, asofWin_set h0 hfree hon hck hyEl hb 1 t, List.filterMap_map]
    refine filterMap_congr_mem fun w hw => asofUpper_set hcond hm ?_ _
    rw [asofWin_length hyEl hx1 w hw, hGl]
  -- Every allowed result is one list of rows.
  suffices hQ : ∀ {o : Relation},
      (Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m).Allowed cat o →
        o.Perm ((l.eval cat).flatMap fun b => Ψ (asofGw les lm (b ++ [.int (1 : Nat)])))
    from (hQ h).trans (hQ (Rel.eval_allowed cat _)).symm
  intro o ho
  obtain ⟨i1, ⟨i2, ⟨i3, ⟨w, hw, rfl⟩, rfl⟩, rfl⟩, rfl⟩ := ho
  rw [upper_eq_filterMap ps em cond m w]
  obtain ⟨sl, hsE, hwP⟩ := Rel.asofW_allowed hcat hA hF hK hwf hc hl hr hw
  have hsl' : ∀ b ∈ sl, b.length = l.arity cat := fun b hb => hbl b (hsE.mem_iff.mp hb)
  have hfold : (((numberFrom 0 sl).map (asofGw les lm)).flatMap fun x =>
      windowEval [c] [kk] [.rowNumber] (asofJoinRow ty on (rt.arity cat) (rt.eval cat) x)).filterMap
        (asofUpper ps em cond m) = ((numberFrom 0 sl).map (asofGw les lm)).flatMap Ψ := by
    rw [List.filterMap_flatMap]
    exact flatMap_congr_mem fun x _ => (hΨdef x).symm
  have hnum : ((numberFrom 0 sl).map (asofGw les lm)).flatMap Ψ =
      sl.flatMap fun b => Ψ (asofGw les lm (b ++ [.int (1 : Nat)])) := by
    rw [List.flatMap_map]
    exact numberFrom_flatMap (f := fun a => Ψ (asofGw les lm a))
      (g := fun b => Ψ (asofGw les lm (b ++ [.int (1 : Nat)]))) fun b hb t => hΨ b (hsl' b hb) t
  refine (hwP.filterMap _).trans ?_
  rw [hfold, hnum]
  exact hsE.flatMap_right _

/-! ## Each layer's rows against `Rel.eval`'s

The transfer of ruling 488, amendment C: a row the reference allows at a layer
of a credited site agrees with a row `Rel.eval` gives there on every column the
layer's expressions read. -/

/-- **A numbered left row the reference allows** agrees with one `Rel.eval`
gives off the number, and with another on it. -/
theorem Rel.asofW1_agree {cat : Catalog} (hcat : cat.WF) {l : Rel} {lsort : List SortKey}
    (hwfl : l.WF cat) (hl : ∀ {x}, l.Allowed cat x → x.Perm (l.eval cat)) {xw : Relation}
    (h : (Rel.window l [] lsort [.rowNumber]).Allowed cat xw) {row : Row} (hrow : row ∈ xw) :
    (∃ row' ∈ (Rel.window l [] lsort [.rowNumber]).eval cat,
      ∀ i, i ≠ l.arity cat → row.getD i .null = row'.getD i .null) ∧
    ∃ row' ∈ (Rel.window l [] lsort [.rowNumber]).eval cat,
      row.getD (l.arity cat) .null = row'.getD (l.arity cat) .null := by
  obtain ⟨sl, hsl, hp⟩ := Rel.asofW1_allowed hl h
  obtain ⟨se, hse, hpe⟩ :=
    Rel.asofW1_allowed hl (Rel.eval_allowed cat (.window l [] lsort [.rowNumber]))
  obtain ⟨b, hb, t, -, rfl⟩ := mem_numberFrom (hp.mem_iff.mp hrow)
  have hbl : b.length = l.arity cat := Rel.eval_arity hcat hwfl b (hsl.mem_iff.mp hb)
  obtain ⟨t', ht'⟩ := numberFrom_of_mem (k := 0) (hse.mem_iff.mpr (hsl.mem_iff.mp hb))
  obtain ⟨b', hb', ht⟩ := numberFrom_num (hsl.trans hse.symm).length_eq (hp.mem_iff.mp hrow)
  have hbl' : b'.length = l.arity cat := Rel.eval_arity hcat hwfl b' (hse.mem_iff.mp hb')
  refine ⟨⟨_, hpe.mem_iff.mpr ht', fun i hi => getD_append_single_ne (by omega)⟩,
    _, hpe.mem_iff.mpr ht, ?_⟩
  have hlast : ∀ (x : Row) (v : Value), (x ++ [v]).getD x.length .null = v := fun x v => by
    simp [List.getD_eq_getElem?_getD]
  rw [← hbl, hlast, hbl, ← hbl', hlast]

/-- **A numbered left row the reference allows, under its emit**, is one
`Rel.eval` gives, its number set. -/
theorem Rel.asofE1_agree {cat : Catalog} (hcat : cat.WF) {l : Rel} {lsort : List SortKey}
    {les : List Expr} {lm : List Nat} {c : Nat} (hwfl : l.WF cat)
    (h0 : emitsRowNum0 (l.arity cat) c lm les = true)
    (hfree : ∀ p < lm.length, p ≠ c → ∀ e, lm[p]? = some e → numFree (l.arity cat) les e = true)
    (hl : ∀ {x}, l.Allowed cat x → x.Perm (l.eval cat)) {x : Relation}
    (h : (Rel.emit (.project (.window l [] lsort [.rowNumber]) les) lm).Allowed cat x) {xr : Row}
    (hxr : xr ∈ x) :
    ∃ xr' ∈ (Rel.emit (.project (.window l [] lsort [.rowNumber]) les) lm).eval cat,
      xr'.length = lm.length ∧ ∃ v, xr = xr'.set c v := by
  obtain ⟨xi, ⟨xw, hxw, rfl⟩, rfl⟩ := h
  obtain ⟨sl, hsl, hp⟩ := Rel.asofW1_allowed hl hxw
  obtain ⟨se, hse, hpe⟩ :=
    Rel.asofW1_allowed hl (Rel.eval_allowed cat (.window l [] lsort [.rowNumber]))
  obtain ⟨a, ha, rfl⟩ := List.mem_map.mp hxr
  obtain ⟨row, hrow, rfl⟩ := List.mem_map.mp ha
  obtain ⟨b, hb, t, -, rfl⟩ := mem_numberFrom (hp.mem_iff.mp hrow)
  obtain ⟨t', ht'⟩ := numberFrom_of_mem (k := 0) (hse.mem_iff.mpr (hsl.mem_iff.mp hb))
  refine ⟨asofGw les lm (b ++ [Value.int (t' : Int)]), ?_, by simp [asofGw],
    Value.int ((t : Int) - 1), ?_⟩
  · exact List.mem_map.mpr ⟨_, List.mem_map.mpr ⟨_, hpe.mem_iff.mpr ht', rfl⟩, rfl⟩
  · exact numbered_set h0 hfree (Rel.eval_arity hcat hwfl b (hsl.mem_iff.mp hb)) t' t

/-- **A ranked row the reference allows** is one `Rel.eval` gives, its number
set. -/
theorem Rel.asofW_agree {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {l : Rel} {lsort : List SortKey} {les : List Expr} {lm : List Nat} {rt : Rel} {ty : JoinType}
    {on : Expr} {c : Nat} {kk : SortKey} {ps : List Expr} {em : List Nat} {cond : Expr}
    {m : List Nat}
    (hwf : (Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m).WF cat)
    (hc : Rel.asofCredit cat A F K (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m = true)
    (hl : ∀ {x}, l.Allowed cat x → x.Perm (l.eval cat))
    (hr : ∀ {y}, rt.Allowed cat y → y.Perm (rt.eval cat)) {w : Relation}
    (h : (Rel.window (.join (.emit (.project (.window l [] lsort [.rowNumber]) les) lm) rt ty on)
      [c] [kk] [.rowNumber]).Allowed cat w) {row : Row} (hrow : row ∈ w) :
    ∃ row' ∈ (Rel.window (.join (.emit (.project (.window l [] lsort [.rowNumber]) les) lm) rt ty on)
      [c] [kk] [.rowNumber]).eval cat,
      row'.length = lm.length + rt.arity cat + 1 ∧ ∃ v, row = row'.set c v := by
  obtain ⟨h0, hfree, hcl, hon, hck, -⟩ := Rel.asofCredit_facts hc
  obtain ⟨hwfl, hwfr⟩ := Rel.asofChain_wf hwf.1
  have hyEl : ∀ yr ∈ rt.eval cat, yr.length = rt.arity cat := fun yr h =>
    Rel.eval_arity hcat hwfr yr h
  obtain ⟨sl, hsl, hp⟩ := Rel.asofW_allowed hcat hA hF hK hwf hc hl hr h
  obtain ⟨se, hse, hpe⟩ := Rel.asofW_allowed hcat hA hF hK hwf hc hl hr (Rel.eval_allowed cat _)
  obtain ⟨x, hx, hrx⟩ := List.mem_flatMap.mp (hp.mem_iff.mp hrow)
  obtain ⟨nb, hnb, rfl⟩ := List.mem_map.mp hx
  obtain ⟨b, hb, t, -, rfl⟩ := mem_numberFrom hnb
  obtain ⟨t', ht'⟩ := numberFrom_of_mem (k := 0) (hse.mem_iff.mpr (hsl.mem_iff.mp hb))
  have hbl := Rel.eval_arity hcat hwfl b (hsl.mem_iff.mp hb)
  have hx' : c < (asofGw les lm (b ++ [.int t'])).length := by
    simp only [asofGw, List.length_map]; exact hcl
  rw [asofWin_set h0 hfree hon hck hyEl hbl t' t] at hrx
  obtain ⟨row', hrow', rfl⟩ := List.mem_map.mp hrx
  refine ⟨row', hpe.mem_iff.mpr (List.mem_flatMap.mpr ⟨_, List.mem_map.mpr ⟨_, ht', rfl⟩, hrow'⟩),
    ?_, _, rfl⟩
  rw [asofWin_length hyEl hx' row' hrow']
  simp [asofGw]

/-- **A row the reference allows below a credited site's filter** agrees with
one `Rel.eval` gives at every column the number does not reach. -/
theorem Rel.asofX_agree {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {l : Rel} {lsort : List SortKey} {les : List Expr} {lm : List Nat} {rt : Rel} {ty : JoinType}
    {on : Expr} {c : Nat} {kk : SortKey} {ps : List Expr} {em : List Nat} {cond : Expr}
    {m : List Nat}
    (hwf : (Rel.emit (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m).WF cat)
    (hc : Rel.asofCredit cat A F K (Rel.asofChain l lsort les lm rt ty on c kk ps em cond) m = true)
    (hl : ∀ {x}, l.Allowed cat x → x.Perm (l.eval cat))
    (hr : ∀ {y}, rt.Allowed cat y → y.Perm (rt.eval cat)) {i : Relation}
    (h : (Rel.emit (.project (.window (.join (.emit (.project (.window l [] lsort [.rowNumber]) les)
      lm) rt ty on) [c] [kk] [.rowNumber]) ps) em).Allowed cat i) {row : Row} (hrow : row ∈ i) :
    ∃ row' ∈ (Rel.emit (.project (.window (.join (.emit (.project (.window l [] lsort
      [.rowNumber]) les) lm) rt ty on) [c] [kk] [.rowNumber]) ps) em).eval cat,
      ∀ p, asofTaintEm (lm.length + rt.arity cat) c ps em p = false →
        row.getD p .null = row'.getD p .null := by
  obtain ⟨i3, ⟨w, hw, rfl⟩, rfl⟩ := h
  obtain ⟨a, ha, rfl⟩ := List.mem_map.mp hrow
  obtain ⟨wr, hwr, rfl⟩ := List.mem_map.mp ha
  obtain ⟨wr', hwr', hlen, v, rfl⟩ := Rel.asofW_agree hcat hA hF hK hwf hc hl hr hw hwr
  exact ⟨_, List.mem_map.mpr ⟨_, List.mem_map.mpr ⟨wr', hwr', rfl⟩, rfl⟩,
    fun p hp => asofEm_set hlen v hp⟩

end Substrait
