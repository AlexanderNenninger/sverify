"""`sverify.testing` and the pytest plugin (`sverify.pytest_plugin`): the
fixtures, the assertions and their messages, and `cases`.

The plugin's tests run pytest inside pytest (pytester), on
`test_plugin_example.py` and on small test files written here.
"""

import math
import warnings
from decimal import Decimal
from importlib.metadata import entry_points
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import ibis
import pyarrow as pa
import pytest
from hypothesis import given, settings
from ibis import _

import sverify as sv
from sverify import observation, testing
from sverify._lean_eval import inline_tables, lean_values
from sverify.testing import (
    assert_contract,
    assert_engines_agree,
    cases,
    installed_engines,
    source,
)

pytest_plugins = ["pytester"]

ORDERS = {"id": "!int64", "customer": "string", "amount": "!int64"}
CUSTOMERS = {"name": "!string", "city": "string"}


@sv.transform(
    requires={"orders": [sv.unique("id"), _.amount >= 0, "amount < 1000"]},
    ensures=[sv.unique("id"), _.doubled >= 0, _.doubled < 2000],
)
def doubled(orders):
    return orders.select(orders.id, orders.customer, doubled=orders.amount * 2)


def orders_source():
    return source([], ORDERS, name="orders")


# -- the plugin -----------------------------------------------------------------


def test_the_plugin_is_registered():
    [ep] = [ep for ep in entry_points(group="pytest11") if ep.name == "sverify"]
    assert ep.value == "sverify.pytest_plugin"


@pytest.mark.slow
def test_the_example_test_file_passes(pytester, monkeypatch):
    monkeypatch.setenv("SVERIFY_ENGINE", "duckdb")  # its tests name no engine
    example = Path(__file__).with_name("test_plugin_example.py").read_text()
    pytester.makepyfile(test_example=example)
    result = pytester.runpytest_subprocess("-p", "no:cacheprovider")
    engines = len(installed_engines())
    result.assert_outcomes(passed=3 + engines)
    result.stdout.no_fnmatch_line("*warning*")


@pytest.mark.slow
def test_sv_engine_runs_once_per_engine(pytester):
    pytester.makepyfile(
        """
        def test_engine(sv_engine):
            assert sv_engine in ("duckdb", "polars")
        """
    )
    result = pytester.runpytest_subprocess("-v")
    for engine in installed_engines():
        result.stdout.fnmatch_lines([f"*test_engine?{engine}? PASSED*"])
    result.assert_outcomes(passed=len(installed_engines()))
    result = pytester.runpytest_subprocess("-v", "--sv-engines=duckdb")
    result.stdout.fnmatch_lines(["*test_engine?duckdb? PASSED*"])
    result.assert_outcomes(passed=1)


@pytest.mark.parametrize("names", [",", " "])
def test_sv_engines_that_name_no_engine_are_refused(pytester, names):
    """Z103: an empty parameter set would skip every `sv_engine` test."""
    pytester.makepyfile("def test_engine(sv_engine):\n    pass\n")
    result = pytester.runpytest_subprocess(f"--sv-engines={names}")
    result.stderr.fnmatch_lines([f"*names no engine: {names!r}*"])
    assert result.ret == pytest.ExitCode.USAGE_ERROR


def test_the_plugin_can_be_turned_off(pytester):
    pytester.makepyfile("def test_source(sv_source):\n    pass\n")
    result = pytester.runpytest_subprocess("-p", "no:sverify")
    result.stdout.fnmatch_lines(["*fixture 'sv_source' not found*"])
    result.assert_outcomes(errors=1)


