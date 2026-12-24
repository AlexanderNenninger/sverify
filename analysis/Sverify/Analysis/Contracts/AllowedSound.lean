import Sverify.Analysis.Contracts.Approx

/-!
# The analysis over every result the reference allows (rulings 377, 381, 382)

`Rel.aeval_sound_allSz` describes every row of every order (`Rel.OrderAllowed`).
`Rel.Allowed` allows more where a measure leaves its value open: a
`QUANTILE_CONT` any double between its neighbours, a black box or a `BIT_*` its
value over any order of the group's rows. The two relations differ at those
measures only, so the analysis describes every allowed result as well, case by
case, with no change to the analysis:

* each value a measure allows is in `Measure.abs` (`Measure.abs_sound_allowed`):
  the measure over a permutation of the group, which `Measure.abs` describes as it
  describes the group, a value between two inputs (`Bound.mem_between`) for
  `QUANTILE_CONT`, a member of the class for `MIN`, `MAX` and `QUANTILE_DISC`;
* the aggregate facts read only `MIN`, `MAX`, an integer `AVG`, `SUM` and
  `COUNT` (`pairFacts`, `ratioFacts`), whose allowed values are fixed, so no fact
  reads a black box's column (E4). `Rel.facts_sound_allI` (`Approx.lean`),
  `Rel.minRows_sound_allI` (`Plan.lean`) and `Rel.maxRowsK_sound_allowed` (here)
  give them.

`Rel.aeval_sound_allowedSz` takes window keys that are keys of every allowed
result (`WindowKeys.SoundAllI`); `Rel.keyedWindows_soundAllI` (`KeysAllowed.lean`)
gives the checker's. `contract_sound_allowed_unkeyed` is the contract over every
allowed result without them, with no side condition.
-/

namespace Substrait

variable [Boxes.Ambient]

/-- **The reference's table is approximate** in `ProfileTable.Approx`'s sense: it
is the reference's everywhere. -/
theorem ProfileTable.Approx.reference : Profile.reference.table.Approx where
  nulls _ _ := Iff.rfl
  noAggExtra := AggExtra.not_reference
  noMeasureExtra := MeasureExtra.not_reference
  quant b hb := by
    rw [reference_allows_quant, List.mem_singleton] at hb
    exact .inl hb

theorem Rel.Allowed.toI {cat : Catalog} {r : Rel} {out : Relation} (h : r.Allowed cat out) :
    r.AllowedI Profile.reference.table Impl.lean cat out :=
  (Rel.allowedI_reference cat r out).mpr h

/-! ## Measures -/

/-- `QUANTILE_CONT` allows NULL or a double between two of its values. -/
theorem AggFn.allowed_cont {num scale : Nat} {vs : List Value} {v : Value}
    (hv : (AggFn.quantile true num scale).Allowed vs v) :
    v = .null ∨ ∃ c l h, v = .float c ∧ .float l ∈ vs ∧ .float h ∈ vs ∧
      (c = l ∨ c = h ∨ (FloatCode.canon l ≤ FloatCode.canon c ∧ FloatCode.canon c ≤ FloatCode.canon h)) := by
  simp only [AggFn.Allowed] at hv
  split at hv
  · exact .inl hv
  · unfold contAllowed contAllowedOf at hv
    cases hn : contNeighbours num scale (sortVals vs) with
    | none => rw [hn] at hv; exact .inl hv
    | some t =>
      obtain ⟨l, h, w⟩ := t
      rw [hn] at hv
      obtain ⟨c, hc, hb⟩ := hv
      obtain ⟨hl, hh⟩ := contNeighbours_mem hn
      have hp := List.mergeSort_perm vs (fun a b => a.leT b)
      exact .inr ⟨c, l, h, hc, hp.mem_iff.mp hl, hp.mem_iff.mp hh, hb⟩

