"""`requires` are checked on the run's own engine (S3, #1484), as the plan the
checker wrote for each table, and DuckDB's proved translation is not run
twice for its assumptions (S4)."""

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify import report as report_module
from sverify.engine import connect, put_table, written_plan
from sverify.errors import PreconditionError, UnsupportedError

T = ibis.table({"x": "int64"}, name="t")
F = ibis.table({"x": "float64"}, name="f")


def _con(rows: list[int]):
    con = connect()
    put_table(con, "t", pa.table({"x": pa.array(rows, pa.int64())}))
    return con


@pytest.mark.parametrize("engine", PROFILED)
def test_a_violated_requires_refuses_the_run_on_each_engine(engine):
    report = sv.verify(T.select(y=_.x + 1), requires={"t": [_.x >= 0, _.x < 100]})
    assert report.verdict == sv.Verdict.PROVED
    assert report.run(_con([0, 5]), engine).num_rows == 2
    with pytest.raises(
        PreconditionError, match=r"1 row\(s\) of t violate .*refused before the run"
    ):
        report.run(_con([0, -1]), engine)


@pytest.mark.parametrize("engine", PROFILED)
def test_a_condition_that_raises_is_a_violation(engine):
    """`10 // x > 1` raises on `x = 0`: the batch is refused, whichever engine."""
    report = sv.verify(
        "SELECT x FROM t", tables={"t": T}, requires={"t": ["x <> 0 AND 10 // x > 1"]}
    )
    with pytest.raises(PreconditionError, match="refused before the run"):
        report.run(_con([0, 2]), engine)


def test_a_condition_the_engine_writer_refuses_refuses_the_run():
    """No fallback to Ibis: `%` of doubles is refused on Polars (#1270)."""
    report = sv.verify(F.select(y=_.x + 1.0), requires={"f": [(_.x % 2.0) >= 0.0]})
    con = connect()
    put_table(con, "f", pa.table({"x": [1.0, 3.0]}))
    with pytest.raises(UnsupportedError):
        report.run(con, "polars")


def test_a_duckdb_run_with_assumptions_runs_the_plan_once(monkeypatch):
    """The proved translation checks the assumed `SUM`s as it runs; the plan is
    not run once more beforehand."""
    report = sv.verify(
        "SELECT SUM(x) AS s FROM t",
        tables={"t": T},
        requires={"t": [_.x.between(-(10**15), 10**15)]},
    )
    assert report.assumed and report.internal_plan
    main = written_plan(report.internal_plan)
    runs: list[str] = []
    real = report_module._run_plan

    def spy(con, plan, engine, **kw):
        if plan == main:
            runs.append(engine)
        return real(con, plan, engine, **kw)

    monkeypatch.setattr(report_module, "_run_plan", spy)
    report.run(_con([1, 2, 3]), "duckdb")
    assert runs == ["duckdb"]


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_a_polars_or_spark_run_with_assumptions_does_not_run_on_duckdb(engine, monkeypatch):
    """Their translations check the assumed `SUM`s as they run (#1484): the plan
    runs on the target engine only, and a batch that breaks one is refused."""
    pytest.importorskip("pyspark" if engine == "spark" else "polars")
    report = sv.verify(
        "SELECT SUM(x) AS s FROM t",
        tables={"t": T},
        requires={"t": [_.x.between(-(10**18), 10**18)]},
    )
    assert report.assumed and report.internal_plan
    runs: list[str] = []
    real = report_module._run_plan

    def spy(con, plan, eng, **kw):
        runs.append(eng if isinstance(eng, str) else "session")
        return real(con, plan, eng, **kw)

    monkeypatch.setattr(report_module, "_run_plan", spy)
    out = report.run(_con([1, 2, 3]), engine)
    assert out.to_pylist() == [{"s": 6}]
    assert "duckdb" not in runs
    with pytest.raises(PreconditionError, match="assumed precondition"):
        report.run(
            _con([10**18, 10**18, 10**18, 10**18, 10**18, 10**18, 10**18, 10**18, 10**18, 10**18]),
            engine,
        )


