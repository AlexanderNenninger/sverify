import Sverify.Analysis.KeysAllowed
import Sverify.Core.Kinds

/-!
# Kinds over every result the reference allows (#3833)

`Rel.kinds_sound` (`core/Sverify/Core/Kinds.lean`) proves that `Rel.eval`'s
rows have the kinds `Rel.inferKinds` gives. `Rel.allowed_kinds` proves the same
of every result the reference allows (`Rel.Allowed`), by the same induction.
The reference's open choices change no kind:

* an order of rows, a sort's ties, a `DISTINCT` or `GROUP BY` key's member of
  its class: the rows are the input's, and a class's canonical value
  (`Value.canonV`) has the member's kind (`Value.hasKind_canonV`);
* an aggregate's or a window function's value: one that picks from a class
  (`MIN`, `MAX`, `QUANTILE_DISC`) gives a value of its argument's kind
  (`AggFn.Picks.kindOut`), and every other one gives its value over some
  order of its rows (`Measure.allowed_kindOut`, `WinFn.allowed_kindOut`).

An as-of join with a tolerance needs it (`AsofSite.toleranceKinded`): its
order argument holds for values of one kind, and the site's inputs are any
plans.
-/

namespace Substrait

variable [Boxes.Ambient]

/-! ## Values -/

omit [Boxes.Ambient] in
mutual
/-- **A class's canonical value has its members' kind**: `canonV` only
changes a double's code. -/
theorem Value.hasKind_canonV : ∀ {k : Kind} {v : Value}, v.hasKind k = true →
    v.canonV.hasKind k = true
  | _, .null, h | _, .bool _, h | _, .int _, h | _, .date _, h | _, .ts _, h
  | _, .tod _, h | _, .dec _ _, h | _, .str _, h => by simp_all [Value.canonV]
  | k, .float _, h => by cases k <;> simp_all [Value.hasKind, Value.canonV]
  | k, .list vs, h => by
    cases k with
    | list k =>
      simp only [Value.canonV, Value.hasKind] at h ⊢
      exact Value.allHaveKind_canonV h
    | _ => simp_all [Value.hasKind, Value.canonV]
  | k, .struct vs, h => by
    cases k with
    | struct ks =>
      simp only [Value.canonV, Value.hasKind] at h ⊢
      exact Value.fieldsHaveKinds_canonV h
    | _ => simp_all [Value.hasKind, Value.canonV]

theorem Value.allHaveKind_canonV : ∀ {k : Kind} {vs : List Value},
    Value.allHaveKind k vs = true → Value.allHaveKind k (vs.map Value.canonV) = true
  | _, [], _ => rfl
  | _, _ :: _, h => by
    simp only [Value.allHaveKind, Bool.and_eq_true, List.map_cons] at h ⊢
    exact ⟨Value.hasKind_canonV h.1, Value.allHaveKind_canonV h.2⟩

theorem Value.fieldsHaveKinds_canonV : ∀ {ks : List Kind} {vs : List Value},
    Value.fieldsHaveKinds ks vs = true → Value.fieldsHaveKinds ks (vs.map Value.canonV) = true
  | [], [], _ => rfl
  | _ :: _, _ :: _, h => by
    simp only [Value.fieldsHaveKinds, Bool.and_eq_true, List.map_cons] at h ⊢
    exact ⟨Value.hasKind_canonV h.1, Value.fieldsHaveKinds_canonV h.2⟩
  | [], _ :: _, h | _ :: _, [], h => by simp [Value.fieldsHaveKinds] at h
end

omit [Boxes.Ambient] in
theorem Row.HasKinds.canon {ks : List Kind} {row : Row} (h : Row.HasKinds ks row) :
    Row.HasKinds ks row.canon := by
  intro i
  have hi := h i
  simp only [Row.canon, List.getD_eq_getElem?_getD, List.getElem?_map] at hi ⊢
  cases hr : row[i]? with
  | none => simp
  | some v => rw [hr] at hi; exact Value.hasKind_canonV hi

/-! ## Aggregates and window functions -/