/-- **Every value a measure allows is in its abstract value.** -/
theorem Measure.abs_sound_allowed {env : List AVal} {fs : List Fact} {grp : Relation}
    (hall : ∀ y ∈ grp, EnvMem env y ∧ FactsHold fs y) {m : Measure} {v : Value}
    (hv : m.Allowed grp v) (nonEmpty : Bool := false)
    (hne : nonEmpty = true → grp ≠ [] := by simp) (rows : Option Nat := none)
    (hrows : ∀ n, rows = some n → grp.length ≤ n := by simp) :
    (m.abs env fs nonEmpty rows).Mem v := by
  obtain ⟨s, hp, hsort, hf⟩ := hv
  -- The measure over the order `s` of the group: `Measure.abs` describes it.
  have hall' : ∀ y ∈ s, EnvMem env y ∧ FactsHold fs y := fun y hy => hall y (hp.mem_iff.mp hy)
  have hs := Measure.abs_sound hall' m nonEmpty
    (fun hg h0 => hne hg (List.eq_nil_of_length_eq_zero (by rw [← hp.length_eq, h0]; rfl))) rows
    (fun n hn => hp.length_eq ▸ hrows n hn)
  by_cases hso : m.fn.sorts = true
  · have key : ∀ f : AggFn, f.sorts = true → ∀ vs v, f.Allowed vs v → v = f.apply vs := by
      intro f hf vs v h; cases f <;> simp_all [AggFn.sorts, AggFn.Allowed, AggFn.Picks, AggFn.classPick]
    have he : v = m.eval s := by
      rw [Measure.eval_sorts hso, mergeSort_eq_of_sorted (hsort hso)]; exact key _ hso _ _ hf
    rw [he]; exact hs
  have hsf : m.fn.sorts = false := by simpa using hso
  by_cases hq : ∃ num scale, m.fn = .quantile true num scale
  · -- A double between two inputs, which the argument's bound holds (#53).
    obtain ⟨num, scale, hfn⟩ := hq
    have hin : ∀ w ∈ m.inputs s, (m.arg.absD env fs).Mem w := by
      intro w hw
      obtain ⟨_, y, hy, rfl⟩ := Measure.mem_inputs hw
      exact Expr.absD_sound (hall' y hy).1 (hall' y hy).2 (ks := []) (by simp [KsHold]) m.arg
    rw [hfn] at hf
    unfold Measure.abs
    rw [hfn]
    dsimp only
    rcases AggFn.allowed_cont hf with rfl | ⟨c, l, h, rfl, hl, hh, hb⟩
    · rfl
    · obtain ⟨b, hb1, hlb, -⟩ := hin _ hl
      obtain ⟨b', hb2, hhb, -⟩ := hin _ hh
      rw [hb1] at hb2; cases hb2
      refine ⟨b, hb1, ?_, rfl⟩
      rcases hb with rfl | rfl | ⟨h1, h2⟩
      · exact hlb
      · exact hhb
      · exact Bound.mem_between hlb hhb (by rwa [NumKind.norm_float, NumKind.norm_float])
          (by rwa [NumKind.norm_float, NumKind.norm_float])
  · -- Its value over `s`, or for `MIN`, `MAX` and `QUANTILE_DISC` another member
    -- of that value's class (`AVal.mem_of_canonV_eq`).
    have hpick : ∀ f : AggFn, f.Allowed (m.inputs s) v →
        ¬(∃ num scale, f = .quantile true num scale) → f.Picks (m.inputs s) v := by
      intro f hf hq
      cases f with
      | quantile cont num scale =>
        cases cont
        · exact hf
        · exact absurd ⟨num, scale, rfl⟩ hq
      | _ => exact hf
    have hc := (hpick _ hf hq).canon
    rw [← Measure.eval_eq hsf] at hc
    exact AVal.mem_of_canonV_eq hc hs

theorem EnvMem.measures_allowed {env : List AVal} {fs : List Fact} {grp : Relation}
    (hall : ∀ y ∈ grp, EnvMem env y ∧ FactsHold fs y) {ms : List Measure} {vs : List Value}
    (hv : Forall2 (fun m v => m.Allowed grp v) ms vs) (nonEmpty : Bool := false)
    (hne : nonEmpty = true → grp ≠ [] := by simp) (rows : Option Nat := none)
    (hrows : ∀ n, rows = some n → grp.length ≤ n := by simp) :
    EnvMem (ms.map fun m => Measure.abs env fs m nonEmpty rows) vs := by
  intro j
  simp only [List.getD_eq_getElem?_getD, List.getElem?_map]
  rcases hv.getElem? j with ⟨m, v, hm, hb, hr⟩ | ⟨hm, hb⟩
  · simp only [hm, hb, Option.map_some, Option.getD_some]
    exact Measure.abs_sound_allowed hall hr nonEmpty hne rows hrows
  · simp [hm, hb, AVal.mem_top]

