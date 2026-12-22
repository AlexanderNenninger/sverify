"""The baseline checker of the speed comparison (`python/scripts/ci/base_checker.sh`, #5166)."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from _repo import ROOT, needs_repo

pytestmark = [
    needs_repo,
    pytest.mark.skipif(shutil.which("jq") is None, reason="jq is not here"),
]

SCRIPT = ROOT / "python" / "scripts" / "ci" / "base_checker.sh"

# `gh api` prints the artifacts the test gives; `gh run download` copies a
# stub checker into -D, or fails for a run the test lists in `broken`.
GH = """#!/usr/bin/env bash
set -e
if [ "$1" = api ]; then
  [ -f "$STUB/api_fails" ] && exit 1
  cat "$STUB/artifacts.json"; exit 0
fi
run=$3
while [ $# -gt 0 ]; do [ "$1" = -D ] && dir=$2; shift; done
grep -qx "$run" "$STUB/broken" 2>/dev/null && exit 1
mkdir -p "$dir" && echo "checker of run $run" > "$dir/substrait-check"
"""


def git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t"}
    env |= {"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    done = subprocess.run(
        ["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def commit(cwd: Path, path: str, text: str) -> str:
    (cwd / path).parent.mkdir(parents=True, exist_ok=True)
    (cwd / path).write_text(text)
    git(cwd, "add", path)
    git(cwd, "commit", "-qm", f"{path}: {text}")
    return git(cwd, "rev-parse", "HEAD")


@pytest.fixture
def world(tmp_path):
    """An origin with main's history (a Lean change, then two docs commits) and
    a shallow clone at a merge of main with a one-file branch, as CI checks it out."""
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    lean = commit(origin, "core/Sverify/Core/A.lean", "def a := 1")
    docs1 = commit(origin, "docs/a.md", "one")
    docs2 = commit(origin, "docs/b.md", "two")
    git(origin, "switch", "-qc", "pr", docs2)
    commit(origin, "python/x.py", "x = 1")
    git(origin, "switch", "-q", "main")
    git(origin, "merge", "-q", "--no-ff", "-m", "merge", "pr")
    merge = git(origin, "rev-parse", "HEAD")
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", "--depth=1", f"file://{origin}", "work")
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "gh").write_text(GH)
    (stub / "gh").chmod(0o755)
    return {
        "work": work,
        "stub": stub,
        "shas": {"lean": lean, "docs1": docs1, "docs2": docs2, "merge": merge},
    }


def run_script(world, artifacts, broken=()):
    stub = world["stub"]
    (stub / "artifacts.json").write_text(json.dumps(artifacts))
    (stub / "broken").write_text("\n".join(str(r) for r in broken))
    out = world["work"] / "out.txt"
    out.write_text("")
    env = {**os.environ, "PATH": f"{stub}:{os.environ['PATH']}", "STUB": str(stub)}
    env |= {"REPO": "o/r", "GITHUB_OUTPUT": str(out), "GH_TOKEN": "x"}
    done = subprocess.run(
        ["bash", str(SCRIPT)], cwd=world["work"], env=env, capture_output=True, text=True
    )
    return done, out.read_text()


def artifact(run, sha, branch="main", own=True):
    return {"run": run, "sha": sha, "branch": branch, "own": own}


def test_the_first_parents_own_artifact_is_used(world):
    base = world["shas"]["docs2"]
    done, out = run_script(
        world, [artifact(7, base, "batch/x"), artifact(6, world["shas"]["docs1"])]
    )
    assert done.returncode == 0, done.stderr
    assert f"sha={base}" in out and "found=true" in out
    assert (world["work"] / "base-bin" / "substrait-check").read_text() == "checker of run 7\n"


def test_without_one_the_newest_main_run_with_the_same_lean_inputs_is_used(world):
    shas = world["shas"]
    # The first parent has none; docs1 has the same Lean inputs, the Lean commit differs from it.
    done, out = run_script(world, [artifact(6, shas["docs1"]), artifact(5, shas["lean"])])
    assert done.returncode == 0, done.stderr
    assert "found=true" in out
    assert (world["work"] / "base-bin" / "substrait-check").read_text() == "checker of run 6\n"


def test_a_run_of_another_branch_or_other_lean_inputs_is_not_a_baseline(world):
    shas = world["shas"]
    origin = world["work"].parent / "origin"
    # A run on a branch other than main, and a main run before the Lean commit's parent.
    done, out = run_script(world, [artifact(6, shas["docs1"], "feature")])
    assert done.returncode == 0, done.stderr
    assert "found" not in out and not (world["work"] / "base-bin").exists()
    assert "::notice::" in done.stdout
    # Lean inputs that differ: a main run at a commit that edits one.
    commit(origin, "core/Sverify/Core/A.lean", "def a := 2")
    other = git(origin, "rev-parse", "HEAD")
    done, out = run_script(world, [artifact(9, other)])
    assert "found" not in out and not (world["work"] / "base-bin").exists()


def test_no_artifact_at_all_skips_the_comparison_and_builds_nothing(world):
    done, out = run_script(world, [])
    assert done.returncode == 0, done.stderr
    assert out.strip() == f"sha={world['shas']['docs2']}"
    assert "the checker's speed is not compared" in done.stdout


def test_a_failed_download_skips_the_comparison(world):
    done, out = run_script(world, [artifact(7, world["shas"]["docs2"])], broken=[7])
    assert done.returncode == 0, done.stderr
    assert "found" not in out


def test_a_checkout_that_is_not_a_merge_skips_the_comparison(world):
    work = world["work"]
    # A rerun on a head that is no merge: HEAD^1 does not exist.
    git(work, "checkout", "-q", "--orphan", "lone")
    git(work, "commit", "-qm", "root", "--allow-empty")
    done, out = run_script(world, [artifact(7, world["shas"]["docs2"])])
    assert done.returncode == 0, done.stderr
    assert out == ""
    assert "No first parent" in done.stdout


def test_a_forks_main_is_no_baseline(world):
    # A pull request from a fork's own `main` uploads a binary this job would run.
    done, out = run_script(world, [artifact(6, world["shas"]["docs1"], own=False)])
    assert done.returncode == 0, done.stderr
    assert "found" not in out and not (world["work"] / "base-bin").exists()


def test_a_failing_api_call_skips_the_comparison(world):
    (world["stub"] / "api_fails").write_text("")
    done, out = run_script(world, [])
    assert done.returncode == 0, done.stderr
    assert out.strip() == f"sha={world['shas']['docs2']}"
