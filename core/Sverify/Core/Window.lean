import Sverify.Core.Aggregate

/-!
# Window functions

`ROW_NUMBER`, `LAG`, `LEAD`, the ranks (`RANK`, `DENSE_RANK`,
`PERCENT_RANK`, `CUME_DIST`, `NTILE`), and aggregates and `FIRST_VALUE`,
`LAST_VALUE` and `NTH_VALUE` over a frame, all over `PARTITION BY … ORDER BY
…`. Here a window is a relation of its own (`Rel.window`) that appends one column
per function.

**Semantics.** The input is sorted by the sort keys with a stable merge sort.
Each row then sees the rows before and after it *in its own partition*
(rows that agree on the partition columns; NULLs group together, as in SQL).
`LAG(c, k, d)` is column `c` of the `k`-th row before, or `d` when there is
none; `LEAD` looks ahead; `ROW_NUMBER` counts from 1.

Ranks, `CUME_DIST` and `RANGE` frames depend on the sort keys' values only
(tied rows are peers). Rows that tie on every sort key may come out in any
order, and then `LAG`, `NTILE` and `ROWS` frames depend on the engine. `window_tiebreak` shows that it doesn't when the
partition and sort columns form a key: then any sorted arrangement gives the
same rows.
-/

namespace Substrait
variable [Boxes.Ambient]

/-! ## Window functions -/

/-! ## Frames

A frame says which rows of the partition an aggregate (or `FIRST_VALUE`, …)
of row `x` sees. `ROWS` frames count rows; `RANGE` frames are a condition on
the sort keys: `CURRENT ROW` is `x`'s peers (rows that tie with it on every
key), and `k PRECEDING` / `k FOLLOWING` compare the one sort key's value
with `x`'s, shifted by `k` (in its own unit: microseconds for timestamps,
days for dates). A row whose key is NULL is `k` from no other row: it is in
the frame of a NULL `x` (its peers), and otherwise only where the bound on
its side is `UNBOUNDED`. -/

inductive FrameBound where
  | unboundedPreceding
  /-- `k PRECEDING`; `preceding 0` is `CURRENT ROW`. -/
  | preceding (k : Nat)
  | following (k : Nat)
  | unboundedFollowing
  deriving Repr, BEq, DecidableEq

