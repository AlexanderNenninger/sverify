"""The contract census (`catalogue/contracts.toml`): how contracts on
aggregates of doubles reach each engine since D25 and D30.

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of
sverify's API.

Each case is a query over a dataset of `catalogue/schemas.toml` with a
contract. `census` verifies it and asks `routes.choose` how it reaches each
engine: `proved` (the route's evidence is proved in Lean), `tested` (it rests
on a test or a probe, with the causes) or `refused` (with the reason).
`catalogue/contracts.json` holds the results; rewrite it with

    uv run python -m sverify_dev.contract_census --write

(`--check` exits 1 if it is stale), and print the table of outcomes by cause
and engine with `--table`.
`tests/test_contract_census.py` checks that the results still hold.
"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from collections import Counter
from dataclasses import dataclass
from typing import Any

from sverify import _engines
from sverify_dev import catalogue as cat
from sverify_dev.generated import write_or_check

CASES = cat.ROOT / "contracts.toml"
RESULTS = cat.ROOT / "contracts.json"
#: The engines the census has an outcome for: those sverify supports.
ENGINES = _engines.SUPPORTED


@dataclass(frozen=True)
class Case:
    id: str
    pattern: str
    dataset: str
    ibis: str
    requires: str
    ensures: str


def load_cases() -> list[Case]:
    data = tomllib.loads(CASES.read_text())
    return [Case(**c) for c in data["case"]]


def _scope(c: Case, schemas: dict[str, Any]) -> dict[str, Any]:
    import ibis
    from ibis import _

    import sverify

    ns: dict[str, Any] = {"ibis": ibis, "_": _, "sv": sverify}
    ns.update(cat.tables(schemas, c.dataset, "native"))
    return ns


def report_of(c: Case, schemas: dict[str, Any]) -> Any:
    """The case's `sv.verify` report."""
    import sverify

    ns = _scope(c, schemas)
    exec(c.ibis, ns)  # noqa: S102 - the census's own code
    requires = eval(c.requires, ns)  # noqa: S307
    ensures = eval(c.ensures, ns)  # noqa: S307
    return sverify.verify(ns["q"], requires=requires, ensures=ensures)


#: A list of engine fact ids in a reason, "(duckdb-var-stddev, duckdb-covar)",
#: each named after its engine: it changes with every characterization PR,
#: and the outcome does not.
FACTS = re.compile(rf" \((?:(?:{'|'.join(sorted(_engines.NAMED))})-[\w-]+(?:, )?)+\)")


def version_of(engine: str) -> str | None:
    """The version the census asks `engine`'s route for: the one its facts were probed at. None
    where the engine isn't installed: a version stands for a connection to a warehouse, whose
    settings the route then reads (#6847), and there is none here."""
    from sverify import routes

    return routes.probed_version(engine) if routes.installed_version(engine) else None


def census_case(c: Case, schemas: dict[str, Any]) -> dict[str, Any]:
    from sverify import routes

    report = report_of(c, schemas)
    out: dict[str, Any] = {"pattern": c.pattern, "proved": report._proved}
    if unproved := [x.label for x in report.unproved]:
        out["unproved"] = unproved
    if errors := [str(i) for i in report.errors]:
        out["may_fail"] = errors
    engines: dict[str, Any] = {}
    for e in ENGINES:
        try:
            r = routes.choose(report, e, version=version_of(e))
        except Exception as err:  # noqa: BLE001 - recorded as the outcome
            engines[e] = {"outcome": "error", "reason": f"{type(err).__name__}: {err}"}
            continue
        if r.refused:
            engines[e] = {"outcome": "refused", "reason": FACTS.sub("", r.why)}
        elif r.evidence == "proved":
            engines[e] = {"outcome": "proved", "class": r.cls}
        else:
            engines[e] = {
                "outcome": "tested",
                "class": r.cls,
                "causes": sorted(routes._tested_because(routes.verdict(report, e) or {})),
            }
    out["engines"] = engines
    return out


def census() -> dict[str, dict[str, Any]]:
    schemas = cat.load_schemas()
    return {c.id: census_case(c, schemas) for c in load_cases()}


#: A tested route's main cause, the first of its causes in this order, with the issue that lifts it.
TESTED = [
    ("sverify has no profile", "tested: no profile of the engine here (Snowflake, #3854)"),
    ("no recorded fact says", "tested: the profile states nothing for an option (#6362)"),
    ("a row of the engine's profile", "tested: a row without facts (#2544)"),
    ("a column's error bound", "tested: an error bound without a theorem (#929)"),
    ("a guarantee reads", "tested: a guarantee by a step without a theorem (#929)"),
    ("a function with a domain", "tested: a domain by a step without a theorem (#929)"),
]

