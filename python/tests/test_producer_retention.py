"""Verifying an expression keeps none of it alive afterwards (#4352): not the
producer's types of its values (M51), and not a decorated transform's
record of how its result was made (M52)."""

import gc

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

    gc.collect()  # earlier tests' dead entries, which a later collect would drop
    before = len(contracts._provenance)
    result = keep_a(ibis.table({"a": "int64"}, name="t"))
    assert len(contracts._provenance) == before + 1
    del result
    gc.collect()
    assert len(contracts._provenance) == before
