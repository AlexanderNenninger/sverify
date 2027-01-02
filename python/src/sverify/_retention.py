"""Retention: the final time buckets leave a view's state (#294).

Internal: not part of sverify's public API.

A source with `sv.arrives_within("ts", "PT2H")` promises that every row a
batch inserts has `ts` at or after the watermark: the largest `ts` seen
before the batch, minus the lateness. Batches are taken in the columns that a
view or a condition reads, after rows that agree on them cancel, so an update
of any other column is no change here (ruling 666). A row it deletes from a final
bucket of a view that retires buckets of `ts` is an expiry, the source's own
retention: the view keeps the bucket as it is. The pipeline checks both on
every batch (`check_batch`), and rejects a batch that inserts a late row, or
deletes one before the watermark from a bucket that such a view still has
open. With no such view, every delete is applied as it is.

A view that aggregates such a source by a time bucket of `ts` (`plan`
recognises it) then has final buckets: one that ends at or before the
watermark changes in no admissible batch. Lean proves it for the aggregate
(`Retention.final_unchanged`, `Retention.retention_sound` and
`Retention.final_stable` in `analysis/Sverify/Analysis/Retention.lean`), and that at most
`⌈lateness / width⌉ + 1` buckets are open (`Retention.open_buckets_le`).
Filters and projections under the aggregate keep each row's `ts`, and those
over it act on each output row, so they keep the result.

This module is trusted glue. It recognises the shape of the plan in the
Ibis expression; the pipeline then

* computes the view's change on the buckets after those it retired
  (`IncrementalView._diff`), which is the whole change, since the retired
  buckets are final;
* drops the rows of the final buckets from the state after every sink has
  written them (`Pipeline.retire`), so they stay in the sink.
"""

from __future__ import annotations

import re
import warnings
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import ibis.expr.operations as ops
import ibis.expr.types as ir
import pyarrow as pa
from ibis.common.graph import Node

from sverify._unsupported import SverifyError, SverifyWarning
from sverify._weighted import (  # noqa: F401  (`after`, `buckets` are called from here by incremental)
    WEIGHT,
    _call,
    _scalar,
    after,
    buckets,
    negated,
    positive,
    rows_of,
)
from sverify.conditions import ArrivesWithin, TableCondition, label, show_duration
from sverify.plan_json import INSTANT_NOTE, is_utc
from sverify.report import Condition

if TYPE_CHECKING:
    from sverify.incremental import IncrementalView, Stored
    from sverify.io._common import Contract
    from sverify.io._sink import Sink

# `date_trunc` to these units is a bucket from 1970-01-01 (`Retention.trunc_eq_bucket`).
_UNITS = {
    "SECOND": timedelta(seconds=1),
    "MINUTE": timedelta(minutes=1),
    "HOUR": timedelta(hours=1),
    "DAY": timedelta(days=1),
}

# Inside a view that retires buckets, these would read other rows than the row's own.
_NOT_ROW_LOCAL = (ops.WindowFunction, ops.Reduction, ops.Subquery)
OTHER_GROUPS = "a metric reads rows outside its group (a subquery or another relation)"


def _back(latest: Any, *spans: timedelta) -> Any:
    """`latest` less `spans`, or None where that falls before the calendar's
    first day: no row lies before it, so nothing is late and no bucket is final.
    Watermarks are computed after a sink's commit, which must not raise there
    (#4322)."""
    if latest is None:
        return None
    try:
        for d in spans:
            latest = latest - d
    except OverflowError:
        return None
    return latest


