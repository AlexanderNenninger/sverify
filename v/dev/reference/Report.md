## Report


What the checker proved about a transformation, returned by [verify](verify.md#sverify.verify) and kept


Usage

``` python
Report(
    *,
    requires,
    ensures,
    facts=dict(),
    deterministic=True,
    _exact=True,
    _class_places=list(),
    _windows_total=True,
    _table_ignores=list(),
    _tie_places=list(),
    issues=list(),
    _guard_free=False,
    _unchecked=None,
    _optimized=None,
    _optimized_rules=list(),
    _rewrite_rules=list(),
    _fk_joins=list(),
    _run_plan=None,
    _run_gate=None,
    _run_unchecked=None,
    _unchecked_on=None,
    _exact_lowering=None,
    _run_exact_lowering=None,
    _run_engines=None,
    _input_checks=None,
    _assumed_check=None,
    _standalone=False,
    _assumed_evidence=None,
    _assumed_moved=list(),
    _run_gates=dict(),
    _proposals=list(),
    _inferred=dict(),
    _implied=dict(),
    assumed=list(),
    _table_params=dict(),
    _handed_on=dict(),
    _params=list(),
    _context=None,
    _enums=dict(),
    _context_bound=dict(),
    _unbound=dict(),
    _hints=list(),
    _bounds=dict(),
    rows=None,
    _relations=list(),
    meaning=None,
    _profile="reference",
    semantics="portable",
    engine_version=None,
    internal_plan=None,
    lenses=(lambda: _observation.PLAN_BOUND)(),
    _stated=False,
    _floats_on=dict(),
    _depends=None,
    routes=dict(),
    _contract=None,
    _transfer=None,
    output=dict(),
    _epsilon=None,
    _asof_checks=list(),
    _margin_checks=list(),
    black_boxes=dict(),
    _margin_flags=dict(),
    _rows_exact=None,
    _engines=None,
    _checker=dict(),
    _sorted=None,
    _sequence_determined=False,
    _conditions=dict(),
    _dialect="ibis",
    ties=dict(),
    sql_front_ends=(),
    dialect_differences=(),
    _no_facts=None,
    _stated_facts=None,
    _on_inferred="error",
    _inferred_from=dict(),
    _postconditions=list(),
    inputs=dict(),
    preconditions=list()
)
```


in [ContractedTransform.report](ContractedTransform.md#sverify.ContractedTransform.report).

`str(report)` lists each postcondition with its status, the possible runtime errors and warnings, and what is known about each output column; in a notebook the report renders as tables.

sverify builds it; user code reads it and does not construct one ([Report.from_json](Report.from_json.md#sverify.Report.from_json) reads one back). Its fields are keyword-only.


## Parameter Attributes


`requires: dict[str, list[str]]`  
The preconditions that were assumed, as labels, per input table; those on unbound parameters under `sverify_context`, the context's name.

`ensures: list[Postcondition]`  
Each postcondition, in the order given: its label, whether it was proved, what the checker established about it, and a counterexample if one was found.

`facts: dict[str, ColumnFacts] = dict()`  
What the checker established about each output column, as data ([ColumnFacts](types.ColumnFacts.md#sverify.types.ColumnFacts): whether it may be NULL, and bounds on its values) and in words (`str(report.facts["c"])`). Under `on_inferred="error"`, where the proof needs a precondition [requires](ContractedTransform.md#sverify.ContractedTransform.requires) does not state, they rest on the stated preconditions alone (#701).

`deterministic: bool = ``True`  
True when every result the portable semantics allows is one up to row order and up to the member of each class of doubles (`-0.0` and `0.0`; every NaN; D31, D48): `check_class_determined_sound`. A `DISTINCT` or a group key over doubles, `MIN`, `MAX`, `MODE` and `QUANTILE_DISC` only pick a member of a class, which leaves the result determined (up to the class: two runs may give `-0.0` for `0.0`, or another NaN). False when rows may tie in the ORDER BY of a window or of an ordered aggregate (`first`, `last`, `group_concat`; without an `order_by` every row ties), when a `LIMIT` takes rows that tie in its `ORDER BY` or has none, when an expression reads a picked double and can tell the members apart (`atan2`), when the portable semantics leaves a value open (the median of doubles), or where the checker has not proved an aggregate a function of its values. The engine then picks, and a rerun may pick another. The proved postconditions hold for every choice. A rerun that must reproduce the result (`run(reproducible=sv.equivalent())`, a refresh, a sink's `reproducible=`) refuses such a plan and names each place; one whose observation reads the members of a class (exact doubles and zeros) also refuses each class pick (D48).

The flag speaks of the portable semantics, also for a report under an engine's own (`semantics="duckdb"`), whose `meaning.open` lists what that engine leaves open. There a sum, a mean or a statistic of doubles is one value. An engine rounds it by its own order of additions, which this flag leaves out: two runs may differ in the double, and in a rank, a kept row or a group decided from it. A rerun that must reproduce the result refuses such a plan unless its observation allows the difference in the double.

`_exact: bool = ``True`  
Every result the portable semantics allows is one up to row order, members of a class included (`check_deterministic_sound`): [deterministic](types.Route.md#sverify.types.Route.deterministic) with no class pick and no open zero (ruling 411). The rerun and the lenses that read members (`zeros="exact"`) read this level; the SQL writers' tie-free windows read `_tie_free`.

`_class_places: list[TiePlace] = list()`  
What the class level leaves open, one entry per place; empty exactly when [deterministic](types.Route.md#sverify.types.Route.deterministic) (`Request.classDeterminedIn_eq`).

`_windows_total: bool = ``True`  
False only for the window and ordered-aggregate ties of [deterministic](types.Route.md#sverify.types.Route.deterministic).

`_table_ignores: list[tuple[list[str], list[str]]] = list()`  
For each table condition of the postconditions, the open aggregate columns it reads and the components the observation ignores that it depends on, as the checker reports them (#1071).

`_tie_places: list[TiePlace] = list()`  
Where the plan leaves its result open, one entry per window, ordered aggregate, `LIMIT` or value the portable semantics leaves open, class picks (kind `"class"`) and open zeros (kind `"zero"`) included; empty exactly when `_exact` (`Request.deterministicIn_eq`).

`issues: list[Issue] = list()`  
Runtime errors, SUM overflows among them, the checker could not rule out; when empty, the transformation provably runs without them.

`_guard_free: bool = ``False`  
The only issues are assumed ones (`SUM`s that may overflow, double operations that may give `±∞`, which keep their checks): on data that meets the preconditions, the transformation's SQL ([sverify.engines.plan.to_sql](engines.plan.to_sql.md#sverify.engines.plan.to_sql)) and Polars plan give the same result with `guards=False`, without per-row checks (`Rel.guardFree_sound`).

`_unchecked: dict | None = None`  
The expressions that run correctly without their checks, on data that meets the preconditions (`Rel.evalG_marks`), as a tree parallel to the plan the checker writes; pass it to `sverify.engines.plan.to_sql(..., unchecked=...)` with [written_plan](engines.plan.written_plan.md#sverify.engines.plan.written_plan)'s output, and only the other expressions keep their checks (ruling 228). None when Lean found none (a left join with a filter on its right side, for one).

`_optimized: dict | None = None`  
The transformation as a Substrait JSON plan, rewritten by every rule with the facts and keys of the preconditions (`Rel.optimize` in `analysis/Sverify/Analysis/Semantic.lean`), for inspection: for example a `DISTINCT` over a key is gone. On data that meets the preconditions it gives the same rows (`check_optimized_sound`), which says nothing of the errors it raises, so no theorem licenses running it. The plan an engine runs is `_run_plan` (`check_run_plan_sound`). None if Lean did not return one.

`_optimized_rules: list[str] = list()`  
The rules of the rewrite in `optimized`, with every rule on, by id (`_rule_ids` of the checker's [rewrites](Report.rewrites.md#sverify.Report.rewrites)): what `Rel.optimize` does, which the tests of the rules and the bench read. A run reads `_rewrite_rules`.

`_rewrite_rules: list[str] = list()`  
The rules that fired in the plan to run (`_run_plan`), by id such as `"distinct_key"`, in the order they first fired (the checker's `run_rules`); empty where a gate keeps the plan as written.

`_fk_joins: list[tuple[str, str, str, str, bool]] = list()`  
The transformation's left joins on a foreign key, as (table, column, referenced table, column, declared): the proofs read the declared ones as inner joins, since every left row has a match (`contract_sound_all_fk`); for the others, [references](references.md#sverify.references) would be what the join needs.

`_run_plan: dict | None = None`  
The plan an engine runs on a route that rests on this report (`_plan_to_run`): the transformation rewritten by the rules the gate turns on, where every gate passes (`Request.runPlanIn` in `SubstraitLean/RunPlan.lean`, `check_run_plan_sound`). None where a gate keeps the plan as written (`_run_gate`).

`_run_gate: RewriteGate | None = None`  
The gate that kept the plan as written (`RewriteGate`), or None where the plan to run is the rewrite.

`_run_unchecked: dict | None = None`  
`_unchecked` for `_run_plan`, as the checker writes it: the marks of its expressions (ruling 226).

`_unchecked_on: dict | None = None`  
For each of `_unchecked` (`"plan"`) and `_run_unchecked` (`"run"`), the engines whose run may stop at a limit of the engine, each with those checks (`"kept"`), by kind and operation (`Epsilon.engineStops`, \#6141). An engine that reads marks and keeps a check the reference leaves out has `"marks"` of its own: where an operation on a double the engine rounds is not shown finite there, its check stays written (`Rel.marks` with `ok`, \#5230).

`_exact_lowering: dict[str, bool] | None = None`  
Per engine with a lowering, whether the plan as written is lowered by exact entries (`Rel.ExactOnB`): an engine runs it guard-free only where it is (`Engine.PolarsSide`, ruling 282). None where the checker wrote none (an older one).

`_run_exact_lowering: dict[str, bool] | None = None`  
`_exact_lowering` for `_run_plan`.

`_run_engines: dict[str, bool] | None = None`  
Per engine of the checker's entries, whether it runs `_run_plan` past the `near` gate, asked at its own table (`Request.nearAt`, ruling 494 R3); an engine the checker has no entry for runs the plan as written. None where `_run_plan` is, or where the checker gave no answer, as an older one does.

`_input_checks: list[dict] | None = None`  
The checker's plans of the row preconditions (D4, \#4641): for each table with one, `{"table", "plan", "indices"}`, the plan in the written form, its columns each checking the [requires](ContractedTransform.md#sverify.ContractedTransform.requires) plan at its index (`table_check`).

`_assumed_check: tuple[dict, list[tuple[str, str]]] | None = None`  
The check of the assumed issues (#2018, ruling 195): a plan of one row whose columns say where an issue of [assumed](types.Issue.md#sverify.types.Issue.assumed) occurs on the data, on the plan as written (`assumedCheck`, `Sverify/Analysis/AssumedCheck.lean`), and the issue each column checks, by the checker's kind and expression. None without assumed issues.

`_standalone: bool = ``False`  
Whether the checker found the check's plan free of choices, so it runs as a statement of its own on any runner (`assumed_check.standalone`: the plan is well-formed and `Rel.detPlan` holds; ruling 482, amendment Q). False where the checker gives no answer, as an older one does.

`_assumed_evidence: dict[str, Any] | None = None`  
What a pass of the assumed check proves: `covered`, whether a theorem covers each assumed issue, and `tested_because`, why not. None without a check, or where the checker or the document didn't say.

`_assumed_moved: list[tuple[str, str, tuple[str, …]]] = list()`  
Under an engine's own verdict, the assumed issues whose check reads rows that the engine may choose otherwise in each statement, by the checker's kind and expression, with the options that decide it (`assumedMoved`; ruling 521, amendments Z and AB).

`_run_gates: dict[str, RewriteRunReason] = dict()`  
Per engine (or `"to_sql"`), why its last run took the plan as written where the checker gave a rewrite (`_run_gate` is None): `"route"` (a route that does not rest on this report), `"unchecked"` (the run did not check the preconditions on its data, or [to_sql](sql.to_sql.md#sverify.sql.to_sql) without `optimize=True`), `"near"` (the engine's table keeps the plan as written: `_run_engines`), `"optimize"` (`run(optimize=False)`) or `"writer"` (the engine's writer refused the rewrite). A run's own gate, apart from the checker's (ruling 150, C2).

`_proposals: list[Proposal] = list()`  
[Rewrites.proposals](types.Rewrites.md#sverify.types.Rewrites.proposals), appended to by `sverify.proposers.propose_rewrite`.

`_inferred: dict[str, list[Condition]] = dict()`  
The bounds inferred to rule out overflow (`infer_bounds`), per input table: also in [requires](ContractedTransform.md#sverify.ContractedTransform.requires), and assumed like the rest of it.

`_implied: dict[str, str] = dict()`  
A SQL condition per input table that every row reaching the result passes, given [requires](ContractedTransform.md#sverify.ContractedTransform.requires) (#81, `Rel.need_eval` in `analysis/Sverify/Analysis/Implied.lean`): the transformation gives the same result on the table's rows that pass it. `sverify.io` sources read only those, and skip the files whose statistics rule it out.

`assumed: list[Issue] = list()`  
The `SUM`s assumed to fit their type in every group (64 bits for integers, the result's precision for decimals), and the operations on finite doubles assumed to stay finite: those the inputs' row caps ([max_rows](max_rows.md#sverify.max_rows)) and the values' range do not prove to fit. The job checks each at run time, on the data, and raises where one fails. The proof holds under these assumptions (`Rel.noIssue_of_assumedHold`). With `on_inferred="off"` they are errors instead.

`_table_params: dict[str, str] = dict()`  
For an input table the proof names (a base table, or the placeholder of a contracted upstream result), the transform's parameter it is bound to: the text says `requires orders`, the name in the transform's own [requires](ContractedTransform.md#sverify.ContractedTransform.requires), not the upstream node that feeds it (#1485).

`_handed_on: dict[str, dict[str, tuple[int, int]]] = dict()`  
The ranges of integers that are proved of the earlier steps' results, by table and column. They are in [requires](ContractedTransform.md#sverify.ContractedTransform.requires) too (`Provenance.ranges`).

`_params: list[str] = list()`  
The `ibis.param` values the transformation was verified with (`verify(..., params=...)`), as `param1 (int64) = 5`: every proof is for these values only.

`_context: pa.Schema | None = None`  
The context's schema where the plan reads it (D80): a run binds it.

`_enums: Mapping[str, Collection[str]] = dict()`  
The columns of each input table that its engine holds as an `ENUM` and the plan as text: [to_sql](sql.to_sql.md#sverify.sql.to_sql) reads them as text (#5657).

`_context_bound: dict[str, str] = dict()`  
The last run's binding of the context, by column.

`_unbound: dict[Any, str] = dict()`  
Each `ibis.param` the transformation left unbound, with its column in the context (`param2`): a run binds it (`run(params=...)`, ruling 434).

`_hints: list[str] = list()`  
What to add to the contract for the [issues](types.Route.md#sverify.types.Route.issues) it names (#379): bounds on a truncated timestamp column, or on the column an integer `SUM` adds up, with the largest group the bound lets fit.

`_bounds: dict[str, tuple[int | None, int | None]] = dict()`  
The integer bounds Lean found on each integer output column, lowest and highest (None: unbounded), for hints.

`rows: int | None = None`  
At most this many output rows, from the inputs' row caps ([max_rows](max_rows.md#sverify.max_rows) in [requires](ContractedTransform.md#sverify.ContractedTransform.requires), `Rel.maxRows`); None if nothing bounds them.

`_relations: list[RelationRows] = list()`  
Each relation of the plan, from the result down in pre-order, with the bounds Lean proves on its rows and, for an aggregate, on the rows of a group (#219).

`meaning: Meaning | None = None`  
Under an engine's own profile (`verify(semantics="polars")`, or `"duckdb"`, where it is the report's verdict), the verdict on the plan's meaning there. None under every other semantics. The report's JSON keeps it (#4949); one written before that reads back with None.

`_profile: str | None = ``"reference"`  
The profile the checker's verdict is under, as its answer labels it: `"reference"`, `"substrait"`, or under `semantics="duckdb"` `"duckdb"` (ruling 375 S4). A route cites it only where it is the profile the route realizes (`routes.choose`). None for an answer with no label, which fails closed: the verdict is unproved and every route refuses.

`semantics: Semantics = ``"portable"`  
The profile the report is under (`verify(semantics=...)`): `"portable"`, sverify's portable semantics (the portable profile); `"duckdb"`, what DuckDB computes; or `"substrait"`, Substrait's own. `verify(semantics="polars")` and `semantics="spark"` give a `"portable"` report, with the verdict under the engine's own profile in [meaning](cli.ExitCode.md#sverify.cli.ExitCode.meaning).

`engine_version: str | None = None`  
The engine version the profile of [semantics](io.Stored.md#sverify.io.Stored.semantics) describes: the version its facts were probed at (the first, where they were probed at several). None under the portable semantics and `"substrait"`, which describe no engine. A tool that runs the plan's SQL on its own engine (dbt) compares it with the installed version; [run](Report.run.md#sverify.Report.run) checks it itself ([EngineVersionError](errors.EngineVersionError.md#sverify.errors.EngineVersionError)).

`internal_plan: str | None = None`  
The plan the report is about, as Substrait protobuf JSON: the transformation as [verify](verify.md#sverify.verify) compiled it and Lean checked it, with the `params` bound and the SQL lifted with [semantics](io.Stored.md#sverify.io.Stored.semantics). [run](Report.run.md#sverify.Report.run) runs it.

`lenses: Lenses = (lambda: _observation.PLAN_BOUND)()`  
What the result's consumer observes (`sv.equivalent` in `ensures`). When `ensures` names none: rows and list elements as multisets, one zero and one NaN (`zeros="canon"`), doubles within the plan's bound (`floats="plan"`, printed with the bound, `epsilon`) and other values exact (`sverify.observation.PLAN_BOUND`). Under the plan's bound a run holds the double columns a postcondition reads to their exact value (`sverify.routes.observed`).

`_stated: bool = ``False`  
Whether `ensures` names the observation (`sv.equivalent`).

`_floats_on: dict[str, list[str]] = dict()`  
Where the observation asks for exact doubles or a tolerance: per engine the portable semantics translates to, why that engine's doubles may not meet it (empty where they do), checked against the plan's bound (`epsilon`) at [verify](verify.md#sverify.verify). Empty under `floats="plan"`, which every engine meets. Where no engine meets it, the plan is not proved ([floats_unmet](Report.floats_unmet.md#sverify.Report.floats_unmet)).

`_depends: list[dict] | None = None`  
The options of the profile the proof depends on (`docs/core-semantics.md`, step 3c), as the checker reports them: `{"group", "option", "behaviours"}` rows. None when the checker does not report them; the option-wise transfer check then takes every option of every group the plan calls.

`routes: dict[str, Route] = dict()`  
The route each engine ran the plan by (`run(..., route=...)`), by engine name.

`_contract: dict | None = None`  
The request the checker proved, for a check under another profile.

`_transfer: list[dict] | None = None`  
Under `semantics="substrait"`, the options where Substrait allows more than the portable semantics, and under `"duckdb"`, those where DuckDB orders values otherwise (ruling 575), so that the portable profile's proof does not carry over: `{"group", "option", "preferences", "substrait", "reference"}` rows, each with the behaviours the profile allows. Empty when it carries over; None under every other profile.

`output: dict[str, Any] = dict()`  
The output's columns with their Ibis types, a decimal's precision and scale as the portable semantics types them (`docs/portable-semantics.md`, Decimals): the checker's, which a run returns, not Ibis's. A column is not nullable where the checker proves it never NULL (`count(*)`, a key, a column of a NOT NULL input), from what it established about it ([facts](io.Snapshot.md#sverify.io.Snapshot.facts)); a stored node of a proved report writes those as NOT NULL columns. These are the plan's types, which [run](Report.run.md#sverify.Report.run) and [to_sql](sql.to_sql.md#sverify.sql.to_sql) give. Under `semantics="duckdb"`, DuckDB running the SQL as written may type a column wider: a `SUM` of integers is a `HUGEINT` there, and `BIGINT` here (#703).

`_epsilon: dict[str, dict[str, Any]] | None = None`  
How far each double output column may be from a result the portable semantics allows on an engine whose summation order differs (`{"abs", "rel"}` per column, \#568), as the checker computes it for this plan; None where it does not.

`_asof_checks: list[dict[str, Any]] = list()`  
The plan's as-of joins (#1447, `Rel.asofSite`): where each is and what it joins on, and whether it keeps one row per left row (`left_exact`). An engine's writer reads the sites of the plan it takes itself (`sverify._checker.asof_sites`) and runs each as the engine's own as-of join.

`_margin_checks: list[dict[str, Any]] = list()`  
The margin checks of the plan's threshold filters on double sums (#929): per filter, a plan in the written form that counts the groups whose sum lies within its bound's margin of the threshold (`Rel.marginCheck`). [run](Report.run.md#sverify.Report.run) runs each on the engine before the plan (`_check_margins`); [rows_exact](engines.Sharded.md#sverify.engines.Sharded.rows_exact) holds given them.

`black_boxes: Mapping[str, tuple[Law, …]] = dict()`  
The black boxes the transformation and its conditions call, in the order of first call, each with the laws its row declares, as `sverify.black_box.Law` tuples (`("non_null",)`, `("at_least", 0)`), from the checker (#1484). The proofs trust a black box for these laws, its signature and its strictness, and `test_black_box.py` tests them (D16); no run checks them on the data. The verdict does not read this field.

`_margin_flags: dict[str, int] = dict()`  
After a run with `on_inferred="warn"`, per engine, the groups the margin checks flagged (#929): for those, the contract holds up to the sum's bound.

`_rows_exact: dict[str, bool] | None = None`  
Per engine, whether every filter, key and sort of the plan keeps the same rows and groups under the columns' `ε` (#568's threshold rule): a comparison on a double whose threshold lies within `ε` of its range may flip. None where the checker does not say.

`_engines: dict[str, dict[str, Any]] | None = None`  
Per engine, the checker's verdict on the plan's translation from the portable semantics (`SubstraitLean/Realize.lean`, \#1166): its class and evidence over the options the proof depends on, the theorems and facts, the shims, the options realized only up to an observation, what refuses it, and the transfer check from each other profile. None from a checker without it.

`_checker: Mapping[str, Any] = dict()`  
The checker that made this report (`sverify._checker.checker_record`, \#3705): the [sverify](io.Stored.md#sverify.io.Stored.sverify) version that verified the plan (#4961), `generated_proofs`, its binary's `sha256` and its [source](io.Sink.md#sverify.io.Sink.source), and the host it ran on, its `platform` and `libm` (#3794), and the package and seal of each manifest it loaded an engine from (#5018). A report read back keeps it, so writing it again keeps the version that verified it. Empty in a report read back from one written before 1.0.

`_sorted: bool | None = None`  
Whether the plan's result comes out of a sort, as the checker reads it.

`_sequence_determined: bool = ``False`  
Every result the portable semantics allows is its result row by row (`check_sequence_determined_sound`): `_exact`, and the result comes out of a sort whose columns contain a key of its input, so no rows tie. What a `rows="sequence"` observation needs.

`_conditions: dict[str, list[Condition]] = dict()`  

`_dialect: Literal[``"ibis", `<span class="st">`"sql"``]`</span>` = ``"ibis"`  
The language of the transformation: the report names functions and writes code in it.

`ties: dict[str, list[str]] = dict()`  
For a result not determined up to row order ([deterministic](types.Route.md#sverify.types.Route.deterministic)), the `sv.unique(...)` per input table that would determine it: the partition (or grouping) and order columns of its windows and ordered aggregates.

`sql_front_ends: tuple[Reading, …] = ()`  
The SQL front-ends that read the transformation's SQL, one per dialect (`sverify.sql(dialect=)`, DuckDB's for a SQL string), each with its package, version and what its reading assumes: what the SQL means is theirs (`docs/trusted-base.md`). Empty for a transformation without SQL.

`dialect_differences: tuple[DialectDifference, …] = ()`  
For SQL, where the portable semantics reads the text differently from DuckDB, as a value it gives and DuckDB does not: a double or decimal cast to an integer (the portable semantics truncates, DuckDB rounds) and `corr` of one pair or a constant side (NULL, NaN). Each entry has the construct, where it is, both readings, an example, and the spellings that mean the same under both semantics. It covers the DuckDB SQL inside an Ibis transformation too, such as an `sv.sql` step, and is empty where there is none (`docs/portable-semantics.md`, "DuckDB SQL under the portable semantics"). The verdict is unchanged: the list says what the proof covers.

`_no_facts: str | None = None`  
Why [facts](io.Snapshot.md#sverify.io.Snapshot.facts) is empty, where the plan has an open measure: the analysis covers one order of the rows (ruling 383). None where it keeps them.

`_stated_facts: dict[str, ColumnFacts] | None = None`  
[facts](io.Snapshot.md#sverify.io.Snapshot.facts) under the stated preconditions alone, before sverify inferred any (#701); None where it inferred none.

`_on_inferred: OnInferred = ``"error"`  
What the inferred preconditions ([inferred](types.Discharged.md#sverify.types.Discharged.inferred)) do to the proof (`verify(on_inferred=...)`): with `"error"`, a plan that needs one is not proved (`needed`).

`_inferred_from: dict[str, Issue] = dict()`  
For each inferred precondition (by label), the runtime error it rules out: where it came from.

`_postconditions: list[Condition] = list()`  
The postconditions, as conditions, in the order of `ensures` ([to_substrait](Node.to_substrait.md#sverify.Node.to_substrait) ships them).

`inputs: dict[str, ibis.Schema] = dict()`  
The schema of each input table the plan reads, by table name: the columns [requires](ContractedTransform.md#sverify.ContractedTransform.requires) may name, per table, as [output](types.Counterexample.md#sverify.types.Counterexample.output) holds those `ensures` may name.

`preconditions: list[Discharged] = list()`  
How each precondition on a bound input was established in the call that made this report: from its schema, from metadata (`sverify.io` tables) or on the data. Empty for a report of unbound tables; a refresh reports its own ([StageRefresh.preconditions](types.StageRefresh.md#sverify.types.StageRefresh.preconditions)).