def test_polars_checks_the_assumed_sum_on_the_guard_free_route_too(monkeypatch):
    """A guard-free report on Polars runs without its other checks, and the
    assumed `SUM` keeps its own (`NO_GUARDS`): a batch that breaks it is
    refused on that route (#1484)."""
    pytest.importorskip("polars")
    report = sv.verify(
        "SELECT SUM(x) AS s FROM t",
        tables={"t": T},
        requires={"t": [_.x.between(-(10**18), 10**18)]},
    )
    assert report._guard_free and report.assumed
    routes: list[str] = []
    real = report_module.run_guard_free

    def spy(*args, **kw):
        routes.append("guard_free")
        return real(*args, **kw)

    monkeypatch.setattr(report_module, "run_guard_free", spy)
    assert report.run(_con([1, 2, 3]), "polars").to_pylist() == [{"s": 6}]
    assert routes == ["guard_free"]
    with pytest.raises(PreconditionError, match="assumed precondition"):
        report.run(_con([10**18] * 10), "polars")


def test_a_check_with_no_engine_named_runs_the_proved_plan(monkeypatch):
    """F219 (#2342): with `check_engine=None`, a transform's `requires` on a
    bound input run as the checker's plan of the table on the connection's
    engine (ruling 482, G7 and M4), and a violation still refuses it."""
    runs: list[str] = []
    real = report_module.table_broken

    def spy(con, contract, table, engine):
        runs.append(engine)
        return real(con, contract, table, engine)

    monkeypatch.setattr(report_module, "table_broken", spy)

    @sv.transform(requires={"t": [_.x >= 0, _.x < 100]})
    def plus_one(t):
        return t.select(y=t.x + 1)

    assert plus_one(_con([0, 5]).table("t")).to_pyarrow().num_rows == 2
    assert runs == ["duckdb"]
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of t violate"):
        plus_one(_con([0, -1]).table("t"))


def test_a_table_of_the_callers_own_backend_is_checked_by_ibis(monkeypatch):
    """F219 (#2342): a table of a plain Ibis backend has no sverify engine,
    so with `check_engine` unset Ibis counts its conditions there, and a
    violation still refuses the call."""
    runs: list[str] = []
    real = report_module._run_conditions

    def spy(con, table, conds, engine, *rest):
        runs.append(engine)
        return real(con, table, conds, engine, *rest)

    monkeypatch.setattr(report_module, "_run_conditions", spy)

    @sv.transform(requires={"t": [_.x >= 0, _.x < 100]})
    def plus_one(t):
        return t.select(y=t.x + 1)

    def table(rows: list[int]):
        backend = ibis.duckdb.connect()
        backend.con.register("t", pa.table({"x": pa.array(rows, pa.int64())}))
        return backend.table("t")

    assert plus_one(table([0, 5])).to_pyarrow().num_rows == 2
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of t violate"):
        plus_one(table([0, -1]))
    assert runs == []


@pytest.fixture
def berlin(monkeypatch):
    """The host, and DuckDB's global setting, in Europe/Berlin (#2280's way of
    setting the host zone), restored afterwards."""
    import time

    from sverify_duckdb import database

    if not hasattr(time, "tzset"):
        pytest.skip("the host zone is set with time.tzset, which Windows lacks")
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    cursor = database.cursor()
    cursor.execute("SET GLOBAL TimeZone = 'Europe/Berlin'").fetchall()
    yield
    cursor.execute("RESET GLOBAL TimeZone").fetchall()
    monkeypatch.undo()
    time.tzset()


def test_a_utc_instant_round_trips_through_a_check_outside_utc(berlin):
    """sverify's DuckDB cursors run at UTC (#2342): a batch's UTC instant comes
    back zoned UTC on a host in another zone, so the checker-written plan of a
    precondition reads it, and the node's rows keep their zone."""
    import datetime as dt

    from sverify.io import Changes, StaticSource

    utc = pa.timestamp("us", tz="UTC")
    t0 = dt.datetime(2026, 11, 3, tzinfo=dt.UTC)

    def rows(minutes: list[int]) -> pa.Table:
        return pa.table(
            {"ts": [t0 + dt.timedelta(minutes=m) for m in minutes], "cpu": [1] * len(minutes)},
            schema=pa.schema([("ts", utc), ("cpu", pa.int64())]),
        )

    @sv.transform(requires={"s": [_.cpu.notnull(), _.cpu >= 0]})
    def busy(s):
        return s.filter(s.cpu > 0)

    src = StaticSource(rows([0]), name="s")
    node = src.pipe(busy)
    node.refresh()
    src.apply(Changes(inserts=rows([5])))
    node.refresh()
    out = node.to_arrow()
    assert out.schema.field("ts").type == utc
    assert sorted(out.column("ts").to_pylist()) == [t0, t0 + dt.timedelta(minutes=5)]


