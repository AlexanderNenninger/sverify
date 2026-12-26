import SubstraitLean.ProvedOn
import SubstraitLean.RunPlan
import Sverify.Engines.Rewrite
import SubstraitLean.IssuesAll
import SubstraitLean.EngineBranch

/-!
# The top-level statements, named (#1484, A7)

What a verified contract guarantees, stated over a few named predicates so
that each statement can be read without the checker's internals. Each one is
proved by applying an existing theorem; a statement asks for what that
theorem asks for, regrouped under names. Where a grouping asks for more, the
docstring names the sharper theorem.

* `Checked input R rep T`: `substrait-check --contract` parsed the request and
  answered it, and the request has a transformation `T`.
* `Verified input R rep T k p`: checked, and the report marks every column of
  the `k`-th postcondition `p` proved.
* `Verified.DuckDB rep R`, `Verified.GuardFree rep`: the report's engine
  conditions. DuckDB's: the request is under the reference, the report lists
  no issues, and it is guard-free. Polars's and Spark's: guard-free. Neither
  asks for a closed transformation (ruling 490).
* `DataMeets R data`: the data meets the request (schemas, preconditions,
  keys, caps). `DataAssumed R data T` adds its bounds on rows per key
  (`rows_per`) and the size hypothesis on every order (`Rel.SmallAll`,
  which gives `Rel.Small`: `DataAssumed.small`).
* `Post.HoldsOn p out`: every column `p` keeps is TRUE on every row of `out`.
* `DataKinds R data`: each value of the data has its column's declared kind.

## A native run (#3811, ruling 478)

A native run on an engine rests on the verdict of the plan as the reference reads it, for a
plan the engine's table changes nothing for: `Request.exactRoute` decides that, and
`polars_runs_exact_allowed` shows Polars's run is then a result the reference allows. The
verdict under the engine's own profile (the report's `meaning`) is reported beside it and
licenses no run.

## The evaluators

| Evaluator | What it is | Trusted | Theorem |
|---|---|---|---|
| `Rel.Allowed`, `Rel.OrderAllowed` | The reference's results, every choice it leaves open | the specification | `Rel.eval_allowed`, `Rel.eval_orderAllowed` |
| `Rel.eval` | One result the reference allows | no | `Rel.eval_allowed` |
| `r'.eval cat (Engine.duckdb {} rfl).impl` | DuckDB's model: its profile's functions over the reference's relational evaluator | the model's relational part (`trusted-base.md`) | `Engine.duckdb_sound` |
| `r'.eval cat Engine.polars.impl` | Polars's model: its profile's functions, its own on the error side, over the plan its table lowers, decimal `AVG`s divided first (`DecimalAvg.divideFirst`) | as above | `Engine.polars_sound` |
| `r'.eval cat Engine.spark.impl` | Spark's model: its profile's functions where they do not raise, over the plan its table lowers | as above | `Engine.spark_sound` |
| the compiled checker | `check`, run natively | the compiler, as every report is | the `#guard`s below |
| the engines themselves | the run | D16's claim (`Engine.Runs`), facts and tests | none |

The steps between an engine's model and its actual run are listed in
`docs/trusted-base.md` ("An engine's run of a proved plan").