@dataclass(frozen=True)
class Retention:
    """How a view retires its final buckets: its column `column` is the
    `width`-wide bucket, counted from `origin` after 1970-01-01, of column
    `ts` of source `table`, whose rows arrive at most `lateness` late."""

    table: str
    ts: str
    lateness: timedelta
    column: str
    width: timedelta
    origin: timedelta = timedelta(0)
    bucket_naive: bool = False
    """`ts` is an instant and the bucket is of its UTC wall clock (a naive
    timestamp, D53): a cutoff compared with the bucket column is naive too."""
    filtered: bool = False
    """The view filters its groups: a final bucket may have left no row in the
    sink, and that it has none is a result too (#5172)."""

    @property
    def bound(self) -> int:
        """At most this many buckets are open: `⌈lateness / width⌉ + 1`."""
        # `divmod` of two timedeltas is exact, where `/` rounds through a float, and
        # it negates nothing, so `timedelta.max` stays in range (#4322).
        q, r = divmod(self.lateness, self.width)
        return q + (r > timedelta(0)) + 1

    def watermark(self, latest: Any) -> Any:
        """The watermark when the largest `ts` seen is `latest` (None: no row
        yet, or one before the calendar's first day: no watermark)."""
        return _back(latest, self.lateness)

    def _cutoff(self, latest: Any) -> Any:
        return _back(latest, self.lateness, self.width)

    def cutoff(self, latest: Any) -> Any:
        """The last bucket start that is final: a bucket starting at `b` is
        final when `b + width ≤ watermark`, in the type of the bucket column."""
        cutoff = self._cutoff(latest)
        if cutoff is not None and self.bucket_naive:
            return cutoff.astimezone(UTC).replace(tzinfo=None)
        return cutoff

    def start(self, t: Any) -> Any:
        """The start of the bucket of time `t`."""
        epoch = datetime(1970, 1, 1, tzinfo=None if t.tzinfo is None else UTC) + self.origin
        return epoch + (t - epoch) // self.width * self.width

    def floor(self, record: Mapping[str, Any]) -> datetime:
        """The least largest `ts` under which all the time that `record`
        (`Contract.retention`) names final is. A restart resumes no
        lower, so a bucket the sink holds as final stays final where the
        source's latest rows were deleted (ruling 468, amendment A), or the
        buckets are narrower now (ruling 671)."""
        end = final_end(record) or datetime.fromisoformat(record["final_through"]) + self.width
        if self.bucket_naive:
            end = end.replace(tzinfo=UTC)
        return end + self.lateness

    def final_before(self, latest: Any) -> Any:
        """Every time before this one is in a final bucket: the end of the
        last final bucket (None: no row yet). Where that falls before the
        calendar's first day no bucket is final, and it is the first day."""
        if latest is None:
            return None
        first = datetime.min if latest.tzinfo is None else datetime.min.replace(tzinfo=UTC)
        cutoff = self._cutoff(latest)
        if cutoff is None:
            return first
        try:
            return self.start(cutoff) + self.width
        except OverflowError:
            return first

    def __str__(self) -> str:
        origin = f" from +{show_duration(self.origin)}" if self.origin else ""
        return (
            f"{self.column}: {show_duration(self.width)} buckets{origin} of {self.table}.{self.ts}"
        )


FLOORED = "the cast before the bucket floors the time past a bucket's edge"


def _own_tree(n: Node) -> bool:
    """Whether `find` walks into `n`: a value's own expression, never the
    relations its fields read (#394), whose reductions are other rows'."""
    return not isinstance(n, ops.Relation)


def _row_local(values: Sequence[ops.Value], parent: ops.Relation) -> bool:
    """Every value reads only the columns of its own row of `parent`."""
    for v in values:
        if v.find(_NOT_ROW_LOCAL, filter=_own_tree):
            return False
        if any(getattr(f, "rel", None) != parent for f in v.find(ops.Field, filter=_own_tree)):
            return False
    return True


def _group_local(values: Sequence[ops.Value], parent: ops.Relation) -> bool:
    """Every value reads only the rows of `parent` it is computed over: no
    subquery, and no column of another relation. A metric or window that
    reads more depends on rows outside its group, so a group's row changes
    with rows of other groups (ruling 468, amendment A)."""
    for v in values:
        if v.find(ops.Subquery, filter=_own_tree):
            return False
        if any(getattr(f, "rel", None) != parent for f in v.find(ops.Field, filter=_own_tree)):
            return False
    return True


def _base_column(rel: ops.Relation, name: str) -> tuple[str, str] | None:
    """The base table and column that column `name` of `rel` is, unchanged
    through filters and projections that read only their own row; None if
    `rel` is anything else."""
    match rel:
        case ops.DatabaseTable() | ops.UnboundTable():
            return rel.name, name
        case ops.Filter(parent=parent, predicates=preds) if _row_local(preds, parent):
            return _base_column(parent, name)
        case ops.Project(parent=parent, values=values) if _row_local(list(values.values()), parent):
            v = values.get(name)
            if isinstance(v, ops.Field):
                return _base_column(parent, v.name)
    return None


