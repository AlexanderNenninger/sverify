"""`sverify.engine`: what `verify` reads of its inputs."""

from __future__ import annotations


def test_verify_reads_input_columns_as_a_table_made_from_them_does() -> None:
    """`verify` holds no connection, but its plan reads each input as one
    would (a `timestamp` is `timestamp(6)`, #1485)."""
    import ibis

    from sverify.contracts import _as_arrow_gives
    from sverify.engine import connect, plan_json

    schema = ibis.schema({"k": "!int64", "ts": "timestamp", "d": "decimal(10, 2)"})
    con = connect()
    con.create("t", schema)
    mine = _as_arrow_gives({"t": schema})
    held = ibis.table(mine["t"], name="t")
    assert held.schema() == con.table("t").schema()
    for q in (lambda t: t.select("ts", "d"), lambda t: t.filter(t.k > 0).select(x=t.ts)):
        assert plan_json(con, q(held)) == plan_json(con, q(con.table("t")))


def test_engine_plan_skips_the_checker_only_where_the_shims_write_nothing():
    """`engine_plan` asks the checker only for an engine whose table leaves the
    reference's choice at an option the aggregate shims decide (`_shims_open`,
    #2902). Where it doesn't ask, the checker's engine plan is the written plan, so
    the skip changes no SQL."""
    import json

    import ibis

    from sverify.engine import _shims_open, run_checker, stated_plan, written_plan
    from sverify.ibis_substrait import to_substrait_json

    t = ibis.table({"k": "int64", "x": "int64"}, name="t")
    plan = to_substrait_json(t.aggregate(s=t.x.sum()))
    for engine in ("duckdb", "polars", "spark"):
        code, out, err = run_checker(
            ("--write-engine",), json.dumps({"engine": engine, "plan": json.loads(plan)})
        )
        assert code == 0, err
        same = json.loads(out) == json.loads(written_plan(stated_plan(plan)))
        # Skipping is sound: where `engine_plan` skips the checker, the shims write
        # nothing. (It may ask and still get the written plan back.)
        assert same or _shims_open(engine), engine


def test_the_writers_entry_points_take_the_engine_plan(monkeypatch):
    """Each entry point to DuckDB's writer reads the plan through `engine_plan` where
    the engine's table opens a shim option (#2902): the runner (`run_plan`), the
    public `to_sql`, a report's and a node's `to_sql`, and `testing.duckdb_rows`. A
    dialect without `Dialect.engine_plan` takes the stated plan. The SQL is the same
    today (no shim option is open on DuckDB), so only the calls show it."""
    import ibis
    import pyarrow as pa

    import sverify as sv
    import sverify.engine as eng
    from sverify.engine import connect, run_plan, substrait_json, written_plan
    from sverify.engines.plan import to_sql
    from sverify.testing import duckdb_rows
    from sverify_duckdb.dialect import DuckDBDialect

    seen: list[str] = []
    stated = eng.stated_plan

    def through(plan_json: str, engine: str) -> str:
        seen.append(engine)
        return stated(plan_json)

    monkeypatch.setattr(eng, "engine_plan", through)
    monkeypatch.setattr(eng, "_shims_open", lambda engine: True)

    rows = pa.table({"k": [1, 1, 2], "x": [2, 3, 4]})
    con = connect()
    con.create("t", ibis.schema({"k": "int64", "x": "int64"}), [(1, 2), (1, 3), (2, 4)])
    sql = "SELECT k, SUM(x) AS s FROM t GROUP BY k"
    plan = written_plan(substrait_json(con, sql, semantics="duckdb"))

    def calls(run) -> list[str]:
        seen.clear()
        run()
        return list(seen)

    assert calls(lambda: run_plan(con, plan, "duckdb")) == ["duckdb"]
    assert calls(lambda: to_sql(plan, "duckdb")) == ["duckdb"]
    assert calls(lambda: duckdb_rows(plan, {"t": rows})) == ["duckdb"]
    report = sv.verify(sql, tables={"t": ibis.table({"k": "int64", "x": "int64"}, name="t")})
    # The route asks the writer about the same form first (#4359).
    assert calls(lambda: report.to_sql("duckdb")) == ["duckdb", "duckdb"]

    class Stated(DuckDBDialect):
        engine_plan = False

    assert calls(lambda: to_sql(plan, Stated("duckdb"))) == []


def test_engine_plan_finds_an_aggregate_whatever_its_key_spelling(monkeypatch):
    """A plan whose JSON spells `"aggregate"` with a `\\u` escape still reaches
    the checker (#4492, Y4); one whose only escape is in a string skips it."""
    import json

    import ibis

    import sverify.engine as eng
    from sverify.ibis_substrait import to_substrait_json

    asked: list[str] = []

    def checker(args, request):
        asked.append(json.loads(request)["engine"])
        return 0, json.dumps(json.loads(request)["plan"]), ""

    monkeypatch.setattr(eng, "_shims_open", lambda engine: True)
    monkeypatch.setattr(eng, "run_checker", checker)
    t = ibis.table({"k": "int64", "s": "string"}, name="t")
    total = to_substrait_json(t.aggregate(n=t.k.sum()))
    escaped = total.replace('"aggregate"', '"aggreg\\u0061te"')
    assert '"aggregate"' not in escaped and json.loads(escaped) == json.loads(total)
    accented = json.dumps(json.loads(to_substrait_json(t.filter(t.s == "é"))))
    assert "\\u00e9" in accented
    eng._engine_plan.cache_clear()
    try:
        eng.engine_plan(escaped, "duckdb")
        eng.engine_plan(accented, "duckdb")
    finally:
        eng._engine_plan.cache_clear()
    assert asked == ["duckdb"]
