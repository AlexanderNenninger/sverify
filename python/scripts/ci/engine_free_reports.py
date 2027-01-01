"""Compare `verify`'s whole reports with and without an engine package (#3396).

Installing an engine never changes a portable verdict (ruling 403, C1). The
`no-duckdb` job runs `write` in an environment with no engine package and in
the full one, and `compare` fails where a report differs in more than the
`evidence:` line that `details` gives of an installed engine:

    python engine_free_reports.py write free.json --engines none
    python engine_free_reports.py write full.json --engines duckdb
    python engine_free_reports.py compare free.json full.json
"""

from __future__ import annotations

import argparse
import decimal
import difflib
import json
import sys
import warnings
from collections.abc import Callable
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

#: The cases that need an engine: its package reads SQL text, and holds what the
#: engine's own profile refuses (#6015).
NEEDS_ENGINE = {"sql text", "sql condition", "sql precondition", "DuckDB's semantics"}
#: The coverage cases' names start with it. One of them that holds a SQL step
#: needs an engine too, and says so.
COVERAGE = "coverage: "
MISSING = "EngineMissingError: engine 'duckdb' is not installed: pip install 'sverify[duckdb]'"


def cases(semantics: str | None = None) -> dict[str, Callable[[], Any]]:
    """`verify` calls whose reports reach each part of the core that reads or
    writes SQL, with proved, unproved and refused plans among them, under
    `semantics` (None: as a call without the argument)."""
    import ibis
    from ibis import _

    import sverify as sv

    def verify(query: Any, **given: Any) -> Any:
        return sv.verify(query, semantics=semantics, **given)

    t = ibis.table(
        {
            "k": "!int64",
            "g": "string",
            "n": "int64",
            "x": "float64",
            "d": "decimal(18, 2)",
            "at": "timestamp",
        },
        name="t",
    )
    odd = ibis.table({"k": "!int64", "u": "inet"}, name="odd")
    u = ibis.table({"k": "!int64", "v": "int64"}, name="u")
    digits = decimal.Decimal("0.123456789")
    return {
        "proved": lambda: verify(
            t.select(y=t.k + 1), requires={"t": [_.k.between(0, 9)]}, ensures=[_.y >= 1]
        ),
        "overflow": lambda: verify(t.select(y=t.k + 1)),
        "refuted": lambda: verify(t.select("k"), ensures=[_.k >= 0]),
        "inferred": lambda: verify(t.select(y=t.n * 2), ensures=[_.y >= 0]),
        "division": lambda: verify(t.select(y=t.n // t.k)),
        "unique key": lambda: verify(t.group_by("g").agg(s=t.k.count()), ensures=[sv.unique("g")]),
        "key of a join": lambda: verify(
            t.join(u, "k").select("k", "v"),
            requires={"t": [sv.unique("k")], "u": [sv.unique("k")]},
            ensures=[sv.unique("k")],
        ),
        "double sum": lambda: verify(t.group_by("k").agg(s=t.x.sum())),
        "double mean": lambda: verify(t.group_by("k").agg(s=t.x.mean())),
        "decimal sum": lambda: verify(t.group_by("k").agg(s=t.d.sum())),
        "text upper": lambda: verify(t.select(y=t.g.upper())),
        "text reverse": lambda: verify(t.select(y=t.g.reverse())),
        "text regex": lambda: verify(t.select(y=t.g.re_search(r"\w+"))),
        "text cast": lambda: verify(t.select(y=t.g.cast("int64"))),
        "a fine decimal": lambda: verify(
            t.filter(t.d > digits).select("d"), ensures=[_.d > digits]
        ),
        "vacuous": lambda: verify(t.select("k"), requires={"t": [_.k > 1, _.k < 0]}),
        "an unread column": lambda: verify(odd.select("k")),
        "a type not read": lambda: verify(odd),
        "limit with ties": lambda: verify(t.order_by("n").limit(3)),
        "window": lambda: verify(
            t.select("k", r=ibis.row_number().over(group_by="g", order_by="n"))
        ),
        "timestamps": lambda: verify(t.select(y=t.at.truncate("D"))),
        "sql text": lambda: verify("SELECT k FROM t", tables={"t": {"k": "int64"}}),
        "sql condition": lambda: verify(t.select("k"), ensures=["k >= 0"]),
        "sql precondition": lambda: verify(
            t.select("k"), requires={"t": ["k >= 0"]}, ensures=[_.k >= 0]
        ),
        "DuckDB's semantics": lambda: sv.verify(t.select("k"), semantics="duckdb"),
    }


def coverage_cases() -> dict[str, Callable[[], Any]]:
    """`verify` of every coverage case (`sverify_dev.coverage_cases`), which
    needs `python/tools` on the path."""
    import sverify as sv
    from sverify_dev.coverage_cases import CASES

    return {
        f"{COVERAGE}{c.area}: {c.label}": lambda c=c: sv.verify(c.build())
        for c in CASES
        if c.expected != "upstream"
    }


def rendered(call: Callable[[], Any]) -> dict[str, Any]:
    """Each form of the call's report, or its error. A report that exists
    renders: an error while rendering one fails the script (C2)."""
    try:
        report = call()
    except Exception as e:  # noqa: BLE001 - the error is what is compared
        return {"error": f"{type(e).__name__}: {e}"}
    return {
        "verdict": report.verdict.name,
        "text": str(report),
        "details": str(report.details()),
        "markdown": report._repr_markdown_(),
        "hints": report._all_hints(),
        "suggested": str(report.suggested_requires),
        "json": json.loads(report.to_json()),
    }


def write(path: Path, engines: str) -> None:
    found = {e.name for e in entry_points(group="sverify.engines")} - {"substrait"}
    assert bool(found) == (engines != "none"), f"engine packages installed: {found or 'none'}"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        out = {name: rendered(call) for name, call in (cases() | coverage_cases()).items()}
    path.write_text(json.dumps(out, indent=1, sort_keys=True), encoding="utf-8")


def without_evidence(report: dict[str, Any]) -> dict[str, Any]:
    """`report` without the lines of `details` that say how well an engine's own
    evidence covers the plan: they are about the installed engines."""
    if "details" not in report:
        return report
    lines = report["details"].splitlines()
    kept = [x for x in lines if not x.strip().startswith("evidence: ")]
    return {**report, "details": "\n".join(kept)}


def compare(free: dict[str, Any], full: dict[str, Any]) -> list[str]:
    """What differs, but for an installed engine's evidence and the cases that
    need an engine: those refuse without one, naming the extra, and give a
    report with one."""
    wrong: list[str] = []
    for name in sorted(free.keys() | full.keys()):
        a, b = free.get(name), full.get(name)
        if name in NEEDS_ENGINE:
            if a != {"error": MISSING} or b is None or "error" in b:
                wrong.append(f"{name}: without an engine {a}, with one {b}")
        elif a is None or b is None:
            wrong.append(f"{name}: in one file only")
        elif a != (b := without_evidence(b)) and not (
            name.startswith(COVERAGE) and a == {"error": MISSING}
        ):
            free_lines, full_lines = (
                json.dumps(x, indent=1, sort_keys=True).splitlines() for x in (a, b)
            )
            diff = difflib.unified_diff(
                free_lines, full_lines, "no engine", "engines", lineterm="", n=1
            )
            wrong.append("\n".join([f"{name}:", *diff]))
    return wrong


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("path", type=Path)
    w.add_argument("--engines", choices=("none", "duckdb"), required=True)
    c = sub.add_parser("compare")
    c.add_argument("free", type=Path)
    c.add_argument("full", type=Path)
    args = parser.parse_args()
    if args.cmd == "write":
        write(args.path, args.engines)
        return 0
    free, full = (json.loads(p.read_text(encoding="utf-8")) for p in (args.free, args.full))
    wrong = compare(free, full)
    print("\n\n".join(wrong) or f"{len(free)} reports, no difference")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
