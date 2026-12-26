"""Snowflake as a profile: `Profile.snowflake`'s table and shims
(`Sverify/Snowflake/Tables.lean`, `Shims.lean`), `semantics="snowflake"`, the
routes to Snowflake, and the settings and version a run checks.

Lean proves `Engine.snowflake_sound` over the generated lowering and
`Profile.snowflake`. These tests need no account. They need the package's
checker: the wheel's, or a lake build of `engines/snowflake`.
"""

from __future__ import annotations

import ibis
import pytest
from ibis import _

import sverify as sv
import sverify_snowflake
from sverify import _engine_settings, routes
from sverify.report import Meaning
from sverify.routes import EngineSettingsError, EngineVersionError

#: These need the package's checker: the wheel's, or a lake build.
pytestmark = pytest.mark.skipif(
    sverify_snowflake.checker() is None, reason="no Snowflake checker built"
)

SCHEMA = ibis.schema({"k": "string", "i": "int64", "x": "float64"})

#: Snowflake's defaults for the parameters a run checks.
DEFAULTS = {
    "DATE_INPUT_FORMAT": "AUTO",
    "TIMESTAMP_INPUT_FORMAT": "AUTO",
    "TIME_INPUT_FORMAT": "AUTO",
    "QUOTED_IDENTIFIERS_IGNORE_CASE": "false",
    "DEFAULT_NULL_ORDERING": "LAST",
}


def _rows(rows: list) -> dict:
    return {(r["group"], r["option"]): r for r in rows}


@pytest.fixture(scope="module")
def tables() -> dict:
    return routes._options_json()


def _table() -> ibis.Table:
    con = sv.connect()
    con.create("t", SCHEMA, [])
    return con.table("t")


@pytest.fixture(scope="module")
def report() -> sv.Report:
    """A group-by verified under Snowflake's profile."""
    t = _table()
    r = sv.verify(
        t.group_by("k").aggregate(s=t.i.sum(), m=t.x.max(), n=t.i.count()),
        requires={"t": [_.i.between(-(10**15), 10**15), sv.max_rows(1_000)]},
        ensures=[_.n >= 0],
        semantics="snowflake",
    )
    # 0.10.0: the verdict under Snowflake's own profile is `meaning`; the
    # report's other verdicts, and every run, rest on the portable route.
    assert r.verdict == sv.Verdict.PROVED and r.semantics == "portable", str(r)
    assert r.meaning is not None and r.meaning.semantics == "snowflake", r.meaning
    return r


def test_the_profile_is_the_checkers(tables: dict) -> None:
    """The checker carries `Profile.snowflake`: its versions, its rows, and no
    unmodelled option."""
    versions = list(sverify_snowflake.VERSIONS)
    prof = tables["profiles"]["snowflake"]
    assert prof["engine"] == "snowflake" and prof["versions"] == versions
    assert routes.profiles()["snowflake"].versions == tuple(versions)
    assert prof["unmodelled"] == []
    rows = _rows(tables["choices"]["snowflake"])
    assert rows[(None, "null_order")]["choice"]["default"] == ["NULLS_LAST"]
    # Ruling 346 Q2: `.any` where Snowflake differs from every core value.
    assert rows[(None, "sum_order")]["choice"]["kind"] == "any"
    assert rows[(None, "overflow")]["choice"]["kind"] == "any"
    # A moving frame's double sum is written anew, so the written SQL never
    # slides (#1078).
    window = rows[(None, "window_sum_algo")]
    assert "SLIDING" not in window["choice"].get("behaviours", [])
    # The writer's rewrites for doubles keep the plan's bound, tested: no
    # shim makes them exact.
    assert "#1078" in window["note"]
    assert "#1023" in rows[(None, "stat_algo")]["note"]
    shims = {r["shim"]: r for r in rows.values() if r.get("shim")}
    assert set(shims) == {
        "int_range_check",
        "int_sum_exact",
        "int_div_mod",
        "int_avg_mod",
        "float_to_int",
        "null_order",
        "sort on the keys",
    }
    for name in ("int_sum_exact", "int_div_mod", "int_avg_mod", "null_order"):
        assert f"`Snowflake.{name}` proves the value" in shims[name]["note"]
    # No theorem covers the SQL the package's writer writes (ruling 554).
    assert not [k for k, r in rows.items() if r.get("evidence") == "proved"]


