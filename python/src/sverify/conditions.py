"""Conditions on a whole table and their checks on data: `unique`, `key`,
`references`, `arrives_within`, `max_rows`, `rows_per`, `approx`, how a
condition reads (`label`, `resolve`), and what a check established
(`Postcondition`, `Discharged`, `PreconditionError`).

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release, except `label`, which `sverify` exports. The
layers are in `docs/layers.md`.
"""

from __future__ import annotations

import itertools
import json
import math
import operator
import re
from collections import Counter
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Context, Decimal, InvalidOperation
from fractions import Fraction
from typing import TYPE_CHECKING, Any, ClassVar, Literal

import ibis
import ibis.expr.datatypes as dt
import ibis.expr.operations as ops
import ibis.expr.types as ir
from ibis.common.deferred import Deferred

from sverify import observation as _observation
from sverify._duration import Duration, duration
from sverify._meta import fresh
from sverify._unsupported import ROWS_ASIDE, ROWS_HELD, ConditionTypeError, SverifyError
from sverify.counterexample import Counterexample
from sverify.observation import Lenses

if TYPE_CHECKING:
    import pyarrow as pa

    from sverify._plugins import Store
    from sverify.report import Condition, ConditionMeaning, Needed, UnprovedReason


_Rows = Callable[[str], list[dict]]
"""The rows of a table, by name."""


_KeyResult = Callable[[], tuple[bool, Counterexample | None]]
"""The checker's next key result, and its counterexample."""


class TableCondition:
    """A condition on a whole table or its batches, not on each row: `Unique`,
    `References`, `ArrivesWithin`, `MaxRows` and `RowsPer`. Each kind carries
    its label, how it is counted on data, its entry in the checker's contract
    and how a source's batch checks it."""

    _entry: ClassVar[str | None] = None
    """The checker contract's entry for it in `requires` (None: none)."""
    _on_state: ClassVar[bool] = False
    """Stored rows can break it together with the rows a batch inserts, so a view checks it on
    its new state: on the rows near the batch (`_near`), or on every row."""
    _batched: ClassVar[bool] = False
    """A source's batch checks it by `_check_batch` (or against the
    watermark), not as a row condition on the inserted rows."""

    @property
    def _label(self) -> str:
        raise NotImplementedError

    def _count_query(self, table: ir.Table, tables: Callable[[str], ir.Table]) -> ir.Table:
        """A relation of one row and one column, `v`, that counts how many rows
        of the bound `table` break it, before `_settle`; `tables` gives the other
        tables of the connection by name. It is an ordinary Ibis relation: the
        engine that runs the plan counts it, with the portable profile's meaning
        (`sverify.report.violations`)."""
        raise NotImplementedError

    @property
    def _reads(self) -> tuple[str, ...]:
        """The columns of its own table that `_count_query` reads. Of the rows of a table that
        meets the condition, only those that equal a new row in them can break it together with
        that row, unless there is a `_near`: the others change neither whether the two break it
        nor how many rows do. Without any, every row counts."""
        raise NotImplementedError

    def _near(self, table: ir.Table, rows: ir.Table) -> ir.Table | None:
        """The rows of `table`, which meets the condition, that can break it together with
        `rows`, both with the columns `_reads`; None: those that equal one of them."""
        return None

    def _settle(self, v: int | None) -> int:
        """The number of violations from the `v` its `_count_query` gives (NULL
        for a sum over no groups)."""
        return int(v or 0)

    def _violating(self, rows: list[dict], key: Callable[[Any], Any], other: _Rows) -> list[dict]:
        """The `rows` that break it, with values compared by `key`, and
        `other` the rows of another table."""
        raise NotImplementedError

    def _plan_entry(self, t: str, names: Callable[[str], Sequence[str]]) -> Any:
        """Its value in the checker contract's `_entry` for table `t`, by
        column positions; `names` gives a table's column names."""
        return None

    def _per_key(self) -> tuple[tuple[str, ...], int] | None:
        """At most so many rows per combination of these columns, if it says so."""
        return None

    def _capped_by(self, rows: int) -> bool:
        """A table of at most `rows` rows meets it."""
        return False

    def _ensured(self, out: dict, key: _KeyResult) -> Postcondition:
        """What the checker's output `out` proved of it as a postcondition;
        `key` gives the next key result and its counterexample."""
        raise NotImplementedError

    def _check_batch(
        self, t: str, inserts: pa.Table, new: pa.Table | Any, *, store: Store
    ) -> Discharged | None:
        """Check it on a batch of source `t` that inserts `inserts`, against
        the `new` table, raising `PreconditionError`; None if the batch is
        checked elsewhere. `store` is the pipeline's, which reads `new`
        where its engine holds it (ruling 403, amendment E)."""
        return None


def _positions(cols: Sequence[str], names: Sequence[str], what: str = "unique") -> list[int]:
    """The positions of `cols` in `names`; `what` names the condition whose
    columns they are, for the refusal."""
    missing = [c for c in cols if c not in names]
    if missing:
        raise ValueError(f"{what}() names unknown columns: {missing}")
    return [list(names).index(c) for c in cols]


def _count(count: ir.Scalar) -> int:
    """The value of an Ibis count, fetched through Arrow: Ibis 12 converts
    `execute()`'s scalar through pandas, which warns under pandas 3.1
    (#479). For the row-wise conditions Ibis counts itself."""
    return int(count.to_pyarrow().as_py())


def rows_by(table: ir.Table, cols: Sequence[str]) -> tuple[ir.Table, str]:
    """Each key `cols` of `table`, NULLs being one key, with its number of rows, and the name
    of the column that holds the number, which no key has (#6512)."""
    n = fresh("__sverify_n", cols)
    return table.group_by(list(cols)).aggregate(**{n: ibis._.count()}), n


@dataclass(frozen=True)
class Unique(TableCondition):
    """No two rows agree on these columns (see `unique`).

    Attributes:
        cols: The key's column names, in the order given to `unique`.
    """

    cols: tuple[str, ...]

    _entry: ClassVar[str | None] = "keys"
    _on_state: ClassVar[bool] = True
    _batched: ClassVar[bool] = True

    @property
    def _label(self) -> str:
        return f"unique({', '.join(self.cols)})"

    @property
    def _reads(self) -> tuple[str, ...]:
        return self.cols

    def _count_query(self, table: ir.Table, tables: Callable[[str], ir.Table]) -> ir.Table:
        # Rows beyond the first of each key (NULLs are one key).
        keys, n = rows_by(table, self.cols)
        return keys.aggregate(v=(keys[n] - 1).sum())

    def _violating(self, rows: list[dict], key: Callable[[Any], Any], other: _Rows) -> list[dict]:
        keys = Counter(key(tuple(r[c] for c in self.cols)) for r in rows)
        return [r for r in rows if keys[key(tuple(r[c] for c in self.cols))] > 1]

    def _plan_entry(self, t: str, names: Callable[[str], Sequence[str]]) -> Any:
        return _positions(self.cols, names(t))

    def _per_key(self) -> tuple[tuple[str, ...], int] | None:
        return self.cols, 1

    def _ensured(self, out: dict, key: _KeyResult) -> Postcondition:
        ok, cex = key()
        value = "a key" if ok else "not shown to be a key"
        return Postcondition(self._label, ok, value, cex)

    def _check_batch(
        self, t: str, inserts: pa.Table, new: pa.Table | Any, *, store: Store
    ) -> Discharged | None:
        if inserts.num_rows and (clash := store.duplicate_keys(new, self.cols, inserts)):
            raise PreconditionError(
                f"{clash} inserted key(s) of {t} violate {self._label}{ROWS_ASIDE}",
                source=t,
                condition=self,
                rows=_duplicate_rows(inserts, new, self.cols, store=store),
            )
        return Discharged(t, self._label, ON_DATA)


def ensures_keys(ensures: Sequence[object], names: Sequence[str]) -> list[list[int]]:
    """The output positions of each key postcondition (`unique`), in order:
    what the checker proves of them, for `verify` and an import alike."""
    return [_positions(c.cols, names) for c in ensures if isinstance(c, Unique)]


def unique(*cols: str) -> Unique:
    """A key: at most one row per combination of `cols`.

    In `requires` it is an assumption about an input (checked on the data when
    the input is bound to a backend); in `ensures` it is proved by
    `Rel.keys_sound` from the input keys and the transformation.

    Args:
        *cols: The names of the key's columns.

    Returns:
        A `Unique` condition, for `requires` or `ensures`.
    """
    return Unique(tuple(cols))


@dataclass(frozen=True)
class Key:
    """A key whose columns are never NULL (see `key`): `unique(*cols)` and
    `"col" IS NOT NULL` for each column, which it stands for in `requires`
    and `ensures`.

    Attributes:
        cols: The key's column names, in the order given to `key`.
    """

    cols: tuple[str, ...]

    @property
    def conditions(self) -> list[Condition]:
        """The conditions it stands for: the `unique` key, then each
        column's NOT NULL, as SQL."""
        return [Unique(self.cols), *map(NotNull, self.cols)]


def key(*cols: str) -> Key:
    """A primary key: at most one row per combination of `cols`, and no NULL
    in any of them. `sv.key("id")` is `sv.unique("id")` and `'"id" IS NOT
    NULL'`, which it stands for in the contract and the report.

    Args:
        *cols: The names of the key's columns.

    Returns:
        A `Key`, for `requires` or `ensures`.
    """
    if not cols:
        raise ValueError("key() needs at least one column")
    return Key(tuple(cols))


def expand_keys(conds: Sequence[Condition]) -> list[Condition]:
    """`conds` with each `key` replaced by the conditions it stands for, and
    each `threshold` by its strict condition, which `ensures` proves."""
    out: list[Condition] = []
    for c in conds:
        if isinstance(c, Threshold):
            c = c.cond
        out += c.conditions if isinstance(c, Key) else [c]
    return out


@dataclass(frozen=True)
class DatasetKind:
    """A kind of check on a dataset as a whole, which sverify does not prove:
    its conditions hold on each row.

    Attributes:
        code: The reason code a reader records (`Unread.kind`, sverify-dbt's
            `TestResult.reason`), on which a tool can leave the check to the
            data tool that runs it.
        name: The kind, as the refusal names it.
        examples: The checks of this kind.
    """

    code: str
    name: str
    examples: str

    def refusal(self) -> str:
        """The refusal of a check of this kind."""
        return f"{self.name} ({self.examples}): sverify proves conditions on each row"


