# A map of the docs

Every page of sverify's docs is one of four kinds, and each kind has one job:

- a tutorial teaches by doing, start to finish;
- a how-to guide solves one task;
- a reference states the facts, to look up;
- an explanation says how and why.

Each topic has one home, and the other pages link to it.
The [docs site](https://alexandernenninger.github.io/sverify/) renders
the pages marked "site", in the section named; the rest are read here. The
pages for contributors, last, are records of the project's design: they keep
its decision numbers and issue links, and the site leaves them out.
`tests/test_docs_pages.py` checks that the map lists every page of `docs/`
and every notebook once, and `tests/test_docs_paths.py` that their links
resolve and that no page names the old place of the engine facts.

## Entry pages

| Page | For | Site |
|---|---|---|
| [landing.md](landing.md) | everyone: what sverify checks in one example, the three ways in, the engines, install | landing page |
| [python/README.md](../python/README.md) | users: what sverify does, install, a first contract | PyPI page |
| [README.md](../README.md) | contributors: the parts, the Lean project, development | |
| [dbt/README.md](../dbt/README.md) | analytics engineers: what sverify-dbt does, install, a first check | PyPI page |
| [templates/pipelines/README.md](templates/pipelines/README.md) | platform teams: the pipelines template | |

## Tutorial

| Page | Job |
|---|---|
| [getting-started.md](getting-started.md) | From the install to a proved plan, in ten steps; what goes wrong without a checker; how it works, in brief (on the site: Getting started) |
| [notebooks/01_duplicate_payments.py](notebooks/01_duplicate_payments.py) | A Delta pipeline that catches double charges |
| [notebooks/02_sensor_alerts.py](notebooks/02_sensor_alerts.py) | An Iceberg pipeline of sensor alerts: ties, NaN, windows |
| [notebooks/03_orders_mart.py](notebooks/03_orders_mart.py) | An orders mart: a point-in-time join, dbt's tests as a contract |
| [notebooks/04_contracts.py](notebooks/04_contracts.py) | Contracts in depth: keys, relations, runtime errors, composition |
| [notebooks/05_pipelines_and_engines.py](notebooks/05_pipelines_and_engines.py) | Pipelines and engines: delta rules, quarantine, routes, doubles |
| [notebooks/06_running_in_production.py](notebooks/06_running_in_production.py) | Running it in production: the command in CI, tests, credentials, lineage, late rows |
| [notebooks/07_engines.py](notebooks/07_engines.py) | Engines: one proved plan on DuckDB, Polars and Spark, SQL for a warehouse, refusals and their exits |
| [notebooks/08_dbt.py](notebooks/08_dbt.py) | Your dbt project: the tests sverify-dbt proves before the models run, a counterexample, `--selectors` |
| [build-an-engine-plugin.md](build-an-engine-plugin.md) | A package that gives sverify an engine: its SQL dialect, a runtime that requires a token, a profile and tests; the one page for plugins (on the site: Design) |

The notebooks run on molab from the `published` branch, which follows the
release on PyPI.

## How-to

A page of this kind runs its Python examples in `tests/test_readme.py`, and
the test fails a page of more than 600 lines (a tutorial or how-to page) or
`python/README.md` of more than 90, two screens.

| Page | Job | Site |
|---|---|---|
| [tasks.md](tasks.md) | The index of the how-to pages, with the setup their examples share | Getting started |
| [how-to-contracts.md](how-to-contracts.md) | State what a transform assumes and promises, and read the report | Getting started |
| [how-to-guards.md](how-to-guards.md) | Runtime errors and the guards that rule them out | Getting started |
| [how-to-lenses.md](how-to-lenses.md) | Lenses: what a verification observes, naming them, and how they are ordered | Getting started |
| [how-to-bounds.md](how-to-bounds.md) | Inferred bounds, row caps, non-overlapping ranges, rows per key and suggested preconditions | Getting started |
| [how-to-command-line.md](how-to-command-line.md) | Checking without running, `sverify check`, its formats and exit codes, the environment variables | Getting started |
| [how-to-nodes.md](how-to-nodes.md) | Nodes, composing contracts, refresh | Getting started |
| [how-to-quarantine.md](how-to-quarantine.md) | What a refresh does with rows that break a precondition | Getting started |
| [how-to-table-formats.md](how-to-table-formats.md) | A complete job in outline, and Delta Lake and Iceberg sources and sinks | Getting started |
| [how-to-custom-io.md](how-to-custom-io.md) | Sources and sinks of your own: `read(since)`, `write(change)`, the helpers, audits, exactly-once writes, restarts and credentials | Getting started |
| [how-to-dbt.md](how-to-dbt.md) | Checking a dbt project's tests and contracts with sverify-dbt, and skipping the proved tests | dbt |
| [how-to-credentials.md](how-to-credentials.md) | Named secrets and what each node uses | Getting started |
| [how-to-openlineage.md](how-to-openlineage.md) | Lineage events with the contract | Getting started |
| [how-to-time-buckets.md](how-to-time-buckets.md) | Bounded state for late-arriving streams | Getting started |
| [how-to-engines-and-sql.md](how-to-engines-and-sql.md) | Running a proved plan on an engine, its SQL, routes, classes and profiles | Getting started |
| [how-to-export.md](how-to-export.md) | Exporting a contract to Substrait and ODCS | Getting started |
| [how-to-rewrites.md](how-to-rewrites.md) | Proved rewrites: which rules applied, turning them on or off, the defaults on each route | Getting started |
| [how-to-production.md](how-to-production.md) | Reproducible sinks, engine settings and versions, sharding, testing with pytest | Getting started |
| [how-to-install.md](how-to-install.md) | The extras, the wheels and the nightly builds | Getting started |
| [examples.md](examples.md) | Moved: a list of links to the steps of getting-started.md | |

## Reference

| Page | Job | Site |
|---|---|---|
| [The API reference](https://alexandernenninger.github.io/sverify/reference/) | Every public function and class, from the docstrings | Reference |
| [portable-semantics.md](portable-semantics.md) | What a plan means under the portable semantics, construct by construct: allowed results, open choices and ties, errors, each type's rules, aggregates and relations, the SQL and Ibis frontends, every option's value and how the model holds a plan | Semantics |
| [stability.md](stability.md) | What 1.x keeps: the formats, the proofs, the API, the engines | Semantics |
| [upgrading.md](upgrading.md) | Upgrading from 0.9 to 0.10 and from 0.8 to 0.9: a migration note with an example for each breaking change, and the evidence of each soundness fix | Semantics |
| [engine-duckdb.md](engine-duckdb.md) | DuckDB: when you need it, install and version, what is proved, shims, known differences, settings, limits | Engines |
| [engine-polars.md](engine-polars.md) | Polars, on its streaming engine: the same entries | Engines |
| [engine-spark.md](engine-spark.md) | Spark 4.3: the same entries | Engines |
| [engine-snowflake.md](engine-snowflake.md) | Snowflake: writing its SQL, what is proved, known differences, settings, limits | Engines |
| [dbt-reference.md](dbt-reference.md) | What sverify-dbt reads: its adapters, how a model's tests become its contract, each dbt test with its condition, materializations, limits, the replay of dbt's suites | dbt |
| [dbt-measurements.md](dbt-measurements.md) | sverify-dbt on public dbt projects: models read, tests proved, refusals by cause, time and memory, test queries skipped | dbt |
| [action-check.md](action-check.md) | The check action: a workflow, inputs and outputs from `action.yml`, SARIF, pinning, permissions | CI and containers |
| [image.md](image.md) | The container image: contents, build, running `check` | CI and containers |
| [action-pipelines.md](action-pipelines.md) | The pipelines template's `setup` and `store` actions | CI and containers |
| [realizability.md](realizability.md) | Each engine's class on every option, generated | Ledgers |
| The ledgers | Upstream bugs, spec gaps, engine facts, the checklist's coverage | Ledgers |

## Explanation

| Page | Job | Site |
|---|---|---|
| [core-and-profiles.md](core-and-profiles.md) | The core, which describes every engine's behaviour, and the profiles that narrow it: the portable semantics, each engine's, Substrait's | Semantics |
| [what-sverify-proves.md](what-sverify-proves.md) | What the checker proves, the portable semantics and the engines, in a page | Design |
| [verifying.md](verifying.md) | Verifying under the portable semantics or under an engine's profile, the routes each takes, and what the report says | Design |
| [report.md](report.md) | What a report holds, and how a verdict traces to what supports it | Design |
| [rejections.md](rejections.md) | Where the portable semantics raises, the precondition that rules each case out, and how to read a refusal | Design |
| [engines.md](engines.md) | The engines, how to choose one, and what to install | Design |
| [how-it-works.md](how-it-works.md) | The checker, incremental views, the producers | Design |
| [proved-theorems.md](proved-theorems.md) | The theorems behind each guarantee, by their Lean names: contracts, composition, runtime errors, incremental views, table formats | Design |
| [theorems/README.md](theorems/README.md) | One page per top-level theorem: what it says, what it assumes, the Lean statement line by line, an example | |
| [engine-profiles.md](engine-profiles.md) | Each engine's profile, shims and translation | Design |
| [float-bounds.md](float-bounds.md) | Error bounds for doubles and their proofs | Design |
| [refresh-findings.md](refresh-findings.md) | What the refresh protocol's model found, and what is proved of it | |
| [optimizations.md](optimizations.md) | Proved optimizations and incremental maintenance | Design |
| [nested-values.md](nested-values.md) | Lists, structs and lambdas in the model | Design |
| [trusted-base.md](trusted-base.md) | What a result rests on: the kernel-checked theorems, what tests cover, what is trusted | Design |
| [how-this-is-built.md](how-this-is-built.md) | Who writes and checks the project, what to check without trusting anyone, how to disagree | Design |
| [comparison.md](comparison.md) | Sverify beside dbt tests, Great Expectations, Soda, pandera and data contracts, by bug class | Design |
| [prior-work.md](prior-work.md) | The work sverify builds on, and related tools | Design |

## For contributors

| Page | Job |
|---|---|
| [development.md](development.md) | The developer tasks, where each runs, how CI picks its jobs, the generated files and the Lean rules |
| [core-semantics.md](core-semantics.md) | The design of the loose core: how profiles state their constraints, the value domain, translations and their soundness |
| [decisions.md](decisions.md) | The decision log: each choice of the portable semantics, the core and the profiles, with when and why |
| [ledger.md](ledger.md) | Every project decision in one list, by scope, with who decided and what is in force, generated from [`decisions/`](decisions/) |
| [proofs.md](proofs.md) | Each guarantee with its theorem, what is trusted, one line per Lean module |
| [review-guide.md](review-guide.md) | The outside review of the statements (#1090): what to read, each statement's hypotheses and axioms, the trusted base, where to look first |
| [coverage-targets.md](coverage-targets.md) | The constructs 1.0 covers, by area, with where each stands |
| [coverage.md](coverage.md) | The Ibis operations that reach the checker and the engines that run their plans, generated on `main` |
| [layers.md](layers.md) | The layers of the Python package |
| [teaching.md](teaching.md) | How each feature is taught: its sentence, first contact, notebook and theorem; every refusal with its exit |
| [build-performance.md](build-performance.md) | The Lean build's time and memory per module, how they are measured, and the budget CI checks |
| [upgrading.d/](upgrading.d/README.md) | One migration-note fragment per PR; the release folds them into the upgrading notes |
| [CHANGELOG.md](CHANGELOG.md) | What each release changed; the release folds [changelog.d/](changelog.d/README.md)'s fragments into it |

## Where each topic lives

| Topic | Home |
|---|---|
| Which engines sverify supports | [stability.md, Engines](stability.md#engines) |
| What refresh maintains incrementally | [how-to-nodes.md, Nodes](how-to-nodes.md#nodes-composing-storing-refreshing) |
| Routes and classes, for users | [how-to-engines-and-sql.md, Routes, classes and profiles](how-to-engines-and-sql.md#routes-classes-and-profiles) |
| What a plan means | [portable-semantics.md](portable-semantics.md) |
| What an Ibis expression means | [portable-semantics.md, The Ibis frontend](portable-semantics.md#the-ibis-frontend) |
| How engine facts are judged | [engines/README.md](../engines/README.md) |
| Each engine's translation and shims | [engine-profiles.md](engine-profiles.md) |
| Each option's value | [portable-semantics.md, Options](portable-semantics.md#options) |
| Profiles, for users | [core-and-profiles.md](core-and-profiles.md) |
| Profile tables, translations, soundness | [core-semantics.md](core-semantics.md) |
| Why each choice was made | [decisions.md](decisions.md) |
| What is decided, by whom, and what replaced it | [ledger.md](ledger.md) |
| What is proved | [proofs.md](proofs.md), [proved-theorems.md](proved-theorems.md) |
| What is trusted | [trusted-base.md](trusted-base.md) |
| The Lean build's time and memory, and its budget | [build-performance.md](build-performance.md) |
| How each feature is taught, and each refusal's exit | [teaching.md](teaching.md) |
| Float error bounds | [float-bounds.md](float-bounds.md) |
| The refresh protocol: what the model found, and what is proved | [refresh-findings.md](refresh-findings.md) |
| Credits | [prior-work.md](prior-work.md) |
| Install | [python/README.md](../python/README.md) |
| The formats sverify writes | [stability.md, The formats](stability.md#the-formats) |
| What each directory holds | [README.md, How the parts fit](../README.md#how-the-parts-fit) |
