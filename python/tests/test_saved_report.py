"""What a saved report says (#6007, #6009): each field written and read, for
each verdict, and no document reads back stronger than it was written."""

import dataclasses
import json
from pathlib import Path

import pytest

import sverify as sv
from sverify import report as R
from sverify import report_json as J
from sverify.conditions import Postcondition
from sverify.counterexample import Counterexample
from sverify.observation import Lenses
from sverify.routes import Route
from sverify.types import ConditionMeaning

HERE = Path(__file__).resolve().parent
SAVED = sorted((HERE / "formats").glob("*/report/*.json"))
STRENGTH = {"unproved": 0, "proved_with_checks": 1, "proved": 2}

NEED = R.Needed("t", "x", "<=", "5", "x <= 5", "x ≤ 5", "_.x <= 5", None, "x <= 5")
ISSUE = R.Issue("overflow", "x + 1", True, shown="x + 1")
SUM = R.Issue("SUM overflow", "sum(x)", True, column="x", shown="sum(x)", assumed=True)
PROVED = Postcondition("x > 0", True, "TRUE", allowed=True)
OPEN = Postcondition("x > 0", False, "TRUE or FALSE")
ROUTE = Route("duckdb", "native", "portable", "w", cls="exact")
#: An integer `+` under Substrait's semantics, as the checker answers it.
TRANSFER = {
    "group": "int.arith",
    "option": "overflow",
    "preferences": [],
    "reference": ["ERROR"],
    "substrait": ["ERROR", "SILENT", "SATURATE"],
}

#: A value other than the default for each field a report's JSON holds.
POSTCONDITION = {
    "label": "x > 1",
    "proved": False,
    "value": "TRUE or NULL",
    "counterexample": Counterexample({"t": [(1,)]}, [(2,)], {"t": ["x"], "": ["y"]}),
    "checked": True,
    "needs": (NEED,),
    "ignores": ("rows",),
    "reads": ("x",),
    "robust": True,
    "allowed": False,
    "without_assumed": True,
    "meaning": ConditionMeaning(False, ("o",)),
    "depends": ("floats",),
    "approx": True,
    "nullable": ("x",),
    "_open_measure": "m",
    "detail": "d",
    "hash_of": ("x",),
    "_profile_open": ("o",),
    "_profile_why": "w",
    "_raises": ("overflow",),
    "ties": True,
}
ISSUES = {
    "kind": "division by zero",
    "error": False,
    "hint": "h",
    "column": "y",
    "constant": True,
    "under_and_or": True,
    "_labels": ("x ≤ 5",),
    "shown": "s",
}
ROUTES = {
    "engine": "polars",
    "taken": None,
    "semantics": "duckdb",
    "why": "z",
    "deterministic": False,
    "warnings": ("w",),
    "failures": ({"a": 1},),
    "cls": "shim",
    "evidence": "proved",
    "shim_texts": ("t",),
    "reproducible": Lenses(rows="multiset"),
    "rerun_evidence": "tested",
    "read_routes": {"t": ("native", "w")},
    "fallbacks": ("f",),
    "lenses": Lenses(rows="multiset"),
    "bound_proved": True,
    "suggested": {"t": ["x"]},
    "engine_facts": ("f",),
    "theorems": ("t",),
    "exact_run": ("e",),
    "probed_version": "2.0.1",
    "unprobed_version": "2.0.2",
    "issues": (1,),
    "theorem_facts": ("f",),
    "settings": (("a", "b"),),
    "kept_checks": ("k",),
}
#: The fields the JSON leaves out on purpose, with what holds instead.
LEFT_OUT = {
    Postcondition: {
        "robust_on": "with `robust` alone (`test_robust_on_is_kept_with_robust`)",
        "_checker_ignores": "`ignores`, which the report made from it",
        "_inferred_used": "`needs`, which `verify` made from it",
        "condition": "code: its label",
    },
    R.Issue: {
        "expr": "`shown`, which every message prints",
        "needs": "their tables and labels",
        "suggested_requires": "code: `hint` and `needs`",
        "unconfirmed": "`hint`, which reading it settles",
        "assumed": "the list it is in",
        "_rests_on": "an issue its check covers has left the report",
        "_pending": "`hint`, which reading it settles",
    },
    Route: {"shims": "read with `shim_texts` (`test_shims_are_kept`)"},
}


def _again(write, read, value):
    return read(json.loads(json.dumps(write(value))))


def _cases():
    for base in (PROVED, OPEN):
        for name, value in POSTCONDITION.items():
            yield f"{base.proved}-{name}", J.checked_json, J.checked, base, name, value
    for name, value in ISSUES.items():
        yield f"issue-{name}", J.issue_json, J.issue, ISSUE, name, value
        if name not in ("kind", "error"):
            assumed = lambda d: J.issue(d, assumed=True)  # noqa: E731
            yield f"assumed-{name}", J.assumed_json, assumed, SUM, name, value
    for name, value in ROUTES.items():
        yield f"route-{name}", J.route_json, J.route, ROUTE, name, value