DATASET_KINDS: dict[str, DatasetKind] = {
    k.code: k
    for k in (
        DatasetKind(
            "aggregate_statistic",
            "aggregate statistic",
            "an average, sum, quantile or distinct count",
        ),
        DatasetKind("row_count_lower_bound", "row-count lower bound", "non-empty, at least n rows"),
        DatasetKind("freshness", "freshness against the clock", "the newest row within an hour"),
        DatasetKind(
            "other_dataset",
            "metric of another dataset",
            "row counts or aggregates compared across tables",
        ),
    )
}
"""The kinds of dataset-level check sverify refuses, by reason code. Every
reader names its refusal from here."""


@dataclass(frozen=True)
class Threshold:
    """A check that lets some rows fail, stated by its strict condition (see
    `threshold`). `ensures` proves it by proving `cond`; `requires` refuses
    it, since rows may break `cond`.

    Attributes:
        cond: The strict condition: what every row meets when none fails.
        passes: The comparisons the tool's measure meets when the check passes.
        fails: The comparisons the tool's measure meets when the check fails.
    """

    cond: Any
    passes: tuple[str, ...] = ()
    fails: tuple[str, ...] = ()


_COMPARISON = re.compile(
    r"\s*(?:(?P<op>==|=|!=|<>|<=|>=|<|>)\s*(?P<k>[-+0-9.eE]+)"
    r"|(?P<neg>not\s+)?between\s+(?P<lo>[-+0-9.eE]+)\s*%?\s+and\s+(?P<hi>[-+0-9.eE]+))\s*%?\s*",
    re.IGNORECASE,
)


def _decimal(text: str) -> Decimal:
    """`text`, a number `_COMPARISON` matched, as the decimal it writes."""
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValueError(f"threshold: {text!r} is not a number") from None


def _double(text: str) -> float:
    """`text`, a number `_COMPARISON` matched, as the double it rounds to."""
    try:
        return float(text)
    except ValueError:
        raise ValueError(f"threshold: {text!r} is not a number") from None


def _meets(measure: float | None, comparison: str, exact: bool = False) -> bool:
    """Whether `measure` meets `comparison` ("< 10", "between 0 and 5", "!= 0"),
    as SQL compares: a NULL measure meets none. The comparison's numbers are
    doubles, or with `exact` the decimals as written."""
    m = _COMPARISON.fullmatch(comparison)
    if m is None:
        raise ValueError(
            f"threshold: cannot read the comparison {comparison!r}; write an operator and a "
            "number (`< 10`, `>= 0.95`) or `[not] between a and b`"
        )
    num: Callable[[str], Any] = _decimal if exact else _double
    # Read the operands first: a NULL measure meets none, but a comparison
    # that cannot be read is refused all the same (#4502 Z81).
    k, lo, hi = (num(m[g] or "0") for g in ("k", "lo", "hi"))  # an absent group reads unused
    if measure is None:
        return False
    if exact:
        measure = Decimal(measure)  # type: ignore[assignment]
    if m["op"]:
        return {
            "==": measure == k,
            "=": measure == k,
            "!=": measure != k,
            "<>": measure != k,
            "<": measure < k,
            "<=": measure <= k,
            ">": measure > k,
            ">=": measure >= k,
        }[m["op"]]
    inside = lo <= measure <= hi
    return inside != bool(m["neg"])


def threshold(
    cond: Any,
    *,
    passes: Sequence[str] = (),
    fails: Sequence[str] = (),
    none_failing: float | None = 0,
    empty: float | None = 0,
) -> Threshold:
    """A check that lets some rows fail (Great Expectations' `mostly`, Soda's
    `invalid_count < 10` or `*_percent`, dbt's `error_if` and `warn_if`),
    stated by its strict condition `cond`.

    When `cond` holds on every row, no row fails, so the check passes if the
    tool's measure at that point meets its threshold: `none_failing` on a
    table with rows, `empty` on an empty one, where the tool's own SQL
    decides. `threshold` checks both, and the result in `ensures` is proved
    when `cond` is. It is no precondition: `requires` refuses it.

    Args:
        cond: The strict condition, in any form `ensures` takes.
        passes: The comparisons the measure meets when the check passes, as
            the tool writes its threshold: `"< 10"`, `">= 0.95"`,
            `"between 0 and 5"`, `"not between 0 and 5"`.
        fails: The comparisons the measure meets when the check fails, as
            dbt's `error_if` and `warn_if`: `"!= 0"`, `"> 10"`.
        none_failing: The measure when no row fails, on a table with rows:
            0 for a count or share of failing rows, 1 for a share of passing
            rows, None when the tool's SQL gives NULL (`SUM` of no rows).
        empty: The measure on an empty table, or None when the tool's SQL
            gives NULL or an error there (a share that divides by the row
            count).

    Returns:
        A `Threshold`, for `ensures`.

    Raises:
        ValueError: The check fails even when no row breaks `cond` (on a table
            with rows or on an empty one), it has no comparison, or a
            comparison cannot be read.

    Examples:
        Soda's `invalid_count < 10` for valid values S, M and L:

        ```python
        sv.threshold("size IN ('S', 'M', 'L') OR size IS NULL", passes=["< 10"])
        ```
    """
    passes, fails = tuple(passes), tuple(fails)
    if not passes and not fails:
        raise ValueError("threshold: give the comparisons the check passes or fails on")
    for where, measure in (("when every row meets it", none_failing), ("on an empty table", empty)):
        # The tool may compare its numbers as doubles or as written: both
        # readings agree, or a rounded literal (`<= -1e-400`) could pass a
        # check the measure fails (#4475 X34).
        ok = all(
            all(_meets(measure, c, exact) for c in passes)
            and not any(_meets(measure, c, exact) for c in fails)
            for exact in (False, True)
        )
        if not ok:
            raise ValueError(
                f"threshold: the check fails {where} (its measure is "
                f"{'NULL' if measure is None else measure}), so its strict condition does not "
                "prove it"
            )
    return Threshold(cond, passes, fails)


def _value_kind(t: Any) -> Any:
    """The kind of value a column of type `t` holds in the model
    (`Value`): every integer width is one, a decimal one per scale. A
    reference is value equality, so it holds only within one kind (#4475)."""
    if t.is_integer():
        return "int"
    if t.is_decimal():
        return ("decimal", t.scale)
    if t.is_timestamp():
        return "timestamp"
    return t.copy(nullable=True)


@dataclass(frozen=True)
class References(TableCondition):
    """A foreign key: every row whose `cols` are all non-NULL has a row of
    `table` whose `others` equal them, part by part (see `references`).

    Attributes:
        cols: The referencing columns, in the table the condition is on.
        table: The name of the referenced table.
        others: The referenced columns of `table`; part i of `cols` refers to
            part i of `others`.
    """

    cols: tuple[str, ...]
    table: str
    others: tuple[str, ...]

    _entry: ClassVar[str | None] = "references"
    _on_state: ClassVar[bool] = True

    @property
    def _label(self) -> str:
        if len(self.cols) == 1:
            return f"references({self.cols[0]}, {self.table}.{self.others[0]})"
        cols, others = ", ".join(self.cols), ", ".join(self.others)
        return f"references(({cols}), {self.table}.({others}))"

    @property
    def _reads(self) -> tuple[str, ...]:
        return self.cols

    def _count_query(self, table: ir.Table, tables: Callable[[str], ir.Table]) -> ir.Table:
        other = tables(self.table)
        present = table.filter([table[c].notnull() for c in self.cols])
        on = [present[c] == other[o] for c, o in zip(self.cols, self.others, strict=True)]
        missing = present.anti_join(other, on)
        return missing.aggregate(v=missing.count())

    def _violating(self, rows: list[dict], key: Callable[[Any], Any], other: _Rows) -> list[dict]:
        present = {tuple(key(r[o]) for o in self.others) for r in other(self.table)}
        return [
            r
            for r in rows
            if all(r[c] is not None for c in self.cols)
            and tuple(key(r[c]) for c in self.cols) not in present
        ]

    def _plan_entry(self, t: str, names: Callable[[str], Sequence[str]]) -> Any:
        try:
            other = names(self.table)
        except KeyError:
            raise ValueError(f"references() names an unknown table: {self.table!r}") from None
        return [
            _positions(self.cols, names(t), "references"),
            self.table,
            _positions(self.others, other, "references"),
        ]

    def check_types(self, t: str, schemas: Mapping[str, Any]) -> None:
        """Refuse a pair of columns that do not compare, on which the data
        check's join would fail (`ConditionTypeError`, a `TypeError`)."""

        if t not in schemas or self.table not in schemas:
            return
        for c, o in zip(self.cols, self.others, strict=True):
            a = schemas[t][c] if c in schemas[t].names else None
            b = schemas[self.table][o] if o in schemas[self.table].names else None
            if a is not None and b is not None and _value_kind(a) != _value_kind(b):
                raise ConditionTypeError(
                    f"{self._label} on {t}: {t}.{c} is {a} and {self.table}.{o} is {b}, "
                    "which do not compare: a reference holds between values of one kind "
                    "(integers, or decimals of one scale, …); cast one column to the other's "
                    "type first"
                )

    def _ensured(self, out: dict, key: _KeyResult) -> Postcondition:
        return Postcondition(self._label, False, "foreign keys are not proved")


def references(
    *cols: str,
    to: ir.Column | Sequence[ir.Column] | tuple[str, str | Sequence[str]] | None = None,
) -> References:
    """A foreign key: every row whose `cols` are all non-NULL has a row of the
    referenced table whose columns `to` equal them, part by part (SQL's MATCH
    SIMPLE: a row with a NULL part is exempt).

    In `requires` it is checked on the data like `unique` (the referenced
    table must be bound to the same backend). With a key on the referenced
    column it lets `Rel.optimize` turn a left join on it into an inner join
    (one column only; the report keeps it internally). Incremental views do
    not check it on batches there yet, and refuse it. In `ensures` with
    `on_unproved="check"` they check it on each batch once every table has its
    change: the rows it inserts, and those that refer to a row it deletes.

    Args:
        *cols: The referencing columns of the input the condition is on.
        to: The referenced columns, keyword-only, in the order of `cols`: an
            Ibis column of a named table (`customers.id`) or a list of them
            from one table, or a `(table, column)` pair of names as `verify`
            and the backend know them, with a list of columns for several.

    Returns:
        A `References` condition, for `requires` and `ensures`.

    Raises:
        TypeError: `to` is missing, or is not columns of one named table.
        ValueError: no columns, a column repeated, or `to` naming another
            number of columns.

    Examples:
        ```python
        sv.references("customer_id", to=customers.id)
        sv.references("customer_id", to=("customers", "id"))
        sv.references("street", "zip", to=[addresses.street, addresses.zip])
        sv.references("street", "zip", to=("addresses", ["street", "zip"]))
        ```
    """
    if not cols:
        raise ValueError("references() needs at least one column")
    if to is None:
        raise TypeError(
            f"references({', '.join(map(repr, cols))}) needs the referenced column: "
            "to=customers.id or to=('customers', 'id')"
        )
    if isinstance(to, ir.Column) or (
        isinstance(to, list | tuple) and to and all(isinstance(c, ir.Column) for c in to)
    ):
        named = [_named_column(c) for c in ([to] if isinstance(to, ir.Column) else to)]
        tables = sorted({t for t, _ in named})
        if len(tables) > 1:
            raise TypeError(f"references(to=...) takes columns of one table, not of {tables}")
        table, others = tables[0], tuple(o for _, o in named)
    else:
        if not (
            isinstance(to, list | tuple)
            and len(to) == 2
            and isinstance(to[0], str)
            and (isinstance(to[1], str) or (isinstance(to[1], list | tuple) and to[1]))
        ):
            raise TypeError(
                f"references(to=...) takes columns of one table (to=customers.id) or a pair "
                f"(table name, column or columns), such as to=('customers', 'id'), not {to!r}"
            )
        table, other = to
        others = (other,) if isinstance(other, str) else tuple(other)
    if len(others) != len(cols):
        raise ValueError(
            f"references() has {len(cols)} column(s) and {len(others)} referenced column(s)"
        )
    for side in (cols, others):
        if dup := sorted({c for c in side if side.count(c) > 1}):
            raise ValueError(f"references() repeats the column(s) {dup}")
    return References(tuple(cols), table, others)


