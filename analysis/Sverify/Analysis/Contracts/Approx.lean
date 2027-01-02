import Sverify.Analysis.Contracts.Sound
import Sverify.Core.AllowedP

/-!
# The analysis over an engine's approximate choices (#2539 C1)

`Rel.AllowedI t Impl.lean` is what a table `t` allows a plan: the reference's
results, with the engine's choices at the options `AggFn.AllowedP` interprets
(`sum_order`, `stat_algo`, `quantile_interp`) and at `window_sum_algo`. Where `t`
is the reference's elsewhere (`ProfileTable.Approx`), the analysis with
`approx := true` describes every row of every such result, as it describes every
row of every order the reference allows (`Rel.aeval_sound_allSz`). The row bounds
in `Plan.lean` (`Rel.minRows_sound_allI`, `Rel.maxRows_sound_allI`) hold for any
table and implementation.

`WindowKeys.none` satisfies `WindowKeys.SoundAllI` for any table. For the
reference table, `KeysAllowed.lean` proves this for the analysis's own keys.
-/

namespace Substrait

variable [Boxes.Ambient]

/-- What the analysis needs of a table to describe what it allows with
`approx := true`: the reference's NULL placement at every sort key, no
behaviour beyond the reference's at an aggregate option `AggFn.AllowedP` does not
interpret (`AggExtra`) or at `agg_nulls` (`MeasureExtra`, D78), and only the modelled interpolations of `QUANTILE_CONT`. -/
structure ProfileTable.Approx (t : ProfileTable) : Prop where
  nulls : ∀ k nf, NullOk t k nf ↔ NullOk Profile.reference.table k nf
  noAggExtra : ∀ f q vs, ¬AggExtra t f q vs
  noMeasureExtra : ∀ m rows I, ¬MeasureExtra t m rows I
  quant : ∀ b ∈ t.allows "agg.quant" "quantile_interp" [],
    b = "BETWEEN" ∨ b = "LINEAR" ∨ b = "LINEAR_DIFF"

/-- Under the reference's NULL placement, a sort `t` allows is `sortLe`'s. -/
theorem ProfileTable.Approx.sorted {t : ProfileTable} (ht : t.Approx) {keys : List SortKey}
    {out : Relation} (h : NullsSortedP t keys out) : out.Pairwise (sortLe keys · · = true) :=
  let ⟨nfs, hn, hs⟩ := h
  (NullsSortedP.reference keys out).mp ⟨nfs, Forall2.imp (fun k nf h => (ht.nulls k nf).mp h) hn, hs⟩

/-- The window keys are keys of every result `t` allows their input. -/
def WindowKeys.SoundAllI (T : WindowKeys) (t : ProfileTable) (cat : Catalog) : Prop :=
  ∀ r part sort, T r part sort = true → r.WF cat → ∀ {i : Relation}, r.AllowedI t Impl.lean cat i →
    KeyOn (part ++ sort.map (·.col)) i

theorem WindowKeys.none_soundAllI (t : ProfileTable) (cat : Catalog) :
    WindowKeys.none.SoundAllI t cat :=
  fun _ _ _ h => by simp [WindowKeys.none] at h

/-- The size hypothesis (`Rel.SmallAll`) on every result `t` allows: every relation a
window or an aggregate reads is as small as `Rel.Small` asks. -/
def Rel.SmallAllI (t : ProfileTable) (cat : Catalog) : Rel → Prop
  | .read _ | .values _ _ => True
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ => r.SmallAllI t cat
  | .aggregate r _ _ => (∀ i, r.AllowedI t Impl.lean cat i → i.length < 2 ^ 63) ∧ r.SmallAllI t cat
  | .cross a b | .join a b _ _ | .unionAll a b | .semi a b _ _ => a.SmallAllI t cat ∧ b.SmallAllI t cat
  | .window r _ _ _ => (∀ i, r.AllowedI t Impl.lean cat i → i.length < 2 ^ 62) ∧ r.SmallAllI t cat

/-! ## Windows -/

/-- A row of a window's output under `t`, as `mem_windowRowsA_sorted` gives one of the
reference's: the input split around the row, with each function's value one
`WinFn.AllowedP` allows. -/
theorem mem_windowRowsP_sorted {t : ProfileTable} {part : List Nat} {sort : List SortKey}
    {fns : List WinFn} {s o : Relation} {row : Row} (hs : s.Pairwise (sortLe sort · · = true))
    (ho : windowRowsP t part fns [] s o) (h : row ∈ o) :
    ∃ b x a vs, s = b ++ x :: a ∧ row = x ++ vs ∧
      Forall2 (fun f v => f.AllowedP t (b.filter (samePart part x)) x (a.filter (samePart part x)) v)
        fns vs ∧
      (∀ y ∈ b, sortLe sort y x = true) ∧ (∀ y ∈ a, sortLe sort x y = true) ∧
      ∀ y, (y = x ∨ y ∈ b ∨ y ∈ a) → y ∈ s := by
  obtain ⟨b, x, a, vs, he, rfl, hv⟩ := mem_windowRowsWith ho h
  rw [List.nil_append] at he
  have hs' := hs
  rw [he, List.pairwise_append, List.pairwise_cons] at hs'
  refine ⟨b, x, a, vs, he, rfl, hv, fun y hy => hs'.2.2 y hy x (by simp), fun y hy => hs'.2.1.1 y hy,
    fun y hy => ?_⟩
  rw [he]; rcases hy with rfl | hy | hy <;> simp [*]

/-! ## Measures -/

omit [Boxes.Ambient] in
theorem AVal.double_mem_null : AVal.double.Mem .null := by simp [AVal.Mem, AVal.double]

omit [Boxes.Ambient] in
theorem AVal.double_mem_float (c : Int) : AVal.double.Mem (.float c) := by
  simp [AVal.Mem, AVal.double, AVal.MemNum, Bound.mem_top]

omit [Boxes.Ambient] in
theorem contAllowedOf_kind {nb : Option (Int × Int × Int)} {v : Value} (h : contAllowedOf nb v) :
    v = .null ∨ ∃ c, v = .float c := by
  unfold contAllowedOf at h
  split at h
  · obtain ⟨c, rfl, -⟩ := h; exact .inr ⟨c, rfl⟩
  · exact .inl h

