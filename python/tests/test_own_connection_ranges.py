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


SQLITE = [
    ("'9999-12-31'", "'9999-12-31 23:59:59.999999'", None),
    ("'0001-01-01'", "'0001-01-01T00:00:00'", None),
    ("NULL", "NULL", None),
    ("'10000-01-01'", "NULL", "x holds dates outside"),
    ("'infinity'", "NULL", "x holds dates outside"),
    ("'0000-12-31'", "NULL", "x holds dates outside"),
    ("'-0044-03-15'", "NULL", "x holds dates outside"),
    ("NULL", "'10000-01-01 00:00:00'", "y holds timestamps outside"),
    ("NULL", "'0000-12-31 00:00:00'", "y holds timestamps outside"),
]


@pytest.mark.filterwarnings("ignore:The 'future.infer_string' option")
@pytest.mark.parametrize(("x", "y", "refusal"), SQLITE)
def test_sqlite_compares_dates_as_text(x, y, refusal):
    """There '10000-01-01' is below '9999-12-31', so the text's form decides."""
    con = ibis.sqlite.connect()
    con.raw_sql("CREATE TABLE t (x DATE, y TIMESTAMP)")
    con.raw_sql(f"INSERT INTO t VALUES ({x}, {y})")

    @sv.transform()
    def keep(t):
        return t.select("x", "y")

    if refusal is None:
        keep(con.table("t"))
    else:
        with pytest.raises(UnsupportedError, match=refusal):
            keep(con.table("t"))


def numbers():
    con = ibis.duckdb.connect()
    con.raw_sql("CREATE TABLE n AS SELECT 1::BIGINT AS id, 9223372036854775807::BIGINT AS x")
    return con.table("n")


@sv.transform()
def total(t):
    return t.group_by("id").aggregate(x=t.x.sum())


def test_an_assumed_sum_is_named_in_one_warning():
    """sverify runs nothing on the caller's connection, so nothing checks that the sum fits."""
    n = numbers()
    with pytest.warns(sv.errors.SverifyWarning) as seen:
        total(n)
    [w] = [w for w in seen if w.category is sv.errors.SverifyWarning]
    assert str(w.message).startswith("total: ")
    assert all(part in str(w.message) for part in ("sum(x)", "on duckdb", "a row cap"))
    assert w.filename == __file__


@pytest.mark.filterwarnings("error::sverify.errors.SverifyWarning")
def test_no_warning_where_the_sum_is_proved_or_sverify_runs_it():
    @sv.transform(requires=["x BETWEEN 0 AND 9", sv.max_rows(9)])
    def bounded(t):
        return t.group_by("id").aggregate(x=t.x.sum())

    n = numbers()
    bounded(n.filter(n.x < 5))
    con = sv.connect("duckdb")
    con.put("n", n.to_pyarrow())
    total(con.table("n"))
    total(ibis.table({"id": "int64", "x": "int64"}, name="n"))


PAST = 9223372036854775807


def wide():
    con = ibis.duckdb.connect()
    con.raw_sql(
        f"CREATE TABLE w AS SELECT 1::BIGINT AS id, {PAST}::BIGINT AS x, 7::INT AS i,"
        f" 6{'0' * 37}::HUGEINT AS h, DATE '9999-12-31' AS d FROM range(2)"
    )
    return con.table("w")


def priced():
    con = ibis.duckdb.connect()
    con.raw_sql(
        "CREATE TABLE p AS SELECT range AS id, 1.01::DECIMAL(8, 2) AS m, DATE '2024-01-05' AS d,"
        " TIMESTAMP '2024-01-05 10:00:00' AS t, 'a' AS name FROM range(3)"
    )
    return con.table("p")


@sv.transform(ensures=[f"s IS NULL OR s <= {PAST}"])
def capped(t):
    return t.select("s")


@sv.transform()
def summed(t):
    return t.group_by("id").aggregate(s=t.x.sum())


@pytest.mark.filterwarnings("ignore::sverify.errors.SverifyWarning")
@pytest.mark.parametrize("through", ["an argument", "a transform"])
def test_a_computed_sum_past_its_type_is_refused(through):
    """#6898: DuckDB computes the SUM as a HUGEINT, and the proof takes 64 bits from its type."""
    w = wide()
    arg = summed(w) if through == "a transform" else w.group_by("id").aggregate(s=w.x.sum())
    with pytest.raises(UnsupportedError, match="s is computed .* int64 .*18446744073709551614"):
        capped(arg)


def test_a_condition_on_the_transforms_own_sum_is_not_proved():
    @sv.transform(ensures=[f"s IS NULL OR s <= {PAST}"])
    def own(t):
        return t.group_by("id").aggregate(s=t.x.sum())

    with pytest.raises(sv.errors.VerificationError):
        own(wide())


@sv.transform()
def only_s(t):
    return t.select("s")


def test_a_computed_decimal_past_its_digits_is_refused():
    w = wide()
    with pytest.raises(UnsupportedError, match=r"s is computed .*decimal\(38, 0\).*1\.2e\+38"):
        only_s(w.group_by("id").aggregate(s=w.h.sum()))


def test_a_computed_date_past_9999_is_refused():
    w = wide()
    with pytest.raises(sv.errors.SverifyError, match="9999-12-31"):
        only_s(w.mutate(s=w.d + ibis.interval(days=1)))


