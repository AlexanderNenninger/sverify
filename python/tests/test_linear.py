"""Delta rules for COUNT, SUM and DISTINCT (`sverify._linear`,
`analysis/Sverify/Analysis/IncrementalAgg.lean`, #248): the view keeps a state per group
and adds each batch's change to it, and its rows equal a full recompute over
random change streams."""

import random
import re
from decimal import Decimal

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from _pipelines import recomputed, rows
from sverify import _linear
from sverify._state import arrow_of
from sverify.errors import UnsupportedError
from sverify.io import Changes, StaticSource

SCHEMA = pa.schema([("host", pa.string()), ("minute", pa.int64()), ("cpu", pa.int64())])


def table_of(rows, schema: pa.Schema) -> pa.Table:
    """`rows`, tuples in `schema`'s column order, as a table of `schema`."""
    return pa.table({n: [r[i] for r in rows] for i, n in enumerate(schema.names)}, schema=schema)


def samples(rows) -> pa.Table:
    return table_of(rows, SCHEMA)


def per_minute(samples):
    return samples.group_by(["host", "minute"]).aggregate(
        n=samples.count(),
        total=samples.cpu.sum(),
        values=samples.cpu.count(),
        hot=samples.cpu.sum(where=samples.cpu > 10),
        cold=samples.count(where=samples.cpu < 0),
    )


def view(node):
    assert node._stage is not None
    return node._stage.view


def random_batches(seed, steps=40):
    """Inserts and deletes over few keys, NULLs among them, so that groups
    appear, grow, shrink and disappear."""
    rng = random.Random(seed)
    hosts = ["a", "b", None]
    live: list[tuple[str | None, int, int | None]] = [
        (rng.choice(hosts), rng.randrange(4), rng.randrange(-50, 50)) for _ in range(12)
    ]
    first = list(live)
    out = []
    for _ in range(steps):
        ins = [
            (rng.choice(hosts), rng.randrange(5), rng.choice([None, rng.randrange(-50, 50)]))
            for _ in range(rng.randrange(4))
        ]
        dels = rng.sample(live, min(len(live), rng.randrange(4)))
        for d in dels:
            live.remove(d)
        live += ins
        out.append((ins, dels))
    return first, out


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("seed", range(3))
def test_count_and_sum_match_a_full_recompute(seed, engine):
    first, batches = random_batches(seed)
    src = StaticSource(samples(first), name="samples")
    node = src.pipe(per_minute)
    node.refresh(engine=engine)
    assert view(node).strategy == "state per group"
    for ins, dels in batches:
        src.apply(Changes(inserts=samples(ins), deletes=samples(dels)))
        out = node.refresh(engine=engine)["per_minute"]
        assert out.report is not None
        assert not out.report.touched and not out.report.diffed
        assert rows(node) == recomputed(node, src)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("seed", range(3))
def test_distinct_matches_a_full_recompute(seed, engine):
    first, batches = random_batches(seed)
    src = StaticSource(samples(first), name="samples")
    node = src.pipe(keys)
    node.refresh(engine=engine)
    assert view(node).strategy == "state per group"
    for ins, dels in batches:
        src.apply(Changes(inserts=samples(ins), deletes=samples(dels)))
        node.refresh(engine=engine)
        assert rows(node) == recomputed(node, src)


def test_the_state_per_group_stays_on_the_engine(monkeypatch):
    """#3746, ruling 415 G1/G2: on Polars the state per group is a state of
    the store's parts, and a batch reads only the groups it touches; the
    whole state never comes back to the process."""
    pytest.importorskip("sverify_polars")
    from sverify._parts import PartsState

    first, batches = random_batches(0, steps=5)
    src = StaticSource(samples(first), name="samples")
    node = src.pipe(per_minute)
    node.refresh(engine="polars")
    assert isinstance(view(node).groups, PartsState)
    whole = []
    real = PartsState.to_arrow

    def spy(self):
        if self is view(node).groups:
            whole.append(self)
        return real(self)

    monkeypatch.setattr(PartsState, "to_arrow", spy)
    for ins, dels in batches:
        src.apply(Changes(inserts=samples(ins), deletes=samples(dels)))
        node.refresh(engine="polars")
        assert isinstance(view(node).groups, PartsState)
    monkeypatch.undo()
    assert not whole
    assert rows(node) == recomputed(node, src)


