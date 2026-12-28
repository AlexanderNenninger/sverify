import SubstraitLean.Obligations
import Sverify.DuckDB.Engine
import Sverify.Polars.Engine
import Sverify.Spark.Engine
import Sverify.DuckDB.Runs
import Sverify.Polars.Runs
import Sverify.Spark.Runs
import SubstraitLean.EngineTables
import Sverify.Engines.RelShims
import Sverify.Engines.AggShims

/-!
# The engines' Engine values, together (#900)

Each engine's `Engine` value and the proofs that its functions are within its
table and that its run is sound are in its package
(`engines/duckdb/Sverify/DuckDB/Engine.lean`,
`engines/polars/Sverify/Polars/Engine.lean`,
`engines/spark/Sverify/Spark/Engine.lean`); the structure and `Engine.Sound`
are engines-common (`engines/Sverify/Engines/Engine.lean`,
`engines/Sverify/Engines/Sound.lean`). This module checks them together.


`Engine.duckdb_noRaise_of_mayIssues` joins the two sides: an empty
`Rel.mayIssues` gives DuckDB's side condition (`Engine.NoRaiseSide`).
-/

namespace Substrait

/-- How Polars's plans are lowered. Its decimal
`AVG`s are divided first, and exact where the inputs' descriptions bound their operands (rulings 296
and 355). -/
def polarsLowered : LoweredEntry where
  profile := Profile.polars
  lowering := Lowering.polars
  families := Lowering.polarsFamilies
  coverage := polarsOn.coverage
  familiesOf := Lowering.polars_families
  renderings := Lowering.polarsRenderings
  asks := Polars.asks
  refusals := Lowering.polarsRefusals
  decision := some Lowering.polarsChoice

/-- How DuckDB's plans are lowered. -/
def duckdbLowered : LoweredEntry where
  profile := Profile.duckdb {}
  lowering := Lowering.duckdb
  families := Lowering.duckdbFamilies
  mark := Lowering.dtruncMark
  coverage := duckdbOn.coverage
  familiesOf := Lowering.duckdb_families
  renderings := Lowering.duckdbRenderings

/-- How Spark's plans are lowered. -/
def sparkLowered : LoweredEntry where
  profile := Profile.spark
  lowering := Lowering.spark
  families := Lowering.sparkFamilies
  coverage := sparkOn.coverage
  familiesOf := Lowering.spark_families
  renderings := Lowering.sparkRenderings
  refusals := Lowering.sparkRefusals

theorem Engine.duckdb_lowers [Boxes.Ambient] : (Engine.duckdb {} rfl).LowersAs (some duckdbLowered) :=
  fun r => Engine.duckdb_lower_eq r

theorem Engine.polars_lowers [Boxes.Ambient] : Engine.polars.LowersAs (some polarsLowered) :=
  fun _ => rfl

theorem Engine.spark_lowers [Boxes.Ambient] : Engine.spark.LowersAs (some sparkLowered) :=
  fun _ => rfl

/-- DuckDB's entry, under its default settings. -/
def duckdbEntry : EngineEntry :=
  { (engine_entry% Engine.duckdb_sound).withRows duckdbRows with
    lowered := some duckdbLowered, lowers := Engine.duckdb_lowers, guardFree := none
    marks := some { writes := Profile.duckdbWritten {}
                    cited := cited% fun hcat hA hF hT hr hsmall hs =>
                      Rel.duckdb_marks_written {} rfl hcat hA hF hT hr hsmall hs } }

/-- Polars's entry. It runs all of a plan's guards or none (`guardFree`). -/
def polarsEntry : EngineEntry :=
  { (engine_entry% Engine.polars_sound).withRows polarsRows with
    lowered := some polarsLowered, lowers := Engine.polars_lowers
    guardFree := some (cited% fun hcat hA hF hT hl hwf hsmall hs hm hx =>
      Rel.polars_sound_divided hcat hA hF hT (Engine.polars_lower hl) hwf hsmall hs hm
        ((Bool.or_eq_true_iff.mp hx).imp_left fun h => (Rel.exactOnV_view.mp h).1)) }

/-- Spark's entry. -/
def sparkEntry : EngineEntry :=
  { (engine_entry% Engine.spark_sound).withRows sparkRows with
    lowered := some sparkLowered, lowers := Engine.spark_lowers, guardFree := none }