def test_a_computed_argument_inside_its_types_runs():
    w = wide()
    groups = w.group_by("id")
    only_s(groups.aggregate(s=w.i.sum(), unused=w.h.sum()))
    only_s(groups.aggregate(s=w.i.collect()))
    only_s(w.mutate(s=w.i * 2))


def test_a_value_of_another_type_than_the_proofs_is_refused():
    """Ibis types these as the proof reads them, and DuckDB computes another type."""
    w = priced()
    double = r"decimal\(12, 6\) in the proof, and duckdb computes it as DOUBLE.*float64"
    with pytest.raises(UnsupportedError, match=double):
        only_s(w.aggregate(s=w.m.mean()))
    only_s(w.aggregate(s=w.m.cast("float64").mean()))
    stamp = 'date in the proof, and duckdb computes it as TIMESTAMP.*cast."date"'
    for day in (w.d + ibis.interval(days=1), w.d.truncate("M")):
        with pytest.raises(UnsupportedError, match=stamp):
            only_s(w.mutate(s=day))
        only_s(w.mutate(s=day.cast("timestamp").cast("date")))


def test_common_computed_columns_run():
    w = priced()
    for s in (
        w.m * w.m,
        w.m + w.m,
        w.m / 2,
        w.id // 2,
        w.id > 1,
        w.d.year(),
        w.t.truncate("D"),
        w.name.upper(),
        w.name.length(),
        ibis.cases((w.id > 1, 1), else_=0),
        ibis.row_number(),
        ibis.null("int64"),
    ):
        only_s(w.mutate(s=s))
    for s in (w.id.mean(), w.m.sum(), w.count(), w.name.collect(), w.d.max()):
        only_s(w.group_by("id").aggregate(s=s))


@pytest.mark.parametrize(
    ("value", "kind", "found"),
    [
        ("1.255::DECIMAL(9, 3)", "decimal(9, 2)", "none of that type"),
        ("1.250::DECIMAL(9, 3)", "decimal(9, 2)", None),
        ("-0.001::DECIMAL(9, 3)", "decimal(9, 2)", "none of that type"),
        ("5::BIGINT", "decimal(9, 2)", None),
        ("5.0::DECIMAL(9, 1)", "int64", r"computes it as DECIMAL\(9,1\)"),
        ("5::DECIMAL(9, 0)", "int64", None),
        ("300::BIGINT", "int8", "none of that type"),
        ("1.5::DOUBLE", "float32", "computes it as DOUBLE"),
        ("1.5::FLOAT", "float64", None),
        ("1", "boolean", "computes it as INTEGER"),
        ("TIMESTAMPTZ '2024-01-01'", "timestamp", "WITH TIME ZONE"),
        ("[1.5::DOUBLE]", "array<decimal(9, 2)>", r"x\[\] .*DOUBLE"),
        ("{'a': 1.5::DOUBLE}", "struct<a: decimal(9, 2)>", r"x\.a .*DOUBLE"),
        ("NULL::DOUBLE", "decimal(9, 2)", None),
    ],
)
def test_a_computed_value_is_one_of_the_proofs_type(value, kind, found):
    t = table(value)
    types = {"x": ibis.dtype(kind)}
    if found is None:
        sv.engine.check_values_there(t, ["x"], types)
    else:
        with pytest.raises(UnsupportedError, match=found):
            sv.engine.check_values_there(t, ["x"], types)


def test_sqlites_dates_are_text_and_its_decimals_doubles():
    con = ibis.sqlite.connect()
    con.raw_sql("CREATE TABLE w (id BIGINT, m DECIMAL(8, 2), d DATE, b BOOLEAN)")
    con.raw_sql("INSERT INTO w VALUES (1, 1.25, '2024-01-01', 1), (NULL, NULL, NULL, NULL)")
    w = con.table("w")
    only_s(w.aggregate(s=w.d.max()))
    only_s(w.mutate(s=~w.b))
    only_s(w.aggregate(s=w.id.sum()))
    with pytest.raises(UnsupportedError, match="sqlite computes it as real"):
        only_s(w.aggregate(s=w.m.sum()))


def test_a_backend_that_does_not_tell_its_types_refuses_a_computed_decimal():
    pl = pytest.importorskip("polars")
    con = ibis.polars.connect({"w": pl.DataFrame({"id": [1, 2]})})
    w = con.table("w")
    only_s(w.aggregate(s=w.id.sum()))
    with pytest.raises(UnsupportedError, match="can't see which type polars computes it in"):
        only_s(w.mutate(s=w.id.cast("decimal(9, 2)")))


def test_check_requires_false_skips_a_computed_argument():
    @sv.transform(check_requires=False)
    def keep(t):
        return t.select("s")

    w = wide()
    keep(w.group_by("id").aggregate(s=w.x.sum()))


def test_a_stored_bigint_is_not_counted(monkeypatch):
    """The engine's type holds it, also under a filter."""
    asked = []
    real = sv.engine.check_values_there

    def spy(table, columns, computed=None):
        asked.append(computed)
        real(table, columns, computed)

    monkeypatch.setattr("sverify.contracts.check_values_there", spy)

    @sv.transform()
    def keep(t):
        return t.select("id", "x")

    w = wide()
    keep(w)
    keep(w.filter(w.i > 1))
    assert asked and all(c is None for c in asked)
