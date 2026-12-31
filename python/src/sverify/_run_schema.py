"""The schema a plan was verified for, checked against the tables of a run
(#1540).

Internal: not part of sverify's public API.

The checker proved the plan over the schema in each `baseSchema`: its types
and its nullability. A run on a table that differs is a run of something
else, so `Report.check_inputs` refuses it before an engine reads a row. One
check serves every engine; an engine's reader then only converts.

What is compared:

* a missing column, and a type the reader would change (`schema_mismatches`);
* a NULL in a column the plan reads as non-null. The data decides
  (`null_count`), not the table's `nullable` flag: `Connection.put` tables
  are nullable by default;
* an integer column whose physical type is wider than the declared one (D46):
  its values must lie in the declared range, checked once, as a condition
  the engine counts (`int_range`);
* a `DECIMAL(38, 0)`, alone or inside a list or struct: its values must have at
  most 38 digits. DuckDB's `HUGEINT` comes in as this type, and holds more (#6872).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc

from sverify._plan_read import column_names, objects, type_kind
from sverify._scan import schema_mismatches
from sverify._to_schema import _is_list
from sverify.plan_json import is_utc

_BITS = {"i8": 8, "i16": 16, "i32": 32, "i64": 64}
_FLOATS = {"fp32": pa.float32(), "fp64": pa.float64()}
_WIDEST = 10**38 - 1
"""The largest value of a `DECIMAL(38, 0)`."""


@dataclass(frozen=True)
class Declared:
    """A column of a plan's `baseSchema`."""

    name: str
    kind: tuple[str, object] | None
    non_null: bool

    @property
    def int_key(self) -> str | None:
        """`i8` to `i64` for an integer column."""
        return str(self.kind[1]) if self.kind and self.kind[0] == "int" else None

    def arrow(self, actual: pa.DataType) -> pa.DataType:
        """The Arrow type the plan reads. An integer, or a type that is not
        compared (a struct, an opaque column), is `actual`
        (ranges are `int_range`'s)."""
        if self.kind is None:
            return actual
        kind, payload = self.kind
        if kind == "int":
            return actual if pa.types.is_integer(actual) else pa.int64()
        if kind == "float":
            return _FLOATS[str(payload)]
        if kind == "str":
            return pa.string()
        if kind == "bool":
            return pa.bool_()
        if kind == "date":
            return pa.date32()
        if kind == "time":
            # The plan reads microseconds or nanoseconds (`Parse.typeKind`, D61); a column of
            # another unit is refused by the checker, and the engine never reads it as either.
            return pa.timestamp("ns" if payload == 9 else "us")
        if kind == "decimal" and isinstance(payload, tuple):
            return pa.decimal128(*payload)
        if kind == "tod":
            return pa.time64("ns" if payload == 9 else "us")
        if kind == "instant":
            # A UTC-zoned timestamp, under any spelling of UTC the column has.
            zone = actual.tz if pa.types.is_timestamp(actual) and is_utc(actual.tz) else "UTC"
            return pa.timestamp("ns" if payload == 9 else "us", zone)
        if kind == "interval":
            # Arrow has two types of a span of time; any other is not an interval.
            span = pa.types.is_interval(actual) or pa.types.is_duration(actual)
            return actual if span else pa.month_day_nano_interval()
        if kind == "list":
            # The element's type, read the same way, of a list column.
            if not _is_list(actual):
                return pa.list_(Declared("item", type_kind(payload), False).arrow(pa.null()))
            return pa.list_(Declared("item", type_kind(payload), False).arrow(actual.value_type))
        return actual


def declared_columns(plan: object) -> dict[str, list[list[Declared]]]:
    """Each named table of a plan with the columns each distinct `baseSchema`
    of its reads declares (top-level columns): a table read twice with two
    declarations is checked against both."""
    found: dict[str, list[list[Declared]]] = {}
    # In the order of the reads: the first declaration of a table is checked first.
    for node in objects(plan, ordered=True):
        if "namedTable" in node and isinstance(node.get("baseSchema"), dict):
            cols = _columns(node["baseSchema"])
            seen = found.setdefault(".".join(node["namedTable"]["names"]), [])
            if cols not in seen:
                seen.append(cols)
    return found


