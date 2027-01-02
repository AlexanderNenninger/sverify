import Sverify.Core.AllowedNear
import Sverify.Core.NoDouble
import Sverify.Engines.Sound
import Sverify.Engines.Transfer

/-!
# Plans without doubles transfer to the reference (ruling 154)

A plan in which no double occurs (`Rel.mayDouble`) gives, under a profile's
table `t`, only results the reference allows, where the table that takes the
reference's choices at the options only doubles read (`floatOnlyOptions`)
and `t`'s elsewhere is within the reference at every option the plan reads
(`transferB`, decided per plan): `Rel.transfer_of_noDouble`.

The proof carries two facts through the plan together: no value holds a
double, and every call gives Lean's value. A call that gives another value
needs a behaviour the reference lacks, at an option whose scope holds
(`CallExtra`, `AggExtra`). At an option of `floatOnlyOptions` the scope needs a
double (`optionScope_floatOnly`); at any other the plan reads the option, and
`transferB` puts the behaviour in the reference's set. So neither arises, and
the plan runs on Lean's functions, which make no double from values without
one (`core/Sverify/Core/NoDouble.lean`).
-/

namespace Substrait
open Functions (Ctor)

/-- No value of the rows holds a double. -/
def NoDoubles (rows : Relation) : Prop := ∀ row ∈ rows, ∀ v ∈ row, v.hasDouble = false

theorem NoDoubles.sub {rows rows' : Relation} (h : NoDoubles rows) (hs : ∀ row ∈ rows', row ∈ rows) :
    NoDoubles rows' := fun row hr => h row (hs row hr)

theorem NoDoubles.perm {rows rows' : Relation} (h : NoDoubles rows) (hp : rows'.Perm rows) :
    NoDoubles rows' := h.sub fun _ hr => hp.mem_iff.mp hr

/-- At an option off `os`, `refAt` is `t`, so `LeAt` reads the same. -/
theorem ProfileTable.LeAt.of_refAt {t u : ProfileTable} {os : List String} {p : Read}
    (hp : p.2.1 ∉ os) (h : (t.refAt os).LeAt u p) : t.LeAt u p := by
  intro b hb
  rw [← ProfileTable.refAt_allows_of_not_mem hp] at hb
  exact h b hb

variable [Boxes.Ambient]

section
variable {t : ProfileTable}

/-- The premise of the transfer at a read: `t` with the reference's choices at
`floatOnlyOptions` is within the reference. -/
abbrev NearRef (t : ProfileTable) (p : Read) : Prop :=
  (t.refAt floatOnlyOptions).LeAt Profile.reference.table p

/-! ## No call is an extra -/

/-- **A call without doubles is the reference's**, where `t` with the
reference's choices at `floatOnlyOptions` is within the reference at the
call's options. -/
theorem CallExtra.false_of_noDouble {c : Ctor} {args : List Value} {q : Option Nat}
    (hl : ∀ p ∈ ctorReads c, NearRef t p) (ha : ∀ v ∈ args, v.hasDouble = false)
    (hr : (c.result args).hasDouble = false) : ¬CallExtra t c args q := by
  rintro ⟨o, ⟨row, hrow, os, hos, ho, hi, ⟨b, hb, hn⟩⟩, hs⟩
  by_cases hf : o ∈ floatOnlyOptions
  · rw [optionScope_floatOnly hf (not_mem_aggInterpreted hi) ha hr] at hs; exact Bool.false_ne_true hs
  · have hp : (row.group, o, c.asks o) ∈ ctorReads c := by
      simp only [ctorReads, hrow, hos, Option.getD_some, List.mem_map, List.mem_filter]
      exact ⟨o, ⟨ho, optionApplies_of_scope hs⟩, rfl⟩
    exact hn ((hl _ hp).mem (not_mem_aggInterpreted hi) (by rw [ProfileTable.refAt_allows_of_not_mem hf]; exact hb))

theorem AggExtra.false_of_noDouble {f : AggFn} {q : Option Nat} {vs : List Value}
    (hl : ∀ p ∈ ctorReads (.agg f), NearRef t p) (ha : ∀ v ∈ vs, v.hasDouble = false)
    (hr : (f.apply vs).hasDouble = false) : ¬AggExtra t f q vs :=
  CallExtra.false_of_noDouble (c := .agg f) hl ha (by simpa [Functions.Ctor.result] using hr)

/-! ## Expressions and measures -/

variable {I : Impl}

