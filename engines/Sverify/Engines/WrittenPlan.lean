import Sverify.Engines.RelShims
import Sverify.Engines.AggShims
import Sverify.Engines.ApproxBases
import Sverify.Core.Check

/-!
# The plan an engine runs, back to the plan (#2539 C2b)

The checker writes an engine's plan as `(r.aggShims t cat).writeSorts`
(`--write-engine`): the aggregate shims of the engine's table `t`, then every
sort key's NULL placement stated. `Rel.AllowedI.written` peels both: a result
`t` allows for the written plan, with functions within `t`, is one
`(t.refSorts).refAt aggShimOptions` allows for the plan, the engine's table
with the reference's behaviour at the sort options and the shims' options.

Two steps make the peeling compose: the functions within `t` are within
`t.refSorts` (`Impl.Within.refSorts`, no function's group reads a sort option),
and the shims written for `t.refSorts` are those written for `t`
(`Rel.aggShims_refSorts`, the kinds read no sort option).
-/

namespace Substrait
open Functions
variable [Boxes.Ambient]

/-! ## Functions within a table with some options at the reference's -/

/-- A call is no extra of `t.refAt os` beyond `t`'s, where no option of `os`
its group lists is in scope for it. -/
theorem CallExtra.refAt_of {t : ProfileTable} {os : List String} {c : Ctor} {args : List Value}
    (h : ∀ r, rowOf c = some r → ∀ gos, groups.lookup r.group = some gos →
      ∀ o ∈ gos, o ∈ os → optionScope o c args = false) :
    CallExtra t c args → CallExtra (t.refAt os) c args := by
  rintro ⟨o, ⟨r, hr, gos, hgos, ho, hi, ⟨b, hb, hn⟩⟩, hs⟩
  have hno : o ∉ os := fun hm => by simp [h r hr gos hgos o ho hm] at hs
  exact ⟨o, ⟨r, hr, gos, hgos, ho, hi, ⟨b, by rwa [ProfileTable.refAt_allows_of_not_mem hno], hn⟩⟩, hs⟩

/-- **Functions within `t` are within `t.refAt os`**, where no option of
`os` a call's group lists is in scope for the call. -/
theorem Impl.Within.refAt_of {t : ProfileTable} {I : Impl} {os : List String}
    (h : ∀ c args, (∀ f, c ≠ .agg f) → ∀ r, rowOf c = some r → ∀ gos,
      groups.lookup r.group = some gos → ∀ o ∈ gos, o ∈ os → optionScope o c args = false)
    (hI : I.Within t) : I.Within (t.refAt os) :=
  ⟨fun f v => (hI.1 f v).imp_right (CallExtra.refAt_of (h _ _ fun _ => Ctor.noConfusion)),
    fun f v w => (hI.2 f v w).imp_right (CallExtra.refAt_of (h _ _ fun _ => Ctor.noConfusion))⟩

omit [Boxes.Ambient] in
/-- No function's group lists a sort option. -/
theorem Functions.sortOptions_rows : (Functions.all ++ Functions.casts).all (fun row =>
    !(((groups.lookup row.group).getD []).any (· ∈ sortOptions))) = true := by
  decide +kernel

omit [Boxes.Ambient] in
theorem Functions.not_sortOption_of_rowOf {c : Ctor} {r : FnRow} (hr : rowOf c = some r)
    {gos : List String} (hg : groups.lookup r.group = some gos) {o : String} (ho : o ∈ gos) :
    o ∉ sortOptions := by
  have hm := List.mem_of_find?_eq_some hr
  have h := List.all_eq_true.mp Functions.sortOptions_rows r hm
  simp only [hg, Option.getD_some, Bool.not_eq_true', List.any_eq_false] at h
  simpa using h o ho

/-- **Functions within `t` are within `t.refSorts`**: no function's group
lists a sort option. -/
theorem Impl.Within.refSorts {t : ProfileTable} {I : Impl} (hI : I.Within t) :
    I.Within t.refSorts :=
  Impl.Within.refAt_of (fun _ _ _ _ hr _ hg _ ho hs =>
    absurd hs (Functions.not_sortOption_of_rowOf hr hg ho)) hI

/-! ## The shims written for a table that agrees on the kinds' options -/

/-- The shims of `ks` depend on the table only through which kinds apply. -/
theorem Rel.aggShimsWith_congr {ks : List AggShimKind} {t t' : ProfileTable} (cat : Catalog)
    (h : ∀ k ∈ ks, ∀ f, k.applies t f = k.applies t' f) :
    ∀ r : Rel, r.aggShimsWith ks t cat = r.aggShimsWith ks t' cat := by
  have hk : AggShimKind.kindOf ks t = AggShimKind.kindOf ks t' := by
    funext f
    simp only [AggShimKind.kindOf]
    induction ks with
    | nil => rfl
    | cons k ks ih =>
      simp only [List.find?_cons, h k List.mem_cons_self f,
        ih fun k' hk' => h k' (List.mem_cons_of_mem _ hk')]
  have hm : Measure.shimWith ks t = Measure.shimWith ks t' := by
    funext m; simp [Measure.shimWith, hk]
  have hw : WinFn.shimWith ks t = WinFn.shimWith ks t' := by
    funext f; cases f <;> simp [WinFn.shimWith, hk]
  intro r
  induction r <;> simp_all [Rel.aggShimsWith, shimAggregate, shimWindow]

omit [Boxes.Ambient] in
/-- `t.refSorts` opens what `t` opens at every read off the sort options. -/
theorem ProfileTable.opensAt_refSorts {t : ProfileTable} {p : Read} (hp : p.2.1 ∉ sortOptions) :
    t.refSorts.opensAt p = t.opensAt p := by
  simp [ProfileTable.opensAt, ProfileTable.opens, ProfileTable.refSorts,
    ProfileTable.refAt_allows_of_not_mem hp]

/-- **The shims written for `t.refSorts` are those written for `t`**: none of the kinds'
options (`empty_group_aggregates`, `agg_nulls`) is a sort option. -/
theorem Rel.aggShims_refSorts (t : ProfileTable) (cat : Catalog) (r : Rel) :
    r.aggShims t.refSorts cat = r.aggShims t cat := by
  refine Rel.aggShimsWith_congr cat (fun k hk f => ?_) r
  simp only [aggShimKinds, List.mem_cons, List.not_mem_nil, or_false] at hk
  rcases hk with rfl | rfl | rfl
  · simp only [AggShimKind.collect, AggFn.collectOpen]
    congr 1
    congr 1
    funext p
    cases hb : collectOptions.contains p.2.1
    · rfl
    · have hs : p.2.1 ∉ sortOptions := by
        simp only [collectOptions, List.contains_iff_mem, List.mem_cons, List.not_mem_nil,
          or_false] at hb
        rcases hb with h | h <;> simp [h, sortOptions]
      simp only [Bool.true_and]
      rw [ProfileTable.opensAt_refSorts hs]
  · simp only [AggShimKind.empty, AggFn.emptyOpen]
    congr 1
    congr 1
    funext p
    cases hb : p.2.1 == "empty_group_aggregates"
    · rfl
    · rw [ProfileTable.opensAt_refSorts (by simp [beq_iff_eq.mp hb, sortOptions])]
  · simp only [AggShimKind.nulls, AggFn.nullsOpen]
    congr 1
    congr 1
    funext p
    cases hb : p.2.1 == "agg_nulls"
    · rfl
    · rw [ProfileTable.opensAt_refSorts (by simp [beq_iff_eq.mp hb, sortOptions])]

/-! ## The written plan -/

/-- **The written plan, peeled** (#2539 C2b): a result `t` allows for
`(r.aggShims t cat).writeSorts`, with functions within `t`, is one
`(t.refSorts).refAt aggShimOptions` allows for `r`, on an engine that keeps a
key's stated placement, for a well-formed plan on a well-formed catalog. -/
theorem Rel.AllowedI.written {t : ProfileTable} (ht : t.HonoursNulls) {I : Impl}
    (hI : I.Within t) {cat : Catalog} (hcat : cat.WF) {r : Rel} (hwf : r.WF cat)
    {out : Relation} (h : ((r.aggShims t cat).writeSorts).AllowedI t I cat out) :
    r.AllowedI (t.refSorts.refAt aggShimOptions) I cat out := by
  have h := Rel.AllowedI.writeSorts ht h
  rw [← Rel.aggShims_refSorts] at h
  exact Rel.AllowedI.aggShims hI.refSorts hcat hwf h

/-! ## The written layers commute with a lowering (ruling 338, P1) -/

/-- **The plan the checker writes for an engine** (`--write-engine`, Python's
`engine_plan`): `r` with the aggregate shims of the engine's table `t`, then every
sort key's NULL placement stated. -/
def Rel.enginePlan (t : ProfileTable) (cat : Catalog) (r : Rel) : Rel :=
  (r.aggShims t cat).writeSorts

omit [Boxes.Ambient] in
theorem Rel.writeSorts_mapExprs (f : Expr → Expr) :
    ∀ r : Rel, (r.mapExprs f).writeSorts = r.writeSorts.mapExprs f := by
  intro r
  induction r <;> simp_all [Rel.mapExprs, Rel.writeSorts, Function.comp_def, Measure.writeSorts,
    Measure.mapExpr]

section Commute
variable {α : Type}

omit [Boxes.Ambient] in
theorem shimCols_map {S : α → Option (List α × (Nat → Expr))} {φ : α → α}
    (hS : ∀ x, S (φ x) = (S x).map fun p => (p.1.map φ, p.2)) (x : α) :
    shimCols S (φ x) = (shimCols S x).map φ := by
  unfold shimCols; rw [hS]; cases S x <;> rfl

omit [Boxes.Ambient] in
theorem guardExprs_map {S : α → Option (List α × (Nat → Expr))} {φ : α → α}
    (hS : ∀ x, S (φ x) = (S x).map fun p => (p.1.map φ, p.2)) :
    ∀ (xs : List α) (c : Nat), guardExprs S c (xs.map φ) = guardExprs S c xs
  | [], _ => rfl
  | x :: xs, c => by
    simp only [List.map_cons, guardExprs, shimCols_map hS, List.length_map,
      guardExprs_map hS xs]
    rw [hS]; cases S x <;> rfl

omit [Boxes.Ambient] in
theorem guardExprs_fixed {S : α → Option (List α × (Nat → Expr))} {f : Expr → Expr}
    (hf : ∀ i, f (.field i) = .field i)
    (hg : ∀ x cs g, S x = some (cs, g) → ∀ c, f (g c) = g c) :
    ∀ (xs : List α) (c : Nat), (guardExprs S c xs).map f = guardExprs S c xs
  | [], _ => rfl
  | x :: xs, c => by
    simp only [guardExprs, List.map_cons, guardExprs_fixed hf hg xs]
    congr 1
    cases hx : S x with
    | none => exact hf c
    | some p => exact hg x p.1 p.2 hx c

end Commute

/-- **The aggregate shims commute with a lowering** that keeps columns, each kind's
guards and blocks. -/
theorem Rel.aggShimsWith_mapExprs {ks : List AggShimKind} {t : ProfileTable} {cat : Catalog}
    {f : Expr → Expr} (hf : ∀ i, f (.field i) = .field i)
    (hg : ∀ k ∈ ks, ∀ c, f (k.guard c) = k.guard c)
    (hh : ∀ k ∈ ks, ∀ m, k.cols (m.mapExpr f) = (k.cols m).map (Measure.mapExpr f)) :
    ∀ r : Rel, (r.mapExprs f).aggShimsWith ks t cat = (r.aggShimsWith ks t cat).mapExprs f := by
  have hS : ∀ m : Measure, Measure.shimWith ks t (m.mapExpr f) =
      (Measure.shimWith ks t m).map fun p => (p.1.map (Measure.mapExpr f), p.2) := by
    intro m
    simp only [Measure.shimWith]
    cases hk : AggShimKind.kindOf ks t m.fn with
    | none => simp [hk, Measure.mapExpr]
    | some k =>
      have hk' : AggShimKind.kindOf ks t (m.mapExpr f).fn = some k := hk
      simp [hk', hh k (AggShimKind.mem_of_kindOf hk) m]
  have hgm : ∀ m cs g, Measure.shimWith ks t m = some (cs, g) → ∀ c, f (g c) = g c := by
    intro m cs g he c
    simp only [Measure.shimWith, Option.map_eq_some_iff, Prod.mk.injEq] at he
    obtain ⟨k, hk, -, rfl⟩ := he
    exact hg k (AggShimKind.mem_of_kindOf hk) c
  have hgw : ∀ (x : WinFn) cs g, WinFn.shimWith ks t x = some (cs, g) → ∀ c, f (g c) = g c := by
    intro x cs g he c
    cases x with
    | agg m sort fr =>
      simp only [WinFn.shimWith] at he
      split at he
      · rename_i k hk
        split at he
        · simp only [Option.some.injEq, Prod.mk.injEq] at he
          obtain ⟨-, rfl⟩ := he
          exact hg k (AggShimKind.mem_of_kindOf hk) c
        · simp at he
      · simp at he
    | _ => simp [WinFn.shimWith] at he
  have hany : ∀ ms : List Measure, (ms.map (Measure.mapExpr f)).any
      (Measure.shimWith ks t · |>.isSome) = ms.any (Measure.shimWith ks t · |>.isSome) := by
    intro ms; simp [List.any_map, Function.comp_def, hS]
  have hhs : ∀ ms : List Measure, (ms.map (Measure.mapExpr f)).flatMap
      (shimCols (Measure.shimWith ks t)) =
      (ms.flatMap (shimCols (Measure.shimWith ks t))).map (Measure.mapExpr f) := by
    intro ms
    simp [List.flatMap_map, List.map_flatMap, shimCols_map hS]
  intro r
  induction r with
  | window r part sort fns ih =>
    simp only [Rel.mapExprs, Rel.aggShimsWith, ih, Rel.arity_mapExprs]
    split
    · simp only [shimWindow, Rel.mapExprs, guardExprs_fixed hf hgw]
    · rfl
  | aggregate r gs ms ih =>
    simp only [Rel.mapExprs, Rel.aggShimsWith, ih, hany]
    split
    · simp only [shimAggregate, Rel.mapExprs, hhs, List.length_map, guardExprs_map hS,
        guardExprs_fixed hf hgm]
    · rfl
  | _ => simp_all [Rel.mapExprs, Rel.aggShimsWith]

/-- **The written plan commutes with a lowering** (ruling 338, P1) that keeps columns
and the guards and blocks of the shims the checker writes. Each engine states the
latter of its `f` (C3); for the identity it is trivial. -/
theorem Rel.enginePlan_mapExprs {t : ProfileTable} {cat : Catalog} {f : Expr → Expr}
    (hf : ∀ i, f (.field i) = .field i)
    (hg : ∀ k ∈ aggShimKinds, ∀ c, f (k.guard c) = k.guard c)
    (hh : ∀ k ∈ aggShimKinds, ∀ m, k.cols (m.mapExpr f) = (k.cols m).map (Measure.mapExpr f))
    (r : Rel) : (r.mapExprs f).enginePlan t cat = (r.enginePlan t cat).mapExprs f := by
  simp only [Rel.enginePlan, Rel.aggShims, Rel.aggShimsWith_mapExprs hf hg hh, Rel.writeSorts_mapExprs]

/-- **`f` commutes with the value-blind calls** (`Ctor.valueBlind`: `NOT`, `IS NULL`, `AND`,
`OR`; ruling 340 F1): a lowering whose entries for them are native does
(`Lowering.lowerE_un_native`, `Lowering.lowerE_bin_native`). -/
def Expr.BlindHom (f : Expr → Expr) : Prop :=
  (∀ u a, (Functions.Ctor.un u).valueBlind = true → f (.un u a) = .un u (f a)) ∧
    ∀ b x y, (Functions.Ctor.bin b).valueBlind = true → f (.bin b x y) = .bin b (f x) (f y)

omit [Boxes.Ambient] in
/-- The nulls kind's block, the measure without its NULLs, maps with its measure under a
lowering that commutes with the value-blind calls. -/
theorem Measure.skipNulls_mapExpr {f : Expr → Expr} (hb : Expr.BlindHom f) (m : Measure) :
    (m.mapExpr f).skipNulls = m.skipNulls.mapExpr f := by
  have hn : ∀ a, f a.notNull = (f a).notNull := fun a => by
    simp only [Expr.notNull, hb.1 .not _ rfl, hb.1 .isNull _ rfl]
  cases hc : m.filter <;>
    simp [Measure.skipNulls, Measure.mapExpr, hc, hn, hb.2 .and _ _ rfl]

/-- The empty kind's block, the measure and a `COUNT` of the same values, maps with its
measure. -/
theorem AggShimKind.empty_cols_mapExpr (f : Expr → Expr) (m : Measure) :
    AggShimKind.empty.cols (m.mapExpr f) = (AggShimKind.empty.cols m).map (Measure.mapExpr f) :=
  rfl

/-- **A total lowering whose `=` is native keeps the empty kind's guard** (rulings 338 P1
and 340 F2): what each engine's C3 obligation reduces to for `AggShimKind.empty`. -/
theorem Lowering.lowerE_emptyGuard {p : Profile} {L : Lowering p} (hL : L.Total)
    (heq : L.nativeBin .eq = true) (v n : Nat) : L.lowerE (emptyGuard v n) = emptyGuard v n := by
  simp only [emptyGuard, Lowering.lowerE_ifThen hL, Lowering.lowerE_bin_native hL heq,
    Lowering.lowerE_field, Lowering.lowerE_lit]

/-! ## The plan the engine runs, back to the plan -/

omit [Boxes.Ambient] in
/-- `approx` reads `u` only at `approxOptions`: setting other options to the
reference's leaves it as it is. -/
theorem ProfileTable.approx_refAt_eq {u : ProfileTable} {os : List String}
    (hos : ∀ o ∈ os, o ∉ approxOptions) : (u.refAt os).approx = u.approx := by
  simp only [ProfileTable.approx, ProfileTable.refAt, List.filter_append, List.filter_filter]
  congr 2
  rw [List.filter_eq_nil_iff.mpr fun x _ => by
      simp only [Bool.and_eq_true, decide_eq_true_eq, not_and]
      exact fun ha ho => hos _ ho ha, List.nil_append]
  exact List.filter_congr fun x _ => by
    by_cases ha : x.2.1 ∈ approxOptions
    · have hn : x.2.1 ∉ os := fun ho => hos _ ho ha
      simp [ha, hn]
    · simp [ha]

/-- The shims' options and the sort options are none of `approxOptions`. -/
theorem written_not_approxOption {o : String} (ho : o ∈ sortOptions ∨ o ∈ aggShimOptions) :
    o ∉ approxOptions := by
  simp only [sortOptions, aggShimOptions, AggShimKind.optionsOf, aggShimKinds, AggShimKind.collect,
    collectOptions, AggShimKind.empty, emptyOptions, AggShimKind.nulls, List.flatMap_cons,
    List.flatMap_nil, List.append_nil, List.cons_append, List.nil_append, List.mem_cons,
    List.not_mem_nil, or_false] at ho
  rcases ho with (rfl | rfl) | rfl | rfl | rfl | rfl <;> simp [approxOptions, aggInterpreted]

/-- **The plan part of C2b's side condition** (ruling 340, W1), beside
`Engine.GuardFreePlan`: `r` is well-formed and keeps its loose subtractions without
`DISTINCT`, the issue analysis over the approximate results reports only assumed issues,
the lowered plan `r.mapExprs f` is well-formed, and every option it reads at which `u`, with
the reference's sorts and shims, moves off `approx u` has a basis there. Decidable
(`Engine.loweredPlanB`). -/
def Engine.LoweredPlan (u : ProfileTable) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (tk : String → List Kind) (f : Expr → Expr)
    (r : Rel) : Prop :=
  r.WF cat ∧ r.looseSubI = true ∧ (r.mayIssuesA cat A F T true false).all (·.1.assumed) = true ∧
    (r.mapExprs f).WF cat ∧
    ((r.mapExprs f).untransferredA (u.refSorts.refAt aggShimOptions)).all (fun o =>
      (((r.mapExprs f).absorbersA cat A F T tk (u.refSorts.refAt aggShimOptions)
        ((r.mapExprs f).untransferredA (u.refSorts.refAt aggShimOptions))).basis o).isSome) = true

/-- `Engine.LoweredPlan`, decided: the checker evaluates it on the plan and the lowered
plan it holds, and reports a failure as it does `Rel.checkWF`'s (ruling 340, W2). -/
def Engine.loweredPlanB (u : ProfileTable) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (tk : String → List Kind) (f : Expr → Expr)
    (r : Rel) : Bool :=
  let r' := r.mapExprs f
  let os := r'.untransferredA (u.refSorts.refAt aggShimOptions)
  r.checkWF cat && r.looseSubI && (r.mayIssuesA cat A F T true false).all (·.1.assumed) &&
    r'.checkWF cat &&
    -- The absorbers once, outside the per-option test.
    (let a := r'.absorbersA cat A F T tk (u.refSorts.refAt aggShimOptions) os; os.all fun o => (a.basis o).isSome)

theorem Engine.loweredPlanB_iff {u : ProfileTable} {cat : Catalog} {A : String → List AVal}
    {F : String → List Fact} {T : WindowKeys} {tk : String → List Kind} {f : Expr → Expr}
    {r : Rel} : Engine.loweredPlanB u cat A F T tk f r = true ↔ Engine.LoweredPlan u cat A F T tk f r := by
  simp only [Engine.loweredPlanB, Engine.LoweredPlan, Bool.and_eq_true, Rel.checkWF_iff, and_assoc]

/-- **The plan an engine runs, back to the plan** (#2539 C2b, rulings 334 and 338). The
engine runs `r'`, the plan the checker writes for its table `u` (`Rel.enginePlan`)
lowered by `f`. A result `u` allows for `r'`, with functions `u` allows, is one the
approximate table `approx u` allows for `r` with Lean's functions. The written layers
are peeled first, under `u` with the engine's functions, by their own soundness
(`Rel.AllowedI.written`): a shim answers for its options, at every measure it covers
(`Rel.Covered`, every plan for today's kinds). The bases are decided on `r'` minus the
written layers, `r.mapExprs f` (ruling 338), and the issue analysis runs on `r`.
Hypotheses:
* `f` keeps columns and the shims' guards, and commutes with the value-blind calls of the
  nulls kind's filter (`Expr.BlindHom`, `Rel.enginePlan_mapExprs`), and is exact with
  Lean's functions on `r`'s expressions (`Expr.MapExact`): each engine states both (C3);
* the plan clause `Engine.LoweredPlan`, decided by the checker (`Engine.loweredPlanB`):
  `r` and the lowered plan are well-formed, the issue analysis of `r` over `approx u`'s
  results reports only assumed issues, and every option the lowered plan reads at which `u`,
  with the reference's sorts and shims, moves off `approx u` has a basis;
* the data part: the catalog's preconditions and `r`'s size hypothesis, which the lowered
  plan keeps (`Rel.SmallAllI.mapExprs`, ruling 340). -/
theorem Rel.AllowedP.lowered {u : ProfileTable} (hn : u.HonoursNulls)
    (hq : ∀ b ∈ u.allows "agg.quant" "quantile_interp" [],
      b = "BETWEEN" ∨ b = "LINEAR" ∨ b = "LINEAR_DIFF")
    {cat : Catalog} (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys}
    (hT : T.SoundAllI u.approx cat) {tk : String → List Kind} (hk : cat.HasKinds tk)
    {f : Expr → Expr} (hf : ∀ i, f (.field i) = .field i)
    (hg : ∀ k ∈ aggShimKinds, ∀ c, f (k.guard c) = k.guard c) (hbh : Expr.BlindHom f)
    {r : Rel} (hsm : r.SmallAllI u.approx cat) (hp : Engine.LoweredPlan u cat A F T tk f r)
    (hx : Expr.MapExact f Impl.lean r.mappedExprs)
    {out : Relation} (h : ((r.enginePlan u cat).mapExprs f).AllowedP u cat out) :
    r.AllowedI u.approx Impl.lean cat out := by
  obtain ⟨hwf, hs, hm, hwl, hb⟩ := hp
  have hap := ProfileTable.approx_approx hq
  have hi : ∀ p, r.HasIssueAllI u.approx cat false p → p.1.assumed = true := fun p hp' => by
    simpa using List.all_eq_true.mp hm p (Rel.mayIssuesA_sound hap hcat hA hF hT hwf hsm p hp')
  have hsl := Rel.SmallAllI.mapExprs (.inr hap.noAggExtra) (u := false) hs hi hx hsm
  have he : (u.refSorts.refAt aggShimOptions).approx = u.approx := by
    rw [ProfileTable.approx_refAt_eq fun o ho => written_not_approxOption (.inr ho), ProfileTable.refSorts,
      ProfileTable.approx_refAt_eq fun o ho => written_not_approxOption (.inl ho)]
  have hq' : ∀ b ∈ (u.refSorts.refAt aggShimOptions).allows "agg.quant" "quantile_interp" [],
      b = "BETWEEN" ∨ b = "LINEAR" ∨ b = "LINEAR_DIFF" := by
    have hi : "quantile_interp" ∉ sortOptions ++ aggShimOptions := by
      simp [sortOptions, aggShimOptions, AggShimKind.optionsOf, aggShimKinds, AggShimKind.collect,
        collectOptions, AggShimKind.empty, emptyOptions, AggShimKind.nulls]
    rw [ProfileTable.refAt_allows_of_not_mem (fun h => hi (List.mem_append_right _ h)),
      ProfileTable.refSorts, ProfileTable.refAt_allows_of_not_mem (fun h => hi (List.mem_append_left _ h))]
    exact hq
  obtain ⟨J, hJ, h⟩ := h
  rw [← Rel.enginePlan_mapExprs hf hg (fun k hk m => by
    simp only [aggShimKinds, List.mem_cons, List.not_mem_nil, or_false] at hk
    rcases hk with rfl | rfl | rfl
    · simp only [AggShimKind.collect, List.map_cons, List.map_nil, Measure.skipNulls_mapExpr hbh]
      rfl
    · rfl
    · simp [AggShimKind.nulls, Measure.skipNulls_mapExpr hbh])] at h
  have h1 : (r.mapExprs f).AllowedP (u.refSorts.refAt aggShimOptions) cat out :=
    ⟨J, hJ.refSorts.refAt_aggShimOptions, Rel.AllowedI.written hn hJ hcat hwl h⟩
  have h2 := Rel.allowedI_approx_of_basis hq' hcat hA hF (he ▸ hT) hk hwl (he ▸ hsl) hb h1
  rw [he] at h2
  exact Rel.AllowedI.mapExprs (.inr hap.noAggExtra) (u := false) hs hi hx h2

end Substrait
