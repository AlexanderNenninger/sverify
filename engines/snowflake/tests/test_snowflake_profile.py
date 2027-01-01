"""Snowflake as a profile: `Profile.snowflake`'s table and shims
(`Sverify/Snowflake/Tables.lean`, `Shims.lean`), `semantics="snowflake"`, the
routes to Snowflake, and the settings and version a run checks.

Lean proves `Engine.snowflake_sound` over the generated lowering and
`Profile.snowflake`. These tests need no account. They need the package's
manifest (`poe snowflake-manifest`).
"""

from __future__ import annotations

import json

import ibis
import pytest
from ibis import _

import sverify as sv
import sverify_snowflake
from sverify import _checker, _engine_settings, contracts, routes
from sverify.engines import UnsupportedError
from sverify.engines.plan import RANGE_GUARD
from sverify.report import Meaning
from sverify.routes import EngineSettingsError, EngineVersionError, RouteError

#: These need the package's manifest (`poe snowflake-manifest`).
pytestmark = pytest.mark.skipif(
    sverify_snowflake.manifest() is None, reason="no Snowflake manifest built"
)

SCHEMA = ibis.schema({"k": "string", "i": "int64", "x": "float64"})

#: Snowflake's defaults for the parameters a run checks.
DEFAULTS = {
    "DATE_INPUT_FORMAT": "AUTO",
    "TIMESTAMP_INPUT_FORMAT": "AUTO",
    "TIME_INPUT_FORMAT": "AUTO",
    "QUOTED_IDENTIFIERS_IGNORE_CASE": "false",
    "DEFAULT_NULL_ORDERING": "LAST",
    "TIMESTAMP_TYPE_MAPPING": "TIMESTAMP_NTZ",
    "WEEK_START": "0",
    "WEEK_OF_YEAR_POLICY": "0",
    "ROWS_PER_RESULTSET": "0",
    "BEHAVIOR_CHANGE_BUNDLES": "2026_07",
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
    """The checker loads `Profile.snowflake`: its versions, which the front-end's
    `ASSUMES` repeats, its rows, and the one unmodelled option."""
    versions = ["10.40.102", "10.41.102", "10.42.104", "10.44.101", "10.44.109"]
    assert f"Snowflake {versions[0]} to {versions[-1]} SQL" in sverify_snowflake.ASSUMES
    prof = tables["profiles"]["snowflake"]
    assert prof["engine"] == "snowflake" and prof["versions"] == versions
    assert routes.profiles()["snowflake"].versions == tuple(versions)
    assert prof["unmodelled"] == [["rel.keys", "zero_sign"]]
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
        "substr_from_one",
        "canon_key",
        "null_order",
        "sort on the keys",
    }
    sort, keys = rows[("rel.sort", "zero_sign")], rows[("rel.keys", "zero_sign")]
    assert sort["shim"] == keys["shim"] == "canon_key"
    assert "`Snowflake.canon_key` proves the value" in sort["note"]
    for name in ("int_sum_exact", "int_div_mod", "int_avg_mod", "null_order"):
        assert f"`Snowflake.{name}` proves the value" in shims[name]["note"]
    # No row names a theorem: none covers the SQL the package's writer writes (#2979).
    assert not [k for k, r in rows.items() if r.get("evidence") == "proved"]


def test_every_row_has_evidence(tables: dict) -> None:
    """Each observation row names its ids, but the double sum's: no fact covers its bound
    for every number of rows (ruling 509, A3)."""
    for r in tables["choices"]["snowflake"]:
        if "class" in r and r["option"] == "sum_order":
            assert not r["facts"], r
        elif "class" in r and r["option"] != "clustered":
            assert r["facts"], r
            assert all(f.startswith("sf-ev-") for f in r["facts"]), r


def test_the_meaning_under_snowflake_is_open_where_its_profile_allows_more(
    report: sv.Report,
) -> None:
    """The table fails closed: a MAX of doubles meets `zero_sign`. `overflow` is `.any` (ruling
    346 Q2), and the range and the row cap leave it unreached by the SUM (#6826)."""
    m = report.meaning
    assert m is not None and m.verdict == sv.Verdict.UNPROVED, m
    assert m.open == ("zero_sign",) and m.bases["overflow"] == "unreached: issue", m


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


