# Stability in 1.x

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

What a pipeline uses in sverify 1.0 keeps working on every 1.x release. A Python name or command-line form that is to be removed is deprecated first, at least two minor releases and six months before its removal. Sverify makes a pipeline three promises:

- The formats a running pipeline reads don't break.
- A contract proved in 1.x stays proved.
- A name or form of the Python API or a command line is removed only after a deprecation, which warns and comes with a migration note ([Deprecations](#deprecations)).

Each rule names the test that checks it.


# The formats

Jobs and tools read these formats that sverify writes:

| Format | Where it is stored | Version | Schema |
|----|----|----|----|
| The sink's contract record | the key `sverify.contract` in a Delta commit's `commitInfo` and in an Iceberg table's properties, and the snapshot summary keys `sverify.plan`, `sverify.epoch` and `sverify.app`; wherever a [Sink](../reference/io.Sink.md#sverify.io.Sink) of your own stores [Contract.to_json()](../reference/io.Contract.md#sverify.io.Contract.to_json) | [format](../reference/io.Contract.md#sverify.io.Contract.format) 3 in the record | [`sink-contract.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/schemas/sink-contract.schema.json) |
| The Substrait contract metadata | the message `io.sverify.substrait.v1.Contract` in an exported plan's `advanced_extensions`, from [Report.to_substrait](../reference/Report.to_substrait.md#sverify.Report.to_substrait), and [Report.substrait_contract()](../reference/Report.substrait_contract.md#sverify.Report.substrait_contract) | [format](../reference/io.Contract.md#sverify.io.Contract.format) 3 in the manifest | [`substrait_contract.proto`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/substrait_contract.proto) and [`substrait-manifest.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/schemas/substrait-manifest.schema.json) |
| The report's JSON | [Report.to_json()](../reference/Report.to_json.md#sverify.Report.to_json), read back by [Report.from_json()](../reference/Report.from_json.md#sverify.Report.from_json) | [format](../reference/io.Contract.md#sverify.io.Contract.format) 7 in the document | [`report.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/schemas/report.schema.json) |
| The command line's JSON | what `sverify check`, [refresh](../reference/Node.refresh.md#sverify.Node.refresh) and `explain` print with `--format json`, one compact document per line, one line for one target, with each node's report as [Report.to_json()](../reference/Report.to_json.md#sverify.Report.to_json) writes it; the exit codes are part of it | [format](../reference/io.Contract.md#sverify.io.Contract.format) 2 in the document | [`cli.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/schemas/cli.schema.json) |
| The quarantine table | a Delta or Iceberg table next to a node's sink; each write's record in a Delta commit's `commitInfo`, or an Iceberg snapshot's summary, under the key `sverify.quarantine` | [format](../reference/io.Contract.md#sverify.io.Contract.format) 1 in the record | [`quarantine.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/schemas/quarantine.schema.json) |
| The refresh report's JSON | [Refresh.to_json()](../reference/types.Refresh.md#sverify.types.Refresh.to_json) | [format](../reference/io.Contract.md#sverify.io.Contract.format) 2 in the document | [`refresh.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/schemas/refresh.schema.json) |
| The OpenLineage facet | the dataset facet `sverify_contract` of each refreshed node's OpenLineage events (`sverify.openlineage`) | [format](../reference/io.Contract.md#sverify.io.Contract.format) 3 in the facet | [`openlineage-contract-facet.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/schemas/openlineage-contract-facet.schema.json) |

`sverify contract export` writes an ODCS v3.2.0 contract. That contract follows the ODCS schema, which is outside sverify's formats ([outside oracles](#outside-oracles)).

Within 1.x each format follows these rules:

- A format only gains optional keys or fields. A key keeps its name, its type and its meaning, and stays as long as 1.x lasts.
- A reader ignores keys it does not know. A job on an older 1.x release reads what a newer one wrote, and sees the part it knows.
- Every 1.x release reads what every earlier 1.x release wrote, and the records of the releases before 1.0 that the fixtures hold, from 0.4.0 on.
- Each format keeps the version the table gives throughout 1.x. A reader refuses a format newer than it knows, with an error that says to upgrade sverify. The versions, and how 1.0 reached them:
  - 3 for the sink's contract record, which 1.0 renamed twice;
  - 3 for the Substrait metadata, which 1.0 renamed twice;
  - 7 for the report's JSON, which 1.0 renamed, gave a verdict, gave its lenses and facts their 1.0 shape, renamed a route's keys, gave the rewrites their object and marks a postcondition `pass` only where it holds for the verdict;
  - 2 for the command line's JSON and the refresh report, in which 1.0 renamed a write's counts;
  - 3 for the OpenLineage facet, which 1.0 renamed twice;
  - 1 for the quarantine record, which has had one shape since it was added.
- A value from a fixed set, such as the manifest's `class` or a condition's [kind](../reference/types.Issue.md#sverify.types.Issue.kind), may gain new values. A reader that meets one it does not know says so in its error.

For the first three formats, format 1 is the shape before 1.0. Then 1.0 renamed their keys so that each concept has one name: [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics), [lenses](../reference/types.Route.md#sverify.types.Route.lenses) and [node](../reference/types.NodeStatus.md#sverify.types.NodeStatus.node). A reader maps the earlier formats:

- the sink's record of format 1 names the node [view](../reference/engines.parts.PartsState.md#sverify.engines.parts.PartsState.view), and Delta keeps it under the key [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify); a record written before 0.5 has no [format](../reference/io.Contract.md#sverify.io.Contract.format); records of formats 1 and 2 say [profile](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.profile) for [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics);
- the manifest of format 1 says [profile](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.profile), `observation` and `observation_components`, and of format 2 `equivalence` and `equivalence_components` (in an `up_to` entry too), for [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics), [lenses](../reference/types.Route.md#sverify.types.Route.lenses) and `lenses_components`;
- the report's JSON of formats 2 and 3 says `equivalence` (in a route too) for [lenses](../reference/types.Route.md#sverify.types.Route.lenses). It writes each column's [facts](../reference/io.Snapshot.md#sverify.io.Snapshot.facts) as its text alone, with `not_null` listing the columns proved never NULL. It writes a postcondition's [needs](../reference/Report.needs.md#sverify.Report.needs) as their tables and labels. Format 4 writes [facts](../reference/io.Snapshot.md#sverify.io.Snapshot.facts) as objects (text, nullability, bounds) and [needs](../reference/Report.needs.md#sverify.Report.needs) as whole `needed` objects. A route of formats 2 to 4 says [kind](../reference/types.Issue.md#sverify.types.Issue.kind), [reason](../reference/types.Postcondition.md#sverify.types.Postcondition.reason), [facts](../reference/io.Snapshot.md#sverify.io.Snapshot.facts), [version](../reference/types.Reading.md#sverify.types.Reading.version) and `proved_facts` for [taken](../reference/types.Route.md#sverify.types.Route.taken), [why](../reference/types.Route.md#sverify.types.Route.why), [engine_facts](../reference/types.Route.md#sverify.types.Route.engine_facts), [probed_version](../reference/types.Route.md#sverify.types.Route.probed_version) and [theorem_facts](../reference/types.Route.md#sverify.types.Route.theorem_facts), in that order.
- the command line's JSON and the refresh report of format 1 say a write's `inserted` and `deleted` for [inserts](../reference/io.SinkChange.md#sverify.io.SinkChange.inserts) and [deletes](../reference/io.SinkChange.md#sverify.io.SinkChange.deletes).
- a report of format 2 or 3 and a manifest of format 1 or 2 say `"reference"` for the semantics 1.0 calls `"portable"` ([semantics](../reference/io.Stored.md#sverify.io.Stored.semantics), and a route's [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics)), and a reader maps it.

The report's format 6 writes [rewrites](../reference/Report.rewrites.md#sverify.Report.rewrites) as `report.rewrites` gives it, an object of the rules by id, the gate and each run's reason; format 5 wrote the checker's rule sentences, with the gate in a top-level `run_gate`, and a reader maps them.

The report's format 7 writes a postcondition `pass` only where it holds for the verdict. One the checker proves but that rests on what the lenses ignore is `fail`, with rule [lenses](../reference/types.Route.md#sverify.types.Route.lenses) and level [error](../reference/types.Issue.md#sverify.types.Issue.error) (`warning` where the data is checked); format 6 wrote it `pass` with level `note`. [Report.from_json](../reference/Report.from_json.md#sverify.Report.from_json) reads both to the same report ([\#4936](https://github.com/AlexanderNenninger/sverify/issues/4936)).

The OpenLineage facet `sverify_contract` follows the same names: its format 2 says [lenses](../reference/types.Route.md#sverify.types.Route.lenses) where format 1 said `equivalence`, and its format 3 says a route's [taken](../reference/types.Route.md#sverify.types.Route.taken) where format 2 said [kind](../reference/types.Issue.md#sverify.types.Issue.kind).

The report's JSON of format 1 is what sverify 0.6 and 0.7 wrote, and [Report.from_json](../reference/Report.from_json.md#sverify.Report.from_json) refuses it: verify the plan again to get a report of today's format. Format 3 replaced the key [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) with [verdict](../reference/Report.verdict.md#sverify.Report.verdict). The key [verdict](../reference/Report.verdict.md#sverify.Report.verdict) holds [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved), `proved_with_checks` or [unproved](../reference/Report.unproved.md#sverify.Report.unproved). In format 2 the key held the report's first line, which [summary](../reference/cli.summary.md#sverify.cli.summary) holds now. The JSON key [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) stays until 2.0, derived from [verdict](../reference/Report.verdict.md#sverify.Report.verdict). The Python attribute `Report.proved` is gone ([Upgrading](upgrading.md#reportverdict-replaces-reportproved)).

A report's top-level [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) names the version that wrote it, and `checker.sverify` the version that verified the plan. Writing a report again keeps `checker.sverify`; a report written before 0.11 and written again since holds `null` there, since the version that verified it is unknown ([\#4961](https://github.com/AlexanderNenninger/sverify/issues/4961)).

[Report.from_json](../reference/Report.from_json.md#sverify.Report.from_json) reads format 2 as well. In format 2, a report's postconditions, issues and assumptions take the shape of a SARIF 2.1.0 result. `sverify check --format sarif` builds its own results from the command's findings (its codes include [needs](../reference/Report.needs.md#sverify.Report.needs), `transfer` and `timeout`), not from these. Each result has these fields:

- `ruleId`, the code in snake_case (`may_be_false`, `division_by_zero`);
- `level`, SARIF's [error](../reference/types.Issue.md#sverify.types.Issue.error), `warning`, `note` or `none` (an assumption is a `note`);
- [kind](../reference/types.Issue.md#sverify.types.Issue.kind), `pass` or `fail`, and `informational` for an assumption;
- `message.text`;
- sverify's own fields under `properties`.

Each release writes fixtures of the formats it writes into [`python/tests/formats/<version>/`](https://github.com/AlexanderNenninger/sverify/tree/main/python/tests/formats), with `python -m sverify_dev.formats`. [`tests/test_formats.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_formats.py) reads every fixture and checks it against its schema. Then it reads the fixture with the API a job uses:

- a sink resumes from the Delta table and reads its contract;
- `sv.Report.from_substrait` reads each export and proves its contract again;
- [Report.from_json](../reference/Report.from_json.md#sverify.Report.from_json) reads each report back; a report of an older format is read as the newest one and writes that format.

The release on PyPI wrote the fixtures of 0.4.0.


## The Substrait contract message

The protobuf message follows [protobuf's rules for updating a message](https://protobuf.dev/programming-guides/proto3/#updating), which keep old readers and old data working:

- The package `io.sverify.substrait.v1` and the type URL `type.googleapis.com/io.sverify.substrait.v1.Contract` stay. A message that breaks these rules goes in a new package, `v2`, in sverify 2.0.
- A field keeps its number and its type. A new field takes a new number. A field no longer written is marked `reserved`, by number and name, so that neither is used again.
- The manifest, a `google.protobuf.Struct`, follows the rules of the JSON formats above. Its keys are in [the guide](../examples/how-to-export.md#exporting-to-substrait).
- `sv.Report.from_substrait` reads every earlier 1.x export and proves its contract again. For an export of a proved plan, the report is proved. It proves each postcondition over the exported plan, shims included (#1484). Some exports have a postcondition whose plan reads another relation, such as one written before \#1484 from a transformation that ends in a join's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select). `sv.Report.from_substrait` refuses such an export, with an error that says to verify and export again.

The exported plan is Substrait, at the version the export names: 0.106.0 today. The plan names it in [version](../reference/types.Reading.md#sverify.types.Reading.version), and the manifest in `substrait`. A minor release may move to a newer Substrait version, and its changelog says so.

`sv.Report.from_substrait` reads an export whose Substrait revision is one sverify has written in a format it reads, 0.106.0 today, and a release that moves to a newer revision keeps reading the old one. The plan's [version](../reference/types.Reading.md#sverify.types.Reading.version) and the manifest's `substrait` must name the same revision. Another revision is treated as a newer format: an error that says to upgrade. The manifest's [format](../reference/io.Contract.md#sverify.io.Contract.format) is a whole number of 1 or more. A lens value or component that this version does not know is an error that names it, and a component the manifest leaves out keeps its default.


# Proofs

A contract proved in 1.x stays proved in every later 1.x release: the same transformation, [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), `ensures` and [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics) give a proved report.

The exception is a soundness fix. A proof may turn out to rest on a mistake, such as a Lean model of an engine that differs from the engine, a shim that does not hold, or a misread SQL construct. The fix may then refuse a contract that was proved. Each such fix comes with:

- a changelog entry that names what is refused, why, and what to write instead;
- an engine fact under [`engines/<engine>/facts/`](https://github.com/AlexanderNenninger/sverify/tree/main/engines) or an upstream record under [`docs/upstream/bugs/`](https://github.com/AlexanderNenninger/sverify/tree/main/docs/upstream), with the evidence.

Tightening the portable semantics waits for 2.0. A tightening is a change to [the portable semantics](portable-semantics.md) that refuses a proof the current portable semantics allows, such as making it raise where it returns a value. Engine profiles follow their engine's facts, and a fact that changes a profile is a soundness fix.

The golden tests and the [catalogue](https://github.com/AlexanderNenninger/sverify/blob/main/catalogue/INDEX.md)'s expected results pin what is proved, so a change to a proof shows in a pull request's diff. The expected results are in `catalogue/status.json`, which `tests/test_catalogue.py` checks.

Sverify made these changes to the portable semantics before 1.0, so that 1.0 starts from the tighter semantics:

- [Correctly rounded float aggregates](portable-semantics.md#aggregates-of-doubles): a `SUM`, `AVG` or statistical aggregate of doubles is the correctly rounded value of the exact sum or moments. A postcondition at a rounding boundary can move by one ulp, which `sv.approx` absorbs.


# The Python API

The public API is the names in the `__all__` of nine modules:

- [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify)
- `sverify.io`
- `sverify.engines`
- `sverify.types`
- `sverify.testing`
- `sverify.errors`
- `sverify.cli`
- `sverify.odcs`
- `sverify.openlineage`

It also holds the members without a leading underscore of the classes among them. Every type a public name returns, holds or takes is public too, so `sverify.types` names the types a report and a refresh hold. The [API reference](../index.md) documents each public name. `tests/test_public_api.py` holds the portable semantics, the `__all__`s and that closure equal. `sv.connect()` returns a [sverify.engines.Connection](../reference/engines.Connection.md#sverify.engines.Connection), public there.

Two words have one meaning each in the Python API. "Verify" proves (`sv.verify`, [ContractedTransform.verify](../reference/ContractedTransform.md#sverify.ContractedTransform.verify)), and "check" reads data (`check_requires`, [Report.check_inputs](../reference/Report.check_inputs.md#sverify.Report.check_inputs), `proved_with_checks`). The commands named `check` (`sverify check`, `sverify-dbt check`) verify a project. A [reason](../reference/types.Postcondition.md#sverify.types.Postcondition.reason) is a code and [why](../reference/types.Route.md#sverify.types.Route.why) is words, in the Python API and in the JSON sverify writes per run ([Postcondition.reason](../reference/types.Postcondition.md#sverify.types.Postcondition.reason) and [Postcondition.why](../reference/types.Postcondition.md#sverify.types.Postcondition.why), [Route.why](../reference/types.Route.md#sverify.types.Route.why)). A stored table's columns and record keys keep their names (the quarantine table's `_reason`).

A check on data of a table of `sv.connect()` runs the plan the checker wrote for the condition. A check through Ibis, on a table of the caller's own Ibis backend, reads the condition as that backend does. Which rows it flags where backends differ is outside the 1.x promise (F219).

Every other module is internal, whether or not its name starts with an underscore. So are the maintainer tooling `sverify_dev` and the printed text of a report (`str(report)`). Tools read the report through its attributes or its JSON.

Some parts are documented but outside the promise, and may change in a minor release. Five of them are in `sverify.engines`:

- the plan layer, the module `sverify.engines.plan`, which takes sverify's internal plan;
- the parts store an engine's own store builds on, `sverify.engines.parts`;
- [Dialect](../reference/sql.Dialect.md#sverify.sql.Dialect)'s SQL-writing methods and subclasses of it;
- the members of [Native](../reference/engines.Native.md#sverify.engines.Native), [Scan](../reference/engines.Scan.md#sverify.engines.Scan) and [EqualityDelete](../reference/engines.EqualityDelete.md#sverify.engines.EqualityDelete), while the native scans move into the engine packages;
- the plugin types: [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin), its parts [Profile](../reference/engines.Profile.md#sverify.engines.Profile), [SQLFrontEnd](../reference/engines.SQLFrontEnd.md#sverify.engines.SQLFrontEnd), [Runner](../reference/engines.Runner.md#sverify.engines.Runner) and [Store](../reference/engines.Store.md#sverify.engines.Store), their [Setting](../reference/engines.Setting.md#sverify.engines.Setting), [Lifted](../reference/engines.Lifted.md#sverify.engines.Lifted) and [Finite](../reference/engines.Finite.md#sverify.engines.Finite), and [PLUGIN_API](../reference/engines.PLUGIN_API.md#sverify.engines.PLUGIN_API) and [PLUGIN_API_OLDEST](../reference/engines.PLUGIN_API_OLDEST.md#sverify.engines.PLUGIN_API_OLDEST); and [plugins](../reference/engines.plugins.md#sverify.engines.plugins), [installed](../reference/engines.installed.md#sverify.engines.installed) and [dialect_tables](../reference/engines.dialect_tables.md#sverify.engines.dialect_tables), which read them. They follow the rule of the engine extension point below.

[run](../reference/Report.run.md#sverify.Report.run) and [run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) take a plan as a value a node or report holds (`node.internal_plan`), and that plan's content is outside the promise. [Node.to_sql](../reference/Node.to_sql.md#sverify.Node.to_sql), [Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql) and [Report.to_substrait](../reference/Report.to_substrait.md#sverify.Report.to_substrait) are the stable way to a plan's SQL and Substrait. The pytest plugin (`sverify.pytest_plugin`: the fixtures `sv_engine` and `sv_source`, the flag `--sv-engines`) is documented and outside the promise as well.

The engine extension point is documented and follows a rule of its own: a minor release may change it after one minor release of notice. It has two parts:

- the entry-point group `sverify.engines`, and [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin) and its parts: [Profile](../reference/engines.Profile.md#sverify.engines.Profile), [SQLFrontEnd](../reference/engines.SQLFrontEnd.md#sverify.engines.SQLFrontEnd) (the SQL a plugin reads, which `sverify-snowflake` builds on out of tree), [Runner](../reference/engines.Runner.md#sverify.engines.Runner) and [Store](../reference/engines.Store.md#sverify.engines.Store), all imported from `sverify.engines`, with `sverify_duckdb.WeightedSQL`, which implements the operations of a [Store](../reference/engines.Store.md#sverify.engines.Store) that group rows;
- the engine's [manifest](../design/engine-profiles.md#an-engines-manifest), a file of one schema, which the package's profile names. An engine from outside reaches the checker through it alone.

Some fields of the manifest and of the plugin record take one of a fixed list of values. Sverify refuses any other value. For one in a manifest, the error names the field, and not yet the value ([\#7074](https://github.com/AlexanderNenninger/sverify/issues/7074)):

- in the manifest, a setting's [action](../reference/engines.Setting.md#sverify.engines.Setting.action) (`refuse`, `warn`), a row's evidence ([proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved), `tested`, `probed`, `none`), a shim's cost (`argument`, `expression`, `sort`), the clock (`perStatement`, [refused](../reference/types.Route.md#sverify.types.Route.refused)), and the names of the functions, guards, options, behaviours and lenses;
- in the plugin record, the window frames of [EnginePlugin.refuses](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.refuses) (`ROWS`, `RANGE`, `ROWS offset`, `RANGE offset`).

Adding a value to a list follows the same rule as changing a field: one minor release of notice. A manifest whose theorems rest on an axiom outside the [trusted base](../design/trusted-base.md) loads, and its proofs count as tests.

The proposer extension point, `sverify.proposers`, is documented and outside the promise as well ([\#2245](https://github.com/AlexanderNenninger/sverify/issues/2245), ruling 428): the entry-point group `sverify.proposers`, `Proposer`, `Obligation`, `Proposal`, `Confirmation`, `Script` and `Step`, the checker's `--confirm`, and the record of proposals on a report: `Report.rewrites.proposals` and the report JSON's `rewrites.proposals`.

A plugin states the [PLUGIN_API](../reference/engines.PLUGIN_API.md#sverify.engines.PLUGIN_API) it was built for ([EnginePlugin.built_for](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.built_for)), and sverify loads it where that lies between [PLUGIN_API_OLDEST](../reference/engines.PLUGIN_API_OLDEST.md#sverify.engines.PLUGIN_API_OLDEST) and [PLUGIN_API](../reference/engines.PLUGIN_API.md#sverify.engines.PLUGIN_API); an engine package also pins the sverify version it was built for. What [PLUGIN_API](../reference/engines.PLUGIN_API.md#sverify.engines.PLUGIN_API) versions, [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin), [Runner](../reference/engines.Runner.md#sverify.engines.Runner), [Store](../reference/engines.Store.md#sverify.engines.Store), their parts and `WeightedSQL`, gets one minor release of notice: a member that is to be removed or to change incompatibly is deprecated in one minor release, and the next one changes it, bumps [PLUGIN_API](../reference/engines.PLUGIN_API.md#sverify.engines.PLUGIN_API) and raises [PLUGIN_API_OLDEST](../reference/engines.PLUGIN_API_OLDEST.md#sverify.engines.PLUGIN_API_OLDEST) past the revisions that relied on it. The release that deprecates it supports both forms. A new optional member needs neither notice nor a bump; a new member every plugin must provide is an incompatible change. The toolkits beside it (`sverify.engines.plan`, `sverify.engines.parts`, `sverify.sql_lift`, [Dialect](../reference/sql.Dialect.md#sverify.sql.Dialect)'s methods) stay outside the promise. Custom sources and sinks are the stable extension points.

[sverify.testing.assert_store](../reference/testing.assert_store.md#sverify.testing.assert_store) and [sverify.testing.assert_refresh](../reference/testing.assert_refresh.md#sverify.testing.assert_refresh) keep their names and their parameters through 1.x, but what they check follows [Store](../reference/engines.Store.md#sverify.engines.Store): a release that checks another operation, pipeline or row can fail a store that passed before.

The checker, `substrait-check`, ships in the wheel as part of the package. Its flags and its JSON protocol belong to one release of sverify. For a binary of another release, the whole promise is [CheckerVersionError](../reference/errors.CheckerVersionError.md#sverify.errors.CheckerVersionError).

The engines in the promise are those [Engines](#engines) lists.

[Deprecations](#deprecations) says how a public name is removed.

The 1.x promise covers sverify-dbt's command line, exit codes and JSON, which are sverify's own ([the package's README](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/README.md)). Sverify-dbt reads dbt-duckdb projects, and the other adapters are outside the 1.x promise. Its Python names are documented and outside the promise.


# Deprecations

A 1.x release adds to the public API. It may add a name, an optional parameter whose default keeps today's behaviour, a command-line flag or an optional key in a format. A release removes or renames a name, a parameter or a flag, changes a default, changes what a value means, or refuses an input it read before, only through a deprecation.

The rules cover:

- the Python API, as the section [The Python API](#the-python-api) defines it;
- the command lines of [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) and `sverify-dbt`: their commands, flags, exit codes and JSON. An exit code keeps its meaning throughout 1.x;
- the meaning of the SQL sverify writes. The SQL a release writes for a verified plan computes that plan's result on the engines in [the promise](#engines). Its text may differ from one release to the next.

The engine extension point gets one minor release of notice ([The Python API](#the-python-api)). [The formats](#the-formats) keep their own rule: a key keeps its name, its type and its meaning as long as 1.x lasts, since a stored record outlives the release that wrote it.


## Deprecating a form

From the release that deprecates a name or form:

- it keeps working as before;
- using it warns and names the replacement: a [sverify.errors.SverifyDeprecationWarning](../reference/errors.SverifyDeprecationWarning.md#sverify.errors.SverifyDeprecationWarning) in Python, one line on standard error from a command line;
- the changelog lists it under "Deprecated", and [Upgrading](upgrading.md) gives its migration note with an example;
- a test uses the old form and asserts that it warns and still works.

[SverifyDeprecationWarning](../reference/errors.SverifyDeprecationWarning.md#sverify.errors.SverifyDeprecationWarning) is a `DeprecationWarning`. Python shows one in tests and in code run as `__main__`, and hides it from a library call in a scheduled job. It is a [SverifyWarning](../reference/errors.SverifyWarning.md#sverify.errors.SverifyWarning) too, so pytest's `-W error::sverify.errors.SverifyWarning` fails a test run on it.


## Removing a deprecated form

A deprecated form keeps working for at least two minor releases and six months. The earliest release that may remove it is the second minor release after the one that deprecated it, and only if it comes at least six months after that release: a form deprecated in 1.3 may be removed in 1.5. The warning names that release. In the release that removes it:

- a call or command that uses the old form raises, and the error names the replacement;
- a test uses the old form and asserts that it raises;
- the changelog lists it under "Removed", with the release that deprecated it and the migration note.

A 1.x release changes behaviour without a deprecation in two cases, each listed first in its section of [the changelog](https://github.com/AlexanderNenninger/sverify/blob/main/docs/CHANGELOG.md): a soundness fix, as [Proofs](#proofs) describes, and a security fix.


# Engines

Sverify states here, and only here, which engines it supports. The portable semantics is the portable profile, written in Lean ([portable semantics](portable-semantics.md)). It is one of the profiles that narrow the core ([core, profiles and engines](../design/core-and-profiles.md)). An engine runs a plan by a route that the checker justifies against that engine ([routes, classes and profiles](../examples/how-to-engines-and-sql.md#routes-classes-and-profiles)).

| Engine | Runs plans | Writes its SQL | Profile (`semantics=`) | Run proved sound | In the 1.x promise | Installed by |
|----|----|----|----|----|----|----|
| DuckDB 2.0 | `engine="duckdb"` | `dialect="duckdb"` | `"duckdb"` | for plans proved never to raise | yes | `sverify[duckdb]` |
| Polars 2.2, streaming | `engine="polars"` |  | `"polars"` | for plans without guards | yes | `sverify[polars]` |
| Spark 4.3 | `engine="spark"`, or a Spark session | `dialect="spark"` | `"spark"` | for plans without guards | yes | `sverify[spark]` |
| Snowflake | in your account, from the written SQL | `dialect="snowflake"` | `"snowflake"`, with the package's manifest |  | the written SQL | `sverify[snowflake]` |

`semantics="portable"`, the default, verifies under the portable profile. Each engine is fixed to the one minor version its facts probe ([D70](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d70-engine-versions-probed-in-range-out-of-range)), and the [realizability table](../ledgers/realizability.md) names the patch release.

[Engine profiles](../design/engine-profiles.md#engines) names the theorems behind the "Run proved sound" column. Its two conditions come from the same check: a plan with no guards meets both. The theorems cover the lowered expressions. The writer that turns them into SQL or Polars calls is tested ([what a proved engine run covers](../design/trusted-base.md#what-a-proved-engine-run-covers)).

[sverify.engines.ENGINES](../reference/engines.ENGINES.md#sverify.engines.ENGINES) names the engines in the promise that run plans on a [Connection](../reference/engines.Connection.md#sverify.engines.Connection)'s tables. The [realizability table](../ledgers/realizability.md) gives, for each engine, the versions its profile describes, the class of every option and its shims.

Some functions only DuckDB runs so far. The other engines refuse them, as each engine's profile lists them (`functions` in the checker's `--options`, read by [`_support.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/_support.py)). The refusal names the reason or points to [the open coverage issues](https://github.com/AlexanderNenninger/sverify/issues?q=is%3Aopen+label%3Acoverage).

DuckDB, Polars and Spark are the engines of 1.0. Snowflake runs the SQL sverify writes; its package (`engines/snowflake/`) brings the writer, the profile and the runner. Its SQL as input comes after 1.0 ([\#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). The Fabric Warehouse (`engines/fabric/`, [\#3016](https://github.com/AlexanderNenninger/sverify/issues/3016)) is outside the 1.x promise: its T-SQL input is unreleased and it has no profile. The `all` extra installs every engine in the promise. Where tests compare against an engine, DuckDB is the default oracle, and Lean's model stays the portable semantics.


## What inputs and runs rest on

Sverify's inputs rest on the same evidence whichever engine runs the plan:

- Ibis expressions: the producer that turns them into a plan is trusted and tested; Ibis's own backend tests replay through it ([\#860](https://github.com/AlexanderNenninger/sverify/issues/860)).
- DuckDB's SQL: each function of the generated lift table is proved to mean what DuckDB computes (`liftReference_refines_duckdb`, [the proof map](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md)); rules written by hand in Python, such as the casts and nested values, are tested only. SQLGlot's parse and the lift's walk are tested by DuckDB's sqllogictests.
- Spark's SQL: each function of its generated lift table is proved the same way (`liftSparkReference_refines_spark`), and Spark's golden files test the rest ([\#2615](https://github.com/AlexanderNenninger/sverify/issues/2615)).
- Snowflake's SQL and T-SQL as input are outside the 1.x promise.
- Substrait: [Report.from_substrait](../reference/Report.from_substrait.md#sverify.Report.from_substrait) reads the plans [to_substrait](../reference/Node.to_substrait.md#sverify.Node.to_substrait) exports and proves them again with the checker. A plan from another producer is out of scope.

The verdict itself is engine-independent. A theorem proves a report's postconditions from the plan the checker read ([the theorems and what each rests on](../design/trusted-base.md#kernel-checked)). A run on an engine then rests on these parts:

| Part of a run | DuckDB | Polars | Spark |
|----|----|----|----|
| The lowered expressions | proved for plans proved never to raise ([conditions](../design/trusted-base.md#kernel-checked)) | proved for plans without guards ([conditions](../design/trusted-base.md#kernel-checked)) | proved for plans without guards ([conditions](../design/trusted-base.md#kernel-checked)) |
| The engine computes its model ([trusted](../design/trusted-base.md#trusted)) | tested by DuckDB's facts and replays | tested by Polars's | tested by Spark's |
| The tolerance for doubles (ε) | tested ([\#929](https://github.com/AlexanderNenninger/sverify/issues/929)) | tested (#929) | tested (#929) |
| The writer (joins, windows, row numbers) | tested | tested, and Polars's unit tests replay | tested, and Spark runs the plans of its golden files ([\#2615](https://github.com/AlexanderNenninger/sverify/issues/2615)) |
| The refresh protocol of the Delta and Iceberg sinks | the protocol's model proved safe for a durable source; the sinks' code that follows it tested; delta-rs, pyiceberg and DuckDB read the tables ([\#861](https://github.com/AlexanderNenninger/sverify/issues/861)) | the same as DuckDB | the same as DuckDB; Spark's readers are out of scope ([\#2140](https://github.com/AlexanderNenninger/sverify/issues/2140)) |
| Incremental maintenance | proved for selection, projection, inner join and union, and for aggregates by touched-group recompute ([the theorems](../design/trusted-base.md#kernel-checked)); Python builds its three plans, which tests check and no proof ties to the statement ([\#2531](https://github.com/AlexanderNenninger/sverify/issues/2531)) | the same | the same |
| sverify-dbt | tested on dbt's test projects ([\#859](https://github.com/AlexanderNenninger/sverify/issues/859)) | out of scope | out of scope |

[What a result rests on](../design/trusted-base.md) lists each trusted part. [The proof map](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md) lists each theorem.


# Outside oracles

Each surface the 1.x promise covers has a check written by someone other than sverify, or the table says that sverify's own schema is the only one. A proof that contradicts an outside source is a soundness bug ([\#867](https://github.com/AlexanderNenninger/sverify/issues/867)).

| Surface | Outside oracle | Where it runs |
|----|----|----|
| The sink's contract record | The tables that contain it are read by delta-rs, pyiceberg and DuckDB's `delta` and `iceberg` extensions, after the sink's merges, compaction and vacuum, and the Delta source reads every version of the Delta Acceptance Testing suite ([\#861](https://github.com/AlexanderNenninger/sverify/issues/861)). The record's JSON has only `sink-contract.schema.json`: sverify's own schema is the oracle. Spark's readers are left out ([\#2140](https://github.com/AlexanderNenninger/sverify/issues/2140)). | `tests/test_io_sink_readers.py`, `tests/test_delta_dat.py`, `tests/test_formats.py` |
| The Substrait contract metadata | Every plan [to_substrait](../reference/Node.to_substrait.md#sverify.Node.to_substrait) exports is validated by `substrait-validator`, pinned at a commit, and its outcomes are a ledger ([\#862](https://github.com/AlexanderNenninger/sverify/issues/862)). The manifest and the protobuf message have only sverify's schemas: sverify's own schema is the oracle. | the [evidence](../reference/types.Route.md#sverify.types.Route.evidence) job of CI, `python/tests/substrait_validator.json`, `tests/test_formats.py` |
| The report's JSON | A report's postconditions have the shape of a SARIF 2.1.0 result, which `sverify check --format sarif` wraps and the published schema validates (the row below). The rest of the document has only `report.schema.json`: sverify's own schema is the oracle. | `tests/test_cli.py` |
| The command line's JSON | `--format sarif` is validated against the SARIF 2.1.0 schema, vendored at `tests/standards/` ([\#863](https://github.com/AlexanderNenninger/sverify/issues/863), [\#793](https://github.com/AlexanderNenninger/sverify/issues/793)). `--format json` and the exit codes have only `cli.schema.json`: sverify's own schema is the oracle. | `tests/test_cli.py`, `tests/test_cli_sql.py` |
| The quarantine table | The table is read by delta-rs, pyiceberg and DuckDB's `delta_scan` and `iceberg_scan`, also after maintenance ([\#2423](https://github.com/AlexanderNenninger/sverify/issues/2423)). The record has only `quarantine.schema.json`: sverify's own schema is the oracle. | `tests/test_io_sink_readers.py`, `tests/test_formats.py` |
| The refresh report's JSON | `refresh.schema.json` only: sverify's own schema is the oracle. No outside standard describes a refresh. | `tests/test_formats.py` |
| The OpenLineage facet | The events validate against the OpenLineage 1.55.0 schemas, and Marquez, a consumer written by others, reads a refresh's events ([\#865](https://github.com/AlexanderNenninger/sverify/issues/865)). | `tests/test_openlineage.py`, the [marquez](../reference/openlineage.marquez.md#sverify.openlineage.marquez) job of CI |
| The ODCS contracts (`sverify.odcs`) | The ODCS v3.2.0 JSON Schema, and the standard's published examples read through `sverify.odcs` ([\#864](https://github.com/AlexanderNenninger/sverify/issues/864)). | `tests/test_odcs.py`, `sverify_dev.odcs_examples` |
| The Python API | The API has no outside test of its names: `tests/test_public_api.py` holds them, and sverify's own tests are the oracle. The programs written against it do have one. Ibis's own backend tests replay through the Ibis frontend ([\#860](https://github.com/AlexanderNenninger/sverify/issues/860)), and dbt's test projects through sverify-dbt ([\#859](https://github.com/AlexanderNenninger/sverify/issues/859)). | the [evidence](../reference/types.Route.md#sverify.types.Route.evidence) and `dbt` jobs of CI |
| DuckDB's SQL through the lift | DuckDB's sqllogictests replay through the lift, and DuckDB runs each plan sverify writes for them ([the summary](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/README.md)). | the `duckdb-replay` jobs of CI |
| Polars's translation | Polars's own unit tests replay through the translation, a ledger per module ([the summary](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/README.md#polarss-own-tests)). | the `polars-replay` job of CI |
| Spark's SQL through the lift | Spark's own SQL tests replay through the lift: each query of their golden files at the pinned Spark release is lifted, its model result compared with the golden output, and, for each agreement, the plan sverify lowers is run on Spark ([\#2615](https://github.com/AlexanderNenninger/sverify/issues/2615)). A ledger per file records each outcome, and each refusal names the issue it waits on; the lift reads a small share of the queries so far ([the summary](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/README.md#sparks-tests)). | the [evidence](../reference/types.Route.md#sverify.types.Route.evidence) job and `test (spark 3/3)` of CI, [`engines/spark/replay/`](https://github.com/AlexanderNenninger/sverify/tree/main/engines/spark/replay) |
| Snowflake's SQL through the lift | None in 1.0: its replay comes after 1.0, out of tree ([\#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). |  |
| The engines' behaviour | Each profile rests on engine facts with their evidence: DuckDB's, Polars's and Spark's own tests, fuzzing against the engines and the Snowflake recordings. | [`engines/<engine>/facts/`](https://github.com/AlexanderNenninger/sverify/tree/main/engines) |


# Releases

Each release is checked against these rules. The check reads the format fixtures, the "Deprecated" and "Removed" sections with their migration notes, and the facts or upstream records of each soundness fix.

[Upgrading](upgrading.md) gives each release's breaking changes from 0.9.0 on, and each deprecation from 1.0 on, with their migration notes and examples. It names the fact or upstream record behind each of the release's soundness fixes.


# Status

Sverify is a working prototype of a pipeline tool: it proves contracts and runs the checked plan. Production shouldn't depend on it yet, as the API will change (sometimes drastically) between minor releases. A name that is removed has no alias in that release. [The changelog](https://github.com/AlexanderNenninger/sverify/blob/main/docs/CHANGELOG.md) lists each move and what replaces it ([\#1288](https://github.com/AlexanderNenninger/sverify/issues/1288)). Until 1.0 a name may be removed without notice. [Deprecations](#deprecations) applies from 1.0 on. Sverify describes each engine as observed at pinned versions, without certifying or ranking it. It isn't affiliated with any engine's project or vendor.
