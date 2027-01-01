"""The export of a RANGE frame over an integer key (#6165, ruling 633). Such a frame has a guard
that raises where a row's bound leaves the key's type, which Substrait has no function for."""

from __future__ import annotations

import json
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import _substrait_ranges, engine, plan_json, substrait_export
from sverify._unsupported import RANGE_GUARD
from sverify.errors import ExportError
from sverify.substrait_export import read

SCHEMA = {
    "id": "BIGINT",
    "qty": "BIGINT",
    "k": "INTEGER",
    "d": "DECIMAL(10, 2)",
    "g": "BIGINT",
}
T = ibis.table(
    {"id": "int64", "qty": "int64", "k": "int32", "d": "decimal(10, 2)", "g": "int64"}, name="t"
)
BACK = "OVER (ORDER BY qty RANGE BETWEEN 2 PRECEDING AND CURRENT ROW)"
BOUNDS = {"t": ["qty BETWEEN 0 AND 1000", "k BETWEEN 0 AND 1000"]}
COUNTED = f"SELECT id, count(*) {BACK} AS s FROM t"
LAST = ibis.range_window(order_by="qty", preceding=2, following=0)


def _verify(query: Any, requires: Any = None, **kw: Any) -> sv.Report:
    if isinstance(query, str):
        kw["tables"] = {"t": SCHEMA}
    return sv.verify(query, requires=requires, **kw)


def _frames(exported: str) -> list[tuple[str, str]]:
    rows = read(exported).manifest["unexercised"]
    return [(r["key"], r["type"]) for r in rows if r.get("gap") == "ST-20"]


EXPORTED: dict[str, tuple[Any, Any, list[tuple[str, str]]]] = {
    "SQL": (COUNTED, BOUNDS, [("qty", "i64")]),
    "SQL, its own filter": (
        COUNTED.replace("FROM t", "FROM (SELECT * FROM t WHERE qty BETWEEN 0 AND 1000)"),
        None,
        [("qty", "i64")],
    ),
    "Ibis": (
        T.select("id", s=T.count().over(LAST)),
        {"t": [_.qty.between(0, 1000)]},
        [("qty", "i64")],
    ),
    "Ibis, its own filter": (
        T.filter(_.qty.between(0, 1000)).select("id", s=_.id.sum().over(LAST)),
        None,
        [("qty", "i64")],
    ),
    "a decimal": (f"SELECT id, min(d) {BACK} AS s FROM t", BOUNDS, [("qty", "i64")]),
    "descending, both ends": (
        "SELECT id, count(*) OVER (PARTITION BY g ORDER BY k DESC RANGE BETWEEN 2 PRECEDING"
        " AND 3 FOLLOWING) AS s FROM t",
        BOUNDS,
        [("k", "i32")],
    ),
    "two frames": (
        f"SELECT id, count(*) {BACK} AS s, max(id) {BACK} AS m, count(*) OVER (ORDER BY k RANGE"
        " BETWEEN CURRENT ROW AND 1 FOLLOWING) AS u FROM t",
        BOUNDS,
        [("qty", "i64"), ("k", "i32")],
    ),
    "a key that is a window's value": (
        "SELECT id, count(*) OVER (ORDER BY m RANGE BETWEEN 1 PRECEDING AND CURRENT ROW) AS u"
        f" FROM (SELECT id, max(qty) {BACK} AS m FROM t)",
        BOUNDS,
        [("computed column 1", "i64"), ("qty", "i64")],
    ),
    "in a subquery that drops it": (f"SELECT id FROM ({COUNTED})", BOUNDS, [("qty", "i64")]),
    "in a CASE": (
        f"SELECT id, CASE WHEN qty > 5 THEN count(*) {BACK} END AS s FROM t",
        BOUNDS,
        [("qty", "i64")],
    ),
}


@pytest.mark.parametrize("label", EXPORTED)
def test_a_bounded_frame_exports_and_reads_back_with_its_guard(label: str) -> None:
    query, requires, frames = EXPORTED[label]
    report = _verify(query, requires)
    exported = report.to_substrait()
    assert "sverify_raise" not in exported and RANGE_GUARD not in exported
    assert _frames(exported) == frames
    again = sv.Report.from_substrait(exported)
    assert again.verdict == report.verdict
    assert [str(i) for i in again.issues] == [str(i) for i in report.issues]
    assert again.internal_plan is not None and RANGE_GUARD in again.internal_plan
    first, second = (json.loads(x) for x in (exported, again.to_substrait()))
    for part in ("relations", "extensions", "extensionUrns"):
        assert first[part] == second[part]
    assert sv.Report.from_substrait(report.to_substrait("binary")).verdict == report.verdict