def _aggregate(op: ops.Relation) -> tuple[ops.Aggregate, dict[str, str]] | None:
    """The aggregate a view ends in, under filters, projections and sorts of
    its output rows, and for each column of the aggregate the view's column
    that is it unchanged."""
    found = _under(op, lambda o: isinstance(o, ops.Aggregate))
    return None if found is None else (found[0], found[1])  # type: ignore[return-value]


def _step_names(query: ir.Table | str) -> set[str]:
    """The columns of every step of `query`, the tables that it reads and its output
    included; none for SQL."""
    if isinstance(query, str):
        return set()
    return {c for r in query.op().find(ops.Relation) for c in r.schema.names}


def _under(
    op: ops.Relation, top: Callable[[ops.Relation], bool]
) -> tuple[ops.Relation, dict[str, str], bool] | None:
    """The relation `top` picks that a view ends in, under filters,
    projections and sorts of its output rows; for each of its columns the
    view's column that is it unchanged; and whether a filter is above it."""
    if top(op):
        return op, {n: n for n in op.schema.names}, False  # type: ignore[attr-defined]
    match op:
        case ops.Filter(parent=parent, predicates=preds) if _row_local(preds, parent):
            inner = _under(parent, top)
            return None if inner is None else (*inner[:2], True)
        case ops.Sort(parent=parent):
            return _under(parent, top)
        case ops.Project(parent=parent, values=values) if _row_local(list(values.values()), parent):
            inner = _under(parent, top)
            if inner is None:
                return None
            rel, names, filtered = inner
            out = {}
            for a, n in names.items():
                for name, v in values.items():
                    if isinstance(v, ops.Field) and v.name == n:
                        out[a] = name
                        break
            return rel, out, filtered
    return None


def _interval_us(op: ops.Value | None) -> int | None:
    """A constant interval of days or less, in microseconds (None: none)."""
    from sverify.ibis_substrait.temporal import _const_interval

    if op is None:
        return 0
    parts = _const_interval(op)
    if parts is None or parts[0]:
        return None
    return parts[1]


def _bucket(
    v: ops.Value, *, under_0_11: bool = False
) -> tuple[ops.Field, timedelta, timedelta, bool] | str:
    """The column, width and origin of a bucket expression, and whether it
    is of an instant's UTC wall clock (`ts.cast("timestamp").truncate(...)`),
    or why it is not a bucket with a fixed width."""
    naive, step = False, timedelta(microseconds=1)
    arg = getattr(v, "arg", None)
    if isinstance(arg, ops.Cast) and isinstance(arg.arg, ops.Field):
        src: Any = arg.arg.dtype
        to: Any = arg.to
        if (
            src.is_timestamp()
            and src.timezone is not None
            and is_utc(src.timezone)
            and to.is_timestamp()
            and to.timezone is None
        ):
            v, naive = v.copy(arg=arg.arg), True  # type: ignore[attr-defined]
            # A cast to seconds or milliseconds floors the time (D61), and
            # one to microseconds floors a nanosecond (#4475, X24).
            step = timedelta(microseconds=10 ** max(0, 6 - (6 if to.scale is None else to.scale)))
    match v:
        case ops.TimestampTruncate(arg=ops.Field() as f, unit=unit):
            width = _UNITS.get(unit.name)
            if width is None:
                return f"buckets of a {unit.name.lower()} have no fixed width"
            origin = timedelta(0)
        case ops.TimestampBucket(arg=ops.Field() as f, interval=interval, offset=offset):
            k, o = _interval_us(interval), _interval_us(offset)
            if k is None or o is None or k <= 0:
                return "bucket() needs a constant interval of days or less"
            width, origin = timedelta(microseconds=k), timedelta(microseconds=o)
        case _:
            return "not a time bucket"
    # The bucket is of the floored time: it is the row's own only where every
    # bucket edge is a whole step, which flooring never crosses.
    if not under_0_11 and (width % step or origin % step):
        return FLOORED
    return f, width, origin, naive


