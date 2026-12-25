"""A struct column keeps the field names the plan declares on every engine
(#2646): Polars named them `f0`, `f1`, … Nested structs and structs inside
lists keep theirs too."""

from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.errors import RouteError
from sverify.plan_json import struct_names

S = pa.struct([("x", pa.int64()), ("y", pa.struct([("z", pa.string())]))])
L = pa.list_(pa.struct([("w", pa.int64()), ("v", pa.struct([("u", pa.string())]))]))
#: NULLs `relabel` keeps NULL: row 2's struct, row 3's nested struct and its
#: field, row 2's list element and the fields of the next one, row 3's list.
ROWS: list[dict[str, Any]] = [
    {"a": 1, "s": {"x": 1, "y": {"z": "p"}}, "l": [{"w": 1, "v": {"u": "p"}}]},
    {"a": 2, "s": None, "l": [None, {"w": None, "v": None}]},
    {"a": 3, "s": {"x": None, "y": None}, "l": None},
]
T = pa.Table.from_pylist(ROWS, pa.schema([("a", pa.int64()), ("s", S), ("l", L)]))
#: A struct the plan builds: Polars names its fields `f0`, `f1`, nested ones too,
#: so meeting a table's struct goes through `relabel`'s nested path.
BUILT: dict[str, Any] = {"x": 9, "y": {"z": "k"}}
BUILT_LIST: list[dict[str, Any]] = [{"w": 5, "v": {"u": "k"}}]


def names(t: pa.DataType) -> object:
    """The field names of `t`'s structs, nested ones and those in lists too."""
    if pa.types.is_struct(t):
        return [(f.name, names(f.type)) for f in t]
    if pa.types.is_list(t) or pa.types.is_large_list(t):
        return [names(t.value_type)]
    return None


def _with(row: dict, **kw: object) -> dict:
    return {"a": row["a"], "s": row["s"], **kw}


def _queries(t: ibis.Table) -> dict[str, tuple[ibis.Table, list[dict]]]:
    """Each query and its exact rows."""
    built = ibis.literal(BUILT, type="struct<x: int64, y: struct<z: string>>")
    # A typed NULL the plan builds: `relabel` rebuilds it, and its guard keeps it NULL.
    null = ibis.null().cast("struct<x: int64, y: struct<z: string>>")
    built_list = ibis.literal(BUILT_LIST, type="array<struct<w: int64, v: struct<u: string>>>")
    u = t.select("a", "s", "l")
    late = t.a > 1
    return {
        "select": (u, ROWS),
        "filter": (t.filter(late), ROWS[1:]),
        "union": (u.union(u), ROWS + ROWS),
        "case": (t.select("a", s=ibis.ifelse(late, t.s, t.s)), [_with(r) for r in ROWS]),
        "case-built-else": (
            t.select("a", s=ibis.ifelse(late, t.s, built)),
            [_with(r, s=r["s"] if r["a"] > 1 else BUILT) for r in ROWS],
        ),
        "case-built-then": (
            t.select("a", s=ibis.ifelse(late, built, t.s)),
            [_with(r, s=BUILT if r["a"] > 1 else r["s"]) for r in ROWS],
        ),
        "union-built": (
            t.select("a", "s").union(t.select("a", s=built)),
            [_with(r) for r in ROWS] + [_with(r, s=BUILT) for r in ROWS],
        ),
        "case-null": (
            t.select("a", s=ibis.ifelse(late, t.s, null)),
            [_with(r, s=r["s"] if r["a"] > 1 else None) for r in ROWS],
        ),
        "union-null": (
            t.select("a", "s").union(t.select("a", s=null)),
            [_with(r) for r in ROWS] + [_with(r, s=None) for r in ROWS],
        ),
        "case-built-list": (
            t.select("a", l=ibis.ifelse(late, t.l, built_list)),
            [{"a": r["a"], "l": r["l"] if r["a"] > 1 else BUILT_LIST} for r in ROWS],
        ),
        "union-built-list": (
            t.select("a", "l").union(t.select("a", l=built_list)),
            [{"a": r["a"], "l": r["l"]} for r in ROWS]
            + [{"a": r["a"], "l": BUILT_LIST} for r in ROWS],
        ),
        "field": (
            t.select("a", x=t.s.x, z=t.s.y.z),
            [
                {"a": 1, "x": 1, "z": "p"},
                {"a": 2, "x": None, "z": None},
                {"a": 3, "x": None, "z": None},
            ],
        ),
    }


QUERIES = list(_queries(ibis.table(T.schema, name="t")))


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("query", QUERIES)
def test_struct_fields_keep_the_plans_names(engine: str, query: str) -> None:
    con = sv.connect()
    con.put("t", T)
    e, rows = _queries(con.table("t"))[query]
    report = sv.verify(e)
    assert report.verdict == sv.Verdict.PROVED
    try:
        out = report.run(con, engine)
    except RouteError as err:
        # The SQL writer (DuckDB, Spark) has no form for a struct column, nor for a
        # struct literal, so the route refuses (#5607). Polars has no SQL step: any
        # refusal there fails.
        sql_gap = "#94" in str(err) or 'unsupported literal: {"struct"' in str(err)
        if engine == "polars" or not sql_gap:
            raise
        pytest.skip(f"{engine} writes no struct columns yet (#94)")
    for name in {"s", "l"} & set(out.schema.names):
        assert names(out.schema.field(name).type) == names(T.schema.field(name).type)
    got = sorted(out.to_pylist(), key=repr)
    assert len(got) == len(rows)
    for have, want in zip(got, sorted(rows, key=repr), strict=True):
        assert have == want


def test_names_list_the_fields_of_structs_in_lists_and_maps() -> None:
    """Substrait's `NamedStruct` names every struct field, depth first, those
    inside a list or map too, as the readers count them
    (`_plan_read.nested_names`)."""
    schema = ibis.schema(
        {
            "l": "array<struct<w: int64, v: string>>",
            "m": "map<string, struct<k: int64>>",
            "s": "struct<x: int64, y: struct<z: string>>",
            "b": "string",
        }
    )
    assert struct_names(schema) == ["l", "w", "v", "m", "k", "s", "x", "y", "z", "b"]