def test_postconditions_travel_with_a_guarded_plan() -> None:
    report = _verify(
        T.select("qty", s=T.count().over(LAST)),
        {"t": [_.qty.between(0, 1000)]},
        ensures=[_.qty >= 0, _.s >= 0],
    )
    again = sv.Report.from_substrait(report.to_substrait())
    assert [c.proved for c in again.ensures] == [c.proved for c in report.ensures] == [True, True]


@pytest.mark.parametrize("kind", ["filtered", "required"])
def test_an_export_whose_bound_is_taken_out_reads_back_unproved(kind: str) -> None:
    """The frame alone raises nothing in the model: the guard that the import puts back does."""
    query, requires, _frames = EXPORTED["SQL, its own filter" if kind == "filtered" else "SQL"]
    plan = json.loads(_verify(query, requires).to_substrait())

    def unfiltered(node: Any) -> Any:
        if isinstance(node, dict):
            if "filter" in node:
                return unfiltered(node["filter"]["input"])
            return {k: unfiltered(v) for k, v in node.items()}
        return [unfiltered(v) for v in node] if isinstance(node, list) else node

    if kind == "filtered":
        plan["relations"] = unfiltered(plan["relations"])
    else:
        [contract] = plan["advancedExtensions"]["optimization"]
        del contract["requires"]
    again = sv.Report.from_substrait(json.dumps(plan))
    assert again.verdict == "unproved"
    assert any(RANGE_GUARD in str(i) for i in again.issues), str(again)


def _exported_window() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """An export of `COUNTED` without its bound, its one projection and that one's window."""
    plan = json.loads(_verify(COUNTED, BOUNDS).to_substrait())
    del plan["advancedExtensions"]["optimization"][0]["requires"]
    [project] = [
        r["project"]
        for r in _substrait_ranges.rels(plan["relations"], "project")
        if "windowFunction" in r["project"]["expressions"][0]
    ]
    return plan, project, project["expressions"][0]["windowFunction"]


@pytest.mark.parametrize("bounds_type", [None, "BOUNDS_TYPE_UNSPECIFIED"])
def test_a_frame_without_a_bounds_type_is_guarded(bounds_type: str | None) -> None:
    """The checker and the engines' writers read it as a RANGE frame."""
    plan, _project, window = _exported_window()
    del window["boundsType"]
    if bounds_type:
        window["boundsType"] = bounds_type
    again = sv.Report.from_substrait(json.dumps(plan))
    assert again.verdict == "unproved"
    assert any(RANGE_GUARD in str(i) for i in again.issues), str(again)


@pytest.mark.parametrize("form", ["ifThen", "cast", "offsetExpr", "offsetExpr over rows"])
def test_a_frame_that_has_no_place_for_a_guard_is_not_read(form: str) -> None:
    plan, project, window = _exported_window()
    [value] = project["expressions"]
    why = "RANGE frame and an offset inside another expression"
    if form == "ifThen":
        yes = {"literal": {"boolean": True}}
        null = {"literal": {"null": window["outputType"]}}
        project["expressions"] = [{"ifThen": {"ifs": [{"if": yes, "then": value}], "else": null}}]
    elif form == "cast":
        cast = {"type": window["outputType"], "input": value}
        project["expressions"] = [
            {"cast": {**cast, "failureBehavior": "FAILURE_BEHAVIOR_THROW_EXCEPTION"}}
        ]
    else:
        why = "offsetExpr"
        window["lowerBound"] = {"preceding": {"offsetExpr": {"literal": {"i64": "2"}}}}
        if form == "offsetExpr over rows":
            window["boundsType"] = "BOUNDS_TYPE_ROWS"
    with pytest.raises(ValueError, match=why):
        sv.Report.from_substrait(json.dumps(plan))


@pytest.mark.parametrize(
    "query",
    [
        COUNTED,
        T.select("id", s=T.count().over(LAST)),
        f"SELECT id, CASE WHEN qty BETWEEN 0 AND 1000 THEN count(*) {BACK} END AS s FROM t",
        f"SELECT id FROM t QUALIFY qty BETWEEN 0 AND 1000 AND count(*) {BACK} > 1",
    ],
    ids=["SQL", "Ibis", "CASE", "QUALIFY"],
)
def test_an_unbounded_frame_is_not_exported(query: Any) -> None:
    """The last two were proved before #6399; the engine computes the bound on every row."""
    report = _verify(query, on_inferred="off")
    assert report.verdict == "unproved" and RANGE_GUARD in str(report)
    with pytest.raises(ExportError, match="not verified"):
        report.to_substrait()


