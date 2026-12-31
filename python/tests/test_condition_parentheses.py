"""A condition that Ibis runs or writes means what it says (#6786): Ibis's SQL leaves out the
parentheses around some operands (IB-31), and sverify puts them back."""

from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import testing
from sverify._quarantine import row_failures
from sverify.engine import connect
from sverify.errors import UnsupportedError
from sverify.io import DeltaSink, DeltaSource, IcebergSink
from sverify.io._common import condition_sql
from sverify.report import violations
from sverify_duckdb import sink

pytestmark = pytest.mark.backend("duckdb")

ROWS = pa.table(
    {
        "k": [4, 7, -5, 2, None, 0],
        "m": [3, 2, 1, 2, 3, None],
        "p": [True, False, True, None, True, False],
        "q": [False, True, True, True, None, False],
    }
)

#: (condition, the rows that break it by Python's reading of it). A NULL breaks it.
CASES = {
    "~k % 5": ((~_.k) % 5 == 0, [1, 2, 3, 4, 5]),
    "~k + 2": ((~_.k) + 2 < 0, [2, 4, 5]),
    "~(k & 3)": (~(_.k & 3) < 0, [4]),
    "~(k | m)": (~(_.k | _.m) == -8, [2, 3, 4, 5]),
    "q == identical": (_.q == _.k.identical_to(_.m), [1, 2, 4]),
    "identical != q": (_.k.identical_to(_.m) != _.q, [0, 3, 4, 5]),
    "identical(isnull)": (_.q.identical_to(_.k.isnull()), [1, 2, 3, 4]),
    "identical(and)": ((_.p & _.q).identical_to(_.q), [1, 3]),
    "(~p == q) identical": (((~_.p) == _.q).identical_to(_.q), [0, 2, 3]),
    "(q == ~p) identical": ((_.q == ~_.p).identical_to(_.q), [0, 2, 3]),
    "identical (~p == q)": (_.q.identical_to((~_.p) == _.q), [0, 2, 3]),
    "~q < q": ((~_.q) < _.q, [0, 4, 5]),
    "~q >= p": ((~_.q) >= _.p, [2, 3, 4]),
    "isin": ((_.k < _.m).isin([False]), [2, 4, 5]),
}


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("rows", [ROWS, ROWS.slice(0, 0)], ids=["rows", "empty"])
def test_a_condition_ibis_runs_or_writes_means_what_it_says(case, rows):
    cond, breaking = CASES[case]
    breaking = breaking if rows.num_rows else []
    backend = ibis.duckdb.connect()
    theirs = backend.create_table("t", ibis.memtable(rows))
    assert violations(theirs, cond) == len(breaking)
    found = row_failures(connect("duckdb"), rows, [cond])
    assert [i for _label, places in found for i in places.to_pylist()] == breaking
    text = condition_sql(cond, ibis.schema(rows.schema))
    con = connect("duckdb")
    con.create("t", rows.schema, [tuple(r.values()) for r in rows.to_pylist()])
    assert violations(con.table("t"), cond) == len(breaking)
    n = backend.raw_sql(f"SELECT count(*) FROM t WHERE NOT coalesce(({text}), FALSE)").fetchall()
    assert n == [(len(breaking),)]


@pytest.mark.parametrize("case", CASES)
def test_assert_contract_holds_the_data_to_the_condition(case):
    cond, breaking = CASES[case]

    @sv.transform(requires={"t": [cond]})
    def kept(t):
        return t

    node = testing.source([], ROWS.schema, name="t").pipe(kept)
    good = ROWS.take([i for i in range(ROWS.num_rows) if i not in breaking])
    out = testing.assert_contract(node, {"t": good}, expected=good, engine="duckdb")
    assert out is not None and out.num_rows == good.num_rows
    for i in breaking:
        with pytest.raises(AssertionError, match=r"1 row\(s\)"):
            testing.assert_contract(node, {"t": ROWS.slice(i, 1)}, engine="duckdb")


@pytest.mark.parametrize(
    ("cond", "text"),
    [
        ((~_.k) % 5 == 0, "((~k) % 5) = 0"),
        (~(_.k & 3) < 0, "~(k & 3) < 0"),
        (_.q == _.k.identical_to(_.m), "q = (k IS NOT DISTINCT FROM m)"),
        ((~_.q) < _.q, "(NOT (q)) < q"),
        ((_.p & _.q).identical_to(_.q), "(p AND q) IS NOT DISTINCT FROM q"),
        ((_.k < _.m).isin([False]), "(k < m) IN (FALSE)"),
        (((~_.p) == _.q).identical_to(_.q), "(NOT (p) = q) IS NOT DISTINCT FROM q"),
        # An operand in brackets inside another one.
        (((~_.p) < _.q).isin([_.q]), "((NOT (p)) < q) IN (q)"),
        (~(~(_.k & 3)) == 0, "~(~(k & 3)) = 0"),
        (
            (_.p ^ _.q) ^ _.q,
            "(((p AND (NOT q)) OR ((NOT p) AND q)) AND (NOT q)) OR "
            "((NOT ((p AND (NOT q)) OR ((NOT p) AND q))) AND q)",
        ),
    ],
)
def test_a_text_has_the_parentheses_ibis_leaves_out(cond, text):
    assert condition_sql(cond, ibis.schema(ROWS.schema)) == text


