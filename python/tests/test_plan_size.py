"""The SQL sverify writes stays within `sverify_dev.plan_size.BOUND` of the
plan it was given, for every verified coverage case and catalogue query, in
every SQL dialect (#821)."""

import json
from typing import Any

import ibis
import pytest

from _repo import needs_repo
from sverify.engine import connect, plan_json, written_plan
from sverify.sql import to_sql
from sverify.sql.core import Aggregate, expr_kind, kinds, parse_plan
from sverify_dev.plan_size import BOUND, over, plan_nodes, plan_windows, sizes, sql_size, sql_sorts


@pytest.mark.slow
@needs_repo
def test_written_sql_is_bounded():
    ss = sizes()
    assert len({s.dialect for s in ss}) == 3
    bad = [f"{s.source} {s.label} ({s.dialect}): {'; '.join(w)}" for s in ss if (w := over(s))]
    assert not bad, f"over {BOUND}:\n" + "\n".join(bad)


def test_measures():
    plan = {"relations": [{"root": {"input": {"project": {
        "input": {"read": {"baseSchema": {"names": ["a", "b"]}}},
        "expressions": [{"scalarFunction": {"arguments": [
            {"value": {"selection": {}}}, {"value": {"literal": {"i64": "1"}}}]}}],
    }}}}]}  # fmt: skip
    # project, read, its two columns, the call and its two arguments
    assert plan_nodes(plan) == 7
    tokens, depth = sql_size("SELECT CASE WHEN a THEN CASE WHEN b THEN 1 END END FROM t", "duckdb")
    assert depth == 2
    assert tokens == 14


def test_sorts_and_windows():
    assert sql_sorts("SELECT ROW_NUMBER() OVER (ORDER BY a) FROM t ORDER BY b", "duckdb") == (2, 1)
    window = {"windowFunction": {"sorts": [{}]}}
    rel = {"window": {"windowFunctions": [{}, {}]}}
    assert plan_windows({"project": {"expressions": [window, window]}, "input": rel}) == 4