def test_a_failing_assertion_reads_well(pytester, monkeypatch):
    monkeypatch.setenv("SVERIFY_ENGINE", "duckdb")  # the test it runs names no engine
    pytester.makepyfile(
        """
        from ibis import _
        import sverify as sv
        from sverify.testing import assert_contract

        @sv.transform(
            requires={"orders": [_.amount >= 0, _.amount < 2**62]},
            ensures=[_.doubled >= 0],
        )
        def doubled(orders):
            return orders.select(orders.id, doubled=orders.amount * 2)

        def test_doubled(sv_source):
            orders = sv_source([], {"id": "int64", "amount": "int64"}, name="orders")
            assert_contract(
                doubled(orders),
                data={"orders": [(1, 30), (2, 4)]},
                expected=[(1, 60), (2, 9)],
            )
        """
    )
    result = pytester.runpytest_subprocess()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "*AssertionError: doubled on duckdb does not give the expected rows:",
            "*missing (1 expected row(s) not produced):",
            "*{'id': 2, 'doubled': 9}",
            "*unexpected (1 row(s) not expected):",
            "*{'id': 2, 'doubled': 8}",
        ]
    )
    # The traceback stops at the test, not inside sverify.testing.
    result.stdout.no_fnmatch_line("*sverify/testing.py*")


# -- source --------------------------------------------------------------------


def test_source_takes_tuples_dicts_or_arrow():
    a = source([(1, "ada", 3)], ORDERS, name="orders")
    b = source([{"id": 1, "customer": "ada", "amount": 3}], ORDERS, name="orders")
    c = source(a.table, name="orders")
    assert a.table == b.table == c.table
    assert not a.table.schema.field("id").nullable
    assert a.name == "orders" and a.version == 0
    with pytest.raises(TypeError, match="needs a schema"):
        source([(1,)], name="t")


# -- assert_contract -------------------------------------------------------------


def test_assert_contract_returns_the_output():
    out = assert_contract(
        doubled(orders_source()),
        data={"orders": [{"id": 1, "customer": "ada", "amount": 3}]},
        expected=[{"id": 1, "customer": "ada", "doubled": 6}],
    )
    assert out.to_pylist() == [{"id": 1, "customer": "ada", "doubled": 6}]
    assert assert_contract(doubled(orders_source())) is None


def test_an_expected_row_with_other_columns_fails():
    """An expected mapping is compared on its own keys too (#4272)."""
    node = doubled(orders_source())
    data = {"orders": [{"id": 1, "customer": "ada", "amount": 3}]}
    with pytest.raises(AssertionError, match="extra 'amount'"):
        assert_contract(
            node, data=data, expected=[{"id": 1, "customer": "ada", "doubled": 6, "amount": 9}]
        )
    with pytest.raises(AssertionError, match="no 'doubled'"):
        assert_contract(node, data=data, expected=[{"id": 1, "customer": "ada"}])


def test_the_helpers_take_an_observation_in_ensures():
    """`sv.equivalent()` states how the output is observed, not a row
    condition: the helpers check only the conditions (#4272)."""

    @sv.transform(requires={"t": [_.id >= 0]}, ensures=[sv.equivalent(), _.id >= 0])
    def ids(t):
        return t.select(t.id)

    node = ids(source([(1,)], {"id": "!int64"}, name="t"))
    assert assert_contract(node, {"t": [(1,)]}, expected=[(1,)]) is not None
    assert_engines_agree(node, {"t": [(1,)]})


def test_a_sequence_contract_compares_the_order():
    """Under `rows="sequence"` the expected rows are compared in order, and the
    difference names the row (ruling 500, #4939)."""

    @sv.transform(requires={"t": [sv.unique("id")]}, ensures=[sv.equivalent(rows="sequence")])
    def ordered(t):
        return t.order_by("id")

    node = ordered(source([], {"id": "!int64"}, name="t"))
    assert_contract(node, {"t": [(2,), (1,)]}, expected=[(1,), (2,)])
    with pytest.raises(AssertionError, match=r"row 0 of column id: 1 and 2"):
        assert_contract(node, {"t": [(1,), (2,)]}, expected=[(2,), (1,)])


