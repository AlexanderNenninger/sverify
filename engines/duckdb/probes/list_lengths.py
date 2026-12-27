"""The most elements a DuckDB list holds (#5484): 2^37, whatever their type.

Run: python list_lengths.py

A struct without fields takes no space, so the list needs none either: its elements are counted
and not stored. DuckDB raises where a vector is asked for more than 2^37 rows
(`VectorBuffer::GetReserveSize`).
"""

import duckdb
import pyarrow as pa


def one_list(n: int) -> pa.Table:
    """One row: a list of `n` structs without fields."""
    empty = pa.StructArray.from_buffers(pa.struct([]), n, [None], children=[])
    return pa.table({"l": pa.LargeListArray.from_arrays(pa.array([0, n], pa.int64()), empty)})


def run(sql: str, n: int) -> object:
    con = duckdb.connect()
    con.register("t", one_list(n))
    try:
        return con.sql(sql).fetchall()[0][0]
    except duckdb.Error as e:
        return f"{type(e).__name__}: {str(e).splitlines()[0]}"


print("DuckDB", duckdb.__version__)
for name, n in {
    "2^32 + 5": 2**32 + 5,
    "2^37 - 1": 2**37 - 1,
    "2^37 + 5": 2**37 + 5,
    "2^62": 2**62,
}.items():
    print(f"len(l), {name} elements:", run("SELECT len(l) FROM t", n))
print("len(list_concat(l, l)), 2^36 each:", run("SELECT len(list_concat(l, l)) FROM t", 2**36))
print(
    "len(list_concat(l, l)), 2^37 - 1 each:", run("SELECT len(list_concat(l, l)) FROM t", 2**37 - 1)
)
