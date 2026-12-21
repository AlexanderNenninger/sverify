"""The cases of `sverify_dev.coverage`, one module per area of the Ibis API.

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

Each area module defines `CASES`, the area's cases in README order, and, where
it has any, the area's entries of `REFUSED`, `NO_DUCKDB_SQL`,
`UNORDERED_LISTS`, `APPROXIMATE` and `DUCKDB_ORACLE` (`sverify_dev.coverage`
says what each means). This module combines them in `AREAS` order, which is
the order of the table in `docs/coverage.md`.

A new case goes at the end of its area's `CASES`; a new area is a new module
added to `AREAS`. Areas live in separate files so that pull requests for
different areas do not touch the same lines.
"""

from __future__ import annotations

from types import ModuleType
from typing import Any

from sverify_dev.coverage_cases import (
    aggregation,
    generic,
    joins,
    lists,
    nulls,
    numbers,
    numeric,
    rows,
    strings,
    temporal,
    windows,
)
from sverify_dev.coverage_cases._common import Case

AREAS: tuple[ModuleType, ...] = (
    rows,
    joins,
    aggregation,
    lists,
    windows,
    numbers,
    numeric,
    nulls,
    strings,
    temporal,
    generic,
)


def _merged(name: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for area in AREAS:
        part = getattr(area, name, {})
        if clash := out.keys() & part:
            raise ValueError(f"{name}: {sorted(clash)} in two areas")
        out.update(dict.fromkeys(part) if isinstance(part, set) else part)
    return out


CASES: list[Case] = [c for area in AREAS for c in area.CASES]
REFUSED: dict[str, dict[str, str]] = _merged("REFUSED")
NO_DUCKDB_SQL: dict[str, str] = _merged("NO_DUCKDB_SQL")
UNORDERED_LISTS: set[str] = set(_merged("UNORDERED_LISTS"))
APPROXIMATE: set[str] = set(_merged("APPROXIMATE"))
APPROXIMATE_SPARK: set[str] = set(_merged("APPROXIMATE_SPARK"))
DUCKDB_ORACLE: dict[str, Any] = _merged("DUCKDB_ORACLE")

if len({c.label for c in CASES}) != len(CASES):
    raise ValueError("two coverage cases have the same label")

_LABELS = {c.label for c in CASES}
for _name in (
    "REFUSED",
    "NO_DUCKDB_SQL",
    "UNORDERED_LISTS",
    "APPROXIMATE",
    "APPROXIMATE_SPARK",
    "DUCKDB_ORACLE",
):
    if _stale := set(globals()[_name]) - _LABELS:
        raise ValueError(f"{_name}: {sorted(_stale)} is not the label of a case")
