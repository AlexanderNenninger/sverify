import Sverify.Engines.ProfileReport

/-!
# Where a plan reads an option on doubles (#6403, ruling 636)

`doubleOptions` are choices only a double meets. The basis "no double" of the engine's report
leaves such an option unreached where no site of the plan that reads it has an operand or a result
that may hold a double (`Rel.doubleSite`), by the columns of its input that may hold one
(`Rel.doubleCols`, `core/Sverify/Core/NoDouble.lean`). A column of doubles that the plan only
carries, or never uses, is at no site.

* **Calls and aggregates**: such an option is in the scope of no call, on any result a table
  without extras at aggregates allows (`Rel.not_hitsAllI_of_doubleSite`).
* **Keys**: a grouping, a `DISTINCT`, a join, a partition, a sort and a measure compare values that
  no call sees. `Rel.keyPlaces` lists them once; `Rel.doubleSite` tests that list, and
  `Rel.keyValue_noDouble` says that no value read there holds a double.
* **Against the whole plan's test**: `Rel.doubleSite_of_mayDouble`.
-/

namespace Substrait
open Functions (Ctor)

variable [Boxes.Ambient]

/-! ## The options -/

/-- The options A2 absorbs (ruling 309, S4): those of `floatOnlyOptions` that
`AllowedP` does not interpret, whose scope needs a double (`optionScope_floatOnly`). -/
def doubleOptions : List String := ["zero_sign", "nan_order", "nan_equality"]

omit [Boxes.Ambient] in
theorem doubleOptions_floatOnly {o : String} (ho : o ∈ doubleOptions) :
    o ∈ floatOnlyOptions ∧ o ∉ aggInterpreted := by
  simp only [doubleOptions, List.mem_cons, List.not_mem_nil, or_false] at ho
  rcases ho with rfl | rfl | rfl <;> simp [floatOnlyOptions, aggInterpreted]

/-- A call that reads only nullness or booleans is in the scope of none of them (`IS NULL` of an
opaque column, ruling 636 A4). -/
theorem optionScope_of_valueBlind {o : String} (ho : o ∈ doubleOptions) {c : Ctor}
    (hc : c.valueBlind = true) {args : List Value} {q : Option Nat} :
    optionScope o c args q = false := by
  simp only [doubleOptions, List.mem_cons, List.not_mem_nil, or_false] at ho
  rcases ho with rfl | rfl | rfl <;> simp [optionScope, hc]

/-- Does a call of `c` read `o`, and its values? -/
def Functions.Ctor.readsAt (o : String) (c : Ctor) : Bool :=
  !c.valueBlind && (ctorReads c).any (·.2.1 == o)

/-- A call in the scope of an option on doubles reads it. -/
theorem Functions.Ctor.readsAt_of_scope {o : String} (ho : o ∈ doubleOptions) {c : Ctor}
    {r : Functions.FnRow} (hr : Functions.rowOf c = some r) {gos : List String}
    (hg : Functions.groups.lookup r.group = some gos) (hm : o ∈ gos) {args : List Value}
    {q : Option Nat} (hs : optionScope o c args q = true) : c.readsAt o = true := by
  have hb : c.valueBlind = false := by
    cases hc : c.valueBlind with
    | false => rfl
    | true => rw [optionScope_of_valueBlind ho hc] at hs; exact absurd hs (by decide)
  simp only [readsAt, hb, Bool.not_false, Bool.true_and, ctorReads, hr, hg, Option.getD_some,
    List.any_eq_true]
  exact ⟨(r.group, o, c.asks o), List.mem_map.mpr
    ⟨o, List.mem_filter.mpr ⟨hm, optionApplies_of_scope hs⟩, rfl⟩, by simp⟩

/-- A call that, where it reads one of `os`, has no double among its arguments and result is in
the scope of none. -/
theorem InScope.false_of_noDouble {os : List String} (hos : ∀ o ∈ os, o ∈ doubleOptions)
    {c : Ctor} {args : List Value}
    (h : ∀ o ∈ os, c.readsAt o = true →
      (∀ v ∈ args, v.hasDouble = false) ∧ (c.result args).hasDouble = false)
    {q : Option Nat} : ¬InScope os c args q := by
  rintro ⟨r, hr, gos, hg, o, hm, ho, hs⟩
  obtain ⟨ha, hv⟩ := h o ho (Functions.Ctor.readsAt_of_scope (hos o ho) hr hg hm hs)
  obtain ⟨hf, hi⟩ := doubleOptions_floatOnly (hos o ho)
  rw [optionScope_floatOnly hf hi ha hv] at hs
  exact Bool.false_ne_true hs

/-! ## The places of keys -/

/-- A place where an engine compares the values of an expression, over the rows of a relation's
input: the options it reads there (`keyReads`, `sortKeyOptions`), the expression, and the lambdas
it stands under. -/
structure KeyPlace where
  reads : List Read
  value : Expr
  lambdas : Nat := 0

/-- The operands a condition compares, `d` lambdas deep. -/
def Expr.keyPlaces (d : Nat) : Expr → List KeyPlace
  | .lit _ | .field _ => []
  | .un f a => a.keyPlaces d ++ if f.compared == .no then [] else [⟨keyReads, a, d⟩]
  | .bin f a b => a.keyPlaces d ++ b.keyPlaces d ++
      if f.compared == .no then [] else [⟨keyReads, a, d⟩, ⟨keyReads, b, d⟩]
  | .ifThen c t e => c.keyPlaces d ++ t.keyPlaces d ++ e.keyPlaces d
  | .hof _ l b => l.keyPlaces d ++ b.keyPlaces (d + 1)

/-- A sort key over `n` columns. One past them reads `NULL` in every row. -/
def SortKey.keyPlace (n : Nat) (k : SortKey) : KeyPlace :=
  ⟨sortKeyOptions, if k.col < n then .field k.col else .lit .null, 0⟩

/-- The values a measure compares as keys (`Measure.comparesKeys`). -/
def Measure.keyPlaces (m : Measure) : List KeyPlace :=
  if m.comparesKeys then [⟨keyReads, m.arg, 0⟩] else []

/-- The sort keys a window function holds: the window's, by which a rank counts and a frame ends, and
an ordered measure's. -/
def WinFn.sortKeys : WinFn → List SortKey
  | .rowNumber | .lag _ _ _ | .lead _ _ _ | .ntile _ => []
  | .rank sort | .denseRank sort | .percentRank sort | .cumeDist sort
  | .firstValue _ sort _ | .lastValue _ sort _ | .nthValue _ _ sort _ => sort
  | .agg m sort _ => m.sort ++ sort

