import Sverify.Analysis.Safety
import Sverify.Analysis.Contracts.Approx

/-!
# Issues over an engine's approximate choices (#2539 C1b)

`Rel.mayIssuesA … true` lists every issue an engine under an approximate table `t`
(`ProfileTable.Approx`) may raise on a plan (`Rel.HasIssueAllI`), as
`Rel.mayIssues_sound_all` does for every order the reference allows. An expression raises
where the reference's function does, on the engine's rows. A `SUM` of integers or
decimals wraps as the reference's does (`t` does not interpret it). A statistic's domain
issue reads its inputs. An aggregate's `±∞` is any value `t` allows it
(`Measure.MakesInfI`): an approximate double `SUM` may overflow where the correctly
rounded one does not, and a sliding window sum may give anything (`Measure.MakesInfW`).
With `approx := false`, `Rel.mayIssuesA` is `Rel.mayIssues`.
-/

namespace Substrait

variable [Boxes.Ambient]

/-- An aggregate of finite values that `t` lets give `±∞`. -/
def Measure.MakesInfI (t : ProfileTable) (m : Measure) (grp : Relation) : Prop :=
  m.fn.infAgg = true ∧ (m.inputs grp).all finiteValue = true ∧
    ∃ v, m.AllowedP t Impl.lean grp v ∧ v.isInf = true

/-- A window aggregate of a frame's finite values that `t` lets give `±∞`, a sliding sum
included (`SlidingSum`, which the model leaves any value). -/
def Measure.MakesInfW (t : ProfileTable) (m : Measure) (frame : Relation) : Prop :=
  m.fn.infAgg = true ∧ (m.inputs frame).all finiteValue = true ∧
    ∃ v, (m.AllowedP t Impl.lean frame v ∨ SlidingSum t m) ∧ v.isInf = true

omit [Boxes.Ambient] in
/-- A value `r` describes that is `±∞` makes an aggregate that may overflow. -/
theorem Measure.mayInf_of_mem {m : Measure} {r : AVal} {v : Value} (hf : m.fn.infAgg = true)
    (hr : r.Mem v) (hinf : v.isInf = true) : m.mayInf r = true := by
  simp only [Value.isInf_iff] at hinf
  simp only [Measure.mayInf, hf, Bool.true_and, Bool.or_eq_true]
  rcases hinf with h | h <;> rw [h] at hr <;> have := AVal.has_of_mem hr <;>
    rw [NumKind.norm_float] at this
  · rw [FloatCode.canon_posInf] at this; exact .inl this
  · rw [FloatCode.canon_negInf] at this; exact .inr this

theorem Rel.le_sumRows_ofI {t : ProfileTable} {cat : Catalog} {r : Rel} {i : Relation} {n : Nat}
    (hi : r.AllowedI t Impl.lean cat i) (hlt : i.length < 2 ^ 63) (hn : n ≤ i.length) :
    n ≤ r.sumRows := by
  have h63 : (2 : Nat) ^ 63 = 9223372036854775808 := rfl
  rw [h63] at hlt
  unfold Rel.sumRows
  rw [h63]
  cases hm : r.maxRows with
  | none => simp only [Option.getD_none, Nat.le_min]; omega
  | some k =>
    have := Rel.maxRows_sound_allI (cat := cat) hm hi
    simp only [Option.getD_some, Nat.le_min]; omega

/-! ## Views -/

/-- The rows a subexpression reading the columns `cols` of `r` may run on:
below `r`'s crosses and joins, the rows of the inputs it reads, in any order
the reference allows, the other inputs' columns NULL. -/
def Rel.ViewAllowedI (t : ProfileTable) (cat : Catalog) (cols : List Nat) : Rel → Relation → Prop
  | .cross a b, out | .join a b _ _, out =>
    let n := a.arity cat
    if cols.all (· < n) then
      ∃ x, a.ViewAllowedI t cat cols x ∧ out = x.map (· ++ List.replicate (b.arity cat) .null)
    else if cols.all (n ≤ ·) then
      ∃ y, b.ViewAllowedI t cat (cols.map (· - n)) y ∧ out = y.map (List.replicate n .null ++ ·)
    else
      ∃ x y, a.ViewAllowedI t cat (cols.filter (· < n)) x ∧
        b.ViewAllowedI t cat ((cols.filter (n ≤ ·)).map (· - n)) y ∧ out = crossRows x y
  | r, out => r.AllowedI t Impl.lean cat out

