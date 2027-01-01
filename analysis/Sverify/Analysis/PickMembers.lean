import Sverify.Analysis.FixedMembers
import Sverify.Analysis.PruneAllowed

/-!
# A pick that returns another member of its class

An engine may give another member of the class of the value it picks (D31): DuckDB's `first` of a
list gives its canonical value, so `[-0.0]` comes back as `[0.0]` (duckdb-first-last-ties). A
postcondition that reads the zeros as one doesn't see it in the pick's own column. A plan that reads
the pick in turn may: `signbit(first(l)[1])`, a join on `1 / first(l)[1]`.

* `Rel.MemberRun`: the results of a plan whose run may replace the value of a pick by another of
  its class, at the columns `src` names.
* `Rel.pickCols`: which columns of the plan's result have the picked member open, or `none` where
  an operator above a pick may tell the members apart.
* `Rel.MemberRun.allowed`: where `pickCols` answers, each such run gives a result the reference
  allows, up to the class on the open columns.

The checker refuses a route, whatever the postcondition reads, where `Rel.pickReadUpToClass` fails
and the engine's rerun statement isn't exact (ruling 655, F3 and G4).
-/

namespace Substrait
variable [Boxes.Ambient]

/-- Does an aggregate or a window in `r` leave a column open, as `src` gives them? -/
def Rel.hasPick (src : Rel → List Nat) : Rel → Bool
  | .read _ | .values _ _ => false
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ => r.hasPick src
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ => a.hasPick src || b.hasPick src
  | r@(.aggregate a _ _) | r@(.window a _ _ _) => !(src r).isEmpty || a.hasPick src

/-- Two rows equal up to the class on the columns without the flag, and equal on the others. -/
def Row.SameView (f : Nat → Bool) (x y : Row) : Prop := Row.view f x = Row.view f y

/-- **The results of `r` where a run may replace the value of a pick by another of its class**, at
the columns `src` names. An operator that `Rel.pickCols` doesn't credit above a pick may give
anything. -/
def Rel.MemberRun (cat : Catalog) (src : Rel → List Nat) : Rel → Relation → Prop
  | .filter r c, out => ∃ i, r.MemberRun cat src i ∧ out = i.filter fun row => (c.eval row).isTrue
  | .project r es, out => ∃ i, r.MemberRun cat src i ∧
      out = i.map fun row => row ++ es.map (·.eval row)
  | .emit r m, out => ∃ i, r.MemberRun cat src i ∧ out = i.map fun row => m.map (row.getD · .null)
  | .orderBy r keys, out => ∃ i, r.MemberRun cat src i ∧ out.Perm i ∧ SortAllowed keys out
  | .distinct r, out => ∃ i, r.MemberRun cat src i ∧ ∃ d, IsReps Row.canon i d ∧ out.Perm d
  | .unionAll a b, out => ∃ x y, a.MemberRun cat src x ∧ b.MemberRun cat src y ∧ out.Perm (x ++ y)
  | r@(.aggregate a _ _), out | r@(.window a _ _ _), out => a.hasPick src = false →
      ∃ o, r.Allowed cat o ∧ Forall2 (Row.SameView fun j => !(src r).contains j) o out
  | r, out => r.hasPick src = false → r.Allowed cat out

