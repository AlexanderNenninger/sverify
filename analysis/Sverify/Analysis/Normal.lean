import Sverify.Analysis.CrossRows
import Sverify.Analysis.AllowedAnalysis

/-!
# Normal forms of join regions (#958, ruling 429)

A join region is a plan built from `read`, `values`, `cross`, inner `join`,
`filter`, `project` and `emit`. Its normal form (`Normal`) is the list of its
leaves (`scans`), the conjuncts of every condition in it (`atoms`), and its
output columns (`out`), each expression over the columns of the leaves'
cross product. `Rel.normal` computes it, and `Rel.normal_eval` proves it
evaluates to the plan's rows exactly, in the same order.

So two plans that differ in where a condition sits, in how their
projections are nested, or in how the conjuncts of a condition are grouped
have normal forms that differ only in the order of their atoms. Join order is
the order of the scans, which `Normal.swap` changes with a proved column
re-indexing (`Normal.swap_perm`): the rows are then the same up to their
order.

Any other operator is a leaf of the region, kept as it is
(`Normal.leaf`).
-/

namespace Substrait

/-! Core's derived `BEq Rel` decides equality: leaves compare with `==`
(`Normal.sameAs`), and no second `BEq` instance comes in beside it. -/
deriving instance ReflBEq, LawfulBEq for SortKey
deriving instance ReflBEq, LawfulBEq for FrameBound
deriving instance ReflBEq, LawfulBEq for Frame
deriving instance ReflBEq, LawfulBEq for WinFn
deriving instance ReflBEq, LawfulBEq for Rel

variable [Boxes.Ambient]

/-! ## The normal form -/

/-- A join region as its leaves, the conjuncts of its conditions and its
output columns, each over the columns of the leaves' cross product. -/
structure Normal where
  scans : List Rel
  atoms : List Expr
  out : List Expr
  deriving Repr

/-- The number of columns of the cross product of several leaves. -/
def scansWidth (cat : Catalog) (ss : List Rel) : Nat := (ss.map (·.arity cat)).sum

/-- Each row of the cross product of several leaves is as wide as their
arities together. -/
theorem crossAll_length {cat : Catalog} {ss : List Rel}
    (h : ∀ s ∈ ss, ∀ row ∈ s.eval cat, row.length = s.arity cat) :
    ∀ row ∈ crossAll (ss.map (·.eval cat)), row.length = scansWidth cat ss := by
  induction ss with
  | nil => simp [crossAll, scansWidth]
  | cons s ss ih =>
    intro row hrow
    simp only [List.map_cons, crossAll, mem_crossRows] at hrow
    obtain ⟨x, hx, y, hy, rfl⟩ := hrow
    simp only [scansWidth, List.map_cons, List.sum_cons, List.length_append] at ih ⊢
    rw [h s (.head _) x hx, ih (fun s' hs' => h s' (.tail _ hs')) y hy]

namespace Normal

/-! ## Reading a range of columns -/

/-- The fields `k`, …, `k + w - 1`. -/
def fieldsFrom (k w : Nat) : List Expr := (List.range w).map fun i => .field (k + i)

theorem fieldsFrom_eval {row : Row} {k w : Nat} (h : k + w ≤ row.length) :
    (fieldsFrom k w).map (·.eval row) = (row.drop k).take w := by
  apply List.ext_getElem
  · simp [fieldsFrom]; omega
  · intro i h₁ _
    simp only [fieldsFrom, List.length_map, List.length_range] at h₁
    simp [fieldsFrom, Expr.eval, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem (by omega : k + i < row.length)]

/-- An expression over `x`'s columns, re-indexed to read them in `x ++ y`. -/
theorem eval_subst_left {x y : Row} (e : Expr) :
    (e.subst (fieldsFrom 0 x.length)).eval (x ++ y) = e.eval x := by
  rw [Expr.eval_subst, fieldsFrom_eval (by simp)]
  simp

/-- An expression over `y`'s columns, re-indexed to read them in `x ++ y`. -/
theorem eval_subst_right {x y : Row} (e : Expr) :
    (e.subst (fieldsFrom x.length y.length)).eval (x ++ y) = e.eval y := by
  rw [Expr.eval_subst, fieldsFrom_eval (by simp)]
  simp

/-! ## Atoms -/

