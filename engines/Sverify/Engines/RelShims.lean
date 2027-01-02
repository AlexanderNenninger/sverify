import Sverify.Core.NoDouble
import Sverify.Core.WriteSorts
import Sverify.Engines.Transfer

/-!
# Relational shims as plan rewrites (#2539, ruling 289)

An engine's translation compensates where the engine's relational choice is
not the reference's. Stated here as rewrites of the plan, so the plan an
engine runs carries its shims, and a theorem speaks of that plan.

`Rel.writeSorts` writes every sort key's NULL placement as the reference
reads it (`SortKey.written`: `NULLS_LAST` where the key leaves it open, D8) and
sorts a clustered key in its direction, which clusters it. It acts on an
`ORDER BY`'s keys, a window's and a measure's (`Shim.null_order`, the
`clustered` rows' "sort on the keys").

* `Rel.eval_writeSorts`: the reference computes the same rows for the
  rewritten plan.
* `Rel.AllowedI.writeSorts`: an engine table that keeps a key's stated
  placement (`ProfileTable.HonoursNulls`) allows, for the rewritten plan, only
  results the table with the reference's sort choices
  (`ProfileTable.refSorts`) allows for the plan. So an engine whose default
  placement is not the reference's (Polars's and Spark's `NULLS_FIRST`) needs
  no other compensation at its sorts.
-/

namespace Substrait
variable [Boxes.Ambient]

omit [Boxes.Ambient] in
/-- A written key states its placement. -/
theorem SortKey.nullPrefs_written (k : SortKey) :
    k.written.nullPrefs = [if k.firstNulls then "NULLS_FIRST" else "NULLS_LAST"] := rfl

/-! ## Under the reference's sort choices, written keys sort alike -/

section Same
variable {u : ProfileTable}

/-- `u` takes the reference's choices at the sort options. -/
def ProfileTable.SortsRef (u : ProfileTable) : Prop :=
  (∀ ps, u.allows "rel.sort" "null_order" ps =
    Profile.reference.table.allows "rel.sort" "null_order" ps) ∧
  u.allows "rel.sort" "clustered" [] = Profile.reference.table.allows "rel.sort" "clustered" []

omit [Boxes.Ambient] in
theorem NullOk.of_sortsRef (hu : u.SortsRef) : NullOk u = NullOk Profile.reference.table := by
  funext k nf
  simp only [NullOk, hu.1]

omit [Boxes.Ambient] in
theorem SortedP.of_sortsRef (hu : u.SortsRef) {keys : List SortKey} {out : Relation} :
    SortedP u keys out ↔ SortAllowed keys out := by
  rw [← SortedP.reference]
  simp only [SortedP, NullOk.of_sortsRef hu, hu.2]

omit [Boxes.Ambient] in
theorem NullsSortedP.of_sortsRef (hu : u.SortsRef) {keys : List SortKey} {out : Relation} :
    NullsSortedP u keys out ↔ out.Pairwise (sortLe keys · · = true) := by
  rw [← NullsSortedP.reference]
  simp only [NullsSortedP, NullOk.of_sortsRef hu]

omit [Boxes.Ambient] in
theorem SortAllowed.of_written {keys : List SortKey} {out : Relation}
    (h : SortAllowed (keys.map SortKey.written) out) : SortAllowed keys out := by
  obtain ⟨cmp, -, hs⟩ := h
  rw [sortLeWith_unclustered cmp (SortKey.written_unclustered keys), sortLe_written] at hs
  exact SortAllowed.of_sorted hs