/-- **The places where `r` itself compares values as keys or sorts them**, over its input's rows
(`Rel.InputRow`). That an engine compares them there and nowhere else is the model's statement
(`keyReads`, `sortKeyOptions`, ruling 579 R4), which no theorem here shows. -/
def Rel.keyPlaces (cat : Catalog) : Rel → List KeyPlace
  | .read _ | .values _ _ | .filter _ _ | .project _ _ | .emit _ _ | .cross _ _ | .fetch _ _ _
  | .unionAll _ _ | .unnest _ _ => []
  | .join _ _ _ on | .semi _ _ _ on => on.keyPlaces 0
  | .distinct r => (List.range (r.arity cat)).map fun i => ⟨keyReads, .field i, 0⟩
  | .orderBy r keys => keys.map (·.keyPlace (r.arity cat))
  | .window r part sort fns => part.map (fun i => ⟨keyReads, .field i, 0⟩) ++
      (sort ++ fns.flatMap WinFn.sortKeys).map (·.keyPlace (r.arity cat)) ++
      (WinFn.aggs fns).flatMap Measure.keyPlaces
  | .aggregate r gs ms => gs.map (fun g => ⟨keyReads, g, 0⟩) ++
      (ms.flatMap (·.sort)).map (·.keyPlace (r.arity cat)) ++ ms.flatMap Measure.keyPlaces

/-! ## The sites -/

/-- Does a call of `e` that reads `o` have an operand or a result that may hold a double, over
columns `env`? -/
def Expr.doubleSite (o : String) (env : List Bool) : Expr → Bool
  | .lit _ | .field _ => false
  | .un f a => a.doubleSite o env ||
      (Ctor.un f).readsAt o && (a.holdsDouble env || (Expr.un f a).holdsDouble env)
  | .bin f a b => a.doubleSite o env || b.doubleSite o env ||
      (Ctor.bin f).readsAt o &&
        (a.holdsDouble env || b.holdsDouble env || (Expr.bin f a b).holdsDouble env)
  | .ifThen c t e => c.doubleSite o env || t.doubleSite o env || e.doubleSite o env
  | .hof _ l b => l.doubleSite o env || b.doubleSite o (true :: env)

/-- As `Expr.doubleSite`: a measure's expressions, and its function. -/
def Measure.doubleSite (o : String) (env : List Bool) (m : Measure) : Bool :=
  m.arg.doubleSite o env || m.filter.any (·.doubleSite o env) ||
    (Ctor.agg m.fn).readsAt o && (m.arg.holdsDouble env || m.holdsDouble env)

/-- Does the place read `o`, and may a value there hold a double? A lambda's parameters may. -/
def KeyPlace.doubleSite (o : String) (env : List Bool) (p : KeyPlace) : Bool :=
  p.reads.any (·.2.1 == o) && p.value.holdsDouble (List.replicate p.lambdas true ++ env)

/-- Does one of `es`, of the measures `ms` or of the key places `ps` have such a site? -/
def siteAmong (o : String) (env : List Bool) (es : List Expr) (ms : List Measure)
    (ps : List KeyPlace) : Bool :=
  es.any (·.doubleSite o env) || ms.any (·.doubleSite o env) || ps.any (·.doubleSite o env)

/-- **Does a site of `r` that reads `o` have an operand or a result that may hold a double?** The
tables' kinds are `tk`, as for `Rel.mayDouble`. -/
def Rel.doubleSite (cat : Catalog) (tk : String → List Kind) (o : String) : Rel → Bool
  | .read _ | .values _ _ => false
  | .emit r _ | .fetch r _ _ | .unnest r _ => r.doubleSite cat tk o
  | .cross a b | .unionAll a b => a.doubleSite cat tk o || b.doubleSite cat tk o
  | .filter r c => r.doubleSite cat tk o || siteAmong o (r.doubleCols cat tk) [c] [] []
  | .project r es => r.doubleSite cat tk o || siteAmong o (r.doubleCols cat tk) es [] []
  | .distinct r => r.doubleSite cat tk o ||
      siteAmong o (r.doubleCols cat tk) [] [] ((Rel.distinct r).keyPlaces cat)
  | .orderBy r ks => r.doubleSite cat tk o ||
      siteAmong o (r.doubleCols cat tk) [] [] ((Rel.orderBy r ks).keyPlaces cat)
  | .window r part sort fns => r.doubleSite cat tk o ||
      siteAmong o (r.doubleCols cat tk) [] (WinFn.aggs fns) ((Rel.window r part sort fns).keyPlaces cat)
  | .aggregate r gs ms => r.doubleSite cat tk o ||
      siteAmong o (r.doubleCols cat tk) gs ms ((Rel.aggregate r gs ms).keyPlaces cat)
  | .join a b t on => a.doubleSite cat tk o || b.doubleSite cat tk o ||
      siteAmong o (a.doubleCols cat tk ++ b.doubleCols cat tk) [on] [] ((Rel.join a b t on).keyPlaces cat)
  | .semi a b t on => a.doubleSite cat tk o || b.doubleSite cat tk o ||
      siteAmong o (a.doubleCols cat tk ++ b.doubleCols cat tk) [on] [] ((Rel.semi a b t on).keyPlaces cat)

omit [Boxes.Ambient] in
theorem siteAmong_eq_false {o : String} {env : List Bool} {es : List Expr} {ms : List Measure}
    {ps : List KeyPlace} : siteAmong o env es ms ps = false ↔
      (∀ e ∈ es, e.doubleSite o env = false) ∧ (∀ m ∈ ms, m.doubleSite o env = false) ∧
        ∀ p ∈ ps, p.doubleSite o env = false := by
  simp only [siteAmong, Bool.or_eq_false_iff, List.any_eq_false, Bool.not_eq_true, and_assoc]

/-! ## Out of scope at such a site -/