def _named_column(c: ir.Column) -> tuple[str, str]:
    """The table and name of a column of a named table."""
    op = c.op()
    if not (isinstance(op, ops.Field) and isinstance(op.rel, ops.PhysicalTable)):
        raise TypeError("references(to=...) takes a column of a named table, such as customers.id")
    return op.rel.name, op.name


@dataclass(frozen=True)
class ArrivesWithin(TableCondition):
    """Rows arrive at most `lateness` late on `col` (see `arrives_within`).

    Attributes:
        col: The time column, a timestamp.
        lateness: How far behind the latest `col` seen a changed row may be.
    """

    col: str
    lateness: timedelta

    _batched: ClassVar[bool] = True

    @property
    def _label(self) -> str:
        return f"arrives_within({self.col}, {show_duration(self.lateness)})"

    def _count_query(self, table: ir.Table, tables: Callable[[str], ir.Table]) -> ir.Table:
        # On one snapshot, only the NULLs break it; batches are checked by
        # the pipeline against the watermark.
        nulls = table.filter(table[self.col].isnull())
        return nulls.aggregate(v=nulls.count())

    def _violating(self, rows: list[dict], key: Callable[[Any], Any], other: _Rows) -> list[dict]:
        return [r for r in rows if r[self.col] is None]

    def _ensured(self, out: dict, key: _KeyResult) -> Postcondition:
        return Postcondition(self._label, False, "lateness is checked on a source's batches")


def arrives_within(col: str, within: Duration) -> ArrivesWithin:
    """A bound on lateness: every row a batch inserts has `col` at most this
    far behind the largest `col` seen before the batch.

    Only for `requires` on a source. The first refresh checks that `col` has
    no NULLs, and every later batch is checked against the watermark, the
    largest `col` seen minus the lateness. An inserted row before it, or a
    NULL, breaks the precondition and the batch is rejected
    (`PreconditionError`), so nothing is applied. A deleted row before it is
    an expiry, the source's own retention, where it lies in a final bucket of
    every view that drops buckets of `col`; one in a bucket still open rejects
    the batch. An incremental node that aggregates by a time bucket of `col`
    (`ts.truncate("h")`, `ts.bucket(...)`) then drops the buckets that end at
    or before the watermark from its state, since no admissible
    batch changes them (`Retention.final_unchanged` in
    `analysis/Sverify/Analysis/Retention.lean`), and keeps at most
    `⌈lateness / width⌉ + 1` buckets (`Retention.open_buckets_le`).

    Args:
        col: The time column of the input, a timestamp.
        within: The lateness, a `timedelta` or an ISO 8601 duration:
            `arrives_within("ts", "PT15M")`.

    Returns:
        An `ArrivesWithin` condition, for `requires`.

    Raises:
        ValueError: The lateness is negative.
    """
    lateness = duration(within, "arrives_within's lateness")
    if lateness < timedelta(0):
        raise ValueError(f"arrives_within needs a lateness of 0 or more, not {lateness}")
    return ArrivesWithin(col, lateness)


@dataclass(frozen=True)
class MaxRows(TableCondition):
    """At most `n` rows (see `max_rows`).

    Attributes:
        n: The cap.
    """

    n: int

    _entry: ClassVar[str | None] = "max_rows"
    _on_state: ClassVar[bool] = True
    _batched: ClassVar[bool] = True

    @property
    def _label(self) -> str:
        return f"max_rows({self.n})"

    def _count_query(self, table: ir.Table, tables: Callable[[str], ir.Table]) -> ir.Table:
        return table.aggregate(v=table.count())

    def _settle(self, v: int | None) -> int:
        return max(0, int(v or 0) - self.n)

    def _violating(self, rows: list[dict], key: Callable[[Any], Any], other: _Rows) -> list[dict]:
        return rows[self.n :]

    def _plan_entry(self, t: str, names: Callable[[str], Sequence[str]]) -> Any:
        return self.n

    def _capped_by(self, rows: int) -> bool:
        return rows <= self.n

    def _ensured(self, out: dict, key: _KeyResult) -> Postcondition:
        n = out.get("rows")
        value = "no bound on the rows" if n is None else f"at most {n:,} rows"
        return Postcondition(self._label, n is not None and n <= self.n, value)

    def _check_batch(
        self, t: str, inserts: pa.Table, new: pa.Table | Any, *, store: Store
    ) -> Discharged | None:
        if (n := store.row_count(new)) > self.n:
            raise PreconditionError(
                f"{n - self.n} row(s) of {t} violate {self._label}{ROWS_HELD}",
                source=t,
                condition=self,
            )
        return Discharged(t, self._label, ON_DATA)


def max_rows(n: int) -> MaxRows:
    """A cap on an input's row count: at most `n` rows.

    In `requires` it is checked on the data (`COUNT(*) <= n`) like `unique`,
    or proved from the record counts of a Delta or Iceberg table's files; an
    incremental view checks it on every batch. Lean carries the caps through
    the plan (`Rel.maxRows`, and a join on a `unique` key of its right side
    keeps the left side's rows, `Rel.capJoins`), and `Report.rows` bounds
    the output. In `ensures` it is proved from them.

    With a cap, an integer `SUM` of values in `[-m, m]` over at most `n`
    rows, with `n · m < 2⁶³`, is proved to fit 64 bits, and needs no
    check on the data, and a `COUNT` is at most `n`, so `x * COUNT(y)`
    with `x` in `[-m, m]` fits as well. Error bounds of floating-point aggregates grow with
    the number of rows, so `SUM` and `AVG` of doubles get their bounds only
    from inputs with a cap: a sum of at most `n` values in `[lo, hi]` lies
    within the proved tolerance of `[min(lo, n·lo), max(hi, n·hi)]`, and
    their mean within it of `[lo, hi]` (`docs/float-bounds.md`). Caps of
    up to `2³²` rows give bounds.

    Args:
        n: The largest number of rows the input may have.

    Returns:
        A `MaxRows` condition, for `requires` or `ensures`.

    Raises:
        ValueError: `n` is negative.
    """
    if n < 0:
        raise ValueError(f"max_rows needs a cap of 0 or more, not {n}")
    return MaxRows(int(n))


@dataclass(frozen=True)
class RowsPer(TableCondition):
    """At most `n` rows per combination of `cols` (see `rows_per`).

    Attributes:
        cols: The key's column names, in the order given to `rows_per`.
        n: The bound.
    """

    cols: tuple[str, ...]
    n: int

    _entry: ClassVar[str | None] = "rows_per"
    _on_state: ClassVar[bool] = True

    @property
    def _label(self) -> str:
        return f"rows_per({''.join(c + ', ' for c in self.cols)}at_most={self.n})"

    @property
    def _reads(self) -> tuple[str, ...]:
        return self.cols

    def _count_query(self, table: ir.Table, tables: Callable[[str], ir.Table]) -> ir.Table:
        if not self.cols:
            return table.aggregate(v=table.count())
        # Rows beyond the bound in each key's group.
        sizes, n = rows_by(table, self.cols)
        big = sizes.filter(sizes[n] > self.n)
        return big.aggregate(v=(big[n] - self.n).sum())

    def _settle(self, v: int | None) -> int:
        return int(v or 0) if self.cols else max(0, int(v or 0) - self.n)

    def _violating(self, rows: list[dict], key: Callable[[Any], Any], other: _Rows) -> list[dict]:
        # The rows beyond the first `n` of each key.
        seen: Counter[object] = Counter()
        over = []
        for r in rows:
            k = key(tuple(r[c] for c in self.cols))
            seen[k] += 1
            if seen[k] > self.n:
                over.append(r)
        return over

    def _plan_entry(self, t: str, names: Callable[[str], Sequence[str]]) -> Any:
        return [_positions(self.cols, names(t), "rows_per"), self.n]

    def _per_key(self) -> tuple[tuple[str, ...], int] | None:
        return self.cols, self.n

    def _capped_by(self, rows: int) -> bool:
        return rows <= self.n

    def _ensured(self, out: dict, key: _KeyResult) -> Postcondition:
        return Postcondition(self._label, False, "rows per key are checked on inputs only")


def rows_per(*cols: str, at_most: int | None = None) -> RowsPer:
    """A bound on the rows per key: at most `at_most` rows agree on `cols`,
    `rows_per("customer", "day", at_most=3)`.

    In `requires` it is checked on the data like `unique` (a `GROUP BY` of
    `cols`, with NULLs in one group), or proved from a row-count fact of a
    Delta or Iceberg table with at most `at_most` rows. `unique(*cols)` is
    `rows_per(*cols, at_most=1)`.

    Lean carries the bounds through the plan (`Rel.perKey`): filters, sorts,
    `DISTINCT`, semi-joins, projections and unions keep them, and so does a
    join on a `unique` key of its right side, which gives each left row at
    most one partner. An aggregate grouping by all of `cols` then has groups
    of at most `at_most` rows (`Rel.groupRows_sound`). So an integer or
    decimal `SUM` of values in `[-m, m]` per group is proved to fit its type
    when `at_most · m` does, where a cap on the whole table
    (`max_rows`) would have to bound every group at once. The report keeps
    the bounds per relation internally (`RelationRows`).

    In `requires`, incremental views do not check it on batches yet, and
    refuse it. In `ensures` with `on_unproved="check"` they check it on each
    batch together with the stored rows of its keys.

    Args:
        cols: The names of the key's columns.
        at_most: The most rows that may agree on them.

    Returns:
        A `RowsPer` condition, for `requires`.

    Raises:
        ValueError: A column is not a name, or `at_most` is missing or
            negative.
    """
    if not all(isinstance(c, str) for c in cols):
        raise ValueError("rows_per takes the key's column names, rows_per('a', 'b', at_most=3)")
    if at_most is None:
        raise ValueError("rows_per needs at_most=, the most rows that may share the key")
    if at_most < 0:
        raise ValueError(f"rows_per needs a bound of 0 or more, not {at_most}")
    return RowsPer(cols, int(at_most))