/-- The abstract values of `Rel.ViewAllowed`'s rows: the inputs' own, a padded
input's anything. -/
def Rel.viewEnvA (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (approx : Bool) (cols : List Nat) : Rel → List AVal
  | .cross a b | .join a b _ _ =>
    let n := a.arity cat
    if cols.all (· < n) then
      a.viewEnvA cat A F T approx cols ++ List.replicate (b.arity cat) AVal.top
    else if cols.all (n ≤ ·) then
      List.replicate n AVal.top ++ b.viewEnvA cat A F T approx (cols.map (· - n))
    else
      a.viewEnvA cat A F T approx (cols.filter (· < n)) ++
        b.viewEnvA cat A F T approx ((cols.filter (n ≤ ·)).map (· - n))
  | r => r.aeval cat A F T true approx

theorem Rel.viewEnvA_length {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
    {T : WindowKeys} {approx : Bool} (r : Rel) :
    ∀ {cols : List Nat}, r.WF cat → (r.viewEnvA cat A F T approx cols).length = r.arity cat := by
  induction r with
  | cross a b iha ihb =>
    intro cols hwf
    simp only [viewEnvA, arity]
    split
    · simp [iha hwf.1]
    · split
      · simp [ihb hwf.2]
      · simp [iha hwf.1, ihb hwf.2]
  | join a b ty on iha ihb =>
    intro cols hwf
    have ha : a.WF cat := by cases ty <;> exact hwf.1
    have hb : b.WF cat := by cases ty <;> exact hwf.2.1
    cases ty <;> simp only [viewEnvA, arity] <;> split <;> (try split) <;>
      simp [iha ha, ihb hb]
  | _ => intro cols hwf; simp only [viewEnvA]; exact aeval_length hwf

/-- **The views are described soundly**: each row of `Rel.ViewAllowed` has
`r`'s arity and meets `Rel.viewEnv` and `Rel.viewFacts`. -/
theorem Rel.view_soundI {t : ProfileTable} (hap : t.Approx) {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys} (hT : T.SoundAllI t cat) :
    ∀ (r : Rel) {cols : List Nat} {out : Relation}, r.WF cat → r.SmallAllI t cat →
      r.ViewAllowedI t cat cols out → ∀ row ∈ out, row.length = r.arity cat ∧
        EnvMem (r.viewEnvA cat A F T true cols) row ∧ FactsHold (r.viewFacts cat F T cols) row := by
  intro r
  induction r with
  | cross a b iha ihb =>
    intro cols out hwf hsm h row hr
    exact pair hwf.1 hwf.2 hsm.1 hsm.2 (fun h => iha hwf.1 hsm.1 h) (fun h => ihb hwf.2 hsm.2 h)
      h row hr
  | join a b ty on iha ihb =>
    intro cols out hwf hsm h row hr
    have ha : a.WF cat := by cases ty <;> exact hwf.1
    have hb : b.WF cat := by cases ty <;> exact hwf.2.1
    have := pair ha hb hsm.1 hsm.2 (fun h => iha ha hsm.1 h) (fun h => ihb hb hsm.2 h) h row hr
    cases ty <;> exact this
  | _ =>
    intro cols out hwf hsm h row hr
    simp only [ViewAllowedI, viewEnvA, viewFacts] at h ⊢
    exact ⟨Rel.AllowedI.arity hcat hwf h row hr,
      aeval_sound_approx hap hcat hA hF hT (sz := true) hwf (fun _ => hsm) h row hr,
      facts_sound_allI hap hcat hF hT hwf h row hr⟩
where
  /-- A cross or join, from its inputs' views. -/
  pair {a b : Rel} {cols : List Nat} {out : Relation} (ha : a.WF cat) (hb : b.WF cat)
      (hsa : a.SmallAllI t cat) (hsb : b.SmallAllI t cat)
      (iha : ∀ {cols out}, a.ViewAllowedI t cat cols out → ∀ row ∈ out, row.length = a.arity cat ∧
        EnvMem (a.viewEnvA cat A F T true cols) row ∧ FactsHold (a.viewFacts cat F T cols) row)
      (ihb : ∀ {cols out}, b.ViewAllowedI t cat cols out → ∀ row ∈ out, row.length = b.arity cat ∧
        EnvMem (b.viewEnvA cat A F T true cols) row ∧ FactsHold (b.viewFacts cat F T cols) row)
      (h : (Rel.cross a b).ViewAllowedI t cat cols out) :
      ∀ row ∈ out, row.length = (Rel.cross a b).arity cat ∧
        EnvMem ((Rel.cross a b).viewEnvA cat A F T true cols) row ∧
        FactsHold ((Rel.cross a b).viewFacts cat F T cols) row := by
    intro row hr
    simp only [ViewAllowedI, viewEnvA, viewFacts, arity] at h ⊢
    split at h
    · rename_i hc
      simp only [hc, ↓reduceIte]
      obtain ⟨x, hx, rfl⟩ := h
      obtain ⟨u, hu, rfl⟩ := List.mem_map.mp hr
      obtain ⟨hl, he, hf⟩ := iha hx u hu
      refine ⟨by simp [hl], he.append (EnvMem.replicate _ _) (by rw [viewEnvA_length a ha, hl]),
        hf.prefix fun i hi => getD_append_left' (hl ▸ hi)⟩
    · rename_i hc
      simp only [hc, Bool.false_eq_true, ↓reduceIte]
      split at h
      · rename_i hc'
        simp only [hc', ↓reduceIte]
        obtain ⟨y, hy, rfl⟩ := h
        obtain ⟨v, hv, rfl⟩ := List.mem_map.mp hr
        obtain ⟨hl, he, hf⟩ := ihb hy v hv
        refine ⟨by simp [hl], (EnvMem.replicate _ _).append he (by simp),
          hf.shift fun i => ?_⟩
        have := getD_append_right' (x := List.replicate (a.arity cat) Value.null) (y := v) i
        simpa using this
      · rename_i hc'
        simp only [hc', Bool.false_eq_true, ↓reduceIte]
        obtain ⟨x, y, hx, hy, rfl⟩ := h
        obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp hr
        obtain ⟨hlu, heu, hfu⟩ := iha hx u hu
        obtain ⟨hlv, hev, hfv⟩ := ihb hy v hv
        refine ⟨by simp [hlu, hlv], heu.append hev (by rw [viewEnvA_length a ha, hlu]),
          (hfu.prefix fun i hi => getD_append_left' (hlu ▸ hi)).append
            (hfv.shift fun i => hlu ▸ getD_append_right' i)⟩

/-- `e`, or a subexpression it always evaluates (`Expr.eager`: all but a
`CASE`'s branches and a lambda's body, as in `Expr.issues`), raises on a row of
a view of `r`. A `CASE` counts as a whole, so its guard still protects its
branches. -/
def Rel.ViewIssueI (t : ProfileTable) (cat : Catalog) (r : Rel) (e : Expr) (p : Issue × Expr) : Prop :=
  ∃ d ∈ e :: e.eager, ∃ out, r.ViewAllowedI t cat d.cols out ∧ ∃ row ∈ out, p ∈ d.issues row

/-- The issues of `e`'s eager subexpressions on the views of a cross or a
join `r`; elsewhere a view is `r` itself, whose issues the expression's own
pass reports (`Expr.issues_eager`). -/
def Rel.viewIssuesA (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (approx : Bool) (r : Rel) (e : Expr) : List (Issue × Expr) :=
  if r.isPair then
    (e :: e.eager).flatMap fun d =>
      d.mayIssues (r.viewEnvA cat A F T approx d.cols) (r.viewFacts cat F T d.cols)
  else []

/-- A view issue is among `Rel.viewIssues`, or one of `e`'s own on a row of `r`. -/
theorem Rel.viewIssuesA_sound {t : ProfileTable} (hap : t.Approx) {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys} (hT : T.SoundAllI t cat)
    {r : Rel} {e : Expr} {p : Issue × Expr} (hwf : r.WF cat) (hsm : r.SmallAllI t cat)
    (h : r.ViewIssueI t cat e p) :
    p ∈ r.viewIssuesA cat A F T true e ∨ ∃ out, r.AllowedI t Impl.lean cat out ∧ ∃ row ∈ out, p ∈ e.issues row := by
  obtain ⟨d, hd, out, hv, row, hrow, hp⟩ := h
  cases hpair : r.isPair
  · have he : p ∈ e.issues row := by
      rcases List.mem_cons.mp hd with rfl | hd
      · exact hp
      · exact Expr.issues_eager hd hp
    refine .inr ⟨out, ?_, row, hrow, he⟩
    cases r <;> simp_all [Rel.isPair, Rel.ViewAllowedI]
  · obtain ⟨-, he, hf⟩ := Rel.view_soundI hap hcat hA hF hT r hwf hsm hv row hrow
    simp only [Rel.viewIssuesA, hpair, ↓reduceIte, List.mem_flatMap]
    exact .inl ⟨d, hd, Expr.mayIssues_sound he hf (by simp [KsHold]) d p hp⟩

/-! ## Issues -/

/-- `Rel.mayIssues` with the measures' descriptions under `approx` (`Measure.absA`): the
issues the analysis cannot rule out on an engine's approximate results. -/
def Rel.mayIssuesA (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (approx : Bool) :
    Bool → Rel → List (Issue × Expr)
  | _, .read _ | _, .values _ _ => []
  | _, .filter r c =>
    r.mayIssuesA cat A F T approx true ++ c.mayIssues ((r.loose cat).aeval cat A F T true approx) ((r.loose cat).facts cat F T) ++
      (r.loose cat).viewIssuesA cat A F T approx c
  | u, .project r es =>
    let s := if u then r.loose cat else r
    r.mayIssuesA cat A F T approx u ++ es.flatMap (·.mayIssues (s.aeval cat A F T true approx) (s.facts cat F T)) ++
      (if u then es.flatMap ((r.loose cat).viewIssuesA cat A F T approx) else [])
  | u, .emit r _ | u, .fetch r _ _ | u, .orderBy r _ | u, .distinct r
  | u, .unnest r _ => r.mayIssuesA cat A F T approx u
  | u, .window r _ _ fns => r.mayIssuesA cat A F T approx u ++
      (WinFn.aggs fns).filterMap (fun m =>
        if m.fn = .sum ∧
          m.sumFits (·.absD (r.aeval cat A F T true approx) (r.facts cat F T)) (some r.sumRows) = false
        then some (.sumWraps, m.arg) else none) ++
      (WinFn.aggs fns).filterMap (fun m =>
        if m.mayNan (·.absD (r.aeval cat A F T true approx) (r.facts cat F T))
        then some (.domain, m.arg) else none) ++
      (WinFn.aggs fns).filterMap fun m =>
        if m.mayInf (if approx && (m.fn == .fsum || m.fn == .avg) then AVal.top
          else m.absA (r.aeval cat A F T true approx) (r.facts cat F T) false (some r.sumRows) approx)
        then some (.infinite, m.arg) else none
  | u, .cross a b | u, .unionAll a b => a.mayIssuesA cat A F T approx u ++ b.mayIssuesA cat A F T approx u
  | _, .join a b _ on | _, .semi a b _ on =>
    let ab := Rel.cross (a.loose cat) (b.loose cat)
    a.mayIssuesA cat A F T approx true ++ b.mayIssuesA cat A F T approx true ++
      on.mayIssues (ab.aeval cat A F T true approx) (ab.facts cat F T) ++ ab.viewIssuesA cat A F T approx on
  -- A sum may leave its type unless the input's rows and the argument bound it.
  | u, .aggregate r gs ms =>
    let s := if u then r.loose cat else r
    r.mayIssuesA cat A F T approx u ++
      (gs ++ ms.flatMap Measure.exprs).flatMap (·.mayIssues (s.aeval cat A F T true approx) (s.facts cat F T)) ++
      ms.filterMap (fun m =>
        if m.fn = .sum ∧
          m.sumFits (·.absD (r.aeval cat A F T true approx) (r.facts cat F T)) (some r.sumRows) = false
        then some (.sumWraps, m.arg) else none) ++
      ms.filterMap (fun m =>
        if m.mayNan (·.absD (r.aeval cat A F T true approx) (r.facts cat F T))
        then some (.domain, m.arg) else none) ++
      ms.filterMap (fun m =>
        if m.mayInf (m.absA (r.aeval cat A F T true approx) (r.facts cat F T) false (some r.sumRows) approx)
        then some (.infinite, m.arg) else none) ++
      (if u then (gs ++ ms.flatMap Measure.exprs).flatMap ((r.loose cat).viewIssuesA cat A F T approx) else [])

/-- **Where issues happen, on every order**: `Rel.HasIssue` with each input's
rows from any result `t` allows for it, and an aggregate's `±∞` from any value `t` allows
it (`Measure.MakesInfI`, `Measure.MakesInfW`). -/
def Rel.HasIssueAllI (t : ProfileTable) (cat : Catalog) : Bool → Rel → Issue × Expr → Prop
  | _, .read _, _ | _, .values _ _, _ => False
  | _, .filter r c, p => r.HasIssueAllI t cat true p ∨
      (∃ i, (r.loose cat).AllowedI t Impl.lean cat i ∧ ∃ row ∈ i, p ∈ c.issues row) ∨ (r.loose cat).ViewIssueI t cat c p
  | u, .project r es, p => r.HasIssueAllI t cat u p ∨
      (∃ i, (if u then r.loose cat else r).AllowedI t Impl.lean cat i ∧ ∃ row ∈ i, ∃ e ∈ es, p ∈ e.issues row) ∨
      (u = true ∧ ∃ e ∈ es, (r.loose cat).ViewIssueI t cat e p)
  | u, .emit r _, p | u, .fetch r _ _, p | u, .orderBy r _, p
  | u, .distinct r, p | u, .unnest r _, p => r.HasIssueAllI t cat u p
  | u, .window r _ _ fns, p => r.HasIssueAllI t cat u p ∨ ∃ i, r.AllowedI t Impl.lean cat i ∧
      ((∃ m ∈ WinFn.aggs fns, m.fn = .sum ∧ p = (.sumWraps, m.arg) ∧
        ∃ frame : Relation, (∀ y ∈ frame, y ∈ i) ∧ frame.length ≤ i.length ∧
          m.sumOk (intSum (m.inputs frame)) = false) ∨
      (∃ m ∈ WinFn.aggs fns, p = (.domain, m.arg) ∧
        ∃ frame : Relation, (∀ y ∈ frame, y ∈ i) ∧ m.fn.makesNan (m.inputs frame) = true) ∨
      ∃ m ∈ WinFn.aggs fns, p = (.infinite, m.arg) ∧
        ∃ frame : Relation, (∀ y ∈ frame, y ∈ i) ∧ frame.length ≤ i.length ∧
          m.MakesInfW t frame)
  | u, .cross a b, p | u, .unionAll a b, p => a.HasIssueAllI t cat u p ∨ b.HasIssueAllI t cat u p
  | _, .join a b _ on, p | _, .semi a b _ on, p =>
      a.HasIssueAllI t cat true p ∨ b.HasIssueAllI t cat true p ∨
      (∃ xs, (a.loose cat).AllowedI t Impl.lean cat xs ∧ ∃ ys, (b.loose cat).AllowedI t Impl.lean cat ys ∧
        ∃ x ∈ xs, ∃ y ∈ ys, p ∈ on.issues (x ++ y)) ∨
      (Rel.cross (a.loose cat) (b.loose cat)).ViewIssueI t cat on p
  | u, .aggregate r gs ms, p => r.HasIssueAllI t cat u p ∨
      (∃ i, (if u then r.loose cat else r).AllowedI t Impl.lean cat i ∧ ∃ row ∈ i,
        ∃ e ∈ gs ++ ms.flatMap Measure.exprs, p ∈ e.issues row) ∨
      (∃ i, r.AllowedI t Impl.lean cat i ∧
        ((∃ m ∈ ms, m.fn = .sum ∧ p = (.sumWraps, m.arg) ∧
          ∃ grp ∈ aggGroups gs i, m.sumOk (intSum (m.inputs grp)) = false) ∨
        (∃ m ∈ ms, p = (.domain, m.arg) ∧
          ∃ grp ∈ aggGroups gs i, m.fn.makesNan (m.inputs grp) = true) ∨
        ∃ m ∈ ms, p = (.infinite, m.arg) ∧
          ∃ grp ∈ aggGroups gs i, m.MakesInfI t grp)) ∨
      (u = true ∧ ∃ e ∈ gs ++ ms.flatMap Measure.exprs, (r.loose cat).ViewIssueI t cat e p)

/-- `Rel.loose` keeps every window as it is, so it keeps the size hypothesis
on every order. -/
theorem Rel.SmallAllI.loose {cat : Catalog} : ∀ {r : Rel}, r.SmallAllI t cat → (r.loose cat).SmallAllI t cat
  | .read _, h | .values _ _, h => h
  | .filter r _, h | .orderBy r _, h | .distinct r, h => Rel.SmallAllI.loose (r := r) h
  | .project r _, h | .emit r _, h => Rel.SmallAllI.loose (r := r) h
  | .cross a b, h | .unionAll a b, h =>
    ⟨Rel.SmallAllI.loose (r := a) h.1, Rel.SmallAllI.loose (r := b) h.2⟩
  | .join a b .inner _, h => ⟨Rel.SmallAllI.loose (r := a) h.1, Rel.SmallAllI.loose (r := b) h.2⟩
  | .join a b .left _, h =>
    ⟨Rel.SmallAllI.loose (r := a) h.1, Rel.SmallAllI.loose (r := b) h.2, trivial, h.2⟩
  | .semi a _ _ _, h => Rel.SmallAllI.loose (r := a) h.1
  | .fetch _ _ _, h | .window _ _ _ _, h | .aggregate _ _ _, h => h
  | .unnest r _, h => ⟨Rel.SmallAllI.loose (r := r) h, Rel.SmallAllI.loose (r := r) h⟩

theorem Rel.SmallAllI.ite {cat : Catalog} {r : Rel} (u : Bool) (h : r.SmallAllI t cat) :
    (if u then r.loose cat else r).SmallAllI t cat := by
  cases u
  · exact h
  · exact h.loose

/-- Join and semi-join conditions run on pairs of loose input rows, of any
orders. -/
theorem condIssue_sound_allI {t : ProfileTable} (hap : t.Approx) {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys} (hT : T.SoundAllI t cat)
    {a b : Rel} {on : Expr} {p : Issue × Expr} {xs ys : Relation} {x y : Row} (ha : a.WF cat)
    (hb : b.WF cat) (hsa : a.SmallAllI t cat) (hsb : b.SmallAllI t cat)
    (hxs : (a.loose cat).AllowedI t Impl.lean cat xs) (hys : (b.loose cat).AllowedI t Impl.lean cat ys)
    (hx : x ∈ xs) (hy : y ∈ ys) (hp : p ∈ on.issues (x ++ y)) :
    p ∈ on.mayIssues ((Rel.cross (a.loose cat) (b.loose cat)).aeval cat A F T true true)
      ((Rel.cross (a.loose cat) (b.loose cat)).facts cat F T) := by
  have hab : (Rel.cross (a.loose cat) (b.loose cat)).WF cat := ⟨Rel.loose_wf ha, Rel.loose_wf hb⟩
  have hc : (Rel.cross (a.loose cat) (b.loose cat)).AllowedI t Impl.lean cat (crossRows xs ys) :=
    ⟨xs, ys, hxs, hys, .refl _⟩
  have hrow : x ++ y ∈ crossRows xs ys := mem_crossRows.mpr ⟨x, hx, y, hy, rfl⟩
  exact Expr.mayIssues_sound
    (Rel.aeval_sound_approx hap hcat hA hF hT (sz := true) hab (fun _ => ⟨hsa.loose, hsb.loose⟩) hc _ hrow)
    (Rel.facts_sound_allI hap hcat hF hT hab hc _ hrow) (KsHold.nil _) on p hp

/-- **Soundness over an approximate table** (#2539 C1b): every issue that can happen on
any result an approximate table allows is among `Rel.mayIssuesA` with `approx := true`, for a
well-formed plan whose windows and aggregates read fewer rows than the size
hypothesis allows on every order (`Rel.SmallAll`). So an empty list proves
the plan runs without errors on every engine's order. -/
theorem Rel.mayIssuesA_sound {t : ProfileTable} (hap : t.Approx) {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) {T : WindowKeys} (hT : T.SoundAllI t cat) :
    ∀ {u : Bool} {r : Rel}, r.WF cat → r.SmallAllI t cat → ∀ p, r.HasIssueAllI t cat u p →
      p ∈ r.mayIssuesA cat A F T true u
  | _, .read _, _, _, _, h | _, .values _ _, _, _, _, h => h.elim
  | _, .filter r c, hwf, hsm, p, h => by
    simp only [HasIssueAllI] at h
    simp only [mayIssuesA, List.mem_append]
    have hl := loose_wf hwf.1
    have hsl := Rel.SmallAllI.loose (r := r) hsm
    have own : ∀ {i}, (r.loose cat).AllowedI t Impl.lean cat i → ∀ row ∈ i, p ∈ c.issues row →
        p ∈ c.mayIssues ((r.loose cat).aeval cat A F T true true) ((r.loose cat).facts cat F T) :=
      fun hi row hrow hp => Expr.mayIssues_sound
        (aeval_sound_approx hap hcat hA hF hT (sz := true) hl (fun _ => hsl) hi row hrow)
        (facts_sound_allI hap hcat hF hT hl hi row hrow) (KsHold.nil row) c p hp
    rcases h with h | ⟨i, hi, row, hrow, hp⟩ | hv
    · exact .inl (.inl (mayIssuesA_sound hap hcat hA hF hT hwf.1 hsm p h))
    · exact .inl (.inr (own hi row hrow hp))
    · rcases Rel.viewIssuesA_sound hap hcat hA hF hT hl hsl hv with h | ⟨i, hi, row, hrow, hp⟩
      · exact .inr h
      · exact .inl (.inr (own hi row hrow hp))
  | u, .project r es, hwf, hsm, p, h => by
    simp only [HasIssueAllI] at h
    simp only [mayIssuesA, List.mem_append, List.mem_flatMap]
    have hs := hwf.1.ite u
    have own : ∀ {i}, (if u then r.loose cat else r).AllowedI t Impl.lean cat i → ∀ row ∈ i, ∀ e ∈ es,
        p ∈ e.issues row → ∃ e ∈ es, p ∈ e.mayIssues
          ((if u then r.loose cat else r).aeval cat A F T true true) ((if u then r.loose cat else r).facts cat F T) :=
      fun hi row hrow e he hp => ⟨e, he, Expr.mayIssues_sound
        (aeval_sound_approx hap hcat hA hF hT (sz := true) hs (fun _ => Rel.SmallAllI.ite (r := r) u hsm)
          hi row hrow)
        (facts_sound_allI hap hcat hF hT hs hi row hrow) (KsHold.nil row) e p hp⟩
    rcases h with h | ⟨i, hi, row, hrow, e, he, hp⟩ | ⟨rfl, e, he, hv⟩
    · exact .inl (.inl (mayIssuesA_sound hap hcat hA hF hT hwf.1 hsm p h))
    · exact .inl (.inr (own hi row hrow e he hp))
    · rcases Rel.viewIssuesA_sound hap hcat hA hF hT (loose_wf hwf.1) (Rel.SmallAllI.loose (r := r) hsm) hv
        with h | ⟨i, hi, row, hrow, hp⟩
      · exact .inr (by simp only [ite_true, List.mem_flatMap]; exact ⟨e, he, h⟩)
      · exact .inl (.inr (own hi row hrow e he hp))
  | _, .emit r _, hwf, hsm, p, h => mayIssuesA_sound hap hcat hA hF hT (r := r) hwf.1 hsm p h
  | _, .fetch r _ _, hwf, hsm, p, h => mayIssuesA_sound hap hcat hA hF hT (r := r) hwf hsm p h
  | _, .window r _ _ _, hwf, hsm, p, h => by
    simp only [HasIssueAllI] at h
    simp only [mayIssuesA, List.mem_append, List.mem_filterMap]
    rcases h with h | ⟨i, hi, h⟩
    · exact .inl (.inl (.inl (mayIssuesA_sound hap hcat hA hF hT (r := r) hwf.1 hsm.2 p h)))
    have habs : ∀ y ∈ i, ∀ e : Expr,
        (e.absD (r.aeval cat A F T true true) (r.facts cat F T)).Mem (e.eval y) := fun y hyr e =>
      Expr.absD_sound (aeval_sound_approx hap hcat hA hF hT (sz := true) hwf.1 (fun _ => hsm.2) hi y hyr)
        (facts_sound_allI hap hcat hF hT hwf.1 hi y hyr) (KsHold.nil y) e
    have hlt : i.length < 2 ^ 63 := Nat.lt_trans (hsm.1 i hi) (by decide)
    rcases h with ⟨m, hm, hf, rfl, frame, hframe, hlen, hov⟩ |
      ⟨m, hm, rfl, frame, hframe, hnan⟩ | ⟨m, hm, rfl, frame, hframe, hlen, hinf⟩
    · have hfits : m.sumFits (·.absD (r.aeval cat A F T true true) (r.facts cat F T)) (some r.sumRows) = false := by
        cases hfit : m.sumFits (·.absD (r.aeval cat A F T true true) (r.facts cat F T)) (some r.sumRows)
        · rfl
        · have := Measure.sumFits_sound (fun y hy => habs y (hframe y hy) m.arg)
            (fun k hk => by cases hk; exact Rel.le_sumRows_ofI hi hlt hlen) hfit
          rw [hov] at this; cases this
      exact .inl (.inl (.inr ⟨m, hm, by simp [hf, hfits]⟩))
    · have hsound : ∀ y ∈ frame, ∀ e : Expr,
          (e.absD (r.aeval cat A F T true true) (r.facts cat F T)).Mem (e.eval y) :=
        fun y hy e => habs y (hframe y hy) e
      exact .inl (.inr ⟨m, hm, by simp [Measure.mayNan_of_makesNan hsound hnan]⟩)
    · obtain ⟨hinfA, -, v, hv, hvi⟩ := hinf
      have hall : ∀ y ∈ frame, EnvMem (r.aeval cat A F T true true) y ∧ FactsHold (r.facts cat F T) y :=
        fun y hy => ⟨aeval_sound_approx hap hcat hA hF hT (sz := true) hwf.1 (fun _ => hsm.2) hi y
            (hframe y hy), facts_sound_allI hap hcat hF hT hwf.1 hi y (hframe y hy)⟩
      by_cases hs : m.fn = .fsum ∨ m.fn = .avg
      · have hs' : (true && (m.fn == .fsum || m.fn == .avg)) = true := by
          rcases hs with h | h <;> simp [h]
        exact .inr ⟨m, hm, by simp [hs', Measure.mayInf_of_mem hinfA (AVal.mem_top v) hvi]⟩
      · have hs' : (true && (m.fn == .fsum || m.fn == .avg)) = false := by
          simp only [Bool.true_and, Bool.or_eq_false_iff, beq_eq_false_iff_ne]
          exact ⟨fun h => hs (.inl h), fun h => hs (.inr h)⟩
        rcases hv with hv | ⟨hf, -⟩
        · have hres := Measure.absA_sound_approx hap hall m false (by simp) (some r.sumRows)
            (fun k hk => by cases hk; exact Rel.le_sumRows_ofI hi hlt hlen) hv
          exact .inr ⟨m, hm, by simp [hs', Measure.mayInf_of_mem hinfA hres hvi]⟩
        · exact absurd hf hs
  | _, .orderBy r _, hwf, hsm, p, h => mayIssuesA_sound hap hcat hA hF hT (r := r) hwf.1 hsm p h
  | _, .distinct r, hwf, hsm, p, h => mayIssuesA_sound hap hcat hA hF hT (r := r) hwf hsm p h
  | _, .unnest r _, hwf, hsm, p, h => mayIssuesA_sound hap hcat hA hF hT (r := r) hwf.1 hsm p h
  | _, .cross a b, hwf, hsm, p, h => by
    simp only [HasIssueAllI] at h
    simp only [mayIssuesA, List.mem_append]
    rcases h with h | h
    · exact .inl (mayIssuesA_sound hap hcat hA hF hT hwf.1 hsm.1 p h)
    · exact .inr (mayIssuesA_sound hap hcat hA hF hT hwf.2 hsm.2 p h)
  | _, .unionAll a b, hwf, hsm, p, h => by
    simp only [HasIssueAllI] at h
    simp only [mayIssuesA, List.mem_append]
    rcases h with h | h
    · exact .inl (mayIssuesA_sound hap hcat hA hF hT hwf.1 hsm.1 p h)
    · exact .inr (mayIssuesA_sound hap hcat hA hF hT hwf.2.1 hsm.2 p h)
  | _, .join a b ty on, hwf, hsm, p, h => by
    have ha : a.WF cat := by cases ty <;> exact hwf.1
    have hb : b.WF cat := by cases ty <;> exact hwf.2.1
    simp only [HasIssueAllI] at h
    simp only [mayIssuesA, List.mem_append]
    rcases h with h | h | ⟨xs, hxs, ys, hys, x, hx, y, hy, hp⟩ | hv
    · exact .inl (.inl (.inl (mayIssuesA_sound hap hcat hA hF hT ha hsm.1 p h)))
    · exact .inl (.inl (.inr (mayIssuesA_sound hap hcat hA hF hT hb hsm.2 p h)))
    · exact .inl (.inr (condIssue_sound_allI hap hcat hA hF hT ha hb hsm.1 hsm.2 hxs hys hx hy hp))
    · rcases Rel.viewIssuesA_sound hap (r := Rel.cross (a.loose cat) (b.loose cat)) hcat hA hF hT ⟨Rel.loose_wf ha, Rel.loose_wf hb⟩
          ⟨hsm.1.loose, hsm.2.loose⟩ hv with h | ⟨out, ⟨xs, ys, hxs, hys, hperm⟩, row, hrow, hp⟩
      · exact .inr h
      · obtain ⟨x, hx, y, hy, rfl⟩ := mem_crossRows.mp (hperm.mem_iff.mp hrow)
        exact .inl (.inr (condIssue_sound_allI hap hcat hA hF hT ha hb hsm.1 hsm.2 hxs hys hx hy hp))
  | _, .semi a b _ on, hwf, hsm, p, h => by
    simp only [HasIssueAllI] at h
    simp only [mayIssuesA, List.mem_append]
    rcases h with h | h | ⟨xs, hxs, ys, hys, x, hx, y, hy, hp⟩ | hv
    · exact .inl (.inl (.inl (mayIssuesA_sound hap hcat hA hF hT hwf.1 hsm.1 p h)))
    · exact .inl (.inl (.inr (mayIssuesA_sound hap hcat hA hF hT hwf.2.1 hsm.2 p h)))
    · exact .inl (.inr (condIssue_sound_allI hap hcat hA hF hT hwf.1 hwf.2.1 hsm.1 hsm.2 hxs hys hx hy hp))
    · rcases Rel.viewIssuesA_sound hap (r := Rel.cross (a.loose cat) (b.loose cat)) hcat hA hF hT ⟨Rel.loose_wf hwf.1, Rel.loose_wf hwf.2.1⟩
          ⟨hsm.1.loose, hsm.2.loose⟩ hv with h | ⟨out, ⟨xs, ys, hxs, hys, hperm⟩, row, hrow, hp⟩
      · exact .inr h
      · obtain ⟨x, hx, y, hy, rfl⟩ := mem_crossRows.mp (hperm.mem_iff.mp hrow)
        exact .inl (.inr (condIssue_sound_allI hap hcat hA hF hT hwf.1 hwf.2.1 hsm.1 hsm.2 hxs hys hx hy hp))
  | u, .aggregate r gs ms, hwf, ⟨hlt, hsm⟩, p, h => by
    simp only [HasIssueAllI] at h
    simp only [mayIssuesA, List.mem_append, List.mem_flatMap, List.mem_filterMap]
    have hs := hwf.1.ite u
    have own : ∀ {i}, (if u then r.loose cat else r).AllowedI t Impl.lean cat i → ∀ row ∈ i,
        ∀ e ∈ gs ++ ms.flatMap Measure.exprs, p ∈ e.issues row →
        p ∈ (gs ++ ms.flatMap Measure.exprs).flatMap (·.mayIssues
          ((if u then r.loose cat else r).aeval cat A F T true true) ((if u then r.loose cat else r).facts cat F T)) :=
      fun hi row hrow e he hp => List.mem_flatMap.mpr ⟨e, he, Expr.mayIssues_sound
        (aeval_sound_approx hap hcat hA hF hT (sz := true) hs (fun _ => Rel.SmallAllI.ite (r := r) u hsm)
          hi row hrow)
        (facts_sound_allI hap hcat hF hT hs hi row hrow) (KsHold.nil row) e p hp⟩
    rcases h with h | ⟨i, hi, row, hrow, e, he, hp⟩ | ⟨i, hi, h⟩ | ⟨rfl, e, he, hv⟩
    · exact .inl (.inl (.inl (.inl (.inl (mayIssuesA_sound hap hcat hA hF hT hwf.1 hsm p h)))))
    · exact .inl (.inl (.inl (.inl (.inr (by
        have := own hi row hrow e he hp
        simpa only [List.mem_flatMap, List.mem_append] using this)))))
    rotate_left
    · rcases Rel.viewIssuesA_sound hap hcat hA hF hT (loose_wf hwf.1) (Rel.SmallAllI.loose (r := r) hsm) hv
        with h | ⟨i, hi, row, hrow, hp⟩
      · exact .inr (by simp only [ite_true, List.mem_flatMap]; exact ⟨e, he, h⟩)
      · exact .inl (.inl (.inl (.inl (.inr (by
        have := own hi row hrow e he hp
        simpa only [List.mem_flatMap, List.mem_append] using this)))))
    have habs : ∀ y ∈ i, ∀ e : Expr,
        (e.absD (r.aeval cat A F T true true) (r.facts cat F T)).Mem (e.eval y) := fun y hyr e =>
      Expr.absD_sound (aeval_sound_approx hap hcat hA hF hT (sz := true) hwf.1 (fun _ => hsm) hi y hyr)
        (facts_sound_allI hap hcat hF hT hwf.1 hi y hyr) (KsHold.nil y) e
    have hlti := hlt i hi
    rcases h with ⟨m, hm, hf, rfl, grp, hgrp, hov⟩ |
      ⟨m, hm, rfl, grp, hgrp, hnan⟩ | ⟨m, hm, rfl, grp, hgrp, hinf⟩
    · have hfits : m.sumFits (·.absD (r.aeval cat A F T true true) (r.facts cat F T)) (some r.sumRows) = false := by
        cases hfit : m.sumFits (·.absD (r.aeval cat A F T true true) (r.facts cat F T)) (some r.sumRows)
        · rfl
        · have := Measure.sumFits_sound (grp := grp)
            (fun y hy => habs y (mem_of_mem_aggGroups hgrp hy) m.arg)
            (fun k hk => by
              cases hk; exact Rel.le_sumRows_ofI hi hlti (length_le_of_mem_aggGroups hgrp)) hfit
          rw [hov] at this; cases this
      exact .inl (.inl (.inl (.inr ⟨m, hm, by simp [hf, hfits]⟩)))
    · exact .inl (.inl (.inr ⟨m, hm, by
        simp [Measure.mayNan_of_makesNan (fun y hy e => habs y (mem_of_mem_aggGroups hgrp hy) e)
          hnan]⟩))
    · obtain ⟨hinfA, -, v, hv, hvi⟩ := hinf
      have hres := Measure.absA_sound_approx hap (grp := grp)
        (fun y hy => ⟨aeval_sound_approx hap hcat hA hF hT (sz := true) hwf.1 (fun _ => hsm) hi y
            (mem_of_mem_aggGroups hgrp hy),
          facts_sound_allI hap hcat hF hT hwf.1 hi y (mem_of_mem_aggGroups hgrp hy)⟩) m false (by simp)
        (some r.sumRows)
        (fun k hk => by
          cases hk; exact Rel.le_sumRows_ofI hi hlti (length_le_of_mem_aggGroups hgrp)) hv
      exact .inl (.inr ⟨m, hm, by simp [Measure.mayInf_of_mem hinfA hres hvi]⟩)
/-! ## Without `approx`, the reference's issues -/

theorem Rel.viewEnvA_false (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (r : Rel) :
    ∀ cols, r.viewEnvA cat A F T false cols = r.viewEnv cat A F T cols := by
  induction r with
  | cross a b iha ihb => intro cols; simp only [viewEnvA, viewEnv, iha, ihb]
  | join a b ty on iha ihb => intro cols; cases ty <;> simp only [viewEnvA, viewEnv, iha, ihb]
  | _ => intro cols; rfl

theorem Rel.viewIssuesA_false (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (r : Rel) (e : Expr) :
    r.viewIssuesA cat A F T false e = r.viewIssues cat A F T e := by
  simp only [viewIssuesA, viewIssues, viewEnvA_false]

theorem Rel.viewIssuesA_false' (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (r : Rel) : r.viewIssuesA cat A F T false = r.viewIssues cat A F T :=
  funext (viewIssuesA_false cat A F T r)

/-- **With `approx := false`, `Rel.mayIssuesA` is `Rel.mayIssues`.** -/
theorem Rel.mayIssuesA_false (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (r : Rel) : ∀ u, r.mayIssuesA cat A F T false u = r.mayIssues cat A F T u := by
  induction r with
  | join a b ty on iha ihb =>
    intro u; cases ty <;> simp only [mayIssuesA, mayIssues, iha, ihb, viewIssuesA_false]
  | _ => intro u; cases u <;> simp_all [mayIssuesA, mayIssues, viewIssuesA_false, viewIssuesA_false',
      Measure.absA_false] <;> rfl

end Substrait
