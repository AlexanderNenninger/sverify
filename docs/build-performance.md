# Build performance

Every session waits on the Lean build, so its time and memory are measured
per module and reported in CI against a budget. The budget is a target: it
never blocks a pull request, and a pull request that exceeds it says why in
its body.

## The method

Lake runs `lean` from the sysroot it finds through `LEAN_SYSROOT` (with
`LAKE_OVERRIDE_LEAN=true`). [`python/scripts/lean/lean_timings.py`](../python/scripts/lean/lean_timings.py)
`sysroot` makes a copy of the toolchain's sysroot from symbolic links, whose
`bin/lean` runs the real `lean` under `os.wait4`. It writes each module's exact
CPU time (user and system), wall time and peak RSS as one JSON line to
`$LEAN_TIMINGS`. The build is the same build, with the same arguments and
outputs.

```bash
# skip: builds or tests the repository, which needs elan and takes minutes
python3 python/scripts/lean/lean_timings.py sysroot /tmp/lean-sysroot
LAKE_OVERRIDE_LEAN=true LEAN_SYSROOT=/tmp/lean-sysroot LEAN_TIMINGS=t.jsonl lake build
python3 python/scripts/lean/lean_timings.py report t.jsonl          # by time, by RSS, the critical path
python3 python/scripts/lean/lean_timings.py check t.jsonl           # against the budget
python3 python/scripts/lean/lean_timings.py replay t.jsonl --out isolated.jsonl
```

- Cold: a build from an empty `.lake`, Lake's parallelism on. Its numbers
  include the other modules' contention.
- Isolated (warm): `replay` compiles each recorded module again, alone, its
  imports built and its outputs thrown away.
- The critical path is the longest import chain by time. No parallel build
  is shorter.
- Generated proofs off is a plain `lake build`; on is
  `lake -R -Kcheck_generated=true build` (`engines/Sverify/Engines/Generated.lean`).

