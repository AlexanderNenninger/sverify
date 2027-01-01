"""Counterexamples for unproved postconditions.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.

When Lean cannot prove a postcondition, `verify` searches for small input
tables that meet the preconditions and make the postcondition fail: a row
where it is FALSE or NULL, or for `unique`, two output rows with the same
key. Each candidate is evaluated by `Rel.eval` (`substrait-check` on the plans
with the tables inlined, `sverify._lean_eval`), so a counterexample is real.
Finding none says nothing: the search is bounded.

Candidates are drawn from a small domain per column type: a few simple
values, NULL for nullable columns, and the constants of the plans with their
neighbours (the boundaries a filter or a condition compares against). Tables
grow from one row to three. A counterexample is then shrunk: rows are
dropped, and values replaced by simpler ones, while it stays one.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import random
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import ibis.expr.datatypes as dt_types

from sverify._lean_eval import lean_values, with_tables
from sverify._plan_read import objects
from sverify._unsupported import MemoryLimitError
from sverify.plan_json import is_utc

EPOCH = dt.datetime(1970, 1, 1)


class OutOfCalendar(str):
    """A date or timestamp beyond Python's years 1 to 9999, shown as its count
    (`<out of calendar: N µs>`) so that it is not read as a value. It is a
    string, so JSON writes it as its text."""

    def __repr__(self) -> str:
        return str(self)


@dataclass(frozen=True)
class Counterexample:
    """Input tables that meet the preconditions, and the transformation's
    output on them (`Rel.eval`), which violates the postcondition."""

    tables: dict[str, list[tuple]]
    """The rows of each input table."""
    output: list[tuple]
    """The transformation's output rows on them."""
    columns: dict[str, list[str]]
    """Column names of each input table, and of the output under `""`."""
    types: dict[str, dict[str, str]] = field(default_factory=dict)
    """The types of the context's columns (`sverify_context`), by table: its
    one row reads as values, a parameter's as `param1 (int64) = 5`."""

    def __str__(self) -> str:
        def named(name: str) -> str:
            return f"{name}({', '.join(self.columns[name])})"

        def shown(name: str, rows: list[tuple]) -> str:
            if name not in self.types or len(rows) != 1:
                return f"{named(name)} = {rows!r}"
            ts = self.types[name]
            return ", ".join(
                f"{c} ({ts[c]}) = {v!r}" if c in ts else f"{c} = {v!r}"
                for c, v in zip(self.columns[name], rows[0], strict=True)
            )

        inputs = ", ".join(shown(n, rows) for n, rows in self.tables.items())
        out = f"({', '.join(self.columns[''])})"
        return f"{inputs} gives {out} = {self.output!r}"


Domain = list[object]


def _as_values(row: tuple, types: Sequence[dt_types.DataType]) -> tuple:
    """An output row of `Rel.eval`, which counts a date in days and a
    timestamp in its column's unit, with its dates and timestamps as the input
    rows hold them. A nanosecond column's values are the search's datetimes,
    whole microseconds (ruling 457). One outside Python's years 1 to 9999,
    which a computed column may hold, is shown as the model's count
    (`OutOfCalendar`)."""

    def value(v: object, t: dt_types.DataType) -> object:
        if isinstance(v, int) and not isinstance(v, bool):
            unit = "days" if t.is_date() else "ns" if t.is_timestamp() and t.scale == 9 else "µs"  # type: ignore[attr-defined]
            try:
                if t.is_date():
                    return (EPOCH + dt.timedelta(days=v)).date()
                if t.is_timestamp():
                    us = v // 1000 if t.scale == 9 else v  # type: ignore[attr-defined]
                    return EPOCH + dt.timedelta(microseconds=us)
            except OverflowError:
                return OutOfCalendar(f"<out of calendar: {v} {unit}>")
        return v

    return tuple(value(v, t) for v, t in zip(row, types, strict=False))


def _plan_literals(plans: Sequence[dict]) -> dict[str, set[object]]:
    """The constants of the plans, by kind."""
    found: dict[str, set[object]] = {"int": set(), "float": set(), "str": set(), "ts": set()}

    for node in objects(list(plans)):
        lit = node.get("literal")
        if isinstance(lit, dict):
            for key in ("i8", "i16", "i32", "i64"):
                if key in lit and abs(int(lit[key])) < 2**53:
                    found["int"].add(int(lit[key]))
            if isinstance(lit.get("fp64"), int | float):
                found["float"].add(float(lit["fp64"]))
            if isinstance(lit.get("string"), str):
                found["str"].add(lit["string"])
            ts = lit.get("precisionTimestamp") or {}
            if "value" in ts and ts.get("precision", 6) == 6:
                found["ts"].add(int(ts["value"]))
    return found


