"""A transform called on a table of the caller's own Ibis connection holds it to the ranges that
the proof takes from its columns' types, as `Connection.put` does (#6890, ruling 686, amendment C).
"""

import ibis
import pytest

import sverify as sv
from sverify.errors import SverifyWarning, UnsupportedError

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
    ("'2024-02-29'", "'2024-02-29 23:59'", None),
    ("'2024-02-29'", "'2024-02-29'", None),
    # SQLite's `month` of the first is NULL, and its `hour` of `24:00:00` is 24.
    ("'2024-13-45'", "NULL", "x holds dates outside"),
    ("'2023-02-30'", "NULL", "x holds dates outside"),
    ("'2024-00-10'", "NULL", "x holds dates outside"),
    ("'2024-01-01' || char(10)", "NULL", "x holds dates outside"),
    ("NULL", "'2024-01-01 12:00:00' || char(10)", "y holds timestamps outside"),
    ("NULL", "'2024-01-01 25:61:61'", "y holds timestamps outside"),
    ("NULL", "'2024-01-01 24:00:00'", "y holds timestamps outside"),
    ("NULL", "'2024-01-01 23:59:60'", "y holds timestamps outside"),
    ("NULL", "'2023-02-30 10:00:00'", "y holds timestamps outside"),
    ("NULL", "'2024-13-45'", "y holds timestamps outside"),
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


STORED = [
    ("SMALLINT", "32767", None),
    ("SMALLINT", "99999", "s has the type int16 and holds 1 values outside it, e.g. 99999"),
    ("SMALLINT", "-32769", "holds 1 values outside"),
    ("SMALLINT", "1.5", "holds values that SQLite keeps as real"),
    ("SMALLINT", "'abc'", "holds values that SQLite keeps as text"),
    ("BIGINT", "9223372036854775807", None),
    ("BIGINT", "9223372036854775808", "keeps as real"),
    ("DECIMAL(4, 2)", "99.99", None),
    ("DECIMAL(4, 2)", "-0.07", None),
    ("DECIMAL(4, 2)", "5", None),
    ("DECIMAL(4, 2)", "100", "outside it, e.g. 100"),
    ("DECIMAL(4, 2)", "123456.789", "outside it, e.g. 123456.789"),
    ("DECIMAL(4, 2)", "0.001", "outside it, e.g. 0.001"),
    ("DECIMAL(4, 2)", "0.00001", "outside"),
    ("DECIMAL(4, 2)", "9e999", "outside"),
    ("DECIMAL(4, 2)", "'abc'", "keeps as text"),
    ("DECIMAL(38, 0)", "99999999999999999999999999999999999", None),
    ("DECIMAL(38, 0)", "1e38", "outside"),
    ("DECIMAL(38, 0)", "1.5", "outside"),
    ("DOUBLE", "1e300", None),
    ("DOUBLE", "'abc'", "keeps as text"),
    ("VARCHAR", "'abc'", None),
    ("VARCHAR", "x'00ff'", "keeps as blob"),
    ("BOOLEAN", "1", None),
    ("BOOLEAN", "0", None),
    ("BOOLEAN", "2", "s has the type boolean and holds 1 values outside it, e.g. 2"),
    ("BOOLEAN", "7", "outside it, e.g. 7"),
    ("BOOLEAN", "-1", "outside it, e.g. -1"),
    ("BOOLEAN", "0.5", "keeps as real"),
    ("BOOLEAN", "'yes'", "keeps as text"),
    ("DATE", "'2024-01-01'", None),
    ("DATE", "19723", "keeps as integer"),
]


@pytest.mark.parametrize(("type_", "value", "refusal"), STORED)
def test_sqlite_holds_no_column_to_its_type(type_, value, refusal):
    """`s <= 32767` was proved of a SMALLINT, and the result held 99999."""
    con = ibis.sqlite.connect()
    con.raw_sql(f"CREATE TABLE t (id INTEGER, s {type_}, unused SMALLINT)")
    con.raw_sql(f"INSERT INTO t VALUES (1, {value}, 99999), (2, NULL, NULL)")

    @sv.transform()
    def keep(t):
        return t.select("id", "s")

    if refusal is None:
        keep(con.table("t"))
        return
    with pytest.raises(UnsupportedError, match=refusal):
        keep(con.table("t"))
    # The table under a query is held to its types too.
    with pytest.raises(UnsupportedError, match=refusal):
        keep(con.table("t").filter(ibis._.id > 0))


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
        ("TIMESTAMPTZ '2024-01-01'", "timestamp('UTC')", None),
        ("TIMESTAMP '2024-01-01'", "timestamp('UTC')", "computes it as TIMESTAMP"),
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


def in_memory(rows=2):
    return ibis.memtable({"id": [1] * rows, "x": [9223372036854775807] * rows})


def test_a_sum_over_an_in_memory_table_is_counted():
    """Ibis runs an `ibis.memtable` on its default backend, or that of a table beside it."""
    summed = ibis._.x.sum()
    con = ibis.duckdb.connect()
    con.raw_sql("CREATE TABLE t AS SELECT 1::BIGINT AS id")
    for m in (in_memory(), con.table("t").join(in_memory(), "id")):
        with pytest.raises(UnsupportedError, match="e.g. 18446744073709551614"):
            only_s(m.group_by("id").aggregate(s=summed))
    alone = only_s(in_memory(1).group_by("id").aggregate(s=summed))
    assert alone.execute()["s"].tolist() == [9223372036854775807]


