"""The Wheels workflow's nightly: every job that tests the built wheels against
this checkout stamps the nightly's version on it first."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from _repo import needs_repo

yaml = pytest.importorskip("yaml")

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "wheels.yml"
STAMP = 'set_version.py "$VERSION"'


def _jobs() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


@needs_repo
def test_every_wheel_test_runs_on_a_stamped_checkout():
    """`wheel_tests.sh --wheel` installs Snowflake's package from the checkout,
    which pins `sverify==` its own version: a nightly wheel resolves only beside
    a checkout `set_version.py` moved to the nightly's version (run
    49201130280's `test-pythons`)."""
    testing = {}
    for name, job in _jobs().items():
        steps = job.get("steps", [])
        runs = [step.get("run", "") for step in steps]
        tests = [i for i, run in enumerate(runs) if "wheel_tests.sh --wheel" in run]
        if tests:
            stamps = [i for i, run in enumerate(runs) if STAMP in run]
            testing[name] = bool(stamps) and min(stamps) < min(tests)
            if stamps:
                # The stamp is live: the nightly's version reaches it, and it
                # runs when there is one (`if:`, or a shell test of `$VERSION`).
                step = steps[min(stamps)]
                nightly = "${{ needs.nightly.outputs.version }}"
                gated = (
                    step.get("if") == "needs.nightly.outputs.version"
                    or '[ -n "$VERSION" ]' in step["run"]
                )
                testing[name] &= step.get("env", {}).get("VERSION") == nightly and gated
            needs = job.get("needs", [])
            assert "nightly" in ([needs] if isinstance(needs, str) else needs), name
    assert testing and all(testing.values()), testing