T = ibis.table(
    {"k": "int64", "x": "int64", "y": "int64", "s": "string", "ts": "timestamp"}, name="t"
)
KEEP = T.y != 0
_MONTH = T.ts.truncate("M") + ibis.interval(months=1)
#: A filtered `SUM`'s argument and filter, whether binding makes columns of the argument's
#: parts, and ceilings on the SQL's length on DuckDB and Spark, about twice what is written.
#: A guard reads its argument several times, so an unbound one grows with each nesting: the
#: date took 58,524 and 66,023 characters where a filtered argument was left unbound (#5315).
FILTERED: dict[str, tuple[Any, Any, bool, int, int]] = {
    "short": (T.x // T.y, KEEP, False, 2_500, 4_500),
    "long": (((T.x // T.y + 1) * 3 - 2) * 5 + 7, KEEP, True, 4_000, 6_000),
    "date": ((_MONTH + ibis.interval(days=1)).day(), KEEP, True, 14_000, 15_000),
    "long filter": (
        ((T.x // T.y + 1) * 3 - 2) * 5 + 7,
        KEEP & (_MONTH.day() == 1) & T.s.upper().contains("A"),
        True,
        95_000,
        106_000,
    ),
}


def _measure(plan: dict) -> tuple[dict, dict]:
    """The plan's aggregate and its one measure."""
    rel = plan["relations"][0]["root"]["input"]
    while "aggregate" not in rel:
        rel = next(iter(rel.values()))["input"]
    return rel["aggregate"], rel["aggregate"]["measures"][0]


def _arg_kind(plan: dict) -> Any:
    """The kind of the one measure's argument, over the columns below the aggregate."""
    node: Any = parse_plan(plan).root
    while not isinstance(node, Aggregate):
        node = node.input
    return expr_kind(node.measures[0].arg, kinds(node.input))


@pytest.mark.parametrize("case", FILTERED)
def test_a_filtered_argument_is_bound_under_its_filter(case: str) -> None:
    """Binding moves a long argument of a filtered measure below the aggregate, under the
    filter, and the measure keeps a filter (#5315, ruling 531). The checker writes the plan
    unbound where the bound one does not parse back, so the plan is looked at, not only its
    size."""
    arg, keep, bound, duckdb, spark = FILTERED[case]
    con = connect()
    plans = {
        where is not None: json.loads(
            written_plan(plan_json(con, T.group_by("k").aggregate(v=arg.sum(where=where))))
        )
        for where in (keep, None)
    }
    aggregate, measure = _measure(plans[True])
    call = measure["measure"]
    assert "filter" in measure
    assert ("selection" in call["arguments"][0]["value"]) == bound
    if bound:
        assert "selection" in measure["filter"] and "ifThen" in json.dumps(aggregate["input"])
    # The argument has the kind it has without the filter.
    assert _arg_kind(plans[True]) == _arg_kind(plans[False])
    sizes = {d: len(to_sql(plans[True], dialect=d)) for d in ("duckdb", "spark")}
    assert sizes["duckdb"] <= duckdb and sizes["spark"] <= spark, sizes


def test_a_product_under_a_filter_is_computed_once():
    """The product of two doubles tests its operands and a `SUM` of doubles reads it three
    times. Under a filter those readings share a column as they do without one, and the `CASE`
    the lowering writes itself isn't taken for a filter (#5315)."""
    t = ibis.table({"k": "int64", "a": "float64", "b": "float64", "c": "float64"}, name="t")
    con, size = connect(), {}
    for where in (None, t.k > 5):
        plan = plan_json(con, t.group_by("k").aggregate(v=((t.a - t.b) * t.c).sum(where=where)))
        for d in ("duckdb", "spark"):
            size[d, where is None] = len(to_sql(json.loads(written_plan(plan)), dialect=d))
    for d in ("duckdb", "spark"):
        assert size[d, True] <= 9_000, size
        assert size[d, False] <= 2 * size[d, True], size


def test_a_masked_boolean_does_not_undo_the_binding():
    """The parser reads a boolean `CASE` as evaluating its branches on every row, so a boolean
    under a filter's mask doesn't parse back and the whole plan would be written unbound (#5315).
    A repeated boolean stays in the arguments, and a filtered measure of a boolean as it is."""
    seen = (T.x == 1) | (T.x == 2)
    parts: list[Any] = [ibis.ifelse(seen & (T.y == i), T.y, 0) for i in range(8)]
    amounts = {f"v{i}": part.sum(where=T.s == "a") for i, part in enumerate(parts)}
    amounts["any"] = (T.y > 3).any(where=T.s == "a")
    written = written_plan(plan_json(connect(), T.group_by("k").aggregate(**amounts)))
    rel = json.loads(written)["relations"][0]["root"]["input"]
    while "aggregate" not in rel:
        rel = next(iter(rel.values()))["input"]
    read = [
        "selection" in m["measure"]["arguments"][0]["value"] for m in rel["aggregate"]["measures"]
    ]
    assert read == [True] * 8 + [False]


def test_a_filtered_zoned_time_keeps_the_other_arguments_bound():
    """The parser refuses a `CASE` with a zoned time and a NULL branch, so such an argument stays
    in its measure. Masked, it would undo the binding of the whole plan (#5493)."""
    schema = {"k": "int64", "y": "int64", "ts": "timestamp", "a": "timestamp('UTC')"}
    t = ibis.table({**schema, "b": "timestamp('UTC')"}, name="t")
    day = (t.ts.truncate("M") + ibis.interval(months=1) + ibis.interval(days=1)).day()
    zoned: Any = ibis.coalesce(t.a, t.b)
    bound = {}
    for where in (t.y != 0, None):
        query = t.group_by("k").aggregate(v=day.sum(where=t.y != 0), z=zoned.max(where=where))
        rel = json.loads(written_plan(plan_json(connect(), query)))["relations"][0]["root"]["input"]
        while "aggregate" not in rel:
            rel = next(iter(rel.values()))["input"]
        bound[where is None] = [
            "selection" in m["measure"]["arguments"][0]["value"]
            for m in rel["aggregate"]["measures"]
        ]
    assert bound == {True: [True, True], False: [True, False]}