#: TPC-H Q1's charge and its `requires` (ruling 320 G4): its decimal products are
#: guard-free where the requires ranges bound their operands, so those ranges are what
#: the run rests on.
LI = ibis.table(
    {"q": "decimal(15, 2)", "p": "decimal(15, 2)", "d": "decimal(15, 2)", "x": "decimal(15, 2)"},
    name="li",
)
Q01_REQUIRES = {"li": [_.q.between(1, 50), _.d.between(0, 0.1), _.x.between(0, 0.08),
                       _.p.between(900, 105000)]}  # fmt: skip


def _lineitem(price: str):
    from decimal import Decimal

    con = connect()
    row = {"q": "17", "p": price, "d": "0.05", "x": "0.04"}
    cols = {k: pa.array([Decimal(v)], pa.decimal128(15, 2)) for k, v in row.items()}
    put_table(con, "li", pa.table(cols))
    return con


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_price_just_outside_q01s_range_is_refused_never_wrapped(engine, monkeypatch):
    """Ruling 320 G1 and G4: the guard-free analysis reads `requires`' ranges, so every
    run that leaves out guards checks them on the same tables first. A price one cent
    past its range is refused before the run, on the guard-free route and the guarded
    one alike; it is never computed past the range."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    expr = LI.aggregate(charge=(LI.p * (1 - LI.d) * (1 + LI.x)).sum(), n=LI.count())
    report = sv.verify(expr, requires=Q01_REQUIRES)
    assert report.verdict == sv.Verdict.PROVED and report._guard_free, str(report)
    routes: list[str] = []
    real = report_module.run_guard_free

    def spy(*args, **kw):
        routes.append("guard_free")
        return real(*args, **kw)

    monkeypatch.setattr(report_module, "run_guard_free", spy)
    assert report.run(_lineitem("105000.00"), engine).num_rows == 1
    with pytest.raises(PreconditionError, match=r"violate"):
        report.run(_lineitem("105000.01"), engine)
    if engine == "polars":
        # The product's operands are bounded by the ranges, so Polars drops its guard.
        assert routes == ["guard_free"]


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_guard_free_route_names_q01s_column_ranges(engine):
    """Ruling 320 G5, ruling 368 H4: the route that runs without per-row checks
    says so and names the column ranges of `requires` it takes as given (q01's
    price range among them), none of the table conditions; a route that keeps
    its checks has no such line."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    expr = LI.aggregate(charge=(LI.p * (1 - LI.d) * (1 + LI.x)).sum(), n=LI.count())
    report = sv.verify(expr, requires={"li": [*Q01_REQUIRES["li"], sv.max_rows(1_000_000)]})
    assert report.verdict == sv.Verdict.PROVED and report._guard_free, str(report)
    report.run(_lineitem("1000.00"), engine)
    lines = [w for w in report.routes[engine].warnings if "per-row checks" in w]
    if engine == "duckdb":
        # DuckDB's writer has no guard-free theorem: the run keeps its checks.
        assert lines == []
        return
    assert len(lines) == 1, report.routes[engine].warnings
    assert "taking the column ranges in `requires` as given" in lines[0]
    assert "900" in lines[0] and "105000" in lines[0] and "max_rows" not in lines[0]
    assert f"  {lines[0]}" in report.details().splitlines()


