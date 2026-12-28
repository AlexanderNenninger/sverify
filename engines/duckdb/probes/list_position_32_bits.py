"""`list_position` past element 2^31 - 1 on DuckDB (#6245): a negative number, without an error.

Run: python list_position_32_bits.py    (about 2.5 GB)

The list is of booleans, all false but its last, 2^31 + 8 of them. DuckDB finds the element and
casts its position to a 32-bit integer without a check (`ListSearchSimpleOp`).
"""

import duckdb
import numpy as np
import pyarrow as pa

N = 2**31 + 8
bits = np.zeros(N // 8, np.uint8)
bits[-1] = 0x80
values = pa.Array.from_buffers(pa.bool_(), N, [None, pa.py_buffer(bits)])
table = pa.table({"l": pa.LargeListArray.from_arrays(pa.array([0, N], pa.int64()), values)})

con = duckdb.connect()
con.register("t", table)
print("DuckDB", duckdb.__version__)
for call in (
    "len(l)",
    "list_position(l, true)",
    "CASE WHEN len(l) > 2147483647 THEN error('too long') ELSE list_position(l, true) END",
):
    try:
        print(call, "=", con.sql(f"SELECT {call} FROM t").fetchall()[0][0], flush=True)
    except duckdb.Error as e:
        print(call, "=", type(e).__name__, str(e).splitlines()[0], flush=True)
