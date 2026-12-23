"""The rows of a state by their keys, beside columns of any name, and the range
of the time buckets a batch touches."""

from types import SimpleNamespace

import pyarrow as pa
import pytest

from sverify._weighted import by_keys
from sverify.incremental import _bucket_range


@pytest.mark.parametrize("names", [("a", "__k0"), ("__k0", "__row"), ("__k1", "__k0_1")])
def test_a_users_column_may_have_a_helpers_name(names) -> None:
    """The helper columns take names the state doesn't have; `a` beside
    `__k0` was refused by Arrow as an ambiguous key."""
    state = pa.table({names[0]: [1, 2, None, 2], names[1]: ["x", "y", "z", "w"]})
    keys = pa.table({"k": pa.array([2, None], pa.int64())})
    kept = by_keys(state, [names[0]], keys)
    assert kept.schema == state.schema
    assert sorted(kept[names[1]].to_pylist()) == ["w", "y", "z"]
    assert by_keys(state, [names[0]], keys, keep=False)[names[1]].to_pylist() == ["x"]


def test_a_bucket_that_ends_past_the_keys_type_has_no_range() -> None:
    """#4319: the range is written as a column of the key's type."""
    r = SimpleNamespace(key="b", width=10)
    top = 2**63 - 1
    assert _bucket_range(r, pa.table({"b": [0, 20]})) == (r, 0, 30)
    assert _bucket_range(r, pa.table({"b": [0, top - 5]})) is None
    small = pa.table({"b": pa.array([100, 120], pa.int8())})
    assert _bucket_range(r, small) is None
