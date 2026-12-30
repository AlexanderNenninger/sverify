"""sverify's own proposers (`sverify.proposers`, #2247): one interface for
the inference's bounds and the counterexample search."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import ibis
import pytest

import sverify as sv
from sverify import counterexample, proposers
from sverify.counterexample import Counterexample
from sverify.errors import PluginConflictError, SverifyWarning
from sverify.proposers import INFER, SEARCH, Confirmation, Kind, Obligation, Proposal, Script, Step

ORDERS = {"orders": ibis.schema({"id": "!int64", "amount": "int64"})}


def test_the_built_in_proposers_are_listed():
    found = proposers.proposers()
    assert found["infer"] is INFER and found["search"] is SEARCH
    assert INFER.kinds == ("precondition",) and SEARCH.kinds == ("counterexample",)


def test_infer_proposes_conditions_unconfirmed():
    needs = [
        {"table": "orders", "col": 1, "lo": "0", "hi": None},
        {"table": "orders", "col": 1, "not_null": True},
        {"table": "missing", "col": 0, "lo": "0", "hi": None},
    ]
    p = INFER.propose(Obligation("precondition", ORDERS, {"needs": needs}))
    assert p is not None and p.proposer == "infer" and p.verdict is None
    assert list(p.value) == ["orders"]
    assert [c.column for c in p.value["orders"]] == ["amount", "amount"]


def test_infer_has_nothing_for_no_bounds():
    assert INFER.propose(Obligation("precondition", ORDERS, {"needs": []})) is None


def test_search_proposals_come_confirmed(monkeypatch):
    seen = {}
    hit = Counterexample({"orders": [(1, -1)]}, [(-1,)], {"orders": ["id", "amount"], "": ["x"]})

    def search(schemas, **kw):
        seen.update(kw, schemas=schemas)
        return hit

    monkeypatch.setattr(counterexample, "search", search)
    p = SEARCH.propose(Obligation("counterexample", ORDERS, {"ensures": {}, "budget": 3}))
    assert (
        p is not None and p.value is hit and p.verdict == Confirmation("confirmed", ("Rel.eval",))
    )
    assert seen == {"ensures": {}, "budget": 3, "schemas": ORDERS}
    monkeypatch.setattr(counterexample, "search", lambda schemas, **kw: None)
    assert SEARCH.propose(Obligation("counterexample", ORDERS, {})) is None


# -- rewrites (#2245, rulings 428 and 429) ------------------------------------

T = ibis.table({"id": "int64", "g": "int64", "a": "int64"}, name="t")
DISTINCT_KEY = "DISTINCT on a key"


def _keyed(**kw):
    import sverify as sv

    return sv.verify(T.distinct(), requires={"t": [sv.unique("id")]}, **kw)


def _transform(report) -> dict:
    """The transformation as the checker reads it."""
    assert report._contract is not None
    return report._contract["transform"]


def _v(p: Proposal | None) -> Confirmation:
    """The proposal's verdict, which a rewrite always has."""
    assert p is not None and p.verdict is not None
    return p.verdict


def _distinct_path(report) -> tuple[int, ...]:
    """The path of the plan's DISTINCT: the first path at which the checker
    confirms the rule."""
    paths: list[tuple[int, ...]] = [()]
    for _ in range(4):
        for path in paths:
            verdict, _plan = proposers.confirm(report, Script((Step(path, DISTINCT_KEY),)))
            if verdict.ok:
                return path
        paths = [p + (i,) for p in paths for i in (0, 1)]
    raise AssertionError("no DISTINCT found")


class _Fixed:
    """A rewrite proposer that proposes what it is given."""

    name = "fixed"
    kinds: tuple[Kind, ...] = ("rewrite",)

    def __init__(self, value, seen=None):
        self.value, self.seen = value, seen

    def propose(self, obligation: Obligation) -> Proposal | None:
        if self.seen is not None:
            self.seen.append(obligation)
        return Proposal(self.name, self.value)


