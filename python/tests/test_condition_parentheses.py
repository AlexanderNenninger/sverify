"""A condition that Ibis runs or writes means what it says (#6786): Ibis's SQL leaves out the
parentheses around some operands (IB-31), and sverify puts them back."""

import ibis
import pyarrow as pa
import pytest
from ibis import _

from sverify._quarantine import row_failures
from sverify.engine import connect
from sverify.io._common import condition_sql
from sverify.report import violations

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


@pytest.mark.parametrize(
    ("cond", "text"),
    [
        ((~_.k) % 5 == 0, "((~k) % 5) = 0"),
        (~(_.k & 3) < 0, "~(k & 3) < 0"),
        (_.q == _.k.identical_to(_.m), "q = (k IS NOT DISTINCT FROM m)"),
        ((~_.q) < _.q, "(NOT (q)) < q"),
        ((_.p & _.q).identical_to(_.q), "(p AND q) IS NOT DISTINCT FROM q"),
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
    ],
)
def test_a_text_that_was_right_stays(cond, text):
    """Sinks have stored it."""
    assert condition_sql(cond, ibis.schema(ROWS.schema)) == text
