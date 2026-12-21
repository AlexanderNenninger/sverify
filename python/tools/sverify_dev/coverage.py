"""Which parts of the Ibis API reach the Lean checker.

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

Each case is an Ibis expression over two unbound tables. It is compiled the way
`sverify` compiles Ibis expressions (the vendored producer,
`sverify.ibis_substrait`) and handed to `substrait-check`:

* `verified`: parsed into the Lean model and well-formed, so contracts and
  (where `incremental`) incremental views apply;
* `rejected`: the producer or the checker refuses it (an operation outside
  the model);
* `upstream`: Ibis fails before a plan exists.

Every verified case also runs on each engine (`ENGINES`): Polars and the SQL
of DuckDB, Snowflake and Spark translate the plan Lean writes back out. `REFUSED`
lists the cases an engine refuses, and why; `tests/test_backends.py` runs the
rest on random tables and compares the engines.

The cases live in `sverify_dev.coverage_cases`, one module per area (the rows of
the table of `docs/coverage.md`), each with that area's entries of these tables, keyed by
case label:

* `REFUSED`: verified cases an engine refuses (`UnsupportedError`), with a pattern
  of the reason (`coverage_cases._common` explains the shared ones);
* `NO_DUCKDB_SQL`: verified cases whose Ibis SQL DuckDB does not run, or
  computes otherwise than the plan; the tests compare every other verified
  case with DuckDB running Ibis's own DuckDB SQL, and these with the other
  engines, Lean and Python instead;
* `UNORDERED_LISTS`: lists built from rows in an order the plan does not fix,
  compared as bags;
* `APPROXIMATE`: doubles each engine computes with its own algorithm
  (`VARIANCE`, `STDDEV`, #54), compared to nine significant digits;
* `DUCKDB_ORACLE`: cases whose Ibis SQL meets a DuckDB bug the plan's SQL
  handles (`docs/upstream/bugs/`), with the Ibis expression whose DuckDB SQL is
  the oracle instead.

`tests/test_coverage.py` pins every case to its `expected` status and its
refusals, so a change in coverage is a deliberate edit there. The tables of
`docs/coverage.md` are regenerated with

    uv run python -m sverify_dev.coverage --write

by the `Generated files` workflow on `main` after every merge; feature branches
leave them alone.

    uv run python -m sverify_dev.coverage --targets

prints instead the share of the 1.0 coverage targets covered
(`sverify_dev.coverage_targets`, `docs/coverage-targets.md`), by area.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any

from sverify import _engines, profiles
from sverify.engine import run_checker, written_plan
from sverify.ibis_substrait import Unsupported, to_substrait_json
from sverify_dev.coverage_cases import (
    APPROXIMATE,
    APPROXIMATE_SPARK,
    CASES,
    DUCKDB_ORACLE,
    NO_DUCKDB_SQL,
    REFUSED,
    UNORDERED_LISTS,
)
from sverify_dev.coverage_cases._common import TABLES, Case, L, M, Status, T, U

__all__ = [
    "CASES",
    "ENGINES",
    "MEMTABLES",
    "NO_DUCKDB_SQL",
    "REFUSED",
    "TABLES",
    "UNORDERED_LISTS",
    "APPROXIMATE",
    "APPROXIMATE_SPARK",
    "DUCKDB_ORACLE",
    "Case",
    "L",
    "Result",
    "T",
    "U",
    "check",
    "refusal",
    "results",
    "table",
]

#: The engines the coverage table has a column for: those sverify supports.
ENGINES = _engines.SUPPORTED

#: The memtables of the cases, by name: engines that run Ibis's SQL need them
#: as tables.
_M: Any = M.op()
MEMTABLES = {_M.name: _M.data.to_pyarrow(M.schema())}


def written(c: Case) -> str:
    """The plan of a verified case, in Lean's written form."""
    return written_plan(to_substrait_json(c.build()))


