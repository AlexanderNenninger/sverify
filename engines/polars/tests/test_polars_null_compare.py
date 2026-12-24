"""A comparison with a NULL that is NULL on every row is written as a NULL literal on
Polars (PL-24, #2761). Polars rewrites `x == NULL` to `repeat(NULL, count(x))`, and
the streaming engine's zip node rejects that where `x` is scalar per morsel: with 2
to 4 threads the nightly fuzz's FULL JOIN raises `ShapeError`."""

import os
import subprocess
import sys

import ibis
import polars as pl

from sverify.engine import connect, run_plan, substrait_json, written_plan

#: The nightly fuzz's case (seed 4802): `NULLIF(NULL, i)` is NULL on every row, and
#: so is its comparison with NULL; `t` is empty and `u` all NULL.
SQL = (
    "SELECT COUNT(i) AS c0 FROM (SELECT t.i, u.k FROM t FULL JOIN u ON t.i = u.k) AS q "
    "WHERE NULLIF(CAST(NULL AS BIGINT), i) IN (CAST(NULL AS BIGINT))"
)
SCHEMAS = {"t": ibis.schema({"i": "int64"}), "u": ibis.schema({"k": "int64", "v": "string"})}
ROWS: dict[str, list[tuple]] = {"t": [], "u": [(None, None)] * 5}


def _run() -> list[dict]:
    con = connect("duckdb")
    for name, schema in SCHEMAS.items():
        con.create(name, schema, ROWS[name])
    plan = written_plan(substrait_json(con, SQL, semantics="duckdb"))
    return run_plan(con, plan, "polars").to_pylist()


def test_a_comparison_with_null_is_written_as_a_null_literal(monkeypatch):
    plans = []
    collect = pl.LazyFrame.collect

    def seen(self, *args, **kwargs):
        plans.append(self.explain(optimized=False))
        return collect(self, *args, **kwargs)

    monkeypatch.setattr(pl.LazyFrame, "collect", seen)
    assert _run() == [{"c0": 0}]
    assert plans
    assert not any("repeat" in p for p in plans)


def test_the_full_join_runs_on_two_streaming_threads():
    """Polars reads `POLARS_MAX_THREADS` when it is imported, so the case runs in
    a subprocess; before the fix it raised there on every run."""
    code = "from test_polars_null_compare import _run; print(_run())"
    out = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "POLARS_MAX_THREADS": "2"},
        cwd=os.path.dirname(__file__),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[{'c0': 0}]"
