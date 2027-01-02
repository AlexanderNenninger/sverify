import SubstraitLean.ContractCheck
import Sverify.Polars.Runs
import Sverify.DuckDB.Runs
import Sverify.Spark.Runs
import Sverify.Engines.ProfileReportAssumed
import Sverify.Engines.OpenSums
import SubstraitLean.RunPlan
import Sverify.Engines.LoweringView

/-!
# Each plan's branch of D77 (#2987, rulings 342 B3/B4 and 349 D3)

An engine's soundness has two branches (D77, `Engine.sound_join`). The checker decides a
plan's per engine: branch (i), the run over the approximate table
(`Engine.SoundRuns`), exactly where `Engine.branchB` holds, the plan clause
`Engine.loweredPlanB` and `Rel.leanB` (ruling 349 D3); branch (ii), the earlier statement,
everywhere else. The report's `d77_branch` names it per engine, with the reasons a plan
stays on branch (ii) (ruling 342 B3).
-/

namespace Substrait

variable [Boxes.Ambient]

/-- **The checker's decision of branch (i)** (ruling 349 D3): only Lean-exact entries
reached, and the plan clause. The cheap syntactic test goes first. -/
def Engine.branchB (E : Engine) {p : Profile} (L : Lowering p) (Fl : L.LeanFlags)
    (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (tk : String → List Kind) (r : Rel) : Bool :=
  r.leanB Fl && Engine.loweredPlanB E.table cat A F T tk L.lowerE r

/-- `Engine.branchB` is branch (i)'s decided plan part. -/
theorem Engine.branchB_iff {E : Engine} {p : Profile} {L : Lowering p} {Fl : L.LeanFlags}
    {cat : Catalog} {A : String → List AVal} {F : String → List Fact} {T : WindowKeys}
    {tk : String → List Kind} {r : Rel} :
    E.branchB L Fl cat A F T tk r = true ↔
      Engine.LoweredPlan E.table cat A F T tk L.lowerE r ∧ r.leanB Fl = true := by
  rw [Engine.branchB, Bool.and_eq_true, Engine.loweredPlanB_iff]
  exact and_comm

/-- **The decided Bool gives branch (i)'s side** (ruling 349 D1, D3): where the checker
decides branch (i) and the data meets the data part, `Engine.LoweredSide` holds, which
`Engine.sound_join` reads at `d = true`. -/
theorem Engine.loweredSide_of_branchB {E : Engine} {p : Profile} {L : Lowering p}
    {Fl : L.LeanFlags} {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
    {T : WindowKeys} {tk : String → List Kind} {r : Rel} (hcat : cat.WF)
    (hA : ∀ tb, ∀ row ∈ (cat tb).rows, EnvMem (A tb) row)
    (hF : ∀ tb, ∀ row ∈ (cat tb).rows, FactsHold (F tb) row) (hT : T.SoundAllI E.table.approx cat)
    (hk : cat.HasKinds tk) (hsm : r.SmallAllI E.table.approx cat)
    (hb : E.branchB L Fl cat A F T tk r = true) : Engine.LoweredSide E L Fl cat r := by
  simp only [Engine.branchB, Bool.and_eq_true] at hb
  exact ⟨A, F, T, tk, hcat, hA, hF, hT, hk, hsm, hb.2, hb.1⟩

/-- Branch (i), decided from a view of the lowering and the engine's table `u`: what a loaded engine's
manifest gives. A plan of native calls alone is its own lowering, so no template is read. -/
def Rel.branchV (u : ProfileTable) (V : LoweringView) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (tk : String → List Kind) (r : Rel) : Bool :=
  r.nativeOnV V && Engine.loweredPlanB u cat A F T tk id r

/-- **The view decides the branch as the lowering does** (#5020). -/
theorem Engine.branchB_view (E : Engine) {p : Profile} (L : Lowering p) (cat : Catalog)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) (tk : String → List Kind)
    (r : Rel) : E.branchB L (.native L) cat A F T tk r = r.branchV E.table L.view cat A F T tk := by
  rw [Engine.branchB, Rel.branchV, ← Rel.nativeOnV_view]
  cases h : r.nativeOnV L.view with
  | false => rfl
  | true => simp only [Engine.loweredPlanB, Rel.mapExprs_lowerE_of_native h, Rel.mapExprs_id]

/-! ## The decision reads only the catalog's arities (#3811, ruling 478 amendment B (a))

The checker decides branch (i) on the request's catalog, which has each table's arity and no
rows; `Engine.loweredSide_of_branchB` reads it on the data's. These carry it over. -/

section Congr
variable {c cat : Catalog}

omit [Boxes.Ambient] in
theorem Rel.checkWF_congr (h : ∀ t, (c t).arity = (cat t).arity) (r : Rel) :
    r.checkWF c = r.checkWF cat :=
  Bool.eq_iff_iff.mpr (by
    rw [Rel.checkWF_iff, Rel.checkWF_iff]
    exact ⟨Rel.wf_congr fun t => (h t).symm, Rel.wf_congr h⟩)

omit [Boxes.Ambient] in
theorem Rel.doubleSite_congr {c cat : Catalog} (h : ∀ t, (c t).arity = (cat t).arity)
    (tk : String → List Kind) (o : String) : ∀ r : Rel, r.doubleSite c tk o = r.doubleSite cat tk o
  | .read _ | .values _ _ => rfl
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ | .window r _ _ _ | .aggregate r _ _ => by
      simp only [doubleSite, keyPlaces, doubleSite_congr h tk o r, Rel.doubleCols_congr h tk r,
        Rel.arity_congr h r]
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ => by
      simp only [doubleSite, keyPlaces, doubleSite_congr h tk o a, doubleSite_congr h tk o b,
        Rel.doubleCols_congr h tk a, Rel.doubleCols_congr h tk b]

omit [Boxes.Ambient] in
theorem Rel.mayList_congr (h : ∀ t, (c t).arity = (cat t).arity) (tk : String → List Kind) :
    ∀ r : Rel, r.mayList c tk = r.mayList cat tk
  | .read t => by simp only [mayList, h t]
  | .values _ _ => rfl
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ | .window r _ _ _ | .aggregate r _ _ => by
      simp only [mayList, mayList_congr h tk r]
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ => by
      simp only [mayList, mayList_congr h tk a, mayList_congr h tk b]

theorem Rel.nonEmptyAbsorbsA_congr (h : ∀ t, (c t).arity = (cat t).arity)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) :
    ∀ r : Rel, r.nonEmptyAbsorbsA c A F T = r.nonEmptyAbsorbsA cat A F T
  | .read _ | .values _ _ => rfl
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ => by simp only [nonEmptyAbsorbsA, nonEmptyAbsorbsA_congr h A F T r]
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ => by
      simp only [nonEmptyAbsorbsA, nonEmptyAbsorbsA_congr h A F T a,
        nonEmptyAbsorbsA_congr h A F T b]
  | .window r _ _ _ | .aggregate r _ _ => by
      simp only [nonEmptyAbsorbsA, nonEmptyAbsorbsA_congr h A F T r,
        (Rel.aeval_congrA h A F T false true _ r).1, Rel.facts_congr h F T r]

theorem Rel.absorbersA_congr (h : ∀ t, (c t).arity = (cat t).arity) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (tk : String → List Kind) (u : ProfileTable)
    (os : List String) (r : Rel) : r.absorbersA c A F T tk u os = r.absorbersA cat A F T tk u os := by
  have ha : ∀ r : Rel, r.aeval c A F T false true = r.aeval cat A F T false true := fun r =>
    (Rel.aeval_congrA h A F T false true _ r).1
  simp only [Rel.absorbersA, Rel.mayIssuesA_congr h, Rel.noDoubleOptions, Rel.doubleSite_congr h,
    Rel.mayList_congr h, Rel.nonEmptyAbsorbsA_congr h, Rel.nonzeroAtA, Rel.checkWF_congr h, ha,
    Rel.facts_congr h]

theorem Engine.loweredPlanB_congr (h : ∀ t, (c t).arity = (cat t).arity) (u : ProfileTable)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) (tk : String → List Kind)
    (f : Expr → Expr) (r : Rel) :
    Engine.loweredPlanB u c A F T tk f r = Engine.loweredPlanB u cat A F T tk f r := by
  simp only [Engine.loweredPlanB, Rel.checkWF_congr h, Rel.mayIssuesA_congr h,
    Rel.absorbersA_congr h]