/-- On a row without doubles, an expression without doubles gives Lean's value. -/
theorem Expr.evalI_noDouble (hI : I.Within t) : ∀ {e : Expr}, e.mayDouble = false →
    (∀ c ∈ e.ctors, ∀ p ∈ ctorReads c, NearRef t p) →
    ∀ {row : Row}, (∀ v ∈ row, v.hasDouble = false) → e.eval row I = e.eval row
  | .lit _, _, _, _, _ | .field _, _, _, _, _ => rfl
  | .un f a, he, hl, row, hr => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at he
    have ih := Expr.evalI_noDouble hI he.2 (fun c hc => hl c (List.mem_cons_of_mem _ hc)) hr
    have hv := Expr.eval_hasDouble he.2 hr
    simp only [Expr.eval, ih]
    refine (hI.1 f (a.eval row)).resolve_right (CallExtra.false_of_noDouble
      (hl _ (List.mem_cons_self ..)) (by simpa using hv) ?_)
    simpa [Functions.Ctor.result] using UnFn.apply_hasDouble he.1 hv
  | .bin f a b, he, hl, row, hr => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at he
    have iha := Expr.evalI_noDouble hI he.1.2
      (fun c hc => hl c (List.mem_cons_of_mem _ (List.mem_append_left _ hc))) hr
    have ihb := Expr.evalI_noDouble hI he.2
      (fun c hc => hl c (List.mem_cons_of_mem _ (List.mem_append_right _ hc))) hr
    have hva := Expr.eval_hasDouble he.1.2 hr
    have hvb := Expr.eval_hasDouble he.2 hr
    simp only [Expr.eval, iha, ihb]
    refine (hI.2 f (a.eval row) (b.eval row)).resolve_right (CallExtra.false_of_noDouble
      (hl _ (List.mem_cons_self ..)) (by simp [hva, hvb]) ?_)
    simpa [Functions.Ctor.result] using BinFn.apply_hasDouble he.1.1 hva hvb
  | .ifThen c a b, he, hl, row, hr => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at he
    simp only [Expr.eval,
      Expr.evalI_noDouble hI he.1.1 (fun x hx => hl x (by simp [Expr.ctors, hx])) hr,
      Expr.evalI_noDouble hI he.1.2 (fun x hx => hl x (by simp [Expr.ctors, hx])) hr,
      Expr.evalI_noDouble hI he.2 (fun x hx => hl x (by simp [Expr.ctors, hx])) hr]
  | .hof _ _ _, he, _, _, _ => by simp [Expr.mayDouble] at he

theorem evalI_noDouble_list (hI : I.Within t) {es : List Expr} (he : es.any Expr.mayDouble = false)
    (hl : ∀ c ∈ es.flatMap Expr.ctors, ∀ p ∈ ctorReads c, NearRef t p) {row : Row}
    (hr : ∀ v ∈ row, v.hasDouble = false) : es.map (·.eval row I) = es.map (·.eval row) :=
  List.map_congr_left fun e hmem => Expr.evalI_noDouble hI
    (by simp only [List.any_eq_false] at he; simpa using he e hmem)
    (fun c hc => hl c (List.mem_flatMap.mpr ⟨e, hmem, hc⟩)) hr

theorem eval_hasDouble_list {es : List Expr} (he : es.any Expr.mayDouble = false) {row : Row}
    (hr : ∀ v ∈ row, v.hasDouble = false) : ∀ v ∈ es.map (·.eval row), v.hasDouble = false := by
  intro v hv
  obtain ⟨e, hmem, rfl⟩ := List.mem_map.mp hv
  simp only [List.any_eq_false] at he
  exact Expr.eval_hasDouble (by simpa using he e hmem) hr

omit [Boxes.Ambient] in
/-- A measure's parts: no double in its function, argument and filter. -/
theorem Measure.mayDouble_parts {m : Measure} (hm : m.mayDouble = false) :
    m.fn.mayDouble = false ∧ m.arg.mayDouble = false ∧ ∀ c ∈ m.filter, c.mayDouble = false := by
  simp only [Measure.mayDouble, Bool.or_eq_false_iff] at hm
  refine ⟨hm.1.1, hm.1.2, fun c hc => ?_⟩
  have h := hm.2
  rw [hc] at h
  simpa using h

omit [Boxes.Ambient] in
/-- A sort reads no option of `floatOnlyOptions`. -/
theorem sortReads_not_floatOnly {keys : List SortKey} : ∀ p ∈ sortReads keys,
    p.2.1 ∉ floatOnlyOptions := by
  intro p hp
  simp only [sortReads, List.mem_append, List.mem_map] at hp
  rcases hp with ⟨k, -, rfl⟩ | hp
  · simp [floatOnlyOptions, aggInterpreted]
  · split at hp
    · rw [List.mem_singleton.mp hp]; simp [floatOnlyOptions, aggInterpreted]
    · simp at hp

theorem Measure.inputsI_noDouble (hI : I.Within t) {m : Measure} (hm : m.mayDouble = false)
    (hl : ∀ p ∈ m.reads, NearRef t p) {rows : Relation} (hr : NoDoubles rows) :
    m.inputs rows I = m.inputs rows := by
  obtain ⟨-, ha, hf⟩ := Measure.mayDouble_parts hm
  have hla : ∀ c ∈ m.arg.ctors, ∀ p ∈ ctorReads c, NearRef t p := fun c hc p hp =>
    hl p (by simp only [Measure.reads, List.mem_append]; exact .inl (.inl (Expr.ctorReads_sub hc p hp)))
  have hk : m.kept rows I = m.kept rows := by
    unfold Measure.kept
    cases hc : m.filter with
    | none => rfl
    | some c =>
      refine List.filter_congr fun row hrow => ?_
      rw [Expr.evalI_noDouble hI (hf c hc) (fun x hx p hp => hl p (by
        simp only [Measure.reads, List.mem_append, hc, Option.map_some, Option.getD_some]
        exact .inl (.inr (Expr.ctorReads_sub hx p hp)))) (hr row hrow)]
  have hkr : NoDoubles (m.kept rows) := hr.sub fun row h => by
    unfold Measure.kept at h; split at h
    · exact h
    · exact (List.mem_filter.mp h).1
  unfold Measure.inputs
  simp only [hk, List.map_congr_left fun row hrow => Expr.evalI_noDouble hI ha hla (hkr row hrow)]

