"""The search with random SQL (`sverify_dev.sql_fuzz`)."""

import json
import random
import re
import time
from collections import Counter

import duckdb
import pyarrow as pa
import pytest
import sqlglot.expressions as sge

import sverify as sv
from sverify.errors import PreconditionError
from sverify.sql_lift import toolkit
from sverify_dev import fuzz_nightly, untidy
from sverify_dev import sql_fuzz as fuzz

DEDUPLICATED = (
    "WITH w1 AS (SELECT a, b, c FROM t "
    "QUALIFY row_number() OVER (PARTITION BY b ORDER BY a, b, c) = 1) SELECT * FROM w1"
)


@pytest.fixture(scope="module")
def databases():
    return fuzz.Databases([untidy.Table((("k", "INTEGER"),), (("1",),))])


@pytest.fixture
def lost_qualify():
    """The lift loses a `QUALIFY` in any but the outermost `SELECT`, as it did in #5335."""

    def lose(tree: sge.Expr) -> sge.Expr:
        for select in tree.find_all(sge.Select):
            if select is not tree:
                select.set("qualify", None)
        return tree

    toolkit.PARSE_REWRITES.insert(0, (lose, (sge.Qualify,)))
    yield
    del toolkit.PARSE_REWRITES[0]


def test_the_search_finds_a_clause_the_lift_loses(lost_qualify, tmp_path):
    """It can fail: the batch's own search reports it, shorter and with its seed. The
    seeds are ones that draw such a query early; a changed grammar may need others."""
    for seed in (11, 20, 73):
        found, counts, _refused = fuzz.search(600, seed=seed, queries=12)
        if lost := [f for f in found if f["oracle"] == "wrong rows"]:
            break
    assert lost, counts
    for f in lost:
        assert "QUALIFY" in f["sql"] and len(f["sql"]) < len(f["query"]) and f["seed"] == seed
    record = tmp_path / "f.json"
    record.write_text(json.dumps(lost[0]))
    with pytest.raises(SystemExit) as again:
        fuzz.main(["--replay", str(record)])
    assert again.value.code == 1


def test_the_search_sees_arithmetic_at_the_wrong_width():
    """#5538: a sum of two float32 columns cast to DOUBLE, computed in single precision. Queries of
    that form are drawn, and such a value is another one, though a double's last digits aren't."""
    drawn = []
    for rng in map(random.Random, range(3000)):
        tables = fuzz.pair(rng)
        names = [untidy.quoted(c) for t in tables for c, kind in t.kinds() if kind.role == "f"]
        drawn.append(("|".join(map(re.escape, names)) or "(?!)", fuzz.draw(rng, tables)))
    cast = r"(?:CAST\((?:\w+\.)?(?:{0}) AS DOUBLE\)|\(?(?:\w+\.)?(?:{0})\)?::DOUBLE)"
    assert any(
        re.search(f"{cast.format(names)} [-+*] {cast.format(names)}", query)
        for names, query in drawn
    )
    con = duckdb.connect()
    values = "(VALUES (0.1::FLOAT, 0.7::FLOAT)) v(f, g)"
    wide, narrow = (
        fuzz.result(con.execute(f"SELECT ({x})::DOUBLE AS s FROM {values}").to_arrow_table())
        for x in ("f::DOUBLE + g::DOUBLE", "f + g")
    )
    assert fuzz.differs(wide, narrow, ordered=False) == "wrong rows"
    assert fuzz.shown(0.1 + 0.2) == fuzz.shown(0.3)


def test_the_search_finds_nothing_without_it():
    found, counts, _refused = fuzz.search(600, seed=50, queries=100)
    assert found == [] and fuzz.compared(counts) > 40


@pytest.mark.parametrize(
    ("query", "kind"),
    [
        (DEDUPLICATED, "right"),
        ("SELECT a, b FROM t ORDER BY 1, 2 LIMIT 2", "right"),
        # Which row comes first is DuckDB's choice.
        ("SELECT a FROM t LIMIT 1", "open"),
        ("SELECT a FROM t ORDER BY 7", "invalid"),
        ("SELECT a FROM t TABLESAMPLE 100%", "refused"),
    ],
)
def test_an_outcome(databases, query, kind):
    assert databases.outcome(query, 0)[0] == kind


def test_a_misread_query_is_a_finding(databases, lost_qualify):
    kind, detail = databases.outcome(DEDUPLICATED, 0)
    assert kind == "wrong rows" and detail.startswith("run: DuckDB")