To find what a slow module spends its time on, put
`set_option profiler true` (and `set_option profiler.threshold 200`) above
the slow declarations and build the one file:
`timeout 600 lake lean <file> -- -M 3072` (`lake env lean` resolves
`Sverify.Engines.*` in the core's build, with two packages under `Sverify/`).
A generated module's entries are proved only with `check_generated` on.

The generated entries grow with functions × engines × settings: a lowering
per engine, each proved entry by entry, for one probed minor of each engine at
1.0 ([D70](decisions.md#d70-engine-versions-probed-in-range-out-of-range)) and
DuckDB's default settings only. A function whose profile row is the
reference's needs the identity template, proved once per profile
(`Profile.duckdb_un_same` and its siblings): the generated lowering writes no
entry for it, only the table's arm. Generating the lifts' entries only where
a profile differs, and a reflective checker in place of per-entry `simp`,
remain [#2529](https://github.com/AlexanderNenninger/sverify/issues/2529).

## The budget

[`python/scripts/lean/lean-budget.json`](../python/scripts/lean/lean-budget.json) holds a ceiling per
module, 1.5 times its measured CPU time and peak RSS, at least 30 s and
1.5 GB, and a default for modules it doesn't list. The measurements are the
slowest of several runners, since CI's CPUs differ: the same module's CPU time
varies by up to 2.5 times between them (AMD Genoa, Intel Sapphire Rapids and
AMD Milan on AWS and GitHub,
[#1865](https://github.com/AlexanderNenninger/sverify/issues/1865)). No
fixed benchmark scales with that, so the CPU ceilings are loose by design: a
module rebuilt unchanged never warns, and a regression shows when it is large,
about 1.5 times on the slowest runners and more on the fast ones. RSS doesn't
depend on the runner. The
[Lean budget workflow](../.github/workflows/lean-budget.yml), run by hand,
builds every module cold three times on GitHub's runners for `write-budget`.

CI's `lean` job builds
through the timing sysroot and runs `check` on the modules it rebuilt: the
others came from the cache, unchanged with everything they import. A module
over its ceiling is a warning on the job, naming the module, its time or
RSS and its ceiling, and a table in the job's summary, beside the report; the
`lean-timings` artifact has the records. The job passes either way.

A module over its ceiling gets cheaper in the same PR where that is cheap.
Otherwise the PR body says why it costs more, and its line in the budget may
go up. After a PR that makes modules cheaper, a run of the Lean budget
workflow and `write-budget` over its artifacts lower the ceilings.

CPU time on CI depends on the runner. The `lean` job runs on GitHub's
`ubuntu-latest` and on self-hosted AWS spot instances of several types, and
the same module's CPU time differs between them by a factor of about two. The
`lean-timings` artifacts of 34 runs that rebuilt DuckDB's generated modules,
from 2026-11-09 to 2026-11-19, with the modules unchanged since 2026-11-11:

| module | runs | min CPU s | median | max | max/min |
|---|---:|---:|---:|---:|---:|
| `Sverify.DuckDB.LoweringOn.Arith` | 34 | 241 | 328 | 558 | 2.32 |
| `Sverify.DuckDB.Lift.Duckdb.Arith` | 34 | 188 | 262 | 418 | 2.22 |
| `Sverify.DuckDB.Lift.Duckdb.Compare` | 34 | 112 | 162 | 248 | 2.21 |
| `Sverify.DuckDB.LoweringOn.Guards` | 34 | 124 | 146 | 236 | 1.90 |
| `Sverify.DuckDB.LoweringOn.Integers` | 34 | 57 | 82 | 124 | 2.18 |
| `Sverify.DuckDB.LoweringOn.Math` | 34 | 43 | 60 | 103 | 2.40 |

The spread has no trend over those ten days: the highest values come on
2026-11-11 as on 2026-11-19. A warning on one of these modules, with the
module and its imports unchanged, comes from the runner; the ceilings came from
the faster runners. Comparing a module's CPU time with another module's on the
same run would remove the runner's effect
([#1865](https://github.com/AlexanderNenninger/sverify/issues/1865)).

## The checker's speed

The build budget covers the proofs; a second check covers the checker they
compile to.
[`tests/checker-speed/requests.jsonl.gz`](../tests/checker-speed/requests.jsonl.gz)
holds the slowest checker request of each catalogue query and kind of
request (its flags) among those that take at least 5 ms: 118 of the
catalogue's 1600 requests, from 91 queries, 91 of them `--contract`. They
were recorded on 2026-12-12 with the fields `verify` sends today. One request
per query and kind keeps the replay short: the 442 requests over 5 ms took
four times as long to replay and repeat the same code paths. The file also has
two requests with deep plans, since the catalogue's plans are shallow: a
maintained covariance of doubles, and 40 steps that each read a column of
`NULL`s. [#5903](https://github.com/AlexanderNenninger/sverify/pull/5903)
made them 4.1 and 10.8 times as slow, and the other 118 together 1.02 times
([#6237](https://github.com/AlexanderNenninger/sverify/issues/6237)). On a pull request that changes a Lean input, CI's `checker`
job replays them through `--serve` against main's `substrait-check` and the one
it just built. It interleaves them request by request over five rounds and takes
each request's fastest round
([`python/scripts/lean/checker_speed.py`](../python/scripts/lean/checker_speed.py)). A request that
takes 1.3 times as long, or the whole set 1.1 times, is a warning on the job
with its ratio, and the job's summary has the table of the slowest ratios.
The job passes either way; a PR over these targets says why in its body.
Main's checker is the `substrait-check` artifact of the run on the merge's
first parent, or, without one, the newest one of a main run whose Lean inputs
are the same. With neither, the job skips the comparison with a notice and
builds nothing: a batch's runs cancel main's, so the artifact is often
missing, and a build would take the job's whole time limit
([`base_checker.sh`](../python/scripts/ci/base_checker.sh)).

```bash
# skip: builds or tests the repository, which needs elan and takes minutes
python3 python/scripts/lean/checker_speed.py BASE_CHECKER HEAD_CHECKER
uv run python -m sverify_dev.checker_requests --checker .lake/build/bin/substrait-check
```

The second command records the requests again from a probe of the
catalogue, when the catalogue, the request format or the contract request's
fields change.

The thresholds come from the noise on GitHub's runners, measured with the
same binary under two names: within one job a request's ratio stays within
1.12 (1.03 at the 95th percentile), while across runners the same binary's
times differ by up to 1.42, which rules out absolute per-request ceilings.
The regression this was made for,
[#1088](https://github.com/AlexanderNenninger/sverify/issues/1088)'s
split of the contract check
([#1330](https://github.com/AlexanderNenninger/sverify/pull/1330)),
made the set 2.0 times as slow and tpcds-q27 5.6 times.

## Verify time

The build budget and the checker's speed cover the proofs and the binary.
CI's `bench` job covers what a user waits for when sverify verifies a plan
([#745](https://github.com/AlexanderNenninger/sverify/issues/745),
[#825](https://github.com/AlexanderNenninger/sverify/issues/825)). It runs in
every merge batch, and on a pull request only when `bench.py` changes
([`changes.py`](../python/scripts/ci/changes.py)).

`python -m sverify_dev.bench` times every catalogue transform and the
tour's notebooks, cold and warm, by stage (lift, checker, counterexamples,
plan). It writes the times to the job's summary and to the `bench` artifact
(`bench.json`). With `--budgets` it warns past one of four budgets,
`BUDGETS` in [`bench.py`](../python/tools/sverify_dev/bench.py), and the job
passes either way, as the build budget and the checker's speed do:

| measure | budget | slowest of five runs, 2026-12-12 |
|---|---:|---:|
| `typical_cold`: the median transform, cold | 0.3 s | 0.11 s |
| `slowest_cold`: the slowest transform, cold | 1.8 s | 0.60 s |
| `slowest_warm`: the slowest transform, warm | 0.45 s | 0.15 s |
| `cli_warm`: `sverify check`, warm, end to end | 3.0 s | 1.19 s |

The runs are CI's merge batches 48965089209 to 48974607855 on
`ubuntu-latest`. Each budget is about three times the slowest run, so the
runner's noise stays under it and a regression of a few times shows
([#3591](https://github.com/AlexanderNenninger/sverify/issues/3591)).
`sverify check` counts its fastest of three runs. Most of its time is
Python's imports.

A PR whose changes take a measure over its budget makes the slow stage
cheaper, or says in its body why the time goes up and raises the budget.

```bash
# skip: builds or tests the repository, which needs elan and takes minutes
cd python
uv run python -m sverify_dev.bench --notebooks --budgets --json ../bench.json
```

## CI's shards

CI splits the `core` tests three ways and the `spark` tests four ways
(`SVERIFY_SHARD`, counted in `CI_TESTS` of
[`python/tests/_backends.py`](../python/tests/_backends.py); Spark's first
shard also runs the golden-file replays), and the DuckDB replay two ways (`--shard`).
[`python/tests/shards.json`](../python/tests/shards.json),
[`spark_shards.json`](../python/tests/spark_shards.json)
and [`duckdb_replay_shards.json`](../python/tools/sverify_dev/duckdb_replay_shards.json)
assign each test of at least 0.2 s, and each replayed file, to a shard,
longest first to the least loaded, from durations a CI run recorded
(`SVERIFY_TEST_TIMINGS`, `SVERIFY_SLT_TIMINGS`). Anything they don't list
keeps the old rule, a hash of the node id or every `n`th file. When the
shards' times become uneven, record a run with those variables set and run
`python -m sverify_dev.shard_durations --tests … --spark … --slt …`.
Every `test` job writes its timings to the `coverage-N` artifact of a merge
batch and of a run outside pull requests; a run on main adds the coverage data.

## CI's wall time

A pull request waits on `qa`, the last job of
[`ci.yml`](../.github/workflows/ci.yml), which ends when every job it needs
has ended. Its wall time is the time from the run's creation to `qa`'s end,
and the job that ends last before `qa` is the run's critical path. The jobs'
times come from GitHub's API, the queue time of a job from its `created_at`
to its `started_at` and its run time from `started_at` to `completed_at`, and
the same for each step:

```bash
# skip: reads GitHub's API for this repository
gh run list -w ci.yml -L 120 --json databaseId,event,headBranch,conclusion,createdAt
gh api --paginate "repos/{owner}/{repo}/actions/runs/<id>/jobs?per_page=100"
```

Measured on 2026-12-08 over the 74 pull-request runs that finished between
2026-12-05 18:55 and 2026-12-08 07:09 UTC (49 of a branch, 25 of a merge
batch), on GitHub's runners (`ubuntu-latest`, 4 vCPU):

| run | runs | median | max |
|---|---:|---:|---:|
| pull request, no Lean input changed, no `dbt` job | 7 | 8.7 min | 10.9 min |
| pull request, no Lean input changed, `dbt` runs | 12 | 15.3 min | 21.2 min |
| pull request, a Lean input changed | 19 | 20.6 min | 31.6 min |
| merge batch, no Lean input changed | 12 | 7.8 to 12.2 min | 13.7 min |
| merge batch, a Lean input changed | 10 | 22.9 min | 31.0 min |

A pull request that takes an hour takes it in several runs: #3061 ran five
times in ten hours, 18 to 25 minutes each, three of them red. Eighteen more
runs in the window were cancelled by a newer push to the same branch.

The causes, largest first:

1. The `dbt` replay step (`python -m sverify_dbt.replay --check`) took a
   median 630 s, building four sources' projects with dbt one after another;
   the two dbt test suites hold 106 projects of them. `dbt` was the critical
   path of 33 of the 63 passing runs. Its projects now run four at a time
   (`--jobs 4`).
2. On a Lean change, `lean`'s checked build took a median 17.4 min (11 to
   30). It rebuilt 73 to 89 modules, 3800 to 4050 s of CPU on four cores,
   and the four generated `Arith` modules of the lift and the lowerings took
   500 to 620 s each. `lean` was the critical path of 12 runs.
3. A red run reports late: the first job to fail ended a median 9.1 min
   before `qa` did, since `qa` waits for every job. `gh pr checks --watch
   --fail-fast` returns at the first failure.
4. On a Lean change, `checker` rebuilt `substrait-check` in a median 3.5 min
   (up to 16), and every job that runs sverify waits for it. Without one it
   takes 0.2 min, from the cache.
5. Waiting for a runner (the repository then ran at most 20 jobs at once,
   40 since 2026-12-08, and a full run has about 25) took a median under a
   minute per job, with a 90th percentile of 3 to 6 min on the test jobs.

Each job's setup (checkout, uv, the checker's download) takes 5 to 10 s.
The `core` shards run 4.4 to 5.0 min each, and failed most often, in 19 of
the failed jobs.

## Patterns that cost

- `simp` or `decide` unfolding a large constant. `canon`'s `2^2045`
  constants took `TransferSound` past 11 minutes; `rfl` lemmas about the
  constant, used in place of unfolding it, brought it back.
- `decide` on more than a small term (CLAUDE.md allows it on small terms
  only). Reflection through a `Bool` function and `rfl` is cheaper.
- `omega` or `simp_all` over a large context: `clear` what the goal doesn't
  need first, or name the hypotheses `simp` gets.
- Unfolding a large definition at every step. `pow2Chain_eval` unfolded
  `Profile.duckdb` at each induction step; rewriting with the lemma
  `Lowering.duck_eq` took its `simp` from 10.8 s to 0.05 s
  ([#1293](https://github.com/AlexanderNenninger/sverify/pull/1293)).
- A case split over a wide inductive multiplies the cost of every tactic
  after it. `cases x <;> cases y` over `Value` made 25 goals before
  [#923](https://github.com/AlexanderNenninger/sverify/issues/923)
  and 121 after, and `On.Doubles` went from 32 s to 126 s. One `simp`
  unfolded the profiles, the issues and the functions at once on every
  goal; three goal-only stages first brought it to 84 s
  ([#1299](https://github.com/AlexanderNenninger/sverify/pull/1299)).
- Wide imports: a module imported by many rebuilds them all on any change.
  `import Lean` alone makes a module's process about 2 GB.
- Large generated modules: their proofs are checked only when
  `check_generated` is on.
- A `#guard` (or `#eval`) between theorems: it waits for every proof before
  it, so a module's theorems check one at a time where they would check in
  parallel. The lift's generated modules wrote one after each entry; at the
  module's end, `Lift.Duckdb.Arith` took 47.9 s on the laptop where it took
  78.4 s, `Compare` 22.6 s for 49.9 s, `Math` 8.5 s for 26.9 s, at about the
  same CPU time. A module whose CPU time equals its wall time has its proofs
  in series.

## The numbers

Measured on 2026-12-12 from main at `351d2983` by the
[Lean budget workflow](../.github/workflows/lean-budget.yml) (run
48976506065): three cold checked builds, each package then the root with
`-Kcheck_generated=true`, on GitHub's `ubuntu-latest` (4 vCPU). One of the
three runners was about 1.5 times as slow as the other two; the tables give
the range. `lean-budget.json` takes each module's slowest run.

### Whole builds

| build | fast runners | slow runner |
|---|---:|---:|
| modules | 278 | 278 |
| CPU | 3132 s, 3216 s | 4939 s |
| critical path (wall) | 498 s | 815 s |
| span, first module to last | 1256 s, 1286 s | 2002 s |
| peak RSS of one module | 4.4 GB | 4.4 GB |

The critical path is one import chain: the core's floats, expressions and
order, then `Core.EvalDbl` → `Engines.Lowering` → `DuckDB.LoweringLemmas` →
`DuckDB.LoweringOn.Arith` → `LoweringOn.Guards` → `Obligations` →
`Engine` → `Main`. On homelab's 12 threads the build's time is that path,
and a cheaper module on it shortens the build. On CI's 4 vCPU the build is
bound by throughput too: its CPU time over four cores, about 800 s, is
above the critical path, so a cheaper module anywhere shortens it. The span
is longer again, since the packages build one after the other.

### The slowest modules

CPU time on the three runners, the fastest wall time, and the highest peak RSS.

| module | CPU s, fastest | CPU s, slowest | wall s | RSS MB |
|---|---:|---:|---:|---:|
| `Sverify.DuckDB.LoweringOn.Arith` | 298 | 491 | 218 | 4444 |
| `Sverify.DuckDB.Lift.Duckdb.Arith` | 247 | 400 | 288 | 2569 |
| `Sverify.Spark.LoweringOn.Arith` | 229 | 372 | 151 | 3918 |
| `Sverify.DuckDB.LoweringOn.Guards` | 219 | 359 | 79 | 4098 |
| `Sverify.DuckDB.Lift.Duckdb.Compare` | 186 | 305 | 227 | 2180 |
| `Sverify.DuckDB.Lift.Duckdb.Math` | 99 | 162 | 77 | 2055 |
| `Sverify.DuckDB.LoweringOn.Integers` | 91 | 151 | 74 | 2035 |
| `Sverify.DuckDB.LoweringOn.Math` | 66 | 101 | 41 | 2077 |
| `Sverify.Core.Scopes` | 63 | 103 | 34 | 768 |
| `Sverify.Spark.LoweringOn.Math` | 58 | 93 | 58 | 2008 |
| `Sverify.Analysis.Safety` | 57 | 88 | 31 | 1481 |
| `Sverify.DuckDB.LoweringLemmas` | 54 | 85 | 26 | 998 |

CPU time above wall time is `lean` elaborating a module's theorems in
parallel. Peak RSS falls into two tiers. A module that doesn't import
`Lean`, directly or through another module, takes at most 1.5 GB. The generated
modules, and everything that imports them, load Lean's elaborator through `LoweringSearch` and
`LiftSearch` and take 1.6 to 2.9 GB
([#1292](https://github.com/AlexanderNenninger/sverify/issues/1292)); 90
modules are over 1.5 GB. Three generated modules take more:
`DuckDB.LoweringOn.Arith` 4.4 GB, `DuckDB.LoweringOn.Guards` 4.1 GB and
`Spark.LoweringOn.Arith` 3.9 GB, above the 3.5 GB of a laptop slot.