/-- A condition is true exactly when each of its conjuncts is, in 3VL: the
converse of `Expr.conjuncts_sound`. -/
theorem _root_.Substrait.Expr.all_conjuncts (row : Row) :
    ∀ e : Expr, (e.conjuncts.all fun a => (a.eval row).isTrue) = (e.eval row).isTrue
  | .bin f p q => by
    by_cases hf : f = .and
    · subst hf
      simp [Expr.conjuncts, List.all_append, Expr.all_conjuncts row p, Expr.all_conjuncts row q,
        Expr.eval, BinFn.apply, isTrue_and3]
    · simp [Expr.conjuncts, hf]
  | .lit _ | .field _ | .un _ _ | .ifThen _ _ _ | .hof _ _ _ => by simp [Expr.conjuncts]

/-- The atoms of a condition: its conjuncts (`Expr.conjuncts`) without the
literal `true`s, which hold on every row, so that a join on `true` and a cross
product have the same atoms. -/
def atomsOf (e : Expr) : List Expr := e.conjuncts.filter (· != .lit (.bool true))

/-- A condition is true exactly when each of its atoms is, in 3VL. -/
theorem all_atomsOf (row : Row) (e : Expr) :
    ((atomsOf e).all fun a => (a.eval row).isTrue) = (e.eval row).isTrue := by
  rw [← Expr.all_conjuncts row e]
  apply Bool.eq_iff_iff.2
  simp only [atomsOf, List.all_eq_true, List.mem_filter, bne_iff_ne, ne_eq]
  refine ⟨fun h x hx => ?_, fun h x hx => h x hx.1⟩
  by_cases hx' : x = .lit (.bool true)
  · subst hx'
    simp [Expr.eval]
  · exact h x ⟨hx, hx'⟩

/-! ## Equality is symmetric -/

theorem _root_.Substrait.BinFn.apply_eq_comm (a b : Value) : BinFn.apply .eq a b = BinFn.apply .eq b a := by
  cases a <;> cases b <;> simp [BinFn.apply, Bool.beq_comm, eq_comm]
  rename_i s u t v
  by_cases h : s = t <;> simp [h, Bool.beq_comm]

/-- An equality with its operands swapped; any other expression as it is. -/
def flipEq : Expr → Expr
  | .bin .eq a b => .bin .eq b a
  | e => e

theorem eval_flipEq (row : Row) (e : Expr) : (flipEq e).eval row = e.eval row := by
  unfold flipEq
  split
  · simp only [Expr.eval]
    exact BinFn.apply_eq_comm _ _
  · rfl


/-- The number of columns of the leaves' cross product. -/
def width (cat : Catalog) (n : Normal) : Nat := scansWidth cat n.scans

/-- The rows of the leaves' cross product. -/
def rows (cat : Catalog) (n : Normal) : Relation := crossAll (n.scans.map (·.eval cat))

/-- Every atom is true on the row. -/
def keep (n : Normal) (row : Row) : Bool := n.atoms.all fun a => (a.eval row).isTrue

/-- The output columns on a row of the cross product. -/
def outRow (n : Normal) (row : Row) : Row := n.out.map (·.eval row)

/-- The rows the region gives. -/
def eval (cat : Catalog) (n : Normal) : Relation := ((n.rows cat).filter n.keep).map n.outRow

/-- Each leaf gives rows of its arity. -/
def Good (cat : Catalog) (n : Normal) : Prop := ∀ s ∈ n.scans, ∀ row ∈ s.eval cat, row.length = s.arity cat

theorem rows_length {cat : Catalog} {n : Normal} (h : n.Good cat) :
    ∀ row ∈ n.rows cat, row.length = n.width cat :=
  crossAll_length h

/-- A leaf: one scan, no atom, its own columns. -/
def leaf (cat : Catalog) (r : Rel) : Normal := ⟨[r], [], fieldsFrom 0 (r.arity cat)⟩

/-- The cross product of two regions: the scans side by side, each side's
expressions re-indexed to read its own part of the row. -/
def cross (cat : Catalog) (a b : Normal) : Normal :=
  let l := fun e : Expr => e.subst (fieldsFrom 0 (a.width cat))
  let r := fun e : Expr => e.subst (fieldsFrom (a.width cat) (b.width cat))
  ⟨a.scans ++ b.scans, a.atoms.map l ++ b.atoms.map r, a.out.map l ++ b.out.map r⟩

/-- A condition on the region's output, as atoms on its cross product. -/
def restrict (n : Normal) (c : Expr) : Normal :=
  { n with atoms := n.atoms ++ atomsOf (c.subst n.out) }

/-- Columns appended to the region's output. -/
def project (n : Normal) (es : List Expr) : Normal :=
  { n with out := n.out ++ es.map (·.subst n.out) }

/-- The region's output columns picked by position. -/
def emit (n : Normal) (m : List Nat) : Normal :=
  { n with out := m.map fun i => n.out.getD i (.lit .null) }

