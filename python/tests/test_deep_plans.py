"""Plans of any depth and wide unions (#2769).

The plan walks keep their own stack (`_plan_read.objects`), and the writers
read a left-deep chain of `UNION ALL`s, as Ibis builds a wide union, as one
union of its leaves (`_plan_read.union_inputs`). So a plan nested deeper than
Python's recursion limit is read, and a union of a thousand inputs is written
and run on every engine.
"""

from __future__ import annotations

import functools
import json
import sys
from typing import Any

import ibis
import pytest

import sverify as sv
from _engines import PROFILED
from sverify import _plan_read, _support
from sverify._lean_eval import inline_tables
from sverify._run_schema import declared_columns
from sverify._user_text import plan_doubles
from sverify.counterexample import _plan_literals
from sverify.engine import connect, plan_json, written_plan
from sverify.ibis_substrait import to_substrait
from sverify.partition import _columns
from sverify.plan_json import Unsupported
from sverify.sql.core import UnionAll
from sverify.sql.core._base import Read, parse_plan, unchecked_slots

READ = {
    "read": {
        "namedTable": {"names": ["r"]},
        "baseSchema": {"names": ["x"], "struct": {"types": [{"i64": {}}]}},
    }
}


def _deep(depth: int) -> dict:
    """A filter chain `depth` relations deep over a read of `r`."""
    rel: dict = READ
    for i in range(depth):
        rel = {"filter": {"input": rel, "condition": {"literal": {"fp64": 1.5 + i}}}}
    return {"relations": [{"root": {"input": rel}}]}


def _set(op: str, *inputs: Any, **common: Any) -> dict:
    return {"set": {"inputs": list(inputs), "op": op, **common}}


ALL, DISTINCT = "SET_OP_UNION_ALL", "SET_OP_UNION_DISTINCT"


def test_each_plan_walk_reads_a_plan_deeper_than_pythons_stack():
    depth = 2 * sys.getrecursionlimit()
    plan = _deep(depth)
    _support.check(plan, "duckdb")
    assert list(_columns(plan)) == ["r"]
    assert list(declared_columns(plan)) == ["r"]
    assert len(_plan_literals([plan])["float"]) == depth
    assert len(plan_doubles(plan)) == depth
    inlined = inline_tables(_deep(depth), {"r": [(1,), (2,)]})
    assert not any("namedTable" in o for o in _plan_read.objects(inlined))


def test_a_left_deep_union_all_chain_is_read_as_its_leaves():
    a, b, c, d = ({"read": {"namedTable": {"names": [n]}}} for n in "abcd")
    chain = _set(ALL, _set(ALL, _set(ALL, a, b), c), d)["set"]
    assert _plan_read.union_inputs(chain) == [a, b, c, d]
    # Lean folds an n-ary SetRel from the left too.
    assert _plan_read.union_inputs(_set(ALL, _set(ALL, a, b, c), d)["set"]) == [a, b, c, d]
    deep = a
    for _ in range(3 * sys.getrecursionlimit()):
        deep = _set(ALL, deep, b)
    assert len(_plan_read.union_inputs(deep["set"])) == 3 * sys.getrecursionlimit() + 1


@pytest.mark.parametrize(
    ("first", "why"),
    [
        (_set(DISTINCT, {"read": {}}, {"read": {}}), "another operator"),
        (_set(ALL, {"read": {}}, {"read": {}}, common={"emit": {"outputMapping": [0]}}), "emit"),
    ],
)
def test_a_union_of_another_kind_keeps_its_node(first, why):
    rest = {"read": {"namedTable": {"names": ["z"]}}}
    assert _plan_read.union_inputs(_set(ALL, first, rest)["set"]) == [first, rest], why
    # Nor is a UNION DISTINCT's chain read flat, nor an input past the first.
    assert _plan_read.union_inputs(_set(DISTINCT, first, rest)["set"]) == [first, rest]
    right = _set(ALL, rest, rest)
    assert _plan_read.union_inputs(_set(ALL, rest, right)["set"]) == [rest, right]


