import Sverify.Analysis.Safety

/-!
# Guard elimination

Engines compute integers in 64 bits, where Lean's integers are unbounded,
and an engine may wrap around there: Polars does (`polars-int-arith`), Spark
without ANSI mode (`spark-int-arith`) and DataFusion too, while DuckDB raises
(`duckdb-R15-int-arith`). So the SQL that `sverify.sql` writes checks every
operation: a sum or product outside 64 bits raises, so does a division by
zero (Lean: NULL), and so on. These guards cost a `CASE` per operation.

When `Rel.mayIssues` reports nothing for a plan, nothing can go wrong on any
row the plan evaluates, and the guards never fire. This module proves that
running the plan without them gives the same result.

* `Impl` is an engine's own implementation of the functions, without
  checks. `Impl.Faithful` is what is assumed of it, function by function:
  it agrees with Lean wherever `UnFn.issue` and `BinFn.issue` report
  nothing. Wrapping 64-bit addition is faithful (it is exact in range);
  so is a division that does whatever it likes when dividing by zero. This
  is the trusted part, the same per-function semantics each dialect's hooks
  already implement, minus the checks.
* `Rel.eval cat I` runs a plan with those functions. Integer `SUM` keeps its check
  (`Issue.sumWraps` comes from a group's rows, so contracts on rows rarely
  rule it out).
* `Rel.evalI_eq`: if every issue a plan can run into is assumed, a `SUM`
  that may wrap or an overflow to `±∞` (#575, whose check the written SQL
  keeps), the unchecked plan computes `Rel.eval`. `Rel.guardFree_sound`
  derives this from an empty `Rel.mayIssues` (up to assumed issues), which is
  what `substrait-check --contract` reports as `guard_free`.
* `Rel.evalG_marks`: the same per expression. `Rel.marks` lists the
  expressions without abstract issues, `Rel.evalG` runs only those
  unchecked, and the result is `Rel.eval` whatever the other expressions
  may run into; `substrait-check --contract` reports the list as
  `unchecked`.

`Rel.HasIssue` looks at the rows of `Rel.loose`, the plan with the filters an
engine may reorder removed, which has all the plan's rows only when no left
join has a right side that `loose` changes (`Rel.looseSub`); otherwise
the theorem does not apply and the guards stay.
-/

namespace Substrait

/-! ## Expressions -/

variable [Boxes.Ambient]
/-- Agrees with Lean wherever Lean reports no issue. -/
def Impl.Faithful (I : Impl) : Prop :=
  (∀ f v, f.issue v = none → I.un f v = f.apply v) ∧
    ∀ f v w, f.issue v w = none → I.bin f v w = f.apply v w

/-- Lean's own functions are faithful. -/
theorem Impl.lean_faithful : Impl.Faithful Impl.lean :=
  ⟨fun _ _ _ => rfl, fun _ _ _ _ => rfl⟩

/-- **Unchecked evaluation is exact** where no issue happens. -/
theorem Expr.evalI_eq {I : Impl} (hI : I.Faithful) {row : Row} :
    ∀ {e : Expr}, e.issues row = [] → e.eval row I = e.eval row
  | .lit _, _ | .field _, _ => rfl
  | .un f a, h => by
    simp only [issues, List.append_eq_nil_iff, Option.toList_eq_nil_iff, Option.map_eq_none_iff] at h
    simp only [eval, evalI_eq hI h.1]
    exact hI.1 f _ (Option.or_eq_none_iff.mp h.2).1
  | .bin f a b, h => by
    simp only [issues, List.append_eq_nil_iff, Option.toList_eq_nil_iff, Option.map_eq_none_iff] at h
    simp only [eval, evalI_eq hI h.1.1, evalI_eq hI h.1.2]
    exact hI.2 f _ _ (Option.or_eq_none_iff.mp h.2).1
  | .ifThen c t e, h => by
    simp only [issues, List.append_eq_nil_iff] at h
    simp only [eval, evalI_eq hI h.1]
    split
    · rename_i hc; simp only [hc, ↓reduceIte] at h; exact evalI_eq hI h.2
    · rename_i hc; simp only [hc, Bool.false_eq_true, ↓reduceIte] at h; exact evalI_eq hI h.2
  | .hof f l b, h => by
    simp only [issues, List.append_eq_nil_iff, List.flatMap_eq_nil_iff] at h
    simp only [eval, evalI_eq hI h.1]
    exact HoFn.apply_congr f _ fun x hx => evalI_eq hI (h.2 x hx)

omit [Boxes.Ambient] in
/-- A call whose only issue is assumed (`Issue.assumed`: an overflow to `±∞`)
has no error issue: the engine's function agrees with Lean's there. -/
theorem issue_none_of_assumed {o i : Option Issue} {k : Issue} (h : o.or i = some k)
    (hk : k.assumed = true) (h1 : o ≠ some .sumWraps) (h2 : o ≠ some .infinite) : o = none := by
  cases o with
  | none => rfl
  | some k' =>
    simp only [Option.some_or, Option.some.injEq] at h
    subst h
    cases k' <;> simp_all [Issue.assumed]

