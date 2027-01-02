import Lean.Data.Json
import Sverify.Core.Observations
import Sverify.Core.AllowedP
import Sverify.Core.Profile

/-!
# The table machinery every engine shares (#444, #1189)

An engine's choices are a `ProfileTable` and its observation rows an
`ObsTable` (both in the core). This module holds what every engine's tables
are written and reported with: the rows' constructors (`ObsRow.native`,
`ObsRow.shimmed`, `ObsRow.upTo`, …) and their evidence, what reruns give
(`withReruns`), `EngineProfile`, the tables the checker reports per profile,
their well-formedness checks (`EngineProfile.rowsWf`, `EngineProfile.leCore`),
and the JSON the checker reports a table in (`profileRowsJson`). Each engine's
own tables are in its package (`Sverify.DuckDB.Tables`, `Sverify.Polars.Tables`,
`Sverify.Spark.Tables`).
-/

namespace Substrait

/-! ## Rows and their evidence -/

/-- The core's rows at every option outside `slice`: not characterized. -/
def uncharacterized (slice : List String) : List (Option String × String × Choice) :=
  (options.filter fun o => !slice.contains o.id).map fun o => (none, o.id, .loose o.core)

/-- The options the prototype slice characterizes. -/
def prototypeSlice : List String :=
  ["overflow", "on_division_by_zero", "on_domain_error", "division_type", "min_mod_neg_one",
   "rounding", "nan_creation", "zero_sign", "round_zero_sign", "pow_one_inf", "nan_kind", "nan_order",
   "nan_equality", "sum_order", "avg_int_result", "empty_group_aggregates", "null_order", "clustered",
   "tie_order", "tie_pick", "negative_start", "zero_start", "case_sensitivity", "string_positions",
   "float_overflow", "stat_algo", "quantile_interp", "decimal_rescale",
   "window_sum_algo", "list_null_order", "float_to_int", "null_handling", "agg_nulls", "date_range",
   "substring_range", "distribution", "stat_degenerate", "non_ascii_text"]

/-- The theorems of the package `float-bounds` (Mathlib, kept out of the core)
that rows name as evidence. The core cannot see them: `float-bounds/FloatBridge/Cited.lean` checks
these names there, and `tests/test_float_bounds.py` that the two lists agree. -/
def floatBoundsTheorems : List String :=
  ["FloatBounds.StdModel.epsilon_sum", "FloatBounds.StdModel.epsilon_avg",
   "FloatBounds.StdModel.epsilon_sum_rel", "FloatBounds.StdModel.epsilon_avg_rel",
   "FloatBounds.StdModel.core_var_chan", "FloatBounds.StdModel.core_cov_chan",
   "FloatBounds.StdModel.core_corr_chan", "FloatBounds.StdModel.epsilon_sum_cr",
   "FloatBounds.StdModel.epsilon_avg_cr", "FloatBounds.StdModel.epsilon_var_cr",
   "FloatBounds.StdModel.epsilon_stddev_cr",
   "FloatBounds.StdModel.epsilon_cov_cr", "FloatBounds.StdModel.core_var_polars",
   "FloatBounds.StdModel.epsilon_var_polars", "FloatBounds.StdModel.epsilon_stddev_polars",
   "FloatBounds.StdModel.core_cov_polars", "FloatBounds.StdModel.core_corr_polars",
   "FloatBounds.StdModel.core_var_spark", "FloatBounds.StdModel.epsilon_var_spark",
   "FloatBounds.StdModel.epsilon_stddev_spark", "FloatBounds.StdModel.core_cov_spark",
   "FloatBounds.StdModel.epsilon_cov_spark", "FloatBounds.StdModel.core_corr_spark",
   "FloatBounds.StdModel.TreeSum.sign",
   "FloatBounds.StdModel.TreeSum.avg_sign"]

/-- The axioms the theorems of `floatBoundsTheorems` rest on, which a manifest that cites one lists
(`with_axioms%`). `float-bounds/FloatBridge/Cited.lean` computes them and fails on any other. -/
def floatBoundsAxioms : List String := ["Classical.choice", "Quot.sound", "propext"]

/-- Evidence from the facts or tests `ids`, none where empty. -/
def Evidence.ofIds (ids : List String) : Evidence := if ids.isEmpty then .none else .tested ids

/-- The engine refines the reference as it is: natively, or, at an error-side
option, on the reference's non-raising domain. -/
def ObsRow.native (ids : List String) : ObsRow := { cls := .refines, evidence := .ofIds ids }

/-- The engine refines the reference after the shim `shim`, which does what
`text` says (a route line prints it). -/
def ObsRow.shimmed (shim text : String) (ids : List String) : ObsRow :=
  { cls := .refines, shim := some shim, shimText := text, evidence := .ofIds ids }

/-- The engine refines the reference up to `q`. -/
def ObsRow.upTo (q : Obs) (ids : List String) : ObsRow :=
  { cls := .refinesUpTo, q, evidence := .ofIds ids }

/-- Within the bound named `b` of a result the reference allows. A row constructor:
it states the class and the bound and proves nothing. A row is proved where `proved`
names its theorem (`fsumOrder`, `fsumRounding`, the `stat_algo` rows by
`StdModel.core_var_chan` and `core_var_polars`), tested on the facts `ids`
otherwise, and tracked by an issue where neither (`tracking`). -/
def ObsRow.approxWithin (b : String) (ids : List String) : ObsRow :=
  { cls := .approx, q := { floats := .within b }, evidence := .ofIds ids }