def test_a_rule_at_its_node_is_confirmed_by_replay():
    report = _keyed()
    path = _distinct_path(report)
    seen: list[Obligation] = []
    p = proposers.propose_rewrite(report, _Fixed(Script((Step(path, DISTINCT_KEY),)), seen))
    assert _v(p) == Confirmation("confirmed", ("replay",))
    assert p is not None and p.result != _transform(report)
    # What the proposer got: the plan as written, the rules, the request's keys.
    (ob,) = seen
    assert ob.kind == "rewrite" and ob.data["plan"] == _transform(report)
    assert DISTINCT_KEY in {r["name"] for r in ob.data["rules"]}
    assert ob.data["keys"]
    # The plan it gives, proposed with the script, is confirmed too.
    again = Script((Step(path, DISTINCT_KEY),), p.result)
    q = proposers.propose_rewrite(report, _Fixed(again))
    assert q is not None and _v(q).ok
    # Both are recorded on the report, in call order; the plan to run stays.
    rules = report.rewrites.rules
    assert report.rewrites.proposals == (p, q)
    assert report.rewrites.rules == rules
    back = sv.Report.from_json(report.to_json()).rewrites.proposals
    assert [(b.proposer, b.verdict, b.value, b.result) for b in back] == [
        (x.proposer, x.verdict, None, None) for x in (p, q)
    ]


def test_a_confirmed_plan_reads_back_as_the_plan_replayed():
    # The rewrite empties the union's first branch; the plan `--confirm`
    # answers types it as the other branch's doubles, so the SUM stays a
    # double SUM (#4260).
    import pyarrow as pa

    import sverify as sv

    tables = {n: ibis.table({"x": "!float64"}, name=n) for n in ("a", "b")}
    report = sv.verify(
        "SELECT SUM(x) AS s FROM (SELECT x FROM a WHERE x < 0 UNION ALL SELECT x FROM b)",
        tables=tables,
        requires={n: ["x >= 0", "x <= 100"] for n in tables},
    )
    script = Script((Step((0, 0), "filter the contract rules out"),))
    verdict, plan = proposers.confirm(report, script)
    assert verdict.ok, verdict.reason
    con = sv.connect()
    con.put("a", pa.table({"x": [2.5]}))
    con.put("b", pa.table({"x": [1.5]}))
    assert sv.engine.run_plan(con, json.dumps(plan)).to_pylist() == [{"s": 1.5}]


def test_a_script_that_does_not_apply_is_refused_with_the_plan_as_written():
    report = _keyed()
    path = _distinct_path(report)
    for script, why in [
        (Script((Step((), "no such rule"),)), "unknown rule"),
        (Script((Step((7, 7, 7), DISTINCT_KEY),)), "step 1 does not apply"),
        (Script((Step(path, "GROUP BY a key"),)), "step 1 does not apply"),
        (Script((Step(path, DISTINCT_KEY),) * 2), "step 2 does not apply"),
        (Script((Step(path, DISTINCT_KEY),) * 300), "past the limit"),
        (Script((Step(path, DISTINCT_KEY),), _transform(report)), "another plan"),
    ]:
        p = proposers.propose_rewrite(report, _Fixed(script))
        assert _v(p).code == "refused", script
        assert why in (_v(p).reason or ""), _v(p).reason
        assert _v(p).proved_by == ()
        assert p is not None and p.result is not None


def test_without_the_key_the_rule_does_not_apply():
    import sverify as sv

    report = sv.verify(T.distinct())
    p = proposers.propose_rewrite(report, _Fixed(Script((Step((), DISTINCT_KEY),))))
    assert _v(p).code == "refused"


def test_a_proposal_that_is_not_a_script_is_refused():
    report = _keyed()
    p = proposers.propose_rewrite(report, _Fixed(_transform(report)))
    assert _v(p).code == "refused" and "Script(steps=()" in (_v(p).reason or "")


A = ibis.table({"k": "int64", "x": "int64"}, name="a")
B = ibis.table({"k": "int64", "y": "int64"}, name="b")


def _join(first, second, on):
    """`first` joined to `second` on `on`, with `a`'s columns first."""
    import sverify as sv

    return sv.verify(first.join(second, on).select(A.k, A.x, B.y))


