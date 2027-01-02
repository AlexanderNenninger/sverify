"""The verdict under an engine's own profile (`Report.meaning`, #2545, rulings
308 to 310): the reference's proof carries over where every option the plan
reads is transferred or unreached, each unreached option names its basis, an
option with none leaves the plan unproved under the profile, and an option the
model does not read the engine's table at fails closed."""

import json
import subprocess
from decimal import Decimal

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify import _verdict, report_json, routes
from sverify.engine import checker_path
from sverify.errors import PreconditionError
from sverify.report import OWN_RAISE

SCHEMA = ibis.schema({"k": "int64", "i": "int64", "x": "float64"})


def _verify(expr, engine: str, **kw) -> sv.Report:
    return sv.verify(expr, requires={"t": [_.i.between(-100, 100), _.k.between(0, 9)]},
                     semantics=engine, **kw)  # fmt: skip


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_an_integer_plan_is_proved_under_the_engine_s_profile(engine: str) -> None:
    """Integer arithmetic within its bounds: the issue analysis reports none, and no
    double occurs, so the options the engine moves at are unreached."""
    pytest.importorskip(f"sverify_{engine}")
    t = ibis.table(SCHEMA, name="t")
    r = _verify(t.select(y=t.i + t.k), engine, ensures=[_.y <= 109])
    assert r.meaning is not None and r.meaning.semantics == engine, str(r)
    assert r.meaning.verdict == sv.Verdict.PROVED and not r.meaning.open, r.meaning
    assert r.semantics == "portable"


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_a_max_without_lists_is_proved_under_the_engine_s_profile(engine: str) -> None:
    """`MAX` reads `list_null_order`, which Polars and Spark leave open. A plan
    in which no list or struct occurs never reaches its scope (ruling 310 (1)):
    the basis is `no list`."""
    pytest.importorskip(f"sverify_{engine}")
    t = ibis.table(ibis.schema({"k": "int64", "i": "int64"}), name="t")
    r = _verify(t.group_by("k").aggregate(m=t.i.max()), engine, ensures=[_.m <= 100])
    assert r.meaning is not None, str(r)
    assert r.meaning.bases.get("list_null_order") == "no list", r.meaning
    assert r.meaning.verdict != sv.Verdict.UNPROVED and not r.meaning.open, r.meaning


_LISTED = ibis.table(ibis.schema({"k": "int64", "i": "int64", "l": "array<int64>",
                                  "s": "struct<a: int64>"}), name="t")  # fmt: skip