def test_every_row_has_evidence(tables: dict) -> None:
    """Each observation row names its ids."""
    for r in tables["choices"]["snowflake"]:
        if "class" in r and r["option"] != "clustered":
            assert r["facts"], r
            assert all(f.startswith("sf-ev-") for f in r["facts"]), r


def test_the_meaning_under_snowflake_is_open_where_its_profile_allows_more(
    report: sv.Report,
) -> None:
    """The table fails closed: `overflow` is `.any` (ruling 346 Q2), which no
    bound on the SUM closes, and a MAX of doubles meets `zero_sign`."""
    m = report.meaning
    assert m is not None and m.verdict == sv.Verdict.UNPROVED, m
    assert set(m.open) == {"overflow", "zero_sign"}, m


#: A table without doubles: `zero_sign` reads doubles only (`"no double"`).
INTS = ibis.schema({"k": "string", "i": "int64"})


def _ints() -> ibis.Table:
    con = sv.connect()
    con.create("t", INTS, [])
    return con.table("t")


def _meaning(expr: ibis.Table) -> Meaning:
    r = sv.verify(
        expr, requires={"t": [sv.max_rows(1_000), _.i.between(-100, 100)]}, semantics="snowflake"
    )
    assert r.meaning is not None and r.meaning.semantics == "snowflake", r
    return r.meaning


def test_plans_without_doubles_are_proved_under_snowflake() -> None:
    t = _ints()
    m = _meaning(t.filter(t.i > 0).select("k", "i"))
    assert m.verdict != sv.Verdict.UNPROVED and m.bases == {"zero_sign": "no double"}, m
    # The bound keeps `i + 1` in range, so Snowflake's overflow (`.any`) is unreached.
    m = _meaning(t.select(j=t.i + 1))
    assert m.verdict != sv.Verdict.UNPROVED and m.bases == {"overflow": "unreached: issue"}, m
    m = _meaning(t.aggregate(n=t.i.count()))
    assert m.verdict != sv.Verdict.UNPROVED and not m.open, m


def test_a_double_in_the_input_leaves_zero_sign_open() -> None:
    """Even one the plan never outputs."""
    t = _table()
    m = _meaning(t.filter(t.i > 0).select("k", "i"))
    assert m.verdict == sv.Verdict.UNPROVED and m.open == ("zero_sign",), m


def _keyed(kind: str) -> dict[str, ibis.Table]:
    """A plan for each place that compares keys, over a key `k` of the type `kind`."""
    con = sv.connect()
    for name in ("t", "u"):
        con.create(name, ibis.schema({"k": kind, "i": "int64"}), [])
    t, u = con.table("t"), con.table("u")
    return {
        "group": t.group_by("k").aggregate(n=t.count()),
        "distinct": t.select("k").distinct(),
        "window": t.mutate(n=t.count().over(ibis.window(group_by="k"))).select("i", "n"),
        "inner join": t.join(u, t.k == u.k).select(t.i),
        "left join": t.left_join(u, t.k == u.k).select(t.i),
        "semi join": t.semi_join(u, t.k == u.k).select("i"),
        "anti join": t.anti_join(u, t.k == u.k).select("i"),
        "union": t.select("k").union(u.select("k"), distinct=True),
        "intersect": t.select("k").intersect(u.select("k")),
        "except": t.select("k").difference(u.select("k")),
    }


def _open(expr: ibis.Table) -> tuple[str, ...]:
    m = sv.verify(expr, semantics="snowflake").meaning
    assert m is not None and m.semantics == "snowflake"
    return m.open


@pytest.mark.parametrize("kind", ["int64", "string", "decimal(12, 2)", "date"])
def test_keys_without_doubles_leave_nothing_open(kind: str) -> None:
    """The zeros are one key (`rel.keys`, ruling 577), so a grouping, a window or a join has
    a verdict of its own."""
    assert {name: _open(e) for name, e in _keyed(kind).items()} == dict.fromkeys(_keyed(kind), ())