def test_a_bare_plan_is_confirmed_by_the_normal_form():
    report = _join(A, B, A.k == B.k)
    # The same plan: equal, so the replay's.
    same = proposers.propose_rewrite(report, _Fixed(Script((), _transform(report))))
    assert _v(same) == Confirmation("confirmed", ("replay",))
    # The join the other way round, its columns put back: the normal form's.
    swapped = _transform(_join(B, A, B.k == A.k))
    p = proposers.propose_rewrite(report, _Fixed(Script((), swapped)))
    assert _v(p) == Confirmation("confirmed", ("normal-form",))
    assert p is not None and p.result is not None
    # Another condition is another plan.
    other = _transform(_join(B, A, B.y == A.x))
    q = proposers.propose_rewrite(report, _Fixed(Script((), other)))
    assert _v(q).code == "refused" and "another plan" in (_v(q).reason or "")


def _with_schema(plan: dict, change: str) -> dict:
    """`plan`, reading its one table with another schema."""
    plan = copy.deepcopy(plan)

    def schemas(node: object) -> Iterator[dict]:
        if isinstance(node, dict):
            if "baseSchema" in node:
                yield node["baseSchema"]
            node = list(node.values())
        if isinstance(node, list):
            for v in node:
                yield from schemas(v)

    (schema,) = schemas(plan)
    types = schema["struct"]["types"]
    if change == "width":
        schema["names"].append("more")
        types.append(types[-1])
    elif change == "type":
        types[-1] = {"string": next(iter(types[-1].values()))}
    elif change == "nullability":
        types[-1] = {k: {**v, "nullability": "NULLABILITY_REQUIRED"} for k, v in types[-1].items()}
    elif change == "name":
        schema["names"][-1] = "other"
    return plan


@pytest.mark.parametrize("change", ["width", "type", "nullability", "name"])
@pytest.mark.parametrize("steps", [False, True], ids=["bare", "script"])
def test_a_plan_that_reads_its_table_with_another_schema_is_refused(change: str, steps: bool):
    """A read names its table only, so such a plan was confirmed (#5997)."""
    report = _keyed()
    script: tuple[Step, ...] = ()
    plan = _transform(report)
    if steps:
        script = (Step(_distinct_path(report), DISTINCT_KEY),)
        plan = proposers.confirm(report, Script(script))[1]
    verdict, _ = proposers.confirm(report, Script(script, _with_schema(plan, "none")))
    assert verdict == Confirmation("confirmed", ("replay",))
    verdict, _ = proposers.confirm(report, Script(script, _with_schema(plan, change)))
    assert verdict.code == "refused"
    assert "reads table t with another schema" in (verdict.reason or "")


def _retyped_type(ty: Any, old: str, new: str) -> Any:
    """The type `ty` with each `old` in it made `new`, a list's elements' among them."""
    if isinstance(ty, list):
        return [_retyped_type(t, old, new) for t in ty]
    if not isinstance(ty, dict):
        return ty
    return {new if k == old else k: _retyped_type(v, old, new) for k, v in ty.items()}


def _retyped(node: Any, old: str, new: str) -> Any:
    """`node` with each `old` type of a typed `NULL`, a constant list or a virtual table's schema
    made `new`."""
    if isinstance(node, list):
        return [_retyped(v, old, new) for v in node]
    if not isinstance(node, dict):
        return node

    out = {
        k: _retyped_type(v, old, new) if k in ("null", "list") else _retyped(v, old, new)
        for k, v in node.items()
    }
    if "virtualTable" in out:
        struct = out["baseSchema"]["struct"]
        out["baseSchema"]["struct"] = {**struct, "types": _retyped_type(struct["types"], old, new)}
    return out