@pytest.mark.parametrize("engine", ["polars", "spark"])
@pytest.mark.parametrize(
    "plan",
    [
        _LISTED.group_by("k").aggregate(m=_LISTED.i.max()),
        _LISTED.aggregate(m=_LISTED.i.max(), l=_LISTED.l.count()),
        _LISTED.aggregate(m=_LISTED.i.max(where=_LISTED.k > 3)),
        _LISTED.filter(_.k > 100).aggregate(m=_LISTED.i.max()),
        _LISTED.select("l", m=_LISTED.i.max().over(ibis.window(group_by="k"))),
    ],
    ids=["by a key", "over the table", "with a filter", "over no row", "over a window"],
)
def test_a_max_beside_a_list_leaves_list_null_order_unreached(plan, engine: str) -> None:
    """`list_null_order` counts where a call that reads it may take a list (#6467)."""
    pytest.importorskip(f"sverify_{engine}")
    r = _verify(plan, engine)
    assert r.meaning is not None and "list_null_order" not in r.meaning.open, r.meaning
    assert r.meaning.bases.get("list_null_order") == "no list", r.meaning


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_a_max_of_a_sum_beside_a_list_leaves_list_null_order_open(engine: str) -> None:
    """The sum's column has no kind, so the `MAX` may take a list for all the analysis knows
    (ruling 642, R4). Without a list in the table the whole plan's test proves it. A `MAX` of a
    list itself is refused before it gets here: `Rel.listSite`'s `#guard` has it."""
    pytest.importorskip(f"sverify_{engine}")
    for t, opens in ((_LISTED, True), (_LISTED.select("k", "i"), False)):
        t = ibis.table(t.schema(), name="t")
        sums = t.group_by("k").aggregate(n=t.i.sum())
        r = _verify(sums.aggregate(m=sums.n.max()), engine)
        assert r.meaning is not None, r
        assert ("list_null_order" in r.meaning.open) is opens, r.meaning


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_the_verdict_under_the_engine_s_profile_survives_the_json(engine: str) -> None:
    """`meaning` is written and read back whole; a report written before it was
    kept reads back with none (ruling 497, #4949)."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    t = ibis.table(SCHEMA, name="t")
    r = _verify(t.select(y=t.i + t.k), engine, ensures=[_.y <= 109])
    assert r.meaning is not None, str(r)
    assert sv.Report.from_json(r.to_json()).meaning == r.meaning
    doc = json.loads(r.to_json())
    del doc["meaning"]
    assert sv.Report.from_json(doc).meaning is None


NONZERO = "nonzero divisor"
_DIV = ibis.table(SCHEMA, name="t")


@pytest.mark.parametrize(
    ("engine", "expr", "bound"),
    [
        ("duckdb", _DIV.i / 100, 1),
        ("polars", _DIV.i / 100, 1),
        ("polars", _DIV.i % 7, 6),
    ],
    ids=["duckdb-div", "polars-div", "polars-mod"],
)
def test_a_nonzero_constant_divisor_is_the_basis(engine: str, expr, bound: int) -> None:
    """Ruling 458: where every divisor is a nonzero constant, no division is by
    zero, so `on_division_by_zero`, which the engine moves, is unreached (#4130,
    jaffle_shop's `amount / 100`)."""
    pytest.importorskip(f"sverify_{engine}")
    r = _verify(_DIV.select(y=expr), engine, ensures=[_.y <= bound])
    assert r.meaning is not None, str(r)
    assert r.meaning.bases.get("on_division_by_zero") == NONZERO, r.meaning
    assert "on_division_by_zero" not in r.meaning.open, r.meaning


@pytest.mark.parametrize(
    "cols",
    [
        {"y": _DIV.i / 0},
        {"y": _DIV.x / 0.0},
        {"y": _DIV.x / ibis.literal(-0.0)},
        {"y": _DIV.i / _DIV.k},
        {"y": _DIV.i / 100, "z": _DIV.i / _DIV.k},
    ],
    ids=["int-zero", "double-zero", "negative-zero", "column", "constant-and-column"],
)
def test_a_zero_or_column_divisor_is_no_basis(cols: dict) -> None:
    """A zero divisor (`0`, `0.0`, `-0.0`) or a column gives no basis, nor does a
    plan with one constant and one column divisor (ruling 458, B7)."""
    pytest.importorskip("sverify_polars")
    r = _verify(_DIV.select(**cols), "polars", ensures=[_.y.notnull()])
    assert r.meaning is None or r.meaning.bases.get("on_division_by_zero") != NONZERO, r.meaning


ASSUMED = "unreached: issue (assumed, checked on the data)"


def _int_sum(t: ibis.Table) -> ibis.Table:
    return t.group_by("k").aggregate(s=t.i.sum())


def test_an_assumed_sum_is_proved_with_checks_under_polars() -> None:
    """Ruling 341: a `SUM` that may leave 64 bits is an assumed issue, which the
    job checks on the data. Polars wraps there, so `overflow` is open on its
    profile; on a plan without choices, data that passes the checks never
    reaches it. The verdict is PROVED_WITH_CHECKS, as the portable route's, and
    rests on the issues the report assumes, no second list."""
    pytest.importorskip("sverify_polars")
    t = ibis.table(ibis.schema({"k": "int64", "i": "int64"}), name="t")
    r = _verify(_int_sum(t), "polars", ensures=[_.k >= 0])
    assert r.verdict == sv.Verdict.PROVED_WITH_CHECKS, str(r)
    assert [i.kind for i in r.assumed] == ["SUM overflow"], r.assumed
    m = r.meaning
    assert m is not None and m.verdict == sv.Verdict.PROVED_WITH_CHECKS, m
    assert m.bases.get("overflow") == ASSUMED, m
    assert "proved with checks" in m.line(), m.line()


@pytest.mark.parametrize(
    ("how", "summed", "r_requires"),
    [("left", "t", []), ("inner", "v", [_.v.between(0, 100)])],
    ids=["left join, left t", "inner join, right v"],
)
@pytest.mark.parametrize(
    ("keys", "proved"),
    [({"r": [sv.unique("k", "t")]}, True), ({"l": [sv.unique("k", "t")]}, False)],
    ids=["right key", "left key"],
)
def test_an_assumed_sum_over_an_as_of_join_rests_on_the_right_key(
    how, summed, r_requires, keys, proved
) -> None:
    """Ruling 488 F: with `(k, t)` unique on the right side, the as-of match is
    determined (#4675), so the absorber of ruling 341 reaches the assumed
    `SUM` above it, and Polars's open `overflow` is unreached on data that
    passes the checks: proved with checks. A key on the left side alone leaves
    the match open, a choice the absorber needs closed, so `overflow` stays
    open. Under the left join the sum is of the left side's `t`: the right
    side's `v` is NULL where no row matches, and a group of NULLs is a `SUM` of
    no values, which Polars's `empty_group_aggregates` leaves open (ruling 488
    U11)."""
    pytest.importorskip("sverify_polars")
    lt = ibis.table(ibis.schema({"k": "int64", "t": "int64"}), name="l")
    rt = ibis.table(ibis.schema({"k": "int64", "t": "int64", "v": "int64"}), name="r")
    joined = sv.asof_join(lt, rt, on="t", by="k", how=how)
    expr = joined.group_by("k").aggregate(s=joined[summed].sum())
    requires = {"l": [_.t.between(0, 100)], "r": list(r_requires)}
    for side, conds in keys.items():
        requires[side] = [*requires[side], *conds]
    r = sv.verify(expr, requires=requires, semantics="polars", on_inferred="ignore")
    assert "SUM overflow" in [i.kind for i in r.assumed], r.assumed
    assert r.deterministic is proved, str(r)
    m = r.meaning
    assert m is not None, str(r)
    if proved:
        assert m.verdict == sv.Verdict.PROVED_WITH_CHECKS, m
        assert m.bases.get("overflow") == ASSUMED, m
        assert m.open == (), m
    else:
        assert m.verdict == sv.Verdict.UNPROVED, m
        assert m.open == ("overflow",), m


SUMS = {
    "partition": lambda t: t.select("k", s=t.i.sum().over(ibis.window(group_by="k"))),
    "running": lambda t: t.select(
        "k", s=t.i.sum().over(ibis.window(group_by="k", order_by="i", rows=(None, 0)))
    ),
    "last three": lambda t: t.select(
        "k", s=t.i.sum().over(ibis.window(group_by="k", order_by="i", rows=(-2, 0)))
    ),
    "grouped": lambda t: t.group_by("k").aggregate(s=t.i.sum()),
}


@pytest.mark.parametrize("sums", SUMS)
@pytest.mark.parametrize("engine", PROFILED)
def test_a_capped_sum_within_its_type_leaves_overflow_unreached(engine: str, sums: str) -> None:
    """The issue analysis answers for every frame of the input's rows, so a window's `SUM` counts
    as an aggregate's, and it reads the row caps, as the portable verdict does (#6826, ruling 684
    and its amendment C)."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    expr = SUMS[sums](ibis.table(SCHEMA, name="t"))
    bounded = [_.i.between(-100, 100)]
    capped = sv.verify(expr, requires={"t": [*bounded, sv.max_rows(1000)]}, semantics=engine)
    assert not capped.assumed, capped.assumed
    assert capped.meaning is not None and "overflow" not in capped.meaning.open, capped.meaning
    # Without the cap the sum may leave 64 bits.
    loose = sv.verify(expr, requires={"t": bounded}, semantics=engine)
    assert [i.kind for i in loose.assumed] == ["SUM overflow"], loose.assumed
    assert loose.meaning is not None, str(loose)
    # Polars wraps where DuckDB and Spark raise, so only its table opens `overflow`. Its sum of no
    # values is 0, and each of these frames holds its own row's value (#6941).
    if engine == "polars":
        assert capped.meaning.bases.get("overflow") == "unreached: issue", capped.meaning
        assert loose.meaning.bases.get("overflow") != "unreached: issue", loose.meaning
        assert capped.meaning.open == (), capped.meaning
    else:
        assert capped.meaning.verdict == sv.Verdict.PROVED, capped.meaning


@pytest.mark.parametrize("engine", PROFILED)
def test_a_run_refuses_a_table_past_the_cap_its_verdict_rests_on(engine: str) -> None:
    """The verdict under the engine's own profile rests on the cap, so the run counts the rows."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    expr = SUMS["grouped"](ibis.table(SCHEMA, name="t"))
    caps = {"t": [_.i.between(0, 2**61), sv.max_rows(3)]}
    report = sv.verify(expr, requires=caps, semantics=engine)
    row = {"k": 1, "i": 2**61, "x": 0.0}
    con = sv.connect()
    con.put("t", pa.Table.from_pylist([row] * 3))
    assert report.run(con, engine=engine).to_pylist() == [{"k": 1, "s": 3 * 2**61}]
    con.put("t", pa.Table.from_pylist([row] * 4))
    with pytest.raises(PreconditionError, match="max_rows"):
        report.run(con, engine=engine)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    "window",
    [{"group_by": "k"}, {}, {"order_by": "i", "range": (None, 0)}],
    ids=["partition", "whole", "running range"],
)
def test_a_run_checks_an_assumed_window_sum_on_the_data(window: dict, engine: str) -> None:
    """The run checks each real frame's sum, and stops where one doesn't fit. The theorem speaks of
    the same frames, so the check closes `overflow` on Polars, which wraps there (#6960). The first
    table's sums fit, though one of its rows taken twice would not."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    t = ibis.table(SCHEMA, name="t")
    report = sv.verify(t.select("k", s=t.i.sum().over(ibis.window(**window))), semantics=engine)
    assert [i.kind for i in report.assumed] == ["SUM overflow"]
    assert report.meaning is not None, str(report)
    assert "overflow" not in report.meaning.open, report.meaning
    con = sv.connect()
    con.put("t", pa.Table.from_pylist([{"k": 1, "i": 2**62 - n, "x": 0.0} for n in (0, 1)]))
    assert 2**63 - 1 in report.run(con, engine=engine)["s"].to_pylist()
    con.put("t", pa.Table.from_pylist([{"k": 1, "i": 2**62, "x": 0.0}] * 2))
    with pytest.raises(PreconditionError, match="assumed precondition"):
        report.run(con, engine=engine)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    ("window", "fixed"),
    [
        ({}, True),
        ({"order_by": "x", "range": (None, 0)}, True),
        ({"order_by": "i", "rows": (None, 0)}, True),
        ({"order_by": "x", "rows": (None, 0)}, False),
        ({"order_by": "x", "rows": (-2, 0)}, False),
    ],
    ids=["whole", "range", "rows by a key", "rows over ties", "sliding rows over ties"],
)
def test_a_window_sums_check_counts_where_ties_change_no_frame(
    window: dict, fixed: bool, engine: str
) -> None:
    """#6960: the verdict under an engine's own rules rests on the run's check of the `SUM`, which
    the theorem covers where each order of tied rows gives the same frames. The product beside it
    keeps the options on doubles in the plan, which that verdict also has to close."""
    t = ibis.table({"k": "int64", "i": "int64", "x": "float64"}, name="t")
    total = t.i.sum().over(ibis.window(group_by="k", **window))
    report = sv.verify(
        t.select("k", s=total, p=t.x * 10.0),
        requires={"t": [sv.unique("i"), _.i.notnull(), _.x.between(-1e300, 1e300)]},
        semantics=engine,
    )
    assert report.meaning is not None, str(report)
    assert "SUM overflow" in {i.kind for i in report.assumed}
    assert (report.meaning.verdict == sv.Verdict.PROVED_WITH_CHECKS) == fixed, report.meaning


@pytest.mark.parametrize("semantics", ["portable", "duckdb", "spark"])
@pytest.mark.parametrize("factor", [None, "0.1"], ids=["the sum", "what rests on it"])
def test_a_sum_over_ties_is_tested_and_says_why(
    factor: str | None, semantics: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ruling 692, C2 and C3: a running `ROWS` sum with ties, and an overflow that rests on it, keep
    their verdict. The check is tested, with the reason, and no theorem is named for it."""
    if semantics == "spark":
        pytest.importorskip("sverify_spark")
    answers: list[dict] = []
    read = _verdict._assumed_check

    def keep(check: dict, raw: list[dict]) -> object:
        answers.append({"check": check, "issues": raw})
        return read(check, raw)

    monkeypatch.setattr(_verdict, "_assumed_check", keep)
    t = ibis.table({"k": "int64", "i": "int64", "o": "int64"}, name="t")

    def verdict(**frame: object) -> tuple[object, dict]:
        total = t.i.sum().over(ibis.window(group_by="k", order_by="o", **frame))
        answers.clear()
        report = sv.verify(
            t.select("k", s=total if factor is None else total * Decimal(factor)),
            requires={"t": [_.k.notnull(), _.i.notnull()]},
            semantics=semantics,
            counterexamples=0,
        )
        return (report.meaning or report).verdict, answers[0]

    for frame, covered in (({"rows": (None, 0)}, False), ({"range": (None, 0)}, True)):
        got, answer = verdict(**frame)
        # DuckDB and Spark raise where a sum leaves its type, so nothing is left to check there.
        own = sv.Verdict.PROVED_WITH_CHECKS if semantics == "portable" else sv.Verdict.PROVED
        assert got == own, frame
        assert any(i.get("rests_on") for i in answer["issues"]) == (factor is not None)
        check = answer["check"]
        assert check["covered"] == covered
        assert [("every order of the tied rows" in w and "RANGE" in w)
                for w in check["tested_because"]] == ([] if covered else [True])  # fmt: skip
        assert "_sound" not in json.dumps([check["tested_because"], answer["issues"]])