def _apart(lo: Any, hi: Any, other_lo: Any, other_hi: Any) -> Any:
    """Whether the range `[lo, hi)` ends before the other starts, or the other way round; a
    NULL end is open."""
    return (hi.notnull() & (hi <= other_lo)) | (other_hi.notnull() & (other_hi <= lo))


@dataclass(frozen=True)
class NonOverlapping(TableCondition):
    """The ranges `[lo, hi)` do not overlap per combination of `by` (see
    `non_overlapping`).

    Attributes:
        lo: The column the range starts at.
        hi: The column the range ends before.
        by: The columns the ranges are kept apart by.
    """

    lo: str
    hi: str
    by: tuple[str, ...] = ()

    _entry: ClassVar[str | None] = "ranges"
    _on_state: ClassVar[bool] = True

    @property
    def _label(self) -> str:
        by = f", by=[{', '.join(self.by)}]" if self.by else ""
        return f"non_overlapping({self.lo}, {self.hi}{by})"

    @property
    def _reads(self) -> tuple[str, ...]:
        return *self.by, self.lo, self.hi

    def _near(self, table: ir.Table, rows: ir.Table) -> ir.Table | None:
        """The ranges of `table` that overlap one of `rows` in its group."""
        lo, hi = rows[self.lo], rows[self.hi]
        valid = rows.filter(lo.notnull() & (hi.isnull() | (hi >= lo)))
        names = {f"__sverify_b{i}": valid[c] for i, c in enumerate(self._reads)}
        b = valid.select(**names).distinct()
        on = [table[c].identical_to(b[f"__sverify_b{i}"]) for i, c in enumerate(self.by)]
        b_lo, b_hi = (b[f"__sverify_b{len(self.by) + i}"] for i in range(2))
        return table.semi_join(b, [*on, ~_apart(table[self.lo], table[self.hi], b_lo, b_hi)])

    def _count_query(self, table: ir.Table, tables: Callable[[str], ir.Table]) -> ir.Table:
        """How many rows break it, with no window (the producer writes none,
        #60): a row whose start is NULL or whose end is before its start, and
        a row whose range overlaps another row's in its group (`by`, NULLs
        equal). The ranges are joined as distinct values, each with its
        number of rows `m`: a row's partners are the rows of every range it
        overlaps, itself among them where its range is not empty, so it
        overlaps another row exactly where its partners outnumber that."""
        lo, hi = table[self.lo], table[self.hi]
        bad = table.filter(lo.isnull() | (hi < lo))
        cols = [*self.by, self.lo, self.hi]
        ranges = table.filter(lo.notnull() & (hi.isnull() | (hi >= lo)))
        a, m = rows_by(ranges, cols)
        p = fresh("__sverify_p", cols)
        others = [fresh(f"__sverify_b{i}", cols) for i in range(len(cols) + 1)]
        b = a.rename(dict(zip(others, [*cols, m], strict=True)))
        b_lo, b_hi, b_m = (b[c] for c in others[len(self.by) :])
        on = [a[c].identical_to(b[o]) for c, o in zip(self.by, others, strict=False)]
        on.append(~_apart(a[self.lo], a[self.hi], b_lo, b_hi))
        partners = a.join(b, on).group_by([*cols, m]).aggregate(**{p: b_m.sum()})
        itself = (partners[self.hi].isnull() | (partners[self.hi] > partners[self.lo])).cast(
            "int64"
        )
        overlapping = partners.filter(partners[p] > itself)
        counts = ibis.union(
            bad.aggregate(v=bad.count().cast("int64")),
            overlapping.aggregate(v=overlapping[m].sum().cast("int64")),
            distinct=False,
        )
        return counts.aggregate(v=counts.v.sum())

    def _violating(self, rows: list[dict], key: Callable[[Any], Any], other: _Rows) -> list[dict]:
        def before(a: dict, b: dict) -> bool:
            return a[self.hi] is not None and b[self.lo] is not None and a[self.hi] <= b[self.lo]

        groups: dict[object, list[dict]] = {}
        for r in rows:
            groups.setdefault(key(tuple(r[c] for c in self.by)), []).append(r)
        bad: list[dict] = []
        for group in groups.values():
            for i, a in enumerate(group):
                broken = a[self.lo] is None or (a[self.hi] is not None and a[self.hi] < a[self.lo])
                broken = broken or any(
                    not (before(a, b) or before(b, a)) for j, b in enumerate(group) if j != i
                )
                if broken:
                    bad.append(a)
        return bad

    def check_types(self, t: str, schema: Any) -> None:
        """Refuse a range whose columns `<` does not order as numbers: doubles
        (NaN, two zeros) and strings (collation) have no rule in v1."""
        from sverify._unsupported import UnsupportedError

        for c in (self.lo, self.hi):
            dtype = schema[c] if c in schema.names else None
            if dtype is not None and not (
                dtype.is_integer()
                or dtype.is_decimal()
                or dtype.is_date()
                or dtype.is_timestamp()
                or dtype.is_time()
            ):
                raise UnsupportedError(
                    f"{self._label} on {t}: column {c!r} is {dtype}; the ranges' columns must be "
                    "integers, decimals, dates, timestamps or times (cast the column in the "
                    "source query)"
                )

    def _plan_entry(self, t: str, names: Callable[[str], Sequence[str]]) -> Any:
        cols = names(t)
        missing = [c for c in (self.lo, self.hi, *self.by) if c not in cols]
        if missing:
            raise ValueError(f"non_overlapping() names unknown columns: {missing}")
        return {
            "by": _positions(self.by, cols, "non_overlapping"),
            "lo": list(cols).index(self.lo),
            "hi": list(cols).index(self.hi),
        }

    def _ensured(self, out: dict, key: _KeyResult) -> Postcondition:
        return Postcondition(self._label, False, "ranges are checked on inputs only")


def non_overlapping(lo: str, hi: str, *, by: str | Sequence[str] = ()) -> NonOverlapping:
    """The validity ranges `[lo, hi)` of a table do not overlap per combination
    of `by`, as in a type-2 dimension: `non_overlapping("valid_from", "valid_to",
    by="customer_id")`. This is what `dbt_utils.mutually_exclusive_ranges` tests.

    Every row has a `lo`; `hi` is NULL (an open end, at most one per `by`) or at
    least `lo`; and two rows with the same `by` values (NULLs equal) have ranges
    that end where or before the other begins. In `requires` it is checked on
    the data (one query over the ranges ordered by start; the count is the rows
    that break it). Lean uses it where a join on `by` and `lo <= x < hi` (or
    `hi IS NULL OR x < hi`) gives each left row at most one partner: the left
    side's keys stay keys of the join (`Rel.keys`, `rangedKeys`), so
    `unique(order_id)` of a point-in-time join proves from `unique(order_id)`
    of the facts. The columns are integers, dates, timestamps, times or
    decimals; ends written `x <= hi` get no rule.

    Args:
        lo: The name of the column the range starts at.
        hi: The name of the column the range ends before (NULL: no end).
        by: The name or names of the columns the ranges are kept apart by.

    Returns:
        A `NonOverlapping` condition, for `requires`.

    Raises:
        ValueError: A column is not a name.
    """
    cols = (by,) if isinstance(by, str) else tuple(by)
    if not all(isinstance(c, str) for c in (lo, hi, *cols)):
        raise ValueError(
            "non_overlapping takes column names, non_overlapping('from', 'to', by='k')"
        )
    return NonOverlapping(lo, hi, cols)


@dataclass(frozen=True)
class RelationRows:
    """What the checker bounds a relation of the transformation's plan by: one
    per relation, which the report keeps internally."""

    op: str
    """The operator, such as "filter", "join" or "read orders"."""
    depth: int
    """How deep in the plan it is: 0 for the result, 1 for its input, …"""
    rows: int | None
    """At most this many rows (`Rel.maxRows_sound`); None if unbounded."""
    group_rows: int | None = None
    """For an aggregate, at most this many rows per group, from `rows_per`,
    `unique` or `max_rows` (`Rel.groupRows_sound`)."""
    row_bytes: int | None = None
    """At most this many bytes of data per row (`AVal.rowMax`), each cell
    rounded up to its slot: with `rows`, at most `rows * row_bytes` bytes of
    data (`Rel.bytes_le_capped_all`). None where a column's width is not
    bounded."""


@dataclass(frozen=True)
class Approx(_observation.Tolerant):
    """A condition relaxed by a tolerance (see `approx`).

    Attributes:
        cond: The condition, an Ibis expression or a function of the table.
        rel: The relative tolerance, or None.
        abs: The absolute tolerance, or None.
        ulps: The tolerance in units in the last place, or None.
    """

    cond: Any
    rel: float | None = 1e-6
    abs: float | None = None
    ulps: int | None = None

    def __call__(self, table: ir.Table) -> ir.BooleanValue:
        return _relax(resolve(self.cond, table), self.slack)

    def moves(self, schema: Any) -> bool:
        """Whether the tolerance moves a bound of the condition over a table of
        `schema`. A zero tolerance, or one below the doubles' spacing at each
        number, leaves an exact comparison, which the routes treat as one
        (#4475 X12); so does a condition it cannot read."""
        try:
            table = ibis.table(schema, name="t")
            exact = _relax(resolve(self.cond, table), lambda k: 0.0)
            return not self(table).equals(exact)
        # Resolving fails on a column the schema lacks or a type Ibis refuses
        # (an `IbisError`, `KeyError` or `TypeError`, by Ibis's version); exact is
        # the stricter request, so that costs a proof at most, never gains one.
        except Exception:  # noqa: BLE001 - not read: held as exact
            return False

    def slack(self, k: Any) -> Any:
        """How far a comparison with `k` moves: the largest of `abs`,
        `rel · max(1, |k|)` and `ulps` units in the last place of `k`. In
        doubles for a double `k`, else exact, from the tolerances as written."""
        if isinstance(k, float):
            num, out, size = float, 0.0, max(1.0, abs(k))
        else:
            num, out, size = _written, Fraction(0), max(Fraction(1), abs(Fraction(k)))
        if self.abs is not None:
            out = max(out, num(self.abs))
        if self.rel is not None:
            out = max(out, num(self.rel) * size)
        if self.ulps is not None:
            ulp = math.ulp(k)
            out = max(out, self.ulps * (ulp if num is float else Fraction(ulp)))
        return out