/-- **Branch (i), decided on the request's catalog, holds on the data's** (ruling 478
amendment B (a)): the decision reads the catalog through its arities only. -/
theorem Engine.branchB_congr (h : ∀ t, (c t).arity = (cat t).arity) (E : Engine) {p : Profile}
    (L : Lowering p) (Fl : L.LeanFlags) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) (tk : String → List Kind) (r : Rel) :
    E.branchB L Fl c A F T tk r = E.branchB L Fl cat A F T tk r := by
  simp only [Engine.branchB, Engine.loweredPlanB_congr h]

end Congr

/-- The name of a function, for the report. -/
def ctorName (c : Functions.Ctor) : String := ((Functions.rowOf c).map (·.name)).getD "?"

/-- The functions an expression calls whose entries are not native. -/
def Expr.corrected (V : LoweringView) : Expr → List String
  | .lit _ | .field _ => []
  | .un f a => (if V.native (.un f) then [] else [ctorName (.un f)]) ++ a.corrected V
  | .bin f a b => (if V.native (.bin f) then [] else [ctorName (.bin f)]) ++ a.corrected V ++
    b.corrected V
  | .ifThen c t e => c.corrected V ++ t.corrected V ++ e.corrected V
  | .hof _ l b => l.corrected V ++ b.corrected V