def test_a_sequence_contract_whose_order_is_open_is_refused():
    """A plan that does not fix its rows' order is not compared as a sequence
    by a bag: the helper refuses it, as a run's route does (#4939)."""

    @sv.transform(ensures=[sv.equivalent(rows="sequence")])
    def unordered(t):
        return t.select(t.id)

    node = unordered(source([], {"id": "!int64"}, name="t"))
    with pytest.raises(AssertionError, match="does not fix their order"):
        assert_contract(node, {"t": [(1,), (2,)]}, expected=[(1,), (2,)])


def test_an_exact_doubles_contract_compares_the_last_digit():
    """`floats="exact"` compares doubles exactly; the fallback, with no
    observation, rounds them to 12 digits (#4939)."""
    above = math.nextafter(0.5, 1.0)

    @sv.transform(ensures=[sv.equivalent(floats="exact")])
    def exact(t):
        return t.select(t.x)

    @sv.transform()
    def fallback(t):
        return t.select(t.x)

    data = {"t": [(0.5,)]}
    with pytest.raises(AssertionError, match="column x"):
        assert_contract(exact(source([], {"x": "!float64"}, name="t")), data, expected=[(above,)])
    assert_contract(fallback(source([], {"x": "!float64"}, name="t")), data, expected=[(above,)])


def test_a_contract_with_the_plans_bound_compares_within_it():
    """Under `floats="plan"` an expected double within the plan's bound of the
    output passes and one outside fails; between two engines the bound is
    twice it (F281, #4939)."""

    @sv.transform(
        requires={"t": [_.x.between(-1000, 1000), sv.max_rows(1000)]},
        ensures=[sv.equivalent(floats="plan", zeros="canon", elements="multiset")],
    )
    def means(t):  # a sum's additions round, so the plan has a bound
        return t.group_by("k").aggregate(m=t.x.mean())

    node = means(source([], {"k": "int64", "x": "float64"}, name="t"))
    report = means.report
    assert report is not None and report.lenses.bound is not None
    bound = report.lenses.bound
    assert bound.abs and bound.rel is None and bound.ulps is None
    data = {"t": [(1, 0.25), (1, 0.75)]}  # exactly 0.5 on every engine
    assert_contract(node, data, expected=[(1, 0.5 + bound.abs / 2)])
    with pytest.raises(AssertionError, match="column m"):
        assert_contract(node, data, expected=[(1, 0.5 + 4 * bound.abs)])
    twice = testing._between_runs(report.lenses, report.lenses).bound
    assert twice == type(bound)(abs=2 * bound.abs)


@pytest.mark.parametrize(
    ("got", "expected", "found"),
    [
        (pa.array([1]), [(1.5,)], "expected row 0 of column x is 1.5, which the output's type"),
        (pa.array([1]), [("a",)], "expected row 0 of column x is 'a', which the output's type"),
        (pa.array([1]), [(True,)], "expected row 0 of column x is True"),
        (pa.array([1]), pa.table({"x": [1.0]}), "column x: types int64 and double"),
        (
            pa.array([Decimal("1.5")], pa.decimal128(10, 1)),
            pa.table({"x": pa.array([Decimal("1.50")], pa.decimal128(10, 2))}),
            "column x: scales 1 and 2",
        ),
        (pa.array([[1, 2]]), [([1, 2.5],)], "expected row 0 of column x is [1, 2.5]"),
        (pa.array([0.5], pa.float32()), [(0.1,)], "row 0 of column x: 0.5 and 0.1"),
    ],
)
def test_an_expected_value_is_never_cast_to_the_output(got, expected, found):
    """Arrow would cast 1.5 to an integer 1 and rescale a decimal: the
    difference is reported under the lens, and an Arrow table keeps its types."""
    [line, *_] = testing._diff(pa.table({"x": got}), expected, sv.equivalent())
    assert found in line


