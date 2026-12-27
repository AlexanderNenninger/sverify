"""What `sverify.testing.assert_store` checks: the operations of a
`sverify.engines.Store` that group rows, match whole rows or read files, each
against the same operation written over Python rows, compared as the model
compares them (`sverify._keys.value_key`: NaN equals NaN, -0.0 equals 0.0, NULLs
equal, lists and structs by element). No engine's result is the reference, so
DuckDB's store is checked as any other (rulings 403, R4, and 514, R6).

Internal: not part of sverify's public API.
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Callable, Iterator
from tempfile import TemporaryDirectory
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from sverify._keys import value_key
from sverify._plugins import Store
from sverify._scan import EqualityDelete, Scan
from sverify._weighted import WEIGHT, arrow_of
from sverify.incremental import arrow_rows

NAN = float("nan")

#: Rows whose equal members differ in their bits or their nesting: each case
#: is a table, whose columns are the keys, and the weight each row carries.
CASES: dict[str, tuple[pa.Table, list[int]]] = {
    "doubles": (
        pa.table({"k": [0.0, -0.0, NAN, -NAN, None, None, 1.5, 2.5]}),
        [1, 2, 1, 1, 2, -2, 3, 1],
    ),
    "lists": (pa.table({"k": [[1, 2], [1, 2], None, [None], [], [None]]}), [1, 1, 1, 1, 2, 1]),
    "lists of doubles": (pa.table({"k": [[0.0], [-0.0], [NAN], [NAN], None]}), [1, 1, 1, -1, 1]),
    "structs": (
        pa.table({"k": [{"a": 0.0, "b": "x"}, {"a": -0.0, "b": "x"}, {"a": NAN, "b": None}, None]}),
        [1, 1, 1, 1],
    ),
    "strings": (pa.table({"k": ["a", "a", None, "", None]}), [1, -1, 1, 1, 1]),
    # Rows that agree in one column and differ in the other.
    "two columns": (
        pa.table({"k": [1, 1, 2, 2, None, None, 1], "l": ["a", "b", "a", None, "a", None, "a"]}),
        [1, 2, 3, 1, 1, 2, 1],
    ),
    "no rows": (pa.table({"k": pa.array([], pa.float64())}), []),
}

#: The cases a state's rows are kept by key on: the keyed state path refuses
#: nested keys (ruling 403, amendment D, D-3).
FLAT = ("doubles", "strings", "two columns", "no rows")

#: Values an engine's hash can take for one another, though a query tells them
#: apart (#6086).
ALIKE: dict[str, list[pa.Array]] = {
    "NULL and the empty list": [pa.array([v], pa.list_(pa.int64())) for v in (None, [], [None])],
    "where a list ends": [
        pa.array([v], pa.list_(pa.list_(pa.int64()))) for v in ([[1], [2]], [[1, 2]], [[1, 2], []])
    ],
    "NULL and the empty map": [
        pa.array([v], pa.map_(pa.int64(), pa.int64())) for v in (None, [], [(1, None)])
    ],
    "NULL and a struct of NULL": [
        pa.array([v], pa.struct([("a", pa.int64())])) for v in (None, {"a": None})
    ],
}

#: A condition in DuckDB's SQL with DuckDB's meaning, by a table and the values
#: of `x` it keeps: NaN is above every number, `//` divides integers.
CONDITIONS: tuple[tuple[str, pa.Table, list[object]], ...] = (
    ("x > 1", pa.table({"x": [0.5, 2.0, NAN, None]}), [2.0, NAN]),
    ("x // 2 = 1", pa.table({"x": [1, 2, 3, 4, None]}), [2, 3]),
)

NOT_ROW_LOCAL = (
    "ts <= now()",
    "random() < 0.5",
    "x > avg(x) OVER ()",
    "x = (SELECT max(x) FROM t)",
    "my_udf_of_nobody(x) > 1",
    "x > 0; SELECT 1",
)
"""A source's `where` that depends on more than the row: a clock, a random value, a
window, a query, a name no engine lists, and text after the condition."""

#: A check: the operation, what it gives, and what it should give.
Check = tuple[str, Callable[[], object], object]


def _keys(t: pa.Table) -> list[object]:
    return [value_key(row) for row in arrow_rows(t)]


def _bag(t: pa.Table) -> Counter[object]:
    return Counter(_keys(t))


def _weighted(t: pa.Table) -> Counter[object]:
    weights = t.column(WEIGHT).to_pylist()
    return Counter(zip(_keys(t.drop_columns([WEIGHT])), weights, strict=True))


def _operations(store: Store[Any], case: str) -> Iterator[Check]:
    """The operations on one case, whose weighted table is `z`."""
    plain, weights = CASES[case]
    cols = plain.column_names
    z = plain.append_column(WEIGHT, pa.array(weights, pa.int64()))
    keys = _keys(plain)
    total: Counter[object] = Counter()
    for k, w in zip(keys, weights, strict=True):
        total[k] += w
    rows = Counter(keys)
    yield (
        "consolidated",
        lambda: _weighted(store.consolidated(z.slice(0, 2), z.slice(2))),
        Counter((k, w) for k, w in total.items() if w),
    )
    # Two copies of each row deleted.
    change = plain.append_column(WEIGHT, pa.array([-2] * len(keys), pa.int64()))
    yield "missing", lambda: _weighted(store.missing(plain, change)), Counter(rows.items())
    yield (
        "duplicate_keys",
        lambda: store.duplicate_keys(plain, cols),
        sum(n - 1 for n in rows.values()),
    )
    yield (
        "duplicate_key_rows",
        lambda: (
            _bag(store.duplicate_key_rows(plain, cols, None, 100)),
            store.duplicate_key_rows(plain, cols, None, 1).num_rows,
        ),
        (Counter(k for k in keys if rows[k] > 1), min(1, sum(n > 1 for n in rows.values()))),
    )
    yield "key_counts", lambda: store.key_counts(z, cols), [total[k] for k in keys]
    # The first rows, some of them equal; the same without an equal row, so
    # that 0.0 alone must find -0.0; and none.
    head = _keys(plain.slice(0, 3))
    for at in (range(len(head)), [head.index(k) for k in dict.fromkeys(head)], []):
        yield from _matches(store, z, total, plain.take(pa.array(at, pa.int64())), case in FLAT)


def _matches(
    store: Store[Any], z: pa.Table, total: Counter[object], probe: pa.Table, flat: bool
) -> Iterator[Check]:
    """The operations that look the rows of `probe` up in the weighted table
    `z`, whose rows have the weights `total`; with `flat`, by key in a state."""
    plain = z.drop_columns([WEIGHT])
    cols = plain.column_names
    keys, sought = _keys(plain), _keys(probe)
    rows, wanted = Counter(keys), set(sought)
    pairs = list(zip(keys, z.column(WEIGHT).to_pylist(), strict=True))
    hit = Counter(p for p in pairs if p[0] in wanted)
    yield "matching", lambda: _weighted(store.matching(z, probe)), hit
    yield (
        "split_matching",
        lambda: tuple(map(_bag, store.split_matching(plain, probe))),
        (Counter(k for k in keys if k in wanted), Counter(k for k in keys if k not in wanted)),
    )
    yield (
        "weights_in",
        lambda: store.weights_in(z, probe).to_pylist(),
        [total[k] for k in sought],
    )
    yield (
        "duplicate_keys",
        lambda: store.duplicate_keys(plain, cols, probe),
        sum(n - 1 for k, n in rows.items() if k in wanted),
    )
    yield (
        "duplicate_key_rows",
        lambda: _bag(store.duplicate_key_rows(plain, cols, probe, 100)),
        Counter(k for k in sought if rows[k] > 1),
    )
    yield (
        "key_indices",
        lambda: store.key_indices(z, cols, probe).to_pylist(),
        [i for i, k in enumerate(keys) if k in wanted],
    )
    if flat:
        yield (
            "with_keys",
            lambda: _weighted(arrow_of(store.with_keys(store.kept(z), cols, probe))),
            hit,
        )
        yield (
            "without_keys",
            lambda: _weighted(arrow_of(store.without_keys(store.kept(z), cols, probe))),
            Counter(p for p in pairs if p[0] not in wanted),
        )


def _reads(store: Store[Any], directory: str) -> Iterator[tuple[str, Check]]:
    """`read` on each thing a scan can state, by its name. Two files hold
    `id` 1 to 3 and 4 to 5; the second lacks `x` and holds `id` at a narrower
    type, as a table format's older file may."""

    def file(name: str, t: pa.Table) -> str:
        path = os.path.join(directory, name)
        pq.write_table(t, path)
        return path

    def ids(*names: str) -> pa.Schema:
        return pa.schema(
            [
                pa.field(n, t, metadata={"PARQUET:field_id": str(i)})
                for i, (n, t) in enumerate(zip(names, (pa.int64(), pa.float64()), strict=False), 1)
            ]
        )

    schema = pa.schema([("id", pa.int64()), ("x", pa.float64())])
    a = file("a.parquet", pa.table({"id": [1, 2, 3], "x": [0.5, NAN, None]}, schema=ids("id", "x")))
    b = file("b.parquet", pa.table({"id": pa.array([4, 5], pa.int32())}))
    one, two, three = (1, 0.5), (2, NAN), (3, None)
    late = [(4, None), (5, None)]

    def check(what: str, scan: Scan, want: list[tuple[Any, ...]]) -> tuple[str, Check]:
        def got() -> object:
            t = store.read(scan)
            return t.schema.names, t.schema.types, _bag(t)

        types = (scan.schema.names, scan.schema.types, Counter(map(value_key, want)))
        return what, ("read", got, types)

    yield check("two files", Scan((a, b), schema), [one, two, three, *late])
    yield check("no file", Scan((), schema), [])
    yield check(
        "deleted positions",
        Scan((a, b), schema, deleted=pa.table({"file": [a, a], "pos": [0, 2]})),
        [two, *late],
    )
    yield check("a condition", Scan((a, b), schema, where="x > 0.25"), [one, two])
    renamed = pa.schema([("key", pa.int64()), ("value", pa.float64())])
    yield check("columns by field id", Scan((a,), renamed, field_ids=(1, 2)), [one, two, three])
    yield check(
        "columns by physical name", Scan((a,), renamed, physical=("id", "x")), [one, two, three]
    )
    yield check(
        "partition values",
        Scan(
            (a, b),
            pa.schema([("id", pa.int64()), ("day", pa.string())]),
            partitions=pa.table({"file": [a, b], "day": ["mon", None]}),
        ),
        [(1, "mon"), (2, "mon"), (3, "mon"), (4, None), (5, None)],
    )
    gone = file("gone.parquet", pa.table({"x": [None, 0.5]}, schema=pa.schema([ids("id", "x")[1]])))
    yield check(
        "an equality delete",
        Scan(
            (a,),
            schema,
            field_ids=(1, 2),
            equality=(EqualityDelete(gone, (2,), ("x",), (a,)),),
        ),
        [two],
    )