def test_groups_appear_and_disappear():
    src = StaticSource(samples([("a", 1, 5)]), name="samples")
    node = src.pipe(per_minute)
    node.refresh()
    src.apply(Changes(inserts=samples([("b", 2, None), ("b", 2, 20)])))
    node.refresh(audit=True)
    assert rows(node) == [("a", 1, 1, 5, 1, None, 0), ("b", 2, 2, 20, 1, 20, 0)]
    src.apply(Changes(deletes=samples([("a", 1, 5), ("b", 2, 20)])))
    node.refresh(audit=True)
    # SUM of no values is NULL; the group stays while it has a row.
    assert rows(node) == [("b", 2, 1, None, 0, None, 0)]
    src.apply(Changes(deletes=samples([("b", 2, None)])))
    node.refresh(audit=True)
    assert rows(node) == []
    assert arrow_of(view(node).groups).num_rows == 0


def keys(samples):
    return samples.select("host", "minute").distinct()


def test_distinct_keeps_a_row_while_it_has_copies():
    src = StaticSource(samples([("a", 1, 5)]), name="samples")
    node = src.pipe(keys)
    node.refresh()
    for batch, want in [
        (Changes(inserts=samples([("a", 1, 6)])), [("a", 1)]),
        (Changes(deletes=samples([("a", 1, 5)])), [("a", 1)]),
        (Changes(deletes=samples([("a", 1, 6)])), []),
        (Changes(inserts=samples([("a", 1, 7), (None, 2, 1)])), [("a", 1), (None, 2)]),
    ]:
        src.apply(batch)
        node.refresh(audit=True)
        assert rows(node) == want


def test_status_says_the_view_is_maintained():
    src = StaticSource(samples([("a", 1, 5), ("b", 1, 3)]), name="samples")
    node = src.pipe(per_minute)
    node.refresh()
    status = node.status().nodes[0]
    assert status.recomputed is None and status.touched is None
    assert "recomputed" not in str(node.status())
    src.apply(Changes(inserts=samples([("a", 1, 9)])))
    out = node.refresh()["per_minute"]
    assert "recomputed" not in out.summary()
    assert rows(node) == recomputed(node, src)


def test_a_filter_and_projection_over_the_aggregate():
    def busy(samples):
        t = per_minute(samples)
        return t.filter(t.n > 1).select("minute", "host", "total")

    src = StaticSource(samples([("a", 1, 5), ("a", 1, 7), ("b", 1, 3)]), name="samples")
    node = src.pipe(busy)
    node.refresh()
    assert view(node).strategy == "state per group"
    for batch in [
        Changes(inserts=samples([("b", 1, 9)])),
        Changes(deletes=samples([("a", 1, 7)])),
        Changes(inserts=samples([("a", 1, 1), ("c", 4, 2), ("c", 4, 8)])),
    ]:
        src.apply(batch)
        node.refresh(audit=True)
        assert rows(node) == recomputed(node, src)


def test_an_aggregate_over_a_join():
    hosts = pa.table({"host": ["a", "b"], "team": ["x", "y"]})

    def by_team(samples, hosts):
        j = samples.join(hosts, "host")
        return j.group_by(["team", "minute"]).aggregate(total=j.cpu.sum(), n=j.count())

    src = StaticSource(samples([("a", 1, 5), ("b", 1, 3)]), name="samples")
    teams = StaticSource(hosts, name="hosts")
    node = src.pipe(by_team, hosts=teams)
    node.refresh()
    assert view(node).strategy == "state per group"
    src.apply(Changes(inserts=samples([("a", 1, 9), ("b", 2, 1)])))
    teams.apply(Changes(inserts=pa.table({"host": ["c"], "team": ["x"]})))
    node.refresh(audit=True)
    src.apply(Changes(inserts=samples([("c", 1, 20)]), deletes=samples([("a", 1, 9)])))
    node.refresh(audit=True)
    assert rows(node) == recomputed(node, src, teams)


def test_other_measures_keep_touched_groups():
    src = StaticSource(samples([("a", 1, 5)]), name="samples")
    node = src.pipe(
        lambda samples: samples.group_by("host").aggregate(m=samples.cpu.mean(), n=samples.count())
    )
    node.refresh()
    assert view(node).strategy == "touched groups"


