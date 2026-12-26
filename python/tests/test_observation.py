"""Postconditions that name the observation (`sv.equivalent`, #444 D11, D12, D18)."""

from __future__ import annotations

import json
import math
import subprocess
import sys
import unicodedata
from datetime import datetime
from typing import Any, Literal

import ibis
import pyarrow as pa
import pytest
from hypothesis import given
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from _repo import ROOT, needs_repo
from sverify.engine import checker_path
from sverify.observation import (
    _COMPONENTS,
    _STRINGS,
    EXACT,
    PLAN_BOUND,
    Lenses,
    Within,
    string_key,
)

T = ibis.table({"k": "int64", "x": "float64", "s": "string", "ts": "timestamp"}, name="t")


def test_default_is_multiset_exact() -> None:
    q = sv.equivalent()
    assert q == Lenses()
    assert q.ignored() == ["rows"]
    assert EXACT.refines(q) and not q.refines(EXACT)


def test_refinement_is_componentwise() -> None:
    fine = sv.equivalent(floats=sv.within(rel=1e-12))
    coarse = sv.equivalent(floats=sv.within(rel=1e-6), timestamps="ms")
    assert fine.refines(coarse)
    assert not coarse.refines(fine)
    assert coarse.coarser_than(fine) == ["floats", "timestamps"]
    # Rows as a sequence and strings up to NFC are incomparable with their swap.
    a = sv.equivalent(rows="sequence", strings="nfc")
    b = sv.equivalent(rows="multiset", strings="exact")
    assert not a.refines(b) and not b.refines(a)


def test_tolerances_on_different_bounds_are_incomparable() -> None:
    assert sv.within(abs=1e-9).refines(sv.within(abs=1e-6, rel=1e-6))
    assert not sv.within(abs=1e-9).refines(sv.within(rel=1e-6))
    assert not sv.within(ulps=4).refines(sv.within(ulps=2))


def test_unknown_level_raises() -> None:
    with pytest.raises(ValueError, match="rows"):
        sv.equivalent(rows="bag")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="at least one"):
        sv.within()


@given(
    st.floats(allow_nan=False, allow_infinity=False, width=64).filter(
        lambda x: x < sys.float_info.max
    )
)
def test_one_ulp_apart(x: float) -> None:
    y = math.nextafter(x, math.inf)
    assert sv.within(ulps=1).close(x, y)
    assert not sv.within(ulps=0).close(x, y) or x == y


@pytest.mark.parametrize(
    ("rel", "x", "y", "close"),
    [
        (1.9, 1e308, -1e308, False),  # the gap is 2e308, the bound 1.9e308: both overflow
        (2.0, 1e308, -1e308, True),  # a gap of exactly rel · max
        (1.9, sys.float_info.max, -sys.float_info.max, False),
        (0.5, 1e308, 5e307, True),  # no overflow: the gap is 5e307, the bound 5e307
    ],
)
def test_a_relative_tolerance_does_not_overflow(
    rel: float, x: float, y: float, close: bool
) -> None:
    """`rel · max(|x|, |y|)` and `|x - y|` are computed exactly: values of opposite
    sign near the largest double must not both become an infinity (#4502, Z40)."""
    assert sv.within(rel=rel).close(x, y) is close
    assert sv.within(rel=rel).close(y, x) is close


@pytest.mark.parametrize("big", [sys.float_info.max, -sys.float_info.max])
def test_a_finite_value_is_never_close_to_an_infinity(big: float) -> None:
    """One ulp past the largest double is an infinity, and no tolerance
    makes a finite value close to it: a run that turns a finite value into
    ±inf creates a non-finite value (D-goal 2)."""
    inf = math.copysign(math.inf, big)
    assert math.nextafter(big, inf) == inf
    for w in (sv.within(ulps=1), sv.within(rel=1.0), sv.within(abs=sys.float_info.max)):
        assert not w.close(big, inf)
        assert not w.close(inf, big)


