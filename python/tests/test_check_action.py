"""The `sverify check` action (`distribution/github-action/`, #770): the SARIF merge it takes from
sverify, and its summary of the proved dbt tests."""

import importlib.util

import pytest

from _repo import ROOT, needs_repo
from sverify.cli._formats import merge_sarif as merge


def script(name):
    path = ROOT / "distribution" / "github-action" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def log(rules, results):
    return {
        "version": "2.1.0",
        "runs": [
            {
                "tool": {"driver": {"name": "sverify", "rules": [{"id": r} for r in rules]}},
                "results": [{"ruleId": r} for r in results],
            }
        ],
    }


def test_the_runs_merge_into_one_with_the_union_of_rules():
    out = merge([log(["a", "b"], ["a"]), log(["b", "c"], ["b", "c"])])
    (run,) = out["runs"]
    assert [r["id"] for r in run["tool"]["driver"]["rules"]] == ["a", "b", "c"]
    assert [r["ruleId"] for r in run["results"]] == ["a", "b", "c"]


def test_one_log_stays_as_it_is():
    one = log(["a"], ["a"])
    assert merge([one]) == log(["a"], ["a"])


def test_each_result_points_at_its_rule_in_the_merged_list():
    # sverify-dbt writes `ruleIndex`; after the union a rule's place can change.
    dbt = log(["may_be_false", "needs"], ["needs"])
    dbt["runs"][0]["results"][0]["ruleIndex"] = 1
    (run,) = merge([log(["needs"], ["needs"]), dbt])["runs"]
    rules = [r["id"] for r in run["tool"]["driver"]["rules"]]
    assert rules[run["results"][1]["ruleIndex"]] == "needs"


@needs_repo
def test_the_summary_counts_the_proved_selector_only(tmp_path):
    pytest.importorskip("yaml")
    selectors = tmp_path / "selectors.yml"
    selectors.write_text(
        "selectors:\n"
        "- name: mine\n  definition: {method: fqn, value: x}\n"
        "- name: sverify_proved\n  definition:\n    union:\n"
        "    - intersection: [{method: resource_type, value: test}, {method: fqn, value: p.t1}]\n"
        "    - intersection: [{method: resource_type, value: test}, {method: fqn, value: p.t2}]\n",
        encoding="utf-8",
    )
    proved = script("dbt_summary").proved
    assert proved(str(selectors)) == ["p.t1", "p.t2"]
    assert proved(str(tmp_path / "missing.yml")) == []
    # sverify-dbt 0.10's shape, which the action meets when it runs that release.
    selectors.write_text(
        "selectors:\n- name: sverify_proved\n  definition:\n    union:\n"
        "    - {method: fqn, value: p.t1}\n",
        encoding="utf-8",
    )
    assert proved(str(selectors)) == ["p.t1"]


@needs_repo
def test_the_action_counts_a_selector_only_where_this_check_wrote_it():
    """A selectors file left by an earlier check is not summarised after a
    check that stopped before writing one (#4270)."""
    step = (ROOT / "distribution" / "github-action" / "action.yml").read_text()
    checked = step.index('sverify-dbt check "$target"')
    added = step.index('selectors+=("$target/selectors.yml")')
    assert checked < added
    assert '[ "$target/selectors.yml" -nt "$parts/dbt-$n.started" ]' in step[checked:added]
