import Sverify.Analysis.FunctionalDeps
import Sverify.Analysis.Contracts.AllowedSound
import Sverify.Core.Decomposable

/-!
# Keys: "at most one row per …"

A **key** of a relation is a list of columns on which no two rows agree. If
each input table has a key (the data producer guarantees one reading per
sensor and timestamp, say), `Rel.keys` derives keys of a plan's output.

* filters, fetches: keep every key (fewer rows); a fetch of at most one row,
  and a literal table of at most one row, have the empty key;
* windows: keep every key (the same rows, reordered, with columns appended);
* projections: keep keys on input columns; emits: re-index them;
* cross products: combine a key of each side;
* joins: keep the left side's keys when the join condition determines a key
  of the right side (`a.ts = b.ts` with `ts` a key of `b`, or
  `w1.ts = w0.ts + 60`), so each left row has at most one partner;
* inner joins and filters: a column their condition equates to another can
  stand in for it in a key (`KeyOn.eqVariants`, #694), so a key survives from
  either copy of a join column.

`Rel.keys_sound` proves every derived key holds. Equality here is equality of
values, so two NULLs count as equal: a stronger requirement than SQL `UNIQUE`.
-/

namespace Substrait

/-- At most one row: the empty list is a key. -/
theorem KeyOn.of_length_le_one {rows : Relation} (h : rows.length ≤ 1) : KeyOn [] rows := by
  match rows, h with
  | [], _ => exact List.Pairwise.nil
  | [_], _ => exact List.pairwise_singleton _ _

/-- The empty key holds exactly when there is at most one row. -/
theorem KeyOn.nil_iff {rows : Relation} : KeyOn [] rows ↔ rows.length ≤ 1 := by
  refine ⟨fun h => ?_, KeyOn.of_length_le_one⟩
  match rows, h with
  | [], _ | [_], _ => simp
  | x :: y :: _, h =>
    simp only [KeyOn, keyOf, List.map_nil, ne_eq, not_true_eq_false, List.pairwise_cons] at h
    exact absurd (List.mem_cons_self ..) (h.1 y)

/-- A superset of a key is a key. -/
theorem KeyOn.superset {k k' : List Nat} {rows : Relation} (hk : KeyOn k rows)
    (hsub : ∀ c ∈ k, c ∈ k') : KeyOn k' rows :=
  hk.imp fun h heq => h (by
    simp only [keyOf, List.map_inj_left] at heq ⊢
    exact fun c hc => heq c (hsub c hc))

/-- A symmetric relation that holds pairwise along a list holds between any
two of its different members. -/
theorem pairwise_of_mem {α : Type} {R : α → α → Prop} (hs : ∀ {a b}, R a b → R b a) :
    ∀ {l : List α}, l.Pairwise R → ∀ {a b}, a ∈ l → b ∈ l → a ≠ b → R a b
  | [], _, _, _, ha, _, _ => nomatch ha
  | x :: _, h, a, b, ha, hb, hne => by
    rw [List.pairwise_cons] at h
    rcases List.mem_cons.1 ha with ea | ha' <;> rcases List.mem_cons.1 hb with eb | hb'
    · exact absurd (ea.trans eb.symm) hne
    · rw [ea]; exact h.1 _ hb'
    · rw [eb]; exact hs (h.1 _ ha')
    · exact pairwise_of_mem hs h.2 ha' hb' hne

/-- Keys read rows up to canonical codes. -/
theorem keyOf_eq_of_canon {k : List Nat} {a b : Row} (h : a.canon = b.canon) :
    keyOf k a = keyOf k b :=
  List.map_congr_left fun c _ => getD_canonV_of_canon h c

theorem keyOf_append_left {k : List Nat} {x y : Row} (h : ∀ c ∈ k, c < x.length) :
    keyOf k (x ++ y) = keyOf k x := by
  simp only [keyOf, List.map_inj_left]
  intro c hc
  rw [getD_append_left' (h c hc)]

theorem keyOf_take {k : List Nat} {n : Nat} {row : Row} (h : ∀ c ∈ k, c < n) :
    keyOf k (row.take n) = keyOf k row := by
  simp only [keyOf, List.map_inj_left]
  intro c hc
  simp [List.getD_eq_getElem?_getD, h c hc]

theorem keyOf_shift (k : List Nat) (x y : Row) :
    keyOf (k.map (x.length + ·)) (x ++ y) = keyOf k y := by
  unfold keyOf
  rw [List.map_map]
  exact List.map_congr_left fun c _ => by
    show (List.getD (x ++ y) (x.length + c) .null).canonV = _
    rw [getD_append_right']

theorem keyOf_cross {ka kb : List Nat} {x y : Row} (h : ∀ c ∈ ka, c < x.length) :
    keyOf (ka ++ kb.map (x.length + ·)) (x ++ y) = keyOf ka x ++ keyOf kb y := by
  rw [keyOf, List.map_append, ← keyOf, ← keyOf, keyOf_append_left h, keyOf_shift]

variable [Boxes.Ambient]
/-- The columns an equality condition equates determine each other on the
rows where it holds. -/
theorem eqFds_sound {c : Expr} {rows : Relation} (ht : ∀ x ∈ rows, (c.eval x).isTrue = true) :
    FDsOn (eqFds c.eqCols) rows :=
  eqFds_sound_of fun x hx y hy p hp => Expr.eqCols_det (ht x hx) (ht y hy) p hp

/-! ## Keys through a plan -/

/-- Re-index a key for an emit: each column must still be present. -/
def emitKey (m : List Nat) : List Nat → Option (List Nat)
  | [] => some []
  | c :: k => do
      let p ← (positions m c).head?
      let k' ← emitKey m k
      return p :: k'

omit [Boxes.Ambient] in
theorem emitKey_keyOf {m : List Nat} {row : Row} :
    ∀ {k k' : List Nat}, emitKey m k = some k' →
      keyOf k' (m.map (row.getD · .null)) = keyOf k row
  | [], k', h => by simp [emitKey] at h; subst h; rfl
  | c :: k, k', h => by
      simp only [emitKey, Option.bind_eq_bind, Option.bind_eq_some_iff, Option.pure_def,
        Option.some.injEq] at h
      obtain ⟨p, hp, k'', hk, rfl⟩ := h
      have hmem : p ∈ positions m c := List.mem_of_mem_head? hp
      simp only [keyOf, List.map_cons, List.cons.injEq] at *
      exact ⟨by rw [positions_getD hmem], emitKey_keyOf hk⟩

/-- Every way of replacing each key column `c` by one of `σ c`. -/
def variants (σ : Nat → List Nat) : List Nat → List (List Nat)
  | [] => [[]]
  | c :: k =>
    let rest := variants σ k
    (σ c).flatMap fun p => rest.map (p :: ·)

omit [Boxes.Ambient] in
theorem variants_keyOf {σ : Nat → List Nat} {row row' : Row} :
    ∀ {k k' : List Nat}, (∀ c ∈ k, ∀ p ∈ σ c, (row'.getD p .null).canonV = (row.getD c .null).canonV) →
      k' ∈ variants σ k → keyOf k' row' = keyOf k row
  | [], k', _, hk' => by simp [variants] at hk'; subst hk'; rfl
  | c :: k, k', hσ, hk' => by
      simp only [variants, List.mem_flatMap, List.mem_map] at hk'
      obtain ⟨p, hp, k'', hk'', rfl⟩ := hk'
      simp only [keyOf, List.map_cons, List.cons.injEq]
      exact ⟨hσ c (by simp) p hp,
        variants_keyOf (fun c' hc' => hσ c' (by simp [hc'])) hk''⟩

omit [Boxes.Ambient] in
/-- `variants` for substitutes that are injective rather than equal: rows
that agree on a variant agree on the original key. -/
theorem variants_inj {σ : Nat → List Nat} {r₁ r₂ r₁' r₂' : Row} :
    ∀ {k k' : List Nat},
      (∀ c ∈ k, ∀ p ∈ σ c, (r₁'.getD p .null).canonV = (r₂'.getD p .null).canonV →
        (r₁.getD c .null).canonV = (r₂.getD c .null).canonV) →
      k' ∈ variants σ k → keyOf k' r₁' = keyOf k' r₂' → keyOf k r₁ = keyOf k r₂
  | [], _, _, _, _ => rfl
  | c :: k, k', hσ, hk', he => by
      simp only [variants, List.mem_flatMap, List.mem_map] at hk'
      obtain ⟨p, hp, k'', hk'', rfl⟩ := hk'
      simp only [keyOf, List.map_cons, List.cons.injEq] at he ⊢
      exact ⟨hσ c (by simp) p hp he.1, variants_inj (fun c' hc' => hσ c' (by simp [hc'])) hk'' he.2⟩

/-- The columns `e` ties to `c`, with `c` itself: on rows where `e` is TRUE,
each determines `c` (`a.id = b.id`, or `$i + 1 = $j`). -/
def Expr.eqPartners (e : Expr) (c : Nat) : List Nat :=
  c :: e.eqCols.filterMap fun (i, j) => if i = c then some j else if j = c then some i else none

/-- A key with any of its columns replaced by a column `e` ties it to: on rows
where `e` holds, an inner join's two copies of its join column are one column
(#694). -/
def eqVariants (e : Expr) (k : List Nat) : List (List Nat) := variants e.eqPartners k

theorem KeyOn.eqVariants {e : Expr} {k k' : List Nat} {rows : Relation} (hk : KeyOn k rows)
    (ht : ∀ x ∈ rows, (e.eval x).isTrue = true) (hv : k' ∈ eqVariants e k) :
    KeyOn k' rows := by
  unfold KeyOn at *
  refine hk.imp_of_mem fun {x y} hx hy hne heq => hne ?_
  refine variants_inj (fun c _ p hp he => ?_) hv heq
  simp only [Expr.eqPartners, List.mem_cons, List.mem_filterMap] at hp
  rcases hp with rfl | ⟨⟨i, j⟩, hij, hp⟩
  · exact he
  · have hdet := Expr.eqCols_det (ht x hx) (ht y hy) (i, j) hij
    simp only [] at hp
    split at hp
    · subst_vars
      simp only [Option.some.injEq] at hp
      subst hp
      exact hdet.2 he
    · split at hp
      · subst_vars
        simp only [Option.some.injEq] at hp
        subst hp
        exact hdet.1 he
      · simp at hp

/-- Every value is a (non-NULL) integer. -/
def AVal.intOnly (a : AVal) : Bool := !a.null && a.intsOnly && a.nk == some .int

omit [Boxes.Ambient] in
theorem AVal.intOnly_mem {a : AVal} {v : Value} (h : a.intOnly = true) (hm : a.Mem v) :
    ∃ y, v = .int y := by
  simp only [AVal.intOnly, AVal.intsOnly, AVal.nested, Bool.and_eq_true, Bool.not_eq_true',
    beq_iff_eq, Bool.or_eq_false_iff] at h
  rcases AVal.mem_cases hm with ⟨_, hn⟩ | ⟨k, i, _, rfl, _, _, hk⟩ | ⟨_, ht⟩ | ⟨_, hf⟩ |
      ⟨_, _, hs⟩ | ⟨_, _, hs⟩
  · simp_all
  · rw [h.2] at hk; simp only [Option.all_some, beq_iff_eq] at hk; subst hk; exact ⟨i, rfl⟩
  · simp_all
  · simp_all
  · simp_all
  · simp_all [AVal.nested]

theorem Expr.linTerm_int {e : Expr} {j : Nat} {c y : Int} {row : Row}
    (h : e.linTerm = some (j, c)) (hy : row.getD j .null = .int y) : e.eval row = .int (y + c) := by
  rw [List.getD_eq_getElem?_getD] at hy
  rcases Expr.linTerm_spec h with ⟨rfl, rfl⟩ | rfl | rfl | rfl <;>
    simp_all [Expr.eval, BinFn.apply, List.getD_eq_getElem?_getD] <;> omega

/-- Computed columns `$i + c` of a non-NULL integer column `i`: injective in
`i`, so they can stand in for it in a key (`ROW_NUMBER() - 1`, say). -/
def linCols (n : Nat) (es : List Expr) (env : List AVal) (i : Nat) : List Nat :=
  if (env.getD i AVal.top).intOnly then
    ((List.range es.length).filter fun q => ((es[q]?).bind Expr.linTerm).map (·.1) == some i).map (n + ·)
  else []

theorem linCols_inj {n : Nat} {es : List Expr} {env : List AVal} {x₁ x₂ : Row} {i p : Nat}
    (h₁ : x₁.length = n) (h₂ : x₂.length = n) (hm₁ : EnvMem env x₁) (hm₂ : EnvMem env x₂)
    (hp : p ∈ linCols n es env i)
    (he : ((x₁ ++ es.map (·.eval x₁)).getD p .null).canonV =
      ((x₂ ++ es.map (·.eval x₂)).getD p .null).canonV) :
    (x₁.getD i .null).canonV = (x₂.getD i .null).canonV := by
  unfold linCols at hp
  split at hp
  · rename_i hint
    simp only [List.mem_map, List.mem_filter, List.mem_range] at hp
    obtain ⟨q, ⟨hq, hlin⟩, rfl⟩ := hp
    have hq' : es[q]? = some es[q] := List.getElem?_eq_getElem hq
    rw [hq'] at hlin
    obtain ⟨c, hl⟩ : ∃ c, es[q].linTerm = some (i, c) := by simpa using hlin
    obtain ⟨y₁, hy₁⟩ := AVal.intOnly_mem hint (hm₁ i)
    obtain ⟨y₂, hy₂⟩ := AVal.intOnly_mem hint (hm₂ i)
    have e₁ : (x₁ ++ es.map (·.eval x₁)).getD (n + q) .null = es[q].eval x₁ := by
      rw [← h₁, getD_append_right']; simp [List.getD_eq_getElem?_getD, List.getElem?_map, hq']
    have e₂ : (x₂ ++ es.map (·.eval x₂)).getD (n + q) .null = es[q].eval x₂ := by
      rw [← h₂, getD_append_right']; simp [List.getD_eq_getElem?_getD, List.getElem?_map, hq']
    rw [e₁, e₂, Expr.linTerm_int hl hy₁, Expr.linTerm_int hl hy₂] at he
    rw [hy₁, hy₂]
    simp only [Value.canonV, Value.int.injEq] at he ⊢
    omega
  · simp at hp

/-- Columns `e` fixes to a constant on the rows where it is TRUE. -/
def Expr.pinned : Expr → List Nat
  | .bin .and p q => p.pinned ++ q.pinned
  | .bin .eq (.field i) (.lit _) => [i]
  | .bin .eq (.lit _) (.field i) => [i]
  | _ => []

theorem Expr.pinned_sound {e : Expr} {r r' : Row} (ht : (e.eval r).isTrue = true)
    (ht' : (e.eval r').isTrue = true) :
    ∀ i ∈ e.pinned, (r.getD i .null).canonV = (r'.getD i .null).canonV := by
  fun_induction Expr.pinned e
  case case1 p q ihp ihq =>
    simp only [eval, BinFn.apply, isTrue_and3, Bool.and_eq_true] at ht ht'
    intro x hx
    rcases List.mem_append.mp hx with hx | hx
    · exact ihp ht.1 ht'.1 x hx
    · exact ihq ht.2 ht'.2 x hx
  case case2 i v =>
    intro x hx
    simp only [List.mem_singleton] at hx; subst hx
    obtain ⟨he, _⟩ := eq_true_same (by simpa [eval] using ht)
    obtain ⟨he', _⟩ := eq_true_same (by simpa [eval] using ht')
    simp only [List.getD_eq_getElem?_getD] at he he' ⊢
    rw [he, he']
  case case3 v i =>
    intro x hx
    simp only [List.mem_singleton] at hx; subst hx
    obtain ⟨he, _⟩ := eq_true_same (by simpa [eval] using ht)
    obtain ⟨he', _⟩ := eq_true_same (by simpa [eval] using ht')
    simp only [List.getD_eq_getElem?_getD] at he he' ⊢
    rw [← he, ← he']
  all_goals (intro x hx; simp_all)

/-- The keys of the rows where `c` is TRUE: the columns `c` pins to a constant
are redundant, and the columns it equates stand in for each other (#694). -/
def filterKeys (c : Expr) (ks : List (List Nat)) : List (List Nat) :=
  dedup ((ks.map (·.filter (!c.pinned.contains ·))).flatMap (eqVariants c))

theorem filterKeys_sound {c : Expr} {ks : List (List Nat)} {rows : Relation}
    (hk : ∀ k ∈ ks, KeyOn k rows) :
    ∀ k ∈ filterKeys c ks, KeyOn k (rows.filter fun x => (c.eval x).isTrue) := by
  intro k hk'
  simp only [filterKeys, mem_dedup, List.mem_flatMap, List.mem_map] at hk'
  obtain ⟨_, ⟨k₀, hk₀, rfl⟩, hv⟩ := hk'
  refine KeyOn.eqVariants ?_ (fun x hx => by
    simp only [List.mem_filter] at hx; exact hx.2) hv
  have := hk k₀ hk₀
  unfold KeyOn at *
  rw [List.pairwise_filter]
  refine this.imp fun {x y} hne hx hy heq => hne ?_
  have hp := Expr.pinned_sound hx hy
  simp only [keyOf, List.map_inj_left, List.mem_filter, Bool.not_eq_true'] at heq ⊢
  intro i hi
  by_cases h : i ∈ c.pinned
  · exact hp i h
  · exact heq i ⟨hi, by simpa using h⟩

/-- The conjuncts of a join condition that read only the right side, on the
right side's own columns (#3193): `r.rk = 1` in `ON`, when the right side's
row is a candidate for the join, filters the right side. -/
def rightConjuncts (n : Nat) (on : Expr) : List Expr :=
  (on.conjuncts.filter (·.allFields fun i => decide (n ≤ i))).map (·.mapFields (· - n))

/-- The keys of a join's right side that hold on the rows its condition can
match: those of the right side filtered by `rightConjuncts`. -/
def rightFilterKeys (n : Nat) (on : Expr) (kb : List (List Nat)) : List (List Nat) :=
  (rightConjuncts n on).foldl (fun ks c => filterKeys c ks) kb

theorem foldl_filterKeys_sound {rows : Relation} :
    ∀ (cs : List Expr) {ks : List (List Nat)}, (∀ k ∈ ks, KeyOn k rows) →
      ∀ k ∈ cs.foldl (fun ks c => filterKeys c ks) ks,
        KeyOn k (rows.filter fun x => cs.all fun c => (c.eval x).isTrue)
  | [], _, hk, k, hk' => by
      simp only [List.foldl_nil, List.all_nil] at hk' ⊢
      rw [List.filter_eq_self.mpr fun _ _ => rfl]
      exact hk k hk'
  | c :: cs, _, hk, k, hk' => by
      have := foldl_filterKeys_sound cs (filterKeys_sound hk) k hk'
      simpa [List.filter_filter, Bool.and_comm] using this

/-- The rows of the right side that satisfy a right-only conjunct of `on` with
some left row `x` of `n` columns satisfy all of them. -/
theorem rightConjuncts_true {n : Nat} {on : Expr} {x y : Row} (hx : x.length = n)
    (ht : (on.eval (x ++ y)).isTrue = true) :
    ∀ c ∈ rightConjuncts n on, (c.eval y).isTrue = true := by
  intro c hc
  simp only [rightConjuncts, List.mem_map, List.mem_filter] at hc
  obtain ⟨c₀, ⟨hc₀, hall⟩, rfl⟩ := hc
  rw [Expr.eval_mapFields (p := fun i => decide (n ≤ i)) (row := x ++ y) (g := (· - n))
    (fun i hi => by
      simp only [decide_eq_true_eq] at hi
      obtain ⟨j, rfl⟩ := Nat.exists_eq_add_of_le hi
      have := getD_append_right' (x := x) (y := y) j
      rw [hx] at this
      simpa using this.symm) hall]
  exact Expr.conjuncts_sound on ht c₀ hc₀

/-- Keys of a join: a key of the left side, plus the columns of a right key
that the condition doesn't tie to the left side (`a.device = b.device` makes
`b.device` redundant once `a`'s row is fixed). A right key may be one of the
right side filtered by the condition's right-only conjuncts (`rightFilterKeys`). -/
def joinKeys (n : Nat) (on : Expr) (ka kb : List (List Nat)) : List (List Nat) :=
  (ka.filter (·.all (· < n))).flatMap fun k =>
    (rightFilterKeys n on kb).map fun k' => k ++ (k'.filter (!determinedCol on n ·)).map (n + ·)

/-- `ROW_NUMBER()` with the partition columns is a key of a window. -/
def windowKeys (part : List Nat) (n : Nat) (fns : List WinFn) : List (List Nat) :=
  fns.zipIdx.filterMap fun (f, t) => if f = .rowNumber then some (part ++ [n + t]) else none

/-- The keys of an inner join also hold with a column replaced by one its
condition equates it to; a left join's unmatched rows break the equality. -/
def joinEqKeys : JoinType → Expr → List (List Nat) → List (List Nat)
  | .inner, on, ks => dedup (ks.flatMap (eqVariants on))
  | .left, _, ks => ks

def crossKeys (n : Nat) (ka kb : List (List Nat)) : List (List Nat) :=
  (ka.filter (·.all (· < n))).flatMap fun k => kb.map fun k' => k ++ k'.map (n + ·)

/-! ## Keys through `UNION ALL` (#436)

Rows of different branches differ where a column's values cannot meet: a
constant tag (`'events'` and `'orders'`, the `GROUPING` level of a rollup),
or ranges apart. With a key of each branch, those columns and that column
are a key of the union. -/

/-- The intervals have no integer in common. -/
def Bound.disjoint (x y : Bound) : Bool :=
  (match x.hi, y.lo with | some h, some l => decide (h < l) | _, _ => false) ||
  (match y.hi, x.lo with | some h, some l => decide (h < l) | _, _ => false)

omit [Boxes.Ambient] in
theorem Bound.disjoint_ne {x y : Bound} {i j : Int} (h : x.disjoint y = true) (hi : x.Mem i)
    (hj : y.Mem j) : i ≠ j := by
  obtain ⟨xl, xh⟩ := x
  obtain ⟨yl, yh⟩ := y
  simp only [Bound.Mem] at hi hj
  cases xl <;> cases xh <;> cases yl <;> cases yh <;> simp_all [Bound.disjoint] <;> omega

/-- The string sets have no string in common. -/
def strsDisjoint (a b : AVal) : Bool :=
  match a.strs, b.strs with
  | some l, some m => !l.any m.contains
  | _, _ => false

omit [Boxes.Ambient] in
theorem strsDisjoint_false {a b : AVal} {s : String} (h : strsDisjoint a b = true)
    (ha : a.strs.all (·.contains s) = true) (hb : b.strs.all (·.contains s) = true) : False := by
  unfold strsDisjoint at h
  cases hA : a.strs <;> cases hB : b.strs <;> simp_all

/-- No value is in both `a` and `b`. -/
def AVal.disjoint (a b : AVal) : Bool :=
  !(a.null && b.null) && !(a.tt && b.tt) && !(a.ff && b.ff) &&
  (match a.int, b.int with | some x, some y => x.disjoint y | _, _ => true) &&
  (!(a.str && b.str) || strsDisjoint a b) && !(a.list && b.list) && !(a.struct && b.struct)

/-- `a` holds no doubles, also not in lists or structs: `canonV` leaves its
values alone. -/
def AVal.noDoubles (a : AVal) : Bool :=
  !a.list && !a.struct && (a.int.isNone || a.nk.any (· != .float))

omit [Boxes.Ambient] in
theorem AVal.canonV_of_noDoubles {a : AVal} {v : Value} (h : a.noDoubles = true) (hm : a.Mem v) :
    v.canonV = v := by
  simp only [AVal.noDoubles, Bool.and_eq_true, Bool.not_eq_true', Bool.or_eq_true,
    Option.isNone_iff_eq_none, Option.any_eq_true, bne_iff_ne] at h
  obtain ⟨⟨hl, hs⟩, hn⟩ := h
  cases v with
  | float c =>
    obtain ⟨b, hb, -, hk⟩ := hm
    rcases hn with hn | ⟨k, hk', hne⟩
    · simp [hn] at hb
    · simp [hk'] at hk; exact absurd hk hne
  | list vs => exact absurd hm.1 (by simp [hl])
  | struct vs => exact absurd hm.1 (by simp [hs])
  | _ => simp [Value.canonV]

omit [Boxes.Ambient] in
/-- Rows that an environment without doubles describes are canonical. -/
theorem Row.canon_of_env {env : List AVal} {row : Row} (hm : EnvMem env row)
    (h : env.all AVal.noDoubles = true) (hl : row.length = env.length) : row.canon = row := by
  unfold Row.canon
  apply List.ext_getElem (by simp)
  intro i h₁ h₂
  have he : env.getD i AVal.top = env[i]'(hl ▸ h₂) := by
    simp [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem (hl ▸ h₂)]
  have := hm i
  rw [he, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem h₂] at this
  simpa using AVal.canonV_of_noDoubles (List.all_eq_true.mp h _ (List.getElem_mem _)) this

omit [Boxes.Ambient] in
/-- A value of an abstract value without doubles is alone in its class. -/
theorem AVal.lone_of_noDoubles {a : AVal} {v : Value} (h : a.noDoubles = true) (hm : a.Mem v) :
    v.Lone := by
  simp only [AVal.noDoubles, Bool.and_eq_true, Bool.not_eq_true', Bool.or_eq_true,
    Option.isNone_iff_eq_none, Option.any_eq_true, bne_iff_ne] at h
  obtain ⟨⟨hl, hs⟩, hn⟩ := h
  refine Value.lone_of_ne (fun c hc => ?_) (fun vs hc => ?_) (fun vs hc => ?_) <;> subst hc
  · obtain ⟨b, hb, -, hk⟩ := hm
    rcases hn with hn | ⟨k, hk', hne⟩
    · simp [hn] at hb
    · simp [hk'] at hk; exact absurd hk hne
  · exact absurd hm.1 (by simp [hl])
  · exact absurd hm.1 (by simp [hs])

omit [Boxes.Ambient] in
/-- A row of an environment without doubles is alone in its class. -/
theorem Row.lone_of_env {env : List AVal} {row : Row} (hm : EnvMem env row)
    (h : env.all AVal.noDoubles = true) (hl : row.length = env.length) : row.Lone := by
  refine Row.lone_of_forall fun v hv => ?_
  obtain ⟨i, hi, rfl⟩ := List.getElem_of_mem hv
  have he : env.getD i AVal.top = env[i]'(hl ▸ hi) := by
    simp [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem (hl ▸ hi)]
  have := hm i
  rw [he, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem hi] at this
  exact AVal.lone_of_noDoubles (List.all_eq_true.mp h _ (List.getElem_mem _)) (by simpa using this)

omit [Boxes.Ambient] in
theorem AVal.disjoint_ne {a b : AVal} {v w : Value} (hd : a.disjoint b = true) (ha : a.Mem v)
    (hb : b.Mem w) : v ≠ w := by
  rintro rfl
  simp only [AVal.disjoint, Bool.and_eq_true, Bool.not_eq_true', Bool.or_eq_true] at hd
  obtain ⟨⟨⟨⟨⟨⟨hn, ht⟩, hf⟩, hi⟩, hs⟩, hl⟩, hst⟩ := hd
  cases v with
  | null => simp_all [AVal.Mem]
  | bool x => cases x <;> simp_all [AVal.Mem]
  | list _ | struct _ => simp_all [AVal.Mem]
  | int i | float i | date i | ts i | tod i | dec _ i =>
      obtain ⟨x, hx, hxi, -⟩ := ha
      obtain ⟨y, hy, hyi, -⟩ := hb
      rw [hx, hy] at hi
      exact Bound.disjoint_ne hi hxi hyi rfl
  | str s =>
      simp only [AVal.Mem, AVal.MemR, Bool.and_eq_true] at ha hb
      rcases hs with hs | hs
      · simp_all
      · exact strsDisjoint_false hs ha.1.2 hb.1.2

/-- The first column on which the descriptions `ea` and `eb` share no value. -/
def apartCol (ea eb : List AVal) : Option Nat :=
  (List.range ea.length).find? fun c => (ea.getD c AVal.top).disjoint (eb.getD c AVal.top)

/-- Keys of `UNION ALL`: a key of each branch and a column the branches
cannot share a value in. At most 16 of them. -/
def unionKeys (ea eb : List AVal) (ka kb : List (List Nat)) : List (List Nat) :=
  match apartCol ea eb with
  | some c => (ka.flatMap fun k => kb.map fun k' => k ++ k' ++ [c]).take 16
  | none => []

/-! ## Non-overlapping ranges (#814)

`sv.non_overlapping(lo, hi, by=part)` on a table: every row has `lo` and,
unless `hi` is NULL (an open end), `lo ≤ hi`; and two rows at different
positions with the same `part` values (NULLs equal, as in `keyOf`) are apart:
one's range `[lo, hi)` ends where or before the other's begins, a NULL `hi`
satisfying neither side. The columns are numbers of one kind that `<` orders
(integers, dates, timestamps, times, decimals). -/

/-- The columns of a range condition. -/
structure RangeCond where
  /-- The columns the ranges are kept apart by. -/
  part : List Nat
  /-- The column the range starts at. -/
  lo : Nat
  /-- The column the range ends before. -/
  hi : Nat
  deriving DecidableEq

/-- A value `<` orders as a number: not a double, string, boolean or list. -/
def Value.IsOrd : Value → Prop
  | .int _ | .date _ | .ts _ | .tod _ | .dec _ _ => True
  | _ => False

/-- `x`'s range ends where or before `y`'s begins: `x.hi ≤ y.lo`, both
defined (the evaluator's `<` is FALSE, not NULL). -/
def RangeCond.Before (c : RangeCond) (x y : Row) : Prop :=
  BinFn.apply .lt (y.getD c.lo .null) (x.getD c.hi .null) = .bool false

/-- The rows satisfy the range condition. -/
def RangeOn (c : RangeCond) (rows : Relation) : Prop :=
  (∀ x ∈ rows, (x.getD c.lo .null).IsOrd ∧ (x.getD c.hi .null = .null ∨
      ((x.getD c.hi .null).IsOrd ∧
        BinFn.apply .lt (x.getD c.hi .null) (x.getD c.lo .null) = .bool false))) ∧
  rows.Pairwise fun x y => keyOf c.part x = keyOf c.part y → c.Before x y ∨ c.Before y x

/-- What a plan assumes of each input table beyond its schema and facts: the
conditions of `requires` that state something about pairs of rows. The keys,
the column sets on which no two rows agree (`sv.unique`, `sv.key`), and the
non-overlapping ranges (`sv.non_overlapping`). One structure, so that a new
kind of condition is one field and not a parameter of every analysis. -/
structure TableCond where
  /-- The column sets of table `t` that are keys. -/
  keys : String → List (List Nat)
  /-- The range conditions of table `t`. -/
  ranges : String → List RangeCond := fun _ => []

/-- The tables of `cat` satisfy the conditions `K`: the one hypothesis the
analyses take. -/
structure TableCond.Hold (K : TableCond) (cat : Catalog) : Prop where
  keys : ∀ t, ∀ k ∈ K.keys t, KeyOn k (cat t).rows
  ranges : ∀ t, ∀ c ∈ K.ranges t, RangeOn c (cat t).rows

theorem RangeOn.perm {c : RangeCond} {rows rows' : Relation} (h : RangeOn c rows)
    (hp : rows'.Perm rows) : RangeOn c rows' :=
  ⟨fun x hx => h.1 x (hp.subset hx),
    h.2.perm hp.symm fun {_ _} hxy hk => (hxy hk.symm).symm⟩

theorem RangeOn.sublist {c : RangeCond} {rows rows' : Relation} (h : RangeOn c rows)
    (hs : rows'.Sublist rows) : RangeOn c rows' :=
  ⟨fun x hx => h.1 x (hs.subset hx), h.2.sublist hs⟩

/-- A range condition after `Emit m`, where its columns are all kept. -/
def RangeCond.emit (m : List Nat) (c : RangeCond) : Option RangeCond := do
  let part ← emitKey m c.part
  let lo ← (positions m c.lo).head?
  let hi ← (positions m c.hi).head?
  return ⟨part, lo, hi⟩

theorem RangeOn.emit {m : List Nat} {c c' : RangeCond} {rows : Relation} (h : RangeOn c rows)
    (he : c.emit m = some c') : RangeOn c' (rows.map fun row => m.map (row.getD · .null)) := by
  simp only [RangeCond.emit, Option.bind_eq_bind, Option.bind_eq_some_iff, Option.pure_def,
    Option.some.injEq] at he
  obtain ⟨part, hpart, lo, hlo, hi, hhi, rfl⟩ := he
  have hlo' : ∀ row : Row, (m.map (row.getD · .null)).getD lo .null = row.getD c.lo .null :=
    fun row => positions_getD (List.mem_of_mem_head? hlo)
  have hhi' : ∀ row : Row, (m.map (row.getD · .null)).getD hi .null = row.getD c.hi .null :=
    fun row => positions_getD (List.mem_of_mem_head? hhi)
  refine ⟨fun x hx => ?_, ?_⟩
  · obtain ⟨r, hr, rfl⟩ := List.mem_map.1 hx
    dsimp only
    rw [hlo', hhi']
    exact h.1 r hr
  · rw [List.pairwise_map]
    refine h.2.imp fun {x y} hxy hk => ?_
    dsimp only [RangeCond.Before] at hxy hk ⊢
    rw [hlo', hhi', hlo', hhi']
    exact hxy (by rwa [emitKey_keyOf hpart, emitKey_keyOf hpart] at hk)

theorem RangeOn.append {c : RangeCond} {rows : Relation} (h : RangeOn c rows) {f : Row → Row}
    (hf : ∀ x ∈ rows, ∃ e, f x = x ++ e) (hc : ∀ x ∈ rows, ∀ i ∈ c.lo :: c.hi :: c.part, i < x.length) :
    RangeOn c (rows.map f) := by
  have key : ∀ x ∈ rows, ∀ i, i < x.length → (f x).getD i .null = x.getD i .null := by
    intro x hx i hi
    obtain ⟨e, he⟩ := hf x hx
    rw [he, getD_append_left' hi]
  refine ⟨fun x hx => ?_, ?_⟩
  · obtain ⟨r, hr, rfl⟩ := List.mem_map.1 hx
    rw [key r hr _ (hc r hr c.lo (by simp)), key r hr _ (hc r hr c.hi (by simp))]
    exact h.1 r hr
  · rw [List.pairwise_map]
    refine h.2.imp_of_mem fun {x y} hx hy hxy hk => ?_
    have kk : ∀ z ∈ rows, keyOf c.part (f z) = keyOf c.part z := fun z hz => by
      simp only [keyOf, List.map_inj_left]
      exact fun i hi => by rw [key z hz _ (hc z hz i (by simp [hi]))]
    simp only [RangeCond.Before, key x hx _ (hc x hx c.lo (by simp)), key x hx _ (hc x hx c.hi (by simp)),
      key y hy _ (hc y hy c.lo (by simp)), key y hy _ (hc y hy c.hi (by simp))]
    exact hxy (by rwa [kk x hx, kk y hy] at hk)

/-- The range conditions of a plan's output, as far as they are derived: a
table's own, kept by a filter, a sort and a projection (which keeps its
input's columns in place), and by an `Emit` that keeps their columns. -/
def Rel.ranges (cat : Catalog) (K : TableCond) : Rel → List RangeCond
  | .read t => K.ranges t
  | .filter r _ | .orderBy r _ => r.ranges cat K
  | .project r _ =>
      (r.ranges cat K).filter fun c => (c.lo :: c.hi :: c.part).all (· < r.arity cat)
  | .emit r m => (r.ranges cat K).filterMap (RangeCond.emit m)
  | _ => []

/-- `NOT x < col j` over left columns `x` (below `n`): `col j ≤ x`, as the
frontends write `x >= col`. -/
def lowerBound? (n : Nat) : Expr → Option (Nat × Expr)
  | .un .not (.bin .lt x (.field j)) => if x.refsLtB n then some (j, x) else none
  | _ => none

omit [Boxes.Ambient] in
theorem lowerBound?_spec {n j : Nat} {x e : Expr} (h : lowerBound? n e = some (j, x)) :
    e = .un .not (.bin .lt x (.field j)) ∧ x.refsLt n := by
  unfold lowerBound? at h
  split at h
  · rename_i x' j'
    split at h
    · rename_i hx
      simp only [Option.some.injEq, Prod.mk.injEq] at h
      obtain ⟨rfl, rfl⟩ := h
      exact ⟨rfl, Expr.refsLtB_iff.mp hx⟩
    · simp at h
  · simp at h

/-- Does the join condition `on` (over `n` left columns and the right's)
keep each left row's partners among the ranges of `c` to one? It has a
conjunct `lo ≤ x` (as `NOT x < lo`) and a conjunct `x < hi`, or `hi IS NULL OR
x < hi`, for the same expression `x` of the left columns, and it determines the
`part` columns from the left. Closed ends (`x ≤ hi`) have no rule. -/
def rangeJoin (on : Expr) (n : Nat) (c : RangeCond) : Bool :=
  determines on n c.part &&
  on.conjuncts.any fun e₁ => match lowerBound? n e₁ with
    | some (j, x) =>
        j == n + c.lo &&
        on.conjuncts.any fun e₂ =>
          e₂ == .bin .lt x (.field (n + c.hi)) ||
          e₂ == .bin .or (.un .isNull (.field (n + c.hi))) (.bin .lt x (.field (n + c.hi)))
    | none => false

/-- The keys a join on a range keeps: a left row has at most one partner, so
every key of the left side is a key of the join. -/
def rangedKeys (rs : List RangeCond) (on : Expr) (n : Nat) (ka : List (List Nat)) :
    List (List Nat) :=
  if rs.any (rangeJoin on n) then ka.filter (·.all (· < n)) else []

mutual
/-- The keys of a plan's output: each node's keys from its inputs', with the
left sides of its dependencies that cover a key (`closeKeys`, ruling 196). -/
def Rel.keys (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) : Rel → List (List Nat)
  | .read t => closeKeys (K.keys t) (Rel.fdsNode (.read t) (cat t).arity 0 (K.keys t) [] [] [])
  | .values n rows =>
      closeKeys (if rows.length ≤ 1 then [[]] else []) (Rel.fdsNode (.values n rows) 0 0 [] [] [] [])
  -- Columns the condition pins to a constant are redundant in a key.
  -- Columns the condition equates stand in for each other (#694).
  | .filter r c =>
      closeKeys
        (filterKeys c (r.keys cat A F K))
        (Rel.fdsNode (.filter r c) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) [])
  -- A key may use any copy of its columns (DataFusion copies join columns this way).
  | .project r es =>
      let n := r.arity cat
      let env := r.aeval cat A F .none
      closeKeys
        (((r.keys cat A F K).filter (·.all (· < n))).flatMap
          (variants fun i => copyCols n es i ++ linCols n es env i))
        (Rel.fdsNode (.project r es) n 0 (r.keys cat A F K) [] (r.fds cat A F K) [])
  | .emit r m =>
      closeKeys ((r.keys cat A F K).filterMap (emitKey m))
        (Rel.fdsNode (.emit r m) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) [])
  | .cross a b =>
      closeKeys (crossKeys (a.arity cat) (a.keys cat A F K) (b.keys cat A F K))
        (Rel.fdsNode (.cross a b) (a.arity cat) (b.arity cat) (a.keys cat A F K)
          (b.keys cat A F K) (a.fds cat A F K) (b.fds cat A F K))
  | .join a b ty on =>
      closeKeys
        (joinEqKeys ty on (joinKeys (a.arity cat) on (a.keys cat A F K) (b.keys cat A F K)) ++
          rangedKeys (b.ranges cat K) on (a.arity cat) (a.keys cat A F K))
        (Rel.fdsNode (.join a b ty on) (a.arity cat) (b.arity cat) (a.keys cat A F K)
          (b.keys cat A F K) (a.fds cat A F K) (b.fds cat A F K))
  | .fetch r o cnt =>
      closeKeys ((if cnt.any (· ≤ 1) then [[]] else []) ++ r.keys cat A F K)
        (Rel.fdsNode (.fetch r o cnt) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) [])
  | .unionAll a b =>
      closeKeys
        (unionKeys (a.aeval cat A F .none) (b.aeval cat A F .none) (a.keys cat A F K)
          (b.keys cat A F K))
        (Rel.fdsNode (.unionAll a b) (a.arity cat) (b.arity cat) (a.keys cat A F K)
          (b.keys cat A F K) (a.fds cat A F K) (b.fds cat A F K))
  | .window r part sort fns =>
      closeKeys
        ((r.keys cat A F K).filter (·.all (· < r.arity cat)) ++ windowKeys part (r.arity cat) fns)
        (Rel.fdsNode (.window r part sort fns) (r.arity cat) 0 (r.keys cat A F K) []
          (r.fds cat A F K) [])
  | .semi a b anti on =>
      closeKeys (a.keys cat A F K)
        (Rel.fdsNode (.semi a b anti on) (a.arity cat) 0 (a.keys cat A F K) [] (a.fds cat A F K) [])
  | .orderBy r ks =>
      closeKeys (r.keys cat A F K)
        (Rel.fdsNode (.orderBy r ks) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) [])
  -- After `DISTINCT`, all columns together are a key.
  | .distinct r =>
      closeKeys (List.range (r.arity cat) :: r.keys cat A F K)
        (Rel.fdsNode (.distinct r) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) [])
  -- The grouping columns are a key (without them, there is one row).
  | .aggregate r gs ms =>
      closeKeys [List.range gs.length]
        (Rel.fdsNode (.aggregate r gs ms) (r.arity cat) 0 (r.keys cat A F K) []
          (r.fds cat A F K) [])
  -- An element can repeat.
  | .unnest r c =>
      closeKeys [] (Rel.fdsNode (.unnest r c) (r.arity cat) 0 (r.keys cat A F K) []
        (r.fds cat A F K) [])

/-- The functional dependencies of a plan's output (`Rel.fdsNode`, one node's
from its inputs'). -/
def Rel.fds (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) : Rel → List (List Nat × Nat)
  | .read t => Rel.fdsNode (.read t) (cat t).arity 0 (K.keys t) [] [] []
  | .values n rows => Rel.fdsNode (.values n rows) 0 0 [] [] [] []
  | .filter r c =>
      Rel.fdsNode (.filter r c) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) []
  | .project r es =>
      Rel.fdsNode (.project r es) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) []
  | .emit r m =>
      Rel.fdsNode (.emit r m) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) []
  | .cross a b =>
      Rel.fdsNode (.cross a b) (a.arity cat) (b.arity cat) (a.keys cat A F K)
        (b.keys cat A F K) (a.fds cat A F K) (b.fds cat A F K)
  | .join a b ty on =>
      Rel.fdsNode (.join a b ty on) (a.arity cat) (b.arity cat) (a.keys cat A F K)
        (b.keys cat A F K) (a.fds cat A F K) (b.fds cat A F K)
  | .fetch r o cnt =>
      Rel.fdsNode (.fetch r o cnt) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) []
  | .unionAll a b =>
      Rel.fdsNode (.unionAll a b) (a.arity cat) (b.arity cat) (a.keys cat A F K)
        (b.keys cat A F K) (a.fds cat A F K) (b.fds cat A F K)
  | .window r part sort fns =>
      Rel.fdsNode (.window r part sort fns) (r.arity cat) 0 (r.keys cat A F K) []
        (r.fds cat A F K) []
  | .semi a b anti on =>
      Rel.fdsNode (.semi a b anti on) (a.arity cat) 0 (a.keys cat A F K) [] (a.fds cat A F K) []
  | .orderBy r ks =>
      Rel.fdsNode (.orderBy r ks) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) []
  | .distinct r =>
      Rel.fdsNode (.distinct r) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) []
  | .aggregate r gs ms =>
      Rel.fdsNode (.aggregate r gs ms) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) []
  | .unnest r c =>
      Rel.fdsNode (.unnest r c) (r.arity cat) 0 (r.keys cat A F K) [] (r.fds cat A F K) []
end

/-! ### Keys in the same pass (#904)

`Rel.keys` reads its inputs' arity and description (`Rel.aeval` without
window keys) at every node, each a walk of the input. `Rel.laneK` carries
the keys next to the lane (`Rel.lane`, `analysis/Sverify/Analysis/Contracts.lean`) in one
bottom-up pass; `Rel.laneK_eq` proves it computes `Rel.keys`, and the
`@[csimp]` lemma makes compiled code use it. -/

/-- One node's keys from its inputs' lanes and keys. -/
def Rel.keysStep (cat : Catalog) (K : TableCond) :
    Rel → Rel.Lane → Rel.Lane → List (List Nat) → List (List Nat) → List (List Nat)
  | .read t, _, _, _, _ => K.keys t
  | .values _ rows, _, _, _, _ => if rows.length ≤ 1 then [[]] else []
  | .filter _ c, _, _, ka, _ =>
      filterKeys c ka
  | .project _ es, l, _, ka, _ =>
      (ka.filter (·.all (· < l.arity))).flatMap
        (variants fun i => copyCols l.arity es i ++ linCols l.arity es l.env i)
  | .emit _ m, _, _, ka, _ => ka.filterMap (emitKey m)
  | .cross _ _, la, _, ka, kb => crossKeys la.arity ka kb
  | .join _ b ty on, la, _, ka, kb =>
      joinEqKeys ty on (joinKeys la.arity on ka kb) ++ rangedKeys (b.ranges cat K) on la.arity ka
  | .fetch _ _ cnt, _, _, ka, _ => (if cnt.any (· ≤ 1) then [[]] else []) ++ ka
  | .unionAll _ _, la, lb, ka, kb => unionKeys la.env lb.env ka kb
  | .window _ part _ fns, l, _, ka, _ =>
      ka.filter (·.all (· < l.arity)) ++ windowKeys part l.arity fns
  | .semi _ _ _ _, _, _, ka, _ | .orderBy _ _, _, _, ka, _ => ka
  | .distinct _, l, _, ka, _ => List.range l.arity :: ka
  | .aggregate _ gs _, _, _, _, _ => [List.range gs.length]
  | .unnest _ _, _, _, _, _ => []

/-- The lane without window keys, and the keys and dependencies of every
subplan, in one pass. -/
def Rel.laneK (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) : Rel → Rel.Lane × List (List Nat) × List (List Nat × Nat)
  | r@(.filter a _) | r@(.project a _) | r@(.emit a _) | r@(.fetch a _ _) | r@(.window a _ _ _)
  | r@(.semi a _ _ _) | r@(.orderBy a _) | r@(.distinct a) | r@(.aggregate a _ _) | r@(.unnest a _) =>
      let p := a.laneK cat A F K
      let fds := Rel.fdsNode r p.1.arity 0 p.2.1 [] p.2.2 []
      (r.laneStep cat A F .none false false (fun _ => 0) p.1 default,
        closeKeys (r.keysStep cat K p.1 default p.2.1 []) fds, fds)
  | r@(.cross a b) | r@(.join a b _ _) | r@(.unionAll a b) =>
      let p := a.laneK cat A F K
      let q := b.laneK cat A F K
      let fds := Rel.fdsNode r p.1.arity q.1.arity p.2.1 q.2.1 p.2.2 q.2.2
      (r.laneStep cat A F .none false false (fun _ => 0) p.1 q.1,
        closeKeys (r.keysStep cat K p.1 q.1 p.2.1 q.2.1) fds, fds)
  | r@(.read t) =>
      let fds := Rel.fdsNode r (cat t).arity 0 (K.keys t) [] [] []
      (r.laneStep cat A F .none false false (fun _ => 0) default default,
        closeKeys (r.keysStep cat K default default [] []) fds, fds)
  | r@(.values _ _) =>
      let fds := Rel.fdsNode r 0 0 [] [] [] []
      (r.laneStep cat A F .none false false (fun _ => 0) default default,
        closeKeys (r.keysStep cat K default default [] []) fds, fds)

/-- **The pass computes the lane, `Rel.keys` and `Rel.fds`.** -/
theorem Rel.laneK_eq (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) :
    r.laneK cat A F K = (r.lane cat A F .none false false (fun _ => 0), r.keys cat A F K, r.fds cat A F K) := by
  induction r with
  | join a b ty on iha ihb =>
    cases ty <;> simp only [Rel.laneK, Rel.lane, iha, ihb, Rel.keysStep, Rel.keys, Rel.fds,
      Rel.lane_eq]
  | _ => simp_all only [Rel.laneK, Rel.lane, Rel.keysStep, Rel.keys, Rel.fds, Rel.lane_eq]

/-- `Rel.keys` by the pass. -/
def Rel.keysLane (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) : List (List Nat) :=
  (r.laneK cat A F K).2.1

/-- `Rel.fds` by the pass. -/
def Rel.fdsLane (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) : List (List Nat × Nat) :=
  (r.laneK cat A F K).2.2

omit [Boxes.Ambient] in
@[csimp] theorem Rel.keys_csimp : @Rel.keys = @Rel.keysLane := by
  funext _ cat A F K r; simp only [Rel.keysLane, Rel.laneK_eq]

omit [Boxes.Ambient] in
@[csimp] theorem Rel.fds_csimp : @Rel.fds = @Rel.fdsLane := by
  funext _ cat A F K r; simp only [Rel.fdsLane, Rel.laneK_eq]

omit [Boxes.Ambient] in
theorem crossRows_key {A B : Relation} {n : Nat} {ka kb : List Nat}
    (hA : ∀ x ∈ A, x.length = n) (hka : ∀ c ∈ ka, c < n)
    (hkA : KeyOn ka A) (hkB : KeyOn kb B) :
    KeyOn (ka ++ kb.map (n + ·)) (crossRows A B) := by
  unfold KeyOn crossRows
  rw [List.pairwise_flatMap]
  constructor
  · intro x hx
    rw [List.pairwise_map]
    refine hkB.imp fun hne heq => hne ?_
    rw [← hA x hx, keyOf_cross (fun c hc => hA x hx ▸ hka c hc),
      keyOf_cross (fun c hc => hA x hx ▸ hka c hc)] at heq
    exact List.append_cancel_left heq
  · refine List.Pairwise.imp_of_mem (fun {x x'} hx hx' hne r hr s hs heq => hne ?_) hkA
    simp only [List.mem_map] at hr hs
    obtain ⟨y, _, rfl⟩ := hr
    obtain ⟨y', _, rfl⟩ := hs
    rw [← hA x hx, keyOf_cross (fun c hc => hA x hx ▸ hka c hc)] at heq
    rw [hA x hx, ← hA x' hx', keyOf_cross (fun c hc => hA x' hx' ▸ hka c hc)] at heq
    exact (List.append_inj heq (by simp [keyOf])).1

/-- If `on` determines a key of the right side, each left row has at most one
partner, so left keys survive the join. -/
theorem join_key {A B : Relation} {n : Nat} {on : Expr} {ka kb : List Nat}
    (hA : ∀ x ∈ A, x.length = n) (hka : ∀ c ∈ ka, c < n) (hkA : KeyOn ka A)
    (hkB : KeyOn kb B) (hd : determines on n kb = true) :
    KeyOn ka (A.flatMap fun x => ((B.map (x ++ ·)).filter fun row => (on.eval row).isTrue)) := by
  unfold KeyOn
  rw [List.pairwise_flatMap]
  constructor
  · intro x hx
    rw [List.pairwise_filter, List.pairwise_map]
    exact hkB.imp fun hne ht ht' _ => hne (determines_sound hd (hA x hx) ht ht')
  · refine List.Pairwise.imp_of_mem (fun {x x'} hx hx' hne r hr s hs heq => hne ?_) hkA
    simp only [List.mem_filter, List.mem_map] at hr hs
    obtain ⟨⟨y, _, rfl⟩, _⟩ := hr
    obtain ⟨⟨y', _, rfl⟩, _⟩ := hs
    rwa [keyOf_append_left (fun c hc => hA x hx ▸ hka c hc),
      keyOf_append_left (fun c hc => hA x' hx' ▸ hka c hc)] at heq

theorem left_join_key {A B : Relation} {n m : Nat} {on : Expr} {ka kb : List Nat}
    (hA : ∀ x ∈ A, x.length = n) (hka : ∀ c ∈ ka, c < n) (hkA : KeyOn ka A)
    (hkB : KeyOn kb B) (hd : determines on n kb = true) :
    KeyOn ka (A.flatMap (leftJoinRow on m B)) := by
  unfold KeyOn
  rw [List.pairwise_flatMap]
  have hprefix : ∀ x ∈ A, ∀ r ∈ leftJoinRow on m B x, keyOf ka r = keyOf ka x := by
    intro x hx r hr
    unfold leftJoinRow at hr
    simp only [] at hr
    split at hr
    · simp only [List.mem_singleton] at hr; subst hr
      exact keyOf_append_left fun c hc => hA x hx ▸ hka c hc
    · simp only [List.mem_filter, List.mem_map] at hr
      obtain ⟨⟨y, _, rfl⟩, _⟩ := hr
      exact keyOf_append_left fun c hc => hA x hx ▸ hka c hc
  constructor
  · intro x hx
    unfold leftJoinRow
    simp only []
    split
    · exact List.pairwise_singleton _ _
    · rw [List.pairwise_filter, List.pairwise_map]
      exact hkB.imp fun hne ht ht' _ => hne (determines_sound hd (hA x hx) ht ht')
  · refine List.Pairwise.imp_of_mem (fun {x x'} hx hx' hne r hr s hs heq => hne ?_) hkA
    rwa [hprefix x hx r hr, hprefix x' hx' s hs] at heq

omit [Boxes.Ambient] in
/-- Join outputs come in one block per left row `x`, each row extending `x`:
a left key plus a key within each block is a key. -/
theorem flatMap_key {A : Relation} {ka kR : List Nat} {f : Row → Relation} (hkA : KeyOn ka A)
    (hpre : ∀ x ∈ A, ∀ r ∈ f x, keyOf ka r = keyOf ka x)
    (hblock : ∀ x ∈ A, (f x).Pairwise fun r s => keyOf kR r ≠ keyOf kR s) :
    KeyOn (ka ++ kR) (A.flatMap f) := by
  unfold KeyOn
  rw [List.pairwise_flatMap]
  have hsplit : ∀ r, keyOf (ka ++ kR) r = keyOf ka r ++ keyOf kR r := fun r => by simp [keyOf]
  constructor
  · intro x hx
    refine (hblock x hx).imp_of_mem fun hr hs hne heq => hne ?_
    rw [hsplit, hsplit, hpre x hx _ hr, hpre x hx _ hs] at heq
    exact List.append_cancel_left heq
  · refine List.Pairwise.imp_of_mem (fun {x x'} hx hx' hne r hr s hs heq => hne ?_) hkA
    rw [hsplit, hsplit] at heq
    have := (List.append_inj heq (by simp [keyOf])).1
    rwa [hpre x hx r hr, hpre x' hx' s hs] at this

/-- The partners of one left row differ on the right key's columns that the
condition doesn't tie to the left row. A key of the right side on the rows
that partner the left row is enough (`match_block`, `match_block_right`). -/
theorem match_block_partners {B : Relation} {n : Nat} {on : Expr} {kb : List Nat} {x : Row}
    (hx : x.length = n) (hkB : KeyOn kb (B.filter fun y => (on.eval (x ++ y)).isTrue)) :
    ((B.map (x ++ ·)).filter fun row => (on.eval row).isTrue).Pairwise fun r s =>
      keyOf ((kb.filter fun c => !determinedCol on n c).map (n + ·)) r ≠
        keyOf ((kb.filter fun c => !determinedCol on n c).map (n + ·)) s := by
  rw [List.pairwise_filter, List.pairwise_map]
  unfold KeyOn at hkB
  rw [List.pairwise_filter] at hkB
  refine hkB.imp fun {y y'} h ht ht' heq => h ht ht' ?_
  subst hx
  rw [keyOf_shift, keyOf_shift] at heq
  have hD := determines_sound (on := on) (kb := kb.filter (determinedCol on x.length))
    (by simp only [determines, List.all_eq_true, List.mem_filter]; exact fun c hc => hc.2) rfl ht ht'
  simp only [keyOf, List.map_inj_left, List.mem_filter, Bool.not_eq_true'] at heq hD ⊢
  intro c hc
  cases h : determinedCol on x.length c
  · exact heq c ⟨hc, h⟩
  · exact hD c ⟨hc, h⟩

theorem match_block {B : Relation} {n : Nat} {on : Expr} {kb : List Nat} {x : Row}
    (hx : x.length = n) (hkB : KeyOn kb B) :
    ((B.map (x ++ ·)).filter fun row => (on.eval row).isTrue).Pairwise fun r s =>
      keyOf ((kb.filter fun c => !determinedCol on n c).map (n + ·)) r ≠
        keyOf ((kb.filter fun c => !determinedCol on n c).map (n + ·)) s :=
  match_block_partners hx (hkB.sublist List.filter_sublist)

omit [Boxes.Ambient] in
theorem filter_sublist_filter {α : Type} {P Q : α → Bool} (l : List α)
    (h : ∀ y, P y = true → Q y = true) : (l.filter P).Sublist (l.filter Q) := by
  have : l.filter P = (l.filter Q).filter P := by
    rw [List.filter_filter]
    refine List.filter_congr fun y _ => ?_
    cases hP : P y
    · simp
    · simp [h y hP]
  rw [this]; exact List.filter_sublist

/-- `match_block` for a key of `joinKeys`: one of the right side's keys, or
one of it filtered by the condition's right-only conjuncts (#3193). -/
theorem match_block_right {B : Relation} {n : Nat} {on : Expr} {ks : List (List Nat)}
    {kb : List Nat} {x : Row} (hx : x.length = n) (hk : ∀ k ∈ ks, KeyOn k B)
    (hkb : kb ∈ rightFilterKeys n on ks) :
    ((B.map (x ++ ·)).filter fun row => (on.eval row).isTrue).Pairwise fun r s =>
      keyOf ((kb.filter fun c => !determinedCol on n c).map (n + ·)) r ≠
        keyOf ((kb.filter fun c => !determinedCol on n c).map (n + ·)) s :=
  match_block_partners hx
    ((foldl_filterKeys_sound _ hk kb hkb).sublist
      (filter_sublist_filter _ fun y hy => by simpa using rightConjuncts_true hx hy))

theorem mem_windowRows_ext {part : List Nat} {fns : List WinFn} :
    ∀ {pre l : List Row} {row : Row}, row ∈ windowRows part fns pre l →
      ∃ b₀ x a, l = b₀ ++ x :: a ∧ row = x ++ fns.map (·.value part (pre ++ b₀) a x)
  | _, [], _, h => by simp [windowRows] at h
  | pre, y :: l, row, h => by
      simp only [windowRows, List.mem_cons] at h
      rcases h with rfl | h
      · exact ⟨[], y, l, rfl, by simp⟩
      · obtain ⟨b₀, x, a, rfl, rfl⟩ := mem_windowRows_ext h
        exact ⟨y :: b₀, x, a, rfl, by simp⟩

omit [Boxes.Ambient] in
theorem keyOf_window {part : List Nat} {fns : List WinFn} {n t : Nat} {x : Row}
    {g : WinFn → Value} (hx : x.length = n) (hpart : ∀ i ∈ part, i < n)
    (ht : fns[t]? = some WinFn.rowNumber) :
    keyOf (part ++ [n + t]) (x ++ fns.map g) = keyOf part x ++ [(g .rowNumber).canonV] := by
  have hsplit : keyOf (part ++ [n + t]) (x ++ fns.map g) =
      keyOf part (x ++ fns.map g) ++ [((x ++ fns.map g).getD (n + t) .null).canonV] := by simp [keyOf]
  rw [hsplit, keyOf_append_left (fun c hc => hx ▸ hpart c hc), ← hx, getD_append_right']
  simp [List.getD_eq_getElem?_getD, List.getElem?_map, ht]

/-- Row numbers differ within a partition. -/
theorem windowRows_rowNumber_key {part : List Nat} {fns : List WinFn} {n t : Nat}
    (hpart : ∀ i ∈ part, i < n) (ht : fns[t]? = some WinFn.rowNumber) :
    ∀ {pre l : List Row}, (∀ x ∈ l, x.length = n) →
      KeyOn (part ++ [n + t]) (windowRows part fns pre l)
  | _, [], _ => List.Pairwise.nil
  | pre, x :: l, hl => by
      unfold KeyOn
      simp only [windowRows]
      rw [List.pairwise_cons]
      refine ⟨fun s hs heq => ?_, windowRows_rowNumber_key hpart ht fun y hy => hl y (by simp [hy])⟩
      obtain ⟨b₀, y, a, rfl, rfl⟩ := mem_windowRows_ext hs
      rw [keyOf_window (hl x (by simp)) hpart ht, keyOf_window (hl y (by simp)) hpart ht] at heq
      obtain ⟨hpk, hrn⟩ := List.append_inj heq (by simp [keyOf])
      have hsame : samePart part y = samePart part x := by
        funext z
        simp only [samePart, keyOf] at hpk ⊢
        rw [hpk]
      simp only [WinFn.value, WinFn.valueIn, hsame, List.filter_append, List.filter_cons_of_pos (samePart_refl part x),
        List.filter_nil, List.cons.injEq, Value.int.injEq, List.length_append, List.length_cons,
        List.length_nil, and_true, Value.canonV] at hrn
      omega

omit [Boxes.Ambient] in
/-- All the columns of a row are the row, canonical. -/
theorem keyOf_range {x : Row} {n : Nat} (h : x.length = n) : keyOf (List.range n) x = x.canon := by
  subst h
  unfold keyOf Row.canon
  apply List.ext_getElem (by simp)
  intro i h₁ _
  simp only [List.length_map, List.length_range] at h₁
  simp [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem h₁]

omit [Boxes.Ambient] in
theorem keyOf_range_append {k rest : Row} : keyOf (List.range k.length) (k ++ rest) = k.canon := by
  unfold keyOf Row.canon
  apply List.ext_getElem (by simp)
  intro i h₁ _
  simp only [List.length_map, List.length_range] at h₁
  simp [List.getD_eq_getElem?_getD, List.getElem?_append_left h₁, List.getElem?_eq_getElem h₁]

theorem aggregateEval_key (gs : List Expr) (ms : List Measure) (rows : Relation) :
    KeyOn (List.range gs.length) (aggregateEval gs ms rows) := by
  unfold aggregateEval KeyOn
  split
  · simp
  · rw [List.pairwise_map]
    refine (canonReps_pairwise Row.leRaw_rawOrder _).imp_of_mem fun hx hy hne => ?_
    obtain ⟨x, _, rfl⟩ := List.mem_map.mp (canonReps_sub hx)
    obtain ⟨y, _, rfl⟩ := List.mem_map.mp (canonReps_sub hy)
    have hlx : (groupKey gs x).length = gs.length := by simp [groupKey]
    have hly : (groupKey gs y).length = gs.length := by simp [groupKey]
    rw [← hlx, keyOf_range_append]
    rw [hlx, ← hly, keyOf_range_append]
    exact hne

omit [Boxes.Ambient] in
/-- A key holds on any list of distinct rows drawn from the rows. -/
theorem KeyOn.of_subset {k : List Nat} {rows l : Relation} (h : KeyOn k rows)
    (hsub : ∀ x ∈ l, x ∈ rows) (hl : l.Nodup) : KeyOn k l :=
  (List.nodup_iff_pairwise_ne.mp hl).imp_of_mem fun hx hy hne heq =>
    hne (h.eq_of_keyOf (hsub _ hx) (hsub _ hy) heq)

omit [Boxes.Ambient] in
theorem pairwise_of_length_le_one {α : Type} {l : List α} (R : α → α → Prop)
    (h : l.length ≤ 1) : l.Pairwise R := by
  rcases l with _ | ⟨a, _ | ⟨b, t⟩⟩
  · exact List.Pairwise.nil
  · exact List.pairwise_singleton _ _
  · simp at h

omit [Boxes.Ambient] in
/-- A key of the rows `A` stays a key of what each of them expands to, when
each expands to at most one row that keeps the key's columns. -/
theorem flatMap_key_le_one {A : Relation} {ka : List Nat} {f : Row → Relation}
    (hkA : KeyOn ka A) (hpre : ∀ x ∈ A, ∀ r ∈ f x, keyOf ka r = keyOf ka x)
    (hlen : ∀ x ∈ A, (f x).length ≤ 1) : KeyOn ka (A.flatMap f) := by
  have := flatMap_key (kR := []) hkA hpre fun x hx => pairwise_of_length_le_one _ (hlen x hx)
  simpa using this

omit [Boxes.Ambient] in
/-- What `rangeJoin` finds in the condition. -/
theorem rangeJoin_spec {on : Expr} {n : Nat} {c : RangeCond} (h : rangeJoin on n c = true) :
    determines on n c.part = true ∧ ∃ x : Expr, x.refsLt n ∧
      Expr.un .not (.bin .lt x (.field (n + c.lo))) ∈ on.conjuncts ∧
      (Expr.bin .lt x (.field (n + c.hi)) ∈ on.conjuncts ∨
        Expr.bin .or (.un .isNull (.field (n + c.hi))) (.bin .lt x (.field (n + c.hi))) ∈
          on.conjuncts) := by
  simp only [rangeJoin, Bool.and_eq_true, List.any_eq_true] at h
  obtain ⟨hd, e₁, he₁, h1⟩ := h
  refine ⟨hd, ?_⟩
  cases hl : lowerBound? n e₁ with
  | none => simp [hl] at h1
  | some jx =>
    obtain ⟨j, x⟩ := jx
    obtain ⟨he, hx⟩ := lowerBound?_spec hl
    simp only [hl, Bool.and_eq_true, beq_iff_eq, List.any_eq_true, Bool.or_eq_true] at h1
    obtain ⟨hj, e₂, he₂, h2⟩ := h1
    subst hj
    subst he
    refine ⟨x, hx, he₁, ?_⟩
    rcases h2 with h2 | h2
    · exact .inl (h2 ▸ he₂)
    · exact .inr (h2 ▸ he₂)

theorem lt_chain_dec (s₁ s₂ s₃ : Nat) (u₁ u₂ u₃ : Int)
    (A : BinFn.apply .lt (.dec s₃ u₃) (.dec s₁ u₁) = .bool false)
    (B : BinFn.apply .lt (.dec s₃ u₃) (.dec s₂ u₂) = .bool true)
    (C : BinFn.apply .lt (.dec s₁ u₁) (.dec s₂ u₂) = .bool false) : False := by
  simp only [BinFn.apply, Value.numPair] at A B C
  by_cases h13 : s₃ = s₁ <;> by_cases h23 : s₃ = s₂ <;> by_cases h12 : s₁ = s₂ <;>
    simp_all <;> omega

/-- The ordered numbers `<` compares through their integers cannot make `x < hi`, `lo ≤ x` and
`hi ≤ lo` all hold. -/
theorem lt_chain_false {px lo hi : Value} (hlo : lo.IsOrd) (hhi : hi.IsOrd)
    (A : BinFn.apply .lt px lo = .bool false) (B : BinFn.apply .lt px hi = .bool true)
    (C : BinFn.apply .lt lo hi = .bool false) : False := by
  cases lo <;> cases hi <;> cases px <;>
    first
    | exact lt_chain_dec _ _ _ _ _ _ A B C
    | simp_all [Value.IsOrd, BinFn.apply, Value.numPair, decide_eq_false_iff_not, Int.not_lt] <;>
        omega

theorem range_lt_null (a : Value) : BinFn.apply .lt a .null = .null := by
  cases a <;> rfl

theorem eq_false_of_not_isTrue {v : Value} (h : (UnFn.apply .not v).isTrue = true) : v = .bool false := by
  cases v <;> simp_all [UnFn.apply, Value.isTrue]
  rename_i b; cases b <;> simp_all

omit [Boxes.Ambient] in
theorem eq_true_of_isTrue {v : Value} (h : v.isTrue = true) : v = .bool true := by
  cases v <;> simp_all [Value.isTrue]
  rename_i b; cases b <;> simp_all

theorem eq_null_of_isNull {v : Value} (h : (UnFn.apply .isNull v).isTrue = true) : v = .null := by
  cases v <;> simp_all [UnFn.apply, Value.isTrue]

/-- **A left row has at most one partner among rows kept apart by a range.** -/
theorem partners_le_one_range {B : Relation} {n : Nat} {on : Expr} {c : RangeCond} {x : Row}
    (hx : x.length = n) (hB : RangeOn c B) (hj : rangeJoin on n c = true) :
    ((B.map (x ++ ·)).filter fun row => (on.eval row).isTrue).length ≤ 1 := by
  subst hx
  obtain ⟨hd, p, hp, h1, h2⟩ := rangeJoin_spec hj
  apply length_le_one_of_pairwise_false
  rw [List.pairwise_filter, List.pairwise_map]
  refine hB.2.imp_of_mem fun {y y'} hy hy' hpair ht ht' => ?_
  have hk := determines_sound hd rfl ht ht'
  -- What a true condition says of a partner `z`: `lo ≤ p` and `p < hi`.
  have lo_le : ∀ z, (on.eval (x ++ z)).isTrue = true →
      BinFn.apply .lt (p.eval x) (z.getD c.lo .null) = .bool false := by
    intro z ht
    have h := Expr.conjuncts_sound _ ht _ h1
    simp only [Expr.eval] at h
    have := eq_false_of_not_isTrue h
    rwa [Expr.eval_append z hp rfl, getD_append_right' ..] at this
  have lt_hi : ∀ z, (on.eval (x ++ z)).isTrue = true → z.getD c.hi .null ≠ .null →
      BinFn.apply .lt (p.eval x) (z.getD c.hi .null) = .bool true := by
    intro z ht hn
    rcases h2 with h2 | h2
    · have h := Expr.conjuncts_sound _ ht _ h2
      simp only [Expr.eval] at h
      have := eq_true_of_isTrue h
      rwa [Expr.eval_append z hp rfl, getD_append_right' ..] at this
    · have h := Expr.conjuncts_sound _ ht _ h2
      simp only [Expr.eval, BinFn.apply, isTrue_or3] at h
      rcases Bool.or_eq_true_iff.mp h with h | h
      · exact absurd (by rw [getD_append_right' ..] at h; exact eq_null_of_isNull h) hn
      · have := eq_true_of_isTrue h
        rwa [Expr.eval_append z hp rfl, getD_append_right' ..] at this
  have key : ∀ u v, u ∈ B → v ∈ B → (on.eval (x ++ u)).isTrue = true →
      (on.eval (x ++ v)).isTrue = true → c.Before u v → False := by
    intro u v hu hv htu htv hb
    have hn : u.getD c.hi .null ≠ .null := fun h => by
      simp only [RangeCond.Before, h, range_lt_null] at hb
      cases hb
    obtain ⟨hlo, _⟩ := hB.1 v hv
    obtain ⟨_, hhi⟩ := (hB.1 u hu)
    rcases hhi with h | ⟨hhi, _⟩
    · exact hn h
    · exact lt_chain_false hlo hhi (lo_le v htv) (lt_hi u htu hn) hb
  rcases hpair hk with hb | hb
  · exact key y y' hy hy' ht ht' hb
  · exact key y' y hy' hy ht' ht hb

/-- Every row of an allowed result has the plan's arity. -/
theorem Rel.allowed_arity {cat : Catalog} (hcat : cat.WF) {r : Rel} (hwf : r.WF cat)
    {out : Relation} (h : r.Allowed cat out) : ∀ row ∈ out, row.length = r.arity cat :=
  Rel.AllowedI.arity hcat hwf h.toI

/-- An aggregate's group columns are a key of every allowed output. -/
theorem aggAllowed_key {gs : List Expr} {ms : List Measure} {rows out : Relation}
    (h : aggAllowed gs ms rows out) : KeyOn (List.range gs.length) out := by
  unfold aggAllowed at h
  split at h
  · obtain ⟨_, rfl, _⟩ := h; exact List.pairwise_singleton _ _
  · have hmap : ∀ {ks : List Row} {out : Relation}, (∀ k ∈ ks, k.length = gs.length) →
        Forall2 (fun k row => ∃ vs, row = k ++ vs ∧
          Forall2 (fun m v => m.Allowed (groupRows gs rows k) v) ms vs) ks out →
        out.map (keyOf (List.range gs.length)) = ks.map Row.canon := by
      intro ks out hl h
      induction h with
      | nil => rfl
      | cons hk _ ih =>
        obtain ⟨vs, rfl, _⟩ := hk
        have hlk := hl _ (List.mem_cons_self ..)
        rw [List.map_cons, List.map_cons, ih fun k hk => hl k (List.mem_cons_of_mem _ hk)]
        simp only [List.cons.injEq, and_true]
        rw [← hlk]; exact keyOf_range_append
    obtain ⟨ks, hks, h⟩ := h
    have hl : ∀ k ∈ ks, k.length = gs.length := fun k hk => by
      obtain ⟨_, hy, he⟩ := hks.class_mem hk
      obtain ⟨x, _, rfl⟩ := List.mem_map.mp hy
      rw [Row.length_of_canon he]; simp [groupKey]
    unfold KeyOn
    rw [← List.pairwise_map, hmap hl h, List.pairwise_map]
    exact hks.1

/-- Each row of an allowed aggregate with groups agrees with an input row on every
plain grouping column, at its group position, up to `canonV`. -/
theorem aggAllowed_source {gs : List Expr} {ms : List Measure} {rows out : Relation}
    (hg : gs.isEmpty = false) (h : aggAllowed gs ms rows out) :
    ∀ o ∈ out, ∃ x ∈ rows, ∀ {c q : Nat}, gs[q]? = some (.field c) →
      (o.getD q .null).canonV = (x.getD c .null).canonV := by
  unfold aggAllowed at h
  simp only [hg, Bool.false_eq_true, ↓reduceIte] at h
  obtain ⟨ks, hks, hf⟩ := h
  intro o ho
  obtain ⟨k, hk, vs, rfl, -⟩ := hf.mem_right ho
  obtain ⟨g, hg', he⟩ := hks.class_mem hk
  obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hg'
  refine ⟨x, hx, fun {c q} hq => ?_⟩
  have hql : q < gs.length := by
    rcases (List.getElem?_eq_some_iff.mp hq) with ⟨hl, _⟩; exact hl
  have hlen : k.length = gs.length := by
    simpa [groupKey] using Row.length_of_canon he
  rw [getD_append_left' (hlen ▸ hql), getD_canonV_of_canon he q]
  simp [groupKey, List.getD_eq_getElem?_getD, List.getElem?_map, hq, Expr.eval]

/-- **Derived range conditions hold on every allowed result.** -/
theorem Rel.ranges_sound_allowed {cat : Catalog} (hcat : cat.WF) {K : TableCond} (hK : K.Hold cat) :
    ∀ {r : Rel}, r.WF cat → ∀ c ∈ r.ranges cat K, ∀ {out : Relation},
      r.Allowed cat out → RangeOn c out
  | .read t, _, c, hc, _, h => (hK.ranges t c hc).perm h
  | .filter r _, hwf, c, hc, _, ⟨i, hi, rfl⟩ =>
      (Rel.ranges_sound_allowed hcat hK hwf.1 c hc hi).sublist List.filter_sublist
  | .orderBy r _, hwf, c, hc, _, ⟨i, hi, h, _⟩ =>
      (Rel.ranges_sound_allowed hcat hK hwf.1 c hc hi).perm h
  | .project r es, hwf, c, hc, _, ⟨i, hi, rfl⟩ => by
      simp only [Rel.ranges, List.mem_filter, List.all_eq_true, decide_eq_true_eq] at hc
      obtain ⟨hc, hr⟩ := hc
      exact (Rel.ranges_sound_allowed hcat hK hwf.1 c hc hi).append
        (f := fun row => row ++ es.map (·.eval row)) (fun x _ => ⟨_, rfl⟩)
        (fun x hx j hj => (allowed_arity hcat hwf.1 hi x hx) ▸ hr j hj)
  | .emit r m, hwf, c, hc, _, ⟨i, hi, rfl⟩ => by
      simp only [Rel.ranges, List.mem_filterMap] at hc
      obtain ⟨c₀, hc₀, he⟩ := hc
      exact (Rel.ranges_sound_allowed hcat hK hwf.1 c₀ hc₀ hi).emit he
  | .values .., _, c, hc, _, _ | .cross .., _, c, hc, _, _ | .join .., _, c, hc, _, _
  | .fetch .., _, c, hc, _, _ | .unionAll .., _, c, hc, _, _ | .window .., _, c, hc, _, _
  | .semi .., _, c, hc, _, _ | .distinct .., _, c, hc, _, _ | .aggregate .., _, c, hc, _, _
  | .unnest .., _, c, hc, _, _ => by simp [Rel.ranges] at hc

/-- **Derived keys and dependencies hold on every allowed result.** One induction
gives both: a node's keys read its dependencies (`closeKeys`), and its
dependencies its inputs' keys (ruling 196, P5). -/
theorem Rel.keysFds_sound_allowed {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) :
    ∀ {r : Rel}, r.WF cat → ∀ {out : Relation}, r.Allowed cat out →
      (∀ k ∈ r.keys cat A F K, KeyOn k out) ∧ FDsOn (r.fds cat A F K) out
  | .read t, _, _, h => by
      simp only [Rel.keys, Rel.fds]
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        exact keyFds_sound fun k hk => (hK.keys t k hk).perm h.symm fun h => Ne.symm h
      exact (hK.keys t k hk).perm h.symm fun h => Ne.symm h
  | .values _ rows, _, _, h => by
      simp only [Rel.keys, Rel.fds]
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        exact FDsOn.nil
      split at hk
      · simp only [List.mem_singleton] at hk
        subst hk
        exact KeyOn.of_length_le_one (h.length_eq ▸ ‹_›)
      · simp at hk
  | .filter r c, hwf, _, ⟨i, hi, rfl⟩ => by
      simp only [Rel.keys, Rel.fds]
      have ih := keysFds_sound_allowed hcat hA hF hK (r := r) hwf.1 hi
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        exact (ih.2.of_subset fun x hx => (List.mem_filter.mp hx).1).append
          (eqFds_sound fun x hx => (List.mem_filter.mp hx).2)
      exact filterKeys_sound (fun k₀ hk₀ => (keysFds_sound_allowed hcat hA hF hK hwf.1 hi).1 k₀ hk₀) k hk
  | .project r es, hwf, _, ⟨i, hi, rfl⟩ => by
      simp only [Rel.keys, Rel.fds]
      have ih := keysFds_sound_allowed hcat hA hF hK (r := r) hwf.1 hi
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        exact ((FDsOn.append_left (fun o ho => by
            obtain ⟨x, hx, rfl⟩ := List.mem_map.mp ho
            exact ⟨x, hx, _, rfl, allowed_arity hcat hwf.1 hi x hx⟩) ih.2).append
          (copyFds_sound (allowed_arity hcat hwf.1 hi))).append
          (copiedFds_sound (allowed_arity hcat hwf.1 hi) ih.2)
      simp only [List.mem_flatMap, List.mem_filter, List.all_eq_true,
        decide_eq_true_eq] at hk
      obtain ⟨k₀, ⟨hk₀, hr⟩, hv⟩ := hk
      have := (keysFds_sound_allowed hcat hA hF hK hwf.1 hi).1 k₀ hk₀
      unfold KeyOn at *
      rw [List.pairwise_map]
      refine this.imp_of_mem fun {x y} hx hy hne heq => hne ?_
      refine variants_inj (fun c hc p hp he => ?_) hv heq
      rcases List.mem_append.mp hp with hp | hp
      · rwa [copyCols_getD (allowed_arity hcat hwf.1 hi _ hx) (hr c hc) hp,
          copyCols_getD (allowed_arity hcat hwf.1 hi _ hy) (hr c hc) hp] at he
      · exact linCols_inj (allowed_arity hcat hwf.1 hi _ hx)
          (allowed_arity hcat hwf.1 hi _ hy)
          (aeval_sound_allowed hcat hA hF hwf.1 hi _ hx)
          (aeval_sound_allowed hcat hA hF hwf.1 hi _ hy) hp he
  | .emit r m, hwf, _, ⟨i, hi, rfl⟩ => by
      simp only [Rel.keys, Rel.fds]
      have ih := keysFds_sound_allowed hcat hA hF hK (r := r) hwf.1 hi
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        exact FDsOn.emit ih.2
      simp only [List.mem_filterMap] at hk
      obtain ⟨k₀, hk₀, he⟩ := hk
      have := (keysFds_sound_allowed hcat hA hF hK hwf.1 hi).1 k₀ hk₀
      unfold KeyOn at *
      rw [List.pairwise_map]
      refine this.imp fun hne heq => hne ?_
      rwa [emitKey_keyOf he, emitKey_keyOf he] at heq
  | .cross a b, hwf, _, ⟨x, y, hx, hy, h⟩ => by
      simp only [Rel.keys, Rel.fds]
      have iha := keysFds_sound_allowed hcat hA hF hK (r := a) hwf.1 hx
      have ihb := keysFds_sound_allowed hcat hA hF hK (r := b) hwf.2 hy
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        refine normFds_sound (FDsOn.of_subset (fun o ho => h.subset ho) ?_)
        exact (FDsOn.append_left (fun o ho => by
            obtain ⟨u, hu, v, _, rfl⟩ := mem_crossRows.mp ho
            exact ⟨u, hu, v, rfl, allowed_arity hcat hwf.1 hx u hu⟩)
            (iha.2.append (keyFds_sound iha.1))).append
          (FDsOn.append_right (fun o ho => by
            obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp ho
            exact ⟨u, v, hv, rfl, allowed_arity hcat hwf.1 hx u hu⟩)
            (ihb.2.append (keyFds_sound ihb.1)))
      simp only [crossKeys, List.mem_flatMap, List.mem_filter, List.all_eq_true,
        decide_eq_true_eq, List.mem_map] at hk
      obtain ⟨ka, ⟨hka, hkr⟩, kb, hkb, rfl⟩ := hk
      exact (crossRows_key (allowed_arity hcat hwf.1 hx) hkr
        ((keysFds_sound_allowed hcat hA hF hK hwf.1 hx).1 ka hka)
        ((keysFds_sound_allowed hcat hA hF hK hwf.2 hy).1 kb hkb)).perm h.symm fun h => Ne.symm h
  | .join a b .inner on, hwf, _, ⟨x, y, hx, hy, h⟩ => by
      simp only [Rel.keys, Rel.fds]
      have iha := keysFds_sound_allowed hcat hA hF hK (r := a) hwf.1 hx
      have ihb := keysFds_sound_allowed hcat hA hF hK (r := b) hwf.2.1 hy
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        refine normFds_sound (FDsOn.of_subset (fun o ho => h.subset ho) ?_)
        refine FDsOn.append (FDsOn.of_subset (fun o ho => (List.mem_filter.mp ho).1) ?_)
          (eqFds_sound fun o ho => (List.mem_filter.mp ho).2)
        exact (FDsOn.append_left (fun o ho => by
            obtain ⟨u, hu, v, _, rfl⟩ := mem_crossRows.mp ho
            exact ⟨u, hu, v, rfl, allowed_arity hcat hwf.1 hx u hu⟩)
            (iha.2.append (keyFds_sound iha.1))).append
          (FDsOn.append_right (fun o ho => by
            obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp ho
            exact ⟨u, v, hv, rfl, allowed_arity hcat hwf.1 hx u hu⟩)
            (ihb.2.append (keyFds_sound ihb.1)))
      simp only [List.mem_append] at hk
      rcases hk with hk | hk
      case inr =>
        unfold rangedKeys at hk
        split at hk
        · rename_i hr
          simp only [List.mem_filter, List.all_eq_true, decide_eq_true_eq] at hk
          obtain ⟨hka, hkr⟩ := hk
          obtain ⟨c, hc, hj⟩ := List.any_eq_true.1 hr
          have hB := Rel.ranges_sound_allowed hcat hK hwf.2.1 c hc hy
          have hA' := allowed_arity hcat hwf.1 hx
          refine List.Pairwise.perm ?_ h.symm fun h => Ne.symm h
          show KeyOn _ _
          simp only [crossRows, List.filter_flatMap]
          exact flatMap_key_le_one ((keysFds_sound_allowed hcat hA hF hK hwf.1 hx).1 k hka)
            (fun u hu r hr => by
              simp only [List.mem_filter, List.mem_map] at hr
              obtain ⟨⟨v, _, rfl⟩, _⟩ := hr
              exact keyOf_append_left fun c hc => hA' u hu ▸ hkr c hc)
            (fun u hu => partners_le_one_range (hA' u hu) hB hj)
        · simp at hk
      simp only [joinEqKeys, mem_dedup, List.mem_flatMap] at hk
      obtain ⟨k₁, hk₁, hv⟩ := hk
      refine KeyOn.eqVariants ?_ (fun u hu => by
        have := h.subset hu
        simp only [List.mem_filter] at this; exact this.2) hv
      simp only [joinKeys, List.mem_flatMap, List.mem_filter, List.all_eq_true,
        decide_eq_true_eq, List.mem_map] at hk₁
      obtain ⟨ka, ⟨hka, hkr⟩, kb, hkb, rfl⟩ := hk₁
      have hA' := allowed_arity hcat hwf.1 hx
      refine List.Pairwise.perm ?_ h.symm fun h => Ne.symm h
      show KeyOn _ _
      simp only [crossRows, List.filter_flatMap]
      exact flatMap_key ((keysFds_sound_allowed hcat hA hF hK hwf.1 hx).1 ka hka)
        (fun u hu r hr => by
          simp only [List.mem_filter, List.mem_map] at hr
          obtain ⟨⟨v, _, rfl⟩, _⟩ := hr
          exact keyOf_append_left fun c hc => hA' u hu ▸ hkr c hc)
        (fun u hu => match_block_right (hA' u hu) (keysFds_sound_allowed hcat hA hF hK hwf.2.1 hy).1 hkb)
  | .join a b .left on, hwf, _, ⟨x, y, hx, hy, h⟩ => by
      simp only [Rel.keys, Rel.fds]
      have iha := keysFds_sound_allowed hcat hA hF hK (r := a) hwf.1 hx
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        refine normFds_sound (FDsOn.of_subset (fun o ho => h.subset ho) ?_)
        refine FDsOn.append_left (fun o ho => ?_) (iha.2.append (keyFds_sound iha.1))
        obtain ⟨u, hu, ho⟩ := List.mem_flatMap.mp ho
        refine ⟨u, hu, ?_⟩
        unfold leftJoinRow at ho
        simp only [] at ho
        split at ho
        · exact ⟨_, List.mem_singleton.mp ho, allowed_arity hcat hwf.1 hx u hu⟩
        · obtain ⟨⟨v, _, rfl⟩, _⟩ := by simpa only [List.mem_filter, List.mem_map] using ho
          exact ⟨v, rfl, allowed_arity hcat hwf.1 hx u hu⟩
      simp only [List.mem_append] at hk
      rcases hk with hk | hk
      case inr =>
        unfold rangedKeys at hk
        split at hk
        · rename_i hr
          simp only [List.mem_filter, List.all_eq_true, decide_eq_true_eq] at hk
          obtain ⟨hka, hkr⟩ := hk
          obtain ⟨c, hc, hj⟩ := List.any_eq_true.1 hr
          have hB := Rel.ranges_sound_allowed hcat hK hwf.2.1 c hc hy
          have hA' := allowed_arity hcat hwf.1 hx
          refine List.Pairwise.perm ?_ h.symm fun h => Ne.symm h
          show KeyOn _ _
          refine flatMap_key_le_one ((keysFds_sound_allowed hcat hA hF hK hwf.1 hx).1 k hka)
            (fun u hu r hr => ?_) (fun u hu => ?_)
          · unfold leftJoinRow at hr
            simp only [] at hr
            split at hr
            · simp only [List.mem_singleton] at hr; subst hr
              exact keyOf_append_left fun c hc => hA' u hu ▸ hkr c hc
            · simp only [List.mem_filter, List.mem_map] at hr
              obtain ⟨⟨v, _, rfl⟩, _⟩ := hr
              exact keyOf_append_left fun c hc => hA' u hu ▸ hkr c hc
          · unfold leftJoinRow
            simp only []
            split
            · simp
            · exact partners_le_one_range (hA' u hu) hB hj
        · simp at hk
      simp only [joinEqKeys, joinKeys, List.mem_flatMap, List.mem_filter, List.all_eq_true,
        decide_eq_true_eq, List.mem_map] at hk
      obtain ⟨ka, ⟨hka, hkr⟩, kb, hkb, rfl⟩ := hk
      have hA' := allowed_arity hcat hwf.1 hx
      refine List.Pairwise.perm ?_ h.symm fun h => Ne.symm h
      show KeyOn _ _
      refine flatMap_key ((keysFds_sound_allowed hcat hA hF hK hwf.1 hx).1 ka hka) (fun u hu r hr => ?_)
        (fun u hu => ?_)
      · unfold leftJoinRow at hr
        simp only [] at hr
        split at hr
        · simp only [List.mem_singleton] at hr; subst hr
          exact keyOf_append_left fun c hc => hA' u hu ▸ hkr c hc
        · simp only [List.mem_filter, List.mem_map] at hr
          obtain ⟨⟨v, _, rfl⟩, _⟩ := hr
          exact keyOf_append_left fun c hc => hA' u hu ▸ hkr c hc
      · unfold leftJoinRow
        simp only []
        split
        · exact List.pairwise_singleton _ _
        · exact match_block_right (hA' u hu) (keysFds_sound_allowed hcat hA hF hK hwf.2.1 hy).1 hkb
  | .fetch r _ cnt, hwf, _, ⟨i, hi, rfl⟩ => by
      simp only [Rel.keys, Rel.fds]
      have ih := keysFds_sound_allowed hcat hA hF hK (r := r) hwf hi
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        cases cnt with
        | none => exact ih.2.of_subset fun x hx => (List.drop_sublist _ _).subset hx
        | some _ => exact ih.2.of_subset fun x hx =>
            ((List.take_sublist _ _).trans (List.drop_sublist _ _)).subset hx
      simp only [List.mem_append] at hk
      rcases hk with hk | hk
      · split at hk
        · simp only [List.mem_singleton] at hk
          subst hk
          obtain ⟨n, rfl, hn⟩ : ∃ n, cnt = some n ∧ n ≤ 1 := by
            cases cnt <;> simp_all
          exact KeyOn.of_length_le_one (Nat.le_trans (List.length_take_le _ _) hn)
        · simp at hk
      have := (keysFds_sound_allowed hcat hA hF hK (r := r) hwf hi).1 k hk
      cases cnt with
      | none => exact this.sublist (List.drop_sublist _ _)
      | some _ => exact this.sublist ((List.take_sublist _ _).trans (List.drop_sublist _ _))
  | .unionAll a b, hwf, _, ⟨x, y, hx, hy, h⟩ => by
      simp only [Rel.keys, Rel.fds]
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        exact FDsOn.nil
      simp only [unionKeys] at hk
      split at hk
      · rename_i c hc
        have hdis := List.find?_some hc
        obtain ⟨ka, hka, kb, hkb, rfl⟩ : ∃ ka ∈ a.keys cat A F K, ∃ kb ∈ b.keys cat A F K,
            k = ka ++ kb ++ [c] := by
          have := List.mem_of_mem_take hk
          simp only [List.mem_flatMap, List.mem_map] at this
          obtain ⟨ka, hka, kb, hkb, rfl⟩ := this
          exact ⟨ka, hka, kb, hkb, rfl⟩
        refine List.Pairwise.perm ?_ h.symm fun h => Ne.symm h
        show KeyOn _ _
        unfold KeyOn
        rw [List.pairwise_append]
        refine ⟨((keysFds_sound_allowed hcat hA hF hK hwf.1 hx).1 ka hka).superset (by simp_all),
          ((keysFds_sound_allowed hcat hA hF hK hwf.2.1 hy).1 kb hkb).superset (by simp_all), ?_⟩
        intro u hu v hv heq
        have hum := aeval_sound_allowed hcat hA hF hwf.1 hx u hu c
        have hvm := aeval_sound_allowed hcat hA hF hwf.2.1 hy v hv c
        simp only [keyOf, List.map_inj_left] at heq
        exact AVal.disjoint_ne hdis hum (AVal.mem_of_canonV_eq (heq c (by simp)) hvm) rfl
      · simp at hk
  | .semi a _ _ _, hwf, _, ⟨x, _, hx, _, h⟩ => by
      simp only [Rel.keys, Rel.fds]
      have iha := keysFds_sound_allowed hcat hA hF hK (r := a) hwf.1 hx
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        exact iha.2.of_subset fun o ho => (List.mem_filter.mp (h.subset ho)).1
      exact (((keysFds_sound_allowed hcat hA hF hK hwf.1 hx).1 k hk).sublist List.filter_sublist).perm h.symm
        fun h => Ne.symm h
  | .orderBy r _, hwf, _, ⟨i, hi, h, _⟩ => by
      simp only [Rel.keys, Rel.fds]
      have ih := keysFds_sound_allowed hcat hA hF hK (r := r) hwf.1 hi
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        exact ih.2.of_subset fun x hx => h.subset hx
      exact ((keysFds_sound_allowed hcat hA hF hK (r := r) hwf.1 hi).1 k hk).perm h.symm fun h => Ne.symm h
  | .unnest r c, _, _, _ => by
      simp only [Rel.keys, Rel.fds]
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        exact FDsOn.nil
      simp at hk
  | .distinct r, hwf, _, ⟨i, hi, d, hd, h⟩ => by
      simp only [Rel.keys, Rel.fds]
      have ih := keysFds_sound_allowed hcat hA hF hK (r := r) hwf hi
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        intro fd hfd
        refine FDOn.transfer (fun o ho => ?_) (ih.2 fd hfd)
        obtain ⟨x', hx', e⟩ := hd.class_mem (h.subset ho)
        exact ⟨x', hx', keyOf_eq_of_canon e, keyOf_eq_of_canon e⟩
      refine List.Pairwise.perm ?_ h.symm fun h => Ne.symm h
      simp only [List.mem_cons] at hk
      rcases hk with rfl | hk
      · refine hd.1.imp_of_mem fun hx hy hne => ?_
        obtain ⟨x', hx', ex⟩ := hd.class_mem hx
        obtain ⟨y', hy', ey⟩ := hd.class_mem hy
        rw [keyOf_range ((Row.length_of_canon ex).trans (allowed_arity hcat (r := r) hwf hi _ hx')),
          keyOf_range ((Row.length_of_canon ey).trans (allowed_arity hcat (r := r) hwf hi _ hy'))]
        exact hne
      · -- Each row of `d` is in the class of a row of `i`, a different one for each.
        have hi' := (keysFds_sound_allowed hcat hA hF hK (r := r) hwf hi).1 k hk
        refine hd.1.imp_of_mem fun hx hy hne => ?_
        obtain ⟨x', hx', ex⟩ := hd.class_mem hx
        obtain ⟨y', hy', ey⟩ := hd.class_mem hy
        rw [keyOf_eq_of_canon ex, keyOf_eq_of_canon ey]
        exact pairwise_of_mem (fun h e => h e.symm) hi' hx' hy' fun e => hne (by rw [ex, ey, e])
  | .aggregate r gs ms, hwf, _, ⟨i, hi, o, h, ho⟩ => by
      simp only [Rel.keys, Rel.fds]
      have ih := keysFds_sound_allowed hcat hA hF hK (r := r) hwf.1 hi
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        refine FDsOn.append (keyFds_sound fun k hk => ?_) ?_
        · simp only [List.mem_singleton] at hk
          subst hk
          exact (aggAllowed_key ho).perm h.symm fun h => Ne.symm h
        · split
          · exact FDsOn.nil
          · rename_i hg
            exact normFds_sound (FDsOn.agg (fun o' ho' => aggAllowed_source (by simpa using hg) ho o'
              (h.subset ho')) (ih.2.append (keyFds_sound ih.1)))
      simp only [List.mem_singleton] at hk
      subst hk
      exact (aggAllowed_key ho).perm h.symm fun h => Ne.symm h
  | .window r part sort fns, hwf, _, ⟨i, hi, s, hp, hs, o, h, ho⟩ => by
      simp only [Rel.keys, Rel.fds]
      have ih := keysFds_sound_allowed hcat hA hF hK (r := r) hwf.1 hi
      refine ⟨closeKeys_sound (fun k hk => ?_) ?hf, ?hf⟩
      case hf =>
        simp only [Rel.fdsNode]
        refine FDsOn.of_subset (fun o' ho' => h.subset ho') (FDsOn.append_left (fun o' ho' => ?_) ih.2)
        obtain ⟨_, x, _, vs, hs', rfl, -⟩ := mem_windowRowsWith ho ho'
        have hx : x ∈ i := hp.mem_iff.mp (by rw [List.nil_append] at hs'; simp [hs'])
        exact ⟨x, hx, vs, rfl, allowed_arity hcat hwf.1 hi x hx⟩
      refine List.Pairwise.perm ?_ h.symm fun h => Ne.symm h
      -- Keys compare classes (`keyOf`): the reference's rows key as `windowRows`'s.
      suffices hw : KeyOn k (windowRows part fns [] s) by
        have := List.pairwise_map.mpr hw
        rw [← windowRowsA_map_canon ho (keyOf k) fun _ _ => keyOf_eq_of_canon] at this
        exact List.pairwise_map.mp this
      have harity : ∀ x ∈ s, x.length = r.arity cat :=
        fun x hx => allowed_arity hcat hwf.1 hi x (hp.mem_iff.mp hx)
      simp only [List.mem_append] at hk
      rcases hk with hk | hk
      rotate_left
      · simp only [windowKeys, List.mem_filterMap] at hk
        obtain ⟨⟨f, t⟩, hft, hk⟩ := hk
        split at hk
        · rename_i hf
          subst hf
          simp only [Option.some.injEq] at hk
          subst hk
          exact windowRows_rowNumber_key hwf.2.1 (List.mem_zipIdx_iff_getElem?.mp hft) harity
        · simp at hk
      simp only [List.mem_filter, List.all_eq_true, decide_eq_true_eq] at hk
      have hks : KeyOn k s :=
        ((keysFds_sound_allowed hcat hA hF hK hwf.1 hi).1 k hk.1).perm hp.symm fun h => Ne.symm h
      have hmap : (windowRows part fns [] s).map (keyOf k) = s.map (keyOf k) := by
        have ht := windowRows_take (part := part) (fns := fns) (pre := []) (n := r.arity cat)
          (l := s) harity
        conv => rhs; rw [← ht]
        rw [List.map_map]
        exact List.map_congr_left fun row _ => (keyOf_take hk.2).symm
      have h1 : List.Pairwise (· ≠ ·) (s.map (keyOf k)) := List.pairwise_map.mpr hks
      rw [← hmap] at h1
      exact List.pairwise_map.mp h1

/-- **Derived range conditions hold on every order.** -/
theorem Rel.ranges_sound_all {cat : Catalog} (hcat : cat.WF) {K : TableCond} (hK : K.Hold cat) :
    ∀ {r : Rel}, r.WF cat → ∀ c ∈ r.ranges cat K, ∀ {out : Relation},
      r.OrderAllowed cat out → RangeOn c out :=
  fun hwf c hc _ ho => Rel.ranges_sound_allowed hcat hK hwf c hc (Rel.orderAllowed_allowed ho)

/-- **Derived keys and dependencies hold on every order.** -/
theorem Rel.keysFds_sound_all {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) :
    ∀ {r : Rel}, r.WF cat → ∀ {out : Relation}, r.OrderAllowed cat out →
      (∀ k ∈ r.keys cat A F K, KeyOn k out) ∧ FDsOn (r.fds cat A F K) out :=
  fun hwf _ ho => Rel.keysFds_sound_allowed hcat hA hF hK hwf (Rel.orderAllowed_allowed ho)

/-- **Derived keys hold on every order.** -/
theorem Rel.keys_sound_all {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) :
    ∀ {r : Rel}, r.WF cat → ∀ k ∈ r.keys cat A F K, ∀ {out : Relation}, r.OrderAllowed cat out →
      KeyOn k out :=
  fun hwf k hk _ ho => (Rel.keysFds_sound_all hcat hA hF hK hwf ho).1 k hk

/-- **Derived dependencies hold on every order.** -/
theorem Rel.fds_sound_all {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) {r : Rel} (hwf : r.WF cat) {out : Relation} (ho : r.OrderAllowed cat out) :
    FDsOn (r.fds cat A F K) out :=
  (Rel.keysFds_sound_all hcat hA hF hK hwf ho).2

/-- **Soundness of key derivation.** -/
theorem Rel.keys_sound {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) {r : Rel} (hwf : r.WF cat) :
    ∀ k ∈ r.keys cat A F K, KeyOn k (r.eval cat) :=
  fun k hk => Rel.keys_sound_all hcat hA hF hK hwf k hk (r.eval_orderAllowed cat)

/-- **Soundness of the derived dependencies**, on `Rel.eval`'s order. -/
theorem Rel.fds_sound {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) {r : Rel} (hwf : r.WF cat) : FDsOn (r.fds cat A F K) (r.eval cat) :=
  Rel.fds_sound_all hcat hA hF hK hwf (r.eval_orderAllowed cat)

/-! ## Fan-out of a join on a key

A join whose condition determines a key of its right side gives each left
row at most one partner, so it has at most as many rows as its left side
(a left join keeps a row without partners as one row). Row bounds (#219) use
this where a product of the sides would be far too large. -/

/-- Does the join give each left row at most one partner: does the condition
determine a key of the right side, or pick the one range of the right side's
rows that holds a left expression (`rangeJoin`)? -/
def Rel.keyedJoin (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (a b : Rel) (on : Expr) : Bool :=
  (b.keys cat A F K).any (determines on (a.arity cat)) ||
    (b.ranges cat K).any (rangeJoin on (a.arity cat))

/-- **A single-match join**: each left row has at most one partner. -/
theorem Rel.keyedJoin_partners {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) {a b : Rel} {on : Expr} (ha : a.WF cat) (hb : b.WF cat)
    (hkey : Rel.keyedJoin cat A F K a b on = true) :
    ∀ x ∈ a.eval cat,
      (((b.eval cat).map (x ++ ·)).filter fun row => (on.eval row).isTrue).length ≤ 1 := by
  intro x hx
  rcases Bool.or_eq_true_iff.1 hkey with hk | hr
  · obtain ⟨kb, hkb, hd⟩ := List.any_eq_true.1 hk
    exact partners_le_one (Rel.eval_arity hcat ha x hx)
      (Rel.keys_sound hcat hA hF hK hb kb hkb) hd
  · obtain ⟨c, hc, hj⟩ := List.any_eq_true.1 hr
    exact partners_le_one_range (Rel.eval_arity hcat ha x hx)
      (Rel.ranges_sound_all hcat hK hb c hc (Rel.eval_orderAllowed cat b)) hj

/-- **A single-match join, on any order of the right side**: a left row of the
left's arity has at most one partner in any order of `b`. -/
theorem Rel.keyedJoin_partners_all {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) {a b : Rel} {on : Expr} (hb : b.WF cat)
    (hkey : Rel.keyedJoin cat A F K a b on = true) {y : Relation}
    (hy : b.OrderAllowed cat y) {r : Row} (hr : r.length = a.arity cat) :
    ((y.map (r ++ ·)).filter fun row => (on.eval row).isTrue).length ≤ 1 := by
  rcases Bool.or_eq_true_iff.1 hkey with hk | hrg
  · obtain ⟨kb, hkb, hd⟩ := List.any_eq_true.1 hk
    exact partners_le_one hr (Rel.keys_sound_all hcat hA hF hK hb kb hkb hy) hd
  · obtain ⟨c, hc, hj⟩ := List.any_eq_true.1 hrg
    exact partners_le_one_range hr (Rel.ranges_sound_all hcat hK hb c hc hy) hj

/-- **A join on a key does not fan out**: inner or left, it has at most as
many rows as its left side. -/
theorem Rel.join_length_le_of_keyed {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) {a b : Rel} {ty : JoinType} {on : Expr}
    (hwf : (Rel.join a b ty on).WF cat) (hkey : Rel.keyedJoin cat A F K a b on = true) :
    ((Rel.join a b ty on).eval cat).length ≤ (a.eval cat).length := by
  have hp := Rel.keyedJoin_partners hcat hA hF hK hwf.1 hwf.2.1 hkey
  refine Nat.le_trans ?_ (Nat.le_of_eq (Nat.mul_one _))
  cases ty with
  | inner =>
    simp only [Rel.eval, crossRows, List.filter_flatMap]
    exact length_flatMap_le hp
  | left =>
    simp only [Rel.eval]
    refine length_flatMap_le fun x hx => ?_
    unfold leftJoinRow
    simp only []
    split
    · simp
    · exact hp x hx

end Substrait

/-! ## Deterministic windows

`Rel.eval` sorts a window's input with a stable merge sort; an engine may
break ties between rows with equal sort keys differently, and then `LAG`,
`LEAD` and `ROW_NUMBER` differ. When the partition and sort columns form a
key there are no ties within a partition: every sorted arrangement gives the
same rows (`window_tiebreak`). `Rel.windowsTotal` checks this for every
window of a plan with the derived keys. -/

namespace Substrait

theorem KeyOn.nodup {k : List Nat} {rows : Relation} (h : KeyOn k rows) : rows.Nodup :=
  h.imp fun hne heq => hne (by rw [heq])

/-- The rows of `P` before and after the first occurrence of `x`. -/
def splitAt (x : Row) (P : List Row) : List Row × List Row :=
  (P.takeWhile (· != x), (P.dropWhile (· != x)).drop 1)

theorem splitAt_eq {x : Row} : ∀ {B A : List Row}, x ∉ B → splitAt x (B ++ x :: A) = (B, A)
  | [], A, _ => by simp [splitAt]
  | y :: B, A, h => by
      simp only [List.mem_cons, not_or] at h
      have := splitAt_eq (A := A) h.2
      simp only [splitAt, Prod.mk.injEq] at this ⊢
      have hyx : (y != x) = true := bne_iff_ne.mpr (Ne.symm h.1)
      simp [hyx, this]

variable [Boxes.Ambient]
theorem WinFn.value_filter (part : List Nat) (b a : List Row) (x : Row) (f : WinFn) :
    f.value part b a x = f.value part (b.filter (samePart part x)) (a.filter (samePart part x)) x := by
  cases f <;> simp [WinFn.value, List.filter_filter]

/-- A window row computed from the row's partition alone. -/
def winRow (part : List Nat) (fns : List WinFn) (s : List Row) (x : Row) : Row :=
  let P := s.filter (samePart part x)
  x ++ fns.map (·.value part (splitAt x P).1 (splitAt x P).2 x)

theorem windowRows_eq_map {part : List Nat} {fns : List WinFn} {s : List Row} (hs : s.Nodup) :
    ∀ {pre l : List Row}, pre ++ l = s → windowRows part fns pre l = l.map (winRow part fns s)
  | _, [], _ => rfl
  | pre, x :: l, he => by
      simp only [windowRows, List.map_cons, List.cons.injEq]
      refine ⟨?_, windowRows_eq_map hs (by simp [← he])⟩
      have hx : x ∉ pre := by
        rw [← he] at hs
        exact fun h => (List.nodup_append.mp hs).2.2 x h x (by simp) rfl
      have hP : s.filter (samePart part x) =
          pre.filter (samePart part x) ++ x :: l.filter (samePart part x) := by
        rw [← he, List.filter_append, List.filter_cons_of_pos (samePart_refl part x)]
      simp only [winRow, hP, splitAt_eq (fun h => hx (List.mem_filter.mp h).1)]
      congr 1
      exact List.map_congr_left fun f _ => WinFn.value_filter part pre l x f

/-- **Tie-breaking doesn't matter** when the partition and sort columns form a
key: any arrangement `s` of the input sorted by the window's keys gives the
same rows as `Rel.eval`'s stable sort. -/
theorem window_tiebreak {part : List Nat} {sort : List SortKey} {fns : List WinFn}
    {rows : Relation} (hk : KeyOn (part ++ sort.map (·.col)) rows) {s : List Row}
    (hp : s.Perm rows) (hs : s.Pairwise (sortLe sort · · = true)) :
    (windowRows part fns [] s).Perm (windowEval part sort fns rows) := by
  have hp₀ := List.mergeSort_perm rows (sortLe sort)
  have hs₀ := List.pairwise_mergeSort (sortLe_totalPre sort).trans (sortLe_totalPre sort).total rows
  have hk' : KeyOn _ s := hk.perm hp.symm fun h => Ne.symm h
  have hk₀ : KeyOn _ (rows.mergeSort (sortLe sort)) := hk.perm hp₀.symm fun h => Ne.symm h
  have hpart : ∀ x, s.filter (samePart part x) = (rows.mergeSort (sortLe sort)).filter (samePart part x) := by
    intro x
    apply eq_of_perm_of_pairwise ((hp.trans hp₀.symm).filter _) (hs.filter _) (hs₀.filter _)
    intro y hy z hz hyz hzy
    simp only [List.mem_filter] at hy hz
    apply KeyOn.eq_of_keyOf hk' hy.1 hz.1
    simp only [keyOf, List.map_append, List.map_map]
    have h₁ := hy.2
    have h₂ := hz.2
    simp only [samePart, decide_eq_true_eq] at h₁ h₂
    rw [← h₁, ← h₂]
    congr 1
    simpa [Function.comp_def] using sortLe_antisymm hyz hzy
  unfold windowEval
  rw [windowRows_eq_map hk'.nodup (List.nil_append s),
    windowRows_eq_map hk₀.nodup (List.nil_append _)]
  have : s.map (winRow part fns s) = s.map (winRow part fns (rows.mergeSort (sortLe sort))) :=
    List.map_congr_left fun x _ => by simp only [winRow, hpart x]
  rw [this]
  exact (hp.trans hp₀.symm).map _

/-! ## Windows that do not depend on ties

An order-free aggregate (`Measure.orderFree`: `COUNT`, `SUM`, `MIN`, `MAX`,
`AVG`, the variances…) over the whole partition, or over a `RANGE` frame,
sees its frame's rows as a bag: the whole partition is the same bag in any
order, and a `RANGE` frame picks rows by their sort keys' values
(`Frame.inRange`), not by their place. However ties are broken, every row
gets the same value (`window_orderFree`). Such a window needs no key. -/

/-- A window function whose value does not depend on how ties are broken. -/
def WinFn.orderFree : WinFn → Bool
  | .agg m _ fr => decide (m.orderFree = true ∧
      (fr.range = true ∨ (fr.lo = .unboundedPreceding ∧ fr.hi = .unboundedFollowing)))
  | _ => false

omit [Boxes.Ambient] in
/-- The frame of the whole partition. -/
theorem Frame.rows_all {fr : Frame} (hlo : fr.lo = .unboundedPreceding)
    (hhi : fr.hi = .unboundedFollowing) (sort : List SortKey) (pb : List Row) (x : Row)
    (pa : List Row) : fr.rows sort pb x pa = pb ++ x :: pa := by
  unfold Frame.rows
  simp only [hlo, hhi]
  split
  · exact List.filter_eq_self.mpr fun _ _ => by simp [Frame.inRange, hlo, hhi]
  · rw [List.filter_eq_self.mpr fun ⟨_, j⟩ hj => by
        have := List.snd_lt_of_mem_zipIdx hj
        simp only [Nat.add_zero] at this
        simp only [Bool.and_eq_true, decide_eq_true_eq]
        omega]
    exact List.zipIdx_map_fst 0 _

/-- Is `y` in `x`'s frame, for a `RANGE` frame or the whole partition. -/
def Frame.keep (fr : Frame) (sort : List SortKey) (x y : Row) : Bool :=
  !fr.range || fr.inRange sort x y

omit [Boxes.Ambient] in
/-- A `RANGE` frame, or the whole partition, picks its rows by `Frame.keep`. -/
theorem Frame.rows_keep {fr : Frame}
    (h : fr.range = true ∨ (fr.lo = .unboundedPreceding ∧ fr.hi = .unboundedFollowing))
    (sort : List SortKey) (pb : List Row) (x : Row) (pa : List Row) :
    fr.rows sort pb x pa = (pb ++ x :: pa).filter (fr.keep sort x) := by
  by_cases hr : fr.range = true
  · have hk : fr.keep sort x = fr.inRange sort x := funext fun _ => by simp [Frame.keep, hr]
    simp [Frame.rows, hr, hk]
  · obtain ⟨hlo, hhi⟩ := h.resolve_left hr
    rw [Frame.rows_all hlo hhi]
    exact (List.filter_eq_self.mpr fun _ _ => by simp [Frame.keep, hr]).symm

/-- An order-free function's value at `x`: from the rows of `x`'s partition. -/
def WinFn.wholeValue (part : List Nat) (all : List Row) (x : Row) : WinFn → Value
  | .agg m s fr => m.eval ((all.filter (samePart part x)).filter (fr.keep s x))
  | _ => .null

theorem WinFn.value_orderFree {f : WinFn} (hf : f.orderFree = true) (part : List Nat)
    (b a : List Row) (x : Row) : f.value part b a x = f.wholeValue part (b ++ x :: a) x := by
  match f, hf with
  | .agg m sort fr, hf =>
    simp only [WinFn.orderFree, decide_eq_true_eq] at hf
    have hx : (b ++ x :: a).filter (samePart part x) =
        b.filter (samePart part x) ++ x :: a.filter (samePart part x) := by
      simp [List.filter_append, samePart_refl]
    simp only [WinFn.value, WinFn.valueIn, WinFn.wholeValue, Frame.rows_keep hf.2, hx]

theorem WinFn.wholeValue_perm {f : WinFn} (hf : f.orderFree = true) (part : List Nat)
    {all all' : List Row} (h : all.Perm all') (x : Row) :
    f.wholeValue part all x = f.wholeValue part all' x := by
  match f, hf with
  | .agg m _ _, hf =>
    simp only [WinFn.orderFree, decide_eq_true_eq] at hf
    exact Measure.eval_perm hf.1 ((h.filter _).filter _)

theorem windowRows_orderFree {part : List Nat} {fns : List WinFn}
    (hf : fns.all WinFn.orderFree = true) :
    ∀ (pre l : List Row), windowRows part fns pre l =
      l.map fun x => x ++ fns.map (·.wholeValue part (pre ++ l) x)
  | _, [] => rfl
  | pre, x :: l => by
    simp only [windowRows, List.map_cons]
    rw [windowRows_orderFree hf (pre ++ [x]) l]
    simp only [List.append_assoc, List.cons_append, List.nil_append]
    congr 1
    exact congrArg (x ++ ·) (List.map_congr_left fun f hfm =>
      WinFn.value_orderFree (List.all_eq_true.mp hf f hfm) part pre l x)

/-- **Ties don't matter** when every window function is order-free: any
arrangement `s` of the input gives the same rows as `Rel.eval`'s stable sort. -/
theorem window_orderFree {part : List Nat} {sort : List SortKey} {fns : List WinFn}
    {rows : Relation} (hf : fns.all WinFn.orderFree = true) {s : List Row} (hp : s.Perm rows) :
    (windowRows part fns [] s).Perm (windowEval part sort fns rows) := by
  unfold windowEval
  have hp' : s.Perm (rows.mergeSort (sortLe sort)) := hp.trans (List.mergeSort_perm rows _).symm
  rw [windowRows_orderFree hf, windowRows_orderFree hf]
  simp only [List.nil_append]
  rw [List.map_congr_left fun x _ => congrArg (x ++ ·) (List.map_congr_left fun f hfm =>
    WinFn.wholeValue_perm (List.all_eq_true.mp hf f hfm) part hp' x)]
  exact hp'.map _

/-! ## Tie-free window functions

`RANK`, `DENSE_RANK`, `PERCENT_RANK` and `CUME_DIST` over the window's own
order give rows that tie the same value: each depends on how many rows of the
partition sort strictly before, or no later than, the row, and on the
partition's size, none of which depends on how the ties are arranged
(#679, the API critique's 2.1). -/

/-- Is `f` the same for every arrangement of the ties of the window order
`sort`: order-free, or a rank over `sort` itself? -/
def WinFn.tieFree (sort : List SortKey) : WinFn → Bool
  | .rank s | .denseRank s | .percentRank s | .cumeDist s => decide (s = sort)
  | f => f.orderFree

/-- The value of a tie-free function at `x`, from the whole sorted input `all`. -/
def WinFn.sortedValue (part : List Nat) (sort : List SortKey) (all : List Row) (x : Row) :
    WinFn → Value
  | .rank _ => .int (((all.filter (samePart part x)).filter fun y => !sortLe sort x y).length + 1)
  | .denseRank _ => .int ((dedup (((all.filter (samePart part x)).filter fun y => !sortLe sort x y).map
      fun y => sort.map (y.getD ·.col .null))).length + 1)
  | .percentRank _ =>
    let n := (all.filter (samePart part x)).length
    if n ≤ 1 then floatRatio 0 1
    else floatRatio ((all.filter (samePart part x)).filter fun y => !sortLe sort x y).length (n - 1)
  | .cumeDist _ => floatRatio ((all.filter (samePart part x)).filter fun y => sortLe sort y x).length
      (all.filter (samePart part x)).length
  | f => f.wholeValue part all x

theorem WinFn.value_tieFree {f : WinFn} {sort : List SortKey} (hf : f.tieFree sort = true)
    (part : List Nat) {b a : List Row} {x : Row} (hb : ∀ y ∈ b, sortLe sort y x = true)
    (ha : ∀ y ∈ a, sortLe sort x y = true) :
    f.value part b a x = f.sortedValue part sort (b ++ x :: a) x := by
  have hrefl := (sortLe_totalPre sort).refl x
  -- The rows strictly before `x` are those of `b` that are not its peers.
  have hless : ((b ++ x :: a).filter (samePart part x)).filter (fun y => !sortLe sort x y) =
      (b.filter (samePart part x)).filter (fun y => !peer sort x y) := by
    have h1 : (a.filter (samePart part x)).filter (fun y => !sortLe sort x y) = [] :=
      List.filter_eq_nil_iff.mpr fun y hy => by simp [ha y (List.mem_filter.mp hy).1]
    have h2 : (b.filter (samePart part x)).filter (fun y => !sortLe sort x y) =
        (b.filter (samePart part x)).filter (fun y => !peer sort x y) :=
      List.filter_congr fun y hy => by simp [peer, hb y (List.mem_filter.mp hy).1]
    simp only [List.filter_append, List.filter_cons, samePart_refl, ↓reduceIte, hrefl,
      Bool.not_true, Bool.false_eq_true, h1, h2, List.append_nil]
  have hle : ((b ++ x :: a).filter (samePart part x)).filter (fun y => sortLe sort y x) =
      b.filter (samePart part x) ++ x :: (a.filter (samePart part x)).filter (peer sort x) := by
    simp only [List.filter_append, List.filter_cons, samePart_refl, ↓reduceIte, hrefl]
    congr 1
    · exact List.filter_eq_self.mpr fun y hy => hb y (List.mem_filter.mp hy).1
    · congr 1
      refine List.filter_congr fun y hy => ?_
      simp [peer, ha y (List.mem_filter.mp hy).1]
  have hlen : ((b ++ x :: a).filter (samePart part x)).length =
      (b.filter (samePart part x)).length + 1 + (a.filter (samePart part x)).length := by
    simp [List.filter_append, samePart_refl]; omega
  cases f with
  | rank s =>
    simp only [WinFn.tieFree, decide_eq_true_eq] at hf; subst hf
    simp only [WinFn.value, WinFn.valueIn, WinFn.sortedValue, hless]
  | denseRank s =>
    simp only [WinFn.tieFree, decide_eq_true_eq] at hf; subst hf
    simp only [WinFn.value, WinFn.valueIn, WinFn.sortedValue, hless]
  | percentRank s =>
    simp only [WinFn.tieFree, decide_eq_true_eq] at hf; subst hf
    simp only [WinFn.value, WinFn.valueIn, WinFn.sortedValue, hless, hlen]
  | cumeDist s =>
    simp only [WinFn.tieFree, decide_eq_true_eq] at hf; subst hf
    simp only [WinFn.value, WinFn.valueIn, WinFn.sortedValue, hle, hlen, List.length_append,
      List.length_cons]
    congr 1; omega
  | agg m s fr => exact WinFn.value_orderFree (by simpa [WinFn.tieFree] using hf) part b a x
  | rowNumber | lag _ _ _ | lead _ _ _ | ntile _ | firstValue _ _ _ | lastValue _ _ _
  | nthValue _ _ _ _ => simp [WinFn.tieFree, WinFn.orderFree] at hf

theorem WinFn.sortedValue_perm {f : WinFn} {sort : List SortKey} (hf : f.tieFree sort = true)
    (part : List Nat) {all all' : List Row} (h : all.Perm all') (x : Row) :
    f.sortedValue part sort all x = f.sortedValue part sort all' x := by
  have hp := (h.filter (samePart part x))
  cases f with
  | rank s => simp only [WinFn.sortedValue, (hp.filter _).length_eq]
  | denseRank s =>
    simp only [WinFn.sortedValue,
      (dedup_perm_of_mem fun y => ((hp.filter _).map _).mem_iff).length_eq]
  | percentRank s => simp only [WinFn.sortedValue, hp.length_eq, (hp.filter _).length_eq]
  | cumeDist s => simp only [WinFn.sortedValue, hp.length_eq, (hp.filter _).length_eq]
  | agg m s fr => exact WinFn.wholeValue_perm (by simpa [WinFn.tieFree] using hf) part h x
  | rowNumber | lag _ _ _ | lead _ _ _ | ntile _ | firstValue _ _ _ | lastValue _ _ _
  | nthValue _ _ _ _ => simp [WinFn.tieFree, WinFn.orderFree] at hf

theorem windowRows_tieFree {part : List Nat} {sort : List SortKey} {fns : List WinFn}
    (hf : fns.all (WinFn.tieFree sort) = true) :
    ∀ (pre l : List Row), (pre ++ l).Pairwise (sortLe sort · · = true) →
      windowRows part fns pre l = l.map fun x => x ++ fns.map (·.sortedValue part sort (pre ++ l) x)
  | _, [], _ => rfl
  | pre, x :: l, hs => by
    simp only [windowRows, List.map_cons]
    rw [windowRows_tieFree hf (pre ++ [x]) l (by simpa using hs)]
    simp only [List.append_assoc, List.cons_append, List.nil_append]
    have hs' := hs
    rw [List.pairwise_append, List.pairwise_cons] at hs'
    congr 1
    exact congrArg (x ++ ·) (List.map_congr_left fun f hfm =>
      WinFn.value_tieFree (List.all_eq_true.mp hf f hfm) part
        (fun y hy => hs'.2.2 y hy x (List.mem_cons_self ..)) hs'.2.1.1)

/-- **Ties don't matter** when every window function is tie-free: any sorted
arrangement `s` of the input gives the same rows as `Rel.eval`'s stable sort. -/
theorem window_tieFree {part : List Nat} {sort : List SortKey} {fns : List WinFn}
    {rows : Relation} (hf : fns.all (WinFn.tieFree sort) = true) {s : List Row}
    (hp : s.Perm rows) (hs : s.Pairwise (sortLe sort · · = true)) :
    (windowRows part fns [] s).Perm (windowEval part sort fns rows) := by
  unfold windowEval
  have hp' : s.Perm (rows.mergeSort (sortLe sort)) := hp.trans (List.mergeSort_perm rows _).symm
  have hms := List.pairwise_mergeSort (sortLe_totalPre sort).trans (sortLe_totalPre sort).total rows
  rw [windowRows_tieFree hf [] s (by simpa using hs), windowRows_tieFree hf [] _ (by simpa using hms)]
  simp only [List.nil_append]
  rw [List.map_congr_left fun x _ => congrArg (x ++ ·) (List.map_congr_left fun f hfm =>
    WinFn.sortedValue_perm (List.all_eq_true.mp hf f hfm) part hp' x)]
  exact hp'.map _

/-! ## Windows partitioned by every column

`ROW_NUMBER() OVER (PARTITION BY` every column`)` numbers the copies of each
row, as the SQL lift writes `INTERSECT ALL` and `EXCEPT ALL` (#344). Rows tied
in such a partition are equal, so a row's window values depend only on how
many of its copies come before and after it, and the copies of a row take the
same values in any arrangement (`window_allColumns`). Such a window needs no
key. -/

/-- Each row of `l` (which comes after `pre`), with how many rows equal to it
come before it (in `pre` too) and after it. -/
def occurrences : List Row → List Row → List (Row × Nat × Nat)
  | _, [] => []
  | pre, x :: l => (x, pre.count x, l.count x) :: occurrences (pre ++ [x]) l

omit [Boxes.Ambient] in
theorem occurrences_congr {pre pre' : List Row} (h : pre.Perm pre') :
    ∀ l, occurrences pre l = occurrences pre' l
  | [] => rfl
  | x :: l => by
    simp only [occurrences, h.count_eq x, occurrences_congr (h.append_right [x]) l]

omit [Boxes.Ambient] in
theorem occurrences_perm {l l' : List Row} (h : l.Perm l') :
    ∀ pre, (occurrences pre l).Perm (occurrences pre l') := by
  induction h with
  | nil => intro; exact .refl _
  | cons x _ ih =>
    intro pre
    simp only [occurrences, (‹List.Perm _ _›).count_eq x]
    exact (ih (pre ++ [x])).cons _
  | swap x y l =>
    intro pre
    simp only [occurrences]
    rw [occurrences_congr (pre := pre ++ [y] ++ [x]) (pre' := pre ++ [x] ++ [y])
      (by simpa using (List.Perm.swap x y []).append_left pre) l]
    by_cases hxy : x = y
    · subst hxy; exact .refl _
    · have h1 : (x == y) = false := by simpa using hxy
      have h2 : (y == x) = false := by simpa using Ne.symm hxy
      simp only [List.count_cons, List.count_append, h1, h2,
        Bool.false_eq_true, ↓reduceIte, Nat.add_zero]
      exact .swap _ _ _
  | trans _ _ ih₁ ih₂ => intro pre; exact (ih₁ pre).trans (ih₂ pre)

/-- The row `x` with its window values, where the rows tied with it in its
partition are `b` copies before it and `a` after. -/
def copiesRow (fns : List WinFn) (x : Row) (b a : Nat) : Row :=
  x ++ fns.map (·.valueIn (List.replicate b x) x (List.replicate a x))

theorem windowRows_eq_occurrences {part : List Nat} {fns : List WinFn} {S : List Row}
    (hS : ∀ x ∈ S, ∀ y ∈ S, samePart part x y = true → x = y) :
    ∀ (pre l : List Row), (∀ x ∈ pre ++ l, x ∈ S) →
      windowRows part fns pre l = (occurrences pre l).map fun o => copiesRow fns o.1 o.2.1 o.2.2
  | _, [], _ => rfl
  | pre, x :: l, hin => by
    simp only [windowRows, occurrences, List.map_cons, List.cons.injEq]
    refine ⟨?_, windowRows_eq_occurrences hS (pre ++ [x]) l fun y hy => hin y (by simpa using hy)⟩
    have hx : x ∈ S := hin x (by simp)
    have hf : ∀ m : List Row, (∀ y ∈ m, y ∈ S) →
        m.filter (samePart part x) = List.replicate (m.count x) x := by
      intro m hm
      rw [← List.filter_beq]
      apply List.filter_congr
      intro y hy
      by_cases h : samePart part x y = true
      · obtain rfl := hS x hx y (hm y hy) h
        simp [h]
      · have hne : (y == x) = false := by
          simp only [beq_eq_false_iff_ne]
          rintro rfl
          exact h (samePart_refl part y)
        simp [h, hne]
    simp only [copiesRow, WinFn.value, hf pre fun y hy => hin y (by simp [hy]),
      hf l fun y hy => hin y (by simp [hy])]

/-- **Windows partitioned by every column** do not depend on how ties are
broken when the rows are canonical (`hcan`: no `-0.0` and no negative NaN,
which would share a partition with `0.0` and the NaN): rows tied in such a
partition are equal, so any arrangement `s` of the input gives the rows
`Rel.eval`'s stable sort gives, as a bag. -/
theorem window_allColumns {part : List Nat} {sort : List SortKey} {fns : List WinFn}
    {rows : Relation} {w : Nat} (hlen : ∀ x ∈ rows, x.length = w) (hpart : ∀ i < w, i ∈ part)
    (hcan : ∀ x ∈ rows, x.canon = x) {s : List Row} (hp : s.Perm rows) :
    (windowRows part fns [] s).Perm (windowEval part sort fns rows) := by
  have hS : ∀ x ∈ rows, ∀ y ∈ rows, samePart part x y = true → x = y := by
    intro x hx y hy h
    simp only [samePart, decide_eq_true_eq, List.map_inj_left] at h
    rw [← hcan x hx, ← hcan y hy]
    apply List.ext_getElem (by simp [Row.canon, hlen x hx, hlen y hy])
    intro i h1 h2
    simp only [Row.canon, List.length_map] at h1 h2
    have := h i (hpart i (by rw [← hlen x hx]; exact h1))
    simpa [Row.canon, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem h1,
      List.getElem?_eq_getElem h2] using this
  have hm := List.mergeSort_perm rows (sortLe sort)
  unfold windowEval
  rw [windowRows_eq_occurrences hS [] s fun x hx => hp.subset (by simpa using hx),
    windowRows_eq_occurrences hS [] _ fun x hx => hm.subset (by simpa using hx)]
  exact (occurrences_perm (hp.trans hm.symm) []).map _

/-- Do the group's and the measure's sort columns contain a key of `r`? Then
no two rows of a group tie in the measure's order. -/
def Measure.keyedIn (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) (gs : List Expr) (m : Measure) : Bool :=
  (r.keys cat A F K).any fun k => k.all fun c => gs.contains (.field c) || m.sort.any (·.col == c)

/-- Does the measure `m` of an aggregate over `r` grouped by `gs` take its
rows in an order the plan fixes? `FIRST`/`LAST` (#55) pick a row by their
order, `STRING_AGG` joins the rows in it, and `MODE` (#53) breaks ties by it:
unless the group's and the order's columns contain a key, ties make the
result the engine's. `MODE` ordered by its argument's column is total: rows
that tie have one value. -/
def Measure.totalIn (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) (gs : List Expr) (m : Measure) : Bool :=
  !(m.fn matches .pick _ || m.fn matches .concat _ || m.fn matches .mode) ||
    (m.fn matches .mode && m.sort.any (m.arg == .field ·.col)) || m.keyedIn cat A F K r gs

/-- Does the window over `r` order its partitions totally: do its partition
and sort columns contain a derived key of its input, are its functions
tie-free (`window_tieFree`: order-free, or ranks over the window's order),
or does its partition cover every column? -/
def Rel.windowTotalAt (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) (part : List Nat) (sort : List SortKey)
    (fns : List WinFn) : Bool :=
  (r.keys cat A F K).any (fun k => k.all (· ∈ part ++ sort.map (·.col))) ||
    fns.all (WinFn.tieFree sort) || (List.range (r.arity cat)).all (· ∈ part)

/-- Does the `FETCH` over an `ORDER BY` on `keys` of `i` take rows the plan
fixes: do the sort's columns contain a key of its input, and is no key
clustered (whose groups the reference leaves in any order, `SortAllowed`)? -/
def Rel.fetchTotalAt (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (i : Rel) (keys : List SortKey) : Bool :=
  ((i.keys cat A F K).any fun k => k.all fun c => keys.any (·.col == c)) && keys.all (!·.clustered)

/-- Is every window deterministic: do its partition and sort columns contain
a derived key of its input (`Rel.window_deterministic`), or are its functions
tie-free (`window_tieFree`), or does its partition cover every column
(`Rel.window_allColumns`)? -/
def Rel.windowsTotal (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) : Rel → Bool
  | .read _ | .values _ _ => true
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ => r.windowsTotal cat A F K
  | .aggregate r gs ms => r.windowsTotal cat A F K && ms.all (Measure.totalIn cat A F K r gs)
  | .cross a b | .join a b _ _ | .unionAll a b | .semi a b _ _ =>
      a.windowsTotal cat A F K && b.windowsTotal cat A F K
  | .window r part sort fns =>
      r.windowsTotal cat A F K && Rel.windowTotalAt cat A F K r part sort fns

/-- The check at one window: then the engine's tie-breaking is irrelevant. -/
theorem Rel.window_deterministic {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) {r : Rel} {part : List Nat}
    {sort : List SortKey} {fns : List WinFn} (hwf : r.WF cat)
    (h : (r.keys cat A F K).any (fun k => k.all (· ∈ part ++ sort.map (·.col))) = true)
    {s : List Row} (hp : s.Perm (r.eval cat)) (hs : s.Pairwise (sortLe sort · · = true)) :
    (windowRows part fns [] s).Perm ((Rel.window r part sort fns).eval cat) := by
  obtain ⟨k, hk, hsub⟩ := List.any_eq_true.mp h
  simp only [List.all_eq_true, decide_eq_true_eq] at hsub
  exact window_tiebreak ((keys_sound hcat hA hF hK hwf k hk).superset hsub) hp hs

/-- The check at one window whose partition covers every column: then too the
engine's tie-breaking is irrelevant. -/
theorem Rel.window_allColumns {cat : Catalog} (hcat : cat.WF) {r : Rel} {part : List Nat}
    {sort : List SortKey} {fns : List WinFn} (hwf : r.WF cat)
    (h : (List.range (r.arity cat)).all (· ∈ part) = true)
    (hcan : ∀ x ∈ r.eval cat, x.canon = x)
    {s : List Row} (hp : s.Perm (r.eval cat)) :
    (windowRows part fns [] s).Perm ((Rel.window r part sort fns).eval cat) := by
  simp only [List.all_eq_true, List.mem_range, decide_eq_true_eq] at h
  exact Substrait.window_allColumns (Rel.eval_arity hcat hwf) h hcan hp

end Substrait

namespace Substrait

variable [Boxes.Ambient]
/-- The window-key oracle for strict window facts, from derived keys. -/
def Rel.keyedWindows (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) : WindowKeys := fun r part sort =>
  (r.keys cat A F K).any fun k => k.all (· ∈ part ++ sort.map (·.col))

/-- The window-key oracle of `ContractCheck` holds on every order. -/
theorem Rel.keyedWindows_soundAll {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) : (Rel.keyedWindows cat A F K).SoundAll cat := by
  intro r part sort h hwf i hi
  obtain ⟨k, hk, hsub⟩ := List.any_eq_true.mp h
  simp only [List.all_eq_true, decide_eq_true_eq] at hsub
  exact (keys_sound_all hcat hA hF hK hwf k hk hi).superset hsub

end Substrait
