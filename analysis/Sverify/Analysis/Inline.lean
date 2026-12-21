import Sverify.Analysis.Compose

/-!
# A plan inlined into the plan that reads it (#4641, ruling 482, T3)

A pipeline of two steps runs `g` and then `f`, which reads `g`'s output as
its table `x`. Fused, it runs `f.substRead x g`: `f` with `g`'s plan in
place of every read of `x`. Two questions follow.

* Is the fused plan's result the sequence's? Under one evaluator, yes:
  `Rel.eval_substRead` states it, with `Rel.arity_substRead_bind` for the
  arity a left join pads with.
* Does a fused run inherit what was proved of the sequence? A theorem about
  the sequence holds of every allowed result of `g` and of `f` over it. A
  fused run picks one allowed result for each read of `x`, and two reads may
  pick two different results. `Rel.inline_materialized` gives the sequence's
  witness where `f` reads `x` at most once, or where every allowed result of
  `g` is a permutation of `Rel.eval`'s (`g` is bag-determined).
  `inline_two_reads_counterexample` shows the premise is needed: an unordered
  `FETCH 1` over two rows, read twice by a cross join, allows a pair no
  single materialised result does.

`Rel.allowed_substRead` (`Refines.lean`) is the other direction, from the
sequence to the fused plan, for reads below aggregates only. Neither
direction holds without a premise, so the two plans are not equal: a sorted
producer under a `FETCH 1` allows a row in the sequence that the fused plan
does not.
-/

namespace Substrait
variable [Boxes.Ambient]

omit [Boxes.Ambient] in
/-- **Inlining keeps the arity**: `f` with `g` in place of `x` has the arity of
`f` over a catalog whose `x` has `g`'s arity. A left join pads by it. -/
theorem Rel.arity_substRead_bind {x : String} {g : Rel} {cat : Catalog} {tb : Table}
    (har : tb.arity = g.arity cat) :
    ∀ f : Rel, (f.substRead x g).arity cat = f.arity (cat.bind x tb)
  | .read u => by
    by_cases h : u = x
    · subst h; simp [Rel.substRead, Rel.arity, Catalog.bind, har]
    · simp [Rel.substRead, Rel.arity, Catalog.bind, h]
  | .values _ _ | .emit _ _ | .aggregate _ _ _ => rfl
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ | .unionAll r _
  | .semi r _ _ _ => arity_substRead_bind har r
  | .project r _ | .window r _ _ _ => by
    show (r.substRead x g).arity cat + _ = r.arity _ + _
    rw [arity_substRead_bind har r]
  | .cross a b | .join a b _ _ => by
    show (a.substRead x g).arity cat + (b.substRead x g).arity cat = a.arity _ + b.arity _
    rw [arity_substRead_bind har a, arity_substRead_bind har b]

/-- **The fused plan computes the sequence** under one evaluator: `f` with
`g` in place of `x` gives what `f` gives over a catalog whose `x` holds
`g`'s result. -/
theorem Rel.eval_substRead {x : String} {g : Rel} {cat : Catalog} {I : Impl} :
    ∀ f : Rel, (f.substRead x g).eval cat I = f.eval (cat.bind x ⟨g.arity cat, g.eval cat I⟩) I
  | .read u => by
    by_cases h : u = x
    · subst h; simp [Rel.substRead, Rel.eval, Catalog.bind]
    · simp [Rel.substRead, Rel.eval, Catalog.bind, h]
  | .values _ _ => rfl
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .window r _ _ _ | .orderBy r _
  | .distinct r | .aggregate r _ _ | .unnest r _ => by
    simp only [Rel.substRead, Rel.eval, eval_substRead r]
  | .cross a b | .unionAll a b | .semi a b _ _ => by
    simp only [Rel.substRead, Rel.eval, eval_substRead a, eval_substRead b]
  | .join a b ty _ => by
    cases ty <;> simp only [Rel.substRead, Rel.eval, eval_substRead a, eval_substRead b,
      arity_substRead_bind (x := x) (g := g) (cat := cat) (tb := ⟨g.arity cat, g.eval cat I⟩) rfl b]