def test_the_order_agrees_with_lean() -> None:
    """`Lenses.refines` orders each component's levels as `Obs.le`
    does (`--options`' `levels`), on every pair of levels both sides name."""
    out = subprocess.run(
        [str(checker_path()), "--options"], capture_output=True, text=True, check=True
    )
    levels = json.loads(out.stdout)["levels"]
    assert set(levels) == {name for name, _ in _COMPONENTS}
    for component, table in levels.items():
        le = {tuple(p) for p in table["le"]}
        names = [n for n in table["levels"] if n in _python_levels(component)]
        assert len(names) >= 2, component
        for a in names:
            for b in names:
                fine: dict[str, Any] = {component: a}
                coarse: dict[str, Any] = {component: b}
                mine = Lenses(**fine).refines(Lenses(**coarse))
                assert mine == ((a, b) in le), (component, a, b)


def test_the_string_levels_are_leans() -> None:
    """Lean's `StringObs` constructors, in Lean's order, are `_STRINGS`."""
    out = subprocess.run(
        [str(checker_path()), "--options"], capture_output=True, text=True, check=True
    )
    assert tuple(json.loads(out.stdout)["levels"]["strings"]["levels"]) == _STRINGS


@given(st.text())
def test_each_string_level_is_a_function_of_the_one_before(s: str) -> None:
    """Equal at `nfc` is equal at `casefold` is equal at `ascii`: a key is a
    function of the previous level's key (`str_mono`), so the levels are
    equivalences that refine one another."""
    t = unicodedata.normalize("NFD", s)
    assert string_key("casefold", s) == string_key("casefold", string_key("nfc", s))
    assert string_key("ascii", s) == string_key("ascii", string_key("casefold", s))
    assert string_key("ascii", s) == string_key("ascii", t)
    assert all(ord(c) < 0x80 for c in string_key("ascii", s))


def test_the_ascii_level_hides_what_it_says() -> None:
    """`docs/core-semantics.md`'s examples: a case or width variant is one string,
    a code point without an ASCII decomposition disappears."""
    a = pa.table({"s": ["Straße", "Søren", "日本", "ﬃ"]})
    b = pa.table({"s": ["STRASSE", "sren", "", "FFI"]})
    assert not sv.equivalent(strings="casefold").equal(a, b)
    assert sv.equivalent(strings="ascii").equal(a, b)
    assert not sv.equivalent(strings="nfc").equal(a, b)
    assert sv.equivalent(strings="ascii").refines(sv.equivalent(strings="ascii"))
    assert sv.equivalent(strings="casefold").refines(sv.equivalent(strings="ascii"))
    assert not sv.equivalent(strings="ascii").refines(sv.equivalent(strings="casefold"))


def _python_levels(component: str) -> tuple[str, ...]:
    if component == "floats":
        return ("exact", "plan")
    return dict(_COMPONENTS)[component]


def test_equal_up_to_the_observation() -> None:
    a = pa.table({"k": [2, 1], "x": [0.1 + 0.2, -0.0]})
    b = pa.table({"k": [1, 2], "x": [0.0, 0.3]})
    assert not sv.equivalent().equal(a, b)
    assert not sv.equivalent(zeros="canon").equal(a, b)
    q = sv.equivalent(floats=sv.within(rel=1e-12), zeros="canon")
    assert q.equal(a, b)
    assert "row" in (
        sv.equivalent(rows="sequence", floats=sv.within(rel=1e-12)).difference(a, b) or ""
    )


@pytest.mark.parametrize(
    ("x", "y"),
    [
        (pa.array([1, 0], pa.int64()), pa.array([True, False])),
        (pa.array([1, 0], pa.int64()), pa.array([1.0, 0.0])),
        (pa.array(["1"]), pa.array([1], pa.int64())),
        (pa.array([[1]], pa.list_(pa.int64())), pa.array([[True]], pa.list_(pa.bool_()))),
    ],
)
def test_columns_of_another_kind_differ(x: pa.Array, y: pa.Array) -> None:
    """`1 == True == 1.0` in Python, so a comparison of the values alone took an integer
    column for a Boolean one (#4502, Z44): the kinds of the columns are compared too."""
    a, b = pa.table({"c": x}), pa.table({"c": y})
    q = sv.equivalent()
    assert not q.equal(a, b)
    assert "types" in (q.difference(a, b) or "")


def test_widths_and_dictionaries_are_one_kind() -> None:
    a = pa.table({"i": pa.array([1], pa.int32()), "s": pa.array(["a"]).dictionary_encode()})
    b = pa.table({"i": pa.array([1], pa.int64()), "s": pa.array(["a"], pa.large_string())})
    assert sv.equivalent().equal(a, b)