theorem Expr.not_hits_of_doubleSite {os : List String} (hos : ∀ o ∈ os, o ∈ doubleOptions) :
    ∀ {e : Expr} {env : List Bool}, (∀ o ∈ os, e.doubleSite o env = false) → ∀ {row : Row},
      Row.DoublesIn env row → ¬e.Hits (InScope os) row
  | .lit _, _, _, _, _, h | .field _, _, _, _, _, h => h.elim
  | .un f a, env, hs, row, hr, h => by
    simp only [Expr.doubleSite, Bool.or_eq_false_iff, Bool.and_eq_false_iff] at hs
    rcases h with h | h
    · exact not_hits_of_doubleSite hos (fun o ho => (hs o ho).1) hr h
    · refine InScope.false_of_noDouble hos (fun o ho hc => ?_) h
      have hd := (hs o ho).2.resolve_left (by simp [hc])
      refine ⟨fun v hv => ?_, Expr.eval_holdsDouble (e := .un f a) hr hd.2⟩
      rw [List.mem_singleton.mp hv]; exact Expr.eval_holdsDouble hr hd.1
  | .bin f a b, env, hs, row, hr, h => by
    simp only [Expr.doubleSite, Bool.or_eq_false_iff, Bool.and_eq_false_iff] at hs
    rcases h with h | h | h
    · exact not_hits_of_doubleSite hos (fun o ho => (hs o ho).1.1) hr h
    · exact not_hits_of_doubleSite hos (fun o ho => (hs o ho).1.2) hr h
    · refine InScope.false_of_noDouble hos (fun o ho hc => ?_) h
      have hd := (hs o ho).2.resolve_left (by simp [hc])
      refine ⟨fun v hv => ?_, Expr.eval_holdsDouble (e := .bin f a b) hr hd.2⟩
      simp only [List.mem_cons, List.not_mem_nil, or_false] at hv
      rcases hv with rfl | rfl
      · exact Expr.eval_holdsDouble hr hd.1.1
      · exact Expr.eval_holdsDouble hr hd.1.2
  | .ifThen c t e, env, hs, row, hr, h => by
    simp only [Expr.doubleSite, Bool.or_eq_false_iff] at hs
    simp only [Expr.Hits] at h
    rcases h with h | h
    · exact not_hits_of_doubleSite hos (fun o ho => (hs o ho).1.1) hr h
    · split at h
      · exact not_hits_of_doubleSite hos (fun o ho => (hs o ho).1.2) hr h
      · exact not_hits_of_doubleSite hos (fun o ho => (hs o ho).2) hr h
  | .hof _ l b, env, hs, row, hr, h => by
    simp only [Expr.doubleSite, Bool.or_eq_false_iff] at hs
    rcases h with h | ⟨x, -, h⟩
    · exact not_hits_of_doubleSite hos (fun o ho => (hs o ho).1) hr h
    · exact not_hits_of_doubleSite hos (fun o ho => (hs o ho).2)
        (Row.DoublesIn.append (ea := [true]) (x := [x]) (.unknown [x]) hr rfl) h

/-- A measure at no such site is in the scope of none of `os`, on rows of its input. -/
theorem Measure.not_inScope_of_doubleSite {os : List String} (hos : ∀ o ∈ os, o ∈ doubleOptions)
    {m : Measure} {env : List Bool} (hm : ∀ o ∈ os, m.doubleSite o env = false) {s : Relation}
    (hs : ∀ row ∈ s, Row.DoublesIn env row) {q : Option Nat} :
    ¬InScope os (.agg m.fn) (m.inputs s) q :=
  InScope.false_of_noDouble hos fun o ho hc => by
    have h := hm o ho
    simp only [Measure.doubleSite, Bool.or_eq_false_iff, Bool.and_eq_false_iff] at h
    have hd := h.2.resolve_left (by simp [hc])
    exact ⟨Measure.inputs_forall fun row hrow => Expr.eval_holdsDouble (hs row hrow) hd.1,
      Measure.picks_holdsDouble hd.2 hs (AggFn.picks_apply _ _)⟩

section Allowed
variable {vt : ProfileTable} (h1 : ∀ f q vs, ¬AggExtra vt f q vs)
  (h2 : ∀ m rows I, ¬MeasureExtra vt m rows I) {cat : Catalog} {tk : String → List Kind}
  (hcat : cat.WF) (hk : cat.HasKinds tk)
include h1 h2 hcat hk