omit [Boxes.Ambient] in
theorem forall2_of_map_left {α β γ : Type} {R : β → γ → Prop} {f : α → β} :
    ∀ {l : List α} {l' : List γ}, Forall2 R (l.map f) l' → Forall2 (fun a c => R (f a) c) l l'
  | [], [], _ => .nil
  | _ :: _, _ :: _, .cons h t => .cons h (forall2_of_map_left t)

theorem Measure.AllowedP.of_writeSorts (hu : u.SortsRef) {I : Impl} {m : Measure}
    {rows : Relation} {v : Value} (h : m.writeSorts.AllowedP u I rows v) : m.AllowedP u I rows v := by
  obtain ⟨w, ⟨s, hs, hsort, hf⟩, hw⟩ := h
  refine ⟨w, ⟨s, hs, fun hm => ?_, hf⟩, hw⟩
  have := (NullsSortedP.of_sortsRef hu).mp (hsort hm)
  rw [Measure.sort_writeSorts, sortLe_written] at this
  exact (NullsSortedP.of_sortsRef hu).mpr this

theorem aggAllowedP.of_writeSorts (hu : u.SortsRef) {I : Impl} {gs : List Expr} {ms : List Measure}
    {rows out : Relation} (h : aggAllowedP u I gs (ms.map Measure.writeSorts) rows out) :
    aggAllowedP u I gs ms rows out := by
  unfold aggAllowedP at h ⊢
  by_cases hg : gs.isEmpty = true
  · simp only [hg, ↓reduceIte] at h ⊢
    obtain ⟨vs, rfl, hv⟩ := h
    exact ⟨vs, rfl, (forall2_of_map_left hv).imp fun _ _ => Measure.AllowedP.of_writeSorts hu⟩
  · simp only [hg, Bool.false_eq_true, ↓reduceIte] at h ⊢
    obtain ⟨ks, hks, hk⟩ := h
    exact ⟨ks, hks, hk.imp fun _ _ ⟨vs, hrow, hv⟩ =>
      ⟨vs, hrow, (forall2_of_map_left hv).imp fun _ _ => Measure.AllowedP.of_writeSorts hu⟩⟩

theorem WinFn.AllowedP.of_writeSorts (hu : u.SortsRef) {pb : List Row} {x : Row} {pa : List Row}
    {f : WinFn} {v : Value} (h : f.writeSorts.AllowedP u pb x pa v) : f.AllowedP u pb x pa v := by
  cases f with
  | agg m sort fr =>
    simp only [WinFn.writeSorts, WinFn.AllowedP, WinFn.Allowed] at h ⊢
    have ho : m.writeSorts.orderFree = m.orderFree := rfl
    rw [ho] at h
    split
    · rename_i hf
      simp only [hf, ↓reduceIte] at h
      exact h.imp (Measure.AllowedP.of_writeSorts hu) id
    · rename_i hf
      simp only [hf, Bool.false_eq_true, ↓reduceIte] at h
      refine h.imp (fun ⟨w, hw, hv⟩ => ⟨w, hw.imp (fun h => ?_) fun h => h, hv⟩) fun h => h
      unfold Measure.Picks at h ⊢
      rwa [Measure.fn_writeSorts, Measure.inputs_writeSorts, Measure.eval_writeSorts] at h
  | _ => exact h

theorem windowRowsP.of_writeSorts (hu : u.SortsRef) {part : List Nat} {fns : List WinFn} :
    ∀ {before s : List Row} {out : Relation},
      windowRowsP u part (fns.map WinFn.writeSorts) before s out → windowRowsP u part fns before s out
  | _, [], _, ho => ho
  | _, _ :: _, _, ⟨vs, rest, he, hv, hr⟩ =>
    ⟨vs, rest, he, (forall2_of_map_left hv).imp fun _ _ => WinFn.AllowedP.of_writeSorts hu,
      windowRowsP.of_writeSorts hu hr⟩

/-- **Under the reference's sort choices, the rewritten plan allows only
what the plan does.** -/
theorem Rel.AllowedI.of_writeSorts (hu : u.SortsRef) {I : Impl} {cat : Catalog} :
    ∀ {r : Rel} {out : Relation}, r.writeSorts.AllowedI u I cat out → r.AllowedI u I cat out
  | .read _, _, ho | .values _ _, _, ho => ho
  | .filter _ _, _, ⟨i, hi, ho⟩ | .project _ _, _, ⟨i, hi, ho⟩ | .emit _ _, _, ⟨i, hi, ho⟩
  | .fetch _ _ _, _, ⟨i, hi, ho⟩ | .distinct _, _, ⟨i, hi, ho⟩ | .unnest _ _, _, ⟨i, hi, ho⟩ =>
    ⟨i, Rel.AllowedI.of_writeSorts hu hi, ho⟩
  | .cross _ _, _, ⟨x, y, hx, hy, ho⟩ | .unionAll _ _, _, ⟨x, y, hx, hy, ho⟩
  | .semi _ _ _ _, _, ⟨x, y, hx, hy, ho⟩ | .join _ _ .inner _, _, ⟨x, y, hx, hy, ho⟩ =>
    ⟨x, y, Rel.AllowedI.of_writeSorts hu hx, Rel.AllowedI.of_writeSorts hu hy, ho⟩
  | .join _ b .left _, _, ⟨x, y, hx, hy, ho⟩ =>
    ⟨x, y, Rel.AllowedI.of_writeSorts hu hx, Rel.AllowedI.of_writeSorts hu hy, by
      rwa [Rel.arity_writeSorts] at ho⟩
  | .window _ _ sort _, _, ⟨i, hi, s, hs, hsort, o, hp, ho⟩ => by
    refine ⟨i, Rel.AllowedI.of_writeSorts hu hi, s, hs, ?_, o, hp, windowRowsP.of_writeSorts hu ho⟩
    have := (NullsSortedP.of_sortsRef hu).mp hsort
    rw [sortLe_written] at this
    exact (NullsSortedP.of_sortsRef hu).mpr this
  | .orderBy _ _, _, ⟨i, hi, hp, hs⟩ =>
    ⟨i, Rel.AllowedI.of_writeSorts hu hi, hp,
      (SortedP.of_sortsRef hu).mpr ((SortedP.of_sortsRef hu).mp hs).of_written⟩
  | .aggregate _ _ _, _, ⟨i, hi, o, hp, ha⟩ =>
    ⟨i, Rel.AllowedI.of_writeSorts hu hi, o, hp, aggAllowedP.of_writeSorts hu ha⟩

end Same

/-! ## On an engine that keeps a key's stated placement -/

/-- The sort options. -/
def sortOptions : List String := ["null_order", "clustered"]

/-- `t` with the reference's choices at the sort options. -/
def ProfileTable.refSorts (t : ProfileTable) : ProfileTable := t.refAt sortOptions

omit [Boxes.Ambient] in
theorem ProfileTable.refSorts_sortsRef (t : ProfileTable) : t.refSorts.SortsRef :=
  ⟨fun ps => ProfileTable.refAt_allows_of_mem (by simp [sortOptions]) _ ps,
   ProfileTable.refAt_allows_of_mem (by simp [sortOptions]) _ _⟩

/-- **`t` keeps a key's stated NULL placement**, and clusters only as the
reference does: where a key states `NULLS_FIRST` or `NULLS_LAST`, `t` allows that
placement alone. Polars's, Spark's and DuckDB's tables (`.asked`, each with its
own default). Decidable (`ProfileTable.honoursNullsB`). -/
def ProfileTable.HonoursNulls (t : ProfileTable) : Prop :=
  (∀ b ∈ ["NULLS_FIRST", "NULLS_LAST"], ∀ c ∈ t.allows "rel.sort" "null_order" [b], c = b) ∧
  ∀ c ∈ t.allows "rel.sort" "clustered" [], c ∈ Profile.reference.table.allows "rel.sort" "clustered" []