def test_an_assumed_sum_with_a_choice_is_not_proved_under_polars() -> None:
    """Ruling 341 A5: the absorber needs a plan without choices (`Rel.detPlan`).
    A `LIMIT` with no order picks any rows, so `overflow` stays open."""
    pytest.importorskip("sverify_polars")
    t = ibis.table(ibis.schema({"k": "int64", "i": "int64"}), name="t")
    r = _verify(_int_sum(t).limit(3), "polars", ensures=[_.k >= 0])
    assert r.assumed, str(r)
    m = r.meaning
    assert m is not None and m.verdict == sv.Verdict.UNPROVED, m
    assert "overflow" in m.open, m


def test_a_double_sum_is_not_proved_under_polars() -> None:
    """A double `SUM`'s order has no basis (its scope is every call), so the
    postconditions stay unproved under the profile, naming the option."""
    pytest.importorskip("sverify_polars")
    t = ibis.table(SCHEMA, name="t")
    r = sv.verify(t.group_by("k").aggregate(s=t.x.sum()),
                  requires={"t": [_.x.between(0.0, 1.0), _.k.between(0, 9)]},
                  ensures=[_.k >= 0], semantics="polars")  # fmt: skip
    assert r.meaning is not None and r.meaning.verdict == sv.Verdict.UNPROVED
    assert "sum_order" in r.meaning.open
    assert "under polars's own profile: not proved" in r.details()


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_an_unmodelled_option_fails_closed(engine: str) -> None:
    """An option `AllowedI` does not read the engine's table at has no basis where
    a double may occur (rulings 289 N2, 579 R4): a grouping key reads
    `rel.keys`, which Polars's table leaves unmodelled until its key row lands."""
    pytest.importorskip(f"sverify_{engine}")
    profile = routes._options_json().get("profiles", {}).get(engine)
    if profile is None:
        pytest.skip(f"the checker has no profile {engine}")
    unmodelled = {tuple(p) for p in profile["unmodelled"]}
    assert unmodelled <= {("rel.keys", "zero_sign"), ("rel.keys", "nan_equality")}, unmodelled
    t = ibis.table(SCHEMA, name="t")
    r = _verify(t.group_by("k").aggregate(n=t.i.count()), engine, ensures=[_.n >= 0])
    assert r.meaning is not None
    for _group, option in unmodelled:
        assert option in r.meaning.open and option not in r.meaning.bases, r.meaning


