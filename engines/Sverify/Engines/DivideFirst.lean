import Sverify.Engines.WrittenPlan
import Sverify.Analysis.ProfileImpl

/-!
# A decimal `AVG` divided first (rulings 320 (b), 323 and 355)

The parser writes a decimal `AVG` as `SUM · 10⁴ ÷ COUNT` (`Parse.decimalAvgs`). An engine whose
product of decimals has 128 bits can't form `SUM · 10⁴` for every sum. Polars never does: its writer
calls `sverify_decimal_div(SUM, COUNT)`, which divides first. `DecimalAvg.divideFirst` writes the same
into the plan the table lowers: with `q = SUM tdiv COUNT` and `r = SUM tmod COUNT`, the quotient is
`q · 10⁴ + (r · 10⁴ ÷ COUNT)`. It rewrites nothing else, and gives `Rel.eval`'s rows on every
catalog (`Rel.eval_divideFirst`).
-/

namespace Substrait

variable [Boxes.Ambient]

/-! ## Rounding a quotient divided first -/

omit [Boxes.Ambient] in
/-- The natural-number core of `roundDivInt?_mul_tdiv`: with `s = q·N + r`, the rounded
`s·p / N` is `q·p` plus the rounded `r·p / N`. -/
private theorem roundDivNat_shift (s N p : Nat) (hN : 0 < N) :
    (2 * (s * p) + N) / (2 * N) = s / N * p + (2 * (s % N * p) + N) / (2 * N) := by
  have hs : s * p = s / N * p * N + s % N * p := by
    conv => lhs; rw [← Nat.div_add_mod s N]
    rw [Nat.add_mul, Nat.mul_comm N (s / N), Nat.mul_right_comm]
  have : 2 * (s * p) + N = (2 * (s % N * p) + N) + s / N * p * (2 * N) := by
    rw [hs]; rw [Nat.mul_add]; rw [show 2 * (s / N * p * N) = s / N * p * (2 * N) by
      rw [Nat.mul_comm 2, Nat.mul_assoc, Nat.mul_comm N 2]]; omega
  rw [this, Nat.add_mul_div_right _ _ (by omega), Nat.add_comm]

omit [Boxes.Ambient] in
/-- **Divide first** (ruling 320, B1): `S · p / n` rounded half away from zero is the
truncated quotient `S.tdiv n` shifted by `p`, plus the remainder's share rounded. The two
parts have the same sign and the second is below `p` in size, so rounding moves only the
second. A decimal `AVG` uses it to keep `S · 10ᵏ` out of its intermediates. -/
theorem roundDivInt?_mul_tdiv (S n : Int) (p : Nat) :
    roundDivInt? (S * p) n = (roundDivInt? (S.tmod n * p) n).map (S.tdiv n * p + ·) := by
  by_cases hn : n = 0
  · simp [roundDivInt?, hn]
  obtain ⟨s, rfl | rfl⟩ := Int.eq_nat_or_neg S <;> obtain ⟨m, rfl | rfl⟩ := Int.eq_nat_or_neg n <;>
    simp only [roundDivInt?, hn, ite_false, Option.map_some, Int.natAbs_mul,
      Int.natAbs_neg, Int.natAbs_natCast, Int.neg_tdiv, Int.tdiv_neg, Int.neg_tmod, Int.tmod_neg,
      ← Int.ofNat_tdiv, ← Int.ofNat_tmod, Option.some.injEq] <;>
    rw [roundDivNat_shift _ _ _ (by omega)] <;>
    have hm : 0 < m := by omega
  all_goals
    have e1 : ((s / m : Nat) : Int) * p = ((s / m * p : Nat) : Int) := by push_cast; rfl
    have e2 : ((s % m : Nat) : Int) * p = ((s % m * p : Nat) : Int) := by push_cast; rfl
    have e3 : (s : Int) * p = ((s * p : Nat) : Int) := by push_cast; rfl
    have hz : s % m * p = 0 → (2 * (s % m * p) + m) / (2 * m) = 0 := fun h => by
      rw [h]; exact Nat.div_eq_of_lt (by omega)
    have hz' : s * p = 0 → s % m * p = 0 := fun h => by
      rcases Nat.mul_eq_zero.mp h with h | h <;> simp [h]
    have hpos : s % m * p ≠ 0 → s * p ≠ 0 := fun h h' => h (hz' h')
    have hq : s * p = 0 → s / m * p = 0 := fun h => by
      rcases Nat.mul_eq_zero.mp h with h | h <;> simp [h]
    simp only [Int.neg_mul, e1, e2, e3]
    generalize s * p = A at *
    generalize s % m * p = R at *
    generalize s / m * p = Q at *
    generalize (2 * R + m) / (2 * m) = T at *
    by_cases hR : R = 0 <;> by_cases hA : A = 0 <;> simp_all <;> omega