def test_a_maintained_sum_that_leaves_64_bits_holds_the_node():
    big = 2**62
    src = StaticSource(samples([("a", 1, big)]), name="samples")
    node = src.pipe(per_minute)
    node.refresh()
    src.apply(Changes(inserts=samples([("a", 1, big), ("b", 1, 1)])))
    # The sum leaves 64 bits: a run-time check fires and the node holds (ruling 258).
    held = node.refresh()
    assert held.outcome == "held"
    assert re.search(r"(?i)overflow|out of range|64", str(held.nodes[0].held))
    # The stage was dropped (the run stopped part-way); the next refresh rebuilds it.
    # Deleting the first value brings the sum back within 64 bits.
    src.apply(Changes(deletes=samples([("a", 1, big)])))
    node.refresh(audit=True)
    assert rows(node) == recomputed(node, src)


@pytest.mark.parametrize("seed", range(2))
@pytest.mark.parametrize("expire", [False, True])
@pytest.mark.parametrize("measure", ["sum", "max"])
def test_retention_drops_the_retired_groups_from_the_state(seed, expire, measure):
    import test_retention as tr

    @sv.transform(requires={"samples": [sv.arrives_within("ts", "PT2H"), *tr.BOUNDS]})
    def hourly(samples):
        cpu = samples.cpu.sum() if measure == "sum" else samples.cpu.max()
        return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
            n=samples.count(), cpu=cpu
        )

    first, stream = tr.random_stream(seed, expire=expire)
    src = StaticSource(tr.samples(first), name="samples")
    history = StaticSource(tr.samples(first), name="samples")
    sink = tr.Recorder()
    node = src.pipe(hourly).write(sink)
    node.refresh()
    assert view(node).strategy == "state per group"
    retired = 0
    for ins, dels in stream:
        latest = max(view(node).pipeline.latest.values())
        wm = (latest - tr.T0) / tr.timedelta(minutes=1) - 120
        src.apply(Changes(inserts=tr.samples(ins), deletes=tr.samples(dels)))
        history.apply(
            Changes(inserts=tr.samples(ins), deletes=tr.samples([d for d in dels if d[1] >= wm]))
        )
        retired += node.refresh()[node.name].retention[0].retired
        assert sink.sorted() == tr.full(node, history)
        # The state per group holds the open buckets only, like the view.
        assert arrow_of(view(node).groups).num_rows == arrow_of(view(node).state).num_rows
    assert retired > 0


def test_count_of_a_string_column():
    src = StaticSource(samples([("a", 1, 5), (None, 1, 3)]), name="samples")
    node = src.pipe(lambda samples: samples.group_by("minute").aggregate(n=samples.host.count()))
    node.refresh()
    assert view(node).strategy == "state per group"
    src.apply(Changes(inserts=samples([("b", 1, 1), (None, 2, 2)]), deletes=samples([("a", 1, 5)])))
    node.refresh(audit=True)
    assert rows(node) == recomputed(node, src) == [(1, 1), (2, 0)]


def test_a_state_the_checker_refuses_falls_back(monkeypatch):
    def refuse(name, query):
        raise UnsupportedError("substrait-check rejects the plan")

    monkeypatch.setattr(_linear, "plan", refuse)
    src = StaticSource(samples([("a", 1, 5)]), name="samples")
    node = src.pipe(per_minute)
    node.refresh()
    assert view(node).strategy == "touched groups"
    src.apply(Changes(inserts=samples([("a", 1, 9)])))
    node.refresh(audit=True)
    assert rows(node) == recomputed(node, src)


# -- MIN, MAX and exact AVG (#248, stage 2) --------------------------------------


def extremes(samples):
    return samples.group_by(["host", "minute"]).aggregate(
        n=samples.count(),
        low=samples.cpu.min(),
        high=samples.cpu.max(),
        hot=samples.cpu.max(where=samples.cpu < 10),
        total=samples.cpu.sum(),
    )


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("seed", range(3))
def test_min_and_max_match_a_full_recompute(seed, engine):
    first, batches = random_batches(seed)
    src = StaticSource(samples(first), name="samples")
    node = src.pipe(extremes)
    node.refresh(engine=engine)
    assert view(node).strategy == "state per group"
    assert view(node).linear.regroup is not None
    for ins, dels in batches:
        src.apply(Changes(inserts=samples(ins), deletes=samples(dels)))
        out = node.refresh(engine=engine)["extremes"]
        assert out.report is not None
        assert not out.report.touched and not out.report.diffed
        assert rows(node) == recomputed(node, src)