@pytest.mark.parametrize(
    ("query", "new"),
    [
        ("SELECT x FROM (VALUES (CAST(1 AS BIGINT)), (2)) v(x)", "i32"),
        # The column is not in the result.
        ("SELECT COUNT(x) AS n FROM (VALUES (CAST(1 AS BIGINT))) v(x)", "i32"),
        # Another width alone (#6128).
        ("SELECT x FROM (VALUES ([CAST(1 AS BIGINT)]), ([CAST(2 AS BIGINT)])) v(x)", "i32"),
        ("SELECT id, CAST(NULL AS BIGINT) AS n FROM t", "i32"),
        ("SELECT id, CASE WHEN g > 0 THEN CAST(NULL AS BIGINT) END AS n FROM t", "i32"),
        ("SELECT id, CAST(NULL AS BIGINT) AS n FROM t", "string"),
        ("SELECT id, CASE WHEN g > 0 THEN CAST(NULL AS BIGINT) END AS n FROM t", "string"),
        # Within a list or a struct, also in a `CASE` or a call (#6306).
        ("SELECT id, CAST(NULL AS BIGINT[]) AS n FROM t", "i32"),
        ("SELECT id, CAST(NULL AS BIGINT[][]) AS n FROM t", "i32"),
        ("SELECT id, CAST(NULL AS STRUCT(a BIGINT, b VARCHAR)) AS n FROM t", "i32"),
        ("SELECT id, CAST(NULL AS STRUCT(a BIGINT[])[]) AS n FROM t", "i32"),
        ("SELECT id, CAST(NULL AS DOUBLE[]) AS n FROM t", "fp32"),
        ("SELECT id, CASE WHEN g > 0 THEN CAST(NULL AS BIGINT[]) END AS n FROM t", "i32"),
        ("SELECT id, COALESCE(CAST(NULL AS BIGINT[]), CAST(NULL AS BIGINT[])) AS n FROM t", "i32"),
        ("SELECT id, (CAST(NULL AS BIGINT[][]))[1] AS n FROM t", "i32"),
        ("SELECT id, (CAST(NULL AS BIGINT[]))[1] AS n FROM t", "i32"),
        ("SELECT id, (CAST(NULL AS DOUBLE[]))[1] AS n FROM t", "fp32"),
        ("SELECT id, unnest(CAST(NULL AS DOUBLE[])) AS n FROM t", "fp32"),
        ("SELECT x FROM (VALUES (CAST(NULL AS STRUCT(a BIGINT[])))) v(x)", "i32"),
        # A constant list states its type by its elements' tags.
        ("SELECT id, [CAST(1 AS BIGINT), 2] AS n FROM t", "i32"),
        ("SELECT id, [[CAST(1 AS BIGINT)]] AS n FROM t", "i32"),
    ],
)
def test_a_plan_that_gives_a_constant_another_type_is_refused(query: str, new: str):
    """Equal relations: a constant's type is only in the plan's schemas (#6088)."""
    report = sv.verify(query, tables={"t": T})
    plan = _transform(report)
    verdict, _ = proposers.confirm(report, Script((), plan))
    assert verdict == Confirmation("confirmed", ("replay",))
    other = _retyped(plan, "fp64" if new == "fp32" else "i64", new)
    assert other != plan
    verdict, _ = proposers.confirm(report, Script((), other))
    assert verdict.code == "refused"
    # The result's columns are compared first.
    assert re.search("another type for a (constant|column of the result)", verdict.reason or "")


@pytest.mark.parametrize("ty", ["DECIMAL(9,2)", "DECIMAL(9,2)[]", "STRUCT(a DECIMAL(9,2))"])
def test_a_plan_that_gives_a_null_another_precision_is_refused(ty: str):
    report = sv.verify(f"SELECT id, CAST(NULL AS {ty}) AS n FROM t", tables={"t": T})
    plan = _transform(report)
    other = json.loads(json.dumps(plan).replace('"precision": 9', '"precision": 10'))
    assert other != plan
    verdict, _ = proposers.confirm(report, Script((), other))
    assert verdict.code == "refused"


@pytest.mark.parametrize(
    ("query", "old", "new"),
    [
        # Two equal projections, each a column of the result.
        (
            "SELECT u.n, v.m FROM (SELECT id, CAST(NULL AS BIGINT[]) AS n FROM t) u "
            "FULL JOIN (SELECT id, CAST(NULL AS BIGINT[]) AS m FROM t) v ON u.id = v.id",
            "i64",
            "i32",
        ),
        # The other `NULL` of a `CASE` has the wider type, or one of another kind.
        (
            "SELECT id, CASE WHEN g > 0 THEN CAST(NULL AS INT[]) END AS n FROM t",
            "i32",
            "i64",
        ),
        (
            "SELECT id, CASE WHEN g > 0 THEN CAST(NULL AS BIGINT) END AS n FROM t",
            "i64",
            "string",
        ),
    ],
)
def test_one_of_two_nulls_with_another_type_is_refused(query: str, old: str, new: str):
    report = sv.verify(query, tables={"t": T})
    plan = _transform(report)

    count = len(_nulls(plan))
    assert count == 2
    for i in range(count):
        other = json.loads(json.dumps(plan))
        null = _nulls(other)[i]
        null["null"] = _retyped_type(null["null"], old, new)
        assert other != plan
        verdict, _ = proposers.confirm(report, Script((), other))
        assert verdict.code == "refused", i


