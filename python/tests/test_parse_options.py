"""The parser reads a call's options as the plan states them (#1484).

`Write.roundtrips` (the CLI's own check) shows `parse (write r) = r`: the
writer loses nothing. It says nothing about whether `parse` reads the input
JSON faithfully, and a name-level comparison of a plan with its written form
is noise, since the writer rewrites calls (`gt` to `lt`, `is_not_null` to
`not(is_null)`, `between` to `not`/`lt`). What the JSON side can check without
a second parser is each option: for a call of every function that reads
options, and every option value Substrait's YAMLs or the model name, the checker
either refuses the plan or writes the value back; a value the parser reads as
another one shows as a collapse, two values written alike while a third is
written apart.
"""

import collections
import json
import subprocess

import ibis
import pytest

from sverify._checker import checker_path
from sverify._unsupported import UnsupportedError
from sverify.engine import written_plan
from sverify.ibis_substrait import to_substrait
from sverify_dev.coverage import CASES

CALLS = ("scalarFunction", "aggregateFunction", "windowFunction")


def walk(x):
    if isinstance(x, dict):
        yield x
        for v in x.values():
            yield from walk(v)
    elif isinstance(x, list):
        for v in x:
            yield from walk(v)


def names(plan: dict) -> dict[int, str]:
    return {
        e["extensionFunction"]["functionAnchor"]: e["extensionFunction"]["name"].split(":")[0]
        for e in plan.get("extensions", [])
        if "extensionFunction" in e
    }


def calls(plan: dict) -> list[tuple[str, dict]]:
    """Every call of the plan, with its function's name."""
    by_anchor = names(plan)
    return [
        (by_anchor.get(f["functionReference"], "?"), f)
        for node in walk(plan.get("relations"))
        for key in CALLS
        if (f := node.get(key)) is not None
    ]


def stated(plan: dict) -> collections.Counter:
    """The options the plan's calls state: (function, option, preference) counts."""
    return collections.Counter(
        (name, o["name"], tuple(o.get("preference", [])))
        for name, f in calls(plan)
        for o in f.get("options", [])
    )


def checker_options() -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """The options each function reads (any of its constructors), and the
    values each option has (the model's and the YAMLs')."""
    exe = str(checker_path())
    functions = json.loads(
        subprocess.run([exe, "--functions"], capture_output=True, text=True, check=True).stdout
    )
    options = json.loads(
        subprocess.run([exe, "--options"], capture_output=True, text=True, check=True).stdout
    )["options"]
    # Options with no Substrait name are sverify's own: a plan cannot state them.
    options = [o for o in options if o["substrait"] is not None]
    ident = {o["id"]: o for o in options}
    reads: dict[str, set[str]] = collections.defaultdict(set)
    for fn in functions:
        for opt in fn["options"]:
            if opt in ident:
                reads[fn["name"]].add(ident[opt]["substrait"])
    values = {
        o["substrait"]: set(o["core"]) | {e[0] for e in o["extra"]} | set(o["yaml"])
        for o in options
    }
    return reads, values


def base_calls() -> dict[tuple[str, str], tuple[dict, int]]:
    """One call of each function and output kind, from the plans of the
    coverage cases, with the plan the checker writes for it."""
    found: dict[tuple[str, str], tuple[dict, int]] = {}
    for case in CASES:
        try:
            plan = json.loads(written_plan(json.dumps(to_substrait(case.build()))))
            written_plan(json.dumps(plan))  # one with `greatest` is no front end's (#5905)
        except Exception:  # noqa: BLE001 - a case the producer or the checker refuses
            continue
        for index, (name, f) in enumerate(calls(plan)):
            kind = next(iter(f.get("outputType", {"?": 0})))
            found.setdefault((name, kind), (plan, index))
    return found


def collapses(written: dict[str, str], default: str) -> list[list[str]]:
    """The accepted values the checker writes alike while it writes another
    apart, and the values written as the base call when more than one is: the
    parser reads them as one value. `default` is the base call as written (it
    may state the option itself), which at most one value can stand for."""
    groups = collections.defaultdict(list)
    for value, text in written.items():
        groups[text].append(value)
    out = [vs for vs in groups.values() if len(vs) > 1] if len(groups) > 1 else []
    as_default = [v for v, text in written.items() if text == default]
    return out + ([as_default] if len(as_default) > 1 and as_default not in out else [])


#: Triples (function, output kind, option) whose option changes nothing: the
#: choice of `on_domain_error` for an integer `power` is `any` (`Options.lean`,
#: group `int.pow`; the producer states no output type on it, kind `?`), so
#: every value is accepted and written as the base call. The float `power` is
#: not in the set: there the option matters.
NO_EFFECT = {("power", "?", "on_domain_error")}


