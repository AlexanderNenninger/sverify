"""Weighted tables: bags of rows as Arrow tables, for incremental views (#173).

Internal: not part of sverify's public API.

A weighted table is an Arrow table with the rows' columns and a last column
`WEIGHT` (int64): the number of copies of the row, negative for a change that
deletes them. Rows are equal as the model compares them (`row_key`): one NaN,
equal to itself, and `-0.0` equal to `0.0`; lists and structs compare by
their elements.

The operations here compare no rows, or compare them only through
`canonical_key` (ruling 403, amendment C, C-1). Those that group rows or
match whole rows are the engine's (`Store.consolidated` and the others,
C-2): pyarrow's `group_by` keeps `-0.0` apart and refuses list keys, so they
are not written a second time here.
"""

from __future__ import annotations

import weakref
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.compute as pc

from sverify._keys import canonical_key, value_key
from sverify._meta import WEIGHT
from sverify._to_schema import times_in_micros, to_schema

if TYPE_CHECKING:
    from sverify._scan import Native


def _call(name: str, *args: object) -> Any:
    # `pyarrow.compute`'s functions are generated at import, so type
    # checkers do not see them; `call_function` is typed.
    return pc.call_function(name, list(args))


def _is_in(values: Any, value_set: Any) -> Any:
    """Whether each of `values` is in `value_set`."""
    return pc.call_function("is_in", [values], pc.SetLookupOptions(value_set=value_set))


def _indices(n: int) -> pa.Array:
    ones = pa.repeat(pa.scalar(1, pa.int64()), n)
    return _call("subtract", _call("cumulative_sum", ones), 1)


def refuse_weight(names: Iterable[str], what: str = "a table") -> None:
    """Refuse a column of the weight's name in any case: an engine that reads names
    without case takes it for the weight (#4319, #6778)."""
    if found := next((c for c in names if c.lower() == WEIGHT), None):
        raise ValueError(
            f"{what} has a column named {found!r}, which sverify reserves for the weight of "
            "a row in a change: rename it"
        )


def weightless(rows: pa.Table) -> pa.Table:
    """`rows`, which have no column of the weight's name (`refuse_weight`)."""
    refuse_weight(rows.column_names)
    return rows


def weighted_schema(schema: pa.Schema) -> pa.Schema:
    """`schema` with the weight as its last column; refuses as `weightless`."""
    refuse_weight(schema.names)
    return pa.schema([*schema, pa.field(WEIGHT, pa.int64())])


def weighted(rows: pa.Table, weight: int) -> pa.Table:
    """`rows` with the weight `weight` on every row; refuses as `weightless`."""
    weights = pa.repeat(pa.scalar(weight, pa.int64()), rows.num_rows)
    return weightless(rows).append_column(WEIGHT, weights)


def masked(rows: pa.Table, keep: Collection[str]) -> pa.Table:
    """`rows` with each column but `keep` and `WEIGHT` all NULL, in the schema that says so
    (`masked_schema`)."""
    cols = [
        c if f.name in keep or f.name == WEIGHT else pa.nulls(len(rows), f.type)
        for f, c in zip(rows.schema, rows.columns, strict=True)
    ]
    return pa.table(cols, schema=masked_schema(rows.schema, keep))


def masked_schema(schema: pa.Schema, keep: Collection[str]) -> pa.Schema:
    """`schema` for rows that hold NULL in each column but `keep` and `WEIGHT`: such a
    column may be NULL, whatever its source says of it (#5891)."""
    return pa.schema(
        [f if f.name in keep or f.name == WEIGHT else f.with_nullable(True) for f in schema]
    )


def rows_of(z: pa.Table) -> pa.Table:
    """The rows of a weighted table, without the weights."""
    return z.drop_columns([WEIGHT])


def negated(z: pa.Table) -> pa.Table:
    return z.set_column(z.num_columns - 1, WEIGHT, _call("negate", z.column(WEIGHT)))


def concat(parts: Sequence[pa.Table]) -> pa.Table:
    """The tables one after the other, in the first one's schema (types and
    nullability may differ in name only, as `string` and `large_string`)."""
    schema = parts[0].schema
    return pa.concat_tables([to_schema(p, schema) if p.schema != schema else p for p in parts])