/-- Why a plan stays on branch (ii): the parts of `Engine.branchB` that fail, in the
report's words. "table-free any-value check" names the options without a basis that the
no-list basis would cover with the table-dependent `Rel.anyValueIn` in place of
`absorbersA`'s table-free `Rel.anyValueFree`: the plans ruling 364 has the census count.
It adds a reason and changes no branch.

`lowered?` is the lowered plan. It is none for a loaded engine's plan that calls a function with a correcting entry:
its template isn't read, and that function is a reason already. The list is an explanation, so a loaded engine
may get a shorter one than its compiled entry. It is never empty. -/
def Rel.branchReasons (u : ProfileTable) (V : LoweringView) (lowered? : Option Rel) (cat : Catalog)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) (tk : String → List Kind)
    (r : Rel) : List String :=
  let u := u.refSorts.refAt aggShimOptions
  let corrected := (r.mappedExprs.flatMap (Expr.corrected V)).eraseDups
  let ofLowered : List String := match lowered? with
    | none => []
    | some lowered =>
      let os := lowered.untransferredA u
      let a := lowered.absorbersA cat A F T tk u os
      let unbased := os.filter fun o => (a.basis o).isNone
      let lists := unbased.filter (· ∈ listOptions)
      let freeOnly := if !lists.isEmpty && !lowered.anyValueFree && !lowered.mayList cat tk &&
          !lowered.anyValueIn u.approx then lists else []
      (if lowered.checkWF cat then [] else ["the lowered plan is not well-formed"]) ++
      (if unbased.isEmpty then [] else [s!"no basis: {", ".intercalate unbased}"]) ++
      (if freeOnly.isEmpty then [] else [s!"table-free any-value check: {", ".intercalate freeOnly}"])
  let why := (if r.mappedExprs.all (·.allCalls fun c => (V c).isSome) then [] else ["not lowered"]) ++
    (if corrected.isEmpty then [] else [s!"correcting entries: {", ".intercalate corrected}"]) ++
    (if r.checkWF cat then [] else ["not well-formed"]) ++
    (if r.looseSubI then [] else ["DISTINCT or UNNEST"]) ++
    (if (r.mayIssuesA cat A F T true false).all (·.1.assumed) then []
      else ["an unassumed issue on the approximate results"]) ++ ofLowered
  if why.isEmpty then ["no reason computed"] else why

/-! ## The native run's decision (#3811, rulings 469 G2 and 478)

The plan-level part of the decision a native run on an engine's own profile rests on,
for the census ruling 478 E2 asks for before any theorem: branch (i) with no window keys
(`WindowKeys.none`, sound at every table), and each option the engine's approximate table
moves at either given a basis by the absorbers or, for `sum_order` alone, on the near route
of `Rel.floatOpenSafeP_aggregate`; a plan with an assumed issue leaves the run no choice of
rows (`Rel.detPlan`, rulings 463 and 478 E4). No theorem reads it yet. -/

