# Getting started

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

Sverify proves what a data transformation promises before any data runs, takes the proof to DuckDB, Polars and Spark, and keeps the result up to date from the changes. Ten steps lead from the install to a proved plan exported for any Substrait consumer, each building on the one before. Steps 1 to 3, a contract, SQL and the preconditions a plan needs, are the first hour; steps 4 to 10 go further, into engines, doubles, sinks, profiles and Substrait consumers, and each can wait.

The inputs are a few rows in memory. Every Python block runs as written, in order: `python/tests/test_readme.py` runs them and checks each printed line against the comment under it.


# Install

``` bash
# skip: installs software on the reader's machine
pip install 'sverify[duckdb,polars,delta]' # the steps below use DuckDB, Polars and Delta Lake
pip install sverify                 # verifies only, runs no engine
```

The `duckdb` extra runs plans on DuckDB and maintains views incrementally; the core verifies contracts and writes SQL for DuckDB and Snowflake. Wheels bundle the Lean checker as a small native binary, so you need no Lean toolchain; they exist for Linux (x86_64, aarch64) and macOS (arm64), Python 3.12 and later. [Install](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/how-to-install.md) lists the other extras and the nightly builds.


# What sverify does for you

1.  Contracts proved before the pipeline runs. The checks you would write as dbt tests or data expectations (`not_null`, [unique](../reference/unique.md#sverify.unique), accepted ranges, relations between columns) hold on every input that meets the preconditions, including data you never tested with. Runtime errors (division by zero, integer overflow, bad casts, regular expressions that don't compile) are ruled out the same way, or reported before the job can fail at 3 a.m. Preconditions are checked on the data, or proved from Delta and Iceberg metadata.
2.  One plan, the same answer on every engine. The same SQL text means different things on different engines: `/` on integers, overflow, where NULLs sort. Sverify writes the checked plan for each engine with every such choice spelled out, or refuses the plan where an engine can't match, and a route says how the proof carries over.
3.  Results kept up to date from the changes. Sverify updates a result from the inserts and deletes alone, by a delta plan proved equal to a full recompute, reads Delta's Change Data Feed and Iceberg's appends, and writes each state to a sink exactly once, with the contract attached.
4.  Proved optimizations: a plan split across shards and combined, overflow checks dropped where a contract makes them unnecessary, rewrites with what a contract establishes ([optimizations.md](../design/optimizations.md)).

Correlated scalar subqueries are not in the model. An `ibis.param` is checked with its value bound (`sv.verify(expr, params={threshold: 50})`), and an unbound one is refused. [The Ibis coverage table](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/coverage.md) lists what gets through.


# 1. A contract, proved and run

A transform states what it assumes ([requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires)) and what it promises (`ensures`). Sverify proves the promise for every input that meets the assumptions when the transform is applied, before any data runs, and [refresh](../reference/Node.refresh.md#sverify.Node.refresh) computes the result on DuckDB.

``` python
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

[Contracts](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/how-to-contracts.md) has the rest of the report and what happens when a postcondition doesn't follow.


# 2. SQL through `sv.verify`

`sv.verify` checks a query in SQL or Ibis over the tables of a connection and returns the report; `report.run` runs the plan it checked.

``` python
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

`report.run` refuses a report that did not prove (`report.verdict == sv.Verdict.PROVED` is False) with a [RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError); `report.run(con, unverified=True)` runs it anyway. A verified plan is proved (`report.verdict`) and determined up to what its profile observes (`report.deterministic`): every result the reference allows is the same answer up to that observation, so every sound engine gives it ([Terminology](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/core-semantics.md#terminology)). `report.run` checks the verdict alone, so a proved plan that is not determined runs, and its rows may differ between engines where the reference leaves them open.

The SQL is DuckDB's dialect, read with sverify's reference semantics (`semantics="duckdb"` reads it as DuckDB computes it). Where the two differ on a value, the lift refuses the construct and names a spelling with one meaning (`CAST(x AS BIGINT)` of a double rounds on DuckDB and truncates in the reference; write `CAST(round(x) AS BIGINT)`), or `report.dialect_differences` lists it ([the list](../semantics/reference-semantics.md#duckdb-sql-under-the-reference)). `//` is integer division, and `/` would give a double.


# 3. The preconditions a plan needs, declared and checked before the run

Leave out [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), and sverify works out the preconditions under which the plan cannot fail: here that `qty` is never zero, and that `total` is above a bound just short of the smallest 64-bit integer, which divided by `-1` would overflow. It reports the plan as not proved and asks you to declare them ([why inferred preconditions are errors](../semantics/reference-semantics.md#errors)):

``` python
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

Declare them, here as `qty != 0` and `total >= 0`, and the plan is proved. `report.run` checks the declared preconditions on the data first, and refuses a batch that breaks one before anything runs:

``` python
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

The other fix is a rewrite that no row needs the precondition for: `t.filter(t.qty != 0)` before the division, or a `CASE`. `on_inferred="warn"` or `"ignore"` assumes the inferred preconditions and checks them on the data as declared ones are.

An `AND` or `OR` evaluates both operands, as DuckDB and Polars do ([`AND` and `OR` raise eagerly](../semantics/reference-semantics.md#null)), so `(qty != 0) & (total // qty > 1)` still needs the precondition. Guarding the division itself, `ibis.cases((_.qty != 0, _.total // _.qty)) > 1`, is proved without it.


# 4. The same plan on Polars, by a route

`route="auto"` chooses how the proof reaches the engine and refuses the plan where none applies. The route names the plan's class on that engine: `exact` (every result the engine gives, the reference allows), `observed` (equal under lenses the postcondition states, a float tolerance included), `shim` (after shims proved against the model of the engine's functions) or [refused](../reference/types.Route.md#sverify.types.Route.refused) ([how a route is chosen](../design/verifying.md), with its classes).

``` python
con.put("orders", pa.table({"id": [1, 2, 3], "qty": [4, 5, 2], "total": [100, 250, 30]}))
print(declared.run(con, "polars", route="auto").to_pylist())
# [{'id': 1, 'unit': 25}, {'id': 2, 'unit': 50}, {'id': 3, 'unit': 15}]
print(declared.routes["polars"])
# shim (integer division rewritten to truncate); evidence proved by Rel.polars_sound, Lowering.polars_exact on polars's model ...
```

SQL's `//` truncates under the reference and Polars's integer division floors, so the translation writes a shim, proved in Lean (`engines/polars/Sverify/Polars/Shims.lean`). Ibis's `//` is `FloorDivide` and floors under every semantics, and its `%` truncates under the reference ([the table](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/how-to-engines-and-sql.md#integer-division-in-ibis-and-sql)). The [realizability table](../ledgers/realizability.md) lists every option's class on each engine.


# 5. Doubles within the plan's bound

DuckDB and Polars add doubles in different orders, so a mean's last bits may differ. The checker proves how far: a bound on each double the plan computes ([float bounds](../design/float-bounds.md)). With no lenses in `ensures`, a run accepts doubles within that bound, the same as `sv.equivalent(floats="plan")`, and the report prints the bound.

``` python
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

Both routes are `observed`: equal to a result the reference allows, up to the plan's bound on doubles. A column a postcondition reads keeps its exact value; `sv.approx(...)` allows for the bound.

A tolerance of your own goes in `ensures`: `sv.equivalent(floats=sv.within(abs=..., rel=..., ulps=...))`. [verify](../reference/verify.md#sverify.verify) checks it against the plan's bound on each engine, and one that no engine meets leaves the plan unproved, with the reason and a tolerance that would do.

``` python
tight = sv.verify(mean_x, requires=bounded, ensures=[sv.equivalent(floats=sv.within(abs=1e-12))])
print(tight.verdict == sv.Verdict.PROVED)
# False
print(tight.details())
# lenses: equivalent(floats=within(abs=1e-12)); the plan's bound on its doubles is 1.1e-10; NOT met: no engine meets the tolerance
#   on duckdb: agg.fsum's sum_order: mean_x is within abs=1.11577e-10 of the reference, and the postcondition asks within(abs=1e-12): state sv.equivalent(floats=sv.within(abs=2e-10)) or looser in ensures, ...
```

`floats="exact"` asks for the same bits, and the report lists the engines that give them on its `lenses:` line: for this mean, none.

Three helpers state what a postcondition observes:

- `sv.equivalent(rows=..., floats=..., ...)` in `ensures` names the lenses. Rows are a multiset unless it says `rows="sequence"`; doubles are the same bits unless it gives a tolerance or `floats="plan"`; every component left out is exact. Without it, `ensures` observes rows as a multiset and doubles within the plan's bound.
- `sv.within(abs=..., rel=..., ulps=...)` is a tolerance for `sv.equivalent(floats=...)`: two doubles are equal when any one of the bounds holds.
- `sv.approx(cond, rel=..., abs=..., ulps=...)` relaxes every comparison of a column with a number in `cond` by such a tolerance (`rel=1e-6` by default), so `sv.approx(_.avg <= 100)` holds where rounding moves the last bits; the checker proves it from the error bounds when the inputs have a row cap (`sv.max_rows`).


# 6. A reproducible sink, kept up to date

A sink commits each epoch once, so a rerun must give the same result. The sink says what "the same" means (`reproducible=`, [two lenses per output](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/how-to-production.md#reproducible-sinks)), and a refresh is refused where the engine's run-to-run variation does not refine it. Polars's streaming `SUM` of doubles may add in another order each run, so a sink that asks for exact bits, `reproducible=sv.equivalent()`, is refused there, and one that accepts the plan's float bound is not:

``` python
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
# refused on polars: sums (stored as sums_exact): a rerun must give the same result: agg.fsum's sum_order: ... a rerun must reproduce exact doubles: pass reproducible=...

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

The second refresh adds the insert to its group's exact sum and rounds it once, without reading the input ([`LinearAgg.fsum_no_drift`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/analysis/Sverify/Analysis/IncrementalFloat.lean)). A result not determined up to row order, such as a `LIMIT` over ties, is refused by every sink.


# 7. A plan checked under DuckDB's profile

`semantics="duckdb"` checks a plan under what DuckDB does, from its [characterization](https://alexandernenninger.github.io/substrait-lean/ledgers/duckdb-facts.html). A route to Polars then takes the proof across only where Polars's choices are within DuckDB's on every option the plan reads (the checker's transfer check, proved in [proved-theorems.md](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/proved-theorems.md)), and names the options and facts where they are not. `ROUND(x)` of a double reads `rounding`, where DuckDB rounds halves away from zero ([duckdb-R15-round](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/duckdb-R15-round.json)) and Polars to even ([polars-round](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-round.json)), so a rounded column fails the transfer check:

``` python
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

The transfer check fails on the comparison's zero and the division's options. A re-check would prove the plan again under Polars's profile, which the checker cannot do yet, so the refusal names the reference as the way: it runs on Polars with the shim of step 4. [engine-profiles.md](../design/engine-profiles.md) describes the profiles, and `substrait-check --dependencies` lists a plan's options with each profile's choice.


# 8. Substrait's own semantics

`semantics="substrait"` checks a plan under Substrait's semantics as its extension YAMLs state them, open wherever they say nothing. The reference's proof carries over where Substrait allows nothing more than the reference at every option the plan meets; `str(report)` names the options where it allows more:

``` python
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

Substrait leaves integer overflow to the consumer (raise, wrap or saturate), and the check compares the profiles option by option, so the proof does not carry over even where the bound on `total` rules overflow out. `substrait-check --profile-diff` lists every option where the two profiles differ, published in [Substrait's profile](../design/core-and-profiles.md#substraits-profile). Gaps like this one, which Substrait could close with an option, are on the [upstream ledger](https://alexandernenninger.github.io/substrait-lean/ledgers/spec-gaps.html) as `ST` entries.


# 9. Polars's own profile

Polars floors integer `//` and `%`, so `-7 % 2` is `1` there. A plan checked under Polars's own profile (the [engine profiles](../design/engine-profiles.md) page describes it) states the floored remainder. `semantics="polars"` writes `division_type: FLOOR` into the plan, which the core reads as the floored remainder, so the portable route proves it, and the plan runs on Polars by the translated route:

``` python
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

The floored remainder holds on the run. The verdict under Polars's own profile, `Report.meaning`, stays unproved, and the report's details say `under polars's own profile: not proved: on_division_by_zero, division_type allow more`: the check can't yet see that the floored remainder reaches its inner `%` only where `FLOOR` and `TRUNCATE` agree, or that the divisor 2 is never zero. A zero divisor and integer overflow raise under the reference, so [verify](../reference/verify.md#sverify.verify) infers the same preconditions. [engine-profiles.md](../design/engine-profiles.md#polars-as-a-profile) says which choices the profile takes from Polars.


# 10. A proved plan for any Substrait consumer

`report.to_substrait()` returns the plan the checker proved, written for any conforming consumer of Substrait 0.106: each call names its YAML's URN, its compound name and its output type, and each option the proof depends on is pinned at the reference's behaviour. The contract travels with it, and `sv.Report.from_substrait` proves it again. No theorem says the written plan is the proved one; that proof again, from the plan as written, is the check ([what is trusted](../design/trusted-base.md); the gap is tracked in [\#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484)):

``` python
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

Where Substrait has no option for a choice the proof uses, a spec gap, [shims](../reference/types.Route.md#sverify.types.Route.shims) decides. A standard deviation of one value is NULL in the reference, and Substrait leaves it open ([ST-3](https://alexandernenninger.github.io/substrait-lean/ledgers/spec-gaps.html)):

``` python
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

`"apply"`, the default, rewrites the plan so that every conforming consumer gives the reference's result; `"annotate"` leaves the plan as written and ships the choice as an assumption; `"refuse"` refuses. [Exporting to Substrait](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/how-to-export.md#exporting-to-substrait) lists what the export carries.


# Three complete jobs

The first three notebooks of the [tour](https://github.com/AlexanderNenninger/substrait-lean/blob/main/README.md#the-tour) are complete jobs, condensed from the [query catalogue](https://github.com/AlexanderNenninger/substrait-lean/blob/main/catalogue/INDEX.md) of 139 real analytical queries. Each starts from source tables, states and proves a contract, runs on every engine, keeps up with new data, writes a sink, and shows what goes wrong without the checker.

| Workflow | Sources and sinks | What the checker catches |
|----|----|----|
| [Duplicate card payments](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/notebooks/01_duplicate_payments.py) | Delta table with Change Data Feed → Delta sink → a downstream job | a self-join matching each payment with itself; a watermark job that misses a late duplicate and keeps a reversed one |
| [Sensor alerts](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/notebooks/02_sensor_alerts.py) | Iceberg table → Iceberg sink | an alert over `LAG` that depends on how ties break; a NaN reading raising a false alert (`NaN > 30` is TRUE in SQL); a sensor sending twice |
| [An orders mart](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/notebooks/03_orders_mart.py) | Delta orders and a type-2 customer dimension → Delta sink | dbt's `not_null(city)` failing after a point-in-time left join; `/` meaning three things on three engines |


# What goes wrong without it

The catalogue probed its 139 queries on DuckDB, Polars and Snowflake SQL and recorded each query's cross-engine pitfalls ([`pitfalls.toml`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/catalogue/pitfalls.toml), [FINDINGS](https://github.com/AlexanderNenninger/substrait-lean/blob/main/catalogue/FINDINGS.md)). The most common, and what sverify does about each:

| Pitfall | What the engines do | sverify |
|----|----|----|
| Ties in `ROW_NUMBER`, `LAG`, `LIMIT`, top-N, dedup (44 of the 139 queries) | no engine promises an order among ties; Snowflake and Spark tables have no row order at all | without a key that rules ties out, nothing is proved (`deterministic=False`); Spark SQL is written with ties and a `LIMIT`'s rows open, as the reference allows; asking for Lean's row order (`rows="sequence"`) needs a proved `deterministic=True` |
| NULL join keys | SQL engines never match them; pandas `merge` does, Polars with `nulls_equal=True` | the reference's semantics, on every engine; proofs use it (`merchant` is never NULL after `a.merchant = b.merchant`) |
| Integer division | PostgreSQL truncates; DuckDB and Spark give a double; Snowflake a NUMBER with extra scale | truncates on every engine |
| Division by zero (14 queries) | Snowflake and PostgreSQL raise; DuckDB returns NULL; Polars null or inf | proved impossible, or reported as `may fail` before the job runs |
| Integer overflow | Polars wraps silently; DuckDB raises; Snowflake's NUMBER(38) doesn't overflow | an error at the declared width, reported as `may fail` unless a precondition rules it out; at the probed versions DuckDB and Spark raise there ([DuckDB](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/duckdb-R15-int-arith.json), [Spark](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/spark-int-arith.json)) and sverify guards Polars ([Polars](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-int-arith.json)). A `SUM` that may overflow is assumed to fit (inferred) and checked on the data before the run |
| NaN | in SQL engines NaN equals itself and is above every number (`NaN > 30` is TRUE); in Python and pandas it compares False | one NaN, as SQL engines have it, on every engine; contracts see it (`~_.v.isnan()` is refused unless proved; `isnan()` of NULL is NULL, so a column that may be NULL asks for `(~_.v.isnan()).fill_null(True)`) |
| `NOT IN` with a NULL | standard SQL returns no rows | refused; write an anti join |
| Guards that don't guard | DuckDB and Polars evaluate both operands of `AND` and `OR`, so `WHERE n <> 0 AND x / n > 1` can still fail; Polars evaluates a constant `when` branch once for the whole query, so it raises even where no row takes it | the runtime-error analysis only counts guards that hold: a `CASE` branch, `NULLIF`, a filter below a projection ([Guards](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/how-to-guards.md#guards)); a constant that raises makes the whole plan raise |
| NULL ordering | PostgreSQL and Snowflake put NULLs last ascending and first descending, DuckDB last both ways, Spark first ascending, a Polars sort first | every `ORDER BY` says where NULLs go |

Front ends change meaning too: the catalogue found Ibis rewriting TPC-H Q11's threshold (a total over all parts) into each part's own sum, so the query compared each part with itself, and nothing failed. [backend_semantics.py](https://github.com/AlexanderNenninger/substrait-lean/blob/main/catalogue/backend_semantics.py) checks every such quirk against the model.


# How it works, in brief

An overview, in four steps; [trusted-base.md](../design/trusted-base.md) says exactly what is proved and what each result rests on.

1.  A transform's Ibis expression, or its SQL, becomes a Substrait plan: Ibis through a producer sverify ships, SQL through sverify's own lift.
2.  `substrait-check`, the checker written in Lean, reads the plan into its model of what a plan means (the reference semantics) and proves the contract, the absence of runtime errors and the plan's bound on doubles, or says why it can't. The theorems behind each claim are checked by Lean's kernel and listed in [proved-theorems.md](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/proved-theorems.md).
3.  For a refresh, the checker derives a delta plan, proved equal to a full recompute, which runs on the inserts and deletes alone.
4.  For each engine, sverify writes the checked plan with every choice spelled out and a shim where the engine differs from the reference. The shims and DuckDB's lowering are proved against the model of each engine's functions, the Polars and Spark translations are tested ([what is trusted](../design/trusted-base.md)), and the route says how the proof carries over.

[how-it-works.md](../design/how-it-works.md) follows each step in detail, with the checker's output; [reference-semantics.md](../semantics/reference-semantics.md) says what a plan means, row by row.


# Where next

- The [tour](https://github.com/AlexanderNenninger/substrait-lean/blob/main/README.md#the-tour): eight notebooks, three complete jobs and five guides, to contracts, to pipelines and engines, to running in production, to the engines one by one and to dbt.
- [How to](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/tasks.md): one section per task, from the command line to credentials, OpenLineage and ODCS.
- The [API reference](https://alexandernenninger.github.io/substrait-lean/reference/): every public function and class.
- The [ledgers](https://alexandernenninger.github.io/substrait-lean/ledgers/): what sverify knows about each engine, and the upstream bugs it works around.
