"""The incremental store's 1.0 gate, measured: every row of ruling 422 on
DuckDB, Polars and Spark, on one commit, and a table of the results (#3821).

    python scripts/bench/store_gate.py [--engines duckdb,polars,spark]
        [--only A,B,K] [--json FILE] [--from FILE]

Run it on homelab with every slot held, against CI's `substrait-check` for
the commit. Each case runs in a process of its own.

* Protocol A, `bench_store_bar.py` as it is: four inserts of N/4 rows, each
  followed by a refresh, at 1M and 4M rows, with a static and a Delta
  source, for every pipeline there; and `aggregate` and `distinct_n` with a
  `DeltaSink` attached, from a Delta source.
* Protocol B, `sverify_dev.input_held`: load N rows, refresh, change 1,000
  rows, refresh again. The direct source inserts and deletes, the append
  source inserts. N is 4M and 8M on DuckDB and Polars, 1M and 4M on Spark.
* K, the correctness tests of the measured paths, on the three engines.

The rows of the table:

* S: the state's rows over the rows read, at 4M at most the figure at 1M,
  for `aggregate`, `windowed`, `distinct` and `join_aggregate` (`join`
  keeps its output and is reported with no bar).
* D: the driver's growth at 4M at most 1.25 times the growth at 1M: as
  measured with a Delta source, less the sources' own tables with a static
  one. Every pipeline is a row, the `DeltaSink` runs and the pipelines
  whose distinct cardinality grows with N (`distinct_n`, `aggregate_n`)
  included.
* C: the peak a 1,000-row change adds, at the larger N at most 1.25 times
  the figure at the smaller.
* K: the tests' outcome per engine.
* T: the refresh's seconds, with no bar.

A row within 5 % of its bar is run once more, and both figures are
printed. `--json FILE` keeps every case's figures; `--from FILE` prints the
table from such a file without running anything.
"""

from __future__ import annotations

import importlib
import json
import multiprocessing as mp
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

#: `bench_store_bar.py`, beside this script: Python puts a script's directory
#: on `sys.path`.
bar = importlib.import_module("bench_store_bar")

ENGINES = ("duckdb", "polars", "spark")
#: Protocol A's sizes, and protocol B's per engine (ruling 422, C).
SIZES_A = (1_000_000, 4_000_000)
SIZES_B = {"duckdb": (4_000_000, 8_000_000), "polars": (4_000_000, 8_000_000)}
SIZES_B_SPARK = (1_000_000, 4_000_000)
#: The size bar's pipelines; `join` keeps its output and has no bar.
S_PIPELINES = ("aggregate", "windowed", "distinct", "join_aggregate")
SINK_PIPELINES = ("aggregate", "distinct_n")
#: Protocol B's changes: (source kind, delete).
CHANGES = (("direct", False), ("direct", True), ("append", False))
GROWTH = 1.25
MARGIN = 0.05
#: The tests of the measured paths (ruling 422, K), each run on every engine
#: its parameters name.
K_TESTS = {
    "a failed refresh leaves the input and state (P4)": [
        "tests/test_direct_source.py::test_a_refresh_that_fails_after_the_input_changed_leaves_it_as_it_was",
        "tests/test_direct_source.py::test_a_delete_of_a_missing_row_is_refused_and_changes_nothing",
    ],
    "a fresh and a resumed build agree (G3)": [
        "tests/test_exact_sum.py::test_a_fresh_and_a_resumed_build_agree",
    ],
    "a resumed job and one that never stopped agree": [
        "tests/test_exact_sum.py::test_a_job_resumed_from_a_delta_sink_stays_exact",
    ],
    "the direct source's assertions (P5)": ["tests/test_direct_source.py"],
}


def protocol_a(engines: list[str]) -> list[dict]:
    cases = [
        (name, engine, n, source, False)
        for source in ("static", "delta")
        for name in bar.PIPELINES
        for n in SIZES_A
        for engine in engines
    ]
    cases += [
        (name, engine, n, "delta", True)
        for name in SINK_PIPELINES
        for n in SIZES_A
        for engine in engines
    ]
    return [_logged(bar.measure(*c)) for c in cases]