def _lean_marks(r: Any) -> dict:
    """The marks Lean's `Rel.marksJson` writes for `r`: a union as its
    binary left fold."""
    from sverify.sql.core._base import inputs

    if isinstance(r, UnionAll):
        m = {"node": "UnionAll", "inputs": [_lean_marks(r.inputs[0]), _lean_marks(r.inputs[1])]}
        for x in r.inputs[2:]:
            m = {"node": "UnionAll", "inputs": [m, _lean_marks(x)]}
        return m
    return {"node": type(r).__name__, "inputs": [_lean_marks(k) for k in inputs(r)]}


def test_marks_of_a_wide_union_match_its_flat_node():
    t = ibis.table({"x": "int64"}, name="r")
    # As the checker writes it for an engine: Lean's left fold.
    plan = json.loads(written_plan(plan_json(connect(), ibis.union(t, t, t, t, distinct=False))))
    root = parse_plan(plan).root
    # Ibis's `union(*tables)` is a balanced tree, `(a ∪ b) ∪ (c ∪ d)`: the
    # first input's chain is read flat, a later input keeps its node.
    unions = [r for r in _rels(root) if isinstance(r, UnionAll)]
    assert [len(u.inputs) for u in unions] == [3, 2]
    slots = unchecked_slots(root, _lean_marks(root))
    assert sum(isinstance(r, Read) for r in _rels(root)) == 4
    assert all(id(r) in slots for r in _rels(root))
    with pytest.raises(ValueError, match="for another plan"):
        unchecked_slots(root, {"node": "UnionAll", "inputs": [{"node": "Read"}] * 4})


def _rels(r: Any) -> list[Any]:
    from sverify.sql.core._base import inputs

    out, todo = [], [r]
    while todo:
        x = todo.pop()
        out.append(x)
        todo.extend(inputs(x))
    return out


@pytest.mark.parametrize("engine", PROFILED)
def test_a_union_of_a_thousand_inputs_runs(engine):
    """A thousand-way `UNION ALL` chained left-deep, as Ibis's `describe`
    of a thousand columns builds it: one level per input (#2760, #2769)."""
    t = ibis.memtable({"x": [0, 1]})
    branches = [t.mutate(k=ibis.literal(i, type="int64")) for i in range(1000)]
    chain = functools.reduce(lambda a, b: a.union(b, distinct=False), branches)
    report = sv.verify(chain, on_inferred="warn")
    out = report.run(connect(), engine)
    assert out.num_rows == 2000
    assert sorted(set(out.column("k").to_pylist())) == list(range(1000))


def test_an_expression_above_twenty_left_joins_is_checked():
    """The loose form of a left join holds its left side once (`Rel.loose`). Held twice,
    the checker's time tripled with every join: 70 s at 14 of them (#6378)."""
    n = 20
    tables = {"t": {"id": "int64", "v": "int64"}}
    tables |= {f"r{i}": {"id": "int64", "x": "int64"} for i in range(n)}
    joins = " ".join(f"LEFT JOIN r{i} ON t.id = r{i}.id" for i in range(n))
    report = sv.verify(f"SELECT t.id, t.v + r0.x AS s FROM t {joins}", tables=tables)
    assert [i.kind for i in report.issues] == ["overflow"]


def _steps(n: int, step: Any) -> ibis.Table:
    t = ibis.table({"id": "int64", "k": "int64"}, name="t")
    return functools.reduce(step, range(n), t.select("id", z=t.k.cast("float64")))


@pytest.mark.parametrize(
    "step",
    [
        pytest.param(lambda q, i: q.filter(q.id > -i), id="handed on"),
        pytest.param(lambda q, i: q.rename(z="y") if i % 2 else q.rename(y="z"), id="renamed"),
        pytest.param(lambda q, i: q.mutate(z=q.z * 0.5), id="computed"),
    ],
)
def test_a_double_column_goes_through_400_steps(step):
    """#6745: `exact` followed the column with a call per step and ended in a
    RecursionError."""
    assert to_substrait(_steps(400, step))["relations"][0]["root"]["names"] == ["id", "z"]


def test_a_pipeline_past_pythons_stack_is_refused():
    with pytest.raises(Unsupported, match="more steps than fit in one plan"):
        to_substrait(_steps(sys.getrecursionlimit(), lambda q, i: q.filter(q.id > -i)))