theorem eval_leaf {cat : Catalog} (hcat : cat.WF) {r : Rel} (hr : r.WF cat) :
    (leaf cat r).eval cat = r.eval cat := by
  unfold eval
  rw [show (leaf cat r).rows cat = r.eval cat by simp [rows, leaf, crossAll, crossRows_unit_right],
    List.filter_eq_self.2 (fun _ _ => rfl : ∀ row ∈ r.eval cat, (leaf cat r).keep row = true)]
  conv => rhs; rw [← List.map_id (r.eval cat)]
  exact List.map_congr_left fun row hrow => by
    show (fieldsFrom 0 (r.arity cat)).map (·.eval row) = row
    rw [fieldsFrom_eval (by rw [Rel.eval_arity hcat hr row hrow]; omega),
      ← Rel.eval_arity hcat hr row hrow]
    simp

theorem good_leaf {cat : Catalog} (hcat : cat.WF) {r : Rel} (hr : r.WF cat) :
    (leaf cat r).Good cat := by
  intro s hs row hrow
  simp only [leaf, List.mem_singleton] at hs
  subst hs
  exact Rel.eval_arity hcat hr row hrow

theorem eval_cross {cat : Catalog} {a b : Normal} (ha : a.Good cat) (hb : b.Good cat) :
    (cross cat a b).eval cat = crossRows (a.eval cat) (b.eval cat) := by
  have hla := rows_length ha
  have hlb := rows_length hb
  unfold eval
  rw [show (cross cat a b).rows cat = crossRows (a.rows cat) (b.rows cat) by
    simp [rows, cross, crossAll_append]]
  apply crossRows_filter_map
  · intro x hx y hy
    simp only [keep, cross, List.all_append, List.all_map, Function.comp_def]
    rw [← hla x hx, ← hlb y hy]
    simp [eval_subst_left, eval_subst_right]
  · intro x hx y hy
    simp only [outRow, cross, List.map_append, List.map_map, Function.comp_def]
    rw [← hla x hx, ← hlb y hy]
    simp [eval_subst_left, eval_subst_right]

theorem good_cross {cat : Catalog} {a b : Normal} (ha : a.Good cat) (hb : b.Good cat) :
    (cross cat a b).Good cat := by
  intro s hs
  simp only [cross, List.mem_append] at hs
  exact hs.elim (ha s) (hb s)

omit [Boxes.Ambient] in
theorem filter_map_filter {xs : Relation} {k p : Row → Bool} {f : Row → Row} :
    ((xs.filter k).map f).filter p = (xs.filter fun x => k x && p (f x)).map f := by
  rw [List.filter_map, List.filter_filter]
  congr 1
  exact List.filter_congr fun x _ => by simp [Bool.and_comm]

theorem eval_restrict (cat : Catalog) (n : Normal) (c : Expr) :
    (n.restrict c).eval cat = (n.eval cat).filter fun row => (c.eval row).isTrue := by
  simp only [eval, filter_map_filter]
  congr 1
  apply List.filter_congr
  intro row _
  simp [restrict, keep, outRow, List.all_append, all_atomsOf, Expr.eval_subst]

theorem eval_project (cat : Catalog) (n : Normal) (es : List Expr) :
    (n.project es).eval cat = (n.eval cat).map fun row => row ++ es.map (·.eval row) := by
  unfold eval
  rw [show (n.project es).keep = n.keep from rfl, show (n.project es).rows cat = n.rows cat from rfl,
    List.map_map]
  exact List.map_congr_left fun row _ => by simp [outRow, project, Expr.eval_subst]

theorem eval_emit (cat : Catalog) (n : Normal) (m : List Nat) :
    (n.emit m).eval cat = (n.eval cat).map fun row => m.map (row.getD · .null) := by
  unfold eval
  rw [show (n.emit m).keep = n.keep from rfl, show (n.emit m).rows cat = n.rows cat from rfl,
    List.map_map]
  exact List.map_congr_left fun row _ => by
    simp only [outRow, emit, List.map_map, Function.comp_def, Function.comp_apply, getD_map_eval]


/-! ## Reordering the leaves -/

/-- The region with other leaves, its atoms and output columns re-indexed by
`σ`: column `i` of the old cross product is `σ[i]` over the new one. -/
def reindex (n : Normal) (scans : List Rel) (σ : List Expr) : Normal :=
  ⟨scans, n.atoms.map (·.subst σ), n.out.map (·.subst σ)⟩