def test_a_double_the_plan_never_compares_leaves_nothing_open() -> None:
    """Ruling 636: `zero_sign` counts where a double may be compared, not in a carried column."""
    t = _table()
    m = _meaning(t.filter(t.i > 0))
    assert m.verdict != sv.Verdict.UNPROVED and m.bases == {"zero_sign": "no double"}, m
    m = _meaning(t.filter(t.x > 0))
    assert m.verdict == sv.Verdict.UNPROVED and m.open == ("zero_sign",), m


#: Per function the profile refuses, its calls: without keys, grouped, over a window, ….
UNSTATED_CALLS = {
    "string_agg": {
        "global": lambda t: t.aggregate(a=t.k.group_concat(",")),
        "grouped": lambda t: t.group_by("i").aggregate(a=t.k.group_concat(",")),
        "ordered": lambda t: t.aggregate(a=t.k.group_concat(",", order_by=t.i)),
        "window": lambda t: t.select("i", a=t.k.group_concat(",").over(group_by="i")),
        # The issue's plan (#6273): whether it is NULL is what differs.
        "is null": lambda t: t.aggregate(a=t.k.group_concat(",")).select(b=lambda x: x.a.isnull()),
    },
}

#: What verifies a plan under a semantics. Each asks the checker through one step
#: (`contracts`'s `plan`), which calls `Profile.refuse_plan`.
WAYS = {
    "verify": lambda f, t: sv.verify(f(t), semantics="snowflake"),
    "transform": lambda f, t: sv.transform(semantics="snowflake")(f)(t),
}


def test_each_function_the_profile_refuses_has_a_plan() -> None:
    assert set(UNSTATED_CALLS) == set(sverify_snowflake.UNSTATED)


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize(("fn", "call"), [(f, c) for f, cs in UNSTATED_CALLS.items() for c in cs])
def test_a_function_the_table_cannot_state_is_refused(fn: str, call: str, way: str) -> None:
    """The table's row at the function holds only for the plans the profile
    admits, so the refusal is what keeps such a plan from being proved (ruling 626)."""
    with pytest.raises(UnsupportedError) as e:
        WAYS[way](UNSTATED_CALLS[fn][call], _table())
    assert sverify_snowflake.UNSTATED[fn] in str(e.value), e.value


def test_the_refusal_of_string_agg_names_the_difference() -> None:
    why = sverify_snowflake.UNSTATED["string_agg"]
    for words in ("string_agg", "over no values", "an empty string", "gives NULL", "'portable'"):
        assert words in why, why


def test_the_table_states_the_difference_of_string_agg(tables: dict) -> None:
    """The row says what Snowflake gives over no values, so a portable report calls no
    route to Snowflake exact there."""
    row = _rows(tables["choices"]["snowflake"])[("agg.seq", "tie_order")]
    assert "an empty string" in row["note"] and "gives NULL" in row["note"], row
    r = sv.verify(UNSTATED_CALLS["string_agg"]["global"](_table()))
    v = (r._engines or {})["snowflake"]
    assert v["class"] == "refused", v
    refused = [(x["group"], x["option"]) for x in v["problems"] if x["code"] == "option_refused"]
    assert refused == [("agg.seq", "tie_order")], v


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
def test_string_agg_is_proved_under_the_other_semantics(semantics: str) -> None:
    """Snowflake's refusal moves no other verdict."""
    plan = UNSTATED_CALLS["string_agg"]["is null"](_table())
    r = sv.verify(plan, semantics=semantics)
    assert r.verdict == sv.Verdict.PROVED, r


@pytest.mark.parametrize("kind", ["float64", "decimal(12,2)"])
def test_a_cast_to_an_integer_is_open(kind: str) -> None:
    """Snowflake's `CAST` rounds 0.7 to 1, where the reference truncates to 0. The SQL the
    package writes truncates first; Snowflake's own cast does not."""
    t = ibis.table({"v": kind}, name="t")
    r = sv.verify(
        t.select(n=t.v.cast("int64")),
        requires={"t": ["v >= 0", "v < 0.75"]},
        ensures=["n = 0"],
        semantics="snowflake",
    )
    m = r.meaning
    assert m is not None and m.semantics == "snowflake", r
    assert m.verdict == sv.Verdict.UNPROVED and "float_to_int" in m.open, m


