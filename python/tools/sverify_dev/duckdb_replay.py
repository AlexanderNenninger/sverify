"""The DuckDB replay in CI (#242): the lift checked against DuckDB, at a bounded cost.

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

The DuckDB replay runs DuckDB's SQL natively and compares it with `Rel.eval` on the
plan the lift (`sverify.sql_lift`) writes for it. Two sources of queries:

* **The benchmarks** (`sverify_dev.lift`): the 54 queries of #229, each
  compared with the stage it reached when `benchmarks.json` was written.
* **The sqllogictest replay** (`sverify_dev.slt`): a fixed sample of the test
  files whose ledger (`engines/duckdb/replay/<area>.json`) has a query that
  agrees or disagrees, replayed and compared query by query with the ledger.

A query that agreed and no longer does fails the check, and so does a new
disagreement: a query the ledger has refused (or does not have) that is now
lifted and disagrees. Changes for the better are printed and do not fail: the
ledgers are refreshed by the full replay (`python -m sverify_dev.slt`), and
the benchmarks' baseline with `--write`.
The ledgers are recorded in UTC, so every replay pins the zone to UTC
(`replay_ledger.pin_utc`), whatever the machine's.

It replays every file the ledgers decided a query of (about 1,000 of DuckDB's
4,800; `--files n` takes the `n` whose names hash lowest), with tables
condensed past `slt.MAX_ROWS` rows, so CI's cost stays bounded.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from sverify_dev import replay_ledger, slt
from sverify_dev.generated import write_or_check

#: The benchmark queries' stages (`lift.STAGES`) when last written.
BENCHMARKS = slt.REPLAY_DIR / "benchmarks.json"

ENGINE_REFUSED = replay_ledger.ENGINE_REFUSED

#: The classes of a replayed query that the eval check decided.
DECIDED = ("agree", ENGINE_REFUSED, "disagree")


def _key(r: Mapping) -> tuple[str, int, str]:
    """A query's identity: its file, line and SQL as the ledgers clip it (120
    characters; a fresh result keeps 1,000, a disagreement's stored one 300)."""
    return r["file"], r["line"], slt._clip(r["sql"], 120)


#: A query the checker did not finish in `slt.CHECK_TIMEOUT` seconds. How long a
#: slow query takes depends on the runner's load, so the gate never counts it as a
#: lost agreement: it is skipped now and may have agreed a run ago.
TIMED_OUT = "skipped (checker timeout)"


def _state(r: Mapping) -> str:
    """The class the gate compares: `cls`, but an agreement without DuckDB's run
    apart, and a query the checker timed out on apart too."""
    if r["cls"] == "skipped" and str(r.get("reason", "")).startswith("harness: the checker took"):
        return TIMED_OUT
    refused = str(r.get("engine", "")).startswith("refused:")
    return ENGINE_REFUSED if r["cls"] == "agree" and refused else r["cls"]


def skipped_files(out: Path = slt.REPLAY_DIR) -> dict[str, str]:
    """The files the ledgers' replay skipped as a whole, with the reason."""
    found: dict[str, str] = {}
    for p in sorted(out.glob("*.json")):
        if p.name == "probes.json" or p.name.startswith("fuzz__"):
            continue
        found.update(json.loads(p.read_text()).get("skipped_files", {}))
    return found


def newly_skipped(skips: Mapping[str, str], before: Mapping[str, str]) -> list[str]:
    """The files skipped as a whole this run (`skips`, with the reason) that
    the ledgers compared (not in `before`): a skip there could hide a
    regression, so the gate fails on it (#407). A file stopped at `slt.FILE_TIMEOUT`
    is not one: how long it takes depends on the runner's load (`timed_out`)."""
    return [
        f"{f}: compared -> skipped ({why[:150]})"
        for f, why in sorted(skips.items())
        if f not in before and not why.startswith(FILE_TIMED_OUT)
    ]