def test_a_double_key_is_open_where_it_is_compared() -> None:
    """A group, a window's partition and DISTINCT hold the zeros as one key. A join and a set
    operation compare their keys with `=` too, which stays IEEE's."""
    got = {name: _open(e) for name, e in _keyed("float64").items()}
    keys_only = {"group", "distinct", "window", "union"}
    assert got == {name: () if name in keys_only else ("zero_sign",) for name in got}


def test_a_partitions_zero_reaches_no_verdict_through_its_sign() -> None:
    """The rows of a partition may show another zero than their own. A function that tells the
    zeros apart leaves the plan open."""
    con = sv.connect()
    con.create("t", ibis.schema({"x": "float64", "i": "int64"}), [])
    t = con.table("t")
    w = t.mutate(n=t.count().over(ibis.window(group_by="x")))
    assert _open(w.select("i", "n")) == ()
    assert "zero_sign" in _open(w.select("i", "n", a=w.x.atan2(-1.0)))


def test_a_snowflake_verdict_runs_through_the_portable_route() -> None:
    """Without the fixture's MAX of doubles, which Snowflake's writer refuses,
    so its route is refused too (ruling 456, W1)."""
    t = _table()
    r = sv.verify(
        t.group_by("k").aggregate(s=t.i.sum(), n=t.i.count()),
        requires={"t": [_.i.between(-(10**15), 10**15), sv.max_rows(1_000)]},
        ensures=[_.n >= 0],
        semantics="snowflake",
    )
    route = routes.choose(r, "snowflake")
    assert route.taken == "translated" and route.semantics == "portable", route


def test_a_plan_the_writer_refuses_has_its_route_refused(report: sv.Report) -> None:
    """The fixture's MAX of doubles: the writer's reason is the route's."""
    route = routes.choose(report, "snowflake")
    assert route.refused and "MAX of doubles" in (route.why or ""), route


def test_the_reference_reaches_snowflake_with_its_shims() -> None:
    t = _table()
    r = sv.verify(
        t.group_by("k").aggregate(s=t.i.sum(), d=(t.i // 3).max()),
        requires={"t": [_.i.between(-100, 100)]},
    )
    route = routes.choose(r, "snowflake")
    assert (route.taken, route.cls) == ("translated", "shim"), route
    assert any("int_sum_exact" in s for s in route.shims), route.shims
    assert "Engine.snowflake_sound" in route.why, route.why


def test_the_checker_is_snowflakes() -> None:
    from sverify import _checker

    assert _checker.checker_path().name == "substrait-check-snowflake"


def test_the_reference_sql_is_written_for_snowflake() -> None:
    t = _table()
    r = sv.verify(t.group_by("k").aggregate(s=t.i.sum()))
    assert "SUM(" in r.to_sql("snowflake")


def test_a_session_parameter_refuses_the_run(report: sv.Report) -> None:
    assert _engine_settings.differences("snowflake", DEFAULTS) == []
    values = {**DEFAULTS, "DATE_INPUT_FORMAT": "DD/MM/YYYY"}
    with pytest.raises(EngineSettingsError, match="DATE_INPUT_FORMAT.*ALTER SESSION SET"):
        routes.check_settings("snowflake", values, report._depends)


def test_the_null_ordering_only_warns(report: sv.Report) -> None:
    values = {**DEFAULTS, "DEFAULT_NULL_ORDERING": "FIRST"}
    with pytest.warns(routes.EngineSettingsWarning, match="DEFAULT_NULL_ORDERING"):
        routes.check_settings("snowflake", values, report._depends)


def test_another_snowflake_version() -> None:
    """A version the profile is not stated for is refused."""
    first = sverify_snowflake.VERSIONS[0]
    with pytest.raises(EngineVersionError, match=first):
        routes.check_version("snowflake", "11.0.0")


def test_semantics_is_checked() -> None:
    with pytest.raises(ValueError, match="installed engine profile"):
        sv.verify(ibis.table(SCHEMA, name="t"), semantics="snowflak")  # type: ignore[arg-type]
