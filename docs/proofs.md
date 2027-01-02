# A map of the proofs

Sverify's guarantees are theorems of the Lean project in
[`core/`](../core) (the reference's semantics),
[`engines/`](../engines) (what every engine shares),
[`SubstraitLean/`](../SubstraitLean) and
[`float-bounds/`](../float-bounds). Each guarantee is listed with the
theorems it rests on and what each of them assumes, and each module with its
one job. [How it works](how-it-works.md) explains the checks in prose.

The theorems of the contract family have a page each, with an example you
can run: [theorem cards](theorems/README.md).

The top-level statements, over named predicates a reviewer can read without
the checker's internals, are in one file:
[`Statements.lean`](../SubstraitLean/Statements.lean).

## The guarantees and their theorems

Each theorem below is stated over one layer of the semantics, named in the
Layer column: `eval`, `Rel.eval`'s result
([the reference semantics](portable-semantics.md)); `OrderAllowed`, every
row order the reference allows; `Allowed`, every result `Rel.Allowed`
allows; `AllowedP`, a profile's allowed results; `Bags`, results as
multisets; `Equiv` and `Near`, results equal up to an observation or within a
tolerance; `RefinesUpTo`, one plan refining another; `zeval`, the Z-set
evaluation of changes. An `_all` twin of a theorem over `eval` states it
over `OrderAllowed`, and `Rel.eval_orderAllowed` gives the one from the
other. The usual assumptions are a well-formed catalog (`Catalog.WF`), a
well-formed plan (`Rel.WF`, decided by `checkWF`) and input rows that meet
the contract's preconditions.

Every `OrderAllowed` result is `Allowed` (`Rel.orderAllowed_allowed`). This
gives the order proofs for keys, functional dependencies and range conditions.
`AllowedI` describes results for a given profile table and implementation.
For the reference table and `Impl.lean`, it coincides with `Allowed`
(`Rel.allowedI_reference`), so the row bounds also hold for every order.

| Guarantee | Layer | Theorem | Module |
|---|---|---|---|
| A proved postcondition is TRUE on every output row | `eval` | [`contract_sound`](theorems/contract_sound.md) | `Contracts/Sound.lean` |
| … in every row order the reference allows | `OrderAllowed` | [`contract_sound_all`](theorems/contract_sound_all.md) | `Contracts/Sound.lean` |
| … where a declared foreign key (`sv.references`, a dbt `relationships` test) gives every left row of a LEFT JOIN a match, the join's right-hand columns are as non-NULL as the right side's own: the analysis reads the join as an inner join, and every result the plan as written may give is one the rewritten plan may give. The relationship is a precondition, listed in the report and checked on the data | `OrderAllowed` | `contract_sound_all_fk`, `Knowledge.contract_sound_all_fk`, `Rel.fkLeft_orderAllowed` | `LeftFk.lean` |
| What `substrait-check --contract` reports proved holds on the data's every allowed order: the checker's verdict is `contract_sound_all`'s on the postcondition's conditions projected over the request's transformation, which `parse` builds itself, for any data with the request's tables that meets its schemas, preconditions, keys and row caps (#1088, #1484) | `OrderAllowed` | `check_proved_sound` | `ContractCheck.lean` |
| … and its own evaluation raises on no row: each condition a proved postcondition adds raises no issue the profile counts on any row of the transformation's result, in every order the reference allows and on every result it allows, under `check_proved_sound`'s hypotheses (#4469, ruling 475) | `OrderAllowed`, `Allowed` | `check_proved_raises_not`, `check_proved_raises_not_allowed` | `ContractCheck.lean` |
| When `substrait-check --contract` reports a postcondition proved, it holds on the rows each engine's model computes for the translated plan (#1484, A6), whether or not the transformation is `closed` (ruling 490: where it has an open measure, the model computes one of the values the reference allows, and the engine's own value may be another double, #929), on any data that meets the request: DuckDB's (default settings, verified under the reference and lowered by `Lowering.duckdb`) on a report without issues under the reference that is `guard_free`, Polars's and Spark's on a `guard_free` one, each side condition taken from the report | `Allowed` | `check_proved_on`, `check_proved_on_duckdb`, `check_proved_on_polars`, `check_proved_on_spark`, `check_noRaise_duckdb`, `check_guardFreeSide` | `ProvedOn.lean` |
| When `substrait-check --contract` reports the transformation `deterministic`, every result the reference allows for it is `Rel.eval`'s up to the order of its rows, for any data that meets the request (`DataMeets`, #1484): the plan leaves no choice (`Rel.detPlan`, where a credited as-of site is none: `Rel.asofDet`) and computes no double `SUM` or `AVG`, whose zero the engine's order of additions picks (`Rel.zeroFree`, ruling 411), or a projection above each class pick and each such zero fixes its member, `CASE WHEN c = 0.0 THEN 0.0 WHEN isnan(c) THEN NaN ELSE c END`, and filters, projections, cross products and joins carry it where their condition has one value whichever member each open column takes (`Expr.readsView`) (`Rel.allFixed`, ruling 301, #2785) | `Allowed` | `check_deterministic_sound`, `check_deterministic_determined` (determined up to the exact level, any context), `Rel.allowed_view_perm`, `Rel.allowed_perm_eval_of_allFixed`, `Expr.fixedIn_eval` | `ContractCheck.lean`, `FixedMembers.lean` |
| When it reports the transformation `class_determined`, every result the reference allows for it is `Rel.eval`'s up to the order of its rows and the member of each class of D31 (`Row.canon`, D48); the class level drops the exact level's `noDoubles` guards, and above a class pick admits only operators that read their input up to the class, the others named in `class_places` | `Allowed` | `check_class_determined_sound`, `check_class_determined_determined` (determined up to the class level, where every double sits in a double column), `Relation.Equiv_classes_of_canon_perm`, `Rel.allowed_canon_perm_eval`, `classIn_eq_nil` | `ContractCheck.lean`, `AllowedAnalysis.lean` |
| When it reports the transformation `sequence_determined`, every result the reference allows for it is `Rel.eval`'s row by row: it is `deterministic`, and its sort's columns contain a key of its input, none clustered (`Rel.seqTotal`, `Rel.fetchTotalAt`) | `Allowed` | `check_sequence_determined_sound`, `check_sequence_determined_determined`, `Rel.allowed_eq_eval`, `Rel.orderBy_allowed_eq` | `ContractCheck.lean`, `AllowedAnalysis.lean` |
| A key `substrait-check --contract` reports proved is a key of every result the reference allows for the transformation, on data that meets the request (#1484) | `Allowed` | `check_keys_sound_allowed`, `checked_keys` | `ContractCheck.lean`, `Statements.lean` |
| Every issue the transformation can run into is in the report's `issues`, on data that meets the request, its bounds per key and the size hypothesis (#1484) | `eval` | `check_issues_sound` | `ContractCheck.lean` |
| Every issue the transformation can run into on any order the reference allows, and on the rows of each join input an engine may push a condition into (an empty other input included, #1484 R3), is in the report's `issues`, on data that meets the request, its bounds per key and the size hypothesis on every order | `OrderAllowed` | `check_issues_sound_all`, `Rel.issuesCapped_sound_all`, `checked_issues_all` | `IssuesAll.lean`, `Statements.lean` |
| A transformation the report calls `guard_free` computes the same rows with any faithful functions (#1484) | `eval` | `check_guard_free_sound` | `ContractCheck.lean` |
| The checker's rewrite of the transformation (its answer's `optimized`, whose rules `Report.rewrites` names) is well-formed, has the transformation's arity and gives its rows, on data that meets the request and its foreign keys (#1484) | `eval` | `check_optimized_sound` | `ContractCheck.lean` |
| The plan an engine runs in place of the transformation (`run_plan`, #1787) refines it up to the order of rows, and exactly unless the observation's rows level is `multiset`; it is as small as the transformation, reads no option and calls no function it does not, has no issue where the transformation has none (and runs only then, #2006), and is guard-free where it is; the report names the gate that keeps the transformation otherwise (`Report.rewrites.gate`). The `near` gate lets the rewrite run under an observation that coarsens `floats` (the plan's bound or a stated tolerance, #2105) only where neither plan has a double or an open measure and each transfers to the reference past the options only doubles read at every built-in engine, where `Rel.floatOpenSafeP_of_noDouble` discharges `Engine.contract_sound_runs_near`'s `hsafeE` (ruling 154) | `Allowed` | `check_run_plan_sound`, `Rel.belowOrder_refines`, `Rel.rule_small`, `Rel.optimize_small`, `transferB_of_reads_sub` | `RunPlan.lean` |
| `Verdict.PROVED` (every postcondition proved): every postcondition holds on every result the reference allows for the transformation, on data that meets the request, whether or not the transformation is `closed` (#2010, ruling 490); on an engine, by its evidence line (`verified_holds_duckdb`, `verified_holds_polars`, `verified_holds_spark`) | `Allowed` | `verdict_proved_sound` | `Statements.lean` |
| A request `sverify` verified exports its checked postconditions over every result the reference allows for its transformation, on data that meets the request: each postcondition, and each selected boolean expression as true on every row, as a fact a later query may assume (#4641, T1) | `Allowed` | `verified_holds_allowed`, `verified_selected_allowed` | `Statements.lean` |
| A plan that refines a verified request's transformation up to row order, such as a rewrite of it, keeps its checked postconditions, on every result it allows and on an engine's run of it where the engine's choices are the reference's at every option it reads (#4641, T5) | `Allowed` | `verified_holds_refining`, `verified_holds_runs_refining` | `Statements.lean` |
| A request that reads, as one of its tables, the output of a request `sverify` checked: where the link `linkB` holds, every result the reference allows for the producer is data that meets the consumer there, and a postcondition verified for the consumer holds after the producer. The link asks each precondition on the table to be an expression a proved postcondition selects, each key to cover a proved key, and the producer's analysis to lie within the table's schema; it refuses a range, row cap, minimum row count or foreign key on the table (#4641, T2) | `Allowed` | `dataMeets_iff`, `linkB_sound`, `bind_link`, `verified_after_allowed` | `SubstraitLean/Compose.lean` |
| A condition, its fields moved to the places a projection keeps them at, holds on the projected rows exactly when it holds on the full rows, where the projection keeps every column it reads; the same for a postcondition and the columns it keeps. This is what re-indexing a contract under pruning must do (#4641, T4) | `eval` | `RowsSat.project_iff`, `postRows_project`, `Post.holdsOn_project_iff` | `Compose.lean`, `Statements.lean` |
| The preconditions, checked on the data by the checker's own plans: a result the reference allows for a precondition plan, or for a table's check plan (the table's read with all its preconditions as columns), has every value TRUE exactly when the table meets those conditions, so where each table's plan the checker lists as `input_checks` passes, every table meets its preconditions. Keys, ranges, row caps and foreign keys stay premises (#4641, T8) | `Allowed` | `Rel.colExprs_pass_iff`, `Request.tableCheck_pass_iff`, `checked_requires_rows`, `check_inputChecks` | `SubstraitLean/InputChecks.lean`, `ContractCheck.lean` |
| One precondition plan, checked by its index in a table's check plan: the columns whose index in `input_checks` is the plan's position in `requires` are TRUE on every row exactly when the table meets that plan's conditions, so a reader that picks columns by index checks the plan it names (#4641, amendment O) | `Allowed` | `Request.tableCheck_requires_iff`, `Request.tableCheck_column_iff`, `Request.preIndicesOf_getElem` | `SubstraitLean/InputChecks.lean` |
| A store's base tables meet their row preconditions by the same plans: a view's registration and every batch run the per-table plan of each checked request on the table, bound to the rows to check. A quarantine split is proposed by Python and, for the preconditions a checked request plans, certified by those plans with no step of its own trusted: each request's plan passes on the rows kept, and the rows set aside, grouped by a request each is said to break, give that request's plan no row whose values are all TRUE. A plan's result is the group's rows' values up to order, so every row set aside for them breaks one, and no kept row breaks one. A refresh whose split either check rejects refuses, as does a split over a precondition a checked request states with no plan. A view's precondition that no checked request states is split on Python's word (`docs/trusted-base.md`). The reason a row carries is the proposal's label, checked in number per precondition. That the new state meets the preconditions is T9's (slice 11) (#4641, T8, ruling 482 amendment P) | `Allowed` | `Request.tableCheck_pass_iff`, `Request.tableCheck_allowed_perm` | `SubstraitLean/InputChecks.lean` |
| The assumed check, run beside the plan as a statement of its own, checks the assumptions: under the reference, where the check covers each assumed issue (an overflow to `±∞` outside a measure's argument, or a `SUM` that leaves its type, except a non-decimal `SUM(DISTINCT x)` and a window's `SUM` whose frames the order of tied rows decides) and the check plan has no choices, a result the reference allows for it with no `1` gives `Rel.AssumedHold` (#4641, T7); the report's `assumed_check.standalone` decides the check plan's premises (D3) and its `covered` the coverage (#3811) | `Allowed` | `assumed_pass_reference`, `assumed_pass_standalone`, `assumedCovered_of_in`, `Rel.assumedHold_of_check`, `Rel.assumedHold_of_check_in`, `Rel.allowed_pair_perm` | `SubstraitLean/Assumed.lean` |
| A verified postcondition holds on an engine's run of the plan to run, and on DuckDB's, Polars's and Spark's models of it from the report alone (the gate gives each its side condition, #2007) | `Allowed` | `verified_holds_run_plan`, `verified_holds_run_plan_duckdb`, `verified_holds_run_plan_polars`, `verified_holds_run_plan_spark`, `run_plan_guardFreeSide`, `run_plan_noRaise_duckdb`, `Request.issuesIn_sound` | `Statements.lean`, `RunPlan.lean` |
| An engine's run of the plan, where the checker decides the exact route (`Request.exactRoute`: branch (i) with no window keys, the engine's approximate table within the reference's choices at every option the plan reads) and D77 trusts the engine's run on branch (i) (`Engine.SoundRuns`), is a result the reference allows, on data that meets the request, has its declared kinds (`DataKinds`) and the size hypothesis over the engine's approximate table; for each engine, a verified postcondition and a reported key hold on it. The run rests on the reference's verdict for a plan the engine's table changes nothing for; the verdict under the engine's own profile (`meaning`) licenses none (#3811, ruling 478) | `Allowed` | `runs_exact_allowed`, `polars_runs_exact_allowed`, `verified_polars_runs_exact`, `keys_polars_runs_exact`, `spark_runs_exact_allowed`, `verified_spark_runs_exact`, `keys_spark_runs_exact`, `duckdb_runs_exact_allowed`, `verified_duckdb_runs_exact`, `keys_duckdb_runs_exact` | `Statements.lean` |
| The same on one hypothesis, the analysis's (`Knowledge`) | `eval`, `OrderAllowed` | `Knowledge.contract_sound`, `Knowledge.contract_sound_all`, `Knowledge.duckdb_sound` | `Knowledge.lean` |
| The analysis is sound: what it knows of a relation holds of its rows | `eval`, `OrderAllowed` | `Rel.analyse_sound`, `Rel.analyse_sound_all` | `Knowledge.lean` |
| The abstract evaluation bounds every column of every row | `eval`, `OrderAllowed` | `Rel.aeval_sound`, `Rel.aeval_sound_all` | `Contracts/Sound.lean` |
| … and every result an engine's approximate table allows, with `approx := true` (#2539 C1) | `AllowedI` | `Rel.aeval_sound_approx`, `Rel.facts_sound_allI` | `Contracts/Approx.lean` |
| … and every result the reference allows, whichever values its open measures take (`QUANTILE_CONT` between its neighbours, a black box over any order), with window keys sound there; a postcondition the checker proves holds on every allowed result (rulings 377, 381, 382, M3) | `Allowed` | `Rel.aeval_sound_allowed`, `Rel.aeval_sound_allowedSz`, `Measure.abs_sound_allowed`, `Rel.allowed_true`, `contract_sound_allowed_unkeyed`, `check_proved_allowed` | `Contracts/AllowedSound.lean`, `ContractCheck.lean` |
| … and with the foreign-key rewrite: a LEFT JOIN a foreign key matches reads as an inner join on every allowed result (M3) | `Allowed` | `Rel.fkLeft_allowed`, `Rel.fkMatchS_sound_allowed`, `contract_sound_allowed_fk` | `LeftFkAllowed.lean` |
| The relational facts derived through a plan hold of its rows | `eval`, `OrderAllowed` | `Rel.facts_sound`, `Rel.facts_sound_all` | `Contracts/Facts.lean` |
| A plan's upper row bound holds for any profile table and implementation. Its lower bound holds given lower bounds for the input tables | `AllowedI` | `Rel.maxRows_sound_allI`, `Rel.minRows_sound_allI` | `Contracts/Plan.lean` |
| The same bounds hold for every order and for evaluation | `OrderAllowed`, `eval` | `Rel.maxRows_sound_all`, `Rel.minRows_sound_all`, `Rel.maxRows_sound`, `Rel.minRows_sound` | `Contracts/Plan.lean` |
| A join whose condition determines a key of its right side has at most its left side's rows, and the abstract interpreter bounds an aggregate's input so (#2643, ruling 344) | `OrderAllowed` | `Rel.maxRowsK_sound_all`, `partners_le_one` | `Contracts/Plan.lean`, `Contracts/JoinCols.lean` |
| A foreign-key match the optimizer relies on holds: every row of the child has a parent row the join condition accepts (a rewrite's side condition; `references` as a precondition has no theorem of its own) | `eval` | `Rel.fkMatch_sound` | `Semantic.lean` |
| A derived key holds on the output | `eval`, `OrderAllowed` | [`Rel.keys_sound`](theorems/keys_sound.md), `Rel.keys_sound_all` | `Keys.lean` |
| A derived functional dependency holds on the output, and a key it leads to is a key: a key a join or a `GROUP BY` loses survives as a dependency, so grouping by a key and its attributes keeps the key (#1993, rulings 194 and 196) | `eval`, `OrderAllowed` | `Rel.keysFds_sound_all`, `Rel.fds_sound`, `KeyOn.of_fd`, `closeKeys_sound` | `Keys.lean`, `FunctionalDeps.lean` |
| … and on every result the reference allows. An aggregate key reads only the group columns (M3, ruling 382) | `Allowed` | `Rel.keysFds_sound_allowed`, `aggAllowed_key`, `Rel.keys_sound_allowed` | `Keys.lean`, `KeysAllowed.lean` |
| Derived range conditions hold on every result the reference allows | `Allowed` | `Rel.ranges_sound_allowed` | `Keys.lean` |
| A left join or inner join on non-overlapping ranges gives each left row at most one partner, so the left side's keys stay keys (`sv.non_overlapping`, #814) | `eval`, `OrderAllowed` | `Rel.ranges_sound_all`, `partners_le_one_range`, `Rel.keys_sound_all` | `Keys.lean` |
| `sv.asof_join`'s promises, stated in `ensures`: the match at or before it and within the tolerance; at most one output row per left row, so a key of the left table is a key of the output (`copiedFds_sound` carries the left key's dependency onto the row number through the ranking's projection, #1992). The join is a range join and a ranking window | `eval`, `OrderAllowed` | `contract_sound_all` | `Contracts/Sound.lean` |
| `sv.asof_join(how="left")` keeps one row per left row: every allowed result has as many rows as the numbered left input, by three facts of one operator each (`ROW_NUMBER` gives 1 once per partition, a LEFT join gives every left row a row that starts with it, `ROW_NUMBER` over the whole input numbers its rows), for a site of the builder's shape (`AsofSite.leftExact`, the checker's `left_exact`) (#1992, ruling 194) | `Allowed` | `AsofSite.left_exactly_one` | `AsofExact.lean` |
| An as-of join with a tolerance runs as the engine's own as-of join, then the tolerance's conjunct on the matched pair: every result the reference allows for that form it allows for the plan, for the builder's sites whose `on` column and bound are numbers of one kind (`AsofSite.ranked`, `AsofSite.toleranceKinded`, the checker's `ranked` and `tolerance_kinded`), in a plan none of whose measures leaves its value open (`Rel.closedB`) (#3833, ruling 424) | `Allowed` | `Rel.tolerateSites_refines` | `AsofToleranceSound.lean` |
| A window's result does not depend on how its ties are broken | `eval`, `OrderAllowed` | `Rel.window_deterministic`, `Rel.keyedWindows_soundAll` | `Keys.lean` |
| A plan with no reported issue raises no runtime error | `eval` | `Rel.mayIssues_sound` | `Safety.lean` |
| … on every order of the ties the reference allows: an engine that breaks a window's ties another way meets no unreported issue either (#1484) | `OrderAllowed` | `Rel.mayIssues_sound_all` | `Safety.lean` |
| A double divided by an integer cast to a double (`x / DOUBLE(n)`) does not overflow to `±∞`: a zero `n` raises first, and `\|n\| ≥ 1` keeps the quotient at most `x` (#1787) | `eval` | `fdiv_ofInt_fin`, `Expr.mayInfBin_sound` | `FloatArith.lean`, `Safety.lean` |
| A raise of the reference is an issue, so a plan with no reported issue meets DuckDB's side condition (`Engine.NoRaiseSide`), for a plan whose loose rows include its rows (`Rel.looseSub`). Where `Rel.looseSub` fails (an `UNNEST`, or a left join whose right side has a filter, an inner join or a `DISTINCT`), the step from a report without issues to "the reference does not raise" is not proved yet | `eval` | `Rel.hasIssue_of_raises`, `Rel.not_raises_of_assumed`, `Engine.duckdb_noRaise_of_mayIssues` | `ProfileImpl.lean`, `Engine.lean` |
| Row caps rule out `SUM` overflow | `eval` | `Rel.issuesCapped_sound`, `Rel.capJoins_eval` | `Rows.lean` |
| A relation's data size, the bytes of its values with each cell rounded up to its kind's slot, is at most its row bound times its row width: `rows × row_bytes` in the report (#219, ruling 399). The step from data size to memory is trusted | `Allowed`, `OrderAllowed` | `Rel.bytes_le_allowed`, `Rel.bytes_le_capped_all` | `Bytes.lean`, `IssuesAll.lean` |
| A well-formed plan on a well-formed catalog gives rows of its declared arity | `eval` | `Rel.eval_arity` | `Rel.lean` |
| On a catalog of doubles, every double a plan computes is a double's code, a stronger fact than an integer magnitude below the largest (ruling 248) | `eval` | `Rel.eval_dbl`, `Expr.eval_dbl`, `AggFn.apply_dbl` | `EvalDbl.lean`, `FloatDbl.lean` |
| The checker decides well-formedness | the plan | `Rel.checkWF_iff` | `Check.lean` |
| A well-kinded plan evaluates to its kinds | `eval` | `Rel.kinds_sound`, `Expr.kindT_sound` | `Kinds.lean` |
| A well-kinded plan's values have the kinds it states, so a double never passes for an integer and a `SUM` of decimals of one scale has that scale; a `SUM` gives one value in any order of its rows, and partial sums of decimals of a scale are decimals of that scale (the case of a `SUM` over mixed kinds is unreachable for a well-kinded plan) | `eval` | `Rel.kinds_sound`, `Expr.kindT_sound`, `sumOf_perm`, `sum_partials` | `Kinds.lean`, `Aggregate.lean`, `Decomposable.lean` |
| The fast evaluator computes the specification | `eval` | `Rel.evalFast_eq` | `EvalFast.lean` |
| `Rel.eval` gives a result the reference allows | `eval`, `Allowed` | `Rel.eval_allowed` | `Allowed.lean` |
| Every row order the reference allows is one `Rel.Allowed` allows | `OrderAllowed`, `Allowed` | `Rel.orderAllowed_allowed` | `Ties.lean` |
| An operator that factors through the multiset has one meaning over every order; a plan without choices one multiset, an unordered `FETCH` several | `OrderAllowed`, `Bags` | `Sem.eq_iff_of_permInv`, `Measure.orderAllowed_eq`, `Rel.bags_iff_perm_eval`, `Rel.bags_fetch_two` | `Seam.lean` |
| The model of DuckDB's functions, under DuckDB's default settings, computes the reference, for a plan within the size hypothesis (`Rel.Small`, `looseSub`) and with only assumed issues; that DuckDB's aggregates are the model's is trusted, so a double `SUM` or `AVG` on DuckDB is within the `sum_order` bound of the model by a trusted fact (it is not proved of DuckDB) ([#633](https://github.com/AlexanderNenninger/sverify/issues/633), [the theorem card](theorems/duckdb_sound.md)) | `eval` | [`Rel.duckdb_sound`](theorems/duckdb_sound.md) | `DuckDB/Profile.lean` |
| The generated DuckDB lowering computes the reference | `eval`, `AllowedP` | `Lowering.lowerRel_sound`, `Rel.duckdb_refines` | `Lowering.lean`, `Obligations.lean` |
| A lowered plan raises only where the reference may, for a total or a partial table, and for entries exact only on the rows an expression is evaluated on | `eval` | `Lowering.lowerRel_raises`, `Lowering.lowerRel?_raises`, `Lowering.lowerRel?_raises_at`, `Lowering.lowerRel?_raises_bounds`, `Rel.raises_mapExprs_at`, `Rel.raises_mapExprs_on` | `LoweringRaises.lean`, `LoweringBounds.lean` |
| A DuckDB SQL function the lift reads means what DuckDB computes: the template it lifts to agrees with `DuckDB/SQL.lean`'s meaning under each semantics, the proof in each generated `LiftEntry`'s `agree` field (checked when `check_generated` is on) | `eval` | `LiftEntry.of₁`, `LiftEntry.of₂` | `DuckDB/LiftProof.lean`, `DuckDB/Lift/Duckdb/*.lean`, `DuckDB/Lift/Reference/*.lean` |
| A Spark SQL function the lift reads means what Spark computes (D54, D73): the template it lifts to agrees with `SparkFn.meaning` under each semantics' profile (`Profile.spark`, or the reference's for `semantics="portable"`), the proof in each generated `SparkLiftEntry`'s `agree` field (checked when `check_generated` is on) | `eval` | `SparkLiftEntry.of₁`, `SparkLiftEntry.of₂` | `Spark/SQL.lean`, `Spark/LiftProof.lean`, `Spark/Lift/*.lean`, `Spark/Lift/Reference/*.lean` |
| Spark SQL lifted under the reference means Spark's value wherever it gives one (D54, #3120): every function the reference does not refuse gives Spark's value where the reference's meaning gives one, so every entry of `liftSparkReference` does | `eval` | `SparkFn.reference_refines_spark`, `SparkLiftEntry.refines_spark`, `liftSparkReference_refines_spark` | `Spark/LiftRefines.lean` |
| The lifted Spark `CAST(DOUBLE AS BIGINT)` gives a value only where Spark's is the reference's: not at the double `2⁶³`, where Spark saturates and the reference raises (ruling 304, `Spark.ftoiExcepted`) | `eval` | `SparkFn.castDoubleBigint_not_excepted` | `Spark/SQL.lean` |
| SQL lifted under the reference means DuckDB's value wherever it gives one (D54): every function the reference does not refuse gives DuckDB's value where the reference's meaning gives one, so every entry of `liftReference` does | `eval` | `DuckFn.reference_refines_duckdb`, `LiftEntry.refines_duckdb`, `liftReference_refines_duckdb` | `DuckDB/LiftRefines.lean` |
| DuckDB's native `avg` of integers gives one of the doubles `duckdb-avg-int` states, a set the lifted plan's value is in; an integer mean of small integers is exact, and every member is within one unit in the last place of the plan's value, or `16 · 2⁻⁵³` of it past `2⁵³` | `eval` | `DuckAgg.eval_allowed`, `DuckAgg.avgBigint_exact`, `DuckAgg.avgBigint_near`, `AggEntry.allowed_near`, `DuckAgg.avgBigint_nearRel` and the lifted entry's mark (D52, `Lift.duckdb_marked`) | `DuckDB/AvgSet.lean`, `DuckDB/Lift.lean` |
| A plan lowered with a partial table (one without an entry for every function) computes the reference, or raises; a plan with a function the table lacks is refused, naming it | `eval` | `Lowering.lowerRel?_sound`, `Rel.evalI_mapExprs_on` | `Lowering.lean`, `Profile.lean` |
| A lowered plan with the guards of issues it never meets dropped computes the reference, or raises | `eval` | `Lowering.lowerRelWith_sound`, `Lowering.lowerRelWith_mayIssues_sound` | `LoweringRaises.lean` |
| A lowered expression agrees with the reference or raises, for any table with every guard kept; where every entry it uses is exact (`UnEntry.exact`), it raises only where the reference does; an entry stated on doubles only (`UnEntry.onDbl`) needs a catalog of doubles and a plan whose constants are doubles (rulings 250, 252, 254) | `eval` | `Lowering.lower_agreeOrRaises`, `Lowering.lower_correct`, `Lowering.lowerRel_sound_dbl`, `Lowering.lowerRel?_sound_dbl`, `Rel.evalI_mapExprs_rows`, `Rel.exprRows_dbl` | `Lowering.lean`, `Profile.lean`, `EvalDbl.lean` |
| The generated Spark lowering computes the reference, or raises, on a catalog of doubles for a plan whose constants are doubles; a plan with `power` or `atan2` of doubles is refused, naming them; IEEE division is the one entry that may raise where the reference has a value (Spark under ANSI at a zero divisor), and `floor` and `ceil` the only ones stated on doubles (rulings 248, 249, 254) | `eval` | `Rel.spark_lowered_sound`, `Lowering.spark_exact_except`, `Lowering.spark_onDbl_only` | `Spark/Lowering.lean`, `Spark/LoweringLemmas.lean` |
| DuckDB's templates without their guards (`to_sql(guards=False)`), for a plan with only assumed issues, compute the reference, or raise | `eval` | `Rel.duckdb_guardFree_sound`, `Lowering.duckdb_guardsFor_none` | `DuckDB/Lowering.lean`, `DuckDB/LoweringOn/Guards.lean` |
| Unless the shimmed plan raises, DuckDB returns a result the reference allows | `Allowed` | `Rel.duckdb_shim_allowed` | `DuckDB/Lowering.lean` |
| The model of Polars's functions, on the plan its generated table lowers, after the shims, computes the reference, for a plan within the size hypothesis (`Rel.Small`, `looseSub`), with only assumed issues, and with every expression lowered by an exact entry (`hx`: `Rel.ExactOnB` or `Rel.ExactOnAB`, reported as `exact_lowering`) ([the theorem card](theorems/polars_sound.md)) | `eval` | [`Rel.polars_sound`](theorems/polars_sound.md), `Rel.polars_sound_or_raises`, `Rel.polars_sound_divided`, `Rel.eval_divideFirst`, `Lowering.polars_exact`, and one `Polars.<shim>` or shared `Shim.<name>` lemma per shim | `Polars/Engine.lean`, `Engines/DivideFirst.lean`, `Polars/Shims.lean`, `Shims.lean` |
| Spark under ANSI, lowered by its generated table and after the shims, computes the reference, on a catalog of doubles for a plan whose constants are doubles: with its guards dropped where every function's entry is exact (no IEEE division), or with every guard kept where Spark does not raise (ruling 277) | `eval` | [`Rel.spark_sound`](theorems/spark_sound.md), `Rel.spark_sound_or_raises`, `Lowering.lowerRel?_raises_dbl` and one `Spark.<shim>` or shared `Shim.<name>` lemma per shim | `Spark/Engine.lean`, `LoweringRaises.lean`, `Spark/Shims.lean`, `Shims.lean` |
| Dropping the SQL's guards changes no result: a plan whose only possible issues are integer `SUM`s runs correctly without per-row checks | `eval` | `Rel.guardFree_sound`, `Rel.evalI_eq` | `Guards.lean` |
| A marked expression meets no issue on the rows its marks were decided on, so its checks, the one against `±∞` included, never fire there; DuckDB runs the marked expressions without them (ruling 223), and runs the root the checker writes, with nested calls' arguments bound, with that root's marks unchecked: the size hypothesis is stated on the written root (ruling 228) | `eval` | `Expr.issues_nil_of_safe`, `Expr.issues_nil_of_safe_cond`, `Rel.duckdb_marks`, `Rel.duckdb_marks_written`, `Rel.evalG_marks`, `Rel.eval_bindArgs`, `Rel.WF_bindArgs` | `Guards.lean`, `DuckDB/Profile.lean`, `Bind.lean` |
| Binding arguments to columns before writing keeps the rows and the errors | `eval` | `Rel.evalI_bindArgs`, `Rel.eval_bindArgs`, `Rel.raises_bindArgs` | `Bind.lean` |
| A column that is `NULL` by its form holds `NULL` in every row, and reading the `NULL` in its place keeps the rows and the errors | `eval` | `Rel.nullCols_sound`, `Rel.evalI_fillNulls`, `Rel.eval_fillNulls`, `Rel.raises_fillNulls` | `NullColumns.lean` |
| Each engine profile refines the core | `AllowedP` | `Rel.allowed_duckdb_core`, `Rel.allowed_polars_core`, `Rel.allowed_substrait_core` | `DuckDB/Tables.lean`, `Polars/Tables.lean`, `Substrait/Profile.lean` |
| An engine's functions are ones its table allows (`Impl.Within`): DuckDB's with IEEE operations where they do not raise, Polars's profile with its own error side (`Polars.impl`); a plan that does not raise computes the same rows with them | `AllowedP` | `Profile.duckdb_withinOk`, `Polars.impl_within`, `Profile.okImpl_within`, `Rel.eval_okImpl`, `Rel.AllowedE.allowedP` | `DuckDB/Engine.lean`, `Polars/Engine.lean` |
| A proved contract holds on each engine's model (#900): under the engine's side condition (`Engine.NoRaiseSide` for DuckDB; `Engine.PolarsSide` for Polars: `Engine.GuardFreeSide` with no decimal multiply, or, decimal `AVG`s divided first (`DecimalAvg.divideFirst`), ones whose operands the inputs' descriptions bound (`Rel.ExactOnDiv`, rulings 296 and 355), or `Engine.NoRaiseSide`; `Engine.SparkSide` for Spark: a catalog of doubles (ruling 248 G3), a plan whose constants are doubles, and `Engine.GuardFreeSide` with no IEEE division or `Engine.NoRaiseSide`, the two `Engine.ExactOrNoRaiseSide`; none for the reference), the rows the model of DuckDB (default settings), Polars, Spark or the reference computes for it are a result the reference allows (`Engine.Sound`), so the postconditions hold on them; on the engine's actual result, D16's claim (`Engine.Runs`), where the engine's choices are the reference's at the plan's options (`htr`), or where every result the engine's table allows is near one of the reference's orders (`Rel.FloatOpenSafeP`, which `Rel.floatOpenSafeP_aggregate` discharges for a root aggregate's double `SUM` and `AVG`, and #929 tracks elsewhere) | `Allowed` | `Engine.duckdb_sound`, `Engine.polars_sound`, `Engine.spark_sound`, `Engine.reference_sound`, `Engine.Sound.allowedP`, `Engine.contract_sound`, `Engine.contract_sound_runs`, `Engine.contract_sound_runs_near`, `contract_sound_near`, and one instance of `Engine.contract_sound`'s hypotheses for each engine (`Engine.example_contract`, `Engine.duckdb_contract_example`, `Engine.polars_contract_example`, `Engine.spark_contract_example`; `Engine.polars_sum_example` for `Engine.contract_sound_runs_near`) | `Sound.lean`, `OpenSums.lean`, `DuckDB/Engine.lean`, `Polars/Engine.lean`, `Polars/OpenSums.lean`, `Spark/Engine.lean` |
| Equal up to an observation: an equivalence, and a finer observation's equality implies a coarser one's | `Equiv`, `Near` | `Relation.Equiv_mono`, `Relation.Equiv_exact`, `Relation.Near_add`, `Relation.Equiv_classes_of_canon_perm` | `ObsEquiv.lean` |
| Two results within a tolerance remain within any looser tolerance (`Tol.Le` compares tolerances using `OLe` on each column) | `Near` | `Relation.Near_mono` | `ObsEquiv.lean` |
| A plan is determined up to an observation when every allowed result is equal to `Rel.eval`'s up to it: a finer observation's determinism gives a coarser one's, two allowed results are equal in the composed context, a refinement of a determined plan is determined, and a sound engine's model, a pair of them, and an engine's actual result (where its choices are the reference's) give the one observed answer (#1285) | `DeterminedUpTo` | `Rel.DeterminedUpTo.mono`, `Rel.DeterminedUpTo.pair`, `Rel.RefinesUpTo.determined`, `Engine.Sound.equiv_eval`, `Engine.sound_agree`, `ProfileTable.Runs.equiv_eval` | `Allowed.lean`, `Sound.lean` |
| A rewrite refines the plan up to an observation; `optimize` up to the order of rows; an unsorted plan does not refine its `ORDER BY` twin exactly | `RefinesUpTo` | [`Rel.refines_of_perm`](theorems/refines_of_perm.md), `Rel.refines_of_same`, [`Rel.optimize_refines`](theorems/optimize_refines.md), `Rel.unsorted_refinesBag_not_refines` | `Allowed.lean`, `AllowedAnalysis.lean`, `Semantic.lean` |
| A refinement of a subplan refines the plan around it: up to the order of rows through `FILTER`, `PROJECT` and `EMIT`, exactly above every other operator but `FETCH`, which needs an exact one below | `RefinesUpTo` | `Rel.RefinesBag.filter`, `Rel.RefinesBag.orderBy`, `Rel.RefinesBag.aggregate`, `Rel.RefinesBag.join`, `Rel.Refines.fetch` and the other operators' lemmas | `Refines.lean` |
| A rewrite script an optimizer proposes, replayed step by step, refines the plan up to the order of rows on data that meets the preconditions: each step a rule where `Rel.rule` returns it and its result leaves no choices; a step under a `FETCH` whose input refines only up to the order of rows, or in a left join's right input whose arity changes, is refused (#2245, rulings 428 and 429) | `RefinesUpTo` | `Rel.replay_sound`, `Rule.applyAt_sound`, `Rel.replaceAt_sound`, `Rel.climb_sound` | `Replay.lean` |
| A table holding one allowed result of a subplan stands for it where every read of the table is an aggregate's input (`readsUnordered`), which reads its input in any order: the run and a margin check read one value of the summed input (#2792, ruling 307) | `Allowed` | `Rel.allowed_substRead`, `Rel.arity_substRead` | `Refines.lean` |
| A plan inlined into the plan that reads it computes the sequence under one evaluator, and a fused run inherits what was proved of the sequence where the consumer reads the input at most once or the producer is bag-determined: each of its allowed results is the consumer's over some allowed result of the producer. Without that premise it is false: an unordered `FETCH 1` read twice by a cross join (#4641, ruling 482, T3) | `eval`, `Allowed` | `Rel.eval_substRead`, `Rel.arity_substRead_bind`, `Rel.inline_materialized`, `inline_two_reads_counterexample` | `Inline.lean` |
| An engine's run of a rewrite that refines the plan is a result the reference allows for the plan as written; a contract verified on the plan as written holds on it, with every bound and check computed from that plan; the plan to run falls back to the one as written where the engine does not translate the rewrite or its side condition's check fails | `Allowed` | `Engine.Sound.of_refines`, `Engine.Sound.of_refinesBag`, `Engine.contract_sound_rewrite`, `Engine.contract_sound_runs_rewrite`, `Engine.Sound.runPlan`, `Engine.Sound.runPlanBag` | `Rewrite.lean` |
| A narrowed postcondition proved on every order holds on every allowed result of a plan whose open measures nothing reads to choose rows (`Rel.FloatOpenSafe`): a closed plan (`Rel.closedB`, decidable: no `QUANTILE_CONT`; a double `SUM` or `AVG` is closed since D25, and `VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR` since D30) | `Allowed` | `contract_sound_allowed`, `contract_sound_allowed_closed`, `Rel.floatOpenSafe_of_closed` | `AllowedNear.lean`, `AllowedAnalysis.lean` |
| A postcondition that depends on nothing the observation ignores, or a comparison narrowed by the tolerance, holds on every result equal up to the observation | `Equiv` | `Expr.robust_of_depends`, `Expr.robust_of_depends_canon`, `Expr.robust_of_depends_flat`, `Expr.robust_of_kinds` (ContractCheck: the order of elements spared where no column read may hold a list, #2005), `Expr.robust_of_robustB`, `Expr.narrow_sound` | `Robust.lean` |
| Sources within a tolerance give a result within the plan's fold of it (`Rel.tol`), node after node in a pipeline; tolerances add along a chain in one cell (`M∞`) and summed over the rows (`M₁`) | `Near` | `Rel.plan_near`, `Rel.pipeline_near`, `Relation.NearT.add`, `Relation.NearL1.add` | `Lipschitz.lean` |
| Sources within an `M₁` budget give a result within the plan's `M₁` fold (`Rel.tol1`): a union adds budgets, a cross counts each side's once per row of the other, and a `SUM` or `AVG` grouped by exact keys takes its column's budget once plus a cost per input row (the groups' budgets sum within the input's) | `Near` | `Rel.plan_nearL1`, `PairsWithin.cross`, `PairsWithin.groups`, `aggregateEval_nearL1`, `Measure.l1_cell` | `LipschitzL1.lean` |
| A `SUM` or `AVG` of a tolerated column is within the fold's bound, from the column's range and the input's rows in the sources' knowledge, and a `MIN` or `MAX` within its argument's, on canonical codes | `Near` | `Measure.tolOut_cell`, `Measure.minMaxOut_cell`, `aggregateEval_near`, `Rel.rowsK_sound` | `Lipschitz/Measures.lean`, `Lipschitz/Arith.lean` |
| `x ± y`, `x · y`, `x / c`, and `x / y` with `y`'s range clear of zero, of tolerated doubles (D31) are within the fold's bounds, from the operands' ranges in the sources' knowledge | `Near` | `Expr.arithTol_sound`, `Expr.tolA_sound`, `fadd_near`, `fmul_near`, `fdiv_lit_near`, `fdiv_near`, `round_pair₂` | `Lipschitz/Arith.lean` |
| A correctly rounded `SUM` or `AVG` of values paired within `e` codes is within `g·(e + 1)` (`SUM`) or `e + 1` (`AVG`) codes plus the rounding of both sides; of values whose distances sum to `D`, within `D + g` or `D + 1` (`M₁`). Both from one bound on the exact sums | `Near` | `floatSumCR_of_exact`, `floatAvgCR_of_exact`, `floatSumCR_near`, `floatAvgCR_near`, `floatSumCR_nearL1`, `floatAvgCR_nearL1`, `Measure.fsum_near`, `Measure.avg_near` | `FloatNear.lean`, `Lipschitz/Basic.lean`, `LipschitzL1.lean` |
| Each route and class of `report.routes`: `native` (verified under the engine's own profile) is `Engine.contract_sound` at that profile; `translated` is `Lowering.lowerRel_sound` (DuckDB), [`Rel.polars_sound`](theorems/polars_sound.md) (Polars) or [`Rel.spark_sound`](theorems/spark_sound.md) (Spark) from the reference; `transfer` is `Rel.AllowedP_transfer`, which the checker decides option by option (`Rel.transfer_of_transferB`); class `exact` is one of these without an observation, `observed` adds `contract_sound_near`, `shim` the shim's lemma. The table that says how each engine realises each option is consistent with the reference's choices and backed by recorded evidence | `Allowed`, `AllowedP` | `Engine.contract_sound`, `Lowering.lowerRel_sound`, `Rel.polars_sound`, `Rel.spark_sound`, `Rel.AllowedP_transfer`, `Rel.transfer_of_transferB`, `contract_sound_near`, `obligations_consistent`, `obligations_evidenced` | `Sound.lean`, `Lowering.lean`, `Polars/Engine.lean`, `Spark/Engine.lean`, `Transfer.lean`, `Obligations.lean` |
| A result one profile allows, another allows too, option by option | `AllowedP` | [`Rel.AllowedP_mono`](theorems/allowedp_mono.md), `Rel.AllowedP_transfer` | `AllowedP.lean`, `Transfer.lean` |
| Every function constructor has a row in the function table, or a stated reason to read no option; the reference refuses no read of a plan | `Functions.rowOf`, `Rel.reads` | `Ctor.covered`, `Rel.reads_answered` | `Functions.lean`, `ProfileReportCases.lean` |
| A result an engine's table allows is one the reference allows, where every option the plan reads is within the reference there or unreached: no call is in its scope on any reference result of the plan's inputs, from the issue analysis on the plan with its reads capped (`Rel.capReads`, #6826), the absence of doubles, or of lists, at the calls and keys that read an option on them, non-empty groups, divisors that are nonzero constants, or starts shown not to be 0; so the contract holds under the engine's own profile, and each key derived from the capped plan, on tables within the request's row caps (`DataMeets.caps`; without caps the hypothesis is empty) (#2545, rulings 308 to 310) | `AllowedP` | `Rel.allowed_of_unreached`, `Rel.not_hitsAll_of_noIssues`, `Rel.doubleCols_sound`, `Rel.not_hitsAll_of_doubleSite`, `Rel.keyValue_noDouble`, `Rel.not_hitsAll_of_listSite`, `Rel.not_hitsAll_of_nonEmpty`, `Rel.not_hitsAll_of_nonzero`, `Rel.allowed_of_basis`, `contract_sound_profile`, `keys_sound_profile` | `ProfileReport.lean`, `ProfileReportCases.lean`, `core/Sverify/Core/NoDouble.lean`, `DoubleSites.lean`, `NonzeroDivisor.lean` |
| Where an option without a basis moves only some columns, a postcondition, or a key derived with the plan's reads capped, reading none of them, on rows it does not choose, holds under the engine's own profile: each result the engine's table allows agrees on those columns with one the reference allows (#3175, ruling 384) | `AllowedP` | `Rel.taint_sim`, `TaintSources.ofReset_sim`, `contract_sound_profile_reset`, `keys_sound_profile_reset` | `TaintSim.lean`, `TaintReset.lean`, `ProfileReportCases.lean` |
| Such a postcondition or key also holds where the engine gives any value at all at a site the table doesn't describe, such as a `SUM` that leaves its type and is a wider integer in the engine's own SQL (#6353, ruling 631). Every site where the issue analysis can list a `SUM` past its type is a source | `AllowedOpen`, a superset of `AllowedP` | `Rel.taint_simOpen`, `Rel.allowed_of_open`, `contract_sound_profile_open`, `keys_sound_profile_open`, `Rel.HasIssue.sumWraps_source` | `TaintSim.lean`, `TaintReset.lean`, `ProfileReportCases.lean` |
| A result a profile allows for a plan without doubles, the reference allows, where the profile's table with the reference's choices at the options only doubles read transfers; such a plan without open measures is `Rel.FloatOpenSafeP` | `AllowedP` | `Rel.transfer_of_noDouble`, `Rel.floatOpenSafeP_of_noDouble` | `NoDouble.lean` |
| An engine's double `SUM` under a non-`EXACT` order (D35) is finite and in a range computed from its inputs' range and row bound | `AllowedP` | `SumOrder.bound` | `SumBound.lean` |
| An engine's double `AVG` under every `sum_order` (D35) is finite and in a range computed from its inputs' range and row bound; each sum and mean `AllowedP` allows is within `2(n + 1) · Σ(\|xᵢ\| + 2⁻¹⁰²²) · 2⁻⁵³` of the exact sum (times `n` for a mean, plus one more rounding) | `AllowedP` | `AvgOrder.bound`, `SumOrder.near`, `AvgOrder.near` | `MarginSound.lean` |
| A double `SUM` or `AVG` that `Measure.finiteAnyOrder` accepts (a finite interval, a row cap `n ≤ 2³²` and `SumOrder.near`'s margin) has a finite canonical code under every `sum_order`, `-0.0` among its values included (D35's canonical clause, ruling 242); a measure `Rel.marks` marks (slot `i + 1`) is one, so the writer drops its check against `±∞` (#1787 item 4) | `AllowedP` | `SumOrder.canon_fin_of_bound`, `AvgOrder.canon_fin_of_bound`, `Measure.finiteAnyOrder_sound`, `Rel.marks_measure_finite` | `MarginSound.lean` |
| An engine's double `SUM` of integers with `Σ \|xᵢ\| ≤ 2⁵³` is the exact sum under every `sum_order`, and its `AVG` the reference's (D35, amended 2026-11-19), so a measure of converted integers with `N · max M 1 ≤ 2⁵²` has no tolerance | `AllowedP` | `SumOrder.int_exact`, `AvgOrder.int_exact`, `FloatSums.int_exact`, `floatSum_int` | `MarginSound.lean` |
| The margin check of a threshold filter on a double `SUM` or `AVG` (#929), in the core's doubles: a group's row `marginCount` does not flag passes the check, and a group passing it on one sum or mean `AllowedP` allows has every allowed sum or mean, and the reference's, strictly on one side of `t` | `AllowedP` | `margin_row`, `margin_row_cols`, `check_sum`, `check_avg`, `margin_sum`, `margin_avg` | `MarginSound.lean` |
| The same for a `SUM` over double sums at any depth (#5223): with a weight of at least `Σ (wᵢ + 3)` in the count's place, a check passing on one value an engine may give the nest has every such value, and the reference's, strictly on one side of `t` | `AllowedP` | `Nest.near`, `margin_nest` | `MarginSound.lean` |
| A comparison with an expression that passes a double sum's column (`Expr.sumCol`: the `CASE` that finishes DuckDB's sum, #341) is decided as the comparison with the sum, on two rows whose extremes are the same but for a zero's sign (#6684) | `eval` | `Expr.passes_eval`, `margin_finish` | `MarginSound.lean` |
| A delta plan computes the change of the view | `zeval` | `Rel.delta_correct`, `Rel.incremental_sound` | `Incremental.lean` |
| A view over a store whose table holds only the columns the view reads (`Rel.readsOnly`, decided), consolidated, gives every row its weight, and the delta rule holds over that store (#1329, ruling 116 A2) | `zeval` | `Rel.zeval_prune`, `Rel.incremental_sound_prune` | `Incremental.lean` |
| Under every engine's table, a plan without a limit, window, left join or `UNNEST` (`Rel.prunable`) allows the same results where the columns it doesn't read (`Rel.readsOnly`, decided) are NULL, and over a store that holds only the others, in any row order. A batch masked like the store moves the masked input to the new masked input, so each maintenance theorem applies to the masked table (#6584, ruling 658) | `AllowedI` | `Rel.allowedI_mask`, `Rel.allowedI_prune`, `Rel.allowedP_prune`, `Rel.allowed_prune`, `Rel.masked_change` | `PruneAllowed.lean` |
| `Rel.eval` is weighted evaluation over `Nat`: every unordered arm (filter, project, emit, cross, joins, union, sort, `DISTINCT`, semi and anti joins, unnest) at once, with the ordered and aggregate nodes read through the seam | `eval` | `Rel.eval_eq_evalK` | `WSet.lean` |
| The delta plan computes the change of the view for any weights; over a semiring, weight-1 rows give `Rel.eval`; changing the weights by a map that keeps `*` and `1` commutes with evaluation | `zeval`, `eval` | `Rel.incrementalK_sound`, `Rel.delta_evalK_eq`, `Rel.evalK_lift`, `Rel.evalK_mapW` | `WSet.lean` |
| The weight-column encoding runs Z-set plans on a bag engine | `zeval` | `Rel.weighted_eval` | `Weighted.lean` |
| Union-free terms add up to the plan | `zeval` | `Rel.zeval_terms` | `Terms.lean` |
| `COUNT`, `SUM` and `DISTINCT` are maintained from their state, one row per class of keys, as the reference allows | `Allowed` | `aggregate_maintained`, `distinct_maintained` | `IncrementalAgg.lean` |
| `SUM`, `AVG`, `VAR`, `STDDEV`, `COVAR` and `CORR` of doubles are maintained exactly, with no drift over any batches | `eval` | `no_drift`, `floatState_sound`, `varState_sound`, `covState_sound`, `corrState_sound`, `limbs_grouped` | `IncrementalFloat.lean` |
| `COUNT`, integer or decimal `SUM`, `MIN` and `MAX` together are maintained over a batch, as the reference allows: the groups it only inserts into from their state, the groups it deletes from by recomputing them on the new input | `Allowed` | `extreme_maintained` | `IncrementalMinMax.lean` |
| An integer `AVG` with an integer result is its group's sum divided by its count, truncated. The theorem is about one bag of rows; a decimal `AVG`'s finish from its maintained sum and count has no theorem | `eval` | `finish_iavg` | `IncrementalMinMax.lean` |
| Semi and anti joins are maintained from a match count | `eval` | `semi_maintained` | `IncrementalSemi.lean` |
| Recomputing only the groups a batch touches is exact. So is recomputing only the touched partitions of a window, or the touched frames where they are RANGE frames around their own row over one ascending column. Both need that no two input rows are tied on the partition and order columns, before or after the batch | `eval` | `touched_sound`, `touched_window_sound`, `framed_sound` | `TouchedGroups.lean`, `TouchedFrames.lean` |
| No stream of admissible batches changes a final time bucket. Dropping the final buckets from the state changes no result for one batch, also where the source expires rows of final buckets in it; that this repeats over a stream with expiries is [trusted](trusted-base.md#tested) | `eval` | `final_stable`, `retention_sound`, `expiry_sound` | `Retention.lean` |
| A change feed gives the change of every view in the incremental fragment (`Rel.Incremental`) | `zeval` | `Rel.cdf_sound`, `ChangeFeed.of_diff`, `ChangeFeed.of_changed_files` | `TableFormat.lean` |
| A linear plan runs shard by shard | `eval` | `Rel.eval_sharded`, `Rel.eval_twoPhase` | `Partition.lean` |
| `--shard`'s split plans compute the plan | `eval` | `Rel.shardSplit_sound` | `Partition.lean` |
| Skipping files by their statistics changes no result | `eval` | `Rel.eval_pruned`, `stats_prune`, `strStats_prune`, `prune_sound` | `Pruning.lean`, `TableFormat.lean` |
| An implied predicate on a base table keeps every output row | `eval` | `Rel.need_sound` | `Implied.lean` |
| Contracts compose across a pipeline | `eval`, `zeval` | `Rel.stack_sound`, `Rel.chain_sound` | `Compose.lean` |
| A dbt test sverify-dbt proves holds on every run whose inputs pass their tests: the model's compiled SQL is a plan verified under its adapter's engine profile (`semantics="duckdb"` for dbt-duckdb, `semantics="spark"` for dbt-spark), the tests on its inputs are its preconditions and its own tests are its postconditions | `AllowedP` | `contract_sound_profile`, `keys_sound_profile` | `ProfileReportCases.lean` |
| The rows quarantine keeps meet every precondition and key | `eval` | `Catalog.kept_sound`, `kept_pre`, `kept_keys` | `Quarantine.lean` |
| Algebraic rewrites keep the result: filters merge (`Filter(Filter(r,p),q) = Filter(r, p AND q)`, under three-valued logic too), a true filter and a fetch of zero rows go, filters distribute over `UNION ALL` and push below a `ProjectRel` or into a side of a `CrossRel`, `UNION ALL` commutes up to bag equivalence, an inner join is a filtered cross product, and emitting a `ProjectRel`'s input columns removes it | `eval` | `filter_filter`, `filter_true`, `fetch_zero_none`, `filter_unionAll`, `unionAll_comm`, `join_inner_eq_filter_cross`, `filter_project_pushdown`, `filter_cross_pushdown_left`, `emit_project_identity` | `Rewrites.lean` |
| Rewrites from contract facts and keys keep the result, whichever rules the gate turns on (`Rule.onByDefault`) | `eval` | `Rel.optimize_sound` | `Semantic.lean` |
| A double `SUM` or `AVG` is within the reported `epsilon` | the reals (`float-bounds/`) | `StdModel.epsilon_sum_cr`, `StdModel.epsilon_avg_cr` (against the reference's correctly rounded value, D25), `StdModel.epsilon_sum_rel`, `StdModel.epsilon_avg_rel` | `float-bounds/FloatBounds/Epsilon.lean` |
| Two runs of a double `SUM` or `AVG` are within twice the reported absolute `epsilon`, and within its relative `epsilon` (the rerun check, #2631) | the reals (`float-bounds/`) | `rerun_abs`, with `StdModel.epsilon_sum_rel` and `StdModel.epsilon_avg_rel` already between two runs; `rerun_rel_of_ref` for a relative bound per run against the reference | `float-bounds/FloatBounds/Epsilon.lean` |
| An engine's `VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR` are within the reported `epsilon` of the reference's exact moments rounded once (D30): Welford's update with Chan's merge (DuckDB), with Spark's own update and merge (nested at most 59 deep for `COVAR_*` and `CORR`), and on Polars two-pass blocks (ungrouped) or Welford's update (grouped) with Schubert and Gertz's merge; the variance is `≥ 0`, and `CORR` within `1 + 3E/L + 8u` under a lower bound `L` on both variances | the reals (`float-bounds/`) | `StdModel.core_var_chan`, `StdModel.core_cov_chan`, `StdModel.core_corr_chan`, `StdModel.epsilon_var_cr`, `StdModel.epsilon_stddev_cr`, `StdModel.epsilon_cov_cr`, `StdModel.core_var_polars`, `StdModel.core_cov_polars`, `StdModel.core_corr_polars`, `StdModel.epsilon_var_polars`, `StdModel.epsilon_stddev_polars`, `StdModel.core_var_spark`, `StdModel.epsilon_var_spark`, `StdModel.epsilon_stddev_spark`, `StdModel.core_cov_spark`, `StdModel.core_corr_spark`, `StdModel.epsilon_cov_spark` | `float-bounds/FloatBounds/Chan.lean`, `ChanCorr.lean`, `SchubertGertz.lean`, `CovSG.lean`, `CorrSG.lean`, `SparkStats.lean`, `SparkCov.lean` |
| Every summation order the engines' facts record adds integers with `Σ \|xᵢ\| ≤ 2⁵³` exactly, under `StdModel.ExactInts` (D35, amended 2026-11-19) | the reals (`float-bounds/`) | `StdModel.Summed.int_exact`, `StdModel.kahan_int`, `StdModel.TreeSum.int_exact` | `float-bounds/FloatBounds/IntExact.lean` |
| Sharded double sums are near the sequential sum | the reals (`float-bounds/`) | `StdModel.sharded_near`, `StdModel.sharded_avg_near` | `float-bounds/FloatBounds/Shard.lean` |
| A group's double sum, in any order an engine adds, is within `(γₙ + u) · Σ(\|xᵢ\| + tiny)` of the reference's; a group passing the engine-computed check `\|fl(v − t)\| > fl(cₙ · fl(A + n · tiny))` is farther than twice that from `t`, so every evaluation of its sum lies on the reference's side of `t` | the reals (`float-bounds/`) | `StdModel.epsilon_group`, `StdModel.mag_le_absSummed`, `StdModel.check_sound`, `margin_sound`, `StdModel.margin_check`, `StdModel.epsilon_group_avg`, `StdModel.check_sound_avg`, `StdModel.margin_check_avg` | `float-bounds/FloatBounds/Margin.lean` |
| A sink's refreshes, with crashes, late writes of crashed processes, lost acknowledgements, racing writers, other applications' commits and deploys, never apply a change to a table it was not computed from, and the sink's record names its table. A change lands only on the node's newest commit, adjacent commits of one plan are of strictly later versions, a restarted process that resumed from the record doesn't replace the table in full while that record is the node's newest, of the same plan, and no other application has written since, and every table and record an observer sees is one a failure-free run reaches. Once the environment is quiet (no source change, deploy, foreign commit, crash or lost acknowledgement, and no write of a crashed process in flight), the processes' own steps reach the deployed plan's state of the source and keep it ([`Refresh.quiet`](theorems/refresh_quiet.md)). That the processes take those steps, the fairness half of convergence, is an assumption and not proved; the [chaos suite](../python/tests/chaos/) exercises it. They assume only that the state is reachable (`Reachable`), for a durable source and writers deciding as `Refresh.next` (`tests/test_refresh_next.py`). The model has one source: for a node over several durable ones, only `Refresh.Sources.forward` is proved: under one plan, with no other plan's commit in between, no commit takes a source back. It speaks of `Refresh.Sources.Commits`, not of reachable states, and so assumes that each commit was decided against the record it replaces ([trusted base](trusted-base.md)). Sources whose versions can't be ordered between two jobs are outside it. Outside the model are also a node that reads the clock and a restart whose source no longer holds the changes since the record, nor its table at that version, where sverify computes the node again and replaces the table. [the refresh protocol's findings](refresh-findings.md) lists what the protocol's model found | the refresh protocol | [`Refresh.no_corruption`](theorems/refresh_no_corruption.md), [`Refresh.record_describes_table`](theorems/refresh_record_describes_table.md), [`Refresh.read_is_head`](theorems/refresh_read_is_head.md), [`Refresh.monotone`](theorems/refresh_monotone.md), `Refresh.Sources.forward`, `Refresh.next_unchanged`, `Refresh.next_resumes`, `Refresh.no_needless_rewrite`, `Refresh.observable`, `Refresh.no_needless_rewrite_reachable`, `Refresh.quiet` | `Refresh.lean` |
| The same holds for a source that cannot restore (`from_frame`, #988), whose versions count one process's reads and whose records carry the digest of the contents: no change is applied to a table it was not computed from, the record names the table, a change lands only on the newest commit, adjacent commits of one plan are of versions that do not go down and of other contents, and a restarted process that resumed from the record doesn't replace the table in full under the conditions of the row above. The model resumes whatever the source's first read holds. sverify resumes only where that read has the recorded contents, and replaces the table otherwise, which the model leaves out. Once the environment is quiet (no source change, deploy, foreign commit, crash or lost acknowledgement) and no write of a crashed process is in flight, the processes' own steps reach the deployed plan's state of the source and keep it (`RefreshSnap.quiet`, the same fairness limit as `Refresh.quiet`). They assume only that the state is reachable (`Reachable`), for writers deciding as `RefreshSnap.next`. `python/tests/test_refresh_snapshot_next.py` runs each of its cases against `Sink._commit` | the refresh protocol | `RefreshSnap.no_corruption`, `RefreshSnap.record_describes_table`, `RefreshSnap.read_is_head`, `RefreshSnap.monotone`, `RefreshSnap.no_needless_rewrite`, `RefreshSnap.quiet`, and the witnesses `RefreshSnap.merge_reachable`, `RefreshSnap.zombie_reachable`, `RefreshSnap.lost_ack_reachable`, `RefreshSnap.conflict_replace_reachable` | `RefreshSnapshot.lean` |

`Examples.lean` prints the axioms of the main theorems with
`#print axioms`, so a build shows what each rests on.

## What is trusted

[The trusted base](trusted-base.md) lists everything a result rests on that
the Lean kernel does not check: the project's axiom, its `opaque` and
`implemented_by` constants, what tests cover and what nothing covers, each
with what retires it. `python/tests/test_trusted_base.py` keeps it complete.

## The modules

One line per module, by layer: values and expressions first, then
relations, then the checkers on them, then the tables, profiles and
generators, then the trusted reading and writing.

### The core: `core/Sverify/Core/`

The reference's semantics, in the Lake package `sverify-core` (#1189). It
imports nothing but Lean: `lake build` in `core/` builds it alone, and CI
runs that build as the guard. The modules below it import the core as
`Sverify.Core.*`. The core is parametric in the black-box catalogue: its
evaluator, `Rel.Allowed` and its theorems take `[Boxes.Ambient]`, and it
declares no instance. An engine's theorems name the instance: DuckDB's is
`open scoped Substrait.DuckDB` (`DuckDB/Boxes.lean`).

| Module | Job |
|---|---|
| `FloatFormat.lean` | Binary floating-point formats as integer codes in the SQL order |
| `Float.lean` | Doubles and timestamps as integer codes |
| `Value.lean` | Nullable values, rows and bag-semantics relations |
| `FloatMoments.lean` | Exact dyadic moments (`n Σx² − (Σx)²` and the co-moment) and correctly rounded square roots of rationals, for #918 |
| `ExactBound.lean` | Exact arithmetic for the reported bounds (#660): square roots rounded outward, an upper bound on `exp`, and a bound written as JSON rounded up |
| `FloatExact.lean` | `SUM` and `AVG` of doubles as the exact sum rounded once (D25), with their bounds |
| `FloatArith.lean` | `+ − × ÷` of doubles as the exact result rounded once (D31), IEEE 754's signed zeros and NaN, and their bounds (`add_scaled` …) |
| `FloatDbl.lean` | Every double operation gives a double's code (`FloatFormat.Dbl`): rounding to 53 bits, the arithmetic of D31, native results, `floor`, `ceil`, `fmod` |
| `EvalDbl.lean` | `Value.dbl` through every function, aggregate, window and plan (`Rel.eval_dbl`) |
| `BlackBox.lean` | The black-box mechanism: a row's types, NULL handling, raising and laws, the black-box catalogue `Boxes` with its well-formedness, and `Boxes.Ambient`, the catalogue in scope; no rows |
| `Digest.lean` | MD5 and SHA-256, the evaluators of two black boxes |
| `Regex.lean` | The regular-expression evaluator behind the regex black boxes |
| `Rounding.lean` | Exact `FLOOR`, `CEIL`, `ROUND` and double-to-integer casts on codes |
| `Conversions.lean` | Exact conversions between doubles, decimals and integers, with monotonicity |
| `CaseTable.lean` | The scalar mappings of `UPPER` and `LOWER` the engines agree on and the scalars they raise on (generated, D51) |
| `Text.lean` | String functions and `LIKE` |
| `Time.lean` | `date_part` and `date_trunc` on the proleptic Gregorian calendar |
| `Numeric.lean` | Elementary functions of doubles and 64-bit bitwise operations |
| `Expr.lean` | Scalar expressions and their evaluation, with three-valued logic, over Lean's functions (`Impl.lean`) or an engine's (`Impl`) |
| `Order.lean` | The orders on values and rows that sorts, windows and `MIN`/`MAX` use |
| `Dedup.lean` | `dedup`, the first occurrence of each element, and its lemmas |
| `Forall2.lean` | `Forall2`, lists related element by element |
| `Reflect.lean` | Boolean checks the tables are proved with, by reflection |
| `Window.lean` | Window functions over partitions, orders and frames |
| `WriteSorts.lean` | Every sort key with its NULL placement written as the reference reads it, a clustered key sorted in its direction (`Rel.writeSorts`, #2539): the same rows (`Rel.eval_writeSorts`), idempotent (`Rel.writeSorts_writeSorts`), the identity where every key is stated (`Rel.sortsStatedB`) |
| `Aggregate.lean` | `GROUP BY` and the measures; the trusted bounds of double sums |
| `Rel.lean` | The relational operators, arity, well-formedness and `Rel.eval`, one evaluator for the reference and an engine's functions |
| `OrderAllowed.lean` | `Rel.OrderAllowed`, the results of every order the reference leaves open, and `Rel.eval` as one of them |
| `Kinds.lean` | `Rel.inferKinds`, the kind checker, and its soundness |
| `Issue.lean` | The issue model: what goes wrong when a function runs on a row (`Issue`, `Expr.issues`); a row's issue is never a `SUM`'s or an overflow to `±∞` (`Expr.issues_ne_sumWraps`, `UnFn.issue_ne_infinite`) |
| `Decomposable.lean` | Aggregates that combine from parts or ignore the order of their rows; `Measure.eval_perm` |
| `Allowed.lean` | `Rel.Allowed`, the results the reference allows |
| `Ties.lean` | Every row order the reference allows is one `Rel.Allowed` allows |
| `StatProps.lean` | The properties any variance, covariance or correlation algorithm keeps; the written variance's NaN guard keeps them (`Stat.nanGuard_varStat`, DD-3); so does a written `CORR` that decides its NULL cases itself, however it finds a side flat (`Stat.corrGuard_corrStat`); `CORR`'s doesn't depend on which side comes first (`Stat.corrProps_swap`) |
| `Functions.lean` | The function tables: names, anchors, groups, how the parser reads each |
| `Options.lean` | The option catalogue and each profile's choices |
| `Scopes.lean` | Each option's scope, where its behaviours may differ from the reference (D34) |
| `AllowedP.lean` | `Rel.AllowedP`, the results a profile's table allows |
| `Observations.lean` | Observations and classes against the reference |
| `ObsEquiv.lean` | Equality up to an observation (`Relation.Equiv`), and within a tolerance (`Relation.Near`) |
| `Robust.lean` | Postconditions robust under an observation, and narrowing a comparison by a tolerance |
| `AllowedNear.lean` | Allowed results close to an order's: every order of a double `SUM` or `AVG` among them |
| `NoDouble.lean` | Where a double may occur (`Rel.mayDouble`): functions without doubles make none, and the options only doubles read (`floatOnlyOptions`) are out of scope without one; and which columns of a plan may hold one (`Rel.doubleCols`, `Rel.doubleCols_sound`) |
| `NoList.lean` | Where a list or struct may occur (`Rel.mayList`): a table's results of a plan without one hold none, where the table opens no aggregate extra and no measure of the plan has a choice it leaves any value (`Rel.noLists_of_allowedI`, `Rel.anyValueIn`, ruling 361); the reference is one such table (`Rel.noLists_of_allowed`), so `list_null_order` is out of scope |
| `Profile.lean` | Engine profiles as outcomes per function; the reference is one |
| `Check.lean` | `checkWF`, the executable well-formedness check |
| `Rewrites.lean` | Plan rewrites that keep a plan's meaning |
| `EvalFast.lean` | A faster evaluator with hash joins, proved equal to `Rel.eval` |
| `Completeness.lean` | The converse of contracts for the IoT example |
| `FloatArithCheck.lean` | D31's operations against native doubles, bit for bit, on edge values, ties and every exponent |
| `FloatNear.lean` | Correctly rounded sums and means of doubles paired within a tolerance are near each other (#929) |
| `SumBound.lean` | An engine's double `SUM` is finite and in a computable range under D35's bound (`SumOrder.bound`) |
| `MarginCheck.lean` | The margin check of a threshold filter on a double `SUM` (#929), as a plan of its own |
| `Pretty.lean` | Rendering of values, expressions and plans |

### The analysis: `analysis/Sverify/Analysis/`

What `verify` proves of a plan under the core, with no engine in it, in the
Lake package `sverify-analysis` (#1189, step 3b). It imports only the core:
`lake build` in `analysis/` builds it on `core/` alone, and CI runs that build
as the guard. Engines-common and the modules below import it as
`Sverify.Analysis.*`.

| Module | Job |
|---|---|
| `WSet.lean` | Relations with weights in any `K`, `Rel.evalK`, delta rules and delta plans over `K` |
| `Incremental.lean` | Z-sets: `Rel.zeval` as `Rel.evalK` over `Int`, `Rel.zdelta` as the delta plan's output; evaluation sees only weights (`Rel.zeval_weight_congr`); the columns a plan reads (`Rel.colsOf`) and the store pruned to them (`Rel.zeval_prune`) |
| `PickMembers.lean` | A `first` or `last` whose value an engine replaces by another of its class: where every operator above reads it up to the class (`Rel.pickCols`), the result is one the reference allows, up to the class on the columns that hold it (`Rel.MemberRun.allowed`, `Rel.pickReadUpToClass_sound`) |
| `PruneAllowed.lean` | The columns a plan doesn't read, set to NULL or left out of the store, change no result a profile allows (`Rel.allowedI_mask`, `Rel.allowedI_prune`), also for aggregates, `DISTINCT`, semi and anti joins; a batch over the masked store (`Rel.masked_change`) |
| `Weighted.lean` | Z-set plans as bag plans with a weight column |
| `Zone.lean` | Zones, difference-bound matrices (#959): closing keeps the valuations (`Zone.close_sat`), `Zone.add` adds one constraint (`Zone.add_sat`), and an empty zone admits none (`Zone.empty?_sound`) |
| `Contracts.lean` | The abstract interpreter behind contracts; re-exports its parts below |
| `Contracts/Lattice.lean` | Integer intervals (`Bound`), abstract values (`AVal`), `AVal.Mem` and `AVal.join` |
| `Contracts/Transfer.lean` | Abstract expression evaluation: `UnFn.abs`, `BinFn.abs`, `Expr.abs` |
| `Contracts/TransferSound.lean` | Its soundness, `Expr.abs_sound` |
| `Contracts/Refine.lean` | Refinement by filter conditions, and by a guard `p IS NOT FALSE` (`Expr.refineNF_sound`, D50-e); `Expr.refine_sound` |
| `Contracts/Facts.lean` | Relational facts through a plan; `Rel.facts_sound` |
| `Contracts/JoinCols.lean` | Join conditions that determine columns: `Expr.eqCols`, `determinedCol`, `partners_le_one` |
| `Contracts/Plan.lean` | Row bounds (`Rel.maxRows` and `Rel.minRows` over `AllowedI`, `Rel.maxRowsK` over `OrderAllowed`), abstract plan evaluation `Rel.aeval` and its one-pass form `Rel.lane` |
| `Contracts/Sound.lean` | `Rel.aeval_sound`, `contract_sound` |
| `Contracts/Approx.lean` | The analysis over an engine's approximate choices (`approx := true`): `ProfileTable.Approx`, `Rel.aeval_sound_approx` over `AllowedI` |
| `Contracts/AllowedSound.lean` | The analysis over every result the reference allows, without window keys: `Rel.aeval_sound_allowed`, `Rel.allowed_true`, `contract_sound_allowed_unkeyed` |
| `ApproxIssues.lean` | The issues on an engine's approximate results: `Rel.HasIssueAllI` (an approximate `SUM`'s `±∞`, `Measure.MakesInfI`), `Rel.mayIssuesA_sound`; `Rel.mayIssuesA_false` |
| `ApproxGuards.lean` | Guard elimination over an engine's approximate results, through a lowering exact where no unassumed issue (`Expr.MapExact`): `Rel.looseSubI` (no `DISTINCT`), `Rel.AllowedI.mapExprs`, its instance `Rel.AllowedI.evalI`, `Rel.SmallAllI.mapExprs`, `Rel.AllowedI.guardFree` |
| `Safety.lean` | Runtime errors and overflow; `Rel.mayIssues_sound`, and `Rel.mayIssues_sound_all` on every order |
| `AssumedCheck.lean` | The check of the assumed issues as a plan whose one row is the verdict (`assumedCheck`, #2018): `Expr.assumedFlag` mirrors `Expr.issues`, `Rel.assumedSites` mirrors `Rel.HasIssue`. Where an expression overflows to ±∞ on a row, its flag holds there (`Expr.assumedFlag_of_issue`); `Rel.aggArgs` |
| `AssumedCheckSound.lean` | Where the check passes, no overflow to ±∞ occurs at an expression site: a filter, projection, join condition, or aggregate grouping expression, argument or filter (`assumedCheck_sound`, #4020). `Rel.ExprIssue` is `Rel.HasIssue`'s expression clauses, equal to it for an overflow whose expression is no measure's argument (`Rel.ExprIssue.hasIssue`, `Rel.HasIssue.exprIssue`, ruling 444 C). An aggregate's or a window's own ±∞ and the `SUM` widths have no theorem |
| `FiniteSum.lean` | A finite double sum has finite addends, for the summation orders with a shape (`SumOrder.isFinCode`: `ANY`, `PAIRWISE`, `SEQUENTIAL`, `EXACT`); the writer's two-stage `SUM` and `AVG` reads it (ruling 212) |
| `Rows.lean` | Row caps that rule out `SUM` overflow, and the issues that remain where every `SUM` fits its type (`Rel.mayIssuesFit_sound`, #5642) |
| `Bytes.lean` | The data size of a relation, each cell rounded up to its column kind's slot (`Value.cellSize`, `Kind.slot`), and its bound from the abstract values (`AVal.cellMax_sound`, `Rel.bytes_le_allowed`; #219, ruling 399) |
| `Keys.lean` | Keys, functional dependencies and range conditions on every allowed result (`Rel.keysFds_sound_allowed`, `Rel.ranges_sound_allowed`), their corollaries for every order, and window tie-breaking |
| `KeysAllowed.lean` | Derived keys on every result the reference allows (`Rel.keys_sound_allowed`), and the window keys sound there (`Rel.keyedWindows_soundAllI`) |
| `KindsAllowed.lean` | Row kinds on every result the reference allows (`Rel.allowed_kinds`), as `Rel.kinds_sound` proves them for `Rel.eval`'s rows |
| `LeftFkAllowed.lean` | The foreign-key rewrite on every result the reference allows: `Rel.fkLeft_allowed`, `contract_sound_allowed_fk` |
| `Taint.lean` | Which output columns, rows and order the sources (options without a basis) can move: `Rel.taint`, `TaintSources.ofReset` (ruling 384) |
| `TaintSim.lean` | The taint's simulation: where two tables and two function sets differ only at the sources, each result of one agrees with a result of the other on the clean columns, up to the order where the order is tainted (`Rel.taint_sim`, ruling 384 S1), and so does each result with any values at the sources (`Rel.AllowedOpen`, `Rel.taint_simOpen`, ruling 631) |
| `TaintReset.lean` | The reset table `u.refAt X` and the functions `I.reset u X` differ from `u` and `I` only at the sources `TaintSources.ofReset u X`, where the table allows every sort key a NULL placement (`ProfileTable.nullsTotal`) and each tainted measure's interpreted options are in `X` (`TaintSources.ofReset_sim`, ruling 384 C3); the sources `TaintSources.orSums` cover every `SUM` that may leave its type (`Rel.HasIssue.sumWraps_source`) |
| `FunctionalDeps.lean` | Functional dependencies (`FDOn`), their rules through each operator, `fdClosure` and the keys it adds (`closeKeys`), one node's dependencies (`Rel.fdsNode`) |
| `Partition.lean` | Sharded evaluation and two-phase aggregates |
| `Guards.lean` | Guard elimination for the SQL writers |
| `AsofExact.lean` | A LEFT as-of join of `sv.asof_join`'s shape keeps one row per left row (`AsofSite.leftExact`, `AsofSite.left_exactly_one`, #1992). A tolerance's order argument under the reference's comparison: the latest candidates within the bound are the latest candidates when one of those is within it, and none are otherwise (`latest_notBelow`, `notBelow_nil`, #3824) |
| `AsofCredit.lean` | A credited as-of site determines its rows (#4675, ruling 488): `sv.asof_join`'s shape whose join has a key of the left rows' number and the right side's `on` column, as `(by, on)` unique on the right side gives it, and whose expressions read the number only where a renumbering changes nothing (`Rel.asofCredit`). Every result the reference allows for it is `Rel.eval`'s up to the order of its rows when its inputs' are (`Rel.asofCredit_perm_eval`), and a row it allows at each layer agrees with one `Rel.eval` gives on the columns that layer's expressions read (`Rel.asofW1_agree`, `Rel.asofE1_agree`, `Rel.asofW_agree`, `Rel.asofX_agree`) |
| `AsofSite.lean` | As-of joins read off a plan (`Rel.asofSite`, `Rel.asofSite_sound`: the site rebuilds its plan), a tolerance recognised on a site (`AsofSite.tolerance`) and the sites a builder writes (`AsofSite.written`), which an engine runs as its own as-of join (#1447, #3824). The order argument of a tolerance, for any order (`latest_filter_of_pass`, `filter_pass_nil`) |
| `AsofTolerance.lean` | An as-of join with a tolerance in the form an engine runs it: the plain site with the tolerance's conjunct above the ranking (`AsofSite.tolerated`), for the builder's sites, which rank each left row's matches latest first by its row number (`AsofSite.ranked`), and whose `on` column and bound have one numeric kind (`AsofSite.toleranceKinded`); `Rel.tolerateSites` applies it across a plan (#3833) |
| `AsofToleranceSound.lean` | A tolerance's native form refines the as-of join it stands for: every result the reference allows for `AsofSite.tolerated` it allows for the site (`AsofSite.tolerated_refines`), and for a whole plan with its sites in that form (`Rel.tolerateSites_refines`). The argument is ruling 424's L2 on the first row of each partition (`firstsOf_filter`): the matches of one left row that pass the bound are an upper part of them. Raising is outside it (#2006, ruling 424 amendments E and F) (#3833) |
| `Knowledge.lean` | `Knowledge`, what the analysis knows of a relation, `Rel.analyse` and its one soundness theorem, the consumers on one hypothesis |
| `ProfileImpl.lean` | The reference's values are a faithful implementation (`Profile.reference_faithful`); a reference raise is an issue that is not assumed (`Rel.hasIssue_of_raises`, `Rel.not_raises_of_assumed`) |
| `AllowedAnalysis.lean` | What the analysis proves of the allowed results: plans without choices, row caps, which keep every order, view and issue (`Rel.orderAllowed_capReads`, `Rel.hasIssueAll_capReads`), postconditions on every allowed result |
| `FixedMembers.lean` | Columns whose member is fixed: a tie-down above a class pick or a double `SUM`'s or `AVG`'s zero (`Rel.zeroFree`, ruling 411), carried through filters, projections, cross products and inner, left, semi and anti joins (`Expr.fixedIn`, `Rel.fixedCols`, `Rel.allowed_view_perm`, ruling 301) |
| `EngineSign.lean` | What an engine's own doubles keep: a `SUM` is at least its smallest value where that is at least 0 (`AVal.mem_sumEnds`), an `AVG` keeps the sign and stays away from 0 (`AVal.mem_avgEnds`), and an expression over such columns has the sign its operands give it (`Expr.engineAbs_mem`, #5205) |
| `CrossRows.lean` | Cross products of relations (`crossRows`, `crossAll`): associativity, units, a filter and a map split over the two sides, and the permutations that reorder the sides (`crossRows_swap`, ruling 429) |
| `Normal.lean` | Normal forms of join regions (#958, ruling 429): leaves, conjuncts and output columns, exact (`Rel.normal_eval`); adjacent leaves swap up to the order of rows (`Normal.swap_perm`); `Rel.samePlan`, which matches two normal forms after reordering their leaves, gives the same rows up to their order (`Rel.samePlan_perm`) and a refinement as a bag (`Rel.samePlan_refinesBag`); it reads the catalog's arities only (`Rel.samePlan_congr`, ruling 433) |
| `Refines.lean` | A refinement carried up through each operator: up to the order of rows through `FILTER`, `PROJECT` and `EMIT`, exact above the operators that read their input in any order, exact through `FETCH` only from an exact one (#1787); a table of a subplan's result in place of the subplan below aggregates (`Rel.allowed_substRead`, #2792) |
| `Inline.lean` | A producer's plan inlined at the consumer's reads of its output: the fused plan computes the sequence (`Rel.eval_substRead`), and its allowed results are the sequence's where the consumer reads the input once or the producer is bag-determined (`Rel.inline_materialized`, #4641) |
| `Replay.lean` | A rewrite script an optimizer proposes, replayed (#2245, rulings 428 and 429): a rule at a position carried to the root (`Rel.replaceAt`, `Rel.climb`), and `Rel.replay_sound` |
| `Choices.lean` | The values an open order allows on concrete data, a test oracle |
| `ChoicesSound.lean` | `Rel.evalChoices_allowed`: what the oracle accepts is a result the reference allows, for the plans without an ordered aggregate (#1484) |
| `Quarantine.lean` | The rows `on_violation="quarantine"` keeps |
| `Retention.lean` | Bounded state for time buckets under a lateness bound |
| `TouchedGroups.lean` | Recomputing only the groups a batch touches |
| `TouchedFrames.lean` | Recomputing only the window rows near a batch's changes |
| `Terms.lean` | Splitting a plan into union-free terms |
| `Seam.lean` | Order as an effect over the unordered core: `Lin`, `Sem`, the lifting lemma, and the multisets a plan may give (#928) |
| `Refresh.lean` | The refresh protocol of a stored node, for a durable source, as a transition system; its safety, the order of its commits and its observable states, from `Reachable` alone (#933) |
| `RefreshSnapshot.lean` | The refresh protocol for a source that cannot restore, with digests and the restore of #889; its safety, the order of its commits and #889's properties, from `Reachable` alone (#933) |
| `Infer.lean` | The bounds a contract needs to rule out overflow (untrusted, then proved) |
| `MarginSound.lean` | The margin check is sound in codes (#929): its rows, its arithmetic against `AllowedP`'s sums and means, the range of an engine's double `AVG` (`AvgOrder.bound`), and its exactness on small integers (`AvgOrder.int_exact`) |

### The frontend: `frontend/Sverify/Frontend/`

What reads a plan into the model, in the Lake package `sverify-frontend`
(#1189). It imports only the core and the analysis, never engines-common or
an engine: `lake build` in `frontend/` builds it on those alone, and CI runs
that build as the guard. Engine packages may import it, as
`Sverify.Frontend.*`, where they read plans.

| Module | Job |
|---|---|
| `Guard.lean` | D50: `AND`/`OR` over a raising operand as a nested `CASE` chain (`Expr.andLift`, `Expr.orLift`), with the proofs that the guard protects and an error still surfaces |
| `GuardedColumns.lean` | D50-d: a filter's and a projection's chains bound as guarded columns below it, one level per operand that may raise (`Rel.guardedFilter`, `Rel.guardedProject`), with the proofs that they keep the lift's rows (`Rel.guardedFilter_eval`, `Rel.guardedProject_eval`) and raise where the lift raises (`Rel.guardedFilter_raises`, `Rel.guardedProject_raises`) |
| `Parse.lean` | Substrait protobuf-JSON to `Rel` (trusted) |
| `SubstraitJson.lean` | Builders of Substrait's JSON: references, types, casts, literals, calls and measures by anchor, the functions templates call, and the options the parser accepts |
| `Write.lean` | `Rel` back to Substrait JSON, delta plans for engines (trusted) |
| `Bind.lean` | Binding nested call arguments to projected columns before a plan is written (#821), those of an aggregate's measures included; a filtered measure's argument, and each part of it, moves under the filter (`Expr.mask`), since a projection would otherwise evaluate it on every row (#5315) |
| `NullColumns.lean` | The columns `NullForm` finds hold nothing but `NULL`s (`Rel.nullCols_sound`), and each reference to one without a type of its own replaced by the `NULL` before a plan is written (`Rel.fillNulls`, #5630) |
| `NullForm.lean` | The columns that hold nothing but `NULL`s, by the plan's form (`Rel.nullCols`): the parser gives them no kind, so a `NULL` beside a value is no mix of types |

### Engines-common: `engines/Sverify/Engines/`

What every engine shares, in the Lake package `sverify-engines` (#1189). It
imports only the core and the analysis (`analysis/`, the Lake package
`sverify-analysis`):
`lake build` in `engines/` builds it on those alone, and CI runs that build as
the guard. The modules below it import it as
`Sverify.Engines.*`.

| Module | Job |
|---|---|
| `Engine.lean` | The Engine object (#900): an engine's profile, table, observation rows, translation and functions, with the proof that the table allows them; `Profile.okImpl`, `AllowedE`, `Engine.reference`, the per-plan `Refines` certificate |
| `Entry.lean` | The checker's registry entry for an engine (#1443): the `Engine`, its side condition and its `Engine.Sound` proof as a term, written by `engine_entry%` with the names of the theorem and of the side condition, the tables derived from it, and `Cited`, a theorem's name held with the proof of the claim it is cited for (`cited%`) |
| `Lowering.lean` | Lowerings: tables of proved templates per engine profile. It imports the core only, so the generated entries don't rebuild when an analysis changes (#3392) |
| `LoweringHint.lean` | The hints that tell the lowering search which template to try first |
| `LoweringSearch.lean` | `generate_lowering`, the lowering search |
| `LiftHint.lean` | `LiftHint`: a hint that tells a surface's lift search which template to try first |
| `LiftLemmas.lean` | What the reference gives for the functions a SQL lift reads, and the double codes' cases: the lemmas every surface's lift proofs rewrite with (#866) |
| `LiftProof.lean` | A lift entry and its proof, for any SQL surface (#866): `LiftSurface`, its entries and table, and the proof tactic (`LiftGen.liftTac`). It imports no parser, and the generated entries import it (#3392) |
| `LiftSearch.lean` | The lift search for any SQL surface (#866): the candidates, the parser's reading of them, and the generated modules' writer (`LiftGen`) |
| `LiftSection.lean` | A lift table as its engine's manifest states it, with the name of each row's proved entry (`LiftSurface.Table.manifest`, `lift_entries%`), and `--lift-table` (`liftTableJson`) (#5014) |
| `SumGuard.lean` | A lifted `SUM` and `AVG` of doubles (DuckDB's and Spark's) as a guarded sum and the extremes: `SumGuard.agree` (it is the aggregate's value, for every group of doubles, `SumGuard.Has`) and `SumGuard.noNan` (no measure has a domain error, #341) |
| `Manifest.lean` | An engine's manifest (#5010): its table, rows, lowering, SQL lift and theorems as one sealed JSON file, printed and read back (`Manifest.print`, `Manifest.read`) |
| `Families.lean` | The entries of the functions with a parameter, as cases with holes (`Family`), and what it means that they are a lowering's own entries (`Family.Of`); each engine proves it of its own (`Lowering.duckdb_families`, `Lowering.polars_families`, `Lowering.spark_families`) |
| `LoweringExport.lean` | A generated lowering's table as JSON (`substrait-check --lowering-table`), for every engine's table interpreter |
| `LoweringRaises.lean` | A lowered plan raises only where the reference may (`Lowering.lowerRel_raises`, and `Lowering.lowerRel?_raises` for a partial table); dropping the guards of issues a plan never meets (`Lowering.lowerRelWith_sound`, `Lowering.lowerRelWith_mayIssues_sound`) |
| `LoweringBounds.lean` | A one-sided entry is exact where the inputs' descriptions bound its operands (`Rel.ExactOnAB`, `Lowering.lowerRel?_raises_bounds`, ruling 296) |
| `LoweringGuards.lean` | The template guards no engine owns (NaN of IEEE operations, a zero divisor, an elementary function's domain), for every engine's hand-written schemas (#271) |
| `Generated.lean` | The `check_generated` switch for the generated modules |
| `Shims.lean` | The shims more than one engine writes the same way (`null_order`, `sum_empty_null`, `avg_trunc`, `makes_infinite`), proved once |
| `Rewrite.lean` | Running a rewritten plan (#1787): the engine's run of a refinement is allowed for the plan as written, contracts verified on the plan as written hold on it, and `Engine.runPlan` falls back to the plan as written |
| `Sound.lean` | What an engine's model is sound for (`Engine.Sound`), guard elimination's side condition, and verified contracts on an engine (#900) |
| `Tables.lean` | The table machinery: the observation rows' constructors and evidence, what reruns give (`withReruns`), `EngineProfile` (the tables the checker reports per profile) and its checks, and the JSON a table is reported in |
| `Transfer.lean` | The options a plan meets, and transfer between profiles |
| `AggShims.lean` | Aggregate shims on the plan (#2539 B2): the kinds the checker writes (`aggShimKinds`, one line each), and their soundness, the rewritten plan allowing only what the engine's table with the reference's behaviour at the kinds' options allows for the plan (`Rel.AllowedI.aggShims`) |
| `AggShims/Kind.lean` | An aggregate shim kind (`AggShimKind`: the block of measures computed in place of a measure, a guard and its soundness for one measure) and the rewrite over any list of kinds, proved once for covered, well-formed plans (`Rel.AllowedI.aggShimsWith`, with `Rel.AllowedI.arity` in `AllowedP.lean`) |
| `AggShims/Empty.lean` | The `empty_group_aggregates` kind: where an engine's table opens it, a `SUM` or an integer `AVG`, grouped or over a window's frame, gets its `COUNT` beside it and is read as NULL where that is 0 (`AggShimKind.empty`) |
| `AggShims/Nulls.lean` | The `agg_nulls` kind (D78): where an engine's table keeps a NULL in `first` or `last`, the measure is read again with `AND NOT v IS NULL` in its filter, a no-op under the reference; the filter's calls are value-blind, so exact under every table (`AggShimKind.nulls`, `Impl.Within.un_valueBlind`) |
| `AggShims/Collect.lean` | The `array_agg` kind (rulings 316, 330): where an engine's table opens `empty_group_aggregates` or `agg_nulls` at it, the list is read again with `AND NOT v IS NULL` in its filter, beside its `COUNT`, and is NULL where that is 0 (`AggShimKind.collect`) |
| `ProfileReport.lean` | The engine's own report (#2545): where every option a plan reads is transferred or unreached, the engine's table allows only results of any table that is the reference's at the unreached options (`Unreached`, `Rel.HitsAllI`, `Rel.allowedI_target_of_unreached`, #2539 C2b); the reference's own table is one (`Rel.hitsAllI_reference`), so it allows only reference results (`Rel.allowed_of_unreached`) |
| `NonzeroDivisor.lean` | An option whose scope asks for a second argument of 0 unreached where each call's is shown to be another value (`Rel.not_hitsAllI_of_nonzeroSecond`): `on_division_by_zero` where every divisor is a nonzero constant (ruling 458), `zero_start` where the analysis bounds every start away from 0 (D83) |
| `ProfileReportCases.lean` | Which options a plan leaves unreached: issue options where the issue analysis of the plan with its reads capped reports none, double options without doubles, list options where no call that reads one may take a list (`Rel.not_hitsAll_of_listSite`), empty groups where none is empty, `on_division_by_zero` where every divisor is a nonzero constant, `zero_start` where no start may be 0; the checker's decision (`Rel.allowed_of_basis`), `contract_sound_profile` and `keys_sound_profile` (the keys of the plan with its reads capped, ruling 528); per condition, where some options have no basis (`contract_sound_profile_reset`, `keys_sound_profile_reset`, ruling 384), and whatever the engine gives at the sources (`Rel.allowed_of_open`, `contract_sound_profile_open`, `keys_sound_profile_open`, ruling 631) |
| `ProfileReportAssumed.lean` | Assumed issues under an engine's profile (ruling 341): on a plan without choices, a call in an issue option's scope is an issue `Rel.HasIssue` reports, through a credited as-of site too (`Rel.asofCredit_hasIssue`, #4675), so data that passes the assumed checks leaves it unreached; `contract_sound_profile_assumed` and `keys_sound_profile_assumed` (keys with the reads capped) |
| `ApproxTable.lean` | An engine's approximate table (`ProfileTable.approx u`): the reference with the engine's algorithms at `sum_order`, `stat_algo`, `quantile_interp` and `window_sum_algo`; it is `ProfileTable.Approx` (`ProfileTable.approx_approx`) |
| `ApproxBases.lean` | The bases over the approximate table's results (issues, no double, non-empty, no list, nonzero divisor) and the checker's decision toward it (`Rel.allowedI_approx_of_basis`) |
| `WrittenPlan.lean` | The plan the checker writes for an engine (`Rel.enginePlan`), peeled: aggregate shims then stated sort placements (`Rel.AllowedI.written`); it commutes with a lowering that keeps the shims' guards (`Rel.enginePlan_mapExprs`, `Lowering.lowerE_emptyGuard`); the lowered plan an engine runs, back to the plan under its approximate table, under the decidable plan clause `Engine.LoweredPlan` (`Rel.AllowedP.lowered`, rulings 334, 338 and 340) |
| `LeanExact.lean` | Lean-exact lowering entries (#2539 C3, ruling 342 B1): `UnEntry.LeanExact`, an engine's flags (`Lowering.LeanFlags`, the native entries by construction), and a plan reaching only flagged entries lowered exactly under Lean's functions (`Lowering.mapExact_of_leanB`); the lowering taken part by part (`Lowering.lowerEC`), a homomorphism at native value-blind entries (`Lowering.BlindNative`) |
| `LoweringView.lean` | What the per-plan answers read of a lowering (#5020): for each function, whether its entry is exact and whether it is native (`LoweringView`). Read from it, `Rel.ExactOnB` (`Rel.exactOnV_view`) and `Rel.leanB` (`Rel.nativeOnV_view`); a plan of native calls is its own lowering (`Rel.mapExprs_lowerE_of_native`); and a yes from the lowering a manifest prints is the compiled entry's (`Manifest.LoweringTable.exactOnV_of`, `nativeOnV_of`) |
| `DivideFirst.lean` | A decimal `AVG` divided first (`DecimalAvg.divideFirst`), for an engine whose decimal product has 128 bits: it gives `Rel.eval`'s rows (`Rel.eval_divideFirst`) and raises nowhere the plan does not; the plan written for an engine is its own division (`DecimalAvg.divideFirst_written`) |
| `ExactKind.lean` | Exactness decisions as named kinds (#5015): `ExactKind`, what one asks of a lowering (`needs`, `Claim`) and gives (`sound`), and the one there is, `ExactKind.decimalAvg`: a decimal `AVG` divided first and products bounded within 128 bits (`Decimal128.productSafe`). It decides on the lowering's view, so a loaded engine and a compiled one share the decision (#5482); the plan written for the engine is the one its run's claim names (`ExactKind.enginePlan_eq`) |
| `Lowered.lean` | How an engine's plans are lowered, as its registry entry holds it (#3574): `LoweredEntry`, its lowering and renderings, and what the theorems claim by which its translation leaves out checks (`Engine.GuardFree`, `Profile.MarksUnchecked`) |
| `LoweredRuns.lean` | What an engine runs (D77): the written plan, lowered (`Engine.RunsWritten`); branch (i) of its soundness, a run's result one the approximate table allows (`Engine.SoundRuns`, `Engine.runsWritten_approx`); an engine whose lowering is a table, from its decided facts (`Engine.soundRuns_of_table`, `Engine.LoweredSide`); the two branches joined on the branch the checker decides (`Engine.sound_join`, ruling 343), and the contract on each (`Engine.contract_sound_runsWritten`, `Engine.contract_sound_join`) |
| `RelShims.lean` | Relational shims on the plan (#2539): on an engine that keeps a key's stated placement (`ProfileTable.HonoursNulls`), the plan with its sorts written allows only what the engine's table with the reference's sort choices allows for the plan (`Rel.AllowedI.writeSorts`) |
| `NoDouble.lean` | A plan without doubles transfers to the reference past `floatOnlyOptions` (`Rel.transfer_of_noDouble`, ruling 154) |
| `DoubleSites.lean` | Where a plan reads an option on doubles (ruling 636): the places an engine compares keys (`Rel.keyPlaces`) and whether a call, an aggregate or such a place that reads the option may meet a double (`Rel.doubleSite`). Where none does, no call is in the option's scope on a result the plan allows (`Rel.not_hitsAll_of_doubleSite`), and no compared key holds a double (`Rel.keyValue_noDouble`) |
| `OpenSums.lean` | An engine's double `SUM` and `AVG` at a root aggregate (#1484, #929): `ProfileTable.refSums`, `Rel.SumsNear`, `Rel.floatOpenSafeP_aggregate`; the checker's tolerance covers D35's sum (`SumTolCovers`, decided; `SumOrder.near_tol`, `Measure.sumNear_of_tol`; for an `AVG`, `SumNear` stays a hypothesis, ruling 146) |

### DuckDB: `engines/duckdb/Sverify/DuckDB/`

DuckDB's Lean half, in the Lake package `sverify-duckdb` beside its Python
distribution (#1189, step 5). It imports only the core, the analysis, the
frontend (the lift reads its candidates with the parser) and engines-common:
`lake build` in `engines/duckdb/` builds it on those alone, and CI runs that
build as the guard. The modules below import it as `Sverify.DuckDB.*`.

| Module | Job |
|---|---|
| `DuckDB/Functions.lean` | `Profile.duckdb` under DuckDB's settings, and the functions the SQL printer writes through the lowering (`BinFn.duckdbWritten`, `UnFn.duckdbWritten`), on the core alone |
| `DuckDB/Tables.lean` | DuckDB's choice table and observation rows, refining the core for every setting |
| `DuckDB/Profile.lean` | DuckDB as the SQL printer writes it (`Profile.duckdbWritten`, through the lowering's entries) is faithful where the reference does not raise, [`Rel.duckdb_sound`](theorems/duckdb_sound.md), `Rel.duckdb_marks` and `Rel.duckdb_marks_written` |
| `DuckDB/Boxes.lean` | DuckDB's black-box catalogue `Boxes.duckdb`: its rows, Lean's evaluators, the opaque functions, `Boxes.duckdb_wf`, and the scoped instance `Substrait.DuckDB.boxes` |
| `DuckDB/VarcharCasts.lean` | Lean's evaluators of the casts from VARCHAR (black boxes, #806): DuckDB's value on a subset, the strings it rejects for sure, a panic elsewhere |
| `DuckDB/SQL.lean` | What each DuckDB SQL function means under each semantics |
| `DuckDB/LoweringLemmas.lean` | Lemmas the generated DuckDB lowering computes with |
| `DuckDB/LoweringSchemas.lean` | DuckDB's hand-written template schemas, for the search |
| `DuckDB/LoweringCache.lean` | The lowering hints (generated) |
| `DuckDB/Lowering.lean` | The DuckDB lowering's table and its exports |
| `DuckDB/LoweringOn/*.lean` | The DuckDB lowering's entries, one module per area, and their guards (generated) |
| `DuckDB/Engine.lean` | `Engine.duckdb`, its functions within DuckDB's table (`Profile.duckdb_withinOk`), and `Engine.duckdb_sound` |
| `DuckDB/Runs.lean` | D77's branch (i) for DuckDB (`Engine.duckdb_soundRuns`), joined with `Engine.duckdb_sound` (`Engine.duckdb_sound_join`); its native entries flagged Lean-exact, its value-blind entries native |
| `DuckDB/LiftCache.lean` | The lift hints (generated) |
| `DuckDB/AvgSet.lean` | DuckDB's `avg` of integers as the set of doubles `duckdb-avg-int` states (`DuckAgg.Allowed`): the model's value is in it (`DuckAgg.eval_allowed`), an integer mean is its one member (`DuckAgg.avgBigint_exact`), every member is near the model's value (`DuckAgg.avgBigint_near`), and so near every lifted aggregate's (`AggEntry.allowed_near`); every member within `DuckAgg.nearRel · 2⁻⁵³` of the plan's value, the band of D52's mark (`DuckAgg.avgBigint_nearRel`) |
| `DuckDB/LiftProof.lean` | DuckDB's surface for the lift (`duckSurface`), its entries' types (`LiftEntry`, `LiftEntry.of₁`, `LiftEntry.of₂`), and its proofs' simp sets and tactics |
| `DuckDB/LiftSearch.lean` | `generate_lift`: the lift search over DuckDB's surface |
| `DuckDB/LiftRefines.lean` | The reference's lift refines DuckDB (#2008, D54): `DuckFn.reference_refines_duckdb`, `liftReference_refines_duckdb` |
| `DuckDB/Lift.lean` | The lift's tables and their exports |
| `DuckDB/Lift/Duckdb/*.lean`, `DuckDB/Lift/Reference/*.lean` | The lift's entries per semantics, one module per area, and `Guards.lean`, the checks that the parser reads each entry's JSON as its template (generated) |

### Polars: `engines/polars/Sverify/Polars/`

Polars's Lean half, in the Lake package `sverify-polars` beside its Python
distribution (#1189, step 5). It imports only the core, the analysis and
engines-common: `lake build` in `engines/polars/` builds it on those alone,
and CI runs that build as the guard. The modules below import it as
`Sverify.Polars.*`.

| Module | Job |
|---|---|
| `Polars/Tables.lean` | Polars's choice table and observation rows, refining the core |
| `Polars/Held.lean` | Which columns Polars holds at the frame's height (`Rel.polarsHeld`, ruling 441): a division by one is exact, and `Epsilon.exprEps` reads them. No theorems: the rules are polars-materialized-divisor's |
| `Polars/Shims.lean` | The Polars shims, proved against a model of Polars's functions. It imports the profile, never the reverse |
| `Polars/Profile.lean` | `Profile.polars`, the semantics `semantics="polars"` will check under (pending, #2545): its floored `//` and `%` (`Polars.floorDiv`, `Polars.floorMod`), its rescale (`Polars.rescaleEven`), and `round` and `ceil` with IEEE's `-0.0` |
| `Polars/LoweringLemmas.lean` | The truncating `//` and `%` from Polars's floored ones, and `>>` and `<<` in Polars's 64-bit functions, on every value (`Polars.idiv_agree`, `Polars.imod_agree`, `Polars.bit_shr_agree`, `Polars.bit_shl_agree`) |
| `Polars/LoweringSchemas.lean` | Polars's hand-written template schemas, for the search |
| `Polars/Lowering.lean` | The Polars lowering's table (partial: `%` of doubles refused), `Lowering.polars_exact`, `Rel.polars_lowered_sound` and its export |
| `Polars/LoweringOn/*.lean` | The Polars lowering's entries, one module per area (generated) |
| `Polars/Engine.lean` | `Engine.polars`, its functions within Polars's table, and `Engine.polars_sound` |
| `Polars/Runs.lean` | D77's branch (i) for Polars (`Engine.polars_soundRuns`), joined with `Engine.polars_sound` (`Engine.polars_sound_join`); its native entries flagged Lean-exact, its value-blind entries native |
| `Polars/OpenSums.lean` | A double `SUM` on Polars (#1484): `Engine.polars_sum_example`, `Engine.contract_sound_runs_near` under Polars's table with only `Engine.Runs` open, and `Engine.polars_sum_openSafe_tol` under the checker's own tolerance |

### Spark: `engines/spark/Sverify/Spark/`

Spark's Lean half, in the Lake package `sverify-spark` beside its Python
distribution (#1189, step 5). It imports only the core, the analysis and
engines-common: `lake build` in `engines/spark/` builds it on those alone,
and CI runs that build as the guard. The modules below import it as
`Sverify.Spark.*`.

| Module | Job |
|---|---|
| `Spark/Tables.lean` | Spark's choice table and observation rows, refining the core |
| `Spark/Shims.lean` | The Spark shims, proved against a model of Spark under ANSI |
| `Spark/Profile.lean` | `Profile.spark`, the semantics under `semantics="spark"` |
| `Spark/LoweringLemmas.lean` | Hand-written templates and entries of Spark's lowering: `<<`, `>>` and `date_add` on every value, `floor` and `ceil` on doubles' codes (`Spark.ffloorEntry`), and IEEE division from `/` (`BinEntry.weaken`, not exact) |
| `Spark/LoweringSchemas.lean` | Spark's hand-written template schemas, hand-built and derived entries, for the search |
| `Spark/Lowering.lean` | The Spark lowering's table (partial: `power` and `atan2` of doubles refused), its flags (`Lowering.spark_exact_except`, `Lowering.spark_onDbl_only`), `Rel.spark_lowered_sound` and its export |
| `Spark/LoweringOn/*.lean` | The Spark lowering's entries, one module per area (generated) |
| `Spark/SQL.lean` | What Spark's SQL functions mean (`SparkFn.meaning` under `Profile.spark`), each citing its fact, for the lift (#866) |
| `Spark/LiftCache.lean` | Spark's lift hints, seeded where the search does not reach |
| `Spark/LiftProof.lean` | Spark's surface for the lift (`sparkSurface`), its entries' types (`SparkLiftEntry`), and its proofs' simp sets and tactics |
| `Spark/LiftSearch.lean` | `generate_spark_lift`: the lift search over Spark's surface |
| `Spark/Lift.lean` | The Spark lift's table export |
| `Spark/LiftRefines.lean` | The reference's Spark lift refines Spark (#3120, D54): `SparkFn.reference_refines_spark`, `liftSparkReference_refines_spark` |
| `Spark/Lift/*.lean`, `Spark/Lift/Reference/*.lean` | The Spark lift's entries per semantics, one module per area, its tables, and `Guards.lean`, the checks that the parser reads each entry's JSON as its template (generated) |
| `Spark/Engine.lean` | `Engine.spark`, which lowers through Spark's table, its functions within Spark's table, `Rel.spark_sound`, `Rel.spark_sound_or_raises` and `Engine.spark_sound` under `Engine.SparkSide` |
| `Spark/Runs.lean` | D77's branch (i) for Spark (`Engine.spark_soundRuns`), joined with `Engine.spark_sound` (`Engine.spark_sound_join`); its native entries flagged Lean-exact, its value-blind entries native |

### Substrait's profile: `engines/substrait/Sverify/Substrait/`

`Profile.substrait`, the YAMLs' own looseness, a sibling of the reference
and the engines' profiles, in the Lake package `sverify-substrait` (#1189,
step 5). It has no `Engine` value: nothing runs it. It imports only the core:
`lake build` in `engines/substrait/` builds it on that alone, and CI runs that
build as the guard.

| Module | Job |
|---|---|
| `Substrait/Profile.lean` | Substrait's own semantics as a profile |

### Snowflake: `engines/snowflake/Sverify/Snowflake/`

Snowflake's Lean half, in the Lake package `sverify-snowflake`, which prints
the manifest that sverify's checker loads. Its writer's SQL is tested, so none of its observation rows
is proved ([trusted base](trusted-base.md#what-a-proved-engine-run-covers)).

| Module | Job |
|---|---|
| `Snowflake/Shims.lean` | The values of the writer's shims, proved over what `Profile.snowflake` says Snowflake computes: `Snowflake.int_div_mod`, `Snowflake.int_sum_exact`, `Snowflake.int_avg_mod` and `Snowflake.null_order`. Each is about a Lean expression, not about the SQL that runs, and the row that uses it names it in its note |
| `Snowflake/Engine.lean` | `Engine.snowflake` and `Engine.snowflake_sound`: a plan the generated lowering writes gives the portable semantics' rows on the model of Snowflake |

### Relations and their evaluation

| Module | Job |
|---|---|

### Incremental maintenance

| Module | Job |
|---|---|
| `IncrementalAgg.lean` | Delta rules for `COUNT`, `SUM` and `DISTINCT`, over a measure's linear state (`LinState`) |
| `IncrementalFloat.lean` | The exact state of `SUM`, `AVG` and the statistical aggregates of doubles, and the no-drift theorem |
| `IncrementalMinMax.lean` | Delta rules for `MIN`, `MAX` and exact `AVG` |
| `IncrementalSemi.lean` | Delta rules for semi and anti joins |

### Contracts, errors and keys

| Module | Job |
|---|---|
| `AnalysisCongr.lean` | The analyses read only the catalog's arities: `Rel.facts_congr`, `Rel.aeval_congr`, `Rel.keys_congr`, `Rel.keyedWindows_congr`, `Rel.detPlan_congr`, `Rel.mayIssues_congr`, `Rel.issuesCapped_congr` and the capped plans', `Rel.optimize_congr` and the rewrites', for the checker's theorems (`check_proved_sound` …) |
| `Semantic.lean` | Rewrites justified by contract facts and keys |
| `LeftFk.lean` | A LEFT JOIN on a declared foreign key read as an inner join for the contracts: `Rel.fkLeft`, its soundness for every allowed result, and the report's account of it (#2512) |
| `Compose.lean` | Composing contracts across a pipeline |
| `Implied.lean` | Predicates a view implies on its base tables |

### Sharding and table formats

| Module | Job |
|---|---|
| `Pruning.lean` | Skipping files and partitions by their statistics |
| `TableFormat.lean` | Change feeds and file statistics of Delta and Iceberg |

### Semantics as a relation, and the engine profiles

| Module | Job |
|---|---|
| `IssuesAll.lean` | Every issue on every order is reported (#1484): capped joins keep every order and view (`Rel.orderAllowed_capJoins`; capped reads are in `AllowedAnalysis.lean`), bounds per key hold on every order (`Rel.perKey_sound_all`), and `check_issues_sound_all` |
| `Statements.lean` | The top-level statements over named predicates (#1484, A7): `Checked`, `Verified`, the engine report conditions, `DataAssumed`, `DataKinds`, `Post.HoldsOn`, and what an entry's `exactRuns` and `exactKeys` claim (`Engine.ExactRunsPosts`, `Engine.ExactRunsKeys`), each proved by applying the theorem it names, and a `#guard` that a recorded request meets them |
| `Compose.lean` | Two checked requests, one reading the other's output: the link of the edge (`linkB`), checked on a recorded pair in `tests/compose/`, and `verified_after_allowed` (#4641, T2). The rule over one evaluation is `Triple.compose`, in the analysis's `Compose.lean` |
| `InputChecks.lean` | The preconditions from the checker's check plans, one per table (`input_checks`, D4 of ruling 482): `Rel.colExprs_pass_iff`, `Request.tableCheck_pass_iff`, `checked_requires_rows` and, per precondition plan by its index, `Request.tableCheck_requires_iff`, with a `#guard` that a recorded request's `indices` name the conditions the data breaks (#4641, T8) |
| `Assumed.lean` | The assumed check beside the run (#4641, T7): `Rel.allowed_pair_perm` (two results of a plan without choices are permutations) `assumed_pass_reference` (a passing check, run as its own statement, gives `Rel.AssumedHold` under the reference, the premise of `contract_sound_profile_assumed`), `assumed_pass_standalone` (the same with the check plan's premises read from the report's `standalone`), and `#guard`s that the key is true on a scalar product and false below a `ROW_NUMBER` filter over ties |
| `EngineBranch.lean` | Each plan's branch of D77 per engine (#2987, ruling 349 D3): the checker's decision `Engine.branchB` (the plan clause and only Lean-exact entries), the side it gives branch (i) (`Engine.loweredSide_of_branchB`), the report's `d77_branch` with the reasons a plan stays on (ii), the bridge from a run on branch (i) to a result Polars's approximate table allows (`Engine.polars_allowedP_of_runs`, ruling 419), and the decision's congruence from the request's catalog to the data's (`Engine.branchB_congr`) the exact route's field (`Request.exactRoute`, #3811, ruling 478), and both decided from a view of the lowering (`Engine.branchB_view`, `Engine.exactRouteB_view`), which is what a loaded engine gets (`Request.exactRoute_of_printed`, #5020) |
| `ProvedOn.lean` | From the checker's verdict to each engine's model (#1484, A6): `check_proved_on` and its DuckDB, Polars and Spark corollaries, the side conditions taken from the report |
| `ManifestLoad.lean` | What a manifest must pass to be loaded (#5011): the model its theorems are about, the theorems it names, and the checks `#check_engine_profiles` runs (`EngineProfile.problem?`) |
| `Manifests.lean` | The built-in engines' manifests, each checked to be itself again when it is printed and read back, and `model_sources%`, the list of the model's sources |
| `Version.lean` | sverify's version, for a manifest's header |
| `Engine.lean` | The engines' `Engine` values together: the check that each one's certificate is non-empty, and DuckDB's side condition from an empty `Rel.mayIssues` |
| `Lipschitz.lean` | Tolerance composition (#929): the fold of a plan's tolerance, `plan_near`, the pipeline rule and the `M₁` metric |
| `Lipschitz/Basic.lean` | Tolerance composition (#929): cells, rows and matchings within a tolerance, the operators row by row |
| `Lipschitz/Measures.lean` | Tolerance composition (#929): the columns of reference codes, the fold's `SUM` and `AVG` rows |
| `Lipschitz/Arith.lean` | Tolerance composition (#929): the arithmetic, `MIN` and `MAX` rows, groups and the sources' row bound |
| `LipschitzL1.lean` | The `M₁` fold (#929): budgets summed over matched rows, through filters, projections, unions, crosses and joins |
| `EngineTables.lean` | `builtinEntries`, the engines with their soundness proofs, `builtinEngines`, their tables, and the dependency and transfer reports over them |
| `Obligations.lean` | The realizability table: how each engine discharges each option; and the check that each theorem an entry names states its claim of that entry (`EngineEntry.checkClaims`) |
| `Epsilon.lean` | The float tolerance of a plan's double outputs |
| `OwnRaises.lean` | What an engine's own values may raise under its own verdict: every position that evaluates an expression, asked with the engine's description of its operands (#5309), the population variances that DuckDB gives 0 for one NaN or infinity (DD-3), the variances and covariances that may read an infinity only the engine makes, and every correlation, which is NaN on DuckDB where the plan's is NULL or a number |
| `EngineRobust.lean` | Postconditions that hold on every engine's doubles: each bounded column widened by its `ε`, in the sign the engine's own value keeps (#1045) |
| `Realize.lean` | Each engine's verdict on a plan for `--contract` (`"engines"`): its class over the options the proof depends on, the evidence and its theorems and facts, the shims, the transfer check per profile (`transferB`), #568's threshold rule (#1166), and how the rows meet the postcondition's observation: the observation the plan realizes, the doubles held to the reference's value, and the plan's bound against a stated tolerance (#1071) |

### Reading, writing and the CLI

| Module | Job |
|---|---|
| `Confirm.lean` | `--confirm` (#2245, rulings 428 and 429): a rewrite script for a contract request replayed, the proposed plan compared, and the plan it accepts or the transformation as written |
| `RunPlan.lean` | The plan an engine runs (#1787): the per-rule gate, the gates on the rewrite, the size hypothesis through the rules, and `check_run_plan_sound` |
| `ContractCheck.lean` | `--contract`: proving postconditions and keys from preconditions; `parse` reads the request (trusted), `Request.check` analyses it, and `check_proved_sound` takes its verdict to `contract_sound_all` |
| `ShardCheck.lean` | `--shard`: per-shard and combining plans |
| `Examples.lean` | Concrete plans checked with `#guard`, and `#print axioms` |
| `Main.lean` | The `substrait-check` CLI: `checkerMain` over `builtinEngines` |
| `SubstraitModel.lean` | The hash of the model's sources (`modelAt`), a library of its own that is built again whenever a source changes |
| `SubstraitCheck.lean` | `Checker.checkerMain`, the CLI over a list of engine profiles, which a package with a profile of its own builds on ([engine profiles from outside](engine-profiles.md#engine-profiles-from-outside)) |
| `docs/templates/engine/SubstraitCheckExamples/DummyEngine.lean` | The template a package with an engine of its own copies, and its test: `Engine.dummy`, proved sound, its entry by `engine_entry%`, checked with `#check_engine_profiles` |
| `docs/templates/engine/SubstraitCheckExamples/SecondCatalogue.lean` | A test: the checker over a second catalogue of black boxes refuses a call without an evaluator, and a row with the name of a function the parser knows (#6895) |
| `python/scripts/lean/RegenLowering.lean`, `python/scripts/lean/RegenLift.lean` | The drivers of `poe regen-lowering` and `poe regen-lift` |

### `float-bounds/`

A separate Lake project with Mathlib, which proves over the reals what the
core trusts about doubles ([float error bounds](float-bounds.md)).

| Module | Job |
|---|---|
| `Model.lean` | The standard model of binary64 rounding |
| `Link.lean` | `NativeLink`, the trusted link to Lean's `Float` |
| `Sum.lean` | Rounded sums and means in list order |
| `Tree.lean` | Sums in any order the reference allows: their error, their sign (`TreeSum.sign`), and that a sum of values `≥ m ≥ 0` is `≥ m` (`TreeSum.bound`) and an average of values away from 0 isn't 0 (`TreeSum.avg_away`) |
| `MeanSize.lean` | How large an engine's sum and mean can get with no cap on the rows, over any tree of additions that rounds to nearest: `3 · n · B` and `3 · B` for values of magnitude at most `B` (`FitSum.size`, `FitSum.mean_size`, ruling 532); and that values with `3 · 2⁶⁴ · B` in range have no sum that overflows (`TreeSum.fitSum`, ruling 536) |
| `Kahan.lean` | Kahan's compensated sum |
| `Core.lean` | The core's trusted sum and mean bounds, proved |
| `Epsilon.lean` | The `epsilon` bounds `--contract` reports |
| `IntExact.lean` | Every summation order adds small integers exactly, under `StdModel.ExactInts` (D35, amended 2026-11-19) |
| `Propagate.lean` | `epsilon` through double arithmetic |
| `Shard.lean` | Sharded sums against the sequential sum |
| `Margin.lean` | A threshold's margin, checked on the data: a group's sum against the reference's, and the check the engine computes |
| `Arith.lean` | One double operation, bounded from its inputs |
| `Moments.lean` | Exact moments and the scale of the variance bounds |
| `Variance.lean` | Variance, covariance and correlation bounds for any algorithm |
| `FloatBridge/Codes.lean` | The bridge to the core (#1196): the core's rounding (`FloatCode.ofExact` after the nearest multiple of `2⁻¹⁰⁷⁴`) is a `StdModel` (`FloatBridge.model`), and on multiples of `2⁻¹⁰⁷⁴` it is `ofExact` (`model_fl_grid`) |
| `FloatBridge/Nearest.lean` | The core's rounding goes to the nearest double, is monotone and stays on the multiples of `2⁻¹⁰⁷⁴` (`model_nearest`, `model_mono`, `model_grid`) and leaves small integers alone (`model_exactInts`), so `FitSum.mean_size` holds of it (`mean_size`) |
| `FloatBridge/Sums.lean` | The core's summation orders over the bridge (#1196): a `FloatSums` sum of finite doubles is finite and a `StdModel.TreeSum` of their values (`FloatSums.treeSum`), so it meets the core's `SumBound` (`FloatSums.sumBound`); a sum within `γₙ · Σ(|xᵢ| + 2⁻¹⁰²²)` over the reals meets `SumBoundRaw` (`sumBoundRaw_of_near`) |
| `FloatBridge/Orders.lean` | The shapeless orders over the bridge (#1196, ruling 268): Kahan's sum on codes is `Rnd.kahan` step by step (`kahan_model`) and meets `SumOrder` under `COMPENSATED` (`KahanSums.sumOrder`); a sum with constant runs is a `StdModel.TreeSum` (`FloatSumsK.treeSum`) and meets it under `SCALED_CONSTANT` (`FloatSumsK.sumOrder`), for doubles' codes (`FloatCode.Dbl`) |
| `FloatBridge/Cited.lean` | The theorems that engines' rows name (`floatBoundsTheorems`) and the axioms they rest on (`floatBoundsAxioms`): the build fails where a name has no theorem or a theorem rests on another axiom, so a manifest that cites one lists its axioms |
| `Textbook.lean` | The textbook one-pass algorithm |
| `TwoPass.lean`, `TwoPassRel.lean` | Lean's two-pass algorithm, absolute and relative to the variance |
| `CovTwoPass.lean` | Two-pass covariance, relative to the spread |
| `CorrTwoPass.lean` | The corrected two-pass formula on shifted doubles (Snowflake's `VAR_*` on mean-shifted values), its sums in any order: within `(2n + 9) u W + 7 u K √(n W) + 128 n² u² W + 64 n² u · tiny` of `S` (`corrTwoPass_error`, #1810) |
| `Welford.lean`, `WelfordRel.lean` | Welford's update and Chan's merge, absolute and relative |
| `MergeRel.lean`, `CovRel.lean` | Chan's merge and the covariance, relative to the spread; what any merge must meet for the tree invariant (`MergeSpec`, `tInv_merge_of`) and for the covariance invariant (`CMergeSpec`, `cInv_merge_of`, over the constants `CConst`), DuckDB's merge one instance of each (`dMerge_spec`, `chan_spec`, at `CConst.chan`) |
| `SchubertGertz.lean` | Polars's `VAR_*` and `STDDEV_*`: two-pass blocks in any summation order, Welford's update and Schubert and Gertz's merge in any tree meet the tree invariant (`sgMerge_spec`, `tInv_prun`); the variance within `varTol` (`core_var_polars`) and the reference's distance (`epsilon_var_polars`, `epsilon_stddev_polars`, #1808) |
| `CovSG.lean` | Polars's `COVAR_*`: Schubert and Gertz's merge meets `CMergeSpec` at `CConst.sg` (`sgCov_spec`), two-pass blocks of pairs in any summation order meet the covariance invariant (`cInvC_block`), so every plan of blocks, pairs and merges does (`cInvC_pcrun`); the co-moment within `106 n u (…)` (`plCov_rel`) and `COVAR_*` within `covTolK 107` (`core_cov_polars`, #1808) |
| `CorrSG.lean` | Polars's `CORR`: a `PearsonState`'s sides and co-moment are the variance's and the covariance's states (`PRRun.proj`), and `dp_xy / √(dp_xx · dp_yy)` is within `corrErr` at Chan's constants (`corr_pl_le`, `core_corr_polars`, #1808) |
| `SparkStats.lean` | Spark's `VAR_*` and `STDDEV_*`: its update and its merge, which divides before it multiplies by the counts, keep the tree invariant over any tree of merges with an underflow of `u · n² · tiny` (`sdev_step`, `sMean_err`, `sMerge_com`, `sEval_inv`); the variance is `≥ 0` and within `varTol` (`core_var_spark`), and the reference's distance is DuckDB's (`epsilon_var_spark`, `epsilon_stddev_spark`, #5240) |
| `SparkCov.lean` | Spark's `COVAR_*` and `CORR`: its merge keeps the covariance invariant for runs of at most 59 nested stages, the means' subnormal losses kept apart from the rest of the error (`sCov_merge`, `SCRun.inv`, `SCov.near`); the bounds and constants are DuckDB's (`core_cov_spark`, `core_corr_spark`, `epsilon_cov_spark`, #5240, ruling 523) |
| `Chan.lean`, `ChanCorr.lean` | DuckDB's `VAR_*`, `STDDEV_*` and `CORR` meet `StatProps`; an engine's `VAR_*`, `STDDEV_*` and `COVAR_*` are within `statEps` of the reference's (`epsilon_var_cr`, `epsilon_stddev_cr`, `epsilon_cov_cr`) |
| `CoreStats.lean`, `CoreKappa.lean` | The statistical properties of `StatProps.lean`, proved over the reals; trusted facts before D30 |

What the theorems assume of the rounding, and the instance that meets it: one model, the
core's own rounding (`FloatBridge.model`), meets them all, so they can hold together.

| Hypothesis | What it says | Instance |
|---|---|---|
| `StdModel` | A rounded value is within `u · (abs z + tiny)` of the exact one, keeps its sign, and rounds to itself | `FloatBridge.model` |
| `StdModel.Grid` | Rounded values are multiples of `2⁻¹⁰⁷⁴`, and such a multiple rounds with a relative error | `FloatBridge.model_grid` |
| `StdModel.Mono` | Rounding is monotone | `FloatBridge.model_mono` |
| `StdModel.ExactInts` | Integers up to `2⁵³` in magnitude round to themselves | `FloatBridge.model_exactInts` |
| `StdModel.Nearest` | No double is nearer to an exact sum than the rounded one | `FloatBridge.model_nearest` |

`NativeLink` is trusted and has no instance: it speaks of Lean's compiled `Float`.

## Generated modules

Each generated module starts with a header that says so and how to
regenerate it. Don't edit them by hand.

| Modules | Regenerate with | When |
|---|---|---|
| `DuckDB/LoweringOn/*.lean` | `poe regen-lowering` (from `python/`) | `Profile.duckdb`, the generator or the model's functions change |
| `Polars/LoweringOn/*.lean` | `poe regen-lowering` (from `python/`) | `Profile.polars`, the generator or the model's functions change |
| `Spark/LoweringOn/*.lean` | `poe regen-lowering` (from `python/`) | `Profile.spark`, the generator or the model's functions change |
| `DuckDB/Lift/Duckdb/*.lean`, `DuckDB/Lift/Reference/*.lean` | `poe regen-lift` (from `python/`) | `DuckDB/SQL.lean`, the generator or the model's functions change |
| `Spark/Lift/*.lean`, `Spark/Lift/Reference/*.lean` | `poe regen-lift` (from `python/`) | `Spark/SQL.lean`, `Profile.spark`, the generator or the model's functions change |
| `DuckDB/LoweringCache.lean` | `.lake/build/bin/substrait-check --lowering-cache > engines/duckdb/Sverify/DuckDB/LoweringCache.lean` | after a regenerated lowering, to keep the search quick |
| `DuckDB/LiftCache.lean` | `.lake/build/bin/substrait-check --lift-cache > engines/duckdb/Sverify/DuckDB/LiftCache.lean` | after a regenerated lift |

A build only checks the generated entries, and only when `check_generated`
is on (`Generated.lean`); CI turns it on whenever a Lean input changes. When a
file the lowerings' generator reads changes, CI's `lowerings` job runs the
search again and fails if the committed lowerings differ. Both
regeneration tasks cap Lean at 8 GB (`-M 8192`), so they run on homelab
(`homelab-run`), past the laptop's memory rule. The DuckDB lowering's search
alone last measured 7.1 GB ([ba91ba9cd](https://github.com/AlexanderNenninger/sverify/commit/ba91ba9cd), 2026-11-10,
before the Polars and Spark lowerings). On homelab, its regeneration with the
checked build ran within 6.3 GB, a peak of the whole run (run a125600a,
2026-11-29, [#2712](https://github.com/AlexanderNenninger/sverify/pull/2712)).