#: A refusal's class, by a phrase of its reason, the first that matches.
REFUSED = [
    (
        "no translation from portable semantics to",
        "refused: no route from the reference (Snowflake)",
    ),
    ("which the lenses ignore", "refused: postcondition reads doubles a tolerance ignores"),
    (
        "which has no bound on its distance to the portable profile's value",
        "refused: postcondition reads an unbounded double (#1045)",
    ),
    (
        "of the portable profile's value: write it as sv.approx",
        "refused: exact bound, the engine adds in another order",
    ),
    ("leaves open which zero or NaN", "refused: the engine's zero or NaN is open (#5394)"),
    ("not verified: ensures", "refused: postcondition not proved"),
    (
        "and the postcondition asks exact doubles",
        "refused: exact doubles on an unbounded column (#2486)",
    ),
    ("no engine meets the lenses' tolerance", "refused: tolerance unmet"),
    ("and the postcondition asks within", "refused: tolerance unmet"),
    ("may keep other rows", "refused: threshold rule (#568)"),
    ("not verified: may fail", "refused: may raise"),
    ("runs on duckdb only", "refused: function runs on DuckDB only (#271)"),
    ("runs on duckdb, polars and spark only", "refused: function not on Snowflake yet"),
    (
        "nothing bounds its doubles: the postcondition",
        "refused: no profile, postcondition reads a computed double (#4171)",
    ),
    (
        "nothing bounds its doubles: the plan's rows",
        "refused: no profile, rows depend on a computed double (#4171)",
    ),
    ("does not compute decimals as the", "refused: the writer does not write it"),
    ("is not yet supported on snowflake", "refused: the writer does not write it"),
    ("window functions need an ORDER BY", "refused: the writer does not write it"),
]


def cause_of(result: dict[str, Any]) -> str:
    """The main cause of one engine's outcome, for the table."""
    if result["outcome"] == "proved":
        return "proved"
    if result["outcome"] == "tested":
        causes = " ".join(result["causes"])
        return next(name for key, name in TESTED if key in causes)
    reason = result["reason"]
    return next(
        (name for key, name in REFUSED if key in reason), f"{result['outcome']}: {reason[:80]}"
    )


def table(results: dict[str, dict[str, Any]]) -> str:
    """Counts of outcomes by cause and engine, as Markdown."""
    counts: Counter[tuple[str, str]] = Counter()
    for res in results.values():
        for e, r in res["engines"].items():
            counts[cause_of(r), e] += 1
    causes = sorted({c for c, _ in counts}, key=lambda c: (c.split(":")[0] != "proved", c))
    lines = [
        "| Outcome and cause | " + " | ".join(ENGINES) + " |",
        "|---|" + "---:|" * len(ENGINES),
    ]
    lines += [f"| {c} | " + " | ".join(str(counts[c, e]) for e in ENGINES) + " |" for c in causes]
    totals: Counter[tuple[str, str]] = Counter(
        (r["outcome"], e) for res in results.values() for e, r in res["engines"].items()
    )
    for o in ("proved", "tested", "refused", "error"):
        if any(totals[o, e] for e in ENGINES):
            lines.append(f"| total {o} | " + " | ".join(str(totals[o, e]) for e in ENGINES) + " |")
    return "\n".join(lines)


def by_pattern(results: dict[str, dict[str, Any]]) -> str:
    """Outcomes per case, grouped by pattern, as Markdown."""
    lines = [
        "| Case | Pattern | " + " | ".join(ENGINES) + " |",
        "|---|---|" + "---|" * len(ENGINES),
    ]
    for cid, res in results.items():
        lines.append(
            f"| {cid} | {res['pattern']} | "
            + " | ".join(res["engines"][e]["outcome"] for e in ENGINES)
            + " |"
        )
    return "\n".join(lines)


#: What names an exit in a refusal: an issue, an argument to pass, a rewrite
#: or a precondition to state. A tested cause has its issue in `TESTED`.
EXIT = re.compile(r"#\d+|unverified=|\bsv\.\w+|engine='|state a precondition")


def unnamed(results: dict[str, dict[str, Any]]) -> list[tuple[str, str, str]]:
    """The refused and tested outcomes without an exit, as (case, engine,
    text): the gate of #1205 passes when this is empty."""
    out = []
    for cid, res in results.items():
        for engine, r in res["engines"].items():
            if r["outcome"] == "refused" and not EXIT.search(r["reason"]):
                out.append((cid, engine, r["reason"]))
            for cause in r.get("causes", []):
                if not any(key in cause and EXIT.search(name) for key, name in TESTED):
                    out.append((cid, engine, cause))
    return out


def main() -> None:
    if "--write" in sys.argv or "--check" in sys.argv:
        check = "--check" in sys.argv
        if write_or_check(RESULTS, census(), check=check, sort_keys=True, ensure_ascii=True):
            sys.exit(1)
    results = json.loads(RESULTS.read_text())
    if "--unnamed" in sys.argv:
        for cid, engine, text in unnamed(results):
            print(f"{cid} {engine}: {text}")
        print(f"unnamed: {len(unnamed(results))}")
    if "--table" in sys.argv:
        print(table(results))
        print()
        print(by_pattern(results))


if __name__ == "__main__":
    main()