READERS = (
    "The nodes that read it are then computed again from its new table: one that would lose "
    "stored rows stops, and needs a new sink too"
)
"""What each message adds that advises to move a node to a new sink (#5249)."""

SPLIT = (
    "Then write this node to a new sink, if the one it has may hold rows that its source no "
    f"longer has. {READERS}"
)
"""What each message says that advises to split a node: the last step reads
other sources then, so its sink is replaced (#5247)."""


def unchecked(since: str, rounded: bool = False) -> str:
    """What the warning, the refresh report and the docs say of rows that an
    earlier release stored and this one keeps (ruling 518, amendment B); with
    `rounded`, of a node that adds doubles up: without pandas 0.11 stored them
    as the engine rounds them, and it made no margin check in a refresh
    (#5207, ruling 521 H6)."""
    missed = (
        " Their sums and averages of doubles may be rounded, and a filter on one was not checked: "
        "a row whose value is close to the threshold may be missing or too many."
        if rounded
        else ""
    )
    return (
        f"the rows sverify {since} stored are kept as it computed them. They can't be computed "
        "again, as the source may no longer have what they came from, and aren't checked "
        "against the fixes since. Look for what the node uses in the upgrading page's list of "
        "fixes, and for the nodes it reads too: a wrong value may have come from a table "
        f"that sverify {since} stored. To have every row computed again, write the node to a new "
        f"sink and keep this one as the record.{missed}"
    ).removesuffix(".")


#: The warning is repeated at every refresh, where Python shows one once per
#: place; a filter of the user's own comes first.
warnings.filterwarnings("always", message=r".*the rows sverify .* stored are kept", append=True)


class SinkKept(SverifyError, ValueError):
    """A refresh would replace a sink that may hold the only copy of its rows,
    and writes nothing (#5136, #5137). Its message holds no row of the data,
    so that `sverify refresh` shows it; `rows` has some of them,
    where sverify has read them."""

    code = "sink_kept"

    def __init__(self, message: str, rows: pa.Table | None = None):
        super().__init__(message)
        self.rows = rows
        self._final = False
        """Computing the node again would hide what this says, so a node that
        catches up doesn't fall back to that (`nodes._caught_up`)."""

    @classmethod
    def _of_gone_files(cls, message: str) -> SinkKept:
        """What a source no longer has decides the result, and no stored row
        shows it (ruling 548, amendment C)."""
        out = cls(message)
        out._final = True
        return out


def final_end(record: Mapping[str, Any]) -> datetime | None:
    """Where the final time of `record` (`Contract.retention`) ends: each row before it
    is final. None where the record names no final bucket, or 0.13 or earlier wrote it."""
    end = record.get("final_before")
    return None if end is None else datetime.fromisoformat(end)


def with_end(record: Mapping[str, Any], of: tuple[timedelta, timedelta] | None) -> dict[str, Any]:
    """`record`, with the end of its final time where it lacks one: that of the bucket
    `of` a width and an origin (`buckets_of`) that starts where its last final one does."""
    out = dict(record)
    if of is not None and final_end(record) is None and record["final_through"] is not None:
        start = datetime.fromisoformat(record["final_through"])
        out["final_before"] = (start + of[0]).isoformat()
    return out


def splits(of: tuple[timedelta, timedelta], end: datetime) -> bool:
    """Whether one of the buckets `of` a width and an origin has time on both sides of `end`."""
    width, origin = of
    epoch = datetime(1970, 1, 1, tzinfo=end.tzinfo) + origin
    return bool((end - epoch) % width)


def held_final(rows: pa.Table, record: Mapping[str, Any]) -> pa.Table:
    """The rows of `rows` in a bucket that `record` (`Contract.retention`)
    says the sink may hold the only copy of: one that starts before the end of its
    final time, or at `final_through` or before where it names no end. Every row
    where the record can't say which are final."""
    if record["final_through"] is None:
        return rows if record["expired"] != 0 else rows.slice(0, 0)
    column = rows.column(record["column"])
    end = final_end(record)
    at = end or datetime.fromisoformat(record["final_through"])
    at = at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
    if pa.types.is_date(column.type):
        column = column.cast(pa.timestamp("us"))
    last = at if getattr(column.type, "tz", None) else at.replace(tzinfo=None)
    return rows.filter(_call("less_equal" if end is None else "less", column, pa.scalar(last)))


