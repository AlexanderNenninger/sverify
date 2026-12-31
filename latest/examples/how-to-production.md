# Reproducible sinks, engine settings, sharding and pytest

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
</style>

The examples on this page run in order (`python/tests/test_readme.py`), from this setup:

``` python
import ibis
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import Changes, StaticSource

orders = StaticSource(
    pa.table({"id": [1, 2], "customer": ["ada", "bob"], "amount": [30, 5]}), name="orders"
)
orders.apply(Changes(inserts=[(3, "cy", 50)], deletes=[(1, "ada", 30)]))  # now orders holds bob and cy
gcon = sv.connect()
gcon.put("lines", pa.table({"id": [1, 2, 3], "n": [4, 0, 2], "total": [100, 250, 30]}))
lines = gcon.table("lines")
kept = lines.filter(lines.n != 0)
per_line = sv.verify(kept.select(kept.id, per=kept.total // kept.n), requires={"lines": [_.total >= 0]})
```


# Reproducible sinks

A stored node's sink commits each epoch once, so a rerun must give the same result. The sink states what "the same" means with `reproducible=`, one of an output's two lenses. `sv.equivalent()` asks for exact bits, and `sv.equivalent(floats=sv.within(...))` accepts doubles within a tolerance, as the double sum below shows.

Sverify refuses with a [RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError) a refresh whose engine may give another result on a rerun. It also refuses a plan whose ties stay open, since the sink then needs a determined result, and the error names the place. Under `sv.equivalent()` zeros and NaNs are read by their bits too. So a plan that picks a double (such as a `MIN`, a `MAX` or a key of doubles) is refused until it [fixes the member](how-to-engines-and-sql.md#fixing-a-zeros-or-a-nans-member), or the sink states `zeros="canon"`.

Polars's streaming `SUM` of doubles may add in another order each run, so a double sum on Polars states two tolerances:

- the transform's `ensures=[sv.equivalent(floats=sv.within(abs=...))]`, for the route;
- the sink's `reproducible=sv.equivalent(floats=sv.within(abs=...))`, for the rerun.

The transform's tolerance must be at least the plan's bound, each run's distance to the portable profile's value. Two runs may differ by twice that bound. So the sink's absolute tolerance must be at least twice the plan's absolute bound, or its relative tolerance at least the plan's relative bound. With `x` within ±1000 and `max_rows(1000)` that bound is about `2.2e-7`, so `abs=1e-6` passes both.

Exact doubles on a rerun need doubles that are exact on the engine, so sverify refuses `sv.equivalent()` over a double `SUM` or `AVG`. The default (`floats="plan"`) or a tolerance with a row cap is met.

`sv.equivalent()` also reads the sign of each zero (`zeros="exact"`). Where the portable semantics leaves the class open ([D47](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/docs/decisions.md#d47-raise-value-or-open-where-engines-differ)), an engine may give either zero. Where the engine's zero can change from run to run, sverify refuses a rerun under `zeros="exact"`. That covers `MIN`, `MAX`, keys of doubles, and a double `SUM`, `AVG` or `QUANTILE_CONT`, on every engine. On Polars it also covers `+` and `-` of doubles, whose literal kernels pick the zero by morsel.

`zeros="canon"` meets these cases. `zeros="exact"` meets them once a tie-down above the pick fixes its member on the engine ([fixing a zero's or a NaN's member](how-to-engines-and-sql.md#fixing-a-zeros-or-a-nans-member)).

The double sum above, on Polars:

``` python
from sverify.io import DeltaSink

samples = StaticSource(pa.table({"k": [1, 2, 2], "x": [0.1, 0.2, 0.3]}), name="samples")


@sv.transform(
    requires={"samples": [_.x.between(-1000, 1000), sv.max_rows(1000)]},
    ensures=[sv.equivalent(floats=sv.within(abs=1e-6))],
)
def sample_sums(samples):
    return samples.group_by("k").aggregate(total=samples.x.sum())


sums = samples.pipe(sample_sums).write(
    DeltaSink("sample_sums", reproducible=sv.equivalent(floats=sv.within(abs=1e-6)))
)
print(sums.refresh(engine="polars", route="auto").nodes[0].route.taken)
# translated
```

A relative tolerance (`rel=`) fails where the values may cancel, since only an absolute bound holds there. Every sink refuses a result not determined up to row order, such as a `LIMIT` over ties.


# Checking engine settings and versions

A profile's facts were probed under the engine's default settings, at a pinned version (DuckDB 2.0.0, Polars 2.2.0). Before a routed run, sverify reads the settings the plan runs under and compares them:

- DuckDB: a change to `ieee_floating_point_ops`, `default_collation`, `scalar_subquery_error_on_multiple_rows`, `enable_optimizer` or `disabled_optimizers` refuses every run ([sverify.errors.EngineSettingsError](../reference/errors.EngineSettingsError.md#sverify.errors.EngineSettingsError)), and the message says how to restore the setting. A change to `default_null_order`, `default_order`, `integer_division` or `error_on_division_by_zero` refuses the run where the plan relies on a choice that depends on it, and otherwise only warns ([EngineSettingsWarning](../reference/errors.EngineSettingsWarning.md#sverify.errors.EngineSettingsWarning), "this plan does not rely on it"). `preserve_insertion_order` warns ([EngineSettingsWarning](../reference/errors.EngineSettingsWarning.md#sverify.errors.EngineSettingsWarning)), and a plan that follows its input's row order refuses the run while it is off, because DuckDB then numbers the copied rows in any order. `TimeZone` and `Calendar` are not checked, because the SQL sverify writes never reads them.

- Polars: an engine affinity that forces an engine other than streaming (`pl.Config.set_engine_affinity("in-memory")`) refuses the run, since sverify runs Polars's streaming engine.

- Spark: a session of yours refuses the run where its settings differ from `sverify_spark.dialect.SPARK_CONF` and the plan relies on them. Those settings include ANSI mode, `TIMESTAMP_NTZ` and the UTC session time zone. The session sverify starts sets `SPARK_CONF` and reads it back before it runs anything.

- The settings read are recorded on the route ([Route.settings](../reference/types.Route.md#sverify.types.Route.settings), the report JSON's [settings](../reference/types.Route.md#sverify.types.Route.settings)), so a run's record says what it ran under.

- An unprobed patch of the probed minor warns ([EngineVersionWarning](../reference/errors.EngineVersionWarning.md#sverify.errors.EngineVersionWarning)) and is recorded on the route ([Route.unprobed_version](../reference/types.Route.md#sverify.types.Route.unprobed_version)). Another minor or major is refused ([EngineVersionError](../reference/errors.EngineVersionError.md#sverify.errors.EngineVersionError)) until the probes are re-run. You can still run it with `run(..., unverified=True)` ([D70](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/docs/decisions.md#d70-engine-versions-probed-in-range-out-of-range)). To refuse every unprobed version, turn the warning into an error: `warnings.simplefilter("error", sverify.errors.EngineVersionWarning)`.

  An engine that is a service may state a wider range in its profile ([version_range](../reference/engines.Profile.md#sverify.engines.Profile.version_range)), because you don't choose the version it runs: there an unprobed release warns too. A published package can't know what a later release of the service changed. If one changes a value that sverify relies on, the next release of the package lowers the range and its changelog says so.

For SQL of your own, use `lines.get_backend()`, the connection's Ibis DuckDB backend (the backend of a table of the connection). For example: `lines.get_backend().raw_sql("SELECT current_setting('threads')")`.

Sverify runs plans on a cursor of its own. A plain `SET` on the backend leaves sverify's runs alone, and a `SET GLOBAL` reaches them, which the check sees:

``` python
from sverify.errors import EngineSettingsError

lines.get_backend().raw_sql("SET GLOBAL integer_division = true")
try:
    per_line.run(gcon, "duckdb", route="auto")
except EngineSettingsError as e:
    print(e)
# duckdb's integer_division is True, and the facts of semantics="duckdb" hold under False (the facts in engines/duckdb/facts that name integer_division): ...
lines.get_backend().raw_sql("SET GLOBAL integer_division = false")
```


# Sharding and optimizing plans

`sverify.engines.run_sharded(plan, shards, broadcast=...)` runs a plan, such as `report.internal_plan`, on each shard of its data and combines the results. A Lean theorem proves that the combined result equals the result on all the data, except for a `SUM` or `AVG` of doubles, which agrees within a bound (below). Each kind of plan combines its own way:

- Filters, projections and joins with a broadcast table are concatenated.
- `COUNT`, integer `SUM`, `MIN` and `MAX` combine in two phases.
- With split keys (`keys={"orders": ["region"]}`, as a partition column guarantees), aggregates grouped by the key, co-partitioned joins and tie-free windows run per shard.
- `SUM` and `AVG` of doubles split where `reproducible=` accepts doubles within a tolerance, as a sink's `reproducible=` states it. `sv.equivalent(floats="plan")` accepts the bound `Shard.lean` proves over the reals (`sharded_near`). `sv.equivalent(floats=sv.within(abs=...))` raises where a row's bound exceeds the tolerance. `tolerance=True` returns that bound per row, on how far each row is from the one-pass sum ([Sharded `SUM` and `AVG`](../design/float-bounds.md#sharded-sum-and-avg)). Where a `HAVING` reads such a double, the bound does not cover which groups survive: a group near the threshold may be kept or dropped, and [Sharded.rows_exact](../reference/engines.Sharded.md#sverify.engines.Sharded.rows_exact) is False. [run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) raises `ValueError` there unless `floats="plan"` and `tolerance=True` ask for the bound.

Anything else raises [NotShardable](../reference/errors.NotShardable.md#sverify.errors.NotShardable) with the reason.

The checker also rewrites the transformation with what the preconditions establish, such as dropping a `DISTINCT` over a key. [Proved rewrites](how-to-rewrites.md) shows which rules applied and how to turn them on or off per run.


# Testing with pytest

Installing sverify registers a pytest plugin, so your suite can test its transforms without a conftest. Your tests can use these:

- `sverify.testing.assert_contract(node)` asserts that a node's contract is proved. With `data=` and `expected=` it also runs the node on those rows, checks the preconditions and postconditions on them, and diffs the output against the expected rows.
- `assert_engines_agree(node, data)` runs the node on every installed engine that runs in your process (DuckDB and Polars, not Spark) and diffs their results.
- `cases(node)` is a Hypothesis strategy of inputs that meet the preconditions. It checks them on an engine, so it needs `pip install 'sverify[testing]'` beside an engine's extra, such as `sverify[testing,duckdb]`.
- The fixture `sv_source(rows, schema, name=...)` is an in-memory source.
- The fixture `sv_engine` runs a test once per installed engine that runs in your process, as [assert_engines_agree](../reference/testing.assert_engines_agree.md#sverify.testing.assert_engines_agree) does (`--sv-engines=duckdb,polars` picks them).

[`python/tests/test_plugin_example.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/tests/test_plugin_example.py) is an example test file, and [`python/tests/test_tour.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/tests/test_tour.py) tests the tour's transforms the same way.

A test of a transform, in one file:

``` python
from sverify.testing import assert_contract, assert_engines_agree, source


@sv.transform(
    requires={"orders": [_.amount >= 0, _.amount < 1_000_000_000, sv.unique("id")]},
    ensures=[_.doubled >= 22, sv.unique("id")],
)
def big_orders(orders):
    return orders.filter(orders.amount > 10).select(orders.id, doubled=orders.amount * 2)


def test_big_orders():
    orders = source([], {"id": "int64", "customer": "string", "amount": "int64"}, name="orders")
    node = orders.pipe(big_orders)
    assert_contract(node)  # the contract is proved
    data = {"orders": [(1, "ada", 30), (2, "bob", 5)]}
    assert_contract(node, data=data, expected=[(1, 60)])  # and holds on these rows
    assert_engines_agree(node, data)  # every installed engine agrees


test_big_orders()
```

A failure lists the offending rows: those that break a precondition, or the expected rows that are missing or unexpected.