omit [Boxes.Ambient] in
theorem QuantInterp.kind {b : Behaviour} {num scale : Nat} {vs : List Value} {v : Value}
    (hb : b = "BETWEEN" ∨ b = "LINEAR" ∨ b = "LINEAR_DIFF") (h : QuantInterp b num scale vs v) :
    v = .null ∨ ∃ c, v = .float c := by
  rcases hb with rfl | rfl | rfl
  · exact contAllowedOf_kind h
  · simp only [QuantInterp] at h
    rcases h with h | h
    · exact contAllowedOf_kind h
    · unfold contLinearExtra at h
      split at h
      · rcases h with rfl | rfl <;> exact .inr ⟨_, rfl⟩
      · exact h.elim
  · simp only [QuantInterp] at h
    rcases h with h | h
    · exact contAllowedOf_kind h
    · unfold contDiffExtra at h
      split at h
      · rcases h with ⟨rfl, -⟩ | ⟨rfl, -⟩ <;> exact .inr ⟨_, rfl⟩
      · exact h.elim

/-- **A measure's value under an approximate table is in `Measure.absA`'s description**,
for the rows of a group described by `env` and `fs`: a double `SUM` or `AVG` some
double, a continuous quantile a double or NULL, a statistic anything, and every other
measure as the reference's (`Measure.abs_sound`, over the order of the group the
table took). -/
theorem Measure.absA_sound_approx {t : ProfileTable} (ht : t.Approx) {env : List AVal}
    {fs : List Fact} {grp : Relation} (hall : ∀ y ∈ grp, EnvMem env y ∧ FactsHold fs y)
    (m : Measure) (nonEmpty : Bool) (hne : nonEmpty = true → grp ≠ []) (rows : Option Nat)
    (hrows : ∀ n, rows = some n → grp.length ≤ n) {v : Value}
    (hv : m.AllowedP t Impl.lean grp v) : (m.absA env fs nonEmpty rows true).Mem v := by
  suffices hs : ∀ w, m.PickP t Impl.lean grp w → (m.absA env fs nonEmpty rows true).Mem w from
    let ⟨_, hw, he⟩ := hv.canon
    AVal.mem_of_canonV_eq he (hs _ hw)
  clear hv v
  intro v ⟨s, hp, hsort, hf⟩
  have hf := (hf.resolve_right fun hk => ht.noMeasureExtra _ _ _ hk.1).resolve_right (ht.noAggExtra _ _ _)
  have halls : ∀ y ∈ s, EnvMem env y ∧ FactsHold fs y := fun y hy => hall y (hp.mem_iff.mp hy)
  have hnes : nonEmpty = true → s ≠ [] := fun hg h0 =>
    hne hg (List.eq_nil_of_length_eq_zero (by rw [← hp.length_eq, h0]; rfl))
  have hrowss : ∀ n, rows = some n → s.length ≤ n := fun n hn => hp.length_eq ▸ hrows n hn
  -- Every measure the table does not interpret picks as the reference does, over `s`.
  have hpicks : m.fn.Picks (m.inputs s) v → (m.abs env fs nonEmpty rows).Mem v := by
    intro hpk
    have hev : m.eval s = m.fn.apply (m.inputs s) := by
      by_cases hso : m.fn.sorts = true
      · have hm : s.mergeSort (sortLe m.sort) = s :=
          List.mergeSort_of_pairwise (ht.sorted (hsort hso))
        unfold Measure.eval
        split <;> simp_all [AggFn.sorts]
      · exact Measure.eval_eq (by simpa using hso) s
    have hm := Measure.abs_sound halls m nonEmpty hnes rows hrowss
    rw [hev] at hm
    rcases hpk with h | ⟨_, hc, _⟩
    · rw [h]; exact hm
    · exact AVal.mem_of_canonV_eq hc hm
  -- A value exists where the group has one and nothing is filtered.
  have hval : (nonEmpty && m.filter.isNone && !(m.arg.absD env fs).null) = true → m.inputs s ≠ [] := by
    intro hv
    simp only [Bool.and_eq_true, Option.isNone_iff_eq_none, Bool.not_eq_true'] at hv
    exact Measure.inputs_ne_nil halls (hnes hv.1.1) hv.1.2 hv.2
  cases hfn : m.fn with
  | fsum | avg =>
    simp only [AggFn.AllowedChoice, hfn] at hf
    simp only [Measure.absA, hfn]
    split at hf
    · next h0 =>
      subst hf
      cases hb : (nonEmpty && m.filter.isNone && !(m.arg.absD env fs).null)
      · simp [AVal.Mem]
      · exact absurd h0 (hval hb)
    · obtain ⟨_, _, c, _, rfl⟩ := hf
      simp [AVal.Mem, AVal.MemNum, Bound.mem_top]
  | quantile cont num scale =>
    cases cont with
    | false =>
      simp only [AggFn.AllowedChoice, hfn] at hf
      simp only [Measure.absA, hfn]
      exact hpicks (hfn ▸ hf)
    | true =>
      simp only [AggFn.AllowedChoice, hfn] at hf
      simp only [Measure.absA, hfn]
      split at hf
      · subst hf; exact AVal.double_mem_null
      · obtain ⟨b, hb, hq⟩ := hf
        rcases QuantInterp.kind (ht.quant b hb) hq with rfl | ⟨c, rfl⟩
        · exact AVal.double_mem_null
        · exact AVal.double_mem_float c
  | var _ _ | cov _ | corr => simp only [Measure.absA, hfn]; exact AVal.mem_top v
  | _ =>
    simp only [AggFn.AllowedChoice, hfn] at hf
    simp only [Measure.absA, hfn]
    exact hpicks (hfn ▸ hf)

/-! ## Facts -/

/-- A row of an aggregate's output under `t`: a group key and the measures' values
over the group's rows, as `mem_aggOrderAllowed` gives one of the reference's. -/
theorem mem_aggAllowedP {t : ProfileTable} {gs : List Expr} {ms : List Measure} {rows out : Relation}
    {row : Row} (h : aggAllowedP t Impl.lean gs ms rows out) (hr : row ∈ out) :
    ∃ k vs grp, row = k ++ vs ∧ Forall2 (fun m v => m.AllowedP t Impl.lean grp v) ms vs ∧
      (∀ y ∈ grp, y ∈ rows) ∧ ((gs = [] ∧ k = []) ∨ ∃ x ∈ rows, k.canon = (groupKey gs x).canon) ∧
      (gs ≠ [] ∨ rows ≠ [] → grp ≠ []) ∧ grp.length ≤ rows.length := by
  unfold aggAllowedP at h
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

/-- `MIN`, `MAX` and an integer `AVG` under `t` give the reference's value up to its
class: the table does not interpret them, and they do not depend on the order it
took. -/
theorem Measure.allowedP_canon {t : ProfileTable} (ht : t.Approx) {m : Measure} {grp : Relation}
    {v : Value} (hfn : m.fn = .min ∨ m.fn = .max ∨ m.fn = .iavg) (hv : m.AllowedP t Impl.lean grp v) :
    v.canonV = (m.eval grp).canonV := by
  suffices hs : ∀ w, m.PickP t Impl.lean grp w → w.canonV = (m.eval grp).canonV from
    let ⟨_, hw, he⟩ := hv.canon
    he.trans (hs _ hw)
  clear hv v
  intro v ⟨s, hp, _, hf⟩
  have hf := (hf.resolve_right fun hk => ht.noMeasureExtra _ _ _ hk.1).resolve_right (ht.noAggExtra _ _ _)
  have ho : m.orderFree = true := by
    rcases hfn with h | h | h <;> simp [Measure.orderFree, AggFn.orderFree, AggFn.decomposable, h]
  have hs : m.fn.sorts = false := by rcases hfn with h | h | h <;> simp [AggFn.sorts, h]
  have hpk : m.fn.Picks (m.inputs s) v := by
    rcases hfn with h | h | h <;> simpa [AggFn.AllowedChoice, h] using hf
  rw [← Measure.eval_perm ho hp, Measure.eval_eq hs]
  rcases hpk with h | ⟨_, hc, _⟩
  · rw [h]
  · exact hc

/-- The measures' columns of an aggregate's row under `t`, for `aggFacts_sound_ofP`. -/
theorem aggColP {t : ProfileTable} (ht : t.Approx) {ms : List Measure} {grp : Relation} {k : Row}
    {vs : List Value} (hv : Forall2 (fun m v => m.AllowedP t Impl.lean grp v) ms vs) :
    ∀ i (m : Measure), ms[i]? = some m → (m.fn = .min ∨ m.fn = .max ∨ m.fn = .iavg) →
      ((k ++ vs).getD (k.length + i) .null).canonV = (m.eval grp).canonV := by
  intro i m hm hfn
  rw [getD_append_right']
  rcases hv.getElem? i with ⟨a, v, ha, hb, hr⟩ | ⟨ha, _⟩
  · rw [hm] at ha; cases ha
    simp only [List.getD_eq_getElem?_getD, hb, Option.getD_some]
    exact Measure.allowedP_canon ht hfn hr
  · rw [hm] at ha; cases ha

omit [Boxes.Ambient] in
/-- `pairFacts` relates only `MIN`, `MAX` and integer `AVG`. -/
theorem pairFacts_fns {ci cj : Nat} {mi mj : Measure} (h : pairFacts ci cj mi mj ≠ []) :
    (mi.fn = .min ∨ mi.fn = .max ∨ mi.fn = .iavg) ∧ (mj.fn = .min ∨ mj.fn = .max ∨ mj.fn = .iavg) := by
  unfold pairFacts at h
  split at h
  · exact absurd rfl h
  · split at h
    · next h2 => exact ⟨.inl h2.1, .inr (.inl h2.2)⟩
    · split at h
      · next h3 => exact ⟨.inl h3.1, .inr (.inr h3.2)⟩
      · split at h
        · next h4 => exact ⟨.inr (.inl h4.1), .inr (.inr h4.2)⟩
        · exact absurd rfl h

/-- `aggFacts_sound_of`, from the columns of `MIN`, `MAX` and integer `AVG` only. -/
theorem aggFacts_sound_ofP {g : Nat} {ms : List Measure} {grp : Relation} {row : Row}
    (col : ∀ i (m : Measure), ms[i]? = some m → (m.fn = .min ∨ m.fn = .max ∨ m.fn = .iavg) →
      (row.getD (g + i) .null).canonV = (m.eval grp).canonV) :
    FactsHold (aggFacts g ms) row := by
  intro f hf
  simp only [aggFacts, List.mem_flatMap, List.mem_range] at hf
  obtain ⟨i, _, j, _, hf⟩ := hf
  split at hf
  · rename_i mi mj hmi hmj
    have hs := pairFacts_fns (List.ne_nil_of_mem hf)
    exact pairFacts_sound (col i mi hmi hs.1) (col j mj hmj hs.2) f hf
  · simp at hf

/-- `winFacts_sound` for the window functions' values under `t`: only `LAG` and `LEAD`
have facts, and their values are the reference's. -/
theorem winFacts_soundP {t : ProfileTable} {part : List Nat} {sort : List SortKey} {strict : Bool}
    {n : Nat} {fns : List WinFn} {b a : List Row} {x : Row} (hx : x.length = n)
    (hf : ∀ f ∈ fns, f.refsLt n = true) {vs : List Value}
    (hv : Forall2 (fun f v => f.AllowedP t (b.filter (samePart part x)) x (a.filter (samePart part x)) v)
      fns vs)
    (hb : ∀ y ∈ b, sortLe sort y x = true) (ha : ∀ y ∈ a, sortLe sort x y = true)
    (hdist : strict = true → ∀ y, (y ∈ b ∨ y ∈ a) → samePart part x y = true →
      keyOf (part ++ sort.map (·.col)) y ≠ keyOf (part ++ sort.map (·.col)) x) :
    FactsHold (winFacts part sort strict n fns) (x ++ vs) := by
  intro g hg
  simp only [winFacts, List.mem_flatMap] at hg
  obtain ⟨⟨f, t'⟩, hft, hg⟩ := hg
  have hget := List.mem_zipIdx_iff_getElem?.mp hft
  obtain ⟨v, hvt, hfv⟩ : ∃ v, vs[t']? = some v ∧ WinFn.AllowedP t (b.filter (samePart part x)) x
      (a.filter (samePart part x)) f v := by
    rcases Forall2.getElem? hv t' with ⟨f', v, hf', hvt, hfv⟩ | ⟨hn, -⟩
    · rw [hget] at hf'; cases hf'; exact ⟨v, hvt, hfv⟩
    · rw [hget] at hn; cases hn
  have hfa : WinFn.Allowed (b.filter (samePart part x)) x (a.filter (samePart part x)) f v := by
    cases f with
    | agg => simp [winFact] at hg
    | _ => simpa [WinFn.AllowedP, WinFn.Allowed] using hfv
  refine winFact_sound (hf f (List.mem_of_getElem? hget))
    (fun i hi => getD_append_left' (hx ▸ hi)) ?_ hb ha hdist g hg
  rw [← hx, getD_append_right']
  simpa [List.getD_eq_getElem?_getD, hvt] using hfa

/-- **The facts hold on every row of every result an approximate table allows.** -/
theorem Rel.facts_sound_allI {t : ProfileTable} (hap : t.Approx) {cat : Catalog} (hcat : cat.WF)
    {F : String → List Fact} (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys}
    (hT : T.SoundAllI t cat) :
    ∀ {r : Rel}, r.WF cat → ∀ {out : Relation}, r.AllowedI t Impl.lean cat out →
      ∀ row ∈ out, FactsHold (r.facts cat F T) row
  | .read tb, _, _, h, row, hr => hF tb row (h.mem_iff.mp hr)
  | .values _ _, _, _, _, _, _ => fun f hf => by simp [Rel.facts] at hf
  | .filter r c, hwf, _, ⟨i, hi, rfl⟩, row, hr => by
      rw [List.mem_filter] at hr
      exact (facts_sound_allI hap hcat hF hT hwf.1 hi row hr.1).append (c.factsOf_sound hr.2)
  | .project r es, hwf, _, ⟨i, hi, rfl⟩, row, hr => by
      obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hr
      have hlen := Rel.AllowedI.arity hcat hwf.1 hi x hx
      have hfx := facts_sound_allI hap hcat hF hT hwf.1 hi x hx
      have hpre : ∀ i < r.arity cat, (x ++ es.map (·.eval x)).getD i .null = x.getD i .null :=
        fun i hi => getD_append_left' (hlen ▸ hi)
      simp only [Rel.facts]
      refine FactsHold.append ?_ (linFacts_sound hpre _ es fun k hk => ?_)
      · intro g hg
        simp only [List.mem_flatMap, List.mem_filter] at hg
        obtain ⟨f, ⟨hf, hfr⟩, hg⟩ := hg
        exact Fact.rename_holds_inRange (fun i hi p hp => copyCols_getD hlen hi hp) hfr (hfx f hf) g hg
      · rw [← hlen, getD_append_right']
        simp [List.getD_eq_getElem?_getD, List.getElem?_map, List.getElem?_eq_getElem hk]
  | .emit r m, hwf, _, ⟨i, hi, rfl⟩, row, hr => by
      obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hr
      exact (facts_sound_allI hap hcat hF hT hwf.1 hi x hx).rename fun i p hp => positions_getD hp
  | .cross a b, hwf, _, ⟨x, y, hx, hy, h⟩, row, hr => by
      obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp (h.mem_iff.mp hr)
      have hlen := Rel.AllowedI.arity hcat hwf.1 hx u hu
      simp only [Rel.facts]
      exact ((facts_sound_allI hap hcat hF hT hwf.1 hx u hu).prefix fun i hi => getD_append_left' (hlen ▸ hi)).append
        ((facts_sound_allI hap hcat hF hT hwf.2 hy v hv).shift fun i => hlen ▸ getD_append_right' i)
  | .join a b .inner on, hwf, _, ⟨x, y, hx, hy, h⟩, row, hr => by
      obtain ⟨hc, ht⟩ := List.mem_filter.mp (h.mem_iff.mp hr)
      obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp hc
      have hlen := Rel.AllowedI.arity hcat hwf.1 hx u hu
      simp only [Rel.facts]
      exact (((facts_sound_allI hap hcat hF hT hwf.1 hx u hu).prefix fun i hi => getD_append_left' (hlen ▸ hi)).append
        ((facts_sound_allI hap hcat hF hT hwf.2.1 hy v hv).shift fun i => hlen ▸ getD_append_right' i)).append
        (on.factsOf_sound ht)
  | .join a b .left on, hwf, _, ⟨x, y, hx, hy, h⟩, row, hr => by
      obtain ⟨u, hu, h⟩ := List.mem_flatMap.mp (h.mem_iff.mp hr)
      have hlen := Rel.AllowedI.arity hcat hwf.1 hx u hu
      have hfx := facts_sound_allI hap hcat hF hT hwf.1 hx u hu
      simp only [Rel.facts]
      unfold leftJoinRow at h
      simp only [] at h
      split at h
      · simp only [List.mem_singleton] at h
        subst h
        exact ((hfx.prefix fun i hi => getD_append_left' (hlen ▸ hi)).append
          (FactsHold.shift_nulls fun i => by
            rw [← hlen, getD_append_right']
            simp [List.getD_eq_getElem?_getD, List.getElem?_replicate]; split <;> rfl)).append
          (FactsHold.rightOf_nulls fun i hi => getD_pad_null (hlen ▸ hi))
      · simp only [List.mem_filter, List.mem_map] at h
        obtain ⟨⟨v, hv, rfl⟩, ht⟩ := h
        exact ((hfx.prefix fun i hi => getD_append_left' (hlen ▸ hi)).append
          (((facts_sound_allI hap hcat hF hT hwf.2.1 hy v hv).filter _).shift
            fun i => hlen ▸ getD_append_right' i)).append
          fun f hf => on.factsOf_sound ht f (List.mem_filter.mp hf).1
  | .fetch r _ cnt, hwf, _, ⟨i, hi, rfl⟩, row, hr => by
      have := facts_sound_allI hap hcat hF hT (r := r) hwf hi
      cases cnt with
      | none => exact this row (List.mem_of_mem_drop hr)
      | some _ => exact this row (List.mem_of_mem_drop (List.mem_of_mem_take hr))
  | .semi a _ _ _, hwf, _, ⟨x, _, hx, _, h⟩, row, hr =>
      facts_sound_allI hap hcat hF hT hwf.1 hx row (List.mem_filter.mp (h.mem_iff.mp hr)).1
  | .orderBy r _, hwf, _, ⟨i, hi, h, _⟩, row, hr =>
      facts_sound_allI hap hcat hF hT (r := r) hwf.1 hi row (h.mem_iff.mp hr)
  | .distinct r, hwf, _, ⟨i, hi, _, hd, h⟩, row, hr => by
      obtain ⟨y, hy, he⟩ := hd.class_mem (h.mem_iff.mp hr)
      intro f hf
      obtain ⟨hf, hs⟩ := List.mem_filter.mp hf
      exact Fact.holds_of_canon hs he (facts_sound_allI hap hcat hF hT (r := r) hwf hi y hy f hf)
  | .aggregate _ gs ms, _, _, ⟨_, _, _, h, ho⟩, row, hr => by
      obtain ⟨k, vs, grp, rfl, hv, _, hk, _⟩ := mem_aggAllowedP ho (h.mem_iff.mp hr)
      have hkl : k.length = gs.length := by
        rcases hk with ⟨rfl, rfl⟩ | ⟨x, _, he⟩
        · rfl
        · rw [Row.length_of_canon he]; simp [groupKey]
      simp only [Rel.facts]
      exact aggFacts_sound_ofP (hkl ▸ aggColP hap hv)
  | .unnest _ _, _, _, _, _, _ => fun f hf => by simp [Rel.facts] at hf
  | .unionAll a b, hwf, _, ⟨x, y, hx, hy, h⟩, row, hr => by
      intro f hf
      simp only [Rel.facts, List.mem_filter, List.contains_iff_mem] at hf
      rcases List.mem_append.mp (h.mem_iff.mp hr) with h | h
      · exact facts_sound_allI hap hcat hF hT hwf.1 hx row h f hf.1
      · exact facts_sound_allI hap hcat hF hT hwf.2.1 hy row h f hf.2
  | .window r part sort _, hwf, _, ⟨i, hi, s, hp, hs, o, h, ho⟩, row, hr => by
      obtain ⟨b, x, a, vs, he, rfl, hv, hb, ha, hin⟩ := mem_windowRowsP_sorted (hap.sorted hs) ho (h.mem_iff.mp hr)
      have hx := hp.mem_iff.mp (hin x (.inl rfl))
      have hlen := Rel.AllowedI.arity hcat hwf.1 hi x hx
      simp only [Rel.facts]
      refine ((facts_sound_allI hap hcat hF hT hwf.1 hi x hx).prefix fun i hi => getD_append_left' (hlen ▸ hi)).append
        (winFacts_soundP hlen hwf.2.2.2 hv hb ha fun hT' y hy _ => ?_)
      -- With a key, rows at different positions of the sorted input differ on it.
      have hk := (hT _ _ _ hT' hwf.1 hi).perm hp.symm fun h => Ne.symm h
      unfold KeyOn at hk
      rw [he, List.pairwise_append, List.pairwise_cons] at hk
      rcases hy with hy | hy
      · exact hk.2.2 y hy x (by simp)
      · exact Ne.symm (hk.2.1.1 y hy)

/-! ## The description -/

/-- A `SUM` of integers or decimals and a `COUNT` under `t` give the reference's value:
the table does not interpret them, and they do not depend on the order it took. -/
theorem Measure.allowedP_sumCount {t : ProfileTable} (ht : t.Approx) {m : Measure} {grp : Relation}
    {v : Value} (hfn : m.fn = .sum ∨ m.fn = .count) (hv : m.AllowedP t Impl.lean grp v) :
    v = m.eval grp := by
  obtain ⟨s, hp, -, hf⟩ := hv.pick fun ⟨⟨_, h⟩, _⟩ => by rcases hfn with h' | h' <;> simp [h'] at h
  have hf := (hf.resolve_right fun hk => ht.noMeasureExtra _ _ _ hk.1).resolve_right (ht.noAggExtra _ _ _)
  have ho : m.orderFree = true := by
    rcases hfn with h | h <;> simp [Measure.orderFree, AggFn.orderFree, AggFn.decomposable, h]
  have hs : m.fn.sorts = false := by rcases hfn with h | h <;> simp [AggFn.sorts, h]
  have hpk : m.fn.Picks (m.inputs s) v := by
    rcases hfn with h | h <;> simpa [AggFn.AllowedChoice, h] using hf
  rw [← Measure.eval_perm ho hp, Measure.eval_eq hs]
  rcases hpk with h | ⟨hc, -⟩
  · exact h
  · rcases hfn with h | h <;> simp [h, AggFn.classPick] at hc

/-- `aggCol_eq` under `t`, for the `SUM`s and `COUNT`s the `ratio` facts read. -/
theorem aggCol_eqP {t : ProfileTable} (ht : t.Approx) {ms : List Measure} {grp : Relation} {k : Row}
    {vs : List Value} (hv : Forall2 (fun m v => m.AllowedP t Impl.lean grp v) ms vs) :
    ∀ i (m : Measure), ms[i]? = some m → (m.fn = .sum ∨ m.fn = .count) →
      (k ++ vs).getD (k.length + i) .null = m.eval grp := by
  intro i m hm hfn
  rw [getD_append_right']
  rcases hv.getElem? i with ⟨a, v, ha, hb, hr⟩ | ⟨ha, _⟩
  · rw [hm] at ha; cases ha
    simp only [List.getD_eq_getElem?_getD, hb, Option.getD_some]
    exact Measure.allowedP_sumCount ht hfn hr
  · rw [hm] at ha; cases ha

/-- `ratioFacts_sound_of`, from the columns of `SUM` and `COUNT` only. -/
theorem ratioFacts_sound_ofP {g : Nat} {env : List AVal} {fs : List Fact} {ms : List Measure}
    {grp : Relation} {row : Row}
    (col : ∀ i (m : Measure), ms[i]? = some m → (m.fn = .sum ∨ m.fn = .count) →
      row.getD (g + i) .null = m.eval grp)
    (hall : ∀ y ∈ grp, EnvMem env y ∧ FactsHold fs y) :
    FactsHold (ratioFacts g env fs ms) row := by
  intro f hf
  simp only [ratioFacts, List.mem_flatMap, List.mem_range] at hf
  obtain ⟨i, _, j, _, hf⟩ := hf
  split at hf
  · rename_i mi mj hmi hmj
    exact ratioPair_sound (fun hsum hcount =>
      ⟨col i mi hmi (.inl hsum), col j mj hmj (.inr hcount)⟩) hall f hf
  · simp at hf

/-- A window `SUM` or `COUNT` under `t` gives the reference's value over its frame. -/
theorem WinFn.allowedP_sumCount {t : ProfileTable} (ht : t.Approx) {m : Measure}
    {sort : List SortKey} {fr : Frame} {pb pa : List Row} {x : Row} {v : Value}
    (hfn : m.fn = .sum ∨ m.fn = .count) (h : (WinFn.agg m sort fr).AllowedP t pb x pa v) :
    v = m.eval (fr.rows sort pb x pa) := by
  have ho : m.orderFree = true := by
    rcases hfn with h | h <;> simp [Measure.orderFree, AggFn.orderFree, AggFn.decomposable, h]
  simp only [WinFn.AllowedP, ho, ite_true] at h
  rcases h with h | ⟨hf, -⟩
  · exact Measure.allowedP_sumCount ht hfn h
  · rcases hfn with h | h <;> rcases hf with hf | hf <;> rw [h] at hf <;> cases hf

/-- `winRatioFacts_sound`, from the window `SUM`s and `COUNT`s only. -/
theorem winRatioFacts_soundP {g : Nat} {env : List AVal} {fs : List Fact} {fns : List WinFn}
    {pb pa : List Row} {x : Row} {vs : List Value} (hx : x.length = g)
    (hcol : ∀ (i : Nat) (m : Measure) (sort : List SortKey) (fr : Frame),
      fns[i]? = some (WinFn.agg m sort fr) → (m.fn = .sum ∨ m.fn = .count) →
      vs[i]? = some (m.eval (fr.rows sort pb x pa)))
    (hall : ∀ y ∈ pb ++ x :: pa, EnvMem env y ∧ FactsHold fs y) :
    FactsHold (winRatioFacts g env fs fns) (x ++ vs) := by
  intro f hf
  simp only [winRatioFacts, List.mem_flatMap, List.mem_range] at hf
  obtain ⟨i, _, j, _, hf⟩ := hf
  split at hf
  · rename_i mi si fi mj sj fj hi hj
    split at hf
    · rename_i hsf
      obtain ⟨rfl, rfl⟩ := hsf
      have col : ∀ (k : Nat) (m : Measure), fns[k]? = some (WinFn.agg m sj fj) →
          (m.fn = .sum ∨ m.fn = .count) →
          (x ++ vs).getD (g + k) .null = m.eval (fj.rows sj pb x pa) := fun k m hk hp => by
        rw [← hx, getD_append_right', List.getD_eq_getElem?_getD, hcol k m sj fj hk hp]
        rfl
      exact ratioPair_sound (fun hsum hcount =>
        ⟨col i mi hi (.inl hsum), col j mj hj (.inr hcount)⟩)
        (fun y hy => hall y (Frame.mem_rows hy)) f hf
    · simp at hf
  · simp at hf

/-- The measures of a group under `t` are in `Measure.absA`'s descriptions. -/
theorem EnvMem.measuresA {t : ProfileTable} (ht : t.Approx) {env : List AVal} {fs : List Fact}
    {grp : Relation} (hall : ∀ y ∈ grp, EnvMem env y ∧ FactsHold fs y) {ms : List Measure}
    {vs : List Value} (hv : Forall2 (fun m v => m.AllowedP t Impl.lean grp v) ms vs) (nonEmpty : Bool)
    (hne : nonEmpty = true → grp ≠ []) (rows : Option Nat)
    (hrows : ∀ n, rows = some n → grp.length ≤ n) :
    EnvMem (ms.map fun m => Measure.absA env fs m nonEmpty rows true) vs := by
  intro j
  simp only [List.getD_eq_getElem?_getD, List.getElem?_map]
  rcases hv.getElem? j with ⟨m, v, hm, hb, hr⟩ | ⟨hm, hb⟩
  · simp only [hm, hb, Option.map_some, Option.getD_some]
    exact Measure.absA_sound_approx ht hall m nonEmpty hne rows hrows hr
  · simp [hm, hb, AVal.mem_top]

/-- Under `approx`, a measure the table leaves as the reference's is described as
`Measure.abs` describes it, or more loosely. -/
theorem Measure.absA_of_abs {env : List AVal} {fs : List Fact} {m : Measure} {nonEmpty : Bool}
    {rows : Option Nat} {v : Value} (hs : ¬(m.fn = .fsum ∨ m.fn = .avg))
    (h : (m.abs env fs nonEmpty rows).Mem v) : (m.absA env fs nonEmpty rows true).Mem v := by
  cases hfn : m.fn with
  | fsum | avg => simp [hfn] at hs
  | var _ _ | cov _ | corr => simp only [Measure.absA, hfn]; exact AVal.mem_top v
  | quantile cont num scale =>
    cases cont with
    | false => simpa only [Measure.absA, hfn] using h
    | true =>
      simp only [Measure.absA, hfn]
      simp only [Measure.abs, hfn] at h
      cases v <;> simp_all [AVal.Mem, AVal.MemNum, AVal.double, Bound.mem_top]
  | _ => simpa only [Measure.absA, hfn] using h

/-- A window function's value under `t` is in `WinFn.absA`'s description. -/
theorem WinFn.absA_sound_approx {t : ProfileTable} (ht : t.Approx) {env : List AVal}
    {part : List Nat} {b a : List Row} {x : Row} (hall : ∀ y, (y = x ∨ y ∈ b ∨ y ∈ a) → EnvMem env y)
    {rows : Option Nat}
    (hrows : ∀ n, rows = some n → b.length + 1 + a.length ≤ n) {f : WinFn} {v : Value}
    (h : f.AllowedP t (b.filter (samePart part x)) x (a.filter (samePart part x)) v) :
    (WinFn.absA true env rows f).Mem v := by
  cases f with
  | agg m sort fr =>
    simp only [WinFn.absA]
    by_cases hs : m.fn = .fsum ∨ m.fn = .avg
    · simp only [hs, ite_true]; exact AVal.mem_top v
    · simp only [hs, ite_false]
      have hallf : ∀ y ∈ fr.rows sort (b.filter (samePart part x)) x (a.filter (samePart part x)),
          EnvMem env y ∧ FactsHold [] y :=
        fun y hy => ⟨hall y (mem_frame_sides (Frame.mem_rows hy)), fun _ h => by simp at h⟩
      have hfr : ∀ n, rows = some n → (fr.rows sort (b.filter (samePart part x)) x
          (a.filter (samePart part x))).length ≤ n := fun n hn =>
        Nat.le_trans (Frame.length_frame_sides fr sort) (hrows n hn)
      simp only [WinFn.AllowedP] at h
      by_cases ho : m.orderFree = true
      · simp only [ho, ite_true] at h
        rcases h with h | ⟨hf, -⟩
        · exact Measure.absA_sound_approx ht hallf m _ (fun h => Frame.rows_ne_nil h) rows hfr h
        · exact absurd hf hs
      · simp only [ho, Bool.false_eq_true, ite_false, WinFn.Allowed] at h
        obtain ⟨w, hw, hv⟩ := h.resolve_right fun h => ht.noAggExtra _ _ _ h.aggExtra
        replace hw := hw.resolve_right fun hk => ht.noMeasureExtra _ _ _ hk.1
        refine AVal.mem_of_canonV_eq (v := v) (w := w) (hv.elim (· ▸ rfl) (·.2.1)) ?_
        refine Measure.absA_of_abs hs ?_
        exact AVal.mem_of_canonV_eq (Measure.Picks.canon hw)
          (Measure.abs_sound hallf m fr.holdsSelf (fun h => Frame.rows_ne_nil h) rows hfr)
  | _ =>
    simp only [WinFn.absA, WinFn.AllowedP] at h ⊢
    rw [h]
    exact WinFn.abs_sound hall rows hrows _

/-- The window functions' values under `t` are in `WinFn.absA`'s descriptions. -/
theorem EnvMem.windowP {t : ProfileTable} (ht : t.Approx) {env : List AVal} {part : List Nat}
    {b a : List Row} {x : Row} (hall : ∀ y, (y = x ∨ y ∈ b ∨ y ∈ a) → EnvMem env y)
    {rows : Option Nat}
    (hrows : ∀ n, rows = some n → b.length + 1 + a.length ≤ n) {fns : List WinFn} {vs : List Value}
    (hv : Forall2 (fun f v => f.AllowedP t (b.filter (samePart part x)) x (a.filter (samePart part x)) v)
      fns vs) :
    EnvMem (fns.map (WinFn.absA true env rows)) vs := by
  intro j
  simp only [List.getD_eq_getElem?_getD, List.getElem?_map]
  rcases hv.getElem? j with ⟨f, v, hf, hb, hr⟩ | ⟨hf, hb⟩
  · simp only [hf, hb, Option.map_some, Option.getD_some]
    exact WinFn.absA_sound_approx ht hall hrows hr
  · simp [hf, hb, AVal.mem_top]

mutual
/-- **The analysis with `approx := true` describes every row of every result an
approximate table allows.** -/
theorem Rel.aeval_sound_approxWith {t : ProfileTable} (hap : t.Approx) {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys} (hT : T.SoundAllI t cat)
    {L : String → Nat} (hL : ∀ tb, L tb ≤ (cat tb).rows.length)
    {sz : Bool} :
    ∀ {r : Rel}, r.WF cat → (sz = true → r.SmallAllI t cat) → ∀ {out : Relation},
      r.AllowedI t Impl.lean cat out → ∀ row ∈ out, EnvMem (r.aeval cat A F T sz true L) row
  | .read tb, _, _, _, h, row, hr =>
      useFacts_sound (hF tb row (h.mem_iff.mp hr)) ((hA tb row (h.mem_iff.mp hr)).fit _)
  | .values _ _, _, _, _, h, _, hr => EnvMem.ofRows _ (h.mem_iff.mp hr)
  | .filter r c, hwf, hsz, _, ⟨i, hi, rfl⟩, row, hr => by
      rw [List.mem_filter] at hr
      exact useFacts_sound ((Rel.facts_sound_allI hap hcat hF hT hwf.1 hi row hr.1).append
        (c.factsOf_sound hr.2)) (Expr.refine_sound _ c (aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 hsz hi row hr.1) hr.2)
  | .project r es, hwf, hsz, _, ⟨i, hi, rfl⟩, row, hr => by
      obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hr
      have hm := aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 hsz hi x hx
      have hrp := ratioPart_sound_approxWith hap hcat hA hF hT hL hwf.1 hsz hi x hx
      exact hm.append (hm.mapF ((Rel.facts_sound_allI hap hcat hF hT hwf.1 hi x hx).append hrp) es)
        (by rw [aeval_length hwf.1, Rel.AllowedI.arity hcat hwf.1 hi x hx])
  | .emit r m, hwf, hsz, _, ⟨i, hi, rfl⟩, row, hr => by
      obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hr
      exact (aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 hsz hi x hx).emit m
  | .cross a b, hwf, hsz, _, ⟨x, y, hx, hy, h⟩, row, hr => by
      obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp (h.mem_iff.mp hr)
      exact (aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 (fun h => (hsz h).1) hx u hu).append
        (aeval_sound_approxWith hap hcat hA hF hT hL hwf.2 (fun h => (hsz h).2) hy v hv)
        (by rw [aeval_length hwf.1, Rel.AllowedI.arity hcat hwf.1 hx u hu])
  | .join a b .inner on, hwf, hsz, _, ⟨x, y, hx, hy, h⟩, row, hr => by
      obtain ⟨hc, ht⟩ := List.mem_filter.mp (h.mem_iff.mp hr)
      obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp hc
      exact Expr.refine_sound _ on ((aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 (fun h => (hsz h).1) hx u hu).append
        (aeval_sound_approxWith hap hcat hA hF hT hL hwf.2.1 (fun h => (hsz h).2) hy v hv)
        (by rw [aeval_length hwf.1, Rel.AllowedI.arity hcat hwf.1 hx u hu])) ht
  | .join a b .left on, hwf, hsz, _, ⟨x, y, hx, hy, h⟩, row, hr => by
      obtain ⟨u, hu, h⟩ := List.mem_flatMap.mp (h.mem_iff.mp hr)
      have hum := aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 (fun h => (hsz h).1) hx u hu
      have hl : (a.aeval cat A F T sz true L).length = u.length := by
        rw [aeval_length hwf.1, Rel.AllowedI.arity hcat hwf.1 hx u hu]
      obtain ⟨v, rfl, hv⟩ := EnvMem.leftJoinRow
        (fun v hv => aeval_sound_approxWith hap hcat hA hF hT hL hwf.2.1 (fun h => (hsz h).2) hy v hv)
        (Rel.minRows_sound_allI hL hy) h
      exact hum.append hv hl
  | .fetch r _ cnt, hwf, hsz, _, ⟨i, hi, rfl⟩, row, hr => by
      have := aeval_sound_approxWith hap hcat hA hF hT hL (r := r) hwf hsz hi
      cases cnt with
      | none => exact this row (List.mem_of_mem_drop hr)
      | some _ => exact this row (List.mem_of_mem_drop (List.mem_of_mem_take hr))
  | .semi a _ _ _, hwf, hsz, _, ⟨x, _, hx, _, h⟩, row, hr =>
      aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 (fun h => (hsz h).1) hx row (List.mem_filter.mp (h.mem_iff.mp hr)).1
  | .orderBy r _, hwf, hsz, _, ⟨i, hi, h, _⟩, row, hr =>
      aeval_sound_approxWith hap hcat hA hF hT hL (r := r) hwf.1 hsz hi row (h.mem_iff.mp hr)
  | .distinct r, hwf, hsz, _, ⟨i, hi, _, hd, h⟩, row, hr => by
      obtain ⟨y, hy, he⟩ := hd.class_mem (h.mem_iff.mp hr)
      exact (aeval_sound_approxWith hap hcat hA hF hT hL (r := r) hwf hsz hi y hy).of_canon he
  | .unnest r c, hwf, hsz, _, ⟨i, hi, h⟩, row, hr => by
      obtain ⟨x, hx, h⟩ := List.mem_flatMap.mp (h.mem_iff.mp hr)
      obtain ⟨_, v, hc, hv, rfl⟩ := mem_unnestRow h
      exact (aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 hsz hi x hx).set_elem hc hv
  | .aggregate r gs ms, hwf, hsz, _, ⟨i, hi, o, h, ho⟩, row, hr => by
      obtain ⟨k, vs, grp, rfl, hv, hgrp, hk, hne, hglen⟩ := mem_aggAllowedP ho (h.mem_iff.mp hr)
      have hall : ∀ y ∈ grp, EnvMem (r.aeval cat A F T sz true L) y ∧ FactsHold (r.facts cat F T) y :=
        fun y hy => ⟨aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 (fun h => (hsz h).2) hi y (hgrp y hy),
          Rel.facts_sound_allI hap hcat hF hT hwf.1 hi y (hgrp y hy)⟩
      have hm := EnvMem.measuresA hap hall hv (aggNonEmpty gs (r.minRows L))
        (fun hg => hne (aggNonEmpty_ne hg (Rel.minRows_sound_allI hL hi)))
        (capRows sz aggCap r.maxRows)
        (le_capRows (fun h => Nat.le_sub_one_of_lt (Nat.lt_of_le_of_lt hglen ((hsz h).1 i hi)))
          fun n hn => Nat.le_trans hglen (Rel.maxRows_sound_allI hn hi))
      rcases hk with ⟨rfl, rfl⟩ | ⟨x, hx, he⟩
      · exact EnvMem.append (by intro j; simp [AVal.mem_top]) hm (by simp)
      · exact ((EnvMem.mapD (aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 (fun h => (hsz h).2) hi x hx)
          (Rel.facts_sound_allI hap hcat hF hT hwf.1 hi x hx) gs).of_canon he).append hm
          (by rw [Row.length_of_canon he]; simp [groupKey])
  | .unionAll a b, hwf, hsz, _, ⟨x, y, hx, hy, h⟩, row, hr => by
      rcases List.mem_append.mp (h.mem_iff.mp hr) with h | h
      · exact (aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 (fun h => (hsz h).1) hx row h).zip_left
      · exact (aeval_sound_approxWith hap hcat hA hF hT hL hwf.2.1 (fun h => (hsz h).2) hy row h).zip_right
  | .window r _ _ fns, hwf, hsz, _, ⟨i, hi, s, hp, hs, o, h, ho⟩, row, hr => by
      obtain ⟨b, x, a, vs, hsplit, rfl, hvs, _, _, hin⟩ :=
        mem_windowRowsP_sorted (hap.sorted hs) ho (h.mem_iff.mp hr)
      have hall : ∀ y, (y = x ∨ y ∈ b ∨ y ∈ a) → EnvMem (r.aeval cat A F T sz true L) y :=
        fun y hy => aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 (fun h => (hsz h).2) hi y
          (hp.mem_iff.mp (hin y hy))
      have hlen : b.length + 1 + a.length = i.length := by
        have hl := hp.length_eq
        rw [hsplit] at hl
        simp only [List.length_append, List.length_cons] at hl
        omega
      have hrows := le_capRows (sz := sz) (cap := windowCap) (rows := r.maxRows)
        (fun hz => hlen ▸ Nat.le_of_lt ((hsz hz).1 i hi)) (fun n hm => hlen ▸ Rel.maxRows_sound_allI hm hi)
      exact (hall x (.inl rfl)).append (EnvMem.windowP hap hall hrows hvs)
        (by rw [aeval_length hwf.1, Rel.AllowedI.arity hcat hwf.1 hi x (hp.mem_iff.mp (hin x (.inl rfl)))])

theorem Rel.ratioPart_sound_approxWith {t : ProfileTable} (hap : t.Approx) {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys} (hT : T.SoundAllI t cat)
    {L : String → Nat} (hL : ∀ tb, L tb ≤ (cat tb).rows.length)
    {sz : Bool} :
    ∀ {r : Rel}, r.WF cat → (sz = true → r.SmallAllI t cat) → ∀ {out : Relation},
      r.AllowedI t Impl.lean cat out → ∀ row ∈ out, FactsHold (r.ratioPart cat A F T sz true L) row
  | .aggregate r gs ms, hwf, hsz, _, ⟨i, hi, o, h, ho⟩, row, hr => by
      obtain ⟨k, vs, grp, rfl, hv, hgrp, hk, -⟩ := mem_aggAllowedP ho (h.mem_iff.mp hr)
      have hkl : k.length = gs.length := by
        rcases hk with ⟨rfl, rfl⟩ | ⟨x, _, he⟩
        · rfl
        · rw [Row.length_of_canon he]; simp [groupKey]
      exact ratioFacts_sound_ofP (hkl ▸ aggCol_eqP hap hv) fun y hy =>
        ⟨aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 (fun h => (hsz h).2) hi y (hgrp y hy),
          Rel.facts_sound_allI hap hcat hF hT hwf.1 hi y (hgrp y hy)⟩
  | .window r part _ fns, hwf, hsz, _, ⟨i, hi, s, hp, hs, o, h, ho⟩, row, hr => by
      obtain ⟨b, x, a, vs, -, rfl, hvs, _, _, hin⟩ :=
        mem_windowRowsP_sorted (hap.sorted hs) ho (h.mem_iff.mp hr)
      refine winRatioFacts_soundP (pb := b.filter (samePart part x)) (pa := a.filter (samePart part x))
        (Rel.AllowedI.arity hcat hwf.1 hi x (hp.mem_iff.mp (hin x (.inl rfl))))
        (fun k m sort fr hk hfn => ?_) fun y hy => ?_
      · rcases hvs.getElem? k with ⟨f, v, hf, hv, hfv⟩ | ⟨hf, -⟩
        · rw [hk] at hf; cases hf
          rw [hv, WinFn.allowedP_sumCount hap hfn hfv]
        · rw [hk] at hf; cases hf
      · have hy' := hp.mem_iff.mp (hin y (mem_frame_sides hy))
        exact ⟨aeval_sound_approxWith hap hcat hA hF hT hL hwf.1 (fun h => (hsz h).2) hi y hy',
          Rel.facts_sound_allI hap hcat hF hT hwf.1 hi y hy'⟩
  | .read _, _, _, _, _, _, _ | .values _ _, _, _, _, _, _, _ | .filter _ _, _, _, _, _, _, _
  | .project _ _, _, _, _, _, _, _ | .emit _ _, _, _, _, _, _, _ | .cross _ _, _, _, _, _, _, _
  | .join _ _ _ _, _, _, _, _, _, _ | .fetch _ _ _, _, _, _, _, _, _
  | .unionAll _ _, _, _, _, _, _, _
  | .semi _ _ _ _, _, _, _, _, _, _ | .orderBy _ _, _, _, _, _, _, _ | .distinct _, _, _, _, _, _, _
  | .unnest _ _, _, _, _, _, _, _ => fun f hf => by simp [ratioPart] at hf
end

/-- `Rel.aeval_sound_approxWith` with no lower bound on the tables' rows. -/
theorem Rel.aeval_sound_approx {t : ProfileTable} (hap : t.Approx) {cat : Catalog} (hcat : cat.WF)
    {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys} (hT : T.SoundAllI t cat)
    {sz : Bool} :
    ∀ {r : Rel}, r.WF cat → (sz = true → r.SmallAllI t cat) → ∀ {out : Relation},
      r.AllowedI t Impl.lean cat out → ∀ row ∈ out, EnvMem (r.aeval cat A F T sz true) row :=
  Rel.aeval_sound_approxWith hap hcat hA hF hT (L := fun _ => 0) (fun _ => Nat.zero_le _)


end Substrait