/-- **Which columns of `r` hold the member the reference's rows hold**, where a run may replace the
value of a pick by another of its class: `none` where an operator above a pick may tell the members
apart. An expression reads a pick up to its class where it reads no open column, or maps a class to
a class (`Expr.canonSafe` in a filter, `Expr.classCongr` in a projection). A `LIMIT`, a join, an
aggregate, a window and an `UNNEST` above a pick aren't credited. -/
def Rel.pickCols (cat : Catalog) (src : Rel → List Nat) : Rel → Option (Nat → Bool)
  | .filter r c => (r.pickCols cat src).bind fun f =>
      if c.canonSafe || c.cols.all f then some f else none
  | .project r es => (r.pickCols cat src).bind fun f =>
      if es.all fun e => e.classCongr || e.cols.all f then some (flags (r.arity cat) f es) else none
  | .emit r m => (r.pickCols cat src).map fun f => Rel.emitFlags f m
  | .orderBy r _ | .distinct r => r.pickCols cat src
  | .unionAll a b => (a.pickCols cat src).bind fun fa => (b.pickCols cat src).map fun fb =>
      fun j => fa j && fb j
  | r@(.aggregate a _ _) | r@(.window a _ _ _) =>
      if a.hasPick src then none else some fun j => !(src r).contains j
  | r => if r.hasPick src then none else some fun _ => true
where
  /-- A projection's flags: its input's, then whether each expression reads no open column. -/
  flags (n : Nat) (f : Nat → Bool) (es : List Expr) : Nat → Bool :=
    fun j => if j < n then f j else (es.map fun e => e.cols.all f).getD (j - n) false

/-- **Does everything above the picks that `src` names read them only up to their class?** -/
def Rel.pickReadUpToClass (cat : Catalog) (src : Rel → List Nat) (r : Rel) : Bool :=
  (r.pickCols cat src).isSome

omit [Boxes.Ambient] in
theorem Row.SameView.refl (f : Nat → Bool) (x : Row) : Row.SameView f x x := rfl

omit [Boxes.Ambient] in
theorem Row.SameView.canon {f : Nat → Bool} {x y : Row} (h : Row.SameView f x y) :
    x.canon = y.canon := Row.canon_of_view h

omit [Boxes.Ambient] in
theorem Row.SameView.length {f : Nat → Bool} {x y : Row} (h : Row.SameView f x y) :
    x.length = y.length := Row.length_of_canon h.canon

omit [Boxes.Ambient] in
/-- Rows of one view agree column by column, and conversely. -/
theorem Row.sameView_iff {f : Nat → Bool} {x y : Row} : Row.SameView f x y ↔
    x.length = y.length ∧ ∀ j, (x.getD j .null).canonV = (y.getD j .null).canonV ∧
      (f j = true → x.getD j .null = y.getD j .null) := by
  refine ⟨fun h => ⟨h.length, fun j => ⟨getD_canonV_of_canon h.canon j, Row.getD_of_view h⟩⟩,
    fun ⟨hl, h⟩ => ?_⟩
  apply List.ext_getElem (by simp [Row.view, hl])
  intro j h₁ h₂
  have hx : j < x.length := by simpa [Row.view] using h₁
  have hy : j < y.length := hl ▸ hx
  have := h j
  simp only [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem hx, List.getElem?_eq_getElem hy,
    Option.getD_some] at this
  simp only [Row.view, List.getElem_mapIdx]
  by_cases hf : f j = true
  · simp only [hf, ↓reduceIte]; exact this.2 hf
  · simp only [hf, Bool.false_eq_true, ↓reduceIte]; exact this.1

omit [Boxes.Ambient] in
theorem Row.SameView.mono {f g : Nat → Bool} (hg : ∀ j, g j = true → f j = true) {x y : Row}
    (h : Row.SameView f x y) : Row.SameView g x y :=
  let ⟨hl, h⟩ := Row.sameView_iff.mp h
  Row.sameView_iff.mpr ⟨hl, fun j => ⟨(h j).1, fun hj => (h j).2 (hg j hj)⟩⟩

/-- An expression that reads only columns with the flag has one value on rows of one view. -/
theorem Row.SameView.eval {f : Nat → Bool} {x y : Row} (h : Row.SameView f x y) {e : Expr}
    (he : e.cols.all f = true) : e.eval x = e.eval y :=
  Expr.eval_congr_cols e fun j hj => Row.getD_of_view h (List.all_eq_true.mp he j hj)