def _written(x: float) -> Fraction:
    """A double as it is written: `0.29` is 29/100, not the double nearest to it."""
    return Fraction(repr(float(x)))  # a NumPy double's own `repr` names its type


def _exact(x: Any, k: Any) -> Fraction | None:
    """The number `k` to move exactly in a comparison of `x`, a column's
    expression, with it; None where `x` is a double, and the bound is one too.
    An integer or a decimal compares exactly with a whole number, a `Decimal`
    and a double written without an exponent, which is a DECIMAL to DuckDB
    (#4352, M16). With an exponent (`1e+16`) doubles compare, and an exact
    bound is at most stricter."""
    if isinstance(k, bool) or not isinstance(k, int | float | Decimal) or not math.isfinite(k):
        return None
    if not (x.dtype.is_decimal() or x.dtype.is_integer()):
        return None
    return _written(k) if isinstance(k, float) else Fraction(k)


def _inside(x: Any, q: Fraction, up: bool, strict: bool) -> tuple[Any, bool]:
    """The bound `q` on `x` as a literal, and whether the comparison stays
    strict: `q` itself, or, where Ibis takes no literal of it beside `x`, the
    nearest one that is at least `q` (`up`) or at most `q`, never a weaker
    bound."""
    places = 0 if x.dtype.is_integer() else x.dtype.scale or 0
    n = q * 10**places
    if n.denominator != 1 and x.dtype.is_decimal() and _written(float(q)) == q:
        # Finer than the scale Ibis gives (an average has its column's there).
        # Written without an exponent it compares as a DECIMAL. With one, as
        # 1e-06, doubles compare, which tells it from every value of the
        # column's scale.
        return float(q), strict
    units = math.ceil(n) if up else math.floor(n)
    if x.dtype.is_integer() and strict and units == n:
        units, strict = units + (1 if up else -1), False
    if units % 10**places == 0 and abs(units // 10**places) < 2**63:
        value: Any = units // 10**places
    else:
        # With its type: Ibis writes a bare `Decimal` as a DECIMAL(18, 3).
        digits = max(len(str(abs(units))), places, 1)
        exact = Decimal(units).scaleb(-places, Context(prec=80))
        value = ibis.literal(exact, type=dt.Decimal(digits, places))
    return value, strict and units == n


def _relax(expr: ir.BooleanValue, tolerance: Callable[[Any], Any]) -> ir.BooleanValue:
    """`expr` with each comparison against a number `k` moved outward by
    `tolerance(k)`. Where the comparison is exact (`_exact`), so is the new
    bound: `k ± d` in doubles rounds a `k` past 2⁵³, and moves even a zero
    tolerance (#4475 X13, #5144)."""
    import ibis.expr.operations as ops

    def number(node: Any) -> Any:
        if isinstance(node, ops.Literal) and node.dtype.is_numeric():
            return node.value
        return None

    def moved(x: Any, k: Any, up: bool, strict: bool = False) -> tuple[Any, bool]:
        """`k` moved down (a lower bound, `up`) or up, and whether the
        comparison with it stays strict."""
        if (q := _exact(x, k)) is not None:
            d = Fraction(tolerance(q))
            return _inside(x, q - d if up else q + d, up, strict)
        # The comparison is of doubles, and so is the bound.
        k = float(k) if isinstance(k, Decimal) else k
        d = float(tolerance(float(k)))
        return (k - d if up else k + d), strict

    def between(x: Any, lo: Any, hi: Any) -> ir.BooleanValue:
        return x.to_expr().between(moved(x, lo, up=True)[0], moved(x, hi, up=False)[0])

    def go(node: Any) -> ir.BooleanValue:
        if isinstance(node, ops.And):
            return go(node.left) & go(node.right)
        if isinstance(node, ops.Or):
            return go(node.left) | go(node.right)
        if isinstance(node, ops.Between):
            lo, hi = number(node.lower_bound), number(node.upper_bound)
            if lo is not None and hi is not None:
                return between(node.arg, lo, hi)
        up = (ops.Less, ops.LessEqual)
        down = (ops.Greater, ops.GreaterEqual)
        if isinstance(node, (*up, *down, ops.Equals)):
            x, k, flipped = node.left, number(node.right), False
            if k is None:
                x, k, flipped = node.right, number(node.left), True
            if k is not None:
                if isinstance(node, ops.Equals):
                    return between(x, k, k)
                e = x.to_expr()
                strict = isinstance(node, (ops.Less, ops.Greater))
                # `k <= x` bounds `x` from below, as `x >= k` does.
                if isinstance(node, up) != flipped:
                    bound, strict = moved(x, k, up=False, strict=strict)
                    return e < bound if strict else e <= bound
                bound, strict = moved(x, k, up=True, strict=strict)
                return e > bound if strict else e >= bound
        what = (
            "it compares two columns"
            if isinstance(node, ops.Comparison)
            and not isinstance(node.left, ops.Literal)
            and not isinstance(node.right, ops.Literal)
            else f"it is a {node.__class__.__name__}"
        )
        raise TypeError(
            f"{what}; sv.approx relaxes comparisons of a column with a number, "
            "combined with & and |, such as sv.approx(_.mean >= 0)"
        )

    return go(expr.op())


def approx(
    cond: Any,
    *,
    abs: float | None = None,  # noqa: A002 - the keyword of `within` and pytest.approx
    rel: float | None = None,
    ulps: int | None = None,
) -> Approx:
    """A postcondition that holds up to rounding: every comparison of a column
    with a number `k` in `cond` is relaxed by the tolerance, with the
    keywords of `within`: the largest of `abs`, `rel · max(1, |k|)` and
    `ulps` units in the last place of `k`. With none of them, `rel=1e-6`.
    Each tolerance is named, as in `within`: `approx(_.avg <= 100, rel=1e-4)`.

    `_.avg <= 100` may fail by the last bits after `AVG` of doubles rounds;
    `approx(_.avg <= 100)` is `_.avg <= 100.0001`, which the checker proves
    from the error bounds of `docs/float-bounds.md` when the inputs have a row cap
    (`max_rows`), and which runs as that condition at run time. The default
    `rel = 1e-6` covers the error of a `SUM` or `AVG` over any cap up to
    `2³²` rows, about `n · 2⁻⁵³` relative to the values' bound. Comparisons
    combine with AND and OR; `BETWEEN` and `=` widen on both sides.

    Args:
        cond: An Ibis condition (`_.avg <= 100`) or a function of the table.
        abs: The absolute tolerance.
        rel: The relative tolerance, `1e-6` when no tolerance is given.
        ulps: The tolerance in units in the last place of `k`.

    Returns:
        A condition for `ensures` (or `requires`).

    Raises:
        TypeError: `cond` is a SQL snippet.
        ValueError: A tolerance is negative or not finite.
    """
    if isinstance(cond, str):
        raise TypeError("approx takes an Ibis condition, not SQL; write the slack in the SQL")
    if any(t is not None and not (math.isfinite(t) and t >= 0) for t in (rel, abs, ulps)):
        raise ValueError("approx's tolerances are finite numbers, 0 or more")
    if isinstance(cond, Deferred):
        _check_approx(cond)
    if rel is None and abs is None and ulps is None:
        rel = 1e-6
    return Approx(cond, rel, abs, ulps)


def _check_approx(cond: Deferred) -> None:
    """Whether `approx` can relax `cond`, checked when it is called (#687):
    `cond` is resolved on a table of doubles with the columns it names."""
    from ibis.common.deferred import Attr, Just

    names: list[str] = []

    def walk(r: Any) -> None:
        if isinstance(r, Deferred):
            r = r._resolver
        if isinstance(r, Attr) and isinstance(r.name, Just) and isinstance(r.name.value, str):
            names.append(r.name.value)
        for slot in getattr(r, "__slots__", ()):
            v = getattr(r, slot, None)
            for x in v if isinstance(v, tuple | list) else (v,):
                if hasattr(x, "__slots__"):
                    walk(x)

    walk(cond)
    try:
        table = ibis.table({n: "float64" for n in dict.fromkeys(names)}, name="t")
        expr = cond.resolve(table)
    except Exception:  # noqa: BLE001 - checked again when verified
        return
    try:
        _relax(expr, Approx(None).slack)
    except TypeError as e:
        raise TypeError(f"sv.approx({label(cond)}): {e}") from None


# The `value` of a postcondition sverify checks on data only.
_DATA_ONLY = frozenset(
    {
        "foreign keys are not proved",
        "lateness is checked on a source's batches",
        "rows per key are checked on inputs only",
    }
)


@dataclass(frozen=True)
class Postcondition:
    """One postcondition in a `Report`, and what became of its proof.
    Frozen: a transform's cached report serves every call (#4502 Z2)."""

    label: str
    """The condition as written, e.g. "(_.amount >= 0)" or "unique(id)"."""
    proved: bool
    """Whether the checker proved it."""
    value: str
    """What the checker established about the condition, e.g. "TRUE or NULL"."""
    counterexample: Counterexample | None = None
    """For an unproved condition: inputs meeting the preconditions on which
    it fails, if the search (`sverify.counterexample`) found one."""
    checked: bool = False
    """For an unproved condition with `on_unproved="check"`: it is checked
    on the output data instead, on a bound result when it is built, or on a
    node at every refresh before its sink commits."""
    needs: tuple[Needed, ...] = ()
    """For an unproved condition, the preconditions on the inputs that
    `requires` does not state and under which the checker proves it, one
    `Needed` each: those its proof used where sverify inferred them
    (`reason` is `"needs"`, under `verify(on_inferred="error")`), or those
    the checker suggests (`_.x * 2 <= 100` holds with `_.x <= 50`). The set
    is sufficient, not claimed minimal: where the proof used inferred
    preconditions it lists every inferred bound of the report, not only
    those this condition's proof used. Never assumed: adding them is the
    author's choice (`Report.suggested_requires` adds the inferred ones)."""
    ignores: tuple[str, ...] = ()
    """The components of the observation (`sv.equivalent`) the condition
    depends on but the observation ignores (D12, #444): the proof under the
    portable semantics does not carry to an engine whose result is only equal up to
    the observation. Empty for a condition the observation keeps."""

    reads: tuple[str, ...] | None = None
    """The output columns the condition reads; None where that is not
    known (every column)."""
    robust: bool = field(default=False, repr=False, compare=False)
    """Proved on every value an engine's doubles may take: each double column
    the condition reads widened by its bound (the bound the report's
    `lenses:` line prints) and, for a sum, an average or a variance, kept to
    its sign
    (`EngineRobust.robust`, #1045). Such a condition needs no `sv.approx`."""
    _checker_ignores: tuple[str, ...] | None = field(default=None, repr=False, compare=False)
    """What the checker reports the condition ignores (#1071), the same
    components as `ignores`, decided in Lean: None where the checker does not
    report them (a table condition, or a plan shape `Expr.depends` does not
    read)."""
    robust_on: tuple[str, ...] = field(default=(), repr=False, compare=False)
    """The engines where `robust` is a theorem: their sums keep the sign
    (`FloatBounds.StdModel.TreeSum.sign`). On the others it rests on the
    engine's facts, and a route there is tested."""
    allowed: bool = field(default=False, repr=False, compare=False)
    """Proved on every result the portable semantics allows, whichever values the
    plan's open measures take (`QUANTILE_CONT`, a black box). The checker's
    proofs cover them all (`check_proved_allowed`, `check_keys_sound_allowed`),
    so it equals `proved`; an answer that does not say so leaves it false, and
    the condition then fails closed (`open_measure`)."""
    without_assumed: bool = field(default=False, repr=False, compare=False)
    """Proved without the report's assumed issues (`Report.assumed`): it holds
    whatever happens there, as a key does beside a sum of doubles that may
    overflow. Read it only together with `proved`; the condition still needs
    the report's preconditions. The checker says so under an engine's own
    semantics alone (`semantics="duckdb"`), for a condition on the rows or a
    key. It may be False where nothing is assumed, so ask
    `not report.assumed or p.without_assumed`."""
    meaning: ConditionMeaning | None = field(default=None, repr=False, compare=False)
    """The verdict on this condition under the engine's own profile, where the report has one
    (`Report.meaning`). None without one, and for a condition on the table other than
    `unique`."""
    depends: tuple[str, ...] | None = field(default=None, repr=False, compare=False)
    """The components of an observation the condition's value depends on,
    as the checker computes them from the columns it reads (`Expr.depends`,
    `core/Sverify/Core/Robust.lean`): an observation that coarsens none of them
    keeps the condition TRUE (`Expr.robust_of_depends`). None where the
    checker does not know them."""
    approx: bool = False
    """The condition is `sv.approx(...)`: it allows for rounding."""
    nullable: tuple[str, ...] | None = None
    """Of the columns it reads, those the report says may be NULL; None
    where that is not known."""
    condition: Any = field(default=None, repr=False, compare=False)
    """The condition as it was given in `ensures` (a SQL string, an Ibis
    expression, `unique(...)`, …), to pair the result with it; None for a
    report not built by `verify` or a transform."""
    _inferred_used: bool = field(default=False, repr=False, compare=False)
    """Proved only with the preconditions sverify inferred: the stated ones
    alone do not prove it (`verify` sets `needs` from it, #701)."""
    _open_measure: str | None = field(default=None, repr=False, compare=False)
    """Proved on the orders of the rows, where the plan has an open measure
    and the condition is not `allowed` (ruling 377): why, one clause per
    measure, as "`quantile_cont(x)` may give another double between the two
    neighbours, and the proof covers one". The verdict covers every result the
    portable semantics allows (`verdict_proved_sound`), and this proof covers the
    orders only, so it is not proved."""
    detail: str | None = None
    """Why it is not proved, in the user's terms, where the report found
    more than the checker's value says (`_key_reasons`, `_null_reasons`,
    #688): `why` reads it first."""
    hash_of: tuple[str, ...] | None = field(default=None, repr=False, compare=False)
    """For an unproved `unique` of one column that is a hash (`md5`, `sha256`), which no key
    of the columns it is computed from makes unique: those columns' names in the result, and
    `()` where the result leaves one of them out. A `unique` of them may be proved, and does
    not replace this one: two rows that differ there can still have one hash. None for any
    other condition."""
    _profile_open: tuple[str, ...] = field(default=(), repr=False, compare=False)
    """Proved under the portable semantics, and not under the engine's own profile the
    report's verdict is under (`semantics="duckdb"`, ruling 375): the
    options that profile leaves open with no basis."""
    _profile_why: str | None = field(default=None, repr=False, compare=False)
    """With `_profile_open`, why in words: the options the profile pins to a
    value other than the portable profile's, which the proof does not cover yet, and
    those it leaves open (#3175)."""
    _raises: tuple[str, ...] = field(default=(), repr=False, compare=False)
    """Unproved because evaluating the condition itself may raise on a row the
    preconditions allow, as "overflow in `(x + 1)`" (#4469): a proved
    postcondition is TRUE and raises on no row."""
    ties: bool = False
    """Unproved only because rows may tie: the checker proves it where every
    window orders its rows totally (`Report.ties` names where they
    may not). The counterexample search is skipped for it (#691)."""

    @property
    def reason(self) -> UnprovedReason | None:
        """Why it is not proved, as a code a tool can act on; None when it
        is proved and independent of the observation (`portable`). `why`
        says the same in words.

        * `"lenses"`: proved, but it depends on what the lenses
          (`sv.equivalent`) ignores.
        * `"needs"`: proved only with the preconditions sverify inferred,
          which `requires` does not state (`needs` lists them).
        * `"not_a_key"`: a `unique` the preconditions do not make a key.
        * `"open_measure"`: proved on every order of the rows, but an
          aggregate's result is open (`QUANTILE_CONT` interpolates between
          two neighbours) and the proof does not cover every value it allows.
        * `"ties"`: rows may tie in an ORDER BY, so the result is not
          determined.
        * `"always_false"`: it is FALSE on every row.
        * `"may_be_false"`: it may be FALSE on some rows (and maybe NULL).
        * `"may_be_null"`: it may be NULL on some rows, and is never FALSE.
        * `"may_raise"`: evaluating it may raise on a row the preconditions
          allow (an overflow, a division by zero), so it is no value there.
        * `"not_proved_kind"`: a condition sverify checks on data only
          (`references`, `rows_per`, `arrives_within`).
        * `"profile_open"`: it holds under the portable semantics, and the
          engine's own profile the verdict is under (`semantics="duckdb"`)
          sets an option the plan reads to another value than the
          portable profile's, or allows other values there, and the proof does
          not cover that yet.
        * `"unknown"`: Lean knows nothing that decides it.
        """
        if self.proved:
            return "lenses" if self.ignores else None
        if self._raises:
            return "may_raise"
        if self._open_measure is not None:
            return "open_measure"
        if self._profile_open:
            return "profile_open"
        if self.value == "not shown to be a key":
            return "not_a_key"
        if self.ties or self.value.startswith("undetermined"):
            return "ties"
        if self.value == "TRUE" and self.needs:
            return "needs"
        parts = set(self.value.replace(" or ", ", ").split(", "))
        if parts == {"FALSE"}:
            return "always_false"
        if "FALSE" in parts:
            return "may_be_false"
        if "NULL" in parts:
            return "may_be_null"
        if self.value in _DATA_ONLY:
            return "not_proved_kind"
        return "unknown"

    @property
    def portable(self) -> bool:
        """Proved, and independent of what the observation ignores."""
        return self.proved and not self.ignores

    @property
    def why(self) -> str:
        """Why it does not hold, in words: what the checker found the condition
        may be on a row that meets the preconditions, and, where it may be NULL,
        how to rule that out; for one proved that rests on what the lenses
        ignore, what that is (#4936)."""
        if self.proved and self.ignores:
            return _observation.why(self.ignores)
        if self._raises:
            return (
                f"evaluating it may raise on a row the preconditions allow: "
                f"{'; '.join(self._raises)}. A bound on the columns it reads, or the "
                "same statement without that operation, proves it"
            )
        if self._open_measure is not None:
            return self._open_measure
        # Before `detail`: the reference proves it, so what the analysis found
        # under the reference is not why.
        if self._profile_why is not None:
            return self._profile_why
        if self.detail is not None:
            return self.detail
        if self.value == "not shown to be a key":
            return "the preconditions do not make it a key"
        if self.ties:
            return "it holds where no rows tie in a window's ORDER BY, and rows may tie there"
        if self._profile_open:
            return (
                "it holds under the portable semantics, and the engine's own profile, which "
                f"its native run follows, allows other values at {', '.join(self._profile_open)}"
            )
        if self.reason == "needs":
            used = ", ".join(f"`{n.code}`" for n in self.needs)
            return f"it is proved only with {used}, which requires does not state"
        parts = set(self.value.replace(" or ", ", ").split(", "))
        if "TRUE" not in parts and parts == {"FALSE"}:
            return "it is FALSE on every row"
        bad = [v for v in ("FALSE", "NULL") if v in parts]
        if not bad:
            return f"the checker only knows it is {self.value}"
        why = f"it may be {' or '.join(bad)} on some rows"
        if bad != ["NULL"]:
            # NULL is one way among others to fail: making a column NOT NULL
            # does not prove it.
            pass
        elif self.nullable is None:
            why += ", where a column it reads is NULL"
        elif self.nullable:
            why += f", where {', '.join(self.nullable)} is NULL"
        if "NULL" in bad and (cols := _ISNAN.findall(self.label)):
            # `isnan()` of NULL is NULL (D74), as every predicate of a NULL is.
            spell = ", ".join(f"`(~_.{c}.isnan()).fill_null(True)`" for c in dict.fromkeys(cols))
            why += f"; isnan() of NULL is NULL: where a NULL may pass, write {spell}"
        return why

    @property
    def message(self) -> str:
        """The condition's status in words, as `str(report)` prints it after
        "ensures <label>: ": "proved", or "NOT proved: " and `why`; then what
        the observation ignores that it depends on, and whether it is
        checked on the output data."""
        mark = "proved" if self.proved else f"NOT proved: {self.why}"
        if self.ignores:
            mark += f"; {_observation.why(self.ignores)}"
        if self.checked:
            mark += f"; {DATA_CHECK}"
        return mark


#: The columns a condition's label calls `isnan()` on (`~_.v.isnan()`).
_ISNAN = re.compile(r"_\.(\w+)\.isnan\(\)")


#: How a report marks a postcondition `on_unproved="check"` checks on data.
DATA_CHECK = "checked on the output data"


class AuditError(SverifyError):
    """In audit mode, the change feed, a view or the table metadata disagrees
    with the data.

    Raised by `refresh(audit=True)`, which compares each batch with the new
    snapshots, every node with its recomputation, and every precondition
    proved from metadata with the rows, before committing anything: when
    this is raised, nothing was applied.
    """

    code = "audit_failed"


class PreconditionError(SverifyError):
    """Input data violates a precondition.

    Import it from `sverify.errors`. Raised when a contracted transformation
    is called on inputs bound to a backend, or a node is refreshed (on the
    full source tables the first time, then on each batch of changes), and a
    precondition does not hold on the rows. The message says how many rows
    violate which condition, for example
    "2 row(s) of orders violate (_.amount >= 0)".

    Attributes:
        source: The input or source table the condition is on (None when
            the error is about several, an assumed `SUM` among them).
        condition: The condition as stated in `requires` (an Ibis deferred,
            a SQL string, a `unique` key, ...) or as inferred, an `Inferred`
            whose text is its SQL; None as for `source`, and where the
            condition's check raised, which breaks no condition.
        rows: Up to `ROWS_SHOWN` (10) of the rows that break it, as an Arrow
            table with the input's columns; None where the condition is on
            the table as a whole (`max_rows`, `rows_per`) or the rows could
            not be fetched.
    """

    code = "precondition_failed"

    def __init__(
        self,
        message: str,
        *,
        source: str | None = None,
        condition: Condition | None = None,
        rows: pa.Table | None = None,
    ):
        super().__init__(message)
        self.source = source
        self.condition = condition
        self.rows = rows


@dataclass(frozen=True)
class PlannedCondition:
    """A row condition read from a Substrait export (`Report.from_substrait`):
    its label, and the plan the checker wrote for it, a column that is TRUE
    where a row meets it. A run checks it by running that plan on its engine
    (`Report.check_inputs`)."""

    text: str
    """The condition's label, as the export wrote it."""
    plan: str
    """The plan, as protobuf JSON in Lean's form."""
    _index: int | None = field(default=None, compare=False, repr=False)
    """Its position among the `requires` plans of the request
    `Report.from_substrait` checked, by which a run checks it (ruling 482,
    amendment K, M1)."""


#: What a declared text column holds (`Inferred.fact`).
TextFact = Literal["ascii", "plain", "upper_agreed", "lower_agreed"]


def outside(fact: TextFact) -> str:
    """The regular expression that finds a character `fact` rules out."""
    from sverify.sql.core import case_class

    if fact == "upper_agreed":
        return case_class("upper")
    if fact == "lower_agreed":
        return case_class("lower")
    return r"[^\x00-\x7f]|\x0b" if fact == "plain" else r"[^\x00-\x7f]"


class Inferred(str):
    """A bound inferred to rule out an overflow: a SQL condition on one
    column of an input table, labelled as the Ibis code that states it
    (`(_.amount < 2**62)`). NULL passes, since only a value can overflow, in the
    SQL and in the text (`_.amount.isnull() | (_.amount < 2**62)`). It
    is checked, proved and reported like a precondition the user wrote."""

    text: str
    column: str | None = None
    """The input column it bounds (set by `sverify.proposers.Infer`)."""
    fact: TextFact | None = None
    """For a text column's condition (#1506, D51): `"plain"` also rules out the vertical
    tab, `"upper_agreed"` and `"lower_agreed"` the scalars `UPPER` and `LOWER` raise on
    (the column is in the function's agreed alphabet). The request declares the column
    so (`"text"`)."""

    def __new__(cls, sql: str, text: str) -> Inferred:
        out = super().__new__(cls, sql)
        out.text = text
        return out

    def __getnewargs__(self) -> tuple[str, str]:  # pyrefly: ignore[bad-override]
        """`copy` and `pickle` rebuild it with its SQL and text; `column` and `fact`
        travel in its state."""
        return str(self), self.text

    def parts(self) -> tuple[str | None, str | None]:
        """The comparison and the SQL value of `col <op> <value>`, after an
        `IS NULL OR` that lets NULL pass: `("<", "9000000000000000000")`,
        `("IS NOT NULL", None)`; `(None, None)` where it is not of that form."""
        if self.column is None:
            return None, None
        col = '"' + self.column.replace('"', '""') + '"'
        rest = self.removeprefix(f"{col} IS NULL OR ")
        if rest == f"{col} IS NOT NULL":
            return "IS NOT NULL", None
        m = re.fullmatch(re.escape(col) + r" (>=|<=|<>|<|>) (.+)", rest)
        return (m[1], m[2]) if m else (None, None)

    def over(self, table: ir.Table) -> ir.BooleanValue | None:
        """The bound as an Ibis expression over `table`, so that `verify` reads
        its own bounds without a SQL reader (#3396). It holds of the
        rows the SQL holds of, and gives its plan but for a constant's declared
        type (decimals, `float32`), the cast to microseconds that SQL adds to a
        coarser timestamp, and `decimal(38, 38)`, which SQL compares as doubles
        and Ibis exactly. A text column's is its regular expression, which every engine
        writes; its SQL is DuckDB's (#6636). None where it is not of `parts`' form."""
        if self.fact is not None and self.column is not None:
            text: Any = table[self.column]
            holds = ~text.re_search(outside(self.fact))
            return text.isnull() | holds if " IS NULL OR " in self else holds
        op, value = self.parts()
        if op is None or self.column is None:
            return None
        col: Any = table[self.column]
        if value is None:
            return col.notnull()
        holds = _COMPARE[op](col, _constant(value, col.type()))
        return col.isnull() | holds if " IS NULL OR " in self else holds


class NotNull(str):
    """The SQL condition that `column` is never NULL, which a `key` stands for."""

    column: str

    def __new__(cls, column: str) -> NotNull:
        out = super().__new__(cls, '"' + column.replace('"', '""') + '" IS NOT NULL')
        out.column = column
        return out

    def __getnewargs__(self) -> tuple[str]:
        return (self.column,)

    def over(self, table: ir.Table) -> ir.BooleanValue:
        """It on `table` in Ibis, as `Inferred.over`."""
        return table[self.column].notnull()


class InCalendar(str):
    """The SQL condition that `column` is NULL or lies between the constants `lo` and `hi`, the
    ends of the portable calendar, which a link asks of a date or a timestamp."""

    column: str
    ends: tuple[str, str]

    def __new__(cls, column: str, lo: str, hi: str) -> InCalendar:
        q = '"' + column.replace('"', '""') + '"'
        out = super().__new__(cls, f"{q} IS NULL OR {q} BETWEEN {lo} AND {hi}")
        out.column, out.ends = column, (lo, hi)
        return out

    def __getnewargs__(self) -> tuple[str, str, str]:  # pyrefly: ignore[bad-override]
        return self.column, *self.ends

    def over(self, table: ir.Table) -> ir.BooleanValue:
        """It on `table` in Ibis, as `Inferred.over`."""
        col: Any = table[self.column]
        lo, hi = (_constant(x, col.type()) for x in self.ends)
        return col.isnull() | col.between(lo, hi)


_COMPARE = {
    ">=": operator.ge,
    "<=": operator.le,
    "<>": operator.ne,
    "<": operator.lt,
    ">": operator.gt,
}


def _constant(text: str, dtype: dt.DataType) -> Any:
    """The SQL constant of an inferred bound on a column of `dtype`
    (`Inferred.parts`) as Ibis takes it."""
    own = dtype.copy(nullable=False)
    if m := re.fullmatch(r"(TIMESTAMP|DATE) '(.+)'", text):
        if isinstance(own, dt.Timestamp) and own.scale == 9:
            own = own.copy(scale=6)  # no literal has nanoseconds (#2318)
        read = datetime if m[1] == "TIMESTAMP" else date
        return ibis.literal(read.fromisoformat(m[2]), type=own)
    if dtype.is_integer():
        return ibis.literal(int(text), type=own)
    if dtype.is_floating():
        return float(text)
    m = re.fullmatch(r"CAST\('(.+)' AS DECIMAL\(38, 0\)\)", text)
    return Decimal(m[1] if m else text)


def range_conditions(ranges: Mapping[str, tuple[int, int]]) -> list[Condition]:
    """That each column lies in its range or is NULL."""
    return [ibis._[c].isnull() | ibis._[c].between(*b) for c, b in ranges.items()]


def label(cond: Condition) -> str:
    """The text `cond` is named by, also its key in `ConditionError.errors`.
    A SQL string is its own label. A `key` and a `threshold` stand for the
    conditions `expand_keys` makes of them, and a report names those: the
    `unique` and `IS NOT NULL` conditions of a key, the strict condition of a
    threshold."""
    if isinstance(cond, Inferred | PlannedCondition):
        return cond.text
    if isinstance(cond, TableCondition):
        return cond._label
    if isinstance(cond, Approx):
        tol = (("rel", cond.rel), ("abs", cond.abs), ("ulps", cond.ulps))
        given = ", ".join(f"{k}={v:g}" for k, v in tol if v is not None)
        return f"approx({label(cond.cond)}, {given})"
    if isinstance(cond, Lenses):
        return cond.label
    if isinstance(cond, Threshold):
        given = ", ".join([*cond.passes, *(f"fails {c}" for c in cond.fails)])
        return f"threshold({label(cond.cond)}, {given})"
    if isinstance(cond, str):
        return cond
    if isinstance(cond, Deferred):
        from sverify._user_text import deferred_text

        return deferred_text(cond)
    return getattr(cond, "__name__", repr(cond))


@dataclass(frozen=True, eq=False)
class _Same:
    """A condition that only matches itself: a callable, whose label is its
    name and whose code sverify does not read."""

    cond: Any

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Same) and other.cond is self.cond

    def __hash__(self) -> int:
        return id(self.cond)