@pytest.mark.parametrize(
    "one, other, value",
    [
        (pa.string(), pa.string_view(), "a"),
        (pa.binary(), pa.large_binary(), b"a"),
        (pa.binary(), pa.binary_view(), b"a"),
        (pa.list_(pa.int64()), pa.list_view(pa.int64()), [1]),
        (pa.list_(pa.int64()), pa.large_list_view(pa.int64()), [1]),
    ],
)
def test_layouts_of_one_type_are_one_kind(one, other, value) -> None:
    """Polars' `to_arrow()` gives view layouts; they hold the same values."""
    a = pa.table({"c": pa.array([value], one)})
    b = pa.table({"c": pa.array([value], other)})
    for q in (sv.equivalent(), sv.equivalent(rows="sequence", elements="multiset")):
        assert q.equal(a, b)


def test_casefold_reads_a_view_column_as_a_string_column() -> None:
    """A Polars view column folds as a DuckDB string column does, nested too."""
    q = sv.equivalent(strings="casefold")
    a = pa.table({"s": pa.array(["A"], pa.string_view()), "l": [["B"]]})
    b = pa.table({"s": ["a"], "l": pa.array([["b"]], pa.list_(pa.string_view()))})
    assert q.equal(a, b)
    assert q.equal(b, a)
    assert not q.equal(a, pa.table({"s": ["c"], "l": [["b"]]}))


def test_canonical_truncates_and_normalises() -> None:
    a = pa.table(
        {
            "s": ["é"],
            "ts": pa.array([datetime(2026, 1, 1, 0, 0, 0, 123456)], pa.timestamp("us")),
        }
    )
    b = pa.table(
        {"s": ["é"], "ts": pa.array([datetime(2026, 1, 1, 0, 0, 0, 123000)], pa.timestamp("us"))}
    )
    assert not sv.equivalent().equal(a, b)
    assert sv.equivalent(strings="nfc", timestamps="ms").equal(a, b)


def test_decimals_up_to_their_scale() -> None:
    from decimal import Decimal

    a = pa.table({"d": pa.array([Decimal("1.50")], pa.decimal128(5, 2))})
    b = pa.table({"d": pa.array([Decimal("1.5")], pa.decimal128(5, 1))})
    assert "scales" in (sv.equivalent().difference(a, b) or "")
    assert sv.equivalent(decimals="value").equal(a, b)


def test_report_names_what_a_condition_depends_on() -> None:
    expr = T.group_by("k").aggregate(avg=T.x.mean(), n=T.k.count(), last=T.ts.max())
    report = sv.verify(
        expr,
        requires={"t": [_.x.between(0, 100), _.x.notnull(), sv.max_rows(1000)]},
        ensures=[
            sv.equivalent(floats=sv.within(rel=1e-9), timestamps="s"),
            _.avg <= 100,
            sv.approx(_.avg <= 100),
            sv.unique("k"),
            sv.unique("last"),
            "n >= 0",
        ],
        counterexamples=0,
    )
    ignores = {c.label: c.ignores for c in report.ensures}
    assert ignores == {
        "(_.avg <= 100)": ("floats",),
        "approx((_.avg <= 100), rel=1e-06)": (),
        "unique(k)": (),
        "unique(last)": ("timestamps",),
        "n >= 0": (),
    }
    assert report.lenses == sv.equivalent(floats=sv.within(rel=1e-9), timestamps="s")
    assert report.verdict == sv.Verdict.UNPROVED
    assert "depends on floats, which the lenses ignore" in report.details()
    assert "lenses: equivalent(" in report.details()
    # `str(report)` lists a postcondition that is proved but depends on what the
    # observation ignores under "Not proved", with the same reason.
    lines = str(report).splitlines()
    start = lines.index("Not proved:")
    shown = [line for line in lines[start + 1 :] if line.startswith("  ")]
    assert any("avg ≤ 100" in line and "depends on floats" in line for line in shown), lines
    assert "  avg ≤ 100" not in lines[:start]