/-- **The no-double basis** (rulings 309 and 636): where no site of `r` that reads an option of `os`
may hold a double, no call or aggregate of `r` is in the option's scope, on any result `vt` allows
for its input. -/
theorem Rel.not_hitsAllI_of_doubleSite {os : List String} (hos : ∀ o ∈ os, o ∈ doubleOptions) :
    ∀ {r : Rel}, r.WF cat → (∀ o ∈ os, r.doubleSite cat tk o = false) →
      ¬r.HitsAllI vt cat (InScope os)
  | .read _, _, _, h | .values _ _, _, _, h => h.elim
  | .filter r c, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false] at hs
    rcases h with h | ⟨i, hi, row, hrow, hh⟩
    · exact not_hitsAllI_of_doubleSite hos (r := r) hwf.1 (fun o ho => (hs o ho).1) h
    · exact Expr.not_hits_of_doubleSite hos (fun o ho => (hs o ho).2.1 c (List.mem_singleton_self c))
        (Rel.doubleCols_sound h1 h2 hcat hk hwf.1 hi row hrow) hh
  | .project r es, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false] at hs
    rcases h with h | ⟨i, hi, row, hrow, e, he, hh⟩
    · exact not_hitsAllI_of_doubleSite hos (r := r) hwf.1 (fun o ho => (hs o ho).1) h
    · exact Expr.not_hits_of_doubleSite hos (fun o ho => (hs o ho).2.1 e he)
        (Rel.doubleCols_sound h1 h2 hcat hk hwf.1 hi row hrow) hh
  | .emit r _, hwf, hs, h | .unnest r _, hwf, hs, h =>
    not_hitsAllI_of_doubleSite hos (r := r) hwf.1 hs h
  | .fetch r _ _, hwf, hs, h => not_hitsAllI_of_doubleSite hos (r := r) hwf hs h
  | .distinct r, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff] at hs
    exact not_hitsAllI_of_doubleSite hos (r := r) hwf (fun o ho => (hs o ho).1) h
  | .orderBy r _, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff] at hs
    exact not_hitsAllI_of_doubleSite hos (r := r) hwf.1 (fun o ho => (hs o ho).1) h
  | .cross a b, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff] at hs
    rcases h with h | h
    · exact not_hitsAllI_of_doubleSite hos (r := a) hwf.1 (fun o ho => (hs o ho).1) h
    · exact not_hitsAllI_of_doubleSite hos (r := b) hwf.2 (fun o ho => (hs o ho).2) h
  | .unionAll a b, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff] at hs
    rcases h with h | h
    · exact not_hitsAllI_of_doubleSite hos (r := a) hwf.1 (fun o ho => (hs o ho).1) h
    · exact not_hitsAllI_of_doubleSite hos (r := b) hwf.2.1 (fun o ho => (hs o ho).2) h
  | .join a b _ on, hwf, hs, h | .semi a b _ on, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false] at hs
    rcases h with h | h | ⟨x, y, hx, hy, xr, hxr, yr, hyr, hh⟩
    · exact not_hitsAllI_of_doubleSite hos (r := a) hwf.1 (fun o ho => (hs o ho).1.1) h
    · exact not_hitsAllI_of_doubleSite hos (r := b) hwf.2.1 (fun o ho => (hs o ho).1.2) h
    · exact Expr.not_hits_of_doubleSite hos
        (fun o ho => (hs o ho).2.1 on (List.mem_singleton_self on))
        ((Rel.doubleCols_sound h1 h2 hcat hk hwf.1 hx xr hxr).append
          (Rel.doubleCols_sound h1 h2 hcat hk hwf.2.1 hy yr hyr)
          ((Rel.doubleCols_length hwf.1).trans (Rel.AllowedI.arity hcat hwf.1 hx xr hxr).symm)) hh
  | .window r _ _ fns, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false] at hs
    rcases h with h | ⟨i, hi, hw⟩
    · exact not_hitsAllI_of_doubleSite hos (r := r) hwf.1 (fun o ho => (hs o ho).1) h
    · obtain ⟨m, hm, s, hsub, hh⟩ := hw.rows
      exact Measure.not_inScope_of_doubleSite hos (fun o ho => (hs o ho).2.2.1 m hm)
        (fun row hrow => Rel.doubleCols_sound h1 h2 hcat hk hwf.1 hi row (hsub.1 row hrow)) hh
  | .aggregate r gs ms, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false] at hs
    rcases h with h | ⟨i, hi, ⟨row, hrow, e, he, hh⟩ | ⟨m, hm, s, ⟨grp, hgrp, hp⟩, hh⟩⟩
    · exact not_hitsAllI_of_doubleSite hos (r := r) hwf.1 (fun o ho => (hs o ho).1) h
    · have hrow' := Rel.doubleCols_sound h1 h2 hcat hk hwf.1 hi row hrow
      rcases List.mem_append.mp he with he | he
      · exact Expr.not_hits_of_doubleSite hos (fun o ho => (hs o ho).2.1 e he) hrow' hh
      · obtain ⟨m, hm, he⟩ := List.mem_flatMap.mp he
        have hms : ∀ o ∈ os, m.arg.doubleSite o (r.doubleCols cat tk) = false ∧
            m.filter.any (·.doubleSite o (r.doubleCols cat tk)) = false := fun o ho => by
          have h := (hs o ho).2.2.1 m hm
          simp only [Measure.doubleSite, Bool.or_eq_false_iff] at h
          exact h.1
        simp only [Measure.exprs, List.mem_append, List.mem_cons, List.mem_map] at he
        rcases he with (rfl | he) | ⟨k, -, rfl⟩
        · exact Expr.not_hits_of_doubleSite hos (fun o ho => (hms o ho).1) hrow' hh
        · refine Expr.not_hits_of_doubleSite hos (fun o ho => ?_) hrow' hh
          have h := (hms o ho).2
          rw [Option.mem_def.mp (Option.mem_toList.mp he)] at h
          simpa using h
        · exact hh.elim
    · exact Measure.not_inScope_of_doubleSite hos (fun o ho => (hs o ho).2.2.1 m hm)
        (fun row hrow => Rel.doubleCols_sound h1 h2 hcat hk hwf.1 hi row
          (mem_of_mem_aggGroups hgrp (hp.mem_iff.mp hrow))) hh
end Allowed

/-- The reference's table opens no extra at an aggregate. -/
theorem not_aggExtra_reference (f : AggFn) (q : Option Nat) (vs : List Value) :
    ¬AggExtra Profile.reference.table f q vs :=
  fun ⟨_, ⟨_, _, _, _, _, _, _, hb, hn⟩, _⟩ => hn hb

theorem not_measureExtra_reference (m : Measure) (rows : Relation) (I : Impl) :
    ¬MeasureExtra Profile.reference.table m rows I :=
  fun ⟨_, _, _, _, _, ⟨_, hb, hn⟩, _⟩ => hn hb

/-- **The no-double basis on the reference's results** (A2). -/
theorem Rel.not_hitsAll_of_doubleSite {cat : Catalog} {tk : String → List Kind} (hcat : cat.WF)
    (hk : cat.HasKinds tk) {os : List String} (hos : ∀ o ∈ os, o ∈ doubleOptions) {r : Rel}
    (hwf : r.WF cat) (hs : ∀ o ∈ os, r.doubleSite cat tk o = false) : ¬r.HitsAll cat (InScope os) :=
  mt (Rel.hitsAllI_reference r).mpr (Rel.not_hitsAllI_of_doubleSite not_aggExtra_reference
    not_measureExtra_reference hcat hk hos hwf hs)

/-! ## The keys' values -/

/-- `v` is a value of the place on `row`. Under lambdas, on any elements: more values than the
engine compares there. -/
def KeyPlace.Value (p : KeyPlace) (row : Row) (v : Value) : Prop :=
  ∃ xs : Row, xs.length = p.lambdas ∧ v = p.value.eval (xs ++ row)

/-- `v` is a value that one of the places `ps` compares for `o`, on a row of `R`. -/
def KeyValueAt (o : String) (ps : List KeyPlace) (R : Row → Prop) (v : Value) : Prop :=
  ∃ p ∈ ps, p.reads.any (·.2.1 == o) = true ∧ ∃ row, R row ∧ p.Value row v

/-- A row of some result `vt` allows for `r`. -/
def Rel.RowOf (vt : ProfileTable) (cat : Catalog) (r : Rel) (row : Row) : Prop :=
  ∃ i, r.AllowedI vt Impl.lean cat i ∧ row ∈ i

/-- A left row beside a right one. -/
def Rel.PairOf (vt : ProfileTable) (cat : Catalog) (a b : Rel) (row : Row) : Prop :=
  ∃ x y, a.RowOf vt cat x ∧ b.RowOf vt cat y ∧ row = x ++ y

