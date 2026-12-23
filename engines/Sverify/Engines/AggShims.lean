import Sverify.Engines.AggShims.Kind
import Sverify.Engines.AggShims.Empty
import Sverify.Engines.AggShims.Nulls
import Sverify.Engines.AggShims.Collect

/-!
# Aggregate shims written into the plan (#2539 B2, ruling 289 R3)

`Rel.aggShims t` writes the reference's value into the plan wherever the
engine's table `t` allows an aggregate a behaviour the reference does not, at
an option one of `aggShimKinds` decides. The writers then render the plan as it
is. Each kind is a module of `AggShims/` with one line here; the rewrite and its
proof over any list of kinds are `AggShims/Kind.lean`'s.

* `AggShimKind.collect` (`AggShims/Collect.lean`): `empty_group_aggregates`
  and `agg_nulls` at `array_agg`, through the list without its NULLs and its
  `COUNT` beside it (rulings 316, 330).
* `AggShimKind.empty` (`AggShims/Empty.lean`): `empty_group_aggregates`, a
  `SUM` or `AVG` of no values, through a `COUNT` beside it.
* `AggShimKind.nulls` (`AggShims/Nulls.lean`): `agg_nulls` (D78), a `first`
  or `last` that keeps a NULL, through the same measure without its NULLs.

`Rel.AllowedI.aggShims`: a result `t` allows for the rewritten plan is one
`t.refAt aggShimOptions` allows for the plan, the engine's table with the
reference's behaviour at those options, for a well-formed plan on a
well-formed catalog.
-/

namespace Substrait
variable [Boxes.Ambient]

/-- **The kinds** `Rel.aggShims` writes, one line each. -/
def aggShimKinds : List AggShimKind := [AggShimKind.collect, AggShimKind.empty, AggShimKind.nulls]

/-- The options whose behaviours `Rel.aggShims` writes into the plan. -/
def aggShimOptions : List String := AggShimKind.optionsOf aggShimKinds

/-- **The plan with the aggregate shims of `t` written** (ruling 289 R3). The
catalog gives a window's input arity. -/
def Rel.aggShims (t : ProfileTable) (cat : Catalog) (r : Rel) : Rel :=
  r.aggShimsWith aggShimKinds t cat

theorem aggShimKinds_sortFree : AggShimKind.SortFree aggShimKinds := by
  simp [AggShimKind.SortFree, AggShimKind.optionsOf, aggShimKinds, AggShimKind.collect,
    collectOptions, AggShimKind.empty, emptyOptions, AggShimKind.nulls]

/-- Every measure is covered: each option is read only by its function's group,
`array_agg` reads `empty_group_aggregates` and `agg_nulls` and takes the
collect kind, the sums read `empty_group_aggregates`, and `first` and `last`
`agg_nulls`. -/
theorem Measure.covered_aggShimKinds (t : ProfileTable) (m : Measure) :
    m.Covered aggShimKinds t := by
  intro p hp ho hop
  simp only [AggShimKind.optionsOf, aggShimKinds, AggShimKind.collect, collectOptions,
    AggShimKind.empty, emptyOptions, AggShimKind.nulls, List.flatMap_cons, List.flatMap_nil,
    List.append_nil, List.cons_append, List.nil_append, List.mem_cons, List.not_mem_nil,
    or_false] at ho
  have hr : p ∈ ctorReads (.agg m.fn) := by
    rcases ho with ho | ho | ho | ho
    · exact Measure.reads_aggOnly aggOnly_empty (by simp [aggInterpreted]) (by decide) hp ho
    · exact Measure.reads_aggOnly aggOnly_nulls (by simp [aggInterpreted]) (by decide) hp ho
    · exact Measure.reads_aggOnly aggOnly_empty (by simp [aggInterpreted]) (by decide) hp ho
    · exact Measure.reads_aggOnly aggOnly_nulls (by simp [aggInterpreted]) (by decide) hp ho
  have hor : p.2.1 = "empty_group_aggregates" ∨ p.2.1 = "agg_nulls" := by
    rcases ho with ho | ho | ho | ho <;> simp [ho]
  have hmem : p.2.1 ∈ collectOptions := by
    rcases hor with h | h <;> simp [collectOptions, h]
  by_cases hc : m.fn = .collect
  · have hk : m.fn.collectOpen t = true := by
      simp only [AggFn.collectOpen, hc, beq_self_eq_true, Bool.true_and]
      exact List.any_eq_true.mpr ⟨p, hc ▸ hr, by simp [hmem, hop]⟩
    exact ⟨AggShimKind.collect, by simp [AggShimKind.kindOf, aggShimKinds, AggShimKind.collect, hk],
      by simpa [AggShimKind.collect] using hmem⟩
  · have hk : m.fn.collectOpen t = false := by simp [AggFn.collectOpen, hc]
    have hnc : (m.fn != .collect) = true := by simpa using hc
    rcases hor with ho | ho
    · have he : m.fn.emptyOpen t = true := by
        simp only [AggFn.emptyOpen, hnc, Bool.true_and]
        exact List.any_eq_true.mpr ⟨p, hr, by simp [ho, hop]⟩
      exact ⟨AggShimKind.empty, by
        simp [AggShimKind.kindOf, aggShimKinds, AggShimKind.collect, AggShimKind.empty, hk, he],
        by simp [AggShimKind.empty, emptyOptions, ho]⟩
    · have hn : m.fn.nullsOpen t = true := by
        simp only [AggFn.nullsOpen, hnc, Bool.true_and]
        exact List.any_eq_true.mpr ⟨p, hr, by simp [ho, hop]⟩
      have he : m.fn.emptyOpen t = false := by
        cases he : m.fn.emptyOpen t
        · rfl
        · exfalso
          have hm : (ctorReads (.agg m.fn)).any (·.2.1 == "agg_nulls") = true :=
            List.any_eq_true.mpr ⟨p, hr, by simp [ho]⟩
          rcases AggFn.sums_of_emptyOpen he with h | h | h | h <;> rw [h] at hm <;>
            exact absurd hm (by decide +kernel)
      exact ⟨AggShimKind.nulls, by
        simp [AggShimKind.kindOf, aggShimKinds, AggShimKind.collect, AggShimKind.empty,
          AggShimKind.nulls, hk, he, hn],
        by simp [AggShimKind.nulls, ho]⟩

