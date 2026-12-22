# Upgrading

Each breaking change of a release has a migration note below: what to write in
its place, with an example. [The changelog](CHANGELOG.md) lists the changes.
Before 1.0 a name may go in any release. From 1.0 on a name goes only after
a deprecation, and its note appears here in the release that deprecates it
([Deprecations](stability.md#deprecations)). Each release's last section
names the engine fact or upstream record behind its soundness fixes.

## After 0.10

An engine plugin's record is checked more closely ([#5002](https://github.com/AlexanderNenninger/sverify/issues/5002)):

- An entry point whose name is not its record's engine is skipped, with a `ProfilePluginWarning`, rather than refused, so look for that warning if an engine goes missing. Name the entry point after the engine.
- A function, window function, refusal, guard, SQL dialect or setting option the record names that sverify does not know blocks the engine: its first use, and every use after, raises `PluginConflictError` naming the field and the name. Correct the spelling. A dialect other than the engine's own name must be one SQLGlot knows.

`--format json` prints one compact document per line, for any number of targets, where one target printed an indented document. A reader that parses the whole output of one target keeps working. A reader that looks for a `{` alone on a line does not: read the last line that is a JSON object. A project made from the `pipelines` template changes `sverify()` in `scripts/lake.py` the same way.

Pass input tables to `sv.sql` in a mapping: `sv.sql(query, orders=orders)` becomes
`sv.sql(query, tables={"orders": orders})`. Keys such as `name` and `dialect` are then
ordinary table names. A step inside `pipe` still takes its inputs from the pipeline.

Pass a transform's inputs to `verify` by position or in a mapping, as `sv.sql` takes its
tables: `paid.verify(orders=schema)` becomes `paid.verify(tables={"orders": schema})` or
`paid.verify(schema)`. With `transform(schemas=)` declared, `paid.verify()` takes those.

A route and a report's meaning name the profile their proof is under `semantics`, as
`Report.semantics` and the report's JSON already do: `route.profile` becomes
`route.semantics`, and `report.meaning.profile` becomes `report.meaning.semantics`.

`Meaning.proved` and `Meaning.with_checks` are one field, `Meaning.verdict`, a `Verdict`
as `Report.verdict` is. Read `report.meaning.verdict != sv.Verdict.UNPROVED` where you
read `report.meaning.proved`, and `== sv.Verdict.PROVED_WITH_CHECKS` for `with_checks`
([#4949](https://github.com/AlexanderNenninger/sverify/issues/4949)).

`sv.transform` infers its semantics as `sv.verify` does: a body whose SQL is all
`sv.sql(..., semantics="duckdb")` is verified under DuckDB's semantics. To keep the
portable semantics there, say so: `@sv.transform(..., semantics="portable")`.

Name each tolerance in `sv.approx` and `sv.within`: `sv.approx(_.avg <= 100, 0.01)`
becomes `sv.approx(_.avg <= 100, rel=0.01)`, and `sv.within(0.01)` becomes
`sv.within(abs=0.01)`. A bare number meant relative in one and absolute in the other
([#4948](https://github.com/AlexanderNenninger/sverify/issues/4948)).
`Lenses.checker_json` is private: the report's JSON (`Report.to_json`) is the form to
store ([#4955](https://github.com/AlexanderNenninger/sverify/issues/4955)).

With several engines installed and none marked the default, name the engine a plan
runs on: `node.refresh(engine="polars")`, `report.run(con, "polars")`. Before, sverify
took whichever it found first.

`report.unproved` lists every postcondition that does not hold for the verdict, a
proved one that rests on what the lenses ignore among them (its `reason` is
`"lenses"`). The OpenLineage and ODCS exports, `CompositionError` and the report's
JSON follow the verdict too. The JSON is format 7: such a postcondition is `fail`,
where format 6 wrote it `pass`. Read `kind == "pass"` as "holds", and `ruleId ==
"lenses"` for the cause; `Postcondition.proved` keeps the checker's own fact
([#4936](https://github.com/AlexanderNenninger/sverify/issues/4936)).

`sv.asof_join` has no `max_pairs`: remove the argument. Every engine runs the join in
one sorted pass
([#3824](https://github.com/AlexanderNenninger/sverify/issues/3824),
[#3933](https://github.com/AlexanderNenninger/sverify/issues/3933)). No run counts
pairs or refuses a join for their number.
`sv.asof_join(left, right, on="ts", by="device", max_pairs=None)` becomes
`sv.asof_join(left, right, on="ts", by="device")`. A run on your own Spark session
needs no setting for it.

A join with a `tolerance` runs on DuckDB as before. On Polars and Spark it runs under a
bound on its `on` column, which keeps `on - tolerance` from overflowing. `verify` names
the bound; state it in `requires`, as in
`sv.verify(joined, requires={"trades": [_.ts >= datetime(2000, 1, 1)]})`. A run that
keeps the check of `on - tolerance`, such as one with `unverified=True`, is refused
there. On Spark the plan must also have no other runtime check left, until
[#3833](https://github.com/AlexanderNenninger/sverify/issues/3833).

The route `recheck` is gone: it was off for every engine and never applied
([#4916](https://github.com/AlexanderNenninger/sverify/issues/4916)).
`route="recheck"` raises `ValueError` as any unknown route does, and
`sverify.routes.recheck` is removed. Pass `route="auto"`, or name `"native"`,
`"translated"` or `"transfer"`; to run a plan on every engine, verify it with
`semantics="portable"`.

The first refresh after the upgrade computes every node stored in a sink once, and
writes its table in full: a sink's record now names the conditions that set rows
aside, and a record from 0.10 or earlier doesn't. The node's `started` says the
record predates them. A node whose quarantining condition is a callable computes at
every restart; state the condition as an Ibis deferred (`_.amount >= 0`) or SQL to
resume it.

Snowflake's SQL writer is in the `sverify-snowflake` package
([#3872](https://github.com/AlexanderNenninger/sverify/issues/3872)): install it with
`pip install 'sverify[snowflake]'`. Without it, `to_sql(..., dialect="snowflake")`
raises `EngineMissingError`. `from sverify.sql.snowflake import SNOWFLAKE` becomes
`from sverify_snowflake.dialect import SNOWFLAKE`.

`report.rewrites.rules` lists only the rules of the rewrite a run is given,
and is empty where `report.rewrites.gate` is set. Code that read a rule there
to learn what the analysis found reads the gate as well.

The report's JSON is format 6: `rewrites` is an object with the fields of
`report.rewrites`, and the top-level `run_gate` is gone. A reader of the JSON
takes the gate from `rewrites.gate`, and the rules by id from `rewrites.rules`
in place of the checker's sentences. `Report.from_json` reads formats 2 to 5 as
before:

```json
{"rewrites": ["DISTINCT on a key"], "run_gate": null}
```

becomes

```json
{"rewrites": {"rules": ["distinct_key"], "gate": null, "runs": {}}}
```

`sverify.engines.run` takes no `keep=`. It returned the engine's own state handle (a resident DuckDB table, a lazy Polars or Spark frame), and it always returns an Arrow table now: `run(con, plan, engine, keep=True)` becomes `run(con, plan, engine)`. An incremental view holds its state through its store, not through `run`.

A SQL engine's `VAR`, `STDDEV`, `COVAR` or `CORR` raises "overflow to
infinity" where its value is NaN though no input is, as a double `SUM` does and as
Polars's variance has since 0.9 (#1486). The portable semantics gives no NaN
there, and an engine's algorithm can overflow or underflow on the way
([#4863](https://github.com/AlexanderNenninger/sverify/issues/4863)).

A SQL engine's `CORR` also raises "overflow to infinity" where a side's spread
(its largest value minus its smallest), or the product of the two spreads, is
below about 3e-145 or above about 4e140, and neither side is constant. Spark and
Polars returned a wrong number in that range under a proved verdict (0.8998 for 1.0
near 1e-81, 0.0 for 1.0 near 1e77), and DuckDB near 1e-162. Spark's `CORR`
returned `-1` where its own value is NULL (below about 1e-162). Scale the
columns into range before the correlation, as `(x - x.mean()) / s` for a `s` of
your data's size
([#5191](https://github.com/AlexanderNenninger/sverify/issues/5191),
[#5117](https://github.com/AlexanderNenninger/sverify/issues/5117)).

`sverify.engines.run_sharded` takes no `sharded=`: the split tables are the keys of the shard mappings, which must be the same on every shard. `run_sharded(plan, shards, sharded=["orders"], broadcast=...)` becomes `run_sharded(plan, shards, broadcast=...)`. It also refuses a `reproducible=` that asks for more than a bag of rows with doubles per `floats` (`rows="sequence"`, or any other component off its default), which it used to ignore. State `sv.equivalent(floats=...)` only, or sort the result after the run.

A refresh checks the contract of every node it computes, including a node that is not
written and runs inside a later node's plan. A pipeline such as
`orders.pipe(paid).pipe(later).write(sink)`, where `paid`'s contract is not proved, used
to refresh without a refusal. It now raises `UnverifiedRunError`, as it did when `paid`
was written, and `sverify refresh` exits `not_proved`. To run it anyway, as before, pass
`refresh(unverified=True)` or mark the transform `@sv.transform(..., on_unproved="warn")`.
A stored node's refresh also needs every node fused into it to give the same values on a
rerun, exactly: a double `SUM` fused into a consumer may be refused on an engine whose sums
vary between runs, and the refusal names it. Write that node to a sink of its own,
`orders.pipe(total).write(DeltaSink(...)).pipe(scaled).write(sink)`, whose table fixes its
values.
A precondition on a node's result that does not follow from what that node proves raises
`UnverifiedRunError` at the refresh, not `ValueError`: catch `VerificationError`
([#4878](https://github.com/AlexanderNenninger/sverify/issues/4878)).

An engine package's Lean build fails where its soundness theorem rests on a `sorry`
of the package's own, or on an axiom outside sverify's
[trusted base](trusted-base.md). Prove the theorem; until then the package can't
register the engine's profile. The generated proofs of sverify's own engines may
stay unchecked in a quick build, but build the checker you release with
`check_generated` ([a profile's Lean side](engine-profiles.md#a-profiles-lean-side),
[#5008](https://github.com/AlexanderNenninger/sverify/issues/5008)).

An engine package's plugin states the plugin interface revision it is built for: `built_for=19` in its `ProfilePlugin`, the value of `sverify.profiles.PLUGIN_API` it is built against. Sverify skips a plugin without it, with a `ProfilePluginWarning`, and loads a plugin whose `built_for` lies between `PLUGIN_API_OLDEST` and `PLUGIN_API`. `PLUGIN_API` is 19, and `PLUGIN_API_OLDEST` is 19. The package's own check at import, `PLUGIN_API != BUILT_FOR`, is no longer needed ([build an engine plugin](build-an-engine-plugin.md#registering-the-plugin), [#5001](https://github.com/AlexanderNenninger/sverify/issues/5001)).

## From 0.9 to 0.10

0.10.0 keeps no deprecated alias: an old spelling raises, and
[`tests/test_breaking_0_10.py`](../python/tests/test_breaking_0_10.py) runs
each one.

### `ProfilePendingWarning` is gone

`verify(semantics="polars")` and `"spark"` no longer warn. The report holds
`Report.meaning` (`sverify.types.Meaning`): whether the postconditions hold
under that engine's own profile, and the options that leave them open. Drop
the filter or `except` that named the warning.

```python
import warnings

import sverify as sv
import sverify.errors

# 0.9
with warnings.catch_warnings():
    warnings.simplefilter("ignore", sverify.errors.ProfilePendingWarning)
    report = sv.verify(query, semantics="polars")
# 0.10
report = sv.verify(query, semantics="polars")
report.meaning.verdict  # the verdict under Polars's own profile
report.meaning.open     # the options that leave them unproved there
```

### `sverify.engines.plan.to_sql` writes every check

`to_sql` no longer takes `guards=` or `unchecked=`: SQL from it checks the
preconditions on the data it reads. A run that may drop checks where a proof
allows it is `Report.run`, which decides that from the report.

```python
from sverify.engines.plan import to_sql

# 0.9
sql = to_sql(plan, "duckdb", guards=False)
# 0.10
sql = to_sql(plan, "duckdb")          # every run-time check written
table = report.run(con, "duckdb")     # drops the checks the proof allows
```

### `sverify.contracts` re-exports nothing

0.9.0's changelog said so, and 25 names it imported for its own use still
imported from it. They are private there now. Import them from `sverify` and
`sverify.types`.

```python
# 0.9
from sverify.contracts import Report, unique
from sverify.contracts import Issue, Lenses
# 0.10
from sverify import Report, unique
from sverify.types import Issue, Lenses
```

### A pipeline reads its in-memory sources in place

A pipeline reads a `StaticSource`'s table, or a `sverify.io` source's, in
place, at the version it consumed. A refresh
whose change does not start at the version the pipeline holds is refused,
since a source's deletes hold against that version only. A source of your
own returns, from `changes(since)`, a batch that starts at `since`.

```python
# 0.10: a sketch of a source of your own
def changes(self, since, until=None):
    batch = ...                     # the changes after version `since`
    assert batch.start == since     # else the refresh is refused
    return batch
```

### Add every view before the first refresh

A pipeline stores only the columns its views and preconditions read. A view
added after the first refresh that reads a column the store dropped is
refused, so add every view before the first refresh.

The refusal names the column. To add such a view later, build the
pipeline again with every view in place.

### A zero comes as the engine gives it

A run gives each zero as the engine computes it, and sverify promises a
double's zero up to its sign. A rerun compared under `sv.equivalent(zeros="exact")` is refused
where the engine's zero may change between runs: a `MIN`, `MAX` or key of
doubles, and on Polars `+` and `-` of doubles. Compare under
`zeros="canon"`, or fix the member in the plan with a tie-down above the
pick, which the report suggests (a `MIN`, `MAX` or `QUANTILE_DISC`).

```python
# 0.9: passed, since a shim fixed the sign
report.run(con, "polars", reproducible=sv.equivalent(zeros="exact"))
# 0.10
report.run(con, "polars", reproducible=sv.equivalent(zeros="canon"))
# or, in the plan, a tie-down above the pick:
# CASE WHEN m = 0.0 THEN 0.0 WHEN isnan(m) THEN CAST('NaN' AS DOUBLE) ELSE m END
```

### Soundness fixes and their evidence

Each soundness fix of 0.10.0 that refuses or changes a proof, with the engine
fact, upstream record or decision behind it.

| Changelog entry (0.10.0) | Evidence |
|---|---|
| `round(x, d)` on DuckDB 2.0.1 gives the portable profile's value at a midpoint (#2825) | [`duckdb-round-digits-3`](../engines/duckdb/facts/duckdb-round-digits-3.json) |
| `atan2` of a zero and a non-positive `x` raises (#2787) | [`polars-atan2`](../engines/polars/facts/polars-atan2.json), [D76](decisions.md#d76-the-reference-raises-where-a-zeros-member-decides-the-result) |
| Each engine states what a rerun gives (#2628) | each statement's facts, for example `duckdb-window-sum-order`, `polars-corr-degenerate-ungrouped`, `spark-zero-sign` |
| A zero result is the engine's own member of the class (#2510) | `polars-zero-add`, `polars-min-max-zero`, `polars-zero-order`, `polars-zero-sign-streaming` |
| A double `SUM` or `AVG` of zeros on Polars is the portable profile's `+0.0` (#3029) | [`polars-sum-negative-zero`](../engines/polars/facts/polars-sum-negative-zero.json), [`polars-literal-sign`](../engines/polars/facts/polars-literal-sign.json), ruling 367 |
| Polars raises on non-ASCII text where engines differ (#2857) | the R3 probes in #2857 |

These rest on sverify's own reading of a plan, so no engine fact applies:

| Changelog entry (0.10.0) | What was wrong |
|---|---|
| A rank over a double sum is refused where the sum is inexact (#2573) | the checker's error bound named only some double outputs, and a window's keys were not row decisions; `test_routes.py::test_two_engines_rank_the_same_double_sums_differently` is the counterexample |
| A decimal quotient runs on DuckDB at every scale it verifies (#2844) | the written quotient's tail overflowed a HUGEINT at a 19-place step |

## From 0.8 to 0.9

Each breaking change of 0.9.0 has a migration note below: what to write in
its place, with an example. [The changelog](CHANGELOG.md)'s 0.9.0 section
lists the changes, and [Stability in 1.x](stability.md#the-python-api) states
the rule each break follows. The last section names the engine fact or
upstream record behind each soundness fix of 0.9.0.

0.9.0 keeps no deprecated alias. An old spelling raises. Through 0.10, a
renamed name of a public module read as an attribute
(`sverify.types.Observation`) and a removed flag also said what replaced
them. After 0.10 they raise Python's own `AttributeError`, `ImportError` or
argument error, and the notes below name the replacement
([#3390](https://github.com/AlexanderNenninger/sverify/issues/3390)). A sink
that sets `_keeps_retired` still raises a `TypeError` naming
`keeps_retired`.
[`tests/test_breaking_0_9.py`](../python/tests/test_breaking_0_9.py) runs
each old spelling.

### Install

Each engine is an extra of its own, and `pip install sverify` installs none.

```bash
pip install 'sverify[duckdb]'
```

Use `sverify[polars]`, `sverify[spark]` or `sverify[all]` for the others.
`sv.verify`, the SQL dialects and `report.to_sql` need no engine.

### Python names

#### `Report.verdict` replaces `Report.proved`

`bool(report.verdict)` raises `TypeError`, so compare with the verdict you
expect.

```python
# 0.8
assert report.proved
# 0.9
assert report.verdict == sv.Verdict.PROVED
# either proved value, as the old `proved` read
assert report.verdict in (sv.Verdict.PROVED, sv.Verdict.PROVED_WITH_CHECKS)
```

#### A custom sink sets `keeps_retired`

0.8's custom sinks set `_keeps_retired`. 0.9 reads the class attribute
`keeps_retired` alone, and refuses a sink class that sets the old one.

```python
# 0.8
class ParquetSink(Sink):
    _keeps_retired = True
# 0.9
class ParquetSink(Sink):
    keeps_retired = True
```

#### `semantics="portable"`

The semantics every engine reaches is `"portable"`, and `"reference"` is
refused.

```python
# 0.8
sv.verify(expr, semantics="reference")
# 0.9
sv.verify(expr, semantics="portable")  # the default
```

#### The deprecated aliases

Each row of "Breaking: deprecated aliases are removed" in the changelog,
old form first:

```python
from sverify.io import Changes                     # was sverify.Changes
report = sv.Report.from_substrait(data)            # was sv.from_substrait(data)
from sverify.testing import FlightLog              # was sverify.io.FlightLog
sink.contract()                                    # was sink.committed()
delta_sink.maintain(vacuum_retention="7d")         # was maintain(vacuum="7d")
iceberg_sink.maintain(snapshot_retention="7d")     # was maintain(expire="7d")
FlightSource(uri, "orders", credentials="flight")  # was FlightSource(..., token=...)
run_sharded(plan, reproducible=sv.equivalent(floats="plan"))  # was float_order="any"
sv.sql(query, name="orders")                       # was sv.sql(query, as_="orders")
sv.arrives_within("ts", timedelta(hours=1))        # was arrives_within("ts", hours=1)
sv.rows_per("a", "b", at_most=3)                   # was rows_per(["a", "b"], 3)
```

`IcebergSink.create_options_ignored`, `Sink.view` and `SinkChange.native`
were internal and have no replacement. For the environment variable:

```bash
export SVERIFY_PREBUILT_CHECKER=path/to/substrait-check  # was SVERIFY_PREBUILT_CHECK
```

#### `References` has `cols`, `table` and `others`

A foreign key takes several columns, so its fields are tuples.

```python
fk = sv.references("customer_id", to=customers.id)
# 0.8
fk.col, fk.other
# 0.9
fk.cols, fk.table, fk.others  # ("customer_id",), "customers", ("id",)
```

Export a report again where it was exported before 0.9.0, so that it reads
back.

#### Checks on data run the proved plan

A check of `requires`, of `on_unproved="check"` and of `Report.check_inputs`
runs the plan the checker wrote, on the engine of the table's connection. A
condition outside the model raises `UnsupportedError` with the reason; write
it in the subset `verify` reads, which `sv.verify` of the same condition
tells you.

`sv.connect()`'s DuckDB runs at the time zone UTC. Name the zone where raw
SQL turns a `TIMESTAMPTZ` into text or a calendar value:

```sql
-- 0.8: the host's zone
SELECT CAST(ordered_at AS DATE) FROM orders
-- 0.9: the zone you mean
SELECT CAST(timezone('Europe/Berlin', ordered_at) AS DATE) FROM orders
```

#### `BatchRefresh` and `SinkChange`

```python
# 0.8
from sverify.types import RefreshReport
SinkChange(view, contract, schema, change)
# 0.9
from sverify.types import BatchRefresh
SinkChange(view=view, contract=contract, schema=schema, change=change)
```

#### `Report.from_substrait`

```python
# 0.8
from sverify.substrait_export import recheck
report = recheck(data)
# 0.9
report = sv.Report.from_substrait(data)
```

#### One name for each concept

Every rename of "One name for each concept in the public API" in the
changelog, as a job meets it:

```python
from sverify.types import Lenses, Postcondition  # Observation, CheckedCondition
from sverify.errors import SQLError              # SqlError
from sverify.odcs import ODCSContract            # OdcsContract

issue.suggested_requires                         # issue.hint_needs
route.taken, route.why                           # route.kind, route.reason
route.engine_facts, route.theorem_facts          # route.facts, route.proved_facts
route.probed_version                             # route.version
contract.semantics, stored.semantics             # .profile
stored.location, stored.location_key             # stored.where, stored.where_key
write.inserts, write.deletes                     # write.inserted, write.deleted
batch.assumes, batch.mode                        # batch.trusted, batch.kind
SourceBatch.from_changes(0, 1, inserts=rows, assumes="the log")  # trusted=
SourceBatch.from_snapshot(0, 1, table, why="first read")             # reason=
retention.node                                   # retention.view
FlightSource(uri, "orders", credentials="flight")  # secret=
unread.why                                       # unread.reason
upstream.why, upstream.assertions                # .why_unverified, .evidence
sverify.engines.run(con, node.internal_plan)     # run(con, plan_json)
```

A job that reads the JSON reads the new keys: a route's `taken`, `why`,
`engine_facts`, `probed_version` and `theorem_facts`, and a write's
`inserts` and `deletes`. `Report.from_json` and `Contract.from_json` read the
earlier formats.

#### `sverify.contracts`

Import public names from `sverify` and `sverify.types`.

```python
# 0.8
from sverify.contracts import unique, Report, Unique
# 0.9
import sverify as sv
from sverify.types import Unique
sv.unique("id"), sv.Report
```

#### `RefreshReport.diffed` is a dict

`BatchRefresh.diffed` maps each view recomputed and diffed to why.

```python
# 0.8
for view in batch.diffed: print(view)
batch.diffed[0]
# 0.9
for view, why in batch.diffed.items(): print(view, why)
next(iter(batch.diffed))
```

#### `Report.needs`, and keyword-only results

```python
# 0.8
report.needed_text
Batch(rows, n)
# 0.9
[n.text for n in report.needs]
Batch(table=rows, cursor=n)
```

`Report`, `Contract`, `Batch`, `Snapshot`, `SourceBatch` and `SinkWrite` take
keywords only.

#### One verb for proving, and the plan layer

```python
# 0.8
report = orders_by_day.check(orders=schema)
@sv.transform(on_unproved="runtime")
from sverify.engines import to_sql
# 0.9
report = orders_by_day.verify(schema)
@sv.transform(on_unproved="check")
from sverify.engines.plan import to_sql
```

`sverify.engines.create_table` and `table_rows` are `con.create` and
`con.rows`.

### Command line

#### Exit codes run from the best to the worst

A script that tests a code reads `sverify.cli.ExitCode`, whose members keep
their names.

| Outcome | 0.8.0 | 0.9.0 |
|---|---|---|
| refused: no route to the engine | 3 | 4 |
| budget exceeded | 4 | 5 |
| quarantined | 5 | 6 |
| held | 5 | 7 |
| error | 6 | 8 |

```bash
# 0.8
sverify refresh pipeline.py:orders || [ $? -eq 5 ]   # quarantined is fine
# 0.9
sverify refresh pipeline.py:orders || [ $? -eq 6 ]
```

```python
from sverify.cli import ExitCode
if code == ExitCode.QUARANTINED: ...
worst = max(codes)  # the worst of several runs
```

#### `check --require-proved`

A node whose postconditions are only checked on the data exits 1 under
`--require-proved`. Drop the flag where such a node is accepted, or state
what the proof needs:

```bash
sverify check pipeline.py --require-proved
```

#### `--format`

`--output-format` and `--json` are removed, and the error says what to write.

```bash
# 0.8
sverify check pipeline.py --output-format sarif
sverify check pipeline.py --json
# 0.9
sverify check pipeline.py --format sarif
sverify check pipeline.py --format json
```

`sverify contract export` writes ODCS alone, so drop its `--format odcs`.

### Defaults that changed

#### The default lenses read one zero and a multiset of elements

Name the lens to keep observing what 0.8 observed.

```python
# 0.9: -0.0 equals 0.0, and a list's elements are a multiset
@sv.transform(ensures=[sv.unique("id")])
# 0.8's reading
@sv.transform(ensures=[sv.unique("id"), sv.equivalent(zeros="exact", elements="sequence")])
```

#### An integer cast of a double in DuckDB SQL

Under `semantics="portable"`, DuckDB SQL's integer cast of a double is
refused, since DuckDB rounds it. Say which rounding you mean:

```sql
-- 0.8
SELECT CAST(price AS BIGINT) FROM orders
-- 0.9
SELECT CAST(round(price) AS BIGINT) FROM orders  -- or floor(price), ceil(price)
```

### sverify-dbt

```python
# 0.8
doc["models"]; result.proved; test.status == "not proved"
# 0.9
doc["items"]; result.proved_tests; test.status == "not_proved"
```

`sverify_dbt.Needed` is `NeededTest`, `because` is `why` on it and on
`Suggestion`, and its result types take keywords.

```bash
# 0.8
sverify-dbt check . --output-format json
# 0.9
sverify-dbt check . --format json
```

### Soundness fixes and their evidence

Each soundness fix of 0.9.0 that refuses or changes a proof, with the engine
fact or upstream record that holds its evidence. Facts are under
[`engines/<engine>/facts/`](../engines/), upstream records under
[`docs/upstream/bugs/`](upstream/bugs/).

| Changelog entry (0.9.0) | Evidence |
|---|---|
| An Ibis table with a DuckDB ENUM column is refused (#1253) | `duckdb-enum-order` |
| DuckDB UUID, ENUM, BIT and BIGNUM columns are refused with their exit | `duckdb-enum-order`, `duckdb-uuid-text-order`, `duckdb-uuid-string-cast` |
| Breaking for raw SQL: an integer cast of a double under the default semantics (D54) | `duckdb-R9` |
| A FLOAT cast to an integer in DuckDB SQL is refused (#2152) | `duckdb-R9` |
| SQL lift: `MEDIAN` of a date, timestamp or FLOAT is refused (#2153) | `duckdb-quantile-cont-interpolation` |
| A cast to a type that holds a struct is refused (#2376) | `duckdb-struct-cast-by-name`, `polars-struct-cast-by-name`, `spark-struct-cast-by-position` |
| Polars refuses a variance beside a list in one grouping (#2507) | `polars-var-std-streaming` |
| Polars raises where its variance of finite values is NaN (#1486) | `polars-var-bound`, `polars-var-std-streaming` |
| DuckDB's integer mean depends on the plan's shape and the platform (#1608) | `duckdb-avg-int` |
| A decision on DuckDB's integer `AVG` is refused where DuckDB may take it the other way (#1735) | `duckdb-avg-int` |
| Fixed: Spark's IEEE division by `-0.0` | `spark-double-divide` |
| Fixed: a rounded, cast or compared double that an engine computes within a bound (#1849) | `polars-double-scalar-divisor` |
| QUANTILE_CONT of infinities reads nan_creation (#1475) | `duckdb-quantile-cont-interpolation`, `polars-quantile`, `spark-quantile` |
| `signbit` at zero, and black-box refusals in a long-lived checker (#2154) | `duckdb-signbit` |
| Polars runs no Python: five operations refused | `polars-ulp-libm` |
| Decimal `+` and `-` raise where DuckDB's operand cast does | `duckdb-decimal-addsub-operand-cast` |
| Spark refuses a decimal comparison it would round | `spark-decimal-compare-scale` |
| An integer literal next to a TINYINT or SMALLINT column has the column's type | `duckdb-coerce-int-literal-width` |
| float32 columns, interval casts, and unread columns under SQL conditions | `duckdb-coerce-real` |
| A double→integer cast in `to_substrait` carries ST-6's shim or assumption | `ST-6` |
| A cast of a double to a decimal, and a decimal cast to a smaller scale, in `to_substrait` | `ST-8` |
| A `MIN` or `MAX` of doubles in `to_substrait` is no longer reported as shimmed | `ST-4` |
| Spark names a parser refusal | `spark-exec-parser-depth` |
| Spark's refusal of a time of day names the setting | `spark-time-type` |

These fixes rest on sverify's own reading of a plan, so no engine fact or
upstream record applies:

| Changelog entry (0.9.0) | What was wrong |
|---|---|
| A `VALUES` row that raises or misses its type is refused (#1491) | the parser folded computed rows |
| Refused: a sample of a series, and a percent limit (#321) | the SQL lift read a percent limit as a row count |
| The SQL lift refuses what DuckDB refuses for `if` and `iff` (#328) | the lift read a two-argument `if` that DuckDB's binder refuses |
| `power` is strict in a NULL base (D71) | the parser folded `power(x, 0)` to 1 |
| A postcondition that reads an unbounded double is refused with its exit (#1045) | a route ran what it refused with a row cap |
| Substrait export: a set relation whose inputs differ in type is refused | the export wrote what Substrait does not allow |
| Checks on data run the proved plan by default (F219) | Ibis read a condition as its backend does |