def refusal(plan: str, engine: str) -> str | None:
    """Why `engine` refuses a verified case's plan (`written`), or None if it
    runs it: its SQL dialect writes the plan, or else its runner over tables
    runs it on empty tables (`ProfilePlugin.dialect`, `run_tables`)."""
    from sverify.errors import UnsupportedError
    from sverify.sql import to_sql as plan_sql

    plugin = profiles.plugins()[engine]
    try:
        if plugin.dialect is not None:
            plan_sql(json.loads(plan), plugin.dialect())
        else:
            run = plugin.runtime.run_tables if plugin.runtime is not None else None
            assert run is not None, engine
            tables = {t.get_name(): t.schema().to_pyarrow().empty_table() for t in TABLES}
            run(plan, tables)
    except UnsupportedError as e:
        return str(e)
    return None


@dataclass(frozen=True)
class Result:
    case: Case
    status: Status
    incremental: bool
    detail: str
    refused: dict[str, str]
    """Engine → reason, for the engines that refuse a verified case."""


def check(c: Case) -> Result:
    try:
        expr = c.build()
    except Exception as e:  # noqa: BLE001 - any Ibis failure counts
        return Result(c, "upstream", False, str(e).splitlines()[0], {})
    try:
        plan = to_substrait_json(expr)
    except Unsupported as e:
        return Result(c, "rejected", False, str(e), {})
    code, stdout, stderr = run_checker((), plan)
    out = stdout + stderr
    if code == 0:
        plan = written_plan(plan)
        refused = {e: why for e in ENGINES if (why := refusal(plan, e)) is not None}
        return Result(c, "verified", "incremental: yes" in out, "", refused)
    lines = [ln for ln in out.splitlines() if ln.startswith(("error:", "well-formed: no"))]
    return Result(c, "rejected", False, (lines or [out.strip()])[-1], {})


def results() -> list[Result]:
    return [check(c) for c in CASES]


SYMBOL = {"verified": "✓", "rejected": "✗", "upstream": "–"}


def table(rs: list[Result]) -> str:
    n = sum(r.status == "verified" for r in rs)
    lines = [
        f"{n} of {len(rs)} probed Ibis operations reach the checker "
        "(✓ verified, ✗ rejected, by the Ibis producer or the checker, – fails in Ibis; "
        "*inc.* marks incremental maintenance).",
        "",
        "| Area | Operations |",
        "|---|---|",
    ]
    for area in dict.fromkeys(r.case.area for r in rs):
        ops = [
            f"{SYMBOL[r.status]} {r.case.label}" + (" *inc.*" if r.incremental else "")
            for r in rs
            if r.case.area == area
        ]
        lines.append(f"| {area} | {' · '.join(ops)} |")
    verified = [r for r in rs if r.status == "verified"]
    lines += [
        "",
        f"Each engine accepts the plans of the {len(verified)} verified operations "
        "(its dialect writes the SQL, or its runner runs them on empty tables), except:",
        "",
        "| Engine | Accepts | Refuses |",
        "|---|---|---|",
    ]
    for e in ENGINES:
        out = [r for r in verified if e in r.refused]
        refused = " · ".join(r.case.label for r in out)
        lines.append(f"| {_engines.title(e)} | {len(verified) - len(out)} | {refused or '—'} |")
    return "\n".join(lines)


def write(rs: list[Result]) -> None:
    from sverify_dev import generated

    generated.ENTRIES["coverage"].write(table(rs))


def main() -> None:
    if "--targets" in sys.argv:
        from sverify_dev.coverage_targets import report

        print(report())
        return
    rs = results()
    if "--write" in sys.argv:
        write(rs)
    else:
        print(table(rs))
    for r in rs:
        if r.status != r.case.expected:
            print(f"{r.case.label}: expected {r.case.expected}, got {r.status} {r.detail}")


if __name__ == "__main__":
    main()
