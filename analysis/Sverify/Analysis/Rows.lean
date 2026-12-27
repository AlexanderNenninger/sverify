import Sverify.Analysis.Safety
import Sverify.Analysis.Guards
import Sverify.Analysis.Keys

/-!
# Row caps that rule out `SUM` overflow (#219)

`Rel.maxRows` (`analysis/Sverify/Analysis/Contracts.lean`) bounds the rows of a plan from
its shape: a `VALUES` list, a `FETCH` count, a product of joins. `sverify`
caps each read of a table with a `max_rows` precondition with a `FETCH`
(`Rel.capReads`). This file adds the other cap and puts both to use:

* A join whose condition determines a key of its right side gives each left
  row at most one partner (`Rel.join_length_le_of_keyed`), so it has at most
  the left side's rows. `Rel.capJoins` wraps such a join in a `FETCH` of
  that many, which changes no rows (`Rel.capJoins_eval`): `Rel.maxRows` then
  bounds it by the left side alone, where the product would be far too large.
* Capped reads change neither the rows nor the loose rows of a plan, so
  every issue of the plan is one of the plan with capped reads
  (`Rel.hasIssue_capReads`). There a double `SUM` or `AVG` has its error
  bound (#85), and a cast of it to an integer or a decimal can be proved to
  fit.
* An integer `SUM` overflows only on a group or window frame of the plan's
  rows, which the plan with capped joins has too (`Rel.sumWraps_capJoins`).
  So its `SUM`s are decided on the plan with capped reads and joins, where
  `Rel.mayIssues` drops a `SUM` whose rows and values keep it within 64 bits
  (`Measure.sumFits`). Every other issue is decided on the plan with capped
  reads only: capping a join changes the loose rows a filter condition is
  evaluated on. `Rel.issuesCapped_sound` puts the two together.
* `Rel.cutSums` keeps every `SUM` within its type, which changes no rows
  where every `SUM` fits (`Rel.cutSums_eval`), as the job checks on the data.
  So an issue the plan with cut `SUM`s does not list happens only where a
  `SUM` leaves its type (`Rel.mayIssuesFit_sound`, #5642).
-/

namespace Substrait

variable [Boxes.Ambient]
/-- Each join that determines a key of its right side, wrapped in a `FETCH`
of as many rows as `Rel.maxRows` bounds its left side by. -/
def Rel.capJoins (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) : Rel → Rel
  | .read t => .read t
  | .values n rows => .values n rows
  | .filter r c => .filter (r.capJoins cat A F K) c
  | .project r es => .project (r.capJoins cat A F K) es
  | .emit r m => .emit (r.capJoins cat A F K) m
  | .cross a b => .cross (a.capJoins cat A F K) (b.capJoins cat A F K)
  | .join a b ty on =>
    if Rel.keyedJoin cat A F K (a.capJoins cat A F K) (b.capJoins cat A F K) on then
      match (a.capJoins cat A F K).maxRows with
      | some n => .fetch (.join (a.capJoins cat A F K) (b.capJoins cat A F K) ty on) 0 (some n)
      | none => .join (a.capJoins cat A F K) (b.capJoins cat A F K) ty on
    else .join (a.capJoins cat A F K) (b.capJoins cat A F K) ty on
  | .fetch r o c => .fetch (r.capJoins cat A F K) o c
  | .unionAll a b => .unionAll (a.capJoins cat A F K) (b.capJoins cat A F K)
  | .window r p s fns => .window (r.capJoins cat A F K) p s fns
  | .semi a b anti on => .semi (a.capJoins cat A F K) (b.capJoins cat A F K) anti on
  | .orderBy r k => .orderBy (r.capJoins cat A F K) k
  | .distinct r => .distinct (r.capJoins cat A F K)
  | .aggregate r gs ms => .aggregate (r.capJoins cat A F K) gs ms
  | .unnest r c => .unnest (r.capJoins cat A F K) c

section
variable {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
  {K : TableCond}

theorem Rel.capJoins_arity : ∀ r : Rel, (r.capJoins cat A F K).arity cat = r.arity cat
  | .read _ | .values _ _ | .emit _ _ | .aggregate _ _ _ => rfl
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => by
    simp only [capJoins, arity]; exact capJoins_arity r
  | .project r _ | .window r _ _ _ => by simp only [capJoins, arity, capJoins_arity r]
  | .cross a b => by simp only [capJoins, arity, capJoins_arity a, capJoins_arity b]
  | .unionAll a _ | .semi a _ _ _ => by simp only [capJoins, arity, capJoins_arity a]
  | .join a b _ _ => by
    simp only [capJoins]
    split
    · split <;> simp only [arity, capJoins_arity a, capJoins_arity b]
    · simp only [arity, capJoins_arity a, capJoins_arity b]

theorem Rel.capJoins_wf : ∀ {r : Rel}, r.WF cat → (r.capJoins cat A F K).WF cat
  | .read _, h | .values _ _, h => h
  | .filter r _, h | .project r _, h | .emit r _, h | .window r _ _ _, h | .orderBy r _, h
  | .aggregate r _ _, h | .unnest r _, h => by
    simp only [capJoins, WF, capJoins_arity] at h ⊢
    exact ⟨capJoins_wf h.1, h.2⟩
  | .fetch r _ _, h | .distinct r, h => by
    simp only [capJoins, WF] at h ⊢
    exact capJoins_wf (r := r) h
  | .cross a b, h => ⟨capJoins_wf h.1, capJoins_wf h.2⟩
  | .unionAll a b, h => by
    simp only [capJoins, WF, capJoins_arity] at h ⊢
    exact ⟨capJoins_wf h.1, capJoins_wf h.2.1, h.2.2⟩
  | .semi a b _ _, h => by
    simp only [capJoins, WF, capJoins_arity] at h ⊢
    exact ⟨capJoins_wf h.1, capJoins_wf h.2.1, h.2.2⟩
  | .join a b ty on, h => by
    have hj : (Rel.join (a.capJoins cat A F K) (b.capJoins cat A F K) ty on).WF cat := by
      simp only [WF, capJoins_arity] at h ⊢
      exact ⟨capJoins_wf h.1, capJoins_wf h.2.1, h.2.2⟩
    simp only [capJoins]
    split
    · split
      · exact hj
      · exact hj
    · exact hj

/-- **Capping joins changes nothing.** -/
theorem Rel.capJoins_eval (hcat : cat.WF)
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row)
    (hK : K.Hold cat) :
    ∀ {r : Rel}, r.WF cat → (r.capJoins cat A F K).eval cat = r.eval cat
  | .read _, _ | .values _ _, _ => rfl
  | .filter r _, h | .project r _, h | .emit r _, h | .window r _ _ _, h | .orderBy r _, h
  | .aggregate r _ _, h | .unnest r _, h => by
    simp only [capJoins, eval, capJoins_eval hcat hA hF hK h.1]
  | .fetch r _ _, h | .distinct r, h => by
    simp only [capJoins, eval, capJoins_eval hcat hA hF hK (r := r) h]
  | .cross a b, h => by
    simp only [capJoins, eval, capJoins_eval hcat hA hF hK h.1, capJoins_eval hcat hA hF hK h.2]
  | .unionAll a b, h | .semi a b _ _, h => by
    simp only [capJoins, eval, capJoins_eval hcat hA hF hK h.1, capJoins_eval hcat hA hF hK h.2.1]
  | .join a b ty on, h => by
    have ea := capJoins_eval hcat hA hF hK h.1
    have eb := capJoins_eval hcat hA hF hK h.2.1
    have hj : (Rel.join (a.capJoins cat A F K) (b.capJoins cat A F K) ty on).eval cat =
        (Rel.join a b ty on).eval cat := by
      cases ty <;> simp only [eval, ea, eb, capJoins_arity]
    have hjwf : (Rel.join (a.capJoins cat A F K) (b.capJoins cat A F K) ty on).WF cat := by
      simp only [WF, capJoins_arity] at h ⊢
      exact ⟨capJoins_wf h.1, capJoins_wf h.2.1, h.2.2⟩
    simp only [capJoins]
    split
    · rename_i hkey
      split
      · rename_i n hn
        simp only [eval, List.drop_zero]
        rw [List.take_of_length_le, hj]
        exact Nat.le_trans (Rel.join_length_le_of_keyed hcat hA hF hK hjwf hkey)
          (Rel.maxRows_sound hn)
      · exact hj
    · exact hj

theorem Rel.capJoins_small (hcat : cat.WF)
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row)
    (hK : K.Hold cat) :
    ∀ {r : Rel}, r.WF cat → r.Small cat → (r.capJoins cat A F K).Small cat
  | .read _, _, h | .values _ _, _, h => h
  | .filter r _, hw, h | .project r _, hw, h | .emit r _, hw, h | .orderBy r _, hw, h
  | .unnest r _, hw, h => capJoins_small hcat hA hF hK (r := r) hw.1 h
  | .aggregate r _ _, hw, h => by
    simp only [capJoins, Small, capJoins_eval hcat hA hF hK hw.1] at h ⊢
    exact ⟨h.1, capJoins_small hcat hA hF hK hw.1 h.2⟩
  | .fetch r _ _, hw, h | .distinct r, hw, h => capJoins_small hcat hA hF hK (r := r) hw h
  | .window r _ _ _, hw, h => by
    simp only [capJoins, Small, capJoins_eval hcat hA hF hK hw.1] at h ⊢
    exact ⟨h.1, capJoins_small hcat hA hF hK hw.1 h.2⟩
  | .cross a b, hw, h => ⟨capJoins_small hcat hA hF hK hw.1 h.1, capJoins_small hcat hA hF hK hw.2 h.2⟩
  | .unionAll a b, hw, h | .semi a b _ _, hw, h =>
    ⟨capJoins_small hcat hA hF hK hw.1 h.1, capJoins_small hcat hA hF hK hw.2.1 h.2⟩
  | .join a b ty on, hw, h => by
    have hj : (Rel.join (a.capJoins cat A F K) (b.capJoins cat A F K) ty on).Small cat :=
      ⟨capJoins_small hcat hA hF hK hw.1 h.1, capJoins_small hcat hA hF hK hw.2.1 h.2⟩
    simp only [capJoins]
    split
    · split
      · exact hj
      · exact hj
    · exact hj

end

section
variable {cat : Catalog} {caps : String → Option Nat}

omit [Boxes.Ambient] in
theorem Rel.capReads_wf : ∀ {r : Rel}, r.WF cat → (r.capReads caps).WF cat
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

theorem Rel.capReads_small (hcap : ∀ t n, caps t = some n → (cat t).rows.length ≤ n) :
    ∀ {r : Rel}, r.Small cat → (r.capReads caps).Small cat
  | .read t, h => by unfold capReads; split <;> trivial
  | .values _ _, h => h
  | .filter r _, h | .project r _, h | .emit r _, h | .orderBy r _, h
  | .unnest r _, h | .fetch r _ _, h | .distinct r, h => capReads_small hcap (r := r) h
  | .aggregate r _ _, h => by
    simp only [capReads, Small, capReads_eval hcap] at h ⊢
    exact ⟨h.1, capReads_small hcap h.2⟩
  | .window r _ _ _, h => by
    simp only [capReads, Small, capReads_eval hcap] at h ⊢
    exact ⟨h.1, capReads_small hcap h.2⟩
  | .cross a b, h | .unionAll a b, h | .semi a b _ _, h | .join a b _ _, h =>
    ⟨capReads_small hcap h.1, capReads_small hcap h.2⟩

end

/-! ## `SUM`s of the plan are `SUM`s of the capped plan -/

omit [Boxes.Ambient] in
theorem sumWraps_ne_domain {e e' : Expr} (h : ((Issue.sumWraps, e) : Issue × Expr) = (.domain, e')) :
    False := by simp only [Prod.mk.injEq, reduceCtorEq, false_and] at h

