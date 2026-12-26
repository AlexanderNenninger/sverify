"""Pins the route of every catalogue query and coverage case on every public engine (#1071).

`Report.route(engine)` takes a plan to an engine: its class, evidence, shims, the problems that
refuse it and, with `reproducible=`, what a rerun has to reproduce. Moving that decision from
`sverify.routes` into the checker (#1071 steps 2 and 3, ruling 257) must change none of it, so
this module pins each route, and a test compares a fresh run with the pin.

* A catalogue query with a contract is verified under it, as `catalogue.report` does; the
  others, and every coverage case the checker accepts, with no condition.
* Each engine's route is taken by default (`auto`) and with each rerun in `_reruns` required:
  the multiset default, the strict sequence (the path `routes.reproducibility` takes for a sink)
  and a tolerance on doubles.
* A pin (`pin`) holds the default route's class, evidence and shims, the kinds of its refusal
  where it refuses, and per rerun one word: its rerun evidence, or `refused` (#3389). A change to
  one of these shows up as a changed line; the route's wording and citations are not pinned.
* A route that raises (`EngineVersionError`, `EngineSettingsError`, `KeyError`, anything else) is
  pinned as `{"raised": <exception name>}`: it never drops out of the record.

The catalogue's pins are part of its ledger (`catalogue/status.json`, `catalogue.record`); the
coverage cases' are in `python/tests/route_pins.json`, checked by `tests/test_route_pins.py`.
Regenerate the latter with `python -m sverify_dev.route_pins --write` and review the diff.
"""

from __future__ import annotations

import functools
import json
import re
import sys
import warnings
from pathlib import Path
from typing import Any

from sverify import _engines

PINS = Path(__file__).resolve().parents[2] / "tests" / "route_pins.json"

#: The engines whose routes are public: every supported one but Snowflake, whose profile is out of
#: tree.
ENGINES: tuple[str, ...] = tuple(e for e in _engines.SUPPORTED if e != "snowflake")
#: The reruns a pin records beside the default route.
RERUNS = ("multiset", "sequence", "within")


def _refusal(e: BaseException) -> str:
    return f"{type(e).__name__}: {str(e).splitlines()[0]}"


@functools.cache
def _coverage() -> list[tuple[str, Any]]:
    """`(id, report)` for every coverage case the checker accepts, or `(id, message)` where
    `verify` refuses it."""
    import sverify
    from sverify.ibis_substrait import to_substrait_json
    from sverify_dev.coverage import CASES

    out: list[tuple[str, Any]] = []
    for c in CASES:
        if c.expected != "verified":
            continue
        try:
            expr = c.build()
            to_substrait_json(expr)
            out.append((f"coverage: {c.area}: {c.label}", sverify.verify(expr, counterexamples=0)))
        except Exception as e:  # noqa: BLE001 - what verify refuses is pinned too
            out.append((f"coverage: {c.area}: {c.label}", _refusal(e)))
    return out


def catalogue_report(q: Any, schemas: dict[str, Any]) -> Any:
    """The catalogue query's report (`catalogue.report`), or the message where `verify`
    refuses it."""
    from sverify_dev import catalogue as cat

    try:
        return cat.report(q, schemas)
    except Exception as e:  # noqa: BLE001 - what verify refuses is pinned too
        return _refusal(e)


@functools.cache
def _reports() -> list[tuple[str, Any]]:
    """`(id, report)` for every catalogue query and coverage case that verifies, or
    `(id, message)` where `verify` refuses it."""
    from sverify_dev import catalogue as cat

    schemas = cat.load_schemas()
    catalogue = [
        (f"catalogue: {q.id}", catalogue_report(q, schemas))
        for q in cat.load_queries()
        if q.not_expressible is None
    ]
    return catalogue + _coverage()


@functools.cache
def _reruns() -> dict[str, Any]:
    import sverify

    return {
        "multiset": sverify.equivalent(),
        "sequence": sverify.equivalent(rows="sequence"),
        "within": sverify.equivalent(floats=sverify.within(rel=1e-9)),
    }


def route_kinds(why: str) -> list[str]:
    """The kinds of a route's refusal, without the expressions it quotes: the
    failures it may raise, a precondition it needs, or its first clause."""
    from sverify_dev.contract_census import FACTS

    why = FACTS.sub("", why)
    kinds = set(re.findall(r"may fail: ([a-z_ ]+):", why))
    if re.search(r"\bneeds (?:\(|_[.\[])", why):
        kinds.add("needs a precondition")
    if "is not proved" in why:
        kinds.add("an ensures not proved")
    return sorted(kinds) or [why.split(",")[0].split(";")[0][:120]]


def pin(report: Any, engine: str) -> dict[str, Any]:
    """The engine's pin for the report: the default route's class, evidence, shims and refusal
    kinds, and each rerun's evidence or `refused`. A route that raises is pinned by the
    exception's name."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            route = report.route(engine)
        except Exception as e:  # noqa: BLE001 - a raise is an outcome to pin
            return {"raised": type(e).__name__}
        out: dict[str, Any] = {"class": route.cls, "evidence": route.evidence}
        out["shims"] = list(route.shims)
        if route.cls == "refused":
            out["refused"] = route_kinds(route.why)
        reruns: dict[str, Any] = {}
        for name, rerun in _reruns().items():
            try:
                r = report.route(engine, reproducible=rerun)
            except Exception as e:  # noqa: BLE001
                reruns[name] = f"raised: {type(e).__name__}"
            else:
                reruns[name] = "refused" if r.cls == "refused" else r.rerun_evidence
        out["rerun"] = reruns
    return out


def pins(
    reports: list[tuple[str, Any]], engines: tuple[str, ...] = ENGINES
) -> dict[str, dict[str, Any]]:
    """The record: id to `{"verify": message}` where verify refuses, else engine to its pin.
    An engine that is not installed is left out."""
    available = [e for e in engines if e in _engines.SUPPORTED]
    return {
        ident: {"verify": r} if isinstance(r, str) else {e: pin(r, e) for e in available}
        for ident, r in reports
    }


def coverage_pins(engines: tuple[str, ...] = ENGINES) -> dict[str, dict[str, Any]]:
    """The coverage cases' pins, as `route_pins.json` holds them."""
    return pins(_coverage(), engines)


def dump(record: dict[str, dict[str, Any]]) -> str:
    """One line per case and engine, so a diff names what changed."""
    lines = ["{"]
    items = list(record.items())
    for i, (ident, per) in enumerate(items):
        lines.append(f"{json.dumps(ident)}: {{")
        keys = list(per)
        for j, k in enumerate(keys):
            comma = "," if j < len(keys) - 1 else ""
            lines.append(f"  {json.dumps(k)}: {json.dumps(per[k], sort_keys=True)}{comma}")
        lines.append("}" + ("," if i < len(items) - 1 else ""))
    lines.append("}")
    return "\n".join(lines) + "\n"


def main() -> None:
    record = coverage_pins()
    text = dump(record)
    if "--write" in sys.argv:
        PINS.write_text(text)
        print(f"wrote {PINS} ({len(record)} cases)")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