def test_the_checker_names_what_a_condition_depends_on() -> None:
    """The checker reports the components each condition's value depends on
    (`Expr.depends`), and `ignores` reads them (#898): a mean of doubles under
    a tolerance depends on the floats, and `sv.approx` allows for them."""
    expr = T.group_by("k").aggregate(mean_x=T.x.mean(), n=T.k.count())
    report = sv.verify(
        expr,
        requires={"t": [_.x.between(0, 100), _.x.notnull(), sv.max_rows(1000)]},
        ensures=[
            sv.equivalent(floats=sv.within(abs=1e-3)),
            _.mean_x <= 100,
            sv.approx(_.mean_x <= 100),
            _.n >= 0,
        ],
        counterexamples=0,
    )
    plain, approx, count = report.ensures
    assert plain.depends is not None and "floats" in plain.depends
    assert plain.ignores == ("floats",)
    assert approx.ignores == ()
    assert approx.portable
    assert count.depends is not None and "floats" not in count.depends
    assert count.portable


def test_without_an_observation_nothing_changes() -> None:
    """Without doubles, the default (`floats="plan"`) and `sv.equivalent()`
    prove the same, and the report prints no `lenses:` line."""
    expr = T.select("k", y=T.k + 1)
    req = {"t": [_.k.between(0, 100)]}
    plain = sv.verify(expr, requires=req, ensures=[_.y >= 1], counterexamples=0)
    observed = sv.verify(expr, requires=req, ensures=[sv.equivalent(), _.y >= 1], counterexamples=0)
    assert plain.verdict == sv.Verdict.PROVED and observed.verdict == sv.Verdict.PROVED
    assert plain.lenses == PLAN_BOUND
    assert observed.lenses == Lenses()
    assert "observes" not in str(plain)


def test_transform_takes_an_observation() -> None:
    @sv.transform(ensures=[sv.equivalent(floats=sv.within(abs=1e-9)), sv.unique("k")])
    def per_key(t):
        return t.group_by("k").aggregate(m=t.x.max())

    con = sv.connect()
    con.put("t", pa.table({"k": [1, 1, 2], "x": [1.0, 2.0, 3.0]}))
    out = per_key(con.table("t")).to_pyarrow()
    assert sorted(out.column("k").to_pylist()) == [1, 2]
    assert per_key.report is not None
    assert isinstance(per_key.report.lenses.floats, Within)


def test_an_open_quantile_is_proved_on_every_allowed_result() -> None:
    """`QUANTILE_CONT` may give any double between its neighbours, so its plan
    is not closed; the analysis bounds every such value, so a postcondition on
    it holds on every allowed result too (rulings 377, 381, 382)."""
    expr = T.group_by("k").aggregate(m=T.x.quantile(0.5))
    report = sv.verify(
        expr,
        requires={"t": [_.x.between(0, 100), _.x.notnull()]},
        ensures=[_.m.isnull() | _.m.between(0, 100)],
        counterexamples=0,
    )
    (m,) = report.ensures
    assert m.proved and m.allowed


def test_two_observations_are_refused() -> None:
    with pytest.raises(ValueError, match="observations"):
        sv.verify(T, ensures=[sv.equivalent(), sv.equivalent(rows="sequence")])


def test_proved_on_every_allowed_result() -> None:
    """A postcondition is proved on every result the reference allows
    (`contract_sound_allowed`, #899). Since D25 a double sum is the exact sum
    rounded once, one value whatever the order, so a postcondition that reads
    it is too."""
    expr = T.group_by("k").aggregate(total=T.x.sum(), n=T.k.count())
    report = sv.verify(
        expr,
        requires={"t": [_.x.between(0, 100), _.x.notnull(), sv.max_rows(1000)]},
        ensures=[_.n >= 0, sv.approx(_.total <= 1e6)],
        counterexamples=0,
    )
    count, total = report.ensures
    assert count.proved and count.allowed
    assert total.proved and total.allowed
    plain = sv.verify(
        T.select("k", y=T.k + 1),
        requires={"t": [_.k.between(0, 9)]},
        ensures=[_.y >= 1],
        counterexamples=0,
    )
    assert plain.ensures[0].proved and plain.ensures[0].allowed