def test_an_empty_list_aggregate_is_open() -> None:
    """Snowflake's `ARRAY_AGG` of no values is `[]`, the reference's NULL."""
    t = _ints()
    m = _meaning(t.aggregate(a=t.i.collect()))
    assert m.verdict == sv.Verdict.UNPROVED and "empty_group_aggregates" in m.open, m


def test_a_sort_by_a_double_is_open() -> None:
    """Snowflake sorts `-0.0` before `0.0`, which the reference ties (#6160)."""
    t = _table()
    for key in ("x", ibis.desc("x")):
        m = _meaning(t.order_by([key, "i"]).limit(1))
        assert m.verdict == sv.Verdict.UNPROVED and "zero_sign" in m.open, m
    for t in (_ints(), _table()):
        m = _meaning(t.order_by(["k", "i"]).limit(1))
        assert "zero_sign" not in m.open, m


@pytest.mark.parametrize("keys", [["x", "i"], ["i"]])
def test_a_portable_sort_by_a_double_goes_through_the_written_key(keys: list[str]) -> None:
    """The key has one zero (`canon_key`), so the route is taken even where the
    postcondition tells `-0.0` from `0.0`, and it names the shim."""
    expr = _table().select("i", "x").order_by(keys).limit(1)
    for ensures in ([], [sv.equivalent()]):
        route = routes.choose(sv.verify(expr, ensures=ensures), "snowflake")
        assert not route.refused, route
        assert any("canon_key" in x for x in route.shims) == ("x" in keys), route


_SITES = ibis.schema({"i": "int64", "x": "float64", "li": "array<int64>", "lx": "array<float64>",
                      "si": "struct<a: int64>", "sx": "struct<a: float64>"})  # fmt: skip

#: A plan that compares a double (read, made by a cast or a literal, or held in a list or a
#: struct), beside the same one over integers.
COMPARED = {
    "two columns": (lambda t: t.filter(t.x > t.x + 1.0), lambda t: t.filter(t.i > t.i + 1)),
    "cast": (lambda t: t.filter(t.i.cast("float64") < t.i), lambda t: t.filter(t.i * 2 < t.i)),
    # Ibis writes `0.5` as a decimal.
    "literal": (lambda t: t.filter(t.i < 1e300), lambda t: t.filter(t.i < 1)),
    "list": (lambda t: t.filter(t.lx == t.lx), lambda t: t.filter(t.li == t.li)),
    "struct": (lambda t: t.filter(t.sx == t.sx), lambda t: t.filter(t.si == t.si)),
}


@pytest.mark.parametrize(("double", "integer"), COMPARED.values(), ids=COMPARED)
def test_a_double_that_is_compared_leaves_zero_sign_open(double, integer) -> None:
    """Ruling 636: each site that may meet a double keeps `zero_sign` open, and the same site
    over integers has the basis `no double`, in one table with both."""
    con = sv.connect()
    con.create("t", _SITES, [])
    m = _meaning(double(con.table("t")))
    assert "zero_sign" in m.open and "zero_sign" not in m.bases, m
    m = _meaning(integer(con.table("t")))
    assert "zero_sign" not in m.open and m.bases.get("zero_sign") == "no double", m


KEYED = {
    "group": lambda t, c: t.group_by(c).aggregate(n=t.i.count()),
    "distinct": lambda t, c: t.select(c).distinct(),
    "join": lambda t, c: t.join(t.view(), c).select(c),
    "window": lambda t, c: t.select(c, r=ibis.row_number().over(group_by=c, order_by="i")),
}


@pytest.mark.parametrize("plan", KEYED.values(), ids=KEYED)
def test_keys_without_a_double_leave_nothing_open(plan) -> None:
    """`zero_sign` at the keys is unmodelled (`rel.keys`), but only doubles are in its
    scope (ruling 579 R4). A double column beside the key changes nothing (ruling 636); as
    the key it stays open there."""
    for t in (_ints(), _table()):
        m = _meaning(plan(t, "k"))
        assert "zero_sign" not in m.open and m.bases.get("zero_sign") == "no double", m
    m = _meaning(plan(_table(), "x"))
    assert "zero_sign" in m.open and "zero_sign" not in m.bases, m


def test_a_grouping_without_a_double_is_proved() -> None:
    t = _ints()
    m = _meaning(t.group_by("k").aggregate(n=t.i.count()))
    assert m.verdict != sv.Verdict.UNPROVED and not m.open, m