/-- **A table can stand for `g` where it holds every allowed result of `g`**,
up to order: a result the fused plan allows is one `f` allows over the
catalog whose `x` is `tb`. Where `f` does not read `x`, any `tb` of `g`'s
arity does. -/
theorem Rel.allowed_bind_of_substRead {x : String} {g : Rel} {cat : Catalog} {tb : Table}
    (har : tb.arity = g.arity cat) :
    ∀ {f : Rel}, (x ∈ f.tables → ∀ v, g.Allowed cat v → v.Perm tb.rows) →
      ∀ {y : Relation}, (f.substRead x g).Allowed cat y → f.Allowed (cat.bind x tb) y
  | .read u, h, y, ho => by
    by_cases hu : u = x
    · subst hu
      have ho' : g.Allowed cat y := by simpa [Rel.substRead] using ho
      simpa [Rel.Allowed, Catalog.bind] using h (by simp [Rel.tables]) _ ho'
    · simpa [Rel.substRead, Rel.Allowed, Catalog.bind, hu] using ho
  | .values _ _, _, _, ho => ho
  | .filter r _, h, _, ⟨i, hi, he⟩ | .project r _, h, _, ⟨i, hi, he⟩
  | .emit r _, h, _, ⟨i, hi, he⟩ | .fetch r _ _, h, _, ⟨i, hi, he⟩
  | .orderBy r _, h, _, ⟨i, hi, he⟩ | .distinct r, h, _, ⟨i, hi, he⟩
  | .unnest r _, h, _, ⟨i, hi, he⟩ | .window r _ _ _, h, _, ⟨i, hi, he⟩
  | .aggregate r _ _, h, _, ⟨i, hi, he⟩ =>
    ⟨i, allowed_bind_of_substRead har (f := r) h hi, he⟩
  | .cross a b, h, _, ⟨p, q, hp, hq, he⟩ | .unionAll a b, h, _, ⟨p, q, hp, hq, he⟩
  | .semi a b _ _, h, _, ⟨p, q, hp, hq, he⟩ =>
    ⟨p, q, allowed_bind_of_substRead har (f := a) (fun hx => h (List.mem_append_left _ hx)) hp,
      allowed_bind_of_substRead har (f := b) (fun hx => h (List.mem_append_right _ hx)) hq, he⟩
  | .join a b ty _, h, _, ho => by
    have ha : x ∈ a.tables → ∀ v, g.Allowed cat v → v.Perm tb.rows :=
      fun hx => h (List.mem_append_left _ hx)
    have hb : x ∈ b.tables → ∀ v, g.Allowed cat v → v.Perm tb.rows :=
      fun hx => h (List.mem_append_right _ hx)
    cases ty with
    | inner =>
      obtain ⟨p, q, hp, hq, he⟩ := ho
      exact ⟨p, q, allowed_bind_of_substRead har (f := a) ha hp,
        allowed_bind_of_substRead har (f := b) hb hq, he⟩
    | left =>
      obtain ⟨p, q, hp, hq, he⟩ := ho
      refine ⟨p, q, allowed_bind_of_substRead har (f := a) ha hp,
        allowed_bind_of_substRead har (f := b) hb hq, ?_⟩
      rw [← arity_substRead_bind har b]; exact he