@pytest.mark.parametrize(
    ("zero", "negative_zero"),
    [([0.0, 1.0], [-0.0, 1.0]), ([[0.0]], [[-0.0]]), ([{"a": 0.0}], [{"a": -0.0}])],
    ids=["double", "list", "struct"],
)
def test_one_zero_unless_the_observation_reads_the_members(zero, negative_zero):
    """D48: `floats="plan"` reads one zero, bound or not; exact doubles and
    zeros read the members, also where Arrow's equality takes `-0.0` for
    `0.0` and nested in a list or a struct."""
    a, b = pa.table({"c": zero}), pa.table({"c": negative_zero})
    assert sv.equivalent(floats="plan").equal(a, b)
    assert sv.equivalent(zeros="canon").equal(a, b)
    assert sv.equivalent().reads_members and not sv.equivalent().equal(a, b)
    assert not sv.equivalent(floats="plan").reads_members


@needs_repo
def test_the_docs_state_the_default_observation() -> None:
    """`docs/core-semantics.md` has one row per component with `PLAN_BOUND`'s level."""
    text = (ROOT / "docs" / "core-semantics.md").read_text()
    section = text.split("### The default observation", 1)[1].split("\n### ", 1)[0]
    rows = {
        cells[0].strip("` "): cells[1].strip("` ")
        for line in section.splitlines()
        if line.startswith("| `")
        and len(cells := [c.strip() for c in line.strip("|").split("|")]) > 2
    }
    assert rows == {name: str(getattr(PLAN_BOUND, name)) for name, _ in _COMPONENTS}


def test_a_table_condition_depends_on_the_open_columns_it_reads() -> None:
    """A table condition on a column the reference leaves open (a `FIRST` without an order) depends
    on which row it picks; the checker reports it (`Report.tableIgnores`, #1071)."""
    expr = T.group_by("k").aggregate(first_x=T.x.first(), n=T.k.count())
    report = sv.verify(
        expr,
        requires={"t": [sv.max_rows(1000)]},
        ensures=[sv.unique("first_x"), sv.unique("n")],
        counterexamples=0,
    )
    picked, counted = report.ensures
    assert picked.ignores == ("picks",)
    assert counted.ignores == ()


def test_a_table_condition_on_a_nanosecond_timestamp_depends_on_the_timestamps() -> None:
    """A nanosecond timestamp falls under `timestamps` as a microsecond one does
    (`ContractCheck.kindComponent`, #1071)."""
    n = ibis.table({"k": "int64", "ts": "timestamp(9)"}, name="n")
    report = sv.verify(
        n.group_by("k").aggregate(last=n.ts.max()),
        requires={"n": [sv.max_rows(1000)]},
        ensures=[sv.equivalent(timestamps="s"), sv.unique("last")],
        counterexamples=0,
    )
    (cond,) = report.ensures
    assert cond.ignores == ("timestamps",)


def test_a_proved_table_condition_keeps_the_order_of_the_lists_it_reads() -> None:
    """`unique(k, xs)` is proved by the key `k`, but reads a list column whose element order the
    default observation ignores: it depends on "elements" whether or not `xs` is also an open
    `collect` (an open column applies only where a condition is unproved)."""
    expr = T.group_by("k").aggregate(xs=T.x.collect())
    report = sv.verify(
        expr,
        requires={"t": [sv.max_rows(1000)]},
        ensures=[sv.unique("k", "xs")],
        counterexamples=0,
    )
    (cond,) = report.ensures
    assert cond.proved
    assert cond.ignores == ("elements",)


def test_a_proof_the_lenses_undo_is_unproved_everywhere_a_status_is_read() -> None:
    """`unique(k, xs)` is proved, but rests on the order of `xs`, which the
    default observation ignores: `report.unproved` lists it, as the verdict
    counts it, the JSON writes it `fail` with rule `lenses`, and OpenLineage
    does not call it proved (ruling 496, #4936)."""
    import json
    import types

    from sverify.openlineage import contract_facet

    report = sv.verify(
        T.group_by("k").aggregate(xs=T.x.collect()),
        requires={"t": [sv.max_rows(1000)]},
        ensures=[sv.unique("k", "xs")],
        counterexamples=0,
    )
    (cond,) = report.ensures
    assert cond.proved and cond.reason == "lenses"
    assert report.verdict == sv.Verdict.UNPROVED
    assert report.unproved == [cond]
    doc = json.loads(report.to_json())
    (finding,) = doc["ensures"]
    assert (finding["kind"], finding["ruleId"], finding["level"]) == ("fail", "lenses", "error")
    # Format 6 wrote it `pass`, level `note`: both read to the same report.
    old = {**doc, "format": 6, "ensures": [{**finding, "kind": "pass", "level": "note"}]}
    for d in (doc, old):
        back = sv.Report.from_json(json.dumps(d))
        assert back.ensures == report.ensures and back.unproved == back.ensures
    node = types.SimpleNamespace(report=report, schema=None, name="n", _digest=lambda s: "")
    facet = contract_facet(node, plan=False)  # type: ignore[arg-type]
    assert facet is not None and facet["ensures"][0]["status"] == "not_proved"


