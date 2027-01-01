import Sverify.Engines.ProfileReport
import Sverify.Analysis.Guards
import Sverify.Analysis.KindsAllowed
import Sverify.Analysis.Safety
import Sverify.Engines.DoubleSites
import Sverify.Core.NoList
import Sverify.Analysis.TaintReset
import Sverify.Engines.NonzeroDivisor

/-!
# Which options a plan leaves unreached (#2545, rulings 309 and 310)

`Rel.allowed_of_unreached` (`ProfileReport.lean`) needs, for the options `os`
the engine's table moves off the reference at, that no call of the plan is in
their scope on any reference result of its inputs (`¬Rel.HitsAll`). This module
proves that from what the checker computes:

* the issue analysis (A1): an issue option's scope is a call the reference
  reports an issue at, and `Rel.mayIssues` reports none;
* the kinds (A2, and lists, ruling 310): an option only doubles or lists read;
* the bounds ((c)): an aggregate whose groups are never empty.
-/

namespace Substrait
open Functions (Ctor)

variable [Boxes.Ambient]

/-! ## Loose rows on every order -/

/-- No relational `DISTINCT`. Its allowed rows are members of their classes up
to canonical codes (D31), which the loose plan, without it, need not hold. -/
def Rel.distinctFree : Rel → Bool
  | .read _ | .values _ _ => true
  | .distinct _ => false
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .window r _ _ _ | .orderBy r _
  | .aggregate r _ _ | .unnest r _ => r.distinctFree
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ => a.distinctFree && b.distinctFree

/-- `Rel.padRow`'s row is its result where `b` has one in some order. -/
theorem Rel.padRow_orderAllowed {cat : Catalog} {b : Rel} {y : Relation}
    (h : b.OrderAllowed cat y) :
    (b.padRow cat).OrderAllowed cat [List.replicate (b.arity cat) .null] :=
  ⟨_, ⟨[[.int 0]], y, .refl _, h, .refl _⟩, by
    rw [List.flatMap_singleton]; exact (Rel.padRow_cols (b.arity cat) y).symm⟩

/-- **Every order's rows are rows of an order of the loose plan** (`Rel.mem_loose`,
on every order). -/
theorem Rel.orderAllowed_loose_sub {cat : Catalog} :
    ∀ {r : Rel}, r.looseSub = true → r.distinctFree = true → ∀ {i : Relation},
      r.OrderAllowed cat i → ∃ i', (r.loose cat).OrderAllowed cat i' ∧ ∀ row ∈ i, row ∈ i'
  | .read _, _, _, i, h | .values _ _, _, _, i, h => ⟨i, h, fun _ h => h⟩
  | .fetch _ _ _, _, _, i, h | .window _ _ _ _, _, _, i, h | .aggregate _ _ _, _, _, i, h =>
    ⟨i, h, fun _ h => h⟩
  | .distinct _, _, hd, _, _ => by simp [Rel.distinctFree] at hd
  | .unnest _ _, hs, _, _, _ => by simp [Rel.looseSub] at hs
  | .filter r _, hs, hd, _, ⟨i, hi, rfl⟩ => by
    obtain ⟨i', hi', hsub⟩ := orderAllowed_loose_sub (r := r) hs hd hi
    exact ⟨i', hi', fun row h => hsub row (List.mem_filter.mp h).1⟩
  | .semi a _ _ _, hs, hd, _, ⟨x, _, hx, _, hp⟩ => by
    simp only [Rel.looseSub, Rel.distinctFree, Bool.and_eq_true] at hs hd
    obtain ⟨i', hi', hsub⟩ := orderAllowed_loose_sub (r := a) hs.1 hd.1 hx
    exact ⟨i', hi', fun row h => hsub row (List.mem_filter.mp (hp.mem_iff.mp h)).1⟩
  | .orderBy r _, hs, hd, _, ⟨i, hi, hp, _⟩ => by
    obtain ⟨i', hi', hsub⟩ := orderAllowed_loose_sub (r := r) hs hd hi
    exact ⟨i', hi', fun row h => hsub row (hp.mem_iff.mp h)⟩
  | .project r es, hs, hd, _, ⟨i, hi, rfl⟩ => by
    obtain ⟨i', hi', hsub⟩ := orderAllowed_loose_sub (r := r) hs hd hi
    refine ⟨_, ⟨i', hi', rfl⟩, fun row h => ?_⟩
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp h
    exact List.mem_map.mpr ⟨x, hsub x hx, rfl⟩
  | .emit r m, hs, hd, _, ⟨i, hi, rfl⟩ => by
    obtain ⟨i', hi', hsub⟩ := orderAllowed_loose_sub (r := r) hs hd hi
    refine ⟨_, ⟨i', hi', rfl⟩, fun row h => ?_⟩
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp h
    exact List.mem_map.mpr ⟨x, hsub x hx, rfl⟩
  | .cross a b, hs, hd, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [Rel.looseSub, Rel.distinctFree, Bool.and_eq_true] at hs hd
    obtain ⟨x', hx', hxs⟩ := orderAllowed_loose_sub (r := a) hs.1 hd.1 hx
    obtain ⟨y', hy', hys⟩ := orderAllowed_loose_sub (r := b) hs.2 hd.2 hy
    refine ⟨_, ⟨x', y', hx', hy', .refl _⟩, fun row h => ?_⟩
    obtain ⟨xr, hxr, yr, hyr, rfl⟩ := mem_crossRows.mp (hp.mem_iff.mp h)
    exact mem_crossRows.mpr ⟨xr, hxs xr hxr, yr, hys yr hyr, rfl⟩
  | .join a b .inner _, hs, hd, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [Rel.looseSub, Rel.distinctFree, Bool.and_eq_true] at hs hd
    obtain ⟨x', hx', hxs⟩ := orderAllowed_loose_sub (r := a) hs.1 hd.1 hx
    obtain ⟨y', hy', hys⟩ := orderAllowed_loose_sub (r := b) hs.2 hd.2 hy
    refine ⟨_, ⟨x', y', hx', hy', .refl _⟩, fun row h => ?_⟩
    obtain ⟨xr, hxr, yr, hyr, rfl⟩ := mem_crossRows.mp (List.mem_filter.mp (hp.mem_iff.mp h)).1
    exact mem_crossRows.mpr ⟨xr, hxs xr hxr, yr, hys yr hyr, rfl⟩
  | .unionAll a b, hs, hd, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [Rel.looseSub, Rel.distinctFree, Bool.and_eq_true] at hs hd
    obtain ⟨x', hx', hxs⟩ := orderAllowed_loose_sub (r := a) hs.1 hd.1 hx
    obtain ⟨y', hy', hys⟩ := orderAllowed_loose_sub (r := b) hs.2 hd.2 hy
    refine ⟨_, ⟨x', y', hx', hy', .refl _⟩, fun row h => ?_⟩
    rcases List.mem_append.mp (hp.mem_iff.mp h) with h | h
    · exact List.mem_append_left _ (hxs row h)
    · exact List.mem_append_right _ (hys row h)
  | .join a b .left on, hs, hd, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [Rel.looseSub, Rel.distinctFree, Bool.and_eq_true] at hs hd
    obtain ⟨x', hx', hxs⟩ := orderAllowed_loose_sub (r := a) hs.1 hd.1 hx
    obtain ⟨y', hy', hys⟩ := orderAllowed_loose_sub (r := b) hs.2 hd.2 hy
    refine ⟨_, ⟨x', _, hx', ⟨y', _, hy', Rel.padRow_orderAllowed hy, .refl _⟩, .refl _⟩,
      fun row h => ?_⟩
    obtain ⟨xr, hxr, h⟩ := List.mem_flatMap.mp (hp.mem_iff.mp h)
    rcases mem_leftJoinRow.mp h with ⟨yr, hyr, -, rfl⟩ | ⟨-, rfl⟩
    · exact mem_crossRows.mpr ⟨xr, hxs xr hxr, yr, List.mem_append_left _ (hys yr hyr), rfl⟩
    · exact mem_crossRows.mpr
        ⟨xr, hxs xr hxr, _, List.mem_append_right _ (List.mem_singleton_self _), rfl⟩


/-! ## A1: issue options the issue analysis leaves unreached -/

/-- The options A1 absorbs (ruling 309, S2): at a function call, each one's scope
is a call the reference reports an issue at. An option whose scope is `true`
(`sum_order`, `stat_algo`, `time_interval_months`, `decimal_rescale`) is never
among them. `case_mapping` and `char_set` stay out while a table leaves them open,
so nothing that rests on `UPPER` or `LOWER` counts as proved there (ruling 641). -/
def issueOptions : List String :=
  ["overflow", "on_domain_error", "on_log_zero", "date_range", "float_overflow", "nan_creation"]

theorem UnFn.issue_of_scope {o : String} (ho : o ∈ issueOptions) {f : UnFn} {v : Value}
    (h : optionScope o (.un f) [v] = true) : f.issueAll v ≠ none := by
  simp only [issueOptions, List.mem_cons, List.not_mem_nil, or_false] at ho
  rcases ho with rfl | rfl | rfl | rfl | rfl | rfl <;>
    simp [optionScope, Functions.Ctor.issue] at h <;>
    first | (intro hn; simp [hn] at h) | skip
  all_goals (rcases h with h | h | h <;> intro hn <;> simp [hn] at h)

theorem BinFn.issue_of_scope {o : String} (ho : o ∈ issueOptions) {f : BinFn} {v w : Value}
    (h : optionScope o (.bin f) [v, w] = true) : f.issueAll v w ≠ none := by
  intro hn
  have hi : f.issue v w = none := by
    cases h1 : f.issue v w with
    | none => rfl
    | some k => simp [BinFn.issueAll, h1] at hn
  simp only [issueOptions, List.mem_cons, List.not_mem_nil, or_false] at ho
  rcases ho with rfl | rfl | rfl | rfl | rfl | rfl <;>
    try (simp [optionScope, Functions.Ctor.issue, hn] at h; done)
  -- `nan_creation`: a NaN case, a modulus by zero, or `0 / 0`.
  cases v <;> cases w <;> simp only [optionScope] at h <;> try (simp at h; done)
  rename_i a b
  simp only [Bool.or_eq_true, Bool.and_eq_true, beq_iff_eq] at h
  rcases h with (h | ⟨rfl, hb⟩) | ⟨⟨rfl | rfl, -⟩, hb⟩
  · exact nanCase_issue h hi
  all_goals simp [BinFn.issue, hb] at hi

/-- **A call in an issue option's scope is an issue**: where `os` holds issue
options only, every call in their scope adds an issue to `e.issues`. -/
theorem Expr.issues_of_hits {os : List String} (hos : ∀ o ∈ os, o ∈ issueOptions) :
    ∀ {e : Expr} {row : Row}, e.Hits (InScope os) row → ∃ p, p ∈ e.issues row
  | .lit _, _, h | .field _, _, h => h.elim
  | .un f a, row, h => by
    rcases h with h | ⟨_, -, _, -, o, -, ho, hs⟩
    · obtain ⟨p, hp⟩ := issues_of_hits hos h
      exact ⟨p, List.mem_append_left _ hp⟩
    · obtain ⟨k, hk⟩ := Option.ne_none_iff_exists'.mp (UnFn.issue_of_scope (hos o ho) hs)
      exact ⟨(k, .un f a), List.mem_append_right _ (by simp [hk])⟩
  | .bin f a b, row, h => by
    rcases h with h | h | ⟨_, -, _, -, o, -, ho, hs⟩
    · obtain ⟨p, hp⟩ := issues_of_hits hos h
      exact ⟨p, List.mem_append_left _ (List.mem_append_left _ hp)⟩
    · obtain ⟨p, hp⟩ := issues_of_hits hos h
      exact ⟨p, List.mem_append_left _ (List.mem_append_right _ hp)⟩
    · obtain ⟨k, hk⟩ := Option.ne_none_iff_exists'.mp (BinFn.issue_of_scope (hos o ho) hs)
      exact ⟨(k, .bin f a b), List.mem_append_right _ (by simp [hk])⟩
  | .ifThen c t e, row, h => by
    simp only [Expr.Hits] at h
    simp only [Expr.issues]
    rcases h with h | h
    · obtain ⟨p, hp⟩ := issues_of_hits hos h
      exact ⟨p, List.mem_append_left _ hp⟩
    · split at h
      · next hc =>
        obtain ⟨p, hp⟩ := issues_of_hits hos h
        exact ⟨p, List.mem_append_right _ (by simp only [hc, ↓reduceIte]; exact hp)⟩
      · next hc =>
        obtain ⟨p, hp⟩ := issues_of_hits hos h
        exact ⟨p, List.mem_append_right _ (by simp only [hc, Bool.false_eq_true, ↓reduceIte]; exact hp)⟩
  | .hof _ l b, row, h => by
    simp only [Expr.Hits] at h
    simp only [Expr.issues]
    rcases h with h | ⟨x, hx, h⟩
    · obtain ⟨p, hp⟩ := issues_of_hits hos h
      exact ⟨p, List.mem_append_left _ hp⟩
    · obtain ⟨p, hp⟩ := issues_of_hits hos (row := x :: row) h
      exact ⟨p, List.mem_append_right _ (List.mem_flatMap.mpr ⟨x, hx, hp⟩)⟩

/-- The options of an aggregate's group. -/
def AggFn.groupOptions (f : AggFn) : List String :=
  match Functions.rowOf (.agg f) with
  | some r => (Functions.groups.lookup r.group).getD []
  | none => []

/-- Does A1 map each option of `os` an aggregate's group has onto the issue
analysis? `nan_creation` of a `SUM`, `AVG`, variance or covariance of doubles
(`makesNan`), and `overflow` of a `SUM`, whose scope is the issue the reference
reports (`Measure.sumOk`, ruling 311). -/
def Measure.issueAbsorbs (os : List String) (m : Measure) : Bool :=
  m.fn.groupOptions.all fun o => !os.contains o ||
    (o == "nan_creation" && (m.fn matches .fsum | .avg | .var _ _ | .cov _ | .corr)) ||
    (o == "overflow" && m.fn == .sum)

/-- A1's side condition on a plan's aggregates and windows: each measure maps onto the
issue analysis. A window's needs no condition on its frame, since the analysis answers for any
rows of the input, up to all of them, in any order (ruling 684). -/
def Rel.issueAbsorbs (os : List String) : Rel → Bool
  | .read _ | .values _ _ => true
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ => r.issueAbsorbs os
  | .window r _ _ fns => r.issueAbsorbs os &&
      (WinFn.aggs fns).all (·.issueAbsorbs os)
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ => a.issueAbsorbs os && b.issueAbsorbs os
  | .aggregate r _ ms => r.issueAbsorbs os && ms.all (·.issueAbsorbs os)