/-- A value an aggregate may pick has its measure's kind on values of its argument's. -/
theorem AggFn.Picks.kindOut {env : List Kind} {m : Measure} {vs : List Value} {v : Value}
    (hvs : ∀ v ∈ vs, v.hasKind (m.arg.columnKind env) = true) (h : m.fn.Picks vs v) :
    v.hasKind (m.kindOut env) = true := by
  have ha := Measure.apply_kindOut hvs
  rcases h with rfl | ⟨hc, -, hv | rfl⟩
  · exact ha
  · have : m.kindOut env = m.arg.columnKind env := by
      have hs := AggFn.selects_of_classPick hc
      unfold Measure.kindOut; split <;> simp_all [AggFn.selects]
    rw [this]; exact hvs v hv
  · exact Value.hasKind_canonV ha

/-- What a measure picks over its rows has its kind. -/
theorem Measure.Picks.kindOut {env : List Kind} {m : Measure} {rows : Relation} {v : Value}
    (hr : ∀ row ∈ rows, Row.HasKinds env row) (h : m.Picks rows v) :
    v.hasKind (m.kindOut env) = true := by
  have ha := Measure.eval_kindOut hr m
  rcases h with rfl | ⟨hc, -, hv | rfl⟩
  · exact ha
  · have : m.kindOut env = m.arg.columnKind env := by
      have hs := AggFn.selects_of_classPick hc
      unfold Measure.kindOut; split <;> simp_all [AggFn.selects]
    rw [this]; exact Measure.inputs_columnKind hr m v hv
  · exact Value.hasKind_canonV ha

/-- **Every value a measure allows has its kind.** -/
theorem Measure.allowed_kindOut {env : List Kind} {m : Measure} {rows : Relation} {v : Value}
    (hr : ∀ row ∈ rows, Row.HasKinds env row) (h : m.Allowed rows v) :
    v.hasKind (m.kindOut env) = true := by
  obtain ⟨s, hs, -, hv⟩ := h
  have hvs := Measure.inputs_columnKind (fun row h => hr row (hs.mem_iff.mp h)) m
  unfold AggFn.Allowed at hv
  split at hv
  · rename_i hf
    simp [Measure.kindOut, hf, AggFn.selects]
  · exact AggFn.Picks.kindOut hvs hv

/-- **Every value the reference allows a window function has its kind.** -/
theorem WinFn.allowed_kindOut {env : List Kind} {pb : List Row} {x : Row} {pa : List Row}
    {f : WinFn} {v : Value} (hr : ∀ row ∈ pb ++ x :: pa, Row.HasKinds env row)
    (h : f.Allowed pb x pa v) : v.hasKind (f.kindOut env) = true := by
  unfold WinFn.Allowed at h
  split at h
  · exact Measure.Picks.kindOut (fun row h => hr row (Frame.mem_rows h)) h
  · rw [h]; exact WinFn.valueIn_kindOut hr f

/-! ## Plans -/

omit [Boxes.Ambient] in
/-- Values each of the kind its function gives, as a row of those kinds. -/
theorem Forall2.hasKinds {α : Type} {A : α → Value → Prop} {kind : α → Kind}
    {fs : List α} {vs : List Value} (h : Forall2 A fs vs) (hA : ∀ a v, A a v → v.hasKind (kind a) = true) :
    Row.HasKinds (fs.map kind) vs := by
  intro j
  simp only [List.getD_eq_getElem?_getD, List.getElem?_map]
  rcases h.getElem? j with ⟨a, v, ha, hv, hav⟩ | ⟨ha, hv⟩
  · simpa [ha, hv] using hA a v hav
  · simp [ha, hv]