def _int_averages(node: object, avg: frozenset[int] = frozenset()) -> int:
    """Declare the output of every `AVG` in the plans of `node` an integer, which no
    lift writes from SQL, and say how many there are."""
    if isinstance(node, list):
        return sum(_int_averages(x, avg) for x in node)
    if not isinstance(node, dict):
        return 0
    if exts := node.get("extensions"):
        fns = [e["extensionFunction"] for e in exts if "extensionFunction" in e]
        avg = frozenset(f["functionAnchor"] for f in fns if f["name"].split(":")[0] == "avg")
    found = [m["measure"] for m in node.get("measures", [])]
    found = [m for m in found if m["functionReference"] in avg]
    for m in found:
        m["outputType"] = {"i64": {"nullability": "NULLABILITY_NULLABLE"}}
    return len(found) + sum(_int_averages(x, avg) for x in node.values())


def _own(monkeypatch: pytest.MonkeyPatch, expr: ibis.Table, ensures: list) -> dict:
    """The checker's `meaning` of `expr` under Snowflake's own profile, with each `AVG`
    declared an integer. The reference proves every postcondition."""
    seen: list[dict] = []
    real = contracts.run_checker

    def spy(args: tuple[str, ...], text: str) -> tuple[int, str, str]:
        # The first request alone: the others are about a part of the plan, or add an
        # inferred precondition.
        if seen or args != ("--contract",):
            return real(args, text)
        request = json.loads(text)
        assert _int_averages([request["transform"], request["ensures"]])
        code, out, err = real(args, json.dumps(request))
        seen.append(json.loads(out))
        return code, out, err

    with monkeypatch.context() as m:
        m.setattr(contracts, "run_checker", spy)
        sv.verify(expr, ensures=ensures, semantics="snowflake", on_inferred="ignore")
    assert all(e["proved"] for e in seen[0]["ensures"]), seen[0]["ensures"]
    return seen[0]["meaning"]


