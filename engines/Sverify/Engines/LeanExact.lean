import Sverify.Engines.Lowering
import Sverify.Analysis.ApproxGuards
import Sverify.Engines.WrittenPlan

/-!
# Lean-exact lowering entries (#2539 C3, ruling 342 B1)

D77's branch (i) strips a lowering under Lean's functions (`Rel.AllowedP.lowered`), which
asks `Expr.MapExact f Impl.lean` of the lowered plan. An entry is **Lean-exact**
(`UnEntry.LeanExact`) where its template, evaluated with Lean's functions, gives the
function's own value on every argument it raises no error issue for. Native entries,
guards and clamps are; a template that corrects an engine difference (a slice from 0, a
truncation before a cast that rounds) need not be.

Each engine's flags (`Lowering.LeanFlags`) mark the entries proved Lean-exact: the native
ones by `Lowering.LeanFlags.native`, others by a lemma each. A plan whose lowered
expressions reach only flagged entries (`Rel.leanB`) is lowered exactly
(`Lowering.mapExact_of_leanB`); one that reaches another stays on the engine's earlier
statement (ruling 342 B2, branch (ii)).
-/

namespace Substrait

variable [Boxes.Ambient]

/-! ## The flag on an entry -/

/-- **A Lean-exact unary entry**: its template, with Lean's functions, gives `f`'s value
on every argument `f` raises no error issue for. -/
def UnEntry.LeanExact {p : Profile} {f : UnFn} (e : UnEntry p f) : Prop :=
  ∀ x, (∀ k, f.issueAll x = some k → k.assumed = true) →
    e.tmpl.eval [x] = (Expr.un f (.field 0)).eval [x]

/-- **A Lean-exact binary entry**, as `UnEntry.LeanExact`. -/
def BinEntry.LeanExact {p : Profile} {f : BinFn} (e : BinEntry p f) : Prop :=
  ∀ x y, (∀ k, f.issueAll x y = some k → k.assumed = true) →
    e.tmpl.eval [x, y] = (Expr.bin f (.field 0) (.field 1)).eval [x, y]

theorem UnEntry.leanExact_of_native {p : Profile} {f : UnFn} {e : UnEntry p f}
    (h : e.tmpl = .un f (.field 0)) : e.LeanExact :=
  fun _ _ => by rw [h]

theorem BinEntry.leanExact_of_native {p : Profile} {f : BinFn} {e : BinEntry p f}
    (h : e.tmpl = .bin f (.field 0) (.field 1)) : e.LeanExact :=
  fun _ _ _ => by rw [h]

/-- **An engine's flags**: the functions whose entries are proved Lean-exact. -/
structure Lowering.LeanFlags {p : Profile} (L : Lowering p) where
  un : UnFn → Bool
  bin : BinFn → Bool
  un_exact : ∀ f, un f = true → ∀ e, L.un f = some e → e.LeanExact
  bin_exact : ∀ f, bin f = true → ∀ e, L.bin f = some e → e.LeanExact

/-- The native entries, Lean-exact by construction. -/
def Lowering.LeanFlags.native {p : Profile} (L : Lowering p) : L.LeanFlags where
  un := L.nativeUn
  bin := L.nativeBin
  un_exact f hf e he := by
    simp only [Lowering.nativeUn, he, Option.any_some, beq_iff_eq] at hf
    exact UnEntry.leanExact_of_native hf
  bin_exact f hf e he := by
    simp only [Lowering.nativeBin, he, Option.any_some, beq_iff_eq] at hf
    exact BinEntry.leanExact_of_native hf

/-! ## Expressions and plans that reach only flagged entries -/

/-- Every call of `e` is of a flagged function. -/
def Expr.leanB {p : Profile} {L : Lowering p} (F : L.LeanFlags) : Expr → Bool
  | .lit _ | .field _ => true
  | .un f a => F.un f && a.leanB F
  | .bin f a b => F.bin f && a.leanB F && b.leanB F
  | .ifThen c t e => c.leanB F && t.leanB F && e.leanB F
  | .hof _ l b => l.leanB F && b.leanB F