/-- **The kind checker holds of every allowed result**: on a well-formed
catalog whose rows have their tables' kinds, every row of every result the
reference allows for a well-formed, well-kinded plan has the inferred kinds
(`Rel.kinds_sound` for `Rel.eval`). -/
theorem Rel.allowed_kinds {cat : Catalog} {tk : String → List Kind} (hcat : cat.WF)
    (hk : cat.HasKinds tk) :
    ∀ {r : Rel} {ks : List Kind}, r.WF cat → r.inferKinds cat tk = some ks →
      ∀ {out : Relation}, r.Allowed cat out → ∀ row ∈ out, Row.HasKinds ks row
  | .read t, ks, _, h, _, ho, row, hr => by
    simp only [inferKinds, Option.some.injEq] at h; subst h
    exact (hk t row (ho.mem_iff.mp hr)).fit _
  | .values n _, ks, _, h, _, _, row, _ => by
    simp only [inferKinds, Option.some.injEq] at h; subst h
    exact Row.HasKinds.other n row
  | .filter r _, ks, hwf, h, _, ⟨i, hi, rfl⟩, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ks', h', hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    exact allowed_kinds hcat hk hwf.1 h' hi row (List.mem_filter.mp hr).1
  | .project r es, ks, hwf, h, _, ⟨i, hi, rfl⟩, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨ks', h', ts, hts, rfl⟩ := h
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hr
    have hxk := allowed_kinds hcat hk hwf.1 h' hi x hx
    exact hxk.append (Expr.kindsT_sound hxk hts)
      ((inferKinds_length hwf.1 h').trans (allowed_arity hcat hwf.1 hi x hx).symm)
  | .emit r m, ks, hwf, h, _, ⟨i, hi, rfl⟩, row, hr => by
    simp only [inferKinds, Option.map_eq_some_iff] at h
    obtain ⟨ks', h', rfl⟩ := h
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hr
    exact (allowed_kinds hcat hk hwf.1 h' hi x hx).emit m
  | .cross a b, ks, hwf, h, _, ⟨x, y, hx, hy, ho⟩, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, rfl⟩ := h
    obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp (ho.mem_iff.mp hr)
    exact (allowed_kinds hcat hk hwf.1 ha hx u hu).append (allowed_kinds hcat hk hwf.2 hb hy v hv)
      ((inferKinds_length hwf.1 ha).trans (allowed_arity hcat hwf.1 hx u hu).symm)
  | .join a b .inner _, ks, hwf, h, _, ⟨x, y, hx, hy, ho⟩, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp (List.mem_filter.mp (ho.mem_iff.mp hr)).1
    exact (allowed_kinds hcat hk hwf.1 ha hx u hu).append
      (allowed_kinds hcat hk hwf.2.1 hb hy v hv)
      ((inferKinds_length hwf.1 ha).trans (allowed_arity hcat hwf.1 hx u hu).symm)
  | .join a b .left _, ks, hwf, h, _, ⟨x, y, hx, hy, ho⟩, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    obtain ⟨u, hu, hr⟩ := List.mem_flatMap.mp (ho.mem_iff.mp hr)
    have huk := allowed_kinds hcat hk hwf.1 ha hx u hu
    have hl := (inferKinds_length hwf.1 ha).trans (allowed_arity hcat hwf.1 hx u hu).symm
    unfold leftJoinRow at hr
    simp only [] at hr
    split at hr
    · simp only [List.mem_singleton] at hr; subst hr
      exact huk.append (Row.HasKinds.nulls kb _) hl
    · simp only [List.mem_filter, List.mem_map] at hr
      obtain ⟨⟨v, hv, rfl⟩, _⟩ := hr
      exact huk.append (allowed_kinds hcat hk hwf.2.1 hb hy v hv) hl
  | .semi a b _ _, ks, hwf, h, _, ⟨x, y, hx, hy, ho⟩, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    exact allowed_kinds hcat hk hwf.1 ha hx row (List.mem_filter.mp (ho.mem_iff.mp hr)).1
  | .fetch r _ cnt, ks, hwf, h, _, ⟨i, hi, rfl⟩, row, hr => by
    simp only [inferKinds] at h
    have := allowed_kinds hcat hk (r := r) hwf h hi
    cases cnt with
    | none => exact this row (List.mem_of_mem_drop hr)
    | some _ => exact this row (List.mem_of_mem_drop (List.mem_of_mem_take hr))
  | .orderBy r _, ks, hwf, h, _, ⟨i, hi, hp, _⟩, row, hr => by
    simp only [inferKinds] at h
    exact allowed_kinds hcat hk (r := r) hwf.1 h hi row (hp.mem_iff.mp hr)
  | .distinct r, ks, hwf, h, _, ⟨i, hi, d, hd, hp⟩, row, hr => by
    simp only [inferKinds] at h
    obtain ⟨y, hy, -, he⟩ := hd.2.1 row (hp.mem_iff.mp hr)
    have hyk := allowed_kinds hcat hk (r := r) hwf h hi y hy
    rcases he with rfl | rfl
    · exact hyk
    · exact hyk.canon
  | .unionAll a b, ks, hwf, h, _, ⟨x, y, hx, hy, ho⟩, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, rfl⟩ := h
    rcases List.mem_append.mp (ho.mem_iff.mp hr) with hr | hr
    · exact Row.HasKinds.zipJoin (.inl (allowed_kinds hcat hk hwf.1 ha hx row hr))
    · exact Row.HasKinds.zipJoin (.inr (allowed_kinds hcat hk hwf.2.1 hb hy row hr))
  | .window r part _ fns, ks, hwf, h, _, ⟨i, hi, s, hs, _, o, ho, hw⟩, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ks', h', hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    obtain ⟨b, x, a, vs, he, rfl, hv⟩ := mem_windowRowsWith hw (ho.mem_iff.mp hr)
    have hx : x ∈ i := hs.mem_iff.mp (by simp only [List.nil_append] at he; rw [he]; simp)
    have hp : ∀ y ∈ b.filter (samePart part x) ++ x :: a.filter (samePart part x),
        Row.HasKinds ks' y := fun y hy =>
      allowed_kinds hcat hk hwf.1 h' hi y (hs.mem_iff.mp (by
        simp only [List.nil_append] at he
        simp only [List.mem_append, List.mem_cons, List.mem_filter] at hy
        rw [he]; rcases hy with ⟨h, -⟩ | h | ⟨h, -⟩ <;> simp [h]))
    exact (allowed_kinds hcat hk hwf.1 h' hi x hx).append
      (hv.hasKinds fun _ _ h => WinFn.allowed_kindOut hp h)
      ((inferKinds_length hwf.1 h').trans (allowed_arity hcat hwf.1 hi x hx).symm)
  | .aggregate r gs ms, ks, hwf, h, _, ⟨i, hi, o, ho, ha⟩, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ks', h', ts, hts, hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    have hm : ∀ {rows : Relation} {vs : List Value}, (∀ y ∈ rows, y ∈ i) →
        Forall2 (fun m v => m.Allowed rows v) ms vs → Row.HasKinds (ms.map (·.kindOut ks')) vs :=
      fun hs hv => hv.hasKinds fun _ _ h => Measure.allowed_kindOut
        (fun y hy => allowed_kinds hcat hk hwf.1 h' hi y (hs y hy)) h
    have hr' := ho.mem_iff.mp hr
    unfold aggAllowed at ha
    split at ha
    · rename_i hg
      obtain ⟨vs, rfl, hv⟩ := ha
      have : ts = [] := by
        have := List.isEmpty_iff.mp hg; subst this; simpa [Expr.kindsT] using hts.symm
      subst this
      rw [List.mem_singleton.mp hr']
      simpa using hm (fun _ h => h) hv
    · obtain ⟨kk, hkk, hf⟩ := ha
      obtain ⟨k, hkm, vs, rfl, hv⟩ := Forall2.mem_right hf hr'
      obtain ⟨y, hy, -, he⟩ := hkk.2.1 k hkm
      obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hy
      have hxk := allowed_kinds hcat hk hwf.1 h' hi x hx
      have hgk := Expr.kindsT_sound hxk hts
      have hkk' : Row.HasKinds (ts.map KT.toKind) k := by
        rcases he with rfl | rfl
        · exact hgk
        · exact hgk.canon
      exact hkk'.append (hm (fun _ h => (List.mem_filter.mp h).1) hv) (by
        rcases he with rfl | rfl <;> simp [groupKey, Row.canon, Expr.kindsT_length hts])
  | .unnest r c, ks, hwf, h, _, ⟨i, hi, ho⟩, row, hr => by
    simp only [inferKinds, Option.map_eq_some_iff] at h
    obtain ⟨ks', h', rfl⟩ := h
    obtain ⟨x, hx, hr⟩ := List.mem_flatMap.mp (ho.mem_iff.mp hr)
    obtain ⟨vs, v, hvs, hv, rfl⟩ := mem_unnestRow hr
    have hxk := allowed_kinds hcat hk hwf.1 h' hi x hx
    refine hxk.set c v _ ?_
    have hc := hxk c
    rw [hvs] at hc
    split
    · rename_i k hkc
      rw [hkc] at hc
      exact Value.hasKind_list.mp hc v hv
    · simp

end Substrait