def empty_inputs(plan: object) -> dict[str, pa.Table] | None:
    """An empty table of the declared types for each named table of a plan;
    None where a column's type is not known here (a struct, an opaque column,
    a list of either)."""

    def known(kind: tuple[str, object] | None) -> bool:
        if kind is None or kind[0] in ("struct", "opaque"):
            return False
        return kind[0] != "list" or known(type_kind(kind[1]))

    tables = {}
    for name, (cols, *_) in declared_columns(plan).items():
        if not all(known(c.kind) for c in cols):
            return None
        tables[name] = pa.schema([pa.field(c.name, c.arrow(pa.null())) for c in cols]).empty_table()
    return tables


def _columns(base: dict) -> list[Declared]:
    out = []
    # A schema may name fewer columns than it types: the rest are unnamed.
    types = base.get("struct", {}).get("types", [])
    for name, t in zip(column_names(base), types, strict=False):
        body = next(iter(t.values()), {}) if isinstance(t, dict) and t else {}
        required = isinstance(body, dict) and body.get("nullability") == "NULLABILITY_REQUIRED"
        out.append(Declared(name, type_kind(t), required))
    return out


def widened(table: pa.Table, declared: list[Declared]) -> pa.Table:
    """`table` with each column at the width the plan declares
    (`widened_schema`), so no engine does the plan's arithmetic in the narrower
    type (DuckDB adds two FLOATs as FLOAT)."""
    out = table
    for i, field in enumerate(widened_schema(table.schema, declared)):
        if field.type != table.schema.field(i).type:
            out = out.set_column(i, field, table.column(i).cast(field.type))
    return out


def widened_schema(schema: pa.Schema, declared: list[Declared]) -> pa.Schema:
    """`schema` with each column that is narrower than the plan declares it at
    the declared type: the inputs `schema_mismatches` accepts by widening."""
    for d in declared:
        if (i := schema.get_field_index(d.name)) >= 0:
            field = schema.field(i)
            if (want := _widened(field.type, d.kind)) != field.type:
                schema = schema.set(i, field.with_type(want))
    return schema


def _widened(actual: pa.DataType, kind: tuple[str, Any] | None) -> pa.DataType:
    """`actual` at the width of `kind` (`type_kind`) where it is narrower: a
    float32 the plan declares fp64, a smaller integer or decimal, and these as
    the elements of a list or the fields of a struct, at any depth."""
    if kind is None:
        return actual
    what, payload = kind
    types = pa.types
    if what == "float" and types.is_float32(actual):
        return _FLOATS[payload]
    if what == "int" and types.is_integer(actual):
        wider = _BITS[payload] > actual.bit_width and _fits(actual, payload)
        return getattr(pa, int_name(payload))() if wider else actual
    if what == "decimal" and types.is_decimal(actual):
        precision, scale = payload
        wider = actual.scale == scale and actual.precision < precision
        return pa.decimal128(precision, scale) if wider else actual
    if what == "list" and _is_list(actual):
        item = actual.value_field
        item = item.with_type(_widened(item.type, type_kind(payload)))
        return pa.large_list(item) if types.is_large_list(actual) else pa.list_(item)
    if what == "struct" and types.is_struct(actual) and actual.num_fields == len(payload):
        fields = zip(actual, payload, strict=True)
        return pa.struct([f.with_type(_widened(f.type, type_kind(t))) for f, t in fields])
    return actual


def int_range(key: str) -> tuple[int, int]:
    """The values of the integer type `key` (`i8` to `i64`)."""
    n = _BITS[key]
    return -(2 ** (n - 1)), 2 ** (n - 1) - 1


def int_name(key: str) -> str:
    """The Arrow name of the integer type `key` (`i32`: `int32`)."""
    return f"int{_BITS[key]}"


def _fits(actual: pa.DataType, key: str) -> bool:
    """Whether every value of the integer type `actual` is of type `key`."""
    n = actual.bit_width
    lo, hi = (
        (0, 2**n - 1)
        if pa.types.is_unsigned_integer(actual)
        else (-(2 ** (n - 1)), 2 ** (n - 1) - 1)
    )
    d_lo, d_hi = int_range(key)
    return d_lo <= lo and hi <= d_hi


