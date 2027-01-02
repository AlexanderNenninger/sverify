import Sverify.Analysis.Contracts.JoinCols
import Sverify.Core.AllowedP
import Sverify.Core.Ties

/-!
# Contracts: Plan

Abstract plan evaluation: row counts and float error bounds (#85), the
`Rel.aeval` mutual, its one-pass form `Rel.lane` (#903) and the `@[csimp]`
lemmas that run it.

Part of `Sverify.Analysis.Contracts`, which re-exports it. -/

namespace Substrait

/-! ## Abstract plan evaluation -/

/-- Exactly `n` columns: missing ones are unknown. -/
def fit (n : Nat) (env : List AVal) : List AVal := (List.range n).map (env.getD · AVal.top)

/-- `fit` in one pass over `env`, as compiled code runs it (`fit_csimp`): it runs at every read of a
table, so an index per column made a union that reads a wide table in each branch cubic. -/
def fitFast (n : Nat) (env : List AVal) : List AVal :=
  env.take n ++ List.replicate (n - env.length) AVal.top

@[csimp] theorem fit_csimp : @fit = @fitFast := by
  funext n env
  apply List.ext_getElem
  · simp [fit, fitFast]; omega
  · intro i h _
    simp only [fit, List.length_map, List.length_range] at h
    simp only [fit, fitFast, List.getElem_map, List.getElem_range, List.getElem_append,
      List.length_take]
    split
    · next hi =>
      simp [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem (show i < env.length by omega)]
    · next hi =>
      simp [List.getD_eq_getElem?_getD, List.getElem?_eq_none (show env.length ≤ i by omega)]


/-- Sums of integers in `b` keep their sign. -/
def sumBound (b : Bound) : Bound :=
  ⟨b.lo.bind fun l => if 0 ≤ l then some 0 else none,
   b.hi.bind fun h => if h ≤ 0 then some 0 else none⟩

/-- A non-empty sum of integers in `b`: at least `b`'s lower bound where that
is not negative (the other terms are not negative), at most its upper bound
where that is not positive. -/
def sumBoundPos (b : Bound) : Bound :=
  ⟨b.lo.bind fun l => if 0 ≤ l then some l else none,
   b.hi.bind fun h => if h ≤ 0 then some h else none⟩

/-- A sum of at most `n` integers in `b` (#470): at least `n` times its lower
bound where that is negative, and 0 otherwise (no terms sum to 0); at most
`n` times its upper bound where that is positive, and 0 otherwise. -/
def sumCap (b : Bound) (n : Nat) : Bound :=
  ⟨b.lo.map fun l => min 0 (n * l), b.hi.map fun h => max 0 (n * h)⟩

/-- Every value but NULL is a number of kind `k`. -/
def AVal.kindOnly (k : NumKind) (a : AVal) : Bool := a.intsOnly && a.nk == some k

/-- Every value but NULL is an integer, or a decimal of one scale: `intSum`
adds them all. -/
def AVal.unscaledOnly (a : AVal) : Bool :=
  a.intsOnly && match a.nk with
    | some .int | some (.dec _) => true
    | _ => false

/-- The kind of a `SUM` of `a`'s values (`sumOf`): an integer of integers, a
decimal of decimals of one scale. -/
def sumKind (a : AVal) : Option NumKind :=
  match a.nk with
  | some .int => some .int
  | some (.dec s) => if a.intsOnly then some (.dec s) else none
  | _ => none

/-- Some double, or NULL. -/
def AVal.double : AVal := { null := true, int := some Bound.top, nk := some .float }

/-! ### Row counts and float error bounds (#85) -/

/-- An upper bound on the number of rows of a plan. Reads have none of their
own: `sverify` wraps the reads of tables with a `max_rows` precondition in a
`FETCH` of that many rows (`Rel.capReads`), which keeps their rows. -/
def Rel.maxRows : Rel → Option Nat
  | .read _ => none
  | .values _ rows => some rows.length
  | .filter r _ | .project r _ | .emit r _ | .orderBy r _ | .distinct r | .semi r _ _ _
  | .window r _ _ _ => r.maxRows
  | .fetch r _ cnt => match cnt, r.maxRows with
    | some k, some n => some (min k n)
    | some k, none => some k
    | none, n => n
  | .cross a b | .join a b .inner _ => a.maxRows.bind fun n => b.maxRows.map (n * ·)
  | .join _ _ .left _ => none
  | .unionAll a b => a.maxRows.bind fun n => b.maxRows.map (n + ·)
  | .aggregate r gs _ => if gs.isEmpty then some 1 else r.maxRows
  | .unnest _ _ => none

theorem length_crossRows (xs ys : Relation) : (crossRows xs ys).length = xs.length * ys.length := by
  induction xs with
  | nil => simp [crossRows]
  | cons x xs ih =>
    simp only [crossRows, List.flatMap_cons, List.length_append, List.length_map] at ih ⊢
    rw [ih, List.length_cons, Nat.add_mul, Nat.one_mul]; omega

/-- A window's output has a row for each input row. -/
theorem windowRowsWith_length {A : List Row → Row → List Row → WinFn → Value → Prop}
    {part : List Nat} {fns : List WinFn} :
    ∀ {before s : List Row} {o : Relation}, windowRowsWith A part fns before s o → o.length = s.length
  | _, [], _, h => by simp only [windowRowsWith] at h; subst h; rfl
  | _, _ :: _, _, ⟨_, _, rfl, _, hr⟩ => by simp [windowRowsWith_length hr]

variable [Boxes.Ambient]

/-- **Row bounds hold on every result a table allows**, whatever its functions. -/
theorem Rel.maxRows_sound_allI {t : ProfileTable} {I : Impl} {cat : Catalog} :
    ∀ {r : Rel} {n : Nat}, r.maxRows = some n → ∀ {out : Relation}, r.AllowedI t I cat out →
      out.length ≤ n
  | .read _, _, h, _, _ => by simp [maxRows] at h
  | .values _ _, _, h, _, ho => by
    simp only [maxRows, Option.some.injEq] at h; rw [ho.length_eq, h]; exact Nat.le_refl _
  | .filter r _, _, h, _, ⟨i, hi, rfl⟩ => by
    simp only [maxRows] at h
    exact Nat.le_trans (List.length_filter_le _ _) (maxRows_sound_allI (r := r) h hi)
  | .project r _, _, h, _, ⟨i, hi, rfl⟩ | .emit r _, _, h, _, ⟨i, hi, rfl⟩ => by
    simp only [maxRows] at h; simp only [List.length_map]; exact maxRows_sound_allI (r := r) h hi
  | .orderBy r _, _, h, _, ⟨i, hi, hp, _⟩ => by
    simp only [maxRows] at h; rw [hp.length_eq]; exact maxRows_sound_allI (r := r) h hi
  | .distinct r, _, h, _, ⟨i, hi, _, hd, hp⟩ => by
    simp only [maxRows] at h; rw [hp.length_eq]
    exact Nat.le_trans hd.length_le (maxRows_sound_allI (r := r) h hi)
  | .semi r _ _ _, _, h, _, ⟨i, _, hi, _, hp⟩ => by
    simp only [maxRows] at h; rw [hp.length_eq]
    exact Nat.le_trans (List.length_filter_le _ _) (maxRows_sound_allI (r := r) h hi)
  | .window r _ _ _, _, h, _, ⟨i, hi, s, hs, _, o, hp, ho⟩ => by
    simp only [maxRows] at h
    rw [hp.length_eq, windowRowsWith_length ho, hs.length_eq]
    exact maxRows_sound_allI (r := r) h hi
  | .fetch r _ cnt, n, h, _, ⟨i, hi, rfl⟩ => by
    cases cnt with
    | none =>
      simp only [maxRows] at h
      have := maxRows_sound_allI (t := t) (I := I) (cat := cat) h hi
      simp only [List.length_drop]; omega
    | some k =>
      cases hr : r.maxRows with
      | none =>
        simp only [maxRows, hr, Option.some.injEq] at h
        subst h; simp only [List.length_take]; exact Nat.min_le_left _ _
      | some m =>
        simp only [maxRows, hr, Option.some.injEq] at h
        subst h
        have := maxRows_sound_allI (t := t) (I := I) (cat := cat) hr hi
        simp only [List.length_take, List.length_drop]; omega
  | .cross a b, n, h, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [maxRows, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨na, ha, nb, hb, rfl⟩ := h
    rw [hp.length_eq, length_crossRows]
    exact Nat.mul_le_mul (maxRows_sound_allI ha hx) (maxRows_sound_allI hb hy)
  | .join a b .inner _, n, h, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [maxRows, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨na, ha, nb, hb, rfl⟩ := h
    rw [hp.length_eq]
    exact Nat.le_trans (List.length_filter_le _ _)
      (by rw [length_crossRows]; exact Nat.mul_le_mul (maxRows_sound_allI ha hx) (maxRows_sound_allI hb hy))
  | .join _ _ .left _, _, h, _, _ => by simp [maxRows] at h
  | .unionAll a b, n, h, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [maxRows, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨na, ha, nb, hb, rfl⟩ := h
    rw [hp.length_eq, List.length_append]
    exact Nat.add_le_add (maxRows_sound_allI ha hx) (maxRows_sound_allI hb hy)
  | .aggregate r gs _, n, h, _, ⟨i, hi, o, hp, ho⟩ => by
    simp only [maxRows] at h
    rw [hp.length_eq]
    unfold aggAllowedP at ho
    split at h
    · rename_i hg
      simp only [Option.some.injEq] at h; subst h
      simp only [hg, ite_true] at ho
      obtain ⟨_, rfl, _⟩ := ho; exact Nat.le_refl _
    · rename_i hg
      simp only [hg, Bool.false_eq_true, ite_false] at ho
      obtain ⟨ks, hks, ho⟩ := ho
      rw [← ho.length_eq]
      exact Nat.le_trans hks.length_le (by simpa using maxRows_sound_allI (r := r) h hi)
  | .unnest _ _, _, h, _, _ => by simp [maxRows] at h

/-- **Row bounds hold on every order**, `Rel.eval`'s among them. -/
theorem Rel.maxRows_sound_all {cat : Catalog} :
    ∀ {r : Rel} {n : Nat}, r.maxRows = some n → ∀ {out : Relation}, r.OrderAllowed cat out →
      out.length ≤ n :=
  fun {r} {_} h {out} ho =>
    Rel.maxRows_sound_allI h ((Rel.allowedI_reference cat r out).mpr (Rel.orderAllowed_allowed ho))

theorem Rel.maxRows_sound {cat : Catalog} {r : Rel} {n : Nat} (h : r.maxRows = some n) :
    (r.eval cat).length ≤ n :=
  Rel.maxRows_sound_all h (r.eval_orderAllowed cat)

/-- A lower bound on the number of rows of a plan, given one for each table
(`L`, `Knowledge.minRows`, ruling 391): an aggregate without groups has one
row, a left join at least its left side's. A filter, a fetch, a semi-join, an
inner join and `UNNEST` may drop every row, and have none. -/
def Rel.minRows (L : String → Nat) : Rel → Nat
  | .read t => L t
  | .values _ rows => rows.length
  | .project r _ | .emit r _ | .orderBy r _ | .window r _ _ _ => r.minRows L
  | .distinct r => min 1 (r.minRows L)
  | .aggregate r gs _ => if gs.isEmpty then 1 else min 1 (r.minRows L)
  | .cross a b => a.minRows L * b.minRows L
  | .join a _ .left _ => a.minRows L
  | .unionAll a b => a.minRows L + b.minRows L
  | .filter _ _ | .fetch _ _ _ | .semi _ _ _ _ | .join _ _ .inner _ | .unnest _ _ => 0

omit [Boxes.Ambient] in
/-- Representatives of a non-empty list are not empty. -/
theorem IsReps.min_one_le {α : Type} {c : α → α} {l reps : List α} (h : IsReps c l reps)
    {n : Nat} (hn : n ≤ l.length) : min 1 n ≤ reps.length := by
  cases l with
  | nil => simp only [List.length_nil, Nat.le_zero] at hn; subst hn; simp
  | cons x _ =>
    obtain ⟨y, hy, -⟩ := h.2.2 x (by simp)
    have := List.length_pos_of_mem hy
    omega

omit [Boxes.Ambient] in
theorem one_le_length_ite_isEmpty {α : Type} (l : List α) (a : α) :
    1 ≤ (if l.isEmpty then [a] else l).length := by
  cases l <;> simp

/-- A left join gives each left row a row at least. -/
theorem one_le_length_leftJoinRow (on : Expr) (n : Nat) (ys : Relation) (x : Row) (I : Impl) :
    1 ≤ (leftJoinRow on n ys x I).length :=
  one_le_length_ite_isEmpty _ _

omit [Boxes.Ambient] in
theorem length_le_length_flatMap {α β : Type} {f : α → List β} (hf : ∀ x, 1 ≤ (f x).length) :
    ∀ xs : List α, xs.length ≤ (xs.flatMap f).length
  | [] => by simp
  | x :: xs => by
    have := hf x
    have := length_le_length_flatMap hf xs
    simp only [List.flatMap_cons, List.length_append, List.length_cons]; omega

/-- **Row lower bounds hold on every result a table allows**, given the tables'
(ruling 391). -/
theorem Rel.minRows_sound_allI {t : ProfileTable} {I : Impl} {cat : Catalog} {L : String → Nat}
    (hL : ∀ tb, L tb ≤ (cat tb).rows.length) :
    ∀ {r : Rel} {out : Relation}, r.AllowedI t I cat out → r.minRows L ≤ out.length
  | .read tb, _, ho => by simp only [minRows, ho.length_eq]; exact hL tb
  | .values _ _, _, ho => by simp only [minRows, ho.length_eq, Nat.le_refl]
  | .project r _, _, ⟨i, hi, rfl⟩ | .emit r _, _, ⟨i, hi, rfl⟩ => by
    simp only [minRows, List.length_map]; exact minRows_sound_allI hL (r := r) hi
  | .orderBy r _, _, ⟨i, hi, hp, _⟩ => by
    simp only [minRows, hp.length_eq]; exact minRows_sound_allI hL (r := r) hi
  | .window r _ _ _, _, ⟨i, hi, s, hs, _, o, hp, ho⟩ => by
    simp only [minRows]
    rw [hp.length_eq, windowRowsWith_length ho, hs.length_eq]
    exact minRows_sound_allI hL (r := r) hi
  | .distinct r, _, ⟨i, hi, _, hd, hp⟩ => by
    simp only [minRows, hp.length_eq]; exact hd.min_one_le (minRows_sound_allI hL (r := r) hi)
  | .aggregate r gs _, _, ⟨i, hi, o, hp, ho⟩ => by
    simp only [minRows]
    rw [hp.length_eq]
    unfold aggAllowedP at ho
    split
    · rename_i hg
      simp only [hg, ite_true] at ho
      obtain ⟨_, rfl, _⟩ := ho; simp
    · rename_i hg
      simp only [hg, Bool.false_eq_true, ite_false] at ho
      obtain ⟨ks, hks, ho⟩ := ho
      rw [← ho.length_eq]
      exact hks.min_one_le (by simpa using minRows_sound_allI hL (r := r) hi)
  | .cross a b, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [minRows]
    rw [hp.length_eq, length_crossRows]
    exact Nat.mul_le_mul (minRows_sound_allI hL hx) (minRows_sound_allI hL hy)
  | .join a _ .left _, _, ⟨x, _, hx, _, hp⟩ => by
    simp only [minRows]
    rw [hp.length_eq]
    exact Nat.le_trans (minRows_sound_allI hL hx)
      (length_le_length_flatMap (fun _ => one_le_length_leftJoinRow _ _ _ _ _) x)
  | .unionAll a b, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [minRows]
    rw [hp.length_eq, List.length_append]
    exact Nat.add_le_add (minRows_sound_allI hL hx) (minRows_sound_allI hL hy)
  | .filter _ _, _, _ | .fetch _ _ _, _, _ | .semi _ _ _ _, _, _ | .join _ _ .inner _, _, _
  | .unnest _ _, _, _ => by simp [minRows]

/-- **Row lower bounds hold on every order**, given the tables' (ruling 391). -/
theorem Rel.minRows_sound_all {cat : Catalog} {L : String → Nat}
    (hL : ∀ t, L t ≤ (cat t).rows.length) :
    ∀ {r : Rel} {out : Relation}, r.OrderAllowed cat out → r.minRows L ≤ out.length :=
  fun {r} {out} ho =>
    Rel.minRows_sound_allI hL ((Rel.allowedI_reference cat r out).mpr (Rel.orderAllowed_allowed ho))

theorem Rel.minRows_sound {cat : Catalog} {L : String → Nat}
    (hL : ∀ t, L t ≤ (cat t).rows.length) (r : Rel) : r.minRows L ≤ (r.eval cat).length :=
  Rel.minRows_sound_all hL (r.eval_orderAllowed cat)

/-- The right side's columns that an inner join's condition determines from
its left side: where they hold a key of the right side (`T`), each left row
has at most one partner (`partners_le_one`). -/
def Rel.joinCols (cat : Catalog) (a b : Rel) (on : Expr) : List Nat :=
  (List.range (b.arity cat)).filter (determinedCol on (a.arity cat))

/-- `Rel.maxRows`, where an inner join whose condition determines a key of
its right side (a key `T` knows) has at most its left side's rows, not the
product: a `GROUP BY` over a star join keeps the fact table's bound. -/
def Rel.maxRowsK (cat : Catalog) (T : WindowKeys) : Rel → Option Nat
  | .read _ => none
  | .values _ rows => some rows.length
  | .filter r _ | .project r _ | .emit r _ | .orderBy r _ | .distinct r | .semi r _ _ _
  | .window r _ _ _ => r.maxRowsK cat T
  | .fetch r _ cnt => match cnt, r.maxRowsK cat T with
    | some k, some n => some (min k n)
    | some k, none => some k
    | none, n => n
  | .cross a b => (a.maxRowsK cat T).bind fun n => (b.maxRowsK cat T).map (n * ·)
  | .join a b .inner on =>
    if T b (Rel.joinCols cat a b on) [] then a.maxRowsK cat T
    else (a.maxRowsK cat T).bind fun n => (b.maxRowsK cat T).map (n * ·)
  | .join _ _ .left _ => none
  | .unionAll a b => (a.maxRowsK cat T).bind fun n => (b.maxRowsK cat T).map (n + ·)
  | .aggregate r gs _ => if gs.isEmpty then some 1 else r.maxRowsK cat T
  | .unnest _ _ => none

/-- **Keyed row bounds hold on every order**, given a sound key oracle. -/
theorem Rel.maxRowsK_sound_all {cat : Catalog} (hcat : cat.WF) {T : WindowKeys}
    (hT : T.SoundAll cat) :
    ∀ {r : Rel} {n : Nat}, r.WF cat → r.maxRowsK cat T = some n →
      ∀ {out : Relation}, r.OrderAllowed cat out → out.length ≤ n
  | .read _, _, _, h, _, _ => by simp [maxRowsK] at h
  | .values _ _, _, _, h, _, ho => by
    simp only [maxRowsK, Option.some.injEq] at h; rw [ho.length_eq, h]; exact Nat.le_refl _
  | .filter r _, _, hw, h, _, ⟨i, hi, rfl⟩ => by
    simp only [maxRowsK] at h
    exact Nat.le_trans (List.length_filter_le _ _) (maxRowsK_sound_all hcat hT (r := r) hw.1 h hi)
  | .project r _, _, hw, h, _, ⟨i, hi, rfl⟩ | .emit r _, _, hw, h, _, ⟨i, hi, rfl⟩ => by
    simp only [maxRowsK] at h; simp only [List.length_map]
    exact maxRowsK_sound_all hcat hT (r := r) hw.1 h hi
  | .orderBy r _, _, hw, h, _, ⟨i, hi, hp, _⟩ => by
    simp only [maxRowsK] at h; rw [hp.length_eq]; exact maxRowsK_sound_all hcat hT (r := r) hw.1 h hi
  | .distinct r, _, hw, h, _, ⟨i, hi, _, hd, hp⟩ => by
    simp only [maxRowsK] at h; rw [hp.length_eq]
    exact Nat.le_trans hd.length_le (maxRowsK_sound_all hcat hT (r := r) hw h hi)
  | .semi r _ _ _, _, hw, h, _, ⟨i, _, hi, _, hp⟩ => by
    simp only [maxRowsK] at h; rw [hp.length_eq]
    exact Nat.le_trans (List.length_filter_le _ _) (maxRowsK_sound_all hcat hT (r := r) hw.1 h hi)
  | .window r _ _ _, _, hw, h, _, ⟨i, hi, s, hs, _, o, hp, ho⟩ => by
    simp only [maxRowsK] at h
    rw [hp.length_eq, windowRowsA_length ho, hs.length_eq]
    exact maxRowsK_sound_all hcat hT (r := r) hw.1 h hi
  | .fetch r _ cnt, n, hw, h, _, ⟨i, hi, rfl⟩ => by
    cases cnt with
    | none =>
      simp only [maxRowsK] at h
      have := maxRowsK_sound_all hcat hT (r := r) hw h hi
      simp only [List.length_drop]; omega
    | some k =>
      cases hr : r.maxRowsK cat T with
      | none =>
        simp only [maxRowsK, hr, Option.some.injEq] at h
        subst h; simp only [List.length_take]; exact Nat.min_le_left _ _
      | some m =>
        simp only [maxRowsK, hr, Option.some.injEq] at h
        subst h
        have := maxRowsK_sound_all hcat hT (r := r) hw hr hi
        simp only [List.length_take, List.length_drop]; omega
  | .cross a b, n, hw, h, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [maxRowsK, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨na, ha, nb, hb, rfl⟩ := h
    rw [hp.length_eq, length_crossRows]
    exact Nat.mul_le_mul (maxRowsK_sound_all hcat hT hw.1 ha hx)
      (maxRowsK_sound_all hcat hT hw.2 hb hy)
  | .join a b .inner on, n, hw, h, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [maxRowsK] at h
    rw [hp.length_eq]
    split at h
    · -- Each left row has at most one partner.
      rename_i hk
      have hkey : KeyOn (Rel.joinCols cat a b on) y := by
        simpa using hT b _ [] hk hw.2.1 hy
      have hd : determines on (a.arity cat) (Rel.joinCols cat a b on) = true := by
        simp [determines, Rel.joinCols, List.all_filter]
      simp only [crossRows, List.filter_flatMap]
      refine Nat.le_trans (length_flatMap_le (k := 1) fun r hr =>
        partners_le_one (Rel.orderAllowed_arity hcat hw.1 hx r hr) hkey hd) ?_
      rw [Nat.mul_one]; exact maxRowsK_sound_all hcat hT hw.1 h hx
    · simp only [Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
      obtain ⟨na, ha, nb, hb, rfl⟩ := h
      exact Nat.le_trans (List.length_filter_le _ _)
        (by rw [length_crossRows]
            exact Nat.mul_le_mul (maxRowsK_sound_all hcat hT hw.1 ha hx)
              (maxRowsK_sound_all hcat hT hw.2.1 hb hy))
  | .join _ _ .left _, _, _, h, _, _ => by simp [maxRowsK] at h
  | .unionAll a b, n, hw, h, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [maxRowsK, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨na, ha, nb, hb, rfl⟩ := h
    rw [hp.length_eq, List.length_append]
    exact Nat.add_le_add (maxRowsK_sound_all hcat hT hw.1 ha hx)
      (maxRowsK_sound_all hcat hT hw.2.1 hb hy)
  | .aggregate r gs _, n, hw, h, _, ⟨i, hi, o, hp, ho⟩ => by
    simp only [maxRowsK] at h
    rw [hp.length_eq]
    unfold aggOrderAllowed at ho
    split at h
    · rename_i hg
      simp only [Option.some.injEq] at h; subst h
      simp only [hg, ite_true] at ho
      obtain ⟨_, rfl, _⟩ := ho; exact Nat.le_refl _
    · rename_i hg
      simp only [hg, Bool.false_eq_true, ite_false] at ho
      obtain ⟨ks, hks, ho⟩ := ho
      rw [← ho.length_eq]
      exact Nat.le_trans hks.length_le (by simpa using maxRowsK_sound_all hcat hT (r := r) hw.1 h hi)
  | .unnest _ _, _, _, h, _, _ => by simp [maxRowsK] at h

/-- Each read of a table with a row cap, as a `FETCH` of at most that many
rows. On tables within their caps it changes nothing (`Rel.capReads_eval`),
and `Rel.maxRows` sees the caps. -/
def Rel.capReads (caps : String → Option Nat) : Rel → Rel
  | .read t => match caps t with
    | some n => .fetch (.read t) 0 (some n)
    | none => .read t
  | .values n rows => .values n rows
  | .filter r c => .filter (r.capReads caps) c
  | .project r es => .project (r.capReads caps) es
  | .emit r m => .emit (r.capReads caps) m
  | .cross a b => .cross (a.capReads caps) (b.capReads caps)
  | .join a b ty on => .join (a.capReads caps) (b.capReads caps) ty on
  | .fetch r o c => .fetch (r.capReads caps) o c
  | .unionAll a b => .unionAll (a.capReads caps) (b.capReads caps)
  | .window r p s fns => .window (r.capReads caps) p s fns
  | .semi a b anti on => .semi (a.capReads caps) (b.capReads caps) anti on
  | .orderBy r k => .orderBy (r.capReads caps) k
  | .distinct r => .distinct (r.capReads caps)
  | .aggregate r gs ms => .aggregate (r.capReads caps) gs ms
  | .unnest r c => .unnest (r.capReads caps) c

omit [Boxes.Ambient] in
/-- Without caps the reads stay as they are. -/
theorem Rel.capReads_none (r : Rel) : r.capReads (fun _ => none) = r := by
  induction r <;> simp_all [Rel.capReads]

omit [Boxes.Ambient] in
theorem Rel.capReads_arity (caps : String → Option Nat) (cat : Catalog) :
    ∀ r : Rel, (r.capReads caps).arity cat = r.arity cat
  | .read t => by unfold capReads; split <;> rfl
  | .values _ _ => rfl
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .semi r _ _ _ => by
    simp only [capReads, arity]; exact capReads_arity caps cat r
  | .project r es => by simp only [capReads, arity, capReads_arity caps cat r]
  | .emit _ _ => rfl
  | .cross a b | .join a b _ _ => by
    simp only [capReads, arity, capReads_arity caps cat a, capReads_arity caps cat b]
  | .unionAll a _ => by simp only [capReads, arity, capReads_arity caps cat a]
  | .window r _ _ _ => by simp only [capReads, arity, capReads_arity caps cat r]
  | .aggregate _ _ _ => rfl
  | .unnest r _ => by simp only [capReads, arity, capReads_arity caps cat r]

omit [Boxes.Ambient] in
theorem Rel.capReads_wf {cat : Catalog} {caps : String → Option Nat} :
    ∀ {r : Rel}, r.WF cat → (r.capReads caps).WF cat
  | .read t, h => by unfold capReads; split <;> trivial
  | .values _ _, h => h
  | .filter r _, h | .project r _, h | .emit r _, h | .window r _ _ _, h | .orderBy r _, h
  | .aggregate r _ _, h | .unnest r _, h => by
    simp only [capReads, WF, capReads_arity] at h ⊢
    exact ⟨capReads_wf h.1, h.2⟩
  | .fetch r _ _, h | .distinct r, h => by
    simp only [capReads, WF] at h ⊢
    exact capReads_wf (r := r) h
  | .cross a b, h => ⟨capReads_wf h.1, capReads_wf h.2⟩
  | .unionAll a b, h | .semi a b _ _, h | .join a b _ _, h => by
    simp only [capReads, WF, capReads_arity] at h ⊢
    exact ⟨capReads_wf h.1, capReads_wf h.2.1, h.2.2⟩

/-- **Capping reads changes nothing** on tables within their caps. -/
theorem Rel.capReads_eval {caps : String → Option Nat} {cat : Catalog}
    (h : ∀ t n, caps t = some n → (cat t).rows.length ≤ n) :
    ∀ r : Rel, (r.capReads caps).eval cat = r.eval cat
  | .read t => by
    unfold capReads
    split
    · rename_i n hn
      simp only [eval, List.drop_zero]
      exact List.take_of_length_le (h t n hn)
    · rfl
  | .values _ _ => rfl
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .window r _ _ _ | .unnest r _ | .aggregate r _ _ => by
    simp only [capReads, eval, capReads_eval h r]
  | .cross a b | .unionAll a b | .semi a b _ _ => by
    simp only [capReads, eval, capReads_eval h a, capReads_eval h b]
  | .join a b ty _ => by
    cases ty <;> simp only [capReads, eval, capReads_eval h a, capReads_eval h b,
      capReads_arity caps cat b]

/-- The mean of the doubles `cs`, as `AggFn.avg` computes it. -/
def avgCode (cs : List Int) : Int := floatAvgCR (cs.map .float)

/-- The signs a `SUM` (`avg = false`) or an `AVG` of doubles in `b` keeps
(`floatSumCR_sign`): non-negative values give a non-negative result, and
non-positive ones a non-positive result, whatever the values' bounds. -/
def signBound (b : Bound) : Bound :=
  ⟨b.lo.bind fun l => if 0 ≤ l then some 0 else none,
   b.hi.bind fun h => if h ≤ 0 then some 0 else none⟩

omit [Boxes.Ambient] in
theorem signBound_sound {avg : Bool} {b : Bound} {cs : List Int}
    (hne : cs ≠ []) (hb : ∀ c ∈ cs, b.Mem (FloatCode.canon c)) :
    (signBound b).Mem (if avg then avgCode cs else floatSumCR (cs.map .float)) := by
  obtain ⟨blo, bhi⟩ := b
  have hsign := floatSumCR_sign hne
  constructor
  · intro l hl
    simp only [signBound, Option.bind_eq_some_iff] at hl
    obtain ⟨l', hl', h⟩ := hl
    split at h
    · rename_i h0
      cases h
      have := (hsign.1 fun c hc => Int.le_trans h0 ((hb c hc).1 l' hl'))
      cases avg <;> simp only [Bool.false_eq_true, ↓reduceIte, avgCode] <;> omega
    · simp at h
  · intro u hu
    simp only [signBound, Option.bind_eq_some_iff] at hu
    obtain ⟨u', hu', h⟩ := hu
    split at h
    · rename_i h0
      cases h
      have := (hsign.2 fun c hc => Int.le_trans ((hb c hc).2 u' hu') h0)
      cases avg <;> simp only [Bool.false_eq_true, ↓reduceIte, avgCode] <;> omega
    · simp at h

/-- The codes a `SUM` (`avg = false`) or an `AVG` of finite doubles in `b`
lies in, as D25 rounds once: the exact sum (mean) lies between the bounds'
values times the count (the bounds' values), and rounding is monotone
(`FloatCode.ofExact_mono`), so the result lies between the bounds' values
rounded, the bounds themselves where they are doubles. A mean needs no row
count; a sum needs `rows`. -/
def crBound (avg : Bool) (b : Bound) (rows : Option Nat) : Bound :=
  match b.lo, b.hi with
  | some cl, some ch =>
    if FloatCode.negInf < cl ∧ ch < FloatCode.posInf then
      let lo := FloatCode.scaled cl
      let hi := FloatCode.scaled ch
      if avg then ⟨some (FloatCode.ofExact lo), some (FloatCode.ofExact hi)⟩
      else match rows with
        | some n =>
          ⟨some (FloatCode.ofExact (min lo (n * lo))), some (FloatCode.ofExact (max hi (n * hi)))⟩
        | none => Bound.top
    else Bound.top
  | _, _ => Bound.top

omit [Boxes.Ambient] in
theorem crBound_sound {avg : Bool} {b : Bound} {rows : Option Nat} {cs : List Int}
    (hne : cs ≠ []) (hb : ∀ c ∈ cs, b.Mem (FloatCode.canon c)) (hrows : ∀ n, rows = some n → cs.length ≤ n) :
    (crBound avg b rows).Mem (if avg then avgCode cs else floatSumCR (cs.map .float)) := by
  obtain ⟨blo, bhi⟩ := b
  rcases blo with _ | cl
  · exact Bound.mem_top _
  rcases bhi with _ | ch
  · exact Bound.mem_top _
  simp only [crBound]
  split
  · rename_i hfin
    have hfin' : ∀ c ∈ cs, FloatCode.IsFin (FloatCode.canon c) := fun c hc =>
      ⟨by have := (hb c hc).1 cl rfl; omega, by have := (hb c hc).2 ch rfl; omega⟩
    have hsc : ∀ c ∈ cs, FloatCode.scaled cl ≤ FloatCode.scaled (FloatCode.canon c) ∧
        FloatCode.scaled (FloatCode.canon c) ≤ FloatCode.scaled ch := fun c hc =>
      ⟨FloatCode.scaled_mono ((hb c hc).1 cl rfl), FloatCode.scaled_mono ((hb c hc).2 ch rfl)⟩
    have hk : 0 < cs.length := List.length_pos_iff.mpr hne
    have ⟨s1, s2⟩ := exactSum_bounds hsc
    cases avg
    · simp only [Bool.false_eq_true, ↓reduceIte, floatSumCR, nonFinite_of_fin hfin',
        Option.getD_none]
      split
      · rename_i n
        have hn := hrows n rfl
        generalize FloatCode.scaled cl = lo at s1 s2 ⊢
        generalize FloatCode.scaled ch = hi at s1 s2 ⊢
        generalize exactSum (cs.map .float) = S at s1 s2 ⊢
        generalize cs.length = k at hk hn s1 s2
        have hmin : min lo (n * lo) ≤ k * lo := by
          by_cases h0 : 0 ≤ lo
          · have := Int.mul_le_mul_of_nonneg_right (show (1 : Int) ≤ k by omega) h0; omega
          · have := Int.mul_le_mul_of_nonpos_right (show (k : Int) ≤ n by omega) (by omega : lo ≤ 0)
            omega
        have hmax : k * hi ≤ max hi (n * hi) := by
          by_cases h0 : 0 ≤ hi
          · have := Int.mul_le_mul_of_nonneg_right (show (k : Int) ≤ n by omega) h0; omega
          · have := Int.mul_le_mul_of_nonpos_right (show (1 : Int) ≤ k by omega) (by omega : hi ≤ 0)
            omega
        exact ⟨fun l hl => by cases hl; exact FloatCode.ofExact_mono (by omega),
          fun u hu => by cases hu; exact FloatCode.ofExact_mono (by omega)⟩
      · exact Bound.mem_top _
    · simp only [↓reduceIte, avgCode, floatAvgCR, nonFinite_of_fin hfin', Option.getD_none,
        List.length_map]
      refine ⟨fun l hl => ?_, fun u hu => ?_⟩
      · cases hl
        rw [← FloatCode.ofExactDiv_mul _ hk]
        exact FloatCode.ofExactDiv_mono hk s1
      · cases hu
        rw [← FloatCode.ofExactDiv_mul _ hk]
        exact FloatCode.ofExactDiv_mono hk s2
  · exact Bound.mem_top _

/-- The codes a `SUM` (`avg = false`) or an `AVG` of doubles in `b` lies in:
D25's single rounding (`crBound`), and the sign where the values have no
finite bound or a `SUM` no row count (`signBound`). #85's tolerance around
the exact result (`floatSumCR_mem`, `floatAvgCR_mem`) holds too, and adds
nothing: where it applies, the bounds are finite and `crBound` lies within
it. -/
def floatBound (avg : Bool) (b : Bound) (rows : Option Nat) : Bound :=
  (signBound b).meet (crBound avg b rows)

omit [Boxes.Ambient] in
theorem floatBound_sound {avg : Bool} {b : Bound} {rows : Option Nat} {cs : List Int}
    (hne : cs ≠ []) (hb : ∀ c ∈ cs, b.Mem (FloatCode.canon c)) (hrows : ∀ n, rows = some n → cs.length ≤ n) :
    (floatBound avg b rows).Mem (if avg then avgCode cs else floatSumCR (cs.map .float)) :=
  Bound.mem_meet (signBound_sound hne hb) (crBound_sound hne hb hrows)
/-- A measure over rows described by `env` and `fs`: a count is a natural
number, at most `rows`, a sum of integers keeps their sign, `MIN`, `MAX` and
an integer `AVG` are within the argument's values, and the other measures are
doubles. All but `COUNT` may be NULL, unless the rows are not empty
(`nonEmpty`: a group's, or an input with a row, #372, ruling 391) and the
argument has a value. -/
def Measure.abs (env : List AVal) (fs : List Fact) (m : Measure) (nonEmpty : Bool := false)
    (rows : Option Nat := none) : AVal :=
  let a := m.arg.absD env fs
  -- The rows are not empty (`nonEmpty`), so a measure of a never-NULL argument
  -- without a filter has a value: `COUNT(*)` per group is at least 1.
  let valued := nonEmpty && m.filter.isNone && !a.null
  match m.fn with
  -- With at most `rows` rows, at most that many (12e of #1608).
  | .count => { int := some ⟨some (if valued then 1 else 0), rows.map Int.ofNat⟩, nk := some .int }
  -- A sum is over at least one input (none: NULL), so with integer inputs
  -- it is at least the smallest one, if that is not negative.
  -- With at most `rows` rows, at most `rows` times the largest value (#470).
  | .sum =>
    let b := match a.int with
      | some b => (if a.unscaledOnly then sumBoundPos b else sumBound b).meet
          (match rows with
            | some n => sumCap b n
            | none => Bound.top)
      | none => Bound.top
    { null := !valued, int := some b, nk := sumKind a }
  -- Doubles round: within the proved error bound of the exact sum or mean
  -- when the values are finite and there are at most `rows` of them (#85).
  | .fsum =>
    let b := if a.kindOnly .float then floatBound false (a.int.getD Bound.top) rows else Bound.top
    { null := !valued, int := some b, nk := some .float }
  | .avg =>
    let b := if a.kindOnly .float then floatBound true (a.int.getD Bound.top) rows else Bound.top
    { null := !valued, int := some b, nk := some .float }
  -- Between the smallest and the largest value (`AggFn.iavg`, #237).
  | .iavg =>
    { null := !valued, int := some (if a.kindOnly .int then a.int.getD Bound.top else Bound.top),
      nk := some .int }
  | .cov _ | .corr => AVal.double
  -- Some double that is not negative (NaN is above every number), or NULL.
  | .var _ _ => { null := true, int := some ⟨some 0, none⟩, nk := some .float }
  | .bit _ => { null := true, int := some Bound.top, nk := some .int }
  | .min | .max => if valued then a else a.nullable
  -- One of the values, in the measure's order (#55).
  | .pick _ => a.nullable
  -- A string, or NULL without values.
  | .concat _ => { null := true, str := true }
  -- One of the values (#53).
  | .quantile false _ _ | .mode => a.nullable
  -- A double between two of the values: within the argument's interval.
  | .quantile true _ _ => { null := true, int := a.int, nk := some .float }
  -- A list of the argument's non-NULL values, at least one; NULL without (#925).
  | .collect =>
    { null := true, list := true, elems := some { a with null := false }, card := .ge 1 }
  -- A black box's laws over values; its `empty` value without (#325).
  | .bbox n => BlackBox.aggAbs n valued

/-- The bound on a node's input rows: the plan's own, `rows`, and also `cap`
when `sz` says to use the size hypothesis for relations (`Rel.Small`). -/
def capRows : (sz : Bool) → (cap : Nat) → (rows : Option Nat) → Option Nat
  | false, _, rows => rows
  | true, cap, rows => some (rows.elim cap (min cap))

omit [Boxes.Ambient] in
/-- `capRows` bounds `k` rows, when `k` is within the size hypothesis's bound
and within `rows`. -/
theorem le_capRows {sz : Bool} {cap : Nat} {rows : Option Nat} {k : Nat}
    (hcap : sz = true → k ≤ cap) (hrows : ∀ n, rows = some n → k ≤ n) :
    ∀ n, capRows sz cap rows = some n → k ≤ n := fun n h =>
  match sz, rows, h with
  | false, _, h => hrows n h
  | true, none, rfl => hcap rfl
  | true, some m, rfl => Nat.le_min.mpr ⟨hcap rfl, hrows m rfl⟩

/-- The most rows a window reads, by the size hypothesis: `Text.rowCap` (#4676). -/
def windowCap : Nat := 2 ^ 62

/-- The most rows an aggregate reads, by the size hypothesis: `COUNT(*)` of a
group is a BIGINT (#437). So a `COUNT` is at most this (#5642). -/
def aggCap : Nat := 2 ^ 63 - 1

/-- `ROW_NUMBER` and the ranks are positive integers, at most the rows of the
window's input where `rows` bounds them (`capRows`); `LAG`/`LEAD` read a
value of the same column of another input row, or give the default;
`FIRST_VALUE` and its like read one of a row of the frame, or give `NULL`
(#6545); `PERCENT_RANK` and `CUME_DIST` are doubles. An aggregate over a frame is
described like one over a group (`Measure.abs`), whose rows are some where each frame
holds its own row (`Frame.holdsSelf`, #7002). -/
def WinFn.abs (env : List AVal) (rows : Option Nat := none) : WinFn → AVal
  | .rowNumber | .rank _ | .denseRank _ | .ntile _ =>
    { int := some ⟨some 1, rows.map Int.ofNat⟩, nk := some .int }
  | .percentRank _ | .cumeDist _ => { int := some Bound.top, nk := some .float }
  -- An aggregate over a frame, rows of the input: a sum of non-negative
  -- integers is not negative, `MIN` and `MAX` are among the inputs (#229), and a
  -- `COUNT` is at most the input's rows (#5642).
  | .agg m _ fr => m.abs env [] fr.holdsSelf rows
  | .firstValue c _ _ | .lastValue c _ _ | .nthValue c _ _ _ => (env.getD c AVal.top).nullable
  | .lag c _ d | .lead c _ d => (env.getD c AVal.top).join (AVal.ofValue d)

/-- A measure under an engine's approximate choices (`approx`, #2539 C1): at the
options `AggFn.AllowedP` interprets (`aggInterpreted`) the engine may take another
algorithm than the reference's. A double `SUM` or `AVG` is some double (NULL without
values): `SumOrder` bounds a compensated or constant-run sum only where `SumBound`'s
premises hold. A continuous quantile is a double or NULL. A variance, covariance or
correlation may be any value: `varStat`, `covStat` and `corrStat` leave finite inputs
that `fits` rejects open. Every other measure is as `Measure.abs` describes it. -/
def Measure.absA (env : List AVal) (fs : List Fact) (m : Measure) (nonEmpty : Bool := false)
    (rows : Option Nat := none) (approx : Bool := false) : AVal :=
  match approx, m.fn with
  | true, .fsum | true, .avg =>
    { null := !(nonEmpty && m.filter.isNone && !(m.arg.absD env fs).null), int := some Bound.top,
      nk := some .float }
  | true, .quantile true _ _ => AVal.double
  | true, .var _ _ | true, .cov _ | true, .corr => AVal.top
  | _, _ => m.abs env fs nonEmpty rows

/-- A window function under an engine's approximate choices: a double `SUM` or `AVG`
over a frame may be kept as a sliding sum (`SlidingSum`), which the model leaves
any value; another aggregate over a frame is `Measure.absA`'s. -/
def WinFn.absA (approx : Bool) (env : List AVal) (rows : Option Nat := none) (f : WinFn) :
    AVal :=
  match approx, f with
  | true, .agg m _ fr =>
    if m.fn = .fsum ∨ m.fn = .avg then AVal.top else m.absA env [] fr.holdsSelf rows true
  | _, _ => f.abs env rows

@[simp] theorem Measure.absA_false (env : List AVal) (fs : List Fact) (m : Measure) (nonEmpty : Bool)
    (rows : Option Nat) : m.absA env fs nonEmpty rows false = m.abs env fs nonEmpty rows := rfl

@[simp] theorem WinFn.absA_false (env : List AVal) (rows : Option Nat) :
    WinFn.absA false env rows = WinFn.abs env rows := rfl

/-- The `ratio` fact of a `SUM` in column `s` and a `COUNT` in column `c` of the
same values, which a decimal `AVG` divides (#237): the sum is of as many
integers as the count, each within the bound `env` and `fs` give the values. -/
def ratioPair (s c : Nat) (env : List AVal) (fs : List Fact) (mi mj : Measure) : List Fact :=
  let a := mi.arg.absD env fs
  if mi.fn = .sum ∧ mj.fn = .count ∧ mj.arg = mi.arg ∧ mj.filter = mi.filter ∧
      mj.distinct = mi.distinct ∧ a.unscaledOnly = true then
    match a.int with
    | some b => [.ratio s c b]
    | none => []
  else []

/-- `ratio` facts for an aggregate's sums and counts of the same values
(`Parse.decimalAvgs`). -/
def ratioFacts (g : Nat) (env : List AVal) (fs : List Fact) (ms : List Measure) : List Fact :=
  (List.range ms.length).flatMap fun i => (List.range ms.length).flatMap fun j =>
    match ms[i]?, ms[j]? with
    | some mi, some mj => ratioPair (g + i) (g + j) env fs mi mj
    | _, _ => []

/-- `ratioFacts`, as compiled code runs it: only a `SUM` has a ratio to a count. -/
def ratioFactsOnce (g : Nat) (env : List AVal) (fs : List Fact) (ms : List Measure) : List Fact :=
  pairsAt ms (·.fn = .sum) fun i mi j mj => ratioPair (g + i) (g + j) env fs mi mj

omit [Boxes.Ambient] in
@[csimp] theorem ratioFacts_csimp : @ratioFacts = @ratioFactsOnce := by
  funext _ g env fs ms
  unfold ratioFacts ratioFactsOnce
  refine Eq.trans ?_ <| pairsAt_eq ms _ (fun i mi j mj => ratioPair (g + i) (g + j) env fs mi mj)
    fun i mi j mj h => ?_
  · congr 1; funext i; congr 1; funext j
    cases ms[i]? <;> cases ms[j]? <;> rfl
  · simp only [decide_eq_false_iff_not] at h
    simp [ratioPair, h]

/-- `ratio` facts for a window's sums and counts of the same values over the
same frame: the `SUM` and `COUNT` of a decimal `AVG` over a window
(`Parse.parseWindowProject`, #2015). -/
def winRatioFacts (g : Nat) (env : List AVal) (fs : List Fact) (fns : List WinFn) : List Fact :=
  (List.range fns.length).flatMap fun i => (List.range fns.length).flatMap fun j =>
    match fns[i]?, fns[j]? with
    | some (WinFn.agg mi si fi), some (WinFn.agg mj sj fj) =>
      if sj = si ∧ fj = fi then ratioPair (g + i) (g + j) env fs mi mj else []
    | _, _ => []

/-- The right side's columns of a left join (ruling 391): its own description
where every left row meets one of its rows, that is where the condition is the
literal `TRUE` and it has at least `min ≥ 1` rows, as a scalar subquery's
aggregate does; else nullable, for the left rows the join pads. The bound
`min` is trusted on strict plans only (ruling 442): a lower bound on rows is the
one part of the knowledge that fewer rows do not keep (`Knowledge.Mem.sublist`).
`Rel.loose` keeps no left join on its condition: its padded rows are a join on
`FALSE`, read here as nullable. -/
def leftJoinRight (on : Expr) (min : Nat) (env : List AVal) : List AVal :=
  match on with
  | .lit (.bool true) => if 1 ≤ min then env else env.map AVal.nullable
  | _ => env.map AVal.nullable

omit [Boxes.Ambient] in
@[simp] theorem leftJoinRight_length (on : Expr) (min : Nat) (env : List AVal) :
    (leftJoinRight on min env).length = env.length := by
  unfold leftJoinRight; split <;> (try split) <;> simp

/-- An aggregate's measures are over rows that are not empty: a group's, or
the whole input of one without groups when it has a row (`minRows`, ruling 391). -/
def aggNonEmpty (gs : List Expr) (min : Nat) : Bool := !gs.isEmpty || decide (1 ≤ min)

omit [Boxes.Ambient] in
/-- Where `aggNonEmpty` holds, the aggregate groups or its input has a row. -/
theorem aggNonEmpty_ne {α : Type} {gs : List Expr} {min : Nat} {rows : List α}
    (h : aggNonEmpty gs min = true) (hm : min ≤ rows.length) : gs ≠ [] ∨ rows ≠ [] := by
  cases gs with
  | cons _ _ => exact .inl (by simp)
  | nil =>
    refine .inr fun h0 => ?_
    subst h0
    simp only [aggNonEmpty, List.isEmpty_nil, Bool.not_true, Bool.false_or,
      decide_eq_true_eq] at h
    simp only [List.length_nil] at hm
    omega

/-- The columns `env` describes, joined with the values of one more row. -/
def AVal.joinRow : List AVal → Row → List AVal
  | [], _ => []
  | a :: env, row => a.join (AVal.ofValue (row.headD .null)) :: AVal.joinRow env row.tail

/-- The `n` columns of a `VALUES`: each the join of the values its rows write (#5415). One pass
over the rows. -/
def AVal.ofRows (n : Nat) (rows : List Row) : List AVal :=
  rows.foldl AVal.joinRow (List.replicate n AVal.bot)

omit [Boxes.Ambient] in
theorem AVal.joinRow_length : ∀ (env : List AVal) (row : Row),
    (AVal.joinRow env row).length = env.length
  | [], _ => rfl
  | _ :: env, row => congrArg (· + 1) (AVal.joinRow_length env row.tail)

omit [Boxes.Ambient] in
theorem AVal.ofRows_length (n : Nat) (rows : List Row) : (AVal.ofRows n rows).length = n := by
  suffices h : ∀ (rows : List Row) (env : List AVal),
      (rows.foldl AVal.joinRow env).length = env.length by
    rw [AVal.ofRows, h, List.length_replicate]
  intro rows
  induction rows with
  | nil => exact fun _ => rfl
  | cons row rows ih => exact fun env => (ih _).trans (AVal.joinRow_length env row)

mutual
/-- Abstract evaluation. `A t` describes the columns of table `t`; `F t` holds
facts about its rows; `L t` is a lower bound on its rows (`Rel.minRows`).
Computed columns use the facts of their input. -/
def Rel.aeval (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (sz : Bool := false) (approx : Bool := false) (L : String → Nat := fun _ => 0) :
    Rel → List AVal
  | .read t => useFacts (F t) (fit (cat t).arity (A t))
  | .values n rows => AVal.ofRows n rows
  | .filter r c => useFacts (r.facts cat F T ++ c.factsOf) (c.refine (r.aeval cat A F T sz approx L))
  -- The input's description is bound once: inside the lambda it would be
  -- recomputed per expression, exponentially in the depth of projections (#825).
  | .project r es =>
      let env := r.aeval cat A F T sz approx L
      let fs := r.facts cat F T ++ r.ratioPart cat A F T sz approx L
      env ++ es.map (·.absF env fs)
  | .emit r m => m.map ((r.aeval cat A F T sz approx L).getD · AVal.top)
  | .cross a b => a.aeval cat A F T sz approx L ++ b.aeval cat A F T sz approx L
  | .join a b .inner on => on.refine (a.aeval cat A F T sz approx L ++ b.aeval cat A F T sz approx L)
  | .join a b .left on =>
      a.aeval cat A F T sz approx L ++ leftJoinRight on (b.minRows L) (b.aeval cat A F T sz approx L)
  | .fetch r _ _ => r.aeval cat A F T sz approx L
  | .unionAll a b => List.zipWith AVal.join (a.aeval cat A F T sz approx L) (b.aeval cat A F T sz approx L)
  | .window r _ _ fns =>
      let env := r.aeval cat A F T sz approx L
      -- The window's input rows bound its ranks, as the aggregate's bound its counts.
      let n := capRows sz windowCap (if approx then r.maxRows else r.maxRowsK cat T)
      env ++ fns.map (WinFn.absA approx env n)
  | .semi a _ _ _ => a.aeval cat A F T sz approx L
  | .orderBy r _ | .distinct r => r.aeval cat A F T sz approx L
  -- An element of the column's list in its place (#925).
  | .unnest r c =>
      let env := r.aeval cat A F T sz approx L
      env.set c (env.getD c AVal.top).elemsOf
  | .aggregate r gs ms =>
      let env := r.aeval cat A F T sz approx L
      let fs := r.facts cat F T
      -- The keyed bound reads `T`'s keys, which hold on `Rel.eval`'s rows, not on
      -- an approximate run's (`Rel.AllowedI`): there the product bound stays.
      let n := capRows sz aggCap (if approx then r.maxRows else r.maxRowsK cat T)
      gs.map (·.absD env fs) ++ ms.map fun m => Measure.absA env fs m (aggNonEmpty gs (r.minRows L)) n approx

/-- Facts about an aggregate's or a window's rows that need its input's
description: the `ratio` facts of its sums and counts, for the decimal `AVG`s a
projection divides (#237, #2015). -/
def Rel.ratioPart (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (sz : Bool := false) (approx : Bool := false)
    (L : String → Nat := fun _ => 0) : Rel → List Fact
  | .aggregate r gs ms => ratioFacts gs.length (r.aeval cat A F T sz approx L) (r.facts cat F T) ms
  | .window r _ _ fns => winRatioFacts (r.arity cat) (r.aeval cat A F T sz approx L) (r.facts cat F T) fns
  | _ => []
end

/-! ### One pass (#903)

`Rel.aeval` asks its input for its facts at every filter and projection, and
`Rel.facts` and `Rel.arity` walk the input again each time: a plan of depth
`d` is walked `O(d)` times per node. `Rel.lane` computes the arity, facts,
description, `ratio` facts and row bound of every subplan once, bottom-up,
from its inputs' lanes. `Rel.lane_eq` proves each field is the analysis it
replaces, and the `@[csimp]` lemmas make compiled code run the lane wherever
it calls `Rel.aeval` or `Rel.ratioPart`. Proofs keep reasoning about the
definitions above. -/

/-- The analyses of one subplan, computed together. -/
structure Rel.Lane where
  arity : Nat
  facts : List Fact
  env : List AVal
  ratio : List Fact
  rows : Option Nat
  /-- `Rel.minRows`. -/
  least : Nat
  deriving Inhabited

/-- One node's lane from its inputs' lanes (`l`, `l₂`; unused ones are ignored). -/
def Rel.laneStep (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (sz approx : Bool) (L : String → Nat) : Rel → Rel.Lane → Rel.Lane → Rel.Lane
  | .read t, _, _ => ⟨(cat t).arity, F t, useFacts (F t) (fit (cat t).arity (A t)), [], none, L t⟩
  | .values n rows, _, _ => ⟨n, [], AVal.ofRows n rows, [], some rows.length,
      rows.length⟩
  | .filter _ c, l, _ =>
      ⟨l.arity, l.facts ++ c.factsOf, useFacts (l.facts ++ c.factsOf) (c.refine l.env), [], l.rows, 0⟩
  | .project _ es, l, _ =>
      ⟨l.arity + es.length,
        (l.facts.filter (·.inRange l.arity)).flatMap (Fact.rename (copyCols l.arity es)) ++
          linFacts l.arity l.arity es,
        l.env ++ es.map (·.absF l.env (l.facts ++ l.ratio)), [], l.rows, l.least⟩
  | .emit _ m, l, _ =>
      ⟨m.length, l.facts.flatMap (Fact.rename (positions m)), m.map (l.env.getD · AVal.top), [],
        l.rows, l.least⟩
  | .cross _ _, la, lb =>
      ⟨la.arity + lb.arity, la.facts.filter (·.inRange la.arity) ++ lb.facts.map (·.shift la.arity),
        la.env ++ lb.env, [], la.rows.bind fun n => lb.rows.map (n * ·), la.least * lb.least⟩
  | .join _ b .inner on, la, lb =>
      ⟨la.arity + lb.arity,
        la.facts.filter (·.inRange la.arity) ++ lb.facts.map (·.shift la.arity) ++ on.factsOf,
        on.refine (la.env ++ lb.env), [],
        if !approx && T b ((List.range lb.arity).filter (determinedCol on la.arity)) [] then la.rows
        else la.rows.bind fun n => lb.rows.map (n * ·), 0⟩
  | .join _ _ .left on, la, lb =>
      ⟨la.arity + lb.arity,
        la.facts.filter (·.inRange la.arity) ++
          (lb.facts.filter Fact.intsOnly).map (·.shift la.arity) ++
          on.factsOf.filter (·.rightOf la.arity),
        la.env ++ leftJoinRight on lb.least lb.env, [], none, la.least⟩
  | .fetch _ _ cnt, l, _ =>
      ⟨l.arity, l.facts, l.env, [], (match cnt, l.rows with
        | some k, some n => some (min k n)
        | some k, none => some k
        | none, n => n), 0⟩
  | .unionAll _ _, la, lb =>
      ⟨la.arity, la.facts.filter (lb.facts.contains ·), List.zipWith AVal.join la.env lb.env, [],
        la.rows.bind fun n => lb.rows.map (n + ·), la.least + lb.least⟩
  | .window r part sort fns, l, _ =>
      ⟨l.arity + fns.length,
        l.facts.filter (·.inRange l.arity) ++ winFacts part sort (T r part sort) l.arity fns,
        l.env ++ fns.map (WinFn.absA approx l.env (capRows sz windowCap l.rows)), winRatioFacts l.arity l.env l.facts fns, l.rows,
        l.least⟩
  | .semi _ _ _ _, l, _ =>
      ⟨l.arity, l.facts, l.env, [], l.rows, 0⟩
  | .orderBy _ _, l, _ =>
      ⟨l.arity, l.facts, l.env, [], l.rows, l.least⟩
  | .distinct _, l, _ =>
      ⟨l.arity, l.facts.filter Fact.classSafe, l.env, [], l.rows, min 1 l.least⟩
  | .aggregate _ gs ms, l, _ =>
      ⟨gs.length + ms.length, aggFacts gs.length ms,
        gs.map (·.absD l.env l.facts) ++
          (let n := capRows sz aggCap l.rows
          ms.map fun m => Measure.absA l.env l.facts m (aggNonEmpty gs l.least) n approx),
        ratioFacts gs.length l.env l.facts ms, if gs.isEmpty then some 1 else l.rows,
        if gs.isEmpty then 1 else min 1 l.least⟩
  | .unnest _ c, l, _ =>
      ⟨l.arity, [], l.env.set c (l.env.getD c AVal.top).elemsOf, [], none, 0⟩


/-- The analyses of every subplan in one bottom-up pass. -/
def Rel.lane (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (sz approx : Bool) (L : String → Nat) : Rel → Rel.Lane
  | r@(.filter a _) | r@(.project a _) | r@(.emit a _) | r@(.fetch a _ _) | r@(.window a _ _ _)
  | r@(.semi a _ _ _) | r@(.orderBy a _) | r@(.distinct a) | r@(.aggregate a _ _) | r@(.unnest a _) =>
      r.laneStep cat A F T sz approx L (a.lane cat A F T sz approx L) default
  | r@(.cross a b) | r@(.join a b _ _) | r@(.unionAll a b) =>
      r.laneStep cat A F T sz approx L (a.lane cat A F T sz approx L) (b.lane cat A F T sz approx L)
  | r@(.read _) | r@(.values _ _) => r.laneStep cat A F T sz approx L default default

/-- **The lane is the analyses**, field by field. -/
theorem Rel.lane_eq (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (sz approx : Bool) (L : String → Nat) (r : Rel) :
    r.lane cat A F T sz approx L = ⟨r.arity cat, r.facts cat F T, r.aeval cat A F T sz approx L,
      r.ratioPart cat A F T sz approx L, if approx then r.maxRows else r.maxRowsK cat T,
      r.minRows L⟩ := by
  cases approx <;> induction r with
  | join a b ty on iha ihb =>
    cases ty <;> simp only [Rel.lane, Rel.laneStep, iha, ihb, Rel.arity, Rel.facts, Rel.aeval, Rel.ratioPart,
      Rel.maxRows, Rel.maxRowsK, Rel.minRows, Rel.joinCols, Bool.not_true, Bool.not_false, Bool.false_and,
      Bool.true_and, Bool.false_eq_true, ite_false, ite_true] <;> rfl
  | fetch r _ cnt ih =>
    cases cnt <;> simp only [Rel.lane, Rel.laneStep, ih, Rel.arity, Rel.facts, Rel.aeval, Rel.ratioPart,
      Rel.maxRows, Rel.maxRowsK, Rel.minRows, Bool.false_eq_true, ite_false, ite_true]
  | _ => simp_all only [Rel.lane, Rel.laneStep, Rel.arity, Rel.facts, Rel.aeval, Rel.ratioPart,
      Rel.maxRows, Rel.maxRowsK, Rel.minRows, Bool.false_eq_true, ite_false, ite_true]

/-- `Rel.aeval` by the lane. -/
def Rel.aevalLane (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (sz : Bool := false) (approx : Bool := false)
    (L : String → Nat := fun _ => 0) (r : Rel) : List AVal :=
  (r.lane cat A F T sz approx L).env

/-- `Rel.ratioPart` by the lane. -/
def Rel.ratioPartLane (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (sz : Bool := false) (approx : Bool := false)
    (L : String → Nat := fun _ => 0) (r : Rel) : List Fact :=
  (r.lane cat A F T sz approx L).ratio

omit [Boxes.Ambient] in
@[csimp] theorem Rel.aeval_csimp : @Rel.aeval = @Rel.aevalLane := by
  funext _ cat A F T sz approx L r; simp only [Rel.aevalLane, Rel.lane_eq]

omit [Boxes.Ambient] in
@[csimp] theorem Rel.ratioPart_csimp : @Rel.ratioPart = @Rel.ratioPartLane := by
  funext _ cat A F T sz approx L r; simp only [Rel.ratioPartLane, Rel.lane_eq]

-- `ROW_NUMBER` over three rows is at most 3, under the size hypothesis or
-- without it, on the exact and the approximate path (#4676).
#guard letI := Boxes.Ambient.none
  [(false, false), (true, false), (false, true), (true, true)].all fun (sz, approx) =>
    (((Rel.window (.values 1 [[.int 1], [.int 2], [.int 3]]) [] [] [.rowNumber]).aeval
      (fun _ => ⟨0, []⟩) (fun _ => []) (fun _ => []) (fun _ _ _ => false) sz approx).getD 1
      AVal.top).int == some ⟨some 1, some 3⟩

-- A `COUNT` of a table's rows is at most what the size hypothesis allows, and has no
-- bound without it, over a group and over a window (#5642).
#guard letI := Boxes.Ambient.none
  let count : Measure := { fn := .count, arg := .lit (.int 1) }
  let hi (r : Rel) (sz approx : Bool) : Option Bound := ((r.aeval (fun _ => ⟨1, []⟩)
    (fun _ => []) (fun _ => []) (fun _ _ _ => false) sz approx).getLastD AVal.top).int
  [false, true].all fun approx =>
    hi (.aggregate (.read "t") [] [count]) true approx == some ⟨some 0, some (2 ^ 63 - 1)⟩ &&
      hi (.aggregate (.read "t") [] [count]) false approx == some ⟨some 0, none⟩ &&
      hi (.window (.read "t") [] [] [.agg count [] .all]) true approx ==
        some ⟨some 1, some Text.rowCap⟩

-- A `VALUES` is described by its own rows: `r + 100` over 0 to 2 lies in [100, 102], a NULL row
-- leaves the column nullable, and `VALUES (2147483647)` says so (#5415).
#guard letI := Boxes.Ambient.none
  let col (rows : List Row) : AVal := ((Rel.values 1 rows).aeval
    (fun _ => ⟨0, []⟩) (fun _ => []) (fun _ => []) (fun _ _ _ => false)).getD 0 AVal.top
  let ints := col [[.int 0], [.int 2], [.int 1]]
  ints.int == some ⟨some 0, some 2⟩ && !ints.null && ints.nk == some .int &&
    (col [[.int 0], [.null]]).null && (col [[.int 2147483647]]).int == some (.exact 2147483647)

theorem Rel.aeval_length {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
    {T : WindowKeys} {sz approx : Bool} {L : String → Nat} :
    ∀ {r : Rel}, r.WF cat → (r.aeval cat A F T sz approx L).length = r.arity cat
  | .read _, _ => by simp [aeval, fit, arity, useFacts_length]
  | .values _ _, _ => by simp [aeval, arity, AVal.ofRows_length]
  | .filter r _, h => by
      simp [aeval, arity, useFacts_length, Expr.refine_length, aeval_length (r := r) h.1]
  | .project r _, h => by simp [aeval, arity, aeval_length (r := r) h.1]
  | .emit _ _, _ => by simp [aeval, arity]
  | .cross a b, h => by simp [aeval, arity, aeval_length (r := a) h.1, aeval_length (r := b) h.2]
  | .join a b .inner _, h => by
      simp [aeval, arity, Expr.refine_length, aeval_length (r := a) h.1, aeval_length (r := b) h.2.1]
  | .join a b .left _, h => by
      simp [aeval, arity, aeval_length (r := a) h.1, aeval_length (r := b) h.2.1]
  | .fetch r _ _, h => by simp [aeval, arity, aeval_length (r := r) h]
  | .unionAll a b, h => by
      simp [aeval, arity, aeval_length (r := a) h.1, aeval_length (r := b) h.2.1, h.2.2]
  | .window r _ _ _, h => by simp [aeval, arity, aeval_length (r := r) h.1]
  | .semi a _ _ _, h => by simp [aeval, arity, aeval_length (r := a) h.1]
  | .orderBy r _, h => by simp [aeval, arity, aeval_length (r := r) h.1]
  | .distinct r, h => by simp [aeval, arity, aeval_length (r := r) h]
  | .unnest r _, h => by simp [aeval, arity, aeval_length (r := r) h.1]
  | .aggregate _ _ _, _ => by simp [aeval, arity]

end Substrait
