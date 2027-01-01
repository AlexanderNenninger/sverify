# Contributing to sverify

Sverify's code, proofs and docs are written by Claude Code sessions, and one
maintainer decides what the project is for
([how this project is built](docs/how-this-is-built.md)). What those sessions
cannot produce for themselves is evidence from outside: queries that break
sverify, pipelines from real projects, and readers who check what it claims.
That evidence is the contribution this project asks for.

## Contributions as eval material

Sverify is developed the way Anthropic's
[Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents)
describes. Each change is measured against tasks with graders: the Lean
kernel grades the proofs, the [golden tests](tests/) grade the checker's
answers, and the engine replays grade the engine profiles against the
engines' own test suites ([DuckDB's](engines/duckdb/facts/README.md)).
A task that sverify already passes guards against regressions. A task
it fails shows the next thing to build.

The article recommends tasks drawn from real failures, and those are the
ones the project's own sessions cannot write: it suggests starting from
"20-50 simple tasks drawn from real failures". Your report becomes such
a task: a query, an engine and the expected result are its input and its
grader, and the transcript of your run (the command, the report, the
engine's output) is what a session reads to find the fault.

Code changes go through the same loop. A session writes the change against
an issue's acceptance, CI grades it, a reviewer session reads it, and the
maintainer's decisions fix what the reference semantics means
(an outside change starts as an issue; see [pull requests](#pull-requests)).

## What helps most

### Test cases and counterexamples

Send a query, the engine and its version, and the result you expected. Reports
of these kinds help most:

- a plan sverify proves whose result on an engine breaks its contract;
- two engines that disagree on a plan sverify says they agree on;
- a refusal or an unsupported construct that blocks a query you need, with
  the query;
- an engine result that looks wrong to you, even when sverify is not involved.

A counterexample against a proved contract points at one of two faults:
either a fact about an engine is wrong, or a trusted part of the checker
is ([the trusted base](docs/trusted-base.md)).

### Real-world applications

Describe a dbt project, a pipeline or a set of SQL files that you ran sverify
on, and what happened: how many tests or contracts it proved, which it refused and
with what exit, how long it took. A report that sverify proved nothing
useful on your project is as welcome as a success. Leave out anything private: a minimal
copy of the query with the table names changed is enough.

### Audits

Read a claim and check it. The places to start:

- the Lean theorems and what they assume ([what is proved](docs/proved-theorems.md),
  [the trusted base](docs/trusted-base.md), [the module map](docs/proofs.md));
- the reference semantics and the decisions behind it
  ([the reference semantics](docs/portable-semantics.md),
  [the decision log](docs/decisions.md));
- the engine facts and their evidence
  ([how engine facts are judged](engines/README.md), `engines/<engine>/facts/`).

A theorem whose statement says less than its name, a fact whose evidence
does not support it, or a decision that contradicts another are all worth
an issue. [How to disagree](docs/how-this-is-built.md#how-to-disagree) says
what happens next.

### Fuzzing engines and engine facts

Sverify's model of each engine is a set of facts: what DuckDB, Polars or
Spark computes for an overflow, a NaN, a cast or a tie, at an exact engine
version, with the probe or fuzz run that showed it
([how engine facts are judged](engines/README.md)). Fuzzing an engine against
that model finds the behaviours no fact covers yet, and the ones a fact gets
wrong.

The fuzzers and probes in the repository are the starting points:

- [`sverify_dev.fuzz`](python/tools/sverify_dev/fuzz.py) draws random SQL
  queries and rows, and compares the engines with Lean's semantics;
- [`sverify_dev.duckdb_fuzz`](python/tools/sverify_dev/duckdb_fuzz.py) and
  [`sverify_dev.spark_fuzz`](python/tools/sverify_dev/spark_fuzz.py) fuzz an
  engine's own SQL against its facts;
- the probes in `engines/polars/probes/`, `engines/spark/probes/` and
  `engines/duckdb/probes/` each check one behaviour.

Report what you find as a fact: one JSON document in
`engines/<engine>/facts/`, in the format of
[`engines/fact.schema.json`](engines/fact.schema.json), with the engine's
version, the probe or the fuzz case with its observed output, and the rows of
the engine tables it settles. The
[`engine-fact` skill](.claude/skills/engine-fact/SKILL.md) holds the fields
and the evidence rules. Open an issue with the same content: a session
checks the fact and writes it in ([pull requests](#pull-requests) says why).

### CI capacity: the GitHub Action in your CI

Add the sverify GitHub Action to your own CI. It checks your pipelines on
every pull request, and a run whose findings you share in a field report,
from proofs to refusals and crashes, is real-world evidence. The action is
`AlexanderNenninger/sverify/distribution/github-action`; its inputs
and outputs are in [the command line guide](docs/how-to-command-line.md#in-github-actions):

```yaml
permissions:
  contents: read
  security-events: write
steps:
  - uses: actions/checkout@v4
  - uses: AlexanderNenninger/sverify/distribution/github-action@v0.13.3
    with:
      targets: pipelines/orders.py
```

A dbt project's directory is a target too. When a run surprises you, open a
field report with its job summary or SARIF findings.

### Issues and upstream bugs

Any issue with a reproduction helps. If you find a bug in an engine, in
SQLGlot, Ibis or a Substrait tool, file it with that project and link it
here: sverify records each one with its workaround
([how upstream bugs are recorded](docs/upstream/README.md)).

Many of the bugs sverify has recorded are not yet reported to their projects.
The [ledger of facts and upstream bugs](https://alexandernenninger.github.io/sverify/v/dev/ledgers/?kind=fact%2Cbug)
lists them, each with its reproduction. A report filed upstream helps
both projects: the bug is fixed where it is, and sverify can drop its
workaround. We would appreciate it if you took one on.

Upstream maintainers act on a report that:

- follows the project's contributing guide and issue form, and its policy on
  AI-assisted contributions where it has one;
- reproduces on the project's latest release or main branch, in the smallest
  script that still shows the bug, with its output;
- links any duplicate or related issue found in the project's tracker first;
- says what result was expected and why (the project's docs, the SQL
  standard, another engine), in your own words.

The [`upstream-report` skill](.claude/skills/upstream-report/SKILL.md) takes
a bug's record in `docs/upstream/bugs/` through these steps with Claude Code:
where the bug was found, the duplicate and main-branch checks, the
reproduction script and the project's issue form. It drafts the report as
bullet points for you to write up and file yourself.

The projects' guides:
[DuckDB](https://github.com/duckdb/duckdb/blob/main/CONTRIBUTING.md),
[Polars](https://docs.pola.rs/development/contributing/),
[Spark](https://spark.apache.org/contributing.html),
[SQLGlot](https://github.com/tobymao/sqlglot/blob/main/CONTRIBUTING.md),
[Ibis](https://ibis-project.org/contribute/),
[delta-rs](https://github.com/delta-io/delta-rs/blob/main/CONTRIBUTING.md)
and [Substrait](https://github.com/substrait-io/substrait/blob/main/CONTRIBUTING.md).
Once the issue is filed, comment its link on a sverify issue, so a session adds
it to the bug's `upstream` field and the ledger shows its status.

## How to report

Open an issue with one of the
[forms](https://github.com/AlexanderNenninger/sverify/issues/new/choose):
a counterexample, a field report or an audit finding. A good report has:

- a minimal reproduction: the smallest query or pipeline that still shows
  the problem, with its input rows;
- the sverify version (`sverify --version`) and the verdict or exit code;
- the engine and its version (`duckdb.__version__`, `polars.__version__`,
  `pyspark.__version__`);
- what you expected, and what you got, pasted from the run.

Before you report, look for what is already known:

| Where | What it holds |
|---|---|
| [the upstream bug report](docs/upstream/REPORT.md) | bugs found in the engines, SQLGlot, Ibis and Substrait's tooling, with their status |
| [catalogue/](catalogue/README.md) | real analytical queries and how far sverify gets with each ([findings](catalogue/FINDINGS.md)) |
| `engines/<engine>/facts/` | what each engine computes, with its evidence ([DuckDB](engines/duckdb/facts/README.md), [Polars](engines/polars/facts/README.md), [Spark](engines/spark/facts/README.md)) |
| `engines/<engine>/replay/`, [dbt/replay/](dbt/replay/) | the replays of the engines' and dbt packages' own test suites, one ledger per area |
| [docs/rejections.md](docs/rejections.md) | the constructs sverify refuses, and their exits |
| [issues](https://github.com/AlexanderNenninger/sverify/issues) | open work, and the [roadmap to 1.0](https://github.com/AlexanderNenninger/sverify/issues/757) |

A report that matches a known entry still helps when it adds a new engine
version, a smaller reproduction or a real project it blocks.

## Pull requests

Please send a small change as an issue. A small pull request is a bug fix, a
docs fix, a single fact or a catalogue query. Claude Code sessions write the
code and check it against the project's own proofs and tests, so a session
writes the change from your issue.

For a bug, a well-researched issue has:

- the smallest query that goes wrong, with its input rows;
- the sverify and engine versions;
- what you expected, and what a real run gave, pasted from the run.

For a docs fix, name the page and what is wrong on it. For a catalogue query
or a fact, give the query or the probe and its output.

A substantial contribution with conceptual depth, such as a new engine
profile, a proof approach or a change to the semantics, starts with an issue
that discusses the idea, before any code, so the design is settled before
anyone writes it. When the issue agrees on it, send your pull request. A
maintainer's pull request then carries your work over with your commits and
your authorship. It runs the full CI, which a pull request from a fork waits
on approval for, and goes through the reviewer session and the merge queue.
Yours is then closed with thanks and a link to it.
[Taking SQL inputs through a tables mapping](https://github.com/AlexanderNenninger/sverify/pull/3186)
went this way and was merged as
[its carried-over pull request](https://github.com/AlexanderNenninger/sverify/pull/3250).
When an idea doesn't fit, the reply says why and what would.

Small pull requests are closed with a link to this section. The rules the
agent sessions follow are in [CLAUDE.md](CLAUDE.md), and the tasks and checks
in the [development guide](docs/development.md).

To start, open an
[issue](https://github.com/AlexanderNenninger/sverify/issues/new/choose). A
counterexample, a field report and an audit finding have forms. For an idea, a
docs fix or a catalogue query, open a blank issue.
