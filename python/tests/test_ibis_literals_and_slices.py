"""Ibis values that read differently on DuckDB than the producer wrote them
(#4352): a float constant's written form, `substr` and slice bounds, and the
array and join forms the producer now refuses. Each case asserts Ibis on DuckDB,
at the versions `uv.lock` pins, beside the frontend's value or refusal."""

import decimal

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.plan_json import ProducerUnsupported

pytestmark = pytest.mark.backend("duckdb")


def ibis_on_duckdb(build, **tables: pa.Table) -> list[dict]:
    t = {k: ibis.memtable(v) for k, v in tables.items()}
    return ibis.duckdb.connect().execute(build(**t)).to_dict("records")


def frontend(build, **tables: pa.Table) -> list[dict]:
    con = sv.connect()
    for k, v in tables.items():
        con.put(k, v)
    report = sv.verify(build(**{k: con.table(k) for k in tables}), on_inferred="ignore")
    return report.run(con, "duckdb", unverified=True).to_pylist()


def both(build, **tables: pa.Table) -> list[dict]:
    theirs, ours = ibis_on_duckdb(build, **tables), frontend(build, **tables)
    assert ours == theirs
    return ours


def test_an_integer_compared_with_a_fixed_point_float_is_exact():
    """M16: DuckDB reads `9007199254740992.0` as a DECIMAL, so `2**53 + 1` is
    not equal to it; written `1e+16`, it is a DOUBLE."""
    i = pa.table({"i": pa.array([2**53 + 1, 5], pa.int64())})

    def build(t):
        big = 9007199254740992.0
        return t.select(
            eq=t.i == big, ge=t.i >= big, between=t.i.between(big, big), isin=t.i.isin([big]),
            exp=t.i == 1e16, small=t.i < 5.5, case=t.i.cases((big, 1), else_=0),
        )  # fmt: skip

    assert both(build, t=i)[0] == {
        "eq": False, "ge": True, "between": False, "isin": False, "exp": False, "small": False,
        "case": 0,
    }  # fmt: skip


def test_a_decimal_compared_with_an_exponent_float_compares_doubles():
    """M17: `1e-05` is a DOUBLE in DuckDB's SQL, and the decimal is cast to it."""
    d = pa.table(
        {"d": pa.array([decimal.Decimal("0.0000100000000000000001")], pa.decimal128(30, 22))}
    )

    def build(t):
        return t.select(gt=t.d > 1e-5, ne=t.d != 1e-5, isin=t.d.isin([1e-5]))

    assert both(build, t=d) == [{"gt": False, "ne": False, "isin": True}]


def test_a_decimal_times_an_exponent_float_is_reported_as_a_double():
    """M17: `d * 1e-5` is computed as a double, and the report's output says so."""
    t = ibis.table({"d": "decimal(5,2)"}, name="t")
    assert sv.verify(t.select(x=t.d * 1e-5)).output["x"].is_float64()


def test_a_start_below_the_string_counts_from_the_end_again():
    """M31: Ibis adds the length to a negative start, and DuckDB's `substring`
    counts a start still below 1 from the end."""
    s = pa.table({"s": ["hello", "hi"]})

    def build(t):
        return t.select(a=t.s.substr(-10, 3), b=t.s.substr(-7, 4), c=t.s.substr(-6, 3))

    assert both(build, t=s) == [{"a": "ell", "b": "o", "c": "he"}, {"a": "", "b": "hi", "c": "hi"}]


def test_a_null_slice_bound_is_omitted_and_a_column_start_is_refused():
    """M32, M49: Ibis's DuckDB SQL reads a NULL bound as omitted; a start from
    a column, which may be NULL, is refused."""
    s = pa.table({"s": ["hello"], "n": pa.array([None], pa.int64())})

    def build(t):
        null = ibis.null("int64")
        return t.select(a=t.s[1:null], b=t.s[null:2])

    assert both(build, t=s) == [{"a": "ello", "b": "he"}]
    assert ibis_on_duckdb(lambda t: t.select(a=t.s[t.n :]), t=s) == [{"a": "hello"}]
    t = ibis.table({"s": "string", "n": "int64"}, name="t")
    with pytest.raises(ProducerUnsupported, match="slice whose start comes from a column"):
        sv.verify(t.select(a=t.s[t.n :]))


@pytest.mark.parametrize(
    ("build", "match"),
    [
        # M22: DuckDB's `list_contains` of NULL is NULL for a non-empty array.
        (lambda t, u: t.select(x=t.a.contains(None)), r"contains\(NULL\)"),
        # M29: the model's array cast keeps 300 in an int8 element.
        (lambda t, u: t.select(x=t.a.cast("array<int8>")), "array to int8 elements"),
        # M30: `how="cross"` keeps its predicates, and Ibis's SQL fails on them.
        (lambda t, u: t.join(u, t.k == u.j, how="cross"), "cross join with predicates"),
    ],
)
def test_forms_that_differ_from_ibis_on_duckdb_are_refused(build, match):
    t = ibis.table({"a": "array<int64>", "k": "int64"}, name="t")
    u = ibis.table({"j": "int64"}, name="u")
    with pytest.raises(ProducerUnsupported, match=match):
        sv.verify(build(t, u))
