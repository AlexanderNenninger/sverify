"""The catalogue's D77 census (#2987, ruling 342 B4): per engine, how many catalogue plans
the checker puts on branch (i) (the run over the engine's approximate table) and on
branch (ii) (the earlier statement), and why plans stay on (ii) (the report's
`d77_branch`, which the checker writes only where the request asks for it).
`kept_out_by_table_free_check` counts, per engine, the plans the table-free
`Rel.anyValueFree` keeps without a no-list basis that the table-dependent
`Rel.anyValueIn` would give one (ruling 364).

    python -m sverify_dev.d77_census          # the counts, as JSON
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable

import sverify
from sverify_dev.catalogue import build, contract, load_queries, load_schemas, tables

#: The reason `Engine.branchReasons` gives where only the table-free any-value check
#: (`Rel.anyValueFree`) leaves a list option without a basis (ruling 364).
TABLE_FREE = "table-free any-value check:"


def branches(report: sverify.Report) -> dict[str, dict]:
    """Per engine, the plan's branch of D77 and why it stays on (ii): the report's
    contract checked again with `"d77_branch": true`, the request that asks for it.
    The key adds that field and changes nothing else (ruling 366, O3): the output
    without it is checked to be the same, less `d77_branch`."""
    from sverify._checker import run_checker

    if report._contract is None:
        raise ValueError("the report keeps no contract")
    outs = []
    for extra in ({}, {"d77_branch": True}):
        code, out, err = run_checker(("--contract",), json.dumps({**report._contract, **extra}))
        if code not in (0, 4):
            raise RuntimeError(f"the checker failed: {err.strip()}")
        outs.append(json.loads(out))
    plain, asked = outs
    got = asked.pop("d77_branch", None)
    if "d77_branch" in plain or asked != plain:
        raise AssertionError("the d77_branch key changed the report beyond its field")
    return got or {}


def _listed(reasons: list[str], prefix: str) -> list[str]:
    """The options the reasons starting with `prefix` name."""
    return [
        o.strip()
        for r in reasons
        if r.startswith(prefix)
        for o in r.removeprefix(prefix).split(",")
    ]


def tally(plans: Iterable[dict[str, dict]]) -> dict:
    """The counts over each plan's `branches`."""
    # The engines are the report's own (`d77_branch`'s keys), not a list kept here.
    taken: defaultdict[str, Counter] = defaultdict(Counter)
    reasons: defaultdict[str, Counter] = defaultdict(Counter)
    #: Per engine, each moved option's plans without its basis, and those it alone holds
    #: on (ii); and the plans correcting entries alone hold (ruling 357 E2).
    unbased: defaultdict[str, Counter] = defaultdict(Counter)
    alone: defaultdict[str, Counter] = defaultdict(Counter)
    entries_alone = Counter()
    #: Per engine, the plans ruling 364's table-free check keeps out.
    table_free = Counter()
    for got in plans:
        for e, b in got.items():
            taken[e][b["branch"]] += 1
            for r in b["reasons"]:
                reasons[e][r.split(":")[0]] += 1
            # The table-free reason names options "no basis" names too: it holds no plan
            # alone.
            own = [r for r in b["reasons"] if not r.startswith(TABLE_FREE)]
            options = _listed(own, "no basis:")
            free = _listed(b["reasons"], TABLE_FREE)
            assert set(free) <= set(options), (e, b["reasons"])
            table_free[e] += bool(free)
            for o in options:
                unbased[e][o] += 1
            if len(own) == 1 and len(options) == 1:
                alone[e][options[0]] += 1
            if len(own) == 1 and own[0].startswith("correcting entries"):
                entries_alone[e] += 1
    return {
        "branches": {e: dict(c) for e, c in taken.items()},
        "reasons": {e: dict(c.most_common()) for e, c in reasons.items()},
        "unbased": {e: dict(c.most_common()) for e, c in unbased.items()},
        "held_alone_by_option": {e: dict(c.most_common()) for e, c in alone.items()},
        "held_by_entries_alone": dict(entries_alone),
        "kept_out_by_table_free_check": {e: table_free[e] for e in taken},
    }


def census() -> dict:
    schemas = load_schemas()
    plans: list[dict[str, dict]] = []
    skipped = Counter()
    for q in load_queries():
        if q.not_expressible is not None:
            skipped["not expressible"] += 1
            continue
        try:
            query = build(q, schemas, "native")
            inputs = tables(schemas, q.dataset, "native") if isinstance(query, str) else None
            requires, ensures = (
                contract(q, schemas, "native") if q.requires is not None else (None, [])
            )
            report = sverify.verify(query, requires=requires, ensures=ensures, tables=inputs)
        except Exception as e:  # noqa: BLE001 - a census counts every outcome
            skipped[type(e).__name__] += 1
            continue
        try:
            plans.append(branches(report))
        except (ValueError, RuntimeError) as e:  # a report without a contract, a failed check
            skipped[type(e).__name__] += 1
    return {**tally(plans), "skipped": dict(skipped)}


def main() -> None:
    print(json.dumps(census(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
