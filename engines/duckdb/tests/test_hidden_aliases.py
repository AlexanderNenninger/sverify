"""A struct or map column named like a table alias hides it from no statement the
store and the scans run (#6604). DuckDB looks a qualified name up in an `EXISTS`'s
own tables first, columns included, so an alias from outside it that a column of
the inner table shares reads that column (duckdb-alias-hidden-by-column)."""

import re

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sverify._scan import EqualityDelete, Scan
from sverify.engines.parts import WEIGHT
from sverify_duckdb import DuckDBStore, database, scan, weighted
from sverify_duckdb.scan import read_scan

INT = pa.int64()
STORE = DuckDBStore()

#: Every alias a statement of the package gives a table, and the names `fresh` falls back to.
ALIASES = [
    *("a", "c", "d", "k", "p", "r", "s", "S", "t", "z", "held"),
    *("__sverify_r", "__SVERIFY_R", "__sverify_r_1", "__sverify_s", "__sverify_p"),
    *("__sverify_change", "__sverify_keys"),
]


def _type(kind: str, name: str) -> pa.DataType:
    # The struct has a field for every column, so a captured `alias.column` binds.
    return {
        "struct": pa.struct([(c, INT) for c in ("id", "x", name, WEIGHT)]),
        "map": pa.map_(pa.string(), INT),
        "map of ints": pa.map_(INT, INT),
    }[kind]


def _value(kind: str, name: str, i: int) -> object:
    if kind == "struct":
        return {"id": 100 + i, "x": 200 + i, name: 300 + i, WEIGHT: 9}
    return [("k", i)] if kind == "map" else [(i, i)]


def _table(kind: str, name: str, ids: list[int | None], weight: int | None = None) -> pa.Table:
    held = [None if i is None else _value(kind, name, i) for i in ids]
    out = {"id": pa.array(ids, INT), "x": pa.array([1] * len(ids), INT)}
    out[name] = pa.array(held, _type(kind, name))
    if weight is not None:
        out[WEIGHT] = pa.array([weight] * len(ids), INT)
    return pa.table(out)


def _ids(rows: object) -> list[int | None]:
    return rows.column("id").to_pylist()  # type: ignore[attr-defined]


@pytest.mark.parametrize("kind", ["struct", "map", "map of ints"])
@pytest.mark.parametrize("name", ALIASES)
def test_no_column_hides_an_alias(name: str, kind: str) -> None:
    """Rows 1, NULL and 3, of which 1 and NULL are matched on every column."""
    rows, some = _table(kind, name, [1, None, 3]), _table(kind, name, [1, None])
    cols = rows.column_names
    z, gone = _table(kind, name, [1, None, 3], 1), _table(kind, name, [1, None], -1)

    hit = weighted.matching(z, some)
    assert sorted(_ids(hit), key=str) == [1, None] and hit.column(WEIGHT).to_pylist() == [1, 1]
    hit, rest = weighted.split_matching(rows, some)
    assert sorted(_ids(hit), key=str) == [1, None] and _ids(rest) == [3]
    assert weighted.key_indices(rows, cols, some).to_pylist() == [0, 1]
    assert weighted.weights_in(z, some).to_pylist() == [1, 1]
    assert weighted.missing(rows, gone).num_rows == 0
    twice = pa.concat_tables([rows, some])
    assert weighted.duplicate_keys(twice, cols, among=some) == 2
    assert weighted.duplicate_keys(twice, cols, among=rows.slice(2)) == 0
    assert weighted.duplicate_key_rows(twice, cols, None, 9).num_rows == 4
    assert sorted(_ids(weighted.duplicate_key_rows(twice, cols, rows, 9)), key=str) == [1, None]

    held = STORE.kept(z)
    assert isinstance(held, database.Resident)
    assert sorted(_ids(STORE.with_keys(held, cols, some)), key=str) == [1, None]
    renamed = some.rename_columns([f"k{i}" for i in range(len(cols))])
    assert sorted(_ids(STORE.with_keys(held, cols, renamed)), key=str) == [1, None]
    assert STORE.row_count(STORE.without_keys(held, cols, some)) == 1
    STORE.apply([(held, gone, z.slice(0, 0))])
    assert _ids(STORE.with_keys(held, ["x"], pa.table({"x": pa.array([1], INT)}))) == [3]


@pytest.mark.parametrize("kind", ["struct", "map"])
@pytest.mark.parametrize("name", ALIASES)
def test_an_equality_delete_finds_its_rows(tmp_path, name: str, kind: str) -> None:
    data, gone = str(tmp_path / "data.parquet"), str(tmp_path / "gone.parquet")
    rows = _table(kind, name, [1, None, 3])
    ids = {c: i + 1 for i, c in enumerate(rows.column_names)}
    ids["part"] = 9
    pq.write_table(rows, data)
    held = _table(kind, name, [1, None]).append_column("part", pa.array(["x", "x"]))
    marked = [f.with_metadata({"PARQUET:field_id": str(ids[f.name])}) for f in held.schema]
    pq.write_table(held.cast(pa.schema(marked)), gone)
    schema = held.schema
    got = read_scan(
        Scan(
            (data,),
            schema,
            partitions=pa.table({"file": [data], "part": ["x"]}),
            equality=(EqualityDelete(gone, tuple(ids.values()), tuple(ids), (data,)),),
        )
    )
    assert _ids(got) == [3] and got.column("part").to_pylist() == ["x"]


def test_every_correlated_exists_is_written_in_one_place() -> None:
    """A new `EXISTS` goes through `matched`, or names its outer table by `fresh`."""
    import inspect

    import sverify_duckdb

    found = [
        (m.__name__, len(re.findall(r"EXISTS \(SELECT", inspect.getsource(m))))
        for m in (sverify_duckdb, weighted, scan)
    ]
    assert [n for _, n in found] == [0, 1, 2], found


def test_duckdb_takes_the_inner_column_before_the_outer_alias() -> None:
    """The behaviour the names avoid: if DuckDB changes it, the fact is stale."""
    con = duckdb.connect()
    inner = "(SELECT 1 AS id, {'id': 7} AS s)"
    exists = "EXISTS (SELECT 1 FROM {} c WHERE s.id = c.id)"
    sql = f"SELECT count(*) FROM (SELECT 1 AS id) s WHERE {exists}"
    assert con.execute(sql.replace("{}", inner)).fetchall() == [(0,)]
    assert con.execute(sql.replace("{}", "(SELECT 1 AS id, 7 AS s)")).fetchall() == [(1,)]
