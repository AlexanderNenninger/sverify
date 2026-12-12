import Sverify.Engines.Transfer

/-!
# The Engine object (#900)

One Lean value describes an engine: its profile (scalar functions and
raises), its option table (choices), its observation rows, its translation,
the functions its run computes (`impl`), and the proof that those functions
are ones the table allows (`within`). `Rel.AllowedE E` is what `E` may return
for a plan: the table's choices with `E.impl`'s functions, inside
`Rel.AllowedP E.table`.

* `Profile.WithinOk p t`: where a call of `p` does not raise, its value is
  the reference's, or `t` allows the call another behaviour (`CallExtra`).
  `Profile.okImpl p` is `p`'s value where the call does not raise and the
  reference's where it does: within `t` (`Profile.okImpl_within`), and the
  same as `p.impl` on every plan that does not raise (`Rel.eval_okImpl`).
* `Engine.reference` takes Lean's functions. Each engine's own value is in
  its package (`Engine.duckdb`, `Engine.polars`, `Engine.spark`), and the
  checker's registry holds it with its soundness proof (`EngineEntry`).
* `Engine.Refines E r tested`: every observation row the plan relies on is
  proved, or `tested` (the trusted layer's claim, D16): the per-plan
  certificate of which tested rows a result rests on.
-/

namespace Substrait

/-! ## A table's allowance, decidably -/

/-- Does `t` allow `c`'s group, at its option `o` (one the aggregate semantics
does not interpret), a behaviour the reference's table does not? -/
def extraAtB (t : ProfileTable) (c : Functions.Ctor) (o : String) : Bool :=
  match Functions.rowOf c with
  | some r => match Functions.groups.lookup r.group with
    | some os => os.contains o && !aggInterpreted.contains o &&
        (t.allows r.group o []).any fun b => !(Profile.reference.table.allows r.group o []).contains b
    | none => false
  | none => false

/-- Does the reference raise at option `o` of `group` (`ERROR`,
`THROW_EXCEPTION`)? An engine's other behaviour there fills only where the
reference raises, which its profile may keep (ruling 255). -/
def refRaisesAt (group o : String) : Bool :=
  (Profile.reference.table.allows group o []).all (["ERROR", "THROW_EXCEPTION"].contains ·)

/-- Does the reference allow any behaviour at option `o` of `group` (`ANY`, the
zero sign of a rounding)? Then no engine's behaviour there is another. -/
def refAnyAt (group o : String) : Bool :=
  Profile.reference.table.allows group o [] == ["ANY"]

/-- Does the engine's observation row at option `o` of `group` absorb another
behaviour there (ruling 282)? A row that reads the zero through canon
(`upTo { zeros := .canon }`) quotients `zero_sign` away (C2); a row that bounds
doubles per plan (`approxWithin`) carries the difference in `ε` (C3). -/
def obsAbsorbs (obs : ObsTable) (group o : String) : Bool :=
  match obs.row? group o with
  | some r => (o == "zero_sign" && r.q.zeros == .canon) ||
      (match r.q.floats with | .within _ => true | .exact => false)
  | none => false

/-- Does `t` make a loose choice at option `o` of `group` whose first behaviour,
the one the engine delivers (`Choice.loose`), is the reference's? -/
def looseAtReference (t : ProfileTable) (group o : String) : Bool :=
  match t.choice? group o with
  | some (.loose (b :: _)) => Profile.reference.table.allows group o [] == [b]
  | _ => false

/-- The functions with a row (`Functions.all`, `Functions.casts`) that `un` and
`bin` hold. -/
def nativeFns (un : UnFn → Bool) (bin : BinFn → Bool) : List Functions.Ctor :=
  ((Functions.all ++ Functions.casts).filterMap (·.ctor)).filter fun
    | .un f => un f
    | .bin f => bin f
    | .agg _ | .hof _ => false

