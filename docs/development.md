# Developing sverify

A contributor with a clone sets it up, edits Lean or Python, checks the
change where it is cheap and opens a pull request that CI tests in full.
Install the tools first, as the
[README's Development section](../README.md#development) describes.

## Tasks

Every developer command is a [poe](https://poethepoet.natn.io) task in the
root [`pyproject.toml`](../pyproject.toml), which holds nothing else. Run
`poe` alone to list them with their help, and `poe <task>` from anywhere in
the repository:

```bash
# skip: builds or tests the repository, which needs elan and takes minutes
.venv/bin/poe doctor             # elan and Lean, uv and .venv, Java, the checker
```

The root is also a uv workspace: `python/`, `engines/duckdb`,
`engines/polars`, `engines/spark`, `engines/fabric` and `dbt/` share one
`uv.lock` and one `.venv`, and each depends on the others as workspace
members. `uv sync` at the root installs all six with their dev tools. `uv sync --project python`
installs sverify and its dev group only, and removes the rest, as most CI
jobs do; a `uv run` in `python/` adds what sverify needs and removes nothing.

Each task runs in `.venv` and names the directory it runs in. A task never
goes through `uv run`: after a change to a `pyproject.toml` or `uv.lock`,
`uv run` rebuilds sverify, and its build hook starts a full `lake build`.
`poe` from python/ finds the same tasks.

Names are verb-object, grouped by their first word:

| Group | Tasks | Cost | Where |
|---|---|---|---|
| `check-*` | `check-proofs`, `check-float-bounds`, `check-facts`, `check-decisions`, `check-bugs`, `check-ulp`, `check-dbt-replay-crash` (whether a dbt replay's output shows a crash, as CI's `dbt` job checks it), `check-engine-free` (writes or compares `verify`'s reports with and without an engine package, as CI's `no-duckdb` job does), `check-source-hashes` (whether the built checker's source hashes follow a comment-only edit) | Proofs: a full `lake build`, about four minutes cold ([build-performance.md](build-performance.md)); `check-source-hashes`: a rebuild of the checker, about 90 seconds; the others: seconds | `check-source-hashes` in CI's Lean job or on homelab; `check-proofs` in CI, or on a GitHub runner (`regen.yml`, task `check-proofs`) or homelab, never on the laptop; the others on the laptop |
| `build-*` | `build-checker` | An incremental `lake build substrait-check` | Laptop, two slots |
| `test*` | `test`, `test-all`, `test-cov`, `test-core`, `test-duckdb`, `test-polars`, `test-snowflake`, `test-spark`, `test-golden`, `test-notebooks`, `test-wheel`, `test-chaos` | `test`: the fast set on 2 workers, without the `slow` tests and with a tenth of the Hypothesis examples (the `dev` profile, `python/tests/conftest.py`); `test-all` takes every core with full Hypothesis counts, as CI runs them, `core` in three shards | `test` and `test-golden` on the laptop; the rest in CI, `test-chaos` on homelab |
| `lint`, `fmt`, `typecheck` | ruff and pyrefly over python/, the notebooks and the engine packages | Seconds | Laptop, before every push |
| `regen-*` | `regen-lowering`, `regen-lift`, `regen-lean-tables`, `regen-snowflake-table`, `regen-trusted-base`, `regen-tables` | The lowering and lift searches cap Lean at 8 GB | `regen-lowering`, `regen-lift` and `regen-lean-tables` on a GitHub runner ([Generated files](#generated-files)) or on homelab (`homelab-run --detach`), whichever is free; `regen-trusted-base` and `regen-tables` on homelab |
| `snowflake-manifest` | Builds Snowflake's Lean package with every proof checked and writes its manifest | A full Lean build when cold | CI or homelab, two slots |
| `bench*` | `bench NAME`, `bench-lean`, `bench-checker`, `bench-memory` | Minutes to hours | Homelab, `--exclusive` |
| `probe-*` | `probe-writer-bounds ENGINE`: whether an engine's Parquet writer's footer bounds bound its values, the writer facts' evidence. `probe-timestamp-range WHAT`: a timestamp moved outside 0001 to 9999 and its date on an engine (`plan`: one verified plan on each), the date-range facts' evidence | Seconds | DuckDB and Polars on the laptop, Spark on homelab |
| `replay-*`, `fuzz-*` | `replay-duckdb`, `replay-polars`, `replay-spark`, `replay-ibis`, `replay-substrait`, `fuzz-queries`, `fuzz-duckdb` | Many checker calls, whose memory grows past the laptop's | CI or homelab; the ledgers' re-recordings also on a GitHub runner ([Generated files](#generated-files)) |
| `docs-*` | `docs-pages`, `docs-navbar`, `docs-build`, `docs-build-versions`, `docs-preview` | Needs [Quarto](https://quarto.org) and `uv sync --group docs` | Laptop |
| `release-*` | `release-set-version`, `release-pin-links`, `release-notebooks`, `release-wheel-notebooks`, `release-check-packages`, `release-check-inventory`, `release-notebooks-guard`, `release-check-wheel` | Seconds | The release branch ([the release skill](../.claude/skills/release-sverify/SKILL.md)) |
| `doctor`, `report-*` | `doctor` checks the setup (elan and Lean, uv and `.venv`, Java, the checker); `report-coverage` summarises `test-cov`'s report as CI does | Seconds | Laptop |
| `ci-*`, `lean-*` | `ci-changes`: the CI jobs a pull request from this branch runs ([How CI picks jobs](#how-ci-picks-jobs)); `ci-base-checker`: main's checker for the checker job's speed comparison, with `REPO` and `GH_TOKEN` set; `lean-packages`: the Lean packages the root lakefile requires | Seconds | Laptop |
| `start-*`, `stop-*` | `start-marquez`, `stop-marquez`: a Marquez server for the OpenLineage tests | Needs podman or Docker | Laptop |
| `qa` | `check-proofs`, `build-checker`, `lint`, `typecheck`, `test-all` (the golden tests among them), `test-notebooks` in order | All of the above | Homelab (`qa-homelab BRANCH`) or CI |

The laptop has two slots and homelab three. The drivers in
`~/Projects/agentic-tools/drivers` take them (`local-run`, `lean-check`,
`homelab-run`, `homelab-qa`), and [CLAUDE.md](../CLAUDE.md#check-capacity-before-expensive-tasks)
holds the rules.

## The edit, check and test loop

1. Edit. A Lean change builds with `lake build` (or `lean-check FILE` for one
   module); a Python change needs no build.
2. Check what you touched: `poe test` for Python, or a narrower
   `pytest tests/test_x.py` from python/; `lake build --wfail` for Lean.
3. Before the push: `poe fmt`, `poe lint` and `poe typecheck`, which CI's
   `static` job runs.
4. Push once, with the work finished. CI runs everything the change can
   affect.

## Where things live

The [README's table](../README.md#how-the-parts-fit) maps the source
directories. For development:

| Path | Contents |
|---|---|
| `pyproject.toml`, `uv.lock` | The uv workspace and its one lock; the poe tasks, and the directories they read in `[tool.poe.env]` |
| `python/scripts/bench/` | The benchmarks (`poe bench NAME`) |
| `python/scripts/lean/` | The lowering and lift regenerations, the Lean build budget (`lean-budget.json`, `lean_timings.py`), the checker's speed guard and the check of its source hashes |
| `python/scripts/release/` | The version bump, the PyPI page's links, the notebooks' headers and the wheel checks |
| `python/scripts/ci/` | `poe doctor`, homelab's QA script, the docs site's pages, the coverage summary and the other CI helpers |
| `python/tools/sverify_dev/` | The development package: coverage, catalogue, replays, fuzzers, the ledger checkers |
| `.github/workflows/` | CI (`ci.yml`), the wheels, the docs site, the generated tables |
| `.claude/skills/` | The task recipes the agents follow, linked below |
| `docs/decisions/` | One JSON document per decision; [ledger.md](ledger.md) lists them |

## How CI picks jobs

On a pull request, the `changes` job of [ci.yml](../.github/workflows/ci.yml)
runs `static`, the Lean build when a Lean input changes and the tests the
changed files can affect; the slower jobs (the replays, the notebooks,
`bench`, `template`, `dbt`, `outside-repo`, `evidence`) run there only when
their own files change. A merge batch (`batch/*`), main and the release
branches run everything, so the batch is where the slower jobs gate.
`outside-repo` runs the first case of each fast test, and every case of the
tests that `EVERY_CASE` in
[_suite.py](../python/tests/_suite.py) lists; the nightly Wheels run tests
every case outside the repository, on one wheel. A pull request that changes only
docs runs `static`, unless a page's examples run in `tests/test_readme.py`;
one that changes only the ledgers (facts, probes,
`docs/upstream/`) runs `static` and `ledger`, and one into a branch other
than main or a release branch (a stack) runs `static` only. The header of
`ci.yml` says which job reads what. The rules come from the tables of
[changes.py](../python/scripts/ci/changes.py), and
[test_ci_changes.py](../python/tests/test_ci_changes.py) tests them.
`poe ci-changes` prints the jobs a pull request from your branch runs: it
reads the branch's commits against `origin/main` and prints the `changes`
job's outputs, one `name=value` a line, such as `proofs=true` when a Lean
input changed and `code=false` when the commits change only docs.

GitHub runs at most 40 jobs at once for the repository, and a full run is
about 25, so a second run already waits for slots. Merge main into a
branch only when it conflicts.

## Generated files

This is the one list of the files a command writes. Edit their sources: a
coverage case's `CASES` in
`python/tools/sverify_dev/coverage_cases/<area>.py`, the catalogue's TOML, the
ledgers' JSON.

### Tables main keeps

The `Generated files` workflow
([`generated.yml`](../.github/workflows/generated.yml)) rewrites these on main
after every merge, with `poe regen-tables`. A feature branch never commits
them: it would only conflict with other pull requests. After writing one
locally, `git checkout` its file again.
`python -m sverify_dev.generated --write NAME` writes one,
`--check NAME` exits 1 when it is stale, and `--list` names every entry
([`generated.py`](../python/tools/sverify_dev/generated.py), the registry).

| Name | File |
|---|---|
| `catalogue-index` | `catalogue/INDEX.md` |
| `catalogue-stats` | `catalogue/FINDINGS.md`, its stats table |
| `coverage` | [coverage.md](coverage.md), the coverage table |
| `realizability` | [realizability.md](realizability.md) |
| `duckdb-shims` | [engine-duckdb.md](engine-duckdb.md), the shim paragraph and table |
| `polars-shims` | [engine-polars.md](engine-polars.md), the shim paragraph and table |
| `spark-shims` | [engine-spark.md](engine-spark.md), the shim paragraph and table |
| `upstream-report` | `docs/upstream/REPORT.md`, the upstream bugs to report and the count of each class |
| `ledger` | [ledger.md](ledger.md), the decisions in force by scope |
| `duckdb-replay` | `engines/duckdb/facts/README.md`, the replay totals and table |
| `polars-replay` | `engines/polars/facts/README.md`, the replay totals and table |
| `spark-replay` | `engines/spark/facts/README.md`, the replay totals and table |
| `spark-evidence` | `engines/spark/facts/README.md`, the evidence table |

A test ([`test_development_doc.py`](../python/tests/test_development_doc.py))
keeps this table equal to the registry's `TABLES`.

### Sources a pull request regenerates

These are committed: a pull request that changes what they are generated from
writes them again and commits the result.

| Files | Written by | After a change to |
|---|---|---|
| The lowerings and the SQL lifts, Lean modules with their proofs | `poe regen-lowering`, `poe regen-lift` | what [proofs.md, Generated modules](proofs.md#generated-modules) lists for each module; also when a build fails in them or their golden test changes |
| `core/Sverify/Core/CaseTable.lean` and `python/src/sverify/_case_tables.py` | `python -m sverify_dev.case_mapping --write` | the probed case tables (`engines/case-differences.json`) |
| `python/src/sverify/_lean_tables/` (`options.json`, `functions.json`, `black-boxes.json`, `issues.json`, `lowering-table.json`, `lift-table.json`), the snapshot of Lean's tables Python reads | `poe regen-lean-tables` | the options, the profiles' choices, the function rows or the black boxes in Lean, and after every `poe regen-lowering` or `poe regen-lift`: until then the writers and the SQL lift use the committed templates with a newer checker |
| `engines/snowflake/src/sverify_snowflake/_lean_table.json`, the functions, settings and clock of Snowflake's Lean entry | `poe regen-snowflake-table` | `engines/snowflake/Sverify/Snowflake/Tables.lean` |
| The axioms column of [trusted-base.md](trusted-base.md) | `poe regen-trusted-base`, after a checked build | a theorem's axioms |
| `catalogue/status.json`, the results `tests/test_catalogue.py` expects | `python -m sverify_dev.catalogue --write` | a catalogue query or the coverage |
| The replay ledgers | the `Regenerate` workflow, below | the replays' outcomes |

The Lean regenerations cap Lean at 8 GB (`-M 8192`; the lowering's search
peaks near 7.4 GB), so they run on a GitHub runner or on homelab. A build
only checks the generated modules, and checks their proofs only with the
lakefile's `check_generated` option on (`engines/Sverify/Engines/Generated.lean`;
`lake -R -Kcheck_generated=true build`): `poe check-proofs`, CI, the Wheels
workflow and the wheel's build hook turn it on. A change to a generated
module, `Profile.duckdb` or the generators' tactics needs that checked build:
CI runs it, and so does the `Regenerate` workflow's `check-proofs` task. CI
then builds the library once more with the proofs left out, as a plain
`lake build` does: an `#eval` over the generated entries stops there, and
`#eval!` runs. Lake
keeps the setting of the last `-R`, so after one of those, `lake -R build` is
quick again.

The `Regenerate` workflow
([`regen.yml`](../.github/workflows/regen.yml)) runs the jobs that write
files back into a branch on a GitHub runner, for a pushed branch:

```bash
# skip: starts a workflow run on GitHub
gh workflow run regen.yml -f branch=claude/my-branch -f task=regen-lift
gh run list --workflow regen.yml --json databaseId,displayTitle \
  --jq '.[] | select(.displayTitle == "regen-lift on claude/my-branch") | .databaseId'
```

| `task` | Runs |
|---|---|
| `regen-lowering`, `regen-lift`, `regen-lean-tables`, `regen-snowflake-table` | The poe task of that name |
| `check-proofs` | The full checked build, `lake -R -Kcheck_generated=true build --wfail`; it writes nothing |
| `spark-ledgers` | `poe replay-spark --write`, then `poe replay-spark --engine --write` on Spark |
| `polars-ledgers` | `python -m sverify_dev.polars_tests --write` |
| `duckdb-ledgers` | `python -m sverify_dev.slt`, then `python -m sverify_dev.duckdb_replay --write` for the benchmarks |

`-f args=…` passes files, modules or areas to a ledger task; without it the
task re-records everything. Each run is named after its task and branch, so
`gh run watch` takes the id the second command prints. The run commits what
changed to the branch in one commit, with `git diff --stat` in the run's
summary, and pushes nothing when nothing changed. It leaves out the facts
READMEs' tables the `Generated files` workflow writes. It refuses main,
`release/*`, `published` and `docs-versions`, and one branch runs one task at a time.

The push uses a GitHub App's token, so the pull request's CI starts on it.
The App's client id and private key are the repository secrets
`REGEN_APP_CLIENT_ID` and `REGEN_APP_PRIVATE_KEY`, and the App needs write
access to contents. Without them the run pushes with `GITHUB_TOKEN`, which
starts no CI, and warns: the checks then run on your next push.

Homelab runs the same jobs (`homelab-run --detach`); pick whichever is free.

A replay's job fails on a new disagreement or on a stored agreement that is lost. An agreement
that the ledgers don't hold yet only gives a warning on the run, with the command that stores it.
Until it is stored, the job stays green if it is lost again, so store it in the pull request that
gains it.

### Scripts on a GitHub runner

The `Script` workflow ([`script.yml`](../.github/workflows/script.yml)) runs a
script you give it, for the work homelab has no slot for: a random search split
into shards, a replay, a comparison of two checkers. It reads `ref` (a pushed
branch, tag or commit), `script` (its text, at most 64 KB), `language` (`bash`
or `python`), `checker` (`none`, `ref`, or `both` with `other_ref`), `shards`
(1 to 10) and `timeout` (minutes, at most 300).

It runs only on a branch named `script-run/...`, which `gh-run` makes from
main's head for each run and deletes when the run has ended. A run writes its
caches in the scope of the ref it started on, and CI and the release's wheels
read those of main, the release branches, the merge batches and the tags. The
plan job refuses any other ref before the code of `ref` runs, and `ref` itself
may be any branch, tag or commit of ours.

The `gh-run` driver in `~/Projects/agentic-tools/drivers` starts it, waits at
most one check a minute and downloads the results:

```bash
# skip: starts a workflow run on GitHub
gh-run --ref claude/my-branch --checker --shards 8 -- 'python scripts/search.py'
gh-run --attach 51838913578   # a run started with --detach
```

Each shard runs the script with `SHARD` (from 0) and `SHARDS`, so a random
search splits by seed, and `RESULTS`, a directory whose files come back as the
artifact `results-shard-N`, kept for three days. With a checker the script also
gets `CHECKER`, the `substrait-check` built from `ref` (from CI's cache, or
`lake build`; `CHECKER_OTHER` for `other_ref`), and `uv sync --locked` has run.
The tail of each shard's output goes to the job summary.

The runs are public, as the repository is: so are the script, its log and its
artifacts. Put nothing in them about Snowflake's or Fabric's behaviour, and no
private notes, paths or personal details. A runner's timings vary, so
timings are taken on homelab. The workflow has no secrets and no environment,
reads contents only and saves no cache; the script reaches the shell through a
file, never through `${{ }}` in a command. Only someone with write access can
start it.

To leave job slots for CI, the plan job refuses a run while two others are active,
or when the active runs' shards together would pass 12. Start the next run when
one ends.

### Which runs where

| Work | Where |
|---|---|
| Edits, `poe test`, lint, typecheck, one Lean file | Laptop, in its two slots |
| A pull request's checks | CI |
| A regeneration, or a ledger's re-recording | `regen.yml`, or homelab |
| A script, a search or a comparison that needs no private evidence and no timing | `script.yml` when homelab's slots are taken |
| Benchmarks, probes, long fuzzing and checker runs, timings, and anything that reads private evidence (Snowflake, Fabric) | Homelab |

## Lean rules

- No `native_decide` and no `sorry`; `decide` only on small terms.
- `#print axioms` of a changed theorem stays as it was, or the pull request
  says why.
- A theorem is never weakened to pass. A false statement is reported with
  the corrected one, its side condition named as a predicate, as [#899](https://github.com/AlexanderNenninger/sverify/issues/899) did.
- The reference semantics (`Rel.eval`, `Rel.Allowed`,
  [core-semantics.md](core-semantics.md)) changes only through a recorded
  decision ([decisions.md](decisions.md)).
- Where the reference leaves a choice open (tie order, float sums), prove
  membership in `Allowed`.
- CI builds with `--wfail`, so a warning fails it. A new module gets its line
  in [proofs.md](proofs.md) (`tests/test_proof_map.py`).

[core-semantics.md](core-semantics.md) says what belongs in the core and what
in a profile, and [the prove-lean skill](../.claude/skills/prove-lean/SKILL.md)
has the workflow.

## When a fix changes a stored result

A sink records a digest of its node's plan and of `MEANING_CHANGES`
(`python/src/sverify/incremental.py`). A change that makes an unchanged plan
compute another result, a decision or the fix of a wrong lowering, adds an
entry there, in the same pull request as the fix, and the stored nodes that it
can move are computed again at their next refresh.

`MEANING_TESTS` says of an entry whether it can move a plan, read off the plan.
Such an entry is narrow: it goes into the digest of the plans it can move, and
every other node resumes. An entry without a test has every node computed
again. A node that can't be computed again, since it dropped final time buckets
or its source no longer has the old rows, stops with a message instead, so keep
the test as narrow as its reason allows.

If the fix changed one engine's results alone, `MEANING_ENGINES` names that
engine, and a node that runs on another resumes. The engine stays out of the
digest, so moving a node between engines doesn't change its plan.

The test may err only towards yes. Count every function whose result the change
can move, also one that the model or a writer computes through the changed one,
and say why in one line. Leave the test out where that line can't be written:
the entry then moves every plan, which is safe. A released test is never
changed, and the entries stand in the same order on `main` and on a release
branch: otherwise a stored node's digest is found by no later release. Correct
a test with a new entry.

## Adding a function, a fact or an engine

- A function, a coverage case or a lift rule: [the add-function skill](../.claude/skills/add-function/SKILL.md).
- An engine's behaviour, probed or read: [the engine-fact skill](../.claude/skills/engine-fact/SKILL.md),
  and [engines/README.md](../engines/README.md) for how facts are judged.
- A workaround for another project's bug: [the upstream-bug skill](../.claude/skills/upstream-bug/SKILL.md).
- An engine: a package in `engines/<engine>/` with its profile, facts and
  lowering ([engine-profiles.md](engine-profiles.md)), and its tests as a
  `test-<engine>` task.

## Wheels

`uv build python --wheel` builds a wheel for the current platform. It bundles a
stripped `substrait-check`, so installing it needs neither Lean nor elan. The
[Wheels workflow](../.github/workflows/wheels.yml) builds and tests wheels for Linux
(x86_64, aarch64) and macOS (arm64). The whole suite runs on the x86 Linux wheel. The
others run the tests marked `platform`, whose result can differ by operating system or
processor: `PLATFORM` in [_suite.py](../python/tests/_suite.py) lists their modules, and a
single test elsewhere carries `@pytest.mark.platform`. A `v*` tag that matches the
version in `python/pyproject.toml` also publishes them to PyPI. Each night,
when `main` has changed, it publishes them as the
[`nightly` pre-release](https://github.com/AlexanderNenninger/sverify/releases/tag/nightly)
([python/README.md](../python/README.md) shows how to install them). Start one by
hand on `main` with `gh workflow run wheels.yml -f nightly=nightly`.

`uv build python` also builds the sdist. It contains the Lean project under
`lean/`, and `uv build` makes the wheel from it, so the sdist is checked on
every build. Installing from the sdist (on a platform without a wheel) needs
elan; the build hook runs `lake build` there.

To run your own scripts with the package available, from the project root:

```bash
# skip: runs the reader's pipeline
uv run --project python python my_pipeline.py
```

## The docs site

`poe docs-build` builds the docs site of the current tree with
[Great Docs](https://posit-dev.github.io/great-docs/) into
`python/great-docs/_site`. The [Docs workflow](../.github/workflows/docs.yml)
builds the published site, which has a version per minor release (its newest
patch) and one for `main`, "dev", with the latest release at the root and a
selector in the navbar. `python/scripts/ci/docs_versions.py` builds each
version from its own tag, with the brand of the current tree, and puts the
versions together (`poe docs-build-versions` runs it locally). Great Docs
would build every version from the current tree
([GD-1](upstream/bugs/GD-1.json)).

The built versions are kept on the `docs-versions` branch, so a run builds
only what the branch lacks: "dev" on a pull request or a push to `main`, the
new release once the Wheels run of its `v*` tag ends. A deploy lists only
the releases PyPI serves, so a tag whose upload failed never becomes the
site's latest version. Only the workflow's deploy job writes the branch,
one commit per deploy (after a tag's Wheels run, or a run started by hand),
and never force-pushes it. Never edit it by hand. A run started by hand with
`rebuild: true` builds every version again, for a change to the brand or to
the build itself:

```bash
# skip: starts a workflow run on GitHub
gh workflow run docs.yml -f rebuild=true
```

## Troubleshooting

- `poe: command not found`: call `.venv/bin/poe`, or install poe with
  `uv tool install poethepoet`.
- `lake: command not found`: open a new terminal, or call `~/.elan/bin/lake`.
- `no configuration file …lakefile`: run `lake` from the project root, where
  `lakefile.lean` is.
- `… does not exist` for a notebook or `--project` path: those paths are
  relative to the project root, and `python/` is not the root.
- `poe doctor` says the checker is older than a Lean file: `poe build-checker`.