/-- **`v` is a value that a key place of `r` (`Rel.keyPlaces`) compares for `o`**, on some result
`vt` allows for its input. The places are the ones `Rel.doubleSite` tests. -/
def Rel.KeyValue (vt : ProfileTable) (cat : Catalog) (o : String) (v : Value) : Rel → Prop
  | .read _ | .values _ _ => False
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .unnest r _ => r.KeyValue vt cat o v
  | .cross a b | .unionAll a b => a.KeyValue vt cat o v ∨ b.KeyValue vt cat o v
  | .distinct r => r.KeyValue vt cat o v ∨
      KeyValueAt o ((Rel.distinct r).keyPlaces cat) (r.RowOf vt cat) v
  | .orderBy r ks => r.KeyValue vt cat o v ∨
      KeyValueAt o ((Rel.orderBy r ks).keyPlaces cat) (r.RowOf vt cat) v
  | .window r part sort fns => r.KeyValue vt cat o v ∨
      KeyValueAt o ((Rel.window r part sort fns).keyPlaces cat) (r.RowOf vt cat) v
  | .aggregate r gs ms => r.KeyValue vt cat o v ∨
      KeyValueAt o ((Rel.aggregate r gs ms).keyPlaces cat) (r.RowOf vt cat) v
  | .join a b t on => a.KeyValue vt cat o v ∨ b.KeyValue vt cat o v ∨
      KeyValueAt o ((Rel.join a b t on).keyPlaces cat) (Rel.PairOf vt cat a b) v
  | .semi a b t on => a.KeyValue vt cat o v ∨ b.KeyValue vt cat o v ∨
      KeyValueAt o ((Rel.semi a b t on).keyPlaces cat) (Rel.PairOf vt cat a b) v

theorem KeyValueAt.noDouble {o : String} {ps : List KeyPlace} {R : Row → Prop} {env : List Bool}
    (hR : ∀ row, R row → Row.DoublesIn env row) (hs : ∀ p ∈ ps, p.doubleSite o env = false)
    {v : Value} : KeyValueAt o ps R v → v.hasDouble = false := by
  rintro ⟨p, hp, ho, row, hrow, xs, hl, rfl⟩
  have h := hs p hp
  simp only [KeyPlace.doubleSite, ho, Bool.true_and] at h
  exact Expr.eval_holdsDouble
    (Row.DoublesIn.append (hl ▸ .unknown xs) (hR row hrow) (by simp [hl])) h

section Allowed
variable {vt : ProfileTable} (h1 : ∀ f q vs, ¬AggExtra vt f q vs)
  (h2 : ∀ m rows I, ¬MeasureExtra vt m rows I) {cat : Catalog} {tk : String → List Kind}
  (hcat : cat.WF) (hk : cat.HasKinds tk)
include h1 h2 hcat hk

/-- **Where no site of `r` that reads `o` may hold a double, no key place compares one for `o`**, on
any result `vt` allows. So an engine's own choice at `o` for keys, which the model does not
interpret (`ProfileTable.unmodelled`), is about none of the plan's values. That `Rel.keyPlaces` has
every place where an engine compares keys is the model's statement (ruling 579 R4), not this
theorem's. -/
theorem Rel.keyValue_noDouble {o : String} {v : Value} : ∀ {r : Rel}, r.WF cat →
    r.doubleSite cat tk o = false → r.KeyValue vt cat o v → v.hasDouble = false
  | .read _, _, _, h | .values _ _, _, _, h => h.elim
  | .filter r _, hwf, hs, h | .project r _, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff] at hs
    exact keyValue_noDouble (r := r) hwf.1 hs.1 h
  | .emit r _, hwf, hs, h | .unnest r _, hwf, hs, h => keyValue_noDouble (r := r) hwf.1 hs h
  | .fetch r _ _, hwf, hs, h => keyValue_noDouble (r := r) hwf hs h
  | .cross a b, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff] at hs
    exact h.elim (keyValue_noDouble (r := a) hwf.1 hs.1) (keyValue_noDouble (r := b) hwf.2 hs.2)
  | .unionAll a b, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff] at hs
    exact h.elim (keyValue_noDouble (r := a) hwf.1 hs.1) (keyValue_noDouble (r := b) hwf.2.1 hs.2)
  | .distinct r, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false] at hs
    exact h.elim (keyValue_noDouble (r := r) hwf hs.1) (KeyValueAt.noDouble
      (fun row ⟨_, hi, hrow⟩ => Rel.doubleCols_sound h1 h2 hcat hk (r := r) hwf hi row hrow) hs.2.2.2)
  | .orderBy r _, hwf, hs, h | .window r _ _ _, hwf, hs, h | .aggregate r _ _, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false] at hs
    exact h.elim (keyValue_noDouble (r := r) hwf.1 hs.1) (KeyValueAt.noDouble
      (fun row ⟨_, hi, hrow⟩ => Rel.doubleCols_sound h1 h2 hcat hk (r := r) hwf.1 hi row hrow)
      hs.2.2.2)
  | .join a b _ _, hwf, hs, h | .semi a b _ _, hwf, hs, h => by
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false] at hs
    rcases h with h | h | h
    · exact keyValue_noDouble (r := a) hwf.1 hs.1.1 h
    · exact keyValue_noDouble (r := b) hwf.2.1 hs.1.2 h
    · refine KeyValueAt.noDouble (fun row hrow => ?_) hs.2.2.2 h
      obtain ⟨x, y, ⟨_, hi, hx⟩, ⟨_, hj, hy⟩, rfl⟩ := hrow
      exact (Rel.doubleCols_sound h1 h2 hcat hk hwf.1 hi x hx).append
        (Rel.doubleCols_sound h1 h2 hcat hk hwf.2.1 hj y hy)
        ((Rel.doubleCols_length hwf.1).trans (Rel.AllowedI.arity hcat hwf.1 hi x hx).symm)
end Allowed

/-! ## Against the whole plan's test -/

section MayDouble
variable {env : List Bool} (henv : ∀ b ∈ env, b = false) (o : String)
include henv