def test_a_collapse_is_two_values_written_alike_beside_another():
    assert collapses({"A": "x", "B": "x", "C": "y"}, "z") == [["A", "B"]]
    assert collapses({"A": "x", "B": "y", "C": "z"}, "w") == []
    # An option the call does not read: every value is written alike.
    assert collapses({"A": "x", "B": "x"}, "w") == []
    # Two values read as the default, with two values only.
    assert collapses({"A": "d", "B": "d"}, "d") == [["A", "B"]]
    assert collapses({"A": "d", "B": "y"}, "d") == []


def with_option(plan: dict, index: int, option: str, value: str) -> dict:
    """The plan with its `index`-th call stating `option` as `[value]`."""
    out = json.loads(json.dumps(plan))
    f = calls(out)[index][1]
    f["options"] = [o for o in f.get("options", []) if o["name"] != option] + [
        {"name": option, "preference": [value]}
    ]
    return out


def test_every_option_value_is_refused_or_written_back():
    """What it checks: of the values of an option a call reads, those the
    checker accepts are written as different plans, at most one of them as the
    plan without the option (the default), and a value the written plan states
    is stated as itself. What it cannot see: an option with one accepted value
    (the others refused: most options, 44 of 65 triples of function, kind and
    option), an option the writer drops while the plan differs from the default
    (the writer rewrites some calls, `divide` with `NULL` for one), and a value
    the parser reads as another in a way the written plan does not show."""
    reads, values = checker_options()
    wrong, accepted = [], 0
    calls_ = base_calls()
    # The coverage cases reach most of the functions that read options.
    assert len({n for n, _ in calls_} & set(reads)) >= 30
    for (name, kind), (plan, index) in sorted(calls_.items()):
        default = json.dumps(json.loads(written_plan(json.dumps(plan))), sort_keys=True)
        for option in sorted(reads.get(name, ())):
            written: dict[str, str] = {}
            for value in sorted(values.get(option, ())):
                try:
                    out = written_plan(json.dumps(with_option(plan, index, option, value)))
                except UnsupportedError:
                    continue
                accepted += 1
                written[value] = json.dumps(json.loads(out), sort_keys=True)
                # A value the plan states is written back as itself.
                for (_, o, pref), _ in (stated(json.loads(out)) - stated(plan)).items():
                    if o == option and pref != (value,):
                        wrong.append(f"{name}({kind}) {option}={value} is written as {pref}")
            if (name, kind, option) not in NO_EFFECT:
                wrong += [
                    f"{name}({kind}) {option}: {vs} are written alike"
                    for vs in collapses(written, default)
                ]
    assert accepted
    assert not wrong, "\n".join(wrong)


T = ibis.table({"k": "int64", "t": "int64", "v": "int64"}, name="t")


def window_plan(expr: ibis.Value | None = None) -> dict:
    """A window over `t`: by default a sum of the row and the two before it."""
    if expr is None:
        expr = T.v.sum().over(group_by=T.k, order_by=T.t, rows=(-2, 0))
    return json.loads(json.dumps(to_substrait(T.mutate(w=expr))))


def only(plan: dict, key: str) -> dict:
    """The plan's one message under `key`."""
    [found] = [node[key] for node in walk(plan["relations"]) if key in node]
    return found


def refusal(plan: dict) -> str:
    with pytest.raises(UnsupportedError) as refused:
        written_plan(json.dumps(plan))
    return str(refused.value)


TWO = {"literal": {"i64": "2"}}
SCALE = {"@type": "type.googleapis.com/acme.Scale"}


@pytest.mark.parametrize("bound", ["preceding", "following"])
@pytest.mark.parametrize("fields", [{"offsetExpr": TWO}, {"offset": "1", "offsetExpr": TWO}])
def test_a_frame_bounds_offset_expression_is_refused(bound, fields):
    """#6406: it was read as an offset of 0, so a wide frame was proved to be a narrow one."""
    plan = window_plan()
    only(plan, "windowFunction")["lowerBound"] = {bound: fields}
    assert "a frame bound: the field 'offsetExpr' is not supported" in refusal(plan)


@pytest.mark.parametrize("bound", ["currentRow", "unbounded"])
def test_a_bound_without_an_offset_takes_no_field(bound):
    plan = window_plan()
    only(plan, "windowFunction")["lowerBound"] = {bound: {"offset": "2"}}
    assert "a frame bound: the field 'offset' is not supported" in refusal(plan)


def test_a_frame_bound_of_two_kinds_is_refused():
    plan = window_plan()
    only(plan, "windowFunction")["lowerBound"] = {"preceding": {"offset": "2"}, "currentRow": {}}
    assert "a frame bound: the field 'preceding' is not supported" in refusal(plan)


def test_a_bound_without_an_offset_is_zero_rows_away():
    """Protobuf's JSON leaves out a zero."""
    here, zero = window_plan(), window_plan()
    only(here, "windowFunction")["lowerBound"] = {"currentRow": {}}
    only(zero, "windowFunction")["lowerBound"] = {"preceding": {}}
    assert written_plan(json.dumps(here)) == written_plan(json.dumps(zero))