def change_of(inserts: pa.Table, deletes: pa.Table) -> pa.Table:
    """The change that adds `inserts` and removes `deletes`, one copy each: in that
    order, and not added up."""
    return concat([weighted(inserts, 1), weighted(deletes, -1)])


def positive(z: pa.Table) -> pa.Table:
    """The rows of positive weight."""
    return z.filter(_call("greater", z.column(WEIGHT), 0))


def negative(z: pa.Table) -> pa.Table:
    """The rows of negative weight."""
    return z.filter(_call("less", z.column(WEIGHT), 0))


def split(z: pa.Table) -> tuple[pa.Table, pa.Table]:
    """The bags of rows a weighted table inserts and deletes."""
    return expanded(positive(z)), expanded(positive(negated(z)))


class ChangeLog[T]:
    """A table's changes by version: every change after version `floor`, up to
    the last `keep` of them (all if None). `floor` follows the oldest version
    that a reader has reported (`consumed`).

    A source's readers report the version each has durably committed
    (`consumed`): written to its sink, or refreshed where it has none,
    and the log drops the changes every reader has read: a source then keeps
    the changes no reader has, not every change since it was built (#1329).
    A reader older than the log, one it no longer counts, gets the whole
    table to diff (`since` is None). A node that would resume from its sink at
    a version older than the log catches up from the table at its own cursor
    instead (`nodes._caught_up`, #5358), so dropping a change costs time and
    never a result, where the source gives that table and the stored rows can be
    compared. Elsewhere it is computed again, which can stop (#5412): a source
    keeps what such a node needs (`Source.consumed`)."""

    def __init__(self, keep: int | None = None, floor: int = 0) -> None:
        self.keep = keep
        self.floor = floor
        self.entries: list[tuple[int, T]] = []
        self.readers: weakref.WeakKeyDictionary[object, int] = weakref.WeakKeyDictionary()
        """Each reader's committed version; a reader that is gone counts no more."""

    def consumed(self, reader: object, version: int) -> None:
        """`reader` has durably committed `version`: drop the changes every
        reader has read. The change at the oldest reader's version stays: a
        sink reads its cursor there (`at`) once that reader commits."""
        self.readers[reader] = version
        oldest = min(self.readers.values())
        if oldest > self.floor:
            self.entries = [(v, c) for v, c in self.entries if v >= oldest]
            self.floor = oldest

    def plus(self, version: int, change: T) -> ChangeLog[T]:
        """The log with `change` as well, which made `version`. A new one, for
        its table to take together with the rows: a step that stops before
        that has changed neither (#6089)."""
        log = self.emptied(self.floor)
        log.entries = [*self.entries, (version, change)]
        if self.keep is not None and len(log.entries) > self.keep:
            log.floor = log.entries.pop(0)[0]
        return log

    def emptied(self, version: int) -> ChangeLog[T]:
        """A log of the changes after `version`, with this one's readers."""
        log: ChangeLog[T] = ChangeLog(self.keep, version)
        log.readers = self.readers
        return log

    def since(self, version: int) -> list[T] | None:
        """The changes after `version`, or None if they are not all held."""
        if version < self.floor:
            return None
        return [c for v, c in self.entries if v > version]

    def at(self, version: int) -> T | None:
        return next((c for v, c in self.entries if v == version), None)


def has_negative(z: pa.Table) -> bool:
    return _call("any", _call("less", z.column(WEIGHT), 0)).as_py() is True


def expanded(z: pa.Table) -> pa.Table:
    """The bag of rows of a weighted table without negative weights: each row
    as many times as its weight."""
    w = z.column(WEIGHT)
    rows = rows_of(z)
    if z.num_rows == 0 or _call("all", _call("equal", w, 1)).as_py():
        return rows
    if has_negative(z):
        raise ValueError("a bag of rows cannot hold a negative number of copies")
    # Each row's index, as many times as its weight, in row order: the parent
    # index of each element of a list whose offsets are the weights' running sum.
    w = w.combine_chunks().cast(pa.int64())
    offsets = pa.concat_arrays([pa.array([0], pa.int64()), _call("cumulative_sum", w)])
    copies = pa.LargeListArray.from_arrays(offsets, pa.nulls(offsets[-1].as_py()))
    return rows.take(_call("list_parent_indices", copies))


