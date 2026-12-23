"""Everyday Ibis forms (#60) whose SQL form the lift already read: each gives
Ibis's own rows on DuckDB. The coverage cases (`sverify_dev.coverage_cases`)
compare the same forms on every engine."""

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify.ibis_substrait import to_substrait_json

pytestmark = pytest.mark.backend("duckdb")

ROWS = pa.table(
    {
        "k": ["a", "a", "a", "b", "b", None, None, "c"],
        "o": [1, 2, 3, 1, 2, 1, 2, 1],
        "v": [5, 7, 7, None, 4, 9, 1, None],
    }
)


def ibis_on_duckdb(build) -> list[dict]:
    return ibis.duckdb.connect().to_pyarrow(build(ibis.memtable(ROWS))).to_pylist()


def frontend(build) -> list[dict]:
    con = sv.connect()
    con.put("t", ROWS)
    report = sv.verify(build(con.table("t")), on_inferred="ignore")
    return report.run(con, "duckdb", unverified=True).to_pylist()


def bag(rows: list[dict]) -> list[str]:
    return sorted(map(repr, rows))


def first_per_key(t):
    return ibis.row_number().over(group_by=t.k, order_by=t.o) == 0


@pytest.mark.parametrize(
    "build",
    [
        lambda t: t.filter(first_per_key(t)),
        # Ibis filters on the plain predicate first, wherever it stands: the
        # windows number and compare only the rows it keeps.
        lambda t: t.filter(first_per_key(t), t.o > 1),
        lambda t: t.filter(t.o > 1, first_per_key(t)),
        # In one predicate, or in a later filter, it comes after the window.
        lambda t: t.filter(first_per_key(t) & (t.o > 1)),
        lambda t: t.filter(first_per_key(t)).filter(_.o > 1),
        lambda t: t.filter((t.v == t.v.max().over(group_by=t.k)) | (t.o == 1)),
        # A NULL predicate drops its row; the key is an expression.
        lambda t: t.filter(t.v > t.v.lag().over(order_by=(t.k.fill_null("z"), t.o))),
        lambda t: t.filter(ibis.rank().over(order_by=-t.o) < 3, t.k.notnull()),
        lambda t: t.filter(first_per_key(t), t.k.isin(t.filter(t.o == 3).k)),
    ],
)
def test_a_filter_on_a_window_function_keeps_ibis_rows(build):
    assert bag(frontend(build)) == bag(ibis_on_duckdb(build))


def test_a_plain_predicate_beside_a_window_changes_its_rows():
    """The two orders differ on `ROWS`, so the test above tells them apart."""
    beside = ibis_on_duckdb(lambda t: t.filter(first_per_key(t), t.o > 1))
    after = ibis_on_duckdb(lambda t: t.filter(first_per_key(t)).filter(_.o > 1))
    assert (len(beside), len(after)) == (3, 0)


@pytest.mark.parametrize(
    "build",
    [
        lambda t: t.k.topk(1),
        lambda t: t.k.topk(9),
        lambda t: t.k.topk(9, name="n"),
        lambda t: t.k.topk(1, by=t.v.sum().name("s")),
        lambda t: t.k.topk(9, by=t.v.cast("decimal(5, 2)").sum().name("s")),
        lambda t: t.filter(t.k.isin(t.k.topk(1).k)),
        lambda t: t.semi_join(t.k.topk(1), "k"),
    ],
)
def test_topk_gives_ibis_rows(build):
    assert bag(frontend(build)) == bag(ibis_on_duckdb(build))


def test_the_ties_of_topk_are_the_engines_choice():
    """`a` counts 3, `b` and NULL 2 each: which of the two is second is open."""
    t = ibis.table(ibis.memtable(ROWS).schema(), name="t")
    assert not sv.verify(t.k.topk(2)).deterministic


def test_topk_is_the_plan_of_its_sql():
    t = ibis.table(ibis.memtable(ROWS).schema(), name="t")
    named = t.group_by("k").aggregate(k_count=_.count()).order_by(ibis.desc("k_count")).limit(3)
    assert to_substrait_json(t.k.topk(3)) == to_substrait_json(named)