/-- **The registry**: the engines of this repository, each with the proof
that its run is sound (`Engine.duckdb_sound`, `Engine.polars_sound`,
`Engine.spark_sound`). The checker is built over them (`checkerMain`). `lowered` is how each engine's
plans are lowered, which the per-plan answers fold over (#3574). -/
def builtinEntries : List EngineEntry := [duckdbEntry, polarsEntry, sparkEntry]

/-- The reports' tables (`builtinEngines`, `SubstraitLean/EngineTables.lean`)
are the registry's: each engine's table and observation rows come from its
`Engine` value here and from its profile there, and they agree. -/
theorem builtinEntries_rows : builtinEntries.map (·.rows) = builtinEngines := rfl

/-- **Every builtin engine keeps a key's stated NULL placement**
(`ProfileTable.HonoursNulls`), the hypothesis of `Rel.AllowedI.writeSorts`
(#2539): its `null_order` row answers a stated placement with that placement,
and its `clustered` row allows only the reference's. An external engine's
table is checked through the same decidable predicate. -/
theorem builtinEntries_honoursNulls :
    builtinEntries.all (fun e => letI := Boxes.Ambient.none; e.engine.table.honoursNullsB) =
      true := by
  decide +kernel

-- Of the built-in engines, only Polars's table opens `empty_group_aggregates` at the sums
-- (`AggFn.emptyOpen`), and a double `AVG` reads it nowhere (`emptyReads`, ruling 414); every one opens an option at `array_agg` (`AggFn.collectOpen`):
-- `empty_group_aggregates` on Polars and Spark, `agg_nulls` on DuckDB and Polars (rulings
-- 316, 330). The checker writes those through `Rel.aggShims`.
#guard letI := Boxes.Ambient.none; builtinEntries.all fun e =>
  [AggFn.sum, .iavg, .fsum].all (·.emptyOpen e.engine.table == (e.engine.name == "polars")) &&
    !AggFn.avg.emptyOpen e.engine.table &&
    AggFn.collect.collectOpen e.engine.table
#guard letI := Boxes.Ambient.none; builtinEntries.any fun e => e.engine.name == "polars"

-- The engines whose exact runs a theorem covers (#3811, #5021, ruling 478 amendment H): each
-- built-in engine, by its two theorems in `ContractCheck`.
#guard builtinEntries.map (fun e => (e.name, e.exactRuns, e.exactKeys)) ==
  [("duckdb", some `Substrait.ContractCheck.verified_duckdb_runs_exact,
      some `Substrait.ContractCheck.keys_duckdb_runs_exact),
   ("polars", some `Substrait.ContractCheck.verified_polars_runs_exact,
      some `Substrait.ContractCheck.keys_polars_runs_exact),
   ("spark", some `Substrait.ContractCheck.verified_spark_runs_exact,
      some `Substrait.ContractCheck.keys_spark_runs_exact)]

-- The engines whose own run a verdict under their own semantics stands for (ruling 375): DuckDB.
#guard (builtinEntries.filter (·.ownVerdict)).map (·.name) == ["duckdb"]

-- While DuckDB 2.0.1 is probed, the rendering of `round(x, d)` covers 1 to 22 digits and
-- cites duckdb-round-digits-3, since 2.0.1's own call lets the exact product decide a midpoint.
#guard letI := Boxes.Ambient.none
  !(duckdbRows.alsoProbed.contains "2.0.1") || Lowering.duckdbRenderings.all fun r =>
    match r.construct, r.params with
    | "UnFn.froundTo", some (lo, hi) => (lo, hi) == (1, 22) && r.facts.contains "duckdb-round-digits-3"
    | _, _ => true

-- IEEE division against each engine's table (ruling 517, #5114): the options it reads at which
-- the engine may give another value than the model's, and those whose asked behaviour the table
-- doesn't support. DuckDB's own division is the model's at every option, so its own verdicts
-- stand. Polars may give another value at the rounding, through a reciprocal. Spark gives no
-- other value: it raises on a zero divisor, so its table refuses `IEEE` there.
#guard letI := Boxes.Ambient.none; builtinEntries.map (fun e => (e.engine.name,
    ["rounding", "on_division_by_zero", "on_domain_error", "nan_creation", "float_overflow"].filter
      (extraAtB e.engine.table (.bin .fdivIeee)),
    (ctorReads (.bin .fdivIeee)).filter e.engine.table.refuses |>.map (·.2.1))) ==
  [("duckdb", [], []), ("polars", ["rounding"], []), ("spark", [], ["on_division_by_zero"])]
-- The reads each engine refuses, among those that ask for a behaviour (`askingReads`): no
-- engine a NULL placement, and Spark the zero divisor's `IEEE`, where it raises
-- (`EngineProfile.refusalsRaise`; ruling 517, amendments E and F).
#guard letI := Boxes.Ambient.none; builtinEntries.map (fun e =>
    (e.engine.name, askingReads.filter e.engine.table.refuses)) ==
  [("duckdb", []), ("polars", []), ("spark", [("fp.div", "on_division_by_zero", ["IEEE"])])]
