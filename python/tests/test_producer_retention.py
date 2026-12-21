"""Verifying an expression keeps none of it alive afterwards (#4352): not the
producer's types of its values (M51), and not a decorated transform's
record of how its result was made (M52)."""

import gc
import weakref

import ibis
import pyarrow as pa

import sverify as sv
from sverify import contracts


def live(kind: str) -> int:
    gc.collect()
    return sum(1 for o in gc.get_objects() if type(o).__name__ == kind)


def test_a_verified_memtable_is_not_kept() -> None:
    before = live("InMemoryTable")
    for _ in range(3):
        m = ibis.memtable(pa.table({"a": [1, 2], "b": [3, 4]}))
        sv.verify(m.select(x=m.a + m.b), on_inferred="ignore")
    del m
    assert live("InMemoryTable") == before


def test_a_transforms_result_is_released_with_its_caller() -> None:
    @sv.transform()
    def keep_a(t):
        return t.select("a")

    result = keep_a(ibis.table({"a": "int64"}, name="t"))
    # This call's own entry, by its key: other tests on the worker may leave
    # entries that a collection frees at any time.
    key = id(result.op())
    alive = weakref.ref(result.op())
    assert key in contracts._provenance
    del result
    gc.collect()
    assert alive() is None
    assert key not in contracts._provenance