#: A call per engine at a pair of ruling 295 W's list (`ProfileTable.anyValueReads`): there
#: the engine's model allows any value at every call of the group.
ANY_VALUE = [
    ("duckdb", "cast.num", "float_to_int", lambda t: t.select(y=t.x.cast("int64"))),
    ("polars", "fp.div", "rounding", lambda t: t.select(y=t.x / 3.0)),
    ("spark", "fp.floor", "float_to_int", lambda t: t.select(y=t.x.floor())),
]


def _any_value(engine: str) -> list[tuple[str, str]]:
    """The engine's W list, as `--realizability` prints it (`any_value`)."""
    out = subprocess.run(
        [str(checker_path()), "--realizability"], capture_output=True, text=True, check=True
    ).stdout
    entry = json.loads(out)[engine]
    return [(p["group"], p["option"]) for p in entry["any_value"]]


def test_a_shim_beside_an_average_doesnt_hide_its_tolerance() -> None:
    """`MAX` of a double takes a shim for `NaN` on Polars, and the average holds only within a
    bound: the route has both, in its text and saved (#6427)."""
    pytest.importorskip("sverify_polars")
    t = ibis.table({"name": "string", "x": "float64", "y": "float64"}, name="t")
    r = sv.verify(
        t.group_by("name").aggregate(m=t.x.max(), a=t.y.mean()),
        requires={"t": [_.y.between(-1e6, 1e6), sv.max_rows(1_000)]},
    )
    route = routes.choose(r, "polars")
    assert route.cls == "shim" and route.shims, route
    assert route.lenses is not None and route.lenses.floats != "exact", route
    assert "doubles within" in str(route) and "NaN" in str(route), str(route)
    back = report_json.route(report_json.route_json(route))
    assert back.lenses == route.lenses, back