theorem eval_reindex (cat : Catalog) (n : Normal) (scans : List Rel) (σ : List Expr) :
    (n.reindex scans σ).eval cat =
      (((crossAll (scans.map (·.eval cat))).map fun r => σ.map (·.eval r)).filter n.keep).map
        n.outRow := by
  unfold eval rows
  rw [List.filter_map, List.map_map]
  congr 1
  · funext r
    simp [outRow, reindex, Expr.eval_subst]
  · exact List.filter_congr fun r _ => by
      simp [keep, reindex, List.all_map, Function.comp_def, Expr.eval_subst]

/-- Re-indexing gives the same rows up to their order when the new cross
product, read through `σ`, is the old one up to its order. -/
theorem reindex_perm {cat : Catalog} {n : Normal} {scans : List Rel} {σ : List Expr}
    (h : ((crossAll (scans.map (·.eval cat))).map fun r => σ.map (·.eval r)).Perm (n.rows cat)) :
    ((n.reindex scans σ).eval cat).Perm (n.eval cat) := by
  rw [eval_reindex]
  exact (h.filter _).map _

/-- The old columns `P T S Q` over the new row `P S T Q`, for parts of widths
`p`, `wt`, `ws` and `q`. -/
def swapCols (p wt ws q : Nat) : List Expr :=
  fieldsFrom 0 p ++ fieldsFrom (p + ws) wt ++ fieldsFrom p ws ++ fieldsFrom (p + ws + wt) q

theorem fieldsFrom_mid {r x y z : Row} {k w : Nat} (hr : r = x ++ y ++ z) (hk : x.length = k)
    (hw : y.length = w) : (fieldsFrom k w).map (·.eval r) = y := by
  subst hr hk hw
  rw [fieldsFrom_eval (by simp)]
  simp

theorem swapCols_eval (a t s b : Row) :
    (swapCols a.length t.length s.length b.length).map (·.eval (a ++ (s ++ (t ++ b)))) =
      a ++ (t ++ (s ++ b)) := by
  simp only [swapCols, List.map_append]
  rw [fieldsFrom_mid (r := a ++ (s ++ (t ++ b))) (x := []) (y := a) (z := s ++ (t ++ b))
      (k := 0) (w := a.length) (by simp) rfl rfl,
    fieldsFrom_mid (r := a ++ (s ++ (t ++ b))) (x := a ++ s) (y := t) (z := b)
      (k := a.length + s.length) (w := t.length) (by simp) (by simp) rfl,
    fieldsFrom_mid (r := a ++ (s ++ (t ++ b))) (x := a) (y := s) (z := t ++ b)
      (k := a.length) (w := s.length) (by simp) rfl rfl,
    fieldsFrom_mid (r := a ++ (s ++ (t ++ b))) (x := a ++ s ++ t) (y := b) (z := [])
      (k := a.length + s.length + t.length) (w := b.length) (by simp) (by simp [Nat.add_assoc]) rfl]
  simp

/-- The region with the leaves `t` and `s` swapped, where its leaves are
`pre ++ t :: s :: post`. -/
def swapAt (cat : Catalog) (n : Normal) (pre : List Rel) (t s : Rel) (post : List Rel) : Normal :=
  n.reindex (pre ++ s :: t :: post)
    (swapCols (scansWidth cat pre) (t.arity cat) (s.arity cat) (scansWidth cat post))