def test_a_sum_over_an_in_memory_table_warns_of_its_assumption():
    with pytest.warns(SverifyWarning, match="SUM"):
        total(in_memory(1))


def test_an_in_memory_table_beside_sverifys_own_is_left_to_its_run():
    con = sv.connect()
    con.put("t", ibis.memtable({"id": [1]}).to_pyarrow())
    joined = con.table("t").join(in_memory(), "id")
    assert sv.contracts._callers_tables(joined) == []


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


def polars_table():
    pl = pytest.importorskip("polars")
    frame = pl.DataFrame({"i": [1, 2, 4], "s": ["a", "b", "c"], "b": [True, False, True]})
    columns = {
        "m": pl.Series(["1.01", "2.02", "2.00"]).str.to_decimal(scale=2).cast(pl.Decimal(8, 2)),
        "f": pl.Series([1.5, 2.5, 3.5], dtype=pl.Float32),
        "d": pl.Series(["2024-01-05"] * 3).str.to_date(),
        "t": pl.Series(["2024-01-05 10:00:00"] * 3).str.to_datetime(),
    }
    return ibis.polars.connect({"w": frame.with_columns(**columns)}).table("w")


POLARS = {
    "the sum of integers": (lambda w: w.i.sum(), None),
    "the sum of decimals": (lambda w: w.m.sum(), None),
    "the mean of integers": (lambda w: w.i.mean(), None),
    "the mean of decimals": (lambda w: w.m.mean(), "float64"),
    "the sum of floats": (lambda w: w.f.sum(), None),
    "the mean of floats": (lambda w: w.f.mean(), None),
    "the last date": (lambda w: w.d.max(), None),
    "the last timestamp": (lambda w: w.t.max(), None),
    "a count": (lambda w: w.count(), None),
    "the last text": (lambda w: w.s.max(), None),
    "any": (lambda w: w.b.any(), None),
    "the sum of booleans": (lambda w: w.b.sum(), None),
    "a product of decimals": (lambda w: (w.m * w.m).max(), None),
    "a quotient of decimals": (lambda w: (w.m / w.m).max(), "decimal"),
    "a product of integers": (lambda w: (w.i * w.i).max(), None),
    "a whole quotient": (lambda w: (w.i // 2).max(), None),
    "a rounded decimal": (lambda w: w.m.round(1).max(), None),
    "a year": (lambda w: w.d.year().max(), None),
    "a day of a timestamp": (lambda w: w.t.truncate("D").max(), None),
    "the date of a timestamp": (lambda w: w.t.date().max(), None),
    "a date plus a day": (lambda w: (w.d + ibis.interval(days=1)).max(), None),
    "a list": (lambda w: w.i.collect(), None),
    "a float twice": (lambda w: (w.f * 2).max(), None),
    "a size": (lambda w: w.m.abs().max(), None),
    "a ceiling": (lambda w: w.m.ceil().max(), None),
    "a length": (lambda w: w.s.length().max(), None),
}


@pytest.mark.parametrize("form", POLARS)
def test_polars_schema_gives_the_kind_of_a_computed_column(form):
    """Polars's own schema of the query, which `to_polars` hides: Ibis casts its result."""
    value, theirs = POLARS[form]
    w = polars_table()
    query = w.aggregate(s=value(w))
    types = dict(query.schema().items())
    if theirs is None:
        sv.engine.check_values_there(query, ["s"], types)
    else:
        with pytest.raises(UnsupportedError, match=f"and polars computes it as {theirs}"):
            sv.engine.check_values_there(query, ["s"], types)


def test_a_stored_timestamp_of_polars_is_counted_by_its_year():
    pl = pytest.importorskip("polars")
    past = 253402300800000000  # 10000-01-01, in microseconds
    first = -62135596800000000  # 0001-01-01
    for stamp, inside in ((past - 1, True), (past, False), (first, True), (first - 1, False)):
        frame = pl.DataFrame({"id": [1], "x": pl.Series([stamp]).cast(pl.Datetime("us"))})
        t = ibis.polars.connect({"t": frame}).table("t")
        if inside:
            both(t)
        else:
            with pytest.raises(UnsupportedError, match=f"^x {TIMES}"):
                both(t)


def test_a_backend_that_cannot_state_its_types_refuses_a_computed_column(monkeypatch):
    monkeypatch.setattr("sverify.engine._decimals_name", lambda backend: None)
    w = priced()
    for s in (w.id.sum(), w.m.sum(), w.name.upper().max(), w.id.collect()):
        with pytest.raises(UnsupportedError, match="duckdb can't state which type it computes"):
            only_s(w.aggregate(s=s))
    only_s(w.select(s="id"))  # passed on from the table
    only_s(w.aggregate(s=w.name.max()))  # one of the table's values
    only_s(w.mutate(s=w.id, unused=w.id + 1))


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