def test_a_shim_alone_has_no_tolerance() -> None:
    pytest.importorskip("sverify_polars")
    t = ibis.table({"name": "string", "x": "float64"}, name="t")
    route = routes.choose(sv.verify(t.group_by("name").aggregate(m=t.x.max())), "polars")
    assert route.cls == "shim" and route.lenses is None, route
    assert "doubles within" not in str(route), str(route)


@pytest.mark.parametrize(("engine", "group", "option", "build"), ANY_VALUE,
                         ids=[e for e, *_ in ANY_VALUE])  # fmt: skip
def test_a_call_whose_every_value_is_open_is_not_proved_under_the_profile(
    engine: str, group: str, option: str, build
) -> None:
    """Ruling 315 P3: under `semantics=E` a call at a pair of W's list is unproved, names
    the option, and carries the shared label; the portable route, which runs rest on,
    proves it. Under `semantics="duckdb"` that is the report's verdict (ruling 375 S1):
    a reads gap, since any value meets the postcondition."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    assert (group, option) in _any_value(engine)
    t = ibis.table({"x": "float64"}, name="t")
    r = sv.verify(build(t), requires={"t": [_.x.between(-100, 100)]},
                  ensures=[_.y.isnull() | _.y.notnull()], semantics=engine)  # fmt: skip
    if engine == "duckdb":
        assert r.verdict == sv.Verdict.UNPROVED, str(r)
        assert r.ensures[0].reason == "profile_open", str(r)
    else:
        assert r.verdict == sv.Verdict.PROVED, str(r)
    m = r.meaning
    assert m is not None and m.verdict == sv.Verdict.UNPROVED, m
    assert option in m.open and option in m._any_value, m
    assert "ruling 295 W" in m.line(), m.line()


#: Each place that compares a column; the table has a double `x`, unused or only carried.
_CARRIED = {
    "filter": lambda t, c: t.filter(t[c] > 1),
    "group": lambda t, c: t.group_by(c).aggregate(n=t.count()),
    "join": lambda t, c: t.join(t.view(), c)[[c]],
    "distinct": lambda t, c: t.select(c).distinct(),
    "sort": lambda t, c: t.order_by(c).limit(3),
    "max": lambda t, c: t.aggregate(m=t[c].max()),
    "window": lambda t, c: t.mutate(r=ibis.row_number().over(group_by=c, order_by="i")),
}


def _double_options(expr: ibis.Table, engine: str) -> tuple[set[str], sv.Report]:
    """The options on doubles that stay open under `engine`'s profile."""
    r = sv.verify(expr, requires={"t": [sv.max_rows(1_000)]}, semantics=engine)
    assert r.meaning is not None, str(r)
    return {"zero_sign", "nan_order", "nan_equality"} & set(r.meaning.open), r


