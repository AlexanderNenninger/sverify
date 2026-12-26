"""The route of every coverage case is as pinned (#1071, ruling 257 Q1).

`sverify_dev.route_pins` pins `Report.route(engine)` for each, by default and with each rerun
required (`route_pins.RERUNS`: multiset, strict sequence, a tolerance on doubles), in
`tests/route_pins.json`: the class, evidence, shims, refusal kinds and rerun evidence, or the
exception a route raises (`route_pins.pin`). The catalogue's queries are pinned in its ledger and
checked by `test_catalogue.py`. Moving the route's decision into the checker leaves every line as
it is, or each change is listed in the pull request. Each engine is its own test, in its own CI
job (the Spark one runs under `backend("spark")`); a recorded case and engine that is missing now
fails. Regenerate with `python -m sverify_dev.route_pins --write` and review the diff.
"""

import json
import re
import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path
from types import FrameType
from typing import Any

import pytest

from _engines import PROFILED
from _repo import ROOT, needs_repo

pytestmark = needs_repo

ENGINES_SRC = ROOT / "engines"


@pytest.mark.parametrize("engine", PROFILED)
def test_every_route_is_as_pinned(engine: str) -> None:
    from sverify import _engines
    from sverify_dev import route_pins

    assert engine in _engines.SUPPORTED, f"{engine} is not installed: its pins cannot be checked"
    record = json.loads(route_pins.PINS.read_text())
    now = route_pins.coverage_pins((engine,))
    assert set(now) == set(record), "a coverage case was added or removed: re-record the pins"
    changed = []
    for ident, per in now.items():
        if "verify" in record[ident] or "verify" in per:
            if record[ident] != per:
                changed.append(f"{ident}: verify")
            continue
        if engine not in record[ident]:
            changed.append(f"{ident} on {engine}: no longer recorded")
        elif record[ident][engine] != per[engine]:
            changed.append(f"{ident} on {engine}")
    assert not changed, "routes changed: " + "; ".join(changed[:20])


def test_epsilon_names_every_double_output_of_every_plan() -> None:
    """#2573: over every catalogue query and coverage case that verifies, the checker's `ε`
    names each double output column (zero where every engine computes it exactly, no bound where
    it cannot bound it), so an unhandled shape never reads as exact."""
    from sverify_dev import route_pins

    missing = []
    for ident, report in route_pins._reports():
        if isinstance(report, str):
            continue
        doubles = {c for c, t in report.output.items() if t.is_floating()}
        if not doubles <= set(report._epsilon or {}):
            missing.append(f"{ident}: {sorted(doubles - set(report._epsilon or {}))}")
    assert not missing, "; ".join(missing)


def test_every_option_a_catalogue_plan_reads_has_a_rerun_statement() -> None:
    """Ruling 291: each engine's entry states what two runs give at every engine × option ×
    group a catalogue query or coverage case reads, so the rerun check refuses none of them
    for lack of a statement (`rerun_unknown`). The checker answers for every engine with a
    profile, installed or not."""
    from sverify import routes
    from sverify_dev import route_pins

    missing = set()
    for ident, report in route_pins._reports():
        if isinstance(report, str):
            continue
        for engine in ("duckdb", "polars", "spark"):
            rerun = (routes.verdict(report, engine) or {}).get("rerun") or {}
            for p in rerun.get("problems", ()):
                if p.get("code") == "rerun_unknown":
                    missing.add((engine, p.get("group"), p["option"], ident))
    assert not missing, "no rerun statement: " + "; ".join(
        f"{e} {g or '-'}.{o} ({i})" for e, g, o, i in sorted(missing, key=str)[:30]
    )


#: The hooks that are no function of a writer, with the plan functions that reach them.
INLINE = {
    "date_bin": {"date_bin"},
    "replace": {"replace"},
    "collated": {"upper", "lower"},
    "regex_match": {"regexp_match"},
}
#: What a hook writes as the engine's own call or as a generated template, by the name it is
#: called with: only the rest of its functions is a rendering.
OWN = {
    ("polars", "string"): {"str_concat", "starts_with", "ends_with", "strpos"},
    ("polars", "higher_order"): {"transform", "filter"},
}


