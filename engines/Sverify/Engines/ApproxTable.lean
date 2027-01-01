import Sverify.Engines.ProfileReport
import Sverify.Analysis.ApproxGuards

/-!
# An engine's approximate table (#2539 C2b)

`ProfileTable.approx u` is the reference's table with the engine table `u`'s rows at
the options `AggFn.AllowedP` interprets (`aggInterpreted`: `sum_order`, `stat_algo`,
`quantile_interp`) and at `window_sum_algo`: the engine's own algorithms, and the
reference's choice everywhere else. Guard elimination runs over its results
(`Rel.AllowedI.guardFree`), and the options where `u` moves off it are the ones a plan
must leave unreached (`Rel.allowedI_target_of_unreached`).
-/

namespace Substrait

open Functions (Ctor FnRow)

variable [Boxes.Ambient]

/-- The options at which `ProfileTable.approx u` takes `u`'s choice. -/
def approxOptions : List String := aggInterpreted ++ ["window_sum_algo"]

/-- The reference's table with `u`'s rows at `approxOptions`. -/
def ProfileTable.approx (u : ProfileTable) : ProfileTable :=
  { Profile.reference.table with
    choices := u.choices.filter (fun x => x.2.1 ∈ approxOptions) ++
      Profile.reference.table.choices.filter (fun x => x.2.1 ∉ approxOptions) }

omit [Boxes.Ambient] in
theorem ProfileTable.approx_choice?_of_mem {u : ProfileTable} {o : String} (ho : o ∈ approxOptions)
    (g : String) : u.approx.choice? g o = u.choice? g o := by
  have hy : ∀ x : Option String × String × Choice, x.2.1 = o → decide (x.2.1 ∈ approxOptions) = true :=
    fun x hx => by simp [hx, ho]
  have hn : ∀ x : Option String × String × Choice, x.2.1 = o → decide (x.2.1 ∉ approxOptions) = false :=
    fun x hx => by simp [hx, ho]
  simp only [ProfileTable.choice?, ProfileTable.approx, List.find?_append]
  rw [find?_filter_none (fun x hp => hn x (by simp_all)), find?_filter_none (fun x hp => hn x (by simp_all)),
    find?_filter_of_imp (fun x hp => hy x (by simp_all)), find?_filter_of_imp (fun x hp => hy x (by simp_all))]
  simp

omit [Boxes.Ambient] in
theorem ProfileTable.approx_choice?_of_not_mem {u : ProfileTable} {o : String}
    (ho : o ∉ approxOptions) (g : String) :
    u.approx.choice? g o = Profile.reference.table.choice? g o := by
  have hn : ∀ x : Option String × String × Choice, x.2.1 = o → decide (x.2.1 ∈ approxOptions) = false :=
    fun x hx => by simp [hx, ho]
  have hy : ∀ x : Option String × String × Choice, x.2.1 = o → decide (x.2.1 ∉ approxOptions) = true :=
    fun x hx => by simp [hx, ho]
  simp only [ProfileTable.choice?, ProfileTable.approx, List.find?_append]
  rw [find?_filter_none (fun x hp => hn x (by simp_all)), find?_filter_none (fun x hp => hn x (by simp_all)),
    find?_filter_of_imp (fun x hp => hy x (by simp_all)), find?_filter_of_imp (fun x hp => hy x (by simp_all))]
  simp

omit [Boxes.Ambient] in
/-- At `approxOptions`, `approx u` allows what `u` does. -/
theorem ProfileTable.approx_allows_of_mem {u : ProfileTable} {o : String} (ho : o ∈ approxOptions)
    (g : String) (ps : List Behaviour) : u.approx.allows g o ps = u.allows g o ps := by
  simp only [ProfileTable.allows, ProfileTable.approx_choice?_of_mem ho]

omit [Boxes.Ambient] in
/-- Elsewhere, `approx u` allows what the reference does. -/
theorem ProfileTable.approx_allows_of_not_mem {u : ProfileTable} {o : String}
    (ho : o ∉ approxOptions) (g : String) (ps : List Behaviour) :
    u.approx.allows g o ps = Profile.reference.table.allows g o ps := by
  simp only [ProfileTable.allows, ProfileTable.approx_choice?_of_not_mem ho]

/-! ## No function reads `window_sum_algo` -/