/-- Two inputs of a binary operator that read `x` at most once between them
share one allowed result of `g`: the side that reads `x` picks it, and the
other side does not read `x`. -/
private theorem allowed_bind_pair {x : String} {g : Rel} {cat : Catalog} {a b : Rel}
    (hc : (a.tables ++ b.tables).count x ≤ 1)
    (iha : a.tables.count x ≤ 1 → ∀ {y : Relation}, (a.substRead x g).Allowed cat y →
      ∃ u, g.Allowed cat u ∧ a.Allowed (cat.bind x ⟨g.arity cat, u⟩) y)
    (ihb : b.tables.count x ≤ 1 → ∀ {y : Relation}, (b.substRead x g).Allowed cat y →
      ∃ u, g.Allowed cat u ∧ b.Allowed (cat.bind x ⟨g.arity cat, u⟩) y)
    {p q : Relation} (hp : (a.substRead x g).Allowed cat p) (hq : (b.substRead x g).Allowed cat q) :
    ∃ u, g.Allowed cat u ∧ a.Allowed (cat.bind x ⟨g.arity cat, u⟩) p ∧
      b.Allowed (cat.bind x ⟨g.arity cat, u⟩) q := by
  rw [List.count_append] at hc
  by_cases ha0 : a.tables.count x = 0
  · obtain ⟨u, hu, hb⟩ := ihb (by omega) hq
    have hna : x ∉ a.tables := List.count_eq_zero.mp ha0
    exact ⟨u, hu, Rel.allowed_bind_of_substRead rfl (fun hx => absurd hx hna) hp, hb⟩
  · obtain ⟨u, hu, ha⟩ := iha (by omega) hp
    have hnb : x ∉ b.tables := List.count_eq_zero.mp (by omega)
    exact ⟨u, hu, ha, Rel.allowed_bind_of_substRead rfl (fun hx => absurd hx hnb) hq⟩

/-- Where `f` reads `x` at most once, a result the fused plan allows is one
`f` allows over some allowed result of `g`: the one its read picked. -/
theorem Rel.allowed_bind_of_substRead_once {x : String} {g : Rel} {cat : Catalog} :
    ∀ {f : Rel}, f.tables.count x ≤ 1 → ∀ {y : Relation}, (f.substRead x g).Allowed cat y →
      ∃ u, g.Allowed cat u ∧ f.Allowed (cat.bind x ⟨g.arity cat, u⟩) y
  | .read u, _, y, ho => by
    by_cases hu : u = x
    · subst hu
      have ho' : g.Allowed cat y := by simpa [Rel.substRead] using ho
      exact ⟨y, ho', by simp [Rel.Allowed, Catalog.bind]⟩
    · exact ⟨g.eval cat, Rel.eval_allowed cat g,
        by simpa [Rel.substRead, Rel.Allowed, Catalog.bind, hu] using ho⟩
  | .values _ _, _, _, ho => ⟨g.eval cat, Rel.eval_allowed cat g, ho⟩
  | .filter r _, hc, _, ⟨i, hi, he⟩ | .project r _, hc, _, ⟨i, hi, he⟩
  | .emit r _, hc, _, ⟨i, hi, he⟩ | .fetch r _ _, hc, _, ⟨i, hi, he⟩
  | .orderBy r _, hc, _, ⟨i, hi, he⟩ | .distinct r, hc, _, ⟨i, hi, he⟩
  | .unnest r _, hc, _, ⟨i, hi, he⟩ | .window r _ _ _, hc, _, ⟨i, hi, he⟩
  | .aggregate r _ _, hc, _, ⟨i, hi, he⟩ => by
    obtain ⟨u, hu, hi'⟩ := allowed_bind_of_substRead_once (f := r) hc hi
    exact ⟨u, hu, i, hi', he⟩
  | .cross a b, hc, _, ⟨p, q, hp, hq, he⟩ | .unionAll a b, hc, _, ⟨p, q, hp, hq, he⟩
  | .semi a b _ _, hc, _, ⟨p, q, hp, hq, he⟩ => by
    obtain ⟨u, hu, ha, hb⟩ := allowed_bind_pair hc
      (fun h {_} hy => allowed_bind_of_substRead_once (f := a) h hy)
      (fun h {_} hy => allowed_bind_of_substRead_once (f := b) h hy) hp hq
    exact ⟨u, hu, p, q, ha, hb, he⟩
  | .join a b ty _, hc, _, ho => by
    cases ty with
    | inner =>
      obtain ⟨p, q, hp, hq, he⟩ := ho
      obtain ⟨u, hu, ha, hb⟩ := allowed_bind_pair hc
        (fun h {_} hy => allowed_bind_of_substRead_once (f := a) h hy)
        (fun h {_} hy => allowed_bind_of_substRead_once (f := b) h hy) hp hq
      exact ⟨u, hu, p, q, ha, hb, he⟩
    | left =>
      obtain ⟨p, q, hp, hq, he⟩ := ho
      obtain ⟨u, hu, ha, hb⟩ := allowed_bind_pair hc
        (fun h {_} hy => allowed_bind_of_substRead_once (f := a) h hy)
        (fun h {_} hy => allowed_bind_of_substRead_once (f := b) h hy) hp hq
      refine ⟨u, hu, p, q, ha, hb, ?_⟩
      rw [← arity_substRead_bind (tb := ⟨g.arity cat, u⟩) rfl b]; exact he

