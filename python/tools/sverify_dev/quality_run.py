"""Run one version of sverify over a set of `quality_corpus`, on one engine.

It calls only what every version since 0.11.0 has: `verify`, `Report.run` and
`Report.to_sql`. Each query runs in a worker that is stopped after `LIMIT` seconds. A query's
outcome is one of

- `refused`: sverify gives no report, or no plan for the engine; `why` says so;
- `unproved`: a report whose verdict isn't proved, which `run` refuses by default;
- `right`: proved, and every answer is DuckDB's;
- `wrong`: proved, and an answer isn't DuckDB's: `how` says whether the rows, their last
  digits, the order, the names or the types;
- `stops`: proved, and a run raises where DuckDB answers;
- `breaks`: `verify` raises something that is no refusal;
- `slow`: no end within `LIMIT` seconds.

`wrong` is what the query gives and not yet a fault of sverify: a difference that a
ruling accepts counts here too, until `quality_report` sorts it out.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import multiprocessing as mp
import time
import warnings
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sverify_dev import quality_corpus as corpus
from sverify_dev import sql_fuzz as fuzz

LIMIT = 60.0
#: From here a `verify` or a run is reported as slow beside its outcome.
LONG = 5.0


def near(a: str, b: str) -> bool:
    """Two values as text: the same, or numbers that differ from the tenth digit on."""
    if a == b:
        return True
    try:
        return math.isclose(float(a), float(b), rel_tol=1e-9)
    except ValueError:
        return False


def compare(want: fuzz.Result, got: fuzz.Result, ordered: bool) -> str | None:
    kind = fuzz.differs(want, got, ordered)
    if kind == "wrong rows" and len(want[1]) == len(got[1]):
        pairs = zip(sorted(want[1]), sorted(got[1]), strict=True)
        if all(len(a) == len(b) and all(map(near, a, b)) for a, b in pairs):
            return "last digits"
    return kind and kind.removeprefix("wrong ")


class Runner:
    """One version on one engine, over one half's data."""

    def __init__(self, half: str, engine: str) -> None:
        import sverify as sv

        self.sv, self.half, self.engine = sv, half, engine
        h = corpus.HALVES[half]
        self.known = {"tables": h["schemas"], "requires": h["requires"]}
        self.duckdb = [corpus.connect(half, d, 0) for d in range(len(h["data"]))]
        self.cons = []
        for con in self.duckdb:
            # Spark runs over the tables of a DuckDB connection, in sverify's own session.
            to = sv.connect("duckdb" if engine == "spark" else engine)
            for name in h["schemas"]:
                to.put(name, con.execute(f"SELECT * FROM {name}").to_arrow_table())
            self.cons.append(to)

    def outcome(self, q: dict[str, Any]) -> dict[str, Any]:
        began = time.monotonic()
        try:
            how = {"semantics": q["semantics"]} if q["semantics"] else {}
            report = self.sv.verify(
                q["sql"], on_inferred="off", counterexamples=0, **self.known, **how
            )
            took = {"verify": round(time.monotonic() - began, 3)}
            if report.verdict is not self.sv.Verdict.PROVED:
                errors = [str(e).split(":")[0] for e in getattr(report, "errors", [])]
                return {"is": "unproved", "why": errors[0] if errors else "", **took}
            sql = report.to_sql("duckdb") if self.engine == "duckdb" else None
        except Exception as e:
            return self.raised(e, "breaks")
        began, found = time.monotonic(), []
        for d, want in enumerate(q["want"]):
            ways = {"run": lambda d=d: report.run(self.cons[d], self.engine)}
            if sql is not None:
                ways["to_sql"] = lambda d=d: self.duckdb[d].execute(sql).to_arrow_table()
            for way, run in ways.items():
                try:
                    tab = run()
                except Exception as e:
                    if (r := self.raised(e, "stops"))["is"] == "refused":
                        return {**r, **took}
                    found.append({**r, "way": way, "data": d})
                    continue
                got = corpus.digest(tab)
                keys = ("cols", "rows", *["order"] * q["ordered"])
                if (
                    all(got[k] == json.loads(json.dumps(want[k])) for k in keys[1:])
                    and [list(c) for c in got["cols"]] == want["cols"]
                ):
                    continue
                truth = fuzz.result(self.duckdb[d].execute(q["sql"]).to_arrow_table())
                if kind := compare(truth, fuzz.result(tab), q["ordered"]):
                    detail = f"DuckDB {fuzz.short(truth)}, sverify {fuzz.short(fuzz.result(tab))}"
                    found.append(
                        {"is": "wrong", "how": kind, "way": way, "data": d, "detail": detail[:1500]}
                    )
        took["run"] = round(time.monotonic() - began, 3)
        # Wrong before stops, and rows before the rest: the worst of a query's answers.
        worst = ["rows", "last digits", "order", "names", "types", None]
        found.sort(key=lambda f: (f["is"] != "wrong", worst.index(f.get("how"))))
        return {**(found[0] if found else {"is": "right"}), "times": len(found), **took}

    def raised(self, e: Exception, kind: str) -> dict[str, Any]:
        name = type(e).__name__
        if name in fuzz.REFUSALS:
            return {"is": "refused", "why": str(getattr(e, "construct", None) or name)[:120]}
        return {"is": kind, "why": f"{name}: {str(e)[:400]}"}