def condition_key(cond: Condition) -> Hashable:
    """What a condition states, to match conditions and key memos by: its
    text where the text is the condition (SQL, an inferred bound, a plan), a
    table condition by its fields (`unique("a, b")` of one column is not
    `unique("a", "b")`, though both are labelled `unique(a, b)`), an Ibis
    expression or deferred by its structure, and
    any other condition by its identity. Never by `label` alone: every lambda
    is labelled `<lambda>`, and the closures of one factory share a name
    (#3087)."""
    if isinstance(cond, str):
        return ("sql", str(cond))
    if isinstance(cond, PlannedCondition):
        return ("plan", cond.plan)
    if isinstance(cond, TableCondition | Lenses):
        return ("table", repr(cond))
    if isinstance(cond, Approx):
        return ("approx", condition_key(cond.cond), cond.rel, cond.abs, cond.ulps)
    try:
        if isinstance(cond, Frozen) and cond.fn is cond.expr:  # it states what it did unfrozen
            key: Hashable = ("expr", cond.expr.op())
        elif isinstance(cond, Frozen):  # what the function stated when it was read
            key = ("frozen", cond.expr.op())
        elif isinstance(cond, Deferred):
            # A resolver's literals compare by Python's equality, where 2**53
            # equals 2.0**53 and True equals 1; its text keeps their types, which
            # change what the condition states (`x > 2**53` on an integer `x`).
            key = ("deferred", cond._resolver, repr(cond))
        elif isinstance(cond, ir.Expr):
            key = ("expr", cond.op())
        else:
            return _Same(cond)
        hash(key)
    except TypeError:  # an unhashable value inside it
        return _Same(cond)
    return key


