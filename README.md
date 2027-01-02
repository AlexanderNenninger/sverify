# <picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/logo-dark.svg"><img src="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/logo.svg" alt="" width="40" height="40"></picture> sverify

Sverify proves a data pipeline's contracts before it runs. This README is for
people working on the project; users start at
[python/README.md](python/README.md), which is also sverify's PyPI page.

Sverify gets the same result on DuckDB, Polars and Spark, up to the plan's
stated tolerance. It keeps that result up to date from Delta Lake and Iceberg
change feeds. It proves the agreement against a model of each engine's scalar
functions, where the checker's report allows it (`check_proved_on`). The proof
holds when:

* the plan has no open measures (`closed`);
* its inputs meet
  [the size hypothesis](docs/portable-semantics.md#overrides) (`Rel.Small`);
* on Polars and Spark, the report is guard-free and the engine's lowering
  table is exact for the plan, and Spark's also asks for double constants
  and input data of doubles
  ([`check_proved_on_spark`](SubstraitLean/ProvedOn.lean));
* on DuckDB, the report is guard-free with no issues under the portable semantics.

Three parts rest on tests: the models' match to the engines, the writers, and
the tolerance the checker computes for doubles
([what is proved](docs/proved-theorems.md),
[what is trusted](docs/trusted-base.md)).
[How this project is built](docs/how-this-is-built.md) says who writes it and
what you can check yourself.

Sverify fits into the tools a data team already runs: it checks a dbt
project's tests and contracts ([sverify-dbt](dbt/README.md)), runs as a CI
check and a pre-commit hook ([the command line](docs/how-to-command-line.md)),
and verifies Ibis and SQL transforms before they reach DuckDB, Polars or Spark.
It aims to cut the 3 a.m. pages over an unexpected NULL and the afternoons
spent finding out why two engines disagree.

Sverify is a working prototype of a pipeline tool: it proves contracts and runs the checked plan. Production shouldn't depend on it yet, as the API will change (sometimes drastically) between minor releases. It describes each engine as observed at pinned versions, without certifying or ranking it, and isn't affiliated with any engine's project or vendor.

## Principles

Sverify's Lean core leaves open every point where engines or Substrait
differ. Profiles narrow the core: the portable semantics, Substrait's and one per
engine ([terminology](docs/core-semantics.md#terminology)).
Sverify checks a plan under the portable profile unless it is asked for
another. It describes each engine by how the engine differs from that
profile.

Four principles decide what the portable semantics does. It follows Substrait, takes
the least surprising choice where Substrait is silent, can be followed by
every engine with reasonable effort, and keeps optimizations provable.
[portable-semantics.md](docs/portable-semantics.md#principles) states them,
with what each means in practice.

Engine quirks belong in the engine profiles ([engine-profiles.md](docs/engine-profiles.md)).
Changing the portable semantics is a breaking change.

Sverify builds on prior work, from Substrait, Lean and DuckDB to research on SQL semantics, incremental views and floating point. [prior-work.md](docs/prior-work.md) credits it and places sverify next to related tools.

## How the parts fit

```text
Ibis expression ─► vendored Ibis producer ─┐
                                           ├─► Substrait plan ─► substrait-check (Lean) ─► checked plan, contract
SQL string ─► SQLGlot lift ────────────────┘                                              report, delta plans
                                                                                           │
                                           DuckDB · Polars · Spark · Snowflake SQL ◄───────┘
```

* Lean (`SubstraitLean/`, `Main.lean`) defines what a plan means
  (`Rel.eval`), and proves what sverify relies on: contracts, runtime-error
  analysis, the delta rules of incremental maintenance, sharding and rewrites
  ([the proof map](docs/proofs.md)). It builds the
  `substrait-check` command line tool, which reads a Substrait JSON plan and
  prints what it proved.
* Python (`python/`) is the `sverify` package. It produces plans from Ibis
  and SQL, calls `substrait-check`, writes the checked plan for each engine,
  and runs it. Delta and Iceberg IO, nodes, sinks and the pytest plugin are
  there too.
* The two meet at one interface. Substrait JSON goes in, and a report and
  rewritten plans come out. Lean's parser and the writers that print each engine's SQL or
  Polars calls are trusted code. Golden and differential tests cover them.
  Each engine's generated lowering table computes the model's value wherever
  the lowered expression doesn't raise (`Lowering.duckdb_exact`, and
  `Lowering.polars_exact` where Polars's table lowers it). Only two kinds of
  entry have a guard that can raise where the portable semantics has a value:
  Polars's decimal product (`Lowering.polars_exact_except`) and Spark's IEEE
  division (`Lowering.spark_exact_except`). The model's match to the real
  engine rests on tests ([trusted base](docs/trusted-base.md)).

| Directory | Contents |
|---|---|
| `core/` | The Lean core, `Sverify.Core`: values, expressions, `Rel.eval` and the options; it imports only Lean |
| `analysis/` | `Sverify.Analysis`: what the checker proves of a plan under the core, with no engine in it |
| `frontend/` | `Sverify.Frontend`: the parser that reads a Substrait plan into Lean, and the Substrait JSON writer |
| `engines/` | `Sverify.Engines`, what every engine shares in Lean; and one directory per engine package (`duckdb/`, `polars/`, `spark/`, released as `sverify-duckdb`, `sverify-polars` and `sverify-spark`), each a Python distribution with its plugin, facts and probes, and a Lean package with its profile and lowering (`engines/<engine>/Sverify/<Engine>/Profile.lean`, `Lowering.lean`); `engines/substrait/`, Substrait's own profile; [how engine facts are judged](engines/README.md), with the fact schema and the checklist of areas |
| `SubstraitLean/`, `Main.lean` | The checker's modes, the end-to-end statements (`ProvedOn.lean`) and the `substrait-check` CLI ([the files](#the-lean-project)) |
| `python/src/sverify/` | The package: `contracts`, `nodes`, `incremental`, `io/`, `sql/` (SQL per dialect), `sql_lift`, `ibis_substrait/` (vendored producer), `profiles` (the engine plugins), `testing`, `pytest_plugin`; Delta and Iceberg IO, sharding and the Snowflake SQL. The DuckDB runner is in `engines/duckdb/src/sverify_duckdb/` ([the engines](docs/stability.md#engines)) |
| `python/tools/sverify_dev/` | Development tools: the Ibis coverage harness, the catalogue runner, fuzzers, the sqllogictest replay |
| `python/tests/` | The Python tests: differential tests against `Rel.eval`, golden SQL snapshots, README examples |
| `tests/` | Golden files of the CLI (plans in `tests/fixtures`, run by `python/tests/test_golden.py`) and lowering expectations |
| `docs/notebooks/` | The tour, in [marimo](https://marimo.io) ([below](#the-tour)) |
| `catalogue/` | 139 real analytical queries (TPC-H, TPC-DS, SSB, ClickBench, JOB, H2O, practitioner, IoT and finance idioms), probed against the checker and the engines; [findings](catalogue/FINDINGS.md) |
| `dbt/` | `sverify-dbt`, which checks a dbt project's tests and contracts ([dbt/README.md](dbt/README.md)) |
| `docs/templates/` | A template repository for pipelines ([docs/templates/pipelines/README.md](docs/templates/pipelines/README.md)) |
| `docs/` | The documents below |
| `float-bounds/` | A separate Lean package of error bounds for doubles |
| `docs/upstream/` | Bugs found in SQLGlot, engines, Ibis and Substrait tooling, to file upstream: one JSON document per bug ([the bugs](docs/upstream/bugs/)), and [a report](docs/upstream/REPORT.md) of what is filed, fixed and still to report, with the counts per project |
| `docs/changelog.d/` | One fragment per user-visible change; the release folds them into `docs/CHANGELOG.md` |

## Documents

[docs/README.md](docs/README.md) maps every page by its kind:

* the tutorial, [docs/getting-started.md](docs/getting-started.md): ten steps
  from a first contract to a proved plan for any Substrait consumer;
* the how-to pages, [docs/tasks.md](docs/tasks.md): one page per task;
* the portable semantics: [docs/portable-semantics.md](docs/portable-semantics.md)
  and [docs/stability.md](docs/stability.md), which says what stays stable in
  1.x and [which engines](docs/stability.md#engines) sverify supports;
* the explanations: [docs/how-it-works.md](docs/how-it-works.md),
  [docs/what-sverify-proves.md](docs/what-sverify-proves.md) and
  [docs/prior-work.md](docs/prior-work.md);
* the pages for contributors:
  [docs/core-semantics.md](docs/core-semantics.md),
  [docs/proofs.md](docs/proofs.md),
  [docs/coverage-targets.md](docs/coverage-targets.md) and
  [docs/layers.md](docs/layers.md).

[docs/optimizations.md](docs/optimizations.md) covers the proved
optimizations beyond incremental maintenance: what engines already do, what
is proved and what is next. [docs/coverage.md](docs/coverage.md) has the
table of the Ibis operations that reach the checker and the engines that run
their plans. The `Generated files` workflow rewrites that table on `main`
after every merge. [engines/README.md](engines/README.md) says how engine
facts are judged. [docs/refresh-findings.md](docs/refresh-findings.md) has
the refresh protocol, specified and proved in Lean.

<a id="the-lean-project"></a>

## Build the Lean project

Sverify's core is a formal model of [Substrait](https://substrait.io)
relational plans in [Lean 4](https://lean-lang.org).
`lake build` checks the hand-written proofs and builds `substrait-check`.
`lake -R -Kcheck_generated=true build` also checks the generated lowering and
lift entries, as CI does
([the `check_generated` option](engines/Sverify/Engines/Generated.lean)).

The project has no dependencies beyond Lean itself. The root package
(`SubstraitLean/`) holds the checker's modes and the CLI. It requires eight
Lake packages ([`lakefile.lean`](lakefile.lean)):

* the core (`core/`);
* the analysis (`analysis/`);
* the frontend (`frontend/`);
* what the engines share (`engines/`);
* Substrait's profile (`engines/substrait/`);
* one per engine, with its profile and lowering (`engines/duckdb/`,
  `engines/polars/`, `engines/spark/`).

A cold build takes about four minutes on 12 threads, and a no-op build a
second ([build-performance.md](docs/build-performance.md)). The plan model (`Rel`,
`Expr`, `Value`) comes first, then the checkers built on it (contracts,
runtime errors, delta plans, sharding), then the parser and writer, which are
trusted code.

[docs/proofs.md](docs/proofs.md) maps every Lean module to its job and
names the theorems each guarantee rests on.

## Development

To work on the project or run the tour from a clone, you need [uv](https://docs.astral.sh/uv/) for Python,
[elan](https://github.com/leanprover/elan) for Lean (elan is to Lean what
rustup is to Rust, or uv to Python), and Java 17 or 21 for the Spark tests:

```bash
# skip: installs software on the reader's machine
brew install uv          # or: curl -LsSf https://astral.sh/uv/install.sh | sh
```
```bash
# skip: installs software on the reader's machine
curl https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -sSf | sh
```
```bash
# skip: installs software on the reader's machine
brew install openjdk@21  # or: sudo apt install openjdk-21-jre-headless
```

Homebrew's JDK is not on the `PATH`. Point `JAVA_HOME` at it in `~/.zshrc`:

```bash
# skip: sets the reader's JAVA_HOME
export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
```

Without a JVM the Spark tests are skipped and everything else runs.

Open a new terminal so `lake` (Lean's build tool) is on your PATH, then run, from
the project root:

```bash
# skip: builds or tests the repository, which needs elan and takes minutes
lake build                       # checks the hand-written proofs and builds the substrait-check CLI
```
```bash
# skip: builds or tests the repository, which needs elan and takes minutes
uv sync                          # every package of the workspace, with its extras and dev tools, in .venv
```
```bash
# skip: builds or tests the repository, which needs elan and takes minutes
.venv/bin/poe doctor             # checks the setup: elan and Lean, uv and the venv, Java, the checker
```

The root is a uv workspace with one `uv.lock` and one `.venv`. Its members
are `python/` (sverify), the engine packages in `engines/`, and `dbt/`.
`uv sync` installs each of them in editable mode, `sverify` with every extra.
sverify's build hook runs `lake build substrait-check` and links
`sverify/_bin/substrait-check` to the result. Later `lake build`s therefore
take effect without reinstalling. To use a different binary, set
`SVERIFY_CHECKER` to its path.

Every development task is a [poe](https://poethepoet.natn.io) task in the root
`pyproject.toml`. `poe` lists them, and `poe qa` runs the proofs, the build,
lint, the type check and every test. [docs/development.md](docs/development.md)
covers the tasks, where each one runs, how CI picks its jobs, the generated
files, the Lean rules and the wheels.

<a id="the-tour"></a>

## Take the tour

The eight notebooks in [`docs/notebooks/`](docs/notebooks) form a guided tour, starting at
[`01_duplicate_payments.py`](docs/notebooks/01_duplicate_payments.py). Open the whole folder, so the
links between notebooks work:

```bash
# skip: opens an editor server
uvx marimo edit --sandbox docs/notebooks            # from the project root
```
```bash
# skip: opens a server
uvx marimo run --sandbox --include-code docs/notebooks # read-only apps
```

`--sandbox` runs each notebook in its own environment, with `sverify` installed
from `python/` as declared in the notebook's header. The first start takes a
minute. Build the checker first (`lake build`). The project's own
environment works too: `uv run --project python marimo edit docs/notebooks`.

| | Notebook | What it covers |
|---:|:---|:---|
| 1 | [Duplicate card payments](docs/notebooks/01_duplicate_payments.py) | workflow: Delta source and sink, a self-join's contract, refresh from the Change Data Feed |
| 2 | [Sensor alerts](docs/notebooks/02_sensor_alerts.py) | workflow: Iceberg source and sink, `LAG` and ties, NaN, Snowflake and Spark |
| 3 | [An orders mart](docs/notebooks/03_orders_mart.py) | workflow: a point-in-time join to a type-2 dimension, dbt tests as a contract, SQL |
| 4 | [Contracts](docs/notebooks/04_contracts.py) | `requires`/`ensures`, keys and relations, runtime errors, windows and ASOF joins, composing contracts |
| 5 | [Pipelines and engines](docs/notebooks/05_pipelines_and_engines.py) | incremental views, nodes and sinks, DuckDB, Polars, Spark and Snowflake SQL, doubles, time and text |
| 6 | [Running it in production](docs/notebooks/06_running_in_production.py) | `sverify check --diff` and `--fix`, a pytest test, credentials by name, OpenLineage, late rows and bounded state |
| 7 | [Engines](docs/notebooks/07_engines.py) | one proved plan on DuckDB, Polars and Spark, the routes that carry the proof, SQL for Spark and Snowflake, refusals and their exits |
| 8 | [Your dbt project](docs/notebooks/08_dbt.py) | `sverify_dbt.check`, the tests proved before the models run, a counterexample and its fix, `--selectors`, refusals and their exits |

[catalogue/backend_semantics.py](catalogue/backend_semantics.py) is a marimo app outside the tour: one
expression asked of every engine. [docs/how-it-works.md](docs/how-it-works.md)
explains how the checker, the incremental views and the producers work.

`poe test-notebooks` (part of `poe qa`) checks every notebook with `marimo check` and
runs it headless. The notebooks' tables come from `sverify.display`, which needs
marimo.

## Open work

Open work is in the
[issue tracker](https://github.com/AlexanderNenninger/sverify/issues).
The [roadmap to 1.0](https://github.com/AlexanderNenninger/sverify/issues/757)
lists what 1.0 needs, and the
[weekly report](https://claude.ai/artifact/YPQdL3Tmnj49YgoUNfihjd#page-dcb81aee8d83)
says where the project stands each week.

[CONTRIBUTING.md](CONTRIBUTING.md) says what helps the project most:
counterexamples, field reports from real projects, audits, engine facts and
runs of the GitHub Action in your CI.
Sverify takes these as issues. A substantial contribution starts with an issue
that discusses the idea before any code, and small pull requests are closed
([why](CONTRIBUTING.md#pull-requests)).

## License

Sverify is licensed under the [Mozilla Public License 2.0](LICENSE) (MPL-2.0).
You can use it in any product, open or proprietary, and your own code stays
yours. If you distribute a modified version of sverify's own files, those
files stay under the MPL and you share their source. The license applies file
by file, so it never applies to the code around them.

`python/src/sverify/ibis_substrait/` is derived from
[ibis-substrait](https://github.com/ibis-project/ibis-substrait) and stays
under the [Apache License 2.0](python/src/sverify/ibis_substrait/LICENSE).