/-- The row, proved by the theorem `thm` (`engines/polars/Sverify/Polars/Shims.lean`),
whose trusted model rests on the row's facts. -/
def ObsRow.proved (r : ObsRow) (thm : String) : ObsRow :=
  { r with evidence := .proved thm (match r.evidence with | .tested ids _ | .probed ids _ => ids | _ => []) }

/-- The row, its evidence and its reruns' not proved, with the issue `n` that
tracks their proof (#1131): `EngineProfile.tracked` requires one. -/
def ObsRow.tracking (r : ObsRow) (n : Nat) : ObsRow :=
  { r with evidence := r.evidence.tracking n, rerunEvidence := r.rerunEvidence.tracking n }

/-- The row, its note naming the theorem `thm`, which proves the row's value where no
theorem covers the SQL or the engine calls that run. The row's own evidence stays tested, and a
plan's label takes its facts as given (`Evidence.given`). -/
def ObsRow.valueBy (r : ObsRow) (thm : String) : ObsRow :=
  { r with note := s!"`{thm}` proves the value. What runs on the engine is tested." }

/-- The row, its note naming the theorem `thm`, which is about the row's guard and does
not prove its value (`Shim.makes_infinite`, `Shim.sum_unexplained`). The row stays tested. -/
def ObsRow.guardBy (r : ObsRow) (thm : String) : ObsRow :=
  { r with note := s!"`{thm}` is about the guard. What runs on the engine is tested." }

/-- Spark's and Polars's `quantile_interp` row, a named exception (ruling 319): the
writer's neighbours are trusted, so the row is tested and not proved. A proof, if one
is wanted, comes after 1.0 (ruling 319 Q4), with the two engines' other tested rows
(#2544). `engine` is the possessive name and `fact` its quantile fact. -/
def ObsRow.quantGuard (engine fact : String) : ObsRow :=
  { (ObsRow.shimmed "quantile_guard"
      "a continuous quantile written from its exact neighbours" [fact,
      "tests/test_aggregate.py::test_a_continuous_quantiles_neighbours_are_the_references"]).tracking
      2544 with
    note := s!"The writer takes the exact neighbours of `(n − 1)·q` from the sorted values (the decimal `q` read exactly, `contNeighbours`) and writes `lo + (hi − lo) · w` as {engine} own `LINEAR_DIFF` ({fact}), kept between the neighbours, which its rounding may leave by an ulp; a `-∞` lower neighbour below an upper one that is not NaN is written as `-∞` (the engine's value is NaN there) and a `+∞` below a finite upper neighbour (the difference overflowed) as the lower neighbour, all between the neighbours whatever the engine computes (`Shim.quant_diff_guard`; `quant_diff_nan_of` and `quant_diff_posInf_of` show these are the only sources of the two values); `-∞` beside `+∞` raises, as the portable semantics does (#561). That the neighbours are the group's non-NULL values at the 0-based ranks `⌊(n−1)q⌋` and `⌈(n−1)q⌉` in the portable profile's order is trusted, as is the code that forms the value: the verdict rests on the writer's quantile translation, which no proof covers (#2824, `Shim.quant_diff_guard` covers the correction alone)." }

/-- A double `SUM` or `AVG`'s `sum_order` row: within the plan's bound of the
reference's correctly rounded sum, in each run (`StdModel.epsilon_sum_cr`, D25);
`ids` are the facts behind it, `rerunIds` those behind its run-to-run variation. -/
def ObsRow.fsumOrder (ids rerunIds : List String) (note : String := "") : ObsRow :=
  ({ ObsRow.approxWithin "plan" ids with
    note, rerun := some { floats := .within "plan" },
    rerunEvidence := .proved "FloatBounds.StdModel.epsilon_sum_cr" rerunIds }).proved
    "FloatBounds.StdModel.epsilon_sum_cr"

/-- A double `SUM` or `AVG`'s `rounding` row: the standard model
(`FloatBounds.StdModel`) holds of every rounding to nearest, whatever its tie
rule, so `StdModel.epsilon_sum_cr` (and `epsilon_avg_cr` for `AVG`) bounds the
engine's additions, each rounded, against the reference's sum, rounded once,
within the plan's bound. `ids` are the facts that the engine's additions round
to nearest and that its order is one `StdModel.Summed` covers; `note` says how. -/
def ObsRow.fsumRounding (ids : List String) (note : String) : ObsRow :=
  ({ ObsRow.approxWithin "plan" ids with note }).proved "FloatBounds.StdModel.epsilon_sum_cr"

/-! ## Reruns and engine profiles -/

/-- The options whose functions an engine computes row by row, or exactly
whatever the order (integer sums, a placement a key fixes, a sorted
quantile): every run gives the same result, as each row's facts were probed
to give, where `rerun` is not set already. The others stay unknown.

For `nan_creation` and `float_overflow` the statement is that two runs that finish
agree. The order of a double `SUM`'s additions decides whether it overflows on the
way, so one of the two may raise: on DuckDB, the sum of 1.7e308, 1.7e308 and -inf is
-inf in 4 of its 6 orders and raises in 2 (ruling 521 O2). A run that raises returns
and stores nothing. -/
def rerunExact : List String :=
  ["overflow", "on_division_by_zero", "on_domain_error", "division_type", "min_mod_neg_one",
   "rounding", "nan_creation", "float_overflow", "negative_start", "zero_start", "case_sensitivity",
   "string_positions", "avg_int_result", "empty_group_aggregates", "null_order",
   "quantile_interp", "decimal_rescale",
   -- Functions of each row's values, or a total order with the NaNs one class (ruling 291).
   "float_to_int", "nan_equality", "nan_order", "null_handling", "pow_one_inf",
   "round_zero_sign",
   -- Whether an aggregate keeps a NULL element: a function of the values it reads.
   "agg_nulls"]

/-- The issue that tracks the proof that reruns give what a row says (D20):
#3638 (#900, the Engine object's, closed without it). -/
def rerunIssue : Nat := 3638

/-- Each row with what reruns give: exact where `rerunExact` says so, with the
row's facts as evidence; a variation keeps its own. -/
def withReruns (obs : ObsTable) : ObsTable :=
  obs.map fun (g, o, r) =>
    -- A row's correctness theorem is no evidence for its reruns: keep its
    -- facts, tested, and the issue that tracks the proof of reruns (`rerunIssue`).
    let ev := match r.evidence with
      | .proved _ ids => Evidence.tested ids (some rerunIssue) | e => e
    match r.rerun with
    | some _ => (g, o, if r.rerunEvidence == .none then { r with rerunEvidence := ev } else r)
    | none =>
      -- A sum's sign of zero is the row's own; a group key's or `min`'s zero is
      -- the one seen first, or the platform's: not settled here.
      -- Exact only with evidence: a row without facts stays unknown.
      if ev != .none && (rerunExact.contains o || (o == "zero_sign" && g == some "fp.arith")) then (g, o, { r with rerun := some Obs.exact, rerunEvidence := ev })
      else (g, o, r)

/-- What two runs of an engine give at an option (D20, ruling 291): the same result up to
an observation (`Obs.exact` where every run gives the same one), or `open`, where a rerun
may give another kind of value (NULL or NaN against a number), which no lens absorbs. -/
inductive RerunStmt where
  | upTo (q : Obs)
  | «open»
  deriving Repr, DecidableEq

/-- Rerun statements at options where the engine has no observation row, by group (or
`none`: every group) and option, each with its evidence (ruling 291). They sit beside
the rows and are read with them (`EngineProfile.rerunAt?`). -/
abbrev RerunTable := List (Option String × String × RerunStmt × Evidence)

/-- Every run gives the same result at `(g, o)`, as the facts `ids` show: tested, with
the issue that tracks the proof of reruns (`rerunIssue`). -/
def rerunExactOn (g : Option String) (o : String) (ids : List String) :
    Option String × String × RerunStmt × Evidence :=
  (g, o, .upTo Obs.exact, .tested ids (some rerunIssue))

/-- Two runs give the same zero up to its sign at `(g, o)`: the engine picks a member of the
class of equal zeros by row order or partitioning, as the facts `ids` show (D47 rule 1, as
amended; ruling 301). -/
def rerunOneZeroOn (g : Option String) (o : String) (ids : List String) :
    Option String × String × RerunStmt × Evidence :=
  (g, o, .upTo { zeros := .canon }, .tested ids (some rerunIssue))

/-- What a shim costs at run time. -/
inductive ShimCost
  /-- A written argument or keyword (`NULLS LAST`, `nulls_last=True`): free. -/
  | argument
  /-- An extra expression per row or group (a `CASE`, a cast). -/
  | expression
  /-- An extra sort. -/
  | sort
  deriving Repr, DecidableEq

def ShimCost.name : ShimCost → String
  | .argument => "argument" | .expression => "expression" | .sort => "sort"

/-- A name as the checker reports it, without the `Substrait` namespace. -/
def reportedName (n : Lean.Name) : String :=
  (n.replacePrefix `Substrait .anonymous).toString

/-- How often the engine reads its clock for `CURRENT_TIMESTAMP` and `CURRENT_DATE`, by the engine
fact that says so. -/
inductive ContextFact where
  /-- Once for each statement, so a plan may read it as one row. -/
  | perStatement : String → ContextFact
  /-- Each call may give a value of its own, so a plan that reads it is refused. -/
  | refused : String → ContextFact
  deriving Repr, DecidableEq

/-- A value of an engine setting, a text in lower case. -/
inductive SettingValue where
  | flag (b : Bool)
  | text (s : String)
  deriving Repr, DecidableEq

/-- What sverify does with a session whose setting has another value than the facts hold under. -/
inductive SettingAction where
  | refuse
  | warn
  deriving Repr, DecidableEq

/-- An engine setting that the engine's facts hold under. -/
structure EngineSetting where
  name : String
  /-- The values the facts hold under. -/
  expected : List SettingValue
  action : SettingAction := .refuse
  /-- What the setting changes, for the message. -/
  affects : String
  /-- The options it changes: a plan that relies on none of them only warns. Empty where every plan
  relies on it. -/
  options : List String := []
  deriving Repr, DecidableEq

/-- A function that the engine refuses. With neither facts nor an issue it is refused for good. -/
structure RefusedFunction where
  /-- The function, by its name in a plan. -/
  name : String
  /-- Why, as a user reads it. -/
  reason : String
  /-- The facts that show it. -/
  ids : Option (List String) := none
  /-- The issue of sverify's that tracks it. -/
  issue : Option Nat := none
  deriving Repr, DecidableEq

/-- Which functions the engine runs that not every engine runs, and which it refuses. A plan with a
function it refuses is refused on the engine. What the lowering refuses is another matter: there it has
no entry that sverify proved, and the engine may still run the function. Python checks the names against
sverify's functions. -/
structure EngineFunctions where
  /-- Scalar functions and aggregates, by their name in a plan. -/
  extra : List String := []
  /-- Functions it runs over a window's frame. -/
  window : List String := []
  /-- The raising checks it runs, by the start of their message. -/
  guards : List String := []
  /-- Functions it refuses. -/
  refused : List RefusedFunction := []
  deriving Repr, DecidableEq

/-- A setting's value is a Boolean or a text of JSON. -/
instance : Lean.ToJson SettingValue := ⟨fun | .flag b => .bool b | .text s => .str s⟩

instance : Lean.FromJson SettingValue where
  fromJson?
    | .bool b => .ok (.flag b)
    | .str s => .ok (.text s)
    | j => .error s!"{j.compress} is no Boolean and no text"

deriving instance Lean.ToJson, Lean.FromJson for ContextFact, SettingAction, EngineSetting,
  RefusedFunction, EngineFunctions

/-- The first element of the list that comes again later. -/
private def twice? [BEq α] : List α → Option α
  | [] => none
  | x :: xs => if xs.contains x then some x else twice? xs

/-- Why the statement is wrong, by its key in a manifest, or none. -/
def EngineFunctions.problem? (f : EngineFunctions) : Option String :=
  let dup (key : String) (xs : List String) : Option String :=
    (twice? xs).map fun x => s!"functions.{key}: {x}: stated twice"
  dup "extra" f.extra <|> dup "window" f.window <|> dup "guards" f.guards <|>
    dup "refused" (f.refused.map (·.name)) <|>
    f.refused.findSome? fun r =>
      let why : Option String :=
        if f.extra.contains r.name || f.window.contains r.name then some "a function the engine runs"
        else if r.reason.isEmpty then some "no reason"
        else if r.ids.any fun ids => ids.isEmpty || ids.contains "" then
          some "ids names no fact; write null"
        else if r.issue == some 0 then some "issue 0 is no issue; write null" else none
      why.map (s!"functions.refused: {r.name}: " ++ ·)

/-- Why the settings are wrong, by their key in a manifest, or none. -/
def settingsProblem? (ss : List EngineSetting) : Option String :=
  (twice? (ss.map (·.name))).map (s!"settings: {·}: stated twice") <|>
    ss.zipIdx.findSome? fun (s, i) =>
      if s.expected.isEmpty then some s!"settings[{i}]: {s.name}: expects no value"
      else (s.options.find? fun o => (OptionSpec.find? o).isNone).map fun o =>
        s!"settings[{i}]: {o}: an option this sverify does not know"

/-- The numbers of a release's version, as `2.0.1`; none for any other text. -/
def releaseOf? (v : String) : Option (List Nat) := (v.splitOn ".").mapM (·.toNat?)

/-- Is `a` a lower release than `b`? A number that is left out is 0. -/
def releaseLt : List Nat → List Nat → Bool
  | _, [] => false
  | [], b => b.any (· != 0)
  | a :: as, b :: bs => a < b || (a == b && releaseLt as bs)

#guard releaseLt [2, 0] [2, 0, 1] && !releaseLt [2, 0] [2, 0, 0] && releaseLt [9, 40] [10] &&
  !releaseLt [10] [9, 40] && !releaseLt [2, 0, 1] [2]
#guard releaseOf? "10.41.102" == some [10, 41, 102] && (releaseOf? "2.0rc1").isNone

/-- Why `range` isn't one that holds the versions `vs`, or none. -/
def rangeProblem? (range : Option (String × String)) (vs : List String) : Option String := do
  let (lo, hi) ← range
  let key := "header.version_range"
  match releaseOf? lo, releaseOf? hi with
  | some l, some h =>
    if !releaseLt l h then some s!"{key}: {lo} is not below {hi}"
    else (vs.find? fun v => match releaseOf? v with
      | some v => releaseLt v l || !releaseLt v h
      | none => true).map fun v => s!"{key}: {v}, a version of header.versions, is not from {lo} to below {hi}"
  | none, _ => some s!"{key}: {lo}: no release's version"
  | _, none => some s!"{key}: {hi}: no release's version"

#guard (rangeProblem? none ["2.0.0"]).isNone && (rangeProblem? (some ("10.41", "11")) ["10.41.102", "10.42"]).isNone
#guard [("11", "10.41"), ("10.42", "11"), ("10", "10.42"), ("x", "11")].all fun r =>
  (rangeProblem? (some r) ["10.41.102", "10.42"]).isSome

/-- A profile's choice table and observation rows as the checker reports
them, with its shims' costs and where it executes. An engine's are derived
from its registry entry (`EngineEntry.rows`, `engines/Sverify/Engines/Entry.lean`),
which holds the engine and the proof that it is sound; Substrait's
(`Realize.sources`) has no engine. It is neither an engine nor a `Profile`:
the rename to `ProfileRows` is pending (ruling 143), after the modules that
read it now (`Epsilon`, `EngineRobust`, `Realize`) have landed their open
changes. -/
structure EngineProfile where
  table : ProfileTable
  obs : ObsTable
  /-- Each shim of `obs`, by name, with its cost. -/
  shims : List (String × ShimCost) := []
  /-- Where the engine executes, as `--options` reports it (`"streaming"`,
  `"batch"`), or empty. -/
  executes : String := ""
  /-- Later versions the profile holds at (D70, ruling 199): each version's record exists, and
  every fact that a lowering, a shim or a check reads matched there or is superseded on the error
  side. The first of `table.version :: alsoProbed` is the one the tables were written at. -/
  alsoProbed : List String := []
  /-- The versions the profile holds at, for an engine whose version moves on its own, as a hosted
  service's does: the lowest, and the first above it. None: Python derives a range from the probed
  versions (D70). -/
  versionRange : Option (String × String) := none
  /-- What the engine's clock gives a plan that reads it. None: nothing says, and such a plan is
  refused. -/
  context : Option ContextFact := none
  /-- The functions it runs or refuses beside its lowering. -/
  functions : EngineFunctions := {}
  /-- The settings its facts hold under. -/
  settings : List EngineSetting := []
  /-- Functions the engine has no expression for, by Substrait name, with the
  facts that say so: a plan that calls one is refused there. -/
  missing : List (String × List String) := []
  /-- The facts that the engine's doubles call the reference's `libm`, empty where they don't. With
  one, every elementary function without an entry in `elemUlps` is the reference's value,
  bit for bit; otherwise it has no bound (`Epsilon.opExtra`). No default: every
  engine's rows state it, from a fact (ruling 409). -/
  sameLibm : List String
  /-- The theorem that covers the engine's exact run, none where there is none. An exact run is a
  run, on any route, of a plan on the engine's exact route (`Request.exactRoute`) as written: it
  meets the contract (`ContractCheck.verified_polars_runs_exact` for Polars), and the route's line
  names the theorem (#3811, ruling 478 amendment H). No default: each engine states it (ruling 419,
  1c). -/
  exactRuns : Option Lean.Name
  /-- The theorem that the keys reported of a plan hold of such a run too. None: a run with reported
  keys names no theorem. -/
  exactKeys : Option Lean.Name := none
  /-- Does a verdict under the engine's own semantics (`semantics=` its name) stand for the
  engine's own run? The SQL is read with the engine's meaning, checked under its profile, and run
  as written (ruling 375, S1 and S2). It says how sverify runs the engine, so no table decides it
  (ruling 451, Z2): Spark has a lift with its own meaning and no such run. Where it is false, a run
  is the portable route's and cites the portable verdict. No default: each engine states it. -/
  ownVerdict : Bool
  /-- The engine's elementary functions that are not the reference's: for
  `exp`, `ln`, `log10`, `log2`, `logb` (`log(b, x)`), `sin`, `cos`, `tan`, `asin`,
  `acos`, `atan`, `pow` and `atan2`, S + R in ulps, at least 0, the engine's distance from the exact value
  (from its source) plus the reference's (ruling 132). The plan's bound adds
  twice this per call; `exp`'s, by `rule_exp`, only up to 2.
  For `exp` the reference's R counts as 1: the rule needs at most one ulp on each side, and this field
  holds only the sum.
  Without `sameLibm`, `logb`, `pow` and `atan2` may
  be left out, and a plan that calls one then has no bound (`elemBounded`). -/
  elemUlps : List (String × Rat) := []
  /-- What reruns give at options without an observation row (ruling 291). -/
  reruns : RerunTable := []
  /-- Does nothing vouch for the proofs behind the profile? So for a manifest from outside whose build
  didn't check them, or that rests on an axiom sverify doesn't trust (`Manifest.granted`): no route
  on the engine is proved (ruling 576, M12). -/
  unvouched : Bool := false

def EngineProfile.name (e : EngineProfile) : String := e.table.name

/-- Which member of its class the value of an ungrouped or grouped `first` or `last` is, where the
pick holds a list or a struct with a double, or a `FLOAT` in an order: DuckDB gives the canonical
one, so `[-0.0]` comes back as `[0.0]` (duckdb-first-last-ties). The statements read `tie_pick`
there (`AggFn.TieOpen`), which every `first` meets; the checker adds this one by the value's kind
(`Epsilon.pickReads`, ruling 655, F1). -/
def pickMemberOptions : List (String × String × List Behaviour) := [("agg.first", "zero_sign", [])]

/-- What reruns of `e` give at option `o` in group `g` (ruling 291): the statement at the
group, from its observation row or else from `reruns`; where the engine has no row at the
group, the option-wide one, read the same way. None where nothing says. At `pickMemberOptions`
only the group's own statement counts: an option-wide one written before a pick read the option says
nothing of picks. -/
def EngineProfile.rerunAt? (e : EngineProfile) (g o : String) : Option (RerunStmt × Evidence) :=
  let rowAt (k : Option String) : Option ObsRow :=
    (e.obs.find? fun (g', o', _) => g' == k && o' == o).map (·.2.2)
  let own (k : Option String) : Option (RerunStmt × Evidence) :=
    ((rowAt k).bind fun r => r.rerun.map fun q => (RerunStmt.upTo q, r.rerunEvidence)) <|>
      (e.reruns.find? fun (g', o', _) => g' == k && o' == o).map fun (_, _, s, ev) => (s, ev)
  if (rowAt (some g)).isSome || pickMemberOptions.any (fun (g', o', _) => g' == g && o' == o) then
    own (some g)
  else own (some g) <|> own none

/-- The cost of the shim `name` of `e`, if `e` has it. -/
def EngineProfile.shimCost? (e : EngineProfile) (name : String) : Option ShimCost :=
  e.shims.lookup name

/-- The engine named `name` among `es`. -/
def engineNamed? (es : List EngineProfile) (name : String) : Option EngineProfile :=
  es.find? (·.name == name)

/-- An engine's observation rows: well-formed, at options of the catalogue,
one per group and option. -/
def ObsTable.wf (t : ObsTable) : Bool :=
  t.all (fun (_, o, r) => r.wf && (OptionSpec.find? o).isSome) &&
    nodupB (t.map fun (g, o, _) => (g, o))

/-- An engine's rows: well-formed, at options the slice characterizes, and
its table within the core's (`EngineProfile.leCore`). `#check_engine_profiles`
evaluates it for a profile from outside; this repository's are proved. -/
def EngineProfile.rowsWf (e : EngineProfile) : Bool :=
  e.obs.wf && e.obs.all (fun (_, o, _) => prototypeSlice.contains o) && rerunsWf e
where
  /-- Rerun statements at options of the catalogue, one per group and option, each with
  evidence, and none where the observation row states its reruns already. -/
  rerunsWf (e : EngineProfile) : Bool :=
    e.reruns.all (fun (g, o, _, ev) => (OptionSpec.find? o).isSome && ev != .none &&
      !(e.obs.any fun (g', o', r) => g' == g && o' == o && r.rerun.isSome)) &&
      nodupB (e.reruns.map fun (g, o, _) => (g, o))

/-- `e`'s choices refine the core's (`ProfileTable.le_of_leB`). -/
def EngineProfile.leCore (e : EngineProfile) : Bool := e.table.leB Profile.core.table

/-! ## Options whose scope is every call (ruling 295 W, #2697) -/

/-- Does `t` allow a behaviour the reference does not at option `o` of group
`g`, for the plan's preferences `ps`? -/
def ProfileTable.opens (t : ProfileTable) (g o : String) (ps : List Behaviour := []) : Bool :=
  (t.allows g o ps).any fun b => !(Profile.reference.table.allows g o ps).contains b

/-- The options whose scope is every call (D34: "one not pinned down yet is
every call"): `optionScope` is `true` there whatever the call
(`optionScope_everyCall`), and every other option of the function groups is
narrower (the `#guard` below). -/
def everyCallOptions : List String :=
  ["shift_range", "decimal_rescale", "rounding", "case_sensitivity", "char_set",
   "sum_order", "stat_algo", "window_sum_algo",
   "quantile_interp", "tie_pick", "tie_order", "null_order", "clustered",
   "float_to_int", "distribution"]

theorem optionScope_everyCall [Boxes.Ambient] {o : String} (h : o ∈ everyCallOptions)
    (c : Functions.Ctor) (args : List Value) : optionScope o c args = true := by
  simp only [everyCallOptions, List.mem_cons, List.not_mem_nil, or_false] at h
  rcases h with rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl |
    rfl | rfl <;>
    simp [optionScope]

-- Every other option of a function group has a call outside its scope: a small
-- integer sum, `starts_with` (no position), a sample variance of two values.
#guard letI := Boxes.Ambient.none;
  (Functions.groups.flatMap (·.2)).all fun o => everyCallOptions.contains o ||
    [((Functions.Ctor.bin .add), [Value.int 1, .int 2]),
     (.bin .startsWith, [.str "a", .str "b"]),
     (.agg (.var true false), [.float (FloatCode.ofInt 1), .float (FloatCode.ofInt 2)])].any
      fun (c, args) => !optionScope o c args

/-- Ruling 315 P2: the label of a row whose option the model leaves open at every call. -/
def openScopeLabel : String :=
  "proved for the lowered run (the portable profile's translation); under the engine's own profile \
  this call is any value (ruling 295 W)"

/-- **Where an engine's model allows any value at every call of a group** (ruling 295
W): the group reads an option whose scope is every call, the option is not
interpreted (`callInterpreted`, `relInterpreted`), and the table `t` opens it. A row there
keeps a proof of the lowered run, labelled `openScopeLabel` (ruling 315), and under the
engine's own profile the call is unproved. The list only shrinks: each entry goes when a
proof needs its option's scope narrowed, as ruling 295 narrowed
`stat_degenerate`'s and 655 left out `tie_pick` (neither is in the list). -/
def ProfileTable.anyValueReads (t : ProfileTable) : List (String × String) :=
  Functions.groups.flatMap fun (g, os) =>
    (os.filter fun o => everyCallOptions.contains o && !callInterpreted.contains o &&
      !relInterpreted.any (·.2 == o) && t.opens g o).map (g, ·)


/-- How many of an engine's rows at `option` need a shim. -/
def shimCount (obs : ObsTable) (option : String) : Nat :=
  (obs.filter fun (_, o, r) => o == option && r.shim.isSome).length

/-! ## For Python -/

open Lean (Json toJson) in
def choicesJson (t : ProfileTable) : Json :=
  Json.arr <| (t.choices.map fun (g, o, c) => Json.mkObj [
    ("group", toJson g), ("option", toJson o), ("choice", c.json)]).toArray

open Lean (Json toJson) in
/-- The tool table, with each engine's shim count per option. -/
def toolsJson (es : List EngineProfile) : Json :=
  Json.arr <| (Profile.reference.tools.map fun r => Json.mkObj [
    ("option", toJson r.option),
    ("tool", toJson (match r.tool with
      | .raise => "raise" | .choose => "choose" | .leaveOpen => "leave_open")),
    ("precondition", toJson r.precondition),
    ("shims", Json.mkObj (es.map fun e => (e.name, toJson (shimCount e.obs r.option))))
  ]).toArray

open Lean (Json toJson) in
/-- A profile's rows as the Python side reads them: per group (or `null`) and
option, the choice, and where the observation table has a row for it its
class, observation (only the components that are not exact), shim and
evidence; for the reference also D9's tool, the precondition of a raise and
the observation a contract must keep at an option left open. -/
def profileRowsJson (t : ProfileTable) (obs : ObsTable) (reference : Bool) : Json :=
  let keys := (t.choices.map fun (g, o, _) => (g, o)) ++
    ((obs.map fun (g, o, _) => (g, o)).filter fun k => !(t.choices.any fun (g, o, _) => (g, o) == k))
  Json.arr <| (keys.map fun (g, o) =>
    let choice := match g with
      | some g => t.choice? g o
      | none => t.dflt? o
    let row := match g with
      | some g => obs.row? g o
      | none => (obs.find? fun (x : Option String × String × ObsRow) =>
          x.1.isNone && x.2.1 == o).map fun (x : Option String × String × ObsRow) => x.2.2
    let base : List (String × Json) := [("group", toJson g), ("option", toJson o),
      ("choice", match choice with | some c => c.json | none => Json.null)]
    -- Ruling 315 P2: where the model allows any value at every call (W's list), one label,
    -- generated here, with the groups it holds for.
    let openGroups := (t.anyValueReads.filter fun (g', o') => o' == o && (g.isNone || g == some g')).map (·.1)
    let openFields : List (String × Json) := if openGroups.isEmpty then [] else
      [("open_scope", Json.mkObj [("groups", toJson openGroups), ("label", toJson openScopeLabel)])]
    let obsFields : List (String × Json) := openFields ++ match row with
      | none => []
      | some r =>
        -- A refinement only after a shim is the class `shim` (#568's fourth).
        [("class", toJson (match r.cls, r.shim with
          | .refines, some _ => "shim"
          | .refines, none => "refines" | .refinesUpTo, _ => "refines_up_to"
          | .approx, _ => "approx" | .refused, _ => "refused")),
         ("shim", toJson r.shim)] ++
        [("q", r.q.sparseJson)] ++
        (match r.rerun with
          | none => []
          | some q =>
            [("rerun", q.sparseJson), ("deterministic", toJson (q == Obs.exact))] ++
            match r.rerunEvidence with
            | .proved thm _ => [("rerun_evidence", toJson "proved"), ("rerun_theorem", toJson thm)]
            | .tested ids i => [("rerun_evidence", toJson "tested"), ("rerun_facts", toJson ids),
                ("rerun_issue", toJson i)]
            | .probed ids i => [("rerun_evidence", toJson "probe"), ("rerun_facts", toJson ids),
                ("rerun_issue", toJson i)]
            | .none => []) ++
        (match r.engine with | some e => [("engine", toJson e)] | none => []) ++
        (if r.precondition == "" then [] else [("precondition", toJson r.precondition)]) ++
        (if r.note == "" then [] else [("note", toJson r.note)]) ++
        (match r.evidence with
          | .proved thm ids => [("evidence", toJson "proved"), ("theorem", toJson thm), ("facts", toJson ids),
              ("version", toJson t.version)]
          | .tested ids i => [("evidence", toJson "tested"), ("facts", toJson ids),
              ("issue", toJson i), ("version", toJson t.version)]
          | .probed ids i => [("evidence", toJson "probe"), ("facts", toJson ids),
              ("issue", toJson i), ("version", toJson t.version)]
          | .none => [("facts", toJson ([] : List String))])
    let toolFields : List (String × Json) := if !reference then [] else
      match Profile.reference.tools.find? (·.option == o) with
      | none => []
      | some tr =>
        [("tool", toJson (match tr.tool with
          | .raise => "raise" | .choose => "choose" | .leaveOpen => "open"))] ++
        (if tr.precondition == "" then [] else [("precondition", toJson tr.precondition)]) ++
        (match tr.q with | some q => [("q", q.sparseJson)] | none => [])
    -- At an option the reference leaves open, `q` is what a contract keeps.
    let obsFields := if toolFields.any (·.1 == "q") then obsFields.filter (·.1 != "q") else obsFields
    Json.mkObj (base ++ obsFields ++ toolFields)).toArray

/-! ## `stat_degenerate`'s scope against the facts (ruling 295 S5) -/

/-- S5: the degenerate inputs the engines' facts record (no values, one value,
one pair, a constant side, one NaN, one infinity), each with whether it is in
`stat_degenerate`'s scope and whether the engine's recorded value differs from
the reference's there. Each difference lies in the scope (the `#guard` below);
none is `stat_algo`'s. -/
def degenerateFacts : List (String × AggFn × List Value × Bool × Bool) :=
  let d (i : Int) : Value := .float (FloatCode.ofInt i)
  let p (a b : Int) : Value := .list [.float (FloatCode.ofInt a), .float (FloatCode.ofInt b)]
  let nan : Value := .float FloatCode.nan
  let inf : Value := .float FloatCode.posInf
  [ -- `VAR_POP` and `STDDEV_POP` of one value are 0: NaN's and ∞'s differ.
    ("duckdb-var-pop-one-value", .var false false, [nan], true, true),
    ("duckdb-var-pop-one-value", .var false true, [inf], true, true),
    ("duckdb-var-pop-one-value", .var false false, [d 3], false, false),
    ("duckdb-var-distribution", .var true false, [d 3], true, false),
    ("polars-corr-degenerate-ungrouped", .corr, [p 1 2, p 1 3, p 1 5], true, true),
    -- NaN for one NaN or ±∞, a one-row streaming input included, as in the reference.
    ("polars-var-pop-one-nan-2", .var false false, [nan], true, false),
    ("polars-var-pop-one-nan-2", .var false false, [inf], true, false),
    ("polars-var-pop-one-nan-2", .var false false, [nan, d 1], false, false),
    -- A sample of one is NULL, as in the reference.
    ("polars-var-std-streaming", .var true false, [d 3], true, false),
    -- Spark: NaN for one NaN, as in the reference.
    ("spark-var-pop-one-nan", .var false false, [nan], true, false),
    ("spark-var-pop-one-nan", .var false false, [nan, d 1], false, false),
    ("spark-var-stddev", .var true false, [d 3], true, false),
    ("spark-var-stddev", .var false true, [d 3], false, false),
    ("spark-nonfinite-aggregates", .var false false, [inf, d 1], false, false)]

#guard degenerateFacts.all fun (_, f, vs, inScope, differs) =>
  f.degenerate vs == inScope && (!differs || inScope)
-- Polars's and Spark's variances have none, so their rows at `agg.var` need no shim (ruling 662, R6).
#guard degenerateFacts.all fun (fact, f, _, _, differs) =>
  !(f matches .var _ _) || !differs || fact == "duckdb-var-pop-one-value"

/-- The degenerate inputs of `CORR` and `COVAR_*` (ruling 665, C2): no pairs, one pair, a constant
side, a NULL on one side only, one pair with a NaN and one with an infinity. -/
def degeneratePairs : List (List Value) :=
  let d (i : Int) : Value := .float (FloatCode.ofInt i)
  [[], [.list [d 1, d 2]], [.list [d 1, d 2], .list [d 1, d 3]], [.list [.null, d 1], .list [d 2, .null]],
   [.list [.float FloatCode.nan, d 2]], [.list [.float FloatCode.posInf, d 2]]]

/-- What each engine's own function gives on `degeneratePairs`, by the fact that records it. -/
def degeneratePairFacts : List (String × AggFn × List Value) :=
  let z : Value := .float (FloatCode.ofInt 0)
  let nan : Value := .float FloatCode.nan
  let samp : List Value := [.null, .null, z, .null, .null, .null]
  let pop : List Value := [.null, z, z, .null, nan, nan]
  [("duckdb-stat-degenerate-pairs", .corr, [.null, nan, nan, .null, nan, nan]),
   ("duckdb-stat-degenerate-pairs", .cov true, samp), ("duckdb-stat-degenerate-pairs", .cov false, pop),
   ("polars-stat-degenerate-pairs", .corr, [.null, nan, nan, .null, nan, nan]),
   ("polars-stat-degenerate-pairs", .cov true, samp),
   -- Grouped. Ungrouped the last two are NaN.
   ("polars-stat-degenerate-pairs", .cov false, [.null, z, z, .null, z, z]),
   ("spark-stat-degenerate-pairs", .corr, [.null, .null, .null, .null, .null, .null]),
   ("spark-stat-degenerate-pairs", .cov true, samp), ("spark-stat-degenerate-pairs", .cov false, pop)]

-- An input with an infinity is `nan_creation`'s, not `stat_degenerate`'s: the plan raises there on
-- every engine (`AggFn.nanCase`, #257), so no value is compared.
#guard letI := Boxes.Ambient.none
  [AggFn.corr, .cov true, .cov false].all fun f =>
    degeneratePairs.map f.nanCase == [false, false, false, false, false, true]
-- Elsewhere each value is the reference's, or its input is in `stat_degenerate`'s scope. Polars's
-- covariance of one NaN is neither: it is `stat_algo`'s, whose row's guard decides it
-- (`Polars.covGuard_covStat`).
#guard letI := Boxes.Ambient.none
  degeneratePairFacts.all fun (fact, f, got) => got.length == degeneratePairs.length &&
    (degeneratePairs.zip got).all fun (vs, v) => f.nanCase vs || f.apply vs == v || f.degenerate vs ||
      (fact == "polars-stat-degenerate-pairs" && f == .cov false && vs == degeneratePairs.getD 4 [])
-- `COVAR_*` differs from the reference at none of them on DuckDB and Spark, and `CORR` at none on
-- Spark.
#guard letI := Boxes.Ambient.none
  degeneratePairFacts.all fun (fact, f, got) =>
    fact == "polars-stat-degenerate-pairs" || (fact == "duckdb-stat-degenerate-pairs" && f == .corr) ||
      (degeneratePairs.zip got).all fun (vs, v) => f.nanCase vs || f.apply vs == v

end Substrait
