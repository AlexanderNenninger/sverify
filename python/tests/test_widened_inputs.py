"""An input narrower than the plan declares it is computed on at the declared type, on every
engine: a column, the elements of a list, a list in a list and a struct's fields, in an Arrow
table and in a Parquet file (#4490, #4877). DuckDB multiplies two FLOATs as FLOAT, so the rows
of a run that read the narrow type show it."""

import json
from collections.abc import Callable
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import sverify as sv
from _engines import PROFILED
from sverify._run_schema import declared_columns, widened, widened_schema
from sverify.engines import Scan
from sverify.ibis_substrait import to_substrait_json

F32, F64, I32, I64 = pa.float32(), pa.float64(), pa.int32(), pa.int64()
D4, D18 = pa.decimal128(4, 2), pa.decimal128(18, 2)
FLOATS = [0.1, 3.3, 16777216.0]
BIG = 2**31 - 1

type Query = Callable[[Any], Any]


def listed(values: list) -> list:
    return [[v, v] for v in values]


def pick(value: Query) -> Query:
    return lambda t: t.select(r=value(t.a) * value(t.a), s=value(t.a) + 1)


#: Each case: the table's type, the plan's, the values of `a`, and the query.
CASES: dict[str, tuple[pa.DataType, pa.DataType, list, Query]] = {
    "float": (F32, F64, FLOATS, pick(lambda a: a)),
    "int": (I32, I64, [BIG, 5], pick(lambda a: a)),
    "decimal": (D4, D18, [D("99.99"), D("0.01")], pick(lambda a: a)),
    "decimal quotient": (D4, D18, [D("99.99"), D("0.01")], lambda t: t.select(r=t.a / 3)),
    "list": (pa.list_(F32), pa.list_(F64), listed(FLOATS), pick(lambda a: a[0])),
    "large list": (pa.large_list(F32), pa.list_(F64), listed(FLOATS), pick(lambda a: a[0])),
    "unnested": (
        pa.list_(F32),
        pa.list_(F64),
        listed(FLOATS),
        lambda t: pick(lambda a: a)(t.unnest("a")),
    ),
    "list of int": (pa.list_(I32), pa.list_(I64), listed([BIG]), pick(lambda a: a[1])),
    "list of decimal": (pa.list_(D4), pa.list_(D18), listed([D("99.99")]), pick(lambda a: a[1])),
    "list in a list": (
        pa.list_(pa.list_(F32)),
        pa.list_(pa.list_(F64)),
        listed(listed(FLOATS)),
        pick(lambda a: a[0][1]),
    ),
}


def rows(table: pa.Table) -> list:
    return sorted(map(repr, table.to_pylist()))


@pytest.mark.parametrize("stored", ["arrow", "file"])
@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("case", CASES)
def test_a_narrower_input_is_computed_on_at_the_declared_type(
    case: str, engine: str, stored: str, tmp_path: Path
) -> None:
    narrow, declared, values, query = CASES[case]
    table = pa.table({"a": pa.array(values, narrow)})
    wide = table.cast(pa.schema([("a", declared)]))
    report = sv.verify(query(ibis.table(wide.schema, name="t")), on_inferred="ignore")

    def run(given: pa.Table | Scan) -> list:
        con = sv.connect()
        con.put("t", given)
        return rows(report.run(con, engine, unverified=True))

    given: pa.Table | Scan = table
    if stored == "file":
        file = tmp_path / "t.parquet"
        pq.write_table(table, file)
        given = Scan(files=(str(file),), schema=table.schema)
    assert run(given) == run(wide)


def declared(schema: pa.Schema) -> list:
    t = ibis.table(schema, name="t")
    ((columns,),) = declared_columns(json.loads(to_substrait_json(t.select(*t.columns)))).values()
    return columns


def test_a_struct_and_what_it_holds_are_widened() -> None:
    def struct(f: pa.DataType, i: pa.DataType) -> pa.Schema:
        return pa.schema([("s", pa.struct([("x", pa.list_(f)), ("n", i), ("t", pa.string())]))])

    wide = struct(F64, I64)
    row = {"x": [0.5, None], "n": 7, "t": "a"}
    table = pa.table({"s": pa.array([row, None], struct(F32, I32).field("s").type)})
    got = widened(table, declared(wide))
    assert got.schema.types == wide.types
    assert got.column("s").to_pylist() == [row, None]


def test_a_table_at_the_declared_types_is_left_as_it_is() -> None:
    schema = pa.schema([("a", pa.list_(F64)), ("b", D18), ("c", I64)])
    assert widened_schema(schema, declared(schema)) is schema
    wider = pa.schema([("a", pa.list_(F64)), ("b", D18), ("c", I64)])
    assert widened_schema(wider, declared(pa.schema([("c", I32)]))) is wider
