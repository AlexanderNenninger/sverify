# Engine facts

Engine facts record what each engine does at each of the core's options
([core-semantics.md](../docs/core-semantics.md)). Each fact is judged against
sverify's reference. The engines' profiles and their rows of the
realizability table are built from these facts. The profiles are
`core/Sverify/Core/Profile.lean`, `Polars/Profile.lean` and
`Spark/Profile.lean`. Snowflake behaviour is recorded privately.

## Files

- `<engine>/facts/`: each engine package's facts, one JSON document each
  (`sverify_dev.facts.facts_dir`).
- [fact.schema.json](fact.schema.json): the facts' format.
  `python -m sverify_dev.facts` checks every document against it, and
  `tests/test_facts.py` does too.
- [areas.json](areas.json): the characterization checklist, area by area.
  Each fact names the items it settles in its `options`.
  `python -m sverify_dev.facts --coverage <engine>` lists, per item, the
  engine's facts that settle it, or `missing`.
- [case-differences.json](case-differences.json): the code points whose
  `UPPER` and `LOWER` differ between the engines. `sverify_dev.case_tables`
  records them, and the case facts cite them.
- [tracking-issues.json](tracking-issues.json): each issue an engine's row names
  as tracking its proof, with its state on GitHub.
  The `Generated files` workflow rewrites it on main after every merge
  (`python -m sverify_dev.facts --tracking`), and `tests/test_realizability.py`
  fails, offline, on a row whose issue it records closed.
- [duckdb/replay/benchmarks.json](duckdb/replay/benchmarks.json): each
  benchmark query's stage (`lift.STAGES`) when last written. The DuckDB
  replay (`sverify_dev.duckdb_replay`) reads it.

## What a fact is

A fact is one behaviour of one engine version (`engine`, `engine_version`).
It records what the engine does (`description`), what Substrait and sverify's portable
semantics do (`reference`), the settings it holds under, and its `status`:

- `deviation`: Lean disagrees with the portable semantics;
- `fixed`: it did and no longer does;
- `decided`: an open choice, now decided;
- `shimmed`: the engine needs sverify's SQL to rewrite it;
- `no-finding`: the engine or Lean already gives the portable semantics;
- `open`: undecided, where the engine differs from the portable semantics and the
  profile has not decided how to bridge it;
- `workaround`: (io) the engine needs settings or a usage the fact gives.

A fact's `rows` name the rows of its engine's profile it settles. The profile's rows
are the record: each row the observation table holds cites every fact at its table's version that names it,
and a fact that names rows is `open` exactly when none of its rows cites it
(`no-finding` and `fixed` facts may be cited or uncited). `engine_version` is one of the
versions the profile was probed at, spelled as the profile spells it (`2.2.0`).
A fact whose status claims a decision (`decided`, `shimmed`, `workaround`,
`deviation`) is cited where it is acted on: by a row, or by name in the Lean or
Python source that acts on it, or in the upstream bug that reports it. A mention in
the docs alone doesn't count. `python -m sverify_dev.facts` checks all four.

Facts are written by hand from the evidence. A fact's `provenance` lists each
check: when, by which method and tool, and its evidence (a test at the
engine's commit, a ledger, a probe construct, a SQL repro with its output).
Its `evidence` names the strongest check in the provenance. The kinds of
check, weakest first:

1. `docs`: the engine's documentation;
2. `source`: its source at the release tag;
3. `engine_test`: the engine's own tests with an expected result, at the tag
   (DuckDB's sqllogictests, Polars's unit tests), read or replayed;
4. `probe`: edge cases run on the engine (probes, replays, repros);
5. `fuzz`: differential fuzzing against the portable semantics;
6. `proof`: a Lean lemma covers it.

A fact that no longer holds (a new engine version) gets a new document. The
new one sets `supersedes`, and the old one `superseded_by`. The `engine-fact` skill
(`.claude/skills/engine-fact/SKILL.md`) has the recipe.

## How the facts are judged

The facts are judged against the portable profile's
[principles](../docs/portable-semantics.md#principles) (#185) and its
choices ([Terminology](../docs/core-semantics.md#terminology)).
An engine's profile refines the core. The profile's diff against the
portable semantics is the engine's row of the
[realizability table](../docs/realizability.md).

Substrait here is the spec at `v0.106.0`, from the `substrait-extensions`
package that `uv.lock` pins. Its YAMLs are
`extensions/functions_arithmetic.yaml`, `functions_comparison.yaml`,
`functions_string.yaml` and the rest.

Where a plan omits a function option, the portable profile's defaults apply, as
decided on #185 ("Decided: what the reference does when a plan omits an
option"):

- an omitted `overflow` is ERROR, at the declared width `i8`…`i64`
  (`SILENT` and `SATURATE` only when the plan asks);
- an omitted `on_division_by_zero` is ERROR, for `divide` and
  `modulus` (`NULL` only when the plan asks);
- an error means "may raise", and a rewrite is proved as a refinement:
  it may raise in fewer cases, never answers differently, and never raises
  where the original did not.

In sverify, "may raise" means `verify`'s error issues (`Rel.mayIssues`, in
`analysis/Sverify/Analysis/Safety.lean`). On a row where an error issue
fires, the value of `Rel.eval` is not the answer.

A finding is therefore a deviation when `Rel.eval` and `verify` together
disagree with the portable semantics, in one of three ways:

- `Rel.eval` gives a different answer on a row where nothing may raise;
- `verify` calls an error a warning;
- `verify` misses the error.

When `verify` reports the error that the portable semantics raises, there is no
finding.

For each finding, an engine's diff says whether the engine gives the
reference result natively, needs a shim, or must be refused. The answer
holds under the settings the fact records.
