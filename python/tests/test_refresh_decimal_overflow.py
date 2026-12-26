"""A decimal SUM whose batch passes 38 digits: a limit of the state per
group (#4739, ruling 487 amendment A).

Where a view's decimal SUM state is already DECIMAL(38, s), a batch whose
product with a weight, or whose sum of terms, passes 38 digits stops the
refresh though the group's sum may fit. There is no wider type to compute
in. Nothing is committed on any engine; Polars holds on a fired check, while
DuckDB and Spark stop with their own error. These tests pin that.
"""

from decimal import Decimal

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify._fired import fired_check
from sverify.io import from_frame

HALF = Decimal(10) ** 37 * 5
"""Half of 10^38: two of them, or one of weight 2, leave 38 digits."""

#: Where a batch past 38 digits stops on each engine at 38 digits: DuckDB in
#: `contrib`'s product, Spark in the whole-input check of the assumed
#: preconditions, whose decimal SUM overflows on a partial sum.
ENGINE_ERROR = {"duckdb", "spark"}


@sv.transform(requires={"samples": [_.x.notnull(), _.x.between(-HALF, HALF)]})
def dec_sums(samples):
    return samples.group_by("g").aggregate(s=samples.x.sum())


def _decs(xs, p=38):
    return pa.table({"g": [1] * len(xs), "x": pa.array(xs, pa.decimal128(p, 0))})


@pytest.mark.parametrize("engine", PROFILED)
def test_a_decimal_batch_past_38_digits_commits_nothing(engine):
    """A group at -5·10^37 and a batch of two equal rows of 5·10^37: one entry
    of weight 2, whose product is 10^38. The group's sum, 5·10^37, fits; the
    batch commits nothing on every engine."""
    source = {"t": _decs([-HALF])}
    node = dec_sums(from_frame(lambda: source["t"], name="samples"))
    assert node.refresh(engine=engine).outcome != "held"
    view = node._stage.view
    before, versions = view.rows(), dict(view.versions)
    source["t"] = _decs([-HALF, HALF, HALF])
    if engine in ENGINE_ERROR:
        with pytest.raises(Exception) as raised:
            node.refresh(engine=engine)
        assert fired_check(raised.value) is None, raised.value
    else:
        r = node.refresh(engine=engine)
        assert r.outcome == "held", str(r)
        assert r.nodes[0].held.startswith("a run-time check fired"), r.nodes[0].held
    assert view.rows() == before and view.versions == versions


@pytest.mark.parametrize("engine", PROFILED)
def test_a_decimal_batch_with_headroom_commits(engine):
    """At DECIMAL(28, 0) the state has 10 digits of headroom: the same batch,
    scaled to 28 digits, commits the group's sum."""
    half = Decimal(10) ** 27 * 5
    source = {"t": _decs([-half], 28)}
    node = dec_sums(from_frame(lambda: source["t"], name="samples"))
    assert node.refresh(engine=engine).outcome != "held"
    source["t"] = _decs([-half, half, half], 28)
    assert node.refresh(engine=engine).outcome != "held"
    assert node._stage.view.rows() == [(1, half)]


# -- a decimal SUM below 38 state digits is decided by the state (#4756, ruling 489)

NINE = Decimal(10) ** 9 - 1
"""The largest DECIMAL(9, 0)."""


@sv.transform(requires={"samples": [_.x.notnull(), _.x.between(-NINE, NINE)]})
def nine_sums(samples):
    return samples.group_by("g").aggregate(s=samples.x.sum(), m=samples.x.max())


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("p", [10, 18, 27])
def test_a_decimal_sum_below_38_digits_takes_no_whole_input_check(engine, p):
    """B1, C3: the state decides the sum's overflow, so a refresh reads only
    the batch, and the view equals a recompute."""
    top = Decimal(10) ** (p - 2) - 1

    @sv.transform(requires={"samples": [_.x.notnull(), _.x.between(-top, top)]})
    def sums(samples):
        return samples.group_by("g").aggregate(s=samples.x.sum(), a=samples.x.mean())

    source = {"t": _decs([Decimal(5), Decimal(-7)], p)}
    node = sums(from_frame(lambda: source["t"], name="samples"))
    node.refresh(engine=engine)
    view = node._stage.view
    assert view.assumed == []
    source["t"] = _decs([Decimal(5), top, top], p)
    out = node.refresh(engine=engine)
    assert "every input row checked" not in str(out), str(out)
    fresh = sums(from_frame(lambda: source["t"], name="samples"))
    fresh.refresh(engine=engine)
    assert view.rows() == fresh._stage.view.rows()