def work(half: str, engine: str, pipe: Any) -> None:
    warnings.simplefilter("ignore")
    runner = Runner(half, engine)
    pipe.send("ready")
    while (q := pipe.recv()) is not None:
        pipe.send(runner.outcome(q))


class Worker:
    """A process that is replaced when a query takes too long or kills it."""

    def __init__(self, half: str, engine: str) -> None:
        self.args = (half, engine)
        self.process: Any = None

    def start(self) -> None:
        self.pipe, end = mp.get_context("spawn").Pipe()
        self.process = mp.get_context("spawn").Process(target=work, args=(*self.args, end))
        self.process.start()
        end.close()
        assert self.pipe.recv() == "ready"

    def outcome(self, q: dict[str, Any]) -> dict[str, Any]:
        if self.process is None:
            self.start()
        self.pipe.send(q)
        try:
            if self.pipe.poll(LIMIT):
                return self.pipe.recv()
            out = {"is": "slow"}
        except EOFError:
            out = {"is": "breaks", "why": "the process ended"}
        self.stop()
        return out

    def stop(self) -> None:
        if self.process is not None:
            self.process.kill()
            self.process.join()
            self.process = None


def read(path: Path) -> list[dict[str, Any]]:
    with gzip.open(path, "rt") as f:
        return [json.loads(line) for line in f]


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("corpus", type=Path)
    parser.add_argument("out", type=Path, help="the file to write, *.jsonl.gz")
    parser.add_argument("--engine", required=True, choices=("duckdb", "polars", "spark"))
    parser.add_argument("--version", required=True, help="stops if another one is installed")
    parser.add_argument("--first", type=int, help="only so many queries")
    args = parser.parse_args(argv)
    from importlib.metadata import version

    if version("sverify") != args.version:
        raise SystemExit(f"sverify {version('sverify')} is installed, not {args.version}")
    head, *queries = read(args.corpus)
    worker, counts, began = Worker(head["half"], args.engine), Counter(), time.monotonic()
    with gzip.open(args.out, "wt") as f:
        f.write(json.dumps({**head, "version": args.version, "engine": args.engine}) + "\n")
        for q in queries[: args.first]:
            out = worker.outcome(q)
            counts[out["is"]] += 1
            f.write(json.dumps({"id": q["id"], **out}) + "\n")
    if worker.process is not None:
        worker.pipe.send(None)
        worker.process.join()
    took = f"{time.monotonic() - began:.0f} s"
    print(args.version, args.engine, head["half"], dict(counts), took)


if __name__ == "__main__":
    main()
