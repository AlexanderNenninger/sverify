"""Compare the versions that `quality_run` ran over one set.

A version that refuses more would look better by its own rate alone, so there are three
views: each version over the queries it proves; every version over those that all prove; and
each pair of neighbours over those that both prove, with an exact test of the queries on
which they differ. `--faults` names a JSON file that sorts the differences: a list of
`{"fault", "issue", "severity", "accepted", "ids"}`, `accepted` the ruling for a difference
that isn't counted.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

PROVED = ("right", "wrong", "stops")
ANSWERS = ("rows", "last digits", "order", "names", "types")


def interval(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson's 95 % interval of `k` in `n`."""
    if n == 0:
        return 0.0, 1.0
    p, d = k / n, 1 + z * z / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (mid - half) / d), min(1.0, (mid + half) / d)


def rate(k: int, n: int) -> str:
    low, high = interval(k, n)
    return f"{k} of {n}, {k / n:.2%} ({low:.2%} to {high:.2%})" if n else "none"


def sign(a: int, b: int) -> float:
    """The two-sided probability of a split as uneven as `a` to `b` by chance."""
    n = a + b
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(a, b) + 1)) / 2**n) if n else 1.0


def read(path: Path) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    with gzip.open(path, "rt") as f:
        head, *rows = map(json.loads, f)
    return head, {r["id"]: r for r in rows}


def bad(r: dict[str, Any], kind: str, accepted: set[str]) -> bool:
    """Whether the outcome is a wrong answer without an error (`wrong`), or a stop."""
    if r["is"] != kind or r["id"] in accepted:
        return False
    return kind != "wrong" or r["how"] != "last digits"


def table(runs: dict[str, dict[str, dict[str, Any]]], accepted: dict[str, set[str]]) -> list[str]:
    ids = set.intersection(*(set(r) for r in runs.values()))
    common = {i for i in ids if all(r[i]["is"] in PROVED for r in runs.values())}
    out = [f"{len(ids)} queries, {len(common)} proved by every version", ""]
    names = ["version", "proved", "unproved", "refused", "wrong, of its own"]
    names += ["wrong, of the common ones", "stops, of its own", "other"]
    out += ["| " + " | ".join(names) + " |", "|---" * len(names) + "|"]
    for v, r in runs.items():
        rows = [r[i] for i in ids]
        n = Counter(x["is"] for x in rows)
        own = [x for x in rows if x["is"] in PROVED]
        wrong, stops = (sum(bad(x, k, accepted[v]) for x in own) for k in ("wrong", "stops"))
        both = sum(bad(r[i], "wrong", accepted[v]) for i in common)
        how = Counter(x["how"] for x in own if x["is"] == "wrong")
        rest = [f"{k} {how[k]}" for k in ANSWERS if how[k]]
        rest += [f"{k} {n[k]}" for k in ("breaks", "slow") if n[k]]
        rest += [f"accepted {sum(x['id'] in accepted[v] for x in own)}"] * bool(accepted[v])
        cells = [v, str(len(own)), str(n["unproved"]), str(n["refused"]), rate(wrong, len(own))]
        out.append(
            "| "
            + " | ".join(
                [*cells, rate(both, len(common)), rate(stops, len(own)), ", ".join(rest) or "none"]
            )
            + " |"
        )
    versions = list(runs)
    out.append("")
    for a, b in zip(versions, versions[1:], strict=False):
        both_prove = [i for i in ids if runs[a][i]["is"] in PROVED and runs[b][i]["is"] in PROVED]
        for kind in ("wrong", "stops"):
            was = {i for i in both_prove if bad(runs[a][i], kind, accepted[a])}
            now = {i for i in both_prove if bad(runs[b][i], kind, accepted[b])}
            p = sign(len(was - now), len(now - was))
            says = f"p = {p:.2g}" + ", no difference that means something" * (p >= 0.05)
            out.append(
                f"- {a} to {b}, {kind}: of {len(both_prove)} that both prove, "
                f"{len(was - now)} no longer, {len(now - was)} new, "
                f"{len(was & now)} in both; {says}"
            )
    return out


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("runs", type=Path, nargs="+", help="the oldest version first")
    parser.add_argument("--faults", type=Path)
    args = parser.parse_args(argv)
    faults = json.loads(args.faults.read_text()) if args.faults else []
    sets: dict[tuple[str, str], dict[str, dict[str, dict[str, Any]]]] = defaultdict(dict)
    for path in args.runs:
        head, rows = read(path)
        sets[head["half"], head["engine"]][head["version"]] = rows
    for (half, engine), runs in sets.items():
        # A fault's ids are `version engine id`.
        accepted = {
            v: {
                i.split()[2]
                for f in faults
                if f.get("accepted")
                for i in f["ids"]
                if i.split()[:2] == [v, engine]
            }
            for v in runs
        }
        print(f"\n## {half}, {engine}\n")
        print("\n".join(table(runs, accepted)))


if __name__ == "__main__":
    main()