@pytest.mark.parametrize("engine", ["polars", "spark"])
@pytest.mark.parametrize("plan", _CARRIED.values(), ids=_CARRIED)
def test_a_double_that_nothing_compares_leaves_the_verdict_as_without_it(plan, engine: str) -> None:
    """Ruling 636: an option on doubles counts where a call or a key that reads it may meet
    one. A table's `FLOAT` column that the plan never compares changes no verdict."""
    pytest.importorskip(f"sverify_{engine}")
    with_x = ibis.table(SCHEMA, name="t")
    without = ibis.table(ibis.schema({"k": "int64", "i": "int64"}), name="t")
    open_, r = _double_options(plan(with_x, "k"), engine)
    bare_open, bare = _double_options(plan(without, "k"), engine)
    assert not open_ and not bare_open, (r.meaning, bare.meaning)
    assert r.meaning is not None and bare.meaning is not None
    assert r.meaning.verdict == bare.meaning.verdict, (r.meaning, bare.meaning)
    assert r.meaning.open == bare.meaning.open, (r.meaning, bare.meaning)


_EXTREMES = {
    "max": lambda t, c: t.aggregate(m=t[c].max()),
    "min": lambda t, c: t.group_by("k").aggregate(m=t[c].min()),
}


@pytest.mark.parametrize("plan", _EXTREMES.values(), ids=_EXTREMES)
def test_a_max_of_a_double_leaves_nan_order_open(plan) -> None:
    """Polars's `MAX` and `MIN` ignore `NaN`: open over a double, `no double` over an integer
    beside it. Snowflake's tests have the comparisons, keys and sorts (`zero_sign`)."""
    pytest.importorskip("sverify_polars")
    t = ibis.table(SCHEMA, name="t")
    m = sv.verify(plan(t, "x"), semantics="polars").meaning
    assert m is not None and "nan_order" in m.open and "nan_order" not in m.bases, m
    m = sv.verify(plan(t, "i"), semantics="polars").meaning
    assert m is not None and "nan_order" not in m.open and m.bases["nan_order"] == "no double", m


