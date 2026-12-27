"""Seconds of a small batch over a resumed node of N rows, with and without a cap that fell."""
import statistics, sys, tempfile, time
import pyarrow as pa
import sverify as sv
from sverify.io import DeltaSink, from_query
N = int(sys.argv[1])
for cap in (False, True):
    held = [pa.table({"k": pa.array(range(N), pa.int64())})]
    def q(since):
        t = pa.concat_tables(held)
        return t if since is None else t.filter(pa.compute.greater(t["k"], since))
    C = sv.max_rows(10 * N)
    @sv.transform(requires={"events": [C]}, ensures=[C] if cap else [])
    def node(events):
        return events.select("k")
    out = tempfile.mkdtemp()
    def job():
        return node(from_query(q, cursor_on="k", name="events", schema=held[0].schema)).write(DeltaSink(out + "/o"))
    job().refresh()
    t = time.perf_counter(); j = job(); r = j.refresh(); start = time.perf_counter() - t
    ts = []
    for i in range(7):
        held.append(pa.table({"k": pa.array(range(N + 10 * i, N + 10 * i + 10), pa.int64())}))
        t = time.perf_counter(); j.refresh(); ts.append(time.perf_counter() - t)
    print(N, "cap" if cap else "none", "resume %.2f s" % start, "batch median %.3f s" % statistics.median(ts), "checked" if "checked on the rows" in str(r.nodes[0].started) else "", flush=True)
