"""Values that meet in one column or one list have one type, or the plan is refused as it is read
(#5715, ruling 564). A front end states the cast; the checker accepted a `CASE` or a `UNION` whose
decimals differ in scale, and what was computed from it lost decimal places, in a proved plan."""

import json
from decimal import Decimal

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.errors import UnsupportedError
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import written_plan

TABLE = pa.table(
    {
        "i": pa.array([1, 2], pa.int64()),
        "a": pa.array([Decimal("1.11"), Decimal("9.58")], pa.decimal128(9, 2)),
        "r": pa.array([Decimal("3.502"), Decimal("1.000")], pa.decimal128(12, 3)),
    }
)
T = ibis.table(TABLE.schema, name="t")
TYPES = {
    "decimal(9, 2)": {"decimal": {"precision": 9, "scale": 2}},
    "decimal(12, 3)": {"decimal": {"precision": 12, "scale": 3}},
    "int64": {"i64": {}},
    "float64": {"fp64": {}},
    "string": {"string": {}},
    "date": {"date": {}},
    "timestamp(6)": {"precisionTimestamp": {"precision": 6}},
    "array<int64>": {"list": {"type": {"i64": {"nullability": "NULLABILITY_NULLABLE"}}}},
    "array<float64>": {"list": {"type": {"fp64": {"nullability": "NULLABILITY_NULLABLE"}}}},
}

#: Two columns `x` and `y` of one type that meet.
MEET = {
    "CASE": lambda t, u: t.join(u, "k").select(c=ibis.ifelse(ibis._.k == 1, t.x, u.y)),
    "UNION ALL": lambda t, u: t.select(c=t.x).union(u.select(c=u.y)),
    "UNION": lambda t, u: t.select(c=t.x).union(u.select(c=u.y), distinct=True),
    "coalesce": lambda t, u: t.join(u, "k").select(c=ibis.coalesce(t.x, u.y)),
    "greatest": lambda t, u: t.join(u, "k").select(c=ibis.greatest(t.x, u.y)),
    "least": lambda t, u: t.join(u, "k").select(c=ibis.least(t.x, u.y)),
}
LISTS = {"list_concat": lambda t, u: t.join(u, "k").select(c=t.x + u.y)}


def mixed(form, x, y):
    """The plan of `form` over an `x` column and a `y` one, as a front end that casts nothing
    writes it: made over two `x`s, then the second table's column declared a `y`."""
    t = ibis.table({"k": "int64", "x": x}, name="t")
    u = ibis.table({"k": "int64", "y": x}, name="u")
    plan = json.loads(to_substrait_json((MEET | LISTS)[form](t, u)))

    def declare(node):
        if isinstance(node, dict):
            if node.get("namedTable") == {"names": ["u"]}:
                nullable = {"nullability": "NULLABILITY_NULLABLE"}
                ((kind, of),) = TYPES[y].items()
                node["baseSchema"]["struct"]["types"][1] = {kind: of | nullable}
            node = list(node.values())
        if isinstance(node, list):
            for value in node:
                declare(value)

    declare(plan)
    return json.dumps(plan)


@pytest.mark.parametrize("form", MEET)
@pytest.mark.parametrize(
    ("x", "y"),
    [
        ("decimal(9, 2)", "decimal(12, 3)"),
        ("decimal(9, 2)", "int64"),
        ("float64", "int64"),
        ("string", "float64"),
        ("date", "timestamp(6)"),
    ],
)
def test_a_mix_is_refused(form, x, y):
    written_plan(mixed(form, x, x))
    with pytest.raises(UnsupportedError):
        written_plan(mixed(form, x, y))


@pytest.mark.parametrize("form", ["UNION ALL", "CASE", "list_concat"])
def test_lists_meet_by_their_elements(form):
    written_plan(mixed(form, "array<int64>", "array<int64>"))
    with pytest.raises(UnsupportedError, match="a list of"):
        written_plan(mixed(form, "array<int64>", "array<float64>"))


@pytest.mark.parametrize("form", ["CASE", "UNION ALL"])
def test_the_message_names_both_types_and_the_cast(form):
    with pytest.raises(UnsupportedError) as refused:
        written_plan(mixed(form, "decimal(9, 2)", "decimal(12, 3)"))
    message = str(refused.value)
    assert "DECIMAL(9, 2)" in message
    assert "DECIMAL(12, 3)" in message
    assert "cast each to DECIMAL(12, 3)" in message


# Ibis types the remainder of a product with three decimal places, where it has five.
REST = (T.a * T.r) % 5
CAST = REST.cast("decimal(14, 5)")
SUMS = {
    "ifelse": T.agg(s=ibis.ifelse(T.i > 1, T.a.cast("decimal(14, 5)"), CAST).sum()),
    "cases": T.agg(
        s=ibis.cases(
            (T.i > 5, T.a.cast(CAST.type())), (T.i > 1, T.r.cast(CAST.type())), else_=CAST
        ).sum()
    ),
    "union": T.select(x=T.r.cast(CAST.type())).union(T.select(x=CAST)).agg(s=ibis._.x.sum()),
}
RIGHT = {"ifelse": "13.46722", "cases": "4.88722", "union": "12.96922"}


@pytest.mark.polars_uninspectable
@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("form", SUMS)
def test_the_cast_that_the_message_names_gives_the_right_sum(form, engine):
    con = sv.connect()
    con.put("t", TABLE)
    [row] = sv.verify(SUMS[form]).run(con, engine).to_pylist()
    assert row["s"] == Decimal(RIGHT[form])