def _nulls(node: Any) -> list[dict[str, Any]]:
    """The typed `NULL`s of a plan, in its order."""
    if isinstance(node, list):
        return [n for v in node for n in _nulls(v)]
    if not isinstance(node, dict):
        return []
    return ([node] if "null" in node else []) + [n for v in node.values() for n in _nulls(v)]


def _sql(query: str) -> sv.Report:
    return sv.verify(query, tables={"t": T})


@pytest.mark.parametrize("ty", ["BIGINT[]", "DOUBLE[]", "STRUCT(a BIGINT)", "BIGINT[][]"])
@pytest.mark.parametrize(
    "proposed",
    [
        "SELECT id, n FROM (SELECT CAST(NULL AS {ty}) AS n, id FROM t) q",
        "SELECT id, n FROM (SELECT id, CAST(NULL AS {ty}) AS n, 1 AS k FROM t) q",
    ],
)
def test_the_result_has_its_types_in_a_projection_of_another_shape(ty: str, proposed: str):
    """The result's columns are compared, whatever the proposed plan projects below (#6306)."""
    report = _sql(f"SELECT id, CAST(NULL AS {ty}) AS n FROM t")
    narrow = ty.replace("BIGINT", "INT").replace("DOUBLE", "FLOAT")
    same, other = (_transform(_sql(proposed.format(ty=t))) for t in (ty, narrow))
    verdict, _ = proposers.confirm(report, Script((), other))
    assert verdict.code == "refused"
    assert "another type for a column of the result" in (verdict.reason or "")
    verdict, plan = proposers.confirm(report, Script((), same))
    assert verdict.code == "confirmed"
    # The plan it returns has the type too: it had a `NULL` of `BIGINT`.
    assert {k for n in _nulls(plan) for k in n["null"]} == {"struct" if "STRUCT" in ty else "list"}


@pytest.mark.parametrize("narrow", ["INT", "SMALLINT"])
def test_a_list_built_from_a_constant_of_another_type_is_refused(narrow: str):
    query = "SELECT array_agg(n ORDER BY id) AS n FROM (SELECT id, CAST(1 AS {ty}) AS n FROM t) q"
    report = _sql(query.format(ty="BIGINT"))
    assert proposers.confirm(report, Script((), _transform(report)))[0].code == "confirmed"
    other = _transform(_sql(query.format(ty=narrow)))
    assert proposers.confirm(report, Script((), other))[0].code == "refused"


def test_a_scalar_subquerys_type_is_compared():
    query = "SELECT id, (SELECT CAST(NULL AS {ty}[]) FROM t LIMIT 1) AS n FROM t"
    report = _sql(query.format(ty="BIGINT"))
    assert proposers.confirm(report, Script((), _transform(report)))[0].code == "confirmed"
    other = _transform(_sql(query.format(ty="INT")))
    assert proposers.confirm(report, Script((), other))[0].code == "refused"


def test_a_masked_read_keeps_its_columns_types_in_place():
    """A proposal may mask a read's columns, which shifts those after it (#6306)."""
    t = ibis.table({"id": "int64", "g": "int64", "xs": "array<int64>"}, name="t")
    query = "SELECT id, CAST(NULL AS {ty}[]) AS n FROM t"
    report = sv.verify(query.format(ty="BIGINT"), tables={"t": t})

    def masked(ty: str) -> dict[str, Any]:
        """The projection over `id` and `g` alone, where the `NULL` stands third, as `xs` does."""
        plan = _transform(sv.verify(query.format(ty=ty), tables={"t": t}))
        project = plan["relations"][0]["root"]["input"]["project"]
        project["input"]["read"]["projection"] = {
            "select": {"structItems": [{"field": 0}, {"field": 1}]}
        }
        [null] = [e for e in project["expressions"] if "literal" in e]
        project["expressions"] = [null]
        project["common"]["emit"]["outputMapping"] = [0, 2]
        return plan

    verdict, _ = proposers.confirm(report, Script((), masked("INT")))
    assert "another type for a column of the result" in (verdict.reason or "")
    verdict, _ = proposers.confirm(report, Script((), masked("BIGINT")))
    assert "another type" not in (verdict.reason or "")


