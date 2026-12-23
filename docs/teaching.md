# How each feature is taught

Every user-facing feature of sverify and sverify-dbt answers four questions
([#1031]): what it does in one sentence, where a user first meets it, which
tour notebook shows it, and which theorem it rests on. Each feature has a
row with its answers, and each refusal a row with its exit. A missing answer
links to the issue that supplies it.

A pull request that adds or changes a user-facing feature answers the four
questions in its "How do we teach this?" section
([the template](../.github/pull_request_template.md)) and updates its row
here. The table describes main on 2026-11-07. Rows marked "changes with #N"
change when that pull request lands: [#1039] (typed values, D29) and
[#1040] (window sums).

The notebook column names the notebook and its section; "examples" points
to [Examples](examples.md). The theorem column names the theorem and its
Lean file; [the map of the proofs](proofs.md) lists each guarantee with its
theorem.

## Contracts

| Feature | Sentence | First contact | Notebook | Theorem |
|---|---|---|---|---|
| Contracts: `sv.transform`, `requires`, `ensures` | A rule that ships with a wrong assumption pages someone at 3 a.m.; a contract states what the rule assumes of its inputs and what it promises of its output, and sverify proves the promise before any data runs. | `@sv.transform(requires=..., ensures=...)`; a promise that is not proved raises `VerificationError`, "N of M postconditions not proved", with the preconditions that would prove it | [04](notebooks/04_contracts.py), "A first contract" and "When a proof fails"; [01](notebooks/01_duplicate_payments.py), "2. The rule and its contract" | `contract_sound`, `contract_sound_all` ([Contracts.lean](../analysis/Sverify/Analysis/Contracts.lean)) |
| Checking without running: `sv.verify`, `transform.verify` | You want to know whether a rule holds before you point it at production; sverify checks a contract against schemas alone and returns a `Report`. | `sv.verify(expr, requires=, ensures=)` returns the report; `paid.verify(tables={"orders": schema})` returns it without raising; `str(report)` reads it line by line | [02](notebooks/02_sensor_alerts.py), "2. The rule, and the first thing the checker says"; [03](notebooks/03_orders_mart.py), "2. The model, and its tests as a contract" | `contract_sound` ([Contracts.lean](../analysis/Sverify/Analysis/Contracts.lean)) |
| Unproved plans are refused: `on_unproved` | A rule that was never proved should not reach your tables unnoticed; sverify refuses to run a plan it could not prove unless you ask it to check the promise on the data. | `UnverifiedRunError`, "refused on E: not verified", naming `unverified=True` and `on_unproved="check"` or `"warn"` | [04](notebooks/04_contracts.py), "Contracts on real data" | The checker is trusted glue over `contract_sound` and `Rel.keys_sound` ([proofs.md, What is trusted](proofs.md#what-is-trusted)); `check_proved_sound` says what the checker reports proved holds ([the map of the proofs](proofs.md)) |
| Inferred preconditions: `on_inferred` | An overflow or a division by zero deep in a rule breaks the run long after review; sverify infers the bound each step needs and asks you to state it in `requires`. | The report's `needs:` line, "declare it in requires", with `on_inferred="warn"` as the other exit; at run time, `PreconditionError`, "refused before the run. The precondition was inferred from ..." | [04](notebooks/04_contracts.py), "Guards"; [01](notebooks/01_duplicate_payments.py), "2. The rule and its contract" (where each precondition comes from) | `Rel.mayIssues_sound` ([Safety.lean](../analysis/Sverify/Analysis/Safety.lean)), `Rel.issuesCapped_sound` ([Rows.lean](../analysis/Sverify/Analysis/Rows.lean)) |
| Runtime errors and guards | A guard you wrote in an `AND` may not protect the division beside it, because engines evaluate both sides; sverify reports each possible runtime error with the guard that removes it. | `report.errors`; "may fail: division by zero", with a `hint:` naming the precondition or the `CASE` | [04](notebooks/04_contracts.py), "Runtime errors" and "Guards" | `Rel.guardFree_sound` ([Guards.lean](../analysis/Sverify/Analysis/Guards.lean)), `Rel.mayIssues_sound` ([Safety.lean](../analysis/Sverify/Analysis/Safety.lean)) |
| Keys: `sv.unique`, `sv.key` | A key that stops being unique double-counts revenue in every report downstream; sverify proves which keys survive a rule and checks the input's keys on each batch. | `sv.unique("id")` in `requires` or `ensures`; a batch with a duplicate raises `PreconditionError`, "N row(s) of t violate unique(id)", which names `on_violation="quarantine"` or `"hold"` where a refresh can set the rows aside | [04](notebooks/04_contracts.py), "Keys"; [02](notebooks/02_sensor_alerts.py), "6. New readings, and a sensor that sends twice". `sv.key`: [04](notebooks/04_contracts.py), "Foreign keys and row caps" | `Rel.keys_sound`, `Rel.keys_sound_all` ([Keys.lean](../analysis/Sverify/Analysis/Keys.lean)) |
| Foreign keys: `sv.references` | An order whose customer is missing turns into a NULL in the mart; sverify takes a foreign key as a precondition and uses it to prove what a join keeps, a LEFT JOIN's right-hand columns included. | `sv.references("customer_id", to=customers.id)` in `requires`; the report's `requires` line | [04](notebooks/04_contracts.py), "Foreign keys and row caps" | `Rel.fkMatch_sound` ([Semantic.lean](../analysis/Sverify/Analysis/Semantic.lean)), for rewrites; `contract_sound_all_fk` ([LeftFk.lean](../analysis/Sverify/Analysis/LeftFk.lean)), for a LEFT JOIN on a declared foreign key; `references` as a precondition has no theorem of its own ([the map of the proofs](proofs.md)) |
| Row caps: `sv.max_rows`, `sv.rows_per` | A sum of a billion rows overflows 64 bits where a sum of a thousand does not; a row cap tells sverify how many rows to expect, and the bounds it proves follow from it. | The `hint:` of a `SUM` names a cap or a bound; `requires: max_rows(N)` in the report, and "rows: at most N" under "known about the output" | [04](notebooks/04_contracts.py), "Foreign keys and row caps" (`max_rows`, `rows_per`); examples 5 and 6 | `Rel.maxRows_sound` ([Contracts.lean](../analysis/Sverify/Analysis/Contracts.lean)), `Rel.issuesCapped_sound` ([Rows.lean](../analysis/Sverify/Analysis/Rows.lean)) ([the map of the proofs](proofs.md)) |
| Composing contracts | A rule downstream trusts what the one upstream promised, so a change upstream can break it silently; sverify checks each link and reports the promise the consumer needs. | The consumer's `requires paid:` lines; a broken link raises `CompositionError`, which names the producer's `ensures` and `on_unproved="check"` | [04](notebooks/04_contracts.py), "Composing contracts" and "When the link breaks" | `contract_sound` per link; `Rel.chain_sound`, `Rel.stack_sound` for refresh ([Compose.lean](../analysis/Sverify/Analysis/Compose.lean)) |

## Doubles, lenses and ties

| Feature | Sentence | First contact | Notebook | Theorem |
|---|---|---|---|---|
| Lenses: `sv.equivalent` and the float default | Two engines sum doubles in different orders, and the last digits differ; the lenses say what the result's consumer looks at, and sverify accepts every result equal to a proved one up to it. | `ensures=[sv.equivalent(rows=..., floats=...)]`; without it, `report.lenses` prints `equivalent(floats=plan, ≤ ε)`, the plan's bound. A window aggregate of doubles has no bound yet; changes with [#1040] | Text only in [05](notebooks/05_pipelines_and_engines.py), "Routes: how a proof reaches an engine"; example 5: [#1045] | `Relation.Equiv_mono` ([ObsEquiv.lean](../core/Sverify/Core/ObsEquiv.lean)), `Rel.plan_near` ([Lipschitz.lean](../analysis/Sverify/Analysis/Lipschitz.lean)), `StdModel.epsilon_sum_cr` ([float-bounds Epsilon.lean](../float-bounds/FloatBounds/Epsilon.lean)); statistics (D30) rest on `StdModel.core_var_chan` ([float-bounds Chan.lean](../float-bounds/FloatBounds/Chan.lean)) |
| Tolerance: `sv.within`, `sv.approx` | A threshold of 100 on a mean that is only within 1e-4 of the true value can flip a row; `sv.approx` lets sverify allow for the tolerance and still prove the postcondition. | `floats=sv.within(abs=..., rel=...)`; a route reason "write it as sv.approx(...)" or "state sv.equivalent(floats=...)". A column without a bound is treated more leniently than one with a bound ([float error bounds](float-bounds.md#what-a-postcondition-on-a-double-asks-of-the-route), [#1045]) | [05](notebooks/05_pipelines_and_engines.py), "Averages round" | `Expr.narrow_sound`, `Expr.robust_of_depends` ([Robust.lean](../core/Sverify/Core/Robust.lean)), `contract_sound_allowed` ([AllowedNear.lean](../core/Sverify/Core/AllowedNear.lean)); `approxWithin` has no theorem: [#1045] |
| NaN, infinities and one zero | A NaN from a broken sensor passes `> 30` in DuckDB and not in Python; Sverify models NaN as DuckDB does under `semantics="duckdb"` and proves which rows it reaches. | `~_.x.isnan()` in `requires` (`(~_.x.isnan()).fill_null(True)` on a column that may be NULL); the report's facts on a double column | [02](notebooks/02_sensor_alerts.py), "3. The NaN glitch"; [05](notebooks/05_pipelines_and_engines.py), "Doubles: NaN, infinities and one zero" | `Rel.allowed_duckdb_core` ([EngineTables.lean](../SubstraitLean/EngineTables.lean)) |
| Ties and `reproducible=` | A window over tied timestamps picks a different row on each rerun, and the alert fires twice; sverify names each tie that stays open and the key that closes it, and `reproducible=` refuses a plan whose ties are open. | `report.deterministic`, `report.ties` with the `sv.unique(...)` to add; `reproducible=sv.equivalent()` raises `RouteError`, "a rerun must give the same result: ... ties stay open at ..." | [02](notebooks/02_sensor_alerts.py), "2. The rule, and the first thing the checker says"; [04](notebooks/04_contracts.py), "Ties". [05](notebooks/05_pipelines_and_engines.py), "Pipelines" (a sink's `reproducible=`) | `Rel.window_deterministic` ([Keys.lean](../analysis/Sverify/Analysis/Keys.lean)), `Rel.orderAllowed_allowed` ([Ties.lean](../core/Sverify/Core/Ties.lean)); `check_deterministic_sound` ([the map of the proofs](proofs.md)) |

## Engines and SQL

| Feature | Sentence | First contact | Notebook | Theorem |
|---|---|---|---|---|
| Routes and classes: `route="auto"` | A proof made under one semantics says nothing about an engine with another unless something carries it over; a route is that carrier, and its class tells you what you can rely on. | `report.run(con, engine, route="auto")`, `report.routes[engine]`: "exact", "observed", "shim" or "refused", with the evidence; `RouteError` names the options that differ. An explicit `route=` refusal names the semantics to verify under or `route="auto"` | [05](notebooks/05_pipelines_and_engines.py), "Routes: how a proof reaches an engine" | `Lowering.lowerRel_sound` ([Lowering.lean](../engines/Sverify/Engines/Lowering.lean)), `Rel.duckdb_refines` ([Obligations.lean](../SubstraitLean/Obligations.lean)), `Rel.polars_sound` ([Polars/Shims.lean](../engines/polars/Sverify/Polars/Shims.lean)), `Rel.spark_sound` ([Spark/Engine.lean](../engines/spark/Sverify/Spark/Engine.lean)), `Rel.AllowedP_transfer` ([Transfer.lean](../engines/Sverify/Engines/Transfer.lean)); `Rel.transfer_of_transferB`, `obligations_consistent` and `obligations_evidenced` ([Obligations.lean](../SubstraitLean/Obligations.lean)); [the map of the proofs](proofs.md) has one row for each route and class |
| Profiles: `semantics=` | Your engine rounds, divides and orders by its own rules; a profile states those rules, and sverify can prove a plan under the engine's own profile or under its strict reference. | `sv.verify(..., semantics="duckdb" \| "polars" \| "spark" \| "substrait")`; the report's `semantics:` line | [05](notebooks/05_pipelines_and_engines.py), "Routes: how a proof reaches an engine" (`semantics="polars"`); examples 7 to 9 | `Rel.allowed_duckdb_core`, `Rel.allowed_polars_core` ([EngineTables.lean](../SubstraitLean/EngineTables.lean)), `Rel.allowed_substrait_core` ([Substrait/Profile.lean](../engines/substrait/Sverify/Substrait/Profile.lean)) |
| Engines: DuckDB, Polars, Spark, Snowflake | One plan, proved once, runs where your data lives; [stability.md, Engines](stability.md#engines) says which engines and how. | `refresh(engine=...)`, `report.run(con, engine)`; a function only DuckDB runs is refused with "run it with engine='duckdb'" and its reason. Each engine refusal names `engine="duckdb"` or a rewrite | [01](notebooks/01_duplicate_payments.py), "3. One plan, every engine"; [05](notebooks/05_pipelines_and_engines.py), "Choosing the engine for a node". [07](notebooks/07_engines.py), "2. Run it where your data lives" (Spark), "4. A refusal names its exit" | As for routes; Snowflake's profile is [#851], from Snowflake behaviour recorded privately |
| SQL for an engine: `to_sql` | Your warehouse runs SQL, and a hand translation loses the proof; sverify writes the proved plan as DuckDB, Spark or Snowflake SQL. | `report.to_sql(dialect)`; under `rows="sequence"`, a window with open ties is refused (`RouteError` on DuckDB and Spark, `UnsupportedError` on Snowflake); the other writer refusals name `engine="duckdb"` | [02](notebooks/02_sensor_alerts.py), "5. Every engine, and the warehouses"; [05](notebooks/05_pipelines_and_engines.py), "SQL for DuckDB, Snowflake and Spark"; [07](notebooks/07_engines.py), "3. The same plan as SQL" | `Lowering.lowerRel_sound` for DuckDB; `Rel.spark_sound` for Spark; Snowflake waits on [#851] |
| Engine settings and versions | An engine upgraded or reconfigured behind your back can change what a proof assumed; sverify checks the engine's version and settings before it runs. | `EngineVersionError`, "install a version of duckdb in >=2.0.0,<2.1"; `EngineSettingsError`, "restore it with `SET ...`" | No notebook: [#1056] | The engine facts the profile rests on ([engine characterization](../engines/README.md)) |
| SQL in sverify: `sv.sql`, `verify` of a SQL string | Half your rules are SQL already; sverify reads DuckDB SQL into the same plan an Ibis expression gives and proves it the same way. | `sv.verify("SELECT ...", tables=...)`, `sv.sql(query, tables={"name": people})`, `.pipe(sv.sql(query))`; `UnsupportedError` for what the lift does not read yet, naming the rewrite or the issue that adds it | [03](notebooks/03_orders_mart.py), "The same model in SQL". `sv.sql` in no notebook: [#1049] | The `agree` field of each `LiftEntry` ([DuckDB/LiftSearch.lean](../engines/duckdb/Sverify/DuckDB/LiftSearch.lean)); no row in proofs.md: [#1049] |
| Typed values and kinds | A decimal added to a double, or a scale that silently drops a cent, is a wrong answer that looks right; sverify checks each expression's kind and refuses a mix it cannot type. Changes with [#1039] | The checker's refusal reaches you as an `UnsupportedError`, "substrait-check --contract refuses the plan: ...", naming the open coverage issues; unsigned integers and zoned timestamps name a cast and [#350], [#323] | [04](notebooks/04_contracts.py), "Typed values" | `Rel.kinds_sound`, `Expr.kindT_sound` ([Kinds.lean](../core/Sverify/Core/Kinds.lean)); a decimal's `SUM` has its kind by `Rel.kinds_sound`, and its partial sums keep the scale by `sum_partials` ([the map of the proofs](proofs.md)) |
| Timestamps and intervals | A month bucket of a timestamp near the year 1 or 9999 overflows; sverify bounds the timestamps a truncation needs and reads intervals in the units it models. | The report's `needs:` for a timestamp bound; "interval of days or months is not modelled yet (#342); write it in hours or seconds" | [05](notebooks/05_pipelines_and_engines.py), "Timestamps and intervals" | `Rel.mayIssues_sound` ([Safety.lean](../analysis/Sverify/Analysis/Safety.lean)) |
| `sv.asof_join` | A trade matched to a quote from after it is a look-ahead bug; `sv.asof_join` matches each row with the latest earlier row of another table, and sverify checks the join's tolerance. | `sv.asof_join(left, right, on=, by=, tolerance=, how=)`; "only ASOF [LEFT] JOIN", "needs an ON condition" | [04](notebooks/04_contracts.py), "ASOF joins" | None of its own: a range join and a ranking window, proved as any plan by `contract_sound_all` and `Rel.keys_sound_all` ([the map of the proofs](proofs.md)). Each engine runs the join as its own as-of join: DuckDB's and Spark's `ASOF JOIN` and Polars's `join_asof` ([`duckdb-asof-join`](../engines/duckdb/facts/duckdb-asof-join.json), [`spark-asof-join`](../engines/spark/facts/spark-asof-join.json), [`polars-join-asof`](../engines/polars/facts/polars-join-asof.json)) |
| `sv.connect` | You want to try a contract on a few rows before wiring a pipeline; `sv.connect` holds named in-memory tables for Ibis expressions. | `con = sv.connect(); con.create(...)` or `con.put(...)` | [04](notebooks/04_contracts.py), "Contracts on real data" | It holds data and makes no claim |

## Pipelines

| Feature | Sentence | First contact | Notebook | Theorem |
|---|---|---|---|---|
| Nodes and refresh: `.pipe`, `.write`, `refresh`, `group`, `status` | Recomputing the whole table every hour costs money, and a hand-written incremental job drifts; sverify keeps each node up to date from its sources' changes and proves the result equals a recomputation. | `node.refresh()` prints what changed per source; `node.status()` says what is maintained and what is recomputed; `NotIncrementalError` names the pipeline node that recomputes the view; the incremental limits name theirs | [01](notebooks/01_duplicate_payments.py), "4. New transactions"; [05](notebooks/05_pipelines_and_engines.py), "Keeping a join up to date" and "Pipelines" | `Rel.delta_correct`, `Rel.incremental_sound` ([Incremental.lean](../analysis/Sverify/Analysis/Incremental.lean)), `Refresh.no_corruption` ([Refresh.lean](../analysis/Sverify/Analysis/Refresh.lean)); [the refresh protocol's findings](refresh-findings.md) lists what the protocol's model found |
| `sverify.io.Changes`, `StaticSource` | You want to test a pipeline's refresh without a lake; a `StaticSource` is an in-memory table with versions, and `Changes` is a batch of inserts and deletes for it. | `StaticSource(...)`, `source.apply(Changes(...))`; deleting a row that is not there raises `ValueError` | [05](notebooks/05_pipelines_and_engines.py), "Keeping a join up to date" | `Rel.delta_correct` ([Incremental.lean](../analysis/Sverify/Analysis/Incremental.lean)) |
| Sources and sinks: Delta, Iceberg, Flight, your own | The contract a job proved is lost the moment its result lands in a table; a sink stores the result exactly once per state with its contract, and the next job reads both. | `.write(DeltaSink(...))`, `DeltaSource(...).contract()`; "has constraints the view does not guarantee" names the `ensures` to add or the constraint to drop | [01](notebooks/01_duplicate_payments.py), "5. The sink carries the contract"; [02](notebooks/02_sensor_alerts.py), "6. New readings"; [05](notebooks/05_pipelines_and_engines.py), "Your own source and sink" | `Rel.cdf_sound` ([TableFormat.lean](../analysis/Sverify/Analysis/TableFormat.lean)), `Refresh.no_corruption` ([Refresh.lean](../analysis/Sverify/Analysis/Refresh.lean)) |
| A sink's float default: `reproducible=` | A rerun that writes different last digits rewrites every downstream table; a sink's `reproducible=` says how close two writes must be, `floats="plan"` by default. | `DeltaSink(..., reproducible=sv.equivalent(...))`; `RouteError` names the lenses that would do | [05](notebooks/05_pipelines_and_engines.py), "Pipelines"; example 6 | `Rel.plan_near` ([Lipschitz.lean](../analysis/Sverify/Analysis/Lipschitz.lean)) ([the map of the proofs](proofs.md)) |
| Quarantine and hold: `on_violation` | One bad row should not stop the whole refresh or slip into the result; sverify sets the rows that break a precondition aside and refreshes the rest. | `on_violation="quarantine"` or `"hold"`; the refresh prints "N row(s) quarantined" with the condition each broke | [05](notebooks/05_pipelines_and_engines.py), "When the data breaks the contract" | `Catalog.kept_sound` ([Quarantine.lean](../analysis/Sverify/Analysis/Quarantine.lean)) |
| Time buckets: `sv.arrives_within` | State that grows with every hour of history eventually takes the job down; a lateness bound lets sverify retire old buckets and prove the result stays the same. | `sv.arrives_within(...)` in `requires`; the refresh's "retention ... N bucket(s) open" line | [06](notebooks/06_running_in_production.py), "5. Late rows and bounded state" | `retention_sound`, `expiry_sound` ([Retention.lean](../analysis/Sverify/Analysis/Retention.lean)) |
| Credentials: `Secret`, `Resolver` | A key pasted into a pipeline file leaks with the repository; sverify names each credential by where it lives and reads it when a table opens. | `Secret("env:NAME")`; `node.credentials()` lists them per table | [06](notebooks/06_running_in_production.py), "3. Credentials by name" | It reads secrets and makes no claim |
| OpenLineage | Your catalog wants to know which job wrote which table under which contract; sverify emits a run per node on each refresh, with the contract in its `sverify_contract` facet. | The task page's [OpenLineage](how-to-openlineage.md#openlineage) section | [06](notebooks/06_running_in_production.py), "4. Tell the next team what it gets" | It reports and makes no claim |
| Sharding: `run_sharded` | A plan too large for one machine runs in pieces, and pieces of a double sum round differently; sverify proves which plans split exactly and bounds the ones that do not. | `NotShardable` names `run_sharded(reproducible=sv.equivalent(floats="plan"))` for a `SUM` or `AVG` of doubles | No notebook: [#1054] | `StdModel.sharded_near` ([float-bounds Shard.lean](../float-bounds/FloatBounds/Shard.lean)), `Rel.optimize_sound` ([Semantic.lean](../analysis/Sverify/Analysis/Semantic.lean)) |

## Contracts for others and tools

| Feature | Sentence | First contact | Notebook | Theorem |
|---|---|---|---|---|
| Substrait export: `to_substrait`, `from_substrait`, `substrait_contract` | Another team's engine should run your plan with the same guarantees; sverify writes the proved plan as Substrait with the conditions its proof needs. | `report.to_substrait(format=...)`; `ExportError` with `shims="annotate"` or `report.to_sql(dialect)` as its exit | [04](notebooks/04_contracts.py), "Handing the contract to another team"; example 10 | No theorem says the written plan is the proved one. The writer is trusted and `Report.from_substrait` proves the contract again from the written plan (`Write.roundtrips`, [Write.lean](../frontend/Sverify/Frontend/Write.lean), [what a result rests on](trusted-base.md)); `declared_rows` covers declarations only |
| ODCS contracts | A data contract in a standard format lets another team build on your table; sverify writes the proved contract as ODCS. | The task page's [ODCS contracts](how-to-export.md#odcs-contracts) section | [04](notebooks/04_contracts.py), "Handing the contract to another team" | No theorem: ODCS carries the proved guarantees as a document, and `odcs.read` gives them back as conditions the next team checks on its data |
| The `sverify` command | You want the proof in CI and on the pull request, without a notebook; `sverify check` proves every transform and node in a file and prints the contract in plain words. | `sverify check file.py --diff` and `--fix`; each finding carries a code that `sverify explain` describes; "time budget exceeded" does not name `SVERIFY_TIMEOUT`: [#1056] | [06](notebooks/06_running_in_production.py), "1. Check the file before it merges" | `contract_sound` ([Contracts.lean](../analysis/Sverify/Analysis/Contracts.lean)) for what it reports |
| The pytest plugin | A contract belongs in the test suite you already run; the plugin's `assert_contract(node)` asserts a node's contract is proved and, with rows, checks it on them. | The task page's [Testing with pytest](how-to-production.md#testing-with-pytest) section | [06](notebooks/06_running_in_production.py), "2. A test for CI" | `contract_sound` ([Contracts.lean](../analysis/Sverify/Analysis/Contracts.lean)) |
| sverify-dbt | A dbt test that always holds still costs a query on every build; sverify-dbt proves a project's tests from the tests upstream and lists those `dbt build` can skip. | `sverify-dbt check`, `suggest`, `--selectors`; the report's `needs` lists the source test to add; each model refusal names what dbt still runs or the rewrite | [08](notebooks/08_dbt.py); [03](notebooks/03_orders_mart.py) proves dbt-style tests with sverify itself | `contract_sound_profile`, `keys_sound_profile` under the adapter's engine profile (`semantics="duckdb"` or `"spark"`); named in [What sverify-dbt reads](dbt-reference.md) |

## Refusals and their exits

Every refusal sverify gives today, grouped by family, with what the user
does next. A family whose message names no exit links to the issue that
adds one. The inventory reads `python/src/sverify` and `dbt/src/sverify_dbt`
on 2026-11-07.

| Refusal | Feature | Exit |
|---|---|---|
| `VerificationError`, "N of M postconditions not proved" | Contracts | The preconditions that would prove it, when the checker finds them; `on_unproved="check"` |
| `CompositionError`, "{consumer} needs ...; {producer} only guarantees ..." | Composition | The producer's `ensures`, or `on_unproved="check"` |
| `VerificationError`, a `needs:` line | Inferred preconditions | State it in `requires`, filter, `CASE`, or `on_inferred="warn"` |
| `PreconditionError`, an inferred precondition broken by a batch | Inferred preconditions | `t.filter(...)`, `CASE`, or state it |
| `PreconditionError`, a stated precondition, key, `max_rows` or `arrives_within` broken by a batch | Contracts, pipelines | `on_violation="quarantine"` or `"hold"` in a refresh |
| `PreconditionError`, an assumed `SUM` or `±inf` broken by a batch | Contracts | None; lifted by [#575] |
| `UnverifiedRunError`, "refused on E: not verified" | Unproved plans | `unverified=True`; for refresh, `on_unproved="warn"` |
| `RouteError`, "verify with semantics='portable' to run on E" | Routes | `semantics="portable"` |
| `RouteError` for an explicit `route=` that does not apply | Routes | `semantics="portable"`, or `route="auto"` |
| "a contract checked under semantics=E carries the reference's verdict" | Routes | `semantics="portable"`; a `semantics="polars"` request runs through the portable route, with Polars's verdict beside it as `meaning` ([#3811]) |
| An option of class `refused` in an engine's table | Routes | The facts; some rows are `refused` (Spark's `atan2` and `power`, and Polars's list null order, among others) |
| "E agrees with the reference only up to q" | Lenses | State it in `sv.equivalent(...)` |
| "the postcondition X reads c, which is within ..." | Tolerance | `sv.approx(X)` or `sv.equivalent(floats=...)` |
| "c is within ...", a stated `within` the bound does not meet | Tolerance | A looser tolerance, or `sv.max_rows(N)` |
| "c has no bound on its distance to the reference" | Tolerance | `floats="plan"`, a row cap (`sv.max_rows(n)`) or drop the tolerance; lifted by [#1032] and [#85] |
| "a filter, grouping key or sort on a double, or a projection that rounds, casts or compares one, may keep other rows or give other values" | Tolerance | A constant threshold: a precondition away from it. A threshold computed from the data: exact columns, for a mean of integers `x * COUNT(y) > SUM(y)`, another query that compares the exact mean, and its product must fit `BIGINT`, which a bound on `y` and a row cap (`sv.max_rows`) prove; refuses the whole plan: [#1045] |
| "sqrt of a value computed from a sum, mean or statistic of doubles may fail on E", or "arithmetic on a sum, mean or statistic of doubles may overflow on E" | Tolerance | Bounds in `requires` that keep the argument clear of the edge, or a clamp, as in `greatest(0.1 - m, 0)` under a `sqrt` ([float-bounds.md](float-bounds.md)) |
| "observes the rows as a sequence, and the plan's result is not sorted" | Lenses | `order_by` on a key of the input, or `rows="multiset"` |
| "a rerun must give the same result: ... ties stay open at ..." | Ties | `sv.unique(...)` in `requires`, or an `order_by` before `LIMIT` |
| "two runs on E agree only up to ..." | `reproducible=` | `reproducible=sv.equivalent(floats=...)` |
| `EngineVersionError` | Engine versions | Install the named release |
| `EngineSettingsError` | Engine settings | `SET ...` as named |
| `RouteError`, "N node(s) of the streaming plan run on the in-memory engine" | Polars | `streaming=` other than `"require"` |
| "X runs on duckdb only" | Engines | `engine="duckdb"`; see the [open coverage issues] |
| "Polars's evaluation of the date guards outgrows memory", "Spark's SQL of the date guards exhausts its JVM's heap", "Snowflake's SQL of the date guards grows past what it runs": a date built from columns (`ibis.date(y, m, d)`, `make_date`), a date plus a column of months, or a `RANGE` frame with offsets over an integer | Engines | `engine="duckdb"`; lifted by [#2849] |
| "string_agg over a frame that grows with its partition (an unbounded end, or RANGE offsets) is not supported on Polars", and the same for a window variance | Polars | A `ROWS` frame with an offset at both ends, or one over the whole partition; or `engine="duckdb"` |
| "run on polars only; E truncates" | Profiles | `semantics="portable"` |
| A DuckDB-only construct on another writer (`TRY_CAST` of a string, a digest such as `hexdigest`, `group_concat` over a window, ...) | SQL for an engine | `engine="duckdb"`; see the [open coverage issues] |
| "the E writer does not write integer division yet" and other writer hooks | SQL for an engine | `engine="duckdb"`; see the [open coverage issues] |
| "the E writer does not write overflow = X yet" | SQL for an engine | `engine="duckdb"`; lifted by [#241] |
| "tables have no row order" on Spark | SQL for an engine with `rows="sequence"` | the default `rows="multiset"`, or sort the result on a key of its input |
| "window functions need an ORDER BY" on Spark and Snowflake, for ranking and offset functions and, on Snowflake, a frame | SQL for an engine | `engine="duckdb"`; see the [open coverage issues] |
| Spark's POWER, ATAN2 | Engines | `engine="duckdb"` (spark-elem-rounding) |
| Spark decimals past 38 digits | Engines | Cast an operand to fewer digits |
| Spark decimal negation, an AVG past 12 decimal places or 32 integer digits, double to DECIMAL | Engines | A cast to fewer digits, or `engine="duckdb"`; lifted by [#27] |
| Snowflake's libm, MOD, VAR, decimals, intervals | Engines | `engine="duckdb"`; Snowflake behaviour recorded privately; lifted by [#852] |
| "Snowflake SQL is written only for plans verified under portable semantics" | SQL for an engine | `semantics="portable"` |
| Polars decimals, categorical strings, type mismatches, refused functions | Engines | `engine="duckdb"`, which every Polars refusal names |
| "unsigned integers are not supported yet", zoned timestamps | Typed values | A cast to a signed integer or to UTC; lifted by [#350] and [#323] |
| "add of FLOAT (fp32) values is not modelled"; nanosecond times, "cast them to microseconds" | Typed values | As named: cast float32 to float64 before the arithmetic ([#417](https://github.com/AlexanderNenninger/sverify/issues/417)) |
| `UnsupportedError`, "substrait-check --contract refuses the plan: ..." | Typed values, frontends | Lean's message, then a rewrite or the open coverage issues |
| "cannot parse the SQL as DuckDB's", "only SELECT queries are" | SQL in sverify | Check that DuckDB runs it, or write the step in Ibis; write it as a SELECT |
| An alias clash (SG-1), `t.*` with USING (SG-5) | SQL in sverify | Rename, list the columns |
| Underscores in numbers (SG-4), `ago` (SG-8), EXPORT_STATE (SG-9), NULL order | SQL in sverify | The rewrite named (no underscore, a negative interval, no EXPORT_STATE), or SQLGlot's pinned release |
| WITH RECURSIVE, DISTINCT ON, LATERAL, PIVOT, correlated subqueries other than `[NOT] EXISTS`, `[NOT] IN` conjuncts and a scalar aggregate per key, ASOF JOIN USING | SQL in sverify | The rewrite named (ROW_NUMBER in a subquery, a join, ON); [#320], [#319], [#813] |
| A CAST that rounds in DuckDB, `mode()` ties, `median` of DECIMAL | SQL in sverify | `semantics="portable"` or `round()`, an order, a cast to DOUBLE |
| An aggregate of a DATE at midnight | SQL in sverify | CAST it to DATE first |
| "interval of days or months is not modelled yet" | Timestamps | Write it in hours or seconds; lifted by [#342] |
| random, row ids, hashes, `approx_*`; `now()` with a precision, or in another dialect | Contracts | Pass the value in |
| An unbound Ibis parameter in `to_sql`, a transform or a sink, or of a type such as `time` | Contracts | `params={param: value}` at `verify` ([#354]) |
| Other Ibis operations: translate, array_value, lambdas, typeof | SQL in sverify | [#60] and [#327] as named; typeof of a column, or the type's name as a constant |
| ASOF joins other than ASOF [LEFT] JOIN, or without ON | `asof_join` | Rewrite as named |
| `NotIncrementalError` | Refresh | A node in a `Pipeline` (`.pipe`), which recomputes and diffs it |
| "conditions on derived inputs were not proved", foreign keys in views, checked preconditions on views | Refresh | The `ensures` of the transform that builds the view; foreign keys [#869]; derived inputs: [#1051] |
| "batches are not checked against rows_per or non_overlapping yet" | Refresh | None named; lifted by [#219] |
| `SchemaError` | Refresh | Build the pipeline again |
| `AuditError` | Refresh | Check the source's change feed or batches, then report it (the issue tracker's new-issue link) |
| A fused `on_unproved="check"` node; `refresh()` under `sverify check` | Refresh | `.write(sink)` first; `if __name__ == "__main__":` |
| A view over tables without a source; a changed static table; a newer contract format | Sources and sinks | `StaticSource(...)`, a new version, upgrade sverify |
| A Delta table with constraints the view does not guarantee | Sources and sinks | The `ensures` to add, or the constraint to drop |
| `ExportError`, "refused for Substrait" | Export | `shims="annotate"` |
| `ExportError`, a relation kind or a function outside Substrait's YAMLs | Export | `report.to_sql(dialect)`, and the gap id |
| `NotShardable` for a SUM or AVG of doubles | Sharding | `reproducible=sv.equivalent(floats="plan")` |
| sverify-dbt: no installed profile plugin reads the adapter's SQL (`ProjectError`; DuckDB's and Spark's ship); no manifest | sverify-dbt | An installed plugin ([#866]); `dbt compile` |
| sverify-dbt: an unmapped test, a foreign key of a result, a Python model, a table that is no ref or source, unplannable SQL | sverify-dbt | dbt still runs the test; `dbt_utils.expression_is_true`; `{{ ref() }}` or `{{ source() }}`; an adapter a plugin reads ([#866]) |
| `sverify check`: "time budget exceeded" | The `sverify` command | None; `SVERIFY_TIMEOUT` is not named: [#1056] |

[#27]: https://github.com/AlexanderNenninger/sverify/issues/27
[#60]: https://github.com/AlexanderNenninger/sverify/issues/60
[#85]: https://github.com/AlexanderNenninger/sverify/issues/85
[#219]: https://github.com/AlexanderNenninger/sverify/issues/219
[#241]: https://github.com/AlexanderNenninger/sverify/issues/241
[#866]: https://github.com/AlexanderNenninger/sverify/issues/866
[open coverage issues]: https://github.com/AlexanderNenninger/sverify/issues?q=is%3Aopen+label%3Acoverage
[#2849]: https://github.com/AlexanderNenninger/sverify/issues/2849
[#319]: https://github.com/AlexanderNenninger/sverify/issues/319
[#320]: https://github.com/AlexanderNenninger/sverify/issues/320
[#323]: https://github.com/AlexanderNenninger/sverify/issues/323
[#327]: https://github.com/AlexanderNenninger/sverify/issues/327
[#342]: https://github.com/AlexanderNenninger/sverify/issues/342
[#350]: https://github.com/AlexanderNenninger/sverify/issues/350
[#354]: https://github.com/AlexanderNenninger/sverify/issues/354
[#575]: https://github.com/AlexanderNenninger/sverify/issues/575
[#813]: https://github.com/AlexanderNenninger/sverify/issues/813
[#851]: https://github.com/AlexanderNenninger/sverify/issues/851
[#852]: https://github.com/AlexanderNenninger/sverify/issues/852
[#869]: https://github.com/AlexanderNenninger/sverify/issues/869
[#1031]: https://github.com/AlexanderNenninger/sverify/issues/1031
[#1032]: https://github.com/AlexanderNenninger/sverify/issues/1032
[#1039]: https://github.com/AlexanderNenninger/sverify/pull/1039
[#1040]: https://github.com/AlexanderNenninger/sverify/pull/1040
[#1045]: https://github.com/AlexanderNenninger/sverify/issues/1045
[#1049]: https://github.com/AlexanderNenninger/sverify/issues/1049
[#1051]: https://github.com/AlexanderNenninger/sverify/issues/1051
[#1054]: https://github.com/AlexanderNenninger/sverify/issues/1054
[#1056]: https://github.com/AlexanderNenninger/sverify/issues/1056
[#3811]: https://github.com/AlexanderNenninger/sverify/issues/3811
