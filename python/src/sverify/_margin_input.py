"""A margin check's input, run once and read by the check and by the run (#2792).

A margin check (`Rel.marginCheck`) evaluates the input `r` of the double sum it
checks in a statement of its own. Where `r` holds open choices (`open_choices`:
a `LIMIT` or a window over ties), that statement and the run may each choose
differently, and the check's count says nothing about the run's sums. Run once
into a table, `r` has one value, which both read. `Rel.allowed_substRead`
(`analysis/Sverify/Analysis/Refines.lean`) proves the run's result one the plan
allows: each read of the table is an aggregate's input (`Rel.readsUnordered`),
and an aggregate reads its input in any order, so the run needs no ordinal.

A window's margin check sums over the window directly above `r`, which reads
its input's order (ruling 307): it has no shared input here, and its run keeps
the ordinal (`Report._run_rows`).
"""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa


@dataclass
class _Input:
    """One relation the run and its checks read from a table: its plan, and
    the bodies of the JSON aggregates whose input it is."""

    rel: Any
    plan: str
    bodies: list[dict] = field(default_factory=list)


@dataclass
class Shared:
    """A run's plan and its margin checks with each shared input read from
    a table of its own (`share`), once `fill` has run the inputs."""

    run: dict
    checks: dict[int, dict]
    """Per margin check, by `id` of its entry in `Report._margin_checks`, its plan."""
    inputs: dict[str, _Input]
    """Per table name, the input it holds."""

    def fill(self, con: Any, run: Any) -> bool:
        """Run each input once (`run(plan) -> pa.Table`), add it to `con`, and
        point each aggregate that reads it at it. False, with no table read,
        where a table's columns are not of the kinds the input's are (an engine
        widened a type): the caller keeps the ordinal."""
        from sverify.sql.core import kinds, lean_kinds
        from sverify.sql.core._base import _Parser

        reads = {}
        for name, inp in self.inputs.items():
            table: pa.Table = run(inp.plan)
            read = _read(name, table.schema)
            got = _Parser({}).rel(read)
            if kinds(got) != kinds(inp.rel) or lean_kinds(got) != lean_kinds(inp.rel):
                return False
            con.put(name, table)
            reads[name] = read
        for name, read in reads.items():
            for body in self.inputs[name].bodies:
                body["input"] = read
        return True

    def drop(self, con: Any) -> None:
        """Remove the tables `fill` added from `con`."""
        for name in self.inputs:
            con.drop(name)

    @property
    def plan(self) -> str:
        return json.dumps(self.run)

    def check(self, chk: dict) -> str | None:
        """Check `chk`'s plan over the shared tables, or None: not shared."""
        plan = self.checks.get(id(chk))
        return None if plan is None else json.dumps(plan)


def _summed(plan: dict) -> dict | None:
    """The body of the aggregate whose double sum a margin check's plan checks
    again: below `Rel.marginCount`'s count, filter and projection. None for a
    window's check (`marginWin`), whose sum is a window's."""
    node: Any = _root(plan)
    body: Any = None
    for kind in ("aggregate", "filter", "project", "aggregate"):
        body = node.get(kind) if isinstance(node, dict) else None
        if not isinstance(body, dict):
            return None
        node = body.get("input")
    return body if isinstance(node, dict) else None


def share(plan: str, checks: Sequence[dict]) -> Shared | None:
    """The run's plan and `checks` (margin check entries) with each check's
    summed input read from a table, for `Shared.fill` to run. None where a
    check has no such input (a window's), the run's plan has no aggregate over
    it, or one shared input holds another's aggregate: the run would then read
    the inner input from the outer table, the check from its own. The plan's
    other reads are as they were."""
    from sverify.sql.core import Unsupported
    from sverify.sql.core._base import _Parser

    run = json.loads(plan)
    parse = _Parser(run)
    inputs: dict[str, _Input] = {}
    out: dict[int, dict] = {}
    try:
        for chk in checks:
            check = copy.deepcopy(chk["plan"])
            summed = _summed(check)
            if summed is None:
                return None
            want = _Parser(check).rel(summed["input"])
            name = next((n for n, i in inputs.items() if i.rel == want), None)
            if name is None:
                bodies = [b for b in _aggregates(_root(run)) if parse.rel(b["input"]) == want]
                if not bodies:
                    return None
                name = f"__sverify_margin_{uuid.uuid4().hex}"
                inputs[name] = _Input(want, _plan_of(run, bodies[0]["input"], want), bodies)
            # The check's own aggregate reads the table too.
            inputs[name].bodies.append(summed)
            out[id(chk)] = check
    except Unsupported:
        return None
    mine = {id(b): n for n, i in inputs.items() for b in i.bodies}
    for name, inp in inputs.items():
        for b in inp.bodies:
            if any(mine.get(id(c), name) != name for c in _aggregates(b["input"])):
                return None
    return Shared(run, out, inputs)


def _root(plan: dict) -> dict:
    return next(r["root"] for r in plan.get("relations", ()) if "root" in r)["input"]


def _aggregates(node: dict) -> Iterator[dict]:
    """The bodies of the aggregate relations at and below `node`."""
    if len(node) != 1:
        return
    ((kind, body),) = node.items()
    if not isinstance(body, dict):
        return
    if kind == "aggregate":
        yield body
    for key in ("input", "left", "right"):
        if isinstance(body.get(key), dict):
            yield from _aggregates(body[key])
    for child in body.get("inputs") or ():
        if isinstance(child, dict):
            yield from _aggregates(child)


def _plan_of(plan: dict, node: dict, rel: Any) -> str:
    """A plan of `plan`'s extensions whose root is `node` (a relation of `rel`)."""
    from sverify.sql.core import kinds

    names = [f"c{i}" for i in range(len(kinds(rel)))]
    out = {k: v for k, v in plan.items() if k != "relations"}
    out["relations"] = [{"root": {"input": copy.deepcopy(node), "names": names}}]
    return json.dumps(out)


def _read(name: str, schema: pa.Schema) -> dict:
    from sverify.engine import ibis_schema
    from sverify.plan_json import read_rel

    return read_rel(name, ibis_schema(schema))
