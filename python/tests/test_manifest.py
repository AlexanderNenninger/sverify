"""An engine's manifest (#5010): the checker prints everything it holds for an engine as one
sealed JSON file, and reads it back. That a built-in engine's manifest is itself again after the
round trip is checked in Lean (`SubstraitLean/Manifests.lean`); here, what a caller of the
checker sees."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from _repo import needs_repo
from sverify.engine import checker_path

ENGINES = ["duckdb", "polars", "spark"]


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(checker_path()), *args], capture_output=True, text=True, timeout=60, check=False
    )


def printed(engine: str) -> dict[str, Any]:
    done = run("--manifest", engine)
    assert done.returncode == 0, done.stderr
    assert done.stdout.count("\n") == 1
    return json.loads(done.stdout)


def checked(tmp_path: Path, text: str) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "manifest.json"
    path.write_text(text, encoding="utf-8")
    return run("--check-manifest", str(path))


@pytest.mark.parametrize("engine", ENGINES)
def test_a_printed_manifest_is_read_back(tmp_path: Path, engine: str) -> None:
    manifest = printed(engine)
    header = manifest["header"]
    assert header["engine"] == engine
    done = checked(tmp_path, json.dumps(manifest))
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {k: header[k] for k in ("engine", "schema", "seal")}


def test_the_seal_is_the_contents_and_not_the_files_bytes(tmp_path: Path) -> None:
    """A copy with other whitespace, key order and escapes holds the same contents."""
    manifest = printed("spark")
    shuffled = {k: manifest[k] for k in reversed(manifest)}
    assert checked(tmp_path, json.dumps(shuffled, indent=2, ensure_ascii=False)).returncode == 0


def test_the_header_names_the_checkers_own_model() -> None:
    done = run("--model")
    assert done.returncode == 0, done.stderr
    model = json.loads(done.stdout)
    header = printed("duckdb")["header"]
    assert model["model"] == header["model"]
    assert header["schema"] in model["schemas"]


@needs_repo
def test_the_model_names_sverifys_version() -> None:
    import tomllib

    root = Path(__file__).resolve().parents[2]
    version = tomllib.loads((root / "python" / "pyproject.toml").read_text())["project"]["version"]
    model = json.loads(run("--model").stdout)["model"]
    assert model is not None and model["sverify"] == version


def _edit(manifest: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    *keys, last = path.split(".")
    at = manifest
    for k in keys:
        at = at[k]
    at[last] = value
    return manifest


@pytest.mark.parametrize(
    ("path", "value", "why"),
    [
        ("profile.sameLibm", False, "header.seal: "),
        ("header.generated_proofs", None, "header: "),
        ("header.schema", 99, "header.schema: 99, and this sverify reads schema "),
        ("profile.surprise", 1, "profile.surprise: a key this sverify does not know"),
        ("surprise", {}, "surprise: a key this sverify does not know"),
    ],
)
def test_an_edited_manifest_is_refused_by_name(
    tmp_path: Path, path: str, value: Any, why: str
) -> None:
    done = checked(tmp_path, json.dumps(_edit(printed("duckdb"), path, value)))
    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.startswith(f"error: manifest: {why}"), done.stderr
    assert done.stderr.count("\n") == 1


def test_a_manifest_without_one_of_its_sections_is_refused(tmp_path: Path) -> None:
    manifest = printed("polars")
    del manifest["rows"]
    done = checked(tmp_path, json.dumps(manifest))
    assert done.returncode == 1 and done.stderr.startswith("error: manifest: ")


def test_a_manifest_cut_short_is_refused(tmp_path: Path) -> None:
    text = json.dumps(printed("polars"))
    done = checked(tmp_path, text[: len(text) // 2])
    assert done.returncode == 1
    assert done.stderr.startswith("error: manifest: not JSON, or cut short")


def test_an_engine_without_a_manifest_is_refused_naming_the_others() -> None:
    done = run("--manifest", "nope")
    assert done.returncode == 2 and done.stdout == ""
    assert "nope" in done.stderr and all(e in done.stderr for e in ENGINES)
    assert run("--manifest").returncode == 2


def test_a_running_checker_reads_a_manifest() -> None:
    """`--check-manifest` is a mode, so `--serve` answers it without a new process."""
    text = run("--manifest", "duckdb").stdout.encode()
    request = b"--check-manifest %d\n" % len(text) + text
    done = subprocess.run(
        [str(checker_path()), "--serve"], input=request, capture_output=True, timeout=60, check=True
    )
    status, _, rest = done.stdout.partition(b"\n")
    code, out, err = (int(n) for n in status.split())
    assert (code, err) == (0, 0)
    assert json.loads(rest[:out])["engine"] == "duckdb"