#: Scalars whose engines' `UPPER` or `LOWER` values differ in `strings="ascii"`'s key
#: (a raise in 3b, #1285). None today: the level hides every difference D51 records.
_ASCII_KEY_EXCEPTIONS: dict[str, set[str]] = {"upper": set(), "lower": set()}


@needs_repo
def test_the_ascii_level_hides_every_case_mapping_difference() -> None:
    """D51's probed tables: for each scalar the engines map differently, and for
    `UPPER` and `LOWER`, every engine's value has the same `ascii` key, but for
    the committed exceptions (`_ASCII_KEY_EXCEPTIONS`)."""
    import sys

    sys.path.insert(0, str(ROOT / "python" / "tools"))
    from sverify_dev.case_mapping import SIGMA, tables

    recorded = json.loads((ROOT / "engines" / "case-differences.json").read_text())
    probed = tables(recorded["engines"])
    for d in ("upper", "lower"):
        scalars = {int(h, 16) for h in recorded[d]["differ"]} | ({SIGMA} if d == "lower" else set())
        odd = set()
        for c in scalars:
            values = {t[d].get(f"{c:04X}", chr(c)) for t in probed.values()}
            if len({string_key("ascii", v) for v in values}) > 1:
                odd.add(f"{c:04X}")
        assert odd == _ASCII_KEY_EXCEPTIONS[d], (d, sorted(odd))


def test_a_zero_tolerance_is_written_in_the_within_text() -> None:
    """`Within(abs=0.0)` prints its zero, not `within()` (#4502 Z83)."""
    assert str(Within(abs=0.0)) == "within(abs=0.0)"
    assert str(Within(abs=0.0, ulps=0)) == "within(abs=0.0, ulps=0)"


# -- nested values and the ordering of rows (#4502) ----------------------------


def _col(values: list, typ: pa.DataType) -> pa.Table:
    return pa.table({"c": pa.array(values, type=typ)})


def test_multiset_elements_of_large_lists_and_structs_sort() -> None:
    """R24: `elements="multiset"` reads a `large_list`, and structs among its
    elements order without a crash."""
    q = sv.equivalent(elements="multiset")
    big = pa.large_list(pa.int64())
    assert q.equal(_col([[2, 1]], big), _col([[1, 2]], big))
    st_ = pa.list_(pa.struct([("a", pa.int64()), ("b", pa.string())]))
    one = _col([[{"a": 2, "b": "x"}, {"a": 1, "b": "y"}]], st_)
    two = _col([[{"a": 1, "b": "y"}, {"a": 2, "b": "x"}]], st_)
    assert q.equal(one, two)
    assert not q.equal(one, _col([[{"a": 1, "b": "y"}, {"a": 3, "b": "x"}]], st_))


@pytest.mark.parametrize("level", ["nfc", "casefold"])
def test_strings_level_reads_strings_in_lists_and_structs(
    level: Literal["nfc", "casefold"],
) -> None:
    """R23, Z43: the strings level reaches into nested values."""
    q = sv.equivalent(strings=level)
    lst = pa.list_(pa.string())
    assert q.equal(_col([["é"]], lst), _col([["é"]], lst))
    stt = pa.struct([("s", pa.string())])
    assert q.equal(_col([{"s": "é"}], stt), _col([{"s": "é"}], stt))
    if level == "casefold":
        assert q.equal(_col([["ABC"]], lst), _col([["abc"]], lst))
    assert not q.equal(_col([["a"]], lst), _col([["b"]], lst))