def test_an_unnested_integer_is_a_bigint_whatever_its_list_states():
    """So the result's type stays, and the plan is confirmed (ruling 114)."""
    query = "SELECT id, unnest(CAST(NULL AS {}[])) AS n FROM t"
    report, narrow = _sql(query.format("BIGINT")), _sql(query.format("INT"))
    assert report.output["n"] == narrow.output["n"]
    assert proposers.confirm(report, Script((), _transform(narrow)))[0].code == "confirmed"


def _retype(node: Any, key: str, old: str, new: str) -> Any:
    """`node` with the type `old` as `new` in each member `key`."""
    if isinstance(node, list):
        return [_retype(v, key, old, new) for v in node]
    if not isinstance(node, dict):
        return node
    return {
        k: json.loads(json.dumps(v).replace(f'"{old}"', f'"{new}"'))
        if k == key
        else _retype(v, key, old, new)
        for k, v in node.items()
    }


@pytest.mark.parametrize(
    "query",
    [
        "SELECT id, COALESCE(CAST(NULL AS BIGINT[]), CAST(NULL AS BIGINT[])) AS n FROM t",
        "SELECT array_agg(n ORDER BY id) AS n FROM (SELECT id, CAST(1 AS BIGINT) AS n FROM t) q",
    ],
)
def test_the_arguments_decide_a_calls_type(query: str):
    """A run derives a call's type from its arguments, not from its `outputType` (#6306)."""
    report = _sql(query)
    plan = _transform(report)
    stated = _retype(plan, "outputType", "i64", "i32")
    assert stated != plan
    assert proposers.confirm(report, Script((), stated))[0].code == "confirmed"
    narrow = _transform(_sql(query.replace("BIGINT", "INT")))
    lies = _retype(narrow, "outputType", "i32", "i64")
    assert proposers.confirm(report, Script((), lies))[0].code == "refused"


def test_two_columns_that_swap_their_types_are_refused():
    query = (
        "SELECT u.n, v.m FROM (SELECT id, CAST(NULL AS BIGINT[]) AS n FROM t) u "
        "FULL JOIN (SELECT id, CAST(NULL AS INT[]) AS m FROM t) v ON u.id = v.id"
    )
    report = sv.verify(query, tables={"t": T})
    plan = _transform(report)
    assert proposers.confirm(report, Script((), plan))[0].code == "confirmed"
    swap = {"i32": "i64", "i64": "i32"}

    def go(node: Any) -> Any:
        if isinstance(node, list):
            return [go(v) for v in node]
        if not isinstance(node, dict):
            return node
        if "null" in node:
            old = next(k for k in swap if k in node["null"]["list"]["type"])
            return {**node, "null": _retyped_type(node["null"], old, swap[old])}
        return {k: go(v) for k, v in node.items()}

    other = go(plan)
    assert other != plan
    assert proposers.confirm(report, Script((), other))[0].code == "refused"


def test_a_plan_that_gives_a_list_in_the_result_another_type_is_refused():
    """A list of FLOATs beside one of DOUBLEs, where no constant's entry differs (#6188)."""
    query = "SELECT array_agg(x ORDER BY id) AS xs FROM (SELECT id, 0.5::FLOAT AS x FROM t) u"
    report = sv.verify(query, tables={"t": T})
    plan = _transform(report)
    verdict, _ = proposers.confirm(report, Script((), plan))
    assert verdict == Confirmation("confirmed", ("replay",))
    other = json.loads(json.dumps(plan).replace("fp32", "fp64"))
    assert other != plan
    verdict, _ = proposers.confirm(report, Script((), other))
    assert verdict.code == "refused"
    assert "another type for a column of the result" in (verdict.reason or "")


