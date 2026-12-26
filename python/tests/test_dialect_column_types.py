"""A table's column types are the dialect's to refuse, through `Dialect.read_kind`, which
asks `type_name` (#5668)."""

from __future__ import annotations

import json
from typing import Any

import ibis
import pytest

from sverify import _plugins
from sverify.ibis_substrait import to_substrait_json
from sverify.sql import Unsupported, dialect_of
from sverify.sql.core import to_sql
from sverify.sql.core._base import Dialect, Kind, Lst, _type_kinds

_N: dict[str, Any] = {"nullability": "NULLABILITY_NULLABLE"}
#: Every type of a column that the model knows (an interval column isn't one),
#: without the decimals (`test_a_decimal_is_read_and_not_computed_without_decimal_arithmetic`).
TYPES: dict[str, dict] = {
    "integer": {"i32": _N},
    "double": {"fp64": _N},
    "timestamp": {"precisionTimestamp": {"precision": 6, **_N}},
    "nanoseconds": {"precisionTimestamp": {"precision": 9, **_N}},
    "instant": {"precisionTimestampTz": {"precision": 6, **_N}},
    "time": {"precisionTime": {"precision": 6, **_N}},
    "date": {"date": _N},
    "text": {"string": _N},
    "boolean": {"bool": _N},
    "list": {"list": {"type": {"date": _N}, **_N}},
    "list of lists": {"list": {"type": {"list": {"type": {"date": _N}, **_N}}, **_N}},
}


def _plan(ty: dict, reads: tuple[int, ...] = (0, 1)) -> str:
    """The columns `reads` of a table `t` of an integer `x` and a `col` of the type `ty`."""
    schema = {"names": ["x", "col"], "struct": {"types": [{"i64": _N}, ty]}}
    read = {"read": {"baseSchema": schema, "namedTable": {"names": ["t"]}}}
    fields = [
        {"selection": {"directReference": {"structField": {"field": i}}, "rootReference": {}}}
        for i in reads
    ]
    emit = {"emit": {"outputMapping": [2 + i for i in range(len(reads))]}}
    project = {"project": {"common": emit, "input": read, "expressions": fields}}
    names = [f"o{i}" for i in reads]
    return json.dumps({"relations": [{"root": {"input": project, "names": names}}]})


class NoDates(Dialect):
    """A dialect without a type for a date, alone or in a list."""

    def type_name(self, kind: Kind) -> str:
        if kind == "date":
            raise Unsupported("acme has no DATE; store a text", hint="store a text", why="no DATE")
        return super().type_name(kind)


@pytest.mark.parametrize("ty", ["date", "list", "list of lists"])
def test_a_column_read_is_refused_by_its_type(ty: str) -> None:
    with pytest.raises(Unsupported, match="^column col of table t: acme has no DATE") as e:
        to_sql(_plan(TYPES[ty]), NoDates("acme"))
    assert (e.value.why, e.value.hint) == ("column col of table t: no DATE", "store a text")
    with pytest.raises(ValueError, match="column col of table t"):
        NoDates("acme").refuse_plan(json.loads(_plan(TYPES[ty])))


class Arrays(NoDates):
    """A dialect that reads lists, and writes no type for one."""

    def type_name(self, kind: Kind) -> str:
        if isinstance(kind, Lst):
            raise Unsupported("acme writes no list", hint="", why="no list")
        return super().type_name(kind)

    def read_kind(self, kind: Kind | None) -> None:
        if isinstance(kind, Lst):
            self.read_kind(kind.elem)
        else:
            super().read_kind(kind)


def test_a_dialect_reads_a_type_it_does_not_write() -> None:
    texts = {"list": {"type": {"string": _N}, **_N}}
    for ty in (texts, {"list": {"type": texts, **_N}}):
        assert '"col"' in to_sql(_plan(ty), Arrays("acme"))
    for name in ("list", "list of lists"):
        with pytest.raises(Unsupported, match="column col of table t: acme has no DATE"):
            to_sql(_plan(TYPES[name]), Arrays("acme"))


def test_a_column_the_plan_never_reads_is_allowed() -> None:
    assert '"col"' not in to_sql(_plan(TYPES["date"], (0,)), NoDates("acme"))


def test_a_type_the_model_does_not_know_is_not_the_dialects_to_refuse() -> None:
    binary = {"binary": _N}
    for ty in (binary, {"list": {"type": binary, **_N}}):
        assert '"col"' in to_sql(_plan(ty), NoDates("acme"))


def test_a_decimal_is_read_and_not_computed_without_decimal_arithmetic() -> None:
    d = NoDates("acme")
    assert not d.decimals
    t = ibis.table({"col": "decimal(12, 2)"}, name="t")
    assert '"col"' in to_sql(to_substrait_json(t), d)
    with pytest.raises(Unsupported, match="does not compute decimals"):
        to_sql(to_substrait_json(t.select(y=t.col + t.col)), d)


@pytest.mark.parametrize("ty", TYPES)
@pytest.mark.parametrize("engine", sorted(e for e, p in _plugins.plugins().items() if p.dialect))
def test_an_engine_refuses_the_columns_its_dialect_cannot_read(engine: str, ty: str) -> None:
    d = dialect_of(engine)
    kind = _type_kinds(TYPES[ty])[1]
    assert kind is not None
    try:
        d.read_kind(kind)
    except Unsupported as e:
        with pytest.raises(Unsupported) as refused:
            to_sql(_plan(TYPES[ty]), d)
        assert str(e) in str(refused.value)
    else:
        to_sql(_plan(TYPES[ty]), d)
