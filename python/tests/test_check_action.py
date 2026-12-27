"""The `sverify check` action (`distribution/github-action/`, #770): the SARIF merge it takes from
sverify, and its summary of the proved dbt tests."""

import importlib.util
import json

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


@needs_repo
def test_a_dbt_project_that_does_not_compile_fails_its_own_target_only(tmp_path):
    """The check step's loop (Q60, Q61, Q62): `dbt` fails on one project, the next is
    still checked and the logs merge, the exit is 8; each compile writes to a directory
    of its own, with `--full-refresh`, and `sverify-dbt` reads that one."""
    import os
    import stat
    import subprocess
    import sys

    yaml = pytest.importorskip("yaml")
    steps = yaml.safe_load((ROOT / "distribution/github-action/action.yml").read_text())["runs"][
        "steps"
    ]
    (run,) = (s["run"] for s in steps if s.get("id") == "check")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in {
        "dbt": 'echo "dbt $*" >> "$CALLS"\ncase "$*" in *bad*) exit 1;; esac',
        "sverify-dbt": 'echo "sverify-dbt $*" >> "$CALLS"\n'
        'echo \'{"version":"2.1.0","runs":[{"tool":{"driver":{"name":"x"}},"results":[]}]}\'',
        "python": f'exec "{sys.executable}" "$@"',
    }.items():
        (bin_dir / name).write_text(f"#!/bin/bash\n{body}\n")
        (bin_dir / name).chmod(stat.S_IRWXU)
    for project in ("bad", "good"):
        (tmp_path / project).mkdir()
        (tmp_path / project / "dbt_project.yml").touch()
    (tmp_path / "good" / "target").mkdir()
    (tmp_path / "good" / "target" / "catalog.json").write_text('{"nodes": {}}')
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "CALLS": str(tmp_path / "calls.log"),
        "TARGETS": "bad good",
        "TIMEOUT": "10",
        "REQUIRE_PROVED": "false",
        "SARIF_FILE": "out.sarif",
        "PROFILES_DIR": "",
        "SELECTORS": "false",
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    done = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", run],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    calls = (tmp_path / "calls.log").read_text().splitlines()
    assert done.returncode == 8, done.stdout + done.stderr
    assert "could not compile bad" in done.stdout
    assert (tmp_path / "out.sarif").is_file()
    (compile_good,) = (c for c in calls if " compile " in c and "good" in c)
    (check_good,) = (c for c in calls if c.startswith("sverify-dbt check good"))
    assert "--full-refresh" in compile_good
    target = compile_good.split("--target-path ")[1].split()[0]
    assert f"--target-path {target}" in check_good
    # The catalog `dbt docs generate` wrote comes along: seeds take their types from it.
    assert (__import__("pathlib").Path(target) / "catalog.json").read_text() == '{"nodes": {}}'


EMPTY_LOG = {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "x"}}, "results": []}]}


def _run_check(tmp_path, targets, *, stale=False):
    """The check step over dbt projects named `targets`: `bad` fails to compile, `good` is
    checked. Returns the finished process; the SARIF is `out.sarif`, the step's outputs
    `output`."""
    import os
    import stat
    import subprocess
    import sys

    yaml = pytest.importorskip("yaml")
    steps = yaml.safe_load((ROOT / "distribution/github-action/action.yml").read_text())["runs"][
        "steps"
    ]
    (run,) = (s["run"] for s in steps if s.get("id") == "check")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, body in {
        "dbt": 'case "$*" in *bad*) exit 1;; esac',
        "sverify-dbt": "echo '" + json.dumps(EMPTY_LOG) + "'",
        "python": f'exec "{sys.executable}" "$@"',
    }.items():
        (bin_dir / name).write_text(f"#!/bin/bash\n{body}\n")
        (bin_dir / name).chmod(stat.S_IRWXU)
    for project in ("bad", "good"):
        (tmp_path / project).mkdir(exist_ok=True)
        (tmp_path / project / "dbt_project.yml").touch()
    if stale:
        (tmp_path / "out.sarif").write_text('{"stale": true}')
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "TARGETS": targets,
        "TIMEOUT": "10",
        "REQUIRE_PROVED": "false",
        "SARIF_FILE": "out.sarif",
        "PROFILES_DIR": "",
        "SELECTORS": "false",
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    return subprocess.run(
        ["bash", "-eo", "pipefail", "-c", run],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )


