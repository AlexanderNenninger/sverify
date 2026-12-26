"""What a sink's record says of the source it was computed from, where the
source has no table id (`Source._fingerprint`), and the record a removed
`FlightSource` (#6062) left in a table."""

import pytest

import sverify as sv
from _pipelines import make_orders, orders_table, paid
from sverify.io import Batch, DeltaSink, Source, StaticSource, from_query
from sverify.io._common import Contract, check_same_sources


def record(**kw):
    return Contract(
        node="n", plan="p" * 64, sources={"t": 1}, epoch=1, not_null=[], checks={}, unique=[], **kw
    )


def test_a_record_without_fingerprints_is_not_compared():
    old = record()  # written before fingerprints
    check_same_sources("sink", old, record(fingerprints={"t": "server:x/t"}))
    check_same_sources("sink", record(fingerprints={"t": "server:x/t"}), old)
    check_same_sources(
        "sink", record(fingerprints={"t": "server:x/t"}), record(fingerprints={"t": "server:x/t"})
    )
    with pytest.raises(ValueError, match="Two writers"):
        check_same_sources(
            "sink",
            record(fingerprints={"t": "server:x/t"}),
            record(fingerprints={"t": "server:y/t"}),
        )


def test_a_table_id_and_a_fingerprint_are_different_kinds_of_source():
    table = record(table_ids={"t": "abc"}, sverify="1")
    named = record(fingerprints={"t": "server:x/t"}, sverify="1")
    for a, b in [(table, named), (named, table)]:
        with pytest.raises(ValueError, match="Two writers"):
            check_same_sources("sink", a, b)
    # A record from before `sverify` was recorded names neither: versions decide.
    old = record()
    check_same_sources("sink", old, table)
    check_same_sources("sink", old, named)


def test_a_table_and_a_source_without_an_id_are_not_the_same_source(tmp_path):
    """Under one source name, a Delta table has an id and a static table has
    none, so the writers read different sources, in either order."""
    rows = [(1, "ada", 5), (2, "ada", 5), (3, "bob", 1)]

    def static():
        return StaticSource(orders_table(rows), name="orders")

    for n, (first, second) in enumerate(
        [
            (lambda: make_orders(tmp_path / "x" / "orders", rows), static),
            (static, lambda: make_orders(tmp_path / "y" / "orders", rows)),
        ]
    ):
        path = str(tmp_path / f"sink{n}")
        paid(first()).write(DeltaSink(path)).refresh()
        with pytest.raises(ValueError, match="Two writers with one app_id"):
            paid(second()).write(DeltaSink(path)).refresh()


def test_a_table_a_removed_flight_source_wrote_is_refused_with_a_message(tmp_path):
    rows = [(1, "ada", 5), (2, "bob", 1)]
    path = str(tmp_path / "sink")
    first = StaticSource(orders_table(rows), name="orders")
    first._fingerprint = lambda: "flight:grpc://pi3:8815/orders"  # type: ignore[method-assign]
    paid(first).write(DeltaSink(path)).refresh()

    with pytest.raises(ValueError, match="Arrow Flight") as e:
        paid(StaticSource(orders_table(rows), name="orders")).write(DeltaSink(path)).refresh()
    assert "new sink" in str(e.value) and "`orders`" in str(e.value)
    # A source that still carries the fingerprint (0.12's file copied into a project) goes on.
    again = StaticSource(orders_table(rows), name="orders")
    again._fingerprint = first._fingerprint  # type: ignore[method-assign]
    paid(again).write(DeltaSink(path)).refresh()


class _Log(Source):
    """The shape of a removed `FlightSource`: batch numbers as its cursor, and its fingerprint."""

    def __init__(self, restore_at: bool = False) -> None:
        super().__init__("orders", assumes="batches arrive in order")
        self.restore_at = restore_at

    def _fingerprint(self) -> str | None:
        return "flight:grpc://pi3:8815/orders"

    def read(self, since):
        return Batch(table=orders_table([(1, "ada", 5), (2, "bob", 1)]), cursor={"seq": 1})

    def restore(self, cursor):
        return orders_table([(1, "ada", 5), (2, "bob", 1)])


class _Own(_Log):
    """A source of the user's own, whose cursor is another: `restore` reads `cursor["at"]`."""

    def _fingerprint(self) -> str | None:
        return None

    def restore(self, cursor):
        assert cursor["at"] >= 0
        return super().restore(cursor)


def _grouped(orders):
    return orders.group_by("customer").aggregate(total=orders.amount.sum())


@pytest.mark.parametrize("kind", ["restore of its own", "from_query, grouped"])
def test_a_removed_flight_cursor_is_refused_before_a_source_restores_from_it(tmp_path, kind):
    path = str(tmp_path / "sink")
    transform = sv.transform()(_grouped if "grouped" in kind else (lambda orders: orders))
    transform(_Log()).write(DeltaSink(path)).refresh()
    new = (
        from_query(lambda k: orders_table([(1, "ada", 5)]), cursor_on="id", name="orders")
        if "from_query" in kind
        else _Own()
    )
    with pytest.raises(ValueError, match="Arrow Flight"):
        transform(new).write(DeltaSink(path)).refresh()