def _hooks(engine: str) -> set[str]:
    """The hooks of the engine's renderings (`Lowering.<engine>Renderings`) but the named
    exceptions, which the report states by themselves."""
    from sverify.engine import run_checker

    code, out, err = run_checker(("--lowering-table",), "")
    assert code == 0, err
    rows = json.loads(out)[f"{engine}_renderings"]
    return {h for r in rows if not r["exception"] for h in r["hook"].split(", ")}


def _called(engine: str, hooks: set[str], write: Callable[[], object]) -> set[str]:
    """The hooks that sverify's code calls while `write` runs."""
    seen: set[str] = set()

    def profile(frame: FrameType, event: str, _arg: object) -> None:
        code = frame.f_code
        if (
            event == "call"
            and code.co_name in hooks
            and "sverify" in code.co_filename
            and frame.f_locals.get("name") not in OWN.get((engine, code.co_name), ())
        ):
            seen.add(code.co_name)

    before = sys.getprofile()
    sys.setprofile(profile)
    try:
        write()
    finally:
        sys.setprofile(before)
    return seen


def _reached(engine: str, report: Any, hooks: set[str]) -> set[str]:
    """The hooks reached by writing the report's plan for the engine, as written and as the
    checker rewrites it: its SQL, or Polars's translation over empty tables."""
    from sverify._plugins import plugins
    from sverify._run_schema import empty_inputs

    runner = plugins()[engine].runner
    taken = report.route(engine).taken
    found: set[str] = set()
    for rewrite in (False, True):
        plan = report._plan_to_run(taken, checked=rewrite, engine=engine)
        parsed = json.loads(plan)
        names = {e["extensionFunction"]["name"] for e in parsed.get("extensions", ())}
        found |= {h for h, fns in INLINE.items() if h in hooks and fns & names}
        if plugins()[engine].dialect is None:
            assert runner is not None and runner.refuse_plan is not None
            refuse, tables = runner.refuse_plan, empty_inputs(parsed)
            assert tables is not None, "the plan declares no types"
            found |= _called(engine, hooks, partial(refuse, parsed, tables))
        else:
            found |= _called(engine, hooks, partial(report.to_sql, engine, optimize=rewrite))
    return found


@pytest.mark.parametrize("engine", PROFILED)
def test_a_plan_written_by_a_rendering_is_not_proved(engine: str) -> None:
    """Ruling 576, amendment B: over every catalogue query and coverage case, a plan whose
    writer calls a rendering's hook is labelled tested on the engine. The checker tells it from
    the plan's functions and the kinds of their operands (`LoweredEntry.rendered`), the test
    from the calls the writer makes. A decimal compared with NULL is among the plans."""
    import ibis

    import sverify as sv
    from sverify_dev import route_pins

    hooks = _hooks(engine)
    source = "\n".join(
        p.read_text()
        for d in (Path(sv.__file__).parent, *(ENGINES_SRC / engine / "src").iterdir())
        for p in d.rglob("*.py")
    )
    assert not {h for h in hooks if not re.search(rf"def {h}\(", source)} - set(INLINE)

    t = ibis.table({"d": "decimal(10, 2)"}, name="t")
    null = ibis.null("decimal(10, 2)")
    extra = [
        (f"decimal and NULL, {n}", sv.verify(t.select(x=x), counterexamples=0))
        for n, x in (("=", t.d == null), ("<", t.d < null), ("> NULL", null < t.d))
    ]
    reached: set[str] = set()
    wrong = []
    for ident, report in [*route_pins._reports(), *extra]:
        if isinstance(report, str) or (route := report.route(engine)).refused:
            continue
        found = _reached(engine, report, hooks)
        reached |= found
        if found and route.evidence == "proved":
            wrong.append(f"{ident}: {', '.join(sorted(found))}")
    assert reached, "no plan reaches a hook: the test records nothing"
    assert not wrong, f"proved on {engine}, though written by hand: " + "; ".join(wrong)