@needs_repo
def test_the_whole_suite_runs_on_one_wheel() -> None:
    """The whole suite runs once, on x86 Linux and the newest Python, in parts that make up
    all of it. The other platforms run the tests that a platform can change."""
    jobs = _jobs()
    (step,) = jobs["test-matrix"]["steps"]
    script = step["run"].split("<<'PY'\n")[1].split("\nPY")[0]
    out = subprocess.run(
        [sys.executable, "-c", script],
        env={**os.environ, "PYTHONS": '["3.14", "3.15", "3.13"]'},
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    rows = [tuple(row.values()) for row in json.loads(out.removeprefix("include="))]
    first_cases = "--fast --one-case -n 4 --dist worksteal"
    assert rows == [
        ("ubuntu-latest", "3.15", "--shard 1/2"),
        ("ubuntu-latest", "3.15", "--shard 2/2"),
        ("ubuntu-latest", "3.13", first_cases),
        ("ubuntu-latest", "3.14", first_cases),
        ("ubuntu-24.04-arm", "3.15", "--platform"),
        ("macos-15", "3.15", "--platform"),
    ]
    runs = [s.get("run", "") for s in jobs["test-pythons"]["steps"]]
    assert sum("${{ matrix.tests }}" in run for run in runs) == 1
    builds = [
        s["run"] for s in jobs["build"]["steps"] if "wheel_tests.sh --wheel" in s.get("run", "")
    ]
    assert [run.rstrip().endswith("--platform") for run in builds] == [True]


@needs_repo
def test_the_modules_a_platform_can_change_exist() -> None:
    """A renamed module would drop out of `PLATFORM` without a word."""
    from _suite import PLATFORM

    assert [p for p in sorted(PLATFORM) if not (REPO / p).is_file()] == []


@needs_repo
def test_the_wheel_tests_give_spark_the_heap_ci_gives_it() -> None:
    """Spark's default 1 GB heap ran out in the nightly's wheel tests (OutOfMemoryError,
    12-21), as it did in CI before `PYSPARK_SUBMIT_ARGS` (#4238): both set one value."""
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    script = (REPO / "python" / "scripts" / "release" / "wheel_tests.sh").read_text(
        encoding="utf-8"
    )
    args = "--driver-memory 2g pyspark-shell"
    assert f"PYSPARK_SUBMIT_ARGS: {args}" in ci
    assert f'PYSPARK_SUBMIT_ARGS="${{PYSPARK_SUBMIT_ARGS:-{args}}}"' in script


@needs_repo
def test_no_workflow_chains_assertions_on_one_line():
    """GitHub runs a step's `run` under `bash -e`, which ends it only on the last
    command of an `&&` list: in `test A && test B` a failing A does not stop the
    step. Each `test` stands on a line of its own (#4360, V39)."""
    chained = [
        f"{path.name}:{n}: {line.strip()}"
        for path in sorted((REPO / ".github" / "workflows").glob("*.yml"))
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if line.lstrip().startswith("test ") and " && test " in line
    ]
    assert not chained, "\n".join(chained)


@needs_repo
def test_the_wheels_snapshot_is_compared_before_any_test() -> None:
    """Ruling 529: with the shipped checker the writers read their templates from the wheel's
    snapshot, so a release gate compares it with that checker's own tables."""
    script = (REPO / "python" / "scripts" / "release" / "wheel_tests.sh").read_text(
        encoding="utf-8"
    )
    gate = script.index("_lean_tables.export(flag)")
    tests = script.index("  pytest -p no:cacheprovider")
    assert script.index("env -u SVERIFY_CHECKER") < gate < tests


#: GitHub's side of the nightly's `Publish` step. `$STATE` holds the tags, the releases with
#: their wheels, the calls so far, and the one that fails (`fails`, a part of its command).
GH = """\
import json, os, sys
args, path = sys.argv[1:], os.environ["STATE"]
state = json.load(open(path))
line = " ".join(args)
state["calls"].append(line)
wheels = [os.path.basename(a) for a in args if a.endswith(".whl")]
failing = state["fails"] and state["fails"] in line
release = state["releases"].get("nightly")
if line.startswith("release upload"):
    # A failed upload leaves its first wheel up.
    release["wheels"] = sorted({*release["wheels"], *wheels[: 1 if failing else None]})
elif not failing and line.startswith("release create"):
    state["releases"]["nightly"] = {"name": "Nightly wheels", "wheels": wheels}
elif not failing and line.startswith("release delete-asset"):
    release["wheels"].remove(wheels[0])
elif not failing and "/git/matching-refs/" in line:
    print("\\n".join(state["tags"].values()))
elif not failing and "/compare/" in line:
    print(state["compare"])
elif not failing and "releases?per_page" in line:
    print("\\n".join("title: " + r["name"] for r in state["releases"].values()))
elif not failing and ("PATCH" in line or "ref=refs/tags/nightly" in line):
    state["tags"]["nightly"] = os.environ["GITHUB_SHA"]
json.dump(state, open(path, "w"))
sys.exit(bool(failing))
"""

NEW = [
    "sverify-2-py3-none-macosx_11_0_arm64.whl",
    "sverify-2-py3-none-manylinux_x86_64.whl",
    "sverify_dbt-2-py3-none-any.whl",
    "sverify_duckdb-2-py3-none-any.whl",
]
OLD = [name.replace("-2-", "-1-") for name in NEW]


def _publish(tmp_path: Path, fails: str = "", new: bool = False, **state) -> tuple[int, dict]:
    """The exit code of the `Publish` step as GitHub runs it, and its side afterwards."""
    (step,) = [s["run"] for s in _jobs()["publish-nightly"]["steps"] if s.get("name") == "Publish"]
    tools = tmp_path / "tools"
    for directory in (tools, tmp_path / "dist"):
        directory.mkdir()
    for name in NEW:
        (tmp_path / "dist" / name).touch()
    (tools / "gh.py").write_text(GH, encoding="utf-8")
    # `date` too: `-d` is GNU's.
    for name, runs in {"gh": f'{sys.executable} {tools}/gh.py "$@"', "date": "echo 2026"}.items():
        (tools / name).write_text(f"#!/bin/sh\nexec {runs}\n", encoding="utf-8")
        (tools / name).chmod(0o755)
    before = {
        "tags": {} if new else {"nightly": "old"},
        "releases": {} if new else {"nightly": {"name": "Nightly wheels", "wheels": OLD}},
        "compare": "ahead",
        "calls": [],
        "fails": fails,
    }
    path = tmp_path / "state.json"
    path.write_text(json.dumps(before | state), encoding="utf-8")
    env = os.environ | {
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "STATE": str(path),
        "TAG": "nightly",
        "GH_REPO": "o/r",
        "GITHUB_SHA": "new",
        "DRY_RUN": "false",
        "KEEP_DAYS": "30",
    }
    done = subprocess.run(["bash", "-e", "-c", step], cwd=tmp_path, env=env, capture_output=True)
    return done.returncode, json.loads(path.read_text(encoding="utf-8"))


needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="runs the step's shell")