#: One message of each kind that the parser reads whole, and what the refusal calls it.
WHOLE = {
    "windowFunction": "a window function",
    "sorts": "a sort field",
    "project": "a relation 'project'",
    "read": "a relation 'read'",
}


@pytest.mark.parametrize("message", WHOLE)
def test_an_unknown_field_is_refused(message):
    """A field of a later Substrait is one that the parser doesn't read (#6406)."""
    plan = window_plan()
    node = next(n[message] for n in walk(plan["relations"]) if message in n)
    (node[0] if isinstance(node, list) else node)["laterField"] = 1
    assert f"{WHOLE[message]}: the field 'laterField' is not supported" in refusal(plan)


def test_a_sort_by_a_comparison_function_is_refused():
    plan = json.loads(json.dumps(to_substrait(T.order_by(T.k))))
    [key] = only(plan, "sort")["sorts"]
    del key["direction"]
    key["comparisonFunctionReference"] = 7
    assert "a sort field: the field 'comparisonFunctionReference'" in refusal(plan)


@pytest.mark.parametrize("call", ["windowFunction", "measure"])
def test_a_phase_with_an_intermediate_state_is_refused(call):
    summed = json.loads(json.dumps(to_substrait(T.group_by("k").agg(s=T.v.sum()))))
    plan = window_plan() if call == "windowFunction" else summed
    f = next(f for _, f in calls(plan)) if call == "windowFunction" else only(plan, "measures")[0]
    f = f.get("measure", f)
    before = written_plan(json.dumps(plan))
    for whole in ("AGGREGATION_PHASE_INITIAL_TO_RESULT", "AGGREGATION_PHASE_UNSPECIFIED"):
        f["phase"] = whole
        assert written_plan(json.dumps(plan)) == before
    f["phase"] = "AGGREGATION_PHASE_INITIAL_TO_INTERMEDIATE"
    assert "unsupported aggregation phase" in refusal(plan)


def test_a_window_argument_that_is_no_value_is_refused():
    plan = window_plan()
    only(plan, "windowFunction")["arguments"].insert(0, {"enum": "SAMPLE"})
    assert "takes values only" in refusal(plan)


@pytest.mark.parametrize(
    "expr",
    [
        ibis.row_number().over(order_by=T.t),
        T.v.lag().over(order_by=T.t),
        T.v.first().over(order_by=T.t),
        T.v.sum().over(order_by=T.t),
    ],
    ids=["row_number", "lag", "first", "sum"],
)
def test_a_window_functions_unknown_option_is_refused(expr):
    plan = window_plan(expr)
    only(plan, "windowFunction")["options"] = [{"name": "later_option", "preference": ["YES"]}]
    assert "later_option" in refusal(plan)


def test_a_consistent_partition_window_is_refused():
    plan = window_plan()
    root = plan["relations"][0]["root"]
    root["input"] = {"consistentPartitionWindow": {"input": root["input"], "windowFunctions": []}}
    assert "unsupported relation" in refusal(plan)


@pytest.mark.parametrize("place", ["relation", "common", "plan", "table"])
def test_an_enhancement_is_refused_and_a_hint_is_not(place):
    """An enhancement changes what the plan means; an optimization doesn't."""
    plan = window_plan()
    before = written_plan(json.dumps(plan))
    relation = next(n["project"] for n in walk(plan["relations"]) if "project" in n)
    table = next(n["namedTable"] for n in walk(plan["relations"]) if "namedTable" in n)
    common = relation.setdefault("common", {})
    at = {"relation": relation, "common": common, "plan": plan, "table": table}[place]
    key = "advancedExtensions" if place == "plan" else "advancedExtension"
    at[key] = {"optimization": [SCALE]}
    assert written_plan(json.dumps(plan)) == before
    at[key] = {"enhancement": SCALE}
    assert "the field 'enhancement' is not supported" in refusal(plan)


@pytest.mark.parametrize(
    ("urns", "refused"),
    [
        ([{"extensionUrnAnchor": 1, "urn": "extension:com.acme:weird"}], True),
        ([{"extensionUrnAnchor": 1, "urn": "extension:io.substrait:functions_arithmetic"}], False),
        ([{"extensionUrnAnchor": 2, "urn": "extension:com.acme:weird"}], False),
        ([], False),
    ],
    ids=["foreign", "standard", "dangling", "missing"],
)
def test_a_function_under_a_foreign_extension_is_refused(urns, refused):
    """The checker reads a function by its name, unless the plan declares it under another
    producer's URN (#6433, ruling 638 R3 and R4)."""
    t = ibis.table({"a": "int64", "b": "int64"}, name="t")
    plan = json.loads(json.dumps(to_substrait(t.select(s=t.a + t.b))))
    plan["extensionUrns"] = urns
    for x in plan["extensions"]:
        x["extensionFunction"]["extensionUrnReference"] = 1
    if refused:
        assert "com.acme:weird" in refusal(plan) and "add" in refusal(plan)
    else:
        written_plan(json.dumps(plan))