@pytest.fixture
def narrowed(monkeypatch):
    """A decimal SUM's state one digit wider than its column, in place of
    ten, so a few rows leave it in `merge` and `regroup` without 10^10 rows
    (ruling 489, note after amendment D). It narrows the state's type only:
    the report still assumes p + 10 digits, so the whole-input check a build
    makes passes where the narrowed state does not hold the sum, and no
    test under this fixture asserts anything about a build."""
    from types import SimpleNamespace

    from sverify import _decimals, _linear

    narrow = SimpleNamespace(
        sum_digits=lambda a: _decimals.capped(a[0] + 1, a[1]),
        avg_digits=_decimals.avg_digits,
    )
    monkeypatch.setattr(_linear, "_decimals", narrow)


def _held(r):
    assert r.outcome == "held", str(r)
    held = r.nodes[0].held
    assert held.startswith("a run-time check fired"), held
    assert "sum(x) fits DECIMAL(10, 0) in every group" in held, held


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("delete", [False, True])
def test_a_decimal_sum_past_its_state_holds_in_merge(engine, delete, narrowed):
    """B3, C3: a batch that takes a group's sum past the state's type holds,
    the state and versions unchanged. With a delete, the group's MAX is
    recomputed (`regroup`) after `merge` has tested its sum."""
    source = {"t": _decs([Decimal(1)] + [NINE] * 9, 9)}
    node = nine_sums(from_frame(lambda: source["t"], name="samples"))
    node.refresh(engine=engine)
    view = node._stage.view
    before, versions = view.rows(), dict(view.versions)
    source["t"] = _decs(([] if delete else [Decimal(1)]) + [NINE] * 11, 9)
    _held(node.refresh(engine=engine))
    assert view.rows() == before and view.versions == versions


@pytest.mark.parametrize("engine", PROFILED)
def test_a_build_checks_a_decided_decimal_sum_on_the_whole_input(engine, monkeypatch):
    """Ruling 489 D9, note after amendment D (a): a first build, and a
    recompute within a refresh, check a decided decimal sum on the whole
    input, and the recompute's summary names it in the report's words; a
    batch the store maintains checks no input row for it."""
    from sverify import incremental

    checked: list[set] = []
    real = incremental.IncrementalView._check_assumed

    def spy(self, new_tables, assumed=None):
        checked.append(
            {i for a in (self.assumed if assumed is None else assumed) for i in a.issues}
        )
        return real(self, new_tables, assumed)

    monkeypatch.setattr(incremental.IncrementalView, "_check_assumed", spy)
    issue = ("SUM overflow", "DECIMAL_9_0($1)")
    source = {"t": _decs([NINE], 9)}
    node = nine_sums(from_frame(lambda: source["t"], name="samples"))
    node.refresh(engine=engine)
    assert issue in set().union(*checked), checked
    checked.clear()
    source["t"] = _decs([NINE, NINE], 9)
    out = str(node.refresh(engine=engine))
    assert issue not in set().union(*checked) and "every input row checked" not in out, out
    checked.clear()
    monkeypatch.setattr(incremental.IncrementalView, "recomputed", property(lambda self: "forced"))
    source["t"] = _decs([NINE] * 3, 9)
    out = str(node.refresh(engine=engine))
    assert issue in set().union(*checked), checked
    words = "every input row checked: SUM of x.cast('decimal(9, 0)') fits DECIMAL(19, 0)"
    assert words in out, out


@pytest.mark.parametrize("engine", PROFILED)
def test_a_build_past_38_digits_ends_as_on_main(engine):
    """Note after amendment D (b), a pin of main's ending: at a 38-digit
    state over a 38-digit column, two rows of 5 * 10^37 leave 38 digits at a
    first build. The whole-input check's own SUM is past 38 digits there, so
    each engine stops with its own error before the check can hold, as main
    does (duckdb-decimal-arith, polars-decimal-arith, spark-decimal-arith).
    How a 38-digit sum's overflow is decided is #4745's subject. That a
    build holds where an assumed check reports a breach, test_refresh_overflow
    shows with a double's overflow, which data reaches."""
    node = dec_sums(from_frame(lambda: _decs([HALF, HALF]), name="samples"))
    with pytest.raises(Exception) as raised:
        node.refresh(engine=engine)
    assert fired_check(raised.value) is None, raised.value
    assert "overflow" in str(raised.value).lower(), raised.value