omit [Boxes.Ambient] in
theorem sumWraps_ne_infinite {e e' : Expr}
    (h : ((Issue.sumWraps, e) : Issue × Expr) = (.infinite, e')) :
    False := by simp only [Prod.mk.injEq, reduceCtorEq, false_and] at h

omit [Boxes.Ambient] in
/-- Capping reads commutes with loosening: `FETCH` stops `Rel.loose`. -/
theorem Rel.capReads_loose (caps : String → Option Nat) :
    ∀ r : Rel, (r.capReads caps).loose cat = (r.loose cat).capReads caps
  | .read t => by simp only [capReads, loose]; split <;> rfl
  | .values _ _ | .fetch _ _ _ | .window _ _ _ _ | .aggregate _ _ _ => rfl
  | .filter r _ | .semi r _ _ _ | .orderBy r _ | .distinct r => by
    simp only [capReads, loose]; exact capReads_loose caps r
  | .project r _ | .emit r _ => by simp only [capReads, loose, capReads_loose caps r]
  | .cross a b | .unionAll a b | .join a b .inner _ => by
    simp only [capReads, loose, capReads_loose caps a, capReads_loose caps b]
  | .join a b .left _ => by
    simp only [capReads, loose, nullRow, capReads_arity, capReads_loose caps a, capReads_loose caps b]
  | .unnest r _ => by simp only [capReads, loose, capReads_loose caps r]

theorem Rel.capReads_eval_ite (hcap : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (u : Bool) (r : Rel) :
    (if u then (r.capReads caps).loose cat else r.capReads caps).eval cat =
      (if u then r.loose cat else r).eval cat := by
  cases u <;> simp only [Bool.false_eq_true, ↓reduceIte, capReads_loose, capReads_eval hcap]

/-- An issue of the plan is an issue of the plan with capped reads, on tables
within their caps: both have the same rows and the same loose rows. -/
theorem Rel.hasIssue_capReads {cat : Catalog} {caps : String → Option Nat}
    (hcap : ∀ t n, caps t = some n → (cat t).rows.length ≤ n) :
    ∀ {u : Bool} {r : Rel} {p : Issue × Expr}, r.HasIssue cat u p →
      (r.capReads caps).HasIssue cat u p
  | _, .read _, _, h | _, .values _ _, _, h => h.elim
  | _, .filter r _, _, h => by
    simp only [HasIssue, capReads, capReads_loose, capReads_eval hcap] at h ⊢
    exact h.imp (hasIssue_capReads hcap) id
  | _, .project r _, _, h => by
    simp only [HasIssue, capReads, capReads_eval_ite hcap] at h ⊢
    exact h.imp (hasIssue_capReads hcap) id
  | _, .emit r _, _, h | _, .fetch r _ _, _, h | _, .orderBy r _, _, h | _, .distinct r, _, h
  | _, .unnest r _, _, h => by
    simp only [HasIssue, capReads] at h ⊢
    exact hasIssue_capReads hcap (r := r) h
  | _, .window r _ _ _, _, h => by
    simp only [HasIssue, capReads, capReads_eval hcap] at h ⊢
    exact h.imp (hasIssue_capReads hcap) id
  | _, .cross a b, _, h | _, .unionAll a b, _, h => by
    simp only [HasIssue, capReads] at h ⊢
    exact h.imp (hasIssue_capReads hcap) (hasIssue_capReads hcap)
  | _, .join a b _ _, _, h | _, .semi a b _ _, _, h => by
    simp only [HasIssue, capReads, capReads_loose, capReads_eval hcap] at h ⊢
    exact h.imp (hasIssue_capReads hcap) (Or.imp (hasIssue_capReads hcap) id)
  | _, .aggregate r _ _, _, h => by
    simp only [HasIssue, capReads, capReads_eval hcap, capReads_eval_ite hcap] at h ⊢
    exact h.imp (hasIssue_capReads hcap) id

/-- A `SUM` that overflows on the plan overflows on the plan with capped
joins. -/
theorem Rel.sumWraps_capJoins {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) :
    ∀ {u : Bool} {r : Rel} {e : Expr}, r.WF cat → r.HasIssue cat u (.sumWraps, e) →
      (r.capJoins cat A F K).HasIssue cat u (.sumWraps, e)
  | _, .read _, _, _, h | _, .values _ _, _, _, h => h.elim
  | _, .filter r _, _, hw, h => by
    simp only [HasIssue, capJoins] at h ⊢
    rcases h with h | ⟨_, _, hp⟩
    · exact .inl (sumWraps_capJoins hcat hA hF hK hw.1 h)
    · exact absurd rfl (Expr.issues_ne_sumWraps hp)
  | _, .project r _, _, hw, h => by
    simp only [HasIssue, capJoins] at h ⊢
    rcases h with h | ⟨_, _, _, _, hp⟩
    · exact .inl (sumWraps_capJoins hcat hA hF hK hw.1 h)
    · exact absurd rfl (Expr.issues_ne_sumWraps hp)
  | _, .emit r _, _, hw, h | _, .orderBy r _, _, hw, h | _, .unnest r _, _, hw, h => by
    simp only [HasIssue, capJoins] at h ⊢
    exact sumWraps_capJoins hcat hA hF hK hw.1 h
  | _, .fetch r _ _, _, hw, h | _, .distinct r, _, hw, h => by
    simp only [HasIssue, capJoins] at h ⊢
    exact sumWraps_capJoins hcat hA hF hK (r := r) hw h
  | _, .window r _ _ _, _, hw, h => by
    simp only [HasIssue, capJoins, capJoins_eval hcat hA hF hK hw.1] at h ⊢
    rcases h with h | h | ⟨_, _, heq, _⟩ | ⟨_, _, heq, _⟩
    · exact .inl (sumWraps_capJoins hcat hA hF hK hw.1 h)
    · exact .inr (.inl h)
    · exact (sumWraps_ne_domain heq).elim
    · exact (sumWraps_ne_infinite heq).elim
  | _, .cross a b, _, hw, h => by
    simp only [HasIssue, capJoins] at h ⊢
    exact h.imp (sumWraps_capJoins hcat hA hF hK hw.1) (sumWraps_capJoins hcat hA hF hK hw.2)
  | _, .unionAll a b, _, hw, h => by
    simp only [HasIssue, capJoins] at h ⊢
    exact h.imp (sumWraps_capJoins hcat hA hF hK hw.1) (sumWraps_capJoins hcat hA hF hK hw.2.1)
  | _, .semi a b _ _, _, hw, h => by
    simp only [HasIssue, capJoins] at h ⊢
    rcases h with h | h | ⟨_, _, _, _, hp⟩
    · exact .inl (sumWraps_capJoins hcat hA hF hK hw.1 h)
    · exact .inr (.inl (sumWraps_capJoins hcat hA hF hK hw.2.1 h))
    · exact absurd rfl (Expr.issues_ne_sumWraps hp)
  | u, .join a b ty on, e, hw, h => by
    have hj : (Rel.join (a.capJoins cat A F K) (b.capJoins cat A F K) ty on).HasIssue cat u
        (.sumWraps, e) := by
      simp only [HasIssue] at h ⊢
      rcases h with h | h | ⟨_, _, _, _, hp⟩
      · exact .inl (sumWraps_capJoins hcat hA hF hK hw.1 h)
      · exact .inr (.inl (sumWraps_capJoins hcat hA hF hK hw.2.1 h))
      · exact absurd rfl (Expr.issues_ne_sumWraps hp)
    simp only [capJoins]
    split
    · split
      · simp only [HasIssue]; exact hj
      · exact hj
    · exact hj
  | _, .aggregate r _ _, _, hw, h => by
    simp only [HasIssue, capJoins, capJoins_eval hcat hA hF hK hw.1] at h ⊢
    rcases h with h | ⟨_, _, _, _, hp⟩ | h | ⟨_, _, heq, _⟩ | ⟨_, _, heq, _⟩
    · exact .inl (sumWraps_capJoins hcat hA hF hK hw.1 h)
    · exact absurd rfl (Expr.issues_ne_sumWraps hp)
    · exact .inr (.inr (.inl h))
    · exact (sumWraps_ne_domain heq).elim
    · exact (sumWraps_ne_infinite heq).elim

/-! ## Rows per key (`sv.rows_per`)

`sv.rows_per(k, at_most=n)` bounds the rows of a table that agree on the
columns `k` (`RowsPer`); a key is the bound 1 (`RowsPer.of_keyOn`). The bounds
carry through the operators that keep a subset of their input's rows
(`Rel.perKey`): filters, `FETCH`, sorts, `DISTINCT`, semi-joins, projections
and emits that keep the columns, unions, and joins on a key of their right
side, which give each left row at most one partner. An aggregate grouping by
all of a bound's columns has groups of at most that many rows
(`Rel.groupRows`), so a `SUM` of values in `[-m, m]` over at most `n` rows
fits when `n · m` does (`Rel.sumsPer`). -/

/-- At most `n` of `rows` agree on the columns `k`. -/
def RowsPer (k : List Nat) (n : Nat) (rows : Relation) : Prop :=
  ∀ v : List Value, (rows.filter fun row => decide (keyOf k row = v)).length ≤ n

omit [Boxes.Ambient] in
theorem RowsPer.sublist {k : List Nat} {n : Nat} {rows rows' : Relation} (h : RowsPer k n rows)
    (hs : rows'.Sublist rows) : RowsPer k n rows' := fun v =>
  Nat.le_trans (hs.filter _).length_le (h v)

omit [Boxes.Ambient] in
/-- Distinct rows drawn from `rows` have no more rows per key. -/
theorem RowsPer.of_nodup_subset {k : List Nat} {n : Nat} {rows rows' : Relation} (h : RowsPer k n rows)
    (hn : rows'.Nodup) (hs : ∀ x ∈ rows', x ∈ rows) : RowsPer k n rows' := fun v =>
  Nat.le_trans (List.Nodup.length_le_of_subset (hn.filter _) fun x hx =>
    List.mem_filter.mpr ⟨hs x (List.mem_filter.mp hx).1, (List.mem_filter.mp hx).2⟩) (h v)

omit [Boxes.Ambient] in
theorem RowsPer.perm {k : List Nat} {n : Nat} {rows rows' : Relation} (h : RowsPer k n rows)
    (hp : rows'.Perm rows) : RowsPer k n rows' := fun v => by
  rw [(hp.filter _).length_eq]; exact h v

omit [Boxes.Ambient] in
/-- A key bounds the rows per key by 1. -/
theorem RowsPer.of_keyOn {k : List Nat} : ∀ {rows : Relation}, KeyOn k rows → RowsPer k 1 rows
  | [], _, v => by simp
  | x :: rows, h, v => by
    have hp := List.pairwise_cons.1 h
    have ih := RowsPer.of_keyOn (k := k) hp.2 v
    simp only [List.filter_cons]
    split
    · rename_i hx
      have hz : (rows.filter fun row => decide (keyOf k row = v)) = [] := by
        rw [List.filter_eq_nil_iff]
        intro y hy hv
        simp only [decide_eq_true_eq] at hx hv
        exact hp.1 y hy (hx.trans hv.symm)
      simp [hz]
    · exact ih

omit [Boxes.Ambient] in
/-- Rows that map to rows with the same key: as many per key. -/
theorem RowsPer.map {k k' : List Nat} {n : Nat} {rows : Relation} {f : Row → Row}
    (h : RowsPer k n rows) (hf : ∀ x ∈ rows, keyOf k' (f x) = keyOf k x) :
    RowsPer k' n (rows.map f) := fun v => by
  rw [List.filter_map, List.length_map]
  have : (rows.filter ((fun row => decide (keyOf k' row = v)) ∘ f)) =
      rows.filter fun row => decide (keyOf k row = v) :=
    List.filter_congr fun x hx => by simp only [Function.comp, hf x hx]
  rw [this]; exact h v

omit [Boxes.Ambient] in
theorem RowsPer.append {k : List Nat} {m n : Nat} {xs ys : Relation} (hx : RowsPer k m xs)
    (hy : RowsPer k n ys) : RowsPer k (m + n) (xs ++ ys) := fun v => by
  rw [List.filter_append, List.length_append]; exact Nat.add_le_add (hx v) (hy v)

omit [Boxes.Ambient] in
/-- A `flatMap` that gives each row at most one row, and none to the rows
`q` rejects, has at most as many rows as `q` accepts. -/
theorem length_flatMap_le_filter {g : Row → Relation} {q : Row → Bool} :
    ∀ {xs : Relation}, (∀ x ∈ xs, (g x).length ≤ 1 ∧ (q x = false → g x = [])) →
      (xs.flatMap g).length ≤ (xs.filter q).length
  | [], _ => by simp
  | x :: xs, h => by
    have ih := length_flatMap_le_filter (g := g) (q := q) (xs := xs)
      fun y hy => h y (List.mem_cons_of_mem _ hy)
    have hx := h x (List.mem_cons_self ..)
    simp only [List.flatMap_cons, List.length_append, List.filter_cons]
    cases hq : q x
    · simp only [hx.2 hq, List.length_nil, Nat.zero_add, Bool.false_eq_true, ↓reduceIte]; exact ih
    · simp only [↓reduceIte, List.length_cons]; omega

omit [Boxes.Ambient] in
/-- Rows each with at most one partner (a join on a key of its right side)
keep the left side's bounds on its columns. -/
theorem RowsPer.flatMap_prefix {k : List Nat} {n a : Nat} {xs : Relation} {g : Row → Relation}
    (h : RowsPer k n xs) (hk : ∀ c ∈ k, c < a) (hlen : ∀ x ∈ xs, x.length = a)
    (hg : ∀ x ∈ xs, (g x).length ≤ 1 ∧ ∀ row ∈ g x, ∃ y, row = x ++ y) :
    RowsPer k n (xs.flatMap g) := fun v => by
  rw [List.filter_flatMap]
  refine Nat.le_trans (length_flatMap_le_filter (q := fun row => decide (keyOf k row = v))
    fun x hx => ⟨Nat.le_trans (List.length_filter_le _ _) (hg x hx).1, fun hq => ?_⟩) (h v)
  rw [List.filter_eq_nil_iff]
  intro row hrow hv
  obtain ⟨y, rfl⟩ := (hg x hx).2 row hrow
  rw [keyOf_append_left fun c hc => (hlen x hx) ▸ hk c hc] at hv
  simp only [decide_eq_true_eq, decide_eq_false_iff_not] at hv hq
  exact hq hv

/-- Is every column of `k` a grouping expression? -/
def coveredBy (gs : List Expr) (k : List Nat) : Bool :=
  k.all fun i => gs.any fun e => match e with
    | .field j => j == i
    | _ => false

/-- The least of the bounds. -/
def leastOf : List Nat → Option Nat
  | [] => none
  | n :: ns => some (match leastOf ns with
    | some m => min n m
    | none => n)

omit [Boxes.Ambient] in
theorem le_leastOf {L : Nat} : ∀ {ns : List Nat} {n : Nat}, (∀ m ∈ ns, L ≤ m) →
    leastOf ns = some n → L ≤ n
  | [], _, _, h => by simp [leastOf] at h
  | m :: ns, n, hall, h => by
    simp only [leastOf, Option.some.injEq] at h
    have hm := hall m (List.mem_cons_self ..)
    cases hl : leastOf ns with
    | none => simp only [hl] at h; omega
    | some k =>
      have := le_leastOf (fun m' hm' => hall m' (List.mem_cons_of_mem _ hm')) hl
      simp only [hl] at h; omega

section
variable {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
  {K : TableCond} {P : String → List (List Nat × Nat)}

/-- Bounds on the rows per key of a plan's result, from the tables' bounds
`P` and keys `K`: `(k, n)` says at most `n` rows agree on the columns `k`. -/
def Rel.perKey (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (P : String → List (List Nat × Nat)) :
    Rel → List (List Nat × Nat)
  | .read t => P t
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .semi r _ _ _ =>
    r.perKey cat A F K P
  -- A projection keeps its input's columns in front.
  | .project r _ => (r.perKey cat A F K P).filter (·.1.all (· < r.arity cat))
  | .emit r m => (r.perKey cat A F K P).filterMap fun (k, n) => (emitKey m k).map (·, n)
  | .unionAll a b => (a.perKey cat A F K P).flatMap fun (k, m) =>
      (b.perKey cat A F K P).filterMap fun (k', n) => if k = k' then some (k, m + n) else none
  -- A join on a key of its right side gives each left row at most one partner.
  | .join a b _ on =>
    if Rel.keyedJoin cat A F K a b on then
      (a.perKey cat A F K P ++ (a.keys cat A F K).map (·, 1)).filter (·.1.all (· < a.arity cat))
    else []
  | _ => []

theorem Rel.perKey_sound (hcat : cat.WF)
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row)
    (hK : K.Hold cat)
    (hP : ∀ t, ∀ kn ∈ P t, RowsPer kn.1 kn.2 (cat t).rows) :
    ∀ {r : Rel}, r.WF cat → ∀ kn ∈ r.perKey cat A F K P, RowsPer kn.1 kn.2 (r.eval cat)
  | .read t, _, kn, h => hP t kn h
  | .values _ _, _, _, h | .cross _ _, _, _, h | .window _ _ _ _, _, _, h
  | .aggregate _ _ _, _, _, h | .unnest _ _, _, _, h => by simp [perKey] at h
  | .filter r _, hw, kn, h => by
    simp only [perKey] at h; simp only [eval]
    exact (perKey_sound hcat hA hF hK hP hw.1 kn h).sublist List.filter_sublist
  | .semi r _ _ _, hw, kn, h => by
    simp only [perKey] at h; simp only [eval]
    exact (perKey_sound hcat hA hF hK hP hw.1 kn h).sublist List.filter_sublist
  | .fetch r _ c, hw, kn, h => by
    simp only [perKey] at h; simp only [eval]
    have hr := perKey_sound hcat hA hF hK hP (r := r) hw kn h
    cases c with
    | none => exact hr.sublist (List.drop_sublist _ _)
    | some n => exact hr.sublist ((List.take_sublist _ _).trans (List.drop_sublist _ _))
  | .orderBy r _, hw, kn, h => by
    simp only [perKey] at h; simp only [eval]
    exact (perKey_sound hcat hA hF hK hP hw.1 kn h).perm (List.mergeSort_perm _ _)
  | .distinct r, hw, kn, h => by
    simp only [perKey] at h; simp only [eval]
    exact (perKey_sound hcat hA hF hK hP (r := r) hw kn h).of_nodup_subset (canonReps_nodup _)
      fun _ hx => canonReps_sub hx
  | .project r es, hw, kn, h => by
    simp only [perKey, List.mem_filter, List.all_eq_true, decide_eq_true_eq] at h
    simp only [eval]
    exact (perKey_sound hcat hA hF hK hP hw.1 kn h.1).map fun x hx =>
      keyOf_append_left fun c hc => (eval_arity hcat hw.1 x hx) ▸ h.2 c hc
  | .emit r m, hw, kn, h => by
    simp only [perKey, List.mem_filterMap, Option.map_eq_some_iff] at h
    obtain ⟨⟨k, n⟩, hkn, k', hk', rfl⟩ := h
    simp only [eval]
    exact (perKey_sound hcat hA hF hK hP hw.1 _ hkn).map fun x _ => emitKey_keyOf hk'
  | .unionAll a b, hw, kn, h => by
    simp only [perKey, List.mem_flatMap, List.mem_filterMap] at h
    obtain ⟨⟨k, m⟩, hk, ⟨k', n⟩, hk', hkn⟩ := h
    split at hkn
    · rename_i heq
      subst heq
      simp only [Option.some.injEq] at hkn; subst hkn
      simp only [eval]
      exact (perKey_sound hcat hA hF hK hP hw.1 _ hk).append (perKey_sound hcat hA hF hK hP hw.2.1 _ hk')
    · cases hkn
  | .join a b ty on, hw, kn, h => by
    simp only [perKey] at h
    split at h
    · rename_i hkey
      simp only [List.mem_filter, List.mem_append, List.mem_map, List.all_eq_true,
        decide_eq_true_eq] at h
      obtain ⟨hmem, hlt⟩ := h
      have ha : RowsPer kn.1 kn.2 (a.eval cat) := by
        rcases hmem with hm | ⟨k, hk, rfl⟩
        · exact perKey_sound hcat hA hF hK hP hw.1 kn hm
        · exact RowsPer.of_keyOn (Rel.keys_sound hcat hA hF hK hw.1 k hk)
      have hp := Rel.keyedJoin_partners hcat hA hF hK hw.1 hw.2.1 hkey
      have hpre : ∀ x, ∀ row ∈ ((b.eval cat).map (x ++ ·)).filter (fun row => (on.eval row).isTrue),
          ∃ y, row = x ++ y := fun x row hrow => by
        obtain ⟨y, _, rfl⟩ := List.mem_map.1 (List.mem_filter.1 hrow).1
        exact ⟨y, rfl⟩
      cases ty with
      | inner =>
        simp only [eval, crossRows, List.filter_flatMap]
        exact ha.flatMap_prefix hlt (fun x hx => Rel.eval_arity hcat hw.1 x hx)
          fun x hx => ⟨hp x hx, hpre x⟩
      | left =>
        simp only [eval]
        refine ha.flatMap_prefix hlt (fun x hx => Rel.eval_arity hcat hw.1 x hx) fun x hx => ?_
        unfold leftJoinRow
        simp only []
        split
        · exact ⟨by simp, fun row hrow => ⟨_, by simpa using hrow⟩⟩
        · exact ⟨hp x hx, hpre x⟩
    · simp at h

/-- The most rows a group of `aggregate r gs _` has, from the bounds on the
rows per key of `r` whose columns are all grouping expressions; none if
nothing bounds them. -/
def Rel.groupRows (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (P : String → List (List Nat × Nat)) (r : Rel)
    (gs : List Expr) : Option Nat :=
  leastOf (((r.perKey cat A F K P ++ (r.keys cat A F K).map (·, 1)).filter
    fun kn : List Nat × Nat => coveredBy gs kn.1).map fun kn : List Nat × Nat => kn.2)

theorem keyOf_eq_of_mem_aggGroups {gs : List Expr} {k : List Nat} {rows grp : Relation}
    (hc : coveredBy gs k = true) (hg : grp ∈ aggGroups gs rows) :
    ∀ y ∈ grp, ∀ z ∈ grp, keyOf k y = keyOf k z := by
  intro y hy z hz
  unfold aggGroups at hg
  split at hg
  · rename_i hemp
    have hk : k = [] := by
      cases k with
      | nil => rfl
      | cons i _ =>
        simp only [coveredBy, List.all_cons, Bool.and_eq_true, List.any_eq_true] at hc
        obtain ⟨⟨e, he, _⟩, _⟩ := hc
        simp only [List.isEmpty_iff] at hemp; subst hemp; simp at he
    subst hk; rfl
  · obtain ⟨kk, _, rfl⟩ := List.mem_map.1 hg
    simp only [groupRows, List.mem_filter, beq_iff_eq] at hy hz
    have hyz : (groupKey gs y).canon = (groupKey gs z).canon := hy.2.trans hz.2.symm
    simp only [Row.canon, groupKey, List.map_map, List.map_inj_left] at hyz
    simp only [keyOf, List.map_inj_left]
    intro i hi
    simp only [coveredBy, List.all_eq_true, List.any_eq_true] at hc
    obtain ⟨e, he, hfe⟩ := hc i hi
    cases e with
    | field j =>
      simp only [beq_iff_eq] at hfe; subst hfe
      simpa [Expr.eval] using hyz _ he
    | _ => simp at hfe

theorem sublist_of_mem_aggGroups {gs : List Expr} {rows grp : Relation}
    (hg : grp ∈ aggGroups gs rows) : grp.Sublist rows := by
  unfold aggGroups at hg
  split at hg
  · simp only [List.mem_singleton] at hg; exact hg ▸ List.Sublist.refl _
  · obtain ⟨k, _, rfl⟩ := List.mem_map.1 hg
    exact List.filter_sublist

omit [Boxes.Ambient] in
theorem length_le_of_rowsPer {k : List Nat} {n : Nat} {rows grp : Relation}
    (h : RowsPer k n rows) (hs : grp.Sublist rows) (heq : ∀ y ∈ grp, ∀ z ∈ grp, keyOf k y = keyOf k z) :
    grp.length ≤ n := by
  cases grp with
  | nil => simp
  | cons y0 rest =>
    have hf := (hs.filter fun row => decide (keyOf k row = keyOf k y0)).length_le
    rw [List.filter_eq_self.2 fun z hz => by
      simpa using heq z hz y0 (List.mem_cons_self ..)] at hf
    exact Nat.le_trans hf (h _)

theorem Rel.groupRows_sound (hcat : cat.WF)
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row)
    (hK : K.Hold cat)
    (hP : ∀ t, ∀ kn ∈ P t, RowsPer kn.1 kn.2 (cat t).rows) {r : Rel} (hw : r.WF cat)
    {gs : List Expr} {grp : Relation} (hg : grp ∈ aggGroups gs (r.eval cat)) :
    ∀ n, r.groupRows cat A F K P gs = some n → grp.length ≤ n := fun n hn => by
  refine le_leastOf (fun m hm => ?_) hn
  simp only [List.mem_map, List.mem_filter, List.mem_append] at hm
  obtain ⟨⟨k, m'⟩, ⟨hmem, hc⟩, rfl⟩ := hm
  have hrp : RowsPer k m' (r.eval cat) := by
    rcases hmem with h | h
    · exact perKey_sound hcat hA hF hK hP hw _ h
    · obtain ⟨k', hk', heq⟩ := h
      simp only [Prod.mk.injEq] at heq; obtain ⟨rfl, rfl⟩ := heq
      exact RowsPer.of_keyOn (Rel.keys_sound hcat hA hF hK hw k' hk')
  exact length_le_of_rowsPer hrp (sublist_of_mem_aggGroups hg) (keyOf_eq_of_mem_aggGroups hc hg)

/-- The `SUM`s that may leave their type with groups bounded by
`Rel.groupRows`: those of windows, and those of aggregates whose groups and
values do not keep them within it (`Measure.sumFits`). -/
def Rel.sumsPer (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (K : TableCond) (P : String → List (List Nat × Nat)) : Rel → List Expr
  | .read _ | .values _ _ => []
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ => r.sumsPer cat A F T K P
  | .window r _ _ fns => r.sumsPer cat A F T K P ++
      (WinFn.aggs fns).filterMap fun m => if m.fn = .sum then some m.arg else none
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ =>
    a.sumsPer cat A F T K P ++ b.sumsPer cat A F T K P
  | .aggregate r gs ms => r.sumsPer cat A F T K P ++ ms.filterMap fun m =>
      if m.fn = .sum ∧ m.sumFits (·.absD (r.aeval cat A F T true) (r.facts cat F T))
          (r.groupRows cat A F K P gs) = false
      then some m.arg else none

theorem Rel.sumsPer_sound (hcat : cat.WF)
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    (hK : K.Hold cat)
    (hP : ∀ t, ∀ kn ∈ P t, RowsPer kn.1 kn.2 (cat t).rows) :
    ∀ {u : Bool} {r : Rel} {e : Expr}, r.WF cat → r.Small cat → r.HasIssue cat u (.sumWraps, e) →
      e ∈ r.sumsPer cat A F T K P
  | _, .read _, _, _, _, h | _, .values _ _, _, _, _, h => h.elim
  | _, .filter r _, _, hw, hs, h => by
    simp only [HasIssue] at h; simp only [sumsPer]
    rcases h with h | ⟨_, _, hp⟩
    · exact sumsPer_sound hcat hA hF hT hK hP hw.1 hs h
    · exact absurd rfl (Expr.issues_ne_sumWraps hp)
  | _, .project r _, _, hw, hs, h => by
    simp only [HasIssue] at h; simp only [sumsPer]
    rcases h with h | ⟨_, _, _, _, hp⟩
    · exact sumsPer_sound hcat hA hF hT hK hP hw.1 hs h
    · exact absurd rfl (Expr.issues_ne_sumWraps hp)
  | _, .emit r _, _, hw, hs, h | _, .orderBy r _, _, hw, hs, h | _, .unnest r _, _, hw, hs, h => by
    simp only [HasIssue] at h; simp only [sumsPer]
    exact sumsPer_sound hcat hA hF hT hK hP hw.1 hs h
  | _, .fetch r _ _, _, hw, hs, h | _, .distinct r, _, hw, hs, h => by
    simp only [HasIssue] at h; simp only [sumsPer]
    exact sumsPer_sound hcat hA hF hT hK hP (r := r) hw hs h
  | _, .window r _ _ _, _, hw, hs, h => by
    simp only [HasIssue] at h; simp only [sumsPer, List.mem_append, List.mem_filterMap]
    rcases h with h | ⟨m, hm, hf, heq, _⟩ | ⟨_, _, heq, _⟩ | ⟨_, _, heq, _⟩
    · exact .inl (sumsPer_sound hcat hA hF hT hK hP hw.1 hs.2 h)
    · simp only [Prod.mk.injEq] at heq
      exact .inr ⟨m, hm, by simp [hf, heq.2]⟩
    · exact (sumWraps_ne_domain heq).elim
    · exact (sumWraps_ne_infinite heq).elim
  | _, .cross a b, _, hw, hs, h => by
    simp only [HasIssue] at h; simp only [sumsPer, List.mem_append]
    exact h.imp (sumsPer_sound hcat hA hF hT hK hP hw.1 hs.1)
      (sumsPer_sound hcat hA hF hT hK hP hw.2 hs.2)
  | _, .unionAll a b, _, hw, hs, h => by
    simp only [HasIssue] at h; simp only [sumsPer, List.mem_append]
    exact h.imp (sumsPer_sound hcat hA hF hT hK hP hw.1 hs.1)
      (sumsPer_sound hcat hA hF hT hK hP hw.2.1 hs.2)
  | _, .semi a b _ _, _, hw, hs, h => by
    simp only [HasIssue] at h; simp only [sumsPer, List.mem_append]
    rcases h with h | h | ⟨_, _, _, _, hp⟩
    · exact .inl (sumsPer_sound hcat hA hF hT hK hP hw.1 hs.1 h)
    · exact .inr (sumsPer_sound hcat hA hF hT hK hP hw.2.1 hs.2 h)
    · exact absurd rfl (Expr.issues_ne_sumWraps hp)
  | _, .join a b ty _, _, hw, hs, h => by
    have ha : a.WF cat := by cases ty <;> exact hw.1
    have hb : b.WF cat := by cases ty <;> exact hw.2.1
    simp only [HasIssue] at h; simp only [sumsPer, List.mem_append]
    rcases h with h | h | ⟨_, _, _, _, hp⟩
    · exact .inl (sumsPer_sound hcat hA hF hT hK hP ha hs.1 h)
    · exact .inr (sumsPer_sound hcat hA hF hT hK hP hb hs.2 h)
    · exact absurd rfl (Expr.issues_ne_sumWraps hp)
  | _, .aggregate r gs ms, _, hw, ⟨_, hsm⟩, h => by
    simp only [HasIssue] at h; simp only [sumsPer, List.mem_append, List.mem_filterMap]
    rcases h with h | ⟨_, _, _, _, hp⟩ | ⟨m, hm, hf, heq, grp, hgrp, hov⟩ | ⟨_, _, heq, _⟩ |
      ⟨_, _, heq, _⟩
    · exact .inl (sumsPer_sound hcat hA hF hT hK hP hw.1 hsm h)
    · exact absurd rfl (Expr.issues_ne_sumWraps hp)
    · simp only [Prod.mk.injEq] at heq
      have hfits : m.sumFits (·.absD (r.aeval cat A F T true) (r.facts cat F T))
          (r.groupRows cat A F K P gs) = false := by
        cases hfit : m.sumFits (·.absD (r.aeval cat A F T true) (r.facts cat F T))
            (r.groupRows cat A F K P gs)
        · rfl
        · have := Measure.sumFits_sound (grp := grp) (fun y hy => by
              have hyr := mem_of_mem_aggGroups hgrp hy
              exact Expr.absD_sound (aeval_sound hcat hA hF hT (sz := true) hw.1 (fun _ => hsm) y hyr)
                (facts_sound hcat hF hT hw.1 y hyr) (KsHold.nil y) m.arg)
            (Rel.groupRows_sound hcat hA hF hK hP hw.1 hgrp) hfit
          rw [hov] at this; cases this
      exact .inr ⟨m, hm, by simp [hf, hfits, heq.2]⟩
    · exact (sumWraps_ne_domain heq).elim
    · exact (sumWraps_ne_infinite heq).elim

end

/-! ## Issues with row caps -/

/-- The plan with capped reads and joins. -/
def Rel.capped (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (caps : String → Option Nat) (r : Rel) : Rel :=
  (r.capReads caps).capJoins cat A F K

/-- `Rel.mayIssues`, decided on the plan with capped reads, and its integer
`SUM`s on the plan with capped reads and joins, where both the plan's row
counts and the bounds on its rows per key (`Rel.sumsPer`) leave them
possible. -/
def Rel.issuesCapped (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (K : TableCond) (caps : String → Option Nat)
    (P : String → List (List Nat × Nat)) (r : Rel) : List (Issue × Expr) :=
  ((r.capReads caps).mayIssues cat A F T false).filter (·.1 != .sumWraps) ++
    ((r.capped cat A F K caps).mayIssues cat A F T false).filter fun p =>
      p.1 == .sumWraps && decide (p.2 ∈ (r.capped cat A F K caps).sumsPer cat A F T K P)

/-- **Soundness with row caps**: every issue that can happen when running a
well-formed plan on tables within their caps and bounds per key is among
`Rel.issuesCapped`.
An integer `SUM` it leaves out cannot overflow. -/
theorem Rel.issuesCapped_sound {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {K : TableCond} (hK : K.Hold cat)
    {caps : String → Option Nat} (hcap : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    {P : String → List (List Nat × Nat)} (hP : ∀ t, ∀ kn ∈ P t, RowsPer kn.1 kn.2 (cat t).rows)
    {r : Rel} (hwf : r.WF cat) (hsm : r.Small cat) (p : Issue × Expr)
    (h : r.HasIssue cat false p) : p ∈ r.issuesCapped cat A F T K caps P := by
  simp only [issuesCapped, List.mem_append, List.mem_filter]
  obtain ⟨i, e⟩ := p
  by_cases hi : i = .sumWraps
  · subst hi
    have hrw : (r.capReads caps).WF cat := Rel.capReads_wf hwf
    have h' := Rel.sumWraps_capJoins hcat hA hF hK (K := K) hrw (Rel.hasIssue_capReads hcap h)
    have hwf' := Rel.capJoins_wf (A := A) (F := F) (K := K) hrw
    have hsm' := Rel.capJoins_small (A := A) (F := F) (K := K) hcat hA hF hK hrw
      (Rel.capReads_small hcap hsm)
    exact .inr ⟨mayIssues_sound hcat hA hF hT hwf' hsm' _ h',
      by
        have := Rel.sumsPer_sound hcat hA hF hT hK hP hwf' hsm' h'
        simp only [capped] at this ⊢
        simp [this]⟩
  · exact .inl ⟨mayIssues_sound hcat hA hF hT (Rel.capReads_wf hwf) (Rel.capReads_small hcap hsm) _
      (Rel.hasIssue_capReads hcap h), by simp [hi]⟩

/-! ## Issues where every `SUM` fits its type (#5642)

`Rel.eval` gives a `SUM` its true value, outside its type too, where the
reference raises (`Issue.sumWraps`). So `Rel.mayIssues` lists an operation
that only such a value fails: `CAST(SUM(i) AS DECIMAL(22, 2))` for a BIGINT
`i`. The job checks on the data that every `SUM` fits (`Rel.AssumedHold`), and
on such data `Rel.cutSums`, the plan with each `SUM` kept within its type, is
the plan itself (`Rel.cutSums_eval`). So an issue only `r.mayIssues` lists,
and not `(r.cutSums cat).mayIssues`, happens only where a `SUM` leaves its
type (`Rel.hasIssue_cutSums`). -/

/-- `e`, or the bound of kind `k` it passes: `e` itself where it lies between
`lo` and `hi`, is NULL or is of another kind. -/
def Expr.clamp (k : NumKind) (lo hi : Int) (e : Expr) : Expr :=
  .ifThen (.bin .lt e (.lit (k.val lo))) (.lit (k.val lo))
    (.ifThen (.bin .lt (.lit (k.val hi)) e) (.lit (k.val hi)) e)

theorem Expr.eval_clamp {k : NumKind} {lo hi : Int} {e : Expr} {row : Row}
    (h : ∀ i, e.eval row = k.val i → k.norm lo ≤ k.norm i ∧ k.norm i ≤ k.norm hi) :
    (e.clamp k lo hi).eval row = e.eval row := by
  have hlt : (BinFn.apply .lt (e.eval row) (k.val lo)).isTrue = false ∧
      (BinFn.apply .lt (k.val hi) (e.eval row)).isTrue = false := by
    cases hn : (e.eval row).numOf? with
    | none =>
      rw [BinFn.cmp_other_num (.inr rfl) k lo hn, BinFn.cmp_num_other (.inr rfl) k hi hn]
      exact ⟨rfl, rfl⟩
    | some p =>
      obtain ⟨k', i⟩ := p
      have hv := Value.numOf?_some hn
      by_cases hk : k' = k
      · subst hk
        have := h i hv
        rw [hv, BinFn.lt_vals, BinFn.lt_vals]
        simp only [↓reduceIte, Value.isTrue_bool, decide_eq_false_iff_not]
        omega
      · rw [hv, BinFn.lt_vals, BinFn.lt_vals]
        simp only [hk, Ne.symm hk, ↓reduceIte, Value.isTrue_nullV, and_self]
  simp only [Expr.clamp, Expr.eval, hlt, Bool.false_eq_true, ↓reduceIte]

/-- The kind of a `SUM`'s value: a decimal of its argument's scale, else an integer. -/
def Measure.sumKind (m : Measure) : NumKind :=
  match m.arg with
  | .un (.decimal _ s) _ => .dec s
  | _ => .int

/-- `e`, a value of `m`, kept within its type where `m` is a `SUM`. -/
def Measure.cut (m : Measure) (e : Expr) : Expr :=
  if m.fn = .sum then e.clamp m.sumKind m.sumMin m.sumMax else e

/-- A `SUM` that fits its type is not cut. -/
theorem Measure.eval_cut {m : Measure} {e : Expr} {row : Row} {grp : Relation}
    (he : e.eval row = m.eval grp)
    (h : m.fn = .sum → m.sumOk (intSum (m.inputs grp)) = true) :
    (m.cut e).eval row = e.eval row := by
  unfold Measure.cut
  split
  · rename_i hf
    refine Expr.eval_clamp fun i hi => ?_
    have hk : m.sumKind.norm = id ∧ (m.sumKind.val i).unscaled? = some i := by
      unfold Measure.sumKind; split <;> exact ⟨rfl, rfl⟩
    have hs : intSum (m.inputs grp) = i := by
      rw [he, Measure.eval_eq (by rw [hf]; rfl), hf] at hi
      cases hv : m.inputs grp with
      | nil =>
        rw [hv] at hi
        have := hk.2
        rw [← hi] at this
        cases this
      | cons v vs =>
        rw [hv] at hi
        have hu := sumOf_unscaled_eq (v :: vs)
        rw [show sumOf (v :: vs) = m.sumKind.val i from hi, hk.2] at hu
        exact (Option.some.inj hu).symm
    rw [hk.1]
    exact hs ▸ Measure.sumOk_iff.mp (h hf)
  · rfl

omit [Boxes.Ambient] in
theorem Measure.refsLt_cut {m : Measure} {e : Expr} {n : Nat} (h : e.refsLt n) :
    (m.cut e).refsLt n := by
  unfold Measure.cut Expr.clamp
  split <;> simp [Expr.refsLt, h]

/-- The value of column `c`, from the `ms`' measure there: `Measure.cut`. -/
def cutCol (c : Nat) (m : Option Measure) : Expr := m.elim (.field c) (·.cut (.field c))

/-- `r`, whose columns from the `n`th on hold the measures `ms` (`none`:
another function's value), with each `SUM` among them kept within its type.
The `FETCH` takes every row: `Rel.loose` keeps what is below it. -/
def Rel.cutCols (r : Rel) (n : Nat) (ms : List (Option Measure)) : Rel :=
  if ms.any (·.any (decide <| ·.fn = .sum)) then
    .fetch (.emit (.project r (ms.mapIdx fun j m => cutCol (n + j) m))
      (List.range n ++ (List.range ms.length).map (n + ms.length + ·))) 0 none
  else r

omit [Boxes.Ambient] in
/-- A row whose last `l` columns are appended again, with those in their place. -/
theorem emit_last (row : Row) {n l : Nat} (h : row.length = n + l) :
    (List.range n ++ (List.range l).map (n + l + ·)).map ((row ++ row.drop n).getD · .null) = row := by
  apply List.ext_getElem?
  intro j
  simp only [List.map_append, List.map_map, List.getElem?_append, List.length_map, List.length_range,
    List.getElem?_map]
  by_cases hj : j < n
  · simp only [hj, ↓reduceIte, List.getElem?_range hj, Option.map_some,
      List.getD_eq_getElem?_getD, List.getElem?_append_left (show j < row.length by omega)]
    rw [List.getElem?_eq_getElem (show j < row.length by omega)]
    rfl
  · simp only [hj, ↓reduceIte]
    by_cases hl : j - n < l
    · simp only [List.getElem?_range hl, Option.map_some, Function.comp,
        List.getD_eq_getElem?_getD,
        List.getElem?_append_right (show row.length ≤ n + l + (j - n) by omega), List.getElem?_drop]
      rw [show n + (n + l + (j - n) - row.length) = j by omega,
        List.getElem?_eq_getElem (show j < row.length by omega)]
      rfl
    · rw [List.getElem?_eq_none (by simp only [List.length_range]; omega),
        List.getElem?_eq_none (show row.length ≤ j by omega)]
      rfl

theorem Rel.cutCols_eval {cat : Catalog} {r : Rel} {n : Nat} {ms : List (Option Measure)}
    (h : ∀ row ∈ r.eval cat, row.length = n + ms.length ∧
      ∀ j m, ms[j]? = some (some m) → (m.cut (.field (n + j))).eval row = row.getD (n + j) .null) :
    (r.cutCols n ms).eval cat = r.eval cat := by
  unfold Rel.cutCols
  split
  · simp only [Rel.eval, List.drop_zero, List.map_map]
    conv => rhs; rw [← List.map_id (r.eval cat)]
    refine List.map_congr_left fun row hrow => ?_
    obtain ⟨hl, hc⟩ := h row hrow
    have hes : (ms.mapIdx fun j m => cutCol (n + j) m).map (·.eval row) = row.drop n := by
      apply List.ext_getElem?
      intro j
      simp only [List.getElem?_map, List.getElem?_mapIdx, List.getElem?_drop]
      cases hj : ms[j]? with
      | none =>
        have := List.getElem?_eq_none_iff.mp hj
        rw [List.getElem?_eq_none (show row.length ≤ n + j by omega)]; rfl
      | some c =>
        obtain ⟨hlt, -⟩ := List.getElem?_eq_some_iff.mp hj
        have hv : (cutCol (n + j) c).eval row = row.getD (n + j) .null := by
          cases c with
          | none => rfl
          | some m => exact hc j m hj
        simp only [Option.map_some, hv, List.getD_eq_getElem?_getD]
        rw [List.getElem?_eq_getElem (show n + j < row.length by omega)]; rfl
    simp only [Function.comp, hes]
    exact emit_last row hl
  · rfl

section
variable {cat : Catalog} {r : Rel} {n : Nat} {ms : List (Option Measure)}

omit [Boxes.Ambient] in
theorem Rel.cutCols_arity (h : r.arity cat = n + ms.length) :
    (r.cutCols n ms).arity cat = r.arity cat := by
  unfold Rel.cutCols; split <;> simp [arity, h]

omit [Boxes.Ambient] in
theorem Rel.cutCols_wf (hwf : r.WF cat) (h : r.arity cat = n + ms.length) :
    (r.cutCols n ms).WF cat := by
  unfold Rel.cutCols
  split
  · refine ⟨⟨hwf, fun e he => ?_⟩, fun i hi => ?_⟩
    · obtain ⟨j, hj, rfl⟩ := List.mem_mapIdx.mp he
      have hf : (Expr.field (n + j)).refsLt (r.arity cat) := by simp only [Expr.refsLt]; omega
      unfold cutCol
      cases ms[j] with
      | none => exact hf
      | some m => exact Measure.refsLt_cut hf
    · simp only [arity, List.length_mapIdx, h]
      rcases List.mem_append.mp hi with hi | hi
      · have := List.mem_range.mp hi; omega
      · obtain ⟨j, hj, rfl⟩ := List.mem_map.mp hi
        have := List.mem_range.mp hj; omega
  · exact hwf

theorem Rel.cutCols_small (h : r.Small cat) : (r.cutCols n ms).Small cat := by
  unfold Rel.cutCols; split <;> exact h

omit [Boxes.Ambient] in
theorem Rel.cutCols_loose (h : r.loose cat = r) : (r.cutCols n ms).loose cat = r.cutCols n ms := by
  unfold Rel.cutCols; split
  · rfl
  · exact h

theorem Rel.hasIssue_cutCols {u : Bool} {p : Issue × Expr} (h : r.HasIssue cat u p) :
    (r.cutCols n ms).HasIssue cat u p := by
  unfold Rel.cutCols; split
  · exact .inl h
  · exact h

end

/-- The measure of a window function that aggregates its frame. -/
def WinFn.measure? : WinFn → Option Measure
  | .agg m _ _ => some m
  | _ => none

/-- The plan with every `SUM` of a group or a frame kept within its type
(`Measure.cut`): 64 bits for integers, the result's digits for decimals. -/
def Rel.cutSums (cat : Catalog) : Rel → Rel
  | .read t => .read t
  | .values n rows => .values n rows
  | .filter r c => .filter (r.cutSums cat) c
  | .project r es => .project (r.cutSums cat) es
  | .emit r m => .emit (r.cutSums cat) m
  | .cross a b => .cross (a.cutSums cat) (b.cutSums cat)
  | .join a b ty on => .join (a.cutSums cat) (b.cutSums cat) ty on
  | .fetch r o c => .fetch (r.cutSums cat) o c
  | .unionAll a b => .unionAll (a.cutSums cat) (b.cutSums cat)
  | .window r p s fns => (Rel.window (r.cutSums cat) p s fns).cutCols (r.arity cat) (fns.map WinFn.measure?)
  | .semi a b anti on => .semi (a.cutSums cat) (b.cutSums cat) anti on
  | .orderBy r k => .orderBy (r.cutSums cat) k
  | .distinct r => .distinct (r.cutSums cat)
  | .aggregate r gs ms => (Rel.aggregate (r.cutSums cat) gs ms).cutCols gs.length (ms.map some)
  | .unnest r c => .unnest (r.cutSums cat) c

/-- Which rows an expression reads does not decide whether a `SUM` leaves its type. -/
theorem Rel.sumWraps_under {cat : Catalog} {e : Expr} :
    ∀ {r : Rel} {u u' : Bool}, r.HasIssue cat u (.sumWraps, e) → r.HasIssue cat u' (.sumWraps, e)
  | .read _, _, _, h | .values _ _, _, _, h => h.elim
  | .filter _ _, _, _, h | .join _ _ _ _, _, _, h | .semi _ _ _ _, _, _, h => h
  | .project _ _, _, _, h => h.imp sumWraps_under
      fun ⟨_, _, _, _, hp⟩ => absurd rfl (Expr.issues_ne_sumWraps hp)
  | .emit r _, _, _, h | .fetch r _ _, _, _, h | .orderBy r _, _, _, h | .distinct r, _, _, h
  | .unnest r _, _, _, h => sumWraps_under (r := r) h
  | .window _ _ _ _, _, _, h => h.imp sumWraps_under id
  | .cross _ _, _, _, h | .unionAll _ _, _, _, h => h.imp sumWraps_under sumWraps_under
  | .aggregate _ _ _, _, _, h => h.imp sumWraps_under (Or.imp
      (fun ⟨_, _, _, _, hp⟩ => absurd rfl (Expr.issues_ne_sumWraps hp)) id)

/-- The loose plan has the plan's `SUM`s. -/
theorem Rel.sumWraps_loose {cat : Catalog} {e : Expr} :
    ∀ {r : Rel} {u u' : Bool}, (r.loose cat).HasIssue cat u (.sumWraps, e) →
      r.HasIssue cat u' (.sumWraps, e)
  | .read _, _, _, h | .values _ _, _, _, h => h.elim
  | .filter r _, _, _, h | .semi r _ _ _, _, _, h => .inl (sumWraps_loose (r := r) h)
  | .project r _, _, _, h => h.imp sumWraps_loose
      fun ⟨_, _, _, _, hp⟩ => absurd rfl (Expr.issues_ne_sumWraps hp)
  | .emit r _, _, _, h | .orderBy r _, _, _, h | .distinct r, _, _, h =>
    sumWraps_loose (r := r) h
  | .fetch _ _ _, _, _, h | .window _ _ _ _, _, _, h | .aggregate _ _ _, _, _, h =>
    sumWraps_under h
  | .cross a b, _, _, h | .unionAll a b, _, _, h => h.imp sumWraps_loose sumWraps_loose
  | .join a b .inner _, _, _, h =>
    h.elim (fun h => .inl (sumWraps_loose h)) fun h => .inr (.inl (sumWraps_loose h))
  | .join a b .left _, _, _, h => by
    rcases h with h | h | h | h | ⟨_, _, _, _, hp⟩
    · exact .inl (sumWraps_loose h)
    · exact .inr (.inl (sumWraps_loose h))
    · exact h.elim
    · exact .inr (.inl h)
    · exact absurd rfl (Expr.issues_ne_sumWraps hp)
  | .unnest r _, _, _, h => h.elim (sumWraps_loose (r := r)) (sumWraps_loose (r := r))

/-- The `SUM`s of `r` fit where those of `s`, which has them all, do. -/
theorem Rel.SumsFit.of {cat : Catalog} {r s : Rel} (h : s.SumsFit cat)
    (hs : ∀ e, r.HasIssue cat true (.sumWraps, e) → s.HasIssue cat true (.sumWraps, e)) :
    r.SumsFit cat := by
  rintro ⟨i, e⟩ hp hi
  simp only at hi
  subst hi
  exact h _ (sumWraps_under (hs e (sumWraps_under hp))) rfl

theorem Rel.SumsFit.loose {cat : Catalog} {r : Rel} (h : r.SumsFit cat) : (r.loose cat).SumsFit cat :=
  h.of fun _ => sumWraps_loose

omit [Boxes.Ambient] in
theorem Rel.cutSums_arity (cat : Catalog) : ∀ r : Rel, (r.cutSums cat).arity cat = r.arity cat
  | .read _ | .values _ _ | .emit _ _ => rfl
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => by
    simp only [cutSums, arity]; exact cutSums_arity cat r
  | .project r _ => by simp only [cutSums, arity, cutSums_arity cat r]
  | .cross a b | .join a b _ _ => by
    simp only [cutSums, arity, cutSums_arity cat a, cutSums_arity cat b]
  | .unionAll a _ | .semi a _ _ _ => by simp only [cutSums, arity, cutSums_arity cat a]
  | .window r _ _ _ => by
    rw [cutSums, cutCols_arity (by simp only [arity, cutSums_arity cat r, List.length_map])]
    simp only [arity, cutSums_arity cat r]
  | .aggregate _ _ _ => by rw [cutSums, cutCols_arity (by simp [arity])]; rfl

omit [Boxes.Ambient] in
theorem Rel.cutSums_wf {cat : Catalog} : ∀ {r : Rel}, r.WF cat → (r.cutSums cat).WF cat
  | .read _, h | .values _ _, h => h
  | .filter r _, h | .project r _, h | .emit r _, h | .orderBy r _, h | .unnest r _, h => by
    simp only [cutSums, WF, cutSums_arity] at h ⊢
    exact ⟨cutSums_wf h.1, h.2⟩
  | .fetch r _ _, h | .distinct r, h => cutSums_wf (r := r) h
  | .window r p s fns, h => by
    refine cutCols_wf ?_ (by simp only [arity, cutSums_arity, List.length_map])
    simp only [WF, cutSums_arity] at h ⊢
    exact ⟨cutSums_wf h.1, h.2⟩
  | .aggregate r gs ms, h => by
    refine cutCols_wf ?_ (by simp [arity])
    simp only [WF, cutSums_arity] at h ⊢
    exact ⟨cutSums_wf h.1, h.2⟩
  | .cross a b, h => ⟨cutSums_wf h.1, cutSums_wf h.2⟩
  | .unionAll a b, h | .semi a b _ _, h | .join a b _ _, h => by
    simp only [cutSums, WF, cutSums_arity] at h ⊢
    exact ⟨cutSums_wf h.1, cutSums_wf h.2.1, h.2.2⟩

omit [Boxes.Ambient] in
/-- Cutting `SUM`s commutes with loosening: the cut's `FETCH` stops `Rel.loose`. -/
theorem Rel.cutSums_loose (cat : Catalog) :
    ∀ r : Rel, (r.cutSums cat).loose cat = (r.loose cat).cutSums cat
  | .read _ | .values _ _ | .fetch _ _ _ => rfl
  | .window _ _ _ _ | .aggregate _ _ _ => cutCols_loose rfl
  | .filter r _ | .semi r _ _ _ | .orderBy r _ | .distinct r => by
    simp only [cutSums, loose]; exact cutSums_loose cat r
  | .project r _ | .emit r _ | .unnest r _ => by simp only [cutSums, loose, cutSums_loose cat r]
  | .cross a b | .unionAll a b | .join a b .inner _ => by
    simp only [cutSums, loose, cutSums_loose cat a, cutSums_loose cat b]
  | .join a b .left _ => by
    simp only [cutSums, loose, nullRow, cutSums_arity, cutSums_loose cat a, cutSums_loose cat b]

/-- A row of `GROUP BY gs`: a group's key, then its measures. -/
theorem exists_group_of_mem {gs : List Expr} {ms : List Measure} {rows : Relation} {row : Row}
    (h : row ∈ aggregateEval gs ms rows) :
    ∃ k grp, grp ∈ aggGroups gs rows ∧ k.length = gs.length ∧ row = k ++ ms.map (·.eval grp) := by
  unfold aggregateEval at h
  unfold aggGroups
  split at h
  · rename_i hg
    rw [ite_eq_left hg]
    exact ⟨[], rows, by simp, by simp [List.isEmpty_iff.mp hg], by simpa using h⟩
  · rename_i hg
    rw [ite_eq_right hg]
    obtain ⟨k, hk, rfl⟩ := List.mem_map.mp h
    obtain ⟨x, -, hx⟩ := List.mem_map.mp (canonReps_sub hk)
    exact ⟨k, _, List.mem_map.mpr ⟨k, hk, rfl⟩, by rw [← hx]; simp [groupKey], rfl⟩

omit [Boxes.Ambient] in
/-- The `j`th value after `n` columns. -/
theorem getD_append_map {α : Type} {k : Row} {n j : Nat} {xs : List α} {x : α} {f : α → Value}
    (hk : k.length = n) (hx : xs[j]? = some x) : (k ++ xs.map f).getD (n + j) .null = f x := by
  subst hk
  simp [List.getD_eq_getElem?_getD, List.getElem?_append_right, hx]

/-- **Cutting `SUM`s changes nothing** where every `SUM` fits its type. -/
theorem Rel.cutSums_eval {cat : Catalog} (hcat : cat.WF) :
    ∀ {r : Rel}, r.WF cat → r.SumsFit cat → (r.cutSums cat).eval cat = r.eval cat
  | .read _, _, _ | .values _ _, _, _ => rfl
  | .filter r _, h, hf => by
    simp only [cutSums, eval, cutSums_eval hcat h.1 (hf.of fun _ => .inl)]
  | .project r _, h, hf => by
    simp only [cutSums, eval, cutSums_eval hcat h.1 (hf.of fun _ => .inl)]
  | .emit r _, h, hf | .orderBy r _, h, hf | .unnest r _, h, hf => by
    simp only [cutSums, eval, cutSums_eval hcat h.1 (hf.of (r := r) fun _ h => h)]
  | .fetch r _ _, h, hf | .distinct r, h, hf => by
    simp only [cutSums, eval, cutSums_eval hcat (r := r) h (hf.of (r := r) fun _ h => h)]
  | .cross a b, h, hf => by
    simp only [cutSums, eval, cutSums_eval hcat h.1 (hf.of fun _ => .inl),
      cutSums_eval hcat h.2 (hf.of fun _ => .inr)]
  | .unionAll a b, h, hf => by
    simp only [cutSums, eval, cutSums_eval hcat h.1 (hf.of fun _ => .inl),
      cutSums_eval hcat h.2.1 (hf.of fun _ => .inr)]
  | .semi a b _ _, h, hf => by
    simp only [cutSums, eval, cutSums_eval hcat h.1 (hf.of fun _ => .inl),
      cutSums_eval hcat h.2.1 (hf.of fun _ h => .inr (.inl h))]
  | .join a b ty _, h, hf => by
    have ha := cutSums_eval hcat h.1 (hf.of fun _ => .inl)
    have hb := cutSums_eval hcat h.2.1 (hf.of fun _ h => .inr (.inl h))
    cases ty <;> simp only [cutSums, eval, ha, hb, cutSums_arity]
  | .window r part sort fns, h, hf => by
    have hr := cutSums_eval hcat h.1 (hf.of fun _ => .inl)
    have he : (Rel.window (r.cutSums cat) part sort fns).eval cat =
        (Rel.window r part sort fns).eval cat := by simp only [eval, hr]
    refine (cutCols_eval fun row hrow => ?_).trans he
    rw [he] at hrow
    refine ⟨by rw [eval_arity hcat h row hrow]; simp [arity], fun j m hj => ?_⟩
    obtain ⟨f, hfj, hm⟩ := List.getElem?_map .. ▸ hj |> Option.map_eq_some_iff.mp
    obtain ⟨b, x, a, hs, hx, rfl⟩ := mem_windowEval hrow
    obtain ⟨-, -, hin⟩ := sorted_split hs
    have hval := getD_append_map (f := (·.value part b a x)) (eval_arity hcat h.1 x hx) hfj
    cases f with
    | agg m' s fr =>
      cases hm
      have hv : (Expr.field (r.arity cat + j)).eval (x ++ fns.map (·.value part b a x)) =
          m.eval (fr.rows s (b.filter (samePart part x)) x (a.filter (samePart part x))) := hval
      refine Measure.eval_cut hv fun hfn => ?_
      cases hok : m.sumOk (intSum (m.inputs
          (fr.rows s (b.filter (samePart part x)) x (a.filter (samePart part x))))) with
      | true => rfl
      | false =>
        have hlen := (List.mergeSort_perm (r.eval cat) (sortLe sort)).length_eq
        rw [hs] at hlen
        simp only [List.length_append, List.length_cons] at hlen
        have hfr := Frame.length_frame_sides (p := samePart part x) (b := b) (a := a) (x := x) fr s
        exact absurd rfl (hf (.sumWraps, m.arg) (.inr (.inl ⟨m,
          List.mem_filterMap.mpr ⟨_, List.mem_of_getElem? hfj, rfl⟩, hfn, rfl, _,
          fun y hy => hin y (mem_frame_sides (Frame.mem_rows hy)), by omega, hok⟩)))
    | _ => cases hm
  | .aggregate r gs ms, h, hf => by
    have hr := cutSums_eval hcat h.1 (hf.of fun _ => .inl)
    have he : (Rel.aggregate (r.cutSums cat) gs ms).eval cat =
        (Rel.aggregate r gs ms).eval cat := by simp only [eval, hr]
    refine (cutCols_eval fun row hrow => ?_).trans he
    rw [he] at hrow
    refine ⟨by rw [eval_arity hcat h row hrow]; simp [arity], fun j m hj => ?_⟩
    have hmj : ms[j]? = some m := by simpa using hj
    obtain ⟨k, grp, hgrp, hk, rfl⟩ := exists_group_of_mem hrow
    refine Measure.eval_cut (grp := grp) (getD_append_map hk hmj) fun hfn => ?_
    cases hok : m.sumOk (intSum (m.inputs grp)) with
    | true => rfl
    | false =>
      exact absurd rfl (hf (.sumWraps, m.arg)
        (.inr (.inr (.inl ⟨m, List.mem_of_getElem? hmj, hfn, rfl, grp, hgrp, hok⟩))))

theorem Rel.cutSums_small {cat : Catalog} (hcat : cat.WF) :
    ∀ {r : Rel}, r.WF cat → r.SumsFit cat → r.Small cat → (r.cutSums cat).Small cat
  | .read _, _, _, h | .values _ _, _, _, h => h
  | .filter r _, hw, hf, h | .project r _, hw, hf, h =>
    cutSums_small hcat (r := r) hw.1 (hf.of fun _ => .inl) h
  | .emit r _, hw, hf, h | .orderBy r _, hw, hf, h | .unnest r _, hw, hf, h =>
    cutSums_small hcat (r := r) hw.1 (hf.of fun _ h => h) h
  | .fetch r _ _, hw, hf, h | .distinct r, hw, hf, h =>
    cutSums_small hcat (r := r) hw (hf.of fun _ h => h) h
  | .window r _ _ _, hw, hf, h | .aggregate r _ _, hw, hf, h => by
    have hr : r.SumsFit cat := hf.of fun _ => .inl
    refine cutCols_small ?_
    simp only [Small, cutSums_eval hcat hw.1 hr] at h ⊢
    exact ⟨h.1, cutSums_small hcat hw.1 hr h.2⟩
  | .cross a b, hw, hf, h =>
    ⟨cutSums_small hcat hw.1 (hf.of fun _ => .inl) h.1,
      cutSums_small hcat hw.2 (hf.of fun _ => .inr) h.2⟩
  | .unionAll a b, hw, hf, h =>
    ⟨cutSums_small hcat hw.1 (hf.of fun _ => .inl) h.1,
      cutSums_small hcat hw.2.1 (hf.of fun _ => .inr) h.2⟩
  | .semi a b _ _, hw, hf, h | .join a b _ _, hw, hf, h =>
    ⟨cutSums_small hcat hw.1 (hf.of fun _ => .inl) h.1,
      cutSums_small hcat hw.2.1 (hf.of fun _ h => .inr (.inl h)) h.2⟩

theorem Rel.cutSums_eval_ite {cat : Catalog} (hcat : cat.WF) (u : Bool) {r : Rel} (hw : r.WF cat)
    (hf : r.SumsFit cat) :
    (if u then (r.cutSums cat).loose cat else r.cutSums cat).eval cat =
      (if u then r.loose cat else r).eval cat := by
  cases u
  · exact cutSums_eval hcat hw hf
  · simp only [↓reduceIte, cutSums_loose, cutSums_eval hcat (loose_wf hw) hf.loose]

/-- **An issue of the plan is an issue of the plan with its `SUM`s cut**, where
every `SUM` fits its type: both have the same rows and the same loose rows. -/
theorem Rel.hasIssue_cutSums {cat : Catalog} (hcat : cat.WF) :
    ∀ {u : Bool} {r : Rel} {p : Issue × Expr}, r.WF cat → r.SumsFit cat → r.HasIssue cat u p →
      (r.cutSums cat).HasIssue cat u p
  | _, .read _, _, _, _, h | _, .values _ _, _, _, _, h => h.elim
  | _, .filter r _, _, hw, hf, h => by
    have hr : r.SumsFit cat := hf.of fun _ => .inl
    simp only [HasIssue, cutSums, cutSums_loose, cutSums_eval hcat (loose_wf hw.1) hr.loose] at h ⊢
    exact h.imp (hasIssue_cutSums hcat hw.1 hr) id
  | _, .project r _, _, hw, hf, h => by
    have hr : r.SumsFit cat := hf.of fun _ => .inl
    simp only [HasIssue, cutSums, cutSums_eval_ite hcat _ hw.1 hr] at h ⊢
    exact h.imp (hasIssue_cutSums hcat hw.1 hr) id
  | _, .emit r _, _, hw, hf, h | _, .orderBy r _, _, hw, hf, h | _, .unnest r _, _, hw, hf, h =>
    hasIssue_cutSums hcat (r := r) hw.1 (hf.of fun _ h => h) h
  | _, .fetch r _ _, _, hw, hf, h | _, .distinct r, _, hw, hf, h =>
    hasIssue_cutSums hcat (r := r) hw (hf.of fun _ h => h) h
  | _, .window r _ _ _, _, hw, hf, h => by
    have hr : r.SumsFit cat := hf.of fun _ => .inl
    refine hasIssue_cutCols ?_
    simp only [HasIssue, cutSums_eval hcat hw.1 hr] at h ⊢
    exact h.imp (hasIssue_cutSums hcat hw.1 hr) id
  | _, .aggregate r _ _, _, hw, hf, h => by
    have hr : r.SumsFit cat := hf.of fun _ => .inl
    refine hasIssue_cutCols ?_
    simp only [HasIssue, cutSums_eval hcat hw.1 hr, cutSums_eval_ite hcat _ hw.1 hr] at h ⊢
    exact h.imp (hasIssue_cutSums hcat hw.1 hr) id
  | _, .cross a b, _, hw, hf, h =>
    h.imp (hasIssue_cutSums hcat hw.1 (hf.of fun _ => .inl))
      (hasIssue_cutSums hcat hw.2 (hf.of fun _ => .inr))
  | _, .unionAll a b, _, hw, hf, h =>
    h.imp (hasIssue_cutSums hcat hw.1 (hf.of fun _ => .inl))
      (hasIssue_cutSums hcat hw.2.1 (hf.of fun _ => .inr))
  | _, .join a b _ _, _, hw, hf, h | _, .semi a b _ _, _, hw, hf, h => by
    have ha : a.SumsFit cat := hf.of fun _ => .inl
    have hb : b.SumsFit cat := hf.of fun _ h => .inr (.inl h)
    simp only [HasIssue, cutSums, cutSums_loose, cutSums_eval hcat (loose_wf hw.1) ha.loose,
      cutSums_eval hcat (loose_wf hw.2.1) hb.loose] at h ⊢
    exact h.imp (hasIssue_cutSums hcat hw.1 ha) (Or.imp (hasIssue_cutSums hcat hw.2.1 hb) id)

/-- Of the issues `is`, those `cut` lists too. `cut`, the issues of the plan
with its `SUM`s cut, is read only where `is` has a `SUM`'s overflow and an
issue that is not assumed: elsewhere it decides nothing. -/
def fitIssues (is : List (Issue × Expr)) (cut : Unit → List (Issue × Expr)) : List (Issue × Expr) :=
  if is.any (·.1 == .sumWraps) && is.any (!·.1.assumed) then
    let c := cut ()
    is.filter fun p => p.1.assumed || decide (p ∈ c)
  else is

omit [Boxes.Ambient] in
theorem mem_fitIssues {is : List (Issue × Expr)} {cut : Unit → List (Issue × Expr)}
    {p : Issue × Expr} (h : p ∈ is) (hc : p ∈ cut ()) : p ∈ fitIssues is cut := by
  unfold fitIssues
  split
  · exact List.mem_filter.mpr ⟨h, by simp [hc]⟩
  · exact h

/-- The issues of `Rel.mayIssues` that may happen where every `SUM` fits its type. -/
def Rel.mayIssuesFit (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (r : Rel) : List (Issue × Expr) :=
  fitIssues (r.mayIssues cat A F T false) fun _ => (r.cutSums cat).mayIssues cat A F T false

-- `CAST(SUM(x) AS DECIMAL(22, 2))` of a BIGINT `x`, over a group and over a window: the cast
-- fails only where the `SUM` leaves 64 bits, and one to `DECIMAL(10, 2)` within them too.
#guard letI := Boxes.Ambient.none
  let sum : Measure := { fn := .sum, arg := .field 0 }
  let cat : Catalog := fun _ => ⟨1, []⟩
  let env := [AVal.num true ⟨some FloatCode.minI64, some FloatCode.maxI64⟩ .int]
  let plans := [(Rel.aggregate (.read "t") [] [sum], 0),
    (Rel.window (.read "t") [] [] [.agg sum [] .all], 1)]
  plans.all fun (r, c) => [22, 10].all fun p =>
    let q := Rel.project r [.un (.decimal p 2) (.field c)]
    let all := q.mayIssues cat (fun _ => env) (fun _ => []) .none false
    let fit := q.mayIssuesFit cat (fun _ => env) (fun _ => []) .none
    all.length == 2 && fit.length == if p == 22 then 1 else 2

/-- Where every `SUM` fits its type, every issue that happens is among
`Rel.mayIssuesFit`. -/
theorem Rel.mayIssuesFit_sound {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {r : Rel} (hwf : r.WF cat) (hsm : r.Small cat) (hf : r.SumsFit cat) (p : Issue × Expr)
    (h : r.HasIssue cat false p) : p ∈ r.mayIssuesFit cat A F T :=
  mem_fitIssues (mayIssues_sound hcat hA hF hT hwf hsm p h)
    (mayIssues_sound hcat hA hF hT (cutSums_wf hwf) (cutSums_small hcat hwf hf hsm) p
      (hasIssue_cutSums hcat hwf hf h))

theorem Rel.AssumedHold.sumsFit {cat : Catalog} {r : Rel} (h : r.AssumedHold cat) :
    r.SumsFit cat := fun p hp hi => by
  have := h p hp
  rw [hi] at this
  cases this

/-- **Runs without issues under the assumptions**: when every issue that may
happen where the `SUM`s fit their types (`Rel.mayIssuesFit`) is assumed
(`Issue.assumed`), a catalog that meets the preconditions and the assumptions
runs into no issue at all. -/
theorem Rel.noIssue_of_assumedHold {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {r : Rel} (hwf : r.WF cat) (hsmall : r.Small cat)
    (hm : (r.mayIssuesFit cat A F T).all (·.1.assumed) = true) (hok : r.AssumedHold cat) :
    ∀ p, ¬r.HasIssue cat false p := fun p hp => by
  have := hok p hp
  rw [List.all_eq_true.mp hm p (mayIssuesFit_sound hcat hA hF hT hwf hsmall hok.sumsFit p hp)] at this
  cases this

end Substrait