/-- **Unchecked evaluation is exact** where every issue is assumed: a
`SUM` (which keeps its check) or an overflow to `±∞` (#575), where Lean keeps
the IEEE value an engine gives. -/
theorem Expr.evalI_eq_assumed {I : Impl} (hI : I.Faithful) {row : Row} :
    ∀ {e : Expr}, (∀ p ∈ e.issues row, p.1.assumed = true) → e.eval row I = e.eval row
  | .lit _, _ | .field _, _ => rfl
  | .un f a, h => by
    have ha : ∀ p ∈ a.issues row, p.1.assumed = true := fun p hp => h p (by simp [issues, hp])
    simp only [eval, evalI_eq_assumed hI ha]
    apply hI.1 f _
    cases hk : f.issueAll (a.eval row) with
    | none => exact (Option.or_eq_none_iff.mp hk).1
    | some k =>
      have := h (k, .un f a) (by simp [issues, hk])
      exact issue_none_of_assumed hk this (f.issue_ne_sumWraps _) (f.issue_ne_infinite _)
  | .bin f a b, h => by
    have ha : ∀ p ∈ a.issues row, p.1.assumed = true := fun p hp => h p (by simp [issues, hp])
    have hb : ∀ p ∈ b.issues row, p.1.assumed = true := fun p hp => h p (by simp [issues, hp])
    simp only [eval, evalI_eq_assumed hI ha, evalI_eq_assumed hI hb]
    apply hI.2 f _ _
    cases hk : f.issueAll (a.eval row) (b.eval row) with
    | none => exact (Option.or_eq_none_iff.mp hk).1
    | some k =>
      have := h (k, .bin f a b) (by simp [issues, hk])
      exact issue_none_of_assumed hk this (f.issue_ne_sumWraps _ _) (f.issue_ne_infinite _ _)
  | .ifThen c t e, h => by
    have hc : ∀ p ∈ c.issues row, p.1.assumed = true := fun p hp => h p (by simp [issues, hp])
    simp only [eval, evalI_eq_assumed hI hc]
    split
    · rename_i hct
      exact evalI_eq_assumed hI fun p hp => h p (by simp [issues, hct, hp])
    · rename_i hct
      exact evalI_eq_assumed hI fun p hp => h p (by simp [issues, hct, hp])
  | .hof f l b, h => by
    have hl : ∀ p ∈ l.issues row, p.1.assumed = true := fun p hp => h p (by simp [issues, hp])
    simp only [eval, evalI_eq_assumed hI hl]
    exact HoFn.apply_congr f _ fun x hx => evalI_eq_assumed hI fun p hp =>
      h p (by simp only [issues, List.mem_append, List.mem_flatMap]; exact .inr ⟨x, hx, hp⟩)

theorem Expr.evalI_eq_of {I : Impl} (hI : I.Faithful) {row : Row} {e : Expr}
    (h : ∀ p ∈ e.issues row, p.1.assumed = true) : e.eval row I = e.eval row :=
  evalI_eq_assumed hI h

/-! ## Relations -/

/-! ## Congruence -/

theorem aggregateEvalI_eq {I : Impl} {gs : List Expr} {ms : List Measure} {rows : Relation}
    (h : ∀ row ∈ rows, ∀ e ∈ gs ++ ms.flatMap Measure.exprs, e.eval row I = e.eval row) :
    aggregateEval gs ms rows I = aggregateEval gs ms rows := by
  have hk : ∀ row ∈ rows, groupKey gs row I = groupKey gs row := fun row hr =>
    List.map_congr_left fun g hg => h row hr g (List.mem_append_left _ hg)
  -- A measure on rows of `rows`.
  have hin : ∀ m ∈ ms, ∀ sub : Relation, (∀ row ∈ sub, row ∈ rows) →
      m.inputs sub I = m.inputs sub := by
    intro m hm sub hsub
    have he : ∀ row ∈ sub, ∀ e ∈ m.exprs, e.eval row I = e.eval row := fun row hr e he =>
      h row (hsub row hr) e (List.mem_append_right _ (List.mem_flatMap.mpr ⟨m, hm, he⟩))
    have hkept : m.kept sub I = m.kept sub := by
      cases hc : m.filter with
      | none => simp only [Measure.kept, hc]
      | some c =>
        simp only [Measure.kept, hc]
        exact List.filter_congr fun row hr => by
          rw [he row hr c (by simp [Measure.exprs, hc])]
    have hsub' : ∀ row ∈ m.kept sub, row ∈ sub := fun row hr => by
      unfold Measure.kept at hr; split at hr
      · exact hr
      · exact (List.mem_filter.mp hr).1
    simp only [Measure.inputs, hkept]
    rw [List.map_congr_left fun row hr => he row (hsub' row hr) m.arg (by simp [Measure.exprs])]
  have hm : ∀ m ∈ ms, ∀ sub : Relation, (∀ row ∈ sub, row ∈ rows) → m.eval sub I = m.eval sub := by
    intro m hm sub hsub
    cases hf : m.fn
    all_goals simp only [Measure.eval, hf]
    case collect => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    case pick => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    case concat => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    case mode => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    all_goals rw [hin m hm sub hsub]
  unfold aggregateEval
  split
  · exact congrArg (fun x => [x]) (List.map_congr_left fun m hmm => hm m hmm rows fun _ h => h)
  · rw [List.map_congr_left hk]
    refine List.map_congr_left fun k _ => ?_
    have hf : groupRows gs rows k I = groupRows gs rows k :=
      List.filter_congr fun row hr => by rw [hk row hr]
    rw [hf]
    exact congrArg (k ++ ·) (List.map_congr_left fun m hmm =>
      hm m hmm _ fun _ hr => (List.mem_filter.mp hr).1)

theorem leftJoinRowI_eq {I : Impl} {on : Expr} {n : Nat} {ys : Relation} {x : Row}
    (h : ∀ y ∈ ys, on.eval (x ++ y) I = on.eval (x ++ y)) :
    leftJoinRow on n ys x I = leftJoinRow on n ys x := by
  have : ((ys.map (x ++ ·)).filter fun row => (on.eval row I).isTrue) =
      (ys.map (x ++ ·)).filter fun row => (on.eval row).isTrue :=
    List.filter_congr fun row hr => by
      obtain ⟨y, hy, rfl⟩ := List.mem_map.mp hr
      rw [h y hy]
  simp only [leftJoinRow, this]

theorem hasMatchI_eq {I : Impl} {on : Expr} {x : Row} :
    ∀ {ys : Relation}, (∀ y ∈ ys, on.eval (x ++ y) I = on.eval (x ++ y)) →
      hasMatch on ys x I = hasMatch on ys x
  | [], _ => rfl
  | y :: ys, h => by
    have ih := hasMatchI_eq (ys := ys) fun z hz => h z (by simp [hz])
    simp only [hasMatch, List.any_cons] at ih ⊢
    rw [h y (by simp), ih]

/-! ## The loose plan has all the rows -/

theorem mem_leftJoinRow {on : Expr} {n : Nat} {ys : Relation} {x row : Row} :
    row ∈ leftJoinRow on n ys x ↔
      (∃ y ∈ ys, (on.eval (x ++ y)).isTrue = true ∧ row = x ++ y) ∨
        ((∀ y ∈ ys, (on.eval (x ++ y)).isTrue = false) ∧ row = x ++ List.replicate n .null) := by
  unfold leftJoinRow
  simp only []
  split
  · rename_i he
    have hn : ∀ y ∈ ys, (on.eval (x ++ y)).isTrue = false := fun y hy => by
      cases hc : (on.eval (x ++ y)).isTrue
      · rfl
      · have : x ++ y ∈ (ys.map (x ++ ·)).filter fun row => (on.eval row).isTrue :=
          List.mem_filter.mpr ⟨List.mem_map.mpr ⟨y, hy, rfl⟩, hc⟩
        simp [List.isEmpty_iff.mp he] at this
    simp only [List.mem_singleton]
    constructor
    · exact fun h => .inr ⟨hn, h⟩
    · rintro (⟨y, hy, ht, _⟩ | ⟨_, h⟩)
      · simp [hn y hy] at ht
      · exact h
  · rename_i he
    simp only [List.mem_filter, List.mem_map]
    constructor
    · rintro ⟨⟨y, hy, rfl⟩, ht⟩; exact .inl ⟨y, hy, ht, rfl⟩
    · rintro (⟨y, hy, ht, rfl⟩ | ⟨hn, _⟩)
      · exact ⟨⟨y, hy, rfl⟩, ht⟩
      · refine absurd ?_ he
        rw [List.isEmpty_iff, List.filter_eq_nil_iff]
        intro a ha
        obtain ⟨y, hy, rfl⟩ := List.mem_map.mp ha
        simp [hn y hy]

/-- `loose` keeps all the rows. -/
def Rel.looseSub : Rel → Bool
  | .read _ | .values _ _ => true
  | .fetch r _ _ | .window r _ _ _ | .aggregate r _ _ | .filter r _ | .project r _ | .emit r _
  | .orderBy r _ | .distinct r => r.looseSub
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ => a.looseSub && b.looseSub
  -- Guards are not eliminated through an `UNNEST`.
  | .unnest _ _ => false

theorem Rel.mem_loose {cat : Catalog} :
    ∀ {r : Rel}, r.looseSub = true → ∀ row ∈ r.eval cat, row ∈ r.loose.eval cat
  | .read _, _, _, h | .values _ _, _, _, h | .fetch _ _ _, _, _, h | .window _ _ _ _, _, _, h
  | .aggregate _ _ _, _, _, h => h
  | .filter r _, hs, row, h => by
    simp only [eval, List.mem_filter] at h; exact mem_loose (r := r) hs row h.1
  | .semi r _ _ _, hs, row, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [eval, List.mem_filter] at h; exact mem_loose (r := r) hs.1 row h.1
  | .project r es, hs, row, h => by
    simp only [eval, List.mem_map] at h
    obtain ⟨x, hx, rfl⟩ := h
    simp only [loose, eval, List.mem_map]; exact ⟨x, mem_loose (r := r) hs x hx, rfl⟩
  | .emit r m, hs, row, h => by
    simp only [eval, List.mem_map] at h
    obtain ⟨x, hx, rfl⟩ := h
    simp only [loose, eval, List.mem_map]; exact ⟨x, mem_loose (r := r) hs x hx, rfl⟩
  | .orderBy r _, hs, row, h => by
    simp only [eval, List.mem_mergeSort] at h; exact mem_loose (r := r) hs row h
  | .distinct r, hs, row, h => by
    simp only [eval] at h; exact mem_loose (r := r) hs row (canonReps_sub h)
  | .cross a b, hs, row, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [eval, mem_crossRows] at h
    obtain ⟨x, hx, y, hy, rfl⟩ := h
    simp only [loose, eval, mem_crossRows]
    exact ⟨x, mem_loose hs.1 x hx, y, mem_loose hs.2 y hy, rfl⟩
  | .join a b .inner _, hs, row, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [eval, List.mem_filter, mem_crossRows] at h
    obtain ⟨⟨x, hx, y, hy, rfl⟩, _⟩ := h
    simp only [loose, eval, mem_crossRows]
    exact ⟨x, mem_loose hs.1 x hx, y, mem_loose hs.2 y hy, rfl⟩
  | .unionAll a b, hs, row, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [eval, List.mem_append] at h
    simp only [loose, eval, List.mem_append]
    rcases h with h | h
    · exact .inl (mem_loose hs.1 row h)
    · exact .inr (mem_loose hs.2 row h)
  | .join a b .left on, hs, row, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [eval, List.mem_flatMap] at h
    obtain ⟨x, hx, h⟩ := h
    simp only [loose, eval, List.mem_append, mem_crossRows, List.mem_flatMap, loose_arity]
    rcases mem_leftJoinRow.mp h with ⟨y, hy, -, rfl⟩ | ⟨-, rfl⟩
    · exact .inl ⟨x, mem_loose hs.1 x hx, y, mem_loose hs.2 y hy, rfl⟩
    · -- An unmatched row is the loose left row padded by the join on `FALSE`.
      refine .inr ⟨x, mem_loose hs.1 x hx, mem_leftJoinRow.mpr (.inr ⟨fun y _ => ?_, rfl⟩)⟩
      simp [Expr.eval, Value.isTrue]

theorem Rel.mem_loose_if {cat : Catalog} {r : Rel} (hs : r.looseSub = true) (u : Bool) {row : Row}
    (h : row ∈ r.eval cat) : row ∈ (if u then r.loose else r).eval cat := by
  cases u
  · exact h
  · exact mem_loose hs row h

/-! ## Plans -/

/-- **Guard elimination**: if the only issues a plan can run into are assumed
(`Issue.assumed`): an integer `SUM` that may wrap (which keeps its check) or
an overflow to `±∞` (whose check the written SQL keeps, #575), running it
with unchecked functions gives `Rel.eval`. -/
theorem Rel.evalI_eq {I : Impl} (hI : I.Faithful) {cat : Catalog} :
    ∀ {u : Bool} {r : Rel}, r.looseSub = true → (∀ p, r.HasIssue cat u p → p.1.assumed = true) →
      r.eval cat I = r.eval cat
  | _, .read _, _, _ | _, .values _ _, _, _ => rfl
  | _, .filter r c, hs, h => by
    have ih := evalI_eq hI (u := true) (r := r) hs fun p hp => h p (.inl hp)
    simp only [eval, ih]
    exact List.filter_congr fun row hr => by
      rw [Expr.evalI_eq_of hI fun p hp => h p (.inr ⟨row, mem_loose (r := r) hs row hr, hp⟩)]
  | u, .project r es, hs, h => by
    have ih := evalI_eq hI (u := u) (r := r) hs fun p hp => h p (.inl hp)
    simp only [eval, ih]
    exact List.map_congr_left fun row hr => congrArg (row ++ ·) (List.map_congr_left fun e he =>
      Expr.evalI_eq_of hI fun p hp => h p (.inr ⟨row, mem_loose_if (r := r) hs u hr, e, he, hp⟩))
  | u, .emit r _, hs, h => by
    simp only [eval, evalI_eq hI (u := u) (r := r) hs h]
  | u, .fetch r _ cnt, hs, h => by
    simp only [looseSub] at hs
    have ih := evalI_eq hI (u := u) (r := r) hs h
    cases cnt <;> simp only [eval, ih]
  | u, .window r _ _ _, hs, h => by
    simp only [looseSub] at hs
    simp only [eval, evalI_eq hI (u := u) (r := r) hs fun p hp => h p (.inl hp)]
  | u, .orderBy r _, hs, h => by
    simp only [eval, evalI_eq hI (u := u) (r := r) hs h]
  | u, .distinct r, hs, h => by
    simp only [eval, evalI_eq hI (u := u) (r := r) hs h]
  | u, .cross a b, hs, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [eval, evalI_eq hI (u := u) (r := a) hs.1 fun p hp => h p (.inl hp),
      evalI_eq hI (u := u) (r := b) hs.2 fun p hp => h p (.inr hp)]
  | u, .unionAll a b, hs, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [eval, evalI_eq hI (u := u) (r := a) hs.1 fun p hp => h p (.inl hp),
      evalI_eq hI (u := u) (r := b) hs.2 fun p hp => h p (.inr hp)]
  | _, .join a b .inner on, hs, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [eval, evalI_eq hI (u := true) (r := a) hs.1 fun p hp => h p (.inl hp),
      evalI_eq hI (u := true) (r := b) hs.2 fun p hp => h p (.inr (.inl hp))]
    exact List.filter_congr fun row hr => by
      obtain ⟨x, hx, y, hy, rfl⟩ := mem_crossRows.mp hr
      rw [Expr.evalI_eq_of hI fun p hp =>
        h p (.inr (.inr ⟨x, mem_loose hs.1 x hx, y, mem_loose hs.2 y hy, hp⟩))]
  | _, .join a b .left on, hs, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [eval, evalI_eq hI (u := true) (r := a) hs.1 fun p hp => h p (.inl hp)]
    have hbi : b.eval cat I = b.eval cat :=
      evalI_eq hI (u := true) (r := b) hs.2 fun p hp => h p (.inr (.inl hp))
    rw [hbi]
    exact flatMap_congr fun x hx => leftJoinRowI_eq fun y hy =>
      Expr.evalI_eq_of hI fun p hp => h p (.inr (.inr ⟨x, mem_loose hs.1 x hx, y,
        mem_loose hs.2 y hy, hp⟩))
  | _, .semi a b _ on, hs, h => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [eval, evalI_eq hI (u := true) (r := a) hs.1 fun p hp => h p (.inl hp),
      evalI_eq hI (u := true) (r := b) hs.2 fun p hp => h p (.inr (.inl hp))]
    exact List.filter_congr fun x hx => by
      rw [hasMatchI_eq fun y hy => Expr.evalI_eq_of hI fun p hp =>
        h p (.inr (.inr ⟨x, mem_loose hs.1 x hx, y, mem_loose hs.2 y hy, hp⟩))]
  | u, .aggregate r gs ms, hs, h => by
    simp only [looseSub] at hs
    have ih := evalI_eq hI (u := u) (r := r) hs fun p hp => h p (.inl hp)
    simp only [eval, ih]
    exact aggregateEvalI_eq fun row hr e he =>
      Expr.evalI_eq_of hI fun p hp => h p (.inr (.inl ⟨row, mem_loose_if (r := r) hs u hr, e, he, hp⟩))

/-- **Guard elimination from contracts**: when `Rel.mayIssues` reports
nothing but assumed issues (integer `SUM`s, overflows to `±∞`), on every catalog that satisfies the
preconditions and the size hypothesis (`Rel.Small`: windows read fewer than
`2⁶²` rows, aggregates fewer than `2⁶³`), the plan runs correctly with unchecked functions. -/
theorem Rel.guardFree_sound {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {r : Rel} (hwf : r.WF cat) (hsmall : r.Small cat) (hs : r.looseSub = true)
    (hm : (r.mayIssues cat A F T false).all (·.1.assumed) = true)
    {I : Impl} (hI : I.Faithful) : r.eval cat I = r.eval cat :=
  evalI_eq hI (u := false) hs fun p hp => by
    have := List.all_eq_true.mp hm p (mayIssues_sound hcat hA hF hT hwf hsmall p hp)
    simpa using this

/-! ## Per-expression guards

`Rel.guardFree_sound` drops every check of a plan or none. Here each
expression decides for itself: `Rel.marks` lists, per node, the expressions
whose abstract issues (`Expr.mayIssues`, on the same inputs `Rel.mayIssues`
analyses) are none, and `Rel.evalG` runs exactly those with the engine's
unchecked functions and the rest with Lean's. `Rel.evalG_marks`: the result is
`Rel.eval`. So the SQL keeps the checks of the other expressions only. -/

/-- Evaluate `e` unchecked (`u`) or with Lean's functions. -/
def Expr.evalIf (I : Impl) (u : Bool) (row : Row) (e : Expr) : Value :=
  if u then e.eval row I else e.eval row

/-- Which expressions of a plan run unchecked, as a tree parallel to the plan:
a node's slots, then the marks of its inputs, in order. The slots of a
filter, a join and a semi-join are `[0]` (the condition) or `[]`; of a
projection, the indices of its expressions; of an aggregate, `[0]` when all
its grouping expressions and measures' arguments, filters and sort keys
(`Measure.exprs`) run unchecked. -/
inductive Marks where
  | mk (slots : List Nat) (inputs : List Marks)

/-- Every check stays. -/
def Marks.checked : Marks := .mk [] []

def Marks.slots : Marks → List Nat
  | .mk s _ => s

def Marks.input (m : Marks) (i : Nat) : Marks :=
  match m with
  | .mk _ ks => ks.getD i .checked

/-- `Rel.eval` with each expression unchecked where `Marks` says so. -/
def Rel.evalG (I : Impl) (cat : Catalog) : Marks → Rel → Relation
  | _, .read t => (cat t).rows
  | _, .values _ rows => rows
  | m, .filter r c =>
      (r.evalG I cat (m.input 0)).filter fun row => (c.evalIf I (m.slots.contains 0) row).isTrue
  | m, .project r es =>
      (r.evalG I cat (m.input 0)).map fun row =>
        row ++ es.mapIdx fun i e => e.evalIf I (m.slots.contains i) row
  | m, .emit r mp => (r.evalG I cat (m.input 0)).map fun row => mp.map (row.getD · .null)
  | m, .cross a b => crossRows (a.evalG I cat (m.input 0)) (b.evalG I cat (m.input 1))
  | m, .join a b .inner on =>
      (crossRows (a.evalG I cat (m.input 0)) (b.evalG I cat (m.input 1))).filter fun row =>
        (on.evalIf I (m.slots.contains 0) row).isTrue
  | m, .join a b .left on =>
      (a.evalG I cat (m.input 0)).flatMap fun x =>
        if m.slots.contains 0 then leftJoinRow on (b.arity cat) (b.evalG I cat (m.input 1)) x I
        else leftJoinRow on (b.arity cat) (b.evalG I cat (m.input 1)) x
  | m, .fetch r off cnt =>
      let rest := (r.evalG I cat (m.input 0)).drop off
      match cnt with
      | none => rest
      | some n => rest.take n
  | m, .unionAll a b => a.evalG I cat (m.input 0) ++ b.evalG I cat (m.input 1)
  | m, .window r part sort fns => windowEval part sort fns (r.evalG I cat (m.input 0))
  | m, .semi a b anti on =>
      (a.evalG I cat (m.input 0)).filter fun x =>
        (if m.slots.contains 0 then hasMatch on (b.evalG I cat (m.input 1)) x I
         else hasMatch on (b.evalG I cat (m.input 1)) x) != anti
  | m, .orderBy r keys => (r.evalG I cat (m.input 0)).mergeSort (sortLe keys)
  | m, .distinct r => distinctRows (r.evalG I cat (m.input 0))
  | m, .unnest r c => (r.evalG I cat (m.input 0)).flatMap (unnestRow c)
  | m, .aggregate r gs ms =>
      if m.slots.contains 0 then aggregateEval gs ms (r.evalG I cat (m.input 0)) I
      else aggregateEval gs ms (r.evalG I cat (m.input 0))

/-- The indices of the expressions `ok` accepts. -/
def okSlots (es : List Expr) (ok : Expr → Bool) : List Nat :=
  (List.range es.length).filter fun i => match es[i]? with
    | some e => ok e
    | none => false

/-- The indices of the measures `ok` accepts. -/
def okMeasures (ms : List Measure) (ok : Measure → Bool) : List Nat :=
  (List.range ms.length).filter fun i => match ms[i]? with
    | some m => ok m
    | none => false

/-- The expressions without abstract issues, on the inputs `Rel.mayIssues`
analyses them on, by slot (`Marks.slots`): a filter's, join's or semi-join's
condition is slot 0, a projection's expressions are slots 0, 1, …, and an
aggregate's grouping expressions and measures' arguments and filters are slot
0 and its measure `i` slot `i + 1`. `ok` takes an expression out of the marks where it is false: the
run of an engine whose own values keep a check (`Epsilon.engineKept`, #5230). Fewer marks only add
checks, so `Rel.evalG_marks` holds for every `ok`. -/
def Rel.marks (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (caps : String → Option Nat) (u : Bool) (ok : Rel → Expr → Bool := fun _ _ => true) :
    Rel → Marks
  | .read _ | .values _ _ => .checked
  | .filter r c =>
    .mk (if (c.mayIssues (r.loose.aeval cat A F T true) (r.loose.facts cat F T)).isEmpty
        && ok r c then [0] else []) [r.marks cat A F T caps true ok]
  | .project r es =>
    let s := if u then r.loose else r
    let k := ok r
    .mk (okSlots es fun e =>
        (e.mayIssues (s.aeval cat A F T true) (s.facts cat F T)).isEmpty && k e)
      [r.marks cat A F T caps u ok]
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _
  | .window r _ _ _ => .mk [] [r.marks cat A F T caps u ok]
  | .cross a b | .unionAll a b =>
    .mk [] [a.marks cat A F T caps u ok, b.marks cat A F T caps u ok]
  | .join a b _ on | .semi a b _ on =>
    let ab := Rel.cross a.loose b.loose
    .mk (if (on.mayIssues (ab.aeval cat A F T true) (ab.facts cat F T)).isEmpty
        && ok (Rel.cross a b) on then [0] else [])
      [a.marks cat A F T caps true ok, b.marks cat A F T caps true ok]
  | .aggregate r gs ms =>
    let s := if u then r.loose else r
    let k := ok r
    -- Slot 0: the grouping expressions and the measures' arguments and
    -- filters. Slot `i + 1`: measure `i`'s own check against `±∞`, where no
    -- summation order overflows (`Measure.finiteAnyOrder`, ruling 238).
    .mk ((if (gs ++ ms.flatMap Measure.exprs).all
        (fun e => (e.mayIssues (s.aeval cat A F T true) (s.facts cat F T)).isEmpty && k e)
      then [0] else []) ++
      (okMeasures ms fun m => m.finiteAnyOrder
        (·.absD (s.aeval cat A F T true) (s.facts cat F T)) (r.capReads caps).maxRows).map (· + 1))
      [r.marks cat A F T caps u ok]

/-- `Rel.marks`, as compiled code runs it (`Rel.marks_csimp`): the input is described once, as in
`Rel.mayIssuesOnce` (#5421). -/
def Rel.marksOnce (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (caps : String → Option Nat) (u : Bool) (ok : Rel → Expr → Bool := fun _ _ => true) :
    Rel → Marks
  | .read _ | .values _ _ => .checked
  | .filter r c =>
    .mk (if (c.mayIssues (r.loose.aeval cat A F T true) (r.loose.facts cat F T)).isEmpty
        && ok r c then [0] else []) [r.marksOnce cat A F T caps true ok]
  | .project r es =>
    let s := if u then r.loose else r
    let env := s.aeval cat A F T true
    let fs := s.facts cat F T
    let k := ok r
    .mk (okSlots es fun e =>
        (e.mayIssues env fs).isEmpty && k e)
      [r.marksOnce cat A F T caps u ok]
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _
  | .window r _ _ _ => .mk [] [r.marksOnce cat A F T caps u ok]
  | .cross a b | .unionAll a b =>
    .mk [] [a.marksOnce cat A F T caps u ok, b.marksOnce cat A F T caps u ok]
  | .join a b _ on | .semi a b _ on =>
    let ab := Rel.cross a.loose b.loose
    .mk (if (on.mayIssues (ab.aeval cat A F T true) (ab.facts cat F T)).isEmpty
        && ok (Rel.cross a b) on then [0] else [])
      [a.marksOnce cat A F T caps true ok, b.marksOnce cat A F T caps true ok]
  | .aggregate r gs ms =>
    let s := if u then r.loose else r
    let env := s.aeval cat A F T true
    let fs := s.facts cat F T
    let k := ok r
    -- Slot 0: the grouping expressions and the measures' arguments and
    -- filters. Slot `i + 1`: measure `i`'s own check against `±∞`, where no
    -- summation order overflows (`Measure.finiteAnyOrder`, ruling 238).
    .mk ((if (gs ++ ms.flatMap Measure.exprs).all
        (fun e => (e.mayIssues env fs).isEmpty && k e)
      then [0] else []) ++
      (okMeasures ms fun m => m.finiteAnyOrder
        (·.absD env fs) (r.capReads caps).maxRows).map (· + 1))
      [r.marksOnce cat A F T caps u ok]

omit [Boxes.Ambient] in
@[csimp] theorem Rel.marks_csimp : @Rel.marks = @Rel.marksOnce := by
  funext _ cat A F T caps u ok r
  induction r generalizing u <;> simp_all only [Rel.marks, Rel.marksOnce]

omit [Boxes.Ambient] in
theorem contains_zero_ite {c : Bool} (h : (if c = true then [0] else ([] : List Nat)).contains 0 = true) :
    c = true := by
  cases c <;> simp_all

omit [Boxes.Ambient] in
theorem and_left_of {a b : Bool} (h : (a && b) = true) : a = true := by
  cases a <;> cases b <;> simp_all

omit [Boxes.Ambient] in
/-- An aggregate's slot 0 is marked only by its own test: the measure slots
are at least 1. -/
theorem contains_zero_ite_append {c : Bool} {xs : List Nat}
    (h : ((if c = true then [0] else ([] : List Nat)) ++ xs.map (· + 1)).contains 0 = true) :
    c = true := by
  cases c <;> simp_all

omit [Boxes.Ambient] in
theorem ite_eq_right_of {α : Type} {c : Prop} [Decidable c] {a b : α} (h : c → a = b) :
    (if c then a else b) = b := by
  split
  · exact h ‹_›
  · rfl

theorem Expr.evalIf_eq {I : Impl} {u : Bool} {row : Row} {e : Expr}
    (h : u = true → e.eval row I = e.eval row) : e.evalIf I u row = e.eval row := by
  cases u with
  | false => rfl
  | true => exact h rfl

omit [Boxes.Ambient] in
theorem mapIdx_eq_map {α β : Type} {l : List α} {f : Nat → α → β} {g : α → β}
    (h : ∀ i (hi : i < l.length), f i l[i] = g l[i]) : l.mapIdx f = l.map g := by
  apply List.ext_getElem (by simp)
  intro i h1 _
  simp only [List.getElem_mapIdx, List.getElem_map]
  exact h i (by simpa using h1)

omit [Boxes.Ambient] in
theorem okSlots_mem {es : List Expr} {ok : Expr → Bool} {i : Nat} (hi : i < es.length)
    (h : i ∈ okSlots es ok) : ok es[i] = true := by
  simp only [okSlots, List.mem_filter, List.getElem?_eq_getElem hi] at h
  exact h.2

section
variable {cat : Catalog} (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
  {caps : String → Option Nat}
  (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
  (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
  {I : Impl} (hI : I.Faithful)

include hcat hA hF hT hI in
/-- An expression without abstract issues on `s` runs unchecked on `s`'s rows. -/
theorem Expr.evalI_of_safe {s : Rel} (hwf : s.WF cat) (hsm : s.Small cat) {e : Expr}
    (he : (e.mayIssues (s.aeval cat A F T true) (s.facts cat F T)).isEmpty = true) {row : Row}
    (hrow : row ∈ s.eval cat) : e.eval row I = e.eval row :=
  Expr.evalI_eq hI (List.eq_nil_iff_forall_not_mem.mpr fun p hp => by
    have := Expr.mayIssues_sound (Rel.aeval_sound hcat hA hF hT (sz := true) hwf (fun _ => hsm) row hrow)
      (Rel.facts_sound hcat hF hT hwf row hrow) (KsHold.nil row) e p hp
    simp [List.isEmpty_iff.mp he] at this)

include hcat hA hF hT in
/-- **A marked expression meets no issue** (ruling 223, M3): an expression
without abstract issues on `s`, as `Rel.marks` marks it, raises nothing and
overflows to `±∞` nowhere on `s`'s rows. `Rel.evalG_marks` gives the value
without the checks; this gives that the checks, `Issue.infinite`'s among them,
never fire there, so the writer may leave them out. -/
theorem Expr.issues_nil_of_safe {s : Rel} (hwf : s.WF cat) (hsm : s.Small cat) {e : Expr}
    (he : (e.mayIssues (s.aeval cat A F T true) (s.facts cat F T)).isEmpty = true) {row : Row}
    (hrow : row ∈ s.eval cat) : e.issues row = [] :=
  List.eq_nil_iff_forall_not_mem.mpr fun p hp => by
    have := Expr.mayIssues_sound (Rel.aeval_sound hcat hA hF hT (sz := true) hwf (fun _ => hsm) row hrow)
      (Rel.facts_sound hcat hF hT hwf row hrow) (KsHold.nil row) e p hp
    simp [List.isEmpty_iff.mp he] at this

include hcat hA hF hT in
/-- The same for a marked join condition, on the pairs of loose rows. -/
theorem Expr.issues_nil_of_safe_cond {a b : Rel} (ha : a.WF cat) (hb : b.WF cat)
    (hsa : a.Small cat) (hsb : b.Small cat) {on : Expr}
    (he : (on.mayIssues ((Rel.cross a.loose b.loose).aeval cat A F T true)
      ((Rel.cross a.loose b.loose).facts cat F T)).isEmpty = true) {x y : Row}
    (hx : x ∈ a.loose.eval cat) (hy : y ∈ b.loose.eval cat) : on.issues (x ++ y) = [] :=
  List.eq_nil_iff_forall_not_mem.mpr fun _ hp => by
    have := condIssue_sound hcat hA hF hT ha hb hsa hsb hx hy hp
    simp [List.isEmpty_iff.mp he] at this

include hcat hA hF hT hI in
/-- A join condition without abstract issues runs unchecked on the pairs of
loose rows. -/
theorem Expr.evalI_of_safe_cond {a b : Rel} (ha : a.WF cat) (hb : b.WF cat) (hsa : a.Small cat)
    (hsb : b.Small cat) {on : Expr}
    (he : (on.mayIssues ((Rel.cross a.loose b.loose).aeval cat A F T true)
      ((Rel.cross a.loose b.loose).facts cat F T)).isEmpty = true) {x y : Row}
    (hx : x ∈ a.loose.eval cat) (hy : y ∈ b.loose.eval cat) :
    on.eval (x ++ y) I = on.eval (x ++ y) :=
  Expr.evalI_eq hI (List.eq_nil_iff_forall_not_mem.mpr fun _ hp => by
    have := condIssue_sound hcat hA hF hT ha hb hsa hsb hx hy hp
    simp [List.isEmpty_iff.mp he] at this)

omit [Boxes.Ambient] in
theorem Rel.loose_if_wf {u : Bool} {r : Rel} (h : r.WF cat) :
    (if u then r.loose else r).WF cat := by
  cases u
  · exact h
  · exact loose_wf h

theorem Rel.loose_if_small {u : Bool} {r : Rel} (h : r.Small cat) :
    (if u then r.loose else r).Small cat := by
  cases u
  · exact h
  · exact Rel.Small.loose (r := r) h

include hcat hA hF hT hI in
/-- **Per-expression guard elimination**: on every catalog that satisfies the
preconditions and the size hypothesis, the plan with the expressions
`Rel.marks` lists unchecked gives `Rel.eval`, and so does any `ok` that takes expressions out of them. -/
theorem Rel.evalG_marks {ok : Rel → Expr → Bool} :
    ∀ {u : Bool} {r : Rel}, r.WF cat → r.Small cat → r.looseSub = true →
      r.evalG I cat (r.marks cat A F T caps u ok) = r.eval cat
  | _, .read _, _, _, _ | _, .values _ _, _, _, _ => rfl
  | _, .filter r c, hwf, hsm, hs => by
    have ih := evalG_marks (ok := ok) (u := true) (r := r) hwf.1 hsm hs
    simp only [evalG, marks, Marks.input, Marks.slots, List.getD_cons_zero, eval, ih]
    refine List.filter_congr fun row hr => ?_
    rw [Expr.evalIf_eq fun hc => Expr.evalI_of_safe hcat hA hF hT hI (loose_wf hwf.1)
      (Rel.Small.loose (r := r) hsm) (and_left_of (contains_zero_ite hc))
      (mem_loose (r := r) hs row hr)]
  | u, .project r es, hwf, hsm, hs => by
    have ih := evalG_marks (ok := ok) (u := u) (r := r) hwf.1 hsm hs
    simp only [evalG, marks, Marks.input, Marks.slots, List.getD_cons_zero, eval, ih]
    refine List.map_congr_left fun row hr => congrArg (row ++ ·) (mapIdx_eq_map fun i hi => ?_)
    refine Expr.evalIf_eq fun hc => Expr.evalI_of_safe hcat hA hF hT hI (loose_if_wf hwf.1)
      (loose_if_small hsm) ?_ (mem_loose_if (r := r) hs u hr)
    exact and_left_of (okSlots_mem hi (by simpa using hc))
  | u, .emit r _, hwf, hsm, hs => by
    simp only [evalG, marks, Marks.input, List.getD_cons_zero, eval,
      evalG_marks (ok := ok) (u := u) (r := r) hwf.1 hsm hs]
  | u, .fetch r _ cnt, hwf, hsm, hs => by
    simp only [looseSub] at hs
    have ih := evalG_marks (ok := ok) (u := u) (r := r) hwf hsm hs
    cases cnt <;> simp only [evalG, marks, Marks.input, List.getD_cons_zero, eval, ih]
  | u, .window r _ _ _, hwf, hsm, hs => by
    simp only [looseSub] at hs
    simp only [evalG, marks, Marks.input, List.getD_cons_zero, eval,
      evalG_marks (ok := ok) (u := u) (r := r) hwf.1 hsm.2 hs]
  | u, .orderBy r _, hwf, hsm, hs => by
    simp only [evalG, marks, Marks.input, List.getD_cons_zero, eval,
      evalG_marks (ok := ok) (u := u) (r := r) hwf.1 hsm hs]
  | u, .distinct r, hwf, hsm, hs => by
    simp only [evalG, marks, Marks.input, List.getD_cons_zero, eval,
      evalG_marks (ok := ok) (u := u) (r := r) hwf hsm hs]
  | _, .unnest _ _, _, _, hs => by simp [looseSub] at hs
  | u, .cross a b, hwf, hsm, hs => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [evalG, marks, Marks.input, List.getD_cons_zero, List.getD_cons_succ, eval,
      evalG_marks (ok := ok) (u := u) (r := a) hwf.1 hsm.1 hs.1,
      evalG_marks (ok := ok) (u := u) (r := b) hwf.2 hsm.2 hs.2]
  | u, .unionAll a b, hwf, hsm, hs => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [evalG, marks, Marks.input, List.getD_cons_zero, List.getD_cons_succ, eval,
      evalG_marks (ok := ok) (u := u) (r := a) hwf.1 hsm.1 hs.1,
      evalG_marks (ok := ok) (u := u) (r := b) hwf.2.1 hsm.2 hs.2]
  | _, .join a b .inner on, hwf, hsm, hs => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [evalG, marks, Marks.input, Marks.slots, List.getD_cons_zero, List.getD_cons_succ,
      eval, evalG_marks (ok := ok) (u := true) (r := a) hwf.1 hsm.1 hs.1,
      evalG_marks (ok := ok) (u := true) (r := b) hwf.2.1 hsm.2 hs.2]
    refine List.filter_congr fun row hr => ?_
    obtain ⟨x, hx, y, hy, rfl⟩ := mem_crossRows.mp hr
    rw [Expr.evalIf_eq fun hc => Expr.evalI_of_safe_cond hcat hA hF hT hI hwf.1 hwf.2.1 hsm.1
      hsm.2 (and_left_of (contains_zero_ite hc)) (mem_loose hs.1 x hx) (mem_loose hs.2 y hy)]
  | _, .join a b .left on, hwf, hsm, hs => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [evalG, marks, Marks.input, Marks.slots, List.getD_cons_zero, List.getD_cons_succ,
      eval, evalG_marks (ok := ok) (u := true) (r := a) hwf.1 hsm.1 hs.1,
      evalG_marks (ok := ok) (u := true) (r := b) hwf.2.1 hsm.2 hs.2]
    refine flatMap_congr fun x hx => ?_
    split
    · rename_i hc
      exact leftJoinRowI_eq fun y hy => Expr.evalI_of_safe_cond hcat hA hF hT hI hwf.1 hwf.2.1
        hsm.1 hsm.2 (and_left_of hc) (mem_loose hs.1 x hx) (mem_loose hs.2 y hy)
    · rfl
  | _, .semi a b _ on, hwf, hsm, hs => by
    simp only [looseSub, Bool.and_eq_true] at hs
    simp only [evalG, marks, Marks.input, Marks.slots, List.getD_cons_zero, List.getD_cons_succ,
      eval, evalG_marks (ok := ok) (u := true) (r := a) hwf.1 hsm.1 hs.1,
      evalG_marks (ok := ok) (u := true) (r := b) hwf.2.1 hsm.2 hs.2]
    refine List.filter_congr fun x hx => ?_
    split
    · rename_i hc
      rw [hasMatchI_eq fun y hy => Expr.evalI_of_safe_cond hcat hA hF hT hI hwf.1 hwf.2.1
        hsm.1 hsm.2 (and_left_of hc) (mem_loose hs.1 x hx) (mem_loose hs.2 y hy)]
      simp
    · rfl
  | u, .aggregate r gs ms, hwf, hsm, hs => by
    simp only [looseSub] at hs
    have ih := evalG_marks (ok := ok) (u := u) (r := r) hwf.1 hsm.2 hs
    simp only [evalG, marks, Marks.input, Marks.slots, List.getD_cons_zero, eval, ih]
    refine ite_eq_right_of fun hc => ?_
    have hall := contains_zero_ite_append hc
    exact aggregateEvalI_eq fun row hr e he =>
      Expr.evalI_of_safe hcat hA hF hT hI (loose_if_wf hwf.1) (loose_if_small hsm.2)
        (and_left_of (List.all_eq_true.mp hall e he)) (mem_loose_if (r := r) hs u hr)

end


end Substrait