#: An object's default text inside a deferred's text, which names no value
#: (`<lambda>`, `<scalar[date]>`, `<function f at 0x…>`); `<` as an operator
#: has a space after it.
_OPAQUE = re.compile(r"<[^\s=<]")


def condition_text(cond: Condition) -> str | None:
    """A text that states `cond` the same in every process, or None where
    there is none: equal texts mean equal conditions. The cases are
    `condition_key`'s: SQL and inferred bounds by their text, a plan by its
    plan, a table condition by its kind and text, a deferred by `repr`, which
    keeps each literal's type (`x > 2**53` is not `x > 2.0**53`), unless it
    holds a value without a faithful text (a callable, an Ibis value). A
    callable, a bound Ibis expression and any other condition have none: two
    lambdas share a name, and so do two closures of one factory (#3087). A
    sink records the texts of the conditions that set rows aside (#3688)."""
    if isinstance(cond, str):
        return json.dumps(["sql", str(cond)])
    if isinstance(cond, PlannedCondition):
        return json.dumps(["plan", cond.plan])
    if isinstance(cond, TableCondition | Lenses):
        return json.dumps(["table", type(cond).__name__, label(cond)])
    if isinstance(cond, Approx):
        inner = condition_text(cond.cond)
        if inner is None:
            return None
        return json.dumps(["approx", inner, repr(cond.rel), repr(cond.abs), repr(cond.ulps)])
    if isinstance(cond, Deferred):
        text = repr(cond)
        return None if _OPAQUE.search(text) else json.dumps(["deferred", text])
    return None