@needs_repo
def test_no_valid_sarif_leaves_no_file_to_upload(tmp_path):
    """A check that produced no SARIF doesn't leave an earlier run's file at `sarif-file`, and
    names no file in its outputs (#6006): the upload step takes its file from the output."""
    done = _run_check(tmp_path, "bad", stale=True)
    assert done.returncode == 8, done.stdout + done.stderr
    assert not (tmp_path / "out.sarif").exists()
    assert "sarif-file=" not in (tmp_path / "output").read_text()


@needs_repo
def test_a_written_sarif_is_named_in_the_outputs_and_uploaded_from_there(tmp_path):
    import yaml

    done = _run_check(tmp_path, "bad good", stale=True)
    assert done.returncode == 8, done.stdout + done.stderr
    assert '"stale"' not in (tmp_path / "out.sarif").read_text()
    assert "sarif-file=out.sarif" in (tmp_path / "output").read_text()
    action = yaml.safe_load((ROOT / "distribution/github-action/action.yml").read_text())
    (upload,) = (s for s in action["runs"]["steps"] if s.get("name") == "Upload the SARIF")
    assert "steps.check.outputs.sarif-file" in upload["if"]
    assert upload["with"]["sarif_file"] == "${{ steps.check.outputs.sarif-file }}"
    assert action["outputs"]["sarif-file"]["value"] == "${{ steps.check.outputs.sarif-file }}"


@needs_repo
@pytest.mark.parametrize(
    ("version", "pin"),
    [("", ""), ("latest", ""), ("0.11.0", "==0.11.0")],
    ids=["empty on a branch", "latest", "a version"],
)
def test_the_install_steps_pin_what_the_version_input_names(tmp_path, version, pin):
    """The three cases of `version:` (#4960): the default (a release tag's own
    version, or empty on a branch), `latest`, and a number. Both the sverify
    and the sverify-dbt install take it."""
    import os
    import stat
    import subprocess

    yaml = pytest.importorskip("yaml")
    steps = yaml.safe_load((ROOT / "distribution/github-action/action.yml").read_text())["runs"][
        "steps"
    ]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "python").write_text('#!/bin/bash\necho "$@" >> "$CALLS"\n')
    (bin_dir / "python").chmod(stat.S_IRWXU)
    (tmp_path / "proj").mkdir()
    (tmp_path / "proj" / "dbt_project.yml").touch()
    # The step installs sverify-dbt where none is on the path, as on the action's runner.
    # The environment these tests run in has it.
    path = [
        d for d in os.environ["PATH"].split(os.pathsep) if not os.path.exists(f"{d}/sverify-dbt")
    ]
    env = {
        **os.environ,
        "PATH": os.pathsep.join([str(bin_dir), *path]),
        "CALLS": str(tmp_path / "calls.log"),
        "VERSION": version,
        "EXTRAS": "",
        "SOURCE": "",
        "TARGETS": "proj",
        "DBT_ADAPTER": "dbt-duckdb",
    }
    for name in ("Install sverify", "Install sverify-dbt and dbt for a dbt project"):
        (run,) = (s["run"] for s in steps if s.get("name") == name)
        subprocess.run(["bash", "-eo", "pipefail", "-c", run], cwd=tmp_path, env=env, check=True)
    calls = (tmp_path / "calls.log").read_text().splitlines()
    assert calls[0] == f"-m pip install --quiet sverify{pin}"
    assert calls[1].endswith(f"dbt-duckdb sverify-dbt{pin}")