def test_expected_rows_the_output_holds_are_equal():
    got = pa.table(
        {
            "i": pa.array([1, None], pa.int32()),
            "f": pa.array([0.5, math.nan], pa.float32()),
            "d": pa.array([Decimal("1.50"), None], pa.decimal128(10, 2)),
            "l": pa.array([[1.0], None], pa.list_(pa.float32())),
            "s": [{"a": "x"}, None],
            "m": pa.array([[("k", 1)], None], pa.map_(pa.string(), pa.int64())),
        }
    )
    rows = [
        (1, 0.5, Decimal("1.5"), (1.0,), {"a": "x"}, {"k": 1}),
        (None, math.nan, None, None, None, None),
    ]
    assert testing._diff(got, rows, sv.equivalent()) == []


def test_doubles_of_a_plan_without_a_bound_are_compared_exactly():
    """And the failure says why, where the report has no bound to allow."""
    got, lenses = pa.table({"x": [0.1 + 0.2]}), sv.equivalent(floats="plan")
    assert lenses.bound is None
    lines = testing._diff(got, [(0.3,)], lenses)
    assert "row 0 of column x" in lines[0] and "no bound on the plan's doubles" in lines[1]


def test_expected_rows_are_a_bag():
    node = doubled(orders_source())
    data = {"orders": [(1, "a", 1), (2, "a", 1), (3, None, 0)]}
    assert_contract(node, data=data, expected=[(3, None, 0), (2, "a", 2), (1, "a", 2)])
    with pytest.raises(AssertionError) as e:  # a row twice: once is missing
        assert_contract(node, data=data, expected=[(3, None, 0), (2, "a", 2), (2, "a", 2)])
    assert str(e.value).splitlines()[1:] == [
        "  missing (1 expected row(s) not produced):",
        "    {'id': 2, 'customer': 'a', 'doubled': 2}",
        "  unexpected (1 row(s) not expected):",
        "    {'id': 1, 'customer': 'a', 'doubled': 2}",
    ]


def test_bad_test_data_is_named_with_its_rows():
    data = {"orders": [(1, "a", -1), (1, "b", 5), (2, "c", 1000)]}
    with pytest.raises(AssertionError) as e:
        assert_contract(doubled(orders_source()), data=data)
    assert str(e.value).splitlines() == [
        "the test data does not meet what doubled requires:",
        "  2 row(s) of orders violate unique(id):",
        "    {'id': 1, 'customer': 'a', 'amount': -1}",
        "    {'id': 1, 'customer': 'b', 'amount': 5}",
        "  1 row(s) of orders violate (_.amount >= 0):",
        "    {'id': 1, 'customer': 'a', 'amount': -1}",
        "  1 row(s) of orders violate amount < 1000:",
        "    {'id': 2, 'customer': 'c', 'amount': 1000}",
    ]


def test_data_must_name_the_tables_read():
    node = doubled(orders_source())
    with pytest.raises(ValueError, match=r"needs the tables \['orders'\]; missing \['orders'\]"):
        assert_contract(node, data={})
    with pytest.raises(ValueError, match=r"not read: \['other'\]"):
        assert_contract(node, data={"orders": [], "other": []})
    with pytest.raises(TypeError, match="needs data="):
        assert_contract(node, expected=[])  # type: ignore[no-matching-overload]
    with pytest.raises(TypeError, match="expected a sverify.Node"):
        assert_contract(doubled)  # type: ignore[arg-type]


def test_an_unproved_contract_fails():
    @sv.transform(ensures=[_.doubled >= 0], on_unproved="warn", on_inferred="ignore")
    def loose(orders):
        return orders.select(orders.id, doubled=orders.amount * 2)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        node = loose(orders_source())
    with pytest.raises(AssertionError) as e:
        assert_contract(node)
    lines = str(e.value).splitlines()
    assert lines[:2] == ["the contract of loose is not proved:", "  loose:"]
    # After the bounds inferred against overflow (#244).
    assert "      orders: amount < 2**62 (inferred from amount * 2)" in lines
    assert "      doubled ≥ 0: it may be FALSE on some rows" in lines


def test_an_unproved_link_fails():
    @sv.transform(requires={"t": [_.doubled >= 10]}, on_unproved="warn")
    def needs_ten(t):
        return t

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        node = needs_ten(doubled(orders_source()))
    with pytest.raises(AssertionError, match=r"not proved: needs_ten: \(_.doubled >= 10\) on t"):
        assert_contract(node)