/-- An aggregate without doubles allows, under `t`, what the reference allows. -/
theorem AggFn.allowedP_noDouble {f : AggFn} (hf : f.mayDouble = false)
    (hl : ∀ p ∈ f.reads, NearRef t p) {vs : List Value} (hvs : ∀ v ∈ vs, v.hasDouble = false)
    {q : Option Nat} {v : Value} (h : f.AllowedP t q vs v) :
    f.AllowedP Profile.reference.table q vs v ∧ v.hasDouble = false := by
  rcases h with h | h
  · have hp := (AggFn.allowedChoice_of_mayDouble hf t vs v).mp h
    exact ⟨.inl ((AggFn.allowedChoice_of_mayDouble hf _ vs v).mpr hp), hp.hasDouble hf hvs⟩
  · exact absurd h (AggExtra.false_of_noDouble (fun p hp => hl p (List.mem_append_left _ hp)) hvs
      (AggFn.apply_hasDouble hf hvs))

/-- Where `t` is near the reference at a function's reads, it has no
`MeasureExtra`: `agg_nulls` is not a double option (D78). -/
theorem MeasureExtra.false_of_nearRef {m : Measure} {rows : Relation} {I : Impl}
    (hl : ∀ p ∈ ctorReads (.agg m.fn), NearRef t p) : ¬MeasureExtra t m rows I := by
  rintro ⟨r, hr, os, hos, ho, ⟨b, hb, hn⟩, -⟩
  refine hn ((hl _ (MeasureExtra.mem_ctorReads hr hos ho)).mem (by simp [aggInterpreted]) ?_)
  rw [ProfileTable.refAt_allows_of_not_mem (by simp [floatOnlyOptions, aggInterpreted])]
  exact hb

/-- `empty_group_aggregates` is not a double option either. -/
theorem Measure.EmptyExtra.false_of_nearRef {m : Measure} {rows : Relation} {I : Impl}
    (hl : ∀ p ∈ ctorReads (.agg m.fn), NearRef t p) : ¬m.EmptyExtra t rows I := fun h =>
  have hx := h.1.refAt (os := floatOnlyOptions) (by simp [floatOnlyOptions, aggInterpreted])
  have ⟨_, _, _, _, _, _, _, hb, hn⟩ := hx.monoOn (fun p hp _ => hl p hp) h.2
  hn hb

theorem Measure.allowedP_noDouble (hI : I.Within t) {m : Measure} (hm : m.mayDouble = false)
    (hl : ∀ p ∈ m.reads, NearRef t p) {rows : Relation} (hr : NoDoubles rows) {v : Value}
    (h : m.AllowedP t I rows v) :
    m.AllowedP Profile.reference.table Impl.lean rows v ∧ v.hasDouble = false := by
  obtain ⟨w, ⟨s, hs, hsort, ha⟩, hw⟩ := h.canon
  have ha := ha.resolve_right fun hk => MeasureExtra.false_of_nearRef
    (fun p hp => hl p (List.mem_append_right _ (List.mem_append_left _ (List.mem_append_left _ hp)))) hk.1
  have hsr := hr.perm hs
  rw [Measure.inputsI_noDouble hI hm hl hsr] at ha
  have hf := (Measure.mayDouble_parts hm).1
  obtain ⟨h1, h2⟩ := AggFn.allowedP_noDouble hf
    (fun p hp => hl p (List.mem_append_right _ (List.mem_append_left _ hp)))
    (Measure.inputs_hasDouble (Measure.mayDouble_parts hm).2.1 hsr) ha
  obtain rfl := Value.eq_of_canonV hw h2
  refine ⟨Measure.PickP.allowed ⟨s, hs, fun hso => NullsSortedP.monoOn (fun p hp => ?_) (hsort hso),
    .inl h1⟩, h2⟩
  exact (hl p (List.mem_append_right _ (List.mem_append_right _
    (List.mem_append_left _
      (by simp only [Measure.sortReads, hso, ↓reduceIte]; exact hp))))).of_refAt
    (sortReads_not_floatOnly p hp)

omit [Boxes.Ambient] in
theorem Row.canon_of_noDouble {row : Row} (h : ∀ v ∈ row, v.hasDouble = false) : row.canon = row := by
  simp only [Row.canon]
  exact (List.map_congr_left fun v hv => Value.canonV_of_hasDouble (h v hv)).trans (List.map_id _)

omit [Boxes.Ambient] in
/-- A representative of rows without doubles is one of them. -/
theorem IsReps.noDoubles {l reps : List Row} (h : IsReps Row.canon l reps) (hl : NoDoubles l) :
    NoDoubles reps := fun x hx => by
  obtain ⟨y, hy, -, hxy | hxy⟩ := h.2.1 x hx
  · exact hxy ▸ hl y hy
  · rw [hxy, Row.canon_of_noDouble (hl y hy)]; exact hl y hy

/-! ## Aggregates, windows and sorts -/