omit [Boxes.Ambient] in
theorem Expr.doubleSite_of_mayDouble : ∀ {e : Expr}, e.mayDouble = false → e.refsLt env.length →
    e.doubleSite o env = false
  | .lit _, _, _ | .field _, _, _ => rfl
  | .un f a, h, hl => by
    have h' := Expr.holdsDouble_of_mayDouble henv h hl
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at h
    simp only [Expr.doubleSite, doubleSite_of_mayDouble (e := a) h.2 hl, h',
      Expr.holdsDouble_of_mayDouble henv (e := a) h.2 hl, Bool.or_self, Bool.and_false]
  | .bin f a b, h, hl => by
    have h' := Expr.holdsDouble_of_mayDouble henv h hl
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at h
    simp only [Expr.doubleSite, doubleSite_of_mayDouble (e := a) h.1.2 hl.1,
      doubleSite_of_mayDouble (e := b) h.2 hl.2, h',
      Expr.holdsDouble_of_mayDouble henv (e := a) h.1.2 hl.1,
      Expr.holdsDouble_of_mayDouble henv (e := b) h.2 hl.2, Bool.or_self, Bool.and_false]
  | .ifThen c t e, h, hl => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at h
    simp only [Expr.doubleSite, doubleSite_of_mayDouble (e := c) h.1.1 hl.1,
      doubleSite_of_mayDouble (e := t) h.1.2 hl.2.1, doubleSite_of_mayDouble (e := e) h.2 hl.2.2,
      Bool.or_self]
  | .hof _ _ _, h, _ => by simp [Expr.mayDouble] at h

omit [Boxes.Ambient] in
theorem Measure.doubleSite_of_mayDouble {m : Measure} (h : m.mayDouble = false)
    (hl : m.refsLt env.length) : m.doubleSite o env = false := by
  have h' := Measure.holdsDouble_of_mayDouble henv h hl
  simp only [Measure.mayDouble, Bool.or_eq_false_iff] at h
  have hf : m.filter.any (·.doubleSite o env) = false := by
    cases hf : m.filter with
    | none => rfl
    | some c =>
      have hc := h.2
      simp only [hf, Option.map_some, Option.getD_some] at hc
      simpa using Expr.doubleSite_of_mayDouble henv o hc (hl.2 c hf)
  simp only [Measure.doubleSite, hf, h', Expr.doubleSite_of_mayDouble henv o h.1.2 hl.1,
    Expr.holdsDouble_of_mayDouble henv h.1.2 hl.1, Bool.or_self, Bool.and_false]

omit [Boxes.Ambient] in
theorem KeyPlace.doubleSite_of_mayDouble {p : KeyPlace} (h : p.value.mayDouble = false)
    (hl : p.value.refsLt env.length) (h0 : p.lambdas = 0) : p.doubleSite o env = false := by
  simp [KeyPlace.doubleSite, h0, Expr.holdsDouble_of_mayDouble henv h hl]

omit [Boxes.Ambient] henv in
theorem Expr.keyPlaces_of_mayDouble {n d : Nat} : ∀ {e : Expr}, e.mayDouble = false →
    e.refsLt n → ∀ p ∈ e.keyPlaces d, p.value.mayDouble = false ∧ p.value.refsLt n ∧ p.lambdas = d
  | .lit _, _, _, _, hp | .field _, _, _, _, hp => by simp [Expr.keyPlaces] at hp
  | .un f a, h, hl, p, hp => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at h
    simp only [Expr.keyPlaces, List.mem_append] at hp
    rcases hp with hp | hp
    · exact keyPlaces_of_mayDouble (e := a) h.2 hl p hp
    · split at hp
      · simp at hp
      · rw [List.mem_singleton.mp hp]; exact ⟨h.2, hl, rfl⟩
  | .bin f a b, h, hl, p, hp => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at h
    simp only [Expr.keyPlaces, List.mem_append] at hp
    rcases hp with (hp | hp) | hp
    · exact keyPlaces_of_mayDouble (e := a) h.1.2 hl.1 p hp
    · exact keyPlaces_of_mayDouble (e := b) h.2 hl.2 p hp
    · split at hp
      · simp at hp
      · simp only [List.mem_cons, List.not_mem_nil, or_false] at hp
        rcases hp with rfl | rfl
        · exact ⟨h.1.2, hl.1, rfl⟩
        · exact ⟨h.2, hl.2, rfl⟩
  | .ifThen c t e, h, hl, p, hp => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at h
    simp only [Expr.keyPlaces, List.mem_append] at hp
    rcases hp with (hp | hp) | hp
    · exact keyPlaces_of_mayDouble (e := c) h.1.1 hl.1 p hp
    · exact keyPlaces_of_mayDouble (e := t) h.1.2 hl.2.1 p hp
    · exact keyPlaces_of_mayDouble (e := e) h.2 hl.2.2 p hp
  | .hof _ _ _, h, _, _, _ => by simp [Expr.mayDouble] at h

omit [Boxes.Ambient] in
theorem SortKey.doubleSite_keyPlace (k : SortKey) :
    (k.keyPlace env.length).doubleSite o env = false := by
  by_cases hc : k.col < env.length
  · exact KeyPlace.doubleSite_of_mayDouble henv o (by simp [SortKey.keyPlace, hc, Expr.mayDouble])
      (by simp [SortKey.keyPlace, hc, Expr.refsLt]) rfl
  · exact KeyPlace.doubleSite_of_mayDouble henv o
      (by simp [SortKey.keyPlace, hc, Expr.mayDouble, Value.hasDouble])
      (by simp [SortKey.keyPlace, hc, Expr.refsLt]) rfl

omit [Boxes.Ambient] in
theorem Measure.keyPlaces_doubleSite {m : Measure} (h : m.mayDouble = false)
    (hl : m.refsLt env.length) : ∀ p ∈ m.keyPlaces, p.doubleSite o env = false := by
  intro p hp
  simp only [Measure.mayDouble, Bool.or_eq_false_iff] at h
  unfold Measure.keyPlaces at hp
  split at hp
  · rw [List.mem_singleton.mp hp]
    exact KeyPlace.doubleSite_of_mayDouble henv o h.1.2 hl.1 rfl
  · simp at hp
end MayDouble