@pytest.mark.parametrize("engine", PROFILED)
def test_a_38_digit_state_takes_the_whole_input_check(engine):
    """B1, B7, C3: at 38 state digits nothing changes; the summary names the
    assumption as the report does."""
    half = Decimal(10) ** 27 * 5
    source = {"t": _decs([-half], 28)}
    node = dec_sums(from_frame(lambda: source["t"], name="samples"))
    node.refresh(engine=engine)
    assert node._stage.view.assumed != []
    source["t"] = _decs([-half, half], 28)
    out = str(node.refresh(engine=engine))
    checked = "every input row checked: SUM of x.cast('decimal(28, 0)') fits DECIMAL(38, 0)"
    assert checked in out, out


@pytest.mark.parametrize("engine", PROFILED)
def test_a_decided_and_a_38_digit_sum_take_the_whole_input_check(engine):
    """B5, C3: a view that keeps a 38-digit sum beside a decided one is not
    decided for a sum's overflow."""
    half = Decimal(10) ** 27 * 5

    @sv.transform(
        requires={"samples": [_.x.notnull(), _.x.between(-half, half), _.y.between(-NINE, NINE)]}
    )
    def both(samples):
        return samples.group_by("g").aggregate(s=samples.x.sum(), t=samples.y.sum())

    t = pa.table(
        {
            "g": [1, 1],
            "x": pa.array([half, -half], pa.decimal128(28, 0)),
            "y": pa.array([Decimal(1), Decimal(2)], pa.decimal128(9, 0)),
        }
    )
    node = both(from_frame(lambda: t, name="samples"))
    node.refresh(engine=engine)
    assert node._stage.view.assumed != []


@pytest.mark.parametrize("engine", PROFILED)
def test_a_decimal_sum_at_scale_7_keeps_its_product_at_the_state_type(engine):
    """Ruling 489, B2: the product of a value and its weight stays at the
    state's type, DECIMAL(17, 7) here; at 38 digits it would pass 38 with the
    weight's, which Spark rounds and the writer refuses."""
    tiny = Decimal("0.0000001")

    @sv.transform(requires={"samples": [_.x.notnull(), _.x.between(-1, 1)]})
    def fine(samples):
        return samples.group_by("g").aggregate(s=samples.x.sum())

    def seven(xs):
        return pa.table({"g": [1] * len(xs), "x": pa.array(xs, pa.decimal128(7, 7))})

    source = {"t": seven([Decimal("0.1234567")])}
    node = fine(from_frame(lambda: source["t"], name="samples"))
    node.refresh(engine=engine)
    assert node._stage.view.assumed == []
    source["t"] = seven([Decimal("0.1234567"), tiny, tiny])
    node.refresh(engine=engine)
    assert node._stage.view.rows() == [(1, Decimal("0.1234569"))]


EIGHTEEN = Decimal(10) ** 16 - 1
"""The largest DECIMAL(18, 2), in whole units."""


@sv.transform(requires={"samples": [_.x.notnull(), _.x.between(-EIGHTEEN, EIGHTEEN)]})
def sums18(samples):
    return samples.group_by("g").aggregate(s=samples.x.sum())


@pytest.mark.parametrize("engine", PROFILED)
def test_a_state_written_before_resumes(engine, tmp_path, monkeypatch):
    """C3, Y3: a store whose decimal sum was kept at the state's type by the
    plans before this change resumes under the new plans, and is not
    computed again; the next refresh equals a recompute."""
    from sverify import _linear
    from sverify.io import Changes, DeltaSink, StaticSource

    out = str(tmp_path / "sums")
    rows = _decs([Decimal(5), Decimal(7)], 18).cast(
        pa.schema([("g", pa.int64()), ("x", pa.decimal128(18, 2))])
    )
    src = StaticSource(rows, name="samples")
    real = _linear.decides
    with monkeypatch.context() as m:
        # The plans before ruling 489: a decimal sum is not decided.
        m.setattr(
            _linear, "decides", lambda x: real(x) and x.kind == "sum" and not x.state.is_decimal()
        )
        sums18(src).write(DeltaSink(out)).refresh(engine=engine)
    later = StaticSource(rows, name="samples", version=src.version)
    again = sums18(later).write(DeltaSink(out))
    (entry,) = again.refresh(engine=engine).nodes
    assert entry.started is not None and entry.started.startswith("resumed from"), entry.started
    assert again._stage.view.assumed == []
    more = pa.table({"g": [1], "x": pa.array([Decimal("2.50")], pa.decimal128(18, 2))})
    later.apply(Changes(inserts=more))
    again.refresh(engine=engine)
    assert again._stage.view.rows() == [(1, Decimal("14.50"))]