theorem aggAllowedP_noDouble (hI : I.Within t) {gs : List Expr} {ms : List Measure}
    (hg : gs.any Expr.mayDouble = false) (hm : ms.any Measure.mayDouble = false)
    (hlg : ∀ c ∈ gs.flatMap Expr.ctors, ∀ p ∈ ctorReads c, NearRef t p)
    (hlm : ∀ p ∈ ms.flatMap Measure.reads, NearRef t p)
    {rows out : Relation} (hr : NoDoubles rows) (h : aggAllowedP t I gs ms rows out) :
    aggAllowedP Profile.reference.table Impl.lean gs ms rows out ∧ NoDoubles out := by
  have hk : ∀ row ∈ rows, groupKey gs row I = groupKey gs row := fun row hrow =>
    evalI_noDouble_list hI hg hlg (hr row hrow)
  have hgr : ∀ k, groupRows gs rows k I = groupRows gs rows k := fun k => by
    unfold groupRows; exact List.filter_congr fun row hrow => by rw [hk row hrow]
  have hgrn : ∀ k, NoDoubles (groupRows gs rows k) := fun k =>
    hr.sub fun _ h => (List.mem_filter.mp h).1
  have hms : ∀ {rows'}, NoDoubles rows' → ∀ m ∈ ms, ∀ v, m.AllowedP t I rows' v →
      m.AllowedP Profile.reference.table Impl.lean rows' v ∧ v.hasDouble = false :=
    fun hr' m hmem v hv => Measure.allowedP_noDouble hI
      (by simp only [List.any_eq_false] at hm; simpa using hm m hmem)
      (fun p hp => hlm p (List.mem_flatMap.mpr ⟨m, hmem, hp⟩)) hr' hv
  have hvs : ∀ {rows'} {vs : List Value}, NoDoubles rows' →
      Forall2 (fun m v => m.AllowedP t I rows' v) ms vs →
      Forall2 (fun m v => m.AllowedP Profile.reference.table Impl.lean rows' v) ms vs ∧
        ∀ v ∈ vs, v.hasDouble = false := fun hr' h2 =>
    ⟨Forall2.imp_mem (fun m hmem v hv => (hms hr' m hmem v hv).1) h2, fun v hv => by
      obtain ⟨m, hmem, hmv⟩ := Forall2.mem_right h2 hv
      exact (hms hr' m hmem v hmv).2⟩
  unfold aggAllowedP at h ⊢
  by_cases hge : gs.isEmpty = true
  · simp only [hge, ↓reduceIte] at h ⊢
    obtain ⟨vs, rfl, h2⟩ := h
    obtain ⟨h3, h4⟩ := hvs hr h2
    exact ⟨⟨vs, rfl, h3⟩, fun row hrow v hv => by
      rw [List.mem_singleton.mp hrow] at hv; exact h4 v hv⟩
  · simp only [Bool.not_eq_true] at hge
    simp only [hge, Bool.false_eq_true, ↓reduceIte] at h ⊢
    obtain ⟨ks, hreps, h2⟩ := h
    rw [List.map_congr_left hk] at hreps
    have hks : NoDoubles ks := hreps.noDoubles fun row hrow v hv => by
      obtain ⟨y, hy, rfl⟩ := List.mem_map.mp hrow
      exact eval_hasDouble_list hg (hr y hy) v hv
    refine ⟨⟨ks, hreps, Forall2.imp_mem (fun k _ row h' => ?_) h2⟩, fun row hrow => ?_⟩
    · obtain ⟨vs, hrow, hv⟩ := h'
      rw [hgr] at hv; exact ⟨vs, hrow, (hvs (hgrn k) hv).1⟩
    · obtain ⟨k, hk', vs, rfl, hv⟩ := Forall2.mem_right h2 hrow
      rw [hgr] at hv
      intro v hv'
      rcases List.mem_append.mp hv' with h | h
      · exact hks k hk' v h
      · exact (hvs (hgrn k) hv).2 v h

theorem WinFn.allowedP_noDouble {f : WinFn} (hf : f.mayDouble = false)
    (hl : ∀ p ∈ f.reads, NearRef t p) {pb pa : List Row} {x : Row}
    (hr : NoDoubles (pb ++ x :: pa)) {v : Value} (h : f.AllowedP t pb x pa v) :
    f.AllowedP Profile.reference.table pb x pa v ∧ v.hasDouble = false := by
  cases f with
  | agg m sort fr =>
    simp only [WinFn.mayDouble] at hf
    have hfr : NoDoubles (fr.rows sort pb x pa) := hr.sub fun _ h => Frame.mem_rows h
    simp only [WinFn.AllowedP] at h ⊢
    split at h
    · rename_i ho
      simp only [ho, ite_true]
      rcases h with h | ⟨hs, -⟩
      · have := Measure.allowedP_noDouble (Impl.lean_within t) hf
          (fun p hp => hl p (List.mem_append_left _ hp)) hfr h
        exact ⟨.inl this.1, this.2⟩
      · have := (Measure.mayDouble_parts hf).1
        rcases hs with hs | hs <;> simp [hs, AggFn.mayDouble] at this
    · rename_i ho
      simp only [ho, Bool.false_eq_true, ↓reduceIte]
      have hl : ∀ p ∈ ctorReads (.agg m.fn), NearRef t p := fun p hp =>
        hl p (List.mem_append_left _ (List.mem_append_right _
          (List.mem_append_left _ (List.mem_append_left _ hp))))
      obtain ⟨w, hw, hv⟩ := h.resolve_right (Measure.EmptyExtra.false_of_nearRef hl)
      replace hw := hw.resolve_right fun hk => MeasureExtra.false_of_nearRef hl hk.1
      have hd : w.hasDouble = false := by
        rw [← Value.hasDouble_canonV, WinFn.Allowed.canon hw, Value.hasDouble_canonV]
        exact WinFn.valueIn_hasDouble (f := .agg m sort fr) hf hr
      obtain rfl := Value.eq_of_canonV (v := v) (w := w) (hv.elim (· ▸ rfl) (·.2.1)) hd
      exact ⟨.inl ⟨v, .inl hw, .inl rfl⟩, hd⟩
  | _ => exact ⟨h, by rw [show v = _ from h]; exact WinFn.valueIn_hasDouble hf hr⟩

theorem windowRowsP_noDouble {part : List Nat} {fns : List WinFn}
    (hf : fns.any WinFn.mayDouble = false) (hl : ∀ p ∈ fns.flatMap WinFn.reads, NearRef t p) :
    ∀ {before after : List Row} {out : Relation}, NoDoubles before → NoDoubles after →
      windowRowsP t part fns before after out →
      windowRowsP Profile.reference.table part fns before after out ∧ NoDoubles out
  | _, [], out, _, _, h => by
    have h' : out = [] := h
    subst h'
    exact ⟨rfl, fun _ h => by simp at h⟩
  | before, x :: after, out, hb, ha, h => by
    obtain ⟨vs, rest, rfl, h2, h3⟩ := h
    have hx : ∀ v ∈ x, v.hasDouble = false := ha x (List.mem_cons_self ..)
    have hpart : NoDoubles (before.filter (samePart part x) ++ x :: after.filter (samePart part x)) :=
      fun row hrow => by
        simp only [List.mem_append, List.mem_cons, List.mem_filter] at hrow
        rcases hrow with ⟨h, -⟩ | rfl | ⟨h, -⟩
        · exact hb row h
        · exact hx
        · exact ha row (List.mem_cons_of_mem _ h)
    have hfn : ∀ f ∈ fns, ∀ v, WinFn.AllowedP t (before.filter (samePart part x)) x
        (after.filter (samePart part x)) f v →
        WinFn.AllowedP Profile.reference.table (before.filter (samePart part x)) x
          (after.filter (samePart part x)) f v ∧ v.hasDouble = false :=
      fun f hmem v hv => WinFn.allowedP_noDouble
        (by simp only [List.any_eq_false] at hf; simpa using hf f hmem)
        (fun p hp => hl p (List.mem_flatMap.mpr ⟨f, hmem, hp⟩)) hpart hv
    obtain ⟨h4, h5⟩ := windowRowsP_noDouble hf hl (before := before ++ [x])
      (fun row hrow => by
        rcases List.mem_append.mp hrow with h | h
        · exact hb row h
        · rw [List.mem_singleton.mp h]; exact hx)
      (fun row hrow => ha row (List.mem_cons_of_mem _ hrow)) h3
    refine ⟨⟨vs, rest, rfl, Forall2.imp_mem (fun f hmem v hv => (hfn f hmem v hv).1) h2, h4⟩, ?_⟩
    intro row hrow
    rcases List.mem_cons.mp hrow with rfl | hrow
    · intro v hv
      rcases List.mem_append.mp hv with h | h
      · exact hx v h
      · obtain ⟨f, hmem, hfv⟩ := Forall2.mem_right h2 h
        exact (hfn f hmem v hfv).2
    · exact h5 row hrow

omit [Boxes.Ambient] in
theorem any_congr_mem {α : Type} {l : List α} {f g : α → Bool} (h : ∀ a ∈ l, f a = g a) :
    l.any f = l.any g := by
  induction l with
  | nil => rfl
  | cons a l ih => simp only [List.any_cons, h a (List.mem_cons_self ..),
      ih fun b hb => h b (List.mem_cons_of_mem _ hb)]

omit [Boxes.Ambient] in
theorem NoDoubles.cross {x y : Relation} (hx : NoDoubles x) (hy : NoDoubles y) :
    NoDoubles (crossRows x y) := fun row hrow v hv => by
  simp only [crossRows, List.mem_flatMap, List.mem_map] at hrow
  obtain ⟨a, ha, b, hb, rfl⟩ := hrow
  rcases List.mem_append.mp hv with h | h
  · exact hx a ha v h
  · exact hy b hb v h

end

/-! ## The plan -/

section
variable {t : ProfileTable} {I : Impl} {cat : Catalog} {tk : String → List Kind}

omit [Boxes.Ambient] in
/-- The rows of a table whose kinds hold no double hold none. -/
theorem Catalog.noDoubles_read (hcat : cat.WF) (hk : cat.HasKinds tk) {tb : String}
    (hd : (fitKinds (cat tb).arity (tk tb)).any Kind.mayDouble = false) : NoDoubles (cat tb).rows := by
  intro row hrow v hv
  obtain ⟨i, hi, rfl⟩ := List.mem_iff_getElem.mp hv
  have hkind := hk tb row hrow i
  rw [List.getD_eq_getElem?_getD (l := row), List.getElem?_eq_getElem hi, Option.getD_some] at hkind
  refine Value.hasDouble_of_hasKind hkind ?_
  simp only [List.any_eq_false] at hd
  have hmem : (tk tb).getD i .other ∈ fitKinds (cat tb).arity (tk tb) :=
    List.mem_map.mpr ⟨i, List.mem_range.mpr (hcat tb row hrow ▸ hi), rfl⟩
  simpa using hd _ hmem

omit [Boxes.Ambient] in
theorem NoDoubles.append_row {x y : Row} (hx : ∀ v ∈ x, v.hasDouble = false)
    (hy : ∀ v ∈ y, v.hasDouble = false) : ∀ v ∈ x ++ y, v.hasDouble = false := fun v hv => by
  rcases List.mem_append.mp hv with h | h
  · exact hx v h
  · exact hy v h

/-- **The induction**: under `t` and functions within it, a plan without
doubles gives what the reference gives, and no double. -/
theorem Rel.allowedI_noDouble (hI : I.Within t) (hcat : cat.WF) (hk : cat.HasKinds tk) :
    ∀ {r : Rel}, r.mayDouble cat tk = false → (∀ p ∈ r.reads, NearRef t p) → ∀ {out : Relation},
      r.AllowedI t I cat out → r.AllowedI Profile.reference.table Impl.lean cat out ∧ NoDoubles out
  | .read _, hd, _, _, h => ⟨h, (Catalog.noDoubles_read hcat hk hd).perm h⟩
  | .values _ rows, hd, _, _, h => ⟨h, NoDoubles.perm (fun row hrow v hv => by
      simp only [Rel.mayDouble, List.any_eq_false] at hd
      have := hd row hrow
      simp only [List.any_eq_true, not_exists, not_and, Bool.not_eq_true] at this
      exact this v hv) h⟩
  | .filter r c, hd, hl, _, ⟨i, hi, ho⟩ => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    obtain ⟨hi', hn⟩ := Rel.allowedI_noDouble hI hcat hk hd.1
      (fun p hp => hl p (List.mem_append_left _ hp)) hi
    have hc : ∀ x ∈ c.ctors, ∀ p ∈ ctorReads x, NearRef t p := fun x hx p hp =>
      hl p (Rel.ctorReads_sub (r := .filter r c) (List.mem_append_right _ hx) p hp)
    have heq : (i.filter fun row => (c.eval row I).isTrue) = i.filter fun row => (c.eval row).isTrue :=
      List.filter_congr fun row hrow => by rw [Expr.evalI_noDouble hI hd.2 hc (hn row hrow)]
    exact ⟨⟨i, hi', ho.trans heq⟩, ho ▸ hn.sub fun _ h => (List.mem_filter.mp h).1⟩
  | .project r es, hd, hl, _, ⟨i, hi, ho⟩ => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    obtain ⟨hi', hn⟩ := Rel.allowedI_noDouble hI hcat hk hd.1
      (fun p hp => hl p (List.mem_append_left _ hp)) hi
    have hc : ∀ x ∈ es.flatMap Expr.ctors, ∀ p ∈ ctorReads x, NearRef t p := fun x hx p hp =>
      hl p (Rel.ctorReads_sub (r := .project r es) (List.mem_append_right _ hx) p hp)
    have heq : (i.map fun row => row ++ es.map (·.eval row I)) =
        i.map fun row => row ++ es.map (·.eval row) :=
      List.map_congr_left fun row hrow => by rw [evalI_noDouble_list hI hd.2 hc (hn row hrow)]
    refine ⟨⟨i, hi', ho.trans heq⟩, ?_⟩
    rw [ho, heq]
    intro row hrow
    obtain ⟨row0, h0, rfl⟩ := List.mem_map.mp hrow
    exact NoDoubles.append_row (hn row0 h0) (eval_hasDouble_list hd.2 (hn row0 h0))
  | .emit r _, hd, hl, _, ⟨i, hi, ho⟩ => by
    obtain ⟨hi', hn⟩ := Rel.allowedI_noDouble (r := r) hI hcat hk hd hl hi
    refine ⟨⟨i, hi', ho⟩, ?_⟩
    rw [ho]
    intro row hrow v hv
    obtain ⟨row0, h0, rfl⟩ := List.mem_map.mp hrow
    obtain ⟨j, -, rfl⟩ := List.mem_map.mp hv
    exact hasDouble_getD (hn row0 h0) j
  | .cross a b, hd, hl, _, ⟨x, y, hx, hy, ho⟩ => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    obtain ⟨hx', hnx⟩ := Rel.allowedI_noDouble hI hcat hk hd.1
      (fun p hp => hl p (List.mem_append_left _ hp)) hx
    obtain ⟨hy', hny⟩ := Rel.allowedI_noDouble hI hcat hk hd.2
      (fun p hp => hl p (List.mem_append_right _ hp)) hy
    exact ⟨⟨x, y, hx', hy', ho⟩, (NoDoubles.cross hnx hny).perm ho⟩
  | .unionAll a b, hd, hl, _, ⟨x, y, hx, hy, ho⟩ => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    obtain ⟨hx', hnx⟩ := Rel.allowedI_noDouble hI hcat hk hd.1
      (fun p hp => hl p (List.mem_append_left _ hp)) hx
    obtain ⟨hy', hny⟩ := Rel.allowedI_noDouble hI hcat hk hd.2
      (fun p hp => hl p (List.mem_append_right _ hp)) hy
    refine ⟨⟨x, y, hx', hy', ho⟩, NoDoubles.perm (fun row hrow => ?_) ho⟩
    rcases List.mem_append.mp hrow with h | h
    · exact hnx row h
    · exact hny row h
  | .join a b .inner on, hd, hl, _, ⟨x, y, hx, hy, ho⟩ => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    obtain ⟨hx', hnx⟩ := Rel.allowedI_noDouble hI hcat hk hd.1.1
      (fun p hp => hl p (by simp only [Rel.reads, List.mem_append]; exact .inl (.inl (.inl hp)))) hx
    obtain ⟨hy', hny⟩ := Rel.allowedI_noDouble hI hcat hk hd.1.2
      (fun p hp => hl p (by simp only [Rel.reads, List.mem_append]; exact .inl (.inl (.inr hp)))) hy
    have hc : ∀ c ∈ on.ctors, ∀ p ∈ ctorReads c, NearRef t p := fun c hc p hp =>
      hl p (Rel.ctorReads_sub (r := .join a b .inner on) (List.mem_append_right _ hc) p hp)
    have hcr := NoDoubles.cross hnx hny
    have heq : ((crossRows x y).filter fun row => (on.eval row I).isTrue) =
        (crossRows x y).filter fun row => (on.eval row).isTrue :=
      List.filter_congr fun row hrow => by rw [Expr.evalI_noDouble hI hd.2 hc (hcr row hrow)]
    refine ⟨⟨x, y, hx', hy', heq ▸ ho⟩, ?_⟩
    exact (hcr.sub fun _ h => (List.mem_filter.mp h).1).perm ho
  | .join a b .left on, hd, hl, _, ⟨x, y, hx, hy, ho⟩ => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    obtain ⟨hx', hnx⟩ := Rel.allowedI_noDouble hI hcat hk hd.1.1
      (fun p hp => hl p (by simp only [Rel.reads, List.mem_append]; exact .inl (.inl (.inl hp)))) hx
    obtain ⟨hy', hny⟩ := Rel.allowedI_noDouble hI hcat hk hd.1.2
      (fun p hp => hl p (by simp only [Rel.reads, List.mem_append]; exact .inl (.inl (.inr hp)))) hy
    have hc : ∀ c ∈ on.ctors, ∀ p ∈ ctorReads c, NearRef t p := fun c hc p hp =>
      hl p (Rel.ctorReads_sub (r := .join a b .left on) (List.mem_append_right _ hc) p hp)
    have hm : ∀ row ∈ x, NoDoubles (y.map (row ++ ·)) := fun row hrow r hr => by
      obtain ⟨z, hz, rfl⟩ := List.mem_map.mp hr
      exact NoDoubles.append_row (hnx row hrow) (hny z hz)
    have heq : ∀ row ∈ x, leftJoinRow on (b.arity cat) y row I = leftJoinRow on (b.arity cat) y row :=
      fun row hrow => by
        unfold leftJoinRow
        rw [List.filter_congr fun r hr => by rw [Expr.evalI_noDouble hI hd.2 hc (hm row hrow r hr)]]
    refine ⟨⟨x, y, hx', hy', (flatMap_congr heq) ▸ ho⟩, NoDoubles.perm (fun r hr => ?_) ho⟩
    obtain ⟨row, hrow, hr⟩ := List.mem_flatMap.mp hr
    unfold leftJoinRow at hr
    dsimp only at hr
    split at hr
    · rw [List.mem_singleton.mp hr]
      refine NoDoubles.append_row (hnx row hrow) fun v hv => ?_
      rw [List.eq_of_mem_replicate hv]; exact Value.hasDouble_null
    · exact hm row hrow r (List.mem_filter.mp hr).1
  | .fetch r _ cnt, hd, hl, _, ⟨i, hi, ho⟩ => by
    obtain ⟨hi', hn⟩ := Rel.allowedI_noDouble (r := r) hI hcat hk hd hl hi
    refine ⟨⟨i, hi', ho⟩, ?_⟩
    subst ho
    cases cnt with
    | none => exact hn.sub fun _ h => List.mem_of_mem_drop h
    | some n => exact hn.sub fun _ h => List.mem_of_mem_drop (List.mem_of_mem_take h)
  | .window r part sort fns, hd, hl, _, ⟨i, hi, s, hs, hsort, o, hp, hw⟩ => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    obtain ⟨hi', hn⟩ := Rel.allowedI_noDouble hI hcat hk hd.1
      (fun p hp => hl p (List.mem_append_left _ hp)) hi
    obtain ⟨hw', hno⟩ := windowRowsP_noDouble hd.2
      (fun p hp => hl p (by simp only [Rel.reads, windowReads, List.mem_append]; exact .inr (.inl (.inl hp))))
      (before := []) (fun _ h => by simp at h) (hn.perm hs) hw
    have hsort' := NullsSortedP.monoOn (fun p hp' =>
      (hl p (by simp only [Rel.reads, windowReads, List.mem_append]; exact .inr (.inl (.inr hp')))).of_refAt
        (sortReads_not_floatOnly p hp')) hsort
    exact ⟨⟨i, hi', s, hs, hsort', o, hp, hw'⟩, hno.perm hp⟩
  | .semi a b anti on, hd, hl, _, ⟨x, y, hx, hy, ho⟩ => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    obtain ⟨hx', hnx⟩ := Rel.allowedI_noDouble hI hcat hk hd.1.1
      (fun p hp => hl p (by simp only [Rel.reads, List.mem_append]; exact .inl (.inl (.inl hp)))) hx
    obtain ⟨hy', hny⟩ := Rel.allowedI_noDouble hI hcat hk hd.1.2
      (fun p hp => hl p (by simp only [Rel.reads, List.mem_append]; exact .inl (.inl (.inr hp)))) hy
    have hc : ∀ c ∈ on.ctors, ∀ p ∈ ctorReads c, NearRef t p := fun c hc p hp =>
      hl p (Rel.ctorReads_sub (r := .semi a b anti on) (List.mem_append_right _ hc) p hp)
    have heq : (x.filter fun row => hasMatch on y row I != anti) =
        x.filter fun row => hasMatch on y row != anti :=
      List.filter_congr fun row hrow => by
        unfold hasMatch
        rw [any_congr_mem fun z hz => by
          rw [Expr.evalI_noDouble hI hd.2 hc (NoDoubles.append_row (hnx row hrow) (hny z hz))]]
    exact ⟨⟨x, y, hx', hy', heq ▸ ho⟩, (hnx.sub fun _ h => (List.mem_filter.mp h).1).perm ho⟩
  | .orderBy r _, hd, hl, _, ⟨i, hi, hp, hs⟩ => by
    obtain ⟨hi', hn⟩ := Rel.allowedI_noDouble (r := r) hI hcat hk hd
      (fun p hp => hl p (List.mem_append_left _ hp)) hi
    exact ⟨⟨i, hi', hp, SortedP.monoOn (fun p hp' =>
      (hl p (List.mem_append_right _ hp')).of_refAt (sortReads_not_floatOnly p hp')) hs⟩, hn.perm hp⟩
  | .distinct r, hd, hl, _, ⟨i, hi, d, hrep, hp⟩ => by
    obtain ⟨hi', hn⟩ := Rel.allowedI_noDouble (r := r) hI hcat hk hd
      (fun p hp => hl p (List.mem_append_left _ hp)) hi
    exact ⟨⟨i, hi', d, hrep, hp⟩, (hrep.noDoubles hn).perm hp⟩
  | .aggregate r gs ms, hd, hl, _, ⟨i, hi, o, hp, ha⟩ => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at hd
    obtain ⟨hi', hn⟩ := Rel.allowedI_noDouble hI hcat hk hd.1.1
      (fun p hp => hl p (by simp only [Rel.reads, List.mem_append]; exact .inl (.inl (.inl hp)))) hi
    obtain ⟨ha', hno⟩ := aggAllowedP_noDouble hI hd.1.2 hd.2
      (fun c hc p hp => hl p (Rel.ctorReads_sub (r := .aggregate r gs ms)
        (by simp only [Rel.ctors, List.mem_append]; exact .inl (.inr hc)) p hp))
      (fun p hp => hl p (by simp only [Rel.reads, List.mem_append]; exact .inl (.inr hp))) hn ha
    exact ⟨⟨i, hi', o, hp, ha'⟩, hno.perm hp⟩
  | .unnest r c, hd, hl, _, ⟨i, hi, ho⟩ => by
    obtain ⟨hi', hn⟩ := Rel.allowedI_noDouble (r := r) hI hcat hk hd hl hi
    refine ⟨⟨i, hi', ho⟩, NoDoubles.perm (fun row hrow v hv => ?_) ho⟩
    obtain ⟨x, hx, hrow⟩ := List.mem_flatMap.mp hrow
    obtain ⟨vs, w, hget, hw, rfl⟩ := mem_unnestRow hrow
    rcases List.mem_or_eq_of_mem_set hv with h | rfl
    · exact hn x hx v h
    · have := hasDouble_getD (hn x hx) c
      rw [hget, Value.hasDouble_list] at this
      exact Value.anyDouble_eq_false.mp this v hw

/-- **A plan without doubles transfers to the reference** (ruling 154, K5):
every result a profile's table `t` allows for `r` the reference allows, where
`t` with the reference's choices at `floatOnlyOptions` is within the reference
at every option `r` reads (`transferB`, decided per plan). -/
theorem Rel.transfer_of_noDouble (hcat : cat.WF) (hk : cat.HasKinds tk) {r : Rel}
    (hd : r.mayDouble cat tk = false)
    (htr : transferB r Profile.reference.table (t.refAt floatOnlyOptions) = true) {out : Relation} :
    r.AllowedP t cat out → r.AllowedP Profile.reference.table cat out := by
  rintro ⟨I, hI, ho⟩
  exact ⟨Impl.lean, Impl.lean_within _, (Rel.allowedI_noDouble hI hcat hk hd
    (leAt_of_transferB htr) ho).1⟩


/-- **A plan without doubles is `FloatOpenSafeP`** under the same conditions,
where it has no open measure (ruling 154, K5): the transfer, then the
reference's side condition (`Rel.floatOpenSafe_of_closed`).

`hcl` stays a hypothesis: a plan without doubles need not be `closedB`. An
integer `BIT_AND` or `QUANTILE_DISC` is neither sorted nor `orderFree`
(`AggFn.decomposable` leaves them out), so `Measure.closedB` is false of it. -/
theorem Rel.floatOpenSafeP_of_noDouble {q : Obs} {ctx : ObsCtx} (hc : ctx.ReflAt q)
    (hcat : cat.WF) (hk : cat.HasKinds tk) {r : Rel} (hd : r.mayDouble cat tk = false)
    (hcl : r.closedB = true)
    (htr : transferB r Profile.reference.table (t.refAt floatOnlyOptions) = true) :
    r.FloatOpenSafeP q ctx t cat :=
  fun out ho => Rel.floatOpenSafe_of_closed hc hcl out
    (Rel.allowedP_reference.mp (Rel.transfer_of_noDouble hcat hk hd htr ho))

end

end Substrait
