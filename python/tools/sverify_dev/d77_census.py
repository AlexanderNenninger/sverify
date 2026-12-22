"""The catalogue's D77 census (#2987, ruling 342 B4): per engine, how many catalogue plans
the checker puts on branch (i) (the run over the engine's approximate table) and on
branch (ii) (the earlier statement), and why plans stay on (ii) (the report's
`d77_branch`, which the checker writes only where the request asks for it).
`kept_out_by_table_free_check` counts, per engine, the plans the table-free
`Rel.anyValueFree` keeps without a no-list basis that the table-dependent
`Rel.anyValueIn` would give one (ruling 364). `native` counts, per engine, the plans
on the exact route (`Request.exactRoute`, #3811, ruling 478): the plans it would cover, the
postcondition columns it would carry, and why plans miss it, each reason also counted where
it alone holds a plan out. Only Polars's run has a theorem (`polars_runs_exact_allowed`);
for DuckDB and Spark the counts say what the route would cover, and no route reads them.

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
    contract checked again with `"d77_branch": true` and `"exact_route": true`, the
    request that asks for both. The keys add their fields and change nothing else
    (ruling 366, O3): the output without them is checked to be the same, less those
    fields. Each engine's `exact_route` is the checker's decision `Request.exactRoute`,
    and `exact_class` whether the checker's verdict on the engine gives the class
    exact with no problem (ruling 478 amendment G)."""
    from sverify._checker import run_checker
    from sverify.engine import written_plan
    from sverify.routes import realization, verdict

    if report._contract is None:
        raise ValueError("the report keeps no contract")
    outs = []
    for extra in ({}, {"d77_branch": True, "exact_route": True}):
        code, out, err = run_checker(("--contract",), json.dumps({**report._contract, **extra}))
        if code not in (0, 4):
            raise RuntimeError(f"the checker failed: {err.strip()}")
        outs.append(json.loads(out))
    plain, asked = outs
    got = asked.pop("d77_branch", None) or {}
    exact = asked.pop("exact_route", None) or {}
    if "d77_branch" in plain or "exact_route" in plain or asked != plain:
        raise AssertionError(
            "the d77_branch or exact_route key changed the report beyond its field"
        )
    # Whether the plan a checked run runs is another than the plan as written, which an
    # exact run's theorem is about (ruling 478 amendment H, R3).
    rewritten = (
        report._run_plan is not None
        and report.internal_plan is not None
        and (report._run_plan != json.loads(written_plan(report.internal_plan)))
    )
    for e, b in got.items():
        b["exact_route"] = (exact.get(e) or {}).get("route") is True
        b["rewritten"] = rewritten
        r = realization(e, verdict(report, e), report)
        b["exact_class"] = r.cls == "exact" and not r.problems
    return got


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
    #: Per engine, the native run's plans, columns and lost reasons (ruling 478 E2).
    native: defaultdict[str, Counter] = defaultdict(Counter)
    lost: defaultdict[str, Counter] = defaultdict(Counter)
    lost_alone: defaultdict[str, Counter] = defaultdict(Counter)
    #: Per engine and option the engine's table moves: the plans it keeps off the native
    #: run, those it alone keeps off, and their postcondition columns (ruling 478 D, H1).
    by_option: defaultdict[str, defaultdict[str, Counter]] = defaultdict(
        lambda: defaultdict(Counter)
    )
    #: Per engine, the plans moved options alone keep off the native run, by the set of
    #: those options: the order in which clearing options gains plans (ruling 478 D, H1).
    option_sets: defaultdict[str, Counter] = defaultdict(Counter)
    for got in plans:
        for e, b in got.items():
            taken[e][b["branch"]] += 1
            why, cols = b["native_lost"], b["native_run"]
            native[e]["plans"] += not why
            native[e]["exact_route"] += b["exact_route"]
            native[e]["double_agg"] += b["double_agg"]
            native[e]["double_avg"] += "double avg" in why
            native[e]["columns"] += len(cols)
            native[e]["columns_carried"] += sum(cols)
            heads = [r.split(":")[0] for r in why]
            for r in heads:
                lost[e][r] += 1
            if len(heads) == 1:
                lost_alone[e][heads[0]] += 1
            # On branch (ii) the options are those its "no basis" names; on (i), the
            # native run's own "no basis".
            own_ii = [r for r in b["reasons"] if not r.startswith(TABLE_FREE)]
            moved = _listed(why, "no basis:") + (
                _listed(own_ii, "no basis:") if "branch (ii)" in why else []
            )
            # An option alone keeps the plan off when it is the one moved option and
            # nothing else does: the plan's one reason, or branch (ii) for that reason only.
            only = len(set(moved)) == 1 and (
                heads == ["no basis"] or (heads == ["branch (ii)"] and len(own_ii) == 1)
            )
            if (
                moved
                and set(heads) <= {"branch (ii)", "no basis"}
                and ("branch (ii)" not in heads or all(r.startswith("no basis:") for r in own_ii))
            ):
                option_sets[e][", ".join(sorted(set(moved)))] += 1
            for o in set(moved):
                c = by_option[e][o]
                c["plans"] += 1
                c["columns"] += len(cols)
                c["plans_alone"] += only
                c["columns_alone"] += len(cols) * only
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
        "native": {
            e: {
                **dict(native[e]),
                "lost": dict(lost[e].most_common()),
                "lost_alone": dict(lost_alone[e].most_common()),
                "option_sets": dict(option_sets[e].most_common()),
                "by_option": {
                    o: dict(c)
                    for o, c in sorted(
                        by_option[e].items(), key=lambda kv: (-kv[1]["plans_alone"], kv[0])
                    )
                },
            }
            for e in taken
        },
    }


def census() -> dict:
    schemas = load_schemas()
    plans: list[dict[str, dict]] = []
    skipped = Counter()
    #: Per engine, the plans on the exact route whose verdict on the engine is not class
    #: exact with no problem: each one goes to the theory advisor (ruling 478 amendment G).
    disagree: defaultdict[str, list[str]] = defaultdict(list)
    #: Per engine, the plans on the exact route whose checked run runs a rewrite: their
    #: route names no theorem (ruling 478 amendment H, R3).
    rewritten: defaultdict[str, list[str]] = defaultdict(list)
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
            got = branches(report)
        except (ValueError, RuntimeError) as e:  # a report without a contract, a failed check
            skipped[type(e).__name__] += 1
            continue
        plans.append(got)
        for e, b in got.items():
            if b["exact_route"] and not b["exact_class"]:
                disagree[e].append(q.id)
            if b["exact_route"] and b["rewritten"]:
                rewritten[e].append(q.id)
    return {
        **tally(plans),
        "exact_route_not_exact": dict(disagree),
        "exact_route_rewritten": dict(rewritten),
        "skipped": dict(skipped),
    }


def main() -> None:
    print(json.dumps(census(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