@pytest.mark.parametrize(
    ("write", "read", "base", "name", "value"), [pytest.param(*c[1:], id=c[0]) for c in _cases()]
)
def test_a_field_reads_back_as_it_was_written(write, read, base, name, value) -> None:
    said = dataclasses.replace(base, **{name: value})
    back = _again(write, read, said)
    assert getattr(back, name) == value
    for derived in ("reason", "message", "portable", "assumption", "rule"):
        assert getattr(back, derived, None) == getattr(said, derived, None), derived
    if isinstance(said, Route):
        assert str(back) == str(said)


@pytest.mark.parametrize(
    ("cls", "tried"),
    [(Postcondition, POSTCONDITION), (R.Issue, ISSUES), (Route, ROUTES)],
    ids=lambda x: getattr(x, "__name__", ""),
)
def test_every_field_is_kept_or_left_out_on_purpose(cls, tried) -> None:
    """A new field goes into the JSON and the table above, or says here why not."""
    fields = {f.name for f in dataclasses.fields(cls)}
    assert fields == set(tried) | set(LEFT_OUT[cls])
    assert not set(tried) & set(LEFT_OUT[cls])


def test_robust_on_is_kept_with_robust() -> None:
    said = dataclasses.replace(PROVED, robust=True, robust_on=("duckdb",))
    assert _again(J.checked_json, J.checked, said).robust_on == ("duckdb",)


def test_shims_are_kept() -> None:
    said = dataclasses.replace(ROUTE, cls="shim", shims=("s: k",), shim_texts=("t",))
    assert _again(J.route_json, J.route, said) == said


def test_an_assumed_issue_stays_an_error() -> None:
    back = _again(J.assumed_json, lambda d: J.issue(d, assumed=True), SUM)
    assert back.error and back.assumed and back.assumption == SUM.assumption


def _report(verdict: str) -> sv.Report:
    return sv.Report(
        requires={"t": ["x ≤ 5"]},
        ensures=[OPEN if verdict == "unproved" else PROVED],
        assumed=[SUM] if verdict == "proved_with_checks" else [],
        routes={"duckdb": ROUTE},
    )


@pytest.mark.parametrize("verdict", STRENGTH)
@pytest.mark.parametrize(
    "change",
    [
        {},
        {"issues": [ISSUE]},
        {"needs": True},
        {"_transfer": [TRANSFER], "semantics": "substrait"},
        {"_floats_on": {"duckdb": ["p"]}},
        {"_profile": None},
        {"_profile": "duckdb"},
        {"assumed": [SUM]},
        {"deterministic": False, "_exact": False},
    ],
    ids=lambda c: next(iter(c), "as it is"),
)
def test_a_verdict_reads_back_as_it_was_written(verdict, change) -> None:
    """Whatever a verdict rests on, on top of each verdict."""
    if "needs" in change:
        said = dataclasses.replace(
            _report(verdict), ensures=[dataclasses.replace(OPEN, value="TRUE", needs=(NEED,))]
        )
    else:
        said = dataclasses.replace(_report(verdict), **change)
    back = sv.Report.from_json(said.to_json())
    assert back.verdict == said.verdict
    assert back._verified == said._verified
    assert json.loads(back.to_json())["verdict"] == json.loads(said.to_json())["verdict"]


def _cuts(doc: dict):
    """`doc` with one key gone, or one entry of one list."""
    for key, value in doc.items():
        yield key, {k: v for k, v in doc.items() if k != key}
        if isinstance(value, list):
            for i in range(len(value)):
                yield f"{key}[{i}]", {**doc, key: value[:i] + value[i + 1 :]}


def _documents():
    for verdict in STRENGTH:
        yield pytest.param(json.loads(_report(verdict).to_json()), id=verdict)
    for path in SAVED:
        yield pytest.param(json.loads(path.read_text()), id=f"{path.parts[-3]}-{path.stem}")


@pytest.mark.parametrize("doc", _documents())
def test_no_cut_makes_a_saved_report_stronger(doc) -> None:
    """A document that lost a part is refused, or says no more than before."""
    said = doc["verdict"] if doc["format"] >= 3 else "proved" if doc["proved"] else "unproved"
    assert STRENGTH[sv.Report.from_json(doc).verdict.value] <= STRENGTH[said]
    for what, cut in _cuts(doc):
        try:
            back = sv.Report.from_json(cut)
        except (KeyError, TypeError, ValueError):
            continue
        assert STRENGTH[back.verdict.value] <= STRENGTH[said], what


def test_a_verdict_its_findings_deny_is_refused() -> None:
    doc = json.loads(_report("proved_with_checks").to_json())
    with pytest.raises(ValueError, match='says verdict: "proved_with_checks".*adds up to "proved"'):
        sv.Report.from_json({**doc, "assumed": []})
    with pytest.raises(ValueError, match="says verdict: null, not text"):
        sv.Report.from_json({**doc, "verdict": None})


def test_a_report_written_before_the_fields_reads() -> None:
    """`depends`, `ties` and `exact_run` are optional keys of format 7, written
    only where they say something."""
    doc = json.loads(_report("proved").to_json())
    assert not {"depends", "ties"} & set(doc["ensures"][0]["properties"])
    assert "exact_run" not in doc["routes"]["duckdb"]
    back = sv.Report.from_json(doc)
    assert back.ensures[0].depends is None and back.ensures[0].ties is False
    assert back.routes["duckdb"].exact_run == ()