def test_an_open_option_leaves_conditions_it_cannot_reach(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key without a double doesn't stop the verdict per condition (ruling 384). The
    product may overflow, which no check on the data covers, so `overflow` stays open, and
    Snowflake's average of integers is no integer (`avg_int_result`)."""

    def per_key(t: ibis.Table, key: str = "k") -> ibis.Table:
        return t.group_by(key).aggregate(n=t.i.count(), s=(t.i * t.i).sum(), a=t.i.mean())

    def bases(m: dict) -> set[str | None]:
        return {o["basis"] for o in m["options"] if o["option"] == "zero_sign"}

    ensures = [_.n >= 0, (_.s > 0).ifelse(1, 0) >= 0]
    m = _own(monkeypatch, per_key(_ints()), ensures)
    assert bases(m) == {"no double"}, m
    # The sum names the average's option too: an integer `SUM` shares the group `agg.isum` with
    # the average, and the taint ignores an option's scope (ruling 384, S4).
    assert [(e["proved"], e.get("tainted_by")) for e in m["ensures"]] == [
        (True, None),
        (False, ["overflow", "avg_int_result"]),
    ], m

    # As a key, the average is a double on Snowflake, whose zeros the engine may keep apart.
    # The plan has no double, so `zero_sign` keeps its basis, and the taint takes the proof
    # (ruling 579, amendment B).
    keyed = per_key(_ints())
    m = _own(monkeypatch, keyed.group_by("a").aggregate(m=keyed.n.count()), [_.m >= 0])
    assert bases(m) == {"no double"}, m
    assert [e["proved"] for e in m["ensures"]] == [False], m
    assert "avg_int_result" in m["ensures"][0]["tainted_by"], m

    # A double in the table changes nothing (ruling 636). As the key it leaves `zero_sign` open,
    # and with it the whole plan.
    assert bases(_own(monkeypatch, per_key(_table()), ensures)) == {"no double"}
    m = _own(monkeypatch, per_key(_table(), "x"), ensures)
    assert None in bases(m), m
    assert [(e["proved"], e.get("tainted_by")) for e in m["ensures"]] == [(False, None)] * 2, m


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
    assert "with shims where Snowflake differs" in route.why, route.why


def test_sverifys_checker_loads_the_manifest_with_its_proofs() -> None:
    """The package ships no checker. Its build checked every proof, which sverify would
    otherwise take for tests (ruling 688, G-3)."""
    import json

    path = sverify_snowflake.manifest()
    assert path is not None and not hasattr(sverify_snowflake, "checker")
    header = json.loads(path.read_text("utf-8"))["header"]
    assert header["generated_proofs"] is True
    lean = {"propext", "Classical.choice", "Quot.sound"}
    assert set(header["axioms"]) == lean | {"Substrait.FloatCode.exp_fin"}
    assert "snowflake" in _checker._loaded_manifests()


def test_the_reference_sql_is_written_for_snowflake() -> None:
    t = _table()
    r = sv.verify(t.group_by("k").aggregate(s=t.i.sum()))
    assert "SUM(" in r.to_sql("snowflake")


def test_a_session_parameter_refuses_the_run(report: sv.Report) -> None:
    assert _engine_settings.differences("snowflake", DEFAULTS) == []
    values = {**DEFAULTS, "DATE_INPUT_FORMAT": "DD/MM/YYYY"}
    with pytest.raises(EngineSettingsError, match="DATE_INPUT_FORMAT.*ALTER SESSION SET"):
        routes.check_settings("snowflake", values, report._depends)


def test_the_checker_states_what_snowflake_runs() -> None:
    """The functions, guard and clock fact stand in the Lean entry alone (#5011)."""
    entry = _checker.engine_entry(sverify_snowflake.PROFILE)
    assert (entry.functions, entry.window_functions) == (frozenset(), frozenset())
    assert (entry.guards, entry.context_fact) == ((RANGE_GUARD,), "sf-ev-009")


def test_the_snapshot_is_what_the_checker_prints() -> None:
    from sverify_dev import generated

    assert not generated.ENTRIES["lean-snowflake"].stale(), "run poe regen-snowflake-table"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DEFAULT_NULL_ORDERING", "FIRST"),
        ("TIMESTAMP_TYPE_MAPPING", "TIMESTAMP_LTZ"),
        ("WEEK_START", "7"),
        ("WEEK_OF_YEAR_POLICY", "1"),
    ],
)
def test_a_parameter_the_front_end_assumes_refuses_the_run(
    report: sv.Report, name: str, value: str
) -> None:
    """Snowflake SQL is read at these parameters' defaults (F577)."""
    with pytest.raises(EngineSettingsError, match=f"{name}.*ALTER SESSION SET"):
        routes.check_settings("snowflake", {**DEFAULTS, name: value}, report._depends)


@pytest.mark.parametrize("value", ["1000", None])
def test_a_limit_on_the_rows_of_a_result_refuses_the_run(
    report: sv.Report, value: str | None
) -> None:
    """The limit may cut the rows a run fetches (#6235), and those of `SHOW PARAMETERS`
    too: a parameter missing there refuses the run as well. Snowflake writes the number
    without quotes."""
    with pytest.raises(EngineSettingsError, match="ALTER SESSION SET ROWS_PER_RESULTSET = 0`") as e:
        routes.check_settings(
            "snowflake", {**DEFAULTS, "ROWS_PER_RESULTSET": value}, report._depends
        )
    assert "sverify refuses every run" in str(e.value)


def test_a_session_sverify_opens_has_the_profiles_parameters() -> None:
    """Each setting a run checks, but the bundles, which no session sets."""
    from sverify_snowflake.engine import SESSION

    for s in _engine_settings.settings_of("snowflake"):
        if s.name != "BEHAVIOR_CHANGE_BUNDLES":
            value = SESSION[s.name].strip("'")
            assert _engine_settings._norm(value) in s.expected, s.name


@pytest.mark.parametrize("enabled", ["2026_07, 2026_08", "unreadable"])
def test_an_unknown_behaviour_change_bundle_warns(report: sv.Report, enabled: str) -> None:
    values = {**DEFAULTS, "BEHAVIOR_CHANGE_BUNDLES": enabled}
    with pytest.warns(routes.EngineSettingsWarning, match=f"BUNDLES is '{enabled}'"):
        routes.check_settings("snowflake", values, report._depends)


def test_no_bundle_or_a_known_one_is_silent() -> None:
    for enabled in ("none", "2026_07"):
        values = {**DEFAULTS, "BEHAVIOR_CHANGE_BUNDLES": enabled}
        assert _engine_settings.differences("snowflake", values) == []


