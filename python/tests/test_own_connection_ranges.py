"""A transform called on a table of the caller's own Ibis connection holds it to the ranges that
the proof takes from its columns' types, as `Connection.put` does (#6890, ruling 686, amendment C).
"""

import ibis
import pytest

import sverify as sv
from sverify.errors import UnsupportedError

DATES, TIMES, DIGITS = "holds dates outside", "holds timestamps outside", "of more than 38 digits"


def table(value: str, id_: int = 1):
    con = ibis.duckdb.connect()
    con.raw_sql(f"CREATE TABLE t AS SELECT {id_}::BIGINT AS id, {value} AS x")
    return con.table("t")


@sv.transform(ensures=["id IS NULL OR id IS NOT NULL"])
def both(t):
    return t.select("id", "x")


OUTSIDE = [
    ("DATE '9999-12-31' + 1", f"^x {DATES} .*10000-01-01"),
    ("DATE '0001-01-01' - 1", f"^x {DATES}"),
    ("DATE 'infinity'", f"^x {DATES} .*infinity"),
    ("DATE '-infinity'", f"^x {DATES}"),
    ("TIMESTAMP '9999-12-31 23:59:59.999999' + INTERVAL 1 MICROSECOND", f"^x {TIMES}"),
    ("TIMESTAMP 'infinity'", f"^x {TIMES}"),
    ("'infinity'::TIMESTAMP_NS", f"^x {TIMES}"),
    (f"('{2**127 - 1}')::HUGEINT", f"^x holds integers {DIGITS}"),
    (f"('{-(2**127)}')::HUGEINT", f"^x holds integers {DIGITS}"),
    (f"('{10**38}')::HUGEINT", f"^x holds integers {DIGITS}"),
    ("[DATE '2024-01-01', DATE 'infinity']", rf"^x\[\] {DATES}"),
    (f"[1, ('{10**38}')::HUGEINT]", rf"^x\[\] holds integers {DIGITS}"),
]


@pytest.mark.parametrize(("value", "refusal"), OUTSIDE)
def test_a_value_outside_its_types_range_is_refused(value, refusal):
    with pytest.raises(UnsupportedError, match=refusal):
        both(table(value))


@pytest.mark.parametrize(
    "value",
    [
        "DATE '9999-12-31'",
        "DATE '0001-01-01'",
        "NULL::DATE",
        "TIMESTAMP '9999-12-31 23:59:59.999999'",
        "'2024-01-01'::TIMESTAMP_NS",
        "TIMESTAMPTZ '2024-01-01'",
        f"('{10**38 - 1}')::HUGEINT",
        f"('{1 - 10**38}')::HUGEINT",
        f"('{10**38 - 1}')::DECIMAL(38, 0)",
        "[DATE '2024-01-01', NULL]",
        "[]::DATE[]",
        "5",
    ],
)
def test_a_value_inside_returns_as_before(value):
    both(table(value))


def test_an_empty_table_returns():
    con = ibis.duckdb.connect()
    con.raw_sql("CREATE TABLE t (id BIGINT, x DATE)")
    both(con.table("t"))


def test_a_struct_is_checked_field_by_field():
    """Its fields have no form in a query of sverify's, so the check is called by itself."""
    from sverify.engine import check_values_there

    t = table("{'a': {'d': DATE 'infinity'}, 'n': 1}")
    with pytest.raises(UnsupportedError, match=rf"^x\.a\.d {DATES}"):
        check_values_there(t, ["x"])


def test_a_column_the_transform_does_not_use_is_not_scanned(monkeypatch):
    from sverify import contracts

    asked = []
    real = contracts.check_values_there
    monkeypatch.setattr(
        contracts, "check_values_there", lambda t, cols: (asked.append(list(cols)), real(t, cols))
    )

    @sv.transform(ensures=["id > 0"], requires=["id > 0"])
    def ids(t):
        return t.filter(t.id < 9).select("id")

    ids(table("DATE 'infinity'"))
    assert asked == [["id"]]


def test_a_column_only_requires_reads_is_checked():
    """`id = year(x)` holds in DuckDB with the year 10000, which the proof takes no date to have."""

    @sv.transform(requires=[ibis._.id == ibis._.x.year()], ensures=["id IS NULL OR id IS NOT NULL"])
    def year(t):
        return t.select("id")

    with pytest.raises(UnsupportedError, match=DATES):
        year(table("DATE '9999-12-31' + 1", 10000))
    year(table("DATE '2024-12-31'", 2024))


def test_a_filtered_table_and_one_read_in_the_body_are_checked():
    t = table("DATE 'infinity'")
    with pytest.raises(UnsupportedError, match=DATES):
        both(t.filter(t.id > 0))

    @sv.transform(ensures=["x IS NULL OR x <= DATE '9999-12-31'"])
    def closed():
        return t.select("x")

    with pytest.raises(UnsupportedError, match=DATES):
        closed()


def test_check_requires_false_skips_it():
    @sv.transform(check_requires=False, ensures=["id IS NULL OR id IS NOT NULL"])
    def unchecked(t):
        return t.select("id", "x")

    unchecked(table("DATE 'infinity'"))


def test_a_backend_that_cannot_run_the_check_refuses_by_name(monkeypatch):
    def fails(*_args, **_kwargs):
        raise RuntimeError("no such function")

    t = table("DATE '2024-01-01'")
    monkeypatch.setattr(type(ibis.get_backend(t)), "to_pyarrow", fails)
    with pytest.raises(UnsupportedError, match=r"could not check on duckdb that x \(date\) lies"):
        both(t)