-- DuckDB's table is within the reference's at every read of an IEEE division, and gives it no
-- other value at any (`CallExtra`), so `semantics="duckdb"` keeps its proofs over one.
#guard letI := Boxes.Ambient.none
  (ctorReads (.bin .fdivIeee)).all fun p => !extraAtB (Profile.duckdb.table {}) (.bin .fdivIeee) p.2.1
#guard letI := Boxes.Ambient.none
  let r : Rel := .project (.read "t") [.bin .fdivIeee (.field 0) (.field 1)]
  transferB r Profile.reference.table (Profile.duckdb.table {})
-- So a plan proved under DuckDB's table that divides doubles transfers to neither.
#guard letI := Boxes.Ambient.none
  let r : Rel := .project (.read "t") [.bin .fdivIeee (.field 0) (.field 1)]
  (builtinEntries.filter fun e => transferB r (Profile.duckdb.table {}) e.engine.table).map
    (·.engine.name) == ["duckdb"]

-- Ruling 295 W (#2697): where an engine's model allows any value at every call of a group
-- (`ProfileTable.anyValueReads`). The list only shrinks: each entry goes when a proof needs
-- its option's scope narrowed. `agg.first` is `first` and `last`, split from
-- `agg.pick` (D78), with the same `tie_pick` rows.
#guard letI := Boxes.Ambient.none; builtinEntries.map (fun e => (e.engine.name, e.engine.table.anyValueReads)) ==
  [("duckdb", [("int.shift", "shift_range"),
      ("fp.round", "float_to_int"), ("fp.floor", "float_to_int"), ("cast.num", "float_to_int"),
      ("str.case", "char_set"), ("agg.pick", "tie_pick"), ("agg.first", "tie_pick")]),
   ("polars", [("int.shift", "shift_range"), ("dec.arith", "decimal_rescale"),
      ("fp.div", "rounding"), ("fp.round", "rounding"), ("fp.round", "float_to_int"),
      ("fp.floor", "float_to_int"), ("cast.dec", "decimal_rescale"), ("str.case", "char_set"),
      ("agg.var", "distribution"), ("agg.pick", "tie_pick"), ("agg.first", "tie_pick")]),
   ("spark", [("fp.round", "float_to_int"),
      ("fp.floor", "float_to_int"), ("cast.dec", "decimal_rescale"), ("str.case", "char_set"),
      ("agg.var", "distribution")])]


-- `#check_engine_profiles builtinEntries` is in `SubstraitCheck.lean`, after every theorem an entry
-- names is built.

-- The theorems each engine's translation may cite.
#guard builtinEntries.map (fun e => (e.name, e.guardFreeName?.map reportedName,
    e.marksName?.map reportedName)) ==
  [("duckdb", none, some "Rel.duckdb_marks_written"),
   ("polars", some "Rel.polars_sound_divided", none),
   ("spark", none, none)]

-- No engine's certificate is empty: each but the reference has rows that
-- are not theorems (so `Refines` is a real hypothesis, which `#print axioms`
-- cannot show).
#guard letI := Boxes.Ambient.none; !(Engine.duckdb {} rfl).testedRows.isEmpty && !Engine.polars.testedRows.isEmpty &&
  !Engine.spark.testedRows.isEmpty && Engine.reference.testedRows.isEmpty

section
variable [Boxes.Ambient]

/-- **No issue, no raise on DuckDB**: where `Rel.mayIssues` finds no issue in
`r`, DuckDB's lowered plan does not raise (`Engine.NoRaiseSide`), so
`Engine.duckdb_sound` applies. It needs `Rel.looseSub`, as
`Rel.hasIssue_of_raises` does. A `SUM` that overflows is no `Rel.Raises` case:
`Rel.Raises` names the expressions evaluated on rows, and an aggregate's
overflow is `Rel.HasIssue`'s own `sumWraps` case. -/
theorem Engine.duckdb_noRaise_of_mayIssues {cat : Catalog} (hcat : cat.WF)
    {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {r : Rel} (hwf : r.WF cat) (hsm : r.Small cat) (hs : r.looseSub = true)
    (h : r.mayIssues cat A F T false = []) : (Engine.duckdb {} rfl).NoRaiseSide cat r := by
  intro r' hl hr
  cases hl
  obtain ⟨p, hp, -⟩ := Rel.hasIssue_of_raises false hs (Lowering.lowerRel_raises Lowering.duckdb_total Lowering.duckdb_allExact
      Lowering.duckdb_noneOnDbl hr)
  have := Rel.mayIssues_sound hcat hA hF hT hwf hsm p hp
  rw [h] at this
  cases this

end

end Substrait
