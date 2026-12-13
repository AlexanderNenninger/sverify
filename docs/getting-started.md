# Getting started

Sverify proves what a data transformation promises before any data runs.
It takes the proof to DuckDB, Polars and Spark, and keeps the result up to
date from the changes. Ten steps lead from the install to a proved plan
exported for any Substrait consumer, each building on the one before.

Steps 1 to 3 are the first hour: a contract, SQL, and the preconditions a
plan needs. Steps 4 to 10 cover engines, doubles, sinks, profiles and
Substrait consumers, and each can wait.

The inputs are a few rows in memory. Every Python block runs as written, in
order: `python/tests/test_readme.py` runs them and checks each printed line
against the comment under it.

## Install

```bash
# skip: installs software on the reader's machine
pip install 'sverify[duckdb,polars,delta]' # the steps below use DuckDB, Polars and Delta Lake
pip install sverify                 # verifies only, runs no engine
```

The `duckdb` extra runs plans on DuckDB and maintains views incrementally.
The plain install verifies contracts and writes SQL for DuckDB and Snowflake.
The wheels bundle the Lean checker as a small native binary, so you need no
Lean toolchain. Wheels exist for Linux (x86_64, aarch64) and macOS (arm64),
for Python 3.12 and later. [Install](how-to-install.md) lists the other
extras and the nightly builds.

## What sverify does for you

1. Contracts proved before the pipeline runs. The checks you would write as
   dbt tests or data expectations (`not_null`, `unique`, accepted ranges,
   relations between columns) hold on every input that meets the
   preconditions, including data you never tested with. Sverify rules out
   runtime errors the same way, or reports them before the job can fail at
   3 a.m. Runtime errors include division by zero, integer overflow, bad
   casts and regular expressions that don't compile. Preconditions are
   checked on the data, or proved from Delta and Iceberg metadata.
2. One plan, the same answer on every engine. The same SQL text means
   different things on different engines: `/` on integers, overflow, where
   NULLs sort. Sverify writes the checked plan for each engine with every
   such choice spelled out, or refuses the plan where an engine can't
   match. A route says how the proof carries over to an engine.
3. Results kept up to date from the changes. Sverify updates a result from
   the inserts and deletes alone, by a delta plan proved equal to a full
   recompute. It reads Delta's Change Data Feed and Iceberg's appends. It
   writes each state to a sink exactly once, with the contract attached.
4. Proved optimizations. Sverify splits a plan across shards and combines
   the results, drops overflow checks that a contract makes unnecessary,
   and rewrites a plan with what a contract establishes
   ([optimizations.md](optimizations.md)).

