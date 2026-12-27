"""`semantics="polars"` refuses what Polars's profile can't state yet (ruling 626, A2):
`string_agg` over no values is an empty string in Polars's own `str.join`, NULL in the
portable semantics (#6273). A run on Polars under the portable semantics is unchanged."""

from __future__ import annotations

import ibis
import pyarrow as pa
import pytest

import sverify as sv
import sverify_polars
from sverify.engines import UnsupportedError

SCHEMA = ibis.schema({"k": "string", "i": "int64"})

CALLS = {
    "global": lambda t: t.aggregate(a=t.k.group_concat(",")),
    "grouped": lambda t: t.group_by("i").aggregate(a=t.k.group_concat(",")),
    "ordered": lambda t: t.aggregate(a=t.k.group_concat(",", order_by=t.i)),
    "window": lambda t: t.select("i", a=t.k.group_concat(",").over(group_by="i")),
    "is null": lambda t: t.aggregate(a=t.k.group_concat(",")).select(b=lambda x: x.a.isnull()),
}

WAYS = {
    "verify": lambda f, t: sv.verify(f(t), semantics="polars"),
    "transform": lambda f, t: sv.transform(semantics="polars")(f)(t),
}


def _table():
    return ibis.table(SCHEMA, name="t")


def test_each_function_the_profile_refuses_is_tested():
    assert set(sverify_polars.UNSTATED) == {"string_agg"}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("call", CALLS)
def test_string_agg_is_refused_under_the_polars_semantics(call, way):
    with pytest.raises(UnsupportedError) as e:
        WAYS[way](CALLS[call], _table())
    assert sverify_polars.UNSTATED["string_agg"] in str(e.value), e.value


def test_the_refusal_names_the_difference():
    why = sverify_polars.UNSTATED["string_agg"]
    for words in ("string_agg", "over no values", "an empty string", "gives NULL", "'portable'"):
        assert words in why, why


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
def test_string_agg_is_still_proved_under_the_other_semantics(semantics):
    r = sv.verify(CALLS["is null"](_table()), semantics=semantics)
    assert r.verdict == sv.Verdict.PROVED, r


def test_a_run_on_polars_under_the_portable_semantics_gives_null():
    con = sv.connect("polars")
    con.put("t", pa.table({"k": pa.array([None, None], pa.string()), "i": [1, 2]}))
    t = con.table("t")
    report = sv.verify(t.aggregate(a=t.k.group_concat(",")))
    assert report.run(con, engine="polars").column("a").to_pylist() == [None]
