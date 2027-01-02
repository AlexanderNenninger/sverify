import Lean.Data.Json
import SubstraitLean.EngineTables
import Sverify.Engines.Entry
import Sverify.Polars.Shims
import Sverify.Spark.Engine
import Sverify.Core.Allowed
import Sverify.DuckDB.Lowering
import Sverify.Engines.LoweringRaises

/-!
# The realizability table: `obligations reference E` (#444, step 3b)

For each engine profile `E` and each group and option, how the translation
from the reference to `E` discharges the option (`docs/core-semantics.md`,
"Obligations, option by option"):

* `native`: `E`'s behaviour is one the reference allows, as the call is;
* `upTo q`: the same up to the observation `q` (D18);
* `approx b`: within the float bound `b` of a behaviour the reference allows;
* `shim s`: after the shim `s`, with its cost;
* `precondition`: `E` differs only where the reference raises, so a plan
  verified never to raise never reaches the difference (an error-side
  option, "What strictness buys");
* `refused`;
* `uncharacterized`: outside the prototype slice, so `E`'s profile allows
  the core's every behaviour there and the row says nothing yet.

Each row is computed from three tables: the reference's choices
(`Profile.reference.table`) and tools (`Profile.reference.tools`), and `E`'s
choices and observation rows (`SubstraitLean/EngineTables.lean`). A row's
evidence is the theorem or the facts and tests of its observation row; a
row the choices decide alone is proved by `Choice.le_sound`.

Checks, by `decide` and at elaboration:

* every row is consistent: where `E` does not give the reference's value by
  default at an option where the reference picks one, the row names a shim,
  an observation or a refusal;
* every shim has a cost class (`EngineProfile.shims`), and every shim and every
  observation row has evidence: a theorem, or facts and tests;
* every theorem a row names exists (a `run_cmd` over the table).

`substrait-check --realizability` prints the table, and
`python -m sverify_dev.realizability --write` renders it to
`docs/realizability.md`; `tests/test_realizability.py` fails until that file
is current, so a change to the reference that costs an engine a shim shows
in review.

For DuckDB, the translation is `Lowering.duckdb.lowerRel`, and it refines
the reference as `docs/core-semantics.md` ("Soundness") defines it:
`Rel.duckdb_refines` gives `Allowed_duckdb(T r) ⊆ Allowed_reference(r)`
(`Rel.duckdb_shim_allowed`) and `Raises_duckdb(T r) ⊆ Raises_reference(r)`. -/

namespace Substrait

/-! ## The cases -/

/-- How a translation discharges one option. -/
inductive Case
  | native
  | upTo (q : Obs)
  | approx (bound : String)
  | shim (name : String)
  | precondition (pre : String)
  | refused
  | uncharacterized
  /-- The tables disagree: the engine gives another value where the
  reference picks one, and the row names no shim. `obligations_consistent`
  rules it out. -/
  | inconsistent
  deriving Repr, DecidableEq

/-! ## The rows -/

/-- One row of `obligations reference E`. -/
structure Obligation where
  group : Option String
  option : String
  tool : Tool
  /-- What the reference and the engine allow where the plan states no preference. -/
  reference : List Behaviour
  engine : List Behaviour
  /-- The behaviours other than the default that a plan may state (a
  Substrait option) and the reference delivers, but the engine's choice does
  not: the translation needs a shim for them, or refuses them (`overflow:
  SILENT` on DuckDB, which the lowering wraps). -/
  statedMissing : List Behaviour
  case : Case
  evidence : Evidence
  deriving Repr, DecidableEq

