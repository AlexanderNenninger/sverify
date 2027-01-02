"""Quarantine: the rows of a source that break its preconditions, set aside
so the rest flows (#184).

Internal: not part of sverify's public API. `on_violation` (on a transform or
a source) and the reports (`QuarantineReport`, `Refresh.outcome`) are.

A stage's base table for source `t` holds `kept(S)` of the source's snapshot
`S`; the pipeline keeps `Q(S) = S - kept(S)`:

- `R(S)`: the rows on which every row condition is TRUE (a FALSE or NULL
  breaks it, as `violations` counts).
- For each key `unique(k)` in turn: the rows whose key occurs on one
  distinct row among the rows left. Rows identical in every column count
  once, so a redelivered duplicate of a kept row is set aside beside it and
  the kept row stays. Every row of a key that occurs on two different rows
  is set aside, so `kept` needs no order between rows and is a function of
  the snapshot (D24), the same whether computed in full or batch by batch.

Each condition is closed under subsets, so `kept(S)` meets every one
(`analysis/Sverify/Analysis/Quarantine.lean`, applied to the snapshot with identical
rows collapsed), and the node's contract theorem (`contract_sound`) holds
on it. The pipeline's batch checks run unchanged on
the kept change after the split: a mistake here raises rather than letting a
row through.

Conditions with no rule for which rows break them (`max_rows`,
`arrives_within`, assumed `SUM` bounds) hold the stage at its versions
instead (`Held`), as `hold` does.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, Protocol

import pyarrow as pa

from sverify._cursor import _TAG, cursor_json, cursor_value
from sverify._meta import fresh
from sverify._to_schema import to_schema
from sverify._weighted import (
    WEIGHT,
    _call,
    _indices,
    _is_in,
    concat,
    expanded,
    has_negative,
    negated,
    negative,
    positive,
    rows_of,
    total,
    weighted,
)

if TYPE_CHECKING:
    from sverify._plugins import Store

type Policy = Literal["error", "quarantine", "hold"]
"""What a refresh does with a batch that breaks a precondition: raise
`PreconditionError` (the default), set the offending rows aside and go on
(`quarantine`), or commit nothing for the batch and hold the node at its
versions (`hold`)."""

POLICIES: tuple[Policy, ...] = ("error", "quarantine", "hold")
_RANK = {"quarantine": 0, "hold": 1, "error": 2}

EXAMPLES = 10
"""How many rows set aside a report shows."""

_IDX = "__sverify_qi"

FORMAT = 1
"""The version of the quarantine table's format (`docs/stability.md`)."""


def check_policy(policy: object) -> Policy | None:
    """`policy` if it is one of `POLICIES` or None, else `ValueError`."""
    if policy is not None and policy not in POLICIES:
        raise ValueError(
            f"on_violation must be one of {', '.join(map(repr, POLICIES))}, not {policy!r}"
        )
    return policy  # type: ignore[return-value]


def strictest(policies: Iterable[Policy]) -> Policy:
    """The strictest of `policies`: error, then hold, then quarantine."""
    return max(policies, key=_RANK.__getitem__, default="error")


def resolve(stated: Iterable[Policy | None], source: Policy | None) -> Policy:
    """The policy of one condition: the strictest that the transforms stating
    it set, where a transform that set none takes the source's (and a source
    that sets none, error)."""
    return strictest((p or source or "error") for p in stated)


class Held(Exception):  # noqa: N818 - a control-flow signal, caught by nodes
    """A batch (or the first load) breaks a condition whose policy holds the
    stage: nothing was applied. Carries the `PreconditionError` that says why."""

    def __init__(self, error: Exception, policy: Policy):
        super().__init__(str(error))
        self.error, self.policy = error, policy


# -- the rows set aside --------------------------------------------------------


@dataclass
class Entry:
    """One distinct row set aside, with its copies and why."""

    row: dict[str, Any]
    copies: int
    conditions: list[str]
    reason: str
    version: int
    at: datetime
    let_go: int = 0
    """Of the copies, those that no rule sets aside any more. The quarantine table keeps
    them, without a condition, until the sink is written: a job may stop between the two."""
    deleted: int = 0
    """Of the copies let go, those that a batch of the source deleted. A job that restarts
    once the sink is written doesn't take them for rows that the source forgot."""
    fresh: int = 0
    """Of the copies, those set aside since the state that the sink has. The table gives
    them the later version, so that a job that stops before the sink's write can tell."""


def _key(row: Mapping[str, Any]) -> str:
    """A row's identity among the rows set aside: its values as JSON, with
    NaN and -0.0 as the model compares them."""
    return json.dumps([_canon(v) for v in row.values()], default=str, sort_keys=True)


