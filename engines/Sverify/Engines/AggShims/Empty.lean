import Sverify.Engines.AggShims.Kind

/-!
# The empty-group shim (#2539 B2, ruling 289 R3)

`AggShimKind.empty` decides `empty_group_aggregates` (no values): a measure
whose group reads it, where the table opens it, is computed with a `COUNT` of
the same values beside it, the guard reading both, and the result is `CASE WHEN COUNT = 0 THEN NULL ELSE native
END` (Polars's `sum_empty_null`). A window's aggregate gets the same over its
frame, so a frame without values is NULL too.

The guard reads only integers (a `COUNT`, `n = 0`), where no option of
`zero_sign`, `nan_equality` or `nan_order` applies, so it is exact under every
table (`emptyGuard_eval`).
-/

namespace Substrait
open Functions
variable [Boxes.Ambient]

/-- The option the kind decides. -/
def emptyOptions : List String := ["empty_group_aggregates"]

/-- Does `f`, a sum or `string_agg`, read `empty_group_aggregates` where `t` opens it? `array_agg`
reads it too, and `AggShimKind.collect` shims it there (ruling 330). -/
def AggFn.emptyOpen (t : ProfileTable) (f : AggFn) : Bool :=
  f != .collect &&
    (ctorReads (.agg f)).any fun p => p.2.1 == "empty_group_aggregates" && t.opensAt p

/-- `COUNT` of the values a measure aggregates: its argument, filter and
`DISTINCT`, without its sort. -/
def Measure.counted (m : Measure) : Measure := { m with fn := .count, sort := [] }

/-- `CASE WHEN n = 0 THEN NULL ELSE v END`, of the columns `v` and `n`. -/
def emptyGuard (v n : Nat) : Expr :=
  .ifThen (.bin .eq (.field n) (.lit (.int 0))) (.lit .null) (.field v)


/-! ## The table with the reference's behaviour at `empty_group_aggregates` -/

section Tables
variable {t : ProfileTable}

/-- `empty_group_aggregates`' scope, read without unfolding `optionScope`'s
other cases. -/
theorem optionScope_empty (c : Ctor) (args : List Value) (q : Option Nat) :
    optionScope "empty_group_aggregates" c args q =
      (emptyReads c && args.isEmpty) := rfl

omit [Boxes.Ambient] in
theorem not_mem_emptyOptions_of_interpreted {o : String} (ho : o ∈ aggInterpreted) :
    o ∉ emptyOptions := by
  simp only [aggInterpreted, List.mem_cons, List.not_mem_nil, or_false] at ho
  rcases ho with rfl | rfl | rfl <;> simp [emptyOptions]

omit [Boxes.Ambient] in
theorem emptyOptions_not_interpreted : ∀ o ∈ emptyOptions, o ∉ aggInterpreted :=
  fun _ ho hi => not_mem_emptyOptions_of_interpreted hi ho

/-- A call is no extra of `t.refAt emptyOptions` beyond `t`'s: those options
apply only to aggregates. -/
theorem CallExtra.refAt {c : Ctor} {args : List Value} (hc : ∀ f, c ≠ .agg f) :
    CallExtra t c args → CallExtra (t.refAt emptyOptions) c args := by
  rintro ⟨o, hx, hs⟩
  have hno : o ∉ emptyOptions := by
    intro hm
    simp only [emptyOptions, List.mem_cons, List.not_mem_nil, or_false] at hm
    subst hm
    cases c with
    | agg f => exact hc f rfl
    | _ => simp [optionScope_empty, emptyReads] at hs
  exact ⟨o, hx.refAt hno, hs⟩

theorem Impl.Within.refAt {I : Impl} (h : I.Within t) : I.Within (t.refAt emptyOptions) :=
  ⟨fun f v => (h.1 f v).imp_right (CallExtra.refAt fun _ => Ctor.noConfusion),
    fun f v w => (h.2 f v w).imp_right (CallExtra.refAt fun _ => Ctor.noConfusion)⟩

/-- An aggregate of some values is no extra of `t.refAt emptyOptions` beyond
`t`'s: `empty_group_aggregates`'s scope is no values. -/
theorem AggExtra.refAt_of_ne_nil {f : AggFn} {q : Option Nat} {vs : List Value} (hv : vs ≠ []) :
    AggExtra t f q vs → AggExtra (t.refAt emptyOptions) f q vs := by
  rintro ⟨o, hx, hs⟩
  have hno : o ∉ emptyOptions := by
    intro hm
    simp only [emptyOptions, List.mem_cons, List.not_mem_nil, or_false] at hm
    subst hm
    simp [optionScope_empty, hv] at hs
  exact ⟨o, hx.refAt hno, hs⟩

end Tables

/-! ## The functions whose group reads `empty_group_aggregates` -/

omit [Boxes.Ambient] in
/-- Only `SUM`, `AVG`, `string_agg` and `array_agg` are in a group that lists
`empty_group_aggregates`. -/
theorem Functions.emptyGroup_rows : (Functions.all ++ Functions.casts).all (fun row =>
    !((groups.lookup row.group).getD []).contains "empty_group_aggregates" ||
      row.ctor == some (.agg .sum) || row.ctor == some (.agg .iavg) ||
      row.ctor == some (.agg .fsum) || row.ctor == some (.agg .avg) ||
      row.ctor == some (.agg (.concat "")) || row.ctor == some (.agg .collect)) = true := by
  decide +kernel

omit [Boxes.Ambient] in
/-- **The functions the kind shims**: `SUM`, `AVG` and `string_agg`. -/
theorem AggFn.cases_of_emptyOpen {t : ProfileTable} {f : AggFn} (h : f.emptyOpen t = true) :
    f = .sum ∨ f = .iavg ∨ f = .fsum ∨ f = .avg ∨ ∃ sep, f = .concat sep := by
  simp only [AggFn.emptyOpen, Bool.and_eq_true] at h
  obtain ⟨hnc, h⟩ := h
  simp only [ctorReads, List.any_eq_true, Bool.and_eq_true, beq_iff_eq] at h
  split at h
  · rename_i row hrow
    obtain ⟨p, hp, ho, -⟩ := h
    simp only [List.mem_map, List.mem_filter] at hp
    obtain ⟨o, ⟨hmem, -⟩, rfl⟩ := hp
    have hc := List.find?_some hrow
    have hf := List.all_eq_true.mp Functions.emptyGroup_rows row (List.mem_of_find?_eq_some hrow)
    have hl : ((groups.lookup row.group).getD []).contains "empty_group_aggregates" = true := by
      simpa [List.contains_iff_mem, ← ho] using hmem
    simp only [hl, Bool.not_true, Bool.false_or, Bool.or_eq_true, beq_iff_eq] at hf hc
    rcases hf with ((((hf | hf) | hf) | hf) | hf) | hf <;> rw [hf, Option.some.injEq] at hc <;>
      cases f with
      | bit b => cases b <;> simp [Ctor.key] at hc
      | collect => exact absurd hnc (by decide)
      | _ => first
        | exact .inl rfl
        | exact .inr (.inl rfl)
        | exact .inr (.inr (.inl rfl))
        | exact .inr (.inr (.inr (.inl rfl)))
        | exact .inr (.inr (.inr (.inr ⟨_, rfl⟩)))
        | (simp only [Ctor.key, Ctor.agg.injEq] at hc; exact absurd hc AggFn.noConfusion)
  · simp at h

/-- **Over no values, such a function gives NULL in the reference**, under every table. -/
theorem AggFn.allowed_nil_of_emptyOpen {t : ProfileTable} {f : AggFn} (h : f.emptyOpen t = true)
    (u : ProfileTable) : f.AllowedChoice u [] .null := by
  rcases AggFn.cases_of_emptyOpen h with rfl | rfl | rfl | rfl | ⟨_, rfl⟩ <;>
    simp [AggFn.AllowedChoice, AggFn.Picks, AggFn.apply]

omit [Boxes.Ambient] in
/-- Such a function reads no `agg_nulls`. -/
theorem AggFn.nullsBlind_of_emptyOpen {t : ProfileTable} {f : AggFn} (h : f.emptyOpen t = true) :
    (ctorReads (.agg f)).any (·.2.1 == "agg_nulls") = false := by
  have hsep : ∀ sep, ctorReads (.agg (.concat sep)) = ctorReads (.agg (.concat "")) := fun _ => rfl
  rcases AggFn.cases_of_emptyOpen h with rfl | rfl | rfl | rfl | ⟨_, rfl⟩ <;>
    (try rw [hsep]) <;> decide +kernel

omit [Boxes.Ambient] in
/-- Such a function gives no member of a class. -/
theorem AggFn.not_tieOpen_of_emptyOpen {t u : ProfileTable} {f : AggFn} (h : f.emptyOpen t = true) :
    ¬f.TieOpen u := fun ⟨⟨_, hp⟩, _⟩ => by
  rcases AggFn.cases_of_emptyOpen h with he | he | he | he | ⟨_, he⟩ <;> simp [he] at hp

/-! ## The guard -/

theorem eq_int_reads (n : Int) {o : String} (ho : o ∈ ["nan_equality", "nan_order", "zero_sign"]) :
    optionScope o (.bin .eq) [.int n, .int 0] = false := by
  simp only [List.mem_cons, List.not_mem_nil, or_false] at ho
  rcases ho with rfl | rfl | rfl <;> rfl

omit [Boxes.Ambient] in
theorem rowOf_eq_group : (rowOf (.bin .eq)).map (·.group) = some "cmp" := by decide +kernel

/-- **`n = 0` of integers is exact** under every table: no option of `cmp`
applies to integers. -/
theorem Impl.Within.eq_int {t : ProfileTable} {I : Impl} (hI : I.Within t) (n : Int) :
    I.bin .eq (.int n) (.int 0) = .bool (n == 0) := by
  rcases hI.2 .eq (.int n) (.int 0) with h | ⟨o, ⟨r, hr, os, hos, ho, -, -⟩, hs⟩
  · rw [h]; rfl
  · have hg : r.group = "cmp" := by simpa [hr] using rowOf_eq_group
    have hl : groups.lookup "cmp" = some ["nan_equality", "nan_order", "zero_sign"] := rfl
    rw [hg, hl, Option.some.injEq] at hos
    subst hos
    simp [eq_int_reads n ho] at hs

theorem emptyGuard_eval {t : ProfileTable} {I : Impl} (hI : I.Within t) {row : Row} {v n : Nat}
    {k : Int} (hn : row.getD n .null = .int k) :
    (emptyGuard v n).eval row I = if k = 0 then .null else row.getD v .null := by
  simp only [emptyGuard, Expr.eval, hn, hI.eq_int k]
  by_cases hk : k = 0 <;> simp [hk, Value.isTrue]



/-! ## One aggregate -/

omit [Boxes.Ambient] in
theorem Expr.ctors_not_agg : ∀ {e : Expr} {c : Ctor}, c ∈ e.ctors → ∀ f, c ≠ .agg f
  | .lit _, _, h, _, _ | .field _, _, h, _, _ => by simp [Expr.ctors] at h
  | .un _ a, _, h, f, he => by
    rcases List.mem_cons.mp h with rfl | h
    · exact Ctor.noConfusion he
    · exact Expr.ctors_not_agg h f he
  | .bin _ a b, _, h, f, he => by
    rcases List.mem_cons.mp h with rfl | h
    · exact Ctor.noConfusion he
    · rcases List.mem_append.mp h with h | h
      · exact Expr.ctors_not_agg h f he
      · exact Expr.ctors_not_agg h f he
  | .ifThen c a b, _, h, f, he => by
    simp only [Expr.ctors, List.mem_append] at h
    rcases h with (h | h) | h <;> exact Expr.ctors_not_agg h f he
  | .hof _ l b, _, h, f, he => by
    simp only [Expr.ctors, List.mem_append] at h
    rcases h with h | h <;> exact Expr.ctors_not_agg h f he

/-- An option that applies only to aggregates: `empty_group_aggregates` and
`agg_nulls`, read at a measure's function alone. -/
def AggOnly (o : String) : Prop := ∀ c, optionApplies o c = true → ∃ f, c = .agg f

omit [Boxes.Ambient] in
theorem aggOnly_empty : AggOnly "empty_group_aggregates" := fun c ha => by
  cases c with
  | agg f => exact ⟨f, rfl⟩
  | _ => simp [optionApplies, emptyReads] at ha

omit [Boxes.Ambient] in
theorem aggOnly_nulls : AggOnly "agg_nulls" := fun c ha => by
  cases c with
  | agg f => exact ⟨f, rfl⟩
  | _ => simp [optionApplies] at ha

omit [Boxes.Ambient] in
/-- A read of an aggregate-only option is an aggregate's. -/
theorem ctorReads_aggOnly {o : String} (ha : AggOnly o) {c : Ctor} {p : Read}
    (hp : p ∈ ctorReads c) (ho : p.2.1 = o) : ∃ f, c = .agg f := by
  unfold ctorReads at hp
  split at hp
  · simp only [List.mem_map, List.mem_filter] at hp
    obtain ⟨o', ⟨-, happ⟩, rfl⟩ := hp
    simp only at ho
    subst ho
    exact ha c happ
  · simp at hp

omit [Boxes.Ambient] in
theorem Expr.reads_not_aggOnly {o : String} (ha : AggOnly o) {e : Expr} {p : Read}
    (hp : p ∈ e.reads) : p.2.1 ≠ o := by
  intro ho
  obtain ⟨c, hc, hp⟩ := List.mem_flatMap.mp hp
  obtain ⟨f, rfl⟩ := ctorReads_aggOnly ha hp ho
  exact Expr.ctors_not_agg hc f rfl

omit [Boxes.Ambient] in
theorem Expr.reads_not_empty {e : Expr} {p : Read} (hp : p ∈ e.reads) :
    p.2.1 ≠ "empty_group_aggregates" :=
  Expr.reads_not_aggOnly aggOnly_empty hp

omit [Boxes.Ambient] in
theorem sortReads_not_shim {keys : List SortKey} {p : Read} (hp : p ∈ sortReads keys) :
    p.2.1 ∉ emptyOptions := by
  simp only [sortReads, List.mem_append, List.mem_map] at hp
  rcases hp with ⟨k, -, rfl⟩ | hp
  · simp [emptyOptions]
  · split at hp
    · simp only [List.mem_singleton] at hp; subst hp; simp [emptyOptions]
    · simp at hp

omit [Boxes.Ambient] in
/-- A function's read of an option off `aggInterpreted` is its group's. -/
theorem AggFn.reads_ctor {f : AggFn} {p : Read} (hp : p ∈ f.reads) (ho : p.2.1 ∉ aggInterpreted) :
    p ∈ ctorReads (.agg f) := by
  simp only [AggFn.reads, List.mem_append] at hp
  rcases hp with hp | hp
  · exact hp
  · exfalso
    cases f with
    | quantile cont _ _ => cases cont <;> simp_all [aggInterpreted]
    | _ => simp_all [aggInterpreted]

omit [Boxes.Ambient] in
theorem AggFn.reads_empty {f : AggFn} {p : Read} (hp : p ∈ f.reads)
    (ho : p.2.1 = "empty_group_aggregates") : p ∈ ctorReads (.agg f) :=
  AggFn.reads_ctor hp (by simp [ho, aggInterpreted])

omit [Boxes.Ambient] in
/-- **A measure's read of an aggregate-only option is its function's.** -/
theorem Measure.reads_aggOnly {o : String} (ha : AggOnly o) (hi : o ∉ aggInterpreted)
    (hs : o ≠ "null_order" ∧ o ≠ "clustered") {m : Measure} {p : Read} (hp : p ∈ m.reads)
    (ho : p.2.1 = o) : p ∈ ctorReads (.agg m.fn) := by
  simp only [Measure.reads, List.mem_append] at hp
  rcases hp with (hp | hp) | hp | hp | hp
  · exact absurd ho (Expr.reads_not_aggOnly ha hp)
  · cases hf : m.filter with
    | none => simp [hf] at hp
    | some c =>
      simp only [hf, Option.map_some, Option.getD_some] at hp
      exact absurd ho (Expr.reads_not_aggOnly ha hp)
  · exact AggFn.reads_ctor hp (ho ▸ hi)
  · simp only [Measure.sortReads] at hp
    split at hp
    · rcases sortReads_opt hp with h | h
      · exact absurd (h.symm.trans ho) (Ne.symm hs.1)
      · exact absurd (h.symm.trans ho) (Ne.symm hs.2)
    · simp at hp
  -- Scalar functions meet the keys' options too, so neither is an aggregate's alone.
  · exfalso
    simp only [Measure.valueReads] at hp
    split at hp
    · simp only [keyReads, List.mem_cons, List.not_mem_nil, or_false] at hp
      rcases hp with rfl | rfl <;> subst ho <;>
        exact absurd (ha (.bin .eq) (by simp [optionApplies, Ctor.valueBlind])) (by simp)
    · simp at hp

theorem Measure.inputs_perm' (m : Measure) {xs ys : Relation} (I : Impl) (h : xs.Perm ys) :
    (m.inputs xs I).Perm (m.inputs ys I) := by
  have hk : (m.kept xs I).Perm (m.kept ys I) := by
    unfold Measure.kept; split
    · exact h
    · exact h.filter _
  unfold Measure.inputs
  split
  · exact canonReps_perm Value.leRaw_rawOrder ((hk.map _).filter _)
  · exact (hk.map _).filter _

/-- A `COUNT` is exact under every table: its group has no option. -/
theorem Measure.counted_allowedP {t : ProfileTable} {I : Impl} {m : Measure} {rows : Relation}
    {v : Value} (h : m.counted.AllowedP t I rows v) :
    ∃ s, s.Perm rows ∧ v = .int (m.inputs s I).length := by
  obtain ⟨s, hs, -, (hf | ⟨o, ⟨r, hr, os, hos, ho, -⟩, -⟩) | hx⟩ :=
    h.pick fun ⟨⟨_, h⟩, _⟩ => by simp [Measure.counted] at h
  · refine ⟨s, hs, ?_⟩
    rcases hf with hf | ⟨hc, -⟩
    · exact hf
    · simp [AggFn.classPick, Measure.counted] at hc
  · have hr' : rowOf (.agg .count) = some r := by simpa [Measure.counted] using hr
    have hg : r.group = "agg.plain" := by
      have : (rowOf (.agg .count)).map (·.group) = some "agg.plain" := by decide +kernel
      simpa [hr'] using this
    have hl : groups.lookup "agg.plain" = some [] := rfl
    rw [hg, hl, Option.some.injEq] at hos
    subst hos
    simp at ho
  · have := hx.1.reads
    simp only [Measure.counted] at this
    exact absurd this (by decide +kernel)

omit [Boxes.Ambient] in
theorem Measure.sortsP_refAt {t : ProfileTable} {m : Measure} {s : Relation}
    (h : m.fn.sorts = true → NullsSortedP t m.sort s) :
    m.fn.sorts = true → NullsSortedP (t.refAt emptyOptions) m.sort s :=
  fun hm => NullsSortedP.monoOn (fun _ hp => ProfileTable.leAt_self_refAt fun ho =>
    absurd ho (sortReads_not_shim hp)) (h hm)

/-- A shimmed measure has no `MeasureExtra`. -/
theorem AggFn.noMeasureExtra_of_emptyOpen {t : ProfileTable} {m : Measure} {rows : Relation}
    {I : Impl} (hm : m.fn.emptyOpen t = true) : ¬MeasureExtra t m rows I := fun hx =>
  Bool.false_ne_true ((AggFn.nullsBlind_of_emptyOpen hm).symm.trans hx.reads)

/-- **One shimmed measure**: its native value `a` and its `COUNT`'s `b`, as
`t` allows them, give through the guard a value `t.refAt` allows. -/
theorem Measure.shim_allowedP {t : ProfileTable} {I : Impl} {m : Measure} {rows : Relation}
    {a b : Value} (hm : m.fn.emptyOpen t = true) (ha : m.AllowedP t I rows a)
    (hb : m.counted.AllowedP t I rows b) :
    ∃ k : Int, b = .int k ∧ m.AllowedP (t.refAt emptyOptions) I rows (if k = 0 then .null else a) := by
  obtain ⟨s', hs', rfl⟩ := Measure.counted_allowedP hb
  obtain ⟨s, hs, hsort, hf⟩ := ha.pick (AggFn.not_tieOpen_of_emptyOpen hm)
  have hf := hf.resolve_right fun hk => AggFn.noMeasureExtra_of_emptyOpen hm hk.1
  refine ⟨_, rfl, Measure.PickP.allowed ?_⟩
  have hp := m.inputs_perm' I (hs.trans hs'.symm)
  by_cases hv : m.inputs s I = []
  · have hn : (m.inputs s' I).length = 0 := by rw [← hp.length_eq, hv]; rfl
    simp only [hn]
    exact ⟨s, hs, Measure.sortsP_refAt hsort, .inl (.inl (hv ▸ AggFn.allowed_nil_of_emptyOpen hm _))⟩
  · have hn : ((m.inputs s' I).length : Int) ≠ 0 := by
      have : 0 < (m.inputs s I).length := by
        cases h : m.inputs s I with
        | nil => exact absurd h hv
        | cons _ _ => simp
      rw [hp.length_eq] at this
      omega
    simp only [hn, ↓reduceIte]
    exact ⟨s, hs, Measure.sortsP_refAt hsort,
      .inl (hf.imp (AggFn.allowedChoice_refAt emptyOptions_not_interpreted _ _ _).mpr
        (AggExtra.refAt_of_ne_nil hv))⟩


/-! ## Windows -/

/-- A shimmed measure of no values that sorts nothing is the reference's NULL. -/
theorem Measure.allowedP_null {t : ProfileTable} {I : Impl} {m : Measure} {rows s : Relation}
    (hm : m.fn.emptyOpen t = true) (hso : m.fn.sorts = false) (hs : s.Perm rows)
    (hv : m.inputs s I = []) : m.AllowedP (t.refAt emptyOptions) I rows .null :=
  Measure.PickP.allowed ⟨s, hs, fun h => absurd h (by simp [hso]),
    .inl (.inl (hv ▸ AggFn.allowed_nil_of_emptyOpen hm _))⟩

/-- A count over a frame is the number of its values, under every table. -/
theorem WinFn.counted_allowedP {t : ProfileTable} {pb : List Row} {x : Row} {pa : List Row}
    {m : Measure} {sort : List SortKey} {fr : Frame} {b : Value}
    (hb : WinFn.AllowedP t pb x pa (.agg m.counted sort fr) b) :
    m.counted.AllowedP t Impl.lean (fr.rows sort pb x pa) b := by
  have ho : m.counted.orderFree = true := by simp [Measure.orderFree, Measure.counted]; decide
  simp only [WinFn.AllowedP, ho, ↓reduceIte] at hb
  exact hb.resolve_right fun ⟨h, _⟩ => by rcases h with h | h <;> simp [Measure.counted] at h

/-- **One shimmed window function**: its native value `a` and its `COUNT`'s
`b` over the frame, as `t` allows them, give through the guard a value
`t.refAt` allows. A double sum `t` lets the engine keep sliding stays one. -/
theorem WinFn.shim_allowedP {t : ProfileTable} {pb : List Row} {x : Row} {pa : List Row}
    {m : Measure} {sort : List SortKey} {fr : Frame} {a b : Value} (hf : m.fn.emptyOpen t = true)
    (ha : WinFn.AllowedP t pb x pa (.agg m sort fr) a)
    (hb : WinFn.AllowedP t pb x pa (.agg m.counted sort fr) b) :
    ∃ k : Int, b = .int k ∧
      WinFn.AllowedP (t.refAt emptyOptions) pb x pa (.agg m sort fr) (if k = 0 then .null else a) := by
  replace hb := WinFn.counted_allowedP hb
  simp only [WinFn.AllowedP] at ha ⊢
  split at ha
  · rename_i ho
    simp only [ho, ↓reduceIte]
    rcases ha with ha | hsl
    · obtain ⟨k, hk, hv⟩ := Measure.shim_allowedP hf ha hb
      exact ⟨k, hk, .inl hv⟩
    · obtain ⟨s', hs', rfl⟩ := Measure.counted_allowedP hb
      refine ⟨_, rfl, ?_⟩
      split
      · rename_i h0
        exact .inl (Measure.allowedP_null hf (by rcases hsl.1 with h | h <;> rw [h] <;> rfl) hs'
          (List.eq_nil_of_length_eq_zero (by omega)))
      · exact .inr ⟨hsl.1, by
          rw [ProfileTable.refAt_allows_of_not_mem (by simp [emptyOptions])]; exact hsl.2⟩
  -- `string_agg`: the window's order decides its value, so only a frame of no values is open.
  · rename_i ho
    simp only [ho, Bool.false_eq_true, ↓reduceIte]
    obtain ⟨s', hs', rfl⟩ := Measure.counted_allowedP hb
    have hlen := (m.inputs_perm' Impl.lean hs').length_eq
    refine ⟨_, rfl, .inl ?_⟩
    split
    · rename_i h0
      have hnil : m.inputs ((fr.rows sort pb x pa).mergeSort (sortLe m.sort)) = [] :=
        List.eq_nil_of_length_eq_zero (by
          rw [(m.inputs_perm' Impl.lean (List.mergeSort_perm ..)).length_eq]; omega)
      refine ⟨.null, .inl ?_, .inl rfl⟩
      rcases AggFn.cases_of_emptyOpen hf with he | he | he | he | ⟨sep, he⟩ <;>
        first
        | exact absurd (show m.orderFree = true by simp [Measure.orderFree, he]; decide) ho
        | exact .inl (by simp only [Measure.eval, he, hnil, AggFn.apply])
    · rename_i h0
      obtain ⟨w, hw, hv⟩ := ha.resolve_right fun hx => h0 (by rw [hlen, hx.inputs_nil]; rfl)
      obtain rfl := hv.resolve_right fun h => AggFn.not_tieOpen_of_emptyOpen hf h.1
      exact ⟨_, .inl (hw.resolve_right fun hk => AggFn.noMeasureExtra_of_emptyOpen hf hk.1), .inl rfl⟩

/-! ## The kind -/

theorem Measure.empty_sound {t : ProfileTable} {I : Impl} {m : Measure} {rows : Relation}
    {vs : List Value} {row : Row} {c : Nat} (hI : I.Within t) (hm : m.fn.emptyOpen t = true)
    (hb : Forall2 (fun n x => n.AllowedP t I rows x) [m, m.counted] vs)
    (hh : ∀ i, i < vs.length → row.getD (c + i) .null = vs.getD i .null) :
    m.AllowedP (t.refAt emptyOptions) I rows ((emptyGuard c (c + 1)).eval row I) := by
  match vs, hb, hh with
  | [a, b], .cons ha (.cons hb .nil), hh =>
    obtain ⟨k, rfl, hr⟩ := Measure.shim_allowedP hm ha hb
    have hv : row.getD c .null = a := by simpa using hh 0 (by simp)
    have hn : row.getD (c + 1) .null = .int k := by simpa using hh 1 (by simp)
    rw [emptyGuard_eval hI hn, hv]
    exact hr

theorem WinFn.empty_sound {t : ProfileTable} {I : Impl} {m : Measure} {sort : List SortKey}
    {fr : Frame} {pb : List Row} {x : Row} {pa : List Row} {vs : List Value}
    {row : Row} {c : Nat} (hI : I.Within t) (hm : m.fn.emptyOpen t = true)
    (hb : Forall2 (fun f y => WinFn.AllowedP t pb x pa f y)
      ([m, m.counted].map (WinFn.agg · sort fr)) vs)
    (hh : ∀ i, i < vs.length → row.getD (c + i) .null = vs.getD i .null) :
    WinFn.AllowedP (t.refAt emptyOptions) pb x pa (.agg m sort fr)
      ((emptyGuard c (c + 1)).eval row I) := by
  simp only [List.map_cons, List.map_nil] at hb
  match vs, hb, hh with
  | [a, b], .cons ha (.cons hb .nil), hh =>
    obtain ⟨k, rfl, hr⟩ := WinFn.shim_allowedP hm ha hb
    have hv : row.getD c .null = a := by simpa using hh 0 (by simp)
    have hn : row.getD (c + 1) .null = .int k := by simpa using hh 1 (by simp)
    rw [emptyGuard_eval hI hn, hv]
    exact hr

/-- **`empty_group_aggregates`'s kind**: a `SUM`, `AVG` or `string_agg` that reads it where
the table opens it, grouped or over a window's frame, through its `COUNT`. -/
def AggShimKind.empty : AggShimKind where
  options := emptyOptions
  applies t f := f.emptyOpen t
  cols m := [m, m.counted]
  guard c := emptyGuard c (c + 1)
  sound := Measure.empty_sound
  windows := true
  winSound _ := WinFn.empty_sound

end Substrait
