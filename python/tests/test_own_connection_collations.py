"""A proof compares text by its code points. On the caller's own Ibis connection a column or a
setting can have a collation that ignores case or accents, so such a column is refused (#6984)."""

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify.engine import check_collations
from sverify.errors import UnsupportedError

COLUMN = "compares y by a collation"
SESSION = "compares text by a collation on this connection"


def duckdb(collation="", *setup):
    con = ibis.duckdb.connect()
    for sql in setup:
        con.raw_sql(sql)
    con.raw_sql(f"CREATE TABLE t (y TEXT {collation}, z TEXT, n INTEGER)")
    return filled(con)


def sqlite(collation=""):
    con = ibis.sqlite.connect()
    con.raw_sql(f"CREATE TABLE t (y TEXT {collation}, z TEXT, n INTEGER)")
    return filled(con)


def filled(con):
    con.raw_sql(
        "INSERT INTO t VALUES ('A', 'A', 1), ('ä', 'ä', 2), ('a  ', 'a  ', 3), ('a', 'a', 4)"
    )
    con.raw_sql("CREATE VIEW v AS SELECT * FROM t")
    return con


@sv.transform(ensures=[lambda t: t.y == "a"])
def is_a(t):
    return t.filter(t.y == "a").select("y")


COLLATED = {
    "duckdb-nocase": lambda: duckdb("COLLATE NOCASE"),
    "duckdb-noaccent": lambda: duckdb("COLLATE NOACCENT"),
    "duckdb-both": lambda: duckdb("COLLATE NOCASE.NOACCENT"),
    "duckdb-nfc": lambda: duckdb("COLLATE NFC"),
    "sqlite-nocase": lambda: sqlite("COLLATE NOCASE"),
    "sqlite-rtrim": lambda: sqlite("COLLATE RTRIM"),
}


@pytest.mark.parametrize("name", ["t", "v"])
@pytest.mark.parametrize("make", COLLATED)
def test_a_collated_column_is_refused(make, name):
    """All but `NFC` were proved, and returned `A`, `ä` or `a` with spaces beside `a`."""
    con = COLLATED[make]()
    with pytest.raises(UnsupportedError, match=COLUMN):
        is_a(con.table(name))
    # Under a query too: DuckDB's has the column's collation.
    with pytest.raises(UnsupportedError, match="by a collation"):
        is_a(con.table(name).filter(_.n > 0))


def test_duckdbs_language_collations_are_refused():
    con = ibis.duckdb.connect()
    try:
        con.raw_sql("LOAD icu")
        con.raw_sql("CREATE TABLE t (y TEXT COLLATE de)")
    except Exception as e:  # noqa: BLE001 - the extension may be missing
        pytest.skip(str(e))
    with pytest.raises(UnsupportedError, match=COLUMN):
        is_a(con.table("t"))


def test_duckdb_computes_with_the_collation():
    """`upper(y)` has that of `y`."""
    t = duckdb("COLLATE NOACCENT").table("t")
    with pytest.raises(UnsupportedError, match=COLUMN):
        is_a(t.select(y=t.y.lower()))


@pytest.mark.parametrize(
    "rows", ["DELETE FROM t", "UPDATE t SET y = NULL", "DELETE FROM t WHERE n < 4"]
)
def test_the_collation_decides_and_not_the_rows(rows):
    con = duckdb("COLLATE NOCASE")
    con.raw_sql(rows)
    with pytest.raises(UnsupportedError, match=COLUMN):
        is_a(con.table("t"))


def test_duckdbs_default_collation_is_refused():
    con = duckdb("", "SET default_collation = 'nocase'")
    with pytest.raises(UnsupportedError, match=SESSION):
        is_a(con.table("t"))
    con.raw_sql("RESET default_collation")
    assert is_a(con.table("t")).execute()["y"].tolist() == ["a"]


def test_text_that_the_body_computes_has_the_default_collation():
    @sv.transform()
    def texts(t):
        return t.select(s=t.n.cast("string"))

    with pytest.raises(UnsupportedError, match=SESSION):
        texts(duckdb("", "SET default_collation = 'nocase'").table("t"))


def test_check_requires_false_does_not_skip_it():
    """It is about how the engine compares, and not about the data."""
    unchecked = sv.transform(ensures=[lambda t: t.y == "a"], check_requires=False)(
        lambda t: t.filter(t.y == "a").select("y")
    )
    with pytest.raises(UnsupportedError, match=COLUMN):
        unchecked(duckdb("COLLATE NOCASE").table("t"))


def test_a_precondition_on_such_a_column_is_refused():
    """Its check ran on the connection, and passed `A` as `a`."""

    @sv.transform(requires=[lambda t: t.y == "a"], ensures=[lambda t: t.y == "a"])
    def keep(t):
        return t.select("y")

    con = duckdb("COLLATE NOCASE")
    con.raw_sql("DELETE FROM t WHERE n <> 1")
    with pytest.raises(UnsupportedError, match=COLUMN):
        keep(con.table("t"))


@pytest.mark.parametrize("make", [duckdb, sqlite])
def test_binary_text_runs_as_before(make):
    for collation in ("", 'COLLATE "binary"'):
        con = make(collation)
        out = is_a(con.table("t"))
        assert out.execute()["y"].tolist() == ["a"]
        assert is_a.report and is_a.report.verdict == "proved"


def test_an_unused_collated_column_is_no_reason():
    @sv.transform(ensures=[lambda t: t.z == "a"])
    def other(t):
        return t.filter(t.z == "a").select("z", "n")

    assert other(duckdb("COLLATE NOCASE").table("t")).execute()["n"].tolist() == [4]


def test_a_transform_without_text_asks_nothing(monkeypatch):
    import sverify.contracts as contracts

    monkeypatch.setattr(contracts, "check_collations", lambda *_: pytest.fail("asked"))

    @sv.transform()
    def numbers(t):
        return t.select(m=t.n + 1)

    numbers(duckdb("COLLATE NOCASE").table("t"))


def test_polars_has_no_collation():
    pl = pytest.importorskip("polars")
    con = ibis.polars.connect({"t": pl.DataFrame({"y": ["A", "a"]})})
    assert is_a(con.table("t")).to_pyarrow().to_pylist() == [{"y": "a"}]


def test_a_backend_that_cannot_answer_is_refused(monkeypatch):
    t = duckdb().table("t")
    monkeypatch.setattr(type(ibis.get_backend(t)), "to_pyarrow", lambda *_a, **_k: 1 / 0)
    with pytest.raises(UnsupportedError, match="could not check on duckdb how it compares y"):
        check_collations(t, ["y"])