-- An exact half, a negative `S`, and a zero remainder, at `p = 10ᵏ`.
#guard roundDivInt? (1 * 10 ^ 0) 2 == some 1 &&
  (roundDivInt? ((1 : Int).tmod 2 * 10 ^ 0) 2).map ((1 : Int).tdiv 2 * 10 ^ 0 + ·) == some 1
#guard roundDivInt? (-7 * 10 ^ 1) 4 == some (-18) &&
  (roundDivInt? ((-7 : Int).tmod 4 * 10 ^ 1) 4).map ((-7 : Int).tdiv 4 * 10 ^ 1 + ·) == some (-18)
#guard (6 : Int).tmod 3 == 0 && roundDivInt? (6 * 10 ^ 2) 3 ==
  (roundDivInt? ((6 : Int).tmod 3 * 10 ^ 2) 3).map ((6 : Int).tdiv 3 * 10 ^ 2 + ·)

namespace DecimalAvg

/-- `SUM · 10⁴ ÷ COUNT` on the columns `s` and `c`, divided first. -/
def quotient (s c : Nat) : Expr :=
  let r : Expr := .bin .dmod (.field s) (.field c)
  let q : Expr := .bin .ddiv (.bin .dsub (.field s) r) (.field c)
  .bin .dadd (.bin .dmul q (.lit (.int 10000))) (.bin .ddiv (.bin .dmul r (.lit (.int 10000))) (.field c))

/-- Columns `s` and `c` of an aggregate with `g` keys and measures `ms` are a `SUM` and a
`COUNT` of the same values (ruling 321, C2). -/
def averageAt (g : Nat) (ms : List Measure) (s c : Nat) : Bool :=
  decide (g ≤ s) && decide (g ≤ c) &&
    match ms[s - g]?, ms[c - g]? with
    | some mi, some mj => decide (mi.fn = .sum ∧ mj.fn = .count ∧ mj.arg = mi.arg ∧
        mj.filter = mi.filter ∧ mj.distinct = mi.distinct)
    | _, _ => false

/-- The decimal `AVG` `e` computes over `r`, if it is one: the conversion applied to the
quotient, and the columns of the `SUM` and the `COUNT`. -/
def avg? (r : Rel) (e : Expr) : Option (UnFn × Nat × Nat) :=
  match r, e with
  | .aggregate _ gs ms, .un k (.bin .ddiv (.bin .dmul (.field s) (.lit (.int 10000))) (.field c)) =>
    if averageAt gs.length ms s c then some (k, s, c) else none
  | _, _ => none

/-- A projection's expression over `r`: a decimal `AVG` divided first, anything else as
written. -/
def divided (r : Rel) (e : Expr) : Expr :=
  match avg? r e with
  | some (k, s, c) => .un k (quotient s c)
  | none => e

/-- **Every decimal `AVG` divided first** (ruling 323): the projections over an aggregate that
divide its `SUM` by its `COUNT`; everything else as written. -/
def divideFirst : Rel → Rel
  | .read t => .read t
  | .values n rows => .values n rows
  | .filter r c => .filter (divideFirst r) c
  | .project r es => .project (divideFirst r) (es.map (divided r))
  | .emit r m => .emit (divideFirst r) m
  | .cross a b => .cross (divideFirst a) (divideFirst b)
  | .join a b ty on => .join (divideFirst a) (divideFirst b) ty on
  | .fetch r o n => .fetch (divideFirst r) o n
  | .unionAll a b => .unionAll (divideFirst a) (divideFirst b)
  | .window r part sort fns => .window (divideFirst r) part sort fns
  | .semi a b anti on => .semi (divideFirst a) (divideFirst b) anti on
  | .orderBy r keys => .orderBy (divideFirst r) keys
  | .distinct r => .distinct (divideFirst r)
  | .aggregate r gs ms => .aggregate (divideFirst r) gs ms
  | .unnest r c => .unnest (divideFirst r) c

omit [Boxes.Ambient] in
theorem avg?_some {r : Rel} {e : Expr} {k : UnFn} {s c : Nat} (h : avg? r e = some (k, s, c)) :
    (∃ inp gs ms, r = .aggregate inp gs ms ∧ averageAt gs.length ms s c = true) ∧
      e = .un k (.bin .ddiv (.bin .dmul (.field s) (.lit (.int 10000))) (.field c)) := by
  unfold avg? at h
  split at h
  · split at h
    · rename_i ha
      simp only [Option.some.injEq, Prod.mk.injEq] at h
      obtain ⟨rfl, rfl, rfl⟩ := h
      exact ⟨⟨_, _, _, rfl, ha⟩, rfl⟩
    · cases h
  · cases h