def domain(dtype: dt_types.DataType, literals: Mapping[str, set[object]]) -> Domain | None:
    """Values to try for a column, simplest first; None if the type is not
    supported."""
    values: Domain
    if dtype.is_integer():
        near = sorted({v + d for v in literals["int"] for d in (-1, 0, 1)}, key=abs)  # type: ignore[operator]
        values = [0, 1, -1, *near, 2]
    elif dtype.is_floating():
        near = sorted(
            {v + d for v in literals["float"] for d in (-0.5, 0.0, 0.5)},  # type: ignore[operator]
            key=abs,
        )
        values = [0.0, 1.5, -1.0, *near, math.nan, math.inf, -math.inf]
    elif dtype.is_string():
        values = ["", "a", *sorted(literals["str"]), "b"]  # type: ignore[type-var]
    elif dtype.is_boolean():
        values = [False, True]
    elif dtype.is_timestamp() and (dtype.timezone is None or is_utc(dtype.timezone)):  # type: ignore[attr-defined]
        micros = sorted({v + d for v in literals["ts"] for d in (-1, 0, 1)})  # type: ignore[operator]
        # Python's datetimes stop at years 1 and 9999.
        lo, hi = dt.datetime.min - EPOCH, dt.datetime.max - EPOCH
        near_ts = [
            EPOCH + dt.timedelta(microseconds=m)
            for m in micros
            if lo <= dt.timedelta(microseconds=m) <= hi
        ]
        values = [EPOCH, dt.datetime(2024, 1, 1), *near_ts]
        if dtype.timezone is not None:  # type: ignore[attr-defined]
            # An instant (D53): the same microseconds, labelled UTC.
            values = [v.replace(tzinfo=dt.UTC) for v in values]  # type: ignore[attr-defined]
    elif dtype.is_date():
        values = [EPOCH.date(), dt.date(2024, 1, 1)]
    else:
        return None
    unique: Domain = []
    for v in values:
        if not any(v is u or (type(v) is type(u) and v == u) for u in unique):
            unique.append(v)
    if dtype.nullable:
        unique.insert(1, None)
    return unique


class _Search:
    def __init__(
        self,
        schemas: Mapping[str, Any],
        requires: Sequence[tuple[str, dict]],
        keys: Mapping[str, Sequence[Sequence[int]]],
        transform: dict,
        violated: Callable[[dict[str, list[tuple]]], bool],
        domains: dict[str, list[Domain]],
        references: Mapping[str, Sequence[Sequence[Any]]],
        rows: Mapping[str, int] | None = None,
        limits: Mapping[str, Sequence[Any]] | None = None,
    ):
        self.rows = rows or {}
        self.limits = limits or {}
        self.schemas = schemas
        self.references = references
        self.requires = requires
        self.keys = keys
        self.transform = transform
        self.violated = violated
        self.domains = domains

    def admissible(self, tables: dict[str, list[tuple]]) -> bool:
        """The tables meet every precondition."""
        if any(len(tables.get(t, [])) != n for t, n in self.rows.items()):
            return False
        for name, positions in self.keys.items():
            for cols in positions:
                seen = [tuple(r[i] for i in cols) for r in tables.get(name, [])]
                if len(set(seen)) < len(seen):
                    return False
        for name, conds in self.limits.items():
            names = list(self.schemas[name].names)
            dicts = [dict(zip(names, r, strict=True)) for r in tables.get(name, [])]
            if any(c._violating(dicts, repr, lambda _: []) for c in conds):
                return False
        for name, fks in self.references.items():
            for cols, other_table, others in fks:
                present = {repr([r[i] for i in others]) for r in tables.get(other_table, [])}
                for r in tables.get(name, []):
                    parts = [r[i] for i in cols]
                    if all(v is not None for v in parts) and repr(parts) not in present:
                        return False
        return all(all(v is True for (v,) in evaluate(plan, tables)) for _, plan in self.requires)

    def counterexample(self, tables: dict[str, list[tuple]]) -> bool:
        try:
            return self.admissible(tables) and self.violated(tables)
        except MemoryLimitError:
            raise  # the checker was stopped: not about this candidate (#1074)
        except Exception:  # noqa: BLE001 - a value Lean or the reader can't handle: skip it
            return False

    def smaller(self, tables: dict[str, list[tuple]]) -> Iterator[dict[str, list[tuple]]]:
        """Tables with one row fewer, then with one value simpler (earlier in
        its domain)."""
        for name, rows in tables.items():
            for i in range(len(rows)):
                yield {**tables, name: rows[:i] + rows[i + 1 :]}
        for name, rows in tables.items():
            for i, row in enumerate(rows):
                for j, v in enumerate(row):
                    for simpler in self.domains[name][j]:
                        if simpler is v or (type(simpler) is type(v) and simpler == v):
                            break
                        new = row[:j] + (simpler,) + row[j + 1 :]
                        yield {**tables, name: rows[:i] + [new] + rows[i + 1 :]}

    def shrink(self, tables: dict[str, list[tuple]]) -> dict[str, list[tuple]]:
        while True:
            for smaller in self.smaller(tables):
                if self.counterexample(smaller):
                    tables = smaller
                    break
            else:
                return tables