/-- **A fused run inherits the sequence's guarantees** (#4641, T3): a result
the fused plan allows is one the sequence allows, for some allowed result
`u` of `g` materialised as `x`, where `f` reads `x` at most once or `g` is
bag-determined. A theorem proved of every allowed result of the sequence
then holds of the fused run. Without the premise this is false
(`inline_two_reads_counterexample`). -/
theorem Rel.inline_materialized {x : String} {g f : Rel} {cat : Catalog} {y : Relation}
    (h : (f.substRead x g).Allowed cat y)
    (hg : f.tables.count x ≤ 1 ∨ ∀ u, g.Allowed cat u → u.Perm (g.eval cat)) :
    ∃ u, g.Allowed cat u ∧ f.Allowed (cat.bind x ⟨g.arity cat, u⟩) y := by
  rcases hg with h1 | hdet
  · exact Rel.allowed_bind_of_substRead_once h1 h
  · exact ⟨g.eval cat, Rel.eval_allowed cat g,
      Rel.allowed_bind_of_substRead rfl (fun _ => hdet) h⟩

/-- **Two reads of an undetermined producer**: `g` is an unordered `FETCH 1`
over the rows `1` and `2`, and `f` crosses `x` with itself. The fused plan
lets each read pick its own row and allows `(1, 2)`; a materialised `x`
holds one row, so the sequence allows `(1, 1)` and `(2, 2)` only. (`1` is
`g`'s arity.) -/
theorem inline_two_reads_counterexample (cat : Catalog) :
    ((Rel.cross (.read "x") (.read "x")).substRead "x"
        (.fetch (.values 1 [[.int 1], [.int 2]]) 0 (some 1))).Allowed cat [[.int 1, .int 2]] ∧
      ¬ ∃ u, (Rel.fetch (.values 1 [[.int 1], [.int 2]]) 0 (some 1)).Allowed cat u ∧
        (Rel.cross (.read "x") (.read "x")).Allowed (cat.bind "x" ⟨1, u⟩) [[.int 1, .int 2]] := by
  refine ⟨⟨[[.int 1]], [[.int 2]], ⟨_, .refl _, rfl⟩, ⟨[[.int 2], [.int 1]], .swap _ _ _, rfl⟩,
    by simp [crossRows]⟩, ?_⟩
  rintro ⟨u, ⟨i, hi, rfl⟩, p, q, hp, hq, he⟩
  change i.Perm [[.int 1], [.int 2]] at hi
  rcases i with _ | ⟨v, rest⟩
  · exact absurd hi.length_eq (by simp)
  · have hv : v ∈ [[Value.int 1], [Value.int 2]] := hi.subset List.mem_cons_self
    have hp' : p = [v] := List.perm_singleton.mp (by simpa [Rel.Allowed, Catalog.bind] using hp)
    have hq' : q = [v] := List.perm_singleton.mp (by simpa [Rel.Allowed, Catalog.bind] using hq)
    subst hp' hq'
    simp only [List.mem_cons, List.not_mem_nil, or_false] at hv
    rcases hv with rfl | rfl <;> simp [crossRows] at he

end Substrait