omit [Boxes.Ambient] in
theorem any_perm {α : Type} {l l' : List α} (h : l.Perm l') (q : α → Bool) : l.any q = l'.any q := by
  rw [Bool.eq_iff_iff, List.any_eq_true, List.any_eq_true]
  exact ⟨fun ⟨x, hx, hq⟩ => ⟨x, h.mem_iff.mp hx, hq⟩, fun ⟨x, hx, hq⟩ => ⟨x, h.mem_iff.mpr hx, hq⟩⟩

omit [Boxes.Ambient] in
theorem contains_perm {l l' : List Value} (h : l.Perm l') (a : Value) : l.contains a = l'.contains a := by
  rw [Bool.eq_iff_iff, List.contains_iff_mem, List.contains_iff_mem]; exact h.mem_iff

omit [Boxes.Ambient] in
theorem AggFn.nanCase_perm {f : AggFn} (hf : (f matches .fsum | .avg | .var _ _ | .cov _ | .corr) = true)
    {vs ws : List Value} (h : vs.Perm ws) : f.nanCase vs = f.nanCase ws := by
  cases f <;> simp only [Bool.false_eq_true] at hf <;>
    simp only [AggFn.nanCase, contains_perm h, any_perm h]

omit [Boxes.Ambient] in
theorem AggFn.groupOptions_eq {f : AggFn} {r : Functions.FnRow} (hr : Functions.rowOf (.agg f) = some r)
    {gos : List String} (hg : Functions.groups.lookup r.group = some gos) : f.groupOptions = gos := by
  simp [AggFn.groupOptions, hr, hg]

/-- An aggregate's value list in an absorbed option's scope is an issue the
reference reports on one of its groups. -/
theorem Measure.issue_of_scope {os : List String} {m : Measure} (hab : m.issueAbsorbs os = true)
    {s grp : Relation} (hp : s.Perm grp) (h : InScope os (.agg m.fn) (m.inputs s) m.sumDigits) :
    (m.fn = .sum ∧ m.sumOk (intSum (m.inputs grp)) = false) ∨
      m.fn.makesNan (m.inputs grp) = true := by
  obtain ⟨r, hr, gos, hg, o, ho, hoos, hs⟩ := h
  have hab' := List.all_eq_true.mp hab o (by rw [AggFn.groupOptions_eq hr hg]; exact ho)
  have hin : os.contains o = true := List.contains_iff_mem.mpr hoos
  simp only [hin, Bool.not_true, Bool.false_or, Bool.or_eq_true, Bool.and_eq_true, beq_iff_eq] at hab'
  have hperm := Measure.inputs_perm m hp
  rcases hab' with ⟨rfl, hf⟩ | ⟨rfl, hsum⟩
  · right
    simp only [optionScope, Bool.and_eq_true] at hs
    have hn := hs.2
    rw [AggFn.nanCase_perm hf hperm] at hn
    cases hm : m.fn <;> simp only [hm, Bool.false_eq_true] at hf <;> simpa [AggFn.makesNan, hm] using hn
  · left
    refine ⟨hsum, ?_⟩
    rw [hsum, optionScope_sum] at hs
    simpa [intSum_perm hperm] using hs

/-- **A1's mapping** (ruling 309, S2 and S3): a call or aggregate of an
absorbable plan in the scope of an issue option is an issue `Rel.HasIssueAll`
reports, on every order. -/
theorem Rel.hasIssueAll_of_hitsAll {cat : Catalog} {os : List String}
    (hos : ∀ o ∈ os, o ∈ issueOptions) :
    ∀ (u : Bool) {r : Rel}, r.closedB = true → r.looseSub = true → r.distinctFree = true →
      r.issueAbsorbs os = true → r.HitsAll cat (InScope os) → ∃ p, r.HasIssueAll cat u p
  | _, .read _, _, _, _, _, h | _, .values _ _, _, _, _, _, h => h.elim
  | _, .distinct _, _, _, hd, _, _ => by simp [Rel.distinctFree] at hd
  | _, .unnest _ _, _, hl, _, _, _ => by simp [Rel.looseSub] at hl
  | _, .filter r c, hc, hl, hd, hab, h => by
    rcases h with h | ⟨i, hi, row, hrow, hh⟩
    · obtain ⟨p, hp⟩ := hasIssueAll_of_hitsAll hos true (r := r) hc hl hd hab h
      exact ⟨p, .inl hp⟩
    · obtain ⟨i', hi', hsub⟩ := Rel.orderAllowed_loose_sub (r := r) hl hd
        (Rel.allowed_orderAllowed (r := r) hc hi)
      obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      exact ⟨p, .inr (.inl ⟨i', hi', row, hsub row hrow, hp⟩)⟩
  | u, .project r es, hc, hl, hd, hab, h => by
    rcases h with h | ⟨i, hi, row, hrow, e, he, hh⟩
    · obtain ⟨p, hp⟩ := hasIssueAll_of_hitsAll hos u (r := r) hc hl hd hab h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      have ho := Rel.allowed_orderAllowed (r := r) hc hi
      cases u
      · exact ⟨p, .inr (.inl ⟨i, ho, row, hrow, e, he, hp⟩)⟩
      · obtain ⟨i', hi', hsub⟩ := Rel.orderAllowed_loose_sub (r := r) hl hd ho
        exact ⟨p, .inr (.inl ⟨i', hi', row, hsub row hrow, e, he, hp⟩)⟩
  | u, .emit r _, hc, hl, hd, hab, h | u, .fetch r _ _, hc, hl, hd, hab, h
  | u, .orderBy r _, hc, hl, hd, hab, h =>
    hasIssueAll_of_hitsAll hos u (r := r) hc hl hd hab h
  | u, .cross a b, hc, hl, hd, hab, h | u, .unionAll a b, hc, hl, hd, hab, h => by
    simp only [Rel.closedB, Rel.looseSub, Rel.distinctFree, Rel.issueAbsorbs, Bool.and_eq_true]
      at hc hl hd hab
    rcases h with h | h
    · obtain ⟨p, hp⟩ := hasIssueAll_of_hitsAll hos u (r := a) hc.1 hl.1 hd.1 hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := hasIssueAll_of_hitsAll hos u (r := b) hc.2 hl.2 hd.2 hab.2 h
      exact ⟨p, .inr hp⟩
  | _, .join a b _ on, hc, hl, hd, hab, h
  | _, .semi a b _ on, hc, hl, hd, hab, h => by
    simp only [Rel.closedB, Rel.looseSub, Rel.distinctFree, Rel.issueAbsorbs, Bool.and_eq_true]
      at hc hl hd hab
    rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
    · obtain ⟨p, hp⟩ := hasIssueAll_of_hitsAll hos true (r := a) hc.1 hl.1 hd.1 hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := hasIssueAll_of_hitsAll hos true (r := b) hc.2 hl.2 hd.2 hab.2 h
      exact ⟨p, .inr (.inl hp)⟩
    · obtain ⟨x', hx', hxs⟩ := Rel.orderAllowed_loose_sub hl.1 hd.1 (Rel.allowed_orderAllowed hc.1 hx)
      obtain ⟨y', hy', hys⟩ := Rel.orderAllowed_loose_sub hl.2 hd.2 (Rel.allowed_orderAllowed hc.2 hy)
      obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      exact ⟨p, .inr (.inr (.inl ⟨x', hx', y', hy', xr, hxs xr hxr, yr, hys yr hyr, hp⟩))⟩
  | u, .window r _ _ fns, hc, hl, hd, hab, h => by
    simp only [Rel.issueAbsorbs, Bool.and_eq_true, List.all_eq_true] at hab
    rcases h with h | ⟨i, hi, hw⟩
    · obtain ⟨p, hp⟩ := hasIssueAll_of_hitsAll hos u (r := r) hc hl hd hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨m, ms, fr, hm, f, hf, s, hs, hh⟩ := hw
      have ho := Rel.allowed_orderAllowed (r := r) hc hi
      rcases Measure.issue_of_scope (hab.2 m (List.mem_filterMap.mpr ⟨_, hm, rfl⟩)) hs hh with
        ⟨hsum, hok⟩ | hn
      · exact ⟨_, .inr ⟨i, ho, m, ms, fr, hm, f, hf, .inl ⟨hsum, rfl, hok⟩⟩⟩
      · exact ⟨_, .inr ⟨i, ho, m, ms, fr, hm, f, hf, .inr (.inl ⟨rfl, hn⟩)⟩⟩
  | u, .aggregate r gs ms, hc, hl, hd, hab, h => by
    simp only [Rel.closedB, Rel.issueAbsorbs, Bool.and_eq_true, List.all_eq_true] at hc hab
    rcases h with h | ⟨i, hi, ⟨row, hrow, e, he, hh⟩ | ⟨m, hm, s, ⟨grp, hgrp, hp⟩, hh⟩⟩
    · obtain ⟨p, hp⟩ := hasIssueAll_of_hitsAll hos u (r := r) hc.1 hl hd hab.1 h
      exact ⟨p, .inl hp⟩
    · obtain ⟨p, hp⟩ := Expr.issues_of_hits hos hh
      have ho := Rel.allowed_orderAllowed hc.1 hi
      cases u
      · exact ⟨p, .inr (.inl ⟨i, ho, row, hrow, e, he, hp⟩)⟩
      · obtain ⟨i', hi', hsub⟩ := Rel.orderAllowed_loose_sub (r := r) hl hd ho
        exact ⟨p, .inr (.inl ⟨i', hi', row, hsub row hrow, e, he, hp⟩)⟩
    · have ho := Rel.allowed_orderAllowed hc.1 hi
      rcases Measure.issue_of_scope (hab.2 m hm) hp hh with ⟨hs, hok⟩ | hn
      · exact ⟨_, .inr (.inr (.inl ⟨i, ho, .inl ⟨m, hm, hs, rfl, grp, hgrp, hok⟩⟩))⟩
      · exact ⟨_, .inr (.inr (.inl ⟨i, ho, .inr (.inl ⟨m, hm, rfl, grp, hgrp, hn⟩)⟩))⟩