def evaluate(plan: dict, tables: Mapping[str, list[tuple]]) -> list[tuple]:
    """`Rel.eval` of a plan over the given rows. It raises `LeanRaised` where
    the portable semantics raises, where `Rel.eval` has a value (a NULL, #4441), but
    for a join condition that raises only on a pair without matching keys
    (`sverify._lean_eval.lean_raises`)."""
    return lean_values(json.dumps(with_tables(plan, tables)))


def search(
    schemas: Mapping[str, Any],
    requires: Sequence[tuple[str, dict]],
    keys: Mapping[str, Sequence[Sequence[int]]],
    transform: dict,
    ensures: dict | Sequence[int],
    budget: int = 200,
    seed: int = 0,
    references: Mapping[str, Sequence[Sequence[Any]]] | None = None,
    output_types: Sequence[dt_types.DataType] | None = None,
    rows: Mapping[str, int] | None = None,
    shown: Mapping[str, Mapping[str, str]] | None = None,
    limits: Mapping[str, Sequence[Any]] | None = None,
) -> Counterexample | None:
    """Small input tables meeting `requires` (condition plans per table),
    `keys` (unique column positions per table) and `references` (foreign keys
    per table: column positions, referenced table, its column positions;
    a row with a NULL part is exempt) on
    which `ensures` fails.

    `ensures` is a condition plan over the transformation's output (it fails
    on a value that is not TRUE) or the column positions of a key of the
    output (it fails on a repeated key). At most `budget` candidates are tried.
    A table in `rows` has exactly that many rows (the context, its one),
    `limits` gives the other table conditions of `requires` (`max_rows`,
    `rows_per`, `non_overlapping`, `arrives_within`) by table, and
    `shown` gives the types a counterexample shows a table's columns with."""
    rows = rows or {}
    plans = [transform, *(p for _, p in requires)]
    if isinstance(ensures, dict):
        plans.append(ensures)
    literals = _plan_literals(plans)
    domains: dict[str, list[Domain]] = {}
    for name, schema in schemas.items():
        cols = [domain(t, literals) for _, t in schema.items()]
        if any(d is None for d in cols):
            return None
        domains[name] = cols  # type: ignore[assignment]

    if isinstance(ensures, dict):
        plan = ensures

        def violated(tables: dict[str, list[tuple]]) -> bool:
            return any(v is not True for (v,) in evaluate(plan, tables))

    else:
        key = list(ensures)

        def violated(tables: dict[str, list[tuple]]) -> bool:
            seen = [tuple(r[i] for i in key) for r in evaluate(transform, tables)]
            # Lean prints a double with six decimals: two keys that read alike
            # may differ, so a key with a double repeats on no evidence.
            seen = [k for k in seen if not any(isinstance(v, float) for v in k)]
            return len(set(map(repr, seen))) < len(seen)

    s = _Search(
        schemas, requires, keys, transform, violated, domains, references or {}, rows, limits
    )
    rng = random.Random(seed)
    for n in (1, 2, 3):
        # The budget spread over the three sizes, the smallest first: a budget
        # below three still tries (#4502 Z78).
        for _ in range(budget // 3 + (n <= budget % 3)):
            tables = {
                name: [tuple(rng.choice(d) for d in doms) for _ in range(rows.get(name, n))]
                for name, doms in domains.items()
            }
            if s.counterexample(tables):
                tables = s.shrink(tables)
                columns = {name: list(schema.names) for name, schema in schemas.items()}
                columns[""] = list(transform["relations"][0]["root"]["names"])
                output = evaluate(transform, tables)
                if output_types is not None:
                    output = [_as_values(r, output_types) for r in output]
                types = {t: dict(ts) for t, ts in (shown or {}).items()}
                return Counterexample(tables, output, columns, types)
    return None