omit [Boxes.Ambient] in
/-- An order of the values that `ValidCmp` admits reads each only up to its class. -/
theorem ValidCmp.congr {cmp : Value → Value → Bool} (h : ValidCmp cmp) {a a' b b' : Value}
    (ha : a.canonV = a'.canonV) (hb : b.canonV = b'.canonV) : cmp a b = cmp a' b' := by
  have ha := (h.2 a a').2 ha
  have hb := (h.2 b b').2 hb
  exact Bool.eq_iff_iff.mpr ⟨fun hc => h.1.trans _ _ _ ha.2 (h.1.trans _ _ _ hc hb.1),
    fun hc => h.1.trans _ _ _ ha.1 (h.1.trans _ _ _ hc hb.2)⟩

omit [Boxes.Ambient] in
theorem nullRankOf_canonV {nf : Bool} {a b : Value} (h : a.canonV = b.canonV) :
    nullRankOf nf a = nullRankOf nf b := by
  cases a <;> cases b <;> simp_all [Value.canonV, nullRankOf]

omit [Boxes.Ambient] in
/-- A sort reads each row only up to its class. -/
theorem sortLeWith_canon {cmp : Value → Value → Bool} (hc : ValidCmp cmp) {x x' y y' : Row}
    (hx : x.canon = x'.canon) (hy : y.canon = y'.canon) : ∀ ks : List (SortKey × Bool),
    sortLeWith cmp ks x y = sortLeWith cmp ks x' y'
  | [] => rfl
  | (k, nf) :: ks => by
    have gx := getD_canonV_of_canon hx k.col
    have gy := getD_canonV_of_canon hy k.col
    have hv := hc.congr gx gy
    have hv' := hc.congr gy gx
    have hle : ∀ {a a' b b' : Value}, a.canonV = a'.canonV → b.canonV = b'.canonV →
        k.valLe a b = k.valLe a' b' := fun ha hb => by
      simp only [SortKey.valLe, Value.le_canon_left ha, Value.le_canon_right hb,
        Value.le_canon_left hb, Value.le_canon_right ha]
    simp only [sortLeWith, lexLe, SortKey.leWith, SortKey.valWith, sortLeWith_canon hc hx hy ks,
      nullRankOf_canonV gx, nullRankOf_canonV gy, hv, hv', hle gx gy, hle gy gx]

omit [Boxes.Ambient] in
/-- Lists of rows that agree pairwise up to the class are sorted alike. -/
theorem SortAllowed.sameView {f : Nat → Bool} {keys : List SortKey} {a b : Relation}
    (h : Forall2 (Row.SameView f) a b) : SortAllowed keys b → SortAllowed keys a :=
  fun ⟨cmp, hc, hs⟩ => ⟨cmp, hc, Forall2.pairwise (R := fun y x => Row.SameView f x y)
    (fun _ _ _ _ hx hy hxy => (sortLeWith_canon hc hx.canon hy.canon _).trans hxy)
    (Forall2.flip h) hs⟩

omit [Boxes.Ambient] in
/-- The representatives of a list have partners in a list that agrees with it pairwise. -/
theorem IsReps.sameView {f : Nat → Bool} {i i' d : Relation} (h : Forall2 (Row.SameView f) i' i)
    (hd : IsReps Row.canon i d) : ∃ d', IsReps Row.canon i' d' ∧ Forall2 (Row.SameView f) d' d := by
  -- Each representative has a partner: the partner of the row it is, or itself where canonical.
  have partner : ∀ x ∈ d, ∃ x', Row.SameView f x' x ∧
      ∃ y' ∈ i', Row.canon x' = Row.canon y' ∧ (x' = y' ∨ x' = Row.canon y') := fun x hx => by
    obtain ⟨y, hy, hxy, hor⟩ := hd.2.1 x hx
    obtain ⟨y', hy', hv⟩ := Forall2.mem_right h hy
    rcases hor with rfl | rfl
    · exact ⟨y', hv, y', hy', rfl, .inl rfl⟩
    · exact ⟨_, .refl f _, y', hy', hxy.trans hv.canon.symm, .inr hv.canon.symm⟩
  have build : ∀ l : Relation, (∀ x ∈ l, ∃ x', Row.SameView f x' x ∧
      ∃ y' ∈ i', Row.canon x' = Row.canon y' ∧ (x' = y' ∨ x' = Row.canon y')) →
      ∃ l', Forall2 (Row.SameView f) l' l ∧
        ∀ x' ∈ l', ∃ y' ∈ i', Row.canon x' = Row.canon y' ∧ (x' = y' ∨ x' = Row.canon y') := by
    intro l
    induction l with
    | nil => exact fun _ => ⟨[], .nil, by simp⟩
    | cons x l ih =>
      intro hl
      obtain ⟨x', hv, hx'⟩ := hl x List.mem_cons_self
      obtain ⟨l', hv', hl'⟩ := ih fun z hz => hl z (List.mem_cons_of_mem _ hz)
      exact ⟨x' :: l', .cons hv hv', fun z hz => (List.mem_cons.mp hz).elim (· ▸ hx') (hl' z)⟩
  obtain ⟨d', hv, hm⟩ := build d partner
  refine ⟨d', ⟨?_, hm, fun x hx => ?_⟩, hv⟩
  · exact Forall2.pairwise (R := fun y x => Row.SameView f x y)
      (fun _ _ _ _ hx hy hne he => hne (hx.canon.symm.trans (he.trans hy.canon)))
      (Forall2.flip hv) hd.1
  · obtain ⟨y, hy, hxy⟩ := Forall2.mem_left h hx
    obtain ⟨z, hz, hzy⟩ := hd.2.2 y hy
    obtain ⟨z', hz', hzv⟩ := Forall2.mem_right hv hz
    exact ⟨z', hz', hzv.canon.trans (hzy.trans hxy.canon.symm)⟩

/-- A run of a plan without a pick is a result the reference allows. -/
theorem Rel.MemberRun.of_no_pick {cat : Catalog} {src : Rel → List Nat} :
    ∀ {r : Rel}, r.hasPick src = false → ∀ {out : Relation}, r.MemberRun cat src out →
      r.Allowed cat out
  | .read _, h, _, hr | .values _ _, h, _, hr | .fetch _ _ _, h, _, hr | .cross _ _, h, _, hr
  | .join _ _ _ _, h, _, hr | .semi _ _ _ _, h, _, hr | .unnest _ _, h, _, hr => hr h
  | .filter r _, h, _, ⟨i, hi, ho⟩ | .project r _, h, _, ⟨i, hi, ho⟩ | .emit r _, h, _, ⟨i, hi, ho⟩
  | .orderBy r _, h, _, ⟨i, hi, ho⟩ | .distinct r, h, _, ⟨i, hi, ho⟩ =>
    ⟨i, of_no_pick (r := r) h hi, ho⟩
  | .unionAll _ _, h, _, ⟨x, y, hx, hy, ho⟩ => by
    simp only [hasPick, Bool.or_eq_false_iff] at h
    exact ⟨x, y, of_no_pick h.1 hx, of_no_pick h.2 hy, ho⟩
  | .aggregate _ _ _, h, _, hr | .window _ _ _ _, h, _, hr => by
    simp only [hasPick, Bool.or_eq_false_iff, Bool.not_eq_false', List.isEmpty_iff] at h
    obtain ⟨o, ho, hv⟩ := hr h.2
    rw [h.1] at hv
    have : ∀ {a b : Relation}, Forall2 (Row.SameView fun j => !([] : List Nat).contains j) a b →
        a = b := fun hab => Forall2.eq (Forall2.imp (fun x y hxy => by
      have hxy : Row.view _ x = Row.view _ y := hxy
      rwa [Row.view_eq_self (by simp), Row.view_eq_self (by simp)] at hxy) hab)
    exact this hv ▸ ho

/-- **Where everything above the picks reads them up to their class, a run that replaces picked
values by others of their class gives a result the reference allows, up to the class on the open
columns** (ruling 655, G4). -/
theorem Rel.MemberRun.allowed {cat : Catalog} (hcat : cat.WF) {src : Rel → List Nat} :
    ∀ {r : Rel}, r.WF cat → ∀ {f : Nat → Bool}, r.pickCols cat src = some f →
      ∀ {out : Relation}, r.MemberRun cat src out →
        ∃ o, r.Allowed cat o ∧ Forall2 (Row.SameView f) o out
  | .filter r c, hwf, f, hf, _, ⟨i, hi, ho⟩ => by
    obtain ⟨g, hg, hf⟩ := Option.bind_eq_some_iff.mp hf
    split at hf <;> simp only [Option.some.injEq, reduceCtorEq] at hf
    next hc =>
    subst hf ho
    obtain ⟨o, ho, hv⟩ := allowed hcat hwf.1 hg hi
    refine ⟨_, ⟨o, ho, rfl⟩, Forall2.filter (fun x y hxy => ?_) hv⟩
    simp only [Bool.or_eq_true] at hc
    rw [hc.elim (Expr.canonSafe_eval hxy.canon c) hxy.eval]
  | .project r es, hwf, f, hf, _, ⟨i, hi, ho⟩ => by
    obtain ⟨g, hg, hf⟩ := Option.bind_eq_some_iff.mp hf
    split at hf <;> simp only [Option.some.injEq, reduceCtorEq] at hf
    next hc =>
    subst hf ho
    obtain ⟨o, ho, hv⟩ := allowed hcat hwf.1 hg hi
    refine ⟨_, ⟨o, ho, rfl⟩, Forall2.map_mem hv fun x hx y hxy => ?_⟩
    have hn := Rel.allowed_arity hcat hwf.1 ho x hx
    obtain ⟨hl, hxy'⟩ := Row.sameView_iff.mp hxy
    refine Row.sameView_iff.mpr ⟨by simp [hl], fun j => ?_⟩
    simp only [List.getD_eq_getElem?_getD, pickCols.flags]
    by_cases hj : j < r.arity cat
    · rw [List.getElem?_append_left (hn ▸ hj), List.getElem?_append_left (hl ▸ hn ▸ hj)]
      simp only [hj, ↓reduceIte]
      simpa only [List.getD_eq_getElem?_getD] using hxy' j
    · rw [List.getElem?_append_right (by omega), List.getElem?_append_right (by omega), ← hl, hn]
      simp only [hj, ↓reduceIte, List.getElem?_map]
      rcases he : es[j - r.arity cat]? with _ | e
      · simp
      · have hce := List.all_eq_true.mp hc e (List.mem_of_getElem? he)
        simp only [Bool.or_eq_true] at hce
        simp only [Option.map_some, Option.getD_some]
        exact ⟨hce.elim (Expr.classCongr_canonV hxy.canon) fun h => congrArg _ (hxy.eval h),
          fun h => hxy.eval h⟩
  | .emit r m, hwf, f, hf, _, ⟨i, hi, ho⟩ => by
    obtain ⟨g, hg, hf⟩ := Option.map_eq_some_iff.mp hf
    subst hf ho
    obtain ⟨o, ho, hv⟩ := allowed hcat hwf.1 hg hi
    refine ⟨_, ⟨o, ho, rfl⟩, Forall2.map_mem hv fun x _ y hxy => ?_⟩
    obtain ⟨_, hxy⟩ := Row.sameView_iff.mp hxy
    refine Row.sameView_iff.mpr ⟨by simp, fun j => ?_⟩
    simp only [List.getD_eq_getElem?_getD, List.getElem?_map, Rel.emitFlags]
    rcases m[j]? with _ | c
    · simp
    · simpa only [Option.map_some, Option.getD_some, List.getD_eq_getElem?_getD] using hxy c
  | .orderBy r keys, hwf, f, hf, _, ⟨i, hi, hp, hs⟩ => by
    obtain ⟨o, ho, hv⟩ := allowed hcat hwf.1 hf hi
    obtain ⟨out', hp', hv'⟩ := Forall2.ofPerm hp (Forall2.flip hv)
    have hv' := Forall2.flip hv'
    exact ⟨out', ⟨o, ho, hp', hs.sameView hv'⟩, hv'⟩
  | .distinct r, hwf, f, hf, _, ⟨i, hi, d, hd, hp⟩ => by
    obtain ⟨o, ho, hv⟩ := allowed hcat (r := r) hwf hf hi
    obtain ⟨d', hd', hv⟩ := hd.sameView hv
    obtain ⟨out', hp', hv'⟩ := Forall2.ofPerm hp (Forall2.flip hv)
    exact ⟨out', ⟨o, ho, d', hd', hp'⟩, Forall2.flip hv'⟩
  | .unionAll a b, hwf, f, hf, _, ⟨x, y, hx, hy, hp⟩ => by
    obtain ⟨fa, ha, hf⟩ := Option.bind_eq_some_iff.mp hf
    obtain ⟨fb, hb, hf⟩ := Option.map_eq_some_iff.mp hf
    subst hf
    obtain ⟨x', hx', hxv⟩ := allowed hcat hwf.1 ha hx
    obtain ⟨y', hy', hyv⟩ := allowed hcat hwf.2.1 hb hy
    have hv := Forall2.append
      (Forall2.imp (fun _ _ => Row.SameView.mono (g := fun j => fa j && fb j) (by simp_all)) hxv)
      (Forall2.imp (fun _ _ => Row.SameView.mono (by simp_all)) hyv)
    obtain ⟨out', hp', hv'⟩ := Forall2.ofPerm hp (Forall2.flip hv)
    exact ⟨out', ⟨x', y', hx', hy', hp'⟩, Forall2.flip hv'⟩
  | .aggregate a _ _, _, f, hf, _, hr | .window a _ _ _, _, f, hf, _, hr => by
    simp only [pickCols] at hf
    split at hf <;> simp only [Option.some.injEq, reduceCtorEq] at hf
    next hp => subst hf; exact hr (by simpa using hp)
  | .read _, _, f, hf, out, hr | .values _ _, _, f, hf, out, hr | .fetch _ _ _, _, f, hf, out, hr
  | .cross _ _, _, f, hf, out, hr | .join _ _ _ _, _, f, hf, out, hr
  | .semi _ _ _ _, _, f, hf, out, hr | .unnest _ _, _, f, hf, out, hr => by
    simp only [pickCols] at hf
    split at hf <;> simp only [Option.some.injEq, reduceCtorEq] at hf
    next hp => exact ⟨out, hr (by simpa using hp), Forall2.refl fun _ _ => .refl f _⟩

/-- **Two runs that differ only in the members their picks return are, each up to the class, results
the reference allows**, where the plan reads its picks up to their class. -/
theorem Rel.pickReadUpToClass_sound {cat : Catalog} (hcat : cat.WF) {src : Rel → List Nat}
    {r : Rel} (hwf : r.WF cat) (h : r.pickReadUpToClass cat src = true) {out : Relation}
    (hr : r.MemberRun cat src out) :
    ∃ o, r.Allowed cat o ∧ o.map Row.canon = out.map Row.canon := by
  obtain ⟨f, hf⟩ := Option.isSome_iff_exists.mp h
  obtain ⟨o, ho, hv⟩ := hr.allowed hcat hwf hf
  exact ⟨o, ho, Forall2.map_eq (fun _ _ hxy => hxy.canon) hv⟩

end Substrait