def test_a_report_read_back_names_the_same_ranges():
    """Ruling 368 H1: a report read back by `Report.from_substrait` runs
    guard-free on Polars and names the column ranges it checks, as the
    report `verify` made does (q01's plan does not export: `1 - d` mixes an
    integer and a decimal)."""
    pytest.importorskip("sverify_polars")
    report = sv.verify(
        T.aggregate(s=(T.x * 3).sum()),
        requires={"t": [_.x >= 0, _.x < 1000, _.x.notnull(), sv.max_rows(1000)]},
    )
    assert report._guard_free, str(report)
    for r in (report, sv.Report.from_substrait(report.to_substrait())):
        r.run(_con([1, 2]), "polars")
        lines = [w for w in r.routes["polars"].warnings if "per-row checks" in w]
        assert len(lines) == 1, r.routes["polars"].warnings
        assert "x >= 0" in lines[0] and "x < 1000" in lines[0], lines[0]
        assert "max_rows" not in lines[0]


AB = ibis.table({"a": "int64", "b": "int64"}, name="ab")


def _ab(**columns: list[int]):
    con = connect()
    put_table(con, "ab", pa.table(columns))
    return con


def test_a_positional_condition_reads_the_column_it_was_proved_about():
    """#4325 M3: `q[0]` was `a` when verified; a batch with its columns in
    another order is checked on `a` all the same."""
    first = lambda q: q[0] > 0  # noqa: E731 - a function condition, as users write one
    report = sv.verify(AB.select("a", "b"), requires={"ab": [first]}, ensures=[_.a > 0])
    assert report.verdict == sv.Verdict.PROVED
    assert report.run(_ab(b=[-1], a=[1])).to_pylist() == [{"a": 1, "b": -1}]
    with pytest.raises(PreconditionError, match="refused before the run"):
        report.check_inputs(_ab(b=[1], a=[-1]))


def test_a_function_condition_is_the_one_verify_read():
    """#4325 M4: the check states the condition as verify read it, whatever
    the state the function captured holds later."""
    low = {"a": 0}

    def above(q):
        return q.a > low["a"]

    report = sv.verify(AB.select("a", "b"), requires={"ab": [above]}, ensures=[_.a > 0])
    assert report.verdict == sv.Verdict.PROVED
    low["a"] = -100
    with pytest.raises(PreconditionError, match="violate above: refused before the run"):
        report.check_inputs(_ab(a=[-1], b=[1]))


def test_a_report_read_back_from_json_checks_no_inputs():
    """#4268: a report read back from JSON keeps no plan or conditions, so it
    refuses to check inputs, as it refuses to run, rather than pass them."""
    report = sv.verify("SELECT x FROM t", tables={"t": {"x": "BIGINT"}}, requires=["x > 0"])
    with pytest.raises(ValueError, match="no plan to check its inputs against"):
        sv.Report.from_json(report.to_json()).check_inputs(_con([-1]))


def test_non_overlapping_is_checked_on_the_data() -> None:
    """#4475 X27: the check counts without a window, which the producer
    lacks."""
    t = ibis.table({"lo": "int64", "hi": "int64"}, name="t")
    r = sv.verify(t.select("lo", "hi"), requires={"t": [sv.non_overlapping("lo", "hi")]})
    con = sv.connect()
    con.put("t", pa.table({"lo": [1, 5], "hi": [5, 8]}))
    r.check_inputs(con)
    con.put("t", pa.table({"lo": [1, 4], "hi": [5, 8]}))
    with pytest.raises(PreconditionError, match=r"2 row\(s\) of t violate non_overlapping"):
        r.check_inputs(con)


def test_a_repeated_null_key_shows_its_rows() -> None:
    """#4475 X44: NULL keys are one key, and their rows are the sample."""
    t = ibis.table({"k": "int64"}, name="t")
    r = sv.verify(t.select("k"), requires={"t": [sv.unique("k")]})
    con = sv.connect()
    con.put("t", pa.table({"k": pa.array([None, None, 1], pa.int64())}))
    with pytest.raises(PreconditionError) as e:
        r.check_inputs(con)
    assert e.value.rows is not None and e.value.rows.num_rows == 2