omit [Boxes.Ambient] in
/-- **The whole plan's test implies the sites'** (ruling 636 R5): where `Rel.mayDouble` finds no
double in the plan, no site counts one, so every option with the basis before has it still. -/
theorem Rel.doubleSite_of_mayDouble {cat : Catalog} {tk : String → List Kind} (o : String) :
    ∀ {r : Rel}, r.WF cat → r.mayDouble cat tk = false → r.doubleSite cat tk o = false
  | .read _, _, _ | .values _ _, _, _ => rfl
  | .emit r _, hwf, h | .unnest r _, hwf, h => doubleSite_of_mayDouble o (r := r) hwf.1 h
  | .fetch r _ _, hwf, h => doubleSite_of_mayDouble o (r := r) hwf h
  | .cross a b, hwf, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at h
    simp only [Rel.doubleSite, doubleSite_of_mayDouble o (r := a) hwf.1 h.1,
      doubleSite_of_mayDouble o (r := b) hwf.2 h.2, Bool.or_self]
  | .unionAll a b, hwf, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at h
    simp only [Rel.doubleSite, doubleSite_of_mayDouble o (r := a) hwf.1 h.1,
      doubleSite_of_mayDouble o (r := b) hwf.2.1 h.2, Bool.or_self]
  | .filter r c, hwf, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at h
    have henv := Rel.doubleCols_of_mayDouble hwf.1 h.1
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false]
    refine ⟨doubleSite_of_mayDouble o (r := r) hwf.1 h.1, fun e he => ?_, by simp, by simp⟩
    rw [List.mem_singleton.mp he]
    exact Expr.doubleSite_of_mayDouble henv o h.2 ((Rel.doubleCols_length (tk := tk) hwf.1).symm ▸ hwf.2)
  | .project r es, hwf, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff, List.any_eq_false, Bool.not_eq_true] at h
    have henv := Rel.doubleCols_of_mayDouble hwf.1 h.1
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false]
    exact ⟨doubleSite_of_mayDouble o (r := r) hwf.1 h.1, fun e he =>
      Expr.doubleSite_of_mayDouble henv o (h.2 e he)
        ((Rel.doubleCols_length (tk := tk) hwf.1).symm ▸ hwf.2 e he), by simp, by simp⟩
  | .distinct r, hwf, h => by
    have henv := Rel.doubleCols_of_mayDouble (r := r) hwf h
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false]
    refine ⟨doubleSite_of_mayDouble o (r := r) hwf h, by simp, by simp, fun p hp => ?_⟩
    obtain ⟨i, hi, rfl⟩ := List.mem_map.mp hp
    exact KeyPlace.doubleSite_of_mayDouble henv o rfl
      ((Rel.doubleCols_length (tk := tk) (r := r) hwf).symm ▸ List.mem_range.mp hi) rfl
  | .orderBy r _, hwf, h => by
    have henv := Rel.doubleCols_of_mayDouble (r := r) hwf.1 h
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false]
    refine ⟨doubleSite_of_mayDouble o (r := r) hwf.1 h, by simp, by simp, fun p hp => ?_⟩
    obtain ⟨k, -, rfl⟩ := List.mem_map.mp hp
    rw [← Rel.doubleCols_length (tk := tk) hwf.1]
    exact SortKey.doubleSite_keyPlace henv o k
  | .window r _ _ fns, hwf, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff, List.any_eq_false, Bool.not_eq_true] at h
    have henv := Rel.doubleCols_of_mayDouble hwf.1 h.1
    have hlen := Rel.doubleCols_length (tk := tk) hwf.1
    have hms : ∀ m ∈ WinFn.aggs fns, m.mayDouble = false ∧ m.refsLt (r.doubleCols cat tk).length := by
      intro m hm
      simp only [WinFn.aggs, List.mem_filterMap] at hm
      obtain ⟨f, hf, hfm⟩ := hm
      cases f <;> simp only [reduceCtorEq, Option.some.injEq] at hfm
      subst hfm
      exact ⟨h.2 _ hf, WinFn.measure_refsLt (hlen.symm ▸ hwf.2.2.2 _ hf)⟩
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false]
    refine ⟨doubleSite_of_mayDouble o (r := r) hwf.1 h.1, by simp, fun m hm =>
      Measure.doubleSite_of_mayDouble henv o (hms m hm).1 (hms m hm).2, fun p hp => ?_⟩
    simp only [Rel.keyPlaces, ← hlen] at hp
    rcases List.mem_append.mp hp with hp | hp
    · rcases List.mem_append.mp hp with hp | hp
      · obtain ⟨i, hi, rfl⟩ := List.mem_map.mp hp
        exact KeyPlace.doubleSite_of_mayDouble henv o rfl (hlen.symm ▸ hwf.2.1 i hi) rfl
      · obtain ⟨k, -, rfl⟩ := List.mem_map.mp hp
        exact SortKey.doubleSite_keyPlace henv o k
    · obtain ⟨m, hm, hp⟩ := List.mem_flatMap.mp hp
      exact Measure.keyPlaces_doubleSite henv o (hms m hm).1 (hms m hm).2 p hp
  | .aggregate r gs ms, hwf, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff, List.any_eq_false, Bool.not_eq_true] at h
    have henv := Rel.doubleCols_of_mayDouble hwf.1 h.1.1
    have hlen := Rel.doubleCols_length (tk := tk) hwf.1
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false]
    refine ⟨doubleSite_of_mayDouble o (r := r) hwf.1 h.1.1, fun e he =>
      Expr.doubleSite_of_mayDouble henv o (h.1.2 e he) (hlen.symm ▸ hwf.2.1 e he), fun m hm =>
      Measure.doubleSite_of_mayDouble henv o (h.2 m hm) (hlen.symm ▸ hwf.2.2 m hm), fun p hp => ?_⟩
    simp only [Rel.keyPlaces, ← hlen] at hp
    rcases List.mem_append.mp hp with hp | hp
    · rcases List.mem_append.mp hp with hp | hp
      · obtain ⟨g, hg, rfl⟩ := List.mem_map.mp hp
        exact KeyPlace.doubleSite_of_mayDouble henv o (h.1.2 g hg) (hlen.symm ▸ hwf.2.1 g hg) rfl
      · obtain ⟨k, -, rfl⟩ := List.mem_map.mp hp
        exact SortKey.doubleSite_keyPlace henv o k
    · obtain ⟨m, hm, hp⟩ := List.mem_flatMap.mp hp
      exact Measure.keyPlaces_doubleSite henv o (h.2 m hm) (hlen.symm ▸ hwf.2.2 m hm) p hp
  | .join a b _ on, hwf, h | .semi a b _ on, hwf, h => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at h
    have henv : ∀ x ∈ a.doubleCols cat tk ++ b.doubleCols cat tk, x = false := fun x hx =>
      (List.mem_append.mp hx).elim (Rel.doubleCols_of_mayDouble hwf.1 h.1.1 x)
        (Rel.doubleCols_of_mayDouble hwf.2.1 h.1.2 x)
    have hon : on.refsLt (a.doubleCols cat tk ++ b.doubleCols cat tk).length := by
      rw [List.length_append, Rel.doubleCols_length hwf.1, Rel.doubleCols_length hwf.2.1]
      exact hwf.2.2
    simp only [Rel.doubleSite, Bool.or_eq_false_iff, siteAmong_eq_false]
    refine ⟨⟨doubleSite_of_mayDouble o (r := a) hwf.1 h.1.1,
      doubleSite_of_mayDouble o (r := b) hwf.2.1 h.1.2⟩, fun e he => ?_, by simp, fun p hp => ?_⟩
    · rw [List.mem_singleton.mp he]
      exact Expr.doubleSite_of_mayDouble henv o h.2 hon
    · obtain ⟨hv, hr, h0⟩ := Expr.keyPlaces_of_mayDouble h.2 hon p hp
      exact KeyPlace.doubleSite_of_mayDouble henv o hv hr h0