UNCOMPARED = "its rows can't be read back, so they weren't compared"
READ_BACK = "implement source() and set writes_atomically = True on the sink's class"


def before_retention(record: Contract | Stored) -> bool:
    """Whether 0.11 or earlier wrote `record`, or nothing says which release: it
    names no final buckets (`Contract.retention`). A later release leaves the
    field out only where the node dropped none and declared no lateness, so its
    record says that no row of one expired (ruling 622)."""
    release = re.match(r"(\d+)\.(\d+)", record.sverify or "0.0")
    old = release is None or tuple(map(int, release.groups())) < (0, 12)
    return old and record.retention is None


def may_have_dropped(view: IncrementalView, sink: Sink, record: Contract | Stored) -> bool:
    """Whether 0.11 or earlier may have dropped final buckets of `view` into
    `sink`, whose `record` doesn't say (`before_retention`): by what the user
    declared, since 0.11 dropped some that this release keeps (#5136)."""
    return sink.keeps_retired and view.lateness_on is not None and before_retention(record)


def may_have_expired(view: IncrementalView, sink: Sink, record: Contract) -> bool:
    """Whether the sources had expired rows of `sink`'s final buckets at the commit
    of `record`, which counts them, or can't say (ruling 573, amendment A)."""
    if record.retention is None:
        return may_have_dropped(view, sink, record)
    return record.retention["expired"] != 0


def refuse_unread_final(view: IncrementalView, sink: Sink, record: Contract) -> None:
    """Refuse to replace the rows of `sink`, which keeps retired rows and can't
    be read back, where its `record` says that rows of its final buckets had
    left the sources at the last commit, or can't say: the sink has the only
    copy of those buckets (ruling 573, amendment A). A sink that can be read back
    is compared before, by `nodes._may_replace`. Where none had, `view` had
    them all then, and a warning says what may be missing since."""
    kept = record.retention
    if not may_have_expired(view, sink, record):
        if (
            kept is not None
            and kept["final_through"] is not None
            and UNCOMPARED not in (view.resumed or "")
        ):
            warnings.warn(
                f"{view.name}: a write replaces all rows of the sink {sink.location}, its final "
                f"buckets of {kept['column']} too, as {UNCOMPARED}. Rows of those buckets that "
                "the sources expired since the last commit are lost from it. To let a restarted "
                f"job go on from the sink, {READ_BACK}",
                SverifyWarning,
                stacklevel=2,
            )
        return
    holds = "may hold final buckets"
    if kept is not None and kept["final_through"] is not None:
        holds = f"holds final buckets of {kept['column']} through {kept['final_through']}"
    expired = None if kept is None else kept["expired"]
    count = "doesn't say how many" if expired is None else f"counts {expired}"
    raise SinkKept(
        f"{view.name}: the sink {sink.location} {holds}, and its record {count} of their rows "
        "that the sources had expired. The job would replace those buckets with what is left, as "
        f"{UNCOMPARED}. Nothing was written to this sink. Write the node to a new sink and "
        f"keep this one as the record. To let a restarted job go on from its sink, {READ_BACK}"
    )


def declared(requires: Iterable[Condition]) -> str | None:
    """The time column of the first `arrives_within` among `requires`: what a
    user states to have final buckets dropped."""
    return next((c.col for c in requires if isinstance(c, ArrivesWithin)), None)


