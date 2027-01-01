"""The report of a checker answer: `verdict` (#1088).

Internal: not part of sverify's public API. `substrait-check --contract`
answers a request with what it proved (`SubstraitLean/ContractCheck.lean`,
`Realize.lean`); `verdict` is the one place that answer becomes a `Report`.
It reads the checker's fields and decides nothing: which issues are assumed,
which are errors, the class and evidence per engine, the transfer, whether the
result is sorted, the discharged checks, all come from the answer. What the
caller adds is the user's side: the conditions as written, the issues and
facts in the user's terms, the schemas, the hints.

`sverify.verify` (`contracts.py`) and `Report.from_substrait`
(`substrait_export._recheck`) build their reports here.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from sverify._checker import checker_record

if TYPE_CHECKING:
    from sverify.report import Issue, Report

#: The keys of a `--contract` request that hold plans. The other keys but
#: `_BESIDE` are the contract's facts, which an export stores
#: (`checker_contract`) and an import replays.
_PLANS = ("requires", "ensures", "transform")
#: Keys that are no facts: the labels the user wrote, which the checker never
#: reads, and the profile, which an import takes from the manifest's semantics.
_BESIDE = ("labels", "profile")


def contract_request(
    requires: Sequence[Any], ensures: Sequence[Any], transform: Any, facts: Mapping[str, Any]
) -> dict[str, Any]:
    """The checker's `--contract` request (`ContractCheck.lean`): the plans of
    the preconditions, the postconditions and the transform, and the
    contract's `facts` (`contract_facts`). `verify` and
    `Report.from_substrait` build theirs here, so a recheck asks what verify
    asked. The plans are the ones given: `facts` holds none, and a plan
    under one of their keys in it is left out (#4475)."""
    rest = {k: v for k, v in facts.items() if k not in _PLANS}
    return {"requires": list(requires), "ensures": list(ensures), "transform": transform, **rest}


def contract_facts(request: Mapping[str, Any]) -> dict[str, Any]:
    """What `request` holds besides its plans: the keys, bounds, columns,
    observation and engines, and the context's one row (`min_rows`, ruling
    391)."""
    return {k: v for k, v in request.items() if k not in (*_PLANS, *_BESIDE)}


def verdict(
    out: Mapping[str, Any],
    *,
    request: Mapping[str, Any],
    issues: Sequence[Issue],
    **context: Any,
) -> Report:
    """The report of the checker's answer `out` to `request`.

    Args:
        out: The checker's answer (`substrait-check --contract`'s JSON).
        request: The request it answers.
        issues: `out["issues"]`, one `Issue` each, in the user's terms
            (`contracts._issues`, or as the checker names them).
        **context: The report's fields that are the caller's: `semantics`,
            `requires`, `ensures`, `facts` and the rest. None of them is a
            field the checker decides.

    Returns:
        The report. Its `issues` are the issues, the assumed ones included:
        `split_assumed` moves those to `assumed` once the preconditions are
        final.
    """
    from sverify.conditions import RelationRows
    from sverify.report import (
        Meaning,
        Report,
        _rule_ids,
        black_boxes_from_json,
        class_places,
        tie_places,
    )
    from sverify.routes import probed_version

    semantics = context.get("semantics", "portable")
    return Report(
        issues=list(issues),
        # D48: the report's `deterministic` is the class level; a checker
        # without it gives the exact level, which implies it.
        deterministic=out.get("class_determined", out["deterministic"]),
        _exact=out["deterministic"],
        _class_places=class_places(out),
        _windows_total=out.get("windows_total", out["deterministic"]),
        _table_ignores=[(t["opened"], t["ignored"]) for t in out.get("table_ignores", [])],
        _tie_places=tie_places(out),
        _guard_free=out["guard_free"],
        _unchecked=out.get("unchecked"),
        _optimized=out.get("optimized"),
        _optimized_rules=_rule_ids(out.get("rewrites", [])),
        _rewrite_rules=_rule_ids(out.get("run_rules", [])),
        _fk_joins=_fk_joins(out.get("fk_joins"), request.get("columns") or {}),
        _input_checks=list(out.get("input_checks") or []),
        _assumed_check=_assumed_check(out.get("assumed_check"), out["issues"]),
        _standalone=bool((out.get("assumed_check") or {}).get("standalone")),
        _assumed_evidence=_assumed_evidence(out.get("assumed_check")),
        _assumed_moved=[
            (r["kind"], r["expr"], tuple(r["options"]))
            for r in (out.get("meaning") or {}).get("assumed_moved") or []
        ],
        _run_plan=out.get("run_plan"),
        _run_gate=out.get("run_gate"),
        _run_unchecked=out.get("run_unchecked"),
        _unchecked_on=out.get("unchecked_on"),
        _exact_lowering=out.get("exact_lowering"),
        _run_exact_lowering=out.get("run_exact_lowering"),
        _run_engines=out.get("run_engines"),
        rows=out.get("rows"),
        _relations=[
            RelationRows(r["op"], r["depth"], r["rows"], r["group_rows"], r.get("row_bytes"))
            for r in out.get("relations", [])
        ],
        _depends=out.get("depends"),
        _epsilon=out.get("epsilon_bounds"),
        _rows_exact=out.get("rows_exact"),
        _margin_checks=list(out.get("margin_checks") or []),
        _asof_checks=list(out.get("asof_checks") or []),
        black_boxes=black_boxes_from_json(out.get("black_boxes")),
        _engines=out.get("engines"),
        _sorted=out.get("sorted"),
        _sequence_determined=out.get("sequence_determined", False),
        _checker=checker_record(),
        _contract=dict(request),
        _transfer=(out.get("transfer") or {}).get("failures"),
        meaning=Meaning._from_checker(out.get("meaning")),
        _profile=out.get("profile"),
        engine_version=probed_version(semantics),
        **context,
    )


def _fk_joins(
    joins: Sequence[Mapping[str, Any]] | None, columns: Mapping[str, Sequence[str]]
) -> list[tuple[str, str, str, str, bool]]:
    """The checker's left joins on a foreign key as (table, column, referenced
    table, column, declared), the columns by name."""
    out = []
    for j in joins or []:
        t, s = j["table"], j["to_table"]
        c, p = columns.get(t, ()), columns.get(s, ())
        if j["column"] < len(c) and j["to_column"] < len(p):
            out.append((t, c[j["column"]], s, p[j["to_column"]], bool(j["declared"])))
    return out


def apply_open_measures(
    out: Mapping[str, Any], plan: Mapping[str, Any], checked: list[Any]
) -> str | None:
    """Apply an open measure to the checker's answer `out` (rulings 377, 383).

    Where the answer doesn't say `"closed": true` (a quantile or an
    aggregate black box, or an answer that doesn't say), a proof covers one
    result of the measure: each postcondition in `checked` proved but not
    `allowed`, and each key, becomes unproved with the reason
    `open_measure`. Returns why the report keeps no column facts then, and
    None where it keeps them: on a closed answer, or where the checker
    computed the facts for every result (`"facts_allowed": true`)."""
    from sverify import _user_text

    if out.get("closed") is True:
        return None
    boxes = [b["name"] for b in out.get("black_boxes") or ()]
    opened = _user_text.open_measures(plan, boxes)
    checked[:] = [
        dataclasses.replace(p, proved=False, _open_measure=opened)
        if p.proved and not p.allowed
        else p
        for p in checked
    ]
    if out.get("facts_allowed") is True:
        return None
    return _user_text.no_facts(plan, boxes)


def split_assumed(report: Report) -> Report:
    """`report` with its assumed issues (`Issue.assumed`, the checker's: a
    `SUM` that may leave its type, an operation on finite doubles that may
    give `±∞`, #575) moved from `issues` to `assumed`: they are checked on the
    data while the job runs. An issue that happens only with one of them
    (`Issue._rests_on`) is covered by its check, and leaves the report (#5642)."""
    report.assumed = [i for i in report.issues if i.assumed]
    checked = {i.kind for i in report.assumed}
    report.issues = [i for i in report.issues if not i.assumed and i._rests_on not in checked]
    return report


def _assumed_evidence(check: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """What a pass of the checker's `assumed_check` proves (`Report._assumed_evidence`)."""
    if not check:
        return None
    return {"covered": check["covered"], "tested_because": list(check["tested_because"])}


def _assumed_check(
    check: Mapping[str, Any] | None, raw: Sequence[Mapping[str, Any]]
) -> tuple[dict, list[tuple[str, str]]] | None:
    """The checker's `assumed_check`: its plan, and for each column the issue
    it checks, by kind and expression (the checker gives its index in `raw`,
    `out["issues"]`)."""
    if not check:
        return None
    return check["plan"], [(raw[j]["kind"], raw[j]["expr"]) for j in check["issues"]]