The verdict depends on no engine module only at test strength, and no test
checks it on main yet (#1484 S1a). `verdict_proved_sound` states what
`Verdict.PROVED` reads (#2010).
`Report.output` (Ibis's dtypes, `contracts.py`) is tested, not proved: the
checker reports no output types.
-/

namespace Substrait.ContractCheck

open Lean (Json)
open Parse

variable [Boxes.Ambient]

/-- `substrait-check --contract` parsed `input` into `R` and answered it with
`rep`, and the request has a transformation `T`. -/
structure Checked (input : Json) (R : Request) (rep : Report) (T : Plan) : Prop where
  parsed : parse input = .ok R
  checked : check input = .ok rep
  transform : R.transform = some T

/-- Checked, and every column of the `k`-th postcondition `p` proved. -/
structure Verified (input : Json) (R : Request) (rep : Report) (T : Plan) (k : Nat) (p : Post) :
    Prop extends Checked input R rep T where
  post : R.posts[k]? = some p
  proved : ∀ e ∈ rep.ensures.getD k [], e.2.1 = true

/-- DuckDB's report condition: under the reference, no issues, guard-free. -/
def Verified.DuckDB (rep : Report) (R : Request) : Prop :=
  R.underReference = true ∧ rep.issues = [] ∧ rep.guardFree = true

/-- Polars's and Spark's report condition: guard-free. -/
def Verified.GuardFree (rep : Report) : Prop := rep.guardFree = true

/-- The data a contract's engine statements speak of: it meets the request,
its bounds on rows per key (`rows_per`) and the size hypothesis on every order
the reference allows (`Rel.SmallAll`, #202): the engine's input is one of
them. -/
structure DataAssumed (R : Request) (data : Catalog) (T : Plan) : Prop where
  meets : DataMeets R data
  rowsPer : ∀ t, ∀ kn ∈ R.perKeyOf t, RowsPer kn.1 kn.2 (data t).rows
  smallAll : T.root.SmallAll data

/-- The size hypothesis on `Rel.eval`'s order, one of every order's. -/
theorem DataAssumed.small {R : Request} {data : Catalog} {T : Plan} (hD : DataAssumed R data T) :
    T.root.Small data :=
  hD.smallAll.small

/-- **The data has the kinds its request declares** (ruling 478 amendment A, R3): each value
is of its column's kind (`Catalog.HasKinds`). A property of the data, as `DataMeets`'s fields
are, and not one `DataMeets` gives: the abstract schema of a type with no description of its
own (`AVal.top`) admits a value of another kind. A reader that loads typed data meets it. -/
def DataKinds (R : Request) (data : Catalog) : Prop := data.HasKinds R.tableKinds

/-- **An engine's run on the exact route is a result the reference allows** (#3811, ruling 478
amendments A to C). Where the checker decides the exact route for an engine `E` with lowering
`L` (`Request.exactRoute`: branch (i) with no window keys, and `E`'s approximate table within
the reference's choices at every option the plan reads), every result `E` runs for the plan
(`Engine.RunsWritten`) is one the reference allows, on data that meets the request, has its
declared kinds and the size hypothesis over `E`'s approximate table (`Rel.SmallAllI`). Of
`E` the theorem reads its table and `hS`, D77's claim about its run on branch (i)
(`Engine.SoundRuns`, which `Engine.polars_soundRuns` states for Polars).

The chain: `Engine.loweredSide_of_branchB` (the branch decision moved from the request's
catalog to the data's by `Engine.branchB_congr`), `hS`, `Rel.transfer_of_transferB`,
`Rel.allowedP_reference`. So the run rests on the verdict of the plan as the reference reads
it, for a plan the engine's table changes nothing for. The verdict under the engine's own
profile (the report's `meaning`) is reported beside it and licenses no run. -/
theorem runs_exact_allowed {E : Engine} {p : Profile} {L : Lowering p} {Fl : L.LeanFlags}
    (hS : E.SoundRuns (Engine.LoweredSide E L Fl)) {input : Json} {R : Request} {rep : Report}
    {T : Plan} (hC : Checked input R rep T) {data : Catalog} (hD : DataMeets R data)
    (hkd : DataKinds R data) (hsm : T.root.SmallAllI E.table.approx data)
    (hex : R.exactRoute E L Fl = true) {out : Relation} (hrun : E.RunsWritten data T.root out) :
    T.root.Allowed data out := by
  simp only [Request.exactRoute, hC.transform, Request.kenv_memo, Engine.exactRouteB,
    Bool.and_eq_true] at hex
  obtain ⟨⟨hb, htr⟩, -⟩ := hex
  have hK : R.kenv.Sound data :=
    R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
  rw [← Engine.branchB_congr hD.arity] at hb
  exact Rel.allowedP_reference.mp (Rel.transfer_of_transferB htr ⟨Impl.lean, Impl.lean_within _,
    hS (Engine.loweredSide_of_branchB hD.wf hK.cols hK.facts (WindowKeys.none_soundAllI _ _) hkd
      hsm hb) hrun⟩)

/-- **Polars's run on the exact route is a result the reference allows**: `runs_exact_allowed`
for Polars, whose run on branch (i) D77 trusts (`Engine.polars_soundRuns`). -/
theorem polars_runs_exact_allowed {input : Json} {R : Request} {rep : Report} {T : Plan}
    (hC : Checked input R rep T) {data : Catalog} (hD : DataMeets R data)
    (hkd : DataKinds R data) (hsm : T.root.SmallAllI Engine.polars.table.approx data)
    (hex : R.exactRoute Engine.polars Lowering.polars Lowering.polarsFlags = true)
    {out : Relation} (hrun : Engine.polars.RunsWritten data T.root out) :
    T.root.Allowed data out :=
  runs_exact_allowed Engine.polars_soundRuns hC hD hkd hsm hex hrun

/-- **Spark's run on the exact route is a result the reference allows**: `runs_exact_allowed`
for Spark, whose run on branch (i) D77 trusts (`Engine.spark_soundRuns`). -/
theorem spark_runs_exact_allowed {input : Json} {R : Request} {rep : Report} {T : Plan}
    (hC : Checked input R rep T) {data : Catalog} (hD : DataMeets R data)
    (hkd : DataKinds R data) (hsm : T.root.SmallAllI Engine.spark.table.approx data)
    (hex : R.exactRoute Engine.spark Lowering.spark Lowering.sparkFlags = true)
    {out : Relation} (hrun : Engine.spark.RunsWritten data T.root out) :
    T.root.Allowed data out :=
  runs_exact_allowed Engine.spark_soundRuns hC hD hkd hsm hex hrun

/-- **DuckDB's run on the exact route is a result the reference allows**: `runs_exact_allowed`
for DuckDB, whose run on branch (i) D77 trusts (`Engine.duckdb_soundRuns`). -/
theorem duckdb_runs_exact_allowed {input : Json} {R : Request} {rep : Report} {T : Plan}
    (hC : Checked input R rep T) {data : Catalog} (hD : DataMeets R data)
    (hkd : DataKinds R data) (hsm : T.root.SmallAllI (Engine.duckdb {} rfl).table.approx data)
    (hex : R.exactRoute (Engine.duckdb {} rfl) Lowering.duckdb Lowering.duckdbFlags = true)
    {out : Relation} (hrun : (Engine.duckdb {} rfl).RunsWritten data T.root out) :
    T.root.Allowed data out :=
  runs_exact_allowed Engine.duckdb_soundRuns hC hD hkd hsm hex hrun

/-- Every column `p` keeps is TRUE on every row of `out`, the rows of the
transformation `p` selects from. -/
def Post.HoldsOn (p : Post) (out : Relation) : Prop :=
  ∀ row ∈ postRows p.exprs p.mapping out, ∀ v ∈ row, v = .bool true

/-- Where postcondition column `j` sits once the transformation's `w`
columns are projected to `S` (`g` maps a kept column to its new place). -/
def postIndexProject (S : List Nat) (g : Nat → Nat) (w j : Nat) : Nat :=
  if j < w then g j else S.length + (j - w)

/-- The postcondition columns over the projected rows are those over the full
rows, where `S` keeps every column the conditions read and every column of
the transformation the postcondition keeps (#4641, T4). -/
theorem postRows_project {S : List Nat} {g : Nat → Nat} {p : Nat → Bool} {es : List Expr}
    {mp : List Nat} {w : Nat} {out : Relation}
    (hS : ∀ i, p i = true → S[g i]? = some i) (hes : ∀ e ∈ es, e.allFields p = true)
    (hmp : ∀ j ∈ mp, j < w → S[g j]? = some j) (hw : ∀ row ∈ out, row.length = w) :
    postRows (es.map (·.mapFields g)) (mp.map (postIndexProject S g w)) (out.map (Row.project S)) =
      postRows es mp out := by
  simp only [postRows, List.map_map]
  refine List.map_congr_left fun row hr => ?_
  have hev : es.map (fun e => (e.mapFields g).eval (Row.project S row)) = es.map (·.eval row) :=
    List.map_congr_left fun e he =>
      Expr.eval_mapFields (fun i hi => Row.project_getD (hS i hi)) (hes e he)
  simp only [Function.comp_def]
  refine List.map_congr_left fun j hj => ?_
  simp only [postIndexProject, hev]
  by_cases hjw : j < w
  · have hg := hmp j hj hjw
    have hlt : g j < (Row.project S row).length := by
      rw [Row.length_project]; exact (List.getElem?_eq_some_iff.1 hg).1
    simp only [hjw, ↓reduceIte]
    rw [getD_append_left' hlt, getD_append_left' (by rw [hw row hr]; exact hjw),
      Row.project_getD hg]
  · simp only [hjw, ↓reduceIte]
    rw [← Row.length_project S row, getD_append_right']
    have : j = row.length + (j - w) := by rw [hw row hr]; omega
    conv => rhs; rw [this]
    rw [getD_append_right']

/-- **A postcondition under a projection** holds on the projected rows,
its conditions and kept columns moved to their new places, exactly when it
holds on the full rows (#4641, T4). -/
theorem Post.holdsOn_project_iff {S : List Nat} {g : Nat → Nat} {p : Nat → Bool} {q : Post}
    {w : Nat} {out : Relation}
    (hS : ∀ i, p i = true → S[g i]? = some i) (hes : ∀ e ∈ q.exprs, e.allFields p = true)
    (hmp : ∀ j ∈ q.mapping, j < w → S[g j]? = some j) (hw : ∀ row ∈ out, row.length = w) :
    Post.HoldsOn ⟨q.exprs.map (·.mapFields g), q.mapping.map (postIndexProject S g w), q.names⟩
        (out.map (Row.project S)) ↔
      q.HoldsOn out := by
  simp only [Post.HoldsOn, postRows_project hS hes hmp hw]

/-- **A verified postcondition holds on every result the reference allows**
(`check_proved_sound`), on any data that meets the request. -/
theorem verified_holds {input : Json} {R : Request} {rep : Report} {T : Plan} {k : Nat}
    {p : Post} (h : Verified input R rep T k p) {data : Catalog} (hD : DataMeets R data) :
    ∀ out, T.root.OrderAllowed data out → p.HoldsOn out :=
  fun _ ho => check_proved_sound h.parsed h.checked hD h.transform h.post h.proved
    ⟨_, ⟨_, ho, rfl⟩, rfl⟩

/-- **A verified postcondition holds on every result the reference allows**,
whether or not the report is closed (`check_proved_allowed`), on any data
that meets the request (#4641, T1). This is how a proof hands a row fact on
to the request that reads the output; `verified_holds` speaks of the
results of an order only. -/
theorem verified_holds_allowed {input : Json} {R : Request} {rep : Report} {T : Plan} {k : Nat}
    {p : Post} (h : Verified input R rep T k p) {data : Catalog} (hD : DataMeets R data) :
    ∀ out, T.root.Allowed data out → p.HoldsOn out :=
  fun _ ho => check_proved_allowed h.parsed h.checked hD h.transform h.post h.proved ho.postRows

/-- **A selected expression of a verified postcondition is TRUE on every
row** of every result the reference allows (#4641, T1). An expression the
mapping does not select is no guarantee, and an empty mapping makes
`Post.HoldsOn` trivial, so a link to another request names its expression
this way. -/
theorem verified_selected_allowed {input : Json} {R : Request} {rep : Report} {T : Plan}
    {k : Nat} {p : Post} (h : Verified input R rep T k p) {data : Catalog} (hD : DataMeets R data)
    {i : Nat} {e : Expr} (he : p.exprs[i]? = some e) (hsel : T.root.arity data + i ∈ p.mapping) :
    ∀ out, T.root.Allowed data out → ∀ row ∈ out, e.eval row = .bool true := by
  intro out ho row hrow
  have hlen := Rel.allowed_arity hD.wf (check_transform_wf h.parsed h.checked hD h.transform) ho
    row hrow
  have hv := verified_holds_allowed h hD out ho
    (p.mapping.map ((row ++ p.exprs.map (·.eval row)).getD · .null))
    (by unfold postRows; exact List.mem_map_of_mem (List.mem_map_of_mem hrow))
    _ (List.mem_map_of_mem hsel)
  rw [← hlen] at hv
  simpa [List.getD_eq_getElem?_getD, List.getElem?_append_right, he] using hv

/-- Every column of every postcondition is proved: the report's half of
`Verdict.PROVED` (`python/src/sverify/report.py`). -/
def Report.AllProved (rep : Report) : Prop := ∀ k, ∀ e ∈ rep.ensures.getD k [], e.2.1 = true

/-- **`Verdict.PROVED`: every postcondition holds on every result the reference
allows** (#2010). Checked and every postcondition proved, on any data that
meets the request, whether or not the report is closed (`verified_holds_allowed`,
ruling 490). On an engine the statement is its
evidence line: `verified_holds_duckdb`, `verified_holds_polars`,
`verified_holds_spark`. -/
theorem verdict_proved_sound {input : Json} {R : Request} {rep : Report} {T : Plan}
    (h : Checked input R rep T) (hp : rep.AllProved) {data : Catalog} (hD : DataMeets R data) :
    ∀ out, T.root.Allowed data out →
      ∀ (k : Nat) (p : Post), R.posts[k]? = some p → p.HoldsOn out :=
  fun out hout k _ hk =>
    verified_holds_allowed { toChecked := h, post := hk, proved := hp k } hD out hout

/-- **A verified postcondition holds on DuckDB's model** (default route:
verified under the reference, lowered by `Lowering.duckdb`, default
settings), under DuckDB's report condition (`check_proved_on_duckdb`). -/
theorem verified_holds_duckdb {input : Json} {R : Request} {rep : Report} {T : Plan} {k : Nat}
    {p : Post} (h : Verified input R rep T k p) (hE : Verified.DuckDB rep R) {data : Catalog}
    (hD : DataAssumed R data T) :
    p.HoldsOn ((Lowering.duckdb.lowerRel T.root).eval data (Engine.duckdb {} rfl).impl) :=
  check_proved_on_duckdb h.parsed h.checked hD.meets h.transform h.post h.proved hD.rowsPer
    hD.small hE.1 hE.2.1 hE.2.2

/-- **A verified postcondition holds on Polars's model**, under its report
condition. `DataAssumed` asks for the bounds on rows per key, which the
sharper `check_proved_on_polars` does not need. -/
theorem verified_holds_polars {input : Json} {R : Request} {rep : Report} {T : Plan} {k : Nat}
    {p : Post} (h : Verified input R rep T k p) (hE : Verified.GuardFree rep) {data : Catalog}
    (hD : DataAssumed R data T) (hx : T.root.ExactOnB Lowering.polars = true) {r' : Rel}
    (hr : Engine.polars.lower T.root = some r') :
    p.HoldsOn (r'.eval data Engine.polars.impl) :=
  check_proved_on_polars h.parsed h.checked hD.meets h.transform h.post h.proved hD.small hE hx
    hr

/-- **A verified postcondition holds on Spark's model**, under its report
condition. The sharper form is `check_proved_on_spark`, without the bounds
on rows per key. -/
theorem verified_holds_spark {input : Json} {R : Request} {rep : Report} {T : Plan} {k : Nat}
    {p : Post} (h : Verified input R rep T k p) (hE : Verified.GuardFree rep) {data : Catalog}
    (hD : DataAssumed R data T) (hdbl : data.Dbl) (hcd : T.root.constsDblB = true)
    (hx : T.root.ExactOnB Lowering.spark = true) {r' : Rel}
    (hr : Lowering.spark.lowerRel? T.root = .ok r') : p.HoldsOn (r'.eval data Engine.spark.impl) :=
  check_proved_on_spark h.parsed h.checked hD.meets h.transform h.post h.proved hD.small hE
    hdbl hcd hx hr

/-- What a postcondition says of a result holds of it in any order. -/
theorem Post.HoldsOn.perm {p : Post} {out out' : Relation} (h : p.HoldsOn out')
    (hp : out.Perm out') : p.HoldsOn out :=
  fun row hrow => h row (((hp.map _).map _).mem_iff.mp hrow)

/-- **A plan that refines the transformation up to row order inherits its verified
postconditions** (#4641, T5): every result `s` allows, `T.root` allows in some order
(`Rel.RefinesBag`), and a postcondition speaks of rows, not their order
(`Post.HoldsOn.perm`). It carries the row facts proved of every allowed result
(`verified_holds_allowed`) and nothing about order. -/
theorem verified_holds_refining {input : Json} {R : Request} {rep : Report} {T : Plan} {k : Nat}
    {p : Post} (h : Verified input R rep T k p) {data : Catalog} (hD : DataMeets R data)
    {s : Rel} (hs : s.RefinesBag data T.root) {out : Relation} (ho : s.Allowed data out) :
    p.HoldsOn out := by
  obtain ⟨out', ho', hp⟩ := Rel.refinesBag_iff.mp hs out ho
  exact (verified_holds_allowed h hD out' ho').perm hp

/-- **An engine's run of a refining plan keeps the verified postconditions** (#4641,
T5): where the choices of the engine's table `u` are within the reference's at every option `s`
reads (`transferB`), its run (`ProfileTable.Runs`, D16's claim) is a result the reference allows for
`s`, so `verified_holds_refining` applies. `runs_exact_allowed` is the same shape for the
plan as written, on the exact route. -/
theorem verified_holds_runs_refining {input : Json} {R : Request} {rep : Report} {T : Plan}
    {k : Nat} {p : Post} (h : Verified input R rep T k p) {data : Catalog}
    (hD : DataMeets R data) {s : Rel} (hs : s.RefinesBag data T.root) {u : ProfileTable}
    (htr : transferB s Profile.reference.table u = true) {out : Relation}
    (hrun : u.Runs data s out) : p.HoldsOn out :=
  verified_holds_refining h hD hs (Rel.allowedP_reference.mp (Rel.transfer_of_transferB htr hrun))

/-- **A verified postcondition holds on an engine's run of the plan to run**
(#1787, `check_run_plan_sound`): where the checker gives a plan to run, an
engine that is sound under its side condition and translates that plan
computes rows on which the postcondition holds, closed report or not
(`verified_holds_allowed`). The data meets the request and its declared
foreign keys (`references`), which `check_inputs` checks with the other
preconditions. -/
theorem verified_holds_run_plan {input : Json} {R : Request} {rep : Report} {T : Plan} {k : Nat}
    {p : Post} (h : Verified input R rep T k p) {data : Catalog} (hD : DataMeets R data) {s : Rel}
    (hs : R.runPlanIn R.kenv = .ok s) {E : Engine} {side : Catalog → Rel → Prop}
    (hE : E.Sound side) {s' : Rel} (hl : E.lower s = some s') (hside : side data s) :
    p.HoldsOn (s'.eval data E.impl) := by
  obtain ⟨hbag, -⟩ := check_run_plan_sound h.parsed h.checked hD h.transform hs
  obtain ⟨out, hout, hp⟩ := hE.of_refinesBag hl hside hbag
  exact (verified_holds_allowed h hD out hout).perm hp

/-- **A verified postcondition holds on DuckDB's model of the plan to run**
(default route), under DuckDB's report condition, on data that meets the
request, its declared foreign keys (`references`), its bounds per key and the
size hypothesis of the plan as written. The gate gives the plan to run what
DuckDB's side condition needs (`run_plan_noRaise_duckdb`). -/
theorem verified_holds_run_plan_duckdb {input : Json} {R : Request} {rep : Report} {T : Plan}
    {k : Nat} {p : Post} (h : Verified input R rep T k p) (hE : Verified.DuckDB rep R)
    {data : Catalog} (hD : DataAssumed R data T) {s : Rel}
    (hs : R.runPlanIn R.kenv = .ok s) :
    p.HoldsOn ((Lowering.duckdb.lowerRel s).eval data (Engine.duckdb {} rfl).impl) :=
  verified_holds_run_plan h hD.meets hs Engine.duckdb_sound rfl
    (run_plan_noRaise_duckdb h.parsed h.checked hD.meets h.transform hs hD.rowsPer hD.small
      hE.1 hE.2.2)

/-- **Polars's and Spark's side condition for the plan to run, from the
report** (#2007): where the transformation is guard-free, so is the plan to
run (the `guard_free` gate), and it keeps the size hypothesis
(`Rel.optimize_small`), which is what `Engine.GuardFreeSide` asks. -/
theorem run_plan_guardFreeSide {input : Json} {R : Request} {rep : Report} {T : Plan}
    (h : Checked input R rep T) {data : Catalog} (hD : DataMeets R data)
    {s : Rel} (hs : R.runPlanIn R.kenv = .ok s)
    (hsm : T.root.Small data) (hg : rep.guardFree = true) : Engine.GuardFreeSide data s := by
  obtain ⟨-, -, hss, -, -, -, hgf⟩ := check_run_plan_sound h.parsed h.checked hD h.transform hs
  rw [(Request.check_ok (check_parse h.parsed h.checked)).guardFree] at hg
  exact Request.guardFreeSide (R := R.withRoot s) (T := { T with root := s }) (hD.withRoot s)
    (by simp [Request.withRoot, h.transform]) (hss hsm) (hgf hg)

/-- **A verified postcondition holds on Polars's model of the plan to run**
(#2007), under Polars's report condition, on data that meets the request, its
declared foreign keys (`references`) and the assumptions of
`verified_holds_polars`. Polars runs the plan to run guard-free by default. -/
theorem verified_holds_run_plan_polars {input : Json} {R : Request} {rep : Report} {T : Plan}
    {k : Nat} {p : Post} (h : Verified input R rep T k p) (hE : Verified.GuardFree rep)
    {data : Catalog} (hD : DataAssumed R data T) {s : Rel}
    (hs : R.runPlanIn R.kenv = .ok s) (hx : s.ExactOnB Lowering.polars = true) {s' : Rel}
    (hr : Engine.polars.lower s = some s') :
    p.HoldsOn (s'.eval data Engine.polars.impl) :=
  verified_holds_run_plan h hD.meets hs Engine.polars_sound hr
    (Engine.polarsSide_of (.inl ⟨hx, run_plan_guardFreeSide h.toChecked hD.meets hs hD.small hE⟩))

/-- **A verified postcondition holds on Spark's model of the plan to run**
(#2007), as `verified_holds_run_plan_polars`. -/
theorem verified_holds_run_plan_spark {input : Json} {R : Request} {rep : Report} {T : Plan}
    {k : Nat} {p : Post} (h : Verified input R rep T k p) (hE : Verified.GuardFree rep)
    {data : Catalog} (hD : DataAssumed R data T) {s : Rel}
    (hs : R.runPlanIn R.kenv = .ok s) (hdbl : data.Dbl) (hcd : s.constsDblB = true)
    (hx : s.ExactOnB Lowering.spark = true) {s' : Rel} (hr : Lowering.spark.lowerRel? s = .ok s') :
    p.HoldsOn (s'.eval data Engine.spark.impl) :=
  verified_holds_run_plan h hD.meets hs Engine.spark_sound
    (by simp [Engine.spark, hr, Except.toOption])
    ⟨hdbl, Rel.constsDbl_of_constsDblB hcd,
      .inl ⟨hx, run_plan_guardFreeSide h.toChecked hD.meets hs hD.small hE⟩⟩

/-- **A deterministic report means one result up to row order**
(`check_deterministic_sound`). -/
theorem checked_deterministic {input : Json} {R : Request} {rep : Report} {T : Plan}
    (h : Checked input R rep T) (hd : rep.deterministic = true) {data : Catalog}
    (hD : DataMeets R data) : ∀ {out : Relation}, T.root.Allowed data out →
      out.Perm (T.root.eval data) :=
  check_deterministic_sound h.parsed h.checked hD h.transform hd

/-- **A key the report marks proved is a key of every allowed result**
(`check_keys_sound_allowed`). -/
theorem checked_keys {input : Json} {R : Request} {rep : Report} {T : Plan}
    (h : Checked input R rep T) {k : List Nat} (hk : (k, true) ∈ rep.keys) {data : Catalog}
    (hD : DataMeets R data) : ∀ {out : Relation}, T.root.Allowed data out → KeyOn k out :=
  check_keys_sound_allowed h.parsed h.checked hD h.transform hk

/-- **Every issue that can happen on any order is reported**
(`check_issues_sound_all`), on the views of a join's inputs included (an
engine that pushes a condition into one input, #1484 R3), but an overflow to
`±∞` of a scalar operation under a profile other than the reference. -/
theorem checked_issues_all {input : Json} {R : Request} {rep : Report} {T : Plan}
    (h : Checked input R rep T) {data : Catalog} (hD : DataAssumed R data T) :
    ∀ p, T.root.HasIssueAll data false p →
      p ∈ rep.issues ∨ (p.1 = .infinite ∧ R.underReference = false ∧ p.2 ∉ T.root.aggArgs) :=
  check_issues_sound_all h.parsed h.checked hD.meets h.transform hD.rowsPer hD.smallAll

/-- **Every issue that can happen on `Rel.eval`'s order is reported**, one
order of `checked_issues_all`'s. -/
theorem checked_issues {input : Json} {R : Request} {rep : Report} {T : Plan}
    (h : Checked input R rep T) {data : Catalog} (hD : DataAssumed R data T) :
    ∀ p, T.root.HasIssue data false p →
      p ∈ rep.issues ∨ (p.1 = .infinite ∧ R.underReference = false ∧ p.2 ∉ T.root.aggArgs) :=
  fun p hp => checked_issues_all h hD p (Rel.hasIssueAll_of_hasIssue hp)

/-- **Where the check of the assumed issues passes, no other issue the report
marks happens** (`check_unmarked_issues_sound`, #5642): an issue that rests on
an assumed `SUM` needs no check of its own. -/
theorem checked_unmarked_issues {input : Json} {R : Request} {rep : Report} {T : Plan}
    (h : Checked input R rep T) {data : Catalog} (hD : DataAssumed R data T)
    (hok : T.root.AssumedHold data) :
    ∀ p, T.root.HasIssue data false p → p ∈ rep.issues ∧ p ∉ rep.restsOnSums :=
  check_unmarked_issues_sound h.parsed h.checked hD.meets h.transform hD.rowsPer hD.small hok

/-- **What `EngineProfile.exactRuns` claims of an engine `E` lowered by `L`**: a verified postcondition holds
on `E`'s run, on the exact route. -/
def _root_.Substrait.Engine.ExactRunsPosts (E : Engine) {q : Profile} (L : Lowering q) : Prop :=
  ∀ {input : Json} {R : Request} {rep : Report} {T : Plan} {k : Nat} {p : Post},
    Verified input R rep T k p → ∀ {data : Catalog}, DataMeets R data → DataKinds R data →
    T.root.SmallAllI E.table.approx data →
    R.exactRoute E L (Lowering.LeanFlags.native _) = true →
    ∀ {out : Relation}, E.RunsWritten data T.root out → p.HoldsOn out

/-- **What `EngineProfile.exactKeys` claims of an engine `E` lowered by `L`**: a reported key holds on `E`'s
run, on the exact route. -/
def _root_.Substrait.Engine.ExactRunsKeys (E : Engine) {q : Profile} (L : Lowering q) : Prop :=
  ∀ {input : Json} {R : Request} {rep : Report} {T : Plan},
    Checked input R rep T → ∀ {data : Catalog}, DataMeets R data → DataKinds R data →
    T.root.SmallAllI E.table.approx data →
    R.exactRoute E L (Lowering.LeanFlags.native _) = true →
    ∀ {k : List Nat}, (k, true) ∈ rep.keys →
    ∀ {out : Relation}, E.RunsWritten data T.root out → KeyOn k out

/-- `Engine.ExactRunsPosts` of an entry's engine and lowering. Without a lowering no run is exact. -/
def _root_.Substrait.EngineEntry.ExactRunsPosts (e : EngineEntry) : Prop :=
  match e.lowered with
  | none => False
  | some l => e.engine.ExactRunsPosts l.lowering

/-- `Engine.ExactRunsKeys` of an entry's engine and lowering. -/
def _root_.Substrait.EngineEntry.ExactRunsKeys (e : EngineEntry) : Prop :=
  match e.lowered with
  | none => False
  | some l => e.engine.ExactRunsKeys l.lowering

/-- **A verified postcondition holds on Polars's run, on the exact route** (#3811, ruling 478):
`polars_runs_exact_allowed`, then `check_proved_allowed`. It rests on the verdict of the plan
as the reference reads it; the verdict under Polars's own profile licenses no run. -/
theorem verified_polars_runs_exact {input : Json} {R : Request} {rep : Report} {T : Plan}
    {k : Nat} {p : Post} (hV : Verified input R rep T k p) {data : Catalog}
    (hD : DataMeets R data) (hkd : DataKinds R data)
    (hsm : T.root.SmallAllI Engine.polars.table.approx data)
    (hex : R.exactRoute Engine.polars Lowering.polars Lowering.polarsFlags = true)
    {out : Relation} (hrun : Engine.polars.RunsWritten data T.root out) : p.HoldsOn out :=
  check_proved_allowed hV.parsed hV.checked hD hV.transform hV.post hV.proved
    (Rel.Allowed.postRows (polars_runs_exact_allowed hV.toChecked hD hkd hsm hex hrun))

/-- **A reported key holds on Polars's run, on the exact route** (#3811, ruling 478):
`polars_runs_exact_allowed`, then `check_keys_sound_allowed`. -/
theorem keys_polars_runs_exact {input : Json} {R : Request} {rep : Report} {T : Plan}
    (hC : Checked input R rep T) {data : Catalog} (hD : DataMeets R data)
    (hkd : DataKinds R data) (hsm : T.root.SmallAllI Engine.polars.table.approx data)
    (hex : R.exactRoute Engine.polars Lowering.polars Lowering.polarsFlags = true)
    {k : List Nat} (hk : (k, true) ∈ rep.keys) {out : Relation}
    (hrun : Engine.polars.RunsWritten data T.root out) : KeyOn k out :=
  check_keys_sound_allowed hC.parsed hC.checked hD hC.transform hk
    (polars_runs_exact_allowed hC hD hkd hsm hex hrun)

/-- **A verified postcondition holds on Spark's run, on the exact route** (#5021, ruling 553):
`spark_runs_exact_allowed`, then `check_proved_allowed`, as `verified_polars_runs_exact`. It
rests on the verdict of the plan as the reference reads it; the verdict under Spark's own
profile licenses no run. -/
theorem verified_spark_runs_exact {input : Json} {R : Request} {rep : Report} {T : Plan}
    {k : Nat} {p : Post} (hV : Verified input R rep T k p) {data : Catalog}
    (hD : DataMeets R data) (hkd : DataKinds R data)
    (hsm : T.root.SmallAllI Engine.spark.table.approx data)
    (hex : R.exactRoute Engine.spark Lowering.spark Lowering.sparkFlags = true)
    {out : Relation} (hrun : Engine.spark.RunsWritten data T.root out) : p.HoldsOn out :=
  check_proved_allowed hV.parsed hV.checked hD hV.transform hV.post hV.proved
    (Rel.Allowed.postRows (spark_runs_exact_allowed hV.toChecked hD hkd hsm hex hrun))

/-- **A reported key holds on Spark's run, on the exact route** (#5021, ruling 553):
`spark_runs_exact_allowed`, then `check_keys_sound_allowed`. -/
theorem keys_spark_runs_exact {input : Json} {R : Request} {rep : Report} {T : Plan}
    (hC : Checked input R rep T) {data : Catalog} (hD : DataMeets R data)
    (hkd : DataKinds R data) (hsm : T.root.SmallAllI Engine.spark.table.approx data)
    (hex : R.exactRoute Engine.spark Lowering.spark Lowering.sparkFlags = true)
    {k : List Nat} (hk : (k, true) ∈ rep.keys) {out : Relation}
    (hrun : Engine.spark.RunsWritten data T.root out) : KeyOn k out :=
  check_keys_sound_allowed hC.parsed hC.checked hD hC.transform hk
    (spark_runs_exact_allowed hC hD hkd hsm hex hrun)

/-- **A verified postcondition holds on DuckDB's run, on the exact route** (#5021, ruling 553):
`duckdb_runs_exact_allowed`, then `check_proved_allowed`, as `verified_polars_runs_exact`. It
rests on the verdict of the plan as the reference reads it, the portable one; DuckDB's own
verdict licenses a run of its own, by another route (ruling F375). The theorem is about
`Engine.duckdb {}`, DuckDB's default settings. -/
theorem verified_duckdb_runs_exact {input : Json} {R : Request} {rep : Report} {T : Plan}
    {k : Nat} {p : Post} (hV : Verified input R rep T k p) {data : Catalog}
    (hD : DataMeets R data) (hkd : DataKinds R data)
    (hsm : T.root.SmallAllI (Engine.duckdb {} rfl).table.approx data)
    (hex : R.exactRoute (Engine.duckdb {} rfl) Lowering.duckdb Lowering.duckdbFlags = true)
    {out : Relation} (hrun : (Engine.duckdb {} rfl).RunsWritten data T.root out) : p.HoldsOn out :=
  check_proved_allowed hV.parsed hV.checked hD hV.transform hV.post hV.proved
    (Rel.Allowed.postRows (duckdb_runs_exact_allowed hV.toChecked hD hkd hsm hex hrun))

/-- **A reported key holds on DuckDB's run, on the exact route** (#5021, ruling 553):
`duckdb_runs_exact_allowed`, then `check_keys_sound_allowed`. -/
theorem keys_duckdb_runs_exact {input : Json} {R : Request} {rep : Report} {T : Plan}
    (hC : Checked input R rep T) {data : Catalog} (hD : DataMeets R data)
    (hkd : DataKinds R data) (hsm : T.root.SmallAllI (Engine.duckdb {} rfl).table.approx data)
    (hex : R.exactRoute (Engine.duckdb {} rfl) Lowering.duckdb Lowering.duckdbFlags = true)
    {k : List Nat} (hk : (k, true) ∈ rep.keys) {out : Relation}
    (hrun : (Engine.duckdb {} rfl).RunsWritten data T.root out) : KeyOn k out :=
  check_keys_sound_allowed hC.parsed hC.checked hD hC.transform hk
    (duckdb_runs_exact_allowed hC hD hkd hsm hex hrun)

end Substrait.ContractCheck

/-! ## Worked examples

The compiled checker computes each report below, which is the strength every
user's report has; the kernel does not run `check` (it reaches `partial def`s,
and every real report comes from the compiled checker anyway). Each engine
statement's model side has a kernel-checked evaluation example:
`Engine.duckdb_contract_example`, `Engine.polars_contract_example`,
`Engine.spark_contract_example` (and `Engine.example_contract` for the
reference). -/

namespace Substrait.ContractCheck.Worked

open Lean (Json)

/-- `tests/contracts/int_division.json`: an integer division whose
postcondition `q >= 0` the checker proves. -/
def intDivision : String := include_str "../tests/contracts/int_division.json"

/-- The request and the report on `intDivision`, by the compiled checker. -/
def intDivisionChecked : Except String (Request × Report) :=
  letI : Boxes.Ambient := Boxes.Ambient.none
  match Json.parse intDivision with
  | .ok j => do return (← parse j, ← check j)
  | .error e => .error e

-- Checked, a transformation and postcondition 0, proved, under the
-- reference (no `profile`), no issues, guard-free: `Verified` and both report
-- conditions, so `verified_holds_duckdb`, `verified_holds_polars` and
-- `verified_holds_spark` speak of it.
#guard match intDivisionChecked with
  | .ok (R, rep) => R.transform.isSome && R.posts[0]?.isSome && R.underReference &&
      (rep.ensures.getD 0 []).all (·.2.1) && rep.issues.isEmpty && rep.guardFree
  | .error _ => false

/-- `tests/contracts/open_measure.json`: a `QUANTILE_CONT` of `x` beside a group
key, on a table whose preconditions are `k >= 0` and `0 <= x <= 100`, whose
postcondition `k >= 0` on the key the checker proves (ruling 490, A9). -/
def openMeasure : String := include_str "../tests/contracts/open_measure.json"

/-- The request and the report on `openMeasure`, by the compiled checker. -/
def openMeasureChecked : Except String (Request × Report) :=
  letI : Boxes.Ambient := Boxes.Ambient.none
  match Json.parse openMeasure with
  | .ok j => do return (← parse j, ← check j)
  | .error e => .error e

-- Checked and proved, with an open measure (not closed), under the reference,
-- no issues, guard-free: `verdict_proved_sound` and the engine statements speak
-- of a report that is not closed (ruling 490).
#guard match openMeasureChecked with
  | .ok (R, rep) => R.transform.isSome && R.posts[0]?.isSome && R.underReference &&
      (rep.ensures.getD 0 []).all (·.2.1) && !rep.closed && rep.issues.isEmpty && rep.guardFree
  | .error _ => false

end Substrait.ContractCheck.Worked