#: How the replay words a file it stopped at `slt.FILE_TIMEOUT`.
FILE_TIMED_OUT = "timeout:"


def timed_out(
    skips: Mapping[str, str], before: Mapping[Any, str], now: Mapping[Any, str]
) -> list[str]:
    """What the gate tolerated as a timeout, to print as warnings: the files stopped at
    `slt.FILE_TIMEOUT` and the queries the checker did not finish, that the ledgers
    compared. A slower checker must not hide lost agreements as timeouts, so they show."""
    files = [
        f"{f}: {why[:150]}" for f, why in sorted(skips.items()) if why.startswith(FILE_TIMED_OUT)
    ]
    queries = [
        f"{q[0]}:{q[1]}: {before[q]} -> timed out"
        for q in sorted(before, key=str)
        if now.get(q) == TIMED_OUT and before[q] != TIMED_OUT
    ]
    return files + queries


def ledger(out: Path = slt.REPLAY_DIR) -> dict[tuple[str, int, str], str]:
    """Each replayed query's class, by file, line and SQL, from the ledgers."""
    found: dict[tuple[str, int, str], str] = {}
    for p in sorted(out.glob("*.json")):
        # Not the replay's: the probes (#310) and the fuzzer's findings.
        if p.name == "probes.json" or p.name.startswith("fuzz__"):
            continue
        for r in json.loads(p.read_text()).get("results", []):
            found[_key(r)] = _state(r)
    return found


def sample(known: Mapping[tuple[str, int, str], str], n: int) -> list[str]:
    """The test files with a decided query, or the `n` whose names hash
    lowest (all for `n` = 0)."""
    files = sorted({f for (f, _, _), cls in known.items() if cls in DECIDED})
    files = sorted(files, key=lambda f: hashlib.sha256(f.encode()).hexdigest())
    return files[:n] if n else files


def compare(before: Mapping[Any, str], after: Mapping[Any, str]) -> tuple[list[str], list[str]]:
    """Regressions and improvements from `before` to `after` (classes or
    stages by query): the gate's rule (`replay_ledger.fails`), and a benchmark
    that now fails in `eval`. A query of `before` that `after` lacks is `GONE`."""
    worse, better = [], []
    for q in sorted(before.keys() | after.keys(), key=str):
        b, a = before.get(q), after.get(q, replay_ledger.GONE)
        if a in (b, TIMED_OUT):
            continue
        name = q if isinstance(q, str) else f"{q[0]}:{q[1]}"
        if replay_ledger.fails(b, a) or a == "eval":
            worse.append(f"{name}: {b} -> {a}")
        elif replay_ledger.gained(b, a):
            better.append(f"{name}: {b} -> {a}")
    return worse, better


def check_benchmarks(write: bool) -> tuple[list[str], list[str]]:
    """The eval and round-trip checks on the benchmarks against `benchmarks.json`."""
    from sverify_dev import lift

    stages = {q: c.stage for q, c in lift.score().items()}
    agree = sum(s == "agree" for s in stages.values())
    print(f"benchmarks: {agree} of {len(stages)} agree")
    if write:
        BENCHMARKS.parent.mkdir(parents=True, exist_ok=True)
        write_or_check(BENCHMARKS, stages, indent=1, sort_keys=True)
        return [], []
    before = json.loads(BENCHMARKS.read_text()) if BENCHMARKS.exists() else {}
    return compare(before, stages)


#: Test files the gate leaves out, with why; the full replay keeps them.
EXCLUDED: dict[str, str] = {
    "storage/compression/rle/rle_select_force_fetch_row.test": (
        "with debug_force_fetch_row on, mirroring its 100,000-row table to condense "
        "the query takes 13-17 s against the replay's 10 s DuckDB timeout: it agrees "
        "on a fast machine and is interrupted (refused) on CI's runners"
    ),
}


#: The benchmarks' name in the replay's timings: shard 1 runs them.
BENCHMARKS_TIMING = "<benchmarks>"