@pytest.mark.parametrize(
    ("query", "error", "kind"),
    [
        # Proved: it has no error to stop on, and the data meets the preconditions.
        ("SELECT a FROM t ORDER BY 1", PreconditionError("a >= 0"), "stops"),
        ("SELECT a FROM t ORDER BY 1", duckdb.OutOfRangeException("Overflow"), "stops"),
        # Unproved: it may stop on the SUM overflow its report names, not on a bug.
        ("SELECT sum(c) AS x FROM t", duckdb.OutOfRangeException("Overflow"), "refused"),
        ("SELECT sum(c) AS x FROM t", PreconditionError("a >= 0"), "refused"),
        ("SELECT sum(c) AS x FROM t", duckdb.BinderException("Cannot mix"), "stops"),
        ("SELECT sum(c) AS x FROM t", KeyError("x"), "stops"),
    ],
)
def test_a_plan_that_stops(databases, monkeypatch, query, error, kind):
    """An unproved plan may stop on what the data does to it; any other error is a bug
    whatever the verdict (#5339 stopped with a `BinderException`)."""

    def stop(self, *args, **kwargs):
        raise error

    monkeypatch.setattr(sv.Report, "run", stop)
    assert databases.outcome(query, 0)[0] == kind


def test_what_differs():
    want: fuzz.Result = ([("a", "number"), ("b", "text")], [("1", "x"), ("2", "y")])
    assert fuzz.differs(want, want, True) is None
    assert fuzz.differs(want, (want[0], want[1][:1]), False) == "wrong rows"
    assert fuzz.differs(want, (want[0], want[1][::-1]), False) is None
    assert fuzz.differs(want, (want[0], want[1][::-1]), True) == "wrong order"
    assert fuzz.differs(want, ([("a", "number"), ("c", "text")], want[1]), True) == "wrong names"
    # `SELECT s … WHERE FALSE` came back as BIGINT (#5339).
    assert fuzz.differs(want, ([("a", "number"), ("b", "number")], want[1]), True) == "wrong types"


def test_too_few_comparisons_are_a_finding(monkeypatch):
    """Refusals that grow would otherwise empty the search without a word."""
    assert fuzz.too_few(Counter(right=fuzz.ENOUGH)) is None
    few = Counter(right=10, refused=fuzz.ENOUGH, invalid=900)
    assert "compared 10 of the 210 queries" in str(fuzz.too_few(few))
    monkeypatch.setattr(fuzz.Databases, "outcome", lambda self, query, data: ("refused", "x"))
    found, _counts, _refused = fuzz.search(60, queries=fuzz.ENOUGH)
    assert [f["oracle"] for f in found] == ["sparse"]


def test_one_cause_stops_the_search_once(monkeypatch):
    """With an odd table one bug stops every query over it."""
    details = [
        'run: raises KeyError: column "a"',
        'run: raises KeyError: column "b"\nin SELECT b',
        "run: raises X",
    ]
    monkeypatch.setattr(
        fuzz.Databases, "outcome", lambda self, query, data: ("stops", details[data])
    )
    monkeypatch.setattr(fuzz, "shrink", lambda query, holds, seconds: query)
    found, counts, _refused = fuzz.search(60, queries=20)
    assert len(found) == 2 and counts["stops"] == 20


def test_a_stop_in_spark_names_its_cause(databases):
    """The first lines of a Java trace say only which call failed."""
    trace = "An error occurred while calling o1.getResult.\n: org.apache.spark.SparkException: x\n"
    error = RuntimeError(
        f"{trace}\tat a.b\nCaused by: java.lang.OutOfMemoryError: Java heap space\n"
    )
    want = "run: raises RuntimeError: java.lang.OutOfMemoryError: Java heap space"
    assert databases.stop(error, "run") == ("stops", want)


def test_the_nightly_names_the_issue_of_a_table_with_quotes_in_its_name():
    """#6402 stops `to_sql` for every query over such a table."""
    table = '"' * 3 + "z" + '"' * 3
    detail = f"to_sql: raises CatalogException: Catalog Error: Table with name {table} does not"
    rules = fuzz_nightly.load_rules()
    assert fuzz_nightly.explanation(["sql:stops", "TABLE z", "error"], rules, detail) == "#6402"
    other = detail.replace(table, "s1")
    assert fuzz_nightly.explanation(["sql:stops", "TABLE z", "error"], rules, other) is None


@pytest.mark.parametrize("own_error", [False, True])
def test_a_query_that_never_ends_stops_the_search(monkeypatch, own_error):
    """#6483: Spark hung on one, and the search with it. An engine may raise an error of
    its own when it is interrupted."""

    def never(self, query, data):
        try:
            time.sleep(60)
        except BaseException:
            if own_error:
                return "stops", "run: raises RuntimeError: interrupted"
            raise

    monkeypatch.setattr(fuzz.Databases, "outcome", never)
    monkeypatch.setattr(fuzz, "LIMIT", 0.2)
    found, counts, _refused = fuzz.search(30, queries=20)
    assert [f["oracle"] for f in found] == ["hangs"] and counts == {"hangs": 1}