def test_exact_decimals_compare_nested_scales() -> None:
    """R25: `list<decimal(5,2)>` and `list<decimal(5,1)>` differ in scale."""
    from decimal import Decimal

    a = _col([[Decimal("1.50")]], pa.list_(pa.decimal128(5, 2)))
    b = _col([[Decimal("1.5")]], pa.list_(pa.decimal128(5, 1)))
    assert not sv.equivalent().equal(a, b)
    assert sv.equivalent(decimals="value").equal(a, b)


def test_multiset_rows_of_only_nested_columns_sort() -> None:
    """Z41: reordered rows of list or struct columns are equal as a multiset."""
    lst = pa.list_(pa.int64())
    assert sv.equivalent().equal(_col([[1], [2]], lst), _col([[2], [1]], lst))
    assert not sv.equivalent().equal(_col([[1], [2]], lst), _col([[2], [3]], lst))


def test_multiset_rows_tied_on_scalar_keys_sort_by_nested_columns() -> None:
    """R21: rows with equal scalar keys order by their nested columns."""
    t = pa.struct([("v", pa.int64())])
    a = pa.table({"k": [1, 1], "n": pa.array([{"v": 1}, {"v": 2}], type=t)})
    b = pa.table({"k": [1, 1], "n": pa.array([{"v": 2}, {"v": 1}], type=t)})
    assert sv.equivalent().equal(a, b)


def test_tolerant_multiset_pairs_rows_by_matching() -> None:
    """Z42, R22: a perturbed float key does not make a valid pairing unequal."""
    q = sv.equivalent(floats=sv.within(abs=0.05))
    a = pa.table({"x": [1.00, 1.01], "y": [0.0, 9.0]})
    b = pa.table({"x": [1.03, 1.02], "y": [0.0, 9.0]})
    assert q.equal(a, b)
    c = pa.table({"x": [1.00, 1.01], "y": [0.0, 9.0]})
    d = pa.table({"x": [1.02, 1.03], "y": [9.0, 0.0]})
    assert q.equal(c, d)
    assert not q.equal(c, pa.table({"x": [1.02, 1.03], "y": [9.0, 0.5]}))


def test_the_plans_bound_is_no_part_of_the_level() -> None:
    """R26: `bound` plays no part in `refines`; `Within.refines` compares two."""
    tight = Lenses(floats="plan", bound=sv.within(abs=1e-9))
    loose = Lenses(floats="plan", bound=sv.within(abs=1e-6))
    assert tight.refines(loose) and loose.refines(tight)
    t, u = tight.bound, loose.bound
    assert t is not None and u is not None
    assert t.refines(u) and not u.refines(t)


_bounds = st.sampled_from([None, sv.within(abs=1e-9), sv.within(abs=1e-6), sv.within(rel=1e-6)])
_lenses = st.builds(
    lambda floats, bound, rows: Lenses(rows=rows, floats=floats, bound=bound),
    st.sampled_from(["exact", "plan", sv.within(abs=1e-9), sv.within(abs=1e-6)]),
    _bounds,
    st.sampled_from(["sequence", "multiset"]),
)


@given(_lenses, _lenses, _lenses)
def test_refines_is_a_preorder_on_lenses(a: Lenses, b: Lenses, c: Lenses) -> None:
    """R26: transitive, and equal lenses refine each other."""
    if a.refines(b) and b.refines(c):
        assert a.refines(c)
    if a == b:
        assert a.refines(b) and b.refines(a)


def test_a_plan_lens_without_a_bound_is_the_level_of_one_with() -> None:
    bare = Lenses(floats="plan")
    bounded = Lenses(floats="plan", bound=sv.within(abs=1e-9))
    assert bare.refines(bounded) and bounded.refines(bare)


@pytest.mark.parametrize("given", [{"abs": True}, {"rel": False}, {"ulps": 1.5}, {"ulps": True}])
def test_within_refuses_a_bool_or_a_fractional_ulp_count(given):
    """A bound is a number, never a bool, and a count of ULPs is whole (#4354, T34)."""
    with pytest.raises(ValueError, match="within's"):
        Within(**given)


def test_within_takes_numpy_numbers():
    """A NumPy integer or float is a bound like any other (#4354, T34)."""
    import numpy as np

    assert Within(abs=np.float64(0.5), ulps=np.int64(2)).ulps == 2  # type: ignore[arg-type]
