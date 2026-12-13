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
main .ledger-meta {
  font-style: italic; font-size: 0.9em; color: var(--bs-secondary-color, #6c757d);
}
main .ledger-meta p { margin-bottom: 0.75rem; }
</style>

A pipeline that runs sverify 1.0 keeps running on every 1.x release. Sverify keeps three promises to it: the formats a running pipeline reads don't break, a contract proved in 1.x stays proved, and a break of the Python API is loud and comes with a migration note. Each rule below names the test that holds sverify to it.


# The formats

Jobs and tools read these formats that sverify writes:

| Format | Where it lives | Version | Schema |
|----|----|----|----|
| The sink's contract record | the key `sverify.contract` in a Delta commit's `commitInfo` and in an Iceberg table's properties, and the snapshot summary keys `sverify.plan`, `sverify.epoch` and `sverify.app`; wherever a [Sink](../reference/io.Sink.md#sverify.io.Sink) of your own stores [Contract.to_json()](../reference/io.Contract.md#sverify.io.Contract.to_json) | [format](../reference/io.Contract.md#sverify.io.Contract.format) 3 in the record | [`sink-contract.schema.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/src/sverify/schemas/sink-contract.schema.json) |
| The Substrait contract metadata | the message `io.sverify.substrait.v1.Contract` in an exported plan's `advanced_extensions`, from [Report.to_substrait](../reference/Report.to_substrait.md#sverify.Report.to_substrait), and [Report.substrait_contract()](../reference/Report.substrait_contract.md#sverify.Report.substrait_contract) | [format](../reference/io.Contract.md#sverify.io.Contract.format) 3 in the manifest | [`substrait_contract.proto`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/src/sverify/substrait_contract.proto) and [`substrait-manifest.schema.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/src/sverify/schemas/substrait-manifest.schema.json) |
| The report's JSON | [Report.to_json()](../reference/Report.to_json.md#sverify.Report.to_json), read back by [Report.from_json()](../reference/Report.from_json.md#sverify.Report.from_json) | [format](../reference/io.Contract.md#sverify.io.Contract.format) 5 in the document | [`report.schema.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/src/sverify/schemas/report.schema.json) |
| The command line's JSON | what `sverify check`, [refresh](../reference/Node.refresh.md#sverify.Node.refresh) and `explain` print with `--format json`, with each node's report as [Report.to_json()](../reference/Report.to_json.md#sverify.Report.to_json) writes it; the exit codes are part of it | [format](../reference/io.Contract.md#sverify.io.Contract.format) 2 in the document | [`cli.schema.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/src/sverify/schemas/cli.schema.json) |
| The quarantine table | a Delta or Iceberg table next to a node's sink; each write's record in a Delta commit's `commitInfo`, or an Iceberg snapshot's summary, under the key `sverify.quarantine` | [format](../reference/io.Contract.md#sverify.io.Contract.format) 1 in the record | [`quarantine.schema.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/src/sverify/schemas/quarantine.schema.json) |
| The refresh report's JSON | [Refresh.to_json()](../reference/types.Refresh.md#sverify.types.Refresh.to_json) | [format](../reference/io.Contract.md#sverify.io.Contract.format) 2 in the document | [`refresh.schema.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/src/sverify/schemas/refresh.schema.json) |
| The OpenLineage facet | the dataset facet `sverify_contract` of each refreshed node's OpenLineage events (`sverify.openlineage`) | [format](../reference/io.Contract.md#sverify.io.Contract.format) 3 in the facet | [`openlineage-contract-facet.schema.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/src/sverify/schemas/openlineage-contract-facet.schema.json) |

Within 1.x each format follows these rules:

- A format only gains optional keys or fields. A key keeps its name, its type and its meaning, and stays as long as 1.x lasts.
- A reader ignores keys it does not know. A job on an older 1.x release reads what a newer one wrote, and sees what it knows of it.
- Every 1.x release reads what every earlier 1.x release wrote, and the records of the releases before 1.0 that the fixtures hold, from 0.4.0 on.
- Each format keeps the version the table gives throughout 1.x: 3 for the sink's contract record, which 1.0 renamed twice; 3 for the Substrait metadata, which 1.0 renamed twice; 5 for the report's JSON, which 1.0 renamed, gave a verdict, gave its lenses and facts their 1.0 shape, and then renamed a route's keys; 2 for the command line's JSON and the refresh report, which 1.0 renamed a write's counts in; 3 for the OpenLineage facet, which 1.0 renamed twice; and 1 for the quarantine record, which has had one shape since it was added. A reader refuses a format newer than it knows, with an error that says to upgrade sverify.
- A value from a fixed set, such as the manifest's `class` or a condition's [kind](../reference/types.Issue.md#sverify.types.Issue.kind), may gain new values. A reader that meets one it does not know says so in its error.

For the first three, format 1 is the shape before 1.0, and 1.0 renamed their keys so that each concept has one name: [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics), [lenses](../reference/types.Route.md#sverify.types.Route.lenses) and [node](../reference/types.NodeStatus.md#sverify.types.NodeStatus.node). A reader maps the earlier formats:

- the sink's record of format 1 names the node `view`, and Delta keeps it under the key [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify); a record written before 0.5 has no [format](../reference/io.Contract.md#sverify.io.Contract.format); records of formats 1 and 2 say [profile](../reference/types.Route.md#sverify.types.Route.profile) for [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics);
- the manifest of format 1 says [profile](../reference/types.Route.md#sverify.types.Route.profile), `observation` and `observation_components`, and of format 2 `equivalence` and `equivalence_components` (in an `up_to` entry too), for [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics), [lenses](../reference/types.Route.md#sverify.types.Route.lenses) and `lenses_components`;
- the report's JSON of formats 2 and 3 says `equivalence` (in a route too) for [lenses](../reference/types.Route.md#sverify.types.Route.lenses), writes each column's [facts](../reference/io.Snapshot.md#sverify.io.Snapshot.facts) as its text alone, with `not_null` listing the columns proved never NULL, and a postcondition's [needs](../reference/Report.needs.md#sverify.Report.needs) as their tables and labels; format 4 writes [facts](../reference/io.Snapshot.md#sverify.io.Snapshot.facts) as objects (text, nullability, bounds) and [needs](../reference/Report.needs.md#sverify.Report.needs) as whole `needed` objects. A route of formats 2 to 4 says [kind](../reference/types.Issue.md#sverify.types.Issue.kind), [reason](../reference/types.Postcondition.md#sverify.types.Postcondition.reason), [facts](../reference/io.Snapshot.md#sverify.io.Snapshot.facts), `version` and `proved_facts` for [taken](../reference/types.Route.md#sverify.types.Route.taken), [why](../reference/types.Route.md#sverify.types.Route.why), [engine_facts](../reference/types.Route.md#sverify.types.Route.engine_facts), [probed_version](../reference/types.Route.md#sverify.types.Route.probed_version) and [theorem_facts](../reference/types.Route.md#sverify.types.Route.theorem_facts).
- the command line's JSON and the refresh report of format 1 say a write's `inserted` and `deleted` for [inserts](../reference/io.SinkChange.md#sverify.io.SinkChange.inserts) and [deletes](../reference/io.SinkChange.md#sverify.io.SinkChange.deletes).
- a report of format 2 or 3 and a manifest of format 1 or 2 say `"reference"` for the semantics 1.0 calls `"portable"` ([semantics](../reference/io.Stored.md#sverify.io.Stored.semantics), and a route's [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics)), and a reader maps it.

The OpenLineage facet `sverify_contract` follows the same names: its format 2 says [lenses](../reference/types.Route.md#sverify.types.Route.lenses) where format 1 said `equivalence`, and its format 3 says a route's [taken](../reference/types.Route.md#sverify.types.Route.taken) where format 2 said [kind](../reference/types.Issue.md#sverify.types.Issue.kind).

The report's JSON of format 1 was in no release, and [Report.from_json](../reference/Report.from_json.md#sverify.Report.from_json) refuses it. Format 3 replaced `Report.proved` with [Report.verdict](../reference/Report.verdict.md#sverify.Report.verdict): [verdict](../reference/Report.verdict.md#sverify.Report.verdict) holds [proved](../reference/types.Meaning.md#sverify.types.Meaning.proved), `proved_with_checks` or [unproved](../reference/Report.unproved.md#sverify.Report.unproved), where format 2 held the report's first line, which [summary](../reference/cli.summary.md#sverify.cli.summary) holds now; [proved](../reference/types.Meaning.md#sverify.types.Meaning.proved) stays, derived from [verdict](../reference/Report.verdict.md#sverify.Report.verdict), until 2.0. [Report.from_json](../reference/Report.from_json.md#sverify.Report.from_json) reads format 2 as well. In format 2 its postconditions, issues and assumptions take the shape of a SARIF 2.1.0 result, so that `sverify check --format sarif` only wraps them in a run: `ruleId`, the code in snake_case (`may_be_false`, `division_by_zero`); `level`, SARIF's [error](../reference/types.Issue.md#sverify.types.Issue.error), `warning`, `note` or `none`; [kind](../reference/types.Issue.md#sverify.types.Issue.kind), `pass` or `fail`; `message.text`; and sverify's own fields under `properties`.

Each release writes fixtures of the formats it writes into [`python/tests/formats/<version>/`](https://github.com/AlexanderNenninger/substrait-lean/tree/main/python/tests/formats), with `python -m sverify_dev.formats`. [`tests/test_formats.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tests/test_formats.py) reads every fixture, checks it against its schema, and reads it with the API a job uses: a sink resumes from the Delta table and reads its contract, `sv.Report.from_substrait` reads each export and proves its contract again, and [Report.from_json](../reference/Report.from_json.md#sverify.Report.from_json) reads each report back to the same document. The fixtures of 0.4.0 were written by the release on PyPI.


## The Substrait contract message

The protobuf message follows [protobuf's rules for updating a message](https://protobuf.dev/programming-guides/proto3/#updating), which keep old readers and old data working:

- The package `io.sverify.substrait.v1` and the type URL `type.googleapis.com/io.sverify.substrait.v1.Contract` stay. A message that breaks these rules goes in a new package, `v2`, in sverify 2.0.
- A field keeps its number and its type. A new field takes a new number. A field no longer written is marked `reserved`, by number and name, so that neither is used again.
- The manifest, a `google.protobuf.Struct`, follows the rules of the JSON formats above. Its keys are in [the guide](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/how-to-export.md#exporting-to-substrait).
- `sv.Report.from_substrait` reads every earlier 1.x export and proves its contract again; for an export of a proved plan the report is proved. It proves each postcondition over the exported plan, shims included (#1484). An export whose postcondition's plan reads another relation, such as one written before \#1484 from a transformation that ends in a join's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), is refused with an error that says to verify and export again.

The exported plan is Substrait, at the version the export names (`version` in the plan, `substrait` in the manifest: 0.106.0 today). A minor release may move to a newer Substrait version, and its changelog says so.


# Proofs

A contract proved in 1.x stays proved in every later 1.x release: the same transformation, [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), `ensures` and [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics) give a proved report.

The exception is a soundness fix. Where a proof turns out to rest on a mistake, such as a Lean model of an engine that differs from the engine, a shim that does not hold, or a misread SQL construct, the fix may refuse a contract that was proved. Each such fix comes with:

- a changelog entry that names what is refused, why, and what to write instead;
- an engine fact under [`engines/<engine>/facts/`](https://github.com/AlexanderNenninger/substrait-lean/tree/main/engines) or an upstream record under [`docs/upstream/bugs/`](https://github.com/AlexanderNenninger/substrait-lean/tree/main/docs/upstream), with the evidence.

Tightening the reference semantics waits for 2.0: a change to [the reference](reference-semantics.md) that refuses a proof the current reference allows, such as making it raise where it returns a value. Engine profiles follow their engine's facts, and a fact that changes a profile is a soundness fix. The [catalogue](https://github.com/AlexanderNenninger/substrait-lean/blob/main/catalogue/INDEX.md)'s expected results (`catalogue/status.json`, checked by `tests/test_catalogue.py`) and the golden tests pin what is proved, so a change to a proof shows in a pull request's diff.

Reference changes made before 1.0, so that 1.0 starts from the tighter reference:

- [Correctly rounded float aggregates](reference-semantics.md#of-doubles): a `SUM`, `AVG` or statistical aggregate of doubles is the correctly rounded value of the exact sum or moments. A postcondition at a rounding boundary can move by one ulp, which `sv.approx` absorbs.


# The Python API

The public API is the names in the `__all__` of nine modules, [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify), `sverify.io`, `sverify.engines`, `sverify.types`, `sverify.testing`, `sverify.errors`, `sverify.cli`, `sverify.odcs` and `sverify.openlineage`, and the members without a leading underscore of the classes among them. Every type a public name returns, holds or takes is public too, so `sverify.types` names the types a report and a refresh hold. The [API reference](https://alexandernenninger.github.io/substrait-lean/) documents each public name, and `tests/test_public_api.py` holds the reference, the `__all__`s and that closure equal. `sv.connect()` returns a [sverify.engines.Connection](../reference/engines.Connection.md#sverify.engines.Connection), public there. In the Python API "verify" proves (`sv.verify`, [ContractedTransform.verify](../reference/ContractedTransform.md#sverify.ContractedTransform.verify)) and "check" reads data (`check_requires`, [Report.check_inputs](../reference/Report.check_inputs.md#sverify.Report.check_inputs), `proved_with_checks`); the commands named `check` (`sverify check`, `sverify-dbt check`) verify a project. A [reason](../reference/types.Postcondition.md#sverify.types.Postcondition.reason) is a code and [why](../reference/types.Route.md#sverify.types.Route.why) is words, in the Python API and the JSON sverify writes per run ([Postcondition.reason](../reference/types.Postcondition.md#sverify.types.Postcondition.reason) and [Postcondition.why](../reference/types.Postcondition.md#sverify.types.Postcondition.why), [Route.why](../reference/types.Route.md#sverify.types.Route.why)); a stored table's columns and record keys keep their names (the quarantine table's `_reason`). A check on data of a table of `sv.connect()` runs the plan the checker wrote for the condition. A check through Ibis, on a table of the caller's own Ibis backend, reads the condition as that backend does, and which rows it flags where backends differ is outside the 1.x promise (F219). Every other module is internal, whether or not its name starts with an underscore, and so are the maintainer tooling `sverify_dev` and the printed text of a report (`str(report)`); tools read the report through its attributes or its JSON. Three parts of `sverify.engines` are documented but outside the promise, and may change in a minor release: the plan layer, the module `sverify.engines.plan`, which takes sverify's internal plan; [Dialect](../reference/sql.Dialect.md#sverify.sql.Dialect)'s SQL-writing methods and subclasses of it; and the members of [Native](../reference/engines.Native.md#sverify.engines.Native), while the native scans move into the engine packages. [run](../reference/Report.run.md#sverify.Report.run) and [run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) take a plan as a value a node or report holds (`node.internal_plan`), and its content is outside the promise. [Node.to_sql](../reference/Node.to_sql.md#sverify.Node.to_sql), [Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql) and [Report.to_substrait](../reference/Report.to_substrait.md#sverify.Report.to_substrait) are the stable way to a plan's SQL and Substrait.

The engine extension point is documented and outside the promise as well: the entry-point group `sverify.profiles`, `ProfilePlugin`, `SQLFrontEnd` (the SQL a plugin reads, which `sverify-snowflake` builds on out of tree) and the checker's engine list (`EngineEntry`, `builtinEntries`, [engine profiles from outside](../design/engine-profiles.md#engine-profiles-from-outside)) may change in a minor release. A plugin checks `PLUGIN_API`, and an engine package pins the sverify version it was built for. Custom sources and sinks are the stable extension points.

The checker, `substrait-check`, ships in the wheel as part of the package. Its flags and its JSON protocol belong to one release of sverify, and [CheckerVersionError](../reference/errors.CheckerVersionError.md#sverify.errors.CheckerVersionError) is the whole promise about a binary of another release.

The engines in the promise are those [Engines](#engines) lists.

A minor release may break the public API only when the break is:

- loud: a call that used the old form raises, and the changelog names the replacement;
- caught by a unit test that uses the old form;
- listed under "Breaking changes" in the changelog;
- given a migration note in that entry: what to write instead, with an example.

A renamed or removed name is gone in that release: sverify keeps no deprecated alias. The old form raises, and the changelog entry names the replacement. A release with breaking changes lists them first in its section of [the changelog](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/CHANGELOG.md).

The 1.x promise covers sverify-dbt's command line, exit codes and JSON, which are sverify's own ([the package's README](https://github.com/AlexanderNenninger/substrait-lean/blob/main/dbt/README.md)). Its Python names are documented and outside the promise.


# Engines

This section is the one statement of which engines sverify supports; other pages link here. The reference is the reference profile, written in Lean ([reference semantics](reference-semantics.md)), one of the profiles that narrow the core ([core, profiles and engines](../design/core-and-profiles.md)), and an engine runs a plan by a route that the checker justifies against it ([routes, classes and profiles](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/how-to-engines-and-sql.md#routes-classes-and-profiles)).

| Engine | Runs plans | Writes its SQL | Profile (`semantics=`) | Run proved sound | In the 1.x promise |
|----|----|----|----|----|----|
| DuckDB | `engine="duckdb"`, the default | `dialect="duckdb"` | `"duckdb"` | for plans proved never to raise | yes |
| Polars, streaming | `engine="polars"` |  | `"polars"` | for plans without guards | yes |
| Spark 4.3 | `engine="spark"` | `dialect="spark"` | `"spark"` | for plans without guards | yes |
| Snowflake | in your account, from the written SQL | `dialect="snowflake"` | none yet |  | the written SQL |

The theorems are named in [Engine profiles](../design/engine-profiles.md#engines). The two conditions come from the same check: a plan with no guards meets both. [sverify.engines.ENGINES](../reference/engines.ENGINES.md#sverify.engines.ENGINES) names the engines in the promise that run plans on a [Connection](../reference/engines.Connection.md#sverify.engines.Connection)'s tables. The engine versions each profile describes, the class of every option on each engine and its shims are in the [realizability table](../ledgers/realizability.md). The other engines refuse the functions that only DuckDB runs so far ([`SUPPORT` and `WINDOW_SUPPORT`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/src/sverify/_support.py)), with a message that points to [the issue tracking them](https://github.com/AlexanderNenninger/substrait-lean/issues/2540). DuckDB, Polars, Spark and Snowflake are the engines of 1.0. Sverify has no Snowflake profile or route yet: Snowflake runs the SQL sverify writes. The `all` extra installs every engine in the promise. Where tests compare against an engine, DuckDB is the default oracle; Lean's model stays the reference.


# Outside oracles

Each surface the 1.x promise covers has a check written by someone other than sverify, or says that its own schema is the only one. A proof that contradicts an outside source is a soundness bug ([\#867](https://github.com/AlexanderNenninger/substrait-lean/issues/867)).

| Surface | Outside oracle | Where it runs |
|----|----|----|
| The sink's contract record | The tables that carry it are read by delta-rs, pyiceberg and DuckDB's `delta` and `iceberg` extensions, after the sink's merges, compaction and vacuum, and the Delta source reads every version of the Delta Acceptance Testing suite ([\#861](https://github.com/AlexanderNenninger/substrait-lean/issues/861)). The record's JSON has only `sink-contract.schema.json`: sverify's own schema is the oracle. Spark's readers are left out ([\#2140](https://github.com/AlexanderNenninger/substrait-lean/issues/2140)). | `tests/test_io_sink_readers.py`, `tests/test_delta_dat.py`, `tests/test_formats.py` |
| The Substrait contract metadata | Every plan [to_substrait](../reference/Node.to_substrait.md#sverify.Node.to_substrait) exports is validated by `substrait-validator`, pinned at a commit, and its outcomes are a ledger ([\#862](https://github.com/AlexanderNenninger/substrait-lean/issues/862)). The manifest and the protobuf message have only sverify's schemas: sverify's own schema is the oracle. | the [evidence](../reference/types.Route.md#sverify.types.Route.evidence) job of CI, `python/tests/substrait_validator.json`, `tests/test_formats.py` |
| The report's JSON | A report's postconditions have the shape of a SARIF 2.1.0 result, which `sverify check --format sarif` wraps and the published schema validates (the row below). The rest of the document has only `report.schema.json`: sverify's own schema is the oracle. | `tests/test_cli.py` |
| The command line's JSON | `--format sarif` is validated against the SARIF 2.1.0 schema, vendored at `tests/standards/` ([\#863](https://github.com/AlexanderNenninger/substrait-lean/issues/863), [\#793](https://github.com/AlexanderNenninger/substrait-lean/issues/793)). `--format json` and the exit codes have only `cli.schema.json`: sverify's own schema is the oracle. | `tests/test_cli.py`, `tests/test_cli_sql.py` |
| The quarantine table | The table is read by delta-rs, pyiceberg and DuckDB's `delta_scan` and `iceberg_scan`, also after maintenance ([\#2423](https://github.com/AlexanderNenninger/substrait-lean/issues/2423)). The record has only `quarantine.schema.json`: sverify's own schema is the oracle. | `tests/test_io_sink_readers.py`, `tests/test_formats.py` |
| The refresh report's JSON | `refresh.schema.json` only: sverify's own schema is the oracle. No outside standard describes a refresh. | `tests/test_formats.py` |
| The OpenLineage facet | The events validate against the OpenLineage 1.55.0 schemas, and Marquez, a consumer written by others, reads a refresh's events ([\#865](https://github.com/AlexanderNenninger/substrait-lean/issues/865)). | `tests/test_openlineage.py`, the [marquez](../reference/openlineage.marquez.md#sverify.openlineage.marquez) job of CI |
| The ODCS contracts (`sverify.odcs`) | The ODCS v3.2.0 JSON Schema, and the standard's published examples read through `sverify.odcs` ([\#864](https://github.com/AlexanderNenninger/substrait-lean/issues/864)). | `tests/test_odcs.py`, `sverify_dev.odcs_examples` |
| The Python API | The API has no outside test of its names: `tests/test_public_api.py` holds them, and sverify's own tests are the oracle. The programs written against it do have one. Ibis's own backend tests replay through the Ibis frontend ([\#860](https://github.com/AlexanderNenninger/substrait-lean/issues/860)), and dbt's test projects through sverify-dbt ([\#859](https://github.com/AlexanderNenninger/substrait-lean/issues/859)). | the [evidence](../reference/types.Route.md#sverify.types.Route.evidence) and `dbt` jobs of CI |
| DuckDB's SQL through the lift | DuckDB's sqllogictests replay through the lift. | the `duckdb-replay` jobs of CI |
| Spark's and Snowflake's SQL through the lift | None yet, and none in 1.0: [\#866](https://github.com/AlexanderNenninger/substrait-lean/issues/866) is after 1.0. |  |
| The engines' behaviour | Each profile rests on engine facts with their evidence: DuckDB's, Polars's and Spark's own tests, fuzzing against the engines and the Snowflake recordings. | [`engines/<engine>/facts/`](https://github.com/AlexanderNenninger/substrait-lean/tree/main/engines) |


# Releases

Each release is checked against these rules: the format fixtures, the "Breaking changes" section and its migration notes, and the facts or upstream records of each soundness fix.

[Upgrading](upgrading.md) gives each release's breaking changes, from 0.9.0 on, their migration notes with examples, and names the fact or upstream record behind each of its soundness fixes.


# Status

Sverify is a working prototype of a pipeline tool: it proves contracts and runs the checked plan. Production shouldn't depend on it yet, as the API will change (sometimes drastically) between minor releases. A name that goes is gone in that release, with no alias, and [the changelog](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/CHANGELOG.md) lists each move and what replaces it ([\#1288](https://github.com/AlexanderNenninger/substrait-lean/issues/1288)). It describes each engine as observed at pinned versions, without certifying or ranking it, and isn't affiliated with any engine's project or vendor.