theorem swapAt_perm {cat : Catalog} {n : Normal} (h : n.Good cat) {pre post : List Rel}
    {t s : Rel} (hn : n.scans = pre ++ t :: s :: post) :
    (n.swapAt cat pre t s post).Good cat ∧
      ((n.swapAt cat pre t s post).eval cat).Perm (n.eval cat) := by
  have hg : ∀ x ∈ pre ++ t :: s :: post, ∀ row ∈ x.eval cat, row.length = x.arity cat :=
    hn ▸ h
  refine ⟨fun x hx => hg x ?_, ?_⟩
  · simp only [swapAt, reindex, List.mem_append, List.mem_cons] at hx ⊢
    rcases hx with hx | rfl | rfl | hx
    · exact .inl hx
    · exact .inr (.inr (.inl rfl))
    · exact .inr (.inl rfl)
    · exact .inr (.inr (.inr hx))
  unfold swapAt
  apply reindex_perm
  have hpre := crossAll_length (cat := cat) (ss := pre) fun x hx => hg x (by simp [hx])
  have hpost := crossAll_length (cat := cat) (ss := post) fun x hx => hg x (by simp [hx])
  have ht := hg t (by simp)
  have hs := hg s (by simp)
  simp only [rows, hn, List.map_append, List.map_cons, crossAll_append, crossAll]
  rw [crossRows_map_right (h := fun y => (y.drop (s.arity cat)).take (t.arity cat) ++
    (y.take (s.arity cat) ++ (y.drop (s.arity cat)).drop (t.arity cat)))]
  · apply crossRows_perm_right
    apply crossRows_swap
    intro x hx y hy z hz
    simp [List.drop_left' (hs x hx), List.take_left' (hs x hx), List.take_left' (ht y hy),
      List.drop_left' (ht y hy)]
  · intro a ha w hw
    obtain ⟨x, hx, w', hw', rfl⟩ := mem_crossRows.1 hw
    obtain ⟨y, hy, z, hz, rfl⟩ := mem_crossRows.1 hw'
    simp only [List.drop_left' (hs x hx), List.take_left' (hs x hx), List.take_left' (ht y hy),
      List.drop_left' (ht y hy)]
    rw [← hpre a ha, ← ht y hy, ← hs x hx, ← hpost z hz]
    exact swapCols_eval a y x z

/-- The region with its leaves `i` and `i + 1` swapped; the region itself
when there is no leaf `i + 1`. -/
def swap (cat : Catalog) (n : Normal) (i : Nat) : Normal :=
  match n.scans.drop i with
  | t :: s :: post => n.swapAt cat (n.scans.take i) t s post
  | _ => n

/-- **Swapping two adjacent leaves keeps the rows**, up to their order. -/
theorem swap_perm {cat : Catalog} {n : Normal} (h : n.Good cat) (i : Nat) :
    (n.swap cat i).Good cat ∧ ((n.swap cat i).eval cat).Perm (n.eval cat) := by
  unfold swap
  split
  · rename_i t s post hd
    exact swapAt_perm h (by rw [← hd, List.take_append_drop])
  · exact ⟨h, .refl _⟩

/-- The region after a sequence of adjacent swaps. -/
def applySwaps (cat : Catalog) : Normal → List Nat → Normal
  | n, [] => n
  | n, i :: sw => applySwaps cat (n.swap cat i) sw

theorem applySwaps_perm {cat : Catalog} :
    ∀ {n : Normal} (sw : List Nat), n.Good cat →
      (n.applySwaps cat sw).Good cat ∧ ((n.applySwaps cat sw).eval cat).Perm (n.eval cat)
  | _, [], h => ⟨h, .refl _⟩
  | n, i :: sw, h => by
    obtain ⟨g1, p1⟩ := swap_perm h i
    obtain ⟨g2, p2⟩ := applySwaps_perm (n := n.swap cat i) sw g1
    exact ⟨g2, p2.trans p1⟩

/-! ## Comparing two normal forms -/

/-- Each atom of `xs` is one of `ys`, or is one with an equality's operands
swapped. -/
def atomsIn (xs ys : List Expr) : Bool :=
  xs.all fun e => decide (e ∈ ys) || decide (flipEq e ∈ ys)

/-- The same leaves in the same order, the same output columns, and the same
atoms as sets, up to the order of an equality's operands. -/
def sameAs (a b : Normal) : Bool :=
  a.scans == b.scans && decide (a.out = b.out) && atomsIn a.atoms b.atoms &&
    atomsIn b.atoms a.atoms

theorem all_of_atomsIn {xs ys : List Expr} (h : atomsIn xs ys = true) (row : Row)
    (hy : ∀ e ∈ ys, (e.eval row).isTrue = true) : ∀ e ∈ xs, (e.eval row).isTrue = true := by
  simp only [atomsIn, List.all_eq_true, Bool.or_eq_true, decide_eq_true_eq] at h
  intro e he
  rcases h e he with h | h
  · exact hy e h
  · rw [← eval_flipEq row e]
    exact hy _ h

theorem eval_of_sameAs {cat : Catalog} {a b : Normal} (h : sameAs a b = true) :
    a.eval cat = b.eval cat := by
  simp only [sameAs, Bool.and_eq_true, beq_iff_eq, decide_eq_true_eq] at h
  obtain ⟨⟨⟨hs, ho⟩, hab⟩, hba⟩ := h
  have hk : a.keep = b.keep := by
    funext row
    apply Bool.eq_iff_iff.2
    simp only [keep, List.all_eq_true]
    exact ⟨all_of_atomsIn hba row, all_of_atomsIn hab row⟩
  have hout : a.outRow = b.outRow := by
    funext row
    simp [outRow, ho]
  simp only [eval, rows, hs, hk, hout]

/-! ## The search, which the comparison checks -/

/-- At most this many orders of the leaves are tried (`7!`, ruling 429). -/
def maxPermutations : Nat := 5040

/-- The ways to place `a`'s leaves (`avail`, with their positions) in the
order of `target`, equal leaf for equal leaf, at most `cap` of them. -/
def placements (cap : Nat) : List Rel → List (Nat × Rel) → List (List Nat)
  | [], _ => [[]]
  | t :: ts, avail =>
    ((avail.filter fun p => p.2 == t).flatMap fun p =>
      (placements cap ts (avail.filter fun q => q.1 != p.1)).map (p.1 :: ·)).take cap

/-- Adjacent swaps that put the leaves at the positions `π` lists first,
second and so on: each leaf bubbles down to its place. -/
def swapsFor (π : List Nat) : List Nat :=
  go (List.range π.length) 0 π
where
  go (cur : List Nat) (j : Nat) : List Nat → List Nat
    | [] => []
    | x :: xs =>
      let k := cur.findIdx (· == x)
      (List.range (k - j)).map (fun d => k - 1 - d) ++
        go (cur.take j ++ x :: (cur.drop j).erase x) (j + 1) xs

/-- The swaps that take `a` to `b`, if a placement of the leaves makes the two
`sameAs`. The search is not proved: `sameAs` checks what it finds. -/
def matchSwaps (cat : Catalog) (a b : Normal) : Option (List Nat) :=
  ((placements maxPermutations b.scans ((List.range a.scans.length).zip a.scans)).map swapsFor).find?
    fun sw => sameAs (a.applySwaps cat sw) b

theorem perm_of_matchSwaps {cat : Catalog} {a b : Normal} {sw : List Nat} (ha : a.Good cat)
    (h : matchSwaps cat a b = some sw) : (a.eval cat).Perm (b.eval cat) := by
  unfold matchSwaps at h
  have hs := List.find?_some h
  have := (applySwaps_perm sw ha).2.symm
  rwa [eval_of_sameAs hs] at this

/-! ## Size -/

/-- The nodes of an expression. -/
def _root_.Substrait.Expr.nodes : Expr → Nat
  | .lit _ | .field _ => 1
  | .un _ a => a.nodes + 1
  | .bin _ a b => a.nodes + b.nodes + 1
  | .ifThen c t e => c.nodes + t.nodes + e.nodes + 1
  | .hof _ l b => l.nodes + b.nodes + 1

/-- The size of a normal form: its leaves and the nodes of its expressions. -/
def nodes (n : Normal) : Nat :=
  n.scans.length + (n.atoms.map Expr.nodes).sum + (n.out.map Expr.nodes).sum

end Normal

/-! ## Normalising a plan -/

/-- The normal form of a plan's join region at its root; any other operator
is a leaf. -/
def Rel.normal (cat : Catalog) : Rel → Normal
  | .cross a b => .cross cat (a.normal cat) (b.normal cat)
  | .join a b .inner on => (Normal.cross cat (a.normal cat) (b.normal cat)).restrict on
  | .filter r c => (r.normal cat).restrict c
  | .project r es => (r.normal cat).project es
  | .emit r m => (r.normal cat).emit m
  | r => .leaf cat r

/-- **The normal form gives the plan's rows**, exactly and in the same order,
on a well-formed catalog. -/
theorem Rel.normal_eval {cat : Catalog} (hcat : cat.WF) :
    ∀ {r : Rel}, r.WF cat → (r.normal cat).Good cat ∧ (r.normal cat).eval cat = r.eval cat
  | .cross a b, ⟨ha, hb⟩ => by
    obtain ⟨ga, ea⟩ := normal_eval hcat ha
    obtain ⟨gb, eb⟩ := normal_eval hcat hb
    refine ⟨Normal.good_cross ga gb, ?_⟩
    rw [Rel.normal, Normal.eval_cross ga gb, ea, eb, Rel.eval]
  | .join a b .inner on, ⟨ha, hb, _⟩ => by
    obtain ⟨ga, ea⟩ := normal_eval hcat ha
    obtain ⟨gb, eb⟩ := normal_eval hcat hb
    refine ⟨Normal.good_cross ga gb, ?_⟩
    rw [Rel.normal, Normal.eval_restrict, Normal.eval_cross ga gb, ea, eb, Rel.eval]
  | .join a b .left on, h => ⟨Normal.good_leaf hcat h, Normal.eval_leaf hcat h⟩
  | .filter r c, ⟨hr, _⟩ => by
    obtain ⟨g, e⟩ := normal_eval hcat hr
    exact ⟨g, by rw [Rel.normal, Normal.eval_restrict, e, Rel.eval]⟩
  | .project r es, ⟨hr, _⟩ => by
    obtain ⟨g, e⟩ := normal_eval hcat hr
    exact ⟨g, by rw [Rel.normal, Normal.eval_project, e, Rel.eval]⟩
  | .emit r m, ⟨hr, _⟩ => by
    obtain ⟨g, e⟩ := normal_eval hcat hr
    exact ⟨g, by rw [Rel.normal, Normal.eval_emit, e, Rel.eval]⟩
  | .read _, h | .values _ _, h | .fetch _ _ _, h | .unionAll _ _, h | .window _ _ _ _, h
  | .semi _ _ _ _, h | .orderBy _ _, h | .distinct _, h | .aggregate _ _ _, h | .unnest _ _, h =>
    ⟨Normal.good_leaf hcat h, Normal.eval_leaf hcat h⟩

/-- The size of a plan's join region, as its normal form counts it: a leaf is
one node and a column per output column. -/
def Rel.regionNodes (cat : Catalog) : Rel → Nat
  | .cross a b => a.regionNodes cat + b.regionNodes cat + 1
  | .join a b .inner on => a.regionNodes cat + b.regionNodes cat + on.nodes + 1
  | .filter r c => r.regionNodes cat + c.nodes + 1
  | .project r es => r.regionNodes cat + (es.map Expr.nodes).sum + 1
  | .emit r m => r.regionNodes cat + m.length + 1
  | r => r.arity cat + 1

/-- A normal form is refused above this many times its plan's size (ruling
429): substituting nested projections can copy expressions. -/
def maxGrowth : Nat := 8

/-- **The same plan up to the order of its rows**, if their normal forms
match after reordering the leaves. `.error` names why not, or the limit hit. -/
def Rel.samePlan (cat : Catalog) (s p : Rel) : Except String Unit :=
  if (s.normal cat).nodes > maxGrowth * s.regionNodes cat ||
      (p.normal cat).nodes > maxGrowth * p.regionNodes cat then
    .error s!"a normal form is over {maxGrowth} times its plan's size"
  else if (s.normal cat).scans.length != (p.normal cat).scans.length then
    .error "the plans join different numbers of inputs"
  else match Normal.matchSwaps cat (s.normal cat) (p.normal cat) with
    | some _ => .ok ()
    | none =>
      if (Normal.placements Normal.maxPermutations (p.normal cat).scans
          ((List.range (s.normal cat).scans.length).zip (s.normal cat).scans)).length ≥
          Normal.maxPermutations then
        .error s!"no match among the first {Normal.maxPermutations} orders of the inputs"
      else .error "the normal forms differ"

/-- **`samePlan` is sound**: the two plans give the same rows, up to their
order, on a well-formed catalog. -/
theorem Rel.samePlan_perm {cat : Catalog} (hcat : cat.WF) {s p : Rel} (hs : s.WF cat)
    (hp : p.WF cat) (h : s.samePlan cat p = .ok ()) : (s.eval cat).Perm (p.eval cat) := by
  unfold Rel.samePlan at h
  split at h
  · cases h
  split at h
  · cases h
  split at h
  · rename_i sw hsw
    have := Normal.perm_of_matchSwaps (normal_eval hcat hs).1 hsw
    rwa [(normal_eval hcat hs).2, (normal_eval hcat hp).2] at this
  · split at h <;> cases h

/-- **`samePlan` confirms a refinement**: a plan that `samePlan` matches
refines the other as a bag of rows, when it is deterministic (ruling 429). -/
theorem Rel.samePlan_refinesBag {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) {s p : Rel} (hs : s.WF cat) (hp : p.WF cat)
    (hd : s.detPlan cat A F K = true) (h : s.samePlan cat p = .ok ()) : s.RefinesBag cat p :=
  Rel.refines_of_perm hcat hA hF hK hs hd (samePlan_perm hcat hs hp h)

/-! ## The catalog's arities only

`substrait-check` computes `samePlan` at the request's catalog, which has the
tables' arities and no rows; `Rel.samePlan_perm` speaks of the catalog it was
computed at. `Rel.samePlan_congr` carries the answer to the data's catalog,
as `Sverify.Analysis.AnalysisCongr` does for the other analyses (ruling 433,
P1). -/

section Congr
variable {c cat : Catalog}

omit [Boxes.Ambient] in
theorem scansWidth_congr (h : ∀ t, (c t).arity = (cat t).arity) (ss : List Rel) :
    scansWidth c ss = scansWidth cat ss := by
  simp only [scansWidth, Rel.arity_congr h]

omit [Boxes.Ambient] in
theorem Rel.normal_congr (h : ∀ t, (c t).arity = (cat t).arity) :
    ∀ r : Rel, r.normal c = r.normal cat
  | .cross a b => by
    simp only [Rel.normal, Normal.cross, Normal.width, scansWidth_congr h, normal_congr h a,
      normal_congr h b]
  | .join a b .inner _ => by
    simp only [Rel.normal, Normal.cross, Normal.width, scansWidth_congr h, normal_congr h a,
      normal_congr h b]
  | .filter r _ | .project r _ | .emit r _ => by simp only [Rel.normal, normal_congr h r]
  | .join _ _ .left _ | .read _ | .values _ _ | .fetch _ _ _ | .unionAll _ _ | .window _ _ _ _
  | .semi _ _ _ _ | .orderBy _ _ | .distinct _ | .aggregate _ _ _ | .unnest _ _ => by
    simp only [Rel.normal, Normal.leaf, Rel.arity_congr h]

omit [Boxes.Ambient] in
theorem Rel.regionNodes_congr (h : ∀ t, (c t).arity = (cat t).arity) :
    ∀ r : Rel, r.regionNodes c = r.regionNodes cat
  | .cross a b | .join a b .inner _ => by
    simp only [Rel.regionNodes, regionNodes_congr h a, regionNodes_congr h b]
  | .filter r _ | .project r _ | .emit r _ => by simp only [Rel.regionNodes, regionNodes_congr h r]
  | .join _ _ .left _ | .read _ | .values _ _ | .fetch _ _ _ | .unionAll _ _ | .window _ _ _ _
  | .semi _ _ _ _ | .orderBy _ _ | .distinct _ | .aggregate _ _ _ | .unnest _ _ => by
    simp only [Rel.regionNodes, Rel.arity_congr h]

omit [Boxes.Ambient] in
theorem Normal.swap_congr (h : ∀ t, (c t).arity = (cat t).arity) (n : Normal) (i : Nat) :
    n.swap c i = n.swap cat i := by
  unfold Normal.swap
  split <;> simp only [Normal.swapAt, scansWidth_congr h, Rel.arity_congr h]

omit [Boxes.Ambient] in
theorem Normal.applySwaps_congr (h : ∀ t, (c t).arity = (cat t).arity) :
    ∀ (n : Normal) (sw : List Nat), n.applySwaps c sw = n.applySwaps cat sw
  | _, [] => rfl
  | n, i :: sw => by
    simp only [Normal.applySwaps, Normal.swap_congr h n i, applySwaps_congr h _ sw]

omit [Boxes.Ambient] in
/-- **`samePlan` reads the catalog's arities only.** -/
theorem Rel.samePlan_congr (h : ∀ t, (c t).arity = (cat t).arity) (s p : Rel) :
    s.samePlan c p = s.samePlan cat p := by
  simp only [Rel.samePlan, Normal.matchSwaps, Normal.applySwaps_congr h, Rel.normal_congr h,
    Rel.regionNodes_congr h]

end Congr

/-! ## Examples

Three tables, `a` with two columns and `b` and `c` with one. -/

private def exCat : Catalog := fun t =>
  if t = "a" then ⟨2, [[.int 1, .int 2], [.int 3, .int 4]]⟩
  else if t = "b" then ⟨1, [[.int 2], [.int 5]]⟩
  else if t = "c" then ⟨1, [[.int 7]]⟩ else ⟨0, []⟩

private def exEq (i j : Nat) : Expr := .bin .eq (.field i) (.field j)
private def exA : Rel := .read "a"
private def exB : Rel := .read "b"
private def exC : Rel := .read "c"
/-- `(a ⋈ b ON a.1 = b.0) ⋈ c ON true`. -/
private def exPlan : Rel := .join (.join exA exB .inner (exEq 1 2)) exC .inner (.lit (.bool true))

-- `b` joined first, its columns put back in place.
#guard (exPlan.samePlan exCat
  (.emit (.join (.join exB exA .inner (exEq 2 0)) exC .inner (.lit (.bool true))) [1, 2, 0, 3])).toBool
-- `c` joined first.
#guard (exPlan.samePlan exCat
  (.emit (.join exC (.join exA exB .inner (exEq 1 2)) .inner (.lit (.bool true))) [1, 2, 3, 0])).toBool
-- The condition as a filter over cross products.
#guard (exPlan.samePlan exCat (.filter (.cross (.cross exA exB) exC) (exEq 1 2))).toBool
-- A different condition is not the same plan.
#guard !(exPlan.samePlan exCat (.filter (.cross (.cross exA exB) exC) (exEq 0 2))).toBool
-- A self-join with its sides swapped: the equality's operands swap too.
#guard (Rel.samePlan exCat (.join exA exA .inner (exEq 0 3))
  (.emit (.join exA exA .inner (exEq 1 2)) [2, 3, 0, 1])).toBool
#guard !(Rel.samePlan exCat (.join exA exA .inner (exEq 0 3))
  (.emit (.join exA exA .inner (exEq 0 3)) [2, 3, 0, 1])).toBool

end Substrait