def test_a_stored_node_is_data_with_its_guarantees(tmp_path):
    from sverify.io import DeltaSink

    @sv.transform(requires={"t": [_.doubled >= 0, _.doubled < 2000]}, ensures=[_.plus >= 1])
    def plus_one(t):
        return t.select(t.id, plus=t.doubled + 1)

    stored = doubled(orders_source()).write(DeltaSink(str(tmp_path / "doubled")))
    node = plus_one(stored)
    assert_contract(node, data={"doubled": [(1, "a", 4)]}, expected=[(1, 5)])
    with pytest.raises(AssertionError, match=r"2 row\(s\) of doubled violate unique\(id\)"):
        assert_contract(node, data={"doubled": [(1, "a", 4), (1, "b", 2)]})


def test_a_postcondition_violated_on_an_engine_is_reported(monkeypatch):
    node = doubled(orders_source())
    monkeypatch.setattr(
        testing,
        "run_plan",
        lambda *_: pa.table({"id": [1, 1], "customer": ["a", "b"], "doubled": [2, -2]}),
    )
    with pytest.raises(AssertionError) as e:
        assert_contract(node, data={"orders": [(1, "a", 1)]})
    message = str(e.value)
    assert "violates its proved postconditions (please report this as a sverify bug)" in message
    assert "2 output row(s) violate unique(id)" in message
    assert "1 output row(s) violate (_.doubled >= 0)" in message


# -- assert_engines_agree --------------------------------------------------------


def test_engines_agree_on_a_join():
    @sv.transform(requires={"customers": [sv.unique("name")]})
    def cities(orders, customers):
        joined = orders.left_join(customers, orders.customer == customers.name)
        return joined.select(joined.id, joined.city)

    node = cities(orders_source(), source([], CUSTOMERS, name="customers"))
    data = {
        "orders": [(1, "ada", 3), (2, "bob", 4), (3, None, 5)],
        "customers": [("ada", "Paris"), ("cy", None)],
    }
    out = assert_engines_agree(node, data)
    assert sorted(out.to_pylist(), key=lambda r: r["id"]) == [
        {"id": 1, "city": "Paris"},
        {"id": 2, "city": None},
        {"id": 3, "city": None},
    ]


def test_engines_that_disagree_are_diffed(monkeypatch):
    node = doubled(orders_source())
    run_plan = testing.run_plan

    def skewed(con, plan, engine):
        out = run_plan(con, plan, engine)
        return out.slice(0, 1) if engine == "polars" else out

    monkeypatch.setattr(testing, "run_plan", skewed)
    data = {"orders": [(1, "a", 1), (2, "b", 2)]}
    with pytest.raises(AssertionError) as e:
        assert_engines_agree(node, data, engines=["duckdb", "polars"])
    assert str(e.value).splitlines() == [
        "the engines disagree on doubled (duckdb, polars):",
        "  polars differs from duckdb:",
        "  missing (1 expected row(s) not produced):",
        "    {'id': 2, 'customer': 'b', 'doubled': 4}",
    ]
    with pytest.raises(ValueError, match="at least two"):
        assert_engines_agree(node, data, engines=["duckdb"])


@pytest.mark.parametrize("dropping", ["duckdb", "polars"])
def test_an_engine_that_drops_a_column_is_reported(monkeypatch, dropping):
    node = doubled(orders_source())
    run_plan = testing.run_plan

    def narrow(con, plan, engine):
        out = run_plan(con, plan, engine)
        return out.select(["id", "doubled"]) if engine == dropping else out

    monkeypatch.setattr(testing, "run_plan", narrow)
    with pytest.raises(AssertionError) as e:
        assert_engines_agree(node, {"orders": [(1, "a", 1)]}, engines=["duckdb", "polars"])
    assert "  polars differs from duckdb:" in str(e.value).splitlines()
    assert "columns" in str(e.value)