/-- **A1** (ruling 309): where the issue analysis reports no issue of the plan with its reads
capped, no call of an absorbable plan is in an issue option's scope on any reference result over
tables within the caps. -/
theorem Rel.not_hitsAll_of_noIssues {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {os : List String} (hos : ∀ o ∈ os, o ∈ issueOptions) {r : Rel} (hwf : r.WF cat)
    (hsm : r.SmallAll cat) (hc : r.closedB = true) (hl : r.looseSub = true)
    (hd : r.distinctFree = true) (hab : r.issueAbsorbs os = true)
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (hm : (r.capReads caps).mayIssues cat A F T false = []) :
    ¬r.HitsAll cat (InScope os) := fun h => by
  obtain ⟨p, hp⟩ := Rel.hasIssueAll_of_hitsAll hos false hc hl hd hab h
  have := Rel.mayIssues_sound_all hcat hA hF hT (Rel.capReads_wf hwf)
    (Rel.capReads_smallAll hcaps hsm) p (Rel.hasIssueAll_capReads hcaps hp)
  rw [hm] at this; exact absurd this (List.not_mem_nil)

/-! ## A2: options only doubles read, in a plan without doubles

`Rel.not_hitsAll_of_doubleSite` (`DoubleSites.lean`) is the basis, by sites. -/

/-- **A2** (ruling 309, S4), for a plan without doubles: it calls nothing in a double
option's scope, on any reference result of its inputs. -/
theorem Rel.not_hitsAll_of_noDouble {cat : Catalog} {tk : String → List Kind} (hcat : cat.WF)
    (hk : cat.HasKinds tk) {os : List String} (hos : ∀ o ∈ os, o ∈ doubleOptions) {r : Rel}
    (hwf : r.WF cat) (hd : r.mayDouble cat tk = false) : ¬r.HitsAll cat (InScope os) :=
  Rel.not_hitsAll_of_doubleSite hcat hk hos hwf fun o _ => Rel.doubleSite_of_mayDouble o hwf hd

/-! ## No list: the option only lists read, in a plan without lists (ruling 310 (1)) -/

/-- A call without lists is in no list option's scope. -/
theorem InScope.false_of_noList {os : List String} (hos : ∀ o ∈ os, o ∈ listOptions)
    {c : Ctor} {args : List Value} (ha : ∀ v ∈ args, v.mayList = false) {q : Option Nat} :
    ¬InScope os c args q := by
  rintro ⟨_, -, _, -, o, -, ho, hs⟩
  rw [listOptions_scope (hos o ho) ha] at hs
  exact Bool.false_ne_true hs

/-- On a row without lists, an expression without lists calls nothing in a
list option's scope. -/
theorem Expr.not_hits_of_noList {os : List String} (hos : ∀ o ∈ os, o ∈ listOptions) :
    ∀ {e : Expr}, e.mayList = false → ∀ {row : Row}, (∀ v ∈ row, v.mayList = false) →
      ¬e.Hits (InScope os) row
  | .lit _, _, _, _, h | .field _, _, _, _, h => h.elim
  | .un _ a, he, row, hr, h => by
    simp only [Expr.mayList, Bool.or_eq_false_iff] at he
    rcases h with h | h
    · exact not_hits_of_noList hos he.2 hr h
    · refine InScope.false_of_noList hos (fun v hv => ?_) h
      rw [List.mem_singleton.mp hv]; exact Expr.eval_mayList he.2 hr
  | .bin _ a b, he, row, hr, h => by
    simp only [Expr.mayList, Bool.or_eq_false_iff] at he
    rcases h with h | h | h
    · exact not_hits_of_noList hos he.1.2 hr h
    · exact not_hits_of_noList hos he.2 hr h
    · refine InScope.false_of_noList hos (fun v hv => ?_) h
      simp only [List.mem_cons, List.not_mem_nil, or_false] at hv
      rcases hv with rfl | rfl
      · exact Expr.eval_mayList he.1.2 hr
      · exact Expr.eval_mayList he.2 hr
  | .ifThen c t e, he, row, hr, h => by
    simp only [Expr.mayList, Bool.or_eq_false_iff] at he
    simp only [Expr.Hits] at h
    rcases h with h | h
    · exact not_hits_of_noList hos he.1.1 hr h
    · split at h
      · exact not_hits_of_noList hos he.1.2 hr h
      · exact not_hits_of_noList hos he.2 hr h
  | .hof _ _ _, he, _, _, _ => by simp [Expr.mayList] at he

/-- **No list** (ruling 310 (1)): a plan without lists or structs calls nothing
in a list option's scope, on any reference result of its inputs. -/
theorem Rel.not_hitsAll_of_noList {cat : Catalog} {tk : String → List Kind} (hcat : cat.WF)
    (hk : cat.HasKinds tk) {os : List String} (hos : ∀ o ∈ os, o ∈ listOptions) :
    ∀ {r : Rel}, r.mayList cat tk = false → ¬r.HitsAll cat (InScope os)
  | .read _, _, h | .values _ _, _, h => h.elim
  | .filter r c, hd, h => by
    simp only [Rel.mayList, Bool.or_eq_false_iff] at hd
    rcases h with h | ⟨i, hi, row, hrow, hh⟩
    · exact not_hitsAll_of_noList hcat hk hos hd.1 h
    · exact Expr.not_hits_of_noList hos hd.2 (Rel.noLists_of_allowed hcat hk hd.1 hi row hrow) hh
  | .project r es, hd, h => by
    simp only [Rel.mayList, Bool.or_eq_false_iff, List.any_eq_false] at hd
    rcases h with h | ⟨i, hi, row, hrow, e, he, hh⟩
    · exact not_hitsAll_of_noList hcat hk hos hd.1 h
    · exact Expr.not_hits_of_noList hos (by simpa using hd.2 e he)
        (Rel.noLists_of_allowed hcat hk hd.1 hi row hrow) hh
  | .emit r _, hd, h | .fetch r _ _, hd, h | .orderBy r _, hd, h | .distinct r, hd, h
  | .unnest r _, hd, h => not_hitsAll_of_noList hcat hk hos (r := r) hd h
  | .cross a b, hd, h | .unionAll a b, hd, h => by
    simp only [Rel.mayList, Bool.or_eq_false_iff] at hd
    rcases h with h | h
    · exact not_hitsAll_of_noList hcat hk hos hd.1 h
    · exact not_hitsAll_of_noList hcat hk hos hd.2 h
  | .join a b _ on, hd, h | .semi a b _ on, hd, h => by
    simp only [Rel.mayList, Bool.or_eq_false_iff] at hd
    rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
    · exact not_hitsAll_of_noList hcat hk hos hd.1.1 h
    · exact not_hitsAll_of_noList hcat hk hos hd.1.2 h
    · exact Expr.not_hits_of_noList hos hd.2 (NoLists.append_row
        (Rel.noLists_of_allowed hcat hk hd.1.1 hx xr hxr)
        (Rel.noLists_of_allowed hcat hk hd.1.2 hy yr hyr)) hh
  | .window r _ _ fns, hd, h => by
    simp only [Rel.mayList, Bool.or_eq_false_iff, List.any_eq_false] at hd
    rcases h with h | ⟨i, hi, hw⟩
    · exact not_hitsAll_of_noList hcat hk hos hd.1 h
    · obtain ⟨m, hm, s, hs, hh⟩ := hw.rows
      simp only [WinFn.aggs, List.mem_filterMap] at hm
      obtain ⟨f, hf, hfm⟩ := hm
      cases f <;> simp only [reduceCtorEq, Option.some.injEq] at hfm
      subst hfm
      have hmd := hd.2 _ hf
      simp only [WinFn.mayList, Measure.mayList, Bool.or_eq_false_iff, Bool.not_eq_true] at hmd
      exact InScope.false_of_noList hos (Measure.inputs_mayList hmd.1.2
        ((Rel.noLists_of_allowed hcat hk hd.1 hi).sub hs.1)) hh
  | .aggregate r gs ms, hd, h => by
    simp only [Rel.mayList, Bool.or_eq_false_iff, List.any_eq_false] at hd
    rcases h with h | ⟨i, hi, ⟨row, hrow, e, he, hh⟩ | ⟨m, hm, s, ⟨grp, hgrp, hp⟩, hh⟩⟩
    · exact not_hitsAll_of_noList hcat hk hos hd.1.1 h
    · have hrow' := Rel.noLists_of_allowed hcat hk hd.1.1 hi row hrow
      rcases List.mem_append.mp he with he | he
      · exact Expr.not_hits_of_noList hos (by simpa using hd.1.2 e he) hrow' hh
      · obtain ⟨m, hm, he⟩ := List.mem_flatMap.mp he
        have hmd := hd.2 m hm
        simp only [Measure.mayList, Bool.or_eq_false_iff, Bool.not_eq_true] at hmd
        simp only [Measure.exprs, List.mem_append, List.mem_cons, List.mem_map] at he
        rcases he with (rfl | he) | ⟨k, -, rfl⟩
        · exact Expr.not_hits_of_noList hos hmd.1.2 hrow' hh
        · cases hf : m.filter with
          | none => simp [hf] at he
          | some c =>
            simp only [hf, Option.toList_some, List.mem_singleton] at he
            subst he
            exact Expr.not_hits_of_noList hos (by simpa [hf] using hmd.2) hrow' hh
        · exact hh.elim
    · have hmd := hd.2 m hm
      simp only [Measure.mayList, Bool.or_eq_false_iff, Bool.not_eq_true] at hmd
      exact InScope.false_of_noList hos (Measure.inputs_mayList hmd.1.2
        ((Rel.noLists_of_allowed hcat hk hd.1.1 hi).sub fun row hrow =>
          mem_of_mem_aggGroups hgrp (hp.mem_iff.mp hrow))) hh

/-! ### By sites (#6467)

`Rel.mayList` asks of the whole plan. A plan may hold a list, or a column of a type nobody reads
(`Kind.opaque`), and still give none to a call that orders its arguments: `MAX` of a date beside it.
`Rel.listSite` asks at those calls only, by the proved kinds (`Rel.allowed_kinds`). Neither test
covers the other: a `SUM`'s column has no kind there, and it is no list. -/

/-- Does a call of `c` read an option on lists? -/
def Functions.Ctor.readsLists (c : Ctor) : Bool := (ctorReads c).any (·.2.1 ∈ listOptions)

/-- A call in the scope of an option on lists reads one, and one of its arguments may be a list. -/
theorem InScope.of_lists {os : List String} (hos : ∀ o ∈ os, o ∈ listOptions) {c : Ctor}
    {args : List Value} {q : Option Nat} (h : InScope os c args q) :
    c.readsLists = true ∧ ∃ v ∈ args, v.mayList = true := by
  refine ⟨?_, ?_⟩
  · obtain ⟨r, hr, gos, hg, o, hm, ho, hs⟩ := h
    simp only [Functions.Ctor.readsLists, ctorReads, hr, hg, Option.getD_some, List.any_eq_true]
    exact ⟨(r.group, o, c.asks o), List.mem_map.mpr
      ⟨o, List.mem_filter.mpr ⟨hm, optionApplies_of_scope hs⟩, rfl⟩, by simpa using hos o ho⟩
  · by_cases ha : ∃ v ∈ args, v.mayList = true
    · exact ha
    · exact absurd h (InScope.false_of_noList hos fun v hv => by
        cases hl : v.mayList with
        | false => rfl
        | true => exact absurd ⟨v, hv, hl⟩ ha)

/-- An expression that calls nothing reading an option on lists is in the scope of none. No scalar
function reads one today, so its arguments aren't looked at. -/
theorem Expr.not_hits_of_readsLists {os : List String} (hos : ∀ o ∈ os, o ∈ listOptions) :
    ∀ {e : Expr}, e.ctors.any (·.readsLists) = false → ∀ {row : Row}, ¬e.Hits (InScope os) row
  | .lit _, _, _, h | .field _, _, _, h => h.elim
  | .un f a, he, row, h => by
    simp only [Expr.ctors, List.any_cons, Bool.or_eq_false_iff] at he
    rcases h with h | h
    · exact not_hits_of_readsLists hos he.2 h
    · simp [(InScope.of_lists hos h).1] at he
  | .bin f a b, he, row, h => by
    simp only [Expr.ctors, List.any_cons, List.any_append, Bool.or_eq_false_iff] at he
    rcases h with h | h | h
    · exact not_hits_of_readsLists hos he.2.1 h
    · exact not_hits_of_readsLists hos he.2.2 h
    · simp [(InScope.of_lists hos h).1] at he
  | .ifThen c t e, he, row, h => by
    simp only [Expr.ctors, List.any_append, Bool.or_eq_false_iff] at he
    simp only [Expr.Hits] at h
    rcases h with h | h
    · exact not_hits_of_readsLists hos he.1.1 h
    · split at h
      · exact not_hits_of_readsLists hos he.1.2 h
      · exact not_hits_of_readsLists hos he.2 h
  | .hof _ l b, he, row, h => by
    simp only [Expr.ctors, List.any_append, Bool.or_eq_false_iff] at he
    rcases h with h | ⟨x, -, h⟩
    · exact not_hits_of_readsLists hos he.1 h
    · exact not_hits_of_readsLists hos he.2 h

/-- The kinds of `r`'s columns, none where it is not well-kinded: each then counts as unknown. -/
def Rel.kindsOf (cat : Catalog) (tk : String → List Kind) (r : Rel) : List Kind :=
  (r.inferKinds cat tk).getD []

/-- Does the measure, over `r`'s rows, read an option on lists at an argument that may be one? -/
def Measure.listSite (cat : Catalog) (tk : String → List Kind) (r : Rel) (m : Measure) : Bool :=
  (Ctor.agg m.fn).readsLists && (m.arg.columnKind (r.kindsOf cat tk)).mayList

/-- **Does a call of `r` that reads an option on lists take an argument that may be one?** The
tables' kinds are `tk`, as for `Rel.mayList`. -/
def Rel.listSite (cat : Catalog) (tk : String → List Kind) : Rel → Bool
  | .read _ | .values _ _ => false
  | .filter r c => r.listSite cat tk || c.ctors.any (·.readsLists)
  | .project r es => r.listSite cat tk || es.any (·.ctors.any (·.readsLists))
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => r.listSite cat tk
  | .cross a b | .unionAll a b => a.listSite cat tk || b.listSite cat tk
  | .join a b _ on | .semi a b _ on =>
    a.listSite cat tk || b.listSite cat tk || on.ctors.any (·.readsLists)
  | .window r _ _ fns => r.listSite cat tk || (WinFn.aggs fns).any (·.listSite cat tk r)
  | .aggregate r gs ms => r.listSite cat tk ||
      (gs ++ ms.flatMap Measure.exprs).any (·.ctors.any (·.readsLists)) ||
      ms.any (·.listSite cat tk r)

/-- Every row the reference allows for `r` has `Rel.kindsOf`'s kinds. -/
theorem Rel.allowed_kindsOf {cat : Catalog} {tk : String → List Kind} (hcat : cat.WF)
    (hk : cat.HasKinds tk) {r : Rel} (hwf : r.WF cat) {out : Relation} (h : r.Allowed cat out) :
    ∀ row ∈ out, Row.HasKinds (r.kindsOf cat tk) row := fun row hrow => by
  unfold Rel.kindsOf
  cases hi : r.inferKinds cat tk with
  | none => intro i; simp
  | some ks => exact Rel.allowed_kinds hcat hk hwf hi h row hrow

theorem Measure.not_inScope_of_listSite {os : List String} (hos : ∀ o ∈ os, o ∈ listOptions)
    {cat : Catalog} {tk : String → List Kind} (hcat : cat.WF) (hk : cat.HasKinds tk) {r : Rel}
    (hwf : r.WF cat) {m : Measure} (hm : m.listSite cat tk r = false) {i s : Relation}
    (hi : r.Allowed cat i) (hs : ∀ y ∈ s, y ∈ i) {q : Option Nat} :
    ¬InScope os (.agg m.fn) (m.inputs s) q := fun h => by
  obtain ⟨hr, v, hv, hl⟩ := InScope.of_lists hos h
  simp only [Measure.listSite, hr, Bool.true_and] at hm
  have := Value.mayList_of_hasKind (Measure.inputs_columnKind
    (fun row hrow => Rel.allowed_kindsOf hcat hk hwf hi row (hs row hrow)) m v hv) hm
  rw [hl] at this; exact absurd this (by decide)

/-- **No list, by sites**: where no call of `r` that reads an option on lists takes an argument that
may be one, none is in the option's scope, on any reference result of its inputs. -/
theorem Rel.not_hitsAll_of_listSite {cat : Catalog} {tk : String → List Kind} (hcat : cat.WF)
    (hk : cat.HasKinds tk) {os : List String} (hos : ∀ o ∈ os, o ∈ listOptions) :
    ∀ {r : Rel}, r.WF cat → r.listSite cat tk = false → ¬r.HitsAll cat (InScope os)
  | .read _, _, _, h | .values _ _, _, _, h => h.elim
  | .filter r c, hwf, hd, h => by
    simp only [Rel.listSite, Bool.or_eq_false_iff] at hd
    rcases h with h | ⟨_, _, _, _, hh⟩
    · exact not_hitsAll_of_listSite hcat hk hos (r := r) hwf.1 hd.1 h
    · exact Expr.not_hits_of_readsLists hos hd.2 hh
  | .project r es, hwf, hd, h => by
    simp only [Rel.listSite, Bool.or_eq_false_iff] at hd
    rcases h with h | ⟨_, _, _, _, e, he, hh⟩
    · exact not_hitsAll_of_listSite hcat hk hos (r := r) hwf.1 hd.1 h
    · exact Expr.not_hits_of_readsLists hos (by simpa using List.any_eq_false.mp hd.2 e he) hh
  | .emit r _, hwf, hd, h | .orderBy r _, hwf, hd, h | .unnest r _, hwf, hd, h =>
    not_hitsAll_of_listSite hcat hk hos (r := r) hwf.1 hd h
  | .fetch r _ _, hwf, hd, h | .distinct r, hwf, hd, h =>
    not_hitsAll_of_listSite hcat hk hos (r := r) hwf hd h
  | .cross a b, hwf, hd, h => by
    simp only [Rel.listSite, Bool.or_eq_false_iff] at hd
    exact h.elim (not_hitsAll_of_listSite hcat hk hos (r := a) hwf.1 hd.1)
      (not_hitsAll_of_listSite hcat hk hos (r := b) hwf.2 hd.2)
  | .unionAll a b, hwf, hd, h => by
    simp only [Rel.listSite, Bool.or_eq_false_iff] at hd
    exact h.elim (not_hitsAll_of_listSite hcat hk hos (r := a) hwf.1 hd.1)
      (not_hitsAll_of_listSite hcat hk hos (r := b) hwf.2.1 hd.2)
  | .join a b _ _, hwf, hd, h | .semi a b _ _, hwf, hd, h => by
    simp only [Rel.listSite, Bool.or_eq_false_iff] at hd
    rcases h with h | h | ⟨_, _, _, _, _, _, _, _, hh⟩
    · exact not_hitsAll_of_listSite hcat hk hos (r := a) hwf.1 hd.1.1 h
    · exact not_hitsAll_of_listSite hcat hk hos (r := b) hwf.2.1 hd.1.2 h
    · exact Expr.not_hits_of_readsLists hos hd.2 hh
  | .window r _ _ fns, hwf, hd, h => by
    simp only [Rel.listSite, Bool.or_eq_false_iff] at hd
    rcases h with h | ⟨i, hi, hw⟩
    · exact not_hitsAll_of_listSite hcat hk hos (r := r) hwf.1 hd.1 h
    · obtain ⟨m, hm, s, hs, hh⟩ := hw.rows
      exact Measure.not_inScope_of_listSite hos hcat hk hwf.1
        (by simpa using List.any_eq_false.mp hd.2 m hm) hi hs.1 hh
  | .aggregate r gs ms, hwf, hd, h => by
    simp only [Rel.listSite, Bool.or_eq_false_iff] at hd
    rcases h with h | ⟨i, hi, ⟨_, _, e, he, hh⟩ | ⟨m, hm, s, ⟨grp, hgrp, hp⟩, hh⟩⟩
    · exact not_hitsAll_of_listSite hcat hk hos (r := r) hwf.1 hd.1.1 h
    · exact Expr.not_hits_of_readsLists hos (by simpa using List.any_eq_false.mp hd.1.2 e he) hh
    · exact Measure.not_inScope_of_listSite hos hcat hk hwf.1
        (by simpa using List.any_eq_false.mp hd.2 m hm) hi
        (fun row hrow => mem_of_mem_aggGroups hgrp (hp.mem_iff.mp hrow)) hh

-- `MAX` of a date beside an opaque column or a list, as Snowflake's `CURRENT_DATE` is read (#6467),
-- alone, below a join and over a window. Still a site: `MAX` of the opaque column, of a list, of a
-- column of unknown kind and of one past the kinds.
#guard letI := Boxes.Ambient.none
  let site (ks : List Kind) (r : Rel) : Bool := r.listSite (fun _ => ⟨ks.length, []⟩) (fun _ => ks)
  let t : Rel := .read "t"
  let max (i : Nat) : List Rel := [.aggregate t [] [{ fn := .max, arg := .field i }],
    .window t [] [] [.agg { fn := .max, arg := .field i } [] .all]]
  let below (r : Rel) : List Rel := [r, .cross t r, .filter r (.bin .lt (.field 0) (.field 0))]
  [Kind.opaque, .list .int, .struct [.int], .other].all fun k =>
    ((max 1).flatMap below).all (!site [k, .date] ·) &&
      ((max 0 ++ max 2).flatMap below).all (site [k, .date])

-- **Neither test covers the other** (ruling 642). A `MAX` over a `SUM`, whose column has no kind,
-- keeps the basis by the whole plan's test and has none beside a list; a filter over VALUES has it
-- by both.
#guard letI := Boxes.Ambient.none
  let has (ks : List Kind) (r : Rel) : Bool :=
    !r.mayList (fun _ => ⟨ks.length, []⟩) (fun _ => ks) ||
      !r.listSite (fun _ => ⟨ks.length, []⟩) (fun _ => ks)
  let sum : Rel := .aggregate (.read "t") [] [{ fn := .sum, arg := .field 0 }]
  let maxSum : Rel := .aggregate sum [] [{ fn := .max, arg := .field 0 }]
  has [.int] maxSum && !has [.int, .list .int] maxSum &&
    has [] (.filter (.values 1 [[.int 1], [.null]]) (.bin .lt (.field 0) (.lit (.int 2))))

/-! ## (c): an empty group's aggregate, where no group is empty -/

/-- No function call is in the scope of `empty_group_aggregates`, an aggregate's. -/
theorem Expr.not_hits_emptyGroup {os : List String} (hos : ∀ o ∈ os, o = "empty_group_aggregates") :
    ∀ {e : Expr} {row : Row}, ¬e.Hits (InScope os) row
  | .lit _, _, h | .field _, _, h => h.elim
  | .un _ a, _, h => by
    rcases h with h | ⟨_, -, _, -, o, -, ho, hs⟩
    · exact not_hits_emptyGroup hos h
    · rw [hos o ho] at hs; simp [optionScope] at hs
  | .bin _ a b, _, h => by
    rcases h with h | h | ⟨_, -, _, -, o, -, ho, hs⟩
    · exact not_hits_emptyGroup hos h
    · exact not_hits_emptyGroup hos h
    · rw [hos o ho] at hs; simp [optionScope] at hs
  | .ifThen _ _ _, _, h => by
    simp only [Expr.Hits] at h
    rcases h with h | h
    · exact not_hits_emptyGroup hos h
    · split at h <;> exact not_hits_emptyGroup hos h
  | .hof _ _ _, _, h => by
    simp only [Expr.Hits] at h
    rcases h with h | ⟨_, -, h⟩
    · exact not_hits_emptyGroup hos h
    · exact not_hits_emptyGroup hos h

/-- (c)'s condition on a measure of rows `env` and `fs` describe (ruling 309): where its group has
`empty_group_aggregates`, its rows are some (`held`: a group's, or a frame's that holds its own
row), nothing filters them and the argument is never NULL, so it reads a value. -/
def Measure.nonEmptyAbsorbs (env : List AVal) (fs : List Fact) (held : Bool) (m : Measure) : Bool :=
  !m.fn.groupOptions.contains "empty_group_aggregates" ||
    (held && m.filter.isNone && !(m.arg.absD env fs).null)

#guard letI := Boxes.Ambient.none
  let m : Measure := { fn := .sum, arg := .lit (.int 1) }
  m.nonEmptyAbsorbs [] [] true && !m.nonEmptyAbsorbs [] [] false &&
    !{ m with arg := .lit .null }.nonEmptyAbsorbs [] [] true &&
    !{ m with filter := some (.lit (.bool false)) }.nonEmptyAbsorbs [] [] true

/-- Does (c) absorb `empty_group_aggregates` at `r`'s aggregates and window aggregates
(`Measure.nonEmptyAbsorbs`)? -/
def Rel.nonEmptyAbsorbs (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) : Rel → Bool
  | .read _ | .values _ _ => true
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ => r.nonEmptyAbsorbs cat A F T
  | .window r _ _ fns => r.nonEmptyAbsorbs cat A F T && fns.all fun
      | .agg m _ fr => m.nonEmptyAbsorbs (r.aeval cat A F T false) (r.facts cat F T) fr.holdsSelf
      | _ => true
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ =>
      a.nonEmptyAbsorbs cat A F T && b.nonEmptyAbsorbs cat A F T
  | .aggregate r gs ms => r.nonEmptyAbsorbs cat A F T &&
      ms.all (Measure.nonEmptyAbsorbs (r.aeval cat A F T false) (r.facts cat F T) !gs.isEmpty)

omit [Boxes.Ambient] in
theorem canonReps_ne_nil {α : Type} [DecidableEq α] {c : α → α} {le : α → α → Bool} {l : List α}
    (h : l ≠ []) : canonReps c le l ≠ [] := by
  obtain ⟨x, hx⟩ := List.exists_mem_of_ne_nil l h
  exact List.ne_nil_of_mem (classRep_mem_canonReps hx)

/-- A group of a grouped aggregate is not empty. -/
theorem aggGroups_ne_nil {gs : List Expr} {rows grp : Relation} (hg : gs.isEmpty = false)
    (h : grp ∈ aggGroups gs rows) : grp ≠ [] := by
  simp only [aggGroups, hg, Bool.false_eq_true, ↓reduceIte, List.mem_map] at h
  obtain ⟨k, hk, rfl⟩ := h
  obtain ⟨y, hy, rfl⟩ := List.mem_map.mp (canonReps_sub hk)
  exact List.ne_nil_of_mem (List.mem_filter.mpr ⟨hy, by simp⟩)

/-- A measure without a filter, whose argument is not NULL on its rows, reads a
value of each of them. -/
theorem Measure.inputs_ne_nil_of_notNull {m : Measure} (hf : m.filter = none) {rows : Relation}
    (hn : ∀ row ∈ rows, m.arg.eval row ≠ .null) (hr : rows ≠ []) : m.inputs rows ≠ [] := by
  obtain ⟨y, hy⟩ := List.exists_mem_of_ne_nil rows hr
  have hv : m.vals rows ≠ [] := by
    unfold Measure.vals Measure.kept
    rw [hf]
    exact List.ne_nil_of_mem (List.mem_filter.mpr ⟨List.mem_map_of_mem hy, by simpa using hn y hy⟩)
  rw [Measure.inputs_eq]
  split
  · exact canonReps_ne_nil hv
  · exact hv

/-- **(c) at one measure**: where it absorbs `empty_group_aggregates` on rows `env` and `fs`
describe, the measure is not in the option's scope on them, in any order. -/
theorem Measure.not_inScope_of_nonEmpty {os : List String}
    (hos : ∀ o ∈ os, o = "empty_group_aggregates") {env : List AVal} {fs : List Fact} {held : Bool}
    {m : Measure} (hab : m.nonEmptyAbsorbs env fs held = true) {rows s : Relation}
    (hne : held = true → rows ≠ []) (henv : ∀ row ∈ rows, EnvMem env row ∧ FactsHold fs row)
    (hp : s.Perm rows) : ¬InScope os (.agg m.fn) (m.inputs s) m.sumDigits := by
  rintro ⟨rw, hr, gos, hg, o, ho, hoos, hs⟩
  rw [hos o hoos] at ho hs
  simp only [Measure.nonEmptyAbsorbs, AggFn.groupOptions_eq hr hg, List.contains_iff_mem.mpr ho,
    Bool.not_true, Bool.false_or, Bool.and_eq_true, Bool.not_eq_true',
    Option.isNone_iff_eq_none] at hab
  obtain ⟨⟨hh, hf⟩, hnull⟩ := hab
  have hnn : ∀ row ∈ rows, m.arg.eval row ≠ .null := fun row hrow he => by
    have hmem := Expr.absD_sound (henv row hrow).1 (henv row hrow).2 (KsHold.nil row) m.arg
    rw [he] at hmem
    simp [AVal.Mem, AVal.MemR, hnull] at hmem
  have hne' : m.inputs s ≠ [] := fun h0 => Measure.inputs_ne_nil_of_notNull hf hnn (hne hh)
    (List.Perm.eq_nil ((Measure.inputs_perm m hp).symm.trans (h0 ▸ .refl _)))
  simp [optionScope, List.isEmpty_iff, hne'] at hs

/-- **(c)** (ruling 309): where (c) absorbs `empty_group_aggregates`, no aggregate
of `r` is in its scope on any reference result of its inputs. -/
theorem Rel.not_hitsAll_of_nonEmpty {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {os : List String} (hos : ∀ o ∈ os, o = "empty_group_aggregates") :
    ∀ {r : Rel}, r.WF cat → r.closedB = true → r.nonEmptyAbsorbs cat A F T = true →
      ¬r.HitsAll cat (InScope os)
  | .read _, _, _, _, h | .values _ _, _, _, _, h => h.elim
  | .filter r _, hwf, hc, hn, h => by
    rcases h with h | ⟨_, -, _, -, hh⟩
    · exact not_hitsAll_of_nonEmpty hcat hA hF hT hos hwf.1 hc hn h
    · exact Expr.not_hits_emptyGroup hos hh
  | .project r _, hwf, hc, hn, h => by
    rcases h with h | ⟨_, -, _, -, _, -, hh⟩
    · exact not_hitsAll_of_nonEmpty hcat hA hF hT hos hwf.1 hc hn h
    · exact Expr.not_hits_emptyGroup hos hh
  | .emit r _, hwf, hc, hn, h | .orderBy r _, hwf, hc, hn, h =>
    not_hitsAll_of_nonEmpty hcat hA hF hT hos (r := r) hwf.1 hc hn h
  | .fetch r _ _, hwf, hc, hn, h | .distinct r, hwf, hc, hn, h =>
    not_hitsAll_of_nonEmpty hcat hA hF hT hos (r := r) hwf hc hn h
  | .unnest r _, hwf, hc, hn, h => not_hitsAll_of_nonEmpty hcat hA hF hT hos (r := r) hwf.1 hc hn h
  | .cross a b, hwf, hc, hn, h => by
    simp only [Rel.closedB, Rel.nonEmptyAbsorbs, Bool.and_eq_true] at hc hn
    rcases h with h | h
    · exact not_hitsAll_of_nonEmpty hcat hA hF hT hos hwf.1 hc.1 hn.1 h
    · exact not_hitsAll_of_nonEmpty hcat hA hF hT hos hwf.2 hc.2 hn.2 h
  | .unionAll a b, hwf, hc, hn, h => by
    simp only [Rel.closedB, Rel.nonEmptyAbsorbs, Bool.and_eq_true] at hc hn
    rcases h with h | h
    · exact not_hitsAll_of_nonEmpty hcat hA hF hT hos hwf.1 hc.1 hn.1 h
    · exact not_hitsAll_of_nonEmpty hcat hA hF hT hos hwf.2.1 hc.2 hn.2 h
  | .join a b _ _, hwf, hc, hn, h | .semi a b _ _, hwf, hc, hn, h => by
    simp only [Rel.closedB, Rel.nonEmptyAbsorbs, Bool.and_eq_true] at hc hn
    rcases h with h | h | ⟨_, _, -, -, _, -, _, -, hh⟩
    · exact not_hitsAll_of_nonEmpty hcat hA hF hT hos hwf.1 hc.1 hn.1 h
    · exact not_hitsAll_of_nonEmpty hcat hA hF hT hos hwf.2.1 hc.2 hn.2 h
    · exact Expr.not_hits_emptyGroup hos hh
  | .window r _ _ fns, hwf, hc, hn, h => by
    simp only [Rel.nonEmptyAbsorbs, Bool.and_eq_true, List.all_eq_true] at hn
    rcases h with h | ⟨i, hi, m, ms, fr, hm, f, hf, s, hp, hh⟩
    · exact not_hitsAll_of_nonEmpty hcat hA hF hT hos hwf.1 hc hn.1 h
    · exact Measure.not_inScope_of_nonEmpty hos (hn.2 _ hm) (fun hs => hf.ne_nil hs)
        (fun row hrow =>
          have hoa := Rel.allowed_orderAllowed (r := r) hc hi
          ⟨Rel.aeval_sound_allSz hcat hA hF hT (sz := false) hwf.1 (by simp) hoa row (hf.sub.1 row hrow),
            Rel.facts_sound_all hcat hF hT hwf.1 hoa row (hf.sub.1 row hrow)⟩) hp hh
  | .aggregate r gs ms, hwf, hc, hn, h => by
    simp only [Rel.closedB, Rel.nonEmptyAbsorbs, Bool.and_eq_true, List.all_eq_true] at hc hn
    rcases h with h | ⟨i, hi, ⟨_, -, _, -, hh⟩ | ⟨m, hm, s, ⟨grp, hgrp, hp⟩, hh⟩⟩
    · exact not_hitsAll_of_nonEmpty hcat hA hF hT hos hwf.1 hc.1 hn.1 h
    · exact Expr.not_hits_emptyGroup hos hh
    · exact Measure.not_inScope_of_nonEmpty hos (hn.2 m hm)
        (fun hg => aggGroups_ne_nil (by simpa using hg) hgrp)
        (fun row hrow =>
          have hoa := Rel.allowed_orderAllowed hc.1 hi
          ⟨Rel.aeval_sound_allSz hcat hA hF hT (sz := false) hwf.1 (by simp) hoa row
              (mem_of_mem_aggGroups hgrp hrow),
            Rel.facts_sound_all hcat hF hT hwf.1 hoa row (mem_of_mem_aggGroups hgrp hrow)⟩) hp hh

/-! ## Unreached options, together -/

/-- An expression that makes a call one of two properties covers makes one of the one or of the
other. -/
theorem Expr.hits_or {bad p p' : CallPred} (hb : ∀ {c args q}, bad c args q → p c args q ∨ p' c args q) :
    ∀ {e : Expr} {row : Row}, e.Hits bad row → e.Hits p row ∨ e.Hits p' row
  | .lit _, _, h | .field _, _, h => h.elim
  | .un f a, row, h => by
    rcases h with h | h
    · exact (hits_or hb h).imp .inl .inl
    · exact (hb h).imp .inr .inr
  | .bin f a b, row, h => by
    rcases h with h | h | h
    · exact (hits_or hb h).imp .inl .inl
    · exact (hits_or hb h).imp (.inr ∘ .inl) (.inr ∘ .inl)
    · exact (hb h).imp (.inr ∘ .inr) (.inr ∘ .inr)
  | .ifThen c t e, row, h => by
    simp only [Expr.Hits] at h ⊢
    rcases h with h | h
    · exact (hits_or hb h).imp .inl .inl
    · split at h
      · next hc => simp only [hc, ↓reduceIte]; exact (hits_or hb h).imp .inr .inr
      · next hc => simp only [hc, Bool.false_eq_true, ↓reduceIte]; exact (hits_or hb h).imp .inr .inr
  | .hof _ l b, row, h => by
    simp only [Expr.Hits] at h ⊢
    rcases h with h | ⟨x, hx, h⟩
    · exact (hits_or hb h).imp .inl .inl
    · exact (hits_or hb h).imp (fun h => .inr ⟨x, hx, h⟩) (fun h => .inr ⟨x, hx, h⟩)

/-- `Expr.hits_or` over a plan. -/
theorem Rel.hitsAllI_or {vt : ProfileTable} {cat : Catalog} {bad p p' : CallPred}
    (hb : ∀ {c args q}, bad c args q → p c args q ∨ p' c args q) :
    ∀ {r : Rel}, r.HitsAllI vt cat bad → r.HitsAllI vt cat p ∨ r.HitsAllI vt cat p'
  | .read _, h | .values _ _, h => h.elim
  | .filter r _, h => by
    rcases h with h | ⟨i, hi, row, hrow, hh⟩
    · exact (hitsAllI_or hb (r := r) h).imp .inl .inl
    · exact (Expr.hits_or hb hh).imp (fun hh => .inr ⟨i, hi, row, hrow, hh⟩)
        (fun hh => .inr ⟨i, hi, row, hrow, hh⟩)
  | .project r _, h => by
    rcases h with h | ⟨i, hi, row, hrow, e, he, hh⟩
    · exact (hitsAllI_or hb (r := r) h).imp .inl .inl
    · exact (Expr.hits_or hb hh).imp (fun hh => .inr ⟨i, hi, row, hrow, e, he, hh⟩)
        (fun hh => .inr ⟨i, hi, row, hrow, e, he, hh⟩)
  | .emit r _, h | .fetch r _ _, h | .orderBy r _, h | .distinct r, h | .unnest r _, h =>
    hitsAllI_or hb (r := r) h
  | .cross a b, h | .unionAll a b, h => by
    rcases h with h | h
    · exact (hitsAllI_or hb (r := a) h).imp .inl .inl
    · exact (hitsAllI_or hb (r := b) h).imp .inr .inr
  | .join a b _ _, h | .semi a b _ _, h => by
    rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
    · exact (hitsAllI_or hb (r := a) h).imp .inl .inl
    · exact (hitsAllI_or hb (r := b) h).imp (.inr ∘ .inl) (.inr ∘ .inl)
    · exact (Expr.hits_or hb hh).imp
        (fun hh => .inr (.inr ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩))
        (fun hh => .inr (.inr ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩))
  | .window r _ _ _, h => by
    rcases h with h | ⟨i, hi, m, ms, fr, hm, f, hf, s, hs, hh⟩
    · exact (hitsAllI_or hb (r := r) h).imp .inl .inl
    · exact (hb hh).imp (fun hh => .inr ⟨i, hi, m, ms, fr, hm, f, hf, s, hs, hh⟩)
        (fun hh => .inr ⟨i, hi, m, ms, fr, hm, f, hf, s, hs, hh⟩)
  | .aggregate r _ _, h => by
    rcases h with h | ⟨i, hi, ⟨row, hrow, e, he, hh⟩ | ⟨m, hm, s, hs, hh⟩⟩
    · exact (hitsAllI_or hb (r := r) h).imp .inl .inl
    · exact (Expr.hits_or hb hh).imp (fun hh => .inr ⟨i, hi, .inl ⟨row, hrow, e, he, hh⟩⟩)
        (fun hh => .inr ⟨i, hi, .inl ⟨row, hrow, e, he, hh⟩⟩)
    · exact (hb hh).imp (fun hh => .inr ⟨i, hi, .inr ⟨m, hm, s, hs, hh⟩⟩)
        (fun hh => .inr ⟨i, hi, .inr ⟨m, hm, s, hs, hh⟩⟩)

/-- A plan with no call in the scope of `os` has none that `u` moves there. -/
theorem Rel.not_hitsAllI_extra {vt : ProfileTable} {cat : Catalog} (u : ProfileTable)
    {os : List String} {r : Rel} (h : ¬r.HitsAllI vt cat (InScope os)) :
    ¬r.HitsAllI vt cat (ExtraIn u os) := fun hh =>
  h ((Rel.hitsAllI_or (fun hc => .inl hc.inScope) hh).elim id id)

theorem Rel.not_hitsAllI_append {vt : ProfileTable} {cat : Catalog} {u : ProfileTable}
    {os os' : List String} {r : Rel} (h1 : ¬r.HitsAllI vt cat (ExtraIn u os))
    (h2 : ¬r.HitsAllI vt cat (ExtraIn u os')) : ¬r.HitsAllI vt cat (ExtraIn u (os ++ os')) := fun h =>
  (Rel.hitsAllI_or (fun ⟨o, hoo, hx⟩ =>
    (List.mem_append.mp hoo).imp (fun ho => ⟨o, ho, hx⟩) (fun ho => ⟨o, ho, hx⟩)) h).elim h1 h2

theorem Rel.not_hitsAll_extra {cat : Catalog} (u : ProfileTable) {os : List String} {r : Rel}
    (h : ¬r.HitsAll cat (InScope os)) : ¬r.HitsAll cat (ExtraIn u os) :=
  mt (Rel.hitsAllI_reference r).mpr (Rel.not_hitsAllI_extra u (mt (Rel.hitsAllI_reference r).mp h))

theorem Rel.not_hitsAll_append {cat : Catalog} {u : ProfileTable} {os os' : List String} {r : Rel}
    (h1 : ¬r.HitsAll cat (ExtraIn u os)) (h2 : ¬r.HitsAll cat (ExtraIn u os')) :
    ¬r.HitsAll cat (ExtraIn u (os ++ os')) :=
  mt (Rel.hitsAllI_reference r).mpr <| Rel.not_hitsAllI_append
    (mt (Rel.hitsAllI_reference r).mp h1) (mt (Rel.hitsAllI_reference r).mp h2)

/-- No call is in the scope of no option. -/
theorem Expr.not_hits_nil : ∀ {e : Expr} {row : Row}, ¬e.Hits (InScope []) row
  | .lit _, _, h | .field _, _, h => h.elim
  | .un _ _, _, h => by
    rcases h with h | ⟨_, -, _, -, _, -, ho, -⟩
    · exact not_hits_nil h
    · exact List.not_mem_nil ho
  | .bin _ _ _, _, h => by
    rcases h with h | h | ⟨_, -, _, -, _, -, ho, -⟩
    · exact not_hits_nil h
    · exact not_hits_nil h
    · exact List.not_mem_nil ho
  | .ifThen _ _ _, _, h => by
    simp only [Expr.Hits] at h
    rcases h with h | h
    · exact not_hits_nil h
    · split at h <;> exact not_hits_nil h
  | .hof _ _ _, _, h => by
    simp only [Expr.Hits] at h
    rcases h with h | ⟨_, -, h⟩
    · exact not_hits_nil h
    · exact not_hits_nil h

theorem Rel.not_hitsAllI_nil {vt : ProfileTable} {cat : Catalog} : ∀ {r : Rel}, ¬r.HitsAllI vt cat (InScope [])
  | .read _, h | .values _ _, h => h.elim
  | .filter r _, h => by
    rcases h with h | ⟨_, -, _, -, hh⟩
    · exact not_hitsAllI_nil (r := r) h
    · exact Expr.not_hits_nil hh
  | .project r _, h => by
    rcases h with h | ⟨_, -, _, -, _, -, hh⟩
    · exact not_hitsAllI_nil (r := r) h
    · exact Expr.not_hits_nil hh
  | .emit r _, h | .fetch r _ _, h | .orderBy r _, h | .distinct r, h | .unnest r _, h =>
    not_hitsAllI_nil (r := r) h
  | .cross a b, h | .unionAll a b, h => by
    rcases h with h | h
    · exact not_hitsAllI_nil (r := a) h
    · exact not_hitsAllI_nil (r := b) h
  | .join a b _ _, h | .semi a b _ _, h => by
    rcases h with h | h | ⟨_, _, -, -, _, -, _, -, hh⟩
    · exact not_hitsAllI_nil (r := a) h
    · exact not_hitsAllI_nil (r := b) h
    · exact Expr.not_hits_nil hh
  | .window r _ _ _, h => by
    rcases h with h | ⟨_, -, _, _, _, -, _, -, _, -, ⟨_, -, _, -, _, -, ho, -⟩⟩
    · exact not_hitsAllI_nil (r := r) h
    · exact List.not_mem_nil ho
  | .aggregate r _ _, h => by
    rcases h with h | ⟨_, -, ⟨_, -, _, -, hh⟩ | ⟨_, -, _, -, ⟨_, -, _, -, _, -, ho, -⟩⟩⟩
    · exact not_hitsAllI_nil (r := r) h
    · exact Expr.not_hits_nil hh
    · exact List.not_mem_nil ho

theorem Rel.not_hitsAll_nil {cat : Catalog} {r : Rel} : ¬r.HitsAll cat (InScope []) :=
  mt (Rel.hitsAllI_reference r).mpr Rel.not_hitsAllI_nil

/-! ## Nonzero divisors and starts (ruling 458, D83) -/

/-- No call is moved at no option. -/
theorem Rel.not_hitsAllI_extra_nil {vt : ProfileTable} {cat : Catalog} {u : ProfileTable} {r : Rel} :
    ¬r.HitsAllI vt cat (ExtraIn u []) := Rel.not_hitsAllI_extra u Rel.not_hitsAllI_nil

/-- What holds at each option of `os` holds at them together. -/
theorem Rel.not_hitsAllI_each {vt : ProfileTable} {cat : Catalog} {u : ProfileTable} {r : Rel} :
    ∀ {os : List String}, (∀ o ∈ os, ¬r.HitsAllI vt cat (ExtraIn u [o])) →
      ¬r.HitsAllI vt cat (ExtraIn u os)
  | [], _ => Rel.not_hitsAllI_extra_nil
  | _ :: os, h => Rel.not_hitsAllI_append (os' := os) (h _ (.head _))
      (not_hitsAllI_each fun o ho => h o (.tail _ ho))

theorem Rel.mem_nonzeroAt {r : Rel} {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
    {T : WindowKeys} {u : ProfileTable} {os : List String} {o : String}
    (h : o ∈ r.nonzeroAt cat A F T u os) : o ∈ nonzeroOptions ∧ r.nonzeroSecond u o
      (Rel.showsNonzero o (fun r => r.checkWF cat && r.closedB) (·.aeval cat A F T false) (·.facts cat F T)) = true := by
  simpa only [Rel.nonzeroAt, List.mem_filter, Bool.and_eq_true, decide_eq_true_eq] using
    (List.mem_filter.mp h).2

/-- **Nonzero divisors and starts**, on the reference's results: no call that `u` moves has a zero
where the checker shows its second argument nonzero (`Rel.nonzeroAt`). -/
theorem Rel.not_hitsAll_of_nonzero {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {u : ProfileTable} {r : Rel} {os : List String}
    (h : ∀ o ∈ os, o ∈ nonzeroOptions ∧ r.nonzeroSecond u o
      (Rel.showsNonzero o (fun r => r.checkWF cat && r.closedB) (·.aeval cat A F T false) (·.facts cat F T)) = true) :
    ¬r.HitsAll cat (ExtraIn u os) :=
  mt (Rel.hitsAllI_reference r).mpr <| Rel.not_hitsAllI_each fun o ho =>
    Rel.not_hitsAllI_of_nonzeroSecond (h o ho).1 (fun {r i} hi row hrow =>
      Rel.showsNonzero_clear (h o ho).1 fun hw => by
        simp only [Bool.and_eq_true] at hw
        have hwf := Rel.checkWF_iff.mp hw.1
        have hoa := Rel.allowed_orderAllowed hw.2 ((Rel.allowedI_reference cat r i).mp hi)
        exact ⟨Rel.aeval_sound_allSz hcat hA hF hT (sz := false) hwf (by simp) hoa row hrow,
          Rel.facts_sound_all hcat hF hT hwf hoa row hrow⟩) (h o ho).2

/-! ## The decision -/

/-- The options `r` reads at which `u` allows a behaviour the reference does not, or refuses
the read (`ProfileTable.withinB`). -/
def Rel.untransferred (u : ProfileTable) (r : Rel) : List String :=
  ((r.reads.filter fun p => !u.withinB Profile.reference.table p).map (·.2.1)).eraseDups

/-- What `r`'s analyses give the absorbers: whether the issue analysis reports
none (A1), the options on doubles that no site of the plan reads on a double (A2), whether no aggregate group of an
empty-group option is empty ((c)), whether no list or struct occurs
(ruling 310 (1)) or meets a call that orders its arguments (`Rel.listSite`), and the options about
a zero divisor or start at which every call the engine's table moves has one that is shown nonzero
(ruling 458, D83). -/
structure Absorbers where
  issues : Bool
  noDouble : List String
  nonEmpty : Bool
  noList : Bool
  nonzero : List String

/-- The options on doubles that no site of `r` reads on a double (`Rel.doubleSite`), where `os` asks
for one. -/
def Rel.noDoubleOptions (r : Rel) (cat : Catalog) (tk : String → List Kind) (os : List String) :
    List String :=
  if os.any (· ∈ doubleOptions) then doubleOptions.filter fun o => !r.doubleSite cat tk o else []

omit [Boxes.Ambient] in
theorem Rel.mem_noDoubleOptions {r : Rel} {cat : Catalog} {tk : String → List Kind}
    {os : List String} {o : String} (h : o ∈ r.noDoubleOptions cat tk os) :
    o ∈ doubleOptions ∧ r.doubleSite cat tk o = false := by
  unfold Rel.noDoubleOptions at h
  split at h
  · simpa using List.mem_filter.mp h
  · simp at h

/-- Each absorber's analysis runs only where `os` holds an option it absorbs:
`&&` stops at the first `false`. The issue analysis reads the plan with its reads capped
(`Rel.capReads`), as the report's list of issues does, on tables within `caps`. -/
def Rel.absorbers (r : Rel) (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (tk : String → List Kind) (u : ProfileTable) (os : List String)
    (caps : String → Option Nat := fun _ => none) : Absorbers where
  issues := os.any (· ∈ issueOptions) && (r.capReads caps).mayIssues cat A F T false == [] &&
    r.closedB &&
    r.looseSub && r.distinctFree && r.issueAbsorbs (os.filter (· ∈ issueOptions))
  noDouble := r.noDoubleOptions cat tk os
  nonEmpty := os.contains "empty_group_aggregates" && r.closedB && r.nonEmptyAbsorbs cat A F T
  noList := os.any (· ∈ listOptions) && (!r.mayList cat tk || !r.listSite cat tk)
  nonzero := r.nonzeroAt cat A F T u os

/-- **Each option's basis** (ruling 309, S5): the absorber that leaves it
unreached, or `none` where none does. -/
def Absorbers.basis (a : Absorbers) (o : String) : Option String :=
  if a.issues && o ∈ issueOptions then some "unreached: issue"
  else if o ∈ a.noDouble then some "no double"
  else if a.nonEmpty && o == "empty_group_aggregates" then some "non-empty"
  else if a.noList && o ∈ listOptions then some "no list"
  else if o ∈ a.nonzero then some (if o == "zero_start" then "nonzero start" else "nonzero divisor")
  else none

/-- The options of `os` each absorber leaves unreached. -/
def Absorbers.byIssues (a : Absorbers) (os : List String) : List String :=
  if a.issues then os.filter (· ∈ issueOptions) else []

def Absorbers.byNoDouble (a : Absorbers) (os : List String) : List String :=
  os.filter (· ∈ a.noDouble)

def Absorbers.byNonEmpty (a : Absorbers) (os : List String) : List String :=
  if a.nonEmpty then os.filter (· == "empty_group_aggregates") else []

def Absorbers.byNoList (a : Absorbers) (os : List String) : List String :=
  if a.noList then os.filter (· ∈ listOptions) else []

def Absorbers.byNonzero (a : Absorbers) (os : List String) : List String :=
  os.filter (· ∈ a.nonzero)

omit [Boxes.Ambient] in
/-- An option keeps its basis where the nonzero absorber keeps it. -/
theorem Absorbers.basis_nonzero {a : Absorbers} {zs : List String} {o : String}
    (hz : o ∈ a.nonzero → o ∈ zs) (h : (a.basis o).isSome = true) :
    (({ a with nonzero := zs } : Absorbers).basis o).isSome = true := by
  simp only [Absorbers.basis] at h ⊢
  repeat' split
  all_goals first | rfl | simp_all

/-- The reset table keeps each option's basis: it gives no second argument an extra behaviour that
`u` does not. -/
theorem Rel.basis_refAt {r : Rel} {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
    {T : WindowKeys} {tk : String → List Kind} {u : ProfileTable} {X os : List String} {o : String}
    {caps : String → Option Nat} (h : ((r.absorbers cat A F T tk u os caps).basis o).isSome = true) :
    ((r.absorbers cat A F T tk (u.refAt X) os caps).basis o).isSome = true :=
  Absorbers.basis_nonzero (a := r.absorbers cat A F T tk u os caps) (fun ho => by
    simp only [Rel.absorbers, Rel.nonzeroAt, List.mem_filter, Bool.and_eq_true] at ho ⊢
    exact ⟨ho.1, ho.2.1, Rel.nonzeroSecond_mono (fun _ => extraAtB_of_refAt) ho.2.2⟩) h

/-- **The decision is sound, for the absorbers of any options `os`**: where
every option `r` reads that `u` moves off the reference is one of `os` with a
basis, or one of `extra`, issue options no call of `r` is in the scope of, the
engine's table allows only reference results. `extra` is the assumed issues'
(ruling 341, `ProfileReportAssumed.lean`). The absorbers are those of `os`, so
a table `u` that moves fewer options than the one the report decided on (the
reset table of ruling 384) is decided by the same verdicts. -/
theorem Rel.allowed_of_basisOn {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {tk : String → List Kind} (hk : cat.HasKinds tk) {u : ProfileTable} {r : Rel}
    (hwf : r.WF cat) (hsm : r.SmallAll cat) {extra : List String}
    (hext : ∀ o ∈ extra, o ∈ issueOptions) (hnX : ¬r.HitsAll cat (InScope extra)) {os : List String}
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (hb : ∀ o ∈ r.untransferred u,
      (o ∈ os ∧ ((r.absorbers cat A F T tk u os caps).basis o).isSome = true) ∨ o ∈ extra)
    {out : Relation} (h : r.AllowedP u cat out) : r.Allowed cat out := by
  let a := r.absorbers cat A F T tk u os caps
  let osI := a.byIssues os
  let osD := a.byNoDouble os
  let osE := a.byNonEmpty os
  let osL := a.byNoList os
  let osZ := a.byNonzero os
  have hD : ∀ o ∈ osD, o ∈ r.noDoubleOptions cat tk os := fun o ho => by
    have h : o ∈ a.noDouble := by simpa using (List.mem_filter.mp ho).2
    exact h
  have hZ : ∀ o ∈ osZ, o ∈ r.nonzeroAt cat A F T u os := fun o ho => by
    have h : o ∈ a.nonzero := by simpa using (List.mem_filter.mp ho).2
    exact h
  have hsub : ∀ o ∈ r.untransferred u, o ∈ osI ++ (osD ++ (osE ++ (osL ++ (osZ ++ extra)))) := fun o ho => by
    simp only [osI, osD, osE, osL, osZ, Absorbers.byIssues, Absorbers.byNoDouble,
      Absorbers.byNonEmpty, Absorbers.byNoList, Absorbers.byNonzero, List.mem_append]
    rcases hb o ho with ⟨hos, hs⟩ | hs
    · simp only [Absorbers.basis] at hs
      repeat' split at hs
      all_goals simp_all [a]
    · simp [hs]
  have hos : ScopedOnly (osI ++ (osD ++ (osE ++ (osL ++ (osZ ++ extra))))) := fun o ho => by
    simp only [osI, osD, osE, osL, osZ, Absorbers.byIssues, Absorbers.byNoDouble,
      Absorbers.byNonEmpty, Absorbers.byNoList, Absorbers.byNonzero, List.mem_append] at ho
    have key : o ∈ issueOptions ∨ o ∈ doubleOptions ∨ o = "empty_group_aggregates" ∨
        o ∈ listOptions ∨ o ∈ nonzeroOptions := by
      rcases ho with ho | ho | ho | ho | ho | ho
      · split at ho <;> simp_all
      · exact .inr (.inl (Rel.mem_noDoubleOptions (hD o ho)).1)
      · split at ho <;> simp_all
      · split at ho <;> simp_all
      · exact .inr (.inr (.inr (.inr (Rel.mem_nonzeroAt (hZ o ho)).1)))
      · exact .inl (hext o ho)
    rcases key with h | h | rfl | h | h <;>
      (try simp only [issueOptions, doubleOptions, listOptions, nonzeroOptions, List.mem_cons, List.not_mem_nil,
        or_false] at h) <;>
      (try rcases h with rfl | rfl | rfl | rfl | rfl | rfl) <;> decide
  have hl : ∀ p ∈ r.reads, p.2.1 ∉ osI ++ (osD ++ (osE ++ (osL ++ (osZ ++ extra)))) →
      u.LeAt Profile.reference.table p :=
    fun p hp hn => by
      by_cases hle : u.withinB Profile.reference.table p = true
      · exact ProfileTable.leAt_of_withinB hle
      · exact absurd (hsub _ (List.mem_eraseDups.mpr (List.mem_map.mpr
          ⟨p, List.mem_filter.mpr ⟨hp, by simpa using hle⟩, rfl⟩))) hn
  have hnI : ¬r.HitsAll cat (InScope osI) := by
    by_cases hi : a.issues = true
    · simp only [a, Rel.absorbers, Bool.and_eq_true, beq_iff_eq] at hi
      obtain ⟨⟨⟨⟨⟨hany, hm⟩, hc⟩, hl'⟩, hd⟩, hab⟩ := hi
      have hosI : osI = os.filter (· ∈ issueOptions) := by
        simp [osI, Absorbers.byIssues, a, Rel.absorbers, hany, hm, hc, hl', hd, hab]
      rw [hosI]
      exact Rel.not_hitsAll_of_noIssues hcat hA hF hT (fun o ho => by simpa using (List.mem_filter.mp ho).2)
        hwf hsm hc hl' hd hab hcaps hm
    · have : osI = [] := by simp [osI, Absorbers.byIssues, hi]
      rw [this]; exact Rel.not_hitsAll_nil
  have hnD : ¬r.HitsAll cat (InScope osD) :=
    Rel.not_hitsAll_of_doubleSite hcat hk (fun o ho => (Rel.mem_noDoubleOptions (hD o ho)).1) hwf
      fun o ho => (Rel.mem_noDoubleOptions (hD o ho)).2
  have hnE : ¬r.HitsAll cat (InScope osE) := by
    by_cases he : a.nonEmpty = true
    · have hosE : osE = os.filter (· == "empty_group_aggregates") := by
        simp only [osE, Absorbers.byNonEmpty, he, ↓reduceIte]
      simp only [a, Rel.absorbers, Bool.and_eq_true] at he
      rw [hosE]
      exact Rel.not_hitsAll_of_nonEmpty hcat hA hF hT
        (fun o ho => by simpa using (List.mem_filter.mp ho).2) hwf he.1.2 he.2
    · have : osE = [] := by simp [osE, Absorbers.byNonEmpty, he]
      rw [this]; exact Rel.not_hitsAll_nil
  have hnL : ¬r.HitsAll cat (InScope osL) := by
    by_cases hd : a.noList = true
    · have hosL : osL = os.filter (· ∈ listOptions) := by simp [osL, Absorbers.byNoList, hd]
      rw [hosL]
      have hosL' : ∀ o ∈ os.filter (· ∈ listOptions), o ∈ listOptions := fun o ho => by
        simpa using (List.mem_filter.mp ho).2
      simp only [a, Rel.absorbers, Bool.and_eq_true, Bool.or_eq_true, Bool.not_eq_true'] at hd
      exact hd.2.elim (Rel.not_hitsAll_of_noList hcat hk hosL')
        (Rel.not_hitsAll_of_listSite hcat hk hosL' hwf)
    · have : osL = [] := by simp [osL, Absorbers.byNoList, hd]
      rw [this]; exact Rel.not_hitsAll_nil
  have hnZ : ¬r.HitsAll cat (ExtraIn u osZ) :=
    Rel.not_hitsAll_of_nonzero hcat hA hF hT fun o ho => (Rel.mem_nonzeroAt (hZ o ho))
  exact Rel.allowed_of_unreached hos hl (Rel.not_hitsAll_append (Rel.not_hitsAll_extra u hnI) (Rel.not_hitsAll_append
    (Rel.not_hitsAll_extra u hnD) (Rel.not_hitsAll_append (Rel.not_hitsAll_extra u hnE) (Rel.not_hitsAll_append (Rel.not_hitsAll_extra u hnL)
      (Rel.not_hitsAll_append hnZ (Rel.not_hitsAll_extra u hnX)))))) h

/-- **The decision is sound, with more issue options unreached**: where every
option `r` reads that `u` moves off the reference has a basis or is one of
`extra`, issue options no call of `r` is in the scope of, the engine's table
allows only reference results. `extra` is the assumed issues' (ruling 341,
`ProfileReportAssumed.lean`); `Rel.allowed_of_basis` has none. -/
theorem Rel.allowed_of_basisWith {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {tk : String → List Kind} (hk : cat.HasKinds tk) {u : ProfileTable} {r : Rel}
    (hwf : r.WF cat) (hsm : r.SmallAll cat) {extra : List String}
    (hext : ∀ o ∈ extra, o ∈ issueOptions) (hnX : ¬r.HitsAll cat (InScope extra))
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (hb : (r.untransferred u).all (fun o =>
      ((r.absorbers cat A F T tk u (r.untransferred u) caps).basis o).isSome || extra.contains o) = true)
    {out : Relation} (h : r.AllowedP u cat out) : r.Allowed cat out :=
  Rel.allowed_of_basisOn hcat hA hF hT hk hwf hsm hext hnX hcaps (fun o ho => by
    have hs := List.all_eq_true.mp hb o ho
    simp only [Bool.or_eq_true, List.contains_iff_mem] at hs
    exact hs.imp (fun h => ⟨ho, h⟩) id) h

/-- **The decision is sound**: where every option `r` reads that `u` moves off the
reference has a basis, the engine's table allows only reference results. -/
theorem Rel.allowed_of_basis {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {tk : String → List Kind} (hk : cat.HasKinds tk) {u : ProfileTable} {r : Rel}
    (hwf : r.WF cat) (hsm : r.SmallAll cat)
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (hb : (r.untransferred u).all (fun o => ((r.absorbers cat A F T tk u (r.untransferred u) caps).basis o).isSome) = true)
    {out : Relation} (h : r.AllowedP u cat out) : r.Allowed cat out :=
  Rel.allowed_of_basisWith hcat hA hF hT hk hwf hsm (extra := []) (by simp) Rel.not_hitsAll_nil
    hcaps (by simpa using hb) h

/-! ## The contract under an engine's profile -/

/-- **The contract under an engine's own profile** (#2545, ruling 308's M2): on data
meeting the preconditions, the postconditions hold on every result the engine's
table `u` allows for the transformation `T`, where every option `T` reads that
`u` moves off the reference has a basis (`Rel.allowed_of_basis`).

Its hypotheses are `contract_sound_allowed`'s, which proves the same of every
result the reference allows, and three more: the tables' kinds `tk` (A2), the
issue analysis's inputs `A`, `F` and `T'` on the data (A1 and (c)), the size
hypothesis on every order (`Rel.SmallAll`, A1), and the decision `hb`. -/
theorem contract_sound_profile {cat : Catalog} (hcat : cat.WF) {S : String → List AVal}
    {pre : String → List Expr} {T : Rel} {es : List Expr} {mp : List Nat}
    (hS : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (S t) row)
    (hpre : ∀ t, ∀ row ∈ (cat t).rows, ∀ e ∈ pre t, (e.eval row).isTrue = true)
    (hT : T.WF cat) {q : Obs} {ctx : ObsCtx} (hq : q.rows = .multiset)
    (hsafe : T.FloatOpenSafe q ctx cat) {sh : Nat → Option Shift}
    (hsh : ∀ i s, sh i = some s → s.Sound q ctx i)
    (hrob : ∀ j ∈ mp, (postExpr (T.arity cat) es j).robustB q ctx sh = true)
    (hQ : (Rel.emit (.project T (es.map (·.narrow sh))) mp).WF cat) {W : WindowKeys}
    (hW : W.SoundAll cat)
    (hproved : ((Rel.emit (.project T (es.map (·.narrow sh))) mp).aeval cat
      (fun t => tableEnv (S t) (pre t)) (fun t => (pre t).flatMap Expr.factsOf) W).all
        AVal.certainlyTrue = true)
    {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T' : WindowKeys} (hT' : T'.SoundAll cat)
    {tk : String → List Kind} (hk : cat.HasKinds tk) (hsm : T.SmallAll cat) {u : ProfileTable}
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (hb : (T.untransferred u).all (fun o =>
      ((T.absorbers cat A F T' tk u (T.untransferred u) caps).basis o).isSome) = true)
    {t : Relation} (ht : T.AllowedP u cat t) :
    ∀ row ∈ (t.map fun row => row ++ es.map (·.eval row)).map (fun row => mp.map (row.getD · .null)),
      ∀ v ∈ row, v = .bool true :=
  contract_sound_allowed hcat hS hpre hT hq hsafe hsh hrob hQ hW hproved
    ⟨_, ⟨t, Rel.allowed_of_basis hcat hA hF hT' hk hT hsm hcaps hb ht, rfl⟩, rfl⟩

/-- **Keys under the engine's own profile**: a key the reference's analysis derives
is a key of every result the engine's table `u` allows for `r`, where every option
`r` reads that `u` moves off the reference has a basis and `r` has no open measure
(`Rel.closedB`, so every allowed result is one of an order). The analysis reads
`r` with its reads capped (`Rel.capReads`), on tables within the caps `hcaps`, as
`check_keys_sound` has it; without caps that is `r` itself. -/
theorem keys_sound_profile {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {T' : WindowKeys} (hT' : T'.SoundAll cat) {tk : String → List Kind} (hk : cat.HasKinds tk)
    {u : ProfileTable} {r : Rel} (hwf : r.WF cat) (hsm : r.SmallAll cat) (hc : r.closedB = true)
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (hb : (r.untransferred u).all (fun o =>
      ((r.absorbers cat A F T' tk u (r.untransferred u) caps).basis o).isSome) = true)
    {out : Relation} (h : r.AllowedP u cat out) :
    ∀ k ∈ (r.capReads caps).keys cat A F K, KeyOn k out :=
  fun k hkey => Rel.keys_sound_all hcat hA hF hK (Rel.capReads_wf hwf) k hkey
    (Rel.orderAllowed_capReads hcaps
      (Rel.allowed_orderAllowed hc (Rel.allowed_of_basis hcat hA hF hT' hk hwf hsm hcaps hb h)))

-- Without caps it is the statement over the keys of `r` itself (ruling 528).
example {cat : Catalog} (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {T' : WindowKeys} (hT' : T'.SoundAll cat) {tk : String → List Kind} (hk : cat.HasKinds tk)
    {u : ProfileTable} {r : Rel} (hwf : r.WF cat) (hsm : r.SmallAll cat) (hc : r.closedB = true)
    (hb : (r.untransferred u).all (fun o =>
      ((r.absorbers cat A F T' tk u (r.untransferred u)).basis o).isSome) = true)
    {out : Relation} (h : r.AllowedP u cat out) : ∀ k ∈ r.keys cat A F K, KeyOn k out := by
  have := keys_sound_profile hcat hA hF hK hT' hk hwf hsm hc (caps := fun _ => none)
    (by simp) hb h
  rwa [Rel.capReads_none] at this

/-! ## Per condition (ruling 384)

Where some options have no basis, the reset table `u.refAt X` takes the
reference's choices at them (`TaintReset.lean`). Each result `u` allows agrees
with one the reset allows on the columns `Rel.taint` leaves clean
(`Rel.taint_sim`), and the reset moves only options with a basis, so that one
is a result the reference allows (`Rel.allowed_of_basisOn`). A condition that
reads only clean columns keeps the reference's proof. -/

/-! ### The reference answers every read of a plan (ruling 517 F) -/

/-- The reference refuses no read of `l`. -/
abbrev Answered (l : List Read) : Prop := ∀ p ∈ l, Profile.reference.table.refuses p = false

omit [Boxes.Ambient] in
theorem Answered.append {l l' : List Read} (h : Answered l) (h' : Answered l') :
    Answered (l ++ l') := fun p hp => (List.mem_append.mp hp).elim (h p) (h' p)

omit [Boxes.Ambient] in
theorem Answered.flatMap {α : Type} {l : List α} {f : α → List Read}
    (h : ∀ x, Answered (f x)) : Answered (l.flatMap f) := fun p hp => by
  obtain ⟨x, -, hp⟩ := List.mem_flatMap.mp hp
  exact h x p hp

omit [Boxes.Ambient] in
theorem Answered.nil : Answered [] := fun _ h => absurd h List.not_mem_nil

omit [Boxes.Ambient] in
/-- The reference has an answer at every option of a function's group but
`time_interval_months`, which applies to no call (`optionApplies`). -/
theorem Functions.rows_answered : (Functions.all ++ Functions.casts).all (fun row =>
    ((Functions.groups.lookup row.group).getD []).all fun o => o == "time_interval_months" ||
      !Profile.reference.table.refuses (row.group, o, [])) = true := by
  decide +kernel

omit [Boxes.Ambient] in
theorem ctorReads_answered (c : Ctor) : Answered (ctorReads c) := by
  intro p hp
  unfold ctorReads at hp
  split at hp
  · rename_i r hr
    obtain ⟨o, ho, rfl⟩ := List.mem_map.mp hp
    obtain ⟨hmem, happ⟩ := List.mem_filter.mp ho
    by_cases ha : c.asks o = []
    · have hrow := List.all_eq_true.mp (List.all_eq_true.mp Functions.rows_answered r
        (List.mem_of_find?_eq_some hr)) o hmem
      simp only [Bool.or_eq_true, beq_iff_eq, Bool.not_eq_true'] at hrow
      rcases hrow with rfl | h
      · simp [optionApplies] at happ
      · rw [ha]; exact h
    · obtain ⟨rfl, ho'⟩ := Functions.Ctor.asks_ne_nil ha
      have hg : (Functions.rowOf (.bin .fdivIeee)).map (·.group) = some "fp.div" := by decide +kernel
      rw [hr, Option.map_some, Option.some.injEq] at hg
      rw [hg]
      simp only [List.mem_cons, List.not_mem_nil, or_false] at ho'
      rcases ho' with rfl | rfl | rfl | rfl <;> decide +kernel
  · simp at hp

omit [Boxes.Ambient] in
theorem Expr.reads_answered (e : Expr) : Answered e.reads := Answered.flatMap ctorReads_answered

omit [Boxes.Ambient] in
theorem AggFn.reads_answered (f : AggFn) : Answered f.reads := by
  refine (ctorReads_answered _).append ?_
  have h : Answered [("agg.fsum", "sum_order", []), ("agg.var", "stat_algo", []),
      ("agg.stat", "stat_algo", []), ("agg.quant", "quantile_interp", [])] := by decide +kernel
  intro p hp
  refine h p ?_
  clear h
  cases f with
  | quantile cont _ _ => cases cont <;> simp_all
  | _ => simp_all

omit [Boxes.Ambient] in
theorem sortReads_answered (keys : List SortKey) : Answered (sortReads keys) := by
  refine Answered.append (fun p hp => ?_) ?_
  · obtain ⟨k, -, rfl⟩ := List.mem_map.mp hp
    have h : ∀ ps ∈ [[], ["NULLS_FIRST"], ["NULLS_LAST"]],
        Profile.reference.table.refuses ("rel.sort", "null_order", ps) = false := by decide +kernel
    exact h _ k.nullPrefs_mem
  · split
    · have h : Answered [("rel.sort", "clustered", [])] := by decide +kernel
      exact h
    · exact Answered.nil

omit [Boxes.Ambient] in
theorem keyReads_answered : Answered keyReads := by decide +kernel

omit [Boxes.Ambient] in
theorem Measure.reads_answered (m : Measure) : Answered m.reads := by
  refine ((Expr.reads_answered _).append ?_).append ((AggFn.reads_answered _).append
    (Answered.append ?_ ?_))
  · cases m.filter with
    | none => exact Answered.nil
    | some c => exact Expr.reads_answered c
  · unfold Measure.sortReads
    split
    · exact sortReads_answered m.sort
    · exact Answered.nil
  · unfold Measure.valueReads
    split
    · exact keyReads_answered
    · exact Answered.nil

omit [Boxes.Ambient] in
theorem WinFn.reads_answered (f : WinFn) : Answered f.reads := by
  cases f with
  | agg m _ _ =>
    refine (Measure.reads_answered m).append ?_
    split
    · have h : Answered [("win.agg", "window_sum_algo", [])] := by decide +kernel
      exact h
    · exact Answered.nil
  | _ => exact Answered.nil

omit [Boxes.Ambient] in
/-- **The reference refuses no read of a plan.** -/
theorem Rel.reads_answered : ∀ r : Rel, Answered r.reads
  | .read _ | .values _ _ => Answered.nil
  | .filter r c => (Rel.reads_answered r).append (Expr.reads_answered c)
  | .project r _ => (Rel.reads_answered r).append (Answered.flatMap Expr.reads_answered)
  | .emit r _ | .fetch r _ _ | .unnest r _ => Rel.reads_answered r
  | .window r part sort fns => by
    simp only [Rel.reads, windowReads]
    refine (Rel.reads_answered r).append
      (((Answered.flatMap WinFn.reads_answered).append (sortReads_answered sort)).append ?_)
    split
    · exact Answered.nil
    · exact keyReads_answered
  | .distinct r => (Rel.reads_answered r).append keyReads_answered
  | .orderBy r keys => (Rel.reads_answered r).append (sortReads_answered keys)
  | .cross a b | .unionAll a b => (Rel.reads_answered a).append (Rel.reads_answered b)
  | .join a b _ on | .semi a b _ on =>
    (((Rel.reads_answered a).append (Rel.reads_answered b)).append
      (Expr.reads_answered on)).append keyReads_answered
  | .aggregate r gs ms => by
    simp only [Rel.reads]
    refine (((Rel.reads_answered r).append (Answered.flatMap Expr.reads_answered)).append
      (Answered.flatMap Measure.reads_answered)).append ?_
    split
    · exact Answered.nil
    · exact keyReads_answered

omit [Boxes.Ambient] in
/-- The reset moves off the reference only options outside `X` that `u` moves. -/
theorem Rel.untransferred_refAt {u : ProfileTable} {X : List String} {r : Rel} {o : String}
    (h : o ∈ r.untransferred (u.refAt X)) : o ∉ X ∧ o ∈ r.untransferred u := by
  obtain ⟨p, hpf, rfl⟩ := List.mem_map.mp (List.mem_eraseDups.mp h)
  obtain ⟨hp, hle⟩ := List.mem_filter.mp hpf
  have hle' : (u.refAt X).withinB Profile.reference.table p = false := by simpa using hle
  have hx : p.2.1 ∉ X := fun hm => by
    rw [ProfileTable.withinB_congr (ProfileTable.refAt_allows_of_mem hm _ _),
      ProfileTable.withinB_self (Rel.reads_answered r p hp)] at hle'
    exact Bool.noConfusion hle'
  rw [ProfileTable.withinB_congr (ProfileTable.refAt_allows_of_not_mem hx _ _)] at hle'
  exact ⟨hx, List.mem_eraseDups.mpr (List.mem_map.mpr
    ⟨p, List.mem_filter.mpr ⟨hp, by simp [hle']⟩, rfl⟩)⟩

/-- The options to reset for the options `X₀` without a basis: `X₀`, and each
tainted measure's interpreted options (`Rel.resetTotal` asks for them). Each
round adds one of the three options `aggInterpreted` or none. With `wraps`, each
`SUM` is a source too (`TaintSources.orSums`). -/
def Rel.resetOptions (r : Rel) (cat : Catalog) (u : ProfileTable) (X₀ : List String)
    (wraps : Bool := false) : List String :=
  let step (X : List String) : List String :=
    (X ++ (r.taintedMeasures ((TaintSources.ofReset u X).orSums wraps) cat).flatMap
      (·.fn.interp)).eraseDups
  step (step (step X₀))

/-- The decidable side of the reset (ruling 384 C3): the table allows every
sort key a NULL placement, and each tainted measure's interpreted options are
reset. `S` are the reset's sources, or more. -/
def Rel.resetTotal (r : Rel) (cat : Catalog) (u : ProfileTable) (X : List String)
    (S : TaintSources := .ofReset u X) : Bool :=
  u.nullsTotal && (r.taintedMeasures S cat).all fun m => m.fn.interp.all X.contains

/-- **Each result the engine's table allows, but for the values the sources `S`
taint, agrees with one the reference allows** on the columns `S` leaves clean
(ruling 384 S1; ruling 631, amendment D), where `S` has the sources of the reset
`X`, every option `r` reads that `u` moves off the reference is in `X` or has a
basis, the reset is total (`Rel.resetTotal`), and its taint leaves the rows
clean. -/
theorem Rel.allowed_of_open {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {tk : String → List Kind} (hk : cat.HasKinds tk) {u : ProfileTable} {r : Rel}
    (hwf : r.WF cat) (hsm : r.SmallAll cat) {X : List String}
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (hb : ∀ o ∈ r.untransferred u,
      o ∈ X ∨ ((r.absorbers cat A F T tk u (r.untransferred u) caps).basis o).isSome = true)
    {S : TaintSources} (hS : (TaintSources.ofReset u X).Le S)
    (htot : r.resetTotal cat u X S = true) (hrows : (r.taint S cat).rows = false)
    {I : Impl} (hI : I.Within u) {out : Relation} (h : r.AllowedOpen S u I cat out) :
    ∃ out', r.Allowed cat out' ∧ RowsSim (r.taint S cat).cols (r.taint S cat).order out out' := by
  simp only [Rel.resetTotal, Bool.and_eq_true, List.all_eq_true] at htot
  obtain ⟨out', ho', hs⟩ := Rel.taint_simOpen hcat ((TaintSources.ofReset_sim htot.1 X I).mono hS)
    hwf hrows (fun m hm o ho => by simpa using htot.2 m hm o ho) h
  refine ⟨out', Rel.allowed_of_basisOn hcat hA hF hT hk hwf hsm (extra := []) (by simp)
    Rel.not_hitsAll_nil (os := r.untransferred u) hcaps (fun o ho => ?_) ⟨I.reset u X, hI.reset X, ho'⟩, hs⟩
  obtain ⟨hx, hou⟩ := Rel.untransferred_refAt ho
  exact .inl ⟨hou, Rel.basis_refAt ((hb o hou).resolve_left hx)⟩

/-- Rows related under a taint agree on a clean expression. -/
theorem ColsAgree.eval_eq {t : Taint} {x y : Row} (h : ColsAgree t.cols x y) {e : Expr}
    (he : e.cols.any t.col = false) : e.eval x = e.eval y :=
  Expr.eval_agree e (fun c _ => by cases c <;> simp [CallAgree]) fun i hi =>
    h.2 i (by simpa [Taint.col] using List.any_eq_false.mp he i hi)

/-- **A postcondition whatever the engine gives at the sources** (ruling 631, amendment D):
`contract_sound_profile` where the options without a basis are reset (`X`), for the
postconditions `mp` that read only columns the sources `G` leave clean, on a plan whose rows they
leave clean. `G` has the reset's sources and may have more, such as each `SUM`
(`TaintSources.orSums`), and the engine's result `t` may have any value where `G` taints one. No
hypothesis says that a `SUM` fits its type. -/
theorem contract_sound_profile_open {cat : Catalog} (hcat : cat.WF) {S : String → List AVal}
    {pre : String → List Expr} {T : Rel} {es : List Expr} {mp : List Nat}
    (hS : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (S t) row)
    (hpre : ∀ t, ∀ row ∈ (cat t).rows, ∀ e ∈ pre t, (e.eval row).isTrue = true)
    (hT : T.WF cat) {q : Obs} {ctx : ObsCtx} (hq : q.rows = .multiset)
    (hsafe : T.FloatOpenSafe q ctx cat) {sh : Nat → Option Shift}
    (hsh : ∀ i s, sh i = some s → s.Sound q ctx i)
    (hrob : ∀ j ∈ mp, (postExpr (T.arity cat) es j).robustB q ctx sh = true)
    (hQ : (Rel.emit (.project T (es.map (·.narrow sh))) mp).WF cat) {W : WindowKeys}
    (hW : W.SoundAll cat)
    (hproved : ((Rel.emit (.project T (es.map (·.narrow sh))) mp).aeval cat
      (fun t => tableEnv (S t) (pre t)) (fun t => (pre t).flatMap Expr.factsOf) W).all
        AVal.certainlyTrue = true)
    {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T' : WindowKeys} (hT' : T'.SoundAll cat)
    {tk : String → List Kind} (hk : cat.HasKinds tk) (hsm : T.SmallAll cat) {u : ProfileTable}
    {X : List String}
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (hb : ∀ o ∈ T.untransferred u,
      o ∈ X ∨ ((T.absorbers cat A F T' tk u (T.untransferred u) caps).basis o).isSome = true)
    {G : TaintSources} (hG : (TaintSources.ofReset u X).Le G) (htot : T.resetTotal cat u X G = true)
    (hclean : ∀ j ∈ mp, (T.taint G cat).cleanFor (postExpr (T.arity cat) es j).cols = true)
    (hrows : (T.taint G cat).rows = false)
    {I : Impl} (hI : I.Within u) {t : Relation} (ht : T.AllowedOpen G u I cat t) :
    ∀ row ∈ (t.map fun row => row ++ es.map (·.eval row)).map (fun row => mp.map (row.getD · .null)),
      ∀ v ∈ row, v = .bool true := by
  obtain ⟨t', ht', o, hop, hf, -⟩ := Rel.allowed_of_open hcat hA hF hT' hk hT hsm hcaps hb hG htot hrows hI ht
  have hpost := contract_sound_allowed hcat hS hpre hT hq hsafe hsh hrob hQ hW hproved
    (out := (t'.map fun row => row ++ es.map (·.eval row)).map (fun row => mp.map (row.getD · .null)))
    ⟨_, ⟨t', ht', rfl⟩, rfl⟩
  intro row hrow v hv
  simp only [List.map_map, List.mem_map, Function.comp] at hrow
  obtain ⟨x, hx, rfl⟩ := hrow
  obtain ⟨j, hj, rfl⟩ := List.mem_map.mp hv
  obtain ⟨x', hx', hxx⟩ := Forall2.mem_left hf (hop.mem_iff.mpr hx)
  have hlen : x.length = T.arity cat := hxx.1.trans (Rel.allowed_arity hcat hT ht' x' hx')
  have hc := hclean j hj
  simp only [Taint.cleanFor, Bool.and_eq_true, Bool.not_eq_true'] at hc
  rw [postExpr_eval hlen, hxx.eval_eq hc.2, ← postExpr_eval (hxx.1 ▸ hlen)]
  exact hpost _ (by
    simp only [List.map_map, List.mem_map, Function.comp]
    exact ⟨x', hx', rfl⟩) _ (List.mem_map.mpr ⟨j, hj, rfl⟩)

/-- **A postcondition under the engine's own profile, per condition** (ruling
384): `contract_sound_profile_open` with the reset's own sources, for a result the engine's table
allows. -/
theorem contract_sound_profile_reset {cat : Catalog} (hcat : cat.WF) {S : String → List AVal}
    {pre : String → List Expr} {T : Rel} {es : List Expr} {mp : List Nat}
    (hS : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (S t) row)
    (hpre : ∀ t, ∀ row ∈ (cat t).rows, ∀ e ∈ pre t, (e.eval row).isTrue = true)
    (hT : T.WF cat) {q : Obs} {ctx : ObsCtx} (hq : q.rows = .multiset)
    (hsafe : T.FloatOpenSafe q ctx cat) {sh : Nat → Option Shift}
    (hsh : ∀ i s, sh i = some s → s.Sound q ctx i)
    (hrob : ∀ j ∈ mp, (postExpr (T.arity cat) es j).robustB q ctx sh = true)
    (hQ : (Rel.emit (.project T (es.map (·.narrow sh))) mp).WF cat) {W : WindowKeys}
    (hW : W.SoundAll cat)
    (hproved : ((Rel.emit (.project T (es.map (·.narrow sh))) mp).aeval cat
      (fun t => tableEnv (S t) (pre t)) (fun t => (pre t).flatMap Expr.factsOf) W).all
        AVal.certainlyTrue = true)
    {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T' : WindowKeys} (hT' : T'.SoundAll cat)
    {tk : String → List Kind} (hk : cat.HasKinds tk) (hsm : T.SmallAll cat) {u : ProfileTable}
    {X : List String}
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    (hb : ∀ o ∈ T.untransferred u,
      o ∈ X ∨ ((T.absorbers cat A F T' tk u (T.untransferred u) caps).basis o).isSome = true)
    (htot : T.resetTotal cat u X = true)
    (hclean : ∀ j ∈ mp, (T.taint (.ofReset u X) cat).cleanFor (postExpr (T.arity cat) es j).cols = true)
    (hrows : (T.taint (.ofReset u X) cat).rows = false)
    {t : Relation} (ht : T.AllowedP u cat t) :
    ∀ row ∈ (t.map fun row => row ++ es.map (·.eval row)).map (fun row => mp.map (row.getD · .null)),
      ∀ v ∈ row, v = .bool true :=
  let ⟨_, hI, ht⟩ := ht
  contract_sound_profile_open hcat hS hpre hT hq hsafe hsh hrob hQ hW hproved hA hF hT' hk hsm hcaps hb
    (.refl _) htot hclean hrows hI ht.toOpen

/-- **A key whatever the engine gives at the sources**, as `contract_sound_profile_open`:
`keys_sound_profile` where the options without a basis are reset (`X`), for a key whose columns
the sources `G` leave clean, on a plan whose rows they leave clean. -/
theorem keys_sound_profile_open {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {T' : WindowKeys} (hT' : T'.SoundAll cat) {tk : String → List Kind} (hk : cat.HasKinds tk)
    {u : ProfileTable} {r : Rel} (hwf : r.WF cat) (hsm : r.SmallAll cat) (hc : r.closedB = true)
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    {X : List String}
    (hb : ∀ o ∈ r.untransferred u,
      o ∈ X ∨ ((r.absorbers cat A F T' tk u (r.untransferred u) caps).basis o).isSome = true)
    {G : TaintSources} (hG : (TaintSources.ofReset u X).Le G) (htot : r.resetTotal cat u X G = true)
    {I : Impl} (hI : I.Within u) {out : Relation} (h : r.AllowedOpen G u I cat out) :
    ∀ k ∈ (r.capReads caps).keys cat A F K, (r.taint G cat).cleanFor k = true → KeyOn k out := by
  intro k hkey hck
  simp only [Taint.cleanFor, Bool.and_eq_true, Bool.not_eq_true'] at hck
  obtain ⟨t', ht', o, hop, hf, -⟩ := Rel.allowed_of_open hcat hA hF hT' hk hwf hsm hcaps hb hG htot hck.1 hI h
  have hk' := Rel.keys_sound_all hcat hA hF hK (Rel.capReads_wf hwf) k hkey
    (Rel.orderAllowed_capReads hcaps (Rel.allowed_orderAllowed hc ht'))
  have hkey : ∀ {x y : Row}, ColsAgree (r.taint G cat).cols x y → keyOf k x = keyOf k y :=
    fun hxy => by
      simp only [keyOf]
      exact List.map_congr_left fun c hc' => by
        rw [hxy.2 c (by simpa [Taint.col] using List.any_eq_false.mp hck.2 c hc')]
  have ho : KeyOn k o := Forall2.pairwise (P := fun a b => keyOf k a ≠ keyOf k b)
    (Q := fun a b => keyOf k a ≠ keyOf k b) (fun _ _ _ _ haa hbb hne => by
      rw [hkey haa, hkey hbb]; exact hne) (Forall2.flip hf) hk'
  exact (List.Perm.pairwise_iff (fun h e => h e.symm) hop).mp ho

/-- **A key under the engine's own profile, per key** (ruling 384):
`keys_sound_profile_open` with the reset's own sources, for a result the engine's table allows. -/
theorem keys_sound_profile_reset {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
    {T' : WindowKeys} (hT' : T'.SoundAll cat) {tk : String → List Kind} (hk : cat.HasKinds tk)
    {u : ProfileTable} {r : Rel} (hwf : r.WF cat) (hsm : r.SmallAll cat) (hc : r.closedB = true)
    {caps : String → Option Nat} (hcaps : ∀ t n, caps t = some n → (cat t).rows.length ≤ n)
    {X : List String}
    (hb : ∀ o ∈ r.untransferred u,
      o ∈ X ∨ ((r.absorbers cat A F T' tk u (r.untransferred u) caps).basis o).isSome = true)
    (htot : r.resetTotal cat u X = true)
    {out : Relation} (h : r.AllowedP u cat out) :
    ∀ k ∈ (r.capReads caps).keys cat A F K,
      (r.taint (.ofReset u X) cat).cleanFor k = true → KeyOn k out :=
  let ⟨_, hI, ho⟩ := h
  keys_sound_profile_open hcat hA hF hK hT' hk hwf hsm hc hcaps hb (.refl _) htot hI ho.toOpen

/-- The basis of a read at an option `AllowedI` does not read the engine's table at
(`ProfileTable.unmodelled`). What the engine does there is not in the model, so no absorber
over the model's results answers for it (ruling 289 N2), but one: an option on doubles that no
site of the plan reads on a double. Every call is then outside the option's scope
(`Rel.not_hitsAll_of_doubleSite`), no key place compares a double (`Rel.keyValue_noDouble`), and an
engine's claim (`Engine.Runs`) at such an option is about the calls in its scope alone
(ruling 579 R4). -/
def Absorbers.unmodelledBasis (a : Absorbers) (o : String) : Option String :=
  if o ∈ a.noDouble then some "no double" else none

/-- A read's basis for the report: `Absorbers.basis`, and at an unmodelled option
`Absorbers.unmodelledBasis`, so any other unmodelled read fails closed. -/
def Absorbers.readBasis (a : Absorbers) (u : ProfileTable) (g o : String) : Option String :=
  if u.unmodelled.contains (g, o) then a.unmodelledBasis o else a.basis o

-- A window's measures count as an aggregate's (ruling 684): a `SUM` that the analysis bounds has
-- a basis at `overflow`, over the partition and over a frame that the order chooses, and one of
-- values that may leave 64 bits has none. A row cap bounds the sum of a table's rows, in a window
-- and in a group (ruling 684, amendment C).
#guard letI := Boxes.Ambient.none
  let basis (o : String) (r : Rel) (caps : String → Option Nat := fun _ => none) := (r.absorbers (fun _ => ⟨2, []⟩)
    (fun _ => []) (fun _ => []) WindowKeys.none (fun _ => []) Profile.reference.table [o] caps).basis o
  let v (i : Int) : Rel := .values 2 [[.int i, .int 1], [.int i, .int 2]]
  let sum (fr : Frame) (r : Rel) : Rel :=
    .window r [] [{ col := 1 }] [.agg { fn := .sum, arg := .field 0 } [{ col := 1 }] fr]
  let last : Frame := ⟨false, .preceding 1, .preceding 0⟩
  let sevens : Rel := .project (.read "t") [.lit (.int 7), .lit (.int 1)]
  let cap (n : Nat) (t : String) : Option Nat := if t == "t" then some n else none
  let grouped : Rel := .aggregate sevens [.field 3] [{ fn := .sum, arg := .field 2 }]
  let issue := some "unreached: issue"
  [.all, last].all (fun fr => basis "overflow" (sum fr (v 7)) == issue &&
      (basis "overflow" (sum fr (v (2 ^ 62)))).isNone && (basis "overflow" (sum fr (.read "t"))).isNone) &&
    [grouped, .window sevens [] [] [.agg { fn := .sum, arg := .field 2 } [] .all]].all fun r =>
      basis "overflow" r (cap 1000) == issue && (basis "overflow" r (cap (2 ^ 62))).isNone &&
        (basis "overflow" r).isNone

-- A table whose keys compare zeros as IEEE does, which `AllowedI` does not read: the read has
-- a basis where no site reads it on a double, and fails closed where one may, whatever else holds.
#guard letI := Boxes.Ambient.none
  let t : ProfileTable := { Profile.reference.table with choices :=
    (some "rel.keys", "zero_sign", .oneOf ["IEEE"]) :: Profile.reference.table.choices }
  let all : Absorbers :=
    { issues := true, noDouble := doubleOptions, nonEmpty := true, noList := true, nonzero := nonzeroOptions }
  t.unmodelled.contains ("rel.keys", "zero_sign") &&
    all.readBasis t "rel.keys" "zero_sign" == some "no double" &&
    (({ all with noDouble := [] } : Absorbers).readBasis t "rel.keys" "zero_sign").isNone &&
    all.readBasis t "cmp" "zero_sign" == some "no double"

-- No other option has a basis where it is unmodelled, though every absorber holds.
#guard
  let all : Absorbers :=
    { issues := true, noDouble := doubleOptions, nonEmpty := true, noList := true, nonzero := nonzeroOptions }
  (issueOptions ++ listOptions ++ ["empty_group_aggregates", "on_division_by_zero",
    "zero_start", "window_sum_algo"]).all fun o => (all.unmodelledBasis o).isNone

end Substrait
