"""The dbt-real workflow offers the projects `dbt/scripts/real_projects.py`
defines (#177)."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_the_workflows_choice_is_the_scripts_projects() -> None:
    tree = ast.parse((ROOT / "dbt/scripts/real_projects.py").read_text(encoding="utf-8"))
    [projects] = [
        n.value
        for n in tree.body
        if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "PROJECTS"
    ]
    assert isinstance(projects, ast.Dict)
    names = {k.value for k in projects.keys if isinstance(k, ast.Constant)}
    workflow = yaml.safe_load((ROOT / ".github/workflows/dbt-real.yml").read_text(encoding="utf-8"))
    # YAML reads the key `on` as True.
    choice = workflow[True]["workflow_dispatch"]["inputs"]["project"]["options"]
    assert set(choice) == names | {"all"}


def _script(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "real_projects", ROOT / "dbt/scripts/real_projects.py"
    )
    assert spec and spec.loader
    rp = importlib.util.module_from_spec(spec)
    # Its dataclasses look the module up by name.
    monkeypatch.setitem(sys.modules, "real_projects", rp)
    spec.loader.exec_module(rp)
    return rp


def test_a_seeds_project_loads_its_seeds_before_the_build(monkeypatch, tmp_path) -> None:
    """`dbt build` has no edge from a source to the seed that fills it, so the
    seeds load first and the build leaves them out (#3192)."""
    rp = _script(monkeypatch)
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(rp, "_dbt", lambda project, *args, **kw: calls.append(args) or "")
    monkeypatch.setattr(rp, "_model_databases", lambda project: None)
    monkeypatch.setattr(rp, "_step", lambda name, started: None)
    record: dict = {}
    rp.build(tmp_path, rp.PROJECTS["hubspot"], [], record, [0.0])
    assert [c[0] for c in calls[:2]] == ["seed", "build"]
    assert calls[1][1:3] == ("--exclude", "resource_type:seed")
    assert "seed" in record


def test_a_second_synthesis_widens_the_tables_it_made(monkeypatch, tmp_path) -> None:
    """A model that looks its source up at compile time reads none of its
    columns before the table exists; compiled again, it does, and the
    synthetic table gets them (#3192)."""
    import duckdb

    rp = _script(monkeypatch)
    source = {
        "database": "replay",
        "schema": "raw",
        "identifier": "events",
        "name": "events",
        "columns": {"id": {"data_type": "bigint"}},
    }

    def compiled(sql: str) -> None:
        manifest = {
            "sources": {"source.p.raw.events": source},
            "nodes": {"model.p.m": {"resource_type": "model", "compiled_code": sql}},
        }
        (tmp_path / "target").mkdir(exist_ok=True)
        (tmp_path / "target/manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    made: dict[str, int] = {}
    compiled("select cast(null as varchar) as label where false")
    assert rp.synthesize(tmp_path, None, made=made)["tables"] == 1
    compiled("select label from raw.events")
    assert rp.synthesize(tmp_path, None, made=made)["widened"] == 1
    con = duckdb.connect(str(tmp_path / "replay.duckdb"))
    names = [r[0] for r in con.execute("describe raw.events").fetchall()]
    assert names == ["id", "label"]
    assert con.execute("select count(label) from raw.events").fetchone() == (20,)


def test_the_check_it_runs_takes_its_arguments(monkeypatch, tmp_path, capsys) -> None:
    """The harness calls `sverify-dbt check` as a subprocess, so a flag the
    command drops fails every chunk, quietly (#3387 renamed `--json`)."""
    import pytest

    from sverify_dbt import cli

    rp = _script(monkeypatch)
    seen: list[list[str]] = []

    def popen(cmd, **kw):
        seen.append(cmd)
        raise OSError("not run")

    monkeypatch.setattr(rp.subprocess, "Popen", popen)
    with pytest.raises(OSError):
        rp._check_chunk(tmp_path, ["m"], {"seconds": 0.0, "peak_bytes": 0})
    [cmd] = seen
    assert cmd[1] == "check"
    try:
        cli.main(cmd[1:])
    except SystemExit as e:
        assert e.code != 2, capsys.readouterr().err  # 2: argparse refused an argument
    except Exception:  # noqa: BLE001 - past the parser: there is no project at tmp_path
        pass


def _manifest(tmp_path: Path, models: list[str]) -> None:
    nodes = {
        f"model.p.{m}": {"resource_type": "model", "name": m, "original_file_path": f"{m}.sql"}
        for m in models
    }
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "manifest.json").write_text(json.dumps({"nodes": nodes}))


def test_a_chunk_whose_check_printed_an_error_is_killed(monkeypatch, tmp_path) -> None:
    """A failed `sverify-dbt check --format json` still prints an envelope, with no
    items: its models were counted as nothing, not as killed (Q63)."""
    rp = _script(monkeypatch)
    monkeypatch.setattr(rp, "CHUNK", 1)
    _manifest(tmp_path, ["a", "b"])
    envelope = {"error": {"code": "usage", "message": "no manifest"}, "items": []}
    good = {"items": [{"name": "b", "unique_id": "model.p.b", "status": "proved"}]}
    chunks = iter([(envelope, ""), (good, "")])
    monkeypatch.setattr(rp, "_check_chunk", lambda *a: next(chunks))
    monkeypatch.setattr(rp, "_step", lambda *a: None)
    result = rp.check(tmp_path, [0.0])
    assert {(i["name"], i["status"]) for i in result["items"]} == {("a", "killed"), ("b", "proved")}
    assert "usage: no manifest" in result["error"]


def test_the_lists_of_every_chunk_are_merged(monkeypatch, tmp_path) -> None:
    """The findings and the tests of no model came from the first chunk only (Q64);
    one a chunk repeats counts once."""
    rp = _script(monkeypatch)
    monkeypatch.setattr(rp, "CHUNK", 1)
    _manifest(tmp_path, ["a", "b"])
    shared = {"test": "test.p.reconcile", "name": "reconcile"}
    chunks = iter(
        [
            ({"items": [], "findings": [{"item": "a"}], "project_tests": [shared]}, ""),
            ({"items": [], "findings": [{"item": "b"}], "project_tests": [shared]}, ""),
        ]
    )
    monkeypatch.setattr(rp, "_check_chunk", lambda *a: next(chunks))
    monkeypatch.setattr(rp, "_step", lambda *a: None)
    result = rp.check(tmp_path, [0.0])
    assert [f["item"] for f in result["findings"]] == ["a", "b"]
    assert result["project_tests"] == [shared]


def test_a_project_as_written_gets_the_types_of_its_build(monkeypatch) -> None:
    """dbt writes no catalog without a connection, so the harness writes one: the build's
    columns in the dialect's names and types, a declared type before the build's."""
    rp = _script(monkeypatch)
    columns = {
        "id": {"name": "id", "index": 1, "type": "BIGINT"},
        "amount": {"name": "amount", "index": 2, "type": "DOUBLE"},
        "total": {"name": "total", "index": 3, "type": "HUGEINT"},
    }
    built = {
        "sources": {"source.p.raw.orders": {"columns": columns}},
        "nodes": {"model.p.stg": {"columns": columns}},
    }
    declared = {"amount": {"name": "Amount", "data_type": "number(12,2)"}, "id": {"name": "id"}}
    manifest = {"sources": {"source.p.raw.orders": {"columns": declared}}, "nodes": {}}
    got = rp.own_types(built, manifest, "snowflake")

    def types(entry):
        return {c["name"]: c["type"] for c in entry["columns"].values()}

    total = "DECIMAL(38, 0)"
    assert types(got["sources"]["source.p.raw.orders"]) == {
        "ID": "BIGINT",
        "AMOUNT": "number(12,2)",
        "TOTAL": total,
    }
    assert types(got["nodes"]["model.p.stg"]) == {
        "ID": "BIGINT",
        "AMOUNT": "DOUBLE",
        "TOTAL": total,
    }


def test_every_profile_compiles_a_project_of_the_list(monkeypatch) -> None:
    rp = _script(monkeypatch)
    assert set(rp.PROFILES) <= {p.dialect for p in rp.PROJECTS.values()}


_FAKE_DBT = """
import json, pathlib, sys
args = sys.argv[1:]
with open("calls.jsonl", "a") as f:
    f.write(json.dumps(args) + "\\n")
if "deps" in args:
    sys.exit(BROKEN_DEPS)
left_out = args[args.index("--exclude") + 1 :] if "--exclude" in args else []
for name in ASKS:
    if name not in left_out:
        print("17:20:01  Encountered an error:")
        print(f"Runtime Error in model {name} (models/{name}.sql)")
        print("  connection never acquired for thread (1, 2)")
        sys.exit(2)
if BROKEN:
    print("17:20:01  Encountered an error:\\nCompilation Error\\n  the project is broken")
    sys.exit(2)
"""


def _compile_alone(rp, tmp_path, *, asks=(), broken=False, deps=0):
    """`compile_alone`'s record of a dbt that fails so, and the calls it got."""
    fake = tmp_path / "dbt.py"
    head = f"ASKS, BROKEN, BROKEN_DEPS = {list(asks)!r}, {broken!r}, {deps!r}\n"
    fake.write_text(head + _FAKE_DBT, encoding="utf-8")
    record: dict = {}
    rp.compile_alone([sys.executable, str(fake)], tmp_path, [], record)
    calls = (tmp_path / "calls.jsonl").read_text(encoding="utf-8").splitlines()
    return record, len(calls)


def test_the_models_that_ask_for_a_connection_are_left_out(monkeypatch, tmp_path) -> None:
    """dbt stops at the first one, so the rest is compiled again without it."""
    record, calls = _compile_alone(_script(monkeypatch), tmp_path, asks=("a", "b"))
    why = "connection never acquired for thread (1, 2)"
    assert record == {"left_out": {"a": why, "b": why}, "compile": ""}
    assert calls == 4  # deps, and three times compile


@pytest.mark.parametrize("fails", [{"broken": True}, {"deps": 2}])
def test_a_compile_that_fails_otherwise_ends(monkeypatch, tmp_path, fails) -> None:
    rp = _script(monkeypatch)
    record, calls = _compile_alone(rp, tmp_path, asks=("a",) if "broken" in fails else (), **fails)
    assert calls == (3 if "broken" in fails else 1)
    if "broken" in fails:
        assert list(record["left_out"]) == ["a"]
        assert "the project is broken" in record["compile"]
    else:
        assert record["compile"]


def test_the_summary_shows_what_was_not_compiled(monkeypatch) -> None:
    rp = _script(monkeypatch)
    record = {"dialect": "snowflake", "compiled": 3, "left_out": {"a": "x", "b": "x"}}
    record["compile"] = "Runtime Error\n  Compilation Error\n    the project is broken"
    text = rp.summary({"items": [], "real_project": record})
    assert "- not compiled without a connection: a, b\n" in text
    assert "- dbt compile failed: Error the project is broken\n" in text
