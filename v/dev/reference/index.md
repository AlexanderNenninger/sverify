# API Reference


## Contracts


State what a transformation assumes and promises, and have it proved before any data runs.


[transform()](transform.md#sverify.transform)  
Decorate a function from Ibis tables to an Ibis table with a contract.

[verify()](verify.md#sverify.verify)  
Try to prove `ensures` about `query` (an Ibis table expression or a

[ContractedTransform](ContractedTransform.md#sverify.ContractedTransform)  
A transformation with a contract; see `transform`.

[Report](Report.md#sverify.Report)  
What the checker proved about a transformation, returned by `verify` and kept

[Verdict](Verdict.md#sverify.Verdict)  
What the checker proved about a transformation: `Report.verdict`.

[unique()](unique.md#sverify.unique)  
A key: at most one row per combination of `cols`.

[key()](key.md#sverify.key)  
A primary key: at most one row per combination of `cols`, and no NULL

[references()](references.md#sverify.references)  
A foreign key: every row whose `cols` are all non-NULL has a row of the

[max_rows()](max_rows.md#sverify.max_rows)  
A cap on an input's row count: at most `n` rows.

[rows_per()](rows_per.md#sverify.rows_per)  
A bound on the rows per key: at most `at_most` rows agree on `cols`,

[non_overlapping()](non_overlapping.md#sverify.non_overlapping)  
The validity ranges `[lo, hi)` of a table do not overlap per combination

[arrives_within()](arrives_within.md#sverify.arrives_within)  
A bound on lateness: every row a batch inserts has `col` at most this

[approx()](approx.md#sverify.approx)  
A postcondition that holds up to rounding: every comparison of a column

[threshold()](threshold.md#sverify.threshold)  
A check that lets some rows fail (Great Expectations' `mostly`, Soda's

[DATASET_KINDS](DATASET_KINDS.md#sverify.DATASET_KINDS)  
The kinds of dataset-level check sverify refuses, by reason code. Every

[label()](label.md#sverify.label)  
The text `cond` is named by, also its key in `ConditionError.errors`.

[within()](within.md#sverify.within)  
A tolerance for `equivalent(floats=...)`: two doubles are equal when

[equivalent()](equivalent.md#sverify.equivalent)  
A postcondition naming what the result's consumer observes.

[types.Unique](types.Unique.md#sverify.types.Unique)  
No two rows agree on these columns (see `unique`).

[types.Key](types.Key.md#sverify.types.Key)  
A key whose columns are never NULL (see `key`): `unique(*cols)` and

[types.References](types.References.md#sverify.types.References)  
A foreign key: every row whose `cols` are all non-NULL has a row of

[types.MaxRows](types.MaxRows.md#sverify.types.MaxRows)  
At most `n` rows (see `max_rows`).

[types.RowsPer](types.RowsPer.md#sverify.types.RowsPer)  
At most `n` rows per combination of `cols` (see `rows_per`).

[types.NonOverlapping](types.NonOverlapping.md#sverify.types.NonOverlapping)  
The ranges `[lo, hi)` do not overlap per combination of `by` (see

[types.ArrivesWithin](types.ArrivesWithin.md#sverify.types.ArrivesWithin)  
Rows arrive at most `lateness` late on `col` (see `arrives_within`).

[types.Approx](types.Approx.md#sverify.types.Approx)  
A condition relaxed by a tolerance (see `approx`).

[types.Threshold](types.Threshold.md#sverify.types.Threshold)  
A check that lets some rows fail, stated by its strict condition (see

[types.DatasetKind](types.DatasetKind.md#sverify.types.DatasetKind)  
A kind of check on a dataset as a whole, which sverify does not prove:

[types.PlannedCondition](types.PlannedCondition.md#sverify.types.PlannedCondition)  
A row condition read from a Substrait export (`Report.from_substrait`):


## Report Methods


Methods for the Report class


[Report.to_json()](Report.to_json.md#sverify.Report.to_json)  
The report as a versioned JSON document, for CI jobs and tools,

[Report.from_json()](Report.from_json.md#sverify.Report.from_json)  
A report from what `to_json` wrote, by this version of sverify or

[Report.from_substrait()](Report.from_substrait.md#sverify.Report.from_substrait)  
Read a plan `to_substrait` exported, and prove its contract again

[Report.to_substrait()](Report.to_substrait.md#sverify.Report.to_substrait)  
The verified plan for any conforming Substrait consumer, with its

[Report.substrait_contract()](Report.substrait_contract.md#sverify.Report.substrait_contract)  
The contract `to_substrait` embeds, as JSON, for a sidecar file.

[Report.to_sql()](Report.to_sql.md#sverify.Report.to_sql)  
The verified plan as SQL whose meaning is the proof's, in

[Report.rewrites](Report.rewrites.md#sverify.Report.rewrites)  
What the checker rewrote in the plan with the facts of `requires`, and

[Report.check_inputs()](Report.check_inputs.md#sverify.Report.check_inputs)  
Check the tables of `con` against the schema the plan was verified

[Report.run()](Report.run.md#sverify.Report.run)  
Run the plan this report checked (`plan`) over the tables of

[Report.verdict](Report.verdict.md#sverify.Report.verdict)  
What the checker proved: `PROVED` (every postcondition holds and no

[Report.floats_unmet](Report.floats_unmet.md#sverify.Report.floats_unmet)  
Why no engine's doubles meet the observation's `floats` (exact

[Report.needs](Report.needs.md#sverify.Report.needs)  
The preconditions the proof needs that `requires` does not state,

[Report.suggested_requires](Report.suggested_requires.md#sverify.Report.suggested_requires)  
The `requires=` mapping that states every precondition the proof

[Report.errors](Report.errors.md#sverify.Report.errors)  
The `issues` an engine fails on at run time (`Issue.error` is true).

[Report.unproved](Report.unproved.md#sverify.Report.unproved)  
The postconditions in `ensures` that do not hold for the verdict:

[Report.notes](Report.notes.md#sverify.Report.notes)  
What the report notes about the result as a whole, as `str(report)`

[Report.route()](Report.route.md#sverify.Report.route)  
The route by which `run` would take the plan to `engine`, and the

[Report.__str__()](Report.__str__.md#sverify.Report.__str__)  

[Report.details()](Report.details.md#sverify.Report.details)  
The full text of the report: the preconditions and `needs`, each


## What a report holds


The types a `Report` holds: its issues and the preconditions that would settle them, each postcondition and how it was established, the observation, and the routes to each engine (`sverify.types`).


[types.Issue](types.Issue.md#sverify.types.Issue)  
Something that may go wrong when the transformation runs

[types.Needed](types.Needed.md#sverify.types.Needed)  
A precondition a proof needs that `requires` does not state: a bound

[types.Postcondition](types.Postcondition.md#sverify.types.Postcondition)  
One postcondition in a `Report`, and what became of its proof.

[types.Discharged](types.Discharged.md#sverify.types.Discharged)  
How a precondition on a table was established: proved from its

[types.Counterexample](types.Counterexample.md#sverify.types.Counterexample)  
Input tables that meet the preconditions, and the transformation's

[types.ColumnFacts](types.ColumnFacts.md#sverify.types.ColumnFacts)  
What the checker proved about one output column (`Report.facts`), as

[types.ConditionMeaning](types.ConditionMeaning.md#sverify.types.ConditionMeaning)  
The verdict on one postcondition under an engine's own profile

[types.Lenses](types.Lenses.md#sverify.types.Lenses)  
What a consumer of a result observes (`equivalent`), as a product of

[types.Within](types.Within.md#sverify.types.Within)  
A tolerance on doubles (`within`): two values are equal when they

[types.Route](types.Route.md#sverify.types.Route)  
How a plan reaches an engine (`choose`), or why it does not.

[types.Meaning](types.Meaning.md#sverify.types.Meaning)  
The verdict on the plan's meaning under an engine's own profile

[types.Rewrites](types.Rewrites.md#sverify.types.Rewrites)  
What the checker rewrote in the plan, and whether a run took the rewrite:

[types.DialectDifference](types.DialectDifference.md#sverify.types.DialectDifference)  
A construct of the SQL text whose reference reading differs from DuckDB's.

[types.Reading](types.Reading.md#sverify.types.Reading)  
The SQL front-end that read a dialect's text (`Report.sql_front_ends`).


## Transforms, nodes and refresh


A source piped into a contracted transform, `orders.pipe(paid)`, builds a node. Nodes compose left to right with `.pipe`, are stored with `.write(sink)`, and are kept up to date by `.refresh()`, with update plans proved equal to a full recompute.


[Node](Node.md#sverify.Node)  
The result of a contracted transform over sources or other nodes.

[sql.Unsupported](sql.Unsupported.md#sverify.sql.Unsupported)  
The plan is outside the Lean model, or the dialect cannot express it.

[sql.Dialect](sql.Dialect.md#sverify.sql.Dialect)  
SQL syntax and semantics of one engine.

[sql.parse_plan()](sql.parse_plan.md#sverify.sql.parse_plan)  
Read a Substrait JSON plan (as a dict) into the model, as `parsePlan` does.

[sql.to_sql()](sql.to_sql.md#sverify.sql.to_sql)  
SQL for a Substrait JSON plan, with the semantics `Rel.eval` gives it.

[sql.dialect_of()](sql.dialect_of.md#sverify.sql.dialect_of)  
The `Dialect` named `dialect` (an installed engine's, `DIALECTS`:

[sql.Kind](sql.Kind.md#sverify.sql.Kind)  

[sql.DIALECTS](sql.DIALECTS.md#sverify.sql.DIALECTS)  

[types.SQLStep](types.SQLStep.md#sverify.types.SQLStep)  
`sv.sql(query)`: SQL as a step of `Node.pipe`, a transform with no

[group()](group.md#sverify.group)  
Several nodes to refresh together, against the same source versions:

[io.Changes](io.Changes.md#sverify.io.Changes)  
Rows to insert into and delete from one table (bag semantics: each

[types.Group](types.Group.md#sverify.types.Group)  
Nodes refreshed together; see `group`.

[types.Refresh](types.Refresh.md#sverify.types.Refresh)  
What a refresh did, node by node, upstream first: returned by

[types.StageRefresh](types.StageRefresh.md#sverify.types.StageRefresh)  
What one refresh did to one node: how its state started (on the first

[types.BatchRefresh](types.BatchRefresh.md#sverify.types.BatchRefresh)  
What one refresh did to a node's state: what it read from each

[types.SourceRefresh](types.SourceRefresh.md#sverify.types.SourceRefresh)  
What one refresh read from one source: the versions it went from

[types.QuarantineReport](types.QuarantineReport.md#sverify.types.QuarantineReport)  
What one refresh did to the rows of one source set aside (#184).

[types.RetentionReport](types.RetentionReport.md#sverify.types.RetentionReport)  
What retention did to one node in a refresh: `str()` gives one line.

[types.Status](types.Status.md#sverify.types.Status)  
Where each node of a group stands: returned by `Node.status` and

[types.NodeStatus](types.NodeStatus.md#sverify.types.NodeStatus)  
Where one node stands; see `Node.status`. `str()` gives one line,


## Node Methods


Methods for the Node class


[Node.__repr__()](Node.__repr__.md#sverify.Node.__repr__)  

[Node.schema](Node.schema.md#sverify.Node.schema)  
The node's columns and their types, known when the node is built.

[Node.internal_plan](Node.internal_plan.md#sverify.Node.internal_plan)  
The Substrait plan (JSON) of the node's stage, as Lean checked and

[Node.report](Node.report.md#sverify.Node.report)  
The `Report` of the contract that made the node's result: the

[Node.to_substrait()](Node.to_substrait.md#sverify.Node.to_substrait)  
The node's verified plan for any conforming Substrait consumer,

[Node.to_sql()](Node.to_sql.md#sverify.Node.to_sql)  
The node's stage as SQL, in `dialect`: what `refresh` runs for a

[Node.pipe()](Node.pipe.md#sverify.Node.pipe)  
Apply `step` to this node, left to right: `orders.pipe(paid)` is

[Node.write()](Node.write.md#sverify.Node.write)  
Store this node in `sink` (`sverify.io.DeltaSink`, `IcebergSink`),

[Node.refresh()](Node.refresh.md#sverify.Node.refresh)  
Bring this node and every node it reads up to date, and write the

[Node.status()](Node.status.md#sverify.Node.status)  
Where the node stands: the source versions of its state, where it

[Node.table](Node.table.md#sverify.Node.table)  
The node's state as an Ibis table, to query further.

[Node.versions](Node.versions.md#sverify.Node.versions)  
The version of every source the node's state reflects, by name,

[Node.to_arrow()](Node.to_arrow.md#sverify.Node.to_arrow)  
The node's state as an Arrow table.

[Node.quarantined()](Node.quarantined.md#sverify.Node.quarantined)  
The rows of the node's sources set aside by \`on_violation=

[Node.to_polars()](Node.to_polars.md#sverify.Node.to_polars)  
The node's state as a Polars DataFrame (needs `polars`).

[Node.to_pandas()](Node.to_pandas.md#sverify.Node.to_pandas)  
The node's state as a pandas DataFrame (needs `pandas`).

[Node.credentials()](Node.credentials.md#sverify.Node.credentials)  
The credentials a refresh of this node uses, by name, never a


## Sources and sinks


Delta Lake and Iceberg tables as versioned sources, sources of preconditions, and sinks that carry the contract (`sverify.io`).


[io.DeltaSource](io.DeltaSource.md#sverify.io.DeltaSource)  
A Delta table read by version, as the input of transforms.

[io.DeltaSink](io.DeltaSink.md#sverify.io.DeltaSink)  
Stores a node in a Delta table, exactly once per state:

[io.IcebergSource](io.IcebergSource.md#sverify.io.IcebergSource)  
An Iceberg table of a catalog, read by snapshot sequence number, as

[io.IcebergSink](io.IcebergSink.md#sverify.io.IcebergSink)  
Stores a node in an Iceberg table, exactly once per state:

[io.StaticSource](io.StaticSource.md#sverify.io.StaticSource)  
An in-memory Arrow table as a source, such as a small lookup table or

[io.SinkWrite](io.SinkWrite.md#sverify.io.SinkWrite)  
What storing a node's state did, in any sink.

[io.Contract](io.Contract.md#sverify.io.Contract)  
What a sink records with each commit: which plan produced the data,

[io.Storage](io.Storage.md#sverify.io.Storage)  
Options for the object store that holds the tables (credentials, region,


## Credentials


Credentials by reference: a `Secret` names where a value lives and is read through the `Resolver` that `set_resolver` installs, and a node lists the credentials it uses per table (`CredentialUse`; `sverify.io`).


[io.Secret](io.Secret.md#sverify.io.Secret)  
A secret, by reference: where its value is stored, never the value.

[io.Resolver](io.Resolver.md#sverify.io.Resolver)  
Looks secrets up: which backend reads each scheme, what each bare

[io.set_resolver()](io.set_resolver.md#sverify.io.set_resolver)  
Install the resolver every `Secret` reads through; None goes back to

[io.CredentialUse](io.CredentialUse.md#sverify.io.CredentialUse)  
One credential a node uses: its name, never a value.


## Your own sources and sinks


Read from an API, a database or a folder of files with one `read` method, and write anywhere with one `write` method; sverify keeps the versions, the changes, the contract and the exactly-once writes. Table formats with metadata implement the full `VersionedSource` protocol.


[io.Source](io.Source.md#sverify.io.Source)  
A table you read yourself: subclass it and implement `read`.

[io.Batch](io.Batch.md#sverify.io.Batch)  
What a `Source` read: new rows and the cursor to read from next time.

[io.from_query()](io.from_query.md#sverify.io.from_query)  
A source that reads new rows by a high-water mark: `fn(since)`

[io.from_frame()](io.from_frame.md#sverify.io.from_frame)  
A source that reads the whole table on every refresh: `fn()` returns

[io.from_files()](io.from_files.md#sverify.io.from_files)  
A source that reads the files dropped in a directory: each refresh

[io.Sink](io.Sink.md#sverify.io.Sink)  
Where `node.write(sink)` stores a node: subclass it and implement

[io.SinkChange](io.SinkChange.md#sverify.io.SinkChange)  
What a sink writes for one state of its node: the change since the

[io.sink_from()](io.sink_from.md#sverify.io.sink_from)  
A sink that passes the node's whole table to `fn` whenever it

[io.VersionedSource](io.VersionedSource.md#sverify.io.VersionedSource)  
What a pipeline needs of a source: a table with integer versions that

[io.Snapshot](io.Snapshot.md#sverify.io.Snapshot)  
A table at one version, as a source hands it to a pipeline: what

[io.SourceBatch](io.SourceBatch.md#sverify.io.SourceBatch)  
What a versioned source has between a recorded version and its latest

[io.Fact](io.Fact.md#sverify.io.Fact)  
What table metadata says about every row of a table, as a SQL

[io.Stored](io.Stored.md#sverify.io.Stored)  
A node's state as a sink stored it, which a restarted job's first


## Engines and SQL


Run a checked plan on DuckDB, Polars or Spark, or write it as DuckDB, Snowflake or Spark SQL (`Node.to_sql`, `Report.to_sql`; `sverify.engines`). `Dialect`'s SQL-writing methods change as functions land, so they are left out; subclassing it is outside the 1.x promise. So are the members of `Native` and of the `Scan` and `EqualityDelete` it holds, while the native scans move into the engine packages.


[connect()](connect.md#sverify.connect)  
A new, empty connection whose plans run on `engine`.

[engines.run()](engines.run.md#sverify.engines.run)  
Run a plan in Lean's written form on `engine` (default: the

[engines.ENGINES](engines.ENGINES.md#sverify.engines.ENGINES)  
The engines a `Connection` runs plans on: every installed plugin whose

[engines.Connection](engines.Connection.md#sverify.engines.Connection)  
Named Arrow tables, and the engine that runs plans over them.

[engines.Native](engines.Native.md#sverify.engines.Native)  
A table DuckDB reads where it is, with its Arrow `schema`.

[engines.Scan](engines.Scan.md#sverify.engines.Scan)  
The rows of a table at one version, as files to read.

[engines.EqualityDelete](engines.EqualityDelete.md#sverify.engines.EqualityDelete)  
An Iceberg equality delete file: the rows of `applies_to` (data files,

[engines.Dialect](engines.Dialect.md#sverify.engines.Dialect)  
SQL syntax and semantics of one engine.

[engines.UnsupportedError](engines.UnsupportedError.md#sverify.engines.UnsupportedError)  
Sverify refuses the input: the SQL lift or the Ibis producer cannot

[engines.run_sharded()](engines.run_sharded.md#sverify.engines.run_sharded)  
The plan's result on all the data, computed shard by shard on Polars.

[engines.Sharded](engines.Sharded.md#sverify.engines.Sharded)  
`run_sharded(..., tolerance=True)`: the result, and how far its split


## ASOF joins


Align two time series, each left row with the latest right row at or before it.


[asof_join()](asof_join.md#sverify.asof_join)  
Match each left row with the latest right row at or before it.


## Plans


The low-level layer: Substrait plans, Lean's written form of them, the SQL of a plan, and the update plans of incremental maintenance (`sverify.engines.plan`). They take sverify's internal plan, so the module is outside the 1.x promise and may change in a minor release; `Node.to_sql`, `Report.to_sql` and `Report.to_substrait` are the stable way to a plan. An engine's runtime reads the tables a plan names and takes the plan with its own shims (`engine_plan`).


[engines.plan.to_sql()](engines.plan.to_sql.md#sverify.engines.plan.to_sql)  
SQL for a plan in sverify's internal form, with the semantics

[engines.plan.substrait_json()](engines.plan.substrait_json.md#sverify.engines.plan.substrait_json)  
Compile DuckDB's SQL to a Substrait plan with sverify's lift

[engines.plan.written_plan()](engines.plan.written_plan.md#sverify.engines.plan.written_plan)  
The plan as Lean parsed it, written back out from its `Rel`

[engines.plan.asof_joins()](engines.plan.asof_joins.md#sverify.engines.plan.asof_joins)  
The as-of joins of a plan that an engine runs as its own as-of join.

[engines.plan.delta_plans()](engines.plan.delta_plans.md#sverify.engines.plan.delta_plans)  
Ask Lean for the weighted delta plan of a Substrait JSON plan; its

[engines.plan.read_tables()](engines.plan.read_tables.md#sverify.engines.plan.read_tables)  
Named tables a Substrait plan reads, each once, in the plan's order.

[engines.plan.rename_tables()](engines.plan.rename_tables.md#sverify.engines.plan.rename_tables)  
Rename the named tables a plan (parsed, `json.loads`) reads, in place:

[engines.plan.widen_tables()](engines.plan.widen_tables.md#sverify.engines.plan.widen_tables)  
`tables` with each Arrow table read at the width the plan declares: a

[engines.plan.engine_plan()](engines.plan.engine_plan.md#sverify.engines.plan.engine_plan)  
The plan `engine`'s runner runs: `plan_json` with the aggregate shims

[engines.plan.function_names()](engines.plan.function_names.md#sverify.engines.plan.function_names)  
The plan's function anchors and their full names; the first

[engines.plan.objects()](engines.plan.objects.md#sverify.engines.plan.objects)  
The JSON objects of `plan` (protobuf JSON, parsed): with `ordered`, in

[engines.plan.settings_of()](engines.plan.settings_of.md#sverify.engines.plan.settings_of)  
The settings `engine`'s profile assumes, as the checker states them;

[engines.plan.quantile_fraction()](engines.plan.quantile_fraction.md#sverify.engines.plan.quantile_fraction)  
A quantile's fraction `q`, a decimal read exactly, as \`(numerator,

[engines.plan.sum_digits()](engines.plan.sum_digits.md#sverify.engines.plan.sum_digits)  
The type of a decimal `SUM`: ten more digits (`Measure.kind`).

[engines.plan.avg_digits()](engines.plan.avg_digits.md#sverify.engines.plan.avg_digits)  
The type of a decimal `AVG`: four more digits and decimal places

[engines.plan.mod_digits()](engines.plan.mod_digits.md#sverify.engines.plan.mod_digits)  
The type of `a % b` (D62): the larger scale and the fewer integer digits, as the


## Testing


Test transforms and their contracts with pytest (`sverify.testing`). Installing sverify registers a pytest plugin with the fixtures `sv_source` (in-memory sources) and `sv_engine` (a test per installed engine).


[testing.assert_contract()](testing.assert_contract.md#sverify.testing.assert_contract)  
Assert that a node's contract is proved, and that it holds on `data`.

[testing.assert_engines_agree()](testing.assert_engines_agree.md#sverify.testing.assert_engines_agree)  
Assert that every engine gives the same rows for a node on `data`.

[testing.assert_refresh()](testing.assert_refresh.md#sverify.testing.assert_refresh)  
Assert that refreshes on a plugin's engine give the rows of a full recompute.

[testing.assert_store()](testing.assert_store.md#sverify.testing.assert_store)  
Assert that a plugin's store groups, matches and reads rows as sverify's

[testing.cases()](testing.cases.md#sverify.testing.cases)  
A Hypothesis strategy of input tables that meet a node's preconditions.

[testing.source()](testing.source.md#sverify.testing.source)  
An in-memory source (`sverify.io.StaticSource`) holding `rows`.

[testing.installed_engines()](testing.installed_engines.md#sverify.testing.installed_engines)  
The engines of `sverify.engines.ENGINES` that can run here: the

[testing.LeanRaised](testing.LeanRaised.md#sverify.testing.LeanRaised)  
The portable semantics raises on a row of the plan (`Expr.evalP`), where `Rel.eval`


## Command line


The `sverify` command (`sverify.cli`): `check` (with `--diff` and `--fix`) and `refresh` a pipeline's file, `explain` a finding's code, `contract export`, and `manifest` for an engine's plugin, from a shell, a CI job or an agent.


[cli.main()](cli.main.md#sverify.cli.main)  
Run the `sverify` command with `argv` (default: `sys.argv[1:]`) and

[cli.discover()](cli.discover.md#sverify.cli.discover)  
Import the Python file at `path` and prove every contracted

[cli.summary()](cli.summary.md#sverify.cli.summary)  
The plain-language contract of a report, as `check` prints it: its

[cli.Discovery](cli.Discovery.md#sverify.cli.Discovery)  
What `discover` found in a file.

[cli.Checked](cli.Checked.md#sverify.cli.Checked)  
One application of a contracted transform in the file, and its proof.

[cli.ExitCode](cli.ExitCode.md#sverify.cli.ExitCode)  
The exit code of `sverify check`, `refresh` and `explain`, and the

[cli.budget()](cli.budget.md#sverify.cli.budget)  
Bound the block as `sverify check` bounds a call: by a time budget.

[cli.github()](cli.github.md#sverify.cli.github)  
One workflow command per finding: `::error file=…,line=…,title=…::…`,

[cli.sarif()](cli.sarif.md#sverify.cli.sarif)  
A SARIF 2.1.0 log with one run: sverify's rules (its codes, with

[cli.junit()](cli.junit.md#sverify.cli.junit)  
JUnit XML: a suite per key, a case per entry.


## Standards


Contracts in the Open Data Contract Standard (`sverify.odcs`): a node's contract written as ODCS, and ODCS contracts read as conditions.


[odcs.export()](odcs.export.md#sverify.odcs.export)  
The contract of `node` as an ODCS document (`ODCS_VERSION`).

[odcs.write()](odcs.write.md#sverify.odcs.write)  
Write `export(node, **kwargs)` to `path`: JSON for a `.json` file,

[odcs.read()](odcs.read.md#sverify.odcs.read)  
Read an ODCS contract as conditions.

[odcs.ODCSContract](odcs.ODCSContract.md#sverify.odcs.ODCSContract)  
An ODCS contract as `read` gives it.

[odcs.Unread](odcs.Unread.md#sverify.odcs.Unread)  
A rule of an ODCS contract that `read` could not read as a condition.

[odcs.UnreadRuleWarning](odcs.UnreadRuleWarning.md#sverify.odcs.UnreadRuleWarning)  
`read` met rules it cannot read as conditions; `ODCSContract.unread`


## Lineage


OpenLineage run events from `refresh`, and upstream events read back (`sverify.openlineage`).


[openlineage.Lineage](openlineage.Lineage.md#sverify.openlineage.Lineage)  
Where a refresh sends its OpenLineage events: \`node.refresh(lineage=

[openlineage.read()](openlineage.read.md#sverify.openlineage.read)  
Read OpenLineage events: a JSON lines file (one event per line, as

[openlineage.marquez()](openlineage.marquez.md#sverify.openlineage.marquez)  
A dataset as a Marquez server (or another server with Marquez's

[openlineage.Events](openlineage.Events.md#sverify.openlineage.Events)  
OpenLineage events, as `read` gives them.

[openlineage.Upstream](openlineage.Upstream.md#sverify.openlineage.Upstream)  
A dataset as upstream jobs' events describe it (`Events.dataset`).

[openlineage.Assertion](openlineage.Assertion.md#sverify.openlineage.Assertion)  
A check another job ran on a dataset: checked evidence, never proof.

[openlineage.Query](openlineage.Query.md#sverify.openlineage.Query)  
A SQL query a job ran, with the datasets it read (`Events.queries`).

[openlineage.LineageWarning](openlineage.LineageWarning.md#sverify.openlineage.LineageWarning)  
An event could not be sent (the server is down, the file is not


## Plugin API


Engines from outside (`sverify.engines`): a package registers an `EnginePlugin` under the entry-point group `sverify.engines`, and sverify finds its profile, runner, store and dialect there. Outside the 1.x promise; a plugin states the `PLUGIN_API` it is built for. `sverify_duckdb.WeightedSQL`, which a store can build on, is on the page of the package `sverify-duckdb`.


[engines.EnginePlugin](engines.EnginePlugin.md#sverify.engines.EnginePlugin)  
An engine, as sverify needs it: the parts it brings, each optional

[engines.Profile](engines.Profile.md#sverify.engines.Profile)  
How the checker's profile of an engine is reached (Lean's

[engines.Runner](engines.Runner.md#sverify.engines.Runner)  
Runs plans on an engine (`EnginePlugin.runner`). Only `run` is required;

[engines.Store](engines.Store.md#sverify.engines.Store)  
Keeps an incremental pipeline's state on an engine (#1189): the part of

[engines.Setting](engines.Setting.md#sverify.engines.Setting)  
An engine setting a profile assumes, as the checker states it. Before a

[engines.SQLFrontEnd](engines.SQLFrontEnd.md#sverify.engines.SQLFrontEnd)  
The SQL an engine's package reads: the dialect's SQLGlot name and

[engines.Lifted](engines.Lifted.md#sverify.engines.Lifted)  
A query its front-end lifted (`SQLFrontEnd.lift`): its plan and output

[engines.plugins()](engines.plugins.md#sverify.engines.plugins)  
The installed engines, by name, sverify's own among them. An entry

[engines.installed()](engines.installed.md#sverify.engines.installed)  
Register `records` as installed engines until the block ends, as an

[engines.dialect_tables()](engines.dialect_tables.md#sverify.engines.dialect_tables)  
The input tables of a query in `dialect`, unbound, by name. Each value

[engines.PLUGIN_API](engines.PLUGIN_API.md#sverify.engines.PLUGIN_API)  

[engines.PLUGIN_API_OLDEST](engines.PLUGIN_API_OLDEST.md#sverify.engines.PLUGIN_API_OLDEST)  

[engines.Finite](engines.Finite.md#sverify.engines.Finite)  
Which overflows to ±∞ a run checks: all, none, or only an aggregate's.

[engines.parts.probed_footer_type()](engines.parts.probed_footer_type.md#sverify.engines.parts.probed_footer_type)  
The types the Parquet writer facts probe for footer bounds

[engines.parts.holding()](engines.parts.holding.md#sverify.engines.parts.holding)  
A function that runs with a lock held.

[engines.parts.to_schema()](engines.parts.to_schema.md#sverify.engines.parts.to_schema)  
`table` cast to `schema`: every cast of rows to a source's or a view's schema.

[engines.parts.PartsStore](engines.parts.PartsStore.md#sverify.engines.parts.PartsStore)  
A view's state as parts of Parquet files that the engine writes

[engines.parts.PartsRows](engines.parts.PartsRows.md#sverify.engines.parts.PartsRows)  
`Store`'s operations that match whole rows or keys, where the

[engines.parts.Backend](engines.parts.Backend.md#sverify.engines.parts.Backend)  
What an engine supplies. A frame is the engine's lazy table; the

[engines.parts.PartsState](engines.parts.PartsState.md#sverify.engines.parts.PartsState)  
A weighted table held as parts of Parquet files.

[engines.parts.Part](engines.parts.Part.md#sverify.engines.parts.Part)  
A directory of Parquet files, deleted with its last holder in the

[engines.parts.Lazy](engines.parts.Lazy.md#sverify.engines.parts.Lazy)  
A weighted table the engine has not computed yet (a run's result,

[engines.parts.part_files()](engines.parts.part_files.md#sverify.engines.parts.part_files)  
The Parquet files named `<prefix>...` that an engine wrote in `directory`. A write leaves at

[engines.parts.WEIGHT](engines.parts.WEIGHT.md#sverify.engines.parts.WEIGHT)  

[engines.parts.double_of()](engines.parts.double_of.md#sverify.engines.parts.double_of)  
`t` with each FLOAT in it a DOUBLE, at any depth. A cast to a FLOAT rounds without a word:

[engines.parts.misfit()](engines.parts.misfit.md#sverify.engines.parts.misfit)  
What a write says that raises on a value the type of `f` doesn't hold, on every engine.

[engines.parts.fresh()](engines.parts.fresh.md#sverify.engines.parts.fresh)  
`base`, or `base` with a number added: a name for a temporary column that

[engines.parts.MERGE_A](engines.parts.MERGE_A.md#sverify.engines.parts.MERGE_A)  

[engines.parts.MERGE_B](engines.parts.MERGE_B.md#sverify.engines.parts.MERGE_B)  

[engines.plan.MIN_MOD_GUARD](engines.plan.MIN_MOD_GUARD.md#sverify.engines.plan.MIN_MOD_GUARD)  

[engines.plan.RANGE_GUARD](engines.plan.RANGE_GUARD.md#sverify.engines.plan.RANGE_GUARD)  

[engines.plan.DECIMAL_MOD_38](engines.plan.DECIMAL_MOD_38.md#sverify.engines.plan.DECIMAL_MOD_38)  

[engines.plan.stop_message()](engines.plan.stop_message.md#sverify.engines.plan.stop_message)  
What a run says that stops on the check `kind` of `operation`, at a limit of its engine: the

[engines.plan.per_install()](engines.plan.per_install.md#sverify.engines.plan.per_install)  
`functools.lru_cache(maxsize)` for a function that reads an engine's record, its


## Errors


What sverify raises, and when (`sverify.errors`). Every exception is a `SverifyError` with a `code`; every warning a `SverifyWarning`.


[errors.SverifyError](errors.SverifyError.md#sverify.errors.SverifyError)  
The base of every exception sverify raises on purpose: a refusal

[errors.VerificationError](errors.VerificationError.md#sverify.errors.VerificationError)  
A postcondition, or the absence of runtime errors, could not be proved.

[errors.CompositionError](errors.CompositionError.md#sverify.errors.CompositionError)  
A contracted transformation's precondition on an input is not implied

[errors.UnverifiedRunError](errors.UnverifiedRunError.md#sverify.errors.UnverifiedRunError)  
A run or refresh of a plan that is not proved, refused.

[errors.PreconditionError](errors.PreconditionError.md#sverify.errors.PreconditionError)  
Input data violates a precondition.

[errors.PostconditionError](errors.PostconditionError.md#sverify.errors.PostconditionError)  
Output data violates a postcondition (only raised by runtime checks).

[errors.ConditionError](errors.ConditionError.md#sverify.errors.ConditionError)  
Conditions of `requires` or `ensures` that sverify cannot read: a

[errors.ConditionFailure](errors.ConditionFailure.md#sverify.errors.ConditionFailure)  
One condition `verify` cannot read (`ConditionError.failures`), by

[errors.ConditionTypeError](errors.ConditionTypeError.md#sverify.errors.ConditionTypeError)  
A condition over columns whose types do not compare, such as a

[errors.SchemaError](errors.SchemaError.md#sverify.errors.SchemaError)  
A source's new schema cannot be read in the old one, and a node

[errors.AuditError](errors.AuditError.md#sverify.errors.AuditError)  
In audit mode, the change feed, a view or the table metadata disagrees

[errors.RouteError](errors.RouteError.md#sverify.errors.RouteError)  
No route takes the plan to the engine; `route` says why.

[errors.NotIncrementalError](errors.NotIncrementalError.md#sverify.errors.NotIncrementalError)  
The plan is outside the fragment with verified delta rules.

[errors.ConcurrentWriteError](errors.ConcurrentWriteError.md#sverify.errors.ConcurrentWriteError)  
Another writer committed to a sink between the moment this refresh

[errors.SinkKept](errors.SinkKept.md#sverify.errors.SinkKept)  
A refresh would replace a sink that may hold the only copy of its rows,

[errors.UnsupportedError](errors.UnsupportedError.md#sverify.errors.UnsupportedError)  
Sverify refuses the input: the SQL lift or the Ibis producer cannot

[errors.SQLError](errors.SQLError.md#sverify.errors.SQLError)  
A SQL producer refused a query.

[errors.ExportError](errors.ExportError.md#sverify.errors.ExportError)  
The plan has no conforming Substrait form that keeps its proof: the

[errors.MemoryLimitError](errors.MemoryLimitError.md#sverify.errors.MemoryLimitError)  
A step ran out of the memory sverify or the engine allows it (#783):

[errors.NotShardable](errors.NotShardable.md#sverify.errors.NotShardable)  
The plan's result would depend on how the rows are split.

[errors.CheckerVersionError](errors.CheckerVersionError.md#sverify.errors.CheckerVersionError)  
The `substrait-check` binary speaks another protocol than this sverify:

[errors.EngineMissingError](errors.EngineMissingError.md#sverify.errors.EngineMissingError)  
The engine a call needs is an extra that is not installed (ruling 405):

[errors.EngineVersionError](errors.EngineVersionError.md#sverify.errors.EngineVersionError)  
The engine's version is outside its profile's range, the minor

[errors.EngineSettingsError](errors.EngineSettingsError.md#sverify.errors.EngineSettingsError)  
An engine setting a profile's choices depend on differs from the

[errors.PluginConflictError](errors.PluginConflictError.md#sverify.errors.PluginConflictError)  
The installed engine packages disagree: two register one engine or

[errors.SecretError](errors.SecretError.md#sverify.errors.SecretError)  
A secret could not be resolved: its name is not configured, its


## Warnings


What sverify warns about (`sverify.errors`).


[errors.SverifyWarning](errors.SverifyWarning.md#sverify.errors.SverifyWarning)  
The base of every warning sverify issues. In a CI job,

[errors.UnverifiedRunWarning](errors.UnverifiedRunWarning.md#sverify.errors.UnverifiedRunWarning)  
A plan runs unverified, because the caller passed `unverified=True`

[errors.UnprovedWarning](errors.UnprovedWarning.md#sverify.errors.UnprovedWarning)  
A transform with `on_unproved="warn"` is built although its contract

[errors.InferredWarning](errors.InferredWarning.md#sverify.errors.InferredWarning)  
A precondition sverify inferred is assumed (`on_inferred="warn"`), or a

[errors.EngineVersionWarning](errors.EngineVersionWarning.md#sverify.errors.EngineVersionWarning)  
The engine's version is not one its profile's facts were probed at,

[errors.EngineSettingsWarning](errors.EngineSettingsWarning.md#sverify.errors.EngineSettingsWarning)  
An engine setting differs from its profile's, where only behaviour

[errors.EnginePluginWarning](errors.EnginePluginWarning.md#sverify.errors.EnginePluginWarning)  
An entry point of `sverify.engines` did not load.

[errors.SverifyDeprecationWarning](errors.SverifyDeprecationWarning.md#sverify.errors.SverifyDeprecationWarning)  
A deprecated name, parameter or form is used. It keeps working for at
