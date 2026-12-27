"""Every engine's store groups, matches and reads rows as the model does
(rulings 403, R4, and 514, R6): `sverify.testing.assert_store` on each
installed engine that keeps state. A second implementation of any of these operations (a native
Polars or Spark one, or a pyarrow one) must pass here first."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pyarrow as pa
import pytest

from _arrow_store import ArrowStore
from sverify import _plugins, _store_checks
from sverify._keys import value_key
from sverify._weighted import WEIGHT
from sverify.engines import Store
from sverify.incremental import arrow_rows
from sverify.testing import assert_store, installed_engines


@pytest.mark.parametrize(
    "engine", [*installed_engines(), pytest.param("spark", marks=pytest.mark.backend("spark"))]
)
def test_an_engines_store_does_what_the_model_does(engine):
    if engine == "spark":
        pytest.importorskip("pyspark")
    store = _plugins.plugins()[engine].store
    assert store is not None
    assert_store(store)


class Reading(ArrowStore):
    """The tests' store, with DuckDB's reader."""

    def read(self, scan: Any) -> pa.Table:
        from sverify_duckdb.scan import read_scan

        return read_scan(scan)


def _less(t: pa.Table) -> pa.Table:
    return t.slice(1)


#: For each operation, a fault in what it returns.
FAULTS: dict[str, Callable[[Any], Any]] = {
    "consolidated": _less,
    "matching": _less,
    "split_matching": lambda pair: pair[::-1],
    "missing": _less,
    "weights_in": lambda a: pa.array([w + 1 for w in a.to_pylist()]),
    "duplicate_keys": lambda n: n + 1,
    "duplicate_key_rows": _less,
    "key_counts": lambda counts: counts[::-1],
    "key_indices": lambda a: a.slice(1),
    "with_keys": _less,
    "without_keys": _less,
    "read": _less,
    "content_digest": lambda digest: "one digest for every table",
    "filter_rows": _less,
}


def test_the_faults_cover_every_abstract_operation():
    assert Store.__abstractmethods__ - {"merge"} < set(FAULTS)


def _wrong(op: str) -> Callable[..., Any]:
    right = getattr(Reading, op)
    return lambda self, *args, **kwargs: FAULTS[op](right(self, *args, **kwargs))


def test_every_operation_a_store_gets_wrong_is_named():
    broken = type("Broken", (Reading,), {op: _wrong(op) for op in FAULTS})
    with pytest.raises(AssertionError, match="Broken differs from sverify's model:") as failed:
        assert_store(broken)
    named = {line.split()[0] for line in str(failed.value).splitlines()[1:]}
    assert named == set(FAULTS)


def _apart(value: object) -> Callable[[object], object]:
    """The model's key of a value, but for one class whose members it tells
    apart: a zero or a NaN by its sign, a NULL from every other."""

    def key(x: object) -> object:
        if isinstance(x, list | tuple):
            return tuple(map(key, x))
        if isinstance(x, dict):
            return tuple((k, key(v)) for k, v in x.items())
        if x is None and value is None:
            return object()
        if isinstance(x, float) and value_key(x) == value_key(value):
            return ("sign", math.copysign(1, x))
        return value_key(x)

    return key


def _by(key: Callable[[object], object]) -> type[Reading]:
    """A store that compares rows by `key`, over Python rows."""

    def keys(t: pa.Table, cols: Any = None) -> list[object]:
        cols = cols or [c for c in t.schema.names if c != WEIGHT]
        return [key(r) for r in arrow_rows(t.select(cols))]

    def at(t: pa.Table, probe: pa.Table, cols: Any = None, *, found: bool = True) -> pa.Array:
        wanted = set(keys(probe, cols))
        hits = [i for i, k in enumerate(keys(t, cols)) if (k in wanted) is found]
        return pa.array(hits, pa.int64())

    class ByKey(Reading):
        def matching(self, z, rows):
            return z.take(at(z, rows))

        def split_matching(self, table, rows):
            return table.take(at(table, rows)), table.take(at(table, rows, found=False))

        def key_indices(self, z, cols, keys):
            return at(z, keys, cols)

        def with_keys(self, z, columns, keys):
            return z.take(at(z, keys, columns))

        def without_keys(self, z, columns, keys):
            return z.take(at(z, keys, columns, found=False))

    return ByKey


LOOKUPS = {"matching", "split_matching", "key_indices", "with_keys", "without_keys"}


def _named(store: type[Store[Any]]) -> set[str]:
    return {p.split()[0] for p in _store_checks.problems(store())}


def test_a_store_that_compares_as_the_model_does_passes():
    assert not _named(_by(value_key))


@pytest.mark.parametrize("value", [0.0, float("nan"), None], ids=["zeros", "NaNs", "NULLs"])
def test_a_store_that_tells_equal_values_apart_is_named(value):
    """-0.0 must be found by 0.0 alone: a probe with both hides the fault."""
    assert _named(_by(_apart(value))) == LOOKUPS


def test_a_store_that_reads_one_key_column_is_named():
    ops = {"duplicate_keys", "duplicate_key_rows", "key_counts"} | LOOKUPS - {
        "matching",
        "split_matching",
    }

    def first(op: str) -> Callable[..., Any]:
        right = getattr(Reading, op)
        return lambda self, z, cols, *args: right(
            self, z, cols[:1], *(a.select(cols[:1]) if op in LOOKUPS else a for a in args)
        )

    assert _named(type("Broken", (Reading,), {op: first(op) for op in ops})) == ops


def test_a_store_that_fails_on_a_table_without_rows_is_named():
    def filled(op: str) -> Callable[..., Any]:
        right = getattr(Reading, op)

        def run(self, z, *args):
            if not z.num_rows:
                raise RuntimeError("no rows")
            return right(self, z, *args)

        return run

    assert _named(type("Broken", (Reading,), {op: filled(op) for op in LOOKUPS})) == LOOKUPS


#: What a scan states, and the case that fails where a reader ignores it.
IGNORED = {
    "deleted": "deleted positions",
    "where": "a condition",
    "field_ids": "columns by field id",
    "physical": "columns by physical name",
    "partitions": "partition values",
}


@pytest.mark.parametrize(
    ("ignored", "cases"),
    [
        (dict.fromkeys(IGNORED), set(IGNORED.values())),
        ({"equality": ()}, {"an equality delete"}),
    ],
    ids=["all but equality deletes", "equality deletes"],
)
def test_a_part_of_the_scan_a_reader_ignores_is_named(ignored, cases):
    class Broken(Reading):
        def read(self, scan: Any) -> pa.Table:
            return super().read(replace(scan, **ignored))

    named = {p[p.index("(") + 1 : p.index(")")] for p in _store_checks.problems(Broken())}
    assert named >= cases
    assert not named & {"two files", "no file"}


def test_an_operation_that_raises_is_reported_beside_the_others():
    class Broken(Reading):
        def key_counts(self, z: pa.Table, cols: Any) -> list[int]:
            raise RuntimeError("no such table")

    problems = _store_checks.problems(Broken())
    assert problems == [
        f"  key_counts ({case}) failed: RuntimeError: no such table" for case in _store_checks.CASES
    ]


def test_a_store_that_accepts_a_where_it_cannot_filter_is_named():
    class Accepting(Reading):
        def where_refusal(self, where: str) -> None:
            return None

    named = _named(Accepting)
    assert "where_refusal" in named


def test_a_store_that_reads_no_files_passes_without_a_reader():
    assert ArrowStore.read is Store.read
    assert_store(ArrowStore)