def test_another_guard_is_still_refused() -> None:
    """`make_date`'s, though a bound on the month rules it out."""
    query = COUNTED.replace("AS s", "AS s, make_date(2024, qty, 1) AS m")
    report = _verify(query, {"t": ["qty BETWEEN 1 AND 12"]})
    assert report.verdict == "proved", str(report)
    with pytest.raises(ExportError, match="sverify_raise is not a function"):
        report.to_substrait()


def _edited(report: sv.Report, form: str) -> dict[str, Any]:
    """`report`'s plan with its guard in another form."""
    assert report.internal_plan is not None
    plan = json.loads(report.internal_plan)
    top = plan["relations"][0]["root"]["input"]["project"]
    guard = top["input"]["filter"]
    window = guard["input"]["project"]["expressions"][0]["windowFunction"]
    if form == "none":
        top["input"] = guard["input"]
    elif form == "other offset":
        window["lowerBound"]["preceding"]["offset"] = "3"
    elif form == "other key":
        window["sorts"][0]["expr"] = plan_json.field_ref(0)
    else:  # around the value, as the SQL lift wrote it before #6399
        [value, _one] = guard["condition"]["scalarFunction"]["arguments"]
        top["input"] = {"project": {"input": guard["input"], "expressions": [value["value"]]}}
    return plan


@pytest.mark.parametrize("form", ["none", "other offset", "other key", "around the value"])
def test_only_the_frames_own_guard_is_left_out(form: str) -> None:
    report = _verify(COUNTED, BOUNDS)
    report.internal_plan = json.dumps(_edited(report, form))
    why = "sverify_raise" if form == "around the value" else "RANGE frame .* without the check"
    with pytest.raises(ExportError, match=why):
        report.to_substrait()


def test_a_guard_that_rests_on_a_check_of_the_run_stays(monkeypatch) -> None:
    """An export has no run, so an issue that one of its checks covers counts as open."""
    report = _verify(COUNTED, BOUNDS)
    run = engine.run_checker

    def rests(args: Any, text: str, *more: Any, **kw: Any) -> Any:
        code, out, err = run(args, text, *more, **kw)
        if tuple(args) == ("--contract",):
            answer = json.loads(out)
            issue = {"kind": "raised", "expr": "s", "error": False, "assumed": False}
            answer["issues"].append({**issue, "rests_on": "overflow"})
            out = json.dumps(answer)
        return code, out, err

    monkeypatch.setattr(engine, "run_checker", rests)
    with pytest.raises(ExportError, match=r"bound over qty may leave.*requires="):
        report.to_substrait()


@pytest.mark.parametrize("name", ["duckdb", "polars"])
def test_null_keys_run_alike_after_the_round_trip(name: str) -> None:
    """A NULL key has no bound to compute, and its frame is the NULL rows, as Substrait has it."""
    report = _verify(COUNTED, {"t": ["qty IS NULL OR qty BETWEEN 0 AND 1000"]})
    again = sv.Report.from_substrait(report.to_substrait())
    rows = [(1, 1), (2, 3), (3, 3), (4, None), (5, None), (6, 900)]
    ids, keys = (pa.array(c, pa.int64()) for c in zip(*rows, strict=True))
    none = pa.nulls(len(rows), pa.int64())
    table = pa.table(
        {
            "id": ids,
            "qty": keys,
            "k": pa.nulls(len(rows), pa.int32()),
            "d": pa.nulls(len(rows), pa.decimal128(10, 2)),
        }
    ).append_column("g", none)
    con = engine.connect(name)
    engine.put_table(con, "t", table)
    got = sorted(tuple(r.values()) for r in again.run(con).to_pylist())
    assert got == [(1, 1), (2, 3), (3, 3), (4, 2), (5, 2), (6, 1)]


def test_a_plan_without_such_a_frame_is_left_alone() -> None:
    plan = json.loads(_verify("SELECT id FROM t WHERE qty > 1").internal_plan or "")
    inputs = substrait_export._project_inputs
    assert _substrait_ranges.with_guards(plan, inputs) == (plan, [])
    assert _substrait_ranges.without_guards(plan, inputs) == (plan, [])