def test_an_engine_is_compared_once():
    with pytest.raises(ValueError, match="at least two distinct"):
        assert_engines_agree(doubled(orders_source()), {"orders": []}, engines=["duckdb"] * 2)


def test_double_keys_are_compared_exactly():
    """1.0 and the next double are two keys, as on DuckDB: a reference to one
    does not match the other, and the two do not repeat a key."""
    above = math.nextafter(1.0, 2.0)

    @sv.transform(
        requires={
            "c": [sv.references("k", to=("p", "k"))],
            "p": [sv.unique("k")],
        }
    )
    def matched(c, p):
        return c.join(p, c.k == p.k).select(c.k)

    keys = {"k": "!float64"}
    node = matched(source([], keys, name="c"), source([], keys, name="p"))
    with pytest.raises(AssertionError, match=r"1 row\(s\) of c violate references"):
        assert_contract(node, data={"c": [(above,)], "p": [(1.0,)]})
    assert_contract(node, data={"c": [(1.0,)], "p": [(1.0,), (above,)]})


def test_an_engine_that_fails_is_reported(monkeypatch):
    node = doubled(orders_source())
    run_plan = testing.run_plan

    def broken(con, plan, engine):
        if engine == "polars":
            raise RuntimeError("boom")
        return run_plan(con, plan, engine)

    monkeypatch.setattr(testing, "run_plan", broken)
    with pytest.raises(AssertionError, match="polars failed: RuntimeError: boom"):
        assert_engines_agree(node, {"orders": [(1, "a", 1)]}, engines=["duckdb", "polars"])


# -- cases ---------------------------------------------------------------------


def test_cases_meet_the_preconditions():
    @sv.transform(
        requires={
            "orders": [
                sv.unique("id"),
                _.amount > 3,
                sv.references("customer", to=("customers", "name")),
            ],
            "customers": [sv.unique("name"), "city <> 'x'"],
        }
    )
    def cities(orders, customers):
        joined = orders.join(customers, orders.customer == customers.name)
        return joined.select(joined.id, joined.city)

    node = cities(orders_source(), source([], CUSTOMERS, name="customers"))
    seen = {"orders": 0, "customers": 0, "output": 0}

    @settings(max_examples=40, deadline=None, derandomize=True)
    @given(cases(node, max_rows=4))
    def check(data):
        assert set(data) == {"orders", "customers"}
        assert all(t.num_rows <= 4 for t in data.values())
        out = assert_contract(node, data=data)  # raises on data that violates `requires`
        for name in ("orders", "customers"):
            seen[name] += data[name].num_rows
        seen["output"] += out.num_rows

    check()
    # The repair keeps rows: the examples are not all empty.
    assert all(n > 0 for n in seen.values()), seen


def test_cases_copy_a_composite_foreign_key_from_one_referenced_row():
    """Each referencing row takes all its parts from one row of `p`: with p's
    rows (1, 'a') and (2, 'b'), the row (1, 'b') never appears (#2223)."""
    small = {"x": [_.x.isin([1, 2])], "y": [_.y.isin(["a", "b"])]}

    @sv.transform(
        requires={
            "o": [*small["x"], *small["y"], sv.references("x", "y", to=("p", ["x", "y"]))],
            "p": [*small["x"], *small["y"]],
        }
    )
    def joined(o, p):
        return o.join(p, [o.x == p.x, o.y == p.y]).select(o.x)

    pairs = {"x": "int64", "y": "string"}
    node = joined(source([], pairs, name="o"), source([], pairs, name="p"))
    seen = 0

    @settings(max_examples=60, deadline=None, derandomize=True)
    @given(cases(node, max_rows=4))
    def check(data):
        nonlocal seen
        referenced = set(zip(*data["p"].to_pydict().values(), strict=True))
        for row in zip(*data["o"].to_pydict().values(), strict=True):
            assert None in row or row in referenced, (row, referenced)
            seen += None not in row

    check()
    assert seen > 0