def _held(engine: str, kind: str, n: int, delete: bool, out: mp.Queue) -> None:
    from sverify_dev import input_held

    out.put(input_held.main(engine, kind, n, delete=delete))


def change(engine: str, kind: str, n: int, delete: bool) -> dict:
    """One protocol B case in a process of its own."""
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    p = ctx.Process(target=_held, args=(engine, kind, n, delete, q))
    saved = os.environ.get("SVERIFY_MEMORY_LIMIT")
    if engine == "spark":
        os.environ["SVERIFY_MEMORY_LIMIT"] = bar.spark_heap()
    try:
        p.start()
    finally:
        if saved is None:
            os.environ.pop("SVERIFY_MEMORY_LIMIT", None)
        else:
            os.environ["SVERIFY_MEMORY_LIMIT"] = saved
    p.join(3600)
    rec = {"protocol": "B", "engine": engine, "kind": kind, "rows": n}
    rec["change"] = "delete" if delete else "insert"
    if p.is_alive():
        p.kill()
        p.join()
        return rec | {"failed": "over an hour"}
    if p.exitcode != 0:
        return rec | {"failed": f"failed (exit {p.exitcode})"}
    return q.get()


def protocol_b(engines: list[str]) -> list[dict]:
    return [
        _logged(change(engine, kind, n, delete))
        for engine in engines
        for kind, delete in CHANGES
        for n in SIZES_B.get(engine, SIZES_B_SPARK)
    ]


def tests(engines: list[str]) -> list[dict]:
    """K: each group of tests on each engine, by its `engine` parameter. An
    expected failure counts as a failure: the gate passes only on a fix."""
    out = []
    for name, ids in K_TESTS.items():
        for engine in engines:
            r = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--runxfail"]
                + ["-k", engine, *ids],
                cwd=Path(__file__).resolve().parents[2],
                capture_output=True,
                text=True,
            )
            last = (r.stdout.strip().splitlines() or ["no output"])[-1]
            rec = {"protocol": "K", "test": name, "engine": engine, "rc": r.returncode}
            out.append(_logged(rec | {"summary": last}))
    return out


def _logged(rec: dict) -> dict:
    print(json.dumps(rec), flush=True)
    return rec


def growth(rec: dict) -> int | None:
    """D's figure: the driver's growth, less the sources' own tables."""
    if "failed" in rec or rec["growth"] is None:
        return None
    return rec["growth"] - rec["tables"]


def verdict(small: float | None, big: float | None, bar_: float) -> tuple[str, bool]:
    """Whether `big` is within `bar_` times `small`, and whether it is
    within `MARGIN` of that bar."""
    if small is None or big is None:
        return "no figure", False
    limit = bar_ * small
    ok = big <= limit
    near = abs(big - limit) <= MARGIN * abs(limit)
    return ("pass" if ok else "FAIL"), near


def _pairs(recs: list[dict], key: Callable[[dict], tuple]) -> dict[tuple, list[dict]]:
    by: dict[tuple, list[dict]] = {}
    for r in recs:
        by.setdefault(key(r), []).append(r)
    # A key measured at one size only (a run stopped short) has no row.
    return {k: sorted(v, key=lambda r: r["rows"]) for k, v in by.items() if len(v) >= 2}


def mb(v: float | None) -> str:
    return "n/a" if v is None else f"{v / 2**20:,.0f}"


def line(row: str, case: str, engine: str, small: dict, big: dict, *cells: str) -> str:
    """A row of the table: the case at its two sizes, then `cells`."""
    sizes = [f"{small['rows']:,}", f"{big['rows']:,}"]
    return "| " + " | ".join([row, case, engine, *sizes, *cells]) + " |"