@pytest.mark.backend("spark")
def test_a_decided_decimal_sum_on_spark_without_ansi_is_refused(tmp_path):
    """Ruling 489 D5: without ANSI an overflowing product or SUM is NULL on
    Spark and a SUM skips NULLs (`spark-decimal-arith`), so the store's test
    would pass a wrong sum. A first build and a later batch of a decided
    decimal SUM view are refused on such a session before any state is
    written."""
    from sverify.errors import EngineSettingsError
    from sverify.io import Changes, DeltaSink, DeltaSource, StaticSource
    from sverify_spark import engine

    spark = engine.session()
    out = str(tmp_path / "sums")
    rows = _decs([Decimal(5), Decimal(7)], 18)
    src = StaticSource(rows, name="samples")
    node = sums18(src).write(DeltaSink(out))
    spark.conf.set("spark.sql.ansi.enabled", "false")
    try:
        with pytest.raises(EngineSettingsError, match="spark.sql.ansi.enabled"):
            node.refresh(engine="spark")
    finally:
        spark.conf.set("spark.sql.ansi.enabled", "true")
    assert not (tmp_path / "sums").exists()
    node.refresh(engine="spark")
    before = DeltaSource(out).snapshot().table
    src.apply(Changes(inserts=_decs([Decimal(1)], 18)))
    spark.conf.set("spark.sql.ansi.enabled", "false")
    try:
        with pytest.raises(EngineSettingsError, match="spark.sql.ansi.enabled"):
            node.refresh(engine="spark")
    finally:
        spark.conf.set("spark.sql.ansi.enabled", "true")
    assert DeltaSource(out).snapshot().table.equals(before)


def test_a_decided_decimal_sum_brings_no_state_rows_to_the_process(tmp_path, monkeypatch):
    """Ruling 489 D6, D13: on DuckDB a first build and a resume of a decided
    decimal SUM view keep the state on the engine; no state row is read to
    the process (`Resident.to_arrow`)."""
    from sverify.io import DeltaSink, StaticSource
    from sverify_duckdb.database import Resident

    read: list[list[str]] = []
    real = Resident.to_arrow

    def spy(self):
        t = real(self)
        if any(n.startswith("__") for n in t.column_names):
            read.append(t.column_names)
        return t

    monkeypatch.setattr(Resident, "to_arrow", spy)
    out = str(tmp_path / "sums")
    rows = _decs([Decimal(5), Decimal(7)], 18)
    src = StaticSource(rows, name="samples")
    sums18(src).write(DeltaSink(out)).refresh(engine="duckdb")
    again = sums18(StaticSource(rows, name="samples", version=src.version)).write(DeltaSink(out))
    (entry,) = again.refresh(engine="duckdb").nodes
    assert entry.started is not None and entry.started.startswith("resumed from")
    assert read == []


def _feed(monkeypatch, name, change):
    """Replace the rows the store registers as `<view>$<name>` with
    `change(rows)`: a hand-built `$in`, `$old` or `$contrib` for the store's
    own written plans."""
    from sverify import incremental

    real = incremental.put_table

    def put(con, table, rows):
        if table.endswith(f"${name}"):
            rows = change(rows)
        return real(con, table, rows)

    monkeypatch.setattr(incremental, "put_table", put)


def _sums_p(p):
    top = Decimal(10) ** p - 1

    @sv.transform(requires={"samples": [_.x.notnull(), _.x.between(-top, top)]})
    def sums_p(samples):
        return samples.group_by("g").aggregate(s=samples.x.sum())

    return sums_p, top


def _stops(node, engine):
    """How a refresh stops: the engine's error, or a check of sverify's
    holding it; the view's rows and versions unchanged."""
    view = node._stage.view
    before, versions = view.rows(), dict(view.versions)
    try:
        r = node.refresh(engine=engine)
    except Exception as e:  # noqa: BLE001
        how = f"raised {type(e).__name__}: {str(e).splitlines()[0][:160]}"
    else:
        assert r.outcome == "held", str(r)
        how = f"held: {r.nodes[0].held[:160]}"
    assert view.rows() == before and view.versions == versions
    return how


