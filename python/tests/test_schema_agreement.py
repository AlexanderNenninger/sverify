"""A contract's plans agree on each table's schema (#3604).

The checker keeps one schema per table, the first read's, and analyses every
plan under it. A request whose plans read one table with the same width but
other column types or nullability is refused, not analysed under the first
plan's schema (`ContractCheck.parse`).
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify._checker import run_checker
from sverify._context import CONTEXT
from sverify.engine import connect, put_table, substrait_json
from sverify_duckdb.sql import lift_duckdb


def _dicts(node: object) -> Iterator[dict]:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _dicts(v)
    elif isinstance(node, list):
        for v in node:
            yield from _dicts(v)


def _plans() -> tuple[dict, dict]:
    con = connect()
    put_table(con, "i", pa.table({"a": pa.array([1, 2], pa.int64())}))
    transform = json.loads(substrait_json(con, "SELECT a FROM i"))
    requires = json.loads(substrait_json(con, "SELECT a > 0 AS c FROM i"))
    return transform, requires


def _check(transform: dict, requires: dict) -> tuple[int, str]:
    contract = {"requires": [requires], "ensures": [], "transform": transform, "keys": {},
                "ensures_keys": [], "references": {}}  # fmt: skip
    code, _, err = run_checker(("--contract",), json.dumps(contract))
    return code, err


def _retype(plan: dict, change) -> dict:  # type: ignore[no-untyped-def]
    for node in _dicts(plan):
        if "baseSchema" in node:
            node["baseSchema"]["struct"]["types"] = [
                change(ty) for ty in node["baseSchema"]["struct"]["types"]
            ]
    return plan


def test_plans_with_one_schema_agree():
    code, err = _check(*_plans())
    assert code in (0, 4), err


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda ty: {"string": next(iter(ty.values()))}, id="type"),
        pytest.param(
            lambda ty: {k: {**v, "nullability": "NULLABILITY_REQUIRED"} for k, v in ty.items()},
            id="nullability",
        ),
    ],
)
def test_plans_with_other_column_types_are_refused(change):
    transform, requires = _plans()
    code, err = _check(transform, _retype(requires, change))
    assert code == 1, err
    assert "table i has different schemas in different plans" in err


def test_a_variation_reference_of_zero_is_no_difference():
    transform, requires = _plans()
    retyped = _retype(
        requires, lambda ty: {k: {**v, "typeVariationReference": 0} for k, v in ty.items()}
    )
    code, err = _check(transform, retyped)
    assert code in (0, 4), err


def test_the_lift_reads_the_context_as_not_null():
    """The lift's plan declares the context's columns NOT NULL, as `_context.schema`
    and every other plan of the request do (ruling 391): before #3604 it declared
    them nullable, and the checker took the first plan's schema silently."""
    lifted = lift_duckdb(
        "select id, now() as x, current_date as y from orders",
        {"orders": ibis.schema({"id": "int64"})},
    )
    reads = [
        node["baseSchema"]
        for node in _dicts(lifted.plan)
        if node.get("namedTable", {}).get("names") == [CONTEXT]
    ]
    assert reads
    for schema in reads:
        for ty in schema["struct"]["types"]:
            (body,) = ty.values()
            assert body["nullability"] == "NULLABILITY_REQUIRED", schema


def test_plans_with_other_column_names_are_refused():
    """The proof reads a column by position, a writer by name: two plans that
    name one table's columns differently are refused (#4475, X18)."""
    transform, requires = _plans()
    for node in _dicts(requires):
        if "baseSchema" in node:
            node["baseSchema"]["names"] = ["b"]
    code, err = _check(transform, requires)
    assert code == 1, err
    assert "table i has different schemas in different plans" in err


def test_a_table_named_like_the_parsers_own_is_refused():
    """`$values ` starts one of the parser's own table entries, whose reads skip
    the schema check, so a plan's table named so is refused: two reads of it
    with other schemas would otherwise pass unchecked (#4475). sverify's own
    `$merge_a` stays a plain name."""
    transform, requires = _plans()
    for plan in (transform, requires):
        for node in _dicts(plan):
            if "namedTable" in node:
                node["namedTable"]["names"] = ["$values 1 1:x"]
    code, err = _check(transform, requires)
    assert code == 1, err
    assert "is reserved for the parser's own tables" in err


@pytest.mark.parametrize(
    ("field", "value"),
    [("keys", {"i": [["a"]]}), ("keys", {"i": ["a"]}), ("ensures_keys", [["a"]])],
)
def test_a_key_by_name_is_refused(field, value):
    """A key lists column positions: a name in its place used to drop out,
    leaving the empty key, which says the table has at most one row (#4475,
    X17)."""
    transform, requires = _plans()
    contract = {"requires": [requires], "ensures": [], "transform": transform, "keys": {},
                "ensures_keys": [], "references": {}, field: value}  # fmt: skip
    code, _, err = run_checker(("--contract",), json.dumps(contract))
    assert code == 1, err
    assert "not a list of column positions" in err


def test_a_virtual_table_read_twice_is_no_difference():
    """The parser keys a virtual table by its rows and merges the schemas of its
    reads, so a union of one memtable with itself is checked (#4475)."""
    t = ibis.memtable({"x": [0, 1]})
    chain = t.mutate(k=ibis.literal(0, type="int64")).union(
        t.mutate(k=ibis.literal(1, type="int64")), distinct=False
    )
    sv.verify(chain, on_inferred="warn")