def ProfileTable.honoursNullsB (t : ProfileTable) : Bool :=
  (["NULLS_FIRST", "NULLS_LAST"].all fun b => (t.allows "rel.sort" "null_order" [b]).all (· == b)) &&
  (t.allows "rel.sort" "clustered" []).all (Profile.reference.table.allows "rel.sort" "clustered" []).contains

omit [Boxes.Ambient] in
theorem ProfileTable.honoursNulls_of_honoursNullsB {t : ProfileTable} (h : t.honoursNullsB = true) :
    t.HonoursNulls := by
  simp only [honoursNullsB, Bool.and_eq_true, List.all_eq_true, beq_iff_eq, List.contains_iff_mem]
    at h
  exact ⟨fun b hb c hc => h.1 b hb c hc, fun c hc => h.2 c hc⟩

/-- A read is of an option other than the sort options, or a written key's
placement. -/
def Read.Written (p : Read) : Prop :=
  p.2.1 ∉ sortOptions ∨
    ∃ b ∈ ["NULLS_FIRST", "NULLS_LAST"], p = ("rel.sort", "null_order", [b])

omit [Boxes.Ambient] in
/-- The reference keeps a stated placement. -/
theorem reference_allows_stated : ∀ b ∈ ["NULLS_FIRST", "NULLS_LAST"],
    Profile.reference.table.allows "rel.sort" "null_order" [b] = [b] := by
  decide +kernel