def test_inserts_merge_and_deletes_recompute_only_their_groups(monkeypatch):
    from sverify import incremental

    src = StaticSource(samples([("a", 1, 5), ("a", 1, 9), ("b", 1, 3)]), name="samples")
    node = src.pipe(extremes)
    node.refresh()
    regroup = view(node).linear.regroup
    keys = []
    real = incremental.run_plan_on

    def spy(pipeline, plan, *a, **k):
        if plan == regroup:
            keys.append(sorted(pipeline.con.get(f"{view(node).name}$keys").to_pylist(), key=str))
        return real(pipeline, plan, *a, **k)

    monkeypatch.setattr(incremental, "run_plan_on", spy)
    # Only inserts: every group merges, the input is not read.
    src.apply(Changes(inserts=samples([("a", 1, 11), ("b", 1, 1), ("c", 2, None)])))
    node.refresh(audit=True)
    assert keys == []
    assert rows(node) == [
        ("a", 1, 3, 5, 11, 9, 25),
        ("b", 1, 2, 1, 3, 3, 4),
        ("c", 2, 1, None, None, None, None),
    ]
    # Deleting a's MAX: only a's group is recomputed.
    src.apply(Changes(deletes=samples([("a", 1, 11)]), inserts=samples([("b", 1, 0)])))
    node.refresh(audit=True)
    assert keys == [[{"k0": "a", "k1": 1}]]
    assert rows(node) == recomputed(node, src)
    assert rows(node)[0] == ("a", 1, 2, 5, 9, 9, 14)
    # Deleting a group's last rows removes it from the state and the view.
    src.apply(Changes(deletes=samples([("c", 2, None)])))
    node.refresh(audit=True)
    assert [r[0] for r in rows(node)] == ["a", "b"]
    assert arrow_of(view(node).groups).num_rows == 2


def test_a_filter_over_min_and_max():
    def spread(samples):
        t = extremes(samples)
        return t.filter(t.high > t.low).select("host", "minute", "high")

    src = StaticSource(samples([("a", 1, 5), ("a", 1, 7), ("b", 1, 3)]), name="samples")
    node = src.pipe(spread)
    node.refresh()
    assert view(node).strategy == "state per group"
    for batch in [
        Changes(inserts=samples([("b", 1, 9)])),
        Changes(deletes=samples([("a", 1, 7)])),
        Changes(inserts=samples([("a", 1, 1), ("c", 4, 2), ("c", 4, 8)])),
        Changes(deletes=samples([("b", 1, 9), ("c", 4, 2)])),
    ]:
        src.apply(batch)
        node.refresh(audit=True)
        assert rows(node) == recomputed(node, src)


def test_min_and_max_of_strings_and_dates():
    import datetime as d

    schema = pa.schema([("k", pa.int64()), ("s", pa.string()), ("day", pa.date32())])

    def table(rows):
        return table_of(rows, schema)

    def bounds(t):
        return t.group_by("k").aggregate(first=t.s.min(), last=t.s.max(), since=t.day.min())

    day = d.date(2026, 1, 1)
    src = StaticSource(table([(1, "b", day), (1, "c", None)]), name="t")
    node = src.pipe(bounds)
    node.refresh()
    assert view(node).strategy == "state per group"
    for batch in [
        Changes(inserts=table([(1, "a", day - d.timedelta(1)), (2, None, None)])),
        Changes(deletes=table([(1, "a", day - d.timedelta(1))])),
        Changes(deletes=table([(1, "c", None)]), inserts=table([(2, "z", day)])),
    ]:
        src.apply(batch)
        node.refresh(audit=True)
        assert rows(node) == recomputed(node, src)


DEC = pa.schema([("host", pa.string()), ("amount", pa.decimal128(10, 2))])


def amounts(rows) -> pa.Table:
    return table_of(rows, DEC)


