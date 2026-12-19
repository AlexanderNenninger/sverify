import SubstraitLean.ContractCheck
import Sverify.Polars.Runs
import Sverify.DuckDB.Runs
import Sverify.Spark.Runs
import Sverify.Engines.ProfileReportAssumed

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

/-- The name of a function, for the report. -/
def ctorName (c : Functions.Ctor) : String := ((Functions.rowOf c).map (·.name)).getD "?"

/-- The functions an expression calls whose entries are not flagged Lean-exact. -/
def Expr.unflagged {p : Profile} {L : Lowering p} (Fl : L.LeanFlags) : Expr → List String
  | .lit _ | .field _ => []
  | .un f a => (if Fl.un f then [] else [ctorName (.un f)]) ++ a.unflagged Fl
  | .bin f a b => (if Fl.bin f then [] else [ctorName (.bin f)]) ++ a.unflagged Fl ++
    b.unflagged Fl
  | .ifThen c t e => c.unflagged Fl ++ t.unflagged Fl ++ e.unflagged Fl
  | .hof _ l b => l.unflagged Fl ++ b.unflagged Fl

/-- Why a plan stays on branch (ii): the parts of `Engine.branchB` that fail, in the
report's words. "table-free any-value check" names the options without a basis that the
no-list basis would cover with the table-dependent `Rel.anyValueIn` in place of
`absorbersA`'s table-free `Rel.anyValueFree`: the plans ruling 364 has the census count.
It adds a reason and changes no branch. -/
def Engine.branchReasons (E : Engine) {p : Profile} (L : Lowering p) (Fl : L.LeanFlags)
    (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (tk : String → List Kind) (r : Rel) : List String :=
  let lowered := r.mapExprs L.lowerE
  let u := E.table.refSorts.refAt aggShimOptions
  let os := lowered.untransferredA u
  let a := lowered.absorbersA cat A F T tk os
  let unbased := os.filter fun o => (a.basis o).isNone
  let lists := unbased.filter (· ∈ listOptions)
  let freeOnly := if !lists.isEmpty && !lowered.anyValueFree && !lowered.mayList cat tk &&
      !lowered.anyValueIn u.approx then lists else []
  let unflagged := (r.mappedExprs.flatMap (Expr.unflagged Fl)).eraseDups
  (if r.mappedExprs.all (fun e => (L.lower e).isSome) then [] else ["not lowered"]) ++
  (if unflagged.isEmpty then [] else [s!"correcting entries: {", ".intercalate unflagged}"]) ++
  (if r.checkWF cat then [] else ["not well-formed"]) ++
  (if r.looseSubI then [] else ["DISTINCT or UNNEST"]) ++
  (if (r.mayIssuesA cat A F T true false).all (·.1.assumed) then []
    else ["an unassumed issue on the approximate results"]) ++
  (if lowered.checkWF cat then [] else ["the lowered plan is not well-formed"]) ++
  (if unbased.isEmpty then [] else [s!"no basis: {", ".intercalate unbased}"]) ++
  (if freeOnly.isEmpty then [] else [s!"table-free any-value check: {", ".intercalate freeOnly}"])

open Lean (Json toJson) in
/-- The branch an engine takes for the plan, and why it stays on (ii). -/
def Engine.branchJson (E : Engine) {p : Profile} (L : Lowering p) (Fl : L.LeanFlags)
    (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (tk : String → List Kind) (r : Rel) : Json :=
  let i := E.branchB L Fl cat A F T tk r
  Json.mkObj [("branch", toJson (if i then "i" else "ii")),
    ("reasons", toJson (if i then [] else E.branchReasons L Fl cat A F T tk r))]

open Lean (Json toJson) in
/-- **The report's `d77_branch`** (ruling 342 B3): per engine, branch (i) or (ii), and
why a plan stays on (ii). -/
def _root_.Substrait.Rel.d77BranchJson (r : Rel) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (tk : String → List Kind) : Json :=
  Json.mkObj [
    ("duckdb", (Engine.duckdb {} rfl).branchJson Lowering.duckdb Lowering.duckdbFlags cat A F T tk r),
    ("polars", Engine.polars.branchJson Lowering.polars Lowering.polarsFlags cat A F T tk r),
    ("spark", Engine.spark.branchJson Lowering.spark Lowering.sparkFlags cat A F T tk r)]

/-! ## A contract on Polars's own run (#3811, ruling 419)

On branch (i) Polars's run is a result its approximate table allows with Lean's functions
(`Engine.polars_soundRuns`). Lean's functions are ones any table allows
(`Impl.lean_within`), so that run is a result the approximate table allows
(`Rel.AllowedP`), which is what `contract_sound_profile_assumed` and
`keys_sound_profile_assumed` read, at the table `Engine.polars.table.approx`.

What the checker does not decide yet (#4262), so no run rests on these theorems until
the re-check route's step 3 (#3811) decides or proves each:
- `hW`, the windows oracle sound at `Engine.polars.table.approx`: the checker's oracle
  (`Rel.keyedWindows`) is proved sound at the reference's table only
  (`Rel.keyedWindows_soundAllI`).
- `hb`, a basis for each option the approximate table moves: `Absorbers.basis` has none for
  `sum_order` on a plan with a double, so a double `SUM` or `AVG` never meets it.
- `hproved`, the postconditions proved over the plan as written: the checker proves them
  over its reads capped (`Rel.capReads`), the foreign-key rewrite (`Rel.fkLeft`) and the
  tables' minimum rows, so its verdict is not `hproved`. -/

section
variable {cat : Catalog} (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
  (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
  (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond} (hK : K.Hold cat)
  {W : WindowKeys} (hW : W.SoundAllI Engine.polars.table.approx cat) {tk : String → List Kind}
  (hk : cat.HasKinds tk)
include hcat hA hF hK hW hk

omit hK in
/-- **The bridge** (ruling 419): a result Polars runs for `r` on branch (i) (the checker's
`Engine.branchB`, and the data part) is one its approximate table allows. -/
theorem Engine.polars_allowedP_of_runs {r : Rel}
    (hsm : r.SmallAllI Engine.polars.table.approx cat)
    (hd : Engine.polars.branchB Lowering.polars Lowering.polarsFlags cat A F W tk r = true)
    {out : Relation} (hrun : Engine.polars.RunsWritten cat r out) :
    r.AllowedP Engine.polars.table.approx cat out :=
  ⟨Impl.lean, Impl.lean_within _,
    Engine.polars_soundRuns (Engine.loweredSide_of_branchB hcat hA hF hW hk hsm hd) hrun⟩

/-- **A contract holds of every result Polars runs for the plan** (#3811, ruling 419): on
branch (i) (`hd`), where the postconditions hold in the abstract evaluation of the plan as
written (`hproved`, `hrob`) and each option the approximate table moves at has a basis (`hb`,
at `Engine.polars.table.approx`), on data on which no assumed issue occurs
(`Rel.AssumedHold`, checked in the run), rows observed as a multiset. The section's note
says which of these the checker does not decide yet. -/
theorem Engine.polars_contract_runs {S : String → List AVal} {pre : String → List Expr}
    {r : Rel} {es : List Expr} {mp : List Nat}
    (hS : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (S t) row)
    (hpre : ∀ t, ∀ row ∈ (cat t).rows, ∀ e ∈ pre t, (e.eval row).isTrue = true)
    (hwf : r.WF cat) {q : Obs} {ctx : ObsCtx} (hq : q.rows = .multiset)
    (hsafe : r.FloatOpenSafe q ctx cat) {sh : Nat → Option Shift}
    (hsh : ∀ i s, sh i = some s → s.Sound q ctx i)
    (hrob : ∀ j ∈ mp, (postExpr (r.arity cat) es j).robustB q ctx sh = true)
    (hQ : (Rel.emit (.project r (es.map (·.narrow sh))) mp).WF cat) {W' : WindowKeys}
    (hW' : W'.SoundAll cat)
    (hproved : ((Rel.emit (.project r (es.map (·.narrow sh))) mp).aeval cat
      (fun t => tableEnv (S t) (pre t)) (fun t => (pre t).flatMap Expr.factsOf) W').all
        AVal.certainlyTrue = true)
    {T' : WindowKeys} (hT' : T'.SoundAll cat) (hsm : r.SmallAll cat)
    (hsmI : r.SmallAllI Engine.polars.table.approx cat) (hok : r.AssumedHold cat)
    (hd : Engine.polars.branchB Lowering.polars Lowering.polarsFlags cat A F W tk r = true)
    (hb : (r.untransferred Engine.polars.table.approx).all (fun o =>
      ((r.absorbers cat A F T' tk (r.untransferred Engine.polars.table.approx)).basisAssumed
        (r.assumedAbsorbs cat A F T' K (r.untransferred Engine.polars.table.approx)) o).isSome) =
          true)
    {t : Relation} (hrun : Engine.polars.RunsWritten cat r t) :
    ∀ row ∈ (t.map fun row => row ++ es.map (·.eval row)).map (fun row => mp.map (row.getD · .null)),
      ∀ v ∈ row, v = .bool true :=
  contract_sound_profile_assumed hcat hA hF hK hS hpre hwf hq hsafe hsh hrob hQ hW' hproved hT'
    hk hsm hok hb (Engine.polars_allowedP_of_runs hcat hA hF hW hk hsmI hd hrun)

/-- **Keys hold of every result Polars runs for the plan** (#3811, ruling 419): as
`Engine.polars_contract_runs`, for the keys the checker infers. -/
theorem Engine.polars_keys_runs {Kc : TableCond} (hKc : Kc.Hold cat) {T' : WindowKeys}
    (hT' : T'.SoundAll cat) {r : Rel} (hwf : r.WF cat) (hsm : r.SmallAll cat)
    (hsmI : r.SmallAllI Engine.polars.table.approx cat) (hc : r.closedB = true)
    (hok : r.AssumedHold cat)
    (hd : Engine.polars.branchB Lowering.polars Lowering.polarsFlags cat A F W tk r = true)
    (hb : (r.untransferred Engine.polars.table.approx).all (fun o =>
      ((r.absorbers cat A F T' tk (r.untransferred Engine.polars.table.approx)).basisAssumed
        (r.assumedAbsorbs cat A F T' K (r.untransferred Engine.polars.table.approx)) o).isSome) =
          true)
    {out : Relation} (hrun : Engine.polars.RunsWritten cat r out) :
    ∀ k ∈ r.keys cat A F Kc, KeyOn k out :=
  keys_sound_profile_assumed hcat hA hF hK hKc hT' hk hwf hsm hc hok hb
    (Engine.polars_allowedP_of_runs hcat hA hF hW hk hsmI hd hrun)

end

end Substrait