@pytest.mark.parametrize(
    ("cond", "text"),
    [
        (_.q == _.k.isnull(), "q = (k IS NULL)"),
        (~_.k == -5, "~k = -5"),
        (~(_.k + 1) < 0, "~k + 1 < 0"),
        ((~_.k) // 5 == 1, "CAST(FLOOR(CAST((~k) AS DOUBLE PRECISION) / (5)) AS BIGINT) = 1"),
        (~_.p == _.q, "NOT (p) = q"),
        ((_.k < _.m).identical_to(_.q), "(k < m) IS NOT DISTINCT FROM q"),
        (~_.k.isin([1, 2]) & _.p, "NOT (k IN (1, 2)) AND p"),
        (_.k.isin([1, 2]).isin([False]), "k IN (1, 2) IN (FALSE)"),
        (_.k.isin([1, 2]).between(False, True), "k IN (1, 2) BETWEEN FALSE AND TRUE"),
    ],
)
def test_a_text_that_was_right_stays(cond, text):
    """Sinks have stored it."""
    assert condition_sql(cond, ibis.schema(ROWS.schema)) == text


# -- a sink that stored the text of before (ruling 679) -----------------------

BOOL = pa.schema(
    [pa.field("id", pa.int64(), False), *(pa.field(c, pa.bool_()) for c in ("q", "p", "r"))]
)
MEANT = _.q == _.p.identical_to(_.r)
#: The condition whose text sverify wrote for `MEANT` up to 0.13.
WRITTEN = (_.q == _.p).identical_to(_.r)
HOLDS = [(1, True, True, True), (2, False, True, False)]
BREAKS = [(3, False, None, None)]  # `MEANT`, and not `WRITTEN`


def _job(src: str, sink: Any, cond: Any) -> Any:
    @sv.transform(requires={"t": [cond]}, ensures=[cond])
    def kept(t):
        return t.select("id", "q", "p", "r")

    return DeltaSource(src, name="t").pipe(kept).write(sink)


def _put(src: str, rows: list[tuple], mode: str = "append") -> None:
    data = pa.Table.from_pylist([dict(zip(BOOL.names, r, strict=True)) for r in rows], schema=BOOL)
    pytest.importorskip("deltalake").write_deltalake(src, data, mode=mode)


def _delta(path: str) -> tuple[list[tuple], dict[str, str]]:
    dt = pytest.importorskip("deltalake").DeltaTable(path)
    checks = {k: v for k, v in dt.metadata().configuration.items() if "constraints" in k}
    return sorted(tuple(r.values()) for r in dt.to_pyarrow_table().to_pylist()), checks


def test_a_delta_table_with_the_text_of_before_stops(tmp_path):
    src, out = str(tmp_path / "t"), str(tmp_path / "out")
    _put(src, HOLDS)
    _job(src, DeltaSink(out), WRITTEN).refresh(engine="duckdb")
    before = _delta(out)
    assert before == (
        HOLDS,
        {"delta.constraints.sverify_1": "(q = p) IS NOT DISTINCT FROM r"},
    )
    _put(src, [(4, True, None, None)])
    with pytest.raises(ValueError, match=r"older release .* have written sverify_1 .*drop_constr"):
        _job(src, DeltaSink(out), MEANT).refresh(engine="duckdb")
    assert _delta(out) == before
    pytest.importorskip("deltalake").DeltaTable(out).alter.drop_constraint("sverify_1")
    with pytest.raises(UnsupportedError, match="DL-8 for lost parentheses"):
        _job(src, DeltaSink(out), MEANT).refresh(engine="duckdb")
    assert _delta(out) == (HOLDS, {})


def test_delta_rs_stores_a_condition_without_its_parentheses(tmp_path):
    """DL-8. A release that keeps them fails this, and the refusal goes."""
    dl = pytest.importorskip("deltalake")
    for i, (text, stored) in enumerate(
        {
            "q = (p IS NOT DISTINCT FROM r)": "q = r IS NOT DISTINCT FROM p",
            "(NOT q) <= p": "NOT q <= p",
        }.items()
    ):
        table = dl.DeltaTable.create(str(tmp_path / str(i)), BOOL)
        table.alter.add_constraint({"c": text})
        assert _delta(str(tmp_path / str(i)))[1] == {"delta.constraints.c": stored}


@pytest.fixture
def catalog(tmp_path):
    sql = pytest.importorskip("pyiceberg.catalog.sql")
    made = sql.SqlCatalog("c", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    made.create_namespace("db")
    return made


def _iceberg(catalog) -> list[tuple]:
    rows = catalog.load_table("db.o").scan().to_arrow().to_pylist()
    return sorted(tuple(r.values()) for r in rows)


def test_an_iceberg_table_with_the_text_of_before_goes_on(tmp_path, catalog):
    src = str(tmp_path / "t")
    _put(src, HOLDS)
    _job(src, IcebergSink(catalog, "db.o"), WRITTEN).refresh(engine="duckdb")
    _put(src, [(4, True, None, None)])
    report: Any = _job(src, IcebergSink(catalog, "db.o"), MEANT).refresh(engine="duckdb")
    assert report.nodes[0].started.startswith("resumed from")
    assert _iceberg(catalog) == [*HOLDS, (4, True, None, None)]
    assert '"q = (p IS NOT DISTINCT FROM r)"' in str(catalog.load_table("db.o").properties)


def test_a_stored_row_that_breaks_the_condition_is_found_at_the_restart(tmp_path, catalog):
    src = str(tmp_path / "t")
    _put(src, HOLDS + BREAKS)
    _job(src, IcebergSink(catalog, "db.o"), WRITTEN).refresh(engine="duckdb")
    assert _iceberg(catalog) == HOLDS + BREAKS
    with pytest.raises(sv.errors.PreconditionError):
        _job(src, IcebergSink(catalog, "db.o"), MEANT).refresh(engine="duckdb")
    _put(src, HOLDS, mode="overwrite")  # the source is corrected
    report: Any = _job(src, IcebergSink(catalog, "db.o"), MEANT).refresh(engine="duckdb")
    assert report.outcome == "ok"
    assert _iceberg(catalog) == HOLDS


@pytest.mark.parametrize("kind", ["delta", "iceberg"])
def test_a_condition_whose_text_stays_resumes(tmp_path, catalog, kind, monkeypatch):
    src = str(tmp_path / "t")

    def sink() -> Any:
        if kind == "delta":
            return DeltaSink(str(tmp_path / "out"))
        return IcebergSink(catalog, "db.o")

    _put(src, HOLDS)
    _job(src, sink(), WRITTEN).refresh(engine="duckdb")
    _put(src, [(5, True, True, True)])
    checked: list[object] = []
    whole = sv.incremental.violations
    monkeypatch.setattr(
        sv.incremental, "violations", lambda t, c, *a: checked.append(c) or whole(t, c, *a)
    )
    report: Any = _job(src, sink(), WRITTEN).refresh(engine="duckdb")
    assert report.nodes[0].started.startswith("resumed from")
    assert checked == []


LISTS = pa.table(
    {
        "a": pa.array([[1, 2], [], None, [None]], pa.list_(pa.int64())),
        "m": pa.array([[("x", 1), ("y", 2)], [], None, [("z", None)]], pa.map_("string", "int64")),
        "CARDINALITY": pa.array([1, 2, 3, 4]),
    }
)
#: Conditions on a length `n`, and the rows of `LISTS` that break each: lengths 2, 0, NULL, 1.
LENGTHS = {
    "~n < 0": (lambda n: ~n < 0, [2]),
    "~n >= 0": (lambda n: ~n >= 0, [0, 1, 2, 3]),
    "-n < 0": (lambda n: -n < 0, [1, 2]),
    "n - 1 > -1": (lambda n: n - 1 > -1, [1, 2]),
    "n > 0": (lambda n: n > 0, [1, 2]),
}


@pytest.mark.parametrize("case", LENGTHS)
@pytest.mark.parametrize("rows", [LISTS, LISTS.slice(0, 0)], ids=["rows", "empty"])
def test_a_length_is_signed_in_a_condition_ibis_runs(case, rows):
    build, breaking = LENGTHS[case]
    theirs = ibis.duckdb.connect().create_table("t", ibis.memtable(rows))
    for col in ("a", "m"):
        assert violations(theirs, build(_[col].length())) == (len(breaking) if len(rows) else 0)


@pytest.mark.parametrize("case", LENGTHS)
def test_a_length_is_signed_in_a_sinks_check(case):
    build, breaking = LENGTHS[case]
    text = condition_sql(build(_.a.length()), ibis.schema(LISTS.schema))
    assert text is not None and "CARDINALITY(a)" in text  # what a sink stores stays
    assert sink.breaking_rows(LISTS, {"c": text}) == {"c": len(breaking)}


def test_only_the_function_cardinality_is_read_as_a_length():
    text = "\"CARDINALITY\" > 1 AND 'CARDINALITY(a)' <> '' AND ~CARDINALITY(a) < 0"
    assert sink.breaking_rows(LISTS, {"c": text}) == {"c": 2}


def test_an_iceberg_sink_takes_a_row_whose_length_meets_the_condition(catalog):
    schema = pa.schema([pa.field("id", pa.int64(), False), ("a", pa.list_(pa.int64()))])
    cond = ~_.a.length() < 0

    @sv.transform(requires={"t": [cond]}, ensures=[cond])
    def kept(t):
        return t

    for version, rows in enumerate(([(1, [1, 2])], [(1, [1, 2]), (2, [])])):
        given = testing.source(rows, schema, name="t", version=version)
        given.pipe(kept).write(IcebergSink(catalog, "db.lengths")).refresh()
        held = catalog.load_table("db.lengths").scan().to_arrow()
        assert sorted(held["id"].to_pylist()) == [r[0] for r in rows]