def decimal_means(t):
    return t.group_by("host").aggregate(
        mean=t.amount.mean(),
        total=t.amount.sum(),
        top=t.amount.max(),
        small=t.amount.mean(where=t.amount < 0),
    )


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("seed", range(3))
def test_decimal_avg_and_sum_match_a_full_recompute(seed, engine):
    from decimal import Decimal

    rng = random.Random(seed)

    def row():
        value = rng.choice([None, Decimal(rng.randrange(-10_000, 10_000)) / 100])
        return (rng.choice(["a", "b", None]), value)

    live = [row() for _ in range(10)]
    src = StaticSource(amounts(live), name="amounts")
    node = src.pipe(decimal_means)
    node.refresh(engine=engine)
    assert view(node).strategy == "state per group"
    for _ in range(30):
        ins = [row() for _ in range(rng.randrange(4))]
        dels = rng.sample(live, min(len(live), rng.randrange(4)))
        for d in dels:
            live.remove(d)
        live += ins
        src.apply(Changes(inserts=amounts(ins), deletes=amounts(dels)))
        node.refresh(engine=engine)
        assert rows(node) == recomputed(node, src)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_decimal_avg_keeps_its_exact_type_and_rounds_half_away_from_zero(engine):
    from decimal import Decimal as D

    src = StaticSource(amounts([("a", D("-36.20")), ("a", D("-36.19"))]), name="amounts")
    node = src.pipe(lambda t: t.group_by("host").aggregate(mean=t.amount.mean()))
    node.refresh(engine=engine)
    assert view(node).strategy == "state per group"
    assert rows(node) == [("a", D("-36.195000"))]
    src.apply(Changes(inserts=amounts([("a", D("1.00")), ("b", None)])))
    node.refresh(engine=engine, audit=True)
    # -71.39 / 3 = -23.79666…: six decimal places, the last rounded.
    assert rows(node) == recomputed(node, src) == [("a", D("-23.796667")), ("b", None)]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(("p", "s"), [(10, 2), (15, 2), (18, 2)])
def test_a_decimal_sum_state_keeps_its_type_through_later_refreshes(engine, p, s):
    """A decimal SUM's state is held at the state's type, DECIMAL(min(38, p +
    10), s): a later refresh reads it back as its plans declare it, on every
    engine (ruling 489 A). The widths are the catalogue's (15 and 18 digits)
    and this file's (10)."""
    from decimal import Decimal as D

    schema = pa.schema([("host", pa.string()), ("amount", pa.decimal128(p, s))])

    def of(rows):
        return table_of(rows, schema)

    src = StaticSource(of([("a", D("1.25")), ("b", D("-2.50"))]), name="amounts")
    node = src.pipe(lambda t: t.group_by("host").aggregate(n=t.count(), total=t.amount.sum()))
    node.refresh(engine=engine)
    assert view(node).strategy == "state per group"
    for batch in ([("a", D("3.75")), ("c", None)], [("b", D("2.50")), ("a", D("-1.25"))]):
        src.apply(Changes(inserts=of(batch)))
        node.refresh(engine=engine)
        assert rows(node) == recomputed(node, src)


