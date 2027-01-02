"""The report as JSON (`Report.to_json`, `Report.from_json`, #736): a
versioned document for CI jobs and tools, in the format of
`sverify/schemas/report.schema.json`.

Within 1.x the format only gains optional keys, and a reader ignores keys it
does not know (`docs/stability.md`). Conditions are written as their labels, the
same text `str(report)` prints; `from_json` gives back a `Report` with the
same verdict, postconditions, issues, needs, facts and routes, without the
plan or the conditions as code.
"""

from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sverify import _reply
from sverify._lean_tables import export
from sverify._meta import VERSION

if TYPE_CHECKING:
    import pyarrow as pa

    from sverify._proposal import Proposal
    from sverify.conditions import Postcondition
    from sverify.observation import Lenses, Within
    from sverify.report import ColumnFacts, ConditionMeaning, Issue, Meaning, Needed, Report
    from sverify.routes import Route

#: The version of the report's JSON format (`format` in the document).
#: Format 1 is what sverify 0.6 and 0.7 wrote: `from_json` refuses it.
FORMAT = 7
#: The oldest format `from_json` reads. Format 3 gave `verdict` the `Verdict`'s
#: value and moved the first line of `str(report)` to `summary`; a report of
#: format 2 has no `summary`, and its `verdict` is that line. Format 4 named
#: `equivalence` `lenses` (in a route too), made each of `facts` an object
#: (text, nullable, bounds) and each of a postcondition's `needs` a whole
#: `needed` object. Format 5 named a route's `kind`, `reason`, `facts`,
#: `version` and `proved_facts` `taken`, `why`, `engine_facts`,
#: `probed_version` and `theorem_facts` (#2345). Format 6 made `rewrites` an
#: object with the fields of `Rewrites` (the rules by id, the gate and each run's
#: reason) and dropped the top-level `run_gate` (#3837). Format 7 writes a
#: postcondition `pass` only where it holds for the verdict, and one proved that
#: the lenses undo `fail`, rule `lenses`, where format 6 wrote it `pass` (#4936);
#: formats 2 to 6 are still read.
OLDEST = 2

Json = dict[str, Any]


#: What a refusal of `semantics="reference"` adds: the name 1.0 gave it.
RENAMED = "'reference' is called 'portable' since 1.0"


def _portable(semantics: str, before_1_0: bool) -> str:
    """`semantics` as 1.0 names it: a document of a format before 1.0's
    (`before_1_0`) says `"reference"` for `"portable"`. 1.0's formats keep
    no second name, so there the value reads as written (ruling 214)."""
    return "portable" if before_1_0 and semantics == "reference" else semantics


