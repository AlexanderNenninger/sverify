"""A proof compares text by its code points. On the caller's own Ibis connection a column or a
setting can have a collation that ignores case or accents, so such a column is refused (#6984)."""

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify.engine import check_collations
from sverify.errors import PostconditionError, PreconditionError, UnsupportedError

COLUMN = "in y. A proof compares text by its code points"
SESSION = "in this session. A proof compares text by its code points"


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
    with pytest.raises(UnsupportedError, match="a collation that does so too"):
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


CASED = "case when n > 3 then 'A' else 'a' end = 'a'"


def test_text_that_a_step_in_sql_computes_has_the_default_collation():
    """It was proved, and returned all rows."""

    @sv.transform()
    def step(t):
        return sv.sql(f"select n from t where {CASED}", tables={"t": t})

    with pytest.raises(UnsupportedError, match=SESSION):
        step(duckdb("", "SET default_collation = 'nocase'").table("t"))
    assert step(duckdb().table("t")).count().execute() == 3


@pytest.mark.parametrize(
    "condition",
    [
        CASED,
        "cast(n as varchar) < 'a'",
        "n || '' <> 'A'",
        lambda t: ibis.ifelse(t.n > 3, "A", "a") == "a",
    ],
)
@pytest.mark.parametrize("side", ["requires", "ensures"])
def test_text_that_a_condition_computes_has_the_default_collation(condition, side):
    """A precondition is counted on the connection, and a postcondition that isn't proved too."""
    requires, ensures = ([condition], []) if side == "requires" else ([], [condition])
    keep = sv.transform(requires=requires, ensures=ensures, on_unproved="check")(
        lambda t: t.select("n")
    )
    with pytest.raises(UnsupportedError, match=SESSION):
        keep(duckdb("", "SET default_collation = 'nocase'").table("t"))


NESTED = {
    "struct": ("{'a': y}", lambda t: t.x.a, "x.a"),
    "list": ("[y]", lambda t: t.x[0], "x"),
    "list of structs": ("[{'a': y}]", lambda t: t.x[0].a, "x.a"),
    "map key": ("MAP([y], [1])", lambda t: t.x.keys()[0], "x"),
    "map value": ("MAP([1], [y])", lambda t: t.x.values()[0], "x"),
}


@pytest.mark.parametrize("kind", NESTED)
def test_text_in_a_nested_value_keeps_its_collation(kind):
    """A field that is `a` was proved, and the rows had `A`."""
    made, text, name = NESTED[kind]
    for collation in ("COLLATE NOCASE", ""):
        con = duckdb(collation)
        con.raw_sql(f"CREATE TABLE d AS SELECT {made} AS x FROM t WHERE n <> 4")
        d = con.table("d")
        assert d.filter(text(d) == "a").count().execute() == (1 if collation else 0)
        if not collation:
            check_collations(d, ["x"])
            continue
        with pytest.raises(UnsupportedError, match=f"in {name}. A proof"):
            check_collations(d, ["x"])


def test_a_field_with_a_collation_is_refused():
    @sv.transform(ensures=[lambda t: t.z == "a"])
    def keep(t):
        return t.select(z=t.x.a).filter(lambda t: t.z == "a")

    con = duckdb("COLLATE NOCASE")
    con.raw_sql("CREATE TABLE d AS SELECT {'a': y} AS x, {'a': z} AS p FROM t")
    with pytest.raises(UnsupportedError, match="in x.a. A proof"):
        keep(con.table("d"))
    plain = con.table("d").select(x="p")
    assert keep(plain).execute()["z"].tolist() == ["a"]


@pytest.mark.parametrize("side", ["requires", "ensures"])
def test_a_reference_to_such_a_column_is_refused(side):
    """Its check is a join on the connection, where `A` has the row `a`. That of a postcondition
    that isn't proved is too, and the body doesn't read `b`."""
    reference = sv.references("y", to=("b", "k"))
    conditions = {"a": [reference]} if side == "requires" else {}

    @sv.transform(
        requires=conditions,
        ensures=[reference] if side == "ensures" else [],
        on_unproved="check",
    )
    def numbers(a, b):
        return a.select("y", "n")

    broken = PreconditionError if side == "requires" else PostconditionError
    for collation, error, match in (
        ("COLLATE NOCASE", UnsupportedError, "in k. A proof"),
        ("", broken, "references"),
    ):
        con = duckdb()
        con.raw_sql(f"CREATE TABLE b (k TEXT {collation})")
        con.raw_sql("INSERT INTO b VALUES ('ä'), ('a  '), ('a')")
        with pytest.raises(error, match=match):
            numbers(con.table("t"), con.table("b"))


def test_a_precondition_that_computes_text_is_counted_by_code_points():
    keep = sv.transform(requires=[CASED])(lambda t: t.select("n"))
    with pytest.raises(PreconditionError):
        keep(duckdb().table("t"))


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


