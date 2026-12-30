"""Lean's tables as the checker exports them, from the committed snapshot: one
file per export (`options.json`, `functions.json`, `lowering-table.json`, …),
written by `python -m sverify_dev.lean_tables --write`, so with the checker
sverify ships no module starts it to read them, and each reads only the export
it needs (#3381). `_checker.lean_table` reads them for the checker in use.

Internal: not part of sverify's public API. It imports nothing of sverify's, so
every layer can read it.
"""

from __future__ import annotations

import functools
import json
from importlib import resources
from typing import Any

#: The checker's export flags the snapshot holds, one file each.
EXPORTS = ("options", "functions", "black-boxes", "issues", "lowering-table", "lift-table")


@functools.cache
def export(flag: str) -> Any:
    """The checker's `--<flag>` export, one of `EXPORTS`."""
    text = resources.files(__name__).joinpath(f"{flag}.json").read_text("utf-8")
    return json.loads(text)


@functools.cache
def checker_engines() -> tuple[str, ...]:
    """The engines the checker's own tables profile at this version (`--options`'s
    `profiles`): DuckDB, Polars and Spark. What the checker judges whatever engine
    packages are installed, so a portable verdict reads these (#3652, ruling 409)."""
    profiles = export("options")["profiles"]
    return tuple(sorted({p["engine"] for p in profiles.values() if p.get("engine")}))


def semantics_engine(semantics: str) -> str | None:
    """The engine whose own semantics `semantics` is: None for the portable semantics and
    Substrait's, which belong to none. A name the tables don't have is an engine's from outside
    the tree."""
    if semantics == "portable":
        return None
    own = export("options")["profiles"].get(semantics)
    return semantics if own is None else own.get("engine")


def exact_runs(engine: str) -> tuple[str, str | None] | None:
    """The theorems that cover `engine`'s run on its exact route end to end, as its
    entry names them: the postconditions' and the reported keys', which may be missing
    (`exact_runs`, `EngineProfile.exactRuns` and `exactKeys`; ruling 478 amendment H,
    R2). None where no theorem covers it."""
    got = (export("options")["profiles"].get(engine) or {}).get("exact_runs")
    return (got["posts"], got["keys"]) if got else None


@functools.cache
def own_verdicts() -> tuple[str, ...]:
    """The engines whose own run a verdict under their own semantics stands for: their
    SQL is read with their meaning, checked under their profile and run as written
    (`own_verdict`, `EngineProfile.ownVerdict`; ruling 375 S1)."""
    profiles = export("options")["profiles"]
    return tuple(sorted(e for e, p in profiles.items() if p.get("own_verdict") is True))


def issue_name(ctor: str) -> str:
    """The kind of Lean's issue `ctor` (`Issue.name` of `Issue.<ctor>`), as a
    report names it: `issue_name("sumWraps")` is `"SUM overflow"`."""
    return next(i["name"] for i in export("issues") if i["ctor"] == ctor)