ABOVE_A_SUM = {
    "quotient": lambda u: u.a / 7,
    "decimal quotient": lambda u: u.a / ibis.literal(Decimal(7), "decimal(3,0)"),
    "product": lambda u: u.a * ibis.literal(Decimal("1.25"), "decimal(5,2)"),
    "sum of sums": lambda u: u.a + u.b,
    "cast": lambda u: u.a.cast("decimal(38,5)"),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(("p", "s"), [(9, 0), (18, 2), (28, 0)])
@pytest.mark.parametrize("shape", ABOVE_A_SUM)
def test_a_view_computed_above_a_decimal_sum_equals_a_full_recompute(engine, p, s, shape):
    """`finish` replaces the aggregate inside the user's query, so what the
    query computes above a decimal SUM is computed from the state there
    (ruling 489 B, point 2)."""
    from ibis import _

    lim = Decimal(10) ** (p - s - 4)
    q = Decimal(1).scaleb(-s)
    schema = pa.schema([("g", pa.string()), ("x", pa.decimal128(p, s)), ("z", pa.decimal128(p, s))])

    def of(rs):
        return table_of(rs, schema)

    def view_of(t):
        sums = t.group_by("g").aggregate(a=t.x.sum(), b=t.z.sum())
        return sums.mutate(v=ABOVE_A_SUM[shape]).select("g", "v")

    view_of.__name__ = "above"
    bounded = sv.transform(
        requires={
            "t": [_.x.notnull(), _.x.between(-lim, lim), _.z.notnull(), _.z.between(-lim, lim)]
            + [sv.max_rows(1000)]
        }
    )(view_of)
    src = StaticSource(of([("a", 1 + q, Decimal(3)), ("b", Decimal(-2), 1 - q)]), name="t")
    node = src.pipe(bounded)
    node.refresh(engine=engine)
    assert view(node).strategy == "state per group"
    for batch in ([("a", 5 + 3 * q, Decimal(2)), ("b", Decimal(1), q)], [("c", q, -q)]):
        src.apply(Changes(inserts=of(batch)))
        node.refresh(engine=engine)
        assert rows(node) == recomputed(node, src)


FEES = pa.schema(
    {
        "g": pa.int64(),
        "n": pa.int64(),
        "a": pa.decimal128(9, 3),
        "r": pa.decimal128(4, 2),
        "w": pa.decimal128(4, 0),
    }.items()
)


def fees(*rows) -> pa.Table:
    return table_of([(g, n, *map(Decimal, amounts)) for g, n, *amounts in rows], FEES)


#: Remainders of a decimal product, which Ibis types as the product's first factor.
REMAINDERS = {
    "a branch's sum": lambda t: t.group_by("g").aggregate(
        v=(t.n > 1).ifelse(t.a, (t.a * t.r) % 5).sum()
    ),
    "a union's sum": lambda t: (
        t.select("g", v=t.a)
        .union(t.select("g", v=(t.a * t.r) % 5))
        .group_by("g")
        .aggregate(v=ibis._.v.sum())
    ),
    "whole digits": lambda t: (
        t.group_by("g").aggregate(v=((t.w * t.r) % 900).max()).mutate(next=ibis._.v + 1)
    ),
}


@pytest.mark.polars_uninspectable  # "an expression too long"
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("name", REMAINDERS)
def test_a_kept_remainder_of_a_product_has_its_digits(name, engine):
    """Its places and its whole digits, in a second refresh too (#5672). The view keeps a state
    only where `exact` knows the remainder's type."""
    src = StaticSource(
        fees((1, 1, "2.345", "1.23", "100"), (1, 2, "1.001", "9.99", "80")), name="fees"
    )
    node = src.pipe(REMAINDERS[name])
    node.refresh(engine=engine)
    assert rows(node) == recomputed(node, src)
    src.apply(Changes(inserts=fees((1, 1, "7.777", "2.51", "90"), (2, 1, "0.007", "0.03", "9"))))
    node.refresh(engine=engine)
    assert rows(node) == recomputed(node, src)


@pytest.mark.parametrize(
    ("value", "kept"),
    [
        (lambda t: (t.a * t.r).sum(), True),
        (lambda t: (t.a % 5).sum(), True),
        (lambda t: (t.a * t.r).abs().max(), True),
        (lambda t: ((t.a * t.r) % 5).cast("decimal(13,5)").sum(), True),
        (lambda t: ((t.a * t.r) % 5).sum(), True),
        (lambda t: (t.a * t.r).sign().sum(), False),
    ],
    ids=["product", "remainder of a column", "abs", "cast", "remainder of a product", "sign"],
)
def test_a_decimal_of_unknown_type_has_no_state(value, kept):
    """Ibis's type for it may have too few places, and the state would round it (#5678)."""
    query = ibis.table(FEES, name="fees").group_by("g").aggregate(v=value(ibis._))
    if kept:
        assert isinstance(_linear.plan("v", query), _linear.Linear)
    else:
        with pytest.raises(UnsupportedError, match="doesn't know the decimal places of"):
            _linear.plan("v", query)


def test_the_type_of_a_column_used_twice_at_each_step_is_found_once():
    """Outside a plan too, where `exact` followed the column again for each use."""
    from sverify.ibis_substrait._base import exact

    t = ibis.table({"k": "int64", "p": "decimal(9,2)", "r": "decimal(4,2)"}, name="t")
    for i in range(30):  # 2**30 paths
        t = t.mutate(p=ibis.ifelse(t.k > i, t.p, t.p + t.r))
    assert exact(t.p.op()) == ibis.dtype("decimal(38,2)")


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("s", [0, 1])
def test_a_sum_past_36_digits_at_a_scale_below_2_is_kept(engine, s):
    """`finish` cast a decimal SUM to Ibis's DECIMAL(38, max(s, 2)), so at a scale below 2 a
    group's sum of 10^36 or more stopped the refresh (ruling 489 C). It has the state's type
    now (#5678)."""
    from ibis import _

    big = 6 * Decimal(10) ** 35
    schema = pa.schema([("g", pa.string()), ("x", pa.decimal128(38, s))])

    def of(xs):
        return table_of([("a", x) for x in xs], schema)

    @sv.transform(requires={"t": [_.x.notnull(), _.x.between(-big, big), sv.max_rows(10)]})
    def sums(t):
        return t.group_by("g").aggregate(total=t.x.sum())

    src = StaticSource(of([big]), name="t")
    node = src.pipe(sums)
    node.refresh(engine=engine)
    v = view(node)
    assert v.rows() == [("a", big)]
    src.apply(Changes(inserts=of([big])))
    assert node.refresh(engine=engine).outcome == "ok"
    assert v.rows() == [("a", 2 * big)]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_decimal_avg_at_the_widest_argument_finishes_and_equals_the_batch(engine):
    """The one maintenance site that adds a check to SQL a refresh runs: the
    finish's quotient (`sverify_decimal_div`), at DECIMAL(34, 2), the widest
    argument a view may have (`checkDecimalAvgWidth`), with a state at the
    extremes ±(10^34 - 1) · 10^-2. On Polars they are the largest average whose
    scaling stays within 2^126 - 1 (#5482)."""
    from decimal import Decimal as D

    # Built from text: arithmetic on a Decimal rounds to 28 digits.
    units = 2**126 // 10**4 if engine == "polars" else 10**34 - 1
    big, small = D(f"{units}e-2"), D(f"-{units}e-2")
    schema = pa.schema([("host", pa.string()), ("amount", pa.decimal128(34, 2))])

    def wide(rows):
        return table_of(rows, schema)

    src = StaticSource(
        wide([("a", big), ("a", big), ("b", small), ("b", small), ("b", big)]), name="amounts"
    )
    node = src.pipe(lambda t: t.group_by("host").aggregate(mean=t.amount.mean()))
    node.refresh(engine=engine)
    assert view(node).strategy == "state per group"
    assert rows(node) == recomputed(node, src)
    for batch in [
        Changes(inserts=wide([("a", big), ("b", small)])),
        Changes(deletes=wide([("a", big), ("b", small)])),
        Changes(deletes=wide([("a", big), ("a", big)]), inserts=wide([("a", small)])),
        Changes(deletes=wide([("b", small), ("b", small), ("b", big)])),
    ]:
        src.apply(batch)
        node.refresh(engine=engine, audit=True)
        assert rows(node) == recomputed(node, src)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_decimal_avg_past_polars_limit_holds_the_node_there(engine):
    """One unit past the largest average that Polars computes (#5482), a refresh there
    holds the node and names the limit. DuckDB computes it."""
    from decimal import Decimal as D

    schema = pa.schema([("host", pa.string()), ("amount", pa.decimal128(34, 2))])
    past = D(f"{2**126 // 10**4 + 1}e-2")
    src = StaticSource(table_of([("a", past)], schema), name="amounts")
    node = src.pipe(lambda t: t.group_by("host").aggregate(mean=t.amount.mean()))
    done = node.refresh(engine=engine)
    if engine == "duckdb":
        assert view(node).rows() == [("a", past)]
        return
    assert done.outcome == "held"
    assert "decimal product past 126 bits" in (done.nodes[0].held or "")


@pytest.mark.parametrize("engine", ["polars"])
@pytest.mark.parametrize("audit", [False, True])
def test_a_batch_that_takes_a_decimal_avg_past_polars_limit(audit, engine, tmp_path):
    """A batch finishes from the group's sum and count (`sverify_decimal_div`), which have no
    such limit: the node goes on with the exact average, also in a restarted job. An audited
    refresh runs the query itself, so it holds the node and the table stays (#5482)."""
    from decimal import Decimal as D

    from deltalake import DeltaTable

    from sverify.io import DeltaSink

    schema = pa.schema([("host", pa.string()), ("amount", pa.decimal128(34, 2))])
    limit, wide = 2**126 // 10**4, 10**34 - 1

    def amount(units):
        return table_of([("a", D(f"{units}e-2"))], schema)

    src = StaticSource(amount(limit), name="amounts")
    path = str(tmp_path / "means")

    def job():
        means = src.pipe(lambda t: t.group_by("host").aggregate(mean=t.amount.mean()))
        return means.write(DeltaSink(path))

    def stored():
        return DeltaTable(path).to_pyarrow_table().to_pylist()

    node = job()
    assert node.refresh(engine=engine).outcome == "ok"
    src.apply(Changes(inserts=amount(wide)))
    outcome, units = ("held", 2 * limit) if audit else ("ok", limit + wide)
    assert node.refresh(engine=engine, audit=audit).outcome == outcome
    # The average of two values, whose sum is even.
    assert units % 2 == 0
    assert stored() == [{"host": "a", "mean": D(f"{units // 2}e-2")}]
    assert job().refresh(engine=engine, audit=audit).outcome == outcome
    assert stored() == [{"host": "a", "mean": D(f"{units // 2}e-2")}]


def test_an_integer_avg_is_left_to_touched_groups():
    src = StaticSource(samples([("a", 1, 5)]), name="samples")
    node = src.pipe(lambda t: t.group_by("host").aggregate(m=t.cpu.mean()))
    node.refresh()
    assert view(node).strategy == "touched groups"


# -- Integers times a constant like 0.1, a decimal that Ibis types float64 (#5616) --


KEPT = {
    "sum": lambda t: t.group_by("host").aggregate(v=(t.cpu * 0.1).sum()),
    "sum, where": lambda t: t.group_by("host").aggregate(
        v=(t.cpu * 0.1).sum(where=t.cpu * 0.1 >= 0.3)
    ),
    "sum, compared": lambda t: (
        t.group_by("host").aggregate(v=(t.cpu * 0.1).sum()).mutate(level=ibis._.v == 0.3)
    ),
    "min and max": lambda t: t.group_by("host").aggregate(
        low=(t.cpu * 0.1).min(), high=(t.cpu * 0.1).max()
    ),
}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("name", KEPT)
def test_measures_of_a_decimal_ibis_types_float64_match_a_full_recompute(name, engine):
    first, batches = random_batches(0, steps=15)
    src = StaticSource(samples(first), name="samples")
    node = src.pipe(KEPT[name])
    node.refresh(engine=engine)
    assert view(node).strategy == "state per group"
    for ins, dels in batches:
        src.apply(Changes(inserts=samples(ins), deletes=samples(dels)))
        node.refresh(engine=engine)
        assert rows(node) == recomputed(node, src)


def test_a_condition_on_a_kept_sum_compares_the_decimal():
    # 0.1 + 0.2 is 0.3 as decimals, and not as doubles.
    src = StaticSource(samples([("a", 1, 1)]), name="samples")
    node = src.pipe(KEPT["sum, compared"])
    node.refresh()
    src.apply(Changes(inserts=samples([("a", 1, 2)])))
    node.refresh()
    (row,) = node.to_arrow().to_pylist()
    assert (row["v"], row["level"]) == (0.3, True)


TOUCHED = {
    "a key of tenths": lambda t: t.group_by(x=t.cpu * 0.1).aggregate(n=t.count()),
    "distinct tenths": lambda t: t.group_by("host").aggregate(n=(t.cpu * 0.1).nunique()),
    "a window over tenths": lambda t: t.mutate(
        v=(t.cpu * 0.1).sum().over(ibis.window(group_by=t.host))
    ),
    "distinct decimals": lambda t: t.group_by("host").aggregate(
        n=(t.cpu.cast("decimal(9, 2)") * t.minute.cast("decimal(9, 0)")).nunique()
    ),
}


@pytest.mark.parametrize(
    ("name", "engine"),
    # Polars computes the key too, but panics where the suite asks it to
    # describe the streaming plan ("an expression too long").
    [(n, e) for n in TOUCHED for e in DUCKDB_POLARS if (n, e) != ("a key of tenths", "polars")],
)
def test_touched_groups_beside_decimal_arithmetic(name, engine):
    """The keys' join is written back beside decimal arithmetic (#2508), and a
    NULL key is one group."""
    first, batches = random_batches(0, steps=6)
    src = StaticSource(samples(first), name="samples")
    node = src.pipe(TOUCHED[name])
    node.refresh(engine=engine)
    assert view(node).strategy == "touched groups"
    for ins, dels in batches:
        src.apply(Changes(inserts=samples(ins), deletes=samples(dels)))
        node.refresh(engine=engine)
        assert rows(node) == recomputed(node, src)


def test_a_view_that_touched_groups_cannot_be_written_for_is_recomputed(monkeypatch):
    from sverify import _touched
    from sverify._unsupported import UnsupportedError

    def refuse(name, query):
        raise UnsupportedError("not written")

    monkeypatch.setattr(_touched, "plan", refuse)
    src = StaticSource(samples([("a", 1, 3), ("b", 1, 4)]), name="samples")
    node = src.pipe(TOUCHED["distinct tenths"])
    node.refresh()
    assert view(node).strategy == "recompute and diff"
    assert "they could not be planned (UnsupportedError: not written)" in view(node).cause
    src.apply(Changes(inserts=samples([("a", 1, 5)])))
    node.refresh()
    assert rows(node) == [("a", 2), ("b", 1)]