def plan(
    query: ir.Table | str,
    requires: Mapping[str, Sequence[Condition]],
    *,
    under_0_11: bool = False,
) -> Retention | str | None:
    """How the view of `query` retires buckets, given the preconditions on the
    sources it reads; why it cannot, if a source it reads has a lateness
    bound; None otherwise. With `under_0_11`, as releases through 0.11
    decided it: without the checks of #4465 and #4475."""
    lateness = {
        (t, c.col): c for t, cs in requires.items() for c in cs if isinstance(c, ArrivesWithin)
    }
    if not lateness:
        return None
    if isinstance(query, str):
        return "the view is SQL; retention needs an Ibis expression"
    found = _under(query.op(), lambda o: isinstance(o, ops.Aggregate))
    if found is None:
        return "the view is not an aggregate (under filters and projections)"
    agg: Any = found[0]
    _agg, names, filtered = found
    if not agg.groups:
        return "the aggregate has no GROUP BY"
    if not _row_local(list(agg.groups.values()), agg.parent):
        return "a grouping key reads other rows"
    if not under_0_11 and not _group_local(list(agg.metrics.values()), agg.parent):
        return OTHER_GROUPS
    reasons = []
    for name, v in agg.groups.items():
        b = _bucket(v, under_0_11=under_0_11)
        if isinstance(b, str):
            if b != "not a time bucket":
                reasons.append(f"{name}: {b}")
            continue
        f, width, origin, naive = b
        base = _base_column(f.rel, f.name) if f.rel == agg.parent else None
        cond = lateness.get(base) if base is not None else None
        if base is None or cond is None:
            reasons.append(f"{name} is not a bucket of a column with arrives_within")
            continue
        table, col = base
        dtype: Any = f.dtype
        if not dtype.is_timestamp():
            reasons.append(f"{table}.{col} is not a timestamp")
            continue
        if dtype.timezone is not None and not is_utc(dtype.timezone):
            reasons.append(f"{table}.{col} has the time zone {dtype.timezone} {INSTANT_NOTE}")
            continue
        if dtype.timezone is not None and not naive:
            reasons.append(
                f"{table}.{col} is an instant: take the buckets of its UTC wall clock, "
                f"`{col}.cast('timestamp').truncate(...)` {INSTANT_NOTE}"
            )
            continue
        if name not in names:
            reasons.append(f"the view does not output {name} unchanged")
            continue
        if _base_column(agg.parent, f.name) is None:
            reasons.append("the aggregate reads more than one source row per row")
            continue
        return Retention(table, col, cond.lateness, names[name], width, origin, naive, filtered)
    conds = ", ".join(label(c) for c in lateness.values())
    return "; ".join(reasons) or f"no GROUP BY key is a fixed-width time bucket of {conds}"


def buckets_of(query: ir.Table | str, column: str) -> tuple[timedelta, timedelta] | None:
    """The width and the origin of the time buckets in the output `column` of a view of
    `query`, whether or not it drops any; None where the column has no such buckets."""
    if isinstance(query, str):
        return None
    found = _under(query.op(), lambda o: isinstance(o, ops.Aggregate))
    if found is None:
        return None
    agg: Any = found[0]
    for name, v in agg.groups.items():
        if found[1].get(name) == column and not isinstance(b := _bucket(v), str):
            return b[1], b[2]
    return None


def by_time_bucket(plan: str) -> bool:
    """Whether a written plan has an aggregate and truncates or bins a time,
    as every node does whose time buckets 0.11 dropped (`_bucket`): the wider
    of the two tests, for a query in SQL (ruling 525, A3)."""
    import json

    from sverify._plan_read import function_names, objects

    parsed = json.loads(plan)
    found = objects(parsed)
    names = function_names(parsed)
    return any("aggregate" in o for o in found) and any(
        names.get(o["functionReference"]) in ("date_trunc", "date_bin")
        for o in found
        if "functionReference" in o
    )


def could_drop(query: ir.Table | str, schemas: Mapping[str, pa.Schema]) -> bool:
    """Whether the view of `query` would have dropped time buckets under 0.11
    if a timestamp column of its sources had an `arrives_within`: its sink may
    hold buckets from a time when one had (`plan`)."""
    late = {
        t: [ArrivesWithin(f.name, timedelta(0)) for f in s if pa.types.is_timestamp(f.type)]
        for t, s in schemas.items()
    }
    return isinstance(plan(query, late, under_0_11=True), Retention)


def whole(c: Condition) -> bool:
    """Whether `c` is about a source as a whole: a key or a row cap, not each row."""
    return isinstance(c, TableCondition) and not isinstance(c, ArrivesWithin)