/-- Every expression the plan's lowering maps is lowered and reaches only flagged
entries: branch (i)'s entry condition (ruling 342 B2). -/
def Rel.leanB {p : Profile} {L : Lowering p} (F : L.LeanFlags) (r : Rel) : Bool :=
  r.mappedExprs.all fun e => (L.lower e).isSome && e.leanB F

/-! ## Flagged entries lower exactly under Lean's functions -/

theorem Lowering.lower_un_inv {p : Profile} {L : Lowering p} {f : UnFn} {a t : Expr}
    (h : L.lower (.un f a) = some t) :
    ∃ e a', L.un f = some e ∧ L.lower a = some a' ∧ t = e.tmpl.subst [a'] := by
  simp only [Lowering.lower, Lowering.lowerWith, Option.bind_eq_bind] at h
  cases he : L.un f with
  | none => simp [he] at h
  | some e =>
    cases ha : L.lowerWith (fun _ => true) a with
    | none => simp [he, ha] at h
    | some a' =>
      simp only [he, ha, Option.bind_some, Option.some.injEq] at h
      exact ⟨e, a', rfl, ha, by rw [← h, Expr.keepGuards_all]⟩

theorem Lowering.lower_bin_inv {p : Profile} {L : Lowering p} {f : BinFn} {a b t : Expr}
    (h : L.lower (.bin f a b) = some t) :
    ∃ e a' b', L.bin f = some e ∧ L.lower a = some a' ∧ L.lower b = some b' ∧
      t = e.tmpl.subst [a', b'] := by
  simp only [Lowering.lower, Lowering.lowerWith, Option.bind_eq_bind] at h
  cases he : L.bin f with
  | none => simp [he] at h
  | some e =>
    cases ha : L.lowerWith (fun _ => true) a with
    | none => simp [he, ha] at h
    | some a' =>
      cases hb : L.lowerWith (fun _ => true) b with
      | none => simp [he, ha, hb] at h
      | some b' =>
        simp only [he, ha, hb, Option.bind_some, Option.some.injEq] at h
        exact ⟨e, a', b', rfl, ha, hb, by rw [← h, Expr.keepGuards_all]⟩

theorem Lowering.lower_ifThen_inv {p : Profile} {L : Lowering p} {c u v t : Expr}
    (h : L.lower (.ifThen c u v) = some t) :
    ∃ c' u' v', L.lower c = some c' ∧ L.lower u = some u' ∧ L.lower v = some v' ∧
      t = .ifThen c' u' v' := by
  simp only [Lowering.lower, Lowering.lowerWith, Option.bind_eq_bind] at h
  cases hc : L.lowerWith (fun _ => true) c with
  | none => simp [hc] at h
  | some c' =>
    cases hu : L.lowerWith (fun _ => true) u with
    | none => simp [hc, hu] at h
    | some u' =>
      cases hv : L.lowerWith (fun _ => true) v with
      | none => simp [hc, hu, hv] at h
      | some v' =>
        simp only [hc, hu, hv, Option.bind_some, Option.some.injEq] at h
        exact ⟨c', u', v', hc, hu, hv, h.symm⟩

theorem Lowering.lower_hof_inv {p : Profile} {L : Lowering p} {f : HoFn} {l b t : Expr}
    (h : L.lower (.hof f l b) = some t) :
    ∃ l' b', L.lower l = some l' ∧ L.lower b = some b' ∧ t = .hof f l' b' := by
  simp only [Lowering.lower, Lowering.lowerWith, Option.bind_eq_bind] at h
  cases hl : L.lowerWith (fun _ => true) l with
  | none => simp [hl] at h
  | some l' =>
    cases hb : L.lowerWith (fun _ => true) b with
    | none => simp [hl, hb] at h
    | some b' =>
      simp only [hl, hb, Option.bind_some, Option.some.injEq] at h
      exact ⟨l', b', hl, hb, h.symm⟩

/-- **A lowered expression of flagged entries is exact under Lean's functions** where
every issue it raises is assumed. -/
theorem Lowering.lower_eval_lean {p : Profile} {L : Lowering p} (F : L.LeanFlags) :
    ∀ {e t : Expr} {row : Row}, L.lower e = some t → e.leanB F = true →
      (∀ q ∈ e.issues row, q.1.assumed = true) → t.eval row = e.eval row
  | .lit _, _, _, h, _, _ => by simp [Lowering.lower, Lowering.lowerWith] at h; subst h; rfl
  | .field _, _, _, h, _, _ => by simp [Lowering.lower, Lowering.lowerWith] at h; subst h; rfl
  | .un f a, t, row, h, hb, hi => by
    obtain ⟨e, a', he, ha, rfl⟩ := Lowering.lower_un_inv h
    simp only [Expr.leanB, Bool.and_eq_true] at hb
    have ih := Lowering.lower_eval_lean F (row := row) ha hb.2 fun q hq => hi q (by simp [Expr.issues, hq])
    rw [Expr.eval_subst, List.map_cons, List.map_nil, ih]
    refine (F.un_exact f hb.1 e he (a.eval row) fun k hk => ?_).trans rfl
    exact hi (k, .un f a) (by simp [Expr.issues, hk])
  | .bin f a b, t, row, h, hb, hi => by
    obtain ⟨e, a', b', he, ha, hb', rfl⟩ := Lowering.lower_bin_inv h
    simp only [Expr.leanB, Bool.and_eq_true] at hb
    have iha := Lowering.lower_eval_lean F (row := row) ha hb.1.2 fun q hq => hi q (by simp [Expr.issues, hq])
    have ihb := Lowering.lower_eval_lean F (row := row) hb' hb.2 fun q hq => hi q (by simp [Expr.issues, hq])
    rw [Expr.eval_subst, List.map_cons, List.map_cons, List.map_nil, iha, ihb]
    refine (F.bin_exact f hb.1.1 e he (a.eval row) (b.eval row) fun k hk => ?_).trans rfl
    exact hi (k, .bin f a b) (by simp [Expr.issues, hk])
  | .ifThen c u v, t, row, h, hb, hi => by
    obtain ⟨c', u', v', hc, hu, hv, rfl⟩ := Lowering.lower_ifThen_inv h
    simp only [Expr.leanB, Bool.and_eq_true] at hb
    have ihc := Lowering.lower_eval_lean F (row := row) hc hb.1.1 fun q hq => hi q (by simp [Expr.issues, hq])
    simp only [Expr.eval, ihc]
    split
    · rename_i hct
      exact Lowering.lower_eval_lean F (row := row) hu hb.1.2 fun q hq => hi q (by simp [Expr.issues, hct, hq])
    · rename_i hct
      exact Lowering.lower_eval_lean F (row := row) hv hb.2 fun q hq => hi q (by simp [Expr.issues, hct, hq])
  | .hof f l b, t, row, h, hb, hi => by
    obtain ⟨l', b', hl, hb', rfl⟩ := Lowering.lower_hof_inv h
    simp only [Expr.leanB, Bool.and_eq_true] at hb
    have ihl := Lowering.lower_eval_lean F (row := row) hl hb.1 fun q hq => hi q (by simp [Expr.issues, hq])
    simp only [Expr.eval, ihl]
    exact HoFn.apply_congr f _ fun x hx => Lowering.lower_eval_lean F (row := x :: row) hb' hb.2 fun q hq =>
      hi q (by simp only [Expr.issues, List.mem_append, List.mem_flatMap]; exact .inr ⟨x, hx, hq⟩)

/-- **A plan reaching only flagged entries is lowered exactly under Lean's functions**
(`Expr.MapExact`), the lowering hypothesis of `Rel.AllowedP.lowered`. -/
theorem Lowering.mapExact_of_leanB {p : Profile} {L : Lowering p} (F : L.LeanFlags) {r : Rel}
    (h : r.leanB F = true) : Expr.MapExact L.lowerE Impl.lean r.mappedExprs := by
  intro e he row hi
  have h' := List.all_eq_true.mp h e he
  simp only [Bool.and_eq_true] at h'
  obtain ⟨t, ht⟩ := Option.isSome_iff_exists.mp h'.1
  simp only [Lowering.lowerE, ht, Option.getD_some]
  exact Lowering.lower_eval_lean F ht h'.2 hi

/-! ## The lowering, compositional

`L.lowerE` leaves an expression as it is where the table cannot lower some part of it, so it
commutes with a native call only where every argument lowers. `Lowering.lowerEC` lowers each
call that has an entry and keeps the others, part by part. It agrees with `L.lowerE`
wherever the table lowers the expression (`Lowering.lowerEC_of_lower`), so on a plan
`lowerRel?` lowers, and it commutes with every native call (`Lowering.lowerEC_un_native`). -/

/-- Each call with an entry replaced by its template, the others kept, part by part. -/
def Lowering.lowerEC {p : Profile} (L : Lowering p) : Expr → Expr
  | .lit v => .lit v
  | .field i => .field i
  | .un f a => match L.un f with
    | some e => e.tmpl.subst [L.lowerEC a]
    | none => .un f (L.lowerEC a)
  | .bin f a b => match L.bin f with
    | some e => e.tmpl.subst [L.lowerEC a, L.lowerEC b]
    | none => .bin f (L.lowerEC a) (L.lowerEC b)
  | .ifThen c t e => .ifThen (L.lowerEC c) (L.lowerEC t) (L.lowerEC e)
  | .hof f l b => .hof f (L.lowerEC l) (L.lowerEC b)

theorem Lowering.lowerEC_of_lower {p : Profile} {L : Lowering p} :
    ∀ {e t : Expr}, L.lower e = some t → L.lowerEC e = t
  | .lit _, _, h | .field _, _, h => by
    simp [Lowering.lower, Lowering.lowerWith] at h; subst h; rfl
  | .un f a, _, h => by
    obtain ⟨e, a', he, ha, rfl⟩ := Lowering.lower_un_inv h
    simp only [Lowering.lowerEC, he, Lowering.lowerEC_of_lower ha]
  | .bin f a b, _, h => by
    obtain ⟨e, a', b', he, ha, hb, rfl⟩ := Lowering.lower_bin_inv h
    simp only [Lowering.lowerEC, he, Lowering.lowerEC_of_lower ha, Lowering.lowerEC_of_lower hb]
  | .ifThen c u v, _, h => by
    obtain ⟨c', u', v', hc, hu, hv, rfl⟩ := Lowering.lower_ifThen_inv h
    simp only [Lowering.lowerEC, Lowering.lowerEC_of_lower hc, Lowering.lowerEC_of_lower hu,
      Lowering.lowerEC_of_lower hv]
  | .hof f l b, _, h => by
    obtain ⟨l', b', hl, hb, rfl⟩ := Lowering.lower_hof_inv h
    simp only [Lowering.lowerEC, Lowering.lowerEC_of_lower hl, Lowering.lowerEC_of_lower hb]

theorem Lowering.lowerEC_eq_lowerE {p : Profile} {L : Lowering p} {e : Expr}
    (h : (L.lower e).isSome) : L.lowerEC e = L.lowerE e := by
  obtain ⟨t, ht⟩ := Option.isSome_iff_exists.mp h
  rw [Lowering.lowerEC_of_lower ht, Lowering.lowerE, ht, Option.getD_some]

theorem Lowering.lowerEC_un_native {p : Profile} {L : Lowering p} {f : UnFn}
    (hn : L.nativeUn f = true) (a : Expr) : L.lowerEC (.un f a) = .un f (L.lowerEC a) := by
  simp only [Lowering.nativeUn, Option.any_eq_true, beq_iff_eq] at hn
  obtain ⟨e, he, ht⟩ := hn
  simp [Lowering.lowerEC, he, ht, Expr.subst]

theorem Lowering.lowerEC_bin_native {p : Profile} {L : Lowering p} {f : BinFn}
    (hn : L.nativeBin f = true) (a b : Expr) :
    L.lowerEC (.bin f a b) = .bin f (L.lowerEC a) (L.lowerEC b) := by
  simp only [Lowering.nativeBin, Option.any_eq_true, beq_iff_eq] at hn
  obtain ⟨e, he, ht⟩ := hn
  simp [Lowering.lowerEC, he, ht, Expr.subst]

/-- **Every value-blind call's entry is native** (ruling 340 F1): `NOT`, `IS NULL`, `AND`
and `OR` (`Ctor.valueBlind`). Decided per engine over its table. -/
def Lowering.BlindNative {p : Profile} (L : Lowering p) : Prop :=
  (∀ u, (Functions.Ctor.un u).valueBlind = true → L.nativeUn u = true) ∧
    ∀ b, (Functions.Ctor.bin b).valueBlind = true → L.nativeBin b = true

/-- **A table whose value-blind entries are native lowers compositionally as a
homomorphism at those calls** (ruling 340 F2). -/
theorem Lowering.blindHom_lowerEC {p : Profile} {L : Lowering p} (h : L.BlindNative) :
    Expr.BlindHom L.lowerEC :=
  ⟨fun u a hu => Lowering.lowerEC_un_native (h.1 u hu) a,
    fun b x y hb => Lowering.lowerEC_bin_native (h.2 b hb) x y⟩

omit [Boxes.Ambient] in
/-- A plan maps alike under two functions that agree on its mapped expressions. -/
theorem Rel.mapExprs_congr {f g : Expr → Expr} :
    ∀ {r : Rel}, (∀ e ∈ r.mappedExprs, f e = g e) → r.mapExprs f = r.mapExprs g
  | .read _, _ | .values _ _, _ => rfl
  | .filter r c, h => by
    have hc : f c = g c := h c List.mem_cons_self
    have hr := Rel.mapExprs_congr (r := r) fun e (he : e ∈ r.mappedExprs) =>
      h e (List.mem_cons_of_mem _ he)
    simp only [Rel.mapExprs, hc, hr]
  | .project r es, h => by
    have hes : es.map f = es.map g := List.map_congr_left fun e (he : e ∈ es) =>
      h e (List.mem_append_left _ he)
    have hr := Rel.mapExprs_congr (r := r) fun e (he : e ∈ r.mappedExprs) =>
      h e (List.mem_append_right _ he)
    simp only [Rel.mapExprs, hes, hr]
  | .emit r _, h | .fetch r _ _, h | .orderBy r _, h | .distinct r, h | .unnest r _, h
  | .window r _ _ _, h => by
    have hr := Rel.mapExprs_congr (r := r) fun e (he : e ∈ r.mappedExprs) => h e he
    simp only [Rel.mapExprs, hr]
  | .cross a b, h | .unionAll a b, h => by
    have ha := Rel.mapExprs_congr (r := a) fun e (he : e ∈ a.mappedExprs) =>
      h e (List.mem_append_left _ he)
    have hb := Rel.mapExprs_congr (r := b) fun e (he : e ∈ b.mappedExprs) =>
      h e (List.mem_append_right _ he)
    simp only [Rel.mapExprs, ha, hb]
  | .join a b _ on, h | .semi a b _ on, h => by
    have ho : f on = g on := h on List.mem_cons_self
    have ha := Rel.mapExprs_congr (r := a) fun e (he : e ∈ a.mappedExprs) =>
      h e (List.mem_cons_of_mem _ (List.mem_append_left _ he))
    have hb := Rel.mapExprs_congr (r := b) fun e (he : e ∈ b.mappedExprs) =>
      h e (List.mem_cons_of_mem _ (List.mem_append_right _ he))
    simp only [Rel.mapExprs, ho, ha, hb]
  | .aggregate r gs ms, h => by
    have hme : ∀ m ∈ ms, ∀ e ∈ m.exprs, f e = g e := fun m hm e he =>
      h e (List.mem_append_left _ (List.mem_append_right _ (List.mem_flatMap.mpr ⟨m, hm, he⟩)))
    have hm : ∀ m ∈ ms, m.mapExpr f = m.mapExpr g := fun m hm => by
      have harg : f m.arg = g m.arg := hme m hm m.arg (by simp [Measure.exprs])
      have hfil : m.filter.map f = m.filter.map g := by
        cases hc : m.filter with
        | none => rfl
        | some c =>
          simp only [Option.map_some, Option.some.injEq]
          exact hme m hm c (by simp [Measure.exprs, hc])
      simp only [Measure.mapExpr, harg, hfil]
    have hgs : gs.map f = gs.map g := List.map_congr_left fun e (he : e ∈ gs) =>
      h e (List.mem_append_left _ (List.mem_append_left _ he))
    have hr := Rel.mapExprs_congr (r := r) fun e (he : e ∈ r.mappedExprs) =>
      h e (List.mem_append_right _ he)
    simp only [Rel.mapExprs, hgs, hr, List.map_congr_left hm]

end Substrait