def test_a_proposer_that_fails_or_hangs_leaves_nothing():
    import time

    class Crash(_Fixed):
        def propose(self, obligation: Obligation) -> Proposal | None:
            raise RuntimeError("boom")

    class Slow(_Fixed):
        def propose(self, obligation: Obligation) -> Proposal | None:
            time.sleep(2)
            return None

    report = _keyed()
    assert proposers.propose_rewrite(report, Crash(None)) is None
    assert proposers.propose_rewrite(report, Slow(None), timeout=0.1) is None
    assert proposers.propose_rewrite(report, _Fixed(None)) is not None  # a value, refused
    # Only the proposal with a verdict is recorded.
    assert [_v(x).code for x in report.rewrites.proposals] == ["refused"]


def test_a_proposer_of_another_kind_is_refused():
    with pytest.raises(ValueError, match="does not propose rewrites"):
        proposers.propose_rewrite(_keyed(), INFER)


def test_an_observation_that_keeps_the_order_refuses_a_script():
    import warnings

    import sverify as sv

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        report = _keyed(ensures=[sv.equivalent(rows="sequence")])
    p = proposers.propose_rewrite(report, _Fixed(Script((Step((), DISTINCT_KEY),))))
    assert _v(p).code == "refused"
    assert "order of rows" in (_v(p).reason or "")


def test_a_report_writes_its_proposals_only_where_it_has_some():
    """`rewrites.proposals` in the report's JSON: absent without a proposal,
    so a report writes what it wrote before, and read back with each verdict
    and neither the script nor the plan (#2245). Needs no checker."""
    jsonschema = pytest.importorskip("jsonschema")
    here = Path(__file__).resolve().parent
    schema = json.loads(
        (Path(sv.__file__).resolve().parent / "schemas" / "report.schema.json").read_text()
    )
    report = sv.Report.from_json(
        (here / "formats" / "0.10.0" / "report" / "proved.json").read_text()
    )
    assert report.rewrites.proposals == ()
    assert "proposals" not in json.loads(report.to_json())["rewrites"]
    refused = Confirmation("refused", reason="step 1 does not apply where the script puts it")
    confirmed = Confirmation("confirmed", ("replay", "normal-form"))
    # Recorded by hand: `propose_rewrite` needs the checker, this test none.
    report._proposals += [
        Proposal("a", Script((Step((0,), DISTINCT_KEY),)), refused, {"plan": 1}),
        Proposal("b", Script(()), confirmed, {"plan": 2}),
    ]
    doc = json.loads(report.to_json())
    jsonschema.validate(doc, schema)
    assert doc["rewrites"]["proposals"] == [
        {
            "proposer": "a",
            "code": "refused",
            "proved_by": [],
            "reason": refused.reason,
            "bound": None,
        },
        {
            "proposer": "b",
            "code": "confirmed",
            "proved_by": ["replay", "normal-form"],
            "reason": None,
            "bound": None,
        },
    ]
    back = sv.Report.from_json(doc)
    assert back.rewrites.proposals == (Proposal("a", None, refused), Proposal("b", None, confirmed))
    assert json.loads(back.to_json())["rewrites"] == doc["rewrites"]


def test_a_timestamp_bound_in_the_last_year_keeps_its_microseconds():
    """The Ibis text states the bound the SQL does, to the microsecond (X45)."""
    from datetime import datetime, timedelta

    from sverify.conditions import label
    from sverify.proposers import _EPOCH, _bound_conditions

    last = datetime(9999, 12, 31, 23, 59, 59, 500_000)
    lo = (last - _EPOCH) // timedelta(microseconds=1)
    (c,) = _bound_conditions("ts", ibis.dtype("timestamp"), lo, None)
    assert "9999-12-31 23:59:59.500000" in str(c)
    assert label(c) == "_.ts.isnull() | (_.ts >= datetime(9999, 12, 31, 23, 59, 59, 500000))"


class _Installed:
    """An entry point of `sverify.proposers` loading `value`, or raising it."""

    def __init__(self, name: str, value: object, target: str) -> None:
        self.name, self.value, self._loaded = name, target, value

    def load(self) -> object:
        if isinstance(self._loaded, Exception):
            raise self._loaded
        return self._loaded


