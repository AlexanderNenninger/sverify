# Notes for Claude

## Every PR leaves its area faster and simpler

Each pull request comes with two improvements in the area it touches,
beside its main change: one to performance and one to code quality.

Performance, one of these:

- Faster development: a quicker or leaner build, test, proof or check. For
  example, a slow test made cheap, a `decide` replaced by reflection, a
  smaller generated module or a cached step.
- Faster at runtime: sverify running faster or in less memory for its users.
  For example, a smaller written plan, a cheaper proof, less data read or a
  lower peak.

Code quality, one of these:

- Simpler code:
  - less code for the same behaviour, such as dead code, a duplicate helper
    or a table kept in two places;
  - fewer special cases, such as engine shims, refusals, per-engine
    branches, strict xfails or flags;
  - one source of truth, a fact written once and derived where it's needed.
- Stronger proofs:
  - fewer assumptions: a hypothesis dropped, a trusted axiom proved, or a
    side condition made a decidable check;
  - one general lemma in place of several;
  - a type that rules out a wrong state.
- Better structure:
  - uniform terminology and API: one name for one concept across Lean,
    Python, docs and messages, and one shape for calls that do alike
    things (parameter names, order, return types);
  - a public API with fewer names or parameters;
  - less import fan-in, or a cycle broken;
  - a large module split along its seams. A split counts only when the file
    has more than 1,500 lines and each part keeps at least 300. Tiny
    modules don't count.

Measure both, before and after, and put the numbers in the PR body under
"Improvement", one line for each. Count lines, shims, xfails, hypotheses,
axioms, public names, names for one concept, seconds or bytes, whichever
fits. Keep them in the code the PR already touches, so they don't collide
with other sessions' work. A PR that touches nothing measurable (docs,
facts, ledgers) says so instead, and a PR whose area has no runtime or
build cost to cut says which of the two it couldn't find.

Behaviour stays the same: an improvement changes no result and weakens no
proof. Shorter must also stay clear. Golfed code or a cryptic proof doesn't
count.

## Before you push: the four commonest causes of wrong results

These caused 248 of the 330 bugs in which somebody saw wrong rows or a false
proof (October to December 2026). Do the ones your change touches, and put what
you looked at in the PR body under "Neighbours". The reviewer checks that list.

- **State or a guard in a refresh, sink or source:** write down what happens
  when the commit lands and then raises, the job restarts, a second job commits
  in between, the source is replaced, and rows expire. New stored state also
  names each path that must carry it, rollback included. Test the two likeliest;
  start from `test_sink_two_jobs.py`, `test_two_jobs_cursor.py` or
  `test_retention.py`. Why: 25 % of wrong results, such as #5412.
- **A belief about an engine, SQLGlot, Ibis or a file format:** run it on the
  pinned version before you code on it, also nested in itself, on NULL, and on
  the narrowest and widest type. An engine's answer becomes a fact (the
  `engine-fact` skill). Why: 22 %, such as #5352.
- **Code that reads SQL, a plan, a contract, a schema or a setting:** refuse
  every part it doesn't read, and test one such part. `sql_lift/arguments.py`
  is the pattern. Why: 16 %, such as #5973.
- **A fix or a new check:** `git grep` the rule and list each other place that
  needs it: `Report.run`, first build, refresh, restart and `to_sql`; SQL lift
  and Ibis producer; each engine's writer. Fix them in the same PR or name the
  issue, and test the fix on an empty and a NULL value. Why: 12 %, such as #5207.

## Running QA