theorem WinFn.covered_aggShimKinds (t : ProfileTable) (f : WinFn) : f.Covered aggShimKinds t := by
  cases f with
  | agg m sort fr =>
    intro p hp ho hop
    simp only [WinFn.reads, List.mem_append] at hp
    rcases hp with hp | hp
    · obtain ⟨k, hk, he⟩ := Measure.covered_aggShimKinds t m p hp ho hop
      have hk' := AggShimKind.mem_of_kindOf hk
      simp only [aggShimKinds, List.mem_cons, List.not_mem_nil, or_false] at hk'
      rcases hk' with rfl | rfl | rfl
      · exact ⟨_, hk, rfl, he⟩
      · exact ⟨_, hk, rfl, he⟩
      · exact ⟨_, hk, rfl, he⟩
    · split at hp
      · simp only [List.mem_singleton] at hp
        subst hp
        simp [AggShimKind.optionsOf, aggShimKinds, AggShimKind.collect, collectOptions,
          AggShimKind.empty, emptyOptions, AggShimKind.nulls] at ho
      · simp at hp
  | _ => intro p hp; simp [WinFn.reads] at hp

/-- Every plan is covered: each kind's option is read only by the functions it
shims. -/
theorem Rel.covered_aggShimKinds (t : ProfileTable) (r : Rel) : r.Covered aggShimKinds t :=
  Rel.covered_of (Measure.covered_aggShimKinds t) (WinFn.covered_aggShimKinds t) r

/-- A call is no extra of `t.refAt os` beyond `t`'s, where every option of
`os` applies only to aggregates. -/
theorem CallExtra.refAt_aggOnly {t : ProfileTable} {os : List String} (hos : ∀ o ∈ os, AggOnly o)
    {c : Functions.Ctor} {args : List Value} (hc : ∀ f, c ≠ .agg f) :
    CallExtra t c args → CallExtra (t.refAt os) c args := by
  rintro ⟨o, ⟨r, hr, gos, hgos, ho, hi, ⟨b, hb, hn⟩⟩, hs⟩
  have hno : o ∉ os := fun hm => by
    obtain ⟨f, rfl⟩ := hos o hm c (optionApplies_of_scope hs)
    exact hc f rfl
  exact ⟨o, ⟨r, hr, gos, hgos, ho, hi, ⟨b, by rwa [ProfileTable.refAt_allows_of_not_mem hno], hn⟩⟩, hs⟩

theorem Impl.Within.refAt_aggShimOptions {t : ProfileTable} {I : Impl} (h : I.Within t) :
    I.Within (t.refAt aggShimOptions) :=
  have hos : ∀ o ∈ aggShimOptions, AggOnly o := fun o ho => by
    simp only [aggShimOptions, AggShimKind.optionsOf, aggShimKinds, AggShimKind.collect,
      collectOptions, AggShimKind.empty, emptyOptions, AggShimKind.nulls, List.flatMap_cons,
      List.flatMap_nil, List.append_nil, List.cons_append, List.nil_append, List.mem_cons,
      List.not_mem_nil, or_false] at ho
    rcases ho with rfl | rfl | rfl | rfl
    · exact aggOnly_empty
    · exact aggOnly_nulls
    · exact aggOnly_empty
    · exact aggOnly_nulls
  ⟨fun f v => (h.1 f v).imp_right (CallExtra.refAt_aggOnly hos fun _ => Functions.Ctor.noConfusion),
    fun f v w => (h.2 f v w).imp_right (CallExtra.refAt_aggOnly hos fun _ => Functions.Ctor.noConfusion)⟩

/-- **The aggregate shims are sound** (ruling 289 R3): a result `t` allows for
the rewritten plan, with functions `t` allows, is one `t.refAt aggShimOptions`
allows for the plan, for a well-formed plan on a well-formed catalog. -/
theorem Rel.AllowedI.aggShims {t : ProfileTable} {I : Impl} (hI : I.Within t) {cat : Catalog}
    (hcat : cat.WF) {r : Rel} (hwf : r.WF cat) {out : Relation}
    (h : (r.aggShims t cat).AllowedI t I cat out) : r.AllowedI (t.refAt aggShimOptions) I cat out :=
  Rel.AllowedI.aggShimsWith aggShimKinds_sortFree hI hcat hwf (Rel.covered_aggShimKinds t r) h

/-- **The aggregate shims are sound**, for some functions `t` allows. -/
theorem Rel.AllowedP.aggShims {t : ProfileTable} {cat : Catalog} (hcat : cat.WF) {r : Rel}
    (hw : r.WF cat) {out : Relation} :
    (r.aggShims t cat).AllowedP t cat out → r.AllowedP (t.refAt aggShimOptions) cat out :=
  fun ⟨I, hI, h⟩ => ⟨I, hI.refAt_aggShimOptions, Rel.AllowedI.aggShims hI hcat hw h⟩

end Substrait