def test_a_reference_between_values_of_two_kinds_is_refused() -> None:
    """#4475 X26: a reference is value equality in the model; SQL's `=`
    would coerce a decimal to a double."""
    a = ibis.table({"x": "decimal(10, 2)"}, name="a")
    b = ibis.table({"y": "float64"}, name="b")
    with pytest.raises(TypeError, match="values of one kind"):
        sv.verify(
            a.select("x"), requires={"a": [sv.references("x", to=b.y)]}, tables={"b": b.schema()}
        )
    wide = ibis.table({"y": "int32"}, name="b")
    narrow = ibis.table({"x": "int64"}, name="a")
    sv.verify(
        narrow.select("x"),
        requires={"a": [sv.references("x", to=wide.y)]},
        tables={"b": wide.schema()},
    )


@pytest.mark.parametrize("on", [None, "duckdb"], ids=["ibis", "duckdb"])
def test_a_missing_table_refuses_its_preconditions_check(on):
    """#4646: a table with preconditions that the connection lacks is refused,
    not passed: passing would say that rows nobody counted meet them."""
    u = ibis.table({"x": "int64", "z": "int64"}, name="u")
    report = sv.verify(T.join(u, "x").select("x", "z"), requires={"u": [_.z > 0]})
    with pytest.raises(PreconditionError, match=r"no table u in the connection to check"):
        report.check_inputs(_con([1]), on)
    # A table named with no conditions has nothing to check, so it passes.
    report = sv.verify(T.join(u, "x").select("x", "z"), requires={"u": []})
    report.check_inputs(_con([1]), on)


@pytest.mark.parametrize("engine", ["polars", "duckdb"])
@pytest.mark.parametrize(
    ("cond", "accepts"),
    [(_.x % 2 != 1, [2]), ("x % 2 <> 1", [2, -3])],
    ids=["ibis", "sql"],
)
def test_a_requirement_is_checked_as_verify_read_it(cond, accepts, engine):
    """#4623: `-3 % 2` is 1 under Polars and -1 under the portable semantics.
    `verify(semantics="polars")` reads an Ibis condition under Polars's, so
    its check refuses `x = -3`, and a SQL text (DuckDB's SQL) under the
    portable one, so its check takes it. On DuckDB, whose `%` truncates, the
    plan is lowered to Polars's modulo, not run as DuckDB's."""
    pytest.importorskip("polars")
    report = sv.verify(T.select("x"), requires={"t": [cond]}, semantics="polars")
    report.check_inputs(_con(accepts), engine)
    rejected = [x for x in (-3,) if x not in accepts] + [1]
    with pytest.raises(PreconditionError, match=rf"{len(rejected)} row\(s\) of t violate"):
        report.check_inputs(_con(rejected), engine)


@pytest.mark.parametrize("check_engine", [None, "duckdb"])
def test_a_transforms_requirement_is_checked_as_verify_read_it(check_engine):
    """#4623: a transform under Polars's semantics checks its input's
    requirement under Polars's, as its proof read it, on whichever engine
    checks it."""
    pytest.importorskip("polars")

    @sv.transform(requires=[_.x % 2 != 1], semantics="polars", check_engine=check_engine)
    def keep(t):
        return t.select("x")

    con = sv.connect("polars")
    con.put("t", pa.table({"x": pa.array([2], pa.int64())}))
    keep(con.table("t"))
    con.put("t", pa.table({"x": pa.array([-3], pa.int64())}))
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of t violate"):
        keep(con.table("t"))


@pytest.mark.parametrize(
    "cond", [_.x >= 0, "x >= 0", sv.unique("x")], ids=["ibis", "sql", "unique"]
)
def test_an_engine_named_for_a_table_of_the_callers_backend_is_refused(cond):
    """#4502 Z31: a row condition refused an engine named for a table of a plain
    Ibis backend; a table condition ignored it and counted in Ibis."""
    backend = ibis.duckdb.connect()
    backend.con.register("t", pa.table({"x": pa.array([1, 1, -2], pa.int64())}))
    table = backend.table("t")
    assert report_module.violations(table, cond) == 1
    with pytest.raises(ValueError, match="needs a table of sverify.connect"):
        report_module.violations(table, cond, "duckdb")
    with pytest.raises(ValueError, match="needs a table of sverify.connect"):
        report_module.violation_counts(table, [cond], "duckdb")