def test_the_shim_of_an_integer_max_no_longer_hides_the_tolerance_of_an_average() -> None:
    """`MAX` of an integer meets no double, so Polars's plan has no shim for `NaN`. What is
    left is the double average's tolerance, and the class is `observed` (ruling 636 B)."""
    pytest.importorskip("sverify_polars")
    t = ibis.table({"name": "string", "qty": "int64", "amount": "float64"}, name="t")
    r = sv.verify(t.group_by("name").aggregate(n=t.count(), m=t.qty.max(), a=t.amount.mean()))
    v = routes.verdict(r, "polars")
    assert v is not None and v["class"] == v["realized"]["class"] == "observed", v
    assert v["shims"] == v["realized"]["shims"] == [], v
    assert v["realized"]["observation"] == {"floats": {"bound": "plan"}}, v
    assert {(o["group"], o["option"]) for o in v["unreached"]} == {("agg.order", "nan_order")}, v


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize(
    ("build", "ensures", "portable"),
    [
        (lambda t: t.select("k"), [sv.max_rows(1)], False),
        (lambda t: t.select("k"), [sv.unique("k")], False),
        (lambda t: t.select("k"), [_.k <= 9, sv.max_rows(1)], False),
        (lambda t: t.select(y=t.big + 1), [], False),  # a possible runtime error
        (lambda t: t.agg(y=t.big.sum()), [], False),  # one a run could check on the data
        (lambda t: t.select("k").limit(1), [_.k <= 9, sv.max_rows(1)], True),
        (lambda t: t.select("k").distinct(), [sv.unique("k")], True),
    ],
    ids=["max_rows", "unique", "one of two", "raises", "sum", "proved cap", "proved key"],
)
def test_the_engine_s_verdict_counts_the_whole_report(engine, build, ensures, portable) -> None:
    """The checker's answer to `meaning` covers the row conditions alone: what is
    decided beside them left the report NOT proved and its details "proved" (#6326)."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    t = ibis.table(ibis.schema({"k": "int64", "big": "int64"}), name="t")
    r = sv.verify(
        build(t),
        requires={"t": [_.k.between(0, 9)]},
        ensures=ensures,
        semantics=engine,
        on_inferred="off",
        counterexamples=0,
    )
    m = r.meaning
    assert m is not None and (r.verdict == sv.Verdict.PROVED) is portable, str(r)
    assert (m.verdict == sv.Verdict.PROVED) is portable, m
    assert m._portable is (portable if engine == "duckdb" else None), m
    assert ("own profile: proved" in r.details()) is portable
    # A document 0.12 wrote says "proved" here, and reads back as what it adds up to.
    doc = json.loads(r.to_json())
    doc["meaning"]["verdict"] = "proved"
    assert sv.Report.from_json(doc).meaning == m


def test_an_error_of_the_engine_alone_reads_back_as_one() -> None:
    """The kind of an engine's own error survives the JSON, so the report read back still
    tells it from an error of the portable semantics (#6326)."""
    t = ibis.table(ibis.schema({"n": "int64", "big": "int64"}), name="t")
    q = t.select(y=ibis.cases((t.n != 0, t.big % t.n), else_=0))
    r = sv.verify(q, semantics="duckdb", on_inferred="off", counterexamples=0)
    assert [i.kind for i in r.errors] == [OWN_RAISE]
    assert r.meaning is not None and r.meaning._portable is True, r.meaning
    back = sv.Report.from_json(r.to_json())
    assert [i.kind for i in back.errors] == [OWN_RAISE] and back.meaning == r.meaning


def test_a_needed_precondition_leaves_the_engine_s_verdict_unproved() -> None:
    """A report that needs a precondition nobody stated is proved under no profile (#6326)."""
    t = ibis.table(ibis.schema({"big": "int64"}), name="t")
    r = sv.verify(t.select(y=t.big + 1), semantics="duckdb", on_inferred="error", counterexamples=0)
    assert r.needs and r.verdict == sv.Verdict.UNPROVED
    m = r.meaning
    assert m is not None and m.verdict == sv.Verdict.UNPROVED and m._portable is False, m