def test_a_shortened_query_keeps_its_sorts():
    """One that loses a sort, or a key of one, has ties, and those are no finding."""
    query = "SELECT a AS o1 , c AS o2 FROM t ORDER BY a DESC , 1 , 2 LIMIT 1"
    least = fuzz.shrink(query, lambda q: "LIMIT" in q and "t" in q.split())
    assert "ORDER BY a DESC , 1 , 2 LIMIT" in least and "o2" not in least
    assert not fuzz.settled(fuzz.tokens("SELECT a FROM (SELECT a FROM t LIMIT 1) ORDER BY a"))
    assert not fuzz.settled(fuzz.tokens("SELECT row_number() OVER (PARTITION BY a) FROM t"))
    assert fuzz.settled(fuzz.tokens("SELECT row_number() OVER (ORDER BY a) FROM t"))
    named = "SELECT row_number() OVER w1 FROM t WINDOW w1 AS (PARTITION BY a{})"
    assert not fuzz.settled(fuzz.tokens(named.format("")))
    assert fuzz.settled(fuzz.tokens(named.format(" ORDER BY c")))
    assert not fuzz.settled(fuzz.tokens("SELECT string_agg(b, ',') FROM t"))
    assert fuzz.settled(fuzz.tokens("SELECT string_agg(b, ',' ORDER BY b) FROM t"))
    assert not fuzz.settled(fuzz.tokens("SELECT DISTINCT ON (a) a, c FROM t"))
    assert fuzz.settled(fuzz.tokens("SELECT DISTINCT ON (a) a, c FROM t ORDER BY a, c"))
    assert fuzz.renamed("SELECT r7.k3 AS o9 FROM t r7(k3)") == "SELECT r1.k1 AS o1 FROM t r1(k1)"


def test_every_limit_and_window_drawn_has_a_sort():
    rng = random.Random(0)
    for _ in range(300):
        query = fuzz.draw(rng, fuzz.pair(rng))
        assert fuzz.settled(fuzz.tokens(query)), query


def test_the_nightly_reports_what_was_compared(tmp_path):
    """The report counts comparisons, and a finding has its seed and its replay."""
    argv, _env = fuzz_nightly.command("sql", 7, 60, tmp_path)
    assert "sverify_dev.sql_fuzz" in argv and str(tmp_path / "counts.json") in argv
    batch = {
        "suite": "sql",
        "seed": 7,
        "seconds": 60,
        "status": "ok",
        "elapsed": 60,
        "peak_rss_mb": 1,
        "date": "2026-12-23",
        "counts": {"cases": 900, "compared": 400, "broken": 0, "covers": fuzz.covers("duckdb")},
    }
    (tmp_path / "batch.json").write_text(json.dumps(batch))
    finding = {"oracle": "wrong rows", "sql": "SELECT 1", "detail": "run: …", "seed": 7}
    (tmp_path / "core.json").write_text(json.dumps([finding]))
    _ledger, night = fuzz_nightly.merge({}, [tmp_path], rules=[])
    text = fuzz_nightly.report(night, [batch])
    assert "- `sql` seed 7: 400 of 900\n" in text
    assert "`sql` covers sverify on DuckDB" in text and "FLOAT" in text and "Spark" in text
    assert "sql:wrong rows" in text and "`escaped-wrong-result`" in text
    assert "sverify_dev.sql_fuzz --replay" in night[0]["repro"]


def test_a_difference_the_report_lists_is_no_finding():
    """The order of lists with a NULL element is DuckDB's own (`list_null_order`)."""
    table = untidy.Table((("k", "INTEGER"), ("l", "INTEGER[]")), (("1", "[NULL]"), ("2", "[1]")))
    listed = fuzz.Databases([table])
    assert listed.outcome("SELECT k FROM z WHERE l > [1]", 0) == ("listed", "list_null_order")
    assert listed.outcome("SELECT k FROM z WHERE l < [1]", 0) == ("right", "")


def test_a_time_in_another_unit_is_the_same():
    """Polars gives a TIME in nanoseconds."""
    ours, duckdbs = (
        fuzz.result(pa.table({"t": pa.array([36_000 * unit, None], pa.time64(name))}))
        for name, unit in (("ns", 10**9), ("us", 10**6))
    )
    assert fuzz.differs(duckdbs, ours, ordered=True) is None


def test_a_date_past_pythons_years_is_compared_as_its_number():
    table = pa.table({"d": pa.array([0, 2**30], pa.int32()).cast(pa.date32())})
    assert fuzz.result(table)[1] == [("0",), (str(2**30),)]


@pytest.mark.backend("polars")
def test_what_is_proved_runs_on_polars_too(monkeypatch):
    """The same rows on every engine: what isn't proved isn't compared, and a wrong row is seen."""
    table = untidy.Table((("k", "INTEGER"), ("x", "DOUBLE")), (("1", "0.5"), ("2", "NULL")))
    databases = fuzz.Databases([table], "polars")
    query = "SELECT x, k FROM z WHERE k > 0 ORDER BY k"
    assert databases.outcome(query, 0) == ("right", "")
    assert databases.outcome("SELECT CAST(x AS INTEGER) // k AS q FROM z", 0)[0] == "refused"
    ran = []
    run = sv.Report.run

    def less(self, con, target, **kwargs):
        ran.append(target)
        return run(self, con, target, **kwargs).slice(1)

    monkeypatch.setattr(sv.Report, "run", less)
    assert databases.outcome(query, 0)[0] == "wrong rows" and ran == ["polars"]