@needs_repo
@needs_bash
@pytest.mark.parametrize("new", [False, True], ids=["a further one", "the first one"])
def test_a_nightly_is_published(tmp_path: Path, new: bool) -> None:
    code, after = _publish(tmp_path, new=new)
    assert code == 0 and after["tags"] == {"nightly": "new"}
    assert after["releases"]["nightly"]["wheels"] == (NEW if new else sorted(OLD + NEW))
    uploads = [c for c in after["calls"] if c.startswith("release upload")]
    # sverify's own wheels go last: the others pin its version (#6095).
    assert ["dist/sverify-" in c for c in uploads] == ([] if new else [False, True])


@needs_repo
@needs_bash
@pytest.mark.parametrize("fails", ["dist/sverify_dbt", "dist/sverify-"])
def test_a_failed_upload_leaves_no_part_of_a_nightly(tmp_path: Path, fails: str) -> None:
    """#6095: the older builds stay, and the tag with them."""
    code, after = _publish(tmp_path, f"upload nightly {fails}")
    assert code == 1 and after["tags"] == {"nightly": "old"}
    assert after["releases"]["nightly"]["wheels"] == OLD


@needs_repo
@needs_bash
def test_a_failed_upload_keeps_the_build_that_the_tag_holds(tmp_path: Path) -> None:
    """A second run over the same commit: its wheels are the ones that the nightly offers."""
    wheels = sorted(OLD + NEW)
    code, after = _publish(
        tmp_path,
        "upload nightly dist/sverify_dbt",
        tags={"nightly": "new"},
        releases={"nightly": {"name": "Nightly wheels", "wheels": wheels}},
        compare="identical",
    )
    assert code == 1 and after["tags"] == {"nightly": "new"}
    assert after["releases"]["nightly"]["wheels"] == wheels


@needs_repo
@needs_bash
@pytest.mark.parametrize("fails", ["/git/matching-refs/", "/compare/", "releases?per_page"])
def test_a_failed_lookup_changes_no_nightly(tmp_path: Path, fails: str) -> None:
    """#6097: it read as "no tag", which skipped the check that this build is newer."""
    code, after = _publish(tmp_path, fails)
    assert code != 0 and after["tags"] == {"nightly": "old"}
    assert after["releases"]["nightly"]["wheels"] == OLD


@needs_repo
@needs_bash
@pytest.mark.parametrize(
    "state",
    [
        {"compare": "behind"},
        {"releases": {"nightly": {"name": "Mine", "wheels": OLD}}},
        {"releases": {"nightly": {"name": "", "wheels": OLD}}},
    ],
    ids=["older", "another release", "one without a title"],
)
def test_an_older_build_or_another_release_is_refused(tmp_path: Path, state: dict) -> None:
    code, after = _publish(tmp_path, **state)
    assert code == 1 and after["tags"] == {"nightly": "old"}
    assert after["releases"]["nightly"]["wheels"] == OLD
