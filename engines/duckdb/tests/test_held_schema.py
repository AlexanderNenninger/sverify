"""A table DuckDB holds has the schema of the rows put into it (#6627): DuckDB's types don't
say what is NOT NULL, nor tell large text from text."""

import pyarrow as pa
import pytest

from sverify._weighted import masked_schema
from sverify.engines.parts import WEIGHT
from sverify_duckdb import DuckDBStore

NEED = pa.struct([pa.field("p", pa.int64(), nullable=False), pa.field("q", pa.large_string())])
SCHEMA = pa.schema(
    [
        pa.field("id", pa.int64(), nullable=False),
        pa.field("a", NEED),
        pa.field("l", pa.large_list(pa.int64())),
        pa.field("w", pa.string(), nullable=False),
    ]
)
ROWS = [{"id": 1, "a": {"p": 1, "q": "a"}, "l": [1], "w": "x"}, {"id": 2, "w": "y"}]


def test_every_operation_keeps_the_schema() -> None:
    store, rows = DuckDBStore(), pa.Table.from_pylist(ROWS, SCHEMA)
    held = store.weighted(store.keep_table(rows))
    assert held.schema == SCHEMA.append(pa.field(WEIGHT, pa.int64()))
    for made in (store.copy(held), store.negated(held)):
        assert made.schema == held.schema
    for made in (store.expanded(held), store.expanded(store.negated(store.negated(held)))):
        assert made.schema == SCHEMA
        assert sorted(made.to_arrow().to_pylist(), key=lambda r: r["id"]) == rows.to_pylist()


@pytest.mark.parametrize("name", [WEIGHT, "__Weight"])
def test_a_users_column_is_never_taken_for_the_weight(name: str) -> None:
    """#5822: the engine's own rows are refused as Arrow rows are."""
    store, rows = DuckDBStore(), pa.table({name: [1]})
    for given in (store.keep_table(rows), rows):
        with pytest.raises(ValueError, match=f"column named '{name}', which sverify reserves"):
            store.weighted(given)


def test_a_column_the_store_does_not_keep_is_null_and_may_be() -> None:
    store, rows = DuckDBStore(), pa.Table.from_pylist(ROWS, SCHEMA)
    held = store.kept(store.prune(rows.append_column(WEIGHT, pa.array([1, 1])), frozenset({"id"})))
    loose = SCHEMA.set(3, SCHEMA.field("w").with_nullable(True))
    assert masked_schema(SCHEMA, {"id"}) == loose  # as each store is given it (#5891)
    wide = store.widen(store.expanded(held), loose)
    assert wide.schema == loose
    assert wide.to_arrow().column("w").null_count == 2