/-- The shape `Rel.floatOpenSafeP_aggregate` reads at the approximate table of `u`: a root
aggregate with no double `SUM` or `AVG` below it, within the reference's choices with
exact sums, and closed. -/
def Rel.sumRouteB (u : ProfileTable) : Rel → Bool
  | r@(.aggregate i _ _) =>
      i.noFsum && transferB r Profile.reference.table u.approx.refSums && r.closedB
  | _ => false

/-- Does the root aggregate hold an `AVG`? With `sum_order` moved, a double one: the first
cut carries `SUM` alone (ruling 478, Q2), so an `AVG` stays on the portable route. An
integer `AVG` beside a double `SUM` is counted here too. -/
def Rel.rootAvg : Rel → Bool
  | .aggregate _ _ ms => ms.any fun m => (m.fn matches .avg)
  | _ => false

/-- Does the plan hold a window? Ruling 478 amendment A, R4: a window's assumed issue is
not one the run's own check is shown to test, so such a plan gets no native run. -/
def Rel.hasWindow : Rel → Bool
  | .read _ | .values _ _ => false
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .aggregate r _ _ | .unnest r _ => r.hasWindow
  | .cross a b | .join a b _ _ | .unionAll a b | .semi a b _ _ => a.hasWindow || b.hasWindow
  | .window _ _ _ _ => true