def _value(v: Any) -> Any:
    """A value of a counterexample as JSON: JSON's own values as they are,
    NaN and the infinities, decimals, dates, times and bytes as text."""
    if v is None or isinstance(v, bool | int | str):
        return v
    if isinstance(v, float):
        return v if v == v and v not in (float("inf"), float("-inf")) else str(v)
    if isinstance(v, datetime | date | time):
        return v.isoformat()
    if isinstance(v, Decimal | timedelta):
        return str(v)
    if isinstance(v, bytes):
        return v.hex()
    if isinstance(v, list | tuple):
        return [_value(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _value(x) for k, x in v.items()}
    return str(v)


# -- the parts ------------------------------------------------------------------


def facts_json(f: ColumnFacts) -> Json:
    """A column's facts: their text, and the data (`ColumnFacts`), bounds as
    `_value` writes values."""
    return {
        "text": str(f),
        "nullable": f.nullable,
        "lower": _value(f.lower),
        "upper": _value(f.upper),
    }


_INTERVAL = re.compile(r"(?:(-?\d+) days?, )?(-?\d+):(\d\d):(\d\d(?:\.\d+)?)")


def _bound(v: Any, dtype: Any) -> Any:
    """A bound `facts_json` wrote, as a value of the column's type."""
    if v is None or isinstance(dtype, str) or dtype is None:
        return v
    if dtype.is_decimal():
        return Decimal(v)
    if dtype.is_floating():
        return float(v)
    if dtype.is_timestamp():
        return datetime.fromisoformat(v)
    if dtype.is_date():
        return date.fromisoformat(v)
    if dtype.is_interval() and (m := _INTERVAL.fullmatch(v)):
        days, h, mi, sec = m.groups()
        return timedelta(days=int(days or 0), hours=int(h), minutes=int(mi), seconds=float(sec))
    return v


def _facts(
    d: Mapping[str, Any], output: Mapping[str, Any], not_null: Collection[str]
) -> dict[str, ColumnFacts]:
    """The facts `facts_json` wrote; a report written before #704 has their
    text alone, and its `not_null` list."""
    from sverify.report import ColumnFacts

    out = {}
    for c, f in d.items():
        if isinstance(f, str):
            out[c] = ColumnFacts(c not in not_null, None, None, f)
            continue
        t = output.get(c)
        lo, hi = _bound(f.get("lower"), t), _bound(f.get("upper"), t)
        out[c] = ColumnFacts(bool(f.get("nullable", True)), lo, hi, f.get("text", ""))
    return out


def lenses_json(obs: Lenses) -> Json:
    """Lenses (`sv.equivalent`, `Report.lenses`): their text and its components, with
    a tolerance on doubles as `{"abs", "rel", "ulps"}`, and the plan's bound
    under `floats="plan"` (`Lenses.bound`) beside them, in the same form: no
    component, since equal lenses may differ in it, but `equal` reads it."""
    components: Json = {}
    for f in dataclasses.fields(obs):
        if f.name == "bound":
            continue
        v = getattr(obs, f.name)
        components[f.name] = dataclasses.asdict(v) if dataclasses.is_dataclass(v) else v
    out: Json = {"text": str(obs), "components": components}
    if obs.bound is not None:
        out["bound"] = dataclasses.asdict(obs.bound)
    return out


def _within(w: Mapping[str, Any]) -> Within:
    from sverify.observation import Within

    return Within(w.get("abs"), w.get("rel"), w.get("ulps"))


def lenses(d: Mapping[str, Any]) -> Lenses:
    """The lenses `lenses_json` wrote; components this version
    does not know are left out."""
    from sverify.observation import Lenses

    known = {f.name for f in dataclasses.fields(Lenses)} - {"bound"}
    comps = {k: v for k, v in (d.get("components") or {}).items() if k in known}
    if isinstance(comps.get("floats"), dict):
        comps["floats"] = _within(comps["floats"])
    bound = d.get("bound")
    return Lenses(**comps, bound=None if bound is None else _within(bound))


# -- needed preconditions (B1) --------------------------------------------------


def needed_json(n: Needed) -> Json:
    """A precondition the proof needs (`Report.needs`)."""
    return {
        "table": n.table,
        "label": n.label,
        "column": n.column,
        "op": n.op,
        "value": n.value,
        "sql": n.sql,
        "code": n.code,
        "issue": None if n.issue is None else issue_json(n.issue),
    }


def suggested_json(suggested: Mapping[str, Any]) -> list[Json]:
    """Suggested preconditions, labels per table, as `needed` objects that
    carry the table and the label."""
    from sverify.conditions import label

    return [
        {"table": t, "label": x if isinstance(x, str) else label(x)}
        for t, xs in suggested.items()
        for x in xs
    ]


def _needs(needs: Any) -> tuple[Needed, ...]:
    """The `Needed` of a list of `needed` objects, as `needed_json` writes
    them; one with only its table and label (written before #1288 API-5) as
    SQL. Its condition is its SQL."""
    from sverify.report import Needed, _needed

    out = []
    for n in needs or ():
        if n.get("table") is None:
            continue
        if "sql" not in n:
            out.append(_needed(n["table"], n["label"], "sql"))
            continue
        i = n.get("issue")
        out.append(
            Needed(
                n["table"],
                n.get("column"),
                n.get("op"),
                n.get("value"),
                n["sql"],
                n["label"],
                n.get("code") or n["label"],
                None if i is None else issue(i),
                condition=n["sql"],
            )
        )
    return tuple(out)


def suggested(needs: Any) -> dict[str, list[Any]]:
    """Labels per table, from a list of `needed` objects; those without a
    table are left out."""
    out: dict[str, list[Any]] = {}
    for n in needs or ():
        if n.get("table") is not None:
            out.setdefault(n["table"], []).append(n["label"])
    return out


# -- findings: SARIF's result shape (#793) --------------------------------------

#: The issues' kinds, by their rule ids (`Issue.rule`), and the two whose kind is its own
#: rule id: `report.SOURCE_THRESHOLD` and `report.OWN_RAISE`.
_KINDS = {i["rule"]: i["name"] for i in export("issues")} | {
    kind: kind for kind in ("source_threshold", "own_raise")
}


#: The rule ids of the reasons whose Python name differs (B3).


def rule_id(kind: str) -> str:
    """An issue's kind as a code: snake_case (`"SUM overflow"` is
    `sum_overflow`)."""
    return kind.lower().replace(" ", "_").replace("-", "_")


def _finding(rule: str, level: str, kind: str, text: str, properties: Json) -> Json:
    return {
        "ruleId": rule,
        "level": level,
        "kind": kind,
        "message": {"text": text},
        "properties": properties,
    }


def issue_json(i: Issue) -> Json:
    """A runtime error the checker could not rule out, as a finding:
    `error` if a proof must rule it out, `warning` otherwise."""
    return _finding(
        rule_id(i.kind),
        "error" if i.error else "warning",
        "fail",
        i.message,
        {
            "shown": i.shown,
            "column": i.column,
            "hint": i.hint,
            "constant": i.constant,
            "under_and_or": i.under_and_or,
            "needs": _issue_needs(i),
        },
    )


def _issue_needs(i: Issue) -> list[Json]:
    """The preconditions that rule an issue out: those suggested per table,
    then those the inference found whose table it does not name
    (`"table": null`)."""
    from sverify.report import _labels_by_table

    out = suggested_json(_labels_by_table(i.needs))
    seen = {n["label"] for n in out}
    return out + [{"table": None, "label": x} for x in i._labels if x not in seen]


def assumed_json(i: Issue) -> Json:
    """An issue sverify assumes away and checks on the data while the job
    runs (a SUM that fits its type): a `note`."""
    out = issue_json(i)
    out["level"] = "note"
    out["kind"] = "informational"
    out["properties"]["assumption"] = i.assumption
    return out


def issue(d: Mapping[str, Any], assumed: bool = False) -> Issue:
    """An issue as `issue_json` or `assumed_json` wrote it: `assumed` for
    the report's `"assumed"` list."""
    from sverify.report import Issue

    p = d.get("properties") or {}
    rule = d["ruleId"]
    return Issue(
        _KINDS.get(rule, rule.replace("_", " ")),
        p.get("shown") or "",
        # An assumed issue is an error the run checks for: its level is `note`.
        assumed or d.get("level") == "error",
        hint=p.get("hint"),
        column=p.get("column"),
        constant=p.get("constant", False),
        under_and_or=p.get("under_and_or", False),
        _labels=tuple(n["label"] for n in p.get("needs") or ()),
        shown=p.get("shown"),
        needs=list(_needs(p.get("needs"))),
        assumed=assumed,
    )


def checked_json(c: Postcondition) -> Json:
    """A postcondition, as a finding: `pass` where it holds for the verdict,
    `fail` where it does not (#4936). Its rule is `reason`, or `proved`: rule
    `lenses` marks one proved that the lenses undo."""
    from sverify.report import Report

    cx = c.counterexample
    holds = Report._holds(c)
    level = "none" if holds else "warning" if c.checked else "error"
    return _finding(
        c.reason or "proved",
        level,
        "pass" if holds else "fail",
        c.message,
        {
            "label": c.label,
            "value": c.value,
            "detail": c.detail,
            **({} if c.hash_of is None else {"hash_of": list(c.hash_of)}),
            **({"profile_open": list(c._profile_open)} if c._profile_open else {}),
            **({"profile_why": c._profile_why} if c._profile_why else {}),
            **({"raises": list(c._raises)} if c._raises else {}),
            **({"open_measure": c._open_measure} if c._open_measure is not None else {}),
            **({"allowed": True} if c.allowed else {}),
            **({"without_assumed": True} if c.without_assumed else {}),
            **({} if c.meaning is None else {"meaning": _condition_meaning_json(c.meaning)}),
            "checked": c.checked,
            **({"robust": True, "robust_on": list(c.robust_on)} if c.robust else {}),
            "ignores": list(c.ignores),
            "reads": None if c.reads is None else list(c.reads),
            "nullable": None if c.nullable is None else list(c.nullable),
            **({} if c.depends is None else {"depends": list(c.depends)}),
            **({"ties": True} if c.ties else {}),
            "approx": c.approx,
            "needs": [needed_json(n) for n in c.needs],
            "counterexample": None
            if cx is None
            else {
                "text": str(cx),
                "tables": {t: _value(rows) for t, rows in cx.tables.items()},
                "output": _value(cx.output),
                "columns": {k: list(v) for k, v in cx.columns.items()},
            },
        },
    )


def checked(d: Mapping[str, Any]) -> Postcondition:
    from sverify.conditions import Postcondition
    from sverify.counterexample import Counterexample
    from sverify.report import ConditionMeaning

    p = d.get("properties") or {}
    [own] = ConditionMeaning._rows({"rows": [m]}, "rows") if (m := p.get("meaning")) else [None]
    cx = p.get("counterexample")
    return Postcondition(
        p["label"],
        # Proved by the checker: `pass`, or rule `lenses` (a proof the lenses
        # undo), which format 6 writes `pass` and later ones `fail` (#4936).
        d.get("kind") == "pass" or d.get("ruleId") == "lenses",
        p["value"],
        counterexample=None
        if cx is None
        else Counterexample(
            {t: [tuple(r) for r in rows] for t, rows in cx["tables"].items()},
            [tuple(r) for r in cx["output"]],
            dict(cx["columns"]),
        ),
        checked=p.get("checked", False),
        needs=_needs(p.get("needs")),
        ignores=tuple(p.get("ignores", ())),
        reads=None if p.get("reads") is None else tuple(p["reads"]),
        approx=p.get("approx", False),
        nullable=None if p.get("nullable") is None else tuple(p["nullable"]),
        # Unknown, as the checker's None, in a report written before #6009.
        depends=None if p.get("depends") is None else tuple(p["depends"]),
        ties=p.get("ties", False),
        detail=p.get("detail"),
        hash_of=None if p.get("hash_of") is None else tuple(p["hash_of"]),
        _profile_open=tuple(p.get("profile_open", ())),
        _profile_why=p.get("profile_why"),
        _raises=tuple(p.get("raises", ())),
        _open_measure=p.get("open_measure"),
        allowed=p.get("allowed", False),
        without_assumed=p.get("without_assumed", False),
        meaning=own,
        robust=p.get("robust", False),
        robust_on=tuple(p.get("robust_on", ())),
    )


# -- routes ---------------------------------------------------------------------


def meaning_json(m: Meaning) -> Json:
    """The verdict under an engine's own profile (`Report.meaning`), all of
    it: what a route reads of it (`open`, the portable verdict beside an
    engine's own) routes a report read back as the live one (#4949)."""
    return {
        "semantics": m.semantics,
        "verdict": m.verdict.value,
        "bases": dict(m.bases),
        "open": list(m.open),
        "any_value": list(m._any_value),
        "any_value_label": m._any_value_label,
        "portable_proved": m._portable,
    }


def _condition_meaning_json(r: ConditionMeaning) -> Json:
    return {
        "proved": r.proved,
        **({"tainted_by": list(r.tainted_by)} if r.tainted_by else {}),
        **({"without_assumed": True} if r.without_assumed else {}),
    }


def meaning(d: Mapping[str, Any]) -> Meaning:
    from sverify.report import Meaning, Verdict

    return Meaning(
        semantics=d["semantics"],
        verdict=Verdict(d["verdict"]),
        bases=dict(d.get("bases") or {}),
        open=tuple(d.get("open") or ()),
        _any_value=tuple(d.get("any_value") or ()),
        _any_value_label=d.get("any_value_label") or "",
        _portable=d.get("portable_proved"),
    )


def route_json(r: Route) -> Json:
    # The evidence's provenance (#1166), where the route has one: a report
    # written before it reads back as it was.
    cited = {
        k: v
        for k, v in (
            ("engine_facts", list(r.engine_facts)),
            ("theorems", list(r.theorems)),
            ("exact_run", list(r.exact_run)),
            ("probed_version", r.probed_version),
            ("issues", list(r.issues)),
            ("theorem_facts", list(r.theorem_facts)),
        )
        if v
    }
    return {
        "engine": r.engine,
        "taken": r.taken,
        "class": r.cls,
        "evidence": r.evidence,
        **cited,
        "semantics": r.semantics,
        "why": r.why,
        "deterministic": r.deterministic,
        # D70: only on a run that is on an unprobed version in the range.
        **({"unprobed_version": r.unprobed_version} if r.unprobed_version else {}),
        # #1130: the settings read, where the engine has any to read.
        **({"settings": dict(r.settings)} if r.settings else {}),
        "warnings": list(r.warnings),
        "shims": list(r.shims),
        # Only where the route writes shims: what each does.
        **({"shim_texts": list(r.shim_texts)} if r.shim_texts else {}),
        # #5230: only where the run keeps a check the reference leaves out.
        **({"kept_checks": list(r.kept_checks)} if r.kept_checks else {}),
        "failures": [dict(f) for f in r.failures],
        "lenses": None if r.lenses is None else lenses_json(r.lenses),
        "bound_proved": r.bound_proved,
        "reproducible": None if r.reproducible is None else lenses_json(r.reproducible),
        "rerun_evidence": r.rerun_evidence,
        "fallbacks": list(r.fallbacks),
        # F53's N11: how the engine read each input table, on a run.
        **({"read_routes": read_routes_json(r.read_routes)} if r.read_routes else {}),
        "needs": suggested_json(r.suggested),
    }


def read_routes_json(reads: Mapping[str, tuple[str, str]]) -> dict[str, dict[str, str]]:
    """`Route.read_routes` as JSON: each table's `route` and `why`."""
    return {t: {"route": route, "why": why} for t, (route, why) in reads.items()}


#: A route's keys before format 5, which named them as `Route`'s fields did
#: before 1.0 (#2345).
ROUTE_KEYS_4 = {
    "kind": "taken",
    "reason": "why",
    "facts": "engine_facts",
    "version": "probed_version",
    "proved_facts": "theorem_facts",
}


#: What a route line said of each shim before the checker's verdict gave the
#: texts (#3381): the Polars and Spark plugins' texts, and a key's own words for
#: any other. Read-only, for reports saved without `shim_texts`.
_OLD_SHIM_TEXTS = {
    "int_div_trunc": "integer division rewritten to truncate",
    "int_mod_trunc": "integer remainder rewritten to truncate",
    "avg_int_declared": "the mean of integers cast to its declared type",
    "round_half_away": "rounding rewritten to round half away from zero",
    "decimal_round_half_away": "decimal rounding rewritten to round half away from zero",
    "decimal_div_half_away": "decimal division rewritten to round half away from zero",
    "null_order": "NULLs sorted as the portable semantics sorts them",
    "substring from the slice": (
        "substring positions rewritten as the portable semantics reads them"
    ),
    "strpos from the split": "string positions counted in characters",
    "sum_empty_null": "a SUM of no rows written as NULL",
    "concat_empty_null": "a string_agg of no values written as NULL",
    "agg_nulls": "FIRST and LAST written to skip NULLs",
    "collect_nulls_empty": "an array_agg written without NULLs, and NULL for no values",
}


def _old_shim_texts(shims: Sequence[str]) -> tuple[str, ...]:
    """The texts an earlier version's route line gave `shims` ("where: key")."""
    keys = (s.split(": ", 1)[-1] for s in shims)
    return tuple(_OLD_SHIM_TEXTS.get(k, k.replace("_", " ")) for k in keys)


def route(d: Mapping[str, Any], fmt: int = FORMAT) -> Route:
    from sverify.routes import Route

    if fmt < 5:
        d = {ROUTE_KEYS_4.get(k, k): v for k, v in d.items()}

    def eq(key: str) -> Lenses | None:
        v = d.get(key)
        return None if v is None else lenses(v)

    return Route(
        d["engine"],
        d["taken"],
        _portable(d["semantics"], fmt < 4),
        d["why"],
        deterministic=d.get("deterministic", True),
        warnings=tuple(d.get("warnings", ())),
        failures=tuple(d.get("failures", ())),
        cls=d.get("class"),
        evidence=d.get("evidence"),
        engine_facts=tuple(d.get("engine_facts", ())),
        theorems=tuple(d.get("theorems", ())),
        exact_run=tuple(d.get("exact_run", ())),
        probed_version=d.get("probed_version"),
        unprobed_version=d.get("unprobed_version"),
        settings=tuple(sorted((d.get("settings") or {}).items())),
        issues=tuple(d.get("issues", ())),
        theorem_facts=tuple(d.get("theorem_facts", ())),
        shims=tuple(d.get("shims", ())),
        kept_checks=tuple(d.get("kept_checks", ())),
        shim_texts=(
            tuple(d["shim_texts"]) if "shim_texts" in d else _old_shim_texts(d.get("shims", ()))
        ),
        reproducible=eq("reproducible"),
        rerun_evidence=d.get("rerun_evidence"),
        fallbacks=tuple(d.get("fallbacks", ())),
        read_routes={t: (r["route"], r["why"]) for t, r in (d.get("read_routes") or {}).items()},
        lenses=eq("lenses") if "lenses" in d else eq("equivalence"),
        bound_proved=d.get("bound_proved"),
        suggested=suggested(d.get("needs")),
    )


# -- the report -----------------------------------------------------------------


def to_json(report: Report) -> Json:
    """`Report.to_json`, as a dict."""
    from sverify.conditions import label
    from sverify.report import black_boxes_json, proved_not_null

    return {
        "format": FORMAT,
        "sverify": VERSION,
        "proved": report._proved,
        "verdict": str(report.verdict),
        "summary": report._summary,
        "semantics": report.semantics,
        "engine_version": report.engine_version,
        "dialect": report._dialect,
        "on_inferred": report._on_inferred,
        "lenses": lenses_json(report.lenses),
        "deterministic": report.deterministic,
        "deterministic_exact": report._exact,
        "class_places": [dataclasses.asdict(t) for t in report._class_places],
        "rows": report.rows,
        "params": list(report._params),
        "context": _context_json(report),
        "requires": {t: list(labs) for t, labs in report.requires.items()},
        "inferred": {
            t: [
                {"label": label(c), "sql": str(c), "column": getattr(c, "column", None)} for c in cs
            ]
            for t, cs in report._inferred.items()
        },
        "ensures": [checked_json(c) for c in report.ensures],
        "issues": [issue_json(i) for i in report.issues],
        "assumed": [assumed_json(i) for i in report.assumed],
        "needs": [needed_json(n) for n in report.needs],
        "facts": {c: facts_json(f) for c, f in report.facts.items()},
        "not_null": proved_not_null(report),
        "no_facts": report._no_facts,
        "output": {k: str(v) for k, v in report.output.items()},
        "routes": {e: route_json(r) for e, r in report.routes.items()},
        "ties": {
            "places": [dataclasses.asdict(t) for t in report._tie_places],
            "needs": suggested_json(report.ties),
        },
        "dialect_differences": [dataclasses.asdict(d) for d in report.dialect_differences],
        "sql_front_ends": [dataclasses.asdict(r) for r in report.sql_front_ends],
        "rewrites": {
            "rules": list(report._rewrite_rules),
            "gate": report._run_gate,
            "runs": dict(report._run_gates),
            # Written only where there are proposals: a report without one
            # writes the format-6 shape it wrote before (#2245).
            **(
                {"proposals": [_proposal_json(p) for p in report._proposals]}
                if report._proposals
                else {}
            ),
        },
        "fk_joins": [list(j) for j in report._fk_joins],
        "implied": dict(report._implied),
        "transfer": None if report._transfer is None else [dict(f) for f in report._transfer],
        "floats_on": {e: list(ps) for e, ps in report._floats_on.items()},
        # The checker's verdicts its routes read (#1166): a report read back
        # routes as it did.
        "engines": report._engines,
        "sorted": report._sorted,
        "sequence_determined": report._sequence_determined,
        # `sverify` is the version that verified the plan, which writing the
        # report again keeps; null where the report read back did not say
        # (#4961). The top-level `sverify` is the version that wrote it.
        "checker": {"sverify": None, "generated_proofs": None, **report._checker},
        "depends": report._depends,
        # What a run checks on the data (#1863): a report read back prints the
        # same checks. `asof_max_pairs` is a key of the format that holds
        # nothing since #3824: an as-of join runs as the engine's own.
        "run_checks": {
            "margin": list(report._margin_checks),
            "asof": list(report._asof_checks),
            "asof_max_pairs": None,
        },
        "black_boxes": black_boxes_json(report.black_boxes),
        **({} if report.meaning is None else {"meaning": meaning_json(report.meaning)}),
        # Not in the printed report (ruling 692, D3). Left out where there is no check.
        **(
            {}
            if report._assumed_evidence is None
            else {"assumed_check": dict(report._assumed_evidence)}
        ),
        # The profile the verdict is under, where it is not the reference's
        # (ruling 375): a native run cites only its own engine's.
        **({} if report._profile == "reference" else {"verdict_profile": report._profile}),
    }


def from_json(data: str | Mapping[str, Any]) -> Report:
    """`Report.from_json`: see there."""
    from sverify._dialect import DialectDifference
    from sverify._plugins import Reading
    from sverify.conditions import Inferred
    from sverify.report import Report, TiePlace, black_boxes_from_json

    d = json.loads(data) if isinstance(data, str) else data
    fmt = d.get("format")
    if not isinstance(fmt, int) or fmt > FORMAT:
        raise ValueError(
            f"the report's JSON has format {fmt!r}, and this version of sverify reads "
            f"format {FORMAT}: upgrade sverify"
        )
    if fmt < OLDEST:
        wrote = "sverify 0.6 and 0.7 wrote" if fmt == 1 else "no release wrote"
        raise ValueError(
            f"the report's JSON has format {fmt}, which {wrote} and this version does not "
            f"read: verify the plan again with this version of sverify (format {FORMAT})"
        )
    said = _reply.saved_verdict(d, fmt)
    inferred: dict[str, list[Any]] = {}
    for t, cs in (d.get("inferred") or {}).items():
        out = []
        for c in cs:
            x = Inferred(c["sql"], c["label"])
            x.column = c.get("column")
            out.append(x)
        inferred[t] = out
    inferred_from = {
        n["label"]: issue(n["issue"]) for n in d.get("needs", []) if n.get("issue") is not None
    }
    issues = [issue(i) for i in d.get("issues", [])]
    ties = d.get("ties") or {}
    rewrites = _rewrites(d, fmt)
    output = _output(d.get("output") or {}, d.get("not_null") or ())
    report = Report(
        requires={t: list(labs) for t, labs in (d.get("requires") or {}).items()},
        ensures=[checked(c) for c in d.get("ensures", [])],
        facts=_facts(d.get("facts") or {}, output, d.get("not_null") or ()),
        _no_facts=d.get("no_facts"),
        deterministic=d.get("deterministic", True),
        # A report written before D48 has one level, the exact one.
        _exact=d.get("deterministic_exact", d.get("deterministic", True)),
        _class_places=[TiePlace(**t) for t in d.get("class_places", ties.get("places", []))],
        _windows_total=d.get("deterministic_exact", d.get("deterministic", True)),
        _tie_places=[TiePlace(**t) for t in ties.get("places", [])],
        issues=issues,
        _inferred=inferred,
        _implied=dict(d.get("implied") or {}),
        assumed=[issue(i, assumed=True) for i in d.get("assumed", [])],
        _assumed_evidence=dict(check) if (check := d.get("assumed_check")) else None,
        _params=list(d.get("params", [])),
        _context=_context_schema(d.get("context")),
        _context_bound=dict((d.get("context") or {}).get("bound", {})),
        _hints=list(dict.fromkeys(i.hint for i in issues if i.hint)),
        _rewrite_rules=list(rewrites["rules"]),
        _fk_joins=[(j[0], j[1], j[2], j[3], bool(j[4])) for j in d.get("fk_joins", [])],
        _run_gate=rewrites["gate"],
        _run_gates=dict(rewrites["runs"]),
        _proposals=_proposals(rewrites.get("proposals") or []),
        dialect_differences=tuple(DialectDifference(**x) for x in d.get("dialect_differences", [])),
        sql_front_ends=tuple(Reading(**x) for x in d.get("sql_front_ends", [])),
        rows=d.get("rows"),
        semantics=_portable(d.get("semantics", "portable"), fmt < 4),
        # A verdict is the reference's unless the document says otherwise: a
        # `semantics="duckdb"` report written before ruling 375 holds the
        # reference's, and no native run cites it.
        _profile=d.get("verdict_profile", "reference"),
        engine_version=d.get("engine_version"),
        # A report written before the name `lenses` calls them `equivalence`.
        lenses=lenses(lens) if (lens := d.get("lenses", d.get("equivalence"))) else _plan_bound(),
        _floats_on={e: list(ps) for e, ps in (d.get("floats_on") or {}).items()},
        _engines=d.get("engines"),
        _sorted=d.get("sorted"),
        _sequence_determined=d.get("sequence_determined", False),
        _checker=dict(d.get("checker") or {}),
        _depends=d.get("depends"),
        _margin_checks=list((d.get("run_checks") or {}).get("margin") or []),
        _asof_checks=list((d.get("run_checks") or {}).get("asof") or []),
        black_boxes=black_boxes_from_json(d.get("black_boxes")),
        # A report written before #4949 keeps no `meaning`.
        meaning=meaning(m) if (m := d.get("meaning")) else None,
        routes={e: route(r, fmt) for e, r in (d.get("routes") or {}).items()},
        _transfer=d.get("transfer"),
        output=output,
        _dialect=d.get("dialect", "ibis"),
        ties=suggested(ties.get("needs")),
        # 0.6 wrote "silent" for what is now "ignore".
        _on_inferred=_on_inferred(d.get("on_inferred")),
        _inferred_from=inferred_from,
    )
    report._settle_meaning()  # 0.12 and older wrote the checker's answer alone (#6326)
    holds = {"proved": report._proved, "verdict": str(report.verdict)}
    for key, was in said.items():
        if holds[key] != was:
            raise ValueError(
                f"the report's JSON says {key}: {json.dumps(was)}, and what it lists adds up to "
                f"{json.dumps(holds[key])}: the file was changed or cut after sverify wrote it"
            )
    return report


def _rewrites(d: Mapping[str, Any], fmt: int) -> Json:
    """The report's `rewrites` as format 6 writes it. Before format 6 it was
    the list of the checker's rule sentences with every rule on, beside a
    top-level `run_gate`, and no run's reason was written: where a gate kept
    the plan as written, no rule fired in a plan to run. Where no gate did,
    the rules read back are the checker's with every rule on, so they may
    name a rule that is off."""
    from sverify.report import _rule_ids

    if fmt >= 6:
        return d.get("rewrites") or {"rules": [], "gate": None, "runs": {}}
    gate = d.get("run_gate")
    rules = [] if gate is not None else _rule_ids(d.get("rewrites") or [])
    return {"rules": rules, "gate": gate, "runs": {}}


def _proposal_json(p: Proposal) -> Json:
    """A proposal in `rewrites.proposals`: its proposer and the checker's
    verdict, in the keys of `Confirmation` and of `--confirm`'s answer. The
    script and the plan stay out: both come from outside the trusted base."""
    v = p.verdict
    assert v is not None, "a recorded proposal has its verdict"
    return {
        "proposer": p.proposer,
        "code": v.code,
        "proved_by": list(v.proved_by),
        "reason": v.reason,
        "bound": v.bound,
    }


def _proposals(rows: Sequence[Mapping[str, Any]]) -> list[Proposal]:
    """`rewrites.proposals` read back: each `Proposal` with its verdict and
    neither its value nor its result."""
    from sverify._proposal import Confirmation, Proposal

    return [
        Proposal(
            r["proposer"],
            None,
            Confirmation(
                r["code"], tuple(r.get("proved_by") or ()), r.get("reason"), r.get("bound")
            ),
        )
        for r in rows
    ]


def _plan_bound() -> Lenses:
    from sverify.observation import PLAN_BOUND

    return PLAN_BOUND


def _output(types: Mapping[str, str], not_null: Collection[str]) -> dict[str, Any]:
    """The output's types, as Ibis types where Ibis reads them; the `not_null`
    columns are not nullable (a report written before #704 types them
    nullable)."""
    import ibis

    out: dict[str, Any] = {}
    for k, v in types.items():
        try:
            out[k] = ibis.dtype(v)
        except Exception:  # a type this Ibis does not read: keep the text
            out[k] = v
        else:
            out[k] = out[k].copy(nullable=False) if k in not_null else out[k]
    return out


__all__ = ["FORMAT", "from_json", "rule_id", "to_json"]


def _on_inferred(value: Any) -> Any:
    """A report's `on_inferred`: 0.6 wrote "silent" for what is now "ignore"."""
    if value in (None, "silent"):
        return "ignore"
    return value


def _context_json(report: Report) -> dict[str, Any] | None:
    """The context the plan reads (D80): its columns' Ibis types and the last
    run's binding; None where it reads none."""
    if report._context is None:
        return None
    import ibis.expr.datatypes as dt

    # A parameter's column keeps its nullability (`!int64`); the clock's are non-null.
    columns = {f.name: str(dt.dtype(f.type).copy(nullable=f.nullable)) for f in report._context}
    return {"columns": columns, "bound": dict(report._context_bound)}


def _context_schema(d: Mapping[str, Any] | None) -> pa.Schema | None:
    if not d:
        return None
    from sverify import _context

    return _context.schema(d["columns"]).to_pyarrow()