def total(z: pa.Table) -> int:
    """How many rows `z` adds (positive weights) or removes (negative)."""
    s = _call("sum", z.column(WEIGHT)).as_py()
    return 0 if s is None else s


def inserted_count(z: pa.Table) -> int:
    return total(positive(z))


def deleted_count(z: pa.Table) -> int:
    return -total(negative(z))


# Retention over Arrow state (`sverify._retention` uses them).


def _scalar(value: Any, dtype: pa.DataType) -> pa.Scalar:
    return pa.scalar(value, type=dtype)


def after(table: pa.Table, column: str, cutoff: Any) -> pa.Table:
    """The rows of `table` whose bucket `column` starts after `cutoff`."""
    col = table.column(column)
    return table.filter(_call("greater", col, _scalar(cutoff, col.type)))


def through(table: pa.Table, column: str, cutoff: Any) -> pa.Table:
    """The rows of `table` whose bucket starts at or before `cutoff`."""
    col = table.column(column)
    return table.filter(_call("less_equal", col, _scalar(cutoff, col.type)))


def buckets(table: pa.Table, column: str) -> int:
    """How many distinct buckets `table` has."""
    return _call("count_distinct", table.column(column)).as_py() if table.num_rows else 0


def instants_schema(schema: pa.Schema) -> pa.Schema:
    """`schema` with each timestamp that has a time zone labelled UTC (#1725): an
    engine labels an instant with its session's or the host's zone (DuckDB gives
    `tz=Europe/Berlin` under that `TimeZone`), and the instant is the same."""
    return pa.schema(
        [
            pa.field(f.name, pa.timestamp(f.type.unit, tz="UTC"), f.nullable, f.metadata)
            if pa.types.is_timestamp(f.type) and f.type.tz not in (None, "UTC")
            else f
            for f in schema
        ],
        metadata=schema.metadata,
    )


def modelled_schema(schema: pa.Schema) -> pa.Schema:
    """`schema`, an engine's, with the types of the model: instants labelled UTC
    (`instants_schema`), and times of day in microseconds, which Polars and Spark give in
    nanoseconds (#7061)."""
    fields = [f.with_type(times_in_micros(f.type)) for f in instants_schema(schema)]
    return pa.schema(fields, metadata=schema.metadata)


def modelled(table: pa.Table) -> pa.Table:
    """`table` with the types of the model (`modelled_schema`): a native cast, no loop over the
    values. It raises `pa.ArrowInvalid` where a time has digits below a microsecond."""
    schema = modelled_schema(table.schema)
    return table if schema.equals(table.schema) else to_schema(table, schema)


def arrow_of(z: pa.Table | Native) -> pa.Table:
    return modelled(z if isinstance(z, pa.Table) else z.to_arrow())


def _pairs(rows: pa.Table, rounded: Sequence[str]) -> tuple[Any, Any] | None:
    """The rows of a weighted difference, grouped by their values in the columns
    that aren't `rounded`: each row's group, and per group `alone` (one row on
    each side, with as many copies) and each rounded column's `lo`, `hi`, number
    of values `n` and of NaNs `nan`. None where a column can't be grouped by."""
    ids: Any = pa.repeat(pa.scalar(0, pa.int64()), rows.num_rows)
    for c in (c for c in rows.column_names if c not in {*rounded, WEIGHT}):
        try:
            values = canonical_key(rows.column(c).combine_chunks())
            codes = values.dictionary_encode(null_encoding="encode").indices.cast(pa.int64())
        except pa.ArrowNotImplementedError:
            return None  # a list
        ids = _call("add", _call("multiply", ids, len(codes) + 1), codes)
        ids = ids.dictionary_encode().indices.cast(pa.int64())
    columns, how = {"id": ids, "w": rows.column(WEIGHT)}, [("w", "sum"), ("w", "count")]
    for i, c in enumerate(rounded):
        columns[f"x{i}"] = rows.column(c).cast(pa.float64())
        columns[f"nan{i}"] = _call("is_nan", columns[f"x{i}"]).cast(pa.int64())
        how += [(f"x{i}", "min"), (f"x{i}", "max"), (f"x{i}", "count"), (f"nan{i}", "sum")]
    groups: Any = pa.table(columns).group_by("id").aggregate(how)
    alone = _call("and", _call("equal", groups["w_sum"], 0), _call("equal", groups["w_count"], 2))
    return ids, groups.append_column("alone", alone)


