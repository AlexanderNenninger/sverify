"""The text of a decimal is the one Ibis's SQL gives on DuckDB (D74, #6774). Where that SQL
computes the number at another type than the plan (a sign, a mean, a constant without a type and
a finer bound of a clip), its text has other places, and the producer refuses it."""

from decimal import Decimal as D
from typing import Any

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify.engine import connect
from sverify.ibis_substrait import Unsupported, to_substrait
from sverify.testing import duckdb_ibis

T = ibis.table({"k": "int64", "d": "decimal(5, 2)", "e": "decimal(9, 4)"}, name="t")
ROWS = [(1, D("1.25"), D("0.5000")), (2, D("-3.10"), D("1.0000")), (3, D("0.00"), None)]
HALF_VALUE: Any = D("0.5")
HALF = ibis.literal(HALF_VALUE)
MESSAGE = 'computes at another type is not supported; cast the number to a decimal type .*"decimal'


def text(value):
    return T.select(v=value.cast("string"))


@pytest.mark.parametrize(
    "query",
    [
        text(T.d.sign()),
        text(T.d.sign() + 1),
        text(T.d.sign().max().over(group_by=T.k)),
        T.select(v=T.d.sign().try_cast("string")),
        T.select(v=T.d.sign().cast("string").length()),
        T.mutate(z=T.d.sign()).select(v=_.z.cast("string")),
        T.group_by("k").agg(z=T.d.sign().sum()).select(v=_.z.cast("string")),
        T.group_by("k").agg(z=T.d.sign().collect()).select(v=_.z[0].cast("string")),
        T.group_by("k").agg(z=T.d.sign().collect()).select(v=_.z.cast("array<string>")),
        T.group_by("k").agg(z=T.d.sign().collect()).select(v=_.z.map(lambda x: x.cast("string"))),
        T.group_by("k").agg(v=T.d.mean().cast("string")),
        text(T.d.mean().over(group_by=T.k)),
        text(HALF),
        text(T.d + HALF),
        text(T.d * HALF),
        text(T.d % HALF),
        text(T.d.fill_null(D("0.5"))),
        T.fill_null({"d": HALF_VALUE}).select(v=_.d.cast("string")),
        T.select("d").fill_null(HALF_VALUE).select(v=_.d.cast("string")),
        text(ibis.least(T.d, HALF)),
        text(T.d.clip(D("0.5"), None)),
        text(T.d.clip(None, T.e)),
    ],
)
def test_a_text_with_other_places_is_refused(query):
    with pytest.raises(Unsupported, match=MESSAGE):
        to_substrait(query)


def test_a_clip_that_the_plan_computes_as_a_double_keeps_its_text():
    """Ibis types it a decimal, and the plan and Ibis's SQL compute a double."""
    t = ibis.table({"d": "decimal(5, 2)", "f": "float64"}, name="t")
    to_substrait(t.select(v=(t.d + t.f).clip(0, 5).round(1).cast("string")))


def test_an_element_is_read_as_its_list_holds_it():
    for v in (T.d.sign().cast("decimal(6, 2)"), T.d.clip(0, 5), T.e + HALF):
        q = T.group_by("k").agg(z=v.collect(order_by=T.k))
        to_substrait(q.select(v=_.z[0].cast("string")))


@pytest.mark.backend("duckdb", "polars", "spark")
@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("rows", [[], ROWS, [(4, None, None)]], ids=["empty", "rows", "null"])
def test_the_other_texts_are_ibiss(engine, rows, target):
    """What the refusal leaves: a cast to a type of the user's, a constant with a type, one
    with fewer places than its column, and a constant that decides no type."""
    typed = ibis.literal(D("0.50"), type="decimal(3, 2)")
    q = T.filter(T.d > D("-9.5")).select(
        "k",
        a=T.d.sign().cast("decimal(4, 1)").cast("string"),
        b=(T.d + HALF).cast("decimal(9, 4)").cast("string"),
        c=T.e.clip(D("0.5"), D("5.5")).cast("string"),
        d=(T.e + HALF).cast("string"),
        e=ibis.least(T.d, typed).cast("string"),
        f=ibis.ifelse(T.d > HALF, T.d, T.d * 2).cast("string"),
        g=T.d.clip(0, 5).cast("string"),
    )
    zero: Any = {"d": 0}
    filled = T.fill_null(zero).select("k", h=_.d.cast("string"))
    q = q.join(filled, "k")
    con, duck = connect("duckdb" if engine == "spark" else engine), connect()
    for c in (con, duck):
        c.create("t", T.schema(), rows)
    got = sv.verify(q).run(con, target).to_pylist()
    want = duckdb_ibis(duck, q).to_pylist()
    assert sorted(got, key=lambda r: r["k"]) == sorted(want, key=lambda r: r["k"])