/-! ## The places cover the reads -/

namespace KeyPlaces
omit [Boxes.Ambient]

/-- A number for each relation, so that a new one doesn't compile without a line here, and
`relPlans` then lacks a plan for it. -/
def relPlace : Rel → Nat
  | .read _ => 0 | .values _ _ => 1 | .filter _ _ => 2 | .project _ _ => 3 | .emit _ _ => 4
  | .cross _ _ => 5 | .join _ _ _ _ => 6 | .fetch _ _ _ => 7 | .unionAll _ _ => 8
  | .window _ _ _ _ => 9 | .semi _ _ _ _ => 10 | .orderBy _ _ => 11 | .distinct _ => 12
  | .aggregate _ _ _ => 13 | .unnest _ _ => 14

/-- A plan for each relation, over tables of one column. -/
def relPlans : List Rel :=
  let t : Rel := .read "t"
  let same : Expr := .bin .eq (.field 0) (.field 1)
  [t, .values 1 [], .filter t (.lit (.bool true)), .project t [.field 0], .emit t [0], .cross t t,
    .join t t .inner same, .fetch t 0 none, .unionAll t t, .window t [0] [] [.rowNumber],
    .semi t t false same, .orderBy t [{ col := 0 }], .distinct t,
    .aggregate t [.field 0] [{ fn := .count, arg := .field 0 }], .unnest t 0]

/-- A measure of each kind, grouped by nothing and over a window. -/
def measurePlans : List (Bool × Rel) :=
  let x : Expr := .field 0
  [({ fn := .count, arg := x } : Measure), { fn := .count, arg := x, distinct := true },
    { fn := .fsum, arg := x, distinct := true }, { fn := .mode, arg := x }].flatMap
    fun m => [(m.comparesKeys, .aggregate (.read "t") [] [m]),
      (m.comparesKeys, .window (.read "t") [] [] [.agg m [] .all])]

/-- A plan for each place that sorts, by its input's only column. -/
def sortPlans : List Rel :=
  let t : Rel := .read "t"
  let ks : List SortKey := [{ col := 0 }]
  let m : Measure := { fn := .count, arg := .lit (.int 1) }
  [.orderBy t ks, .window t [] ks [.rowNumber], .window t [] [] [.rank ks],
    .window t [] [] [.agg m ks .all], .window t [] [] [.agg { m with sort := ks } [] .all],
    .aggregate t [] [{ m with sort := ks }]]

/-- Does a site of `r`, over tables of one column of kind `k`, read `o` on a double? -/
def siteAt (k : Kind) (r : Rel) (o : String) : Bool :=
  letI := Boxes.Ambient.none
  r.doubleSite (fun _ => ⟨1, []⟩) (fun _ => [k]) o

-- **Every read the report can list at an option on doubles has a place or a call here** (ruling
-- 636, condition 3): over a column that may hold one, each plan has a site where `Rel.reads` lists
-- the option (`keyReads`, `joinReads`, a measure that compares keys) or a sort reads it
-- (`sortKeyOptions`), at the top of the plan and below another relation. Over any other column no
-- plan has one.
#guard
  let doubles : List Kind := [.float, .other, .list .float, .struct [.int, .float]]
  let others : List Kind := [.int, .str, .date, .bool, .list .int, .struct [.int, .str]]
  let below (r : Rel) : Rel := .filter r (.lit (.bool true))
  let plans := relPlans ++ measurePlans.map (·.2)
  relPlans.map relPlace == List.range 15 &&
    (plans ++ plans.map below).all (fun r => doubleOptions.all fun o =>
      (!r.reads.any (·.2.1 == o) || doubles.all (siteAt · r o)) && others.all (!siteAt · r o)) &&
    (sortPlans ++ sortPlans.map below).all fun r => sortKeyOptions.all fun (_, o, _) =>
      o ∉ doubleOptions || doubles.all (siteAt · r o) && others.all (!siteAt · r o)
end KeyPlaces

-- Ruling 636's examples: rows of a `VALUES`, a grouped `MAX` of dates, and a column of doubles that
-- the plan carries through a filter, a grouping and a join. None is at a site. The column as an
-- operand, a key or a `MAX`'s argument is.
#guard letI := Boxes.Ambient.none
  let site (ks : List Kind) (r : Rel) : Bool :=
    doubleOptions.any (r.doubleSite (fun _ => ⟨ks.length, []⟩) (fun _ => ks))
  let t : Rel := .read "t"
  let is1 (i : Nat) : Expr := .bin .eq (.field i) (.lit (.int 1))
  let n : Measure := { fn := .count, arg := .field 0 }
  let max1 : Rel := .aggregate t [.field 0] [{ fn := .max, arg := .field 1 }]
  !site [] (.filter (.values 1 [[.int 1]]) (is1 0)) &&
    !site [.int, .date] (.filter max1 (.bin .lt (.field 1) (.field 1))) &&
    [.filter t (is1 0), .aggregate t [.field 0] [n], .join t t .inner (.bin .eq (.field 0) (.field 2)),
      .orderBy t [{ col := 0 }], .window t [0] [{ col := 0 }] [.rowNumber]].all
        (fun r => !site [.int, .float] r) &&
    [.filter t (is1 1), .aggregate t [.field 1] [n], .join t t .inner (.bin .eq (.field 0) (.field 3)),
      .orderBy t [{ col := 1 }], .window t [1] [] [.rowNumber], .distinct t, max1].all
        (site [.int, .float])

end Substrait