/-- **The options a native function reads off the reference's value** (ruling
278's addendum). A lowering's native entry (`Lowering.nativeUn`,
`Lowering.nativeBin`) proves that the profile's function is the reference's, so
the engine's table must give the reference's behaviour at every option the
function's group reads: this lists each pair of a native function and an
option where `t` allows another
behaviour (`extraAtB`), but where the reference raises (`refRaisesAt`), allows
any behaviour (`refAnyAt`), or the loose choice delivers the reference's
(`looseAtReference`). An option is read per function (`optionApplies`, ruling
282's C1), and one the engine's observation row absorbs is not listed
(`obsAbsorbs`, C2, C3). Each engine checks the list against the pairs pending a
ruling (`nativeOffIs`, a `#guard` in its `Engine.lean`), function by function, so
a function newly native in a pending group fails it too. Polars's decimal rescale was one, where `Profile.polars` stated the
reference's cast while its table picked `TIE_TO_EVEN`. An option the engine's rendering
asks for (`asks`, ruling 282's C8: Polars's `round(d, mode=…)`, `Polars.asks`) is not
listed: the engine gives that behaviour on request, and the reference picks it, as the
engine's own `#guard` on its asks checks. -/
def nativeOffReference (t : ProfileTable) (obs : ObsTable) (un : UnFn → Bool) (bin : BinFn → Bool)
    (asks : List (Functions.Ctor × String × String) := []) : List (Functions.Ctor × String) :=
  (nativeFns un bin).flatMap fun c =>
    match Functions.rowOf c with
    | some r => (((Functions.groups.lookup r.group).getD []).filter (optionApplies · c)).filterMap fun o =>
      if extraAtB t c o && !refRaisesAt r.group o && !refAnyAt r.group o &&
          !looseAtReference t r.group o && !obsAbsorbs obs r.group o &&
          !asks.any (fun (c', o', _) => c' == c && o' == o) then some (c, o)
      else none
    | none => []

/-- Are `nativeOffReference t obs un bin` exactly the pairs of a function and an
option that `pending` lists, beside those `unexercised` names (ruling 282's C7)?
A C7 entry is an option this engine never exercises for the function, stated by
the fact it cites (Polars's `+` and `-` of decimals at `max(s₁, s₂)`, which never
rescale, while Spark's may): reviewable, not pending. Each must still be found,
so a C7 entry that no longer applies fails the check too. -/
def nativeOffIs (t : ProfileTable) (obs : ObsTable) (un : UnFn → Bool) (bin : BinFn → Bool)
    (pending : List (Functions.Ctor × String))
    (unexercised : List (Functions.Ctor × String × String) := [])
    (asks : List (Functions.Ctor × String × String) := []) : Bool :=
  let off := nativeOffReference t obs un bin asks
  let c7 := unexercised.map fun (c, o, _) => (c, o)
  let rest := off.filter (!c7.contains ·)
  c7.all off.contains && rest.length == pending.length && rest.all pending.contains

/-- The native functions whose group reads an option: those `nativeOffReference`
checks. -/
def nativeReading (un : UnFn → Bool) (bin : BinFn → Bool) : List Functions.Ctor :=
  (nativeFns un bin).filter fun c => match Functions.rowOf c with
    | some r => !((Functions.groups.lookup r.group).getD []).isEmpty
    | none => false

/-- `extraAtB t c o` for a pair of `ps`, from one check of them all. Each
`decide` of `extraAtB` evaluates the table anew, so a proof that needs many
pairs decides its list once (`Profile.duckdb_extras`). -/
theorem extraAt_of_all {t : ProfileTable} {ps : List (Functions.Ctor × String)}
    (h : (ps.all fun p => extraAtB t p.1 p.2) = true) {c : Functions.Ctor} {o : String}
    (hm : (c, o) ∈ ps) : extraAtB t c o = true :=
  List.all_eq_true.mp h _ hm

variable [Boxes.Ambient]
/-- `CallExtra` at the option `o`, from the table and the call's scope (D34). -/
theorem callExtra_of_at {t : ProfileTable} {c : Functions.Ctor} {o : String} {args : List Value}
    (h : extraAtB t c o = true) (hs : optionScope o c args = true) : CallExtra t c args := by
  unfold extraAtB at h
  split at h
  · rename_i r hr
    split at h
    · rename_i os hos
      simp only [Bool.and_eq_true] at h
      obtain ⟨⟨hmem, hagg⟩, hb⟩ := h
      obtain ⟨b, hb, hnb⟩ := List.any_eq_true.1 hb
      exact ⟨r, hr, os, hos, o, by simpa using hmem, by simpa using hagg,
        ⟨b, hb, by simpa using hnb⟩, hs⟩
    · cases h
  · cases h

/-! ## Functions within a table, where they do not raise -/

/-- **Where a call of `p` does not raise, `t` allows its value**: the
reference's, or a behaviour `t` allows the call in its option's scope
(`CallExtra`). -/
def Profile.WithinOk (p : Profile) (t : ProfileTable) : Prop :=
  (∀ f v w, p.un f v = .ok w → w = f.apply v ∨ CallExtra t (.un f) [v]) ∧
    ∀ f v w x, p.bin f v w = .ok x → x = f.apply v w ∨ CallExtra t (.bin f) [v, w]

/-- `p`'s functions where a call does not raise, `I`'s where it does: an
engine's own values on the error side, where its profile keeps the reference's
raise (`Polars.impl`). -/
def Profile.okImplOr (p : Profile) (I : Impl) : Impl :=
  ⟨fun f v => match p.un f v with | .ok w => w | .error _ => I.un f v,
   fun f v w => match p.bin f v w with | .ok x => x | .error _ => I.bin f v w⟩

/-- `p`'s functions where a call does not raise, the reference's where it
does. -/
def Profile.okImpl (p : Profile) : Impl := p.okImplOr Impl.lean

theorem Profile.okImpl_within {p : Profile} {t : ProfileTable} (h : p.WithinOk t) :
    p.okImpl.Within t := by
  refine ⟨fun f v => ?_, fun f v w => ?_⟩
  · show (match p.un f v with | .ok w => w | .error _ => f.apply v) = f.apply v ∨ _
    cases hu : p.un f v with
    | ok w => exact h.1 f v w hu
    | error _ => exact .inl rfl
  · show (match p.bin f v w with | .ok x => x | .error _ => f.apply v w) = f.apply v w ∨ _
    cases hb : p.bin f v w with
    | ok x => exact h.2 f v w x hb
    | error _ => exact .inl rfl

omit [Boxes.Ambient] in
theorem raiseIf_ok {k : Option Issue} {v w : Value} (h : raiseIf k v = .ok w) : w = v := by
  unfold raiseIf at h
  split at h
  · split at h <;> simp_all
  · simp_all

/-! ## `okImpl` computes the engine's run where nothing raises -/

/-- Where `p` does not raise on `e`, `okImplOr` gives its value (as `impl` does,
`Expr.evalI_of_evalP`), whatever its error side. -/
theorem Expr.evalOkOr_of_evalP {p : Profile} {I : Impl} :
    ∀ {e : Expr} {row : Row} {v : Value}, e.evalP p row = .ok v → e.eval row (p.okImplOr I) = v
  | .lit _, _, _, h | .field _, _, _, h => by
    simp only [Expr.evalP, Except.ok.injEq] at h; subst h; rfl
  | .un f a, row, v, h => by
    cases ha : a.evalP p row with
    | error k => simp [Expr.evalP, ha, bind, Except.bind] at h
    | ok x =>
      simp only [Expr.evalP, ha, bind, Except.bind] at h
      simp only [Expr.eval]; rw [evalOkOr_of_evalP ha]
      simp only [Profile.okImplOr, h]
  | .bin f a b, row, v, h => by
    cases ha : a.evalP p row with
    | error k => simp [Expr.evalP, ha, bind, Except.bind] at h
    | ok x =>
      cases hb : b.evalP p row with
      | error k => simp [Expr.evalP, ha, hb, bind, Except.bind] at h
      | ok y =>
        simp only [Expr.evalP, ha, hb, bind, Except.bind] at h
        simp only [Expr.eval]; rw [evalOkOr_of_evalP ha, evalOkOr_of_evalP hb]
        simp only [Profile.okImplOr, h]
  | .ifThen c t e, row, v, h => by
    cases hc : c.evalP p row with
    | error k => simp [Expr.evalP, hc, bind, Except.bind] at h
    | ok x =>
      simp only [Expr.evalP, hc, bind, Except.bind] at h
      simp only [Expr.eval, evalOkOr_of_evalP hc]
      split
      · rename_i hx; simp only [hx, ↓reduceIte] at h; exact evalOkOr_of_evalP h
      · rename_i hx
        simp only [hx, Bool.false_eq_true, ↓reduceIte] at h; exact evalOkOr_of_evalP h
  | .hof f l b, row, v, h => by
    cases hl : l.evalP p row with
    | error k => simp [Expr.evalP, hl, bind, Except.bind] at h
    | ok w =>
      simp only [Expr.evalP, hl, bind, Except.bind, HoFn.applyP] at h
      split at h
      · cases h
      · rename_i hn
        simp only [Except.ok.injEq] at h; subst h
        simp only [Expr.eval, evalOkOr_of_evalP hl]
        refine HoFn.apply_congr f _ fun x hx => ?_
        have := (List.findSome?_eq_none_iff.mp hn) x hx
        cases hb : b.evalP p (x :: row) with
        | error k => simp [hb, Outcome.err?] at this
        | ok y => rw [evalOkOr_of_evalP hb]; rfl

/-- Where `p` does not raise on `e`, `okImpl` gives its value. -/
theorem Expr.evalOk_of_evalP {p : Profile} {e : Expr} {row : Row} {v : Value}
    (h : e.evalP p row = .ok v) : e.eval row p.okImpl = v :=
  Expr.evalOkOr_of_evalP h

theorem hasMatch_congr {I J : Impl} {on : Expr} {x : Row} :
    ∀ {ys : Relation}, (∀ y ∈ ys, on.eval (x ++ y) I = on.eval (x ++ y) J) →
      hasMatch on ys x I = hasMatch on ys x J
  | [], _ => rfl
  | y :: ys, h => by
    have ih := hasMatch_congr (ys := ys) fun z hz => h z (by simp [hz])
    simp only [hasMatch, List.any_cons] at ih ⊢
    rw [h y (by simp), ih]

theorem leftJoinRow_congr {I J : Impl} {on : Expr} {n : Nat} {ys : Relation} {x : Row}
    (h : ∀ y ∈ ys, on.eval (x ++ y) I = on.eval (x ++ y) J) :
    leftJoinRow on n ys x I = leftJoinRow on n ys x J := by
  have : ((ys.map (x ++ ·)).filter fun row => (on.eval row I).isTrue) =
      (ys.map (x ++ ·)).filter fun row => (on.eval row J).isTrue :=
    List.filter_congr fun row hr => by
      obtain ⟨y, hy, rfl⟩ := List.mem_map.mp hr
      rw [h y hy]
  simp only [leftJoinRow, this]

/-- `aggregateEval` under two functions that agree on every expression it
evaluates. -/
theorem aggregateEval_congr {I J : Impl} {gs : List Expr} {ms : List Measure} {rows : Relation}
    (h : ∀ row ∈ rows, ∀ e ∈ gs ++ ms.flatMap Measure.exprs, e.eval row I = e.eval row J) :
    aggregateEval gs ms rows I = aggregateEval gs ms rows J := by
  have hk : ∀ row ∈ rows, groupKey gs row I = groupKey gs row J := fun row hr =>
    List.map_congr_left fun g hg => h row hr g (List.mem_append_left _ hg)
  have hin : ∀ m ∈ ms, ∀ sub : Relation, (∀ row ∈ sub, row ∈ rows) →
      m.inputs sub I = m.inputs sub J := by
    intro m hm sub hsub
    have he : ∀ row ∈ sub, ∀ e ∈ m.exprs, e.eval row I = e.eval row J := fun row hr e he =>
      h row (hsub row hr) e (List.mem_append_right _ (List.mem_flatMap.mpr ⟨m, hm, he⟩))
    have hkept : m.kept sub I = m.kept sub J := by
      cases hc : m.filter with
      | none => simp only [Measure.kept, hc]
      | some c =>
        simp only [Measure.kept, hc]
        exact List.filter_congr fun row hr => by
          rw [he row hr c (by simp [Measure.exprs, hc])]
    have hsub' : ∀ row ∈ m.kept sub J, row ∈ sub := fun row hr => by
      unfold Measure.kept at hr; split at hr
      · exact hr
      · exact (List.mem_filter.mp hr).1
    simp only [Measure.inputs, hkept]
    rw [List.map_congr_left fun row hr =>
      (show m.arg.eval row I = m.arg.eval row J from he row (hsub' row hr) m.arg (by simp [Measure.exprs]))]
  have hm : ∀ m ∈ ms, ∀ sub : Relation, (∀ row ∈ sub, row ∈ rows) →
      m.eval sub I = m.eval sub J := by
    intro m hm sub hsub
    cases hf : m.fn
    all_goals simp only [Measure.eval, hf]
    case collect => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    case pick => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    case concat => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    case mode => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    all_goals rw [hin m hm sub hsub]
  unfold aggregateEval
  split
  · exact congrArg (fun x => [x]) (List.map_congr_left fun m hmm => hm m hmm rows fun _ h => h)
  · rw [List.map_congr_left hk]
    refine List.map_congr_left fun k _ => ?_
    have hf : groupRows gs rows k I = groupRows gs rows k J :=
      List.filter_congr fun row hr => by rw [hk row hr]
    rw [hf]
    exact congrArg (k ++ ·) (List.map_congr_left fun m hmm =>
      hm m hmm _ fun _ hr => (List.mem_filter.mp hr).1)

/-- `Rel.eval_congr_ok` where `I` gives the profile's values only on the plan's
own expressions (`Q`), as for an engine's functions that differ from its
profile at calls no lowered plan makes (`Polars.impl`). -/
theorem Rel.eval_congr_ok_on {p : Profile} {I : Impl} {Q : Expr → Prop}
    (hI : ∀ {e : Expr} {row : Row} {v : Value}, Q e → e.evalP p row = .ok v → e.eval row I = v)
    {cat : Catalog} : ∀ {r : Rel}, (∀ e ∈ r.mappedExprs, Q e) → ¬r.Raises p cat →
      r.eval cat I = r.eval cat p.impl
  | .read _, _, _ | .values _ _, _, _ => rfl
  | .filter r c, hQ, h => by
    simp only [Raises, not_or, not_exists, not_and] at h
    have ih := eval_congr_ok_on hI (r := r) (fun e he => hQ e (List.mem_cons_of_mem _ he)) h.1
    simp only [eval, ih]
    exact List.filter_congr fun row hr => by
      obtain ⟨v, hv⟩ := Expr.ok_of_not_raises (h.2 row hr)
      rw [hI (hQ c (List.mem_cons_self ..)) hv, Expr.evalI_of_evalP hv]
  | .project r es, hQ, h => by
    simp only [Raises, not_or, not_exists, not_and] at h
    have ih := eval_congr_ok_on hI (r := r) (fun e he => hQ e (List.mem_append_right _ he)) h.1
    simp only [eval, ih]
    exact List.map_congr_left fun row hr => congrArg (row ++ ·) (List.map_congr_left fun e he => by
      obtain ⟨v, hv⟩ := Expr.ok_of_not_raises (h.2 row hr e he)
      rw [hI (hQ e (List.mem_append_left _ he)) hv, Expr.evalI_of_evalP hv])
  | .emit r _, hQ, h | .orderBy r _, hQ, h | .distinct r, hQ, h | .unnest r _, hQ, h
  | .window r _ _ _, hQ, h => by
    simp only [Raises] at h
    simp only [eval, eval_congr_ok_on hI (r := r) (fun e he => hQ e he) h]
  | .fetch r _ cnt, hQ, h => by
    simp only [Raises] at h
    have ih := eval_congr_ok_on hI (r := r) (fun e he => hQ e he) h
    cases cnt <;> simp only [eval, ih]
  | .cross a b, hQ, h | .unionAll a b, hQ, h => by
    simp only [Raises, not_or] at h
    simp only [eval, eval_congr_ok_on hI (r := a) (fun e he => hQ e (List.mem_append_left _ he)) h.1,
      eval_congr_ok_on hI (r := b) (fun e he => hQ e (List.mem_append_right _ he)) h.2]
  | .join a b .inner on, hQ, h => by
    simp only [Raises, not_or, not_exists, not_and] at h
    have iha := eval_congr_ok_on hI (r := a)
      (fun e he => hQ e (List.mem_cons_of_mem _ (List.mem_append_left _ he))) h.1
    have ihb := eval_congr_ok_on hI (r := b)
      (fun e he => hQ e (List.mem_cons_of_mem _ (List.mem_append_right _ he))) h.2.1
    simp only [eval, iha, ihb]
    exact List.filter_congr fun row hr => by
      obtain ⟨x, hx', y, hy, rfl⟩ := mem_crossRows.mp hr
      obtain ⟨v, hv⟩ := Expr.ok_of_not_raises (h.2.2 x hx' y hy)
      rw [hI (hQ on (List.mem_cons_self ..)) hv, Expr.evalI_of_evalP hv]
  | .join a b .left on, hQ, h => by
    simp only [Raises, not_or, not_exists, not_and] at h
    have iha := eval_congr_ok_on hI (r := a)
      (fun e he => hQ e (List.mem_cons_of_mem _ (List.mem_append_left _ he))) h.1
    have ihb := eval_congr_ok_on hI (r := b)
      (fun e he => hQ e (List.mem_cons_of_mem _ (List.mem_append_right _ he))) h.2.1
    simp only [eval, iha, ihb]
    exact flatMap_congr fun x hx' => leftJoinRow_congr fun y hy => by
      obtain ⟨v, hv⟩ := Expr.ok_of_not_raises (h.2.2 x hx' y hy)
      rw [hI (hQ on (List.mem_cons_self ..)) hv, Expr.evalI_of_evalP hv]
  | .semi a b _ on, hQ, h => by
    simp only [Raises, not_or, not_exists, not_and] at h
    have iha := eval_congr_ok_on hI (r := a)
      (fun e he => hQ e (List.mem_cons_of_mem _ (List.mem_append_left _ he))) h.1
    have ihb := eval_congr_ok_on hI (r := b)
      (fun e he => hQ e (List.mem_cons_of_mem _ (List.mem_append_right _ he))) h.2.1
    simp only [eval, iha, ihb]
    exact List.filter_congr fun x hx' => by
      rw [hasMatch_congr fun y hy => by
        obtain ⟨v, hv⟩ := Expr.ok_of_not_raises (h.2.2 x hx' y hy)
        exact (hI (hQ on (List.mem_cons_self ..)) hv).trans (Expr.evalI_of_evalP hv).symm]
  | .aggregate r gs ms, hQ, h => by
    simp only [Raises, not_or, not_exists, not_and] at h
    have ih := eval_congr_ok_on hI (r := r) (fun e he => hQ e (List.mem_append_right _ he)) h.1
    simp only [eval, ih]
    exact aggregateEval_congr fun row hr e he => by
      obtain ⟨v, hv⟩ := Expr.ok_of_not_raises (h.2 row hr e he)
      rw [hI (hQ e (List.mem_append_left _ he)) hv, Expr.evalI_of_evalP hv]

/-- **A plan that does not raise computes the same rows with any functions
that agree with `p` where it does not raise.** `Rel.Raises` names the calls
whose value `Rel.eval` uses: a `CASE` evaluates only the branch it takes
(`Expr.evalP`), so a discarded branch's call need not agree. -/
theorem Rel.eval_congr_ok {p : Profile} {I : Impl}
    (hI : ∀ {e : Expr} {row : Row} {v : Value}, e.evalP p row = .ok v → e.eval row I = v)
    {cat : Catalog} {r : Rel} (h : ¬r.Raises p cat) : r.eval cat I = r.eval cat p.impl :=
  Rel.eval_congr_ok_on (Q := fun _ => True) (fun _ hv => hI hv) (fun _ _ => trivial) h

/-- **`okImpl` is the engine's run where nothing raises** (#900): on a plan
that does not raise under `p` (no call whose value `Rel.eval` uses raises,
`Rel.Raises`), `p.okImpl` and `p.impl` give the same rows. -/
theorem Rel.eval_okImpl {p : Profile} {cat : Catalog} {r : Rel} (h : ¬r.Raises p cat) :
    r.eval cat p.okImpl = r.eval cat p.impl :=
  Rel.eval_congr_ok Expr.evalOk_of_evalP h

/-! ## The Engine object -/

/-- **An engine**: its profile, option table and observation rows, its
translation (`none` where it refuses the plan), the functions its run
computes, and the proof that the table allows them. -/
structure Engine where
  name : String
  profile : Profile
  table : ProfileTable
  obs : ObsTable
  lower : Rel → Option Rel
  impl : Impl
  within : impl.Within table

/-- What `E` may return for `r`: the table's choices, with `E`'s functions. -/
def Rel.AllowedE (E : Engine) (cat : Catalog) (r : Rel) (out : Relation) : Prop :=
  r.AllowedI E.table E.impl cat out

theorem Rel.AllowedE.allowedP {E : Engine} {cat : Catalog} {r : Rel} {out : Relation}
    (h : r.AllowedE E cat out) : r.AllowedP E.table cat out :=
  ⟨E.impl, E.within, h⟩

/-- The reference. -/
def Engine.reference : Engine where
  name := "reference"
  profile := Profile.reference
  table := Profile.reference.table
  obs := Profile.reference.obs
  lower := some
  impl := Impl.lean
  within := Impl.lean_within _

/-! ## The rows a plan relies on -/

/-- The observation rows of `E` at the options `r` reads. -/
def Engine.rowsUsed (E : Engine) (r : Rel) : List ObsRow :=
  r.reads.filterMap fun (g, o, _) => E.obs.row? g o

/-- Is the evidence a Lean theorem? -/
def Evidence.isProved : Evidence → Bool
  | .proved _ _ => true
  | _ => false

/-- **The certificate of a plan on `E`**: every option the plan reads has
an observation row of `E` (an uncharacterized option has none, and leaves the
certificate unprovable), and that row is proved, or `tested` holds of it.
`tested` is the trusted layer's claim (D16), never asserted inside the core:
the certificate lists exactly the tested rows a result rests on. -/
def Engine.Refines (E : Engine) (r : Rel) (tested : ObsRow → Prop) : Prop :=
  ∀ rd ∈ r.reads, ∃ row, E.obs.row? rd.1 rd.2.1 = some row ∧
    (row.evidence.isProved = true ∨ tested row)

theorem Engine.Refines.rowsUsed {E : Engine} {r : Rel} {tested : ObsRow → Prop}
    (h : E.Refines r tested) : ∀ row ∈ E.rowsUsed r, row.evidence.isProved = true ∨ tested row := by
  intro row hr
  obtain ⟨⟨g, o, ps⟩, hrd, hrow⟩ := List.mem_filterMap.1 hr
  obtain ⟨row', h1, h2⟩ := h _ hrd
  simp only at h1 hrow
  rw [h1] at hrow; cases hrow; exact h2

/-- The rows of `E` a plan may rely on whose evidence is not a theorem. -/
def Engine.testedRows (E : Engine) : List ObsRow :=
  E.obs.filterMap fun (_, _, row) => if row.evidence.isProved then none else some row

end Substrait