/-- The keys of the table: the reference's rows, then the engine's own
groups and its observation rows, in the catalogue's order. -/
def obligationKeys (t : ProfileTable) (obs : ObsTable) : List (Option String × String) :=
  options.flatMap fun o =>
    let ks : List (Option String × String) :=
      (Profile.reference.table.choices.filterMap fun (g, o', _) => if o' == o.id then some (g, o') else none) ++
      (t.choices.filterMap fun (g, o', _) => if o' == o.id && g.isSome then some (g, o') else none) ++
      (obs.filterMap fun (g, o', _) => if o' == o.id then some (g, o') else none)
    ks.eraseDups

/-- The observation row at a key: its own, else, for a group, the option's. -/
def obsAt (obs : ObsTable) : Option String → String → Option ObsRow
  | some g, o => obs.row? g o
  | none, o => (obs.find? fun (g, o', _) => g.isNone && o' == o).map (·.2.2)

/-- Behaviours of an open option that are one of the reference's, though
named apart: `(option, engine's, reference's, why)`. The reference's `ANY`
sum order allows every order of the additions, a sequential one among them;
`ANY_ROW` allows the first row read; `GENERIC` allows Welford with
Chan's merge. -/
def behaviourRefines : List (String × Behaviour × Behaviour × String) := [
  ("sum_order", "SEQUENTIAL", "ANY", "FloatSums: a sequential sum is one order of the additions"),
  ("tie_pick", "FIRST_READ", "ANY_ROW", "the first row read is a row of the tie; DuckDB gives its value up to the class inside a list or a struct (`agg.first` `zero_sign`, duckdb-first-last-ties)"),
  ("round_zero_sign", "IEEE", "ANY", "-0.0 is one of the zeros the portable semantics leaves open (duckdb-R15-round, polars-round)"),
  ("round_zero_sign", "POSITIVE", "ANY", "+0.0 is one of the zeros the portable semantics leaves open (spark-round)"),
  ("stat_algo", "WELFORD_CHAN", "GENERIC", "Welford with Chan's merge meets the generic properties (duckdb-var-stddev, polars-var-std-streaming)")]

/-- Each behaviour of `a` is one of `b`'s, or refines one of them. -/
private def sub (o : String) (a b : List Behaviour) : Bool :=
  a.all fun x => b.contains x ||
    behaviourRefines.any fun (o', e, r, _) => o' == o && e == x && b.contains r

/-- Both behaviours of each refinement are the option's. -/
example : behaviourRefines.all fun (o, e, r, _) =>
    ((OptionSpec.find? o).map fun s => s.core.contains e && s.core.contains r).getD false := by
  decide +kernel

/-- Is the engine's choice at the key uncharacterized (the core's `loose`)? -/
def ProfileTable.looseAt (t : ProfileTable) (g : Option String) (o : String) : Bool :=
  match t.choice? (g.getD "") o with
  | some (.loose _) => true
  | _ => false

/-- The row of `obligations reference E` at a group and option. -/
def obligation (t : ProfileTable) (obs : ObsTable) (g : Option String) (o : String) : Obligation :=
  let gr := g.getD ""
  let ref := Profile.reference.table.allows gr o []
  let eng := t.allows gr o []
  let accepted := ((Profile.reference.table.choice? gr o).bind Choice.accepted).getD []
  -- Only options a plan can state (Substrait's own), and only behaviours
  -- other than the default.
  let statable := ((OptionSpec.find? o).bind (·.substrait)).isSome
  let missing := if !statable then [] else accepted.filter fun b =>
    !ref.contains b && Profile.reference.table.allows gr o [b] == [b] && t.allows gr o [b] != [b]
  let tr := Profile.reference.tools.find? (·.option == o)
  let tool := (tr.map (·.tool)).getD .choose
  let pre := (tr.map (·.precondition)).getD ""
  let within := sub o eng ref
  -- Where the engine is within the reference by its choices alone: `Choice.le_sound`.
  let byTables : Evidence :=
    match t.choice? gr o, Profile.reference.table.choice? gr o, OptionSpec.find? o with
    | some c, some d, some spec => if c.le spec.core d then .proved "Choice.le_sound" else .none
    | _, _, _ => .none
  let (case, ev) : Case × Evidence := match obsAt obs g o with
    | some r =>
      match r.cls, r.shim with
      | .refused, _ => (.refused, r.evidence)
      | _, some s => (.shim s, r.evidence)
      | .refinesUpTo, none => (.upTo r.q, r.evidence)
      | .approx, none =>
        (.approx (match r.q.floats with | .within b => b | .exact => ""), r.evidence)
      | .refines, none =>
        -- A row without facts of its own rests on the tables alone.
        if within then (.native, if r.evidence == .none then byTables else r.evidence)
        else if tool == .raise then (.precondition pre, r.evidence)
        else (.inconsistent, r.evidence)
    | none =>
      if t.looseAt g o || eng.isEmpty then (.uncharacterized, .none)
      else if within then (.native, byTables)
      else if tool == .raise then (.precondition pre, .none)
      else (.inconsistent, .none)
  { group := g, option := o, tool, reference := ref, engine := eng, statedMissing := missing,
    case, evidence := ev }

/-- **`obligations reference E`**: the realizability table's rows for `E`. -/
def obligations (t : ProfileTable) (obs : ObsTable) : List Obligation :=
  (obligationKeys t obs).map fun (g, o) => obligation t obs g o

/-- The shims a table names, each once, in order. -/
def shimNames (os : List Obligation) : List String :=
  (os.filterMap fun r => match r.case with | .shim s => some s | _ => none).eraseDups

/-! ## Checks -/

/-- Every row of `e` is consistent: no engine differs silently from the reference. -/
def EngineProfile.consistent (e : EngineProfile) : Bool :=
  (obligations e.table e.obs).all (·.case != .inconsistent)

/-- Every shim of `e` has a cost class and evidence: a theorem, or facts and
tests; every row an observation row decides has evidence; and every shim cost
belongs to a shim the rows name. -/
def EngineProfile.evidenced (e : EngineProfile) : Bool :=
  let os := obligations e.table e.obs
  (os.all fun r => match r.case with
    | .shim s => (e.shimCost? s).isSome && r.evidence != .none && r.evidence != .tested [] none
    | .uncharacterized => true
    | _ => r.evidence != .none) &&
  e.shims.all fun (n, _) => (shimNames os).contains n

/-- The reads that ask for a behaviour (ruling 517 F): of the constructors that ask
(`Functions.Ctor.asks`, all in `Ctor.sharing` by `Ctor.sharing_of_asks`), and of a sort key's
NULL placement. -/
def askingReads : List Read :=
  ((Functions.Ctor.sharing.flatMap ctorReads).filter (!·.2.2.isEmpty)) ++
    ["NULLS_FIRST", "NULLS_LAST"].map fun b => ("rel.sort", "null_order", [b])

/-- **The engine returns no value where its table refuses a read.** `Engine.Runs` speaks of a
result the engine returned, and gives such a call the model's value. That is true where the
engine supports what the read asks for, or raises: what its table allows unasked is a raise,
and its row names the fact. An option the table does not state is another matter
(`EngineProfile.answersAll`): a plan that reads it is refused on the engine. -/
def EngineProfile.refusalsRaise (e : EngineProfile) : Bool :=
  askingReads.all fun p => !e.table.refuses p || (e.table.choice? p.1 p.2.1).isNone ||
    (!e.table.refuses (p.1, p.2.1, []) && (e.table.allows p.1 p.2.1 []).all behaviourRaises &&
      (e.obs.row? p.1 p.2.1).any (!·.evidence.facts.isEmpty))

/-- The engine's table answers at every option a function's group, a sort or a key reads. An
option without a row would refuse every plan that reads it (`ProfileTable.withinB`). -/
def EngineProfile.answersAll (e : EngineProfile) : Bool :=
  (Functions.groups.flatMap fun (g, os) => os.map fun o => (g, o, ([] : List Behaviour))).all
      (!e.table.refuses ·) &&
    (keyReads ++ sortKeyOptions ++ pickMemberOptions ++ [("rel.sort", "null_order", []), ("rel.sort", "clustered", []),
      ("win.agg", "window_sum_algo", [])]).all (!e.table.refuses ·)

/-- Both checks of this repository's engines, decided by the kernel at once:
it computes each engine's `obligations` once for the two. -/
theorem obligations_checked : builtinEngines.all (fun e => e.consistent && e.evidenced) := by
  decide +kernel

theorem obligations_consistent : builtinEngines.all (·.consistent) := by
  have h := obligations_checked
  simp only [List.all_eq_true, Bool.and_eq_true] at h ⊢
  exact fun e he => (h e he).1

theorem obligations_evidenced : builtinEngines.all (·.evidenced) := by
  have h := obligations_checked
  simp only [List.all_eq_true, Bool.and_eq_true] at h ⊢
  exact fun e he => (h e he).2

/-- A row's evidence and its reruns' name the issue tracking their proof,
where they are no proof (#1131). -/
def ObsRow.Tracked (r : ObsRow) : Prop :=
  (∀ ids i, r.evidence = .tested ids i ∨ r.evidence = .probed ids i → i.isSome) ∧
    ∀ ids i, r.rerunEvidence = .tested ids i ∨ r.rerunEvidence = .probed ids i → i.isSome

theorem Evidence.tracked_iff (e : Evidence) :
    e.tracked = true ↔ ∀ ids i, e = .tested ids i ∨ e = .probed ids i → i.isSome := by
  cases e <;> simp [Evidence.tracked]

/-- Every row of `e` that rests on no theorem, and every rerun claim, of its
rows or of its reruns table, names the issue tracking its proof (#4277). The issue is one of
sverify's own tracker, so only the engines sverify ships owe it, at their build (ruling 586): a
manifest or a package's entry without one is accepted. -/
def EngineProfile.tracked (e : EngineProfile) : Bool :=
  (e.obs.all fun (_, _, r) => r.evidence.tracked && r.rerunEvidence.tracked) &&
    e.reruns.all fun (_, _, _, ev) => ev.tracked

/-- **`tracked` decides `ObsRow.Tracked`** of every row, and the tracking of
every claim of the reruns table. -/
theorem EngineProfile.tracked_iff (e : EngineProfile) :
    e.tracked = true ↔ (∀ x ∈ e.obs, x.2.2.Tracked) ∧
      ∀ x ∈ e.reruns, ∀ ids i, x.2.2.2 = .tested ids i ∨ x.2.2.2 = .probed ids i → i.isSome := by
  simp only [EngineProfile.tracked, List.all_eq_true, Bool.and_eq_true, ObsRow.Tracked,
    Evidence.tracked_iff]

#guard builtinEngines.all (·.tracked)

/-- The theorems about a whole engine's lowering or written plan, by that engine. A row at any option
may name one, of an engine with that lowering: the lowering's entry or the written plan states what the
row's functions become. -/
def loweringTheorems : List (String × List String) :=
  [("duckdb", ["Lowering.duckdb_exact", "Rel.duckdb_refines", "Rel.duckdb_shim_sound"]),
   ("polars", ["Lowering.polars_exact", "Rel.polars_sound"]),
   ("spark", ["Lowering.spark_exact_except", "Rel.spark_sound", "Rel.spark_sound_or_raises"])]

/-- The other theorems a row may name, each with the engine it is about, if it is about one, and its
options. One about an engine speaks of that engine's shims, or of the algorithm it adds up a statistic
with; the others hold of any engine that writes the shim. A theorem of an outside engine's own is in no
list, so its row counts as tested. -/
def rowTheorems : List (String × Option String × List String) :=
  [("Shim.null_order", none, ["null_order"]),
   ("Polars.tie_order", some "polars", ["tie_order"]),
   ("Rel.AllowedI.aggShims", none, ["agg_nulls", "empty_group_aggregates"]),
   ("Shim.avg_trunc", none, ["avg_int_result"]),
   ("Polars.avg_int_declared", some "polars", ["avg_int_result"]),
   ("Polars.sum_leaves_i64", some "polars", ["overflow"]),
   ("Spark.partial_sums_fit", some "spark", ["overflow"]),
   ("Spark.decimal_negate_sub", some "spark", ["overflow"]),
   ("Shim.makes_infinite", none, ["float_overflow"]),
   ("Shim.sum_unexplained", none, ["float_overflow"]),
   ("Polars.agg_makes_infinite", some "polars", ["float_overflow"]),
   ("Polars.max_nan_greatest", some "polars", ["nan_order"]),
   ("Polars.min_ignore_nan", some "polars", ["zero_sign"]),
   ("Polars.round_half_away", some "polars", ["rounding"]),
   ("Polars.decimal_round_half_away", some "polars", ["decimal_rescale"]),
   ("Polars.decimal_div_half_away", some "polars", ["decimal_rescale"]),
   ("Polars.substrWrap_agree", some "polars", ["string_positions", "substring_range", "zero_start"]),
   ("Shim.substr_from_one", none, ["zero_start"]),
   ("Polars.strpos_agree", some "polars", ["string_positions"]),
   ("Polars.corr_degenerate_null", some "polars", ["stat_degenerate"]),
   -- It assumes that the engine's own body meets `varStat` on finite values, which `core_var_chan` shows of
   -- DuckDB's alone.
   ("Stat.nanGuard_varStat", some "duckdb", ["stat_algo", "stat_degenerate"]),
   ("FloatBounds.StdModel.epsilon_sum_cr", none, ["sum_order", "rounding"]),
   ("FloatBounds.StdModel.core_cov_chan", some "duckdb", ["stat_algo"]),
   ("FloatBounds.StdModel.core_var_polars", some "polars", ["stat_algo"]),
   ("FloatBounds.StdModel.core_cov_polars", some "polars", ["stat_algo"]),
   ("FloatBounds.StdModel.core_var_spark", some "spark", ["stat_algo"]),
   ("FloatBounds.StdModel.core_cov_spark", some "spark", ["stat_algo"])]

/-- The engine whose lowering, shims or algorithms the theorem is about, or none. -/
def theoremEngine? (thm : String) : Option String :=
  ((loweringTheorems.find? (·.2.contains thm)).map (·.1)).or ((rowTheorems.lookup thm).bind (·.1))

/-- Is the theorem of the evidence, if it has one, about `option` (ruling 576): one about the
lowering, or one `rowTheorems` lists there? -/
def Evidence.about (option : String) : Evidence → Bool
  | .proved thm _ =>
    loweringTheorems.any (·.2.contains thm) || (rowTheorems.lookup thm).any (·.2.contains option)
  | _ => true

/-- Why the evidence's theorem proves nothing at `option`, or none where it does or there is no theorem. -/
def Evidence.miscites? (option : String) : Evidence → Option String
  | .proved thm ids =>
    if (Evidence.proved thm ids).about option then .none
    else some s!"{thm}: no theorem that sverify lists for this option; count it as tested"
  | _ => .none

/-- Why what the row cites isn't about the row, for its class and for its reruns, or none. A refused row
has no theorem: nothing runs, and one could say only that the lowering has no entry. -/
def ObsRow.miscites? (option : String) (r : ObsRow) : Option String :=
  let refused := match r.cls, r.evidence with
    | .refused, .proved thm _ =>
      some s!"{thm}: nothing runs here, so no theorem proves the row; count it as tested"
    | _, _ => none
  refused <|> r.evidence.miscites? option <|> r.rerunEvidence.miscites? option

#guard (((ObsRow.native []).proved "Shim.sum_empty_null").miscites? "overflow").any
    (·.startsWith "Shim.sum_empty_null: no theorem") &&
  ((({ ObsRow.native [] with cls := .refused } : ObsRow).proved "Rel.spark_sound").miscites?
    "rounding").any
    (·.startsWith "Rel.spark_sound: nothing runs here")
-- Every theorem of the lists is cited.
#guard
  let cited := builtinEngines.flatMap fun e =>
    (e.obs.map (·.2.2.evidence) ++ e.reruns.map (·.2.2.2)).filterMap fun
      | .proved thm _ => some thm
      | _ => none
  (rowTheorems.map (·.1) ++ loweringTheorems.flatMap (·.2)).filter (!cited.contains ·) == []

/-- The groups an option may be stated for: a function's, and those of the relational options. -/
def knownGroups : List String :=
  (Functions.groups.map (·.1) ++ relationalReads.map (·.1) ++
    builtinEngines.flatMap fun e => e.table.choices.filterMap (·.1) ++ e.obs.filterMap (·.1)).eraseDups

/-- The behaviours a choice names. -/
def Choice.behaviours : Choice → List Behaviour
  | .oneOf bs | .loose bs => bs
  | .asked bs dflt => bs ++ dflt
  | .any => []

/-- Is a list the choice draws from empty? The engine would then do none of the things the option asks
about, and any claim about all of them would hold (#6845). -/
def Choice.empty : Choice → Bool
  | .oneOf bs | .loose bs => bs.isEmpty
  | .asked bs dflt => bs.isEmpty || dflt.isEmpty
  | .any => false

/-- The first option, group, behaviour or function `e`'s tables name that this sverify does not know,
or option they state no behaviour for where the core has one, under its key in a manifest. -/
def EngineProfile.unknown? (e : EngineProfile) : Option String :=
  let at_ (key : String) (g? : Option String) (o : String) : Option String :=
    if (OptionSpec.find? o).isNone then some s!"{key}: {o}: an option this sverify does not know"
    else match g?.filter (!knownGroups.contains ·) with
      | some g => some s!"{key}: {g}: a group this sverify does not know"
      | none => none
  let behaviour (key o : String) (c : Choice) : Option String :=
    let core := ((OptionSpec.find? o).map (·.core)).getD []
    if c.empty && !core.isEmpty then some s!"{key}: {o}: no behaviour"
    else (c.behaviours.find? (!core.contains ·)).map fun b =>
      s!"{key}: {b}: a behaviour of {o} this sverify does not know"
  let named := (Functions.all ++ Functions.casts).map (·.name)
  let checks : List (Unit → Option String) := [
    fun _ => e.table.choices.zipIdx.findSome? fun ((g, o, c), i) =>
      let key := s!"table.choices[{i}]"
      (at_ key g o).or (behaviour key o c),
    fun _ => e.table.facts.zipIdx.findSome? fun ((o, _), i) => at_ s!"table.facts[{i}]" none o,
    fun _ => e.obs.zipIdx.findSome? fun ((g, o, _), i) => at_ s!"rows[{i}]" g o,
    fun _ => e.reruns.zipIdx.findSome? fun ((g, o, _), i) => at_ s!"profile.reruns[{i}]" g o,
    fun _ => e.missing.zipIdx.findSome? fun ((f, _), i) =>
      if named.contains f then none
      else some s!"profile.missing[{i}]: {f}: a function this sverify does not know",
    fun _ => e.elemUlps.zipIdx.findSome? fun ((f, ulps), i) =>
      if !elemNames.contains f then
        some s!"profile.elemUlps[{i}]: {f}: a function this sverify does not know"
      else if ulps < 0 then some s!"profile.elemUlps[{i}]: {f}: a negative bound"
      else none]
  checks.findSome? (· ())

/-- The key of a row in words: its group, if it has one, and its option. -/
private def whereAt (g : Option String) (o : String) : String :=
  match g with | some g => s!"{o} of {g}" | none => o

/-- **Why `e`'s tables are not an engine's**, by the key that is wrong in a manifest, or none: the
checks of `#check_engine_profiles` and of a loaded manifest (`Manifest.load`), the first that fails.
An option the table does not state is no reason here: a plan that reads it is refused
(`Realize.unstatedAt`), and `#check_engine_profiles` asks for `answersAll` beside this. -/
def EngineProfile.problem? (e : EngineProfile) : Option String :=
  let os := obligations e.table e.obs
  let unless' (ok : Bool) (why : String) : Option String := if ok then none else some why
  let checks : List (Unit → Option String) := [
    fun _ => e.unknown?,
    fun _ => e.obs.zipIdx.findSome? fun ((g, o, r), i) => unless' r.wf
      s!"rows[{i}]: {whereAt g o}: its class doesn't fit its observation or shim",
    -- What is called proved rests on a theorem about it (ruling 576, #6862).
    fun _ => e.obs.zipIdx.findSome? fun ((g, o, r), i) =>
      (r.miscites? o).map (s!"rows[{i}]: {whereAt g o}: " ++ ·),
    fun _ => e.reruns.zipIdx.findSome? fun ((g, o, _, ev), i) =>
      (ev.miscites? o).map (s!"profile.reruns[{i}]: {whereAt g o}: " ++ ·),
    fun _ => unless' e.rowsWf
      "rows: not well-formed: a row is stated twice, or a rerun has no evidence",
    -- `leCore` decides; the options are walked only to name the place.
    fun _ => if e.leCore then none else
      let wide := options.find? fun o =>
        let at_ : ProfileTable := { e.table with choices := e.table.choices.filter (·.2.1 == o.id) }
        !at_.leB Profile.core.table
      some s!"table.choices: {((wide.map (·.id)).getD "an option")}: allows what the core doesn't",
    fun _ => (os.find? (·.case == .inconsistent)).map fun r =>
      s!"rows: {whereAt r.group r.option}: differs from the portable semantics with no shim",
    fun _ => unless' e.evidenced "rows: a shim or row without evidence or cost",
    fun _ => unless' e.refusalsRaise
      "table.choices: lacks a behaviour a call asks for, and doesn't say it raises",
    fun _ => unless' e.elemBounded
      s!"profile.elemUlps: no bound for {", ".intercalate
        (e.elemNoBound.filter (!elemOptional.contains ·))}: state sameLibm or their elemUlps",
    fun _ => unless' (!(e.table.version :: e.alsoProbed).contains "")
      "header.versions: no version that the facts were probed at",
    fun _ => rangeProblem? e.versionRange (e.table.version :: e.alsoProbed),
    fun _ => unless' (e.exactKeys.isNone || e.exactRuns.isSome)
      "profile.exactKeys: a theorem for the keys of an exact run, and profile.exactRuns names none",
    fun _ => e.functions.problem?,
    fun _ => settingsProblem? e.settings]
  checks.findSome? (· ())

/-- This repository's tables refine the core (`Profile.duckdb_le_core`, …): each
engine's test, from `Profile.duckdb_leB`, `Profile.polars_leB` and
`Profile.spark_leB`, which the kernel decides once. -/
theorem builtinEngines_leCore : builtinEngines.all (·.leCore) := by
  show ((Profile.duckdb.table {}).leB Profile.core.table &&
    (Profile.polars.table.leB Profile.core.table &&
      (Profile.spark.table.leB Profile.core.table && true))) = true
  rw [Profile.duckdb_leB, Profile.polars_leB, Profile.spark_leB]
  rfl

/-! ## Raise sets under a lowering

`Rel.raises_mapExprs`, `Lowering.lowerRel_raises` and `Lowering.lowerRel?_raises`
are in `engines/Sverify/Engines/LoweringRaises.lean`, and `Rel.hasIssue_of_raises`
in `analysis/Sverify/Analysis/ProfileImpl.lean`. -/

variable [Boxes.Ambient]

section LooseGap
-- No black boxes: the counterexample calls none.
attribute [local instance] Boxes.Ambient.none

/-- The counterexample's tables: `a = {(1)}`, `b = {(1, -1)}`. -/
def Rel.looseGapCat : Catalog := fun t =>
  if t = "a" then ⟨1, [[.int 1]]⟩ else if t = "b" then ⟨2, [[.int 1, .int (-1)]]⟩ else ⟨0, []⟩
/-- `1 / coalesce(b.v, 0) > 0` over `a ++ b`'s columns `(k, k', v)`. -/
def Rel.looseGapCond : Expr :=
  .bin .lt (.lit (.int 0))
    (.bin .idiv (.lit (.int 1)) (.ifThen (.un .not (.un .isNull (.field 2))) (.field 2) (.lit (.int 0))))
/-- `filter (join a (filter b (v > 0)) .left (a.k = b.k)) (1 / coalesce(b.v, 0) > 0)`. -/
def Rel.looseGapPlan : Rel :=
  .filter (.join (.read "a") (.filter (.read "b") (.bin .lt (.lit (.int 0)) (.field 1))) .left
    (.bin .eq (.field 0) (.field 1))) Rel.looseGapCond
/-- The reference raises on the padded row `(1, NULL, NULL)`. -/
example : Rel.looseGapPlan.Raises Profile.reference Rel.looseGapCat := by
  refine .inr ⟨[.int 1, .null, .null], ?_, ?_⟩
  · simp [Rel.looseGapCat, Rel.eval, Rel.arity, leftJoinRow, Expr.eval, Profile.reference,
      BinFn.apply, Value.isTrue, raiseIf, BinFn.issue, Profile.impl, Outcome.val]
  · simp [Expr.RaisesOn, Expr.evalP_reference, Expr.refOutcome_err, Rel.looseGapCond,
      Expr.issues, firstError, Expr.eval, BinFn.issueAll, UnFn.issueAll, BinFn.issue, UnFn.issue,
      UnFn.apply, Issue.isError]
/-- `Rel.HasIssue` reads the condition over the loose join (D81): its pairs,
`{(1, 1, -1)}`, and its padded rows, `{(1, NULL, NULL)}`, where the divisor is 0.
Before D81 the loose join gave `{(1, 1, -1)}` alone, and no issue held. -/
example : ∃ p, Rel.looseGapPlan.HasIssue Rel.looseGapCat false p := by
  have hrow : [Value.int 1, .null, .null] ∈ ((Rel.join (.read "a")
      (.filter (.read "b") (.bin .lt (.lit (.int 0)) (.field 1))) .left
      (.bin .eq (.field 0) (.field 1))).loose Rel.looseGapCat).eval Rel.looseGapCat := by
    simp [Rel.loose, Rel.eval, Rel.arity, Rel.looseGapCat, crossRows]
  have hne : Rel.looseGapCond.issues [.int 1, .null, .null] ≠ [] := by
    simp [Rel.looseGapCond, Expr.issues, Expr.eval, BinFn.issueAll, UnFn.issueAll, BinFn.issue,
      UnFn.issue, BinFn.apply, UnFn.apply, Value.isTrue, BinFn.infIssue, UnFn.infIssue]
  obtain ⟨p, hp⟩ := List.exists_mem_of_ne_nil _ hne
  exact ⟨p, .inr ⟨_, hrow, hp⟩⟩

end LooseGap

/-! ## DuckDB: the translation refines the reference -/

/-- **`(duckdb, T r) ⊑ (reference, r)`**, for `T = Lowering.duckdb.lowerRel`
(`docs/core-semantics.md`, "Soundness"): unless the translated plan raises,
DuckDB's result is one the reference allows (`Rel.duckdb_shim_allowed`), and
it raises only where the reference may (`Rel.lowerRel_raises`). Its trusted
base is `Rel.duckdb_sound`'s, aggregates included: DuckDB's double `SUM` and
`AVG` are taken to be Lean's, which holds only within #85's bound (#633). -/
theorem Rel.duckdb_refines {cat : Catalog} (r : Rel) :
    (¬(Lowering.duckdb.lowerRel r).Raises (Profile.duckdb {}) cat →
      r.AllowedP Profile.reference.table cat
        ((Lowering.duckdb.lowerRel r).eval cat (Profile.duckdb {}).impl)) ∧
    ((Lowering.duckdb.lowerRel r).Raises (Profile.duckdb {}) cat →
      r.Raises Profile.reference cat) :=
  ⟨fun h => Rel.allowedP_reference.mpr (Rel.duckdb_shim_allowed h),
   Lowering.lowerRel_raises Lowering.duckdb_total Lowering.duckdb_allExact
      Lowering.duckdb_noneOnDbl⟩

/-! ## Every theorem a row names exists -/

open Lean Elab Command Meta in
unsafe def evalEnginesUnsafe (e : Lean.Expr) : TermElabM (List EngineEntry) :=
  evalExpr (List EngineEntry) (mkApp (mkConst ``List [.zero]) (mkConst ``EngineEntry)) e

open Lean Elab Command Meta in
@[implemented_by evalEnginesUnsafe]
opaque evalEngines (e : Lean.Expr) : TermElabM (List EngineEntry)

/-- The axioms an entry's soundness theorem may rest on: Lean's three
standard ones and sverify's one trusted axiom, `FloatCode.exp_fin`
(`docs/trusted-base.md`, whose list `test_trusted_base.py` holds this to).
`sorryAx` is let through only from the generated proofs a plain build leaves
unchecked (`untrustedSound`). -/
def trustedAxioms : List Lean.Name :=
  [``propext, ``Classical.choice, ``Quot.sound, `Substrait.FloatCode.exp_fin]

open Lean in
/-- From the constants `todo`, everything they use, each once: the axioms
reached, and the constants whose own statement or proof names `sorryAx`. -/
partial def axiomsAndSorries (env : Environment) :
    List Name → NameSet → NameSet → NameSet → NameSet × NameSet
  | [], _, axs, sorries => (axs, sorries)
  | c :: todo, seen, axs, sorries =>
    if seen.contains c then axiomsAndSorries env todo seen axs sorries else
    let seen := seen.insert c
    match env.find? c with
    | some (.axiomInfo _) => axiomsAndSorries env todo seen (axs.insert c) sorries
    | some info =>
      let uses := info.getUsedConstantsAsSet
      let sorries := if uses.contains ``sorryAx then sorries.insert c else sorries
      axiomsAndSorries env (uses.toList ++ todo) seen axs sorries
    | none => axiomsAndSorries env todo seen axs sorries

open Lean in
/-- The generated modules this build left unchecked: those whose
`Substrait.Generated.checkedIn` record (`generated_entries`) is `false`. A
module recorded `true` ran every proof (`proveOrAdmit`), so a `sorry` there
is written by hand (ruling 494, Amendment C2). -/
def uncheckedModules (env : Environment) : NameSet :=
  env.constants.fold (init := {}) fun ms n info =>
    if (`Substrait.Generated.checkedIn).isPrefixOf n &&
        info.value?.any (·.isConstOf ``Bool.false) then
      ms.insert (n.replacePrefix `Substrait.Generated.checkedIn .anonymous)
    else ms

open Lean in
/-- What the constants `names` rest on that the checker may not trust, or none: a `sorry` outside the
generated modules this build left unchecked, or an axiom outside `trustedAxioms`. -/
def untrusted? (env : Environment) (names : List Name) : Option String :=
  let (axs, sorries) := axiomsAndSorries env names {} {} {}
  -- Read the records only where a `sorry` is found: a checked build has none.
  let outside := if sorries.isEmpty then [] else
    let generated := uncheckedModules env
    sorries.toList.filter fun c =>
      match env.getModuleIdxFor? c with
      | some i => !generated.contains env.allImportedModuleNames[i]!
      | none => true
  match outside, axs.toList.filter (fun a => a != ``sorryAx && !trustedAxioms.contains a) with
  | c :: _, _ => some s!"`sorry` in {c}, outside the generated proofs this build left unchecked"
  | [], a :: _ => some s!"the axiom {a}, outside sverify's trusted base"
  | [], [] => none

open Lean in
/-- Why the soundness theorem `thm` of `engine` is not one the checker may
trust (ruling 494, R5 and Amendment C), or none: it rests on a `sorry`
outside the generated modules this build left unchecked, or on an axiom
outside `trustedAxioms`. Whenever a `sorry` is let through, some module's
`checkedIn` is `false`, so `generated_checked%` is `false`: `--build` reports
the build unchecked. A plugin's released checker is built with
`check_generated`. -/
def untrustedSound (env : Environment) (engine : String) (thm : Name) : Option String :=
  (untrusted? env [thm]).map fun why => s!"{engine}: {thm} rests on {why}"

/-- What the decision `e` selects claims of its lowering: nothing without one. -/
def EngineEntry.Claim [Boxes.Ambient] (e : EngineEntry) : Prop :=
  match e.lowered with
  | none => True
  | some l => match l.decision with
    | none => True
    | some d => d.kind.Claim l.lowering

/-- The claim `P` of the `i`-th entry, as a theorem states it. -/
def EngineEntry.At (P : ∀ [Boxes.Ambient], EngineEntry → Prop) : List EngineEntry → Nat → Prop
  | [], _ => False
  | e :: _, 0 => ∀ [Boxes.Ambient], P e
  | _ :: es, i + 1 => EngineEntry.At P es i

/-- The theorem that `e`'s decision meets its kind's claim, by the name its entry gives. -/
def EngineEntry.claimName? (e : EngineEntry) : Option Lean.Name :=
  letI := Boxes.Ambient.none
  e.lowered.bind fun l => l.decision.map (·.claimName)

/-- The theorems `e` names without holding their proofs, each with its field and the claim of `e` that the
field stands for. The claims of an exact run are in `SubstraitLean/Statements.lean`, above this file. -/
def EngineEntry.claims (e : EngineEntry) : List (String × Lean.Name × Lean.Name) :=
  [("exactRuns", e.exactRuns, `Substrait.EngineEntry.ExactRunsPosts),
    ("exactKeys", e.exactKeys, `Substrait.EngineEntry.ExactRunsKeys),
    ("lowered.decision", e.claimName?, ``EngineEntry.Claim)].filterMap
      fun (field, n?, claim) => n?.map (field, ·, claim)

/-- The theorems `e` names beside its soundness, each with its field. -/
def EngineEntry.cited (e : EngineEntry) : List (String × Lean.Name) :=
  e.claims.map (fun (field, n, _) => (field, n)) ++
    e.guardFreeName?.toList.map ("guardFree", ·) ++ e.marksName?.toList.map ("marks", ·)

open Lean Elab Meta in
/-- Fail unless each theorem that `e`, the `i`-th entry of `list`, names without its proof is a theorem
that states its field's claim of `e`. -/
def EngineEntry.checkClaims (e : EngineEntry) (list : Lean.Expr) (i : Nat) : TermElabM Unit := do
  for (field, n, claim) in e.claims do
    let some (.thmInfo _) := (← getEnv).find? n | throwError "{e.name}: {field}: {n} is no theorem"
    unless (← getEnv).contains claim do
      throwError "{e.name}: {field}: import SubstraitLean.Statements, which states its claim"
    unless ← isDefEq (← inferType (mkConst n))
        (mkApp3 (mkConst ``EngineEntry.At) (mkConst claim) list (toExpr i)) do
      throwError "{e.name}: {field}: {n} does not state the field's claim of this engine"

/-- Where `e` and `lifted`, the engines whose SQL is read under a verdict of their own
(`ContractCheck.liftedSemantics`), disagree on `e`, or none. A request is read by the list, since
`ContractCheck` imports no engine. -/
def EngineEntry.verdictProblem? (e : EngineEntry) (lifted : List String) : Option String :=
  match e.ownVerdict, lifted.contains e.name with
  | true, false => some s!"{e.name}: ownVerdict: true, and ContractCheck.liftedSemantics doesn't list it"
  | false, true => some s!"{e.name}: ownVerdict: false, and ContractCheck.liftedSemantics lists it"
  | _, _ => none

open Lean Elab Command Meta in
/-- `ContractCheck.liftedSemantics`, by its name: that file is not below this one. -/
unsafe def evalLiftedUnsafe : TermElabM (List String) := do
  unless (← getEnv).contains `Substrait.ContractCheck.liftedSemantics do
    throwError "import SubstraitLean.ContractCheck, which lists the engines with a verdict of their own"
  evalExpr (List String) (mkApp (mkConst ``List [.zero]) (mkConst ``String))
    (mkConst `Substrait.ContractCheck.liftedSemantics)

@[inherit_doc evalLiftedUnsafe, implemented_by evalLiftedUnsafe]
opaque evalLifted : Lean.Elab.TermElabM (List String)

open Lean Elab Command Meta in
/-- `#check_engine_profiles es`: fail the build unless the theorems that rows may name exist (in
`Substrait` or at the root, or `float-bounds`'s, `floatBoundsTheorems`), every row and rerun claim of
every engine of `es` that is proved names one about it (`ObsRow.miscites?`), and its rows are well-formed
(`EngineProfile.rowsWf`), within the core (`leCore`), consistent
and evidenced, with a bound, none negative, on every elementary function of one argument (`elemBounded`, ruling 409), an answer at every option (`answersAll`) and a raise at every read it refuses (`refusalsRaise`, ruling 517 F). That the engine is sound is the entry's type (`EngineEntry.sound`); that the proof is no `sorry` and rests on no axiom of its own is `untrustedSound`.
The theorems the entry names beside it (`EngineEntry.cited`) are held to `untrustedSound` too, those
without a proof in the entry must state their field's claim of it (`EngineEntry.checkClaims`), and so is
every proof the entries hold. An entry's `ownVerdict` must be what `ContractCheck.liftedSemantics` says of it
(`EngineEntry.verdictProblem?`, ruling 584's amendment B).
For this repository's engines the checks are also theorems, by `decide`; a
profile from outside states its own. -/
elab "#check_engine_profiles " t:term : command => do
  let (es, list) ← liftTermElabM do
    let e ← Term.elabTermEnsuringType t
      (mkApp (mkConst ``List [.zero]) (mkConst ``EngineEntry))
    Term.synthesizeSyntheticMVarsNoPostponing
    let e ← instantiateMVars e
    return (← evalEngines e, e)
  let env ← getEnv
  let lifted ← liftTermElabM evalLifted
  for (e, i) in es.zipIdx do
    if let some why := e.verdictProblem? lifted then throwError why
    if let some why := untrustedSound env e.rows.name e.soundName then throwError why
    liftTermElabM (e.checkClaims list i)
    for (_, n) in e.cited do
      if let some why := untrustedSound env e.name n then throwError why
  if let some why := untrusted? env list.getUsedConstants.toList then
    throwError "{", ".intercalate (es.map (·.name))}: a proof the entries hold rests on {why}"
  for thm in loweringTheorems.flatMap (·.2) ++ rowTheorems.map (·.1) do
    unless floatBoundsTheorems.contains thm ||
        [`Substrait ++ thm.toName, thm.toName].any (env.find? · matches some (.thmInfo _)) do
      throwError "the rows' lists: {thm} is no theorem"
  for e in es.map (·.rows) do
    if let some why := e.problem? then throwError "{e.name}: {why}"
    unless e.answersAll do throwError "{e.name}: an option a plan reads has no row in the table"

/-! ## For Python -/

open Lean (Json toJson) in
def Case.json : Case → List (String × Json)
  | .native => [("case", toJson "native")]
  | .upTo q => [("case", toJson "refines_up_to"), ("q", q.sparseJson)]
  | .approx b => [("case", toJson "approx"), ("bound", toJson b)]
  | .shim s => [("case", toJson "shim"), ("shim", toJson s)]
  | .precondition p => [("case", toJson "precondition"), ("precondition", toJson p)]
  | .refused => [("case", toJson "refused")]
  | .uncharacterized => [("case", toJson "uncharacterized")]
  | .inconsistent => [("case", toJson "inconsistent")]

open Lean (Json toJson) in
def Obligation.json (e : EngineProfile) (r : Obligation) : Json :=
  Json.mkObj <| [
    ("group", toJson r.group), ("option", toJson r.option),
    ("tool", toJson (match r.tool with
      | .raise => "raise" | .choose => "choose" | .leaveOpen => "open")),
    ("reference", toJson r.reference), ("engine", toJson r.engine),
    ("stated_missing", toJson r.statedMissing)] ++ r.case.json ++
    (match r.case with
      | .shim s => [("cost", toJson ((e.shimCost? s).map ShimCost.name))]
      | _ => []) ++
    (match r.evidence with
      | .proved thm ids => [("evidence", toJson "proved"), ("theorem", toJson thm), ("facts", toJson ids)]
      | .tested ids i => [("evidence", toJson "tested"), ("facts", toJson ids), ("issue", toJson i),
          ("version", toJson e.table.version)]
      | .probed ids i => [("evidence", toJson "probe"), ("facts", toJson ids), ("issue", toJson i),
          ("version", toJson e.table.version)]
      | .none => [("evidence", Json.null), ("facts", toJson ([] : List String))])

open Lean (Json toJson) in
/-- One engine of `--realizability`: its version, the theorem that its run is sound and the side
condition it is sound under, its shims with their costs, the functions it refuses, and `obligations
reference E`'s rows. -/
def EngineProfile.realizabilityJson (e : EngineProfile) (sound side : Option String) : Json :=
  let os := obligations e.table e.obs
  Json.mkObj [
    ("version", toJson e.table.version), ("theorem", toJson sound), ("side", toJson side),
    ("shims", Json.arr <| ((shimNames os).map fun s => Json.mkObj [
      ("name", toJson s), ("cost", toJson ((e.shimCost? s).map ShimCost.name))]).toArray),
    ("refused_functions", Json.arr <| (e.missing.map fun (f, ids) =>
      Json.mkObj [("function", toJson f), ("facts", toJson ids)]).toArray),
    -- Ruling 295 W: where the model allows any value at every call of a group, with
    -- ruling 315's label, which the reports read rather than copy.
    ("any_value", Json.arr <| (e.table.anyValueReads.map fun (g, o) =>
      Json.mkObj [("group", toJson g), ("option", toJson o)]).toArray),
    ("any_value_label", toJson openScopeLabel),
    ("rows", Json.arr <| (os.map (·.json e)).toArray)]

open Lean (Json toJson) in
/-- `substrait-check --realizability`, per engine (`EngineProfile.realizabilityJson`), with the theorem
and the side of its entry. -/
def realizabilityJson (es : List EngineEntry) : Json :=
  Json.mkObj <| es.map fun e =>
    (e.name, e.rows.realizabilityJson (reportedName e.soundName) (reportedName e.sideName))

end Substrait