def test_cases_meet_the_table_conditions():
    """`max_rows` and `non_overlapping` hold on every example, as `unique`
    and the foreign keys do (#3734)."""

    @sv.transform(requires={"t": [sv.max_rows(2), sv.non_overlapping("lo", "hi")]})
    def same(t):
        return t

    node = same(source([], {"lo": "!int64", "hi": "!int64"}, name="t"))
    seen = 0

    @settings(max_examples=60, deadline=None, derandomize=True)
    @given(cases(node, max_rows=4))
    def check(data):
        nonlocal seen
        assert_contract(node, data=data)  # raises on data that violates `requires`
        seen += data["t"].num_rows

    check()
    assert seen > 0


def test_cases_draw_timestamps_from_a_range():
    """Under `unique(ts)` a table gets more than two rows: the timestamps are
    drawn from a range, not only the epoch, 2024-01-01 and the plan's
    constants, so a device's readings can follow one another."""

    @sv.transform(requires={"r": [sv.unique("ts")]})
    def same(r):
        return r

    node = same(source([], {"ts": "!timestamp"}, name="r"))
    most = 0

    @settings(max_examples=20, deadline=None, derandomize=True)
    @given(cases(node, max_rows=5))
    def check(data):
        nonlocal most
        most = max(most, data["r"].num_rows)

    check()
    assert most >= 3


def test_cases_refuses_types_it_cannot_generate():
    @sv.transform()
    def same(t):
        return t

    node = same(source([], {"xs": "array<int64>"}, name="t"))
    with pytest.raises(TypeError, match=r"cannot generate values of t.xs"):
        cases(node)


# -- an Ibis expression a contracted transform returned (#711) ----------------------


def test_assert_contract_takes_the_ibis_table_a_transform_returned():
    @sv.transform(requires={"orders": [_.amount >= 0, _.amount < 1000]}, ensures=[_.doubled >= 0])
    def doubled_ibis(orders):
        return orders.select(orders.id, doubled=orders.amount * 2)

    orders = ibis.table({"id": "int64", "amount": "int64"}, name="orders")
    expr = doubled_ibis(orders)
    assert assert_contract(expr) is None
    rows = pa.table({"id": [1, 2], "amount": [30, 0]})
    for data in (rows, rows.to_pylist(), [(1, 30), (2, 0)]):
        out = assert_contract(expr, data={"orders": data}, expected=[(1, 60), (2, 0)])
        assert out.num_rows == 2
    with pytest.raises(AssertionError, match=r"violate \(_.amount >= 0\)"):
        assert_contract(expr, data={"orders": [(1, -1)]})
    with pytest.raises(TypeError, match="has no contract"):
        assert_contract(orders)


# -- inline_tables: the columns a plan reads, typed from the read --------------------


def test_inline_tables_types_nested_values_from_the_columns():
    """An empty list and a NULL take their column's type, and of rows given
    by name only the columns the plan reads are inlined: the producer leaves
    an unread struct column out of the read."""
    import json

    from sverify.ibis_substrait import to_substrait_json

    t = ibis.table(
        {"id": "int64", "ss": "array<string>", "st": "struct<a: int64, b: string>"}, name="t"
    )
    rows = [
        {"id": 1, "ss": ["a", None], "st": {"a": 1, "b": "x"}},
        {"id": 2, "ss": [], "st": None},
        {"id": 3, "ss": None, "st": {"a": None, "b": None}},
    ]

    def lean(expr):
        return lean_values(
            json.dumps(inline_tables(json.loads(to_substrait_json(expr)), {"t": rows}))
        )

    assert sorted(lean(t.select("id", n=t.ss.length(), c=t.ss.contains("a")))) == [
        (1, 2, True), (2, 0, False), (3, None, None)
    ]  # fmt: skip
    assert sorted(lean(t.select("id", a=t.st.a, b=t.st.b))) == [
        (1, 1, "x"), (2, None, None), (3, None, None)
    ]  # fmt: skip
    # Tuples are the read's columns, in order: here the struct is not read.
    plan = json.loads(to_substrait_json(t.select("id", n=t.ss.length())))
    with pytest.raises(ValueError, match="reads 2 columns"):
        inline_tables(plan, {"t": [(1, ["a"], {"a": 1, "b": "x"})]})