/-! ## The rows of an aggregate's `SUM` and `COUNT` -/

omit [Boxes.Ambient] in
/-- On this row, where column `s` holds a number, column `c` holds a positive count. -/
def Counted (s c : Nat) (row : Row) : Prop :=
  ∀ x, (row.getD s .null).unscaled? = some x → ∃ n : Int, 0 < n ∧ row.getD c .null = .int n

/-- **A row of an aggregate's `SUM` and `COUNT` of the same values** over fewer than `N` rows:
where the sum is a number, the count is positive, and below `N`. -/
theorem counted_of_mem {cat : Catalog} {inp : Rel} {gs : List Expr} {ms : List Measure}
    {s c N : Nat} (ha : averageAt gs.length ms s c = true) (hN : (inp.eval cat).length < N)
    {row : Row} (h : row ∈ (Rel.aggregate inp gs ms).eval cat) :
    ∀ x, (row.getD s .null).unscaled? = some x →
      ∃ n : Nat, 0 < n ∧ n < N ∧ row.getD c .null = .int n := by
  simp only [averageAt, Bool.and_eq_true, decide_eq_true_eq] at ha
  obtain ⟨⟨hs, hc⟩, hm⟩ := ha
  obtain ⟨mi, hi⟩ : ∃ m, ms[s - gs.length]? = some m := by
    cases h' : ms[s - gs.length]? with
    | none => simp [h'] at hm
    | some m => exact ⟨m, rfl⟩
  obtain ⟨mj, hj⟩ : ∃ m, ms[c - gs.length]? = some m := by
    cases h' : ms[c - gs.length]? with
    | none => simp [hi, h'] at hm
    | some m => exact ⟨m, rfl⟩
  simp only [hi, hj] at hm
  obtain ⟨hsum, hcount, harg, hfil, hdis⟩ := of_decide_eq_true hm
  have h' : row ∈ aggregateEval gs ms (inp.eval cat) := h
  have : ∃ k grp, row = k ++ ms.map (·.eval grp) ∧ k.length = gs.length ∧
      grp.length ≤ (inp.eval cat).length := by
    unfold aggregateEval at h'
    split at h'
    · rename_i hg
      simp only [List.mem_singleton] at h'
      exact ⟨[], inp.eval cat, by simpa using h', by simp [List.isEmpty_iff.mp hg], Nat.le_refl _⟩
    · simp only [List.mem_map] at h'
      obtain ⟨k, hk, rfl⟩ := h'
      obtain ⟨y, _, rfl⟩ := List.mem_map.mp (canonReps_sub hk)
      exact ⟨_, _, rfl, by simp [groupKey], List.length_filter_le _ _⟩
  obtain ⟨k, grp, rfl, hk, hlen⟩ := this
  have col : ∀ i m, gs.length ≤ i → ms[i - gs.length]? = some m →
      (k ++ ms.map (·.eval grp)).getD i .null = m.eval grp := fun i m hle hm => by
    rw [List.getD_eq_getElem?_getD, List.getElem?_append_right (hk ▸ hle), hk,
      List.getElem?_map, hm]
    rfl
  intro x hx
  rw [col s mi hs hi, Measure.eval_eq (by rw [hsum]; rfl), hsum] at hx
  rw [col c mj hc hj, Measure.eval_eq (by rw [hcount]; rfl), hcount]
  have hsame : mj.inputs grp = mi.inputs grp := by
    simp only [Measure.inputs, Measure.kept, harg, hfil, hdis]
  have hle : (mi.inputs grp).length ≤ grp.length := by
    have hk : (mi.kept grp).length ≤ grp.length := by
      unfold Measure.kept; split
      · exact Nat.le_refl _
      · exact List.length_filter_le _ _
    have hv : (((mi.kept grp).map fun row => mi.arg.eval row).filter (· != .null)).length ≤
        grp.length :=
      Nat.le_trans (List.length_filter_le _ _) (by rw [List.length_map]; exact hk)
    unfold Measure.inputs
    split
    · exact Nat.le_trans (canonReps_length_le _) hv
    · exact hv
  refine ⟨(mi.inputs grp).length, ?_, by omega, by rw [hsame]; rfl⟩
  cases hvs : mi.inputs grp with
  | nil => rw [hvs] at hx; simp [AggFn.apply] at hx
  | cons v vs => simp

/-! ## The quotient is the one written -/

omit [Boxes.Ambient] in
theorem roundDivInt?_exact (q : Int) {n : Int} (hn : n ≠ 0) : roundDivInt? (q * n) n = some q := by
  have h := roundDivInt?_mul_tdiv (q * n) n 1
  have h0 : roundDivInt? 0 n = some 0 := by
    have : 0 < n.natAbs := Int.natAbs_pos.2 hn
    have hq : (n.natAbs / (2 * n.natAbs) : Nat) = 0 := Nat.div_eq_of_lt (by omega)
    simp [roundDivInt?, hn, hq]
  simpa [Int.mul_tmod_left, Int.mul_tdiv_cancel q hn, h0] using h

/-- **Dividing first changes neither value nor raise** (ruling 323, D1), on a row where a
numeric `SUM` has a positive `COUNT`: both sides give one value and raise nowhere. -/
theorem quotient_evalP {s c : Nat} {row : Row} (h : Counted s c row) :
    ∃ v, (quotient s c).evalP Profile.reference row = .ok v ∧
      (Expr.bin .ddiv (.bin .dmul (.field s) (.lit (.int 10000))) (.field c)).evalP
        Profile.reference row = .ok v ∧
      (quotient s c).eval row = v ∧
      (Expr.bin .ddiv (.bin .dmul (.field s) (.lit (.int 10000))) (.field c)).eval row = v := by
  have hS : ∀ x, (row.getD s .null).unscaled? = some x → ∃ n : Int, 0 < n ∧ row.getD c .null = .int n := h
  cases hx : (row.getD s .null).unscaled? with
  | none =>
    refine ⟨.null, ?_⟩
    generalize hv : row.getD s .null = v at hx
    generalize hw : row.getD c .null = w
    cases v <;> simp [Value.unscaled?] at hx <;>
      simp only [quotient, Expr.evalP, Expr.eval, hv, hw] <;>
      cases w <;> exact ⟨rfl, rfl, rfl, rfl⟩
  | some x =>
    obtain ⟨n, hn, hc⟩ := hS x hx
    have hn0 : n ≠ 0 := by omega
    have hsub : x - x.tmod n = x.tdiv n * n := by
      have := Int.tmod_add_tdiv_mul x n; omega
    have hex := roundDivInt?_exact (x.tdiv n) hn0
    have hB := roundDivInt?_mul_tdiv x n 10000
    obtain ⟨t, ht⟩ : ∃ t, roundDivInt? (x.tmod n * 10000) n = some t := by
      simp [roundDivInt?, hn0]
    rw [show ((10000 : Nat) : Int) = 10000 from rfl, ht, Option.map_some] at hB
    generalize hv : row.getD s .null = v at hx
    refine ⟨.int (x.tdiv n * 10000 + t), ?_⟩
    rw [List.getD_eq_getElem?_getD] at hv hc
    cases v <;> simp [Value.unscaled?] at hx <;> subst hx <;>
      refine ⟨?_, ?_, ?_, ?_⟩ <;>
      simp [quotient, Expr.evalP, Expr.eval, Impl.lean, Profile.reference, hv, hc,
        BinFn.issue, BinFn.apply, raiseIf, hn0, hsub, hex, ht, hB,
        bind, Except.bind]

/-- A divided expression has the value of the one written, on the aggregate's rows. -/
theorem divided_eval {cat : Catalog} {r : Rel} {e : Expr} {row : Row} (h : row ∈ r.eval cat) :
    (divided r e).eval row = e.eval row ∧
      ((divided r e).RaisesOn Profile.reference row ↔ e.RaisesOn Profile.reference row) := by
  unfold divided
  cases he : avg? r e with
  | none => exact ⟨rfl, Iff.rfl⟩
  | some p =>
  obtain ⟨k, s, c⟩ := p
  obtain ⟨⟨inp, gs, ms, rfl, ha⟩, rfl⟩ := avg?_some he
  have hcounted : Counted s c row := fun x hx => by
    obtain ⟨n, hn, -, hc⟩ := counted_of_mem ha (Nat.lt_succ_self _) h x hx
    exact ⟨n, by omega, hc⟩
  obtain ⟨v, h1, h2, h3, h4⟩ := quotient_evalP hcounted
  constructor
  · show Impl.lean.un k ((quotient s c).eval row) = Impl.lean.un k _
    rw [h3, h4]
  · simp only [Expr.RaisesOn, Expr.evalP.eq_3 _ _ k, h1, h2]

end DecimalAvg

omit [Boxes.Ambient] in
/-- Dividing first keeps a plan's arity. -/
theorem Rel.arity_divideFirst (cat : Catalog) : ∀ r : Rel, (DecimalAvg.divideFirst r).arity cat = r.arity cat
  | .read _ | .values _ _ => rfl
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => by
    simp [DecimalAvg.divideFirst, arity, Rel.arity_divideFirst cat r]
  | .project r es | .window r _ _ es => by
    simp [DecimalAvg.divideFirst, arity, Rel.arity_divideFirst cat r]
  | .emit _ _ | .aggregate _ _ _ => by simp [DecimalAvg.divideFirst, arity]
  | .cross a b | .join a b _ _ => by
    simp [DecimalAvg.divideFirst, arity, Rel.arity_divideFirst cat a, Rel.arity_divideFirst cat b]
  | .unionAll a _ | .semi a _ _ _ => by
    simp [DecimalAvg.divideFirst, arity, Rel.arity_divideFirst cat a]

/-- **Dividing first gives `Rel.eval`'s rows** (ruling 323, D1), on every catalog. -/
theorem Rel.eval_divideFirst (cat : Catalog) : ∀ r : Rel, (DecimalAvg.divideFirst r).eval cat = r.eval cat
  | .read _ | .values _ _ => rfl
  | .filter r _ | .emit r _ | .fetch r _ _ | .window r _ _ _ | .orderBy r _ | .distinct r
  | .unnest r _ | .aggregate r _ _ => by
    simp only [DecimalAvg.divideFirst, eval, Rel.eval_divideFirst cat r]
  | .project r es => by
    simp only [DecimalAvg.divideFirst, eval, Rel.eval_divideFirst cat r, List.map_map]
    exact List.map_congr_left fun row hr => by
      congr 1
      exact List.map_congr_left fun e _ => (DecimalAvg.divided_eval hr).1
  | .cross a b | .unionAll a b | .semi a b _ _ => by
    simp only [DecimalAvg.divideFirst, eval, Rel.eval_divideFirst cat a, Rel.eval_divideFirst cat b]
  | .join a b ty _ => by
    cases ty <;> simp only [DecimalAvg.divideFirst, eval, Rel.eval_divideFirst cat a,
      Rel.eval_divideFirst cat b, Rel.arity_divideFirst]

/-- **Dividing first raises nowhere the plan does not** (ruling 355, S4). -/
theorem Rel.not_raises_divideFirst {cat : Catalog} :
    ∀ {r : Rel}, ¬r.Raises Profile.reference cat →
      ¬(DecimalAvg.divideFirst r).Raises Profile.reference cat := by
  have rows : ∀ {r : Rel}, ¬r.Raises Profile.reference cat →
      ¬(DecimalAvg.divideFirst r).Raises Profile.reference cat →
      (DecimalAvg.divideFirst r).eval cat Profile.reference.impl =
        r.eval cat Profile.reference.impl := fun h h' => by
    rw [Rel.evalI_reference h, Rel.evalI_reference h', Rel.eval_divideFirst]
  intro r
  induction r with
  | read _ | values _ _ => exact id
  | emit r _ ih | fetch r _ _ ih | window r _ _ _ ih | orderBy r _ ih | distinct r ih
  | unnest r _ ih => exact ih
  | filter r c ih =>
    intro h
    have hr : ¬r.Raises Profile.reference cat := fun hh => h (.inl hh)
    simp only [DecimalAvg.divideFirst, Rel.Raises, rows hr (ih hr), not_or]
    exact ⟨ih hr, fun hh => h (.inr hh)⟩
  | project r es ih =>
    intro h
    have hr : ¬r.Raises Profile.reference cat := fun hh => h (.inl hh)
    simp only [DecimalAvg.divideFirst, Rel.Raises, rows hr (ih hr), not_or]
    refine ⟨ih hr, fun ⟨row, hrow, e', he', hraise⟩ => h (.inr ⟨row, hrow, ?_⟩)⟩
    obtain ⟨e, he, rfl⟩ := List.mem_map.mp he'
    rw [Rel.evalI_reference hr] at hrow
    exact ⟨e, he, (DecimalAvg.divided_eval hrow).2.mp hraise⟩
  | aggregate r gs ms ih =>
    intro h
    have hr : ¬r.Raises Profile.reference cat := fun hh => h (.inl hh)
    simp only [DecimalAvg.divideFirst, Rel.Raises, rows hr (ih hr), not_or]
    exact ⟨ih hr, fun hh => h (.inr hh)⟩
  | cross a b iha ihb | unionAll a b iha ihb =>
    intro h
    simp only [DecimalAvg.divideFirst, Rel.Raises, not_or]
    exact ⟨iha fun hh => h (.inl hh), ihb fun hh => h (.inr hh)⟩
  | join a b _ on iha ihb | semi a b _ on iha ihb =>
    intro h
    have ha : ¬a.Raises Profile.reference cat := fun hh => h (.inl hh)
    have hb : ¬b.Raises Profile.reference cat := fun hh => h (.inr (.inl hh))
    simp only [DecimalAvg.divideFirst, Rel.Raises, rows ha (iha ha), rows hb (ihb hb), not_or]
    exact ⟨iha ha, ihb hb, fun hh => h (.inr (.inr hh))⟩

/-! ## Plans without a decimal product -/

omit [Boxes.Ambient] in
/-- **Dividing first leaves a plan alone** whose expressions none divide first: in particular
one without a decimal product. -/
theorem Rel.divideFirst_eq_self :
    ∀ {r : Rel}, (∀ e ∈ r.mappedExprs, ∀ r0 : Rel, DecimalAvg.divided r0 e = e) →
      DecimalAvg.divideFirst r = r := by
  intro r
  induction r with
  | read _ | values _ _ => exact fun _ => rfl
  | emit r _ ih | fetch r _ _ ih | window r _ _ _ ih | orderBy r _ ih | distinct r ih
  | unnest r _ ih => exact fun h => by simp only [DecimalAvg.divideFirst, ih h]
  | filter r _ ih =>
    exact fun h => by
      simp only [DecimalAvg.divideFirst, ih fun e he => h e (List.mem_cons_of_mem _ he)]
  | project r es ih =>
    intro h
    have hes : es.map (DecimalAvg.divided r) = es :=
      (List.map_congr_left fun e he => h e (List.mem_append_left _ he) r).trans (List.map_id es)
    simp only [DecimalAvg.divideFirst, ih fun e he => h e (List.mem_append_right _ he), hes]
  | aggregate r _ _ ih =>
    exact fun h => by
      simp only [DecimalAvg.divideFirst, ih fun e he => h e (List.mem_append_right _ he)]
  | cross a b iha ihb | unionAll a b iha ihb =>
    exact fun h => by
      simp only [DecimalAvg.divideFirst, iha fun e he => h e (List.mem_append_left _ he),
        ihb fun e he => h e (List.mem_append_right _ he)]
  | join a b _ _ iha ihb | semi a b _ _ iha ihb =>
    exact fun h => by
      simp only [DecimalAvg.divideFirst,
        iha fun e he => h e (List.mem_cons_of_mem _ (List.mem_append_left _ he)),
        ihb fun e he => h e (List.mem_cons_of_mem _ (List.mem_append_right _ he))]

/-! ## The written plan (ruling 585, amendment A) -/

namespace DecimalAvg

omit [Boxes.Ambient] in
/-- An `AVG` divided first is no `AVG` to divide. -/
theorem avg?_quotient (r : Rel) (k : UnFn) (s c : Nat) : avg? r (.un k (quotient s c)) = none := by
  cases h : avg? r (.un k (quotient s c)) with
  | none => rfl
  | some q => obtain ⟨_, h⟩ := avg?_some (k := q.1) (s := q.2.1) (c := q.2.2) h; cases h

omit [Boxes.Ambient] in
/-- Which `AVG` an expression computes over an aggregate is a matter of its measures alone. -/
theorem avg?_congr {r r' : Rel} {gs : List Expr} {ms ms' : List Measure}
    (h : ∀ s c, averageAt gs.length ms s c = averageAt gs.length ms' s c) (e : Expr) :
    avg? (.aggregate r gs ms) e = avg? (.aggregate r' gs ms') e := by
  by_cases he : ∃ k s c,
      e = .un k (.bin .ddiv (.bin .dmul (.field s) (.lit (.int 10000))) (.field c))
  · obtain ⟨k, s, c, rfl⟩ := he
    simp only [avg?, h]
  · have hn (r0 : Rel) : avg? r0 e = none := by
      cases ha : avg? r0 e with
      | none => rfl
      | some q => exact absurd ⟨q.1, q.2.1, q.2.2, (avg?_some (k := q.1) ha).2⟩ he
    rw [hn, hn]

omit [Boxes.Ambient] in
theorem avg?_divideFirst (r : Rel) (e : Expr) : avg? (divideFirst r) e = avg? r e := by
  cases r with
  | aggregate r gs ms => exact avg?_congr (fun _ _ => rfl) e
  | _ => rfl

omit [Boxes.Ambient] in
/-- **Dividing first once is enough.** -/
theorem divideFirst_idem (r : Rel) : divideFirst (divideFirst r) = divideFirst r := by
  have he (r : Rel) (e : Expr) : divided (divideFirst r) (divided r e) = divided r e := by
    cases h : avg? r e with
    | none => simp only [divided, h, avg?_divideFirst]
    | some q => simp only [divided, h, avg?_quotient]
  induction r with
  | read _ | values _ _ => rfl
  | project r es ih => simp [divideFirst, ih, he]
  | _ => simp_all [divideFirst]

omit [Boxes.Ambient] in
theorem averageAt_writeSorts (g : Nat) (ms : List Measure) (s c : Nat) :
    averageAt g (ms.map Measure.writeSorts) s c = averageAt g ms s c := by
  simp only [averageAt, List.getElem?_map]
  cases ms[s - g]? <;> cases ms[c - g]? <;> rfl

omit [Boxes.Ambient] in
theorem avg?_writeSorts (r : Rel) (e : Expr) : avg? r.writeSorts e = avg? r e := by
  cases r with
  | aggregate r gs ms => exact avg?_congr (averageAt_writeSorts _ ms) e
  | _ => rfl

omit [Boxes.Ambient] in
/-- Stating the sorts' placements and dividing first don't meet. -/
theorem divideFirst_writeSorts (r : Rel) : divideFirst r.writeSorts = (divideFirst r).writeSorts := by
  induction r with
  | read _ | values _ _ => rfl
  | project r es ih =>
    have h : divided r.writeSorts = divided r := by funext e; simp only [divided, avg?_writeSorts]
    simp only [divideFirst, Rel.writeSorts, ih, h]
  | _ => simp_all [divideFirst, Rel.writeSorts]

/-- A layer of shims hides an aggregate and shows none. -/
theorem avg?_of_aggShims {ks : List AggShimKind} {t : ProfileTable} {cat : Catalog} {r : Rel} {e : Expr}
    {q : UnFn × Nat × Nat} (h : avg? (r.aggShimsWith ks t cat) e = some q) : avg? r e = some q := by
  cases r with
  | aggregate r gs ms =>
    simp only [Rel.aggShimsWith] at h
    split at h
    · simp [shimAggregate, avg?] at h
    · exact avg?_congr (fun _ _ => rfl) e ▸ h
  | window r part sort fns =>
    simp only [Rel.aggShimsWith] at h
    split at h <;> simp [shimWindow, avg?] at h
  | _ => simp [Rel.aggShimsWith, avg?] at h

/-- The guards of the shims divide nothing. -/
theorem divided_guards {r : Rel} {α : Type}
    {S : α → Option (List α × (Nat → Expr))}
    (hS : ∀ x cs g, S x = some (cs, g) → ∃ k ∈ aggShimKinds, g = k.guard) :
    ∀ (xs : List α) (c : Nat), (guardExprs S c xs).map (divided r) = guardExprs S c xs
  | [], _ => rfl
  | x :: xs, c => by
    have hf (n : Nat) : divided r (.field n) = .field n := by
      cases h : avg? r (.field n) with
      | none => simp only [divided, h]
      | some q => obtain ⟨_, h⟩ := avg?_some (k := q.1) (s := q.2.1) (c := q.2.2) h; cases h
    have hg : ∀ k ∈ aggShimKinds, ∀ n, divided r (k.guard n) = k.guard n := by
      intro k hk n
      cases h : avg? r (k.guard n) with
      | none => simp only [divided, h]
      | some q =>
        obtain ⟨_, h⟩ := avg?_some (k := q.1) (s := q.2.1) (c := q.2.2) h
        simp only [aggShimKinds, List.mem_cons, List.not_mem_nil, or_false] at hk
        rcases hk with rfl | rfl | rfl <;> cases h
    simp only [guardExprs, List.map_cons, divided_guards hS xs]
    congr 1
    cases h : S x with
    | none => exact hf c
    | some p => obtain ⟨k, hk, hp⟩ := hS x p.1 p.2 h; simp only [hp, hg k hk]

/-- A plan with nothing to divide has nothing to divide once its shims are written. -/
theorem divideFirst_aggShims {t : ProfileTable} {cat : Catalog} {r : Rel} (h : divideFirst r = r) :
    divideFirst (r.aggShims t cat) = r.aggShims t cat := by
  have hm : ∀ x cs g, Measure.shimWith aggShimKinds t x = some (cs, g) →
      ∃ k ∈ aggShimKinds, g = k.guard := fun x cs g hx => by
    obtain ⟨k, hk, hp⟩ := Option.map_eq_some_iff.mp hx
    exact ⟨k, List.mem_of_find?_eq_some hk, (Prod.mk.inj hp).2.symm⟩
  have hw : ∀ x cs g, WinFn.shimWith aggShimKinds t x = some (cs, g) →
      ∃ k ∈ aggShimKinds, g = k.guard := fun x cs g hx => by
    cases x with
    | agg m sort fr =>
      simp only [WinFn.shimWith] at hx
      split at hx
      · rename_i k hk
        split at hx
        · exact ⟨k, List.mem_of_find?_eq_some hk, (Prod.mk.inj (Option.some.inj hx)).2.symm⟩
        · cases hx
      · cases hx
    | _ => cases hx
  simp only [Rel.aggShims]
  induction r with
  | read _ | values _ _ => rfl
  | project r es ih =>
    simp only [divideFirst, Rel.project.injEq] at h
    simp only [Rel.aggShimsWith, divideFirst, ih h.1, Rel.project.injEq, true_and]
    refine (List.map_congr_left fun e he => ?_).trans h.2
    cases ha : avg? (r.aggShimsWith aggShimKinds t cat) e with
    | some q => simp only [divided, ha, avg?_of_aggShims ha]
    | none =>
      have := List.map_inj_left.mp (h.2.trans (List.map_id es).symm) e he
      simp only [divided, ha]
      exact this.symm
  | aggregate r gs ms ih =>
    simp only [divideFirst, Rel.aggregate.injEq, and_true] at h
    simp only [Rel.aggShimsWith]
    split
    · simp only [shimAggregate, divideFirst, ih h, divided_guards hm]
    · simp only [divideFirst, ih h]
  | window r part sort fns ih =>
    simp only [divideFirst, Rel.window.injEq, and_true] at h
    simp only [Rel.aggShimsWith]
    split
    · simp only [shimWindow, divideFirst, ih h, divided_guards hw]
    · simp only [divideFirst, ih h]
  | cross a b iha ihb | unionAll a b iha ihb | join a b _ _ iha ihb | semi a b _ _ iha ihb =>
    simp only [divideFirst, Rel.cross.injEq, Rel.unionAll.injEq, Rel.join.injEq, Rel.semi.injEq,
      and_true] at h
    simp only [Rel.aggShimsWith, divideFirst, iha h.1, ihb h.2]
  | filter r _ ih | emit r _ ih | fetch r _ _ ih | orderBy r _ ih | distinct r ih | unnest r _ ih =>
    simp only [divideFirst, Rel.filter.injEq, Rel.emit.injEq, Rel.fetch.injEq, Rel.orderBy.injEq,
      Rel.distinct.injEq, Rel.unnest.injEq, and_true] at h
    simp only [Rel.aggShimsWith, divideFirst, ih h]

/-- **The plan written for an engine holds nothing more to divide**: divided first, with its shims and
its sorts' placements written, it is its own rewrite. So what the engine is modelled to lower for it is
the lowering of the plan itself. -/
theorem divideFirst_written (t : ProfileTable) (cat : Catalog) (r : Rel) :
    divideFirst ((divideFirst r).enginePlan t cat) = (divideFirst r).enginePlan t cat := by
  rw [Rel.enginePlan, divideFirst_writeSorts, divideFirst_aggShims (divideFirst_idem r)]

end DecimalAvg

/-! ## Examples (ruling 323, D2) -/

#guard letI := Boxes.Ambient.none
  let avg (count : Measure) : Rel :=
    .project (.aggregate (.read "t") [] [⟨.sum, .field 0, false, none, []⟩, count])
      [.un (.dkind 19 6) (.bin .ddiv (.bin .dmul (.field 0) (.lit (.int 10000))) (.field 1))]
  -- A `COUNT` of the `SUM`'s values: divided first.
  (DecimalAvg.divideFirst (avg ⟨.count, .field 0, false, none, []⟩) ==
    .project (.aggregate (.read "t") [] [⟨.sum, .field 0, false, none, []⟩,
      ⟨.count, .field 0, false, none, []⟩]) [.un (.dkind 19 6) (DecimalAvg.quotient 0 1)]) &&
  -- `COUNT(*)`: as written.
  DecimalAvg.divideFirst (avg ⟨.count, .lit (.int 1), false, none, []⟩) ==
    avg ⟨.count, .lit (.int 1), false, none, []⟩

end Substrait