#: The shard of each replayed file, balanced by CI's recorded replay times
#: (`sverify_dev.shard_durations`).
SHARDS = Path(__file__).with_name("duckdb_replay_shards.json")


def shard(files: Sequence[str], spec: str | None) -> list[str]:
    """The `i/n` shard of `files` (1-based): `duckdb_replay_shards.json`'s files of
    shard `i`, and of the files it doesn't list every `n`th from the `i`th."""
    if not spec:
        return list(files)
    i, n = (int(x) for x in spec.split("/"))
    try:
        table = json.loads(SHARDS.read_text())
    except (OSError, ValueError):
        table = {}
    known: dict[str, int] = table.get("shard", {}) if table.get("n") == n else {}
    rest = [f for f in files if f not in known]
    mine = {f for f in rest[i - 1 :: n]}
    return [f for f in files if known.get(f) == i or f in mine]


def check_replay(files: int, jobs: int, spec: str | None = None) -> tuple[list[str], list[str]]:
    """The replay of the sampled files (of shard `spec`) against the ledgers."""
    known = ledger()
    chosen = shard([f for f in sample(known, files) if f not in EXCLUDED], spec)
    base = slt.fetch() / "test" / "sql"
    now: dict[tuple[str, int, str], str] = {}
    replayed: set[str] = set()
    skipped: Counter[str] = Counter()
    skips: dict[str, str] = {}
    for rel, results, skip in slt.replay_files([(str(base / f), f) for f in chosen], jobs):
        if skip:
            # Not compared this run (a crash, a timeout): say so.
            skipped[skip.split(":")[0]] += 1
            skips[rel] = skip
        else:
            replayed.add(rel)
        for r in results:
            now[_key(r)] = _state(r)
    # What the ledgers hold of the files replayed, whether or not it came back.
    before = {k: cls for k, cls in known.items() if k[0] in replayed}
    decided = sum(c in DECIDED for c in now.values())
    print(f"replay: {len(chosen)} files, {len(now)} queries, {decided} decided by the eval check")
    if skipped:
        print(f"replay: {sum(skipped.values())} files not compared: {dict(skipped)}")
    worse, better = compare(before, now)
    if tolerated := timed_out(skips, before, now):
        print(f"replay: {len(tolerated)} timeouts, not counted as lost agreements:")
        for line in tolerated:
            print(f"::warning::{line}" if os.environ.get("GITHUB_ACTIONS") else f"warning: {line}")
    return worse + newly_skipped(skips, skipped_files()), better


def main(argv: Sequence[str] | None = None) -> None:
    replay_ledger.pin_utc()
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--files", type=int, default=0, help="replay only this many files (default: all decided)"
    )
    parser.add_argument("--jobs", type=int, default=2, help="processes (default 2)")
    parser.add_argument(
        "--shard", help="replay only shard i/n of the files; the benchmarks run in shard 1"
    )
    parser.add_argument(
        "--write", action="store_true", help="write the benchmarks' baseline and skip the replay"
    )
    args = parser.parse_args(argv)
    worse: list[str] = []
    better: list[str] = []
    if not args.shard or args.shard.startswith("1/"):
        start = time.monotonic()
        worse, better = check_benchmarks(args.write)
        slt.record_time(BENCHMARKS_TIMING, time.monotonic() - start)
    if not args.write:
        w, b = check_replay(args.files, args.jobs, args.shard)
        worse, better = worse + w, better + b
    replay_ledger.warn_unstored(better, replay_ledger.regen("duckdb-ledgers"))
    for line in worse:
        print(f"WORSE: {line}")
    if worse:
        print(
            f"{len(worse)} queries regressed or newly disagree: a wrong lift or profile, "
            "or a ledger to refresh (python -m sverify_dev.slt <area>)"
        )
        sys.exit(1)
    print("duckdb-replay: no regressions")


if __name__ == "__main__":
    main()