@pytest.mark.parametrize(
    "query",
    [
        "SELECT id, CURRENT_DATE AS d FROM t",
        "SELECT id FROM t WHERE day < CURRENT_DATE",
        "SELECT id, CURRENT_DATE AS d, CURRENT_TIMESTAMP() AS at FROM t",
        "SELECT id, (SELECT MAX(day) FROM t) AS d FROM t",
    ],
)
def test_the_date_is_proved_under_snowflakes_profile(query: str) -> None:
    """The date is read as a `MAX` beside the clock's `TIMESTAMP_LTZ`, which the front-end doesn't
    read and which might be a list for all it knows. No `MAX` takes it (#6467)."""
    report = sv.verify(
        query,
        tables={"t": {"id": "INT", "day": "DATE", "v": "VARIANT"}},
        requires={"t": ["id IS NOT NULL"]},
        ensures=["id IS NOT NULL"],
        dialect="snowflake",
        semantics="snowflake",
        counterexamples=0,
    )
    assert report.meaning is not None, str(report)
    assert report.meaning.semantics == "snowflake" and not report.meaning.open, report.meaning
    assert report.meaning.verdict == "proved", report.meaning
    assert report.meaning.bases["list_null_order"] == "no list", report.meaning


@pytest.mark.parametrize("version", ["10.40.200", "10.43.1", "10.99.0"])
def test_a_later_snowflake_version_warns(version: str) -> None:
    """Nobody chooses the version of a service (ruling 552): inside the range a run
    goes ahead, and the warning names the last version the profile is stated for."""
    with pytest.warns(routes.EngineVersionWarning, match="computes what 10.44.109 does"):
        assert routes.check_version("snowflake", version)


@pytest.mark.parametrize("version", ["10.40.101", "9.40.102", "11.0.0"])
def test_a_snowflake_version_outside_the_range_is_refused(version: str) -> None:
    with pytest.raises(EngineVersionError, match=r">=10\.40\.102,<11\.0"):
        routes.check_version("snowflake", version)


def test_semantics_is_checked() -> None:
    with pytest.raises(ValueError, match="installed engine profile"):
        sv.verify(ibis.table(SCHEMA, name="t"), semantics="snowflak")  # type: ignore[arg-type]


def test_nothing_is_proved_from_upper_or_lower() -> None:
    """Snowflake's profile names the option it leaves open, with no basis, even where the
    column's values are plain letters, and the writer refuses the function (ruling 641)."""

    def verify(requires: list, ensures: list, **kw) -> sv.Report:
        return sv.verify(
            "SELECT id, UPPER(name) AS up FROM t",
            tables={"t": {"id": "NUMBER(9,0)", "name": "VARCHAR"}},
            dialect="snowflake",
            semantics="snowflake",
            requires={"t": requires},
            ensures=ensures,
            counterexamples=0,
            **kw,
        )

    r = verify(
        ["name IN ('a', 'b')", sv.unique("id")],
        [sv.unique("id"), "up IS NULL OR up IS NOT NULL"],
    )
    assert r.meaning is not None and r.meaning.verdict == sv.Verdict.UNPROVED
    assert "case_mapping" in r.meaning.open and "case_mapping" not in r.meaning.bases
    assert all(c.proved for c in r.ensures)
    with pytest.raises(RouteError, match="does not run UPPER on non-literal"):
        verify([], [], on_inferred="ignore").to_sql("snowflake")


@pytest.mark.parametrize("divisor", ["NUMBER(9,0)", "NUMBER(9,2)"])
def test_a_quotient_of_columns_without_nulls_is_proved_not_null(divisor: str) -> None:
    """The prover couldn't rule out the NULL that the plan had for a zero divisor (#6873)."""

    def proved(*requires: str) -> bool:
        report = sv.verify(
            "SELECT a / k AS v FROM t",
            tables={"t": {"a": "NUMBER(12,2)", "k": divisor}},
            requires={"t": list(requires)},
            ensures=["v IS NOT NULL"],
            dialect="snowflake",
            semantics="snowflake",
            on_inferred="ignore",
        )
        return report.verdict == sv.Verdict.PROVED

    assert proved("a IS NOT NULL", "k >= 1")  # a `k >= 1` that holds has a `k`
    assert not proved("k IS NOT NULL", "k >= 1")
    assert not proved("a IS NOT NULL", "k IS NOT NULL")
