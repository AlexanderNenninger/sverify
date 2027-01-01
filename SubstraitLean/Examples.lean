import Sverify.Core.Kinds
import Sverify.Analysis.Refresh
import Sverify.DuckDB.Boxes
import Sverify.DuckDB.Profile
import Sverify.DuckDB.AvgSet
import Sverify.Core.Rewrites
import Sverify.Analysis.Incremental
import Sverify.Analysis.PruneAllowed
import Sverify.Analysis.Weighted
import Sverify.Analysis.Zone
import Sverify.Analysis.Terms
import Sverify.Analysis.Contracts
import Sverify.Analysis.Retention
import Sverify.Analysis.TouchedGroups
import Sverify.Analysis.TouchedFrames
import Sverify.Analysis.IncrementalAgg
import Sverify.Analysis.IncrementalFloat
import Sverify.Analysis.IncrementalMinMax
import Sverify.Analysis.IncrementalSemi
import Sverify.Analysis.Safety
import Sverify.Analysis.MarginSound
import Sverify.Analysis.AsofToleranceSound
import Sverify.Analysis.Keys
import Sverify.Analysis.Rows
import Sverify.Core.Completeness
import Sverify.Analysis.Compose
import Sverify.Analysis.TableFormat
import Sverify.Analysis.Pruning
import Sverify.Analysis.Implied
import Sverify.Analysis.Partition
import Sverify.Core.Allowed
import Sverify.Core.Ties
import Sverify.Analysis.Knowledge
import Sverify.Analysis.Guards
import Sverify.DuckDB.Lowering
import Sverify.DuckDB.Lift
import Sverify.DuckDB.LiftRefines
import Sverify.Analysis.Semantic
import SubstraitLean.Obligations
import Sverify.Core.Robust
import Sverify.Frontend.NullColumns
import Sverify.Core.AllowedNear
import Sverify.Analysis.AllowedAnalysis
import Sverify.Analysis.Refines
import Sverify.Analysis.Inline
import Sverify.Engines.Rewrite
import SubstraitLean.RunPlan
import Sverify.Analysis.Replay
import SubstraitLean.Statements
import SubstraitLean.Compose
import SubstraitLean.InputChecks
import SubstraitLean.Assumed
import SubstraitLean.Engine
import SubstraitLean.EngineBranch
import SubstraitLean.ContractCheck
import SubstraitLean.ProvedOn
import Sverify.Polars.OpenSums
import Sverify.Core.FloatExact
import Sverify.Core.FloatMoments
import Sverify.Polars.Runs
import Sverify.Spark.Runs
import Sverify.DuckDB.Runs

/-!
# Examples

The semantics is executable, so concrete plans can be run with `#eval` and
checked with `#guard` at build time.
-/

namespace Substrait.Examples
-- The examples run with DuckDB's black boxes (#1189).
open scoped Substrait.DuckDB

open Rel

/-! ## The writer's anchors under DuckDB's black boxes