omit [Boxes.Ambient] in
theorem ProfileTable.leAt_refSorts {t : ProfileTable} (ht : t.HonoursNulls) {p : Read}
    (hp : p.Written) : t.LeAt t.refSorts p := by
  intro b hb
  rcases hp with hp | ⟨b', hb', rfl⟩
  · exact ⟨b, by rw [ProfileTable.refSorts, ProfileTable.refAt_allows_of_not_mem hp]; exact hb,
      by simp [behaviourLe]⟩
  · have := ht.1 b' hb' b hb
    subst this
    refine ⟨b, ?_, by simp [behaviourLe]⟩
    rw [ProfileTable.refSorts, ProfileTable.refAt_allows_of_mem (by simp [sortOptions]),
      reference_allows_stated b hb']
    exact List.mem_singleton_self _

/-! ### The rewritten plan's reads -/

/-- Every read of `l` is `Read.Written`. -/
abbrev AllWritten (l : List Read) : Prop := ∀ p ∈ l, p.Written

omit [Boxes.Ambient] in
theorem AllWritten.append {l l' : List Read} (h : AllWritten l) (h' : AllWritten l') :
    AllWritten (l ++ l') := fun p hp => (List.mem_append.mp hp).elim (h p) (h' p)

omit [Boxes.Ambient] in
theorem AllWritten.flatMap {α : Type} {l : List α} {f : α → List Read}
    (h : ∀ x ∈ l, AllWritten (f x)) : AllWritten (l.flatMap f) := fun p hp => by
  obtain ⟨x, hx, hp⟩ := List.mem_flatMap.mp hp
  exact h x hx p hp

omit [Boxes.Ambient] in
theorem AllWritten.off {l : List Read} (h : ∀ p ∈ l, p.2.1 ∉ sortOptions) : AllWritten l :=
  fun p hp => .inl (h p hp)

omit [Boxes.Ambient] in
theorem AllWritten.nil : AllWritten [] := fun _ h => absurd h List.not_mem_nil

omit [Boxes.Ambient] in
/-- No function group takes a sort option. -/
theorem groups_off_sorts :
    Functions.groups.all (fun e => e.2.all (!sortOptions.contains ·)) = true := by
  decide +kernel

omit [Boxes.Ambient] in
theorem lookup_getD_mem {l : List (String × List String)} {g o : String}
    (h : o ∈ (l.lookup g).getD []) : ∃ e ∈ l, o ∈ e.2 := by
  induction l with
  | nil => simp at h
  | cons e l ih =>
    obtain ⟨k, os⟩ := e
    simp only [List.lookup] at h
    split at h
    · exact ⟨(k, os), List.mem_cons_self .., h⟩
    · obtain ⟨e, he, ho⟩ := ih h
      exact ⟨e, List.mem_cons_of_mem _ he, ho⟩

omit [Boxes.Ambient] in
theorem ctorReads_written (c : Functions.Ctor) : AllWritten (ctorReads c) := by
  apply AllWritten.off
  intro p hp
  unfold ctorReads at hp
  split at hp
  · obtain ⟨o, ho, rfl⟩ := List.mem_map.mp hp
    obtain ⟨e, he, ho⟩ := lookup_getD_mem (List.mem_filter.mp ho).1
    have := List.all_eq_true.mp (List.all_eq_true.mp groups_off_sorts e he) o ho
    simpa using this
  · simp at hp

omit [Boxes.Ambient] in
theorem Expr.reads_written (e : Expr) : AllWritten e.reads :=
  AllWritten.flatMap fun c _ => ctorReads_written c

omit [Boxes.Ambient] in
theorem AggFn.reads_written (f : AggFn) : AllWritten f.reads := by
  refine (ctorReads_written _).append (AllWritten.off ?_)
  intro p hp
  cases f <;> simp_all [sortOptions] <;> (try split at hp) <;> simp_all

omit [Boxes.Ambient] in
theorem sortReads_written (keys : List SortKey) :
    AllWritten (sortReads (keys.map SortKey.written)) := by
  refine AllWritten.append ?_ ?_
  · intro p hp
    obtain ⟨k', hk', rfl⟩ := List.mem_map.mp hp
    obtain ⟨k, -, rfl⟩ := List.mem_map.mp hk'
    refine .inr ⟨if k.firstNulls then "NULLS_FIRST" else "NULLS_LAST", by split <;> simp, ?_⟩
    rw [SortKey.nullPrefs_written]
  · have : (keys.map SortKey.written).any (·.clustered) = false := by simp [SortKey.written]
    simp only [this, Bool.false_eq_true, ↓reduceIte]
    exact AllWritten.nil

omit [Boxes.Ambient] in
theorem keyReads_written : AllWritten keyReads :=
  AllWritten.off fun p hp => by
    simp only [keyReads, List.mem_cons, List.not_mem_nil, or_false] at hp
    rcases hp with rfl | rfl <;> simp [sortOptions]

omit [Boxes.Ambient] in
theorem joinReads_written : AllWritten joinReads := keyReads_written

omit [Boxes.Ambient] in
theorem Measure.reads_writeSorts (m : Measure) : AllWritten m.writeSorts.reads := by
  refine ((Expr.reads_written _).append ?_).append ((AggFn.reads_written _).append
    (AllWritten.append ?_ ?_))
  · show AllWritten ((m.filter.map Expr.reads).getD [])
    cases m.filter with
    | none => exact AllWritten.nil
    | some c => exact Expr.reads_written c
  · unfold Measure.sortReads
    split
    · exact sortReads_written m.sort
    · exact AllWritten.nil
  · unfold Measure.valueReads
    split
    · exact keyReads_written
    · exact AllWritten.nil

omit [Boxes.Ambient] in
theorem WinFn.reads_writeSorts (f : WinFn) : AllWritten f.writeSorts.reads := by
  cases f with
  | agg m _ _ =>
    refine (Measure.reads_writeSorts m).append (AllWritten.off fun p hp => ?_)
    split at hp
    · simp only [List.mem_singleton] at hp; subst hp; simp [sortOptions]
    · simp at hp
  | _ => exact AllWritten.nil

omit [Boxes.Ambient] in
/-- **The rewritten plan reads the sort options only at written keys.** -/
theorem Rel.reads_writeSorts : ∀ r : Rel, AllWritten r.writeSorts.reads
  | .read _ | .values _ _ => AllWritten.nil
  | .filter r c => (Rel.reads_writeSorts r).append (Expr.reads_written c)
  | .project r es =>
    (Rel.reads_writeSorts r).append (AllWritten.flatMap fun e _ => Expr.reads_written e)
  | .emit r _ | .fetch r _ _ | .unnest r _ => Rel.reads_writeSorts r
  | .window r part sort fns => by
    simp only [Rel.writeSorts, Rel.reads, windowReads]
    refine (Rel.reads_writeSorts r).append
      (((AllWritten.flatMap ?_).append (sortReads_written sort)).append ?_)
    · intro f hf
      obtain ⟨g, -, rfl⟩ := List.mem_map.mp hf
      exact WinFn.reads_writeSorts g
    · split
      · exact AllWritten.nil
      · exact keyReads_written
  | .distinct r => (Rel.reads_writeSorts r).append keyReads_written
  | .orderBy r keys => (Rel.reads_writeSorts r).append (sortReads_written keys)
  | .cross a b | .unionAll a b => (Rel.reads_writeSorts a).append (Rel.reads_writeSorts b)
  | .join a b _ on | .semi a b _ on =>
    (((Rel.reads_writeSorts a).append (Rel.reads_writeSorts b)).append
      (Expr.reads_written on)).append joinReads_written
  | .aggregate r gs ms => by
    simp only [Rel.writeSorts, Rel.reads]
    refine (((Rel.reads_writeSorts r).append
      (AllWritten.flatMap fun e _ => Expr.reads_written e)).append (AllWritten.flatMap ?_)).append ?_
    · intro m hm
      obtain ⟨m', -, rfl⟩ := List.mem_map.mp hm
      exact Measure.reads_writeSorts m'
    · split
      · exact AllWritten.nil
      · exact keyReads_written

/-- **`Shim.null_order` and the `clustered` rows' sort, on the plan**: on an
engine that keeps a key's stated placement, the plan with its sorts written
gives only results the engine's table with the reference's sort choices allows
for the plan. -/
theorem Rel.AllowedI.writeSorts {t : ProfileTable} (ht : t.HonoursNulls) {I : Impl}
    {cat : Catalog} {r : Rel} {out : Relation} (h : r.writeSorts.AllowedI t I cat out) :
    r.AllowedI t.refSorts I cat out :=
  Rel.AllowedI.of_writeSorts t.refSorts_sortsRef
    (Rel.AllowedI.monoOn (fun p hp => ProfileTable.leAt_refSorts ht (Rel.reads_writeSorts r p hp)) h)

end Substrait