def _column(t, name, value):
    i = t.schema.get_field_index(name)
    return t.set_column(
        i, t.schema.field(i), pa.array([value] * t.num_rows, t.schema.field(i).type)
    )


@pytest.mark.parametrize("p", [20, 27])
@pytest.mark.parametrize("engine", PROFILED)
def test_a_product_past_its_type_stops(engine, p, monkeypatch):
    """Ruling 489 D3, D4: `contrib`'s product `x.cast(state) * weight`, at
    the plan's type, stops the statement when it leaves that type: here
    `(10^p - 1) * 2 * 10^(38 - p)`, past 38 digits."""
    from sverify import _linear
    from sverify.io import Changes, StaticSource

    view, top = _sums_p(p)
    src = StaticSource(_decs([Decimal(1)], p), name="samples")
    node = src.pipe(view)
    node.refresh(engine=engine)
    src.apply(Changes(inserts=_decs([top], p)))
    _feed(monkeypatch, "in", lambda t: _column(t, _linear.WEIGHT_IN, 2 * 10 ** (38 - p)))
    how = _stops(node, engine)
    # On Polars the lowering computes a decimal product on its unscaled
    # values and checks it against the plan's digits (`sverify_polars.expr`,
    # the decimal section): the refresh holds at that check.
    expected = {
        "duckdb": "raised OutOfRangeException: Out of Range Error: Overflow in multiplication",
        "polars": "held: a run-time check fired: overflow",
        "spark": "raised ArithmeticException: [NUMERIC_VALUE_OUT_OF_RANGE",
    }
    assert how.startswith(expected[engine]), how


@pytest.mark.parametrize("engine", PROFILED)
def test_a_sum_past_38_digits_stops(engine, monkeypatch):
    """Ruling 489 D3, D4: `merge`'s SUM at DECIMAL(38, s) stops the statement
    when the group's sum leaves 38 digits: a hand-built `$contrib` of
    `10^38 - 1` added to the group's state."""
    from sverify.io import Changes, StaticSource

    view, top = _sums_p(20)
    src = StaticSource(_decs([Decimal(1)], 20), name="samples")
    node = src.pipe(view)
    node.refresh(engine=engine)
    src.apply(Changes(inserts=_decs([Decimal(1)], 20)))
    _feed(monkeypatch, "contrib", lambda t: _column(t, "__s0", Decimal(10**38 - 1)))
    how = _stops(node, engine)
    expected = {
        "duckdb": "raised OutOfRangeException: Out of Range Error: Overflow in SUM of DECIMAL",
        "polars": "raised ComputeError: overflow in decimal addition in sum",
        "spark": "raised ArithmeticException: [ARITHMETIC_OVERFLOW] Overflow in sum of decimals",
    }
    assert how.startswith(expected[engine]), how


@pytest.mark.parametrize("engine", PROFILED)
def test_a_state_written_at_38_digits_resumes(engine, tmp_path, monkeypatch):
    """Reviewer B on #4760: a store whose decimal sum state was written at
    DECIMAL(38, s), wider than its state's type now, resumes without a
    recompute, and the next refresh equals a recompute."""
    from types import SimpleNamespace

    from sverify import _decimals, _linear
    from sverify.io import Changes, DeltaSink, StaticSource

    out = str(tmp_path / "sums")
    rows = _decs([Decimal(5), Decimal(7)], 18)
    src = StaticSource(rows, name="samples")
    with monkeypatch.context() as m:
        wide = SimpleNamespace(
            sum_digits=lambda a: _decimals.capped(38, a[1]), avg_digits=_decimals.avg_digits
        )
        m.setattr(_linear, "_decimals", wide)
        sums18(src).write(DeltaSink(out)).refresh(engine=engine)
    later = StaticSource(rows, name="samples", version=src.version)
    again = sums18(later).write(DeltaSink(out))
    (entry,) = again.refresh(engine=engine).nodes
    assert entry.started is not None and entry.started.startswith("resumed from"), entry.started
    later.apply(Changes(inserts=_decs([Decimal(3)], 18)))
    again.refresh(engine=engine)
    assert again._stage.view.rows() == [(1, Decimal(15))]