/-- **The exact route** (ruling 478 amendment A, R2): branch (i) without window keys, the
approximate table within the reference's choices at every option the plan reads
(`transferB`, so `Rel.transfer_of_transferB` gives a result the reference allows), and no
assumed issue below open rows or in a window (R4). -/
def Engine.exactRouteB (E : Engine) {p : Profile} (L : Lowering p) (Fl : L.LeanFlags)
    (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (K : TableCond) (tk : String → List Kind) (r : Rel) : Bool :=
  E.branchB L Fl cat A F .none tk r && transferB r Profile.reference.table E.table.approx &&
    !((r.mayIssues cat A F T false).any (·.1.assumed) && (!r.detPlan cat A F K || r.hasWindow))

/-- The exact route, decided from a view of the lowering and the engine's table `u`. -/
def Rel.exactRouteV (u : ProfileTable) (V : LoweringView) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (K : TableCond) (tk : String → List Kind) (r : Rel) : Bool :=
  r.branchV u V cat A F .none tk && transferB r Profile.reference.table u.approx &&
    !((r.mayIssues cat A F T false).any (·.1.assumed) && (!r.detPlan cat A F K || r.hasWindow))

/-- **The view decides the exact route as the lowering does** (#5020). -/
theorem Engine.exactRouteB_view (E : Engine) {p : Profile} (L : Lowering p) (cat : Catalog)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) (K : TableCond)
    (tk : String → List Kind) (r : Rel) :
    E.exactRouteB L (.native L) cat A F T K tk r = r.exactRouteV E.table L.view cat A F T K tk := by
  rw [Engine.exactRouteB, Rel.exactRouteV, Engine.branchB_view]

/-- **The exact route's field** (ruling 478 amendments A and B): `Engine.exactRouteB` for the
request's transformation, read on the request's catalog and knowledge (`Request.kenv`), per
engine and with no engine's name. `ContractCheck.polars_runs_exact_allowed` reads it. -/
def ContractCheck.Request.exactRoute (R : ContractCheck.Request) (E : Engine) {p : Profile}
    (L : Lowering p) (Fl : L.LeanFlags) : Bool :=
  match R.transform with
  | some T =>
    let K := ContractCheck.Request.memoKnowledge R.knowsTable R.know
    E.exactRouteB L Fl R.cat K.cols K.facts (K.windows R.cat) K.keys R.tableKinds T.root
  | none => false

/-- `Request.exactRoute`, decided from a view of the lowering and the engine's table `u`: the answer a
loaded engine gets. -/
def ContractCheck.Request.exactRouteV (R : ContractCheck.Request) (u : ProfileTable) (V : LoweringView) :
    Bool :=
  match R.transform with
  | some T =>
    let K := ContractCheck.Request.memoKnowledge R.knowsTable R.know
    T.root.exactRouteV u V R.cat K.cols K.facts (K.windows R.cat) K.keys R.tableKinds
  | none => false

theorem ContractCheck.Request.exactRoute_view (R : ContractCheck.Request) (E : Engine) {p : Profile}
    (L : Lowering p) : R.exactRoute E L (.native L) = R.exactRouteV E.table L.view := by
  unfold exactRoute exactRouteV
  split <;> simp only [Engine.exactRouteB_view]

/-- **A loaded engine's yes is its compiled entry's** (#5020): where the lowering that a manifest prints puts
the request on the exact route, the entry it was printed from does too. So the hypothesis of
`ContractCheck.runs_exact_allowed` holds. -/
theorem ContractCheck.Request.exactRoute_of_printed {R : ContractCheck.Request} {E : Engine}
    {l : LoweredEntry} {missing : List (String × List String)}
    (h : R.exactRouteV E.table (Manifest.LoweringTable.of l missing).view = true) :
    R.exactRoute E l.lowering (.native l.lowering) = true := by
  rw [R.exactRoute_view]
  unfold exactRouteV at h ⊢
  split at h
  · simp only [Rel.exactRouteV, Rel.branchV, Bool.and_eq_true] at h ⊢
    exact ⟨⟨⟨Manifest.LoweringTable.nativeOnV_of h.1.1.1, h.1.1.2⟩, h.1.2⟩, h.2⟩
  · cases h

/-- Why the plan gets no native run on an engine with the table `u` and the lowering `V` shows, in the census's
words: none exactly where `Rel.exactRouteV` holds, the route `ContractCheck.runs_exact_allowed` licenses. -/
def Rel.nativeLost (u : ProfileTable) (V : LoweringView)
    (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (K : TableCond) (tk : String → List Kind) (r : Rel) : List String :=
  let os := r.untransferred u.approx
  let rest := os.erase "sum_order"
  let a := r.absorbers cat A F T tk u.approx os
  let unbased := rest.filter fun o =>
    (a.basisAssumed (r.assumedAbsorbs cat A F T K os) o).isNone
  (if r.branchV u V cat A F .none tk then []
    else if r.branchV u V cat A F T tk then ["window keys"] else ["branch (ii)"]) ++
  (if unbased.isEmpty then [] else [s!"no basis: {", ".intercalate unbased}"]) ++
  (if !os.contains "sum_order" then []
    else (if rest.isEmpty then [] else ["double sum with another moved option"]) ++
      (if r.sumRouteB u then [] else ["double sum outside the aggregate route"]) ++
      (if r.rootAvg then ["double avg"] else [])) ++
  (if (r.mayIssues cat A F T false).any (·.1.assumed) && !r.detPlan cat A F K then
    ["assumed issue below open rows"] else []) |> fun why =>
  -- A moved option with a basis, `sum_order` on the aggregate route, or an assumed issue in
  -- a window: the later design's, which no theorem licenses yet (ruling 478, F2 and F8).
  if why.isEmpty && !r.exactRouteV u V cat A F T K tk then ["beyond the exact route"] else why

open Lean (Json toJson) in
/-- The branch an engine takes for the plan, and why it stays on (ii); and, per
postcondition column, whether the plan's native run on the engine's profile would carry it
(`cols`: the column robust and free of issues of its own), with why the plan gets none. The
decision `Request.exactRoute` itself is the checker's `"exact_route"` (`exactRouteJson`). `lowered?` is
`Rel.branchReasons`'s, which `reasons` comes from; `reasons` and `native_lost` explain, and decide nothing. -/
def Rel.branchJson (u : ProfileTable) (V : LoweringView) (lowered? : Option Rel)
    (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (K : TableCond) (tk : String → List Kind) (cols : List Bool) (r : Rel) : Json :=
  let i := r.branchV u V cat A F T tk
  let lost := r.nativeLost u V cat A F T K tk
  Json.mkObj [("branch", toJson (if i then "i" else "ii")),
    ("reasons", toJson (if i then [] else r.branchReasons u V lowered? cat A F T tk)),
    ("native_run", toJson (cols.map (· && lost.isEmpty))), ("native_lost", toJson lost),
    ("double_agg", toJson (r.reads.any (·.1 == "agg.fsum")))]

open Lean (Json toJson) in
/-- **The report's `d77_branch`** (ruling 342 B3): per engine, branch (i) or (ii), and
why a plan stays on (ii). An engine that states no lowering is on (ii). -/
def _root_.Substrait.Rel.d77BranchJson (r : Rel) (entries : List EngineEntry)
    (loaded : List LoadedEngine) (cat : Catalog)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) (K : TableCond)
    (tk : String → List Kind) (cols : List Bool) : Json :=
  let one (u : ProfileTable) (V : LoweringView) (lowered? : Option Rel) :=
    r.branchJson u V lowered? cat A F T K tk cols
  let second (why : String) : Json := Json.mkObj [("branch", "ii"), ("reasons", toJson [why]),
    ("native_run", toJson (cols.map fun _ => false)), ("native_lost", toJson [why]),
    ("double_agg", toJson (r.reads.any (·.1 == "agg.fsum")))]
  Json.mkObj <| (entries.map fun e => (e.name, match e.lowered with
    | some l => one e.engine.table l.lowering.view (some (r.mapExprs l.lowering.lowerE))
    | none => second "no lowering in the engine's entry")) ++
      loaded.map fun e => (e.rows.name, match e.view with
    | some V => one e.rows.table V (if r.nativeOnV V then some r else none)
    | none => second "no lowering in the engine's manifest")

open Lean (Json toJson) in
/-- **The checker's `exact_route`** (ruling 478 amendments F and G): per engine, the decision
`Request.exactRoute`, the hypothesis of `ContractCheck.runs_exact_allowed`, and per
postcondition column whether a run on that route carries it (`cols`). A loaded engine's is read from its
manifest (`Request.exactRoute_of_printed`). -/
def ContractCheck.Request.exactRouteJson (R : ContractCheck.Request) (entries : List EngineEntry)
    (loaded : List LoadedEngine) (cols : List Bool) : Json :=
  let one (b : Bool) := Json.mkObj [("route", toJson b), ("columns", toJson cols)]
  Json.mkObj <| (entries.map fun e =>
    (e.name, one (e.lowered.any fun l => R.exactRoute e.engine l.lowering (.native l.lowering)))) ++
      loaded.map fun e => (e.rows.name, one (e.view.any (R.exactRouteV e.rows.table)))

/-- Per postcondition column, in the order of `"ensures"`: whether its own expression has no
possible issue over the transformation's output (ruling 478 E4; a column of the output
itself has none). -/
def ContractCheck.Request.postFree (R : ContractCheck.Request) (K : KnowledgeEnv) :
    List Bool :=
  match R.transform with
  | none => []
  | some T =>
    let t := R.transformEnvIn K T
    R.posts.flatMap fun p => p.mapping.map fun j =>
      j < t.1.length || ((p.exprs.getD (j - t.1.length) (.lit .null)).mayIssues t.1 t.2).isEmpty

/-! ## Polars's own run (#3811, rulings 419 and 478)

On branch (i) Polars's run is a result its approximate table allows with Lean's functions
(`Engine.polars_soundRuns`). Lean's functions are ones any table allows
(`Impl.lean_within`), so that run is a result the approximate table allows
(`Rel.AllowedP`). Where that table is within the reference's choices at every option the
plan reads, the run is one the reference allows (`ContractCheck.polars_runs_exact_allowed`),
and the report's verdict holds on it (`ContractCheck.verified_polars_runs_exact`,
`ContractCheck.keys_polars_runs_exact`). -/

section
variable {cat : Catalog} (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
  (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
  (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row)
  {W : WindowKeys} (hW : W.SoundAllI Engine.polars.table.approx cat) {tk : String → List Kind}
  (hk : cat.HasKinds tk)
include hcat hA hF hW hk

/-- **The bridge** (ruling 419): a result Polars runs for `r` on branch (i) (the checker's
`Engine.branchB`, and the data part) is one its approximate table allows. -/
theorem Engine.polars_allowedP_of_runs {r : Rel}
    (hsm : r.SmallAllI Engine.polars.table.approx cat)
    (hd : Engine.polars.branchB Lowering.polars Lowering.polarsFlags cat A F W tk r = true)
    {out : Relation} (hrun : Engine.polars.RunsWritten cat r out) :
    r.AllowedP Engine.polars.table.approx cat out :=
  ⟨Impl.lean, Impl.lean_within _,
    Engine.polars_soundRuns (Engine.loweredSide_of_branchB hcat hA hF hW hk hsm hd) hrun⟩

end

end Substrait