PASSED_ON = {
    "selected": lambda t: t.select("y", "n"),
    "renamed": lambda t: t.select(q=t.y),
    "filtered by another": lambda t: t.filter(t.z == "a").select("y"),
    "joined on another": lambda t: t.join(t.view().select("n", w="y"), "n").select("y", "w"),
    "united": lambda t: t.select("y").union(t.select("y")),
    "dropped": lambda t: t.drop("y"),
}

COMPARED = {
    "filter": lambda t: t.filter(t.y == "a").select("n"),
    "constant first": lambda t: t.filter(ibis.literal("a") == t.y).select("n"),
    "with a column": lambda t: t.filter(t.z == t.y).select("n"),
    "isin": lambda t: t.filter(t.y.isin(["a", "b"])).select("n"),
    "renamed before": lambda t: t.select("n", q=t.y).filter(_.q < "b").select("n"),
    "renamed twice": lambda t: t.select(q=t.y).select(r=_.q).select(s=_.r.upper()),
    "group": lambda t: t.group_by("y").agg(m=_.n.sum()),
    "distinct": lambda t: t.select("y").distinct(),
    "union distinct": lambda t: t.select("y").union(t.select("y"), distinct=True),
    "min": lambda t: t.agg(m=t.y.min()),
    "nunique": lambda t: t.agg(m=t.y.nunique()),
    "rows": lambda t: t.select("y").agg(m=_.nunique()),
    "sort": lambda t: t.order_by("y").select("n").limit(1),
    "partition": lambda t: t.select(m=t.n.sum().over(ibis.window(group_by=t.y))),
    "join": lambda t: t.join(t.view().select("y", m="n"), "y").select("n", "m"),
    "in a query": lambda t: t.filter(t.z.isin(t.view().y)).select("n"),
}


@pytest.mark.parametrize("name", PASSED_ON)
def test_a_column_that_is_only_passed_on_is_no_reason(name):
    """Nothing compares it (ruling 686 M3)."""
    con = duckdb("COLLATE NOCASE")
    go = sv.transform()(PASSED_ON[name])
    assert go(con.table("t")).count().execute() > 0
    assert go(con.table("t").filter(_.n > 0)).count().execute() > 0


@pytest.mark.parametrize("name", COMPARED)
def test_a_column_that_is_compared_is_refused(name):
    con = duckdb("COLLATE NOCASE")
    go = sv.transform(on_unproved="check")(COMPARED[name])
    with pytest.raises(UnsupportedError, match=COLUMN):
        go(con.table("t"))


def test_a_condition_on_a_renamed_column_compares_it():
    con = duckdb("COLLATE NOCASE")
    go = sv.transform(ensures=[lambda t: t.q != "a"], on_unproved="check")(
        lambda t: t.select(q=t.y)
    )
    with pytest.raises(UnsupportedError, match=COLUMN):
        go(con.table("t"))


def test_a_result_that_passes_a_column_on_is_refused_where_it_is_compared():
    con = duckdb("COLLATE NOCASE")
    kept = sv.transform()(lambda t: t.select(y=t.y))(con.table("t"))
    with pytest.raises(UnsupportedError, match=COLUMN):
        is_a(kept)


def test_each_call_asks_for_the_sessions_default():
    con = duckdb()
    assert is_a(con.table("t")).execute()["y"].tolist() == ["a"]
    con.raw_sql("SET default_collation = 'nocase'")
    with pytest.raises(UnsupportedError, match=SESSION):
        is_a(con.table("t"))
    passed = sv.transform()(lambda t: t.select("y"))(con.table("t"))
    assert passed.count().execute() == 4


def test_the_message_says_what_the_comparison_showed():
    with pytest.raises(UnsupportedError, match="duckdb takes two different texts"):
        is_a(duckdb("COLLATE NOCASE").table("t"))


def test_a_transform_without_text_asks_nothing(monkeypatch):
    import sverify.contracts as contracts

    monkeypatch.setattr(contracts, "check_collations", lambda *_: pytest.fail("asked"))

    @sv.transform(
        requires=["n > 0 and not (n is null)", lambda t: t.n < 9], ensures=["m between 1 and 9"]
    )
    def numbers(t):
        return t.select(m=t.n + 1)

    numbers(duckdb("COLLATE NOCASE", "SET default_collation = 'nocase'").table("t"))


def test_polars_has_no_collation():
    pl = pytest.importorskip("polars")
    con = ibis.polars.connect({"t": pl.DataFrame({"y": ["A", "a"]})})
    assert is_a(con.table("t")).to_pyarrow().to_pylist() == [{"y": "a"}]
    nested = pl.DataFrame({"s": [{"a": "A"}], "l": [["a"]], "b": [[{"a": "a"}]]})
    con.create_table("d", nested)
    check_collations(con.table("d"), ["s", "l", "b"])


def test_a_backend_that_cannot_answer_is_refused(monkeypatch):
    t = duckdb().table("t")
    monkeypatch.setattr(type(ibis.get_backend(t)), "to_pyarrow", lambda *_a, **_k: 1 / 0)
    with pytest.raises(UnsupportedError, match="could not check on duckdb how it compares y"):
        check_collations(t, ["y"])
