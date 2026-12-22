"""A window measure's filter in the plans the checker writes (ruling 353): it is
written as `null_handling: IGNORE_NULLS`, or the plan is refused, in every mode
that writes a plan (#4441 W29), and a plan the checker wrote reads back (W30)."""

import json

import ibis
import ibis.expr.types as ir

from sverify._checker import run_checker
from sverify._lean_eval import inline_tables, lean_values
from sverify.ibis_substrait import to_substrait

T = ibis.table({"k": "int64", "a": "int64", "b": "int64"}, name="t")
ROWS = [(1, 10, 2), (1, None, 1), (2, 30, 3)]


def first_over(arg: ir.NumericColumn, ignore_nulls: bool = False) -> dict:
    """A window `FIRST(arg)` ordered by `b`: Ibis's `SUM`, renamed."""
    p = json.loads(json.dumps(to_substrait(T.select(x=arg.sum().over(order_by=T.b)))))
    for ext in p["extensions"]:
        if ext["extensionFunction"]["name"].startswith("sum"):
            ext["extensionFunction"]["name"] = "first"
    if ignore_nulls:
        for o in _objects(p):
            if "windowFunction" in o:
                o["windowFunction"]["options"] = [
                    {"name": "null_handling", "preference": ["IGNORE_NULLS"]}
                ]
    return inline_tables(p, {"t": ROWS})


def _objects(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _objects(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _objects(v)


def write_engine(plan: dict) -> tuple[int, str, str]:
    return run_checker(("--write-engine",), json.dumps({"engine": "duckdb", "plan": plan}))


def test_a_plan_written_for_duckdb_reads_back() -> None:
    """W30: DuckDB's `nulls` shim writes `FIRST` with IGNORE_NULLS; reading
    that plan back ANDed a second `NOT IS NULL` onto the filter, which the
    writer then refused. The second pass writes it again, with the same rows."""
    code, once, err = write_engine(first_over(T.a))
    assert code == 0, err
    code, twice, err = write_engine(json.loads(once))
    assert code == 0, err
    assert "IGNORE_NULLS" in once and "IGNORE_NULLS" in twice
    assert lean_values(twice) == lean_values(once)


def test_every_writing_mode_refuses_a_window_filter_it_cannot_write() -> None:
    """W29: with IGNORE_NULLS over a computed argument, the filter names the
    expression the parser hoisted into a column, so the window cannot carry
    it. `--write-engine` refused the plan, while `--write` and `--write-sorts`
    wrote it without IGNORE_NULLS."""
    plan = first_over(T.a + 1, ignore_nulls=True)
    for flags in (("--write",), ("--write-sorts",)):
        code, _, err = run_checker(flags, json.dumps(plan))
        assert code == 1 and "cannot be written" in err, (flags, err)
    code, _, err = write_engine(plan)
    assert code == 1 and "cannot be written" in err