def _contents(store: Store[Any]) -> Iterator[tuple[str, Check]]:
    """`content_digest` and `filter_rows`, each where the store gives an answer, and
    `where_refusal`: a `where` that is not a fact about the row is refused, and one it
    accepts is one `filter_rows` answers."""
    for case, (t, _) in CASES.items():
        if (digest := store.content_digest(t)) is None:
            continue
        back = t.take(pa.array(range(t.num_rows - 1, -1, -1), pa.int64()))
        yield case, ("content_digest", lambda b=back: store.content_digest(b), digest)
        others = {
            "a row less": t.slice(1),
            "a row twice": pa.concat_tables([t, t.slice(0, 1)]),
            "a column renamed": t.rename_columns([f"{c}_" for c in t.column_names]),
        }
        for what, other in others.items():
            if other != t:
                same = (lambda o=other, d=digest: store.content_digest(o) == d, False)
                yield f"{case}, {what}", ("content_digest", *same)
    for case, values in ALIKE.items():
        one, *others = (store.content_digest(pa.table({"k": v})) for v in values)
        if one is not None:
            yield case, ("content_digest", lambda d=one, o=others: d in o, False)
    for where, t, kept in CONDITIONS:
        if store.filter_rows(t, where) is not None:
            want = (t.schema, Counter(value_key((x,)) for x in kept))

            def got(t: pa.Table = t, where: str = where) -> object:
                rows = store.filter_rows(t, where)
                assert rows is not None
                return rows.schema, _bag(rows)

            yield where, ("filter_rows", got, want)
    for where in NOT_ROW_LOCAL:
        yield (
            f"{where} (refused)",
            ("where_refusal", lambda w=where: store.where_refusal(w) is not None, True),
        )
    for where, t, _ in CONDITIONS:
        if store.where_refusal(where) is None:
            yield (
                f"{where} (accepted)",
                ("where_refusal", lambda t=t, w=where: store.filter_rows(t, w) is not None, True),
            )


def problems(store: Store[Any]) -> list[str]:
    """One line for each check `store` fails: the operation, the case, what it
    gave and what it should give. `read` is checked where the store has one."""

    def run(case: str, check: Check) -> Iterator[str]:
        op, ask, want = check
        try:
            got = ask()
        except Exception as e:  # noqa: BLE001 - reported with the other operations
            yield f"  {op} ({case}) failed: {type(e).__name__}: {e}"
            return
        if got != want:
            yield f"  {op} ({case}) gives {got}, not {want}"

    out = [p for case in CASES for c in _operations(store, case) for p in run(case, c)]
    out += [p for case, c in _contents(store) for p in run(case, c)]
    if type(store).read is not Store.read:
        with TemporaryDirectory() as directory:
            out += [p for case, c in _reads(store, directory) for p in run(case, c)]
    return out
