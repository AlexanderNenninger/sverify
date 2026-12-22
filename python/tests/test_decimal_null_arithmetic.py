"""DECIMAL arithmetic on a NULL literal is NULL (#5127). A NULL literal has no kind
in the model, so the SQL writer read it as an integer and refused plans that
`verify` proves."""

import json
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.sql import Unsupported
from sverify.sql.core import to_sql

NULL = "CAST(NULL AS DECIMAL(10, 2))"
EXPRESSIONS = [
    f"-{NULL}",
    f"abs({NULL})",
    f"x + {NULL}",
    f"{NULL} - x",
    f"{NULL} + {NULL}",
    f"i - {NULL}",
    f"{NULL} * 2",
    f"{NULL} % {NULL}",
]


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("expr", EXPRESSIONS)
def test_a_proved_plan_runs_and_gives_null(engine: str, expr: str) -> None:
    t = ibis.table({"i": "int64", "x": "decimal(10, 2)"}, name="t")
    report = sv.verify(f"SELECT {expr} AS c FROM t", tables={"t": t}, semantics="portable")
    assert report.verdict != sv.Verdict.UNPROVED, str(report)
    con = sv.connect()
    con.put("t", pa.table({"i": [1], "x": pa.array([1], pa.decimal128(10, 2))}))
    assert report.run(con, engine).column("c").to_pylist() == [None]


def _dec(p: int, s: int) -> dict:
    return {"decimal": {"precision": p, "scale": s, "nullability": "NULLABILITY_NULLABLE"}}


def _call(fn: str, args: list[Any], out: dict | None) -> str:
    """`fn(args)` over a table with one column of `args`' type 0, as Lean writes it."""
    field = {"directReference": {"structField": {"field": 0}}, "rootReference": {}}
    nullable = {"nullability": "NULLABILITY_NULLABLE"}
    call: dict = {
        "functionReference": 1,
        "arguments": [
            {"value": {"selection": field} if a == "x" else {"literal": {"null": a}}} for a in args
        ],
    }
    if out is not None:
        call["outputType"] = out
    schema = {"names": ["x"], "struct": {"types": [_dec(38, 2)], **nullable}}
    project = {
        "common": {"emit": {"outputMapping": [1]}},
        "input": {"read": {"baseSchema": schema, "namedTable": {"names": ["t"]}}},
        "expressions": [{"scalarFunction": call}],
    }
    return json.dumps(
        {
            "extensions": [{"extensionFunction": {"functionAnchor": 1, "name": fn}}],
            "relations": [{"root": {"input": {"project": project}, "names": ["c"]}}],
        }
    )


@pytest.mark.parametrize(
    ("fn", "args", "out", "ty"),
    [
        ("negate", [_dec(10, 2)], None, "DECIMAL(10, 2)"),
        ("add", [_dec(10, 2), _dec(10, 2)], _dec(11, 2), "DECIMAL(11, 2)"),
        ("subtract", ["x", _dec(10, 2)], _dec(38, 2), "DECIMAL(38, 2)"),
        ("multiply", [_dec(10, 2), _dec(5, 1)], _dec(16, 3), "DECIMAL(16, 3)"),
    ],
)
def test_the_null_has_the_declared_type(fn: str, args: list, out: dict | None, ty: str) -> None:
    assert f'CAST(NULL AS {ty}) AS "c' in to_sql(_call(fn, args, out), "duckdb")


def test_an_operand_that_may_not_fit_the_sums_scale_is_kept() -> None:
    """A `DECIMAL(38, 2)` at the scale 9 of a sum may leave 38 digits, where the
    reference raises (D56): the NULL beside it does not hide that."""
    plan = _call("add", ["x", _dec(10, 9)], _dec(38, 9))
    with pytest.raises(Unsupported):
        to_sql(plan, "duckdb")