omit [Boxes.Ambient] in
/-- **No function's group lists `window_sum_algo`**: only a window's sum reads it
(`WinFn.reads`). `ProfileTable.approx` keeps the engine's choice there, so a table row
that put it in a function's group would make that function an extra under `approx u`
(`ProfileTable.ExtraFree`), and this would fail: such a row needs a rethink of
`approxOptions`. -/
theorem Functions.windowSumAlgo_rows : (Functions.all ++ Functions.casts).all (fun row =>
    !(((groups.lookup row.group).getD []).contains "window_sum_algo")) = true := by
  decide +kernel

omit [Boxes.Ambient] in
theorem Functions.not_windowSumAlgo_of_rowOf {c : Ctor} {r : FnRow} (hr : rowOf c = some r)
    {gos : List String} (hg : groups.lookup r.group = some gos) : "window_sum_algo" ∉ gos := by
  have hm := List.mem_of_find?_eq_some hr
  have h := List.all_eq_true.mp Functions.windowSumAlgo_rows r hm
  simp only [hg, Option.getD_some, Bool.not_eq_true'] at h
  simpa using h

omit [Boxes.Ambient] in
/-- An option a function's group lists, other than one `AggFn.AllowedP` interprets, is
no option `approx u` moves. -/
theorem not_approxOption_of_rowOf {c : Ctor} {r : FnRow} (hr : Functions.rowOf c = some r)
    {gos : List String} (hg : Functions.groups.lookup r.group = some gos) {o : String}
    (ho : o ∈ gos) (hi : o ∉ aggInterpreted) : o ∉ approxOptions := by
  simp only [approxOptions, List.mem_append, List.mem_singleton, not_or]
  exact ⟨hi, fun h => Functions.not_windowSumAlgo_of_rowOf hr hg (h ▸ ho)⟩

/-! ## What the chain needs of `approx u` -/

omit [Boxes.Ambient] in
/-- `approx u` adds no function a behaviour. -/
theorem ProfileTable.approx_extraFree (u : ProfileTable) : u.approx.ExtraFree := by
  intro c r gos hr hg o ho hi b hb
  rwa [ProfileTable.approx_allows_of_not_mem (not_approxOption_of_rowOf hr hg ho
      (not_mem_aggInterpreted hi))] at hb

omit [Boxes.Ambient] in
/-- `approx u` is the reference's at every option an unreached basis may leave
(`ScopedOnly`). -/
theorem ProfileTable.approx_refAt {u : ProfileTable} {os : List String} (hos : ScopedOnly os) :
    u.approx.RefAt os := by
  intro o ho g ps
  refine ProfileTable.approx_allows_of_not_mem ?_ g ps
  simp only [approxOptions, List.mem_append, List.mem_singleton, not_or]
  exact ⟨(hos o ho).1, (hos o ho).2.2.2.1⟩

omit [Boxes.Ambient] in
theorem ProfileTable.approx_unreached {u : ProfileTable} {os : List String} (hos : ScopedOnly os) :
    Unreached u.approx os :=
  ⟨hos, ProfileTable.approx_refAt hos, ProfileTable.approx_extraFree u⟩

/-- **`approx u` is an approximate table** (`ProfileTable.Approx`), where `u`'s
continuous-quantile interpolations are the modelled ones. -/
theorem ProfileTable.approx_approx {u : ProfileTable}
    (hq : ∀ b ∈ u.allows "agg.quant" "quantile_interp" [],
      b = "BETWEEN" ∨ b = "LINEAR" ∨ b = "LINEAR_DIFF") : u.approx.Approx where
  nulls k nf := by
    have ho : "null_order" ∉ approxOptions := by simp [approxOptions, aggInterpreted]
    simp only [NullOk, ProfileTable.approx_allows_of_not_mem ho]
  noAggExtra f _ vs := fun ⟨o, ⟨r, hr, gos, hg, ho, hi, ⟨b, hb, hnb⟩⟩, _⟩ => by
    rw [ProfileTable.approx_allows_of_not_mem (not_approxOption_of_rowOf hr hg ho
      (not_mem_aggInterpreted hi))] at hb
    exact hnb hb
  noMeasureExtra m rows I := fun ⟨_, _, _, _, _, ⟨b, hb, hnb⟩, _⟩ => by
    have ho : "agg_nulls" ∉ approxOptions := by simp [approxOptions, aggInterpreted]
    rw [ProfileTable.approx_allows_of_not_mem ho] at hb
    exact hnb hb
  quant b hb := by
    have ho : "quantile_interp" ∈ approxOptions := by simp [approxOptions, aggInterpreted]
    rw [ProfileTable.approx_allows_of_mem ho] at hb
    exact hq b hb

end Substrait
