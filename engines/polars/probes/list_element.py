"""An element of a list on Polars, read by `list.get(k)` and by `list.slice(k, 1).list.get(0)`
(#6251).

    python list_element.py          # small lists: the two agree at every index
    python list_element.py --large  # one chunk of more than 2^32 elements (3 GB)

`list.get` counts the elements before a row in 32 bits (`sublist_get_indexes`), so in one
chunk of more than 2^32 elements it gives another row's element; the slice gives the row's
own. `--large` builds the chunk with `rechunk`; as two chunks both are right."""

import sys

import polars as pl
import pyarrow as pa

ENGINES = ("in-memory", "streaming")
LISTS = [[1, 2, 3], [None], [], None, [None, 5], [1, None, 3, 4], [7]]
INDICES = [0, 1, 2, 3, 4, 5, -1, -2, -3, -4, -5, 2**31, 2**32 - 1, 2**32, 2**32 + 1,
           -(2**32), -(2**32) - 1, 2**62, -(2**62), 2**63 - 1, -(2**63)]  # fmt: skip
WIDTH = 65_536


def both(k: int) -> list[pl.Expr]:
    lists = pl.col("l").list
    return [
        lists.get(k, null_on_oob=True).alias("get"),
        lists.slice(k, 1).list.get(0, null_on_oob=True).alias("slice"),
    ]


def small() -> None:
    ints = pl.DataFrame({"l": LISTS}, schema={"l": pl.List(pl.Int64)})
    frames = [
        ints,
        ints.select(pl.col("l").cast(pl.List(pl.String))),
        ints.select(pl.col("l").list.eval(pl.struct(a=pl.element()))),
        ints.slice(1, 5),
        ints.select(l=pl.when(pl.int_range(pl.len()) % 2 == 0).then("l")),
        ints.head(0),
    ]
    n = differ = 0
    for df in frames:
        for k in INDICES:
            for engine in ENGINES:
                got = df.lazy().select(both(k)).collect(engine=engine)
                n += 1
                differ += got["get"].to_list() != got["slice"].to_list()
    print(f"small lists: {n} comparisons, {differ} differ")


def chunk(rows: int, hot: list[int]) -> pa.Table:
    """`rows` lists of `WIDTH` booleans, false but for the first of the rows `hot`."""
    bits = bytearray(rows * WIDTH // 8)
    for r in hot:
        bits[r * WIDTH // 8] = 1
    values = pa.Array.from_buffers(pa.bool_(), rows * WIDTH, [None, pa.py_buffer(bits)])
    offsets = pa.array(range(0, rows * WIDTH + 1, WIDTH), pa.int64())
    return pa.table({"l": pa.LargeListArray.from_arrays(offsets, values)})


def large() -> None:
    half = WIDTH // 2 + 2  # the last four rows start at element 2^32 or past it
    hot = [half - 4, half - 3, half - 2, half - 1]
    df = pl.from_arrow(pa.concat_tables([chunk(half, []), chunk(half, hot)]), rechunk=False)
    want = [r >= WIDTH for r in range(2 * half)]
    for name, frame in (("two chunks", df), ("one chunk", df.rechunk())):
        for engine in ENGINES:
            for e in both(0):
                got = frame.lazy().select(v=e).collect(engine=engine)["v"].to_list()
                wrong = sum(a is not b for a, b in zip(got, want, strict=True))
                print(f"{name}, {engine}, {e.meta.output_name()}: {wrong} rows wrong", flush=True)
            got = frame.lazy().select(pl.col("l").list.any()).collect(engine=engine)["l"].to_list()
            wrong = sum(a is not b for a, b in zip(got, want, strict=True))
            print(f"{name}, {engine}, list.any: {wrong} rows wrong", flush=True)


if __name__ == "__main__":
    print("polars", pl.__version__)
    large() if "--large" in sys.argv else small()