def hypotheses(
    requires: Mapping[str, Sequence[Condition]],
    unseen: Mapping[str, Collection[str]] | None = None,
) -> dict[str, list[Condition]]:
    """The part of `requires` that a guarantee about all the rows of a sink may rest
    on, where the sink keeps rows that a source no longer returns (ruling 628): not a
    precondition about the source as a whole, which holds of the rows it was checked
    on. `unseen` has, by source, the labels of those whose check doesn't see the
    stored rows; without it, none of them does."""
    return {
        t: [
            c
            for c in cs
            if not whole(c) or (unseen is not None and label(c) not in unseen.get(t, ()))
        ]
        for t, cs in requires.items()
    }


def history_unproved(
    query: ir.Table,
    requires: Mapping[str, Sequence[Condition]],
    guarantees: Sequence[Condition],
    semantics: str,
) -> Condition | None:
    """The first postcondition about the output as a whole that the view's
    proof doesn't give once the sources' table-wide preconditions are left
    out; None where there is none (ruling 468).

    A view that retires buckets keeps each final bucket in its sink as it was
    when it became final (`plan` admits only an aggregate over one source,
    grouped by the bucket, under filters and projections of their own row).
    So each row of the sink is a row of the plan's result on a state of the
    source that met every precondition, and a postcondition about each row
    holds of it (T1, T2). The buckets kept need not meet a table-wide
    precondition together, so a postcondition about the output as a whole
    holds only where its proof needs none (T3, T4). `arrives_within` says of
    each row only that its column is not NULL. The second proof runs only
    where both kinds of condition are there."""
    wide = [g for g in guarantees if isinstance(g, TableCondition)]
    fell = unproved_from(query, requires, hypotheses(requires), wide, semantics)
    return next(iter(fell), None)


def unproved_from(
    query: ir.Table | str,
    requires: Mapping[str, Sequence[Condition]],
    kept: Mapping[str, Sequence[Condition]],
    guarantees: Sequence[Condition],
    semantics: str,
) -> list[Condition]:
    """The `guarantees`, proved from `requires`, that aren't proved from `kept`, a part
    of it. All of them where the second proof doesn't run."""
    if not guarantees or kept == requires:
        return []
    from sverify.contracts import verify

    try:
        report = verify(
            query,
            requires=kept,
            ensures=guarantees,
            counterexamples=0,
            semantics=semantics,  # type: ignore[arg-type]
            on_inferred="off",
        )
    except Exception:  # noqa: BLE001 - unproved
        return list(guarantees)
    proved = [report._holds(e) for e in report.ensures]
    if len(proved) != len(guarantees):
        return list(guarantees)
    return [g for g, ok in zip(guarantees, proved, strict=True) if not ok]


# -- the lateness precondition on batches --------------------------------------


def latest_of(column: pa.ChunkedArray | pa.Array) -> Any:
    """The largest value of a column, None if it has no value."""
    if not len(column):
        return None
    return _call("max", column).as_py()


@dataclass(frozen=True)
class Late:
    """Rows of a batch that break `arrives_within`."""

    late: int
    """Inserted rows before the watermark."""
    open: int
    """Deleted rows before the watermark whose bucket a view still holds."""
    nulls: int
    watermark: Any
    final: Any = None
    """The watermark that the deleted rows were judged by."""


def _copies(z: pa.Table, where: pa.ChunkedArray) -> int:
    """How many rows of `z` (a weighted table of positive weights) `where`
    selects: each entry counts its weight, the copies of one row consolidation
    merged into it (#4423)."""
    if not z.num_rows:
        return 0
    return _call("sum", z.filter(where).column(WEIGHT)).as_py() or 0


def _before(z: pa.Table, col: str, t: Any) -> int:
    """How many rows of `z` have `col` before `t`."""
    c = z.column(col)
    return _copies(z, _call("less", c, _scalar(t, c.type)))


def count_before(z: pa.Table, col: str, t: Any) -> int:
    """How many rows of `z`, a weighted table of positive weights, have `col`
    before `t` (None: before no time)."""
    return 0 if t is None else _before(z, col, t)