Each anchor and name once, each in its area's range (`Write.areas`). They are
checked here so that the writer, and the verdict that imports it, depend on no
engine module (#1484, S1; `tests/test_lean_layers.py`). -/

example : ((@Write.declared DuckDB.boxes).map (·.1)).Nodup := nodup_of_nodupB (by decide +kernel)
example : ((@Write.declared DuckDB.boxes).map (·.2)).Nodup := nodup_of_nodupB (by decide +kernel)
example : (@Write.areas DuckDB.boxes).all fun (fs, lo) =>
    fs.all fun (a, _) => a < 100 || (lo ≤ a && a < lo + 100) := by
  decide +kernel

-- No row has the name of a function that the parser knows; a catalogue with one is refused (#6895).
#guard match Boxes.combine Parse.knowsName [Boxes.duckdb],
    Boxes.combine Parse.knowsName [{ aggregates := [
      { name := "sum", sql := "f({0})", arg := .int, result := .int, sample := .int 0 }] }] with
  | .ok _, .error why => why == Boxes.nameTaken "sum"
  | _, _ => false

/-- `orders(id, customer, amount)` -/
def orders : Table :=
  { arity := 3
    rows := [[.int 1, .str "ada", .int 30],
             [.int 2, .str "bob", .int 5],
             [.int 3, .str "ada", .null]] }

def cat : Catalog := fun
  | "orders" => orders
  | _ => ⟨0, []⟩

/-- `SELECT id, amount * 2 FROM orders WHERE amount > 10`, written the way a
Substrait producer emits it: Project appends column 3, Emit narrows to (0, 3). -/
def plan : Rel :=
  emit
    (project
      (filter (read "orders") (.bin .lt (.lit (.int 10)) (.field 2)))
      [.bin .mul (.field 2) (.lit (.int 2))])
    [0, 3]

#guard plan.eval cat == [[.int 1, .int 60]]

-- The null amount is filtered out: `10 < NULL` is NULL, not true.
#guard ((filter (read "orders") (.bin .lt (.lit (.int 10)) (.field 2))).eval cat).length == 1

-- A left join pads unmatched rows with nulls on the right.
#guard (join (read "orders") (values 1 [[.str "ada"]]) .left
          (.bin .eq (.field 1) (.field 3))).eval cat
       == [[.int 1, .str "ada", .int 30, .str "ada"],
           [.int 2, .str "bob", .int 5, .null],
           [.int 3, .str "ada", .null, .str "ada"]]

/-! ## Incremental maintenance

A change set on `orders`: delete order 1, insert order 4, and update order 2's
amount from 5 to 20 (a delete plus an insert). Change tables are named
`<table>$delta`. -/

def zcat : ZCatalog := fun t => ZSet.lift (cat t).rows

def customers : ZSet := ZSet.lift [[.str "ada"], [.str "bob"]]

def zcat₂ : ZCatalog := fun
  | "customers" => customers
  | t => zcat t

def Δ : ZCatalog := fun
  | "orders" => [([.int 1, .str "ada", .int 30], -1),
                 ([.int 4, .str "cy", .int 50], 1),
                 ([.int 2, .str "bob", .int 5], -1),
                 ([.int 2, .str "bob", .int 20], 1)]
  | "customers" => [([.str "cy"], 1)]
  | _ => []

def δ (t : String) : String := t ++ "$delta"

/-- What the engine sees: old tables plus change tables. -/
def engineCat (old : ZCatalog) : ZCatalog := fun t =>
  if t.endsWith "$delta" then Δ (t.dropEnd 6).toString else old t

-- The delta plan reads `orders$delta` and is itself an ordinary plan.
#guard (plan.delta δ).tables == ["orders$delta"]

-- ΔQ: order 1 leaves the result, orders 2 and 4 enter it.
#guard ZSet.consolidate ((plan.delta δ).zeval (engineCat zcat))
       == [([.int 1, .int 60], -1), ([.int 4, .int 100], 1), ([.int 2, .int 40], 1)]

-- Old result + ΔQ = recomputing from scratch (`Rel.incremental_sound`).
#guard (ZSet.consolidate (plan.zeval zcat ++ (plan.delta δ).zeval (engineCat zcat))).isPerm
       (ZSet.consolidate (plan.zeval (zcat + Δ)))

/-- `orders ⋈ customers ON orders.customer = customers.name`, with both
sides changing at once (the bilinear case). -/
def joinPlan : Rel := join (read "orders") (read "customers") .inner (.bin .eq (.field 1) (.field 3))

#guard (ZSet.consolidate (joinPlan.zeval zcat₂ ++ (joinPlan.delta δ).zeval (engineCat zcat₂))).isPerm
       (ZSet.consolidate (joinPlan.zeval (zcat₂ + Δ)))

-- The new `cy` customer joins with the newly inserted order 4.
#guard (ZSet.consolidate (joinPlan.zeval (zcat₂ + Δ))).contains
       ([.int 4, .str "cy", .int 50, .str "cy"], 1)

/-- The schema: `orders(id, customer, amount)` and `customers(name)`. -/
def zsc : Catalog := fun
  | "orders" => ⟨3, []⟩
  | "customers" => ⟨1, []⟩
  | _ => ⟨0, []⟩

/-- The ids of the joined orders: the view reads the id and the join key of
`orders`, never the amount (#1329). -/
def idPlan : Rel := .emit joinPlan [0]

#guard idPlan.colsOf zsc "orders" (List.range 1) == [0, 1]
#guard idPlan.colsOf zsc "customers" (List.range 1) == [0]
#guard idPlan.readsOnly zsc "orders" [0, 1]
#guard !idPlan.readsOnly zsc "orders" [0]

-- An aggregate reads its keys, its arguments, its filters and its sort keys (#6584):
-- `SUM(id) FILTER (WHERE name = 'cy')` over the whole table, and `FIRST(id ORDER BY amount)`.
private def aggOf (m : Measure) (gs : List Expr := []) : Rel := .aggregate (.read "orders") gs [m]
#guard (aggOf { fn := .sum, arg := .field 0 }).colsOf zsc "orders" [0] == [0]
#guard (aggOf { fn := .sum, arg := .field 0, filter := some (.bin .eq (.field 1) (.lit (.str "cy"))) }).readsOnly
  zsc "orders" [0, 1]
#guard (aggOf { fn := .pick false, arg := .field 0, sort := [{ col := 2 }] }).colsOf zsc "orders" [0] == [0, 2]
-- The key decides the rows, so it counts where the output leaves it out.
#guard (Rel.emit (aggOf { fn := .sum, arg := .field 0 } [.field 1]) [1]).colsOf zsc "orders" [0] == [1, 0]
-- `COUNT(*)` reads none, and `DISTINCT` over whole rows all of them.
#guard (aggOf { fn := .count, arg := .lit (.int 1) }).colsOf zsc "orders" [0] == []
#guard (Rel.emit (.distinct (.read "orders")) [0]).colsOf zsc "orders" [0] == [0, 1, 2]
#guard (Rel.distinct (.emit (.read "orders") [2])).colsOf zsc "orders" [0] == [2]
-- A semi join reads its condition's columns on both sides.
#guard (Rel.emit (.semi (.read "orders") (.read "customers") false
  (.bin .eq (.field 1) (.field 3))) [0]).colsOf zsc "orders" [0] == [0, 1]
#guard (Rel.semi (.read "customers") (.read "orders") false
  (.bin .eq (.field 0) (.field 2))).colsOf zsc "orders" [0] == [1]
