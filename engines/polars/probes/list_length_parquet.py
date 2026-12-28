"""How long a list that Polars reads from a Parquet file may be (#6245).

Run: python list_length_parquet.py    (about 1.2 GB, a small file)

The file has one row: a list of NULL booleans. Its levels are runs, so the file is small, and
pages of 2^22 values keep the reader's memory low. The file is written here byte by byte
(Thrift's compact protocol), since a writer would build the list first.
"""

import struct
import tempfile
from pathlib import Path

import polars as pl

I32, I64, BINARY, LIST, STRUCT = 5, 6, 8, 9, 12
PAGE = 2**22


def varint(n: int) -> bytes:
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    return bytes([*out, n])


def number(n: int) -> bytes:
    return varint(n << 1)  # zigzag of a number that isn't negative


def record(*fields: tuple[int, int, int | bytes]) -> bytes:
    out, last = b"", 0
    for i, kind, value in fields:
        out += bytes([i - last << 4 | kind])
        out += value if isinstance(value, bytes) else number(value)
        last = i
    return out + b"\0"


def text(s: str) -> bytes:
    return varint(len(s)) + s.encode()


def items(kind: int, values: list[bytes]) -> bytes:
    return bytes([len(values) << 4 | kind]) + b"".join(values)


def levels(*runs: tuple[int, int]) -> bytes:
    body = b"".join(varint(count << 1) + bytes([level]) for count, level in runs if count)
    return struct.pack("<I", len(body)) + body


def pages(n: int) -> bytes:
    out, left = b"", n
    while left:
        m = min(PAGE, left)
        # The first value starts the row, and each is a NULL element of the list.
        repetition = levels((1, 0), (m - 1, 1)) if left == n else levels((m, 1))
        body = repetition + levels((m, 2))
        data = record((1, I32, m), (2, I32, 0), (3, I32, 3), (4, I32, 3))
        out += record((1, I32, 0), (2, I32, len(body)), (3, I32, len(body)), (5, STRUCT, data))
        out += body
        left -= m
    return out


def write(path: Path, n: int) -> None:
    data = pages(n)
    schema = [
        record((4, BINARY, text("schema")), (5, I32, 1)),
        record(
            (3, I32, 1), (4, BINARY, text("l")), (5, I32, 1), (6, I32, 3),
            (10, STRUCT, record((3, STRUCT, record()))),
        ),
        record((3, I32, 2), (4, BINARY, text("list")), (5, I32, 1)),
        record((1, I32, 0), (3, I32, 1), (4, BINARY, text("element"))),
    ]  # fmt: skip
    column = record(
        (1, I32, 0), (2, LIST, items(I32, [number(0), number(3)])),
        (3, LIST, items(BINARY, [text("l"), text("list"), text("element")])), (4, I32, 0),
        (5, I64, n), (6, I64, len(data)), (7, I64, len(data)), (9, I64, 4),
    )  # fmt: skip
    group = record(
        (1, LIST, items(STRUCT, [record((2, I64, 4), (3, STRUCT, column))])),
        (2, I64, len(data)),
        (3, I64, 1),
    )
    footer = record(
        (1, I32, 1),
        (2, LIST, items(STRUCT, schema)),
        (3, I64, 1),
        (4, LIST, items(STRUCT, [group])),
    )
    path.write_bytes(b"PAR1" + data + footer + struct.pack("<I", len(footer)) + b"PAR1")


if __name__ == "__main__":
    print("polars", pl.__version__, pl.get_index_type())
    with tempfile.TemporaryDirectory() as folder:
        for n in (10, 2**32 - 2, 2**32 + 5):
            path = Path(folder) / f"{n}.parquet"
            write(path, n)
            for engine in ("in-memory", "streaming"):
                lengths = pl.scan_parquet(path).select(pl.col("l").list.len())
                try:
                    print(n, engine, lengths.collect(engine=engine).item(), flush=True)
                except BaseException as e:  # a Rust panic
                    print(n, engine, type(e).__name__, str(e).splitlines()[0][:160], flush=True)
