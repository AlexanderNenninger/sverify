"""`Issue.nonAscii` and `Issue.caseDiffers` on Polars (#2857): where the
reference raises because engines compute a text function differently past
ASCII, Polars raises too, as the writers' `ascii_only` and `case_only` make
DuckDB and Spark do. Before, Polars returned its own value."""

import json

import pyarrow as pa
import pytest

from sverify._lean_eval import inline_tables, lean_values
from sverify.engine import connect, plan_json, put_table, run_plan, substrait_json, written_plan

TEXTS = ["ab", "Üé", "straße"]


def _con() -> tuple:
    con = connect()
    put_table(con, "r", pa.table({"s": pa.array(TEXTS, pa.string())}))
    return con, con.table("r")


QUERIES = {
    "ascii": ("SELECT ascii(s) AS o FROM r", "ascii of non-ASCII text"),
    "reverse": (lambda t: t.select(o=t.s.reverse()), "reverse of non-ASCII text"),
    "regex with a class": ("SELECT regexp_matches(s, '\\w+$') AS o FROM r", "of non-ASCII text"),
    "regexp_replace with a class": (
        "SELECT regexp_replace(s, '\\s', '-') AS o FROM r",
        "of non-ASCII text",
    ),
    "ILIKE": ("SELECT s ILIKE '%é' AS o FROM r", "ILIKE of non-ASCII text"),
    "upper": ("SELECT upper(s) AS o FROM r", "UPPER of a scalar the engines map differently"),
}


@pytest.mark.parametrize("name", QUERIES)
def test_polars_raises_where_the_reference_and_duckdb_raise(name):
    query, message = QUERIES[name]
    con, t = _con()
    plan = (
        substrait_json(con, query, "portable")
        if isinstance(query, str)
        else plan_json(con, query(t))
    )
    for engine in ("duckdb", "polars"):
        with pytest.raises(Exception, match=message):
            run_plan(con, written_plan(plan), engine)


@pytest.mark.parametrize(
    "query",
    ["SELECT lower(s) AS o FROM r", "SELECT regexp_matches(s, 'a') AS o FROM r",
     "SELECT s ILIKE 'A%' AS o FROM r"],
    ids=["lower outside its raise set", "a regex without a class", "ILIKE of ASCII text"],
)  # fmt: skip
def test_what_the_engines_agree_on_still_runs(query):
    con, _ = _con()
    if "ILIKE" in query:
        put_table(con, "r", pa.table({"s": pa.array(["ab", "Ab", None], pa.string())}))
    plan = substrait_json(con, query, "portable")
    rows = [(s,) for s in con._arrow["r"].column("s").to_pylist()]
    want = [r[0] for r in lean_values(json.dumps(inline_tables(json.loads(plan), {"r": rows})))]
    assert run_plan(con, written_plan(plan), "polars").column("o").to_pylist() == want