The poe tasks, what each costs and where it runs are in
[docs/development.md, Tasks](docs/development.md#tasks). `poe qa` runs
everything and is slow on this laptop. CI warns, and never fails, on a Lean
module over its build target or a slower checker: the PR body explains the
cost ([docs/build-performance.md](docs/build-performance.md)).

Run expensive tasks through the drivers in `~/Projects/agentic-tools/drivers`
(`capacity`, `local-run`, `lean-check`, `homelab-qa`, `homelab-run`, its
README); they apply the capacity rules below.

Locally, run `poe test`, the fast set on 2 workers; leave the full suite to
CI.

Before every push, run the cheap checks: `poe fmt` (ruff's fixes
and formatting, also of the notebooks), then `poe lint` and `poe typecheck`
(pyrefly). They take seconds and catch what CI's `static` job would fail on.
Call them as `.venv/bin/poe …` from the root (or `.venv/bin/ruff`, `.venv/bin/pyrefly`):
a plain `uv run` may rebuild the package, and its build hook runs a full
`lake build` that races any build already running. poe runs its tasks in the root
`.venv` (`[tool.poe]` in the root `pyproject.toml`, a uv workspace), which never rebuilds. A worktree without a venv can use
another worktree's tools. A push that changes Lean also builds with
`lake build --wfail` first.

On a pull request CI runs the cheap set: `static`, the Lean build when Lean
changes, and the tests the change can affect. The slower jobs (such as the replays,
notebooks, `bench`, `template`, `dbt`, `outside-repo`, `evidence`) run there
only when their own files change, and gate in the merge batch, which runs
everything. `gh workflow run ci.yml --ref <branch> -f pr=<N>` runs everything
on a pull request's merge with main. Merge batches,
release branches, retargets and pushes to main run everything, except a push
to main whose tree a pull request's run already tested, which runs `static`
only. The header of `.github/workflows/ci.yml` describes the rules, which
come from the tables of `python/scripts/ci/changes.py`. `poe ci-changes`
prints the jobs a pull request from your branch runs.

A pull request into a branch other than main or a release branch (a stack)
runs `static` only and its `qa` fails; retargeting it to main starts the
full run (`.github/workflows/retarget.yml`). The Wheels workflow runs its
wheel tests on release branches, tags, merge batches and its schedule. Docs
builds on a pull request only when the site's files change, so a docstring
that breaks the API reference shows on main.

When the packaging, the tests or a data file of the package change,
`outside-repo` runs one case of each fast test from a copy of the tests
outside the repository; the nightly Wheels run tests every case there
(`python/scripts/release/wheel_tests.sh`). A test that reads repository
files (docs, the catalogue, facts, Lean sources) carries `needs_repo`
(`tests/_repo.py`); a test dependency the package doesn't bring goes into
that script's list, or the test uses `pytest.importorskip`. Run it locally
with `poe test-wheel --editable python --fast`.

### Releases

Main never freezes for a release. A release is cut as a branch,
`release/<major>.<minor>`, which CI treats like main; the version bump, the
release's fixes and the tag happen there, and the branch is merged back into
main afterwards (`.claude/skills/release-sverify/SKILL.md`). Keep merging into
main meanwhile.

### Runner slots

GitHub runs at most 40 jobs at once for this repository (the owner's
GitHub Pro plan; macOS jobs at most 5), and a full CI run is about 25. Every
push to a pull request queues a new run, so two runs at once fill it and
many open pull requests wait on each other.

- Merge main into your branch only when the pull request conflicts, or when
  the coordinator asks before merging it. Merging main after every push
  restarts the whole run for nothing.
- Push finished work in one push, not a commit at a time while CI runs.
- The coordinator merges through batches: green pull requests merged into
  one branch, one CI run, then merged into main. A push to main whose tree
  a passing pull request run already tested runs `static` only (the header
  of `ci.yml`). Docs builds on a pull request only when it changes a file
  the site reads.

### Check capacity before expensive tasks

Several agents often work at once, and together they have crashed the
laptop. Start an expensive task (`poe qa`, `lake build`, the full pytest
suite, notebook runs, wheel builds) only when the machine it runs on has
spare capacity. This applies to the laptop as much as to `homelab`. On the
laptop, two slots of about 3.5 GB decide, and on homelab three (below). A
run takes an exclusive `flock` on its slots and holds it until it ends; a
load check alone is racy, since several sessions pass it before any of them
has started.

- **Laptop** (10 cores, 16 GB RAM): two slots, taken by the `local-run` and
  `lean-check` drivers (`~/Projects/agentic-tools/drivers`; macOS has no
  `flock`, so they use the system `python3`). `lean-check` and `poe test` or
  `pytest -n 2` take one slot (`local-run --slots 1`, the default), a full
  `lake build` two (`--slots 2`). Benchmarks and long checker runs stay on
  homelab. A run that finds the slots taken exits 75 and names the holders;
  `--wait` queues. Once it holds its slots it still needs a 1-minute load of
  at most 6 and 30 % of memory free (`uptime`, `memory_pressure | tail -1`),
  checked inside the lock. `capacity local` lists holders and waiters.
- **Long checker runs never run on the laptop.** A `substrait-check` that works
  through many plans (`snowflake_plan_fuzz compare`, replays, fuzzing) can
  grow past the laptop's memory in seconds, while the load average stays low.
  On 2026-11-07 one reached 23 GB and hung the laptop twice (#1074). Run
  these on homelab under `homelab_qa.sh`'s memory cap. Locally, run only a
  small slice, one plain checker call at a time, under a watchdog that kills
  a checker above 4 GB of RSS: macOS refuses `ulimit -v`.
- **homelab**: see below.

Editing a member's `pyproject.toml`, the root one, or `uv.lock` makes the next `uv run` rebuild
the package, and its build hook runs a full `lake build`. After such an
edit, run tools through the root `.venv/bin/` directly, or check capacity
first as for any build.

Check capacity again before each further expensive task, also one of your
own beside another. `poe test` caps itself at 2 workers; `poe test-all` and the per-backend tasks
use `pytest -n auto`, which takes every core. On the laptop, run pytest
directly with `-n 2` instead.

For long QA runs, use `homelab` (`ssh -o BatchMode=yes homelab`, over
Tailscale; Pop!_OS, 12 cores, 15 GB; elan and uv in `~/.elan/bin` and
`~/.local/bin`, which a non-interactive `ssh` does not put on `PATH`). It
has no GitHub push credentials, so push your branch first, then run, in the
background, from the repository root:

```bash
ssh homelab 'bash -s -- <branch>' < python/scripts/ci/homelab_qa.sh
```

The `homelab-qa` driver sends main's copy of this script, and `homelab-run`
runs any other long job there (regens, re-recordings, bisects, profiles) in a capped
`/tmp/substrait-lean-run-*` directory. An attached run ends with its ssh
connection, so start anything longer than a few minutes with
`homelab-run --detach` and follow it with `homelab-run --attach ID`, which
can be repeated after a drop. A session that wants to be woken when the run
ends starts the attach as a background task.

Jobs that write files back into a branch, the Lean regens and the replay
ledgers' re-recordings, run either way: on homelab, or on a GitHub runner
through the `Regenerate` workflow (`gh workflow run regen.yml -f branch=…
-f task=…`, [development.md](docs/development.md#generated-files) lists the
tasks), which commits the result to the branch. Pick whichever is free.
Benchmarks, probes, long fuzzing and checker runs stay on homelab.

The script clones the branch into `/tmp/substrait-lean-<uuid>`, reuses a
warm Lean build, runs `poe qa` (or the poe tasks named after the branch)
under memory caps, and deletes the directory at exit. Its header documents
its options. Several agents and the user's own services share the box, and
two uncapped runs once hung it. Homelab has three slots of about 4 GB:
light runs take one, builds two, regens three, benchmarks all. A run takes
an exclusive `flock` on its slots (`~/.substrait-lean/slots/`) and holds it
until it ends; the kernel frees it on exit, crash or kill. A load check was
racy: on 2026-11-18 five sessions passed it within 16 seconds, and five Lean
builds took the box to load 118. The script exits 75 and names the holders
when the slots are taken, and `--wait` (before the branch) queues for them. A
run that needs several slots goes before smaller runs that arrive after it.
Once it holds its slots it still needs 6 GB available and a 1-minute load of
at most 8 (the user's services share the box), checked inside the lock.
`--slots N` and `--exclusive` choose the weight (the script's full `poe qa`
takes 2, a light task `--slots 1`); `homelab-run` has the same options. `capacity homelab` lists the holders and waiters.

On homelab, a light run of at most 2 GB takes half a slot (`--slots 0.5`).
`--urgent` goes before all waiting runs; only the coordinator says which run
may use it.

When homelab's slots are taken, a script that needs no private evidence and
no timing runs on GitHub's runners: `gh-run --ref BRANCH --checker --shards 8
-- 'CMD'` starts the Script workflow (`.github/workflows/script.yml`), waits
and downloads the results. Its scripts, logs and artifacts are public:
nothing about Snowflake's or Fabric's behaviour, no private notes or paths.
It runs at most 10 shards, and the workflow refuses a run while two others
are active or past 12 shards together, to leave CI its jobs. Timings stay on
homelab.

- **Three slots.** A `/tmp/substrait-lean-*` directory means a run is going.
  Long jobs that aren't QA (a replay, fuzzing) go through `homelab-run`
  and take a slot too. The chaos run (the `chaos-run` skill) takes none.
- **Cap workers** with `PYTEST_XDIST_AUTO_NUM_WORKERS=2`, the script's
  default, and run under `nice -n 10`.
- **Never use sudo there,** not even `sudo -n`. Nothing in QA needs root;
  if something seems to, stop and ask the coordinator.
- **Clean up:** delete your directory when the run ends, also when it fails.
  Stop a run by PID (SIGTERM to the script's bash), never `pkill -f` over
  `ssh`: the pattern matches the `ssh` command itself. A crashed session can
  leave a directory behind; if no process uses it, remove it.

## Working beside other sessions

Several Claude sessions work in this repository at once, steered by a
coordinator session that assigns work and merges PRs through batches.

- **Stay in your task's files.** If something outside them needs changing,
  tell the coordinator instead of changing it; another session may own it.
- **At most three sessions build or test at once.** The coordinator holds
  the rest; seven parallel Lean builds once took the Claude app down.
- **Report, don't wait silently:** message the coordinator when a PR is
  ready, when you're blocked, or when a planned step turns out wrong.
- **Look up a decision in the ledger** (`docs/ledger.md`, from
  `docs/decisions/<id>.json`) before asking who decided what. A new D-number, a
  theory advisor's ruling or a maintainer's ruling gets its entry there,
  with `supersedes` and `superseded_by` set on both sides;
  `python -m sverify_dev.decisions` checks them. A maintainer's ruling on
  process or tooling, or one with sensitive details, goes into the ignored
  `docs/decisions/private/` instead.
- **Shell loops that wait on another process** match by PID. A `pgrep -f`
  pattern also matches the shell running it, and waits forever.
- **After resolving a merge conflict,** run the tests of every file you
  resolved, not only your own change's. A resolution can drop the other
  side's code silently (#1066 lost a flag that way), and a Hypothesis case
  it breaks is saved and then fails on every branch.

## Lean proofs

### The design, in one picture

[docs/core-semantics.md, Terminology](docs/core-semantics.md#terminology)
states the design. Hold this summary before touching the Lean sources.

- The core (`Rel.eval`, `Rel.Allowed`, the options) is an abstract machine
  that runs no plan. Every point where engines or Substrait differ is an
  open option, so narrowing the options simulates every supported
  behaviour, and a profile is the core with its options narrowed.
- The reference profile (`Profile.reference`), separate from the core and
  belonging to no engine, is the one plans are verified under. It raises on
  the edge cases where engines disagree, and where it picks a value it picks
  one every engine gives natively or with a cheap shim.
- Engine profiles (`Profile.duckdb`, Polars, Spark) state what each engine
  computes, from `engines/<engine>/facts/`. They are siblings: none refines
  another or the reference. `Profile.substrait`, the YAMLs' own looseness,
  is a sibling of the same kind, and it and the reference don't refine each
  other, since the reference overrides Substrait in places. A verified plan
  reaches an engine through its lowering, shimmed only on the reference's
  value choices, and `Engine.Sound` evaluates the lowered plan under the
  engine's profile.

What goes into the core. The core is the idealised setting and holds no
engine-specific workaround: no shim, no engine's quirk, no version-specific
behaviour, no branch on an engine's name. A behaviour enters the core only
as an option, and only when a tier-1 engine (DuckDB, Polars, Spark) needs
that option for its plans to be checkable, that is, when without it the
core could not state what that engine computes. Then the option is added
once, for every engine, with the reference's value for it recorded as a
decision. Everything else lives in the profiles: a single engine's
behaviour in its profile and facts, a translation in its lowering, a
compensation in its shims. If a change to `Rel.eval` or `Rel.Allowed`
mentions an engine, it is in the wrong place.

Two consequences. An engine's profile is an engine fact, never a choice:
defining one as `Profile.reference` states a verification semantics, not what
the engine computes, and a theorem over it says nothing about that engine. And
a user-facing semantics
(`semantics="duckdb"`) is a choice of profile to verify under, a different
role from the engine profile the lowered plan runs under, even when the
two profiles share a name.

### The rules

[docs/development.md, Lean rules](docs/development.md#lean-rules) holds them,
and the `prove-lean` skill has the workflow.

## Engines

DuckDB, Polars and Spark are the 1.0 engines, and Snowflake support is out of
tree; sverify no longer supports DataFusion. Lean's model is the reference, and DuckDB is the
default oracle where tests compare against an engine.
Snowflake's facts are private (the `engine-fact` skill says where).

## Skills

Task recipes live in `.claude/skills/` and load when needed: `add-function`
(functions and coverage cases; older comments call it CLAUDE.md's "Adding
functions"), `engine-fact` (formerly "Engine facts"), `upstream-bug`,
`upstream-report`, `prove-lean`, `chaos-run`, `query-semantics`,
`release-sverify`, `create-pull-request` (branch, checks, `Fixes #N`, the
review), `mergeq` (the labels, admission, refusals and batches),
`measure-quality` (the dated quality snapshot and its trend) and
`write-docs` (any change to a README, `docs/`, the tour's markdown cells or
a docstring).

## sverify-dbt

`dbt/` holds `sverify-dbt`, a package of its own on sverify's public API: it
checks a dbt project's tests and contracts (#177). It is released with
sverify at the same version, pinning `sverify==<version>` (#732; the release
skill bumps both), and its CI job (`dbt`) runs when `dbt/`, `python/` or the
Lean sources change. Where it needs something sverify's public API lacks, the
addition goes into sverify, and `dbt/API-NOTES.md` records it.

## Notebooks on molab

The README's molab links open `notebooks/` on the `published` branch (from
`docs/notebooks/` on `main`), not on
`main`: molab reads notebooks straight from GitHub, and `main` runs ahead of
PyPI. After the PyPI upload of a `v*` tag, the `publish-notebooks` job of
`.github/workflows/wheels.yml` rewrites each notebook's PEP 723 header with
`python/scripts/release/publish_notebooks.py` (it drops the `[tool.uv.sources]` path to
`../python` and pins `sverify[...]==<version>`), runs each one against the
release, and commits the result to `published`, one commit per release. Never
edit or force-push `published`. To republish a release, start the workflow by
hand with `notebooks: <version>`; `dry_run: true` runs this ref's notebooks
against that version without pushing.

## Generated files

Never commit the tables `main` keeps, and commit the generated sources a
change needs: [docs/development.md, Generated files](docs/development.md#generated-files)
lists both, with their commands and where the Lean regenerations run.

## Voice

The READMEs, `docs/`, the tour's markdown cells and the docstrings share one
voice: light, direct and concise, in line with Google's developer
documentation style. Explanation and reference pages make sverify the
subject; how-to pages, tutorials and quick starts address the reader as
"you", in the present tense, with imperative steps and complete examples. No
bold, emojis, exclamation marks or opposing pairs; claims link to their
support. The
`write-docs` skill (`.claude/skills/write-docs/reference/voice.md`) holds the
full rules, the notebooks' opening and closing, and the workflow; load it for
any docs change.

## Changelog

Don't edit `docs/CHANGELOG.md` in a feature PR: parallel PRs all conflict at its top.
Add one file to `docs/changelog.d/` instead (see its README). The release folds the
fragments into `docs/CHANGELOG.md`.