#guard (aggOf { fn := .count, arg := .field 0 }).prunable
-- A limit, a window, a left join and an `UNNEST` stay at "all" (ruling 658, R8), below another operator too.
#guard [Rel.fetch (.read "orders") 0 none, .window (.read "orders") [0] [] [],
  .join (.read "orders") (.read "customers") .left (.bin .eq (.field 1) (.field 3)),
  .unnest (.read "orders") 1].all fun r => !r.prunable && !(Rel.distinct r).prunable

-- The store without the amount gives the view (`Rel.zeval_prune`).
#guard (ZSet.consolidate ((idPlan.pruneRead "orders" [0, 1] 3).zeval
         (zcat₂.prune "orders" [0, 1]))).isPerm (ZSet.consolidate (idPlan.zeval zcat₂))

/-! ## Windows -/

/-- Readings `(sensor, ts, value)`, out of order. -/
def readings : Rel :=
  .values 3 [[.int 1, .int 20, .int 7], [.int 2, .int 10, .int 5], [.int 1, .int 10, .int 3]]

/-- `LAG(value)` and `ROW_NUMBER()` per sensor, by timestamp. -/
def withPrev : Rel := .window readings [0] [{ col := 1 }] [.lag 2 1 .null, .rowNumber]

#guard withPrev.eval (fun _ => ⟨0, []⟩) ==
  [[.int 2, .int 10, .int 5, .null, .int 1],
   [.int 1, .int 10, .int 3, .null, .int 1],
   [.int 1, .int 20, .int 7, .int 3, .int 2]]

/-! ## Aggregates -/

/-- `SELECT customer, COUNT(*), SUM(amount), MAX(amount) FROM orders GROUP BY customer`:
`ada`'s NULL amount counts as a row but not as a value. -/
def totals : Rel :=
  .aggregate (read "orders") [.field 1]
    [{ fn := .count, arg := .lit (.int 1) }, { fn := .sum, arg := .field 2 },
     { fn := .max, arg := .field 2 }]

#guard totals.eval cat ==
  [[.str "ada", .int 2, .int 30, .int 30],
   [.str "bob", .int 1, .int 5, .int 5]]

-- Without grouping there is one row, even for no input.
#guard (Rel.aggregate (.values 1 []) [] [{ fn := .count, arg := .field 0 },
    { fn := .sum, arg := .field 0 }]).eval cat == [[.int 0, .null]]

-- Two-phase aggregation: `totals` on two shards of `orders`, then combined.
#guard
  let shards := [(cat "orders").rows.take 1, (cat "orders").rows.drop 1]
  let ms := [{ fn := .count, arg := .lit (.int 1) }, { fn := .sum, arg := .field 2 },
    { fn := .max, arg := .field 2 : Measure }]
  aggregateEval (keyFields 1) (combineMeasures 1 ms) (shards.flatMap (aggregateEval [.field 1] ms))
    == totals.eval cat