def is_identity(key: Hashable) -> bool:
    """Whether `condition_key` gave a condition's identity, which matches
    only that object: a memo keyed by it would never hit again."""
    return isinstance(key, _Same)


def distinct_labels(conds: Sequence[Condition], where: str) -> None:
    """Refuse two different conditions with one label in `conds`: a report
    names its conditions by label, and two callables of one name would read
    as one (#3087)."""
    seen: dict[str, Hashable] = {}
    for c in conds:
        lab, key = label(c), condition_key(c)
        if lab in seen and seen[lab] != key:
            raise ValueError(
                f"two different conditions in {where} are both labelled {lab!r}: a report "
                "could not tell them apart. Give each function a name of its own "
                "(`def amount_positive(t): ...`), or write them as Ibis deferreds "
                '(`_.amount > 0`) or SQL ("amount > 0")'
            )
        seen[lab] = key


def show_duration(d: timedelta) -> str:
    """`d` in its largest whole unit: "2h", "90m", "1d", "1.5s"."""
    us = d // timedelta(microseconds=1)
    for unit, n in (("d", 86_400_000_000), ("h", 3_600_000_000), ("m", 60_000_000)):
        if us and us % n == 0:
            return f"{us // n}{unit}"
    return f"{us / 1_000_000:g}s"


@dataclass(frozen=True, eq=False)
class Frozen:
    """A condition that a table is needed to read, as `verify` read it (#4325,
    #4641, #6214): its value over the table's full declared schema. A later check of
    a report states the condition that was proved, whatever the function
    would read by then (state it captured, a module it reads), and names
    columns, never positions, so no pruning moves what it reads. Its label is
    the condition's."""

    fn: Condition
    """The condition as `requires` gave it."""
    expr: ir.BooleanValue
    """Its value over `rel`."""
    rel: ops.Relation
    """The unbound table, of the verified schema, `expr` reads."""

    def __post_init__(self) -> None:
        object.__setattr__(self, "__name__", label(self.fn))

    def __call__(self, table: ir.Table) -> ir.BooleanValue:
        return self.expr.op().replace({self.rel: table.op()}).to_expr()  # pyrefly: ignore[missing-attribute]


def freeze(cond: Condition, schema: ibis.Schema | None, name: str | None) -> Condition:
    """`cond` as a `Frozen` over a table `name` of `schema` where it is a
    function of the user's (`_reads_state`), reads a column by its position
    (`_by_position`) or is written on the table itself (`t.b > 0`), and an
    `sv.approx` of one with the function frozen, so a later check reads what
    `verify` proved; any other condition as it is. The proof's table is
    another than the declared one: without the columns no plan reads, and with
    the types Arrow gives back (#6214). `name` is None for a result: a
    postcondition written on a table states nothing of the result.
    `schema` is the table's full declared one: bound before pruning, `_[2]`
    names the column it means (#4641, F1). A function that raises over the
    schema stays as it is: verify reports it."""
    if isinstance(cond, Approx):
        inner = freeze(cond.cond, schema, name)
        return cond if inner is cond.cond else replace(cond, cond=inner)
    if schema is None:
        return cond
    if isinstance(cond, ir.BooleanValue):
        own = None if name is None else _own_table(cond, schema, name)
        return cond if own is None else Frozen(cond, cond, own)
    if not (_reads_state(cond) or _by_position(cond, schema)):
        return cond
    rel = ibis.table(schema, name=name or "t")
    try:
        expr = resolve(cond, rel)
    except Exception:  # noqa: BLE001 - verify reports the condition's own error
        return cond
    if not isinstance(expr, ir.BooleanValue):
        return cond
    return Frozen(cond, expr, rel.op())  # pyrefly: ignore[bad-argument-type]


def qualified_names(text: str, *, variables: bool = False) -> list[tuple[str, ...]] | None:
    """Each qualified name in the SQL expression `text`, as its parts (`t.id`: `("t", "id")`),
    without quotes; None where SQLGlot can't read the text. A field of a lambda's parameter or
    of a comprehension's variable is one with `variables` only; `(t).id` and `t['id']` never are."""
    import sqlglot as sg
    from sqlglot import exp

    from sverify._plugins import SQL_DIALECT

    try:
        tree = sg.parse_one(text, read=SQL_DIALECT)
    except sg.errors.SqlglotError:
        return None
    own = {i.name.lower() for e in tree.find_all(exp.Lambda) for i in e.expressions}
    own |= {e.expression.name.lower() for e in tree.find_all(exp.Comprehension)}
    out = []
    for e in tree.find_all(exp.Column, exp.Dot):
        if isinstance(e.parent, exp.Dot):
            continue  # a part of a longer name, or of `t.ts.year()`
        chain: list[exp.Expr] = [e]
        while isinstance(chain[0], exp.Dot):
            chain[:1] = [chain[0].this, chain[0].expression]
        if isinstance(chain[0], exp.Column):
            chain[:1] = chain[0].parts
        parts = list(itertools.takewhile(lambda p: isinstance(p, exp.Identifier), chain))
        if len(parts) > 1 and (variables or parts[0].name.lower() not in own):
            out.append(tuple(p.name for p in parts))
    return out


def _own_table(cond: ir.Value, schema: ibis.Schema, name: str) -> ops.Relation | None:
    """The one table `cond` reads, unbound or of a connection, where it is the table `name` of
    `schema`; None where `cond` reads another, or several."""
    match list(set(cond.op().find(ops.Relation))):  # pyrefly: ignore[missing-attribute]
        case [ops.UnboundTable() | ops.DatabaseTable() as rel]:
            same = rel.name == name and _micros(rel.schema) == _micros(schema)
            return rel if same else None
    return None


def _micros(schema: ibis.Schema) -> dict[str, dt.DataType]:
    """The columns of `schema`, a `timestamp` as the `timestamp(6)` it means."""
    return {
        c: t.copy(scale=6) if isinstance(t, dt.Timestamp) and t.scale is None else t
        for c, t in schema.items()
    }


def _by_position(cond: Any, schema: ibis.Schema) -> bool:
    """Whether the deferred `cond` reads a column by its position (`_[2]`):
    over `schema` with its columns rotated by one it reads other columns, or
    none. A rotation moves every position, so no positional condition reads
    the same columns over both; a named one does."""
    if not isinstance(cond, Deferred) or len(schema) < 2:
        return False

    def fields(names: Sequence[str]) -> list[str] | None:
        try:
            rel = ibis.table(ibis.schema({n: schema[n] for n in names}), name="t")
            expr = resolve(cond, rel)
        except Exception:  # noqa: BLE001 - verify reports the condition's own error
            return None
        return [f.name for f in expr.op().find(ops.Field) if isinstance(f, ops.Field)]

    names = list(schema)
    return fields(names) != fields(names[1:] + names[:1])


def _reads_state(cond: Any) -> bool:
    """Whether `cond` is a function of the user's, which may read state that
    changes: a function, a method, a `functools.partial` or an object of the
    user's own class with `__call__`. A deferred, an Ibis value, a class and
    sverify's own conditions state the same condition every time."""
    if isinstance(cond, type | Deferred | ir.Expr):
        return False
    return callable(cond) and not type(cond).__module__.startswith("sverify.")


def resolve(cond: Condition, table: ir.Table) -> ir.BooleanValue:
    if isinstance(cond, Deferred):
        try:
            return cond.resolve(table)
        except AttributeError as e:
            missing = re.search(r"no attribute '([^']+)'", str(e))
            if not missing:
                raise
            from sverify._user_text import did_you_mean

            raise AttributeError(
                f"{label(cond)}: the table has no column {missing[1]!r}"
                f"{did_you_mean(missing[1], table.columns)} Its columns are: "
                f"{', '.join(table.columns)}"
            ) from None
    if callable(cond):
        return cond(table)
    return cond  # type: ignore[return-value]


ROWS_SHOWN = 10
"""How many violating rows a `PreconditionError` carries (`.rows`)."""


def _duplicate_rows(
    inserts: pa.Table,
    new: pa.Table | Any,
    cols: Sequence[str],
    limit: int = ROWS_SHOWN,
    *,
    store: Store,
) -> pa.Table | None:
    """Up to `limit` inserted rows whose key `cols` occurs more than once in
    the `new` table (None if they cannot be fetched)."""
    try:
        return store.duplicate_key_rows(new, cols, inserts, limit)
    except Exception:
        return None


ON_DATA = "checked on data"
STILL_RETURNED = "among the rows that the source still returns"
"""What a check of a key covers after a restart, over a source that forgets rows,
where the stored rows don't have the key (ruling 627)."""


@dataclass(frozen=True)
class Discharged:
    """How a precondition on a table was established: proved from its
    `SCHEMA`, proved from facts of one metadata source, or `ON_DATA`."""

    table: str
    """The table the precondition is on."""
    condition: str
    """The precondition, as SQL."""
    source: str
    """How it was established: `"schema"`, the metadata source (such as
    "file stats @v3"), or `"checked on data"`."""
    inferred: bool = False
    """The condition is a bound inferred to rule out overflow (#244)."""
    trusted: bool = False
    """Proved from table metadata, which sverify trusts its writers to have
    kept true (`docs/trusted-base.md`); `refresh(audit=True)` checks it."""

    def __str__(self) -> str:
        how = f"inferred, {self.source}" if self.inferred else self.source
        how = f"{how}, trusted" if self.trusted else how
        return f"{self.table}: {self.condition} ({how})"