def _nanoseconds(v: timedelta) -> str:
    """A duration's nanoseconds, also of a pandas `Timedelta`, as Arrow gives some."""
    return str(v // timedelta(microseconds=1) * 1000 + getattr(v, "nanoseconds", 0))


def _canon(v: Any) -> Any:
    if isinstance(v, float):
        return "NaN" if v != v else v + 0.0
    if isinstance(v, timedelta):
        return _nanoseconds(v)
    if isinstance(v, dict):
        return {k: _canon(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_canon(x) for x in v]
    return v


@dataclass
class Quarantined:
    """The rows of one source set aside, by identity."""

    schema: pa.Schema
    entries: dict[str, Entry] = field(default_factory=dict)
    version: int = field(default=0, compare=False)
    """The version of the source that `fresh` copies came by."""

    def copy(self) -> Quarantined:
        return replace(self, entries=dict(self.entries))

    @property
    def total(self) -> int:
        return sum(e.copies for e in self.entries.values())

    def weighted(
        self, only: Sequence[str] | None = None, copies: Sequence[int] | None = None
    ) -> pa.Table:
        """The rows as a weighted table; with `only`, those keys, and with
        `copies`, as many of each."""
        es = list(self.entries.values()) if only is None else [self.entries[k] for k in only]
        rows = pa.Table.from_pylist([e.row for e in es], schema=self.schema)
        weights = [e.copies for e in es] if copies is None else copies
        return rows.append_column(WEIGHT, pa.array(weights, pa.int64()))

    def fitted(self, schema: pa.Schema) -> Quarantined:
        """The same rows as a table of `schema` gives them back, by the identity
        that a split of the table finds them by. A row that doesn't fit is refused."""
        es = list(self.entries.values())
        try:
            rows = pa.Table.from_pylist([e.row for e in es], schema=schema).to_pylist()
        except (pa.ArrowException, TypeError, ValueError) as e:
            raise ValueError(
                "a row set aside before doesn't fit the source's columns now, and the source no "
                "longer returns it, so the quarantine table has the only copy. Move that table "
                f"away to start a new one ({e})"
            ) from e
        out = Quarantined(schema)
        for e, row in zip(es, rows, strict=True):
            out.entries[_key(row)] = replace(e, row=row)
        return out

    def since(self, old: Quarantined, version: int) -> Quarantined:
        """These rows, set aside at `version`, with what tells them from those of the sink's
        state, `old`: the copies that `old` has beyond these are let go, and those beyond the
        ones in `old` are `fresh`."""
        out = self.copy()
        out.version = version
        for k, e in old.entries.items():
            now = out.entries[k].copies if k in out.entries else 0
            less = max(e.copies - now, 0)
            # A row that left and came back since keeps its version, and gets the reason of now.
            out.entries[k] = replace(
                out.entries.get(k, e),
                copies=now + less,
                version=e.version,
                at=e.at,
                let_go=less,
                fresh=max(now - e.copies, 0),
            )
        return out

    def at_sink(self, keys: Sequence[str]) -> Quarantined:
        """The rows that the state before a lost batch set aside: without the copies that are
        `fresh`, and with those that the batch let go. The table no longer says which of the
        labels `keys` these broke, so they get them all, unless they break a row rule."""
        out = Quarantined(self.schema)
        for k, e in self.entries.items():
            if e.copies > e.fresh:
                known = e.conditions if not e.let_go or not {*e.conditions} <= {*keys} else []
                e = replace(e, copies=e.copies - e.fresh, let_go=0, deleted=0, fresh=0)
                out.entries[k] = replace(e, conditions=known or list(keys))
        return out

    def settled(self) -> Quarantined:
        """These rows without the copies that are let go."""
        kept = {
            k: replace(e, copies=e.copies - e.let_go, let_go=0, deleted=0, fresh=0)
            for k, e in self.entries.items()
        }
        return Quarantined(self.schema, {k: e for k, e in kept.items() if e.copies})

    def repeated(self, keys: Mapping[str, Sequence[str]]) -> set[str]:
        """The rows set aside beside a copy that was kept: for some of `keys` (their
        columns, by label), and for none of these together with another row. Of a key on
        two distinct rows every copy is set aside."""
        with_key: dict[tuple[str, str], list[str]] = {}
        for k, e in self.entries.items():
            for c in keys.keys() & set(e.conditions):
                value = _key({col: e.row[col] for col in keys[c]})
                with_key.setdefault((c, value), []).append(k)
        clash = {k for ks in with_key.values() if len(ks) > 1 for k in ks}
        return {k for ks in with_key.values() for k in ks} - clash

    def added_since(self, old: Quarantined) -> list[Entry]:
        """The copies set aside here beyond those `old` holds."""
        out = []
        for k, e in self.entries.items():
            n = e.copies - (old.entries[k].copies if k in old.entries else 0)
            if n > 0:
                out.append(Entry(e.row, n, e.conditions, e.reason, e.version, e.at))
        return out

    def table(self) -> pa.Table:
        """The rows, each copy once, with why they were set aside."""
        es = list(self.entries.values())
        rows = expanded(self.weighted())
        reps = [e for e in es for _ in range(e.copies)]
        return (
            rows.append_column(
                "_conditions", pa.array([e.conditions for e in reps], pa.list_(pa.string()))
            )
            .append_column("_reason", pa.array([e.reason for e in reps], pa.string()))
            .append_column("_source_version", pa.array([e.version for e in reps], pa.int64()))
        )


# -- classifying rows ----------------------------------------------------------


def row_failures(con: Any, rows: pa.Table, conds: Sequence[Any]) -> list[tuple[str, pa.Array]]:
    """For each row condition, its label and the positions in the plain table
    `rows` of the rows on which it is not TRUE (FALSE or NULL), as an int64
    array, in `conds`' order. Runs on `con` (a `sverify.connect()` connection),
    as the checks do."""
    from sverify.conditions import label
    from sverify.conditions import resolve as resolve_cond
    from sverify.engine import put_table, read_raw
    from sverify.ibis_substrait.numbers import exact_decimals

    n = rows.num_rows
    if not n or not conds:
        return []
    out: list[tuple[str, pa.Array]] = []
    name = "__sverify_quarantine"
    # A name no column of `rows` has, case aside: DuckDB reads names
    # case-insensitively (#4354, T13).
    idx = fresh(_IDX, rows.column_names)
    put_table(con, name, rows.append_column(idx, _indices(n)))
    try:
        table: Any = con.table(name)
        for c in conds:
            if isinstance(c, str):
                import ibis

                backend: Any = ibis.get_backend(table)
                query = f'SELECT "{idx}" FROM "{name}" AS "t" WHERE NOT coalesce(({c}), FALSE)'
                found = read_raw(backend, query, lambda cur: cur.to_arrow_table())
                hit = found.column(0).combine_chunks()
            else:
                pred: Any = exact_decimals(resolve_cond(c, table))
                bad = table.filter(~pred.fill_null(False)).select(idx)
                hit = bad.to_pyarrow().column(0).combine_chunks()
            out.append((label(c), hit.cast(pa.int64())))
    finally:
        con.drop(name)
    return out


def _show_key(row: Mapping[str, Any], cols: Sequence[str]) -> str:
    return ", ".join(f"{c} = {row[c]!r}" for c in cols)


@dataclass
class _Split:
    ok: pa.Table
    """Weighted rows kept."""
    bad: pa.Table
    """Weighted rows set aside."""
    conditions: list[list[str]]
    reasons: list[str]


def _with_weight(z: pa.Table, weight: Any) -> pa.Table:
    return z.set_column(z.num_columns - 1, WEIGHT, weight)


KEY_STORED = "stored, and the source no longer returns that row"
"""Of a key: why a row with it is refused, though no row of the source has it."""


def stored_reason(row: Mapping[str, Any], cols: Sequence[str]) -> str:
    """Why `row` is set aside, whose key a stored row has."""
    return f"{_show_key(row, cols)} is already {KEY_STORED}"


def apply_keys(
    pool: pa.Table,
    keys: Sequence[Any],
    *,
    store: Store,
    stored: Mapping[str, pa.Table] | None = None,
) -> _Split:
    """The rows of the consolidated weighted table `pool` whose key occurs
    on one distinct row, for each key in turn among the rows left; the
    others, with why. Identical rows count once: one copy of such a row is
    kept (a redelivered duplicate is not a second row) and the other copies
    are set aside. A row whose key is in `stored` (by the key's label) is set
    aside too: the row that has it is stored, and stays (ruling 627)."""
    bad_parts: list[pa.Table] = []
    conditions: list[list[str]] = []
    reasons: list[str] = []
    ok = pool
    for k in keys:
        if stored is not None and k._label in stored:
            hits = store.key_indices(ok, k.cols, stored[k._label])
            if len(hits):
                bad = ok.take(hits)
                bad_parts.append(bad)
                conditions += [[k._label]] * bad.num_rows
                reasons += [stored_reason(r, k.cols) for r in bad.to_pylist()]
                ok = ok.filter(_call("invert", _is_in(_indices(ok.num_rows), hits)))
        once = _with_weight(ok, pa.repeat(pa.scalar(1, pa.int64()), ok.num_rows))
        distinct = store.key_counts(once, k.cols)
        if not distinct:
            continue
        copies = store.key_counts(ok, k.cols)
        mask = pa.array([n > 1 for n in distinct])
        bad = ok.filter(mask)
        if bad.num_rows:
            bad_parts.append(bad)
            counted = [n for n, m in zip(copies, distinct, strict=True) if m > 1]
            for r, n in zip(bad.to_pylist(), counted, strict=True):
                conditions.append([k._label])
                reasons.append(f"{_show_key(r, k.cols)} is on {n} rows")
        ok = ok.filter(_call("invert", mask))
        extra = ok.filter(_call("greater", ok.column(WEIGHT), 1))
        if extra.num_rows:
            bad_parts.append(_with_weight(extra, _call("subtract", extra.column(WEIGHT), 1)))
            for r in extra.to_pylist():
                conditions.append([k._label])
                reasons.append(f"{_show_key(r, k.cols)} repeats a row already kept")
            ok = _with_weight(ok, pa.repeat(pa.scalar(1, pa.int64()), ok.num_rows))
    bad = concat(bad_parts) if bad_parts else pool.slice(0, 0)
    return _Split(ok, bad, conditions, reasons)


def _row_reason(labels: Sequence[str]) -> str:
    return "breaks " + ", ".join(labels)


class RowCheck(Protocol):
    """The checker's plans of a table's row preconditions, run on plain rows
    (ruling 482, amendment P): they decide a split that `row_failures`
    proposes."""

    def covers(self, label: str) -> bool:
        """Whether a plan checks the row condition labelled `label`; raise
        where a checked request states it with no plan."""
        ...

    def clean(self, rows: pa.Table) -> bool:
        """Whether every plan is TRUE on every row of `rows`."""
        ...

    def certify(self, kept: pa.Table, aside: pa.Table, conditions: list[list[str]]) -> None:
        """Raise unless the plans pass on `kept` and every row of `aside`
        breaks a precondition, as many as `conditions` says for each."""
        ...


def split_rows(
    con: Any, rows: pa.Table, row_conds: Sequence[Any], check: RowCheck | None = None
) -> _Split:
    """The consolidated weighted table `rows` split by the row conditions.

    With `check`, the checker's plans decide the conditions they check
    (`check.covers`; ruling 482, amendment P, U5 to U7): where they pass on
    every row, only the other conditions are proposed and nothing needs
    certifying; else `row_failures` proposes the split over every condition
    and `check` certifies it. A condition no checked request states (a
    view's with no checked request) is split on `row_failures`' word, as
    without `check`; one a checked request states with no plan refuses."""
    from sverify.conditions import label

    # The conditions no checked request states, split on the proposal's word.
    unplanned = [c for c in row_conds if check is not None and not check.covers(label(c))]
    clean = check is not None and check.clean(rows_of(rows))
    if clean:
        row_conds = unplanned
    fails = row_failures(con, rows_of(rows), row_conds) if row_conds else []
    if not fails:
        if check is not None and not clean:
            check.certify(rows_of(rows), rows_of(rows).slice(0, 0), [])
        return _Split(rows, rows.slice(0, 0), [], [])
    failing = _call("unique", pa.concat_arrays([hit for _, hit in fails]))
    failing = failing.take(_call("sort_indices", failing))
    mask = _is_in(_indices(rows.num_rows), failing)
    # Which conditions each set-aside row breaks, in `row_conds`' order.
    breaks = [_is_in(failing, hit).to_pylist() for _, hit in fails]
    bad_fails = [
        [label for (label, _), b in zip(fails, row, strict=True) if b]
        for row in zip(*breaks, strict=True)
    ]
    out = _Split(
        rows.filter(_call("invert", mask)),
        rows.filter(mask),
        bad_fails,
        [_row_reason(f) for f in bad_fails],
    )
    if check is not None and not clean:
        check.certify(rows_of(out.ok), rows_of(out.bad), bad_fails)
    return out


# -- what a split changes --------------------------------------------------------


class Judged(NamedTuple):
    """A source's change as `arrives_within` judges it, in weighted tables: what the source
    changed itself, and, in positive weights, the rows that a quarantine moved."""

    change: pa.Table
    """The change of the rows kept that the source made. Its rows alone can be late."""
    out: pa.Table
    """The copies that the quarantine took out of the rows kept."""
    back: pa.Table
    """The copies that left the quarantine for the rows kept."""
    gone: pa.Table
    """The copies set aside that the source deleted."""

    @property
    def empty(self) -> bool:
        return not any(z.num_rows for z in self)


@dataclass
class Moves:
    """What a split does to one source's rows: the change to its base table
    (the kept rows), and to the rows set aside."""

    kept: pa.Table
    """The base table's change, a weighted table: `kept(S') - kept(S)`."""
    change: pa.Table
    """The source's change that was split, a weighted table: `S' - S`."""
    quarantined: Quarantined
    """The rows set aside after the batch."""
    set_aside: list[Entry]
    """Rows set aside by this batch (new rows, or kept rows a new duplicate
    retracted), each with the copies added."""
    released: int
    """Copies that left the quarantine for the base table."""
    deleted: int
    """Copies set aside that the batch deletes upstream."""
    out: pa.Table | None = None
    """Of `set_aside`, the copies the base table held before, a weighted table:
    published rows a new duplicate key took out."""
    back: pa.Table | None = None
    """The copies that left the quarantine for the base table, a weighted table."""
    out_final: int = 0
    """Of `out`, the copies in a final time bucket, which keeps them."""
    back_final: int = 0
    """Of `back`, the copies in a final time bucket, which stays as it is."""

    def judged(self, store: Store, columns: Sequence[str] | None = None) -> Judged:
        """The batch as `arrives_within` judges it. With `columns`, as seen in those: a row
        whose old and new forms agree on them didn't change, and where only one of the two
        is set aside, the quarantine moved it (ruling 666)."""

        def seen(z: pa.Table) -> pa.Table:
            return z if columns is None else z.select([*columns, WEIGHT])

        none = seen(self.kept.slice(0, 0))
        out = none if self.out is None else seen(self.out)
        back = none if self.back is None else seen(self.back)
        own = seen(self.kept)
        if columns is not None or out.num_rows or back.num_rows:
            own = store.consolidated(own, out, negated(back))
        if not has_negative(self.change):
            return Judged(own, out, back, none)
        aside = store.consolidated(seen(self.change), negated(own))
        left, came = _offset(store, aside, own), _offset(store, own, aside)
        return Judged(
            store.consolidated(own, left, negated(came)),
            concat([out, left]),
            concat([back, came]),
            store.consolidated(negated(negative(aside)), negated(came)),
        )

    def narrowed(self, names: Sequence[str], store: Store) -> Moves:
        """The same change in the columns `names`; the rows set aside keep every column."""

        def seen(z: pa.Table) -> pa.Table:
            return store.consolidated(z.select([*names, WEIGHT]))

        out, back = (None if z is None else seen(z) for z in (self.out, self.back))
        return replace(self, kept=seen(self.kept), change=seen(self.change), out=out, back=back)


def _entries(
    split: _Split, version: int, at: datetime, old: Quarantined | None = None
) -> list[tuple[str, Entry]]:
    """One entry per distinct row set aside. A row set aside under several
    keys adds up its copies and conditions (#4298)."""
    out: dict[str, Entry] = {}
    for r, w, conds, reason in zip(
        rows_of(split.bad).to_pylist(),
        split.bad.column(WEIGHT).to_pylist(),
        split.conditions,
        split.reasons,
        strict=True,
    ):
        k = _key(r)
        if (e := out.get(k)) is not None:
            more = [c for c in conds if c not in e.conditions]
            out[k] = Entry(
                e.row, e.copies + w, e.conditions + more, f"{e.reason}; {reason}", e.version, e.at
            )
            continue
        prev = old.entries.get(k) if old is not None else None
        out[k] = Entry(
            r, w, conds, reason, prev.version if prev else version, prev.at if prev else at
        )
    return list(out.items())


def split_snapshot(
    con: Any,
    rows: pa.Table,
    row_conds: Sequence[Any],
    keys: Sequence[Any],
    version: int,
    *,
    old: Quarantined | None = None,
    store: Store,
    check: RowCheck | None = None,
) -> tuple[pa.Table, Quarantined]:
    """`kept(S)` of the plain table `rows`, and `Q(S)`; rows set aside
    before (`old`) keep when and at which version they were."""
    at = datetime.now(UTC)
    pool = store.consolidated(weighted(rows, 1))
    first = split_rows(con, pool, row_conds, check)
    second = apply_keys(first.ok, keys, store=store)
    q = Quarantined(rows.schema)
    for k, e in _entries(first, version, at, old) + _entries(second, version, at, old):
        q.entries[k] = e
    return to_schema(expanded(second.ok), rows.schema), q


def lacking(rows: pa.Table, held: Quarantined, store: Store) -> dict[str, int]:
    """How many copies of each row of `held` the plain table `rows` lacks, where it does."""
    set_aside = held.weighted()
    have = store.weights_in(store.consolidated(weighted(rows, 1)), rows_of(set_aside))
    counts = zip(held.entries.items(), have.to_pylist(), strict=True)
    return {k: e.copies - n for (k, e), n in counts if e.copies > n}


def split_batch(
    con: Any,
    kept: pa.Table,
    quarantined: Quarantined,
    change: pa.Table,
    row_conds: Sequence[Any],
    keys: Sequence[Any],
    version: int,
    *,
    store: Store,
    check: RowCheck | None = None,
    stored: Mapping[str, pa.Table] | None = None,
) -> Moves:
    """Split a source-level batch (`change`, a weighted table, relative to
    `kept ⊎ quarantined`) into the base table's change and the new rows set
    aside, so that afterwards the base table is `kept(S')` and the rows set
    aside `Q(S')`. `stored` is for `apply_keys`."""
    at = datetime.now(UTC)
    change = store.consolidated(change)
    q = quarantined.copy()
    deletes, inserts = negative(change), positive(change)
    all_deletes = rows_of(deletes)
    # Deletes of rows set aside leave the quarantine; the rest, the base table.
    deleted = 0
    out = back = None
    removed: dict[str, int] = {}
    if deletes.num_rows and q.entries:
        in_q = store.weights_in(q.weighted(), rows_of(deletes)).to_pylist()
        rest = []
        for r, w, have in zip(
            rows_of(deletes).to_pylist(), deletes.column(WEIGHT).to_pylist(), in_q, strict=True
        ):
            take = min(-w, have)
            if take:
                k = _key(r)
                removed[k] = take
                e = q.entries[k]
                e = Entry(e.row, e.copies - take, e.conditions, e.reason, e.version, e.at)
                if e.copies:
                    q.entries[k] = e
                else:
                    del q.entries[k]
                deleted += take
            rest.append(w + take)
        deletes = _moved(deletes, pa.array(rest, pa.int64()))
    first = split_rows(con, inserts, row_conds, check)
    if keys:
        key_labels = {k._label for k in keys}
        key_only = [k for k, e in q.entries.items() if set(e.conditions) <= key_labels]
        if len(keys) == 1:
            # The other keys' rows keep their status: only the keys the batch
            # touches are counted again.
            cols = list(keys[0].cols)
            touched = concat([rows_of(first.ok), all_deletes]).select(cols)
            # Positions taken from `kept` itself: no kept row round-trips
            # through the engine's types.
            old_kept = kept.take(store.key_indices(kept, cols, touched))
            if key_only and touched.num_rows:
                q_rows = q.weighted(key_only)
                hits = store.key_indices(q_rows, cols, touched).to_pylist()
                key_only = [key_only[i] for i in hits]
            else:
                key_only = []
        else:
            old_kept = kept
        old = weighted(old_kept, 1)
        held = q.weighted(key_only) if key_only else old.slice(0, 0)
        for k in key_only:
            del q.entries[k]
        pool = store.consolidated(
            old, *(to_schema(rows, old.schema) for rows in (held, first.ok, deletes))
        )
        if has_negative(pool):
            raise ValueError("changes delete rows that are not in the table")
        second = apply_keys(pool, keys, store=store, stored=stored)
        delta = store.consolidated(second.ok, negated(old))
        # Copies that left the base table: held before, no longer kept (a
        # redelivered copy set aside beside the kept row took nothing out).
        # And those that came back to it.
        out = _moved_between(store, second.bad, old, second.ok)
        back = _moved_between(store, held, second.ok, old)
        for k, e in _entries(second, version, at, quarantined):
            q.entries[k] = e
    else:
        delta = store.consolidated(first.ok, deletes)
    for k, e in _entries(first, version, at, quarantined):
        prev = q.entries.get(k)
        if prev is not None:
            e = Entry(e.row, prev.copies + e.copies, e.conditions, e.reason, prev.version, prev.at)
        q.entries[k] = e
    # What moved: copies above what was held (less what the batch deleted)
    # were set aside; copies below it were released.
    added: list[Entry] = []
    released = 0
    for k in dict.fromkeys([*quarantined.entries, *q.entries]):
        before = quarantined.entries[k].copies if k in quarantined.entries else 0
        before -= removed.get(k, 0)
        after = q.entries[k].copies if k in q.entries else 0
        if after > before:
            e = q.entries[k]
            added.append(Entry(e.row, after - before, e.conditions, e.reason, e.version, e.at))
        else:
            released += before - after
    return Moves(delta, change, q, added, released, deleted, out, back)


def _moved(z: pa.Table, copies: Any) -> pa.Table:
    """The rows of the weighted table `z` with `copies` as their weights, where not 0."""
    return _with_weight(z, copies).filter(_call("not_equal", copies, 0))


def _offset(store: Store, inserts: pa.Table, deletes: pa.Table) -> pa.Table:
    """The copies that the weighted table `inserts` adds and `deletes` takes away."""
    rows = positive(inserts)
    taken = _call("negate", store.weights_in(deletes, rows_of(rows)))
    taken = _call("max_element_wise", taken, pa.scalar(0, pa.int64()))
    return _moved(rows, _call("min_element_wise", taken, rows.column(WEIGHT)))


def _moved_between(store: Store, rows: pa.Table, src: pa.Table, dst: pa.Table) -> pa.Table:
    """Of the weighted table `rows`, the copies that `src` has beyond those of `dst`."""
    rows = store.consolidated(rows)
    plain = rows_of(rows)
    more = _call("subtract", store.weights_in(src, plain), store.weights_in(dst, plain))
    more = _call("max_element_wise", more, pa.scalar(0, pa.int64()))
    return _moved(rows, _call("min_element_wise", more, rows.column(WEIGHT)))


# -- reports -------------------------------------------------------------------


@dataclass
class QuarantineReport:
    """What one refresh did to the rows of one source set aside (#184).
    `str()` gives one line.

    Attributes:
        source: The source's name in the node.
        quarantined: Rows this refresh quarantined: new rows that break a
            condition, or kept rows a new duplicate key took out.
        by_condition: Of those, how many break each condition, by its label
            as `requires` states it.
        retracted: Of the rows quarantined, how many the node had published:
            a new row repeated their key with other values, so the copies
            left the node (the sink deletes them).
        retracted_final: Of `retracted`, how many were in a final time bucket
            (`arrives_within`). The sink keeps that bucket as it was.
        released: Rows set aside before that went to the node: the key they
            repeated is now on one row.
        released_final: Of `released`, how many belong to a final time bucket.
            The sink keeps that bucket as it was, with or without them.
        deleted: Rows set aside before that the source deleted.
        total: Rows quarantined after the refresh, in all.
        examples: Up to 10 of the rows set aside, with `_conditions`,
            `_reason` and `_source_version` columns.
        table: Where the rows set aside are stored: the quarantine table's
            location, or None if only this process holds them
            (`Node.quarantined`).
    """

    source: str
    quarantined: int
    by_condition: dict[str, int]
    released: int
    deleted: int
    total: int
    examples: pa.Table | None = None
    table: str | None = None
    retracted: int = 0
    retracted_final: int = 0
    released_final: int = 0

    def __str__(self) -> str:
        what = ", ".join(f"{n} × {c}" for c, n in self.by_condition.items())
        parts = []
        if self.quarantined:
            detail = [what] if what else []
            if self.retracted:
                kept = self.retracted_final
                final = f", {kept} of them kept in final time buckets" if kept else ""
                detail.append(f"{self.retracted} already published{final}")
            parts.append(
                f"{self.quarantined} row(s) quarantined"
                + (f" ({', '.join(detail)})" if detail else "")
            )
        if self.released:
            kept = self.released_final
            final = f" ({kept} into final time buckets, which stay as they are)" if kept else ""
            parts.append(f"{self.released} released{final}")
        if self.deleted:
            parts.append(f"{self.deleted} deleted upstream")
        where = f" at {self.table}" if self.table else ""
        parts.append(f"{self.total} in quarantine{where}")
        return f"{self.source}: " + ", ".join(parts)

    def to_dict(self, *, examples: bool = False) -> dict[str, Any]:
        """The report as JSON values, for `Refresh.to_json`.

        Args:
            examples: Whether `examples` carries the rows of `self.examples`
                (rows of the user's data). Default False: an empty list,
                so the document can go to CI or an issue (#887).
        """
        return {
            "source": self.source,
            "quarantined": self.quarantined,
            "retracted": self.retracted,
            "retracted_final": self.retracted_final,
            "by_condition": dict(self.by_condition),
            "released": self.released,
            "released_final": self.released_final,
            "deleted": self.deleted,
            "total": self.total,
            "table": self.table,
            "examples": [] if self.examples is None or not examples else _json_rows(self.examples),
        }


def _json_rows(table: pa.Table) -> list[dict[str, Any]]:
    return json.loads(json.dumps(table.to_pylist(), default=str))


def report(
    source: str, moves_or_q: Moves | Quarantined, table: str | None = None
) -> QuarantineReport:
    """The report of a batch's `Moves`, or of a first load's rows set aside."""
    if isinstance(moves_or_q, Quarantined):
        new = list(moves_or_q.entries.values())
        moves_or_q = Moves(pa.table({}), pa.table({}), moves_or_q, new, 0, 0)
    m, new, q = moves_or_q, moves_or_q.set_aside, moves_or_q.quarantined
    by: dict[str, int] = {}
    for e in new:
        for c in e.conditions:
            by[c] = by.get(c, 0) + e.copies
    examples = None
    if new:
        shown = Quarantined(q.schema, {str(i): e for i, e in enumerate(new[:EXAMPLES])})
        examples = shown.table().slice(0, EXAMPLES)
    return QuarantineReport(
        source,
        sum(e.copies for e in new),
        by,
        m.released,
        m.deleted,
        q.total,
        examples,
        table,
        0 if m.out is None else total(m.out),
        m.out_final,
        m.back_final,
    )


# -- the quarantine table ------------------------------------------------------

TABLE_SCHEMA = pa.schema(
    [
        pa.field("source", pa.string(), nullable=False),
        pa.field("row", pa.string(), nullable=False),
        pa.field("copies", pa.int64(), nullable=False),
        pa.field("conditions", pa.list_(pa.string()), nullable=False),
        pa.field("reason", pa.string(), nullable=False),
        pa.field("source_version", pa.int64(), nullable=False),
        pa.field("quarantined_at", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("node", pa.string(), nullable=False),
    ]
)
"""The columns of the quarantine table, format 1 (`docs/stability.md`)."""


def _enc(v: Any) -> Any:
    if isinstance(v, float) and v != v:
        return {_TAG: "double", "value": "NaN"}
    if isinstance(v, float) and v in (float("inf"), float("-inf")):
        return {_TAG: "double", "value": "Infinity" if v > 0 else "-Infinity"}
    if isinstance(v, timedelta):
        return {_TAG: "duration", "value": _nanoseconds(v)}
    if isinstance(v, tuple):  # a map's entry
        return {_TAG: "tuple", "value": [_enc(x) for x in v]}
    if isinstance(v, list):
        return [_enc(x) for x in v]
    if isinstance(v, dict):
        out = {k: _enc(x) for k, x in v.items()}
        return {_TAG: "dict", "value": out} if _TAG in out else out
    return cursor_json(v)


def _dec(v: Any) -> Any:
    if isinstance(v, list):
        return [_dec(x) for x in v]
    if not isinstance(v, dict):
        return v
    if _TAG not in v:
        return {k: _dec(x) for k, x in v.items()}
    kind, value = v[_TAG], v["value"]
    if kind == "dict":
        return {k: _dec(x) for k, x in value.items()}
    if kind == "tuple":
        return tuple(_dec(x) for x in value)
    if kind == "double":
        return float(value)
    if kind == "duration":
        us, ns = divmod(int(value), 1000)
        if ns == 0:
            return timedelta(microseconds=us)
        import pandas as pd

        return pd.Timedelta(int(value), "ns")
    return cursor_value(v)


def encode_row(row: Mapping[str, Any]) -> str:
    """A row as the quarantine table's `row`: JSON, with the tagged encoding
    of the sink record's cursors for datetimes, dates, times, decimals and
    bytes (`{"$cursor": "date", "value": "2026-11-05"}`), NaN and the
    infinities tagged "double", and a duration's nanoseconds "duration"."""
    return json.dumps({k: _enc(v) for k, v in row.items()})


def decode_row(text: str) -> dict[str, Any]:
    """The row `encode_row` wrote."""
    return {k: _dec(v) for k, v in json.loads(text).items()}


LET_GO = "passes now, and leaves this table once the node has it"
"""The reason of the copies let go that the sink takes, in the quarantine table."""

DELETED = "deleted by the source, and leaves this table once the node has that"
"""The reason of the copies let go that the source deleted, in the quarantine table. It is
stored format: a restarted job knows such a row by this text and by having no condition."""


def table_rows(node: str, held: Mapping[str, Quarantined]) -> pa.Table:
    """The quarantine table's rows for the rows set aside of each source: the copies
    of a row that are let go are rows of their own, which break no condition, and so are
    those that are `fresh`, until the sink is written."""
    rows = [
        {
            "source": src,
            "row": encode_row(e.row),
            "copies": copies,
            "conditions": conditions,
            "reason": reason,
            "source_version": version,
            "quarantined_at": e.at,
            "node": node,
        }
        for src, q in sorted(held.items())
        for e in q.entries.values()
        for copies, conditions, reason, version in (
            (e.copies - e.let_go - e.fresh, e.conditions, e.reason, e.version),
            (e.fresh, e.conditions, e.reason, q.version),
            (e.let_go - e.deleted, [], LET_GO, e.version),
            (e.deleted, [], DELETED, e.version),
        )
        if copies
    ]
    return pa.Table.from_pylist(rows, schema=TABLE_SCHEMA)


def same_rows(a: pa.Table, b: pa.Table) -> bool:
    """Whether two quarantine tables hold the same rows, in any order. Their
    values are compared, since each table format reads its own Arrow types back."""

    def rows(t: pa.Table) -> list[dict[str, Any]]:
        return sorted(t.to_pylist(), key=lambda r: (str(r.get("source")), str(r.get("row"))))

    return a.num_rows == b.num_rows and rows(a) == rows(b)


SCHEMA = "https://alexandernenninger.github.io/substrait-lean/schemas/quarantine/1.json"
"""The `$schema` of a quarantine table's record: its schema's `$id`."""


def record(node: str, epoch: int, sources: Mapping[str, int]) -> dict[str, Any]:
    """What each write of the quarantine table records with it: which state
    of the node it matches."""
    return {
        "$schema": SCHEMA,
        "format": FORMAT,
        "node": node,
        "epoch": epoch,
        "sources": dict(sources),
    }


def read_record(data: Mapping[str, Any]) -> dict[str, Any]:
    """A record read back; refuses a format newer than this version reads."""
    fmt = data.get("format", 1)
    if not isinstance(fmt, int) or fmt > FORMAT:
        raise ValueError(
            f"the quarantine table's record has format {fmt!r}, and this version of sverify "
            f"reads format {FORMAT} or older: upgrade sverify"
        )
    return dict(data)


RECORD_KEY = "sverify.quarantine"
"""Where a quarantine table's write records `record`: a Delta commit's
`commitInfo` key, an Iceberg snapshot's summary key."""


@dataclass(frozen=True)
class Found:
    """The table where a quarantine table goes, as it is before a write."""

    columns: list[str]
    empty: bool
    """Whether it holds no rows."""
    record: str | None
    """The last `RECORD_KEY` in its history, as text."""
    whole: bool
    """Whether that history goes back to the table's first commit."""


def not_ours(found: Found, node: str, beside: bool) -> str | None:
    """Why `node` must not replace the rows of `found`, or None if it is a
    quarantine table of its own (#5779). Its record says so, as sverify writes
    one with every commit. A table `beside` the node's sink is this node's
    under any name the node had; one that the user named may be another node's.
    A history that was cut may have lost the record: then the columns decide."""
    if found.record is None:
        ours = found.columns == TABLE_SCHEMA.names and (found.empty or not found.whole)
        return None if ours else "sverify did not write it"
    if not set(TABLE_SCHEMA.names) <= set(found.columns):
        return "another writer has replaced its columns"
    other = read_record(json.loads(found.record)).get("node")
    if not beside and other != node:
        return f"it holds the rows that the node {other} set aside"
    return None