end Substrait.Examples

open Lean Elab Command in
/-- `#print axioms` of each theorem the module `m` declares, so a theorem added
there has its axioms audited without a line of its own here (#3551). -/
elab "#print_axioms_of_module " m:ident : command => do
  let env ← getEnv
  let some idx := env.getModuleIdx? m.getId | throwError "{m.getId} is not imported"
  let theorems := env.header.moduleData[idx.toNat]!.constNames.filter fun n =>
    !n.isInternalDetail && env.find? n matches some (.thmInfo _)
  if theorems.isEmpty then throwError "{m.getId} declares no theorem"
  for n in theorems do
    elabCommand (← `(#print axioms $(mkIdent n)))

-- Proofs rely only on Lean's standard axioms (no `sorry`), and
-- `python -m sverify_dev.trusted_base --check` fails on any other axiom
-- that `docs/trusted-base.md` does not list.
-- The statements a reviewer reads (`docs/review-guide.md`), every one of them.
#print_axioms_of_module SubstraitLean.Statements
-- Two checked requests, one reading the other's output (#4641, T2).
#print_axioms_of_module SubstraitLean.Compose
-- The preconditions, checked by the request's own plans (#4641, T8).
#print_axioms_of_module SubstraitLean.InputChecks
-- The assumed check beside the run (#4641, T7).
#print_axioms_of_module SubstraitLean.Assumed
-- The margin check of a threshold on a double sum, and on a sum of sums (#929, #5223).
#print axioms Substrait.margin_sum
#print axioms Substrait.Nest.near
#print axioms Substrait.margin_nest
#print axioms Substrait.Rel.eval_writeSorts
#print axioms Substrait.Rel.writeSorts_writeSorts
#print axioms Substrait.Rel.AllowedI.writeSorts
#print axioms Substrait.builtinEntries_honoursNulls
#print axioms Substrait.Polars.flatSide_iff
#print axioms Substrait.Polars.corr_degenerate_null
#print axioms Substrait.Polars.covGuard_covStat
#print axioms Substrait.Rel.eval_arity
#print axioms Substrait.Rel.kinds_sound
#print axioms Substrait.Expr.robust_of_kinds
#print axioms Substrait.filter_project_pushdown
#print axioms Substrait.filter_cross_pushdown_left
#print axioms Substrait.emit_project_identity
#print axioms Substrait.Rel.incremental_sound
#print axioms Substrait.Rel.zeval_lift
#print axioms Substrait.Rel.zeval_prune
#print axioms Substrait.Rel.allowedI_prune
#print axioms Substrait.Rel.allowedI_mask
#print axioms Substrait.ZSet.expand_prune_perm
#print axioms Substrait.Rel.incremental_sound_prune
#print axioms Substrait.Rel.incrementalK_sound
#print axioms Substrait.Rel.delta_evalK_eq
#print axioms Substrait.Rel.eval_eq_evalK
#print axioms Substrait.Rel.evalK_lift
#print axioms Substrait.Rel.evalK_mapW
#print axioms Substrait.Rel.weighted_eval
#print axioms Substrait.Rel.zeval_terms
#print axioms Substrait.contract_sound
#print axioms Substrait.Rel.mayIssues_sound
#print axioms Substrait.Rel.mayIssues_sound_all
#print axioms Substrait.Rel.noIssue_of_sumsFit
#print axioms Substrait.floatSumCR_mem
#print axioms Substrait.floatAvgCR_within
#print axioms Substrait.floatAvgCR_mem
#print axioms Substrait.floatSumCR_sign
#print axioms Substrait.floatSumCR_perm
#print axioms Substrait.FloatCode.sqrtMag_near
#print axioms Substrait.comomentNum_nonneg
#print axioms Substrait.Rel.eval_allowed
#print axioms Substrait.Rel.allowed_perm_eval
#print axioms Substrait.Rel.refines_of_perm
#print axioms Substrait.Rel.optimize_refines
#print axioms Substrait.Rel.AllowedP_mono
#print axioms Substrait.Rel.guardFree_allowed
#print axioms Substrait.Rel.duckdb_shim_allowed
#print axioms Substrait.Rel.eval_orderAllowed
#print axioms Substrait.Rel.orderAllowed_allowed
#print axioms Substrait.contract_sound_all
#print axioms Substrait.Rel.keys_sound_all
#print axioms Substrait.Rel.keyedWindows_soundAll
#print axioms Substrait.Rel.analyse_sound_all
#print axioms Substrait.Rel.analyse_sound
#print axioms Substrait.Rel.lane_eq
#print axioms Substrait.Rel.minRows_sound_all
#print axioms Substrait.Rel.minRows_sound_allI
#print axioms Substrait.Rel.aeval_soundWith
#print axioms Substrait.Rel.aeval_sound
#print axioms Substrait.Rel.aeval_sound_allowedSzWith
#print axioms Substrait.EnvMem.leftJoinRow
#print axioms Substrait.Rel.aeval_csimp
#print axioms Substrait.Rel.ratioPart_csimp
#print axioms Substrait.Knowledge.contract_sound
#print axioms Substrait.Knowledge.contract_sound_all
#print axioms Substrait.ContractCheck.check_proved_sound
#print axioms Substrait.ContractCheck.check_proved_allowed
#print axioms Substrait.ContractCheck.check_proved_raises_not
#print axioms Substrait.ContractCheck.check_proved_raises_not_allowed
#print axioms Substrait.contract_sound_allowed_fk
#print axioms Substrait.ContractCheck.check_keys_sound_allowed
#print axioms Substrait.ContractCheck.runs_exact_allowed
#print axioms Substrait.ContractCheck.verified_polars_runs_exact
#print axioms Substrait.ContractCheck.keys_polars_runs_exact
#print axioms Substrait.ContractCheck.verified_spark_runs_exact
#print axioms Substrait.ContractCheck.keys_spark_runs_exact
#print axioms Substrait.ContractCheck.verified_duckdb_runs_exact
#print axioms Substrait.ContractCheck.keys_duckdb_runs_exact
#print axioms Substrait.Rel.keys_sound_allowed
#print axioms Substrait.Rel.aeval_sound_allowed
#print axioms Substrait.contract_sound_allowed_unkeyed
#print axioms Substrait.ContractCheck.check_proved_on
#print axioms Substrait.ContractCheck.check_proved_on_duckdb
#print axioms Substrait.ContractCheck.check_proved_on_polars
#print axioms Substrait.ContractCheck.check_proved_on_spark
#print axioms Substrait.ContractCheck.check_proved_rows
#print axioms Substrait.ContractCheck.check_proved_conds
#print axioms Substrait.ContractCheck.check_deterministic_sound
#print axioms Substrait.ContractCheck.tiesIn_eq_nil
#print axioms Substrait.ContractCheck.Request.deterministicIn_eq
#print axioms Substrait.ContractCheck.check_deterministic_iff
#print axioms Substrait.Rel.fetch_clustered_open
#print axioms Substrait.Measure.mode_signed_zero_open
#print axioms Substrait.Measure.allowed_eq_of_ties
#print axioms Substrait.map_eq_of_perm_of_pairwise
#print axioms Substrait.ContractCheck.check_issues_sound
#print axioms Substrait.ContractCheck.check_unmarked_issues_sound
#print axioms Substrait.Rel.floatOpenSafeP_aggregate
#print axioms Substrait.Engine.polars_sum_example
#print axioms Substrait.SumOrder.near_tol
#print axioms Substrait.Measure.sumNear_of_tol
#print axioms Substrait.Engine.polars_sum_openSafe_tol
#print axioms Substrait.ContractCheck.check_issues_sound_all
#print axioms Substrait.ContractCheck.check_guard_free_sound
#print axioms Substrait.ContractCheck.check_optimized_sound
#print axioms Substrait.Knowledge.mayIssues_sound
#print axioms Substrait.Rel.orderAllowed_capReads
#print axioms Substrait.Rel.duckdb_refines
#print axioms Substrait.Lowering.lowerRel_raises
#print axioms Substrait.FloatCode.round_mono
#print axioms Substrait.Time.monthIndex_spec
#print axioms Substrait.Time.trunc_mono
#print axioms Substrait.Rel.keys_sound
#print axioms Substrait.Expr.uncast_eval
#print axioms Substrait.keys_sound_profile
#print axioms Substrait.keys_sound_profile_reset
#print axioms Substrait.keys_sound_profile_open
#print axioms Substrait.contract_sound_profile_open
#print axioms Substrait.keys_sound_profile_assumed
#print axioms Substrait.Rel.ranges_sound_all
#print axioms Substrait.partners_le_one_range
#print axioms Substrait.Rel.join_length_le_of_keyed
#print axioms Substrait.IoT.window_complete
#print axioms Substrait.window_tiebreak
#print axioms Substrait.Rel.window_deterministic
#print axioms Substrait.Rel.window_allColumns
#print axioms Substrait.window_orderFree
#print axioms Substrait.window_tieFree
#print axioms Substrait.KeyOn.eqVariants
#print axioms Substrait.Measure.abs_sound
#print axioms Substrait.Rel.capReads_eval
#print axioms Substrait.Rel.maxRows_sound
#print axioms Substrait.varOf_perm
#print axioms Substrait.corrOf_perm
#print axioms Substrait.Stat.clamp_near
#print axioms Substrait.Rel.capJoins_eval
#print axioms Substrait.Rel.issuesCapped_sound
#print axioms Substrait.FloatCode.ofInt_mono
#print axioms Substrait.FloatCode.ofInt_exact
#print axioms Substrait.FloatCode.ofInt_rel
#print axioms Substrait.FloatCode.toInt?_ofInt
#print axioms Substrait.FloatCode.ofDecimal_rel
#print axioms Substrait.FloatCode.ofDecimal_mono
#print axioms Substrait.FloatCode.toDecimal?_between
#print axioms Substrait.FloatCode.roundRat_rel
#print axioms Substrait.pairFacts_sound
#print axioms Substrait.Rel.ratioPart_sound
#print axioms Substrait.ratioSharpen_sound
#print axioms Substrait.aggregateEval_key
#print axioms Substrait.Triple.compose
#print axioms Substrait.Triple.of_contract
#print axioms Substrait.Triple.of_keys
#print axioms Substrait.Triple.of_aeval
#print axioms Substrait.RowsSat.update
#print axioms Substrait.KeyOn.update
#print axioms Substrait.Spec.update
#print axioms Substrait.Triple.maintained
#print axioms Substrait.Rel.stack_sound
#print axioms Substrait.Rel.chain_sound
#print axioms Substrait.ZSet.diff_correct
#print axioms Substrait.RowsSat.project_iff
#print axioms Substrait.Rel.zeval_weight_congr
#print axioms Substrait.ChangeFeed.of_diff
#print axioms Substrait.Rel.cdf_sound
#print axioms Substrait.ChangeFeed.of_changed_files
#print axioms Substrait.stats_table
#print axioms Substrait.stats_append
#print axioms Substrait.stats_bounds
#print axioms Substrait.stats_fact
#print axioms Substrait.stats_all_null
#print axioms Substrait.prune_sound
#print axioms Substrait.Rel.eval_pruned
#print axioms Substrait.stats_prune
#print axioms Substrait.DoubleStats.colStats_correct
#print axioms Substrait.strPrune_sound
#print axioms Substrait.strStats_prune
#print axioms Substrait.Rel.need_sound
#print axioms Substrait.Rel.need_eval
#print axioms Substrait.Rel.eval_sharded
#print axioms Substrait.Rel.keyRows
#print axioms Substrait.Sharding.coDisjoint
#print axioms Substrait.windowEval_sharded
#print axioms Substrait.aggregateEval_flatten_disjoint
#print axioms Substrait.Measure.combine_eval
#print axioms Substrait.twoPhase_correct
#print axioms Substrait.Rel.eval_algebraic
#print axioms Substrait.IntArgs.ofTypes_sound
#print axioms Substrait.Rel.shardSplit_sound
#print axioms Substrait.inI64_partial
#print axioms Substrait.floatSplit_sum
#print axioms Substrait.floatSplit_avg
#print axioms Substrait.absPart_eval
#print axioms Substrait.Rel.evalI_eq
#print axioms Substrait.Rel.guardFree_sound
#print axioms Substrait.Rel.optimize_sound
#print axioms Substrait.Expr.evalP_reference
#print axioms Substrait.Rel.duckdb_sound
#print axioms Substrait.Rel.duckdb_shim_sound
#print axioms Substrait.Lowering.lowerRel_sound
#print axioms Substrait.Lowering.lowerRelWith_sound
#print axioms Substrait.Rel.duckdb_guardFree_sound
#print axioms Substrait.Lowering.lower_correct
#print axioms Substrait.Lowering.lower_agreeOrRaises
#print axioms Substrait.Lowering.lowerRel_sound_dbl
#print axioms Substrait.Lowering.lowerRel?_sound_dbl
#print axioms Substrait.Lowering.duckdb_exact
#print axioms Substrait.liftDuckDB.total
#print axioms Substrait.liftReference.total
#print axioms Substrait.liftReference_refines_duckdb
#print axioms Substrait.Retention.final_unchanged
#print axioms Substrait.Retention.retention_sound
#print axioms Substrait.Retention.final_stable
#print axioms Substrait.Retention.expiry_sound
#print axioms Substrait.Retention.open_buckets_le
#print axioms Substrait.Retention.trunc_eq_bucket
#print axioms Substrait.TouchedGroups.touched_sound
#print axioms Substrait.TouchedGroups.touched_eval
#print axioms Substrait.TouchedGroups.touched_window_sound
#print axioms Substrait.TouchedFrames.outRow_local
#print axioms Substrait.TouchedFrames.framed_sound
#print axioms Substrait.TouchedFrames.framed_batch
#print axioms Substrait.LinearAgg.aggregate_state
#print axioms Substrait.LinearAgg.aggregate_maintained
#print axioms Substrait.LinearAgg.distinct_state
#print axioms Substrait.LinearAgg.distinct_maintained
#print axioms Substrait.LinearAgg.floatState_sound
#print axioms Substrait.LinearAgg.fsum_no_drift
#print axioms Substrait.LinearAgg.no_drift
#print axioms Substrait.LinearAgg.varState_sound
#print axioms Substrait.LinearAgg.covState_sound
#print axioms Substrait.LinearAgg.corrState_sound
#print axioms Substrait.ExtremeAgg.done_merge
#print axioms Substrait.ExtremeAgg.extreme_maintained
#print axioms Substrait.ExtremeAgg.map_maintained
#print axioms Substrait.ExtremeAgg.finish_iavg
#print axioms Substrait.SemiDelta.semi_maintained
#print axioms Substrait.SemiDelta.matchCount_by_key
#print axioms Substrait.Relation.Equiv_mono
#print axioms Substrait.Relation.Equiv_exact
#print axioms Substrait.Relation.Near_add
#print axioms Substrait.Rel.refines_of_same
#print axioms Substrait.Rel.RefinesBag.filter
#print axioms Substrait.Rel.RefinesBag.orderBy
#print axioms Substrait.Rel.RefinesBag.aggregate
#print axioms Substrait.Rel.RefinesBag.join
#print axioms Substrait.Rel.RefinesBag.semi
#print axioms Substrait.Rel.Refines.fetch
-- A plan inlined at the reads of its output (#4641, T3).
#print axioms Substrait.Rel.arity_substRead_bind
#print axioms Substrait.Rel.eval_substRead
#print axioms Substrait.Rel.allowed_bind_of_substRead
#print axioms Substrait.Rel.allowed_bind_of_substRead_once
#print axioms Substrait.Rel.inline_materialized
#print axioms Substrait.inline_two_reads_counterexample
#print axioms Substrait.Engine.Sound.of_refines
#print axioms Substrait.Engine.contract_sound_rewrite
#print axioms Substrait.Engine.contract_sound_runs_rewrite
#print axioms Substrait.Engine.Sound.runPlan
#print axioms Substrait.Engine.Sound.runPlanBag
#print axioms Substrait.ContractCheck.check_run_plan_sound
#print axioms Substrait.Rel.belowOrder_refines
#print axioms Substrait.Rel.rule_small
#print axioms Substrait.Rel.optimize_small
#print axioms Substrait.transferB_of_reads_sub
-- #2245, ruling 428 O1: the replay of an optimizer's script adds no axiom.
#print axioms Substrait.Rel.replay_sound
#print axioms Substrait.ContractCheck.run_plan_noRaise_duckdb
#print axioms Substrait.ContractCheck.Request.issuesIn_sound
#print axioms Substrait.Rel.unsorted_refinesBag_not_refines
#print axioms Substrait.Expr.robust_of_robustB
#print axioms Substrait.Expr.narrow_sound
#print axioms Substrait.Expr.robust_of_depends
#print axioms Substrait.contract_sound_allowed
#print axioms Substrait.Rel.floatOpenSafe_of_closed
#print axioms Substrait.contract_sound_allowed_closed
#print axioms Substrait.Engine.duckdb_lowers
#print axioms Substrait.Engine.polars_lowers
#print axioms Substrait.Engine.spark_lowers
#print axioms Substrait.Engine.LowersAs.of_same
#print axioms Substrait.Engine.branchB_view
#print axioms Substrait.Engine.exactRouteB_view
#print axioms Substrait.ContractCheck.Request.exactRoute_of_printed
#print axioms Substrait.Engine.duckdb_sound
#print axioms Substrait.Rel.polars_sound
#print axioms Substrait.Rel.spark_sound
#print axioms Substrait.Rel.spark_sound_or_raises
#print axioms Substrait.Engine.polars_sound
#print axioms Substrait.Engine.spark_sound
#print axioms Substrait.Engine.contract_sound
#print axioms Substrait.Engine.contract_sound_runs
#print axioms Substrait.Engine.contract_sound_runs_near
#print axioms Substrait.Engine.contract_sound_runs_class
#print axioms Substrait.Engine.polars_soundRuns
#print axioms Substrait.Engine.spark_soundRuns
#print axioms Substrait.Engine.spark_sound_join
#print axioms Substrait.Engine.duckdb_soundRuns
#print axioms Substrait.Engine.contract_sound_runsWritten
#print axioms Substrait.Rel.transfer_of_noDouble
#print axioms Substrait.Rel.floatOpenSafeP_of_noDouble
#print axioms Substrait.Engine.example_contract
#print axioms Substrait.Engine.duckdb_contract_example
#print axioms Substrait.Engine.polars_contract_example
#print axioms Substrait.Engine.spark_contract_example
#print axioms Substrait.Refresh.no_corruption
#print axioms Substrait.Refresh.record_describes_table
#print axioms Substrait.Refresh.quiet
#print axioms Substrait.UnFn.apply_approx
#print axioms Substrait.DuckAgg.avgBigint_nearRel
#print axioms Substrait.Lift.duckdb_marked
#print axioms Substrait.Zone.close_sat
#print axioms Substrait.Zone.add_sat
#print axioms Substrait.Zone.empty?_sound
#print axioms Substrait.Rel.marks_measure_finite
#print axioms Substrait.Expr.mayInfBin_sound
#print axioms Substrait.FloatCode.fdiv_ofInt_fin
#print axioms Substrait.FloatCode.fdiv_fin_of_one_le
#print axioms Substrait.FloatCode.fmul_fin_of_le_one
#print axioms Substrait.FloatCode.fadd_fin_of_zero
#print axioms Substrait.FloatCode.fsub_fin_of_zero
#print axioms Substrait.BinFn.shrinks_fin
#print axioms Substrait.decQuotFinite_sound
#print axioms Substrait.FloatCode.ofDecimal_zero
#print axioms Substrait.Expr.mayIssues_sound
#print axioms Substrait.Text.Find.findFrom_eq_fast
-- stat_degenerate's scope (ruling 295): the extra's NaN, the CORR guard's tie
-- to equal values, and the theorems that now unfold the NULL branch's names.
#print axioms Substrait.varOf_one_nonFinite
#print axioms Substrait.Stat.nanGuard_one_nonFinite
#print axioms Substrait.corrNull_iff
#print axioms Substrait.varOf_perm
#print axioms Substrait.covOf_perm
#print axioms Substrait.corrOf_perm
#print axioms Substrait.Stat.nanGuard_varStat
#print axioms Substrait.Measure.abs_sound
#print axioms Substrait.LinearAgg.varState_sound
#print axioms Substrait.LinearAgg.covState_sound
#print axioms Substrait.LinearAgg.corrState_sound
-- The aggregate shims written into the plan (#2539 B2).
#print axioms Substrait.Rel.AllowedI.aggShims
#print axioms Substrait.Rel.AllowedP.aggShims
-- The correction of Spark's and Polars's continuous quantile (#2824, ruling 319).
#print axioms Substrait.Shim.quant_diff_guard
#print axioms Substrait.Rel.AllowedI.arity
#print axioms Substrait.Rel.tolerateSites_refines
#print axioms Substrait.asofInner_refines
#print axioms Substrait.asofLeft_refines
-- A column of NULLs is written as the NULL (ruling 556).
#print axioms Substrait.Rel.nullCols_sound
#print axioms Substrait.Rel.evalI_fillNulls
#print axioms Substrait.Rel.raises_fillNulls