def table(recs: list[dict]) -> tuple[list[str], list[tuple]]:
    """The gate's rows, and the cases of the rows within 5 % of their bar."""
    lines = ["| row | case | engine | small N | big N | small | big | bar | result |"]
    lines.append("|---|---|---|---|---|---|---|---|---|")
    near: list[tuple] = []
    a = [r for r in recs if r["protocol"] == "A"]
    by = _pairs(a, lambda r: (r["pipeline"], r["engine"], r["source"], r["sink"]))
    for (name, engine, source, sink), (small, big, *_) in by.items():
        case = f"{name}, {source}" + (", DeltaSink" if sink else "")
        if "failed" in small or "failed" in big:
            why = str(small.get("failed") or big.get("failed"))
            lines.append(line("S, D", case, engine, small, big, "", "", "", why))
            continue
        if not sink and (name in S_PIPELINES or name == "join"):
            s, b = small["state_rows"] / small["rows"], big["state_rows"] / big["rows"]
            bar_, result = ("none", "reported") if name == "join" else ("≤ 1×", verdict(s, b, 1)[0])
            lines.append(line("S", case, engine, small, big, f"{s:.5f}", f"{b:.5f}", bar_, result))
        gs, gb = growth(small), growth(big)
        result, close = verdict(gs, gb, GROWTH)
        if close:
            near.append(("A", name, engine, source, sink))
        cells = (f"{mb(gs)} MB", f"{mb(gb)} MB", f"≤ {GROWTH}×", result)
        lines.append(line("D", case, engine, small, big, *cells))
        secs = (f"{sum(small['seconds']):.1f} s", f"{sum(big['seconds']):.1f} s")
        lines.append(line("T", case, engine, small, big, *secs, "none", "reported"))
    b_recs = [r for r in recs if r["protocol"] == "B"]
    pairs = _pairs(b_recs, lambda r: (r["engine"], r["kind"], r["change"]))
    for (engine, kind, what), (small, big, *_) in pairs.items():
        case = f"{kind}, {what}"
        if "failed" in small or "failed" in big:
            why = str(small.get("failed") or big.get("failed"))
            lines.append(line("C", case, engine, small, big, "", "", "", why))
            continue
        s, b = small["added_by_change_mb"], big["added_by_change_mb"]
        result, close = verdict(s, b, GROWTH)
        if close:
            near.append(("B", engine, kind, what))
        cells = (f"{s:,.0f} MB", f"{b:,.0f} MB", f"≤ {GROWTH}×", result)
        lines.append(line("C", case, engine, small, big, *cells))
        secs = (f"{small['change_refresh_s']:.2f} s", f"{big['change_refresh_s']:.2f} s")
        lines.append(line("T", case, engine, small, big, *secs, "none", "reported"))
    for r in recs:
        if r["protocol"] == "K":
            result = ("pass" if r["rc"] == 0 else "FAIL") + f": {r['summary']}"
            lines.append(f"| K | {r['test']} | {r['engine']} | | | | | all pass | {result} |")
    return lines, near


def rerun(near: list[tuple]) -> list[dict]:
    """The cases of the rows within 5 % of their bar, once more."""
    out = []
    for key in near:
        if key[0] == "A":
            _, name, engine, source, sink = key
            out += [_logged(bar.measure(name, engine, n, source, sink)) for n in SIZES_A]
        else:
            _, engine, kind, what = key
            sizes = SIZES_B.get(engine, SIZES_B_SPARK)
            out += [_logged(change(engine, kind, n, what == "delete")) for n in sizes]
    return out


def main(argv: list[str]) -> None:
    argv, engines = bar.option(argv, "--engines")
    argv, only = bar.option(argv, "--only")
    argv, out = bar.option(argv, "--json")
    argv, given = bar.option(argv, "--from")
    engine_list = str(engines or ",".join(ENGINES)).split(",")
    parts = str(only or "A,B,K").split(",")
    if given:
        recs = [json.loads(line) for line in Path(given).read_text(encoding="utf-8").splitlines()]
    else:
        recs = []
        if "A" in parts:
            recs += protocol_a(engine_list)
        if "B" in parts:
            recs += protocol_b(engine_list)
        if "K" in parts:
            recs += tests(engine_list)
    lines, near = table(recs)
    again = rerun(near) if near and not given else []
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.writelines(json.dumps(r) + "\n" for r in recs + again)
    print("\n".join(lines))
    if again:
        print("\nOnce more, the rows within 5 % of their bar:\n")
        print("\n".join(table(again)[0][2:]))


if __name__ == "__main__":
    main(sys.argv[1:])