A correlated scalar subquery is checked when it aggregates per key, and
other correlated subqueries are refused
([how-it-works.md](how-it-works.md#the-ibis-producer)). Sverify checks an
`ibis.param` for every value of its type, and each run binds it, as in
`report.run(con, params={threshold: 50})`. [The Ibis coverage table](coverage.md)
lists what gets through.

## 1. A contract, proved and run

A transform states what it assumes (`requires`) and what it promises
(`ensures`). Sverify proves the promise for every input that meets the
assumptions when the transform is applied, before any data runs, and
`refresh` computes the result on DuckDB.

```python
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import StaticSource

orders = StaticSource(
    pa.table({"id": [1, 2, 3], "qty": [4, 5, 2], "total": [100, 250, 30]}), name="orders"
)


@sv.transform(
    requires={"orders": [_.qty > 0, _.total >= 0, sv.unique("id")]},
    ensures=[_.unit >= 0, sv.unique("id")],
)
def unit_prices(orders):
    return orders.filter(orders.total > 50).select(orders.id, unit=orders.total // orders.qty)


prices = orders.pipe(unit_prices)  # proved here
prices.refresh()  # run on DuckDB
print(sorted(prices.to_arrow().to_pylist(), key=lambda r: r["id"]))
# [{'id': 1, 'unit': 25}, {'id': 2, 'unit': 50}]
print(unit_prices.report)
# proved
# The output guarantees:
#   unit ≥ 0
#   no two rows share id
# Each run checks on the data:
#   orders: qty > 0
#   orders: total ≥ 0
#   orders: no two rows share id
```

[Contracts](how-to-contracts.md) has the rest of the report and what
happens when a postcondition doesn't follow.

## 2. SQL through `sv.verify`

`sv.verify` checks a query in SQL or Ibis over the tables of a connection
and returns the report; `report.run` runs the plan it checked.

```python
con = sv.connect()
con.put("orders", pa.table({"id": [1, 2, 3], "qty": [4, 5, 2], "total": [100, 250, 30]}))
report = sv.verify(
    "SELECT id, total // qty AS unit FROM orders WHERE total > 50",
    tables={"orders": con.table("orders")},
    requires={"orders": ["qty > 0", "total >= 0"]},
    ensures=["unit >= 0"],
)
print(report.verdict == sv.Verdict.PROVED)
# True
print(report.run(con).to_pylist())
# [{'id': 1, 'unit': 25}, {'id': 2, 'unit': 50}]
```

`report.run` refuses a report that did not prove with a `RouteError`. Such
a report has `report.verdict == sv.Verdict.PROVED` False. To run it anyway,
call `report.run(con, unverified=True)`.

A verified plan is proved (`report.verdict`). It is also determined up to
what its profile observes (`report.deterministic`). Determined means every
result the reference allows is the same answer up to that observation, so
every sound engine gives it ([Terminology](core-semantics.md#terminology)).
`report.run` checks the verdict alone. A proved plan that is not determined
still runs, and its rows may differ between engines where the reference
leaves them open.

The SQL is DuckDB's dialect, read with sverify's reference semantics. To
read it as DuckDB computes it, pass `semantics="duckdb"`. Where the two
differ on a value, the lift (sverify's SQL reader) either refuses the
construct or lists it in `report.dialect_differences`
([the list](reference-semantics.md#duckdb-sql-under-the-reference)). A
refusal names a spelling with one meaning. For example, `CAST(x AS BIGINT)`
of a double rounds on DuckDB and truncates in the reference, so write
`CAST(round(x) AS BIGINT)`. In the query above, `//` is integer division,
and `/` would give a double.

## 3. The preconditions a plan needs, declared and checked before the run

If you leave out `requires`, sverify works out the preconditions under
which the plan cannot fail. Here there are two. `qty` is never zero, and
`total` stays above a bound just short of the smallest 64-bit integer, which
would overflow when divided by `-1`. Sverify reports the plan as not proved
and asks you to declare them
([why inferred preconditions are errors](reference-semantics.md#errors)):

```python
from sverify.errors import PreconditionError

t = con.table("orders")
undeclared = sv.verify(t.select(t.id, unit=t.total // t.qty))
print(undeclared.verdict)
# unproved
print(undeclared)
# Not proved:
#   (_.total >= -9 * 10**18) and (_.qty != 0) on orders, inferred from `total // qty` (overflow or division by zero otherwise): declare them in requires ...
# ...
```

Declare them, here as `qty != 0` and `total >= 0`, and the plan is proved.
`report.run` checks the declared preconditions on the data first. It refuses
a batch that breaks one before anything runs:

```python
declared = sv.verify(
    t.select(t.id, unit=t.total // t.qty),
    requires={"orders": [_.qty != 0, _.total >= 0]},
)
print(declared.verdict)
# proved
con.put("orders", pa.table({"id": [4], "qty": [0], "total": [10]}))
try:
    declared.run(con)
except PreconditionError as e:
    print(e)
# 1 row(s) of orders violate (_.qty != 0): refused before the run
```

The other fix is a rewrite under which no row needs the precondition. Put
`t.filter(t.qty != 0)` before the division, or use a `CASE`. With
`on_inferred="warn"` or `"ignore"`, sverify assumes the inferred
preconditions and checks them on the data, as it does declared ones.

An `AND` or `OR` evaluates both operands, as DuckDB and Polars do
([`AND` and `OR` raise eagerly](reference-semantics.md#null)). So
`(qty != 0) & (total // qty > 1)` still needs the precondition. A guard on
the division itself, `ibis.cases((_.qty != 0, _.total // _.qty)) > 1`, is
proved without it.

## Lenses: what a verification observes

Here you check what sverify compares when it calls two results equal, and
make it compare the order of the rows too. A lens says which differences
between two results don't count. Sverify proves a plan up to its lenses: an
engine's result is correct when it equals, up to them, a result the
reference allows. `report.lenses` prints them.

By default sverify ignores the order of rows and the sign of a zero, and
compares doubles within the plan's bound
([the default observation](core-semantics.md#the-default-observation) lists
each component). To compare the order, name `rows="sequence"` with
`sv.equivalent(...)` in `ensures`. The order is then part of the result, so
the plan needs a sort on a unique key, here `id`:

```python
print(declared.lenses)
# OUTPUT1
a = pa.table({"id": [1, 2], "unit": [25, 50]})
b = pa.table({"id": [2, 1], "unit": [50, 25]})
print(declared.lenses.equal(a, b))
# OUTPUT2
in_order = sv.verify(
    t.select(t.id, unit=t.total // t.qty).order_by("id"),
    requires={"orders": [_.qty != 0, _.total >= 0, sv.unique("id")]},
    ensures=[sv.equivalent(rows="sequence")],
)
print(in_order.verdict)
# OUTPUT3
print(in_order.lenses)
# OUTPUT3B
print(in_order.lenses.equal(a, b))
# OUTPUT4
```

`a` and `b` hold the same rows in another order, so the defaults find them
equal and `rows="sequence"` doesn't. `sv.equivalent` makes each component
you leave out exact, doubles included: name `floats="plan"` too to keep the
plan's bound on doubles.

Lenses are ordered. A lens refines another when it observes at least what
the other does, so two results equal under the first are equal under the
second ([`Relation.Equiv_mono`](../core/Sverify/Core/ObsEquiv.lean)). Each
column orders one component, finest at the bottom, and a lens refines
another when it sits at or below it in every column:

<img src="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/lens-order.svg" alt="The lenses ordered by refinement, one column per component, finest at the bottom" width="640">

<!--
Each edge of python/assets/lens-order.svg, with what proves it. An edge X to Y
reads "X refines Y": `Obs.le X Y` (core/Sverify/Core/Observations.lean), and
`Relation.Equiv_mono` (core/Sverify/Core/ObsEquiv.lean) proves that equality up
to X is equality up to Y. Python's names map to Lean's in `Seen.ofJson?`
(SubstraitLean/Realize.lean).
- rows: sequence to ties permuted to multiset. `RowsObs.le`; the lemma above.
- elements: sequence to multiset. `ElemsObs.le`; `Value.Equiv.mono`.
- floats: exact to plan, exact to within. `FloatObs.le`; `IntEquiv.mono`. A
  tolerance against a wider one: `Fl.refines` (Realize.lean) and Python's
  `Within.refines` order them, but no lemma proves the order, so no edge. plan
  and a tolerance: incomparable (`Fl.refines`), no common coarser level.
- zeros: exact to canon. `ZeroNaNObs.le`; `IntEquiv.mono`.
- timestamps: ns (Lean's `TimeObs.exact`) to us to ms to s. `TimeObs.le`;
  `IntEquiv.mono` with `TimeUnit.trunc_trunc`.
- strings: exact to nfc to casefold to ascii. `StringObs.rank`; `StrEquiv.mono`,
  which rests on `ObsCtx.WF.str_mono`, a hypothesis that each level coarsens
  the one before (`tests/test_observation.py` checks the keys).
- decimals: exact to value. `DecObs.le`; `Value.Equiv.mono`.
- errors: not drawn. `ErrorObs.rank` orders exact, kind and raises, but
  `Relation.Equiv` reads no errors, so no lemma proves what the order means.
- Named lenses: equivalent(rows="sequence") to equivalent() to the default,
  each a componentwise step above (`Obs.le_trans`); the default is the
  ruling U-2026-11-19-default-observation.
- Not a lattice: plan and a tolerance have no common coarser level
  (`Fl.refines`), and comparing plans up to a lens (ruling
  U-2026-12-05-same-composes-with-lenses, not yet in the API) adds none.
-->


`plan` and a tolerance have no common coarser level, so two lenses don't
always have one either. Two edges are left out because no lemma proves
them: a tolerance against a wider one, and the levels of `errors`.

Step 5 uses the lenses on doubles, and
[Routes, classes and profiles](how-to-engines-and-sql.md#routes-classes-and-profiles)
lists every component and its levels.

## 4. The same plan on Polars, by a route

`route="auto"` chooses how the proof reaches the engine, and refuses the
plan where no route applies. The route names the plan's class on that engine
([how a route is chosen](verifying.md), with its classes):

* `exact`: the reference allows every result the engine gives.
* `observed`: equal under lenses the postcondition states, a float
  tolerance included.
* `shim`: after shims proved against the model of the engine's functions.
* `refused`: no route applies.

```python
con.put("orders", pa.table({"id": [1, 2, 3], "qty": [4, 5, 2], "total": [100, 250, 30]}))
print(declared.run(con, "polars", route="auto").to_pylist())
# [{'id': 1, 'unit': 25}, {'id': 2, 'unit': 50}, {'id': 3, 'unit': 15}]
print(declared.routes["polars"])
# shim (integer division rewritten to truncate); evidence proved by Rel.polars_sound, Lowering.polars_exact on polars's model ...
```

SQL's `//` truncates under the reference, and Polars's integer division
floors. The translation therefore writes a shim, proved in Lean on a model of
Polars's functions (`engines/polars/Sverify/Polars/Shims.lean`;
[what a proved run covers](trusted-base.md#what-a-proved-engine-run-covers)).
In Ibis, `//` is `FloorDivide` and floors under every semantics, and `%`
truncates under the reference
([the table](how-to-engines-and-sql.md#integer-division-in-ibis-and-sql)).
The [realizability table](realizability.md) lists every option's class on
each engine.

## 5. Doubles within the plan's bound

DuckDB and Polars add doubles in different orders, so a mean's last bits may
differ. The checker proves how far they can differ: a bound on each double
the plan computes ([float bounds](float-bounds.md)). A lens says what a
comparison of two results observes. With no lenses in `ensures`, a run
accepts doubles within the plan's bound, as `sv.equivalent(floats="plan")`
does. The report prints the bound.

```python
con.put("readings", pa.table({"k": [1, 2, 2], "x": [0.1, 0.2, 0.3]}))
r = con.table("readings")
mean_x = r.group_by("k").aggregate(mean_x=r.x.mean())
bounded = {"readings": [_.x.between(-1000, 1000), sv.max_rows(1000)]}
means = sv.verify(mean_x, requires=bounded)
print(means.lenses)
# equivalent(elements='multiset', floats=plan, ≤ 1.1e-10, zeros='canon')
on_duckdb = means.run(con, "duckdb", route="auto")
on_polars = means.run(con, "polars", route="auto")
print(means.lenses.equal(on_duckdb, on_polars))
# True
```

Both routes are `observed`: equal to a result the reference allows, up to
the plan's bound on doubles. A column a postcondition reads keeps its exact
value, and `sv.approx(...)` allows for the bound.

To state a tolerance of your own, put
`sv.equivalent(floats=sv.within(abs=..., rel=..., ulps=...))` in `ensures`.
`verify` checks the tolerance against the plan's bound on each engine. A
tolerance that no engine meets leaves the plan unproved. The report then
gives the reason and a tolerance that would do.

```python
tight = sv.verify(mean_x, requires=bounded, ensures=[sv.equivalent(floats=sv.within(abs=1e-12))])
print(tight.verdict == sv.Verdict.PROVED)
# False
print(tight.details())
# lenses: equivalent(floats=within(abs=1e-12)); the plan's bound on its doubles is 1.1e-10; NOT met: no engine meets the tolerance
#   on duckdb: agg.fsum's sum_order: mean_x is within abs=1.11577e-10 of the reference, and the postcondition asks within(abs=1e-12): state sv.equivalent(floats=sv.within(abs=2e-10)) or looser in ensures, ...
```

`floats="exact"` asks for the same bits, and the report lists the engines
that give them on its `lenses:` line: for this mean, none.

Three helpers state what a postcondition observes:

* `sv.equivalent(rows=..., floats=..., ...)` in `ensures` names the
  lenses. Rows are a multiset unless it says `rows="sequence"`. Doubles are
  the same bits unless it gives a tolerance or `floats="plan"`. Every
  component left out is exact. Without `sv.equivalent`, `ensures` observes
  rows as a multiset and doubles within the plan's bound.
* `sv.within(abs=..., rel=..., ulps=...)` is a tolerance for
  `sv.equivalent(floats=...)`: two doubles are equal when any one of the
  bounds holds.
* `sv.approx(cond, rel=..., abs=..., ulps=...)` relaxes every comparison of
  a column with a number in `cond` by such a tolerance (`rel=1e-6` by
  default). So `sv.approx(_.avg <= 100)` holds where rounding moves the
  last bits. The checker proves it from the error bounds when the inputs
  have a row cap (`sv.max_rows`).

## 6. A reproducible sink, kept up to date

A sink commits each epoch once, so a rerun must give the same result. The
sink's `reproducible=` says what "the same" means
([two lenses per output](how-to-production.md#reproducible-sinks)). Sverify
refuses a refresh where the engine's run-to-run variation does not refine
it. Polars's streaming `SUM` of doubles may add in another order each run,
and any engine's sum of zeros may come out as `-0.0` or `0.0`. On Polars, a
sink that asks for exact bits (`reproducible=sv.equivalent()`) is therefore
refused for both, and one that accepts the plan's float bound is not:

```python
from sverify.io import Changes, DeltaSink
from sverify.errors import RouteError

readings = StaticSource(pa.table({"k": [1, 2, 2], "x": [0.1, 0.2, 0.3]}), name="readings")


@sv.transform(
    requires={"readings": [_.x.between(-1000, 1000), sv.max_rows(1000)]},
    ensures=[sv.equivalent(floats=sv.within(abs=1e-6))],
)
def sums(readings):
    return readings.group_by("k").aggregate(total=readings.x.sum())


try:
    exact = DeltaSink("sums_exact", reproducible=sv.equivalent())  # exact bits
    readings.pipe(sums).write(exact).refresh(engine="polars", route="auto")
except RouteError as e:
    print(e)
# refused on polars: sums (stored as sums_exact): a rerun must give the same result: equivalent() reads the members of a class of doubles, ... agg.fsum's sum_order: ...

totals = readings.pipe(sums).write(
    DeltaSink("sums", reproducible=sv.equivalent(floats=sv.within(abs=1e-6)))
)
totals.refresh(engine="polars", route="auto")
readings.apply(Changes(inserts=[(1, 0.5)]))
print(totals.refresh(engine="polars", route="auto"))
# sums:
#   route on polars: ...
# ...
#   view sums: readings@v1
#   wrote sums from readings@v1: merge v2, 1 row(s) written, 1 deleted
```

The second refresh adds the insert to its group's exact sum and rounds it
once, without reading the input
([`LinearAgg.fsum_no_drift`](../analysis/Sverify/Analysis/IncrementalFloat.lean)). A result
not determined up to row order, such as a `LIMIT` over ties, is refused by
every sink.

## 7. A plan checked under DuckDB's profile

`semantics="duckdb"` checks a plan under what DuckDB does, from its
[characterization](https://alexandernenninger.github.io/sverify/ledgers/duckdb-facts.html).
A route to Polars then runs the checker's transfer check, proved in
[proved-theorems.md](proved-theorems.md). The transfer check takes the proof
across only where Polars's choices are within DuckDB's on every option the
plan reads. Where they are not, it names the options and facts.

For example, `ROUND(x)` of a double reads the `rounding` option. DuckDB
rounds halves away from zero
([duckdb-R15-round](../engines/duckdb/facts/duckdb-R15-round.json)), and
Polars rounds them to even
([polars-round](../engines/polars/facts/polars-round.json)). So a rounded
column fails the transfer check:

```python
t = con.table("orders")
rounded = sv.verify(t.select("id", r=(t.total / 3).round()), semantics="duckdb")
try:
    rounded.run(con, "polars", route="auto")
except RouteError as e:
    print(e)
# refused on polars: verify with semantics='portable' to run on polars...

divided = sv.verify(
    t.select(t.id, unit=t.total // t.qty),
    requires={"orders": [_.qty != 0, _.total >= 0]},
    semantics="duckdb",
)
try:
    divided.run(con, "polars", route="transfer")
except RouteError as e:
    print(e)
# refused on polars: the transfer check fails on int.arith's overflow: duckdb gives ERROR, polars gives SILENT ...
try:
    divided.run(con, "polars", route="auto")
except RouteError as e:
    print(e)
# refused on polars: verify with semantics='portable' to run on polars...
```

The transfer check fails on the comparison's zero and the division's
options. A re-check would prove the plan again under Polars's profile, and
the checker cannot do that yet. So the refusal names the reference as the
way: verified under it, the plan runs on Polars with the shim of step 4.
[engine-profiles.md](engine-profiles.md) describes the profiles.
`substrait-check --dependencies` lists a plan's options with each profile's
choice.

## 8. Substrait's own semantics

`semantics="substrait"` checks a plan under Substrait's semantics as its
extension YAMLs state them, open wherever they say nothing. The reference's
proof carries over where Substrait allows nothing more than the reference
at every option the plan meets. `str(report)` names the options where
Substrait allows more:

```python
print(sv.verify(t.select("id", "total"), semantics="substrait").verdict)
# proved
plus_one = sv.verify(
    t.select(t.id, more=t.total + 1),
    requires={"orders": [_.total.between(0, 10**6)]},
    semantics="substrait",
)
print(plus_one.verdict)
# unproved
print(plus_one.details().splitlines()[3])
#   not proved under semantics="substrait": int.arith's overflow allows ERROR, SILENT, SATURATE, the reference only ERROR
```

Substrait leaves integer overflow to the consumer: raise, wrap or
saturate. The check compares the profiles option by option. So the proof
does not carry over, even where the bound on `total` rules overflow out.
`substrait-check --profile-diff` lists every option where the two profiles
differ, and [Substrait's profile](core-and-profiles.md#substraits-profile)
publishes that list. Gaps like this
one, which Substrait could close with an option, are on the
[upstream ledger](https://alexandernenninger.github.io/sverify/ledgers/spec-gaps.html) as `ST` entries.

## 9. Polars's own profile

Polars floors integer `//` and `%`, so `-7 % 2` is `1` there. A plan checked
under Polars's own profile ([engine profiles](engine-profiles.md)) states
the floored remainder. `semantics="polars"` writes `division_type: FLOOR`
into the plan, and the core reads that as the floored remainder. The
portable route therefore proves the plan, and the plan runs on Polars by the
translated route:

```python
con.put("signed", pa.table({"x": [-7, -2, 3, 8]}))
s = con.table("signed")
notnull = {"signed": [_.x.notnull()]}
parity = sv.verify(
    s.select(s.x, odd=s.x % 2), requires=notnull, ensures=[_.odd >= 0], semantics="polars"
)
print(parity.semantics)
# portable
print(parity.verdict)
# proved
print(parity.meaning.proved, parity.meaning.open)
# False ('on_division_by_zero', 'division_type')
print(parity.run(con, "polars", route="auto").column("odd").to_pylist())
# [1, 0, 1, 0]
print(parity.routes["polars"].taken)
# translated
```

The floored remainder holds on the run. The verdict under Polars's own
profile, `Report.meaning`, stays unproved. The report's details say
`under polars's own profile: not proved: on_division_by_zero, division_type
allow more`. The check can't yet see two things. The floored remainder
reaches its inner `%` only where `FLOOR` and `TRUNCATE` agree, and the
divisor 2 is never zero. A zero divisor and integer overflow raise under the
reference, so `verify` infers the same preconditions.
[engine-profiles.md](engine-profiles.md#polars-as-a-profile) says which choices
the profile takes from Polars.

## 10. A proved plan for any Substrait consumer

`report.to_substrait()` returns the plan the checker proved, written for
any conforming consumer of Substrait 0.106. Each call in the plan names its
YAML's URN, its compound name and its output type. Each option the proof
depends on is pinned at the reference's behaviour. The contract travels with
the plan, and `sv.Report.from_substrait` proves it again. No theorem says
the written plan is the proved one, so this second proof, from the plan as
written, is the check ([what is trusted](trusted-base.md);
[#1484](https://github.com/AlexanderNenninger/sverify/issues/1484) tracks
the gap):

```python
from sverify.errors import ExportError

unit = sv.verify(
    t.select(t.id, unit=t.total // t.qty),
    requires={"orders": [_.qty > 0, _.total >= 0]},
    ensures=[_.unit >= 0],
)
exported = unit.to_substrait()  # protobuf JSON; "binary" for bytes
manifest = unit.substrait_contract()["manifest"]
print([(p["group"], p["option"], p["values"]) for p in manifest["pinned"]])
# [('int.arith', 'overflow', ['ERROR']), ('int.div', 'overflow', ['ERROR']), ('int.div', 'on_division_by_zero', ['ERROR']), ('int.div', 'on_domain_error', ['ERROR', 'NULL'])]
print(sv.Report.from_substrait(exported).verdict)
# proved
```

A spec gap is a choice the proof uses that Substrait has no option for.
At a spec gap, the `shims` argument decides. For example, a standard
deviation of one value is NULL in the reference, and Substrait leaves it
open
([ST-3](https://alexandernenninger.github.io/sverify/ledgers/spec-gaps.html)):

```python
spread = sv.verify(t.group_by("qty").aggregate(spread=t.total.std()))
print([s["shim"] for s in spread.substrait_contract()["manifest"]["shims"]])
# ['variance and std_dev: if count(x) < 2 (1 for POPULATION) then NULL']
print([a["text"] for a in spread.substrait_contract(shims="annotate")["manifest"]["assumptions"]])
# ["the consumer gives NULL at agg.var's stat_degenerate"]
try:
    spread.to_substrait(shims="refuse")
except ExportError as e:
    print(e)
# refused for Substrait: agg.var's stat_degenerate: Substrait allows NULL, NAN, ERROR where the proof uses NULL (ST-3, docs/upstream/bugs/ST-3.json); export with shims='apply' or 'annotate'
```

`shims` takes three values:

* `"apply"`, the default, rewrites the plan so that every conforming
  consumer gives the reference's result.
* `"annotate"` leaves the plan as written and ships the choice as an
  assumption.
* `"refuse"` refuses the export.


[Exporting to Substrait](how-to-export.md#exporting-to-substrait) lists what
the export carries.

## Three complete jobs

The first three notebooks of the [tour](../README.md#the-tour) are complete
jobs, condensed from the [query catalogue](../catalogue/INDEX.md) of 139 real
analytical queries. Each starts from source tables and states and proves a
contract. It runs on every engine, keeps up with new data and writes a sink.
Each also shows what goes wrong without the checker.

| Workflow | Sources and sinks | What the checker catches |
|---|---|---|
| [Duplicate card payments](notebooks/01_duplicate_payments.py) | Delta table with Change Data Feed → Delta sink → a downstream job | a self-join matching each payment with itself; a watermark job that misses a late duplicate and keeps a reversed one |
| [Sensor alerts](notebooks/02_sensor_alerts.py) | Iceberg table → Iceberg sink | an alert over `LAG` that depends on how ties break; a NaN reading raising a false alert (`NaN > 30` is TRUE in SQL); a sensor sending twice |
| [An orders mart](notebooks/03_orders_mart.py) | Delta orders and a type-2 customer dimension → Delta sink | dbt's `not_null(city)` failing after a point-in-time left join; `/` meaning three things on three engines |

## What goes wrong without it

The catalogue probed its 139 queries on DuckDB, Polars and Snowflake SQL
and recorded each query's cross-engine pitfalls
([`pitfalls.toml`](../catalogue/pitfalls.toml), [FINDINGS](../catalogue/FINDINGS.md)).
The most common, and what sverify does about each:

| Pitfall | What the engines do | sverify |
|---|---|---|
| Ties in `ROW_NUMBER`, `LAG`, `LIMIT`, top-N, dedup (44 of the 139 queries) | no engine promises an order among ties; Snowflake and Spark tables have no row order at all | without a key that rules ties out, nothing is proved (`deterministic=False`); Spark SQL is written with ties and a `LIMIT`'s rows open, as the reference allows; asking for Lean's row order (`rows="sequence"`) needs a proved `deterministic=True` |
| NULL join keys | SQL engines never match them; pandas `merge` does, Polars with `nulls_equal=True` | the reference's semantics, on every engine; proofs use it (`merchant` is never NULL after `a.merchant = b.merchant`) |
| Integer division | PostgreSQL truncates; DuckDB and Spark give a double; Snowflake a NUMBER with extra scale | truncates on every engine |
| Division by zero (14 queries) | Snowflake and PostgreSQL raise; DuckDB raises by default and returns NULL with `error_on_division_by_zero` off; Polars null or inf | proved impossible, or reported as `may fail` before the job runs |
| Integer overflow | Polars wraps silently; DuckDB raises; Snowflake's NUMBER(38) doesn't overflow | an error at the declared width, reported as `may fail` unless a precondition rules it out; at the probed versions DuckDB and Spark raise there ([DuckDB](../engines/duckdb/facts/duckdb-R15-int-arith.json), [Spark](../engines/spark/facts/spark-int-arith.json)) and sverify guards Polars ([Polars](../engines/polars/facts/polars-int-arith.json)). A `SUM` that may overflow is assumed to fit (inferred) and checked on the data before the run |
| NaN | in SQL engines NaN equals itself and is above every number (`NaN > 30` is TRUE); in Python and pandas it compares False | one NaN, as SQL engines have it, on every engine; contracts see it (`~_.v.isnan()` is refused unless proved; `isnan()` of NULL is NULL, so a column that may be NULL asks for `(~_.v.isnan()).fill_null(True)`) |
| `NOT IN` with a NULL | standard SQL returns no rows | refused; write an anti join |
| Guards that don't guard | DuckDB and Polars evaluate both operands of `AND` and `OR`, so `WHERE n <> 0 AND x / n > 1` can still fail; Polars evaluates a constant `when` branch once for the whole query, so it raises even where no row takes it | the runtime-error analysis only counts guards that hold: a `CASE` branch, `NULLIF`, a filter below a projection ([Guards](how-to-guards.md#guards)); a constant that raises makes the whole plan raise |
| NULL ordering | PostgreSQL and Snowflake put NULLs last ascending and first descending, DuckDB last both ways, Spark first ascending, a Polars sort first | every `ORDER BY` says where NULLs go |

Front ends change meaning too. The catalogue found Ibis rewriting TPC-H
Q11's threshold, a total over all parts, into each part's own sum. The query
then compared each part with itself, and nothing failed. [backend_semantics.py](../catalogue/backend_semantics.py) checks every such quirk
against the model.

## How it works, in brief

A plan goes through four steps. [trusted-base.md](trusted-base.md) says
exactly what is proved and what each result rests on.

1. A transform's Ibis expression, or its SQL, becomes a Substrait plan:
   Ibis through a producer sverify ships, SQL through sverify's own lift.
2. `substrait-check`, the checker written in Lean, reads the plan into its
   model of what a plan means, the reference semantics. It proves the
   contract, the absence of runtime errors and the plan's bound on doubles,
   or says why it can't. The theorems behind each claim
   are checked by Lean's kernel and listed in [proved-theorems.md](proved-theorems.md).
3. For a refresh, the checker derives a delta plan, proved equal to a full
   recompute, which runs on the inserts and deletes
   alone.
4. For each engine, sverify writes the checked plan with every choice
   spelled out and a shim where the engine differs from the reference. The
   shims and DuckDB's lowering are proved against the model of each engine's
   functions. The Polars and Spark translations are tested
   ([what is trusted](trusted-base.md)). The route says how the proof
   carries over.

[how-it-works.md](how-it-works.md) follows each step in detail, with the
checker's output. [reference-semantics.md](reference-semantics.md) says
what a plan means, row by row.

## Where next

* The [tour](../README.md#the-tour): eight notebooks, three complete jobs
  and five guides. The guides cover contracts, pipelines and engines,
  running in production, the engines one by one, and dbt.
* [How to](tasks.md): one section per task, from the command line
  to credentials, OpenLineage and ODCS.
* The [API reference](https://alexandernenninger.github.io/sverify/reference/):
  every public function and class.
* The [ledgers](https://alexandernenninger.github.io/sverify/ledgers/):
  what sverify knows about each engine, and the upstream bugs it works
  around.
