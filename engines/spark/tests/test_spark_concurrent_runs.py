"""Threads that run a plan on the one Spark session each read their own table:
the views they register under the same name are not swapped between a thread's
registration and its analysis (#4499)."""

import threading

import ibis
import pyarrow as pa

from sverify.ibis_substrait import to_substrait_json
from sverify_spark import engine as E


def test_threads_over_the_same_view_name_read_their_own_rows() -> None:
    t = ibis.table({"x": "int64"}, name="t")
    plan = to_substrait_json(t.select(y=t.x))
    wrong: list[tuple[int, list]] = []

    def work(v: int) -> None:
        table = pa.table({"x": pa.array([v], pa.int64())})
        for _ in range(30):
            got = E.run(plan, {"t": table}).column(0).to_pylist()
            if got != [v]:
                wrong.append((v, got))

    threads = [threading.Thread(target=work, args=(v,)) for v in (1, 2)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert wrong == []