def test_inline_tables_reads_rows_and_structs_by_name():
    """The schema's `names` list struct fields depth first, also inside a
    list, so a column after `array<struct>` keeps its name; a struct given
    as a dict is read by its field names, whatever the dict's order."""
    import json

    from sverify.ibis_substrait import to_substrait_json

    t = ibis.table(
        {
            "l": "array<struct<w: int64, v: string>>",
            "s": "struct<b: string, a: struct<c: int64, d: int64>>",
            "k": "int64",
        },
        name="t",
    )
    rows = [
        {"k": 1, "l": [{"v": "x", "w": 7}], "s": {"a": {"d": 4, "c": 3}, "b": "y"}},
        {"k": 2, "l": [], "s": None},
    ]
    expr = t.select("k", n=t.l.length(), w=t.l[0].w, b=t.s.b, c=t.s.a.c, d=t.s.a.d)
    plan = inline_tables(json.loads(to_substrait_json(expr)), {"t": rows})
    assert sorted(lean_values(json.dumps(plan))) == [
        (1, 1, 7, "y", 3, 4), (2, 0, None, None, None, None)
    ]  # fmt: skip


def test_two_engines_are_compared_within_the_sum_of_their_own_bounds() -> None:
    """Ruling 547: a loaded engine's doubles may lie further from the portable
    value than the report's bound, which speaks for sverify's engines."""

    def bounded(eps: float | None) -> dict[str, Any]:
        bounds = {} if eps is None else {"abs": {"value": eps, "proved": True}}
        return {"a": {"unbounded": eps is None, "bounds": bounds}}

    report: Any = SimpleNamespace(
        _epsilon=bounded(1.0),
        _engines={
            "mydb": {"epsilon": bounded(4.0)},
            "loose": {"epsilon": bounded(None)},
            "exact": {"epsilon": bounded(0.0)},
        },
    )
    plan = observation.Lenses(floats="plan")
    target = testing._Target("t", {}, {}, "", [], [], plan, False, report)
    duckdb, mydb, loose = (target.lenses_on(e) for e in ("duckdb", "mydb", "loose"))
    assert duckdb is not None and mydb is not None and loose is not None
    assert (duckdb.bound, mydb.bound) == (observation.Within(abs=1.0), observation.Within(abs=4.0))
    assert testing._between_runs(duckdb, mydb).bound == observation.Within(abs=5.0)
    assert testing._between_runs(duckdb, loose).bound is None
    # An exact engine has a bound, of zero.
    exact = target.lenses_on("exact")
    assert exact is not None and exact.bound == observation.Within(abs=0.0)
    for pair in ((exact, mydb), (mydb, exact)):
        assert testing._between_runs(*pair).bound == observation.Within(abs=4.0)
    assert testing._between_runs(exact, loose).bound is None
    assert testing._between_runs(exact, exact).bound == observation.Within(abs=0.0)
    # A tolerance the contract states is the same on every engine.
    stated = observation.Lenses(floats=observation.Within(abs=0.5))
    fixed = testing._Target("t", {}, {}, "", [], [], stated, False, report)
    assert fixed.lenses_on("mydb") is stated and testing._between_runs(stated, stated) is stated


def test_assert_contract_checks_the_postcondition_the_proof_froze():
    """A callable postcondition that reads a variable is read once, when the
    transform is called; changing the variable afterwards changes nothing
    (#5978)."""
    cutoff = {"n": 0}

    @sv.transform(ensures=[lambda t: t.x > cutoff["n"]])
    def positive(t):
        return t.filter(t.x > 0)

    node = positive(source([], {"x": "!int64"}, name="t"))
    cutoff["n"] = 2
    assert_contract(node, data={"t": [(1,)]}, engine="duckdb")