def beyond_rounding(rows: pa.Table, largest: Mapping[str, float]) -> pa.Table:
    """Of the rows by which two computations of one table differ (`rows`,
    weighted), those that the order in which an engine adds doubles doesn't
    explain (#5564, ruling 545). `largest` has the columns it reaches, each with
    the size of the largest double it is computed from. Two rows are one if they
    are alone in having their other values, one on each side, and each rounded
    pair is within 2^-30 of the greater, or 2^-40 of `largest`. That is a
    threshold and no bound. A NULL, a NaN and an infinity are close to
    themselves alone."""
    if not largest or not rows.num_rows or (found := _pairs(rows, list(largest))) is None:
        return rows
    ids, groups = found
    same: Any = groups["alone"]
    for i, size_read in enumerate(largest.values()):
        lo, hi = groups[f"x{i}_min"], groups[f"x{i}_max"]
        n, nans = groups[f"x{i}_count"], _call("coalesce", groups[f"nan{i}_sum"], 0)
        size = _call("max_element_wise", _call("abs", lo), _call("abs", hi))
        within = _call("multiply", size, 2.0**-30)
        within = _call("max_element_wise", within, pa.scalar(size_read * 2.0**-40))
        near = _call("less_equal", _call("subtract", hi, lo), within)
        near = _call("or", _call("equal", lo, hi), _call("and", _call("is_finite", size), near))
        numbers = _call("and", _call("equal", n, 2), _call("equal", nans, 0))
        close = _call("and", numbers, _call("coalesce", near, False))
        neither = _call("or", _call("equal", n, 0), _call("equal", nans, 2))
        same = _call("and", same, _call("or", close, neither))
    alike = groups["id"].filter(same)
    return rows.filter(_call("invert", _is_in(ids, alike.combine_chunks())))


def one_pair(rows: pa.Table, rounded: Sequence[str]) -> tuple[str, float, float] | None:
    """A rounded column, with the stored and the computed value of two rows that
    agree in every other column, if all of `rows` are such pairs."""
    if not rounded or not rows.num_rows or (found := _pairs(rows, rounded)) is None:
        return None
    ids, groups = found
    if not _call("all", groups["alone"]).as_py():
        return None  # a row was lost, or changed in an exact column
    pair = rows.filter(_call("equal", ids, groups["id"][0]))
    stored, now = (part(pair).to_pylist()[0] for part in (negative, positive))
    return next(((c, stored[c], now[c]) for c in rounded if stored[c] != now[c]), None)


def _codes(values: Any) -> pa.Array:
    """A number for each distinct value of a key column, NULL being one: an identity boundary
    (D31), with one zero and one NaN."""
    if not pa.types.is_nested(values.type):
        return canonical_key(values).dictionary_encode(null_encoding="encode").indices
    # Arrow encodes no struct and no list.
    seen: dict[object, int] = {}
    return pa.array([seen.setdefault(value_key(v), len(seen)) for v in values.to_pylist()])


def by_keys(
    state: pa.Table, columns: Sequence[str], keys: pa.Table, *, keep: bool = True
) -> pa.Table:
    """The rows of `state` whose `columns` equal a row of `keys` (the same
    number of columns, in order), NULLs equal; with `keep=False`, the other
    rows."""
    if not keys.num_rows or not state.num_rows:
        return state.slice(0, 0) if keep else state
    # Each key column as `_codes` over both tables, so a hash join matches
    # NULLs, and the stored values stay raw. Encoded after the chunks are
    # combined, since pyarrow cannot unify per-chunk dictionaries that hold NULL.
    n = state.num_rows
    # The join sees the row numbers and the keys alone: it takes no list column.
    left, right = {"row": _indices(n)}, {}
    for i, c in enumerate(columns):
        t = state.schema.field(c).type
        both = pa.chunked_array([*state.column(c).chunks, *keys.column(i).cast(t).chunks], type=t)
        codes = _codes(both.combine_chunks())
        left[f"k{i}"], right[f"k{i}"] = codes[:n], codes[n:]
    how = "left semi" if keep else "left anti"
    hits = pa.table(left).join(pa.table(right), list(right), join_type=how)
    return state.take(hits.column("row"))
