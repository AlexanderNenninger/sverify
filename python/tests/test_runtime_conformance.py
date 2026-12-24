"""Every engine's store groups, matches and reads rows as the model does
(rulings 403, R4, and 514, R6): `sverify.testing.assert_store` on each
installed engine that keeps state. A second implementation of any of these operations (a native
Polars or Spark one, or a pyarrow one) must pass here first."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pyarrow as pa
import pytest

from _arrow_store import ArrowStore
from sverify import _plugins, _store_checks
from sverify.engines import Store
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


def test_a_store_that_reads_no_files_passes_without_a_reader():
    assert ArrowStore.read is Store.read
    assert_store(ArrowStore)