structure Frame where
  /-- `RANGE` (by the sort keys' values) or `ROWS`. -/
  range : Bool
  lo : FrameBound
  hi : FrameBound
  deriving Repr, BEq, DecidableEq

/-- The whole partition. -/
def Frame.all : Frame := ⟨false, .unboundedPreceding, .unboundedFollowing⟩

/-- The signed offset of a bound, `none` if unbounded. -/
def FrameBound.offset : FrameBound → Option Int
  | .preceding k => some (-(k : Int))
  | .following k => some k
  | _ => none

/-- `y` comes at or after the point `d` units after `x` on the key `k` (for
`d = 0`: not before `x`'s peers). -/
def rangeFrom (k : SortKey) (d : Int) (x y : Row) : Bool :=
  -- Two numbers of one kind (`Value.numPair`, #923): a timestamp key and an
  -- interval offset in its units. The sort key is read up to canonical codes,
  -- as `ORDER BY` reads it (D31).
  match (x.getD k.col .null).canonV.numPair (y.getD k.col .null).canonV with
  | some (vx, vy) => if k.desc then decide (vy ≤ vx - d) else decide (vx + d ≤ vy)
  | none => match x.getD k.col .null, y.getD k.col .null with
    | .null, .null => true
    | a, b => decide (k.nullRank a < k.nullRank b)

/-- `y` comes at or before the point `d` units after `x` on the key `k`. -/
def rangeTo (k : SortKey) (d : Int) (x y : Row) : Bool :=
  match (x.getD k.col .null).canonV.numPair (y.getD k.col .null).canonV with
  | some (vx, vy) => if k.desc then decide (vx - d ≤ vy) else decide (vy ≤ vx + d)
  | none => match x.getD k.col .null, y.getD k.col .null with
    | .null, .null => true
    | a, b => decide (k.nullRank b < k.nullRank a)

/-- Is `y` in the `RANGE` frame of `x`: a condition on the two rows' sort keys
only, not on where `y` stands among the partition's rows. -/
def Frame.inRange (fr : Frame) (sort : List SortKey) (x y : Row) : Bool :=
  let lo : Bool := match fr.lo with
    | .unboundedPreceding => true
    | .unboundedFollowing => false
    | b => match b.offset, sort with
      | some 0, _ => sortLe sort x y
      | some d, k :: _ => rangeFrom k d x y
      | _, _ => false
  let hi : Bool := match fr.hi with
    | .unboundedFollowing => true
    | .unboundedPreceding => false
    | b => match b.offset, sort with
      | some 0, _ => sortLe sort y x
      | some d, k :: _ => rangeTo k d x y
      | _, _ => false
  lo && hi

/-- The rows of `x`'s partition in its frame, in sort order: `pb` are the
partition's rows before `x`, `pa` those after. -/
def Frame.rows (fr : Frame) (sort : List SortKey) (pb : List Row) (x : Row) (pa : List Row) :
    List Row :=
  let all := pb ++ x :: pa
  if fr.range then all.filter (fr.inRange sort x)
  else
    let i : Int := pb.length
    let lo : Int := match fr.lo with
      | .unboundedPreceding => 0
      | .unboundedFollowing => all.length
      | b => i + (b.offset.getD 0)
    let hi : Int := match fr.hi with
      | .unboundedPreceding => -1
      | .unboundedFollowing => all.length
      | b => i + (b.offset.getD 0)
    (all.zipIdx.filter fun (_, j) => decide (lo ≤ j) && decide ((j : Int) ≤ hi)).map (·.1)

omit [Boxes.Ambient] in
/-- A frame's rows are rows of the partition. -/
theorem Frame.mem_rows {fr : Frame} {sort : List SortKey} {pb pa : List Row} {x y : Row}
    (h : y ∈ fr.rows sort pb x pa) : y ∈ pb ++ x :: pa := by
  unfold Frame.rows at h
  split at h
  · exact (List.mem_filter.mp h).1
  · obtain ⟨⟨z, j⟩, hz, rfl⟩ := List.mem_map.mp h
    exact List.fst_mem_of_mem_zipIdx (List.mem_filter.mp hz).1

omit [Boxes.Ambient] in
/-- A frame has at most the partition's rows. -/
theorem Frame.length_rows {fr : Frame} {sort : List SortKey} {pb pa : List Row} {x : Row} :
    (fr.rows sort pb x pa).length ≤ (pb ++ x :: pa).length := by
  unfold Frame.rows
  split
  · exact List.length_filter_le _ _
  · rw [List.length_map]
    exact Nat.le_trans (List.length_filter_le _ _) (Nat.le_of_eq List.length_zipIdx)

/-- Does every frame of this shape hold its own row (`Frame.rows_ne_nil`)? A `RANGE` bound with
an offset other than 0 is left out: it compares numbers, and on another key a row isn't in its own
frame. -/
def Frame.holdsSelf (fr : Frame) : Bool :=
  (match fr.lo with
    | .unboundedPreceding => true
    | .preceding k => !fr.range || k == 0
    | .following k => k == 0
    | .unboundedFollowing => false) &&
  (match fr.hi with
    | .unboundedFollowing => true
    | .following k => !fr.range || k == 0
    | .preceding k => k == 0
    | .unboundedPreceding => false)

omit [Boxes.Ambient] in
/-- A frame that holds its own row is not empty. -/
theorem Frame.rows_ne_nil {fr : Frame} (h : fr.holdsSelf = true) {sort : List SortKey}
    {pb pa : List Row} {x : Row} : fr.rows sort pb x pa ≠ [] := by
  have hx : sortLe sort x x = true := by simpa using (sortLe_totalPre sort).total x x
  rcases fr with ⟨range, lo, hi⟩
  simp only [Frame.holdsSelf, Bool.and_eq_true] at h
  obtain ⟨hl, hh⟩ := h
  refine List.ne_nil_of_mem (a := x) ?_
  cases range
  · simp only [Frame.rows, Bool.false_eq_true, ↓reduceIte, List.mem_map, List.mem_filter,
      Bool.and_eq_true, decide_eq_true_eq]
    refine ⟨(x, pb.length), ⟨List.mem_zipIdx_iff_getElem?.mpr (by simp), ?_⟩, rfl⟩
    cases lo <;> cases hi <;>
      simp only [FrameBound.offset, Option.getD_some, List.length_append, List.length_cons,
        beq_iff_eq, Bool.false_eq_true] at hl hh ⊢ <;> omega
  · simp only [Frame.rows, ↓reduceIte, List.mem_filter]
    refine ⟨by simp, ?_⟩
    cases lo <;> cases hi <;> simp_all [Frame.inRange, FrameBound.offset]

/-! ## Window functions -/

inductive WinFn where
  | rowNumber
  /-- Column `col` of the row `offset` rows earlier in the partition, else `default`. -/
  | lag (col offset : Nat) (default : Value)
  /-- Column `col` of the row `offset` rows later in the partition, else `default`. -/
  | lead (col offset : Nat) (default : Value)
  /-- `RANK()`: one more than the partition's rows before `x`'s peers. The
  sort keys are the window's (as are those of the functions below). -/
  | rank (sort : List SortKey)
  /-- `DENSE_RANK()`: one more than the distinct sort keys before `x`'s. -/
  | denseRank (sort : List SortKey)
  /-- `PERCENT_RANK()`: `(rank - 1) / (n - 1)` as a double, `0` for one row. -/
  | percentRank (sort : List SortKey)
  /-- `CUME_DIST()`: the share of the partition's rows up to `x`'s last peer. -/
  | cumeDist (sort : List SortKey)
  /-- `NTILE(k)`: the SQL standard's buckets (`ntileOf`) for the `i`-th row
  (from 0) of `n`. -/
  | ntile (k : Nat)
  /-- An aggregate over the frame. -/
  | agg (m : Measure) (sort : List SortKey) (frame : Frame)
  /-- Column `col` of the frame's first, last or `n`-th (from 1) row. -/
  | firstValue (col : Nat) (sort : List SortKey) (frame : Frame)
  | lastValue (col : Nat) (sort : List SortKey) (frame : Frame)
  | nthValue (col n : Nat) (sort : List SortKey) (frame : Frame)
  deriving Repr, BEq, DecidableEq

/-- `Expr.refsLt`, decided. -/
def Expr.refsLtB (n : Nat) : Expr → Bool
  | .lit _ => true
  | .field i => decide (i < n)
  | .un _ a => a.refsLtB n
  | .bin _ a b => a.refsLtB n && b.refsLtB n
  | .ifThen c t e => c.refsLtB n && t.refsLtB n && e.refsLtB n
  | .hof _ l b => l.refsLtB n && b.refsLtB (n + 1)

omit [Boxes.Ambient] in
theorem Expr.refsLtB_iff {n : Nat} {e : Expr} : e.refsLtB n = true ↔ e.refsLt n := by
  induction e generalizing n <;> simp_all [refsLtB, refsLt, and_assoc]

def WinFn.refsLt (n : Nat) : WinFn → Bool
  | .rowNumber | .rank _ | .denseRank _ | .percentRank _ | .cumeDist _ | .ntile _ => true
  | .lag c _ _ | .lead c _ _ | .firstValue c _ _ | .lastValue c _ _ | .nthValue c _ _ _ => decide (c < n)
  | .agg m _ _ => m.arg.refsLtB n && m.filter.all (·.refsLtB n)

/-- Same partition: equal on every partition column up to canonical codes
(NULLs are equal; partition keys are an identity boundary, D31). -/
def samePart (part : List Nat) (x y : Row) : Bool :=
  decide (part.map (fun c => (x.getD c .null).canonV) = part.map (fun c => (y.getD c .null).canonV))

/-- `f` is the frame `fr` of some row of `i`, among its partition's rows under an order of `i`
that `P` allows for the window's `sort`; `ms` are the keys the frame compares. `P` is the
reference's order (`Pairwise` of `sortLe`) or a table's (`NullsSortedP`), so this covers each
frame under each allowed order of tied rows, and no other list of rows (ruling 692). -/
def FrameOf (P : List SortKey → Relation → Prop) (part : List Nat) (sort ms : List SortKey)
    (fr : Frame) (i f : Relation) : Prop :=
  ∃ o, o.Perm i ∧ P sort o ∧ ∃ b x a, o = b ++ x :: a ∧
    f = fr.rows ms (b.filter (samePart part x)) x (a.filter (samePart part x))

omit [Boxes.Ambient] in
/-- A frame's rows are rows of the window's input, and no more of them than it has. -/
theorem FrameOf.sub {P : List SortKey → Relation → Prop} {part : List Nat} {sort ms : List SortKey}
    {fr : Frame} {i f : Relation} (h : FrameOf P part sort ms fr i f) :
    (∀ y ∈ f, y ∈ i) ∧ f.length ≤ i.length := by
  obtain ⟨o, ho, -, b, x, a, rfl, rfl⟩ := h
  have hsub : (b.filter (samePart part x) ++ x :: a.filter (samePart part x)).Sublist (b ++ x :: a) :=
    List.filter_sublist.append (List.filter_sublist.cons_cons x)
  exact ⟨fun y hy => ho.mem_iff.mp (hsub.subset (Frame.mem_rows hy)),
    ho.length_eq ▸ Nat.le_trans Frame.length_rows hsub.length_le⟩

omit [Boxes.Ambient] in
/-- A frame that holds its own row is not empty. -/
theorem FrameOf.ne_nil {P : List SortKey → Relation → Prop} {part : List Nat}
    {sort ms : List SortKey} {fr : Frame} {i f : Relation} (h : FrameOf P part sort ms fr i f)
    (hs : fr.holdsSelf = true) : f ≠ [] := by
  obtain ⟨_, -, -, _, _, _, -, rfl⟩ := h
  exact Frame.rows_ne_nil hs

/-- Ties with `x` on every sort key. -/
def peer (sort : List SortKey) (x y : Row) : Bool := sortLe sort y x && sortLe sort x y

/-- The double `a / b` of two integers. -/
def floatRatio (a b : Nat) : Value := .float (FloatCode.fdiv (FloatCode.ofInt a) (FloatCode.ofInt b))

/-- The SQL standard's `NTILE(k)` of the `i`-th (from 0) of `n` rows: `k`
buckets of `n / k` rows, the first `n % k` of them one row larger; with fewer
rows than buckets, a bucket for each row. -/
def ntileOf (i k n : Nat) : Nat :=
  let q := n / k
  let r := n % k
  if i < r * (q + 1) then i / (q + 1) + 1 else (i - r * (q + 1)) / q + r + 1

omit [Boxes.Ambient] in
theorem one_le_ntileOf (i k n : Nat) : 1 ≤ ntileOf i k n := by
  simp only [ntileOf]; split <;> exact Nat.le_add_left 1 _

omit [Boxes.Ambient] in
theorem ntileOf_le (i k n : Nat) : ntileOf i k n ≤ i + 1 := by
  simp only [ntileOf]
  generalize n / k = q
  generalize n % k = r
  split
  · exact Nat.succ_le_succ (Nat.div_le_self i (q + 1))
  · rename_i h
    have h1 := Nat.div_le_self (i - r * (q + 1)) q
    have h2 : r ≤ r * (q + 1) := Nat.le_mul_of_pos_right _ (Nat.succ_pos q)
    generalize (i - r * (q + 1)) / q = d at h1
    omega

#guard (List.range 10).map (ntileOf · 4 10) == [1, 1, 1, 2, 2, 2, 3, 3, 4, 4]
#guard (List.range 3).map (ntileOf · 5 3) == [1, 2, 3]

/-- A window function of `x`, from its partition's rows before (`pb`) and
after (`pa`) it in sort order. -/
def WinFn.valueIn (pb : List Row) (x : Row) (pa : List Row) : WinFn → Value
  | .rowNumber => .int (pb.length + 1)
  | .lag c k d => ((x :: pb.reverse)[k]?).elim d (·.getD c .null)
  | .lead c k d => ((x :: pa)[k]?).elim d (·.getD c .null)
  | .rank sort => .int ((pb.filter fun y => !peer sort x y).length + 1)
  -- Distinct sort values as `peer` reads them: the two zeros are one (D31; #4441 W1).
  | .denseRank sort =>
    .int ((dedup ((pb.filter fun y => !peer sort x y).map fun y =>
      sort.map fun k => (y.getD k.col .null).canonV)).length + 1)
  | .percentRank sort =>
    let n := pb.length + 1 + pa.length
    if n ≤ 1 then floatRatio 0 1 else floatRatio (pb.filter fun y => !peer sort x y).length (n - 1)
  | .cumeDist sort =>
    floatRatio (pb.length + 1 + (pa.filter (peer sort x)).length) (pb.length + 1 + pa.length)
  | .ntile k => .int (ntileOf pb.length k (pb.length + 1 + pa.length))
  | .agg m sort fr => m.eval (fr.rows sort pb x pa)
  | .firstValue c sort fr => ((fr.rows sort pb x pa).head?).elim .null (·.getD c .null)
  | .lastValue c sort fr => ((fr.rows sort pb x pa).getLast?).elim .null (·.getD c .null)
  | .nthValue c n sort fr => ((fr.rows sort pb x pa)[n - 1]?).elim .null (·.getD c .null)

/-- The value of a window function at row `x`, which comes after the rows
`before` and before the rows `after` in sort order. -/
def WinFn.value (part : List Nat) (before after : List Row) (x : Row) (f : WinFn) : Value :=
  f.valueIn (before.filter (samePart part x)) x (after.filter (samePart part x))

/-- Extend each row of a sorted list with its window values. -/
def windowRows (part : List Nat) (fns : List WinFn) : List Row → List Row → List Row
  | _, [] => []
  | before, x :: after =>
      (x ++ fns.map (·.value part before after x)) :: windowRows part fns (before ++ [x]) after

def windowEval (part : List Nat) (sort : List SortKey) (fns : List WinFn) (rows : Relation) :
    Relation :=
  windowRows part fns [] (rows.mergeSort (sortLe sort))

/-! ## Lemmas -/

omit [Boxes.Ambient] in
theorem samePart_refl (part : List Nat) (x : Row) : samePart part x x = true := by
  simp [samePart]

omit [Boxes.Ambient] in
theorem samePart_comm {part : List Nat} {x y : Row} (h : samePart part x y = true) :
    samePart part y x = true := by
  simp only [samePart, decide_eq_true_eq] at *; exact h.symm

/-- Each output row extends some row `x` of the sorted list with the window
values computed from the rows before and after it. -/
theorem mem_windowRows {part : List Nat} {fns : List WinFn} :
    ∀ {pre l : List Row} {row : Row}, row ∈ windowRows part fns pre l →
      ∃ b x a, pre ++ l = b ++ x :: a ∧ row = x ++ fns.map (·.value part b a x)
  | _, [], _, h => by simp [windowRows] at h
  | pre, x :: l, row, h => by
      simp only [windowRows, List.mem_cons] at h
      rcases h with rfl | h
      · exact ⟨pre, x, l, rfl, rfl⟩
      · obtain ⟨b, y, a, he, rfl⟩ := mem_windowRows h
        exact ⟨b, y, a, by simpa using he, rfl⟩

theorem mem_windowEval {part : List Nat} {sort : List SortKey} {fns : List WinFn}
    {rows : Relation} {row : Row} (h : row ∈ windowEval part sort fns rows) :
    ∃ b x a, rows.mergeSort (sortLe sort) = b ++ x :: a ∧ x ∈ rows ∧
      row = x ++ fns.map (·.value part b a x) := by
  obtain ⟨b, x, a, he, rfl⟩ := mem_windowRows h
  rw [List.nil_append] at he
  have hx : x ∈ rows.mergeSort (sortLe sort) := by rw [he]; simp
  exact ⟨b, x, a, he, List.mem_mergeSort.mp hx, rfl⟩

omit [Boxes.Ambient] in
/-- Around a row of the sorted input: the rows before sort no later, the
rows after no earlier, and all of them are input rows. -/
theorem sorted_split {sort : List SortKey} {rows : Relation} {b a : List Row} {x : Row}
    (he : rows.mergeSort (sortLe sort) = b ++ x :: a) :
    (∀ y ∈ b, sortLe sort y x = true) ∧ (∀ y ∈ a, sortLe sort x y = true) ∧
      ∀ y, (y = x ∨ y ∈ b ∨ y ∈ a) → y ∈ rows := by
  have hs := List.pairwise_mergeSort (sortLe_totalPre sort).trans (sortLe_totalPre sort).total rows
  rw [he, List.pairwise_append, List.pairwise_cons] at hs
  refine ⟨fun y hy => hs.2.2 y hy x (by simp), fun y hy => hs.2.1.1 y hy, fun y hy => ?_⟩
  have : y ∈ rows.mergeSort (sortLe sort) := by rw [he]; rcases hy with rfl | hy | hy <;> simp [*]
  exact List.mem_mergeSort.mp this

theorem windowRows_length {part : List Nat} {fns : List WinFn} :
    ∀ {pre l : List Row}, (windowRows part fns pre l).length = l.length
  | _, [] => rfl
  | _, _ :: _ => by simp [windowRows, windowRows_length]

/-- The first `n` columns of the output are the input, in sorted order. -/
theorem windowRows_take {part : List Nat} {fns : List WinFn} {n : Nat} :
    ∀ {pre l : List Row}, (∀ x ∈ l, x.length = n) →
      (windowRows part fns pre l).map (·.take n) = l
  | _, [], _ => rfl
  | _, x :: l, h => by
      simp only [windowRows, List.map_cons, List.cons.injEq]
      refine ⟨?_, windowRows_take fun y hy => h y (by simp [hy])⟩
      rw [List.take_append_of_le_length (by simp [h x (by simp)]), List.take_of_length_le (by simp [h x (by simp)])]

/-- What a window value can be. `LAG` reads a row of the partition at or
before `x`; `LEAD` one at or after `x`. -/
theorem WinFn.value_lag {part : List Nat} {b a : List Row} {x : Row} {c k : Nat} {d : Value} :
    (WinFn.lag c k d).value part b a x = d ∨
      ∃ y, (y = x ∨ (y ∈ b ∧ samePart part x y = true)) ∧
        (WinFn.lag c k d).value part b a x = y.getD c .null := by
  simp only [WinFn.value, WinFn.valueIn]
  cases h : (x :: (b.filter (samePart part x)).reverse)[k]? with
  | none => simp
  | some y =>
    right
    refine ⟨y, ?_, rfl⟩
    have := List.mem_of_getElem? h
    simpa [List.mem_cons, List.mem_reverse, List.mem_filter] using this

theorem WinFn.value_lead {part : List Nat} {b a : List Row} {x : Row} {c k : Nat} {d : Value} :
    (WinFn.lead c k d).value part b a x = d ∨
      ∃ y, (y = x ∨ (y ∈ a ∧ samePart part x y = true)) ∧
        (WinFn.lead c k d).value part b a x = y.getD c .null := by
  simp only [WinFn.value, WinFn.valueIn]
  cases h : (x :: a.filter (samePart part x))[k]? with
  | none => simp
  | some y =>
    right
    refine ⟨y, ?_, rfl⟩
    have := List.mem_of_getElem? h
    simpa [List.mem_cons, List.mem_filter] using this

/-- As `value_lag`, but a row other than `x` itself needs offset `k ≥ 1`. -/
theorem WinFn.value_lag' {part : List Nat} {b a : List Row} {x : Row} {c k : Nat} {d : Value} :
    (WinFn.lag c k d).value part b a x = d ∨
      ∃ y, ((y = x ∧ k = 0) ∨ (y ∈ b ∧ samePart part x y = true)) ∧
        (WinFn.lag c k d).value part b a x = y.getD c .null := by
  simp only [WinFn.value, WinFn.valueIn]
  cases h : (x :: (b.filter (samePart part x)).reverse)[k]? with
  | none => simp
  | some y =>
    right
    refine ⟨y, ?_, rfl⟩
    cases k with
    | zero => simp at h; exact .inl ⟨h.symm, rfl⟩
    | succ k =>
      have := List.mem_of_getElem? (by simpa using h)
      simp only [List.mem_reverse, List.mem_filter] at this
      exact .inr this

theorem WinFn.value_lead' {part : List Nat} {b a : List Row} {x : Row} {c k : Nat} {d : Value} :
    (WinFn.lead c k d).value part b a x = d ∨
      ∃ y, ((y = x ∧ k = 0) ∨ (y ∈ a ∧ samePart part x y = true)) ∧
        (WinFn.lead c k d).value part b a x = y.getD c .null := by
  simp only [WinFn.value, WinFn.valueIn]
  cases h : (x :: a.filter (samePart part x))[k]? with
  | none => simp
  | some y =>
    right
    refine ⟨y, ?_, rfl⟩
    cases k with
    | zero => simp at h; exact .inl ⟨h.symm, rfl⟩
    | succ k =>
      have := List.mem_of_getElem? (by simpa using h)
      simp only [List.mem_filter] at this
      exact .inr this

end Substrait