def problems(
    declared: list[Declared], schema: pa.Schema, data: pa.Table | None
) -> tuple[list[str], list[tuple[str, str | None]]]:
    """How a table fails the schema the plan was verified for, as messages
    (missing columns, types, NULLs in a non-null column, values outside a
    declared integer width), and the columns the caller must check on the
    engine, as `(column, declared integer type)` for a range and `(column,
    None)` for a NULL count. `data` is None for a table the engine reads where
    it is: every non-null column and every column of a wider physical type is
    returned for the engine to check; on an Arrow table both are checked here,
    in one pass."""
    expected = pa.schema(
        [
            pa.field(d.name, d.arrow(schema.field(i).type if i >= 0 else pa.null()))
            for d in declared
            for i in [schema.get_field_index(d.name)]
        ]
    )
    out = [str(m) for m in schema_mismatches(expected, schema)]
    on_engine: list[tuple[str, str | None]] = []
    for d in declared:
        i = schema.get_field_index(d.name)
        if i < 0:
            continue
        actual = schema.field(i).type
        if d.int_key and pa.types.is_integer(actual) and not _fits(actual, d.int_key):
            if data is None:
                on_engine.append((d.name, d.int_key))
            elif found := outside(data.column(i), *int_range(d.int_key)):
                n, example = found
                out.append(range_message(d.name, d.int_key, n, example))
        if data is not None:
            for column in _whole_decimals(data.column(i)):
                if found := outside(column, -_WIDEST, _WIDEST):
                    out.append(digits_message(d.name, *found))
        if d.non_null:
            if data is None and schema.field(i).nullable:
                on_engine.append((d.name, None))
            elif data is not None and (n := data.column(i).null_count):
                out.append(null_message(d.name, n))
    return out, on_engine


def null_message(column: str, count: int) -> str:
    """The refusal for `count` NULLs in a column the plan reads as non-null."""
    return f"column {column!r} holds {count} NULL(s), the plan reads it as non-null"


def range_message(column: str, key: str, count: int, example: object) -> str:
    """The refusal for `count` values of an integer column outside its declared
    type, `example` one of them."""
    lo, hi = int_range(key)
    return (
        f"column {column!r} is declared {int_name(key)} ({lo} to {hi}) and "
        f"{count} value(s) lie outside it, e.g. {example}"
    )


def digits_message(column: str, count: int, example: object) -> str:
    """The refusal for `count` values of a `DECIMAL(38, 0)` with a 39th digit."""
    return (
        f"column {column!r} is read as DECIMAL(38, 0) and {count} value(s) have more than "
        f"38 digits, as a HUGEINT may, e.g. {example}"
    )


def _whole_decimals(column: pa.ChunkedArray) -> Iterator[pa.ChunkedArray]:
    """The `decimal128(38, 0)` columns in `column`: itself, the elements of a list or the
    fields of a struct, at any depth."""
    t = column.type
    if pa.types.is_decimal128(t) and (t.precision, t.scale) == (38, 0):
        yield column
    elif _is_list(t):
        yield from _whole_decimals(pc.call_function("list_flatten", [column]))
    elif pa.types.is_struct(t):
        for field in column.flatten():
            yield from _whole_decimals(field)


def outside(column: pa.ChunkedArray, lo: int, hi: int) -> tuple[int, object] | None:
    """The count of values of an integer or whole decimal column outside `[lo, hi]` and
    one of them, or None if all lie inside (NULLs do). One native pass for the
    minimum and maximum, a second only on a failure."""
    mm = pc.call_function("min_max", [column]).as_py()
    if mm["min"] is None or (lo <= mm["min"] and mm["max"] <= hi):
        return None
    # PyArrow makes a decimal of a Python int in 64 bits.
    exact = Decimal if pa.types.is_decimal(column.type) else int
    high = pc.call_function("greater", [column, pa.scalar(exact(hi), column.type)])
    if pa.types.is_unsigned_integer(column.type):
        bad = high
    else:
        bad = pc.call_function(
            "or", [pc.call_function("less", [column, pa.scalar(exact(lo), column.type)]), high]
        )
    count = pc.call_function("sum", [bad]).as_py()
    return count, column.filter(bad)[0].as_py()


def table_problems(plan: object, tables: Mapping[str, pa.Table]) -> list[str]:
    """How the Arrow `tables` fail the schemas `plan` was verified for, one
    message per table (`table t differs from the schema the plan was verified
    for: ...`), for the callers that run a plan over tables they hold:
    shards, a pipeline's batches."""
    out = []
    for t, schemas in declared_columns(plan).items():
        if t not in tables:
            continue
        found = [
            m for declared in schemas for m in problems(declared, tables[t].schema, tables[t])[0]
        ]
        if found:
            out.append(
                f"table {t} differs from the schema the plan was verified for: " + "; ".join(found)
            )
    return out