def late_rows(change: pa.Table, col: str, watermark: Any) -> pa.Table:
    """The rows a batch (a weighted table) inserts with `col` NULL
    (`watermark` None) or before `watermark`."""
    inserted = rows_of(positive(change))
    c = inserted.column(col)
    bad = _call("is_null", c) if watermark is None else _call("less", c, _scalar(watermark, c.type))
    return inserted.filter(bad)


def check_batch(
    change: pa.Table,
    cond: ArrivesWithin,
    latest: Any,
    finals: Sequence[tuple[Retention, Any]] = (),
) -> tuple[Late | None, list[int], Any]:
    """Check a batch (a weighted table, inserts and deletes) against the
    watermark of `latest`. A row it inserts before the watermark is late.
    `finals` has each view that retires buckets of the column, with the largest
    `ts` that decides which are final (`IncrementalView._final_latest`). A row
    deleted from one of those is an expiry, the source's own retention; one
    before that `ts` less the lateness whose bucket is open breaks the
    condition. Without such a view, no delete does. Returns the rows that break
    the condition, if any; how many rows expired for each view, whatever the
    lateness of `cond`; and the largest `ts` seen after the batch."""
    inserted, deleted = positive(change), positive(negated(change))
    nulls = sum(_copies(z, _call("is_null", z.column(cond.col))) for z in (inserted, deleted))
    watermark = _back(latest, cond.lateness)
    late = count_before(inserted, cond.col, watermark)
    marks = [spec.watermark(at) for spec, at in finals]
    expired = [
        0 if mark is None else count_before(deleted, cond.col, min(mark, spec.final_before(at)))
        for (spec, at), mark in zip(finals, marks, strict=True)
    ]
    # By the view for which most rows are in open buckets.
    open_, final = 0, watermark
    for mark, gone in zip(marks, expired, strict=True):
        if (still := count_before(deleted, cond.col, mark) - gone) > open_:
            open_, final = still, mark
    found = Late(late, open_, nulls, watermark, final) if late or open_ or nulls else None
    batch_latest = latest_of(inserted.column(cond.col))
    if latest is None or (batch_latest is not None and batch_latest > latest):
        latest = batch_latest
    return found, expired, latest


def show_time(v: Any) -> str:
    return v.isoformat(sep=" ") if isinstance(v, datetime) else str(v)


# -- the state ------------------------------------------------------------------


@dataclass
class RetentionReport:
    """What retention did to one node in a refresh: `str()` gives one line."""

    node: str
    """The node's name."""
    column: str
    """Its bucket column."""
    open: int
    """Buckets in the state after the refresh."""
    retired: int
    """Buckets dropped from the state in this refresh (they stay in the sink)."""
    bound: int
    """At most this many buckets are open: `⌈lateness / width⌉ + 1`."""
    watermark: Any
    """The largest time seen minus the lateness; None before the first row."""
    rows: int = 0
    """Rows the view holds after the refresh: its state, and its state per
    group where it keeps one (a sum or count by bucket)."""
    waiting: str | None = None
    """Why final buckets were kept this time (a sink has not written them)."""
    off: str | None = None
    """Why the node keeps every bucket, if it does."""
    unchecked_since: str | None = None
    """The release that computed the rows the sink keeps, where the node
    resumed on them and they weren't checked against later fixes."""
    _rounded: bool = field(default=False, repr=False, compare=False)
    """The node adds doubles up, which those rows may hold rounded (#5207)."""

    @property
    def _unchecked(self) -> str | None:
        """What a summary says of those rows, or None."""
        since = self.unchecked_since
        return None if since is None else unchecked(since, self._rounded)

    def __str__(self) -> str:
        kept = "" if self._unchecked is None else f"; {self._unchecked}"
        if self.off is not None:
            return f"retention {self.node}: off ({self.off}){kept}"
        wm = "none yet" if self.watermark is None else show_time(self.watermark)
        line = (
            f"retention {self.node}.{self.column}: {self.open} bucket(s) open "
            f"(bound {self.bound}), {self.retired} retired, {self.rows} state row(s); "
            f"watermark {wm}"
        )
        if self.waiting:
            line += f"; final buckets kept until {self.waiting}"
        return line + kept