/-- A `SUM` or a `COUNT` allows only its value, which its `ratio` facts read. -/
theorem aggCol_eq_allowed {ms : List Measure} {grp : Relation} {k : Row} {vs : List Value}
    (hv : Forall2 (fun m v => m.Allowed grp v) ms vs) :
    ∀ i (m : Measure), ms[i]? = some m → (m.fn = .sum ∨ m.fn = .count) →
      (k ++ vs).getD (k.length + i) .null = m.eval grp := by
  intro i m hm hfn
  rw [getD_append_right']
  rcases hv.getElem? i with ⟨a, v, ha, hb, hr⟩ | ⟨ha, _⟩
  · rw [hm] at ha; cases ha
    simp only [List.getD_eq_getElem?_getD, hb, Option.getD_some]
    have hof : m.orderFree = true := by
      unfold Measure.orderFree; rcases hfn with h | h <;> rw [h] <;> rfl
    exact Measure.allowed_eq hof (by rcases hfn with h | h <;> rw [h] <;> nofun)
      (by rcases hfn with h | h <;> rw [h] <;> nofun) hr
  · rw [hm] at ha; cases ha

theorem mem_aggAllowed {gs : List Expr} {ms : List Measure} {rows out : Relation}
    {row : Row} (h : aggAllowed gs ms rows out) (hr : row ∈ out) :
    ∃ k vs grp, row = k ++ vs ∧ Forall2 (fun m v => m.Allowed grp v) ms vs ∧
      (∀ y ∈ grp, y ∈ rows) ∧ ((gs = [] ∧ k = []) ∨ ∃ x ∈ rows, k.canon = (groupKey gs x).canon) ∧
      (gs ≠ [] ∨ rows ≠ [] → grp ≠ []) ∧ grp.length ≤ rows.length := by
  unfold aggAllowed at h
  split at h
  · next hg =>
    obtain ⟨vs, rfl, hv⟩ := h
    rw [List.mem_singleton] at hr; subst hr
    exact ⟨[], row, rows, by simp, hv, fun _ hy => hy, .inl ⟨List.isEmpty_iff.mp hg, rfl⟩,
      fun hne => hne.elim (absurd (List.isEmpty_iff.mp hg)) id, Nat.le_refl _⟩
  · obtain ⟨ks, hks, h⟩ := h
    obtain ⟨k, hk, vs, rfl, hv⟩ := Forall2.mem_right h hr
    obtain ⟨_, hy, he⟩ := hks.class_mem hk
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hy
    refine ⟨_, vs, _, rfl, hv, fun y hy => (List.mem_filter.mp hy).1, .inr ⟨x, hx, he⟩,
      fun _ => List.ne_nil_of_mem (a := x) (List.mem_filter.mpr ⟨hx, by simp [he]⟩),
      List.length_filter_le _ _⟩

/-! ## Plans -/

/-- **Keyed row bounds hold on every allowed result**, given a key oracle sound there. -/
theorem Rel.maxRowsK_sound_allowed {cat : Catalog} (hcat : cat.WF) {T : WindowKeys}
    (hT : T.SoundAllI Profile.reference.table cat) :
    ∀ {r : Rel} {n : Nat}, r.WF cat → r.maxRowsK cat T = some n →
      ∀ {out : Relation}, r.Allowed cat out → out.length ≤ n
  | .read _, _, _, h, _, _ => by simp [maxRowsK] at h
  | .values _ _, _, _, h, _, ho => by
    simp only [maxRowsK, Option.some.injEq] at h; rw [ho.length_eq, h]; exact Nat.le_refl _
  | .filter r _, _, hw, h, _, ⟨i, hi, rfl⟩ => by
    simp only [maxRowsK] at h
    exact Nat.le_trans (List.length_filter_le _ _) (maxRowsK_sound_allowed hcat hT (r := r) hw.1 h hi)
  | .project r _, _, hw, h, _, ⟨i, hi, rfl⟩ | .emit r _, _, hw, h, _, ⟨i, hi, rfl⟩ => by
    simp only [maxRowsK] at h; simp only [List.length_map]
    exact maxRowsK_sound_allowed hcat hT (r := r) hw.1 h hi
  | .orderBy r _, _, hw, h, _, ⟨i, hi, hp, _⟩ => by
    simp only [maxRowsK] at h; rw [hp.length_eq]; exact maxRowsK_sound_allowed hcat hT (r := r) hw.1 h hi
  | .distinct r, _, hw, h, _, ⟨i, hi, _, hd, hp⟩ => by
    simp only [maxRowsK] at h; rw [hp.length_eq]
    exact Nat.le_trans hd.length_le (maxRowsK_sound_allowed hcat hT (r := r) hw h hi)
  | .semi r _ _ _, _, hw, h, _, ⟨i, _, hi, _, hp⟩ => by
    simp only [maxRowsK] at h; rw [hp.length_eq]
    exact Nat.le_trans (List.length_filter_le _ _) (maxRowsK_sound_allowed hcat hT (r := r) hw.1 h hi)
  | .window r _ _ _, _, hw, h, _, ⟨i, hi, s, hs, _, o, hp, ho⟩ => by
    simp only [maxRowsK] at h
    rw [hp.length_eq, windowRowsA_length ho, hs.length_eq]
    exact maxRowsK_sound_allowed hcat hT (r := r) hw.1 h hi
  | .fetch r _ cnt, n, hw, h, _, ⟨i, hi, rfl⟩ => by
    cases cnt with
    | none =>
      simp only [maxRowsK] at h
      have := maxRowsK_sound_allowed hcat hT (r := r) hw h hi
      simp only [List.length_drop]; omega
    | some k =>
      cases hr : r.maxRowsK cat T with
      | none =>
        simp only [maxRowsK, hr, Option.some.injEq] at h
        subst h; simp only [List.length_take]; exact Nat.min_le_left _ _
      | some m =>
        simp only [maxRowsK, hr, Option.some.injEq] at h
        subst h
        have := maxRowsK_sound_allowed hcat hT (r := r) hw hr hi
        simp only [List.length_take, List.length_drop]; omega
  | .cross a b, n, hw, h, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [maxRowsK, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨na, ha, nb, hb, rfl⟩ := h
    rw [hp.length_eq, length_crossRows]
    exact Nat.mul_le_mul (maxRowsK_sound_allowed hcat hT hw.1 ha hx)
      (maxRowsK_sound_allowed hcat hT hw.2 hb hy)
  | .join a b .inner on, n, hw, h, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [maxRowsK] at h
    rw [hp.length_eq]
    split at h
    · -- Each left row has at most one partner.
      rename_i hk
      have hkey : KeyOn (Rel.joinCols cat a b on) y := by
        simpa using hT b _ [] hk hw.2.1 hy.toI
      have hd : determines on (a.arity cat) (Rel.joinCols cat a b on) = true := by
        simp [determines, Rel.joinCols, List.all_filter]
      simp only [crossRows, List.filter_flatMap]
      refine Nat.le_trans (length_flatMap_le (k := 1) fun r hr =>
        partners_le_one (Rel.AllowedI.arity hcat hw.1 hx.toI r hr) hkey hd) ?_
      rw [Nat.mul_one]; exact maxRowsK_sound_allowed hcat hT hw.1 h hx
    · simp only [Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
      obtain ⟨na, ha, nb, hb, rfl⟩ := h
      exact Nat.le_trans (List.length_filter_le _ _)
        (by rw [length_crossRows]
            exact Nat.mul_le_mul (maxRowsK_sound_allowed hcat hT hw.1 ha hx)
              (maxRowsK_sound_allowed hcat hT hw.2.1 hb hy))
  | .join _ _ .left _, _, _, h, _, _ => by simp [maxRowsK] at h
  | .unionAll a b, n, hw, h, _, ⟨x, y, hx, hy, hp⟩ => by
    simp only [maxRowsK, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨na, ha, nb, hb, rfl⟩ := h
    rw [hp.length_eq, List.length_append]
    exact Nat.add_le_add (maxRowsK_sound_allowed hcat hT hw.1 ha hx)
      (maxRowsK_sound_allowed hcat hT hw.2.1 hb hy)
  | .aggregate r gs _, n, hw, h, _, ⟨i, hi, o, hp, ho⟩ => by
    simp only [maxRowsK] at h
    rw [hp.length_eq]
    unfold aggAllowed at ho
    split at h
    · rename_i hg
      simp only [Option.some.injEq] at h; subst h
      simp only [hg, ite_true] at ho
      obtain ⟨_, rfl, _⟩ := ho; exact Nat.le_refl _
    · rename_i hg
      simp only [hg, Bool.false_eq_true, ite_false] at ho
      obtain ⟨ks, hks, ho⟩ := ho
      rw [← ho.length_eq]
      exact Nat.le_trans hks.length_le (by simpa using maxRowsK_sound_allowed hcat hT (r := r) hw.1 h hi)
  | .unnest _ _, _, _, h, _, _ => by simp [maxRowsK] at h


mutual
/-- **The abstract interpreter describes every row of every allowed result**,
given window keys that are keys there. -/
theorem Rel.aeval_sound_allowedSzWith {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys}
    (hT : T.SoundAllI Profile.reference.table cat) {L : String → Nat}
    (hL : ∀ t, L t ≤ (cat t).rows.length) {sz : Bool} :
    ∀ {r : Rel}, r.WF cat → (sz = true → r.SmallAllI Profile.reference.table cat) →
      ∀ {out : Relation}, r.Allowed cat out → ∀ row ∈ out, EnvMem (r.aeval cat A F T sz false L) row
  | .read t, _, _, _, h, row, hr =>
      useFacts_sound (hF t row (h.mem_iff.mp hr)) ((hA t row (h.mem_iff.mp hr)).fit _)
  | .values _ _, _, _, _, h, _, hr => EnvMem.ofRows _ (h.mem_iff.mp hr)
  | .filter r c, hwf, hsz, _, ⟨i, hi, rfl⟩, row, hr => by
      rw [List.mem_filter] at hr
      exact useFacts_sound ((Rel.facts_sound_allI .reference hcat hF hT
        hwf.1 hi.toI row hr.1).append (c.factsOf_sound hr.2))
        (Expr.refine_sound _ c (aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 hsz hi row hr.1) hr.2)
  | .project r es, hwf, hsz, _, ⟨i, hi, rfl⟩, row, hr => by
      obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hr
      have hm := aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 hsz hi x hx
      have hrp := ratioPart_sound_allowedSzWith hcat hA hF hT hL hwf.1 hsz hi x hx
      exact hm.append (hm.mapF ((Rel.facts_sound_allI .reference hcat hF
        hT hwf.1 hi.toI x hx).append hrp) es)
        (by rw [aeval_length hwf.1, Rel.AllowedI.arity hcat hwf.1 hi.toI x hx])
  | .emit r m, hwf, hsz, _, ⟨i, hi, rfl⟩, row, hr => by
      obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hr
      exact (aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 hsz hi x hx).emit m
  | .cross a b, hwf, hsz, _, ⟨x, y, hx, hy, h⟩, row, hr => by
      obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp (h.mem_iff.mp hr)
      exact (aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 (fun h => (hsz h).1) hx u hu).append
        (aeval_sound_allowedSzWith hcat hA hF hT hL hwf.2 (fun h => (hsz h).2) hy v hv)
        (by rw [aeval_length hwf.1, Rel.AllowedI.arity hcat hwf.1 hx.toI u hu])
  | .join a b .inner on, hwf, hsz, _, ⟨x, y, hx, hy, h⟩, row, hr => by
      obtain ⟨hc, ht⟩ := List.mem_filter.mp (h.mem_iff.mp hr)
      obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp hc
      exact Expr.refine_sound _ on
        ((aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 (fun h => (hsz h).1) hx u hu).append
          (aeval_sound_allowedSzWith hcat hA hF hT hL hwf.2.1 (fun h => (hsz h).2) hy v hv)
          (by rw [aeval_length hwf.1, Rel.AllowedI.arity hcat hwf.1 hx.toI u hu])) ht
  | .join a b .left on, hwf, hsz, _, ⟨x, y, hx, hy, h⟩, row, hr => by
      obtain ⟨u, hu, h⟩ := List.mem_flatMap.mp (h.mem_iff.mp hr)
      have hum := aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 (fun h => (hsz h).1) hx u hu
      have hl : (a.aeval cat A F T sz false L).length = u.length := by
        rw [aeval_length hwf.1, Rel.AllowedI.arity hcat hwf.1 hx.toI u hu]
      obtain ⟨v, rfl, hv⟩ := EnvMem.leftJoinRow
        (fun v hv => aeval_sound_allowedSzWith hcat hA hF hT hL hwf.2.1 (fun h => (hsz h).2) hy v hv)
        (Rel.minRows_sound_allI hL hy.toI) h
      exact hum.append hv hl
  | .fetch r _ cnt, hwf, hsz, _, ⟨i, hi, rfl⟩, row, hr => by
      have := aeval_sound_allowedSzWith hcat hA hF hT hL (r := r) hwf hsz hi
      cases cnt with
      | none => exact this row (List.mem_of_mem_drop hr)
      | some _ => exact this row (List.mem_of_mem_drop (List.mem_of_mem_take hr))
  | .semi a _ _ _, hwf, hsz, _, ⟨x, _, hx, _, h⟩, row, hr =>
      aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 (fun h => (hsz h).1) hx row
        (List.mem_filter.mp (h.mem_iff.mp hr)).1
  | .orderBy r _, hwf, hsz, _, ⟨i, hi, h, _⟩, row, hr =>
      aeval_sound_allowedSzWith hcat hA hF hT hL (r := r) hwf.1 hsz hi row (h.mem_iff.mp hr)
  | .distinct r, hwf, hsz, _, ⟨i, hi, _, hd, h⟩, row, hr => by
      obtain ⟨y, hy, he⟩ := hd.class_mem (h.mem_iff.mp hr)
      exact (aeval_sound_allowedSzWith hcat hA hF hT hL (r := r) hwf hsz hi y hy).of_canon he
  | .unnest r c, hwf, hsz, _, ⟨i, hi, h⟩, row, hr => by
      obtain ⟨x, hx, h⟩ := List.mem_flatMap.mp (h.mem_iff.mp hr)
      obtain ⟨_, v, hc, hv, rfl⟩ := mem_unnestRow h
      exact (aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 hsz hi x hx).set_elem hc hv
  | .aggregate r gs ms, hwf, hsz, _, ⟨i, hi, o, h, ho⟩, row, hr => by
      obtain ⟨k, vs, grp, rfl, hv, hgrp, hk, hne, hglen⟩ := mem_aggAllowed ho (h.mem_iff.mp hr)
      have hfacts := fun y (hy : y ∈ i) => Rel.facts_sound_allI .reference hcat hF
        hT hwf.1 hi.toI y hy
      have hall : ∀ y ∈ grp, EnvMem (r.aeval cat A F T sz false L) y ∧ FactsHold (r.facts cat F T) y :=
        fun y hy => ⟨aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 (fun h => (hsz h).2) hi y (hgrp y hy),
          hfacts y (hgrp y hy)⟩
      have hm := EnvMem.measures_allowed hall hv (aggNonEmpty gs (r.minRows L))
        (fun hg => hne (aggNonEmpty_ne hg (Rel.minRows_sound_allI hL hi.toI)))
        (rows := r.maxRowsK cat T) (fun n hn => Nat.le_trans hglen
          (Rel.maxRowsK_sound_allowed hcat hT hwf.1 hn hi))
      rcases hk with ⟨rfl, rfl⟩ | ⟨x, hx, he⟩
      · exact EnvMem.append (by intro j; simp [AVal.mem_top]) hm (by simp)
      · exact ((EnvMem.mapD (aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 (fun h => (hsz h).2) hi x hx)
          (hfacts x hx) gs).of_canon he).append hm
          (by rw [Row.length_of_canon he]; simp [groupKey])
  | .unionAll a b, hwf, hsz, _, ⟨x, y, hx, hy, h⟩, row, hr => by
      rcases List.mem_append.mp (h.mem_iff.mp hr) with h | h
      · exact (aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 (fun h => (hsz h).1) hx row h).zip_left
      · exact (aeval_sound_allowedSzWith hcat hA hF hT hL hwf.2.1 (fun h => (hsz h).2) hy row h).zip_right
  | .window r _ _ fns, hwf, hsz, _, ⟨i, hi, s, hp, hs, o, h, ho⟩, row, hr => by
      obtain ⟨b, x, a, vs, hsplit, rfl, hvs, _, _, hin⟩ := mem_windowRowsA_sorted hs ho (h.mem_iff.mp hr)
      refine EnvMem.of_canon ?_ (WinFn.allowed_canon_row hvs)
      have hall : ∀ y, (y = x ∨ y ∈ b ∨ y ∈ a) → EnvMem (r.aeval cat A F T sz false L) y :=
        fun y hy => aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 (fun h => (hsz h).2) hi y
          (hp.mem_iff.mp (hin y hy))
      have hn : sz = true → b.length + 1 + a.length < 2 ^ 62 := by
        intro hz
        have hl := hp.length_eq
        rw [hsplit] at hl
        simp only [List.length_append, List.length_cons] at hl
        have := (hsz hz).1 i hi.toI
        omega
      have hrows : ∀ n, r.maxRowsK cat T = some n → b.length + 1 + a.length ≤ n := fun n hm => by
        have hl := hp.length_eq
        rw [hsplit] at hl
        simp only [List.length_append, List.length_cons] at hl
        have := Rel.maxRowsK_sound_allowed hcat hT hwf.1 hm hi
        omega
      exact (hall x (.inl rfl)).append (EnvMem.window hall hn fns _ hrows)
        (by rw [aeval_length hwf.1, Rel.AllowedI.arity hcat hwf.1 hi.toI x (hp.mem_iff.mp (hin x (.inl rfl)))])

theorem Rel.ratioPart_sound_allowedSzWith {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys}
    (hT : T.SoundAllI Profile.reference.table cat) {L : String → Nat}
    (hL : ∀ t, L t ≤ (cat t).rows.length) {sz : Bool} :
    ∀ {r : Rel}, r.WF cat → (sz = true → r.SmallAllI Profile.reference.table cat) →
      ∀ {out : Relation}, r.Allowed cat out → ∀ row ∈ out,
        FactsHold (r.ratioPart cat A F T sz false L) row
  | .aggregate r gs ms, hwf, hsz, _, ⟨i, hi, o, h, ho⟩, row, hr => by
      obtain ⟨k, vs, grp, rfl, hv, hgrp, hk, -⟩ := mem_aggAllowed ho (h.mem_iff.mp hr)
      have hkl : k.length = gs.length := by
        rcases hk with ⟨rfl, rfl⟩ | ⟨x, _, he⟩
        · rfl
        · rw [Row.length_of_canon he]; simp [groupKey]
      exact ratioFacts_sound_ofP (hkl ▸ aggCol_eq_allowed hv) fun y hy =>
        ⟨aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 (fun h => (hsz h).2) hi y (hgrp y hy),
          Rel.facts_sound_allI .reference hcat hF hT hwf.1 hi.toI y
            (hgrp y hy)⟩
  | .window r part _ fns, hwf, hsz, _, ⟨i, hi, s, hp, hs, o, h, ho⟩, row, hr => by
      obtain ⟨b, x, a, vs, -, rfl, hvs, _, _, hin⟩ := mem_windowRowsA_sorted hs ho (h.mem_iff.mp hr)
      refine winRatioFacts_sound (pb := b.filter (samePart part x)) (pa := a.filter (samePart part x))
        (Rel.AllowedI.arity hcat hwf.1 hi.toI x (hp.mem_iff.mp (hin x (.inl rfl))))
        (fun k m sort fr hk hpick => ?_) fun y hy => ?_
      · rcases hvs.getElem? k with ⟨f, v, hf, hv, hfv⟩ | ⟨hf, -⟩
        · rw [hk] at hf; cases hf
          simp only [WinFn.Allowed, hpick, Bool.false_eq_true, ite_false] at hfv
          rw [hv, hfv]
        · rw [hk] at hf; cases hf
      · have hy' := hp.mem_iff.mp (hin y (mem_frame_sides hy))
        exact ⟨aeval_sound_allowedSzWith hcat hA hF hT hL hwf.1 (fun h => (hsz h).2) hi y hy',
          Rel.facts_sound_allI .reference hcat hF hT hwf.1 hi.toI y hy'⟩
  | .read _, _, _, _, _, _, _ | .values _ _, _, _, _, _, _, _ | .filter _ _, _, _, _, _, _, _
  | .project _ _, _, _, _, _, _, _ | .emit _ _, _, _, _, _, _, _ | .cross _ _, _, _, _, _, _, _
  | .join _ _ _ _, _, _, _, _, _, _ | .fetch _ _ _, _, _, _, _, _, _
  | .unionAll _ _, _, _, _, _, _, _
  | .semi _ _ _ _, _, _, _, _, _, _ | .orderBy _ _, _, _, _, _, _, _ | .distinct _, _, _, _, _, _, _
  | .unnest _ _, _, _, _, _, _, _ => fun f hf => by simp [ratioPart] at hf
end

/-- `Rel.aeval_sound_allowedSzWith` with no lower bound on the tables' rows. -/
theorem Rel.aeval_sound_allowedSz {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys}
    (hT : T.SoundAllI Profile.reference.table cat) {sz : Bool} :
    ∀ {r : Rel}, r.WF cat → (sz = true → r.SmallAllI Profile.reference.table cat) →
      ∀ {out : Relation}, r.Allowed cat out → ∀ row ∈ out, EnvMem (r.aeval cat A F T sz) row :=
  Rel.aeval_sound_allowedSzWith hcat hA hF hT (L := fun _ => 0) (fun _ => Nat.zero_le _)

/-- `Rel.aeval_sound_allowedSz` without the size hypothesis's bounds (`sz = false`). -/
theorem Rel.aeval_sound_allowed {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row)
    {r : Rel} (hwf : r.WF cat) {out : Relation} (h : r.Allowed cat out) :
    ∀ row ∈ out, EnvMem (r.aeval cat A F .none) row :=
  Rel.aeval_sound_allowedSz hcat hA hF (WindowKeys.none_soundAllI _ cat) (sz := false) hwf nofun h

/-! ## Row caps -/

/-- On tables within their caps, every allowed result of a plan is one of the
plan with capped reads (`Rel.capReads`), as `Rel.orderAllowed_capReads` has it
for every order. -/
theorem Rel.allowed_capReads {caps : String → Option Nat} {cat : Catalog}
    (hc : ∀ t n, caps t = some n → (cat t).rows.length ≤ n) :
    ∀ {r : Rel} {out : Relation}, r.Allowed cat out → (r.capReads caps).Allowed cat out
  | .read t, out, h => by
    unfold capReads
    split
    · rename_i n hn
      refine ⟨out, h, ?_⟩
      simp only [List.drop_zero]
      exact (List.take_of_length_le (h.length_eq ▸ hc t n hn)).symm
    · exact h
  | .values _ _, _, h => h
  | .filter r _, _, ⟨i, hi, h⟩ | .project r _, _, ⟨i, hi, h⟩ | .emit r _, _, ⟨i, hi, h⟩ =>
    ⟨i, allowed_capReads hc (r := r) hi, h⟩
  | .fetch r _ _, _, ⟨i, hi, h⟩ => ⟨i, allowed_capReads hc (r := r) hi, h⟩
  | .cross a b, _, ⟨x, y, hx, hy, h⟩ | .unionAll a b, _, ⟨x, y, hx, hy, h⟩
  | .semi a b _ _, _, ⟨x, y, hx, hy, h⟩ =>
    ⟨x, y, allowed_capReads hc (r := a) hx, allowed_capReads hc (r := b) hy, h⟩
  | .join a b .inner _, _, ⟨x, y, hx, hy, h⟩ =>
    ⟨x, y, allowed_capReads hc (r := a) hx, allowed_capReads hc (r := b) hy, h⟩
  | .join a b .left _, _, ⟨x, y, hx, hy, h⟩ => by
    refine ⟨x, y, allowed_capReads hc (r := a) hx, allowed_capReads hc (r := b) hy, ?_⟩
    rw [capReads_arity]; exact h
  | .window r _ _ _, _, ⟨i, hi, h⟩ => ⟨i, allowed_capReads hc (r := r) hi, h⟩
  | .orderBy r _, _, ⟨i, hi, h⟩ => ⟨i, allowed_capReads hc (r := r) hi, h⟩
  | .distinct r, _, ⟨i, hi, h⟩ | .unnest r _, _, ⟨i, hi, h⟩ =>
    ⟨i, allowed_capReads hc (r := r) hi, h⟩
  | .aggregate r _ _, _, ⟨i, hi, h⟩ => ⟨i, allowed_capReads hc (r := r) hi, h⟩

/-! ## Contracts -/

/-- **A plan whose every column the analysis without window keys shows certainly
TRUE is TRUE on every row of every result the reference allows.** -/
theorem Rel.allowed_true {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {Q : Rel} (hQ : Q.WF cat)
    (hproved : (Q.aeval cat A F .none).all AVal.certainlyTrue = true) :
    ∀ {out : Relation}, Q.Allowed cat out → ∀ row ∈ out, ∀ v ∈ row, v = .bool true := by
  intro out hout row hrow v hv
  have hm := Q.aeval_sound_allowed hcat hA hF hQ hout row hrow
  obtain ⟨j, hj, rfl⟩ := List.getElem_of_mem hv
  have hlen : j < (Q.aeval cat A F .none).length := by
    rw [Rel.aeval_length hQ, ← Rel.AllowedI.arity hcat hQ hout.toI row hrow]; exact hj
  have hc := List.all_eq_true.mp hproved _ (List.getElem_mem hlen)
  have := hm j
  simp only [List.getElem?_eq_getElem hlen, Option.getD_some, List.getD,
    List.getElem?_eq_getElem hj] at this
  exact AVal.certainlyTrue_mem hc this

/-- **Contract soundness on every allowed result**, without a side condition:
where the analysis without window keys shows every column of `Q` certainly
TRUE, every postcondition holds on every row of every result the reference
allows, whichever values its open measures take (rulings 377, 381, 382). -/
theorem contract_sound_allowed_unkeyed {cat : Catalog} (hcat : cat.WF) {S : String → List AVal}
    {pre : String → List Expr} {Q : Rel}
    (hS : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (S t) row)
    (hpre : ∀ t, ∀ row ∈ (cat t).rows, ∀ e ∈ pre t, (e.eval row).isTrue = true)
    (hQ : Q.WF cat)
    (hproved : (Q.aeval cat (fun t => tableEnv (S t) (pre t))
      (fun t => (pre t).flatMap Expr.factsOf) .none).all AVal.certainlyTrue = true) :
    ∀ {out : Relation}, Q.Allowed cat out → ∀ row ∈ out, ∀ v ∈ row, v = .bool true :=
  Q.allowed_true hcat (fun t row h => tableEnv_sound (hS t row h) (hpre t row h))
    (fun t row h f hf => by
      simp only [List.mem_flatMap] at hf
      obtain ⟨e, he, hf⟩ := hf
      exact Expr.factsOf_sound e (hpre t row h e he) f hf) hQ hproved

end Substrait