def test_a_broken_proposer_leaves_the_others_named(monkeypatch: pytest.MonkeyPatch):
    """Z75: it warns, and only its own name is refused."""
    ok = _Fixed(None)
    eps = [
        _Installed("broken", ImportError("no module named acme"), "acme:P"),
        _Installed("ok", ok, "ok:P"),
    ]
    monkeypatch.setattr(proposers, "entry_points", lambda group: eps)
    with pytest.warns(SverifyWarning, match="'broken' .*did not load: no module named acme"):
        found = proposers.proposers()
    assert found["ok"] is ok and "broken" not in found
    with pytest.warns(SverifyWarning), pytest.raises(PluginConflictError, match="did not load"):
        proposers.propose_rewrite(None, "broken")


def test_two_proposers_of_one_name_are_neither(monkeypatch: pytest.MonkeyPatch):
    """Z76: not the first one enumerated; one target twice is one proposer."""
    a, b = _Fixed(None), _Fixed(None)
    eps = [
        _Installed("twice", a, "a:P"),
        _Installed("twice", b, "b:P"),
        _Installed("same", a, "a:P"),
        _Installed("same", a, "a:P"),
    ]
    monkeypatch.setattr(proposers, "entry_points", lambda group: eps)
    with pytest.warns(SverifyWarning, match="both register the proposer 'twice'"):
        found = proposers.proposers()
    assert "twice" not in found and found["same"] is a
    with pytest.warns(SverifyWarning), pytest.raises(PluginConflictError, match="'twice'"):
        proposers.propose_rewrite(None, "twice")


def test_a_rewrite_proposer_cannot_edit_the_report(monkeypatch: pytest.MonkeyPatch):
    """Z14: it gets copies, also where it then fails."""
    rules = [{"name": "r"}]
    monkeypatch.setattr(proposers, "_table", lambda flag: rules)
    contract = {"transform": {"relations": []}, "keys": {"t": [[0]]}}
    report = SimpleNamespace(
        _contract=copy.deepcopy(contract), inputs={"t": ibis.schema({"a": "int64"})}
    )

    class Edits:
        name = "edits"
        kinds: tuple[Kind, ...] = ("rewrite",)

        def propose(self, obligation: Obligation) -> None:
            obligation.data["plan"]["relations"].append("mine")
            obligation.data["keys"]["t"].clear()
            obligation.data["rules"].clear()
            obligation.schemas.clear()  # type: ignore[attr-defined]
            raise RuntimeError("and then fails")

    assert proposers.propose_rewrite(report, Edits()) is None
    assert report._contract == contract and list(report.inputs) == ["t"]
    assert rules == [{"name": "r"}]


def test_a_keyword_column_is_named_by_subscript():
    """`_.class` is no Python: a column named like a keyword is `_["class"]`
    (#4354, T27)."""
    from sverify._text_conditions import names

    assert names("class") == ("_['class']", '"class"')
    assert names("amount")[0] == "_.amount"


@pytest.mark.parametrize("dtype", ["int8", "int16", "int32", "int64"])
def test_a_bound_beside_the_types_limit_stays_inside_the_type(dtype):
    """Rounded, a bound next to the limit lies past it, where no value of the type
    meets it, and 2**63 can't be read back (#5258)."""
    t = ibis.dtype(dtype)
    least, top = t.bounds.lower, t.bounds.upper
    for lo in (top - 1, top):
        (c,) = proposers._bound_conditions("i", t, lo, None)
        assert c.endswith(f'"i" >= {lo}')
    for hi in (least, least + 1):
        (c,) = proposers._bound_conditions("i", t, None, hi)
        assert c.endswith((f'"i" <= {hi}', f'"i" < {hi + 1}'))
    assert proposers._bound_conditions("i", t, top + 1, None) == []
    assert proposers._bound_conditions("i", t, None, least - 1) == []


def test_verify_reports_an_overflow_whose_bound_is_the_largest_bigint():
    """It raised a `ConditionError` on its own condition (#5258)."""
    top = 2**63 - 1
    report = sv.verify(f"SELECT {top} + ({top} - i) AS c FROM t", tables={"t": {"i": "int64"}})
    assert report.verdict == sv.Verdict.UNPROVED
    assert f'"i" >= {top}' in [n.sql.removeprefix('"i" IS NULL OR ') for n in report.needs]
