"""The most elements a Polars list holds in the default runtime (#5484): fewer than 2^32 - 1.

Run: python list_lengths.py

Polars counts a list's elements where they become a column of their own
(`ChunkedArray::compute_len`), which an import from Arrow and the expressions below do. A list of
nulls takes no space.
"""

import polars as pl
import pyarrow as pa


def one_list(n: int) -> pl.DataFrame:
    """One row: a list of `n` nulls."""
    lists = pa.LargeListArray.from_arrays(pa.array([0, n], pa.int64()), pa.nulls(n))
    return pl.from_arrow(pa.table({"l": lists}))


def show(name: str, f) -> None:
    try:
        print(name, f().rows())
    except BaseException as e:  # a PanicException is no Exception
        print(name, f"{type(e).__name__}: {str(e).splitlines()[0]}")


print("Polars", pl.__version__, pl.get_index_type())
half = one_list(2**31 + 3)
show("list.len(), 2^32 - 2 elements:", lambda: one_list(2**32 - 2).select(pl.col("l").list.len()))
show("import, 2^32 + 5 elements:", lambda: one_list(2**32 + 5))
for engine in ("in-memory", "streaming"):
    for name, e in {
        "concat_list": pl.concat_list("l", "l").list.len(),
        "explode, implode": pl.concat([pl.col("l"), pl.col("l")]).explode().implode().list.len(),
    }.items():
        show(f"{engine}, {name}:", lambda e=e, g=engine: half.lazy().select(e).collect(engine=g))
    two = pl.concat([half, half], rechunk=False).lazy().with_columns(k=1)
    grouped = two.group_by("k").agg(x=pl.col("l").explode()).select(pl.col("x").list.len())
    show(f"{engine}, group_by:", lambda q=grouped, g=engine: q.collect(engine=g))
