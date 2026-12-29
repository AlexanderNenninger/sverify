"""The workflows' steps on the recorded Eurostat response: check, refresh,
refresh again, the catalog, and a refresh that the data refuses.

    pip install pytest && pytest

No network: `EUROSTAT_FIXTURES` points the sources at tests/fixtures/.
"""

from __future__ import annotations

import argparse
import html
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "eurostat"


def lake(*args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "lake.py"), *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def lake_module():
    spec = importlib.util.spec_from_file_location("lake", ROOT / "scripts" / "lake.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def writes_of(doc: dict) -> dict[str, dict]:
    """Each refreshed node's write, by node name."""
    return {n["node"]: n["write"] for r in doc["runs"] for n in r["result"]["nodes"]}


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    out = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    out |= {
        "EUROSTAT_FIXTURES": str(FIXTURES),
        "SVERIFY_LAKE": str(tmp_path / "lake"),
        "SVERIFY_STORE": "repository",
    }
    return out


def test_check_proves_every_pipeline(env, tmp_path):
    done = lake(
        "check",
        "--out",
        str(tmp_path / "check.json"),
        "--comment",
        str(tmp_path / "comment.md"),
        env=env,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    doc = json.loads((tmp_path / "check.json").read_text())
    items = {i["name"]: i for f in doc["files"] for i in f["items"]}
    assert {"gdp", "trade_openness"} <= set(items)
    assert all(i["status"] == "proved" for i in items.values())
    comment = (tmp_path / "comment.md").read_text()
    assert comment.startswith("<!-- sverify-check -->")
    assert "no two rows share (geo, unit, na_item, time)" in comment


def test_the_check_action_takes_the_files_lake_py_checks():
    workflow = (ROOT / ".github" / "workflows" / "check.yml").read_text()
    pattern = re.search(r"^ +targets: (.+)$", workflow, re.MULTILINE).group(1)
    files = sorted(str(p.relative_to(ROOT)) for p in ROOT.glob(pattern))
    assert files == lake_module().pipeline_files()


def test_check_annotates_the_findings_only_when_asked(monkeypatch, capsys):
    finding = {"item": "gdp", "code": "needs", "level": "note", "message": "m", "line": 3}
    doc = {"status": "not_proved", "items": [], "findings": [finding]}
    lake_py = lake_module()
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(lake_py, "pipeline_files", lambda: ["pipelines/gdp.py"])
    monkeypatch.setattr(lake_py, "sverify", lambda *args: (1, dict(doc)))
    for annotate in (False, True):
        lake_py.cmd_check(
            argparse.Namespace(
                out=None, comment=None, plans=None, require_proved=True, annotate=annotate
            )
        )
        line = "::notice file=pipelines/gdp.py,line=3,title=sverify [needs]::m"
        assert (line in capsys.readouterr().out) is annotate


def test_check_exports_each_node_as_a_plan_that_proves_again(env, tmp_path):
    done = lake("check", "--plans", str(tmp_path / "plans"), env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    names = sorted(p.name for p in (tmp_path / "plans").iterdir())
    assert names == [
        "gdp.gdp_table.substrait.json",
        "gdp.trade_openness_table.substrait.json",
    ]
    for p in (tmp_path / "plans").iterdir():
        assert json.loads(p.read_text())["relations"]


def test_refresh_then_catalog(env, tmp_path):
    # The check first, in the same process, as the workflows run it.
    done = lake(
        "refresh",
        "--check",
        str(tmp_path / "check.json"),
        "--out",
        str(tmp_path / "refresh.json"),
        env=env,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    doc = json.loads((tmp_path / "refresh.json").read_text())
    writes = writes_of(doc)
    assert writes["gdp"]["inserts"] == 1100
    assert writes["trade_openness"]["inserts"] == 110

    # A second refresh of the same data changes no row downstream.
    again = lake("refresh", "--out", str(tmp_path / "again.json"), env=env)
    assert again.returncode == 0, again.stdout + again.stderr
    doc = json.loads((tmp_path / "again.json").read_text())
    writes = writes_of(doc)
    assert (writes["trade_openness"]["inserts"], writes["trade_openness"]["deletes"]) == (0, 0)

    assert json.loads((tmp_path / "check.json").read_text())["exit"] == 0
    site = tmp_path / "site"
    done = lake(
        "catalog",
        "--out",
        str(site),
        "--check",
        str(tmp_path / "check.json"),
        "--refresh",
        str(tmp_path / "refresh.json"),
        "--stage",
        "production",
        env=env,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert {"index.html", "gdp.html", "trade_openness.html", "style.css", "query.js"} <= {
        p.name for p in site.iterdir()
    }
    page = (site / "gdp.html").read_text()
    assert "no two rows share (geo, unit, na_item, time)" in page  # proved facts
    assert "<svg" in page  # the chart
    assert 'href="gdp.html"' in (site / "trade_openness.html").read_text()  # lineage
    meta = json.loads((site / "gdp.json").read_text())
    assert meta["rows"] == 1100
    assert meta["files"] == ["data/gdp.parquet"]
    # The contract without what only a resume reads: cursors can be data (#887).
    assert meta["contract"]["node"] == "gdp"
    assert not {"cursors", "table_ids", "digests"} & meta["contract"].keys()
    assert (site / "data" / "gdp.parquet").exists()

    # The pipeline's status page, for a phone: last run, rows, contract, next run.
    status = (site / "status-gdp.html").read_text()
    assert 'name="viewport"' in status
    assert '<p class="ok">ok</p>' in status
    assert '<a href="gdp.html">1,100</a>' in status  # rows stored, linked to the table
    assert "+110 −0" in status  # rows the last run wrote
    assert "no two rows share (geo, unit, na_item, time)" in status  # the contract
    assert "<code>17 5 * * *</code>" in status  # refresh.yml's schedule
    assert 'href="status-gdp.html"' in (site / "index.html").read_text()

    # A public repository's pages read the data branch's files.
    env = env | {"GITHUB_REPOSITORY": "you/pipelines", "REPOSITORY_PUBLIC": "true"}
    done = lake("catalog", "--out", str(tmp_path / "linked"), "--stage", "production", env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    files = json.loads((tmp_path / "linked" / "gdp.json").read_text())["files"]
    assert files and all(
        f.startswith("https://raw.githubusercontent.com/you/pipelines/data/production/gdp/")
        for f in files
    )

    # `drop` deletes only a preview stage's tables (#5919).
    done = lake("drop", env=env)
    assert done.returncode != 0
    assert Path(env["SVERIFY_LAKE"]).exists()
    staged = tmp_path / "staging" / "pr-7" / "lake"
    shutil.copytree(env["SVERIFY_LAKE"], staged)
    env = env | {"SVERIFY_LAKE": str(staged), "STAGE": "staging/pr-7"}
    done = lake("drop", env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not staged.exists()


def test_a_catalog_regenerated_without_data_leaves_no_old_file(env, tmp_path):
    """Switching `SVERIFY_CATALOG_DATA` to `none` must not leave the data files, or
    the pages of a removed table, of an earlier site where the pages workflow
    publishes them (#4316)."""
    done = lake("refresh", "--out", str(tmp_path / "refresh.json"), env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    site = tmp_path / "site"
    args = ("catalog", "--out", str(site), "--refresh", str(tmp_path / "refresh.json"))
    assert lake(*args, "--stage", "production", "--data", "snapshot", env=env).returncode == 0
    assert (site / "data" / "gdp.parquet").exists()
    (site / "removed_table.html").write_text("old page")
    assert lake(*args, "--stage", "production", "--data", "none", env=env).returncode == 0
    assert not (site / "data").exists() and not (site / "removed_table.html").exists()
    assert (site / "gdp.html").exists()


def test_a_catalog_refuses_a_folder_that_is_not_a_catalog(env, tmp_path):
    """`--out .` in a project must not delete the project (#4316)."""
    done = lake("refresh", "--out", str(tmp_path / "refresh.json"), env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    project = tmp_path / "project"
    project.mkdir()
    (project / "notes.txt").write_text("mine")
    done = lake("catalog", "--out", str(project), "--stage", "production", env=env)
    assert done.returncode != 0 and str(project) in done.stderr + done.stdout
    assert (project / "notes.txt").read_text() == "mine"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert lake("catalog", "--out", str(empty), "--stage", "production", env=env).returncode == 0


def test_data_that_breaks_the_contract_fails_the_refresh(env, tmp_path):
    """A duplicated key in the source fails the precondition the proof
    rests on: the refresh exits 1 and writes the alert."""
    bad = tmp_path / "fixtures"
    bad.mkdir()
    lines = (FIXTURES / "nama_10_gdp.csv").read_text().splitlines(keepends=True)
    (bad / "nama_10_gdp.csv").write_text("".join([*lines, lines[1]]))
    env = env | {"EUROSTAT_FIXTURES": str(bad)}
    done = lake(
        "refresh",
        "--out",
        str(tmp_path / "refresh.json"),
        "--alert",
        str(tmp_path / "alert.md"),
        env=env,
    )
    assert done.returncode != 0, done.stdout + done.stderr
    alert = (tmp_path / "alert.md").read_text()
    assert alert.startswith("<!-- sverify-alert -->")
    assert "pipelines/gdp.py:trade_openness_table" in alert
    assert "PreconditionError" in alert
    assert not (Path(env["SVERIFY_LAKE"]) / "gdp").exists()  # nothing written

    # The status page says so, with the error.
    done = lake(
        "catalog",
        "--out",
        str(tmp_path / "site"),
        "--refresh",
        str(tmp_path / "refresh.json"),
        env=env,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    status = (tmp_path / "site" / "status-gdp.html").read_text()
    assert '<p class="bad">failed: not proved (exit 1)</p>' in status
    assert "<code>[" in status  # the error's code and message


def test_a_failing_check_fails_the_refresh(tmp_path, monkeypatch):
    """A check that fails outside the refresh targets still fails the run,
    and the alert names it."""
    m = lake_module()
    finding = {"item": "gdp", "message": "not proved", "code": "NOT_PROVED"}
    monkeypatch.setattr(m, "run_check", lambda args: (1, [{"findings": [finding]}]))
    monkeypatch.setattr(m, "config", lambda: {"pipeline": []})
    alert = tmp_path / "alert.md"
    args = argparse.Namespace(
        check=str(tmp_path / "check.json"), out=str(tmp_path / "r.json"), alert=str(alert)
    )
    assert m.cmd_refresh(args) == 1
    assert json.loads((tmp_path / "r.json").read_text())["exit"] == 1
    assert "### `check`: check failed" in alert.read_text()
    assert "gdp: not proved" in alert.read_text()
    assert "`sverify check` of the pipelines exited 1" in alert.read_text()


def test_next_run_reads_the_refresh_schedule():
    lake_py = lake_module()
    now = datetime(2026, 11, 21, 6, 0, tzinfo=UTC)  # a Saturday
    assert lake_py.next_run("17 5 * * *", now) == datetime(2026, 11, 22, 5, 17, tzinfo=UTC)
    assert lake_py.next_run("*/15 * * * *", now) == datetime(2026, 11, 21, 6, 15, tzinfo=UTC)
    assert lake_py.next_run("0 9 * * 1-5", now) == datetime(2026, 11, 23, 9, 0, tzinfo=UTC)
    assert lake_py.next_run("0 0 1 * *", now) == datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    # Both day fields restricted: either one matches (Sunday the 22nd).
    assert lake_py.next_run("0 0 15 * 0", now) == datetime(2026, 11, 22, 0, 0, tzinfo=UTC)
    assert lake_py.next_run("@daily", now) is None
    assert lake_py.schedules() == ["17 5 * * *"]


def test_stored_keys_reach_only_the_store_that_needs_them():
    """The cloud stores log in through OIDC (#776): a stored key or the
    Tailscale client's secret reaches a job only for the store that needs
    it, and every other secret line in lake.yml is a commented example."""
    text = (ROOT / ".github" / "workflows" / "lake.yml").read_text()
    lines = [
        line.strip()
        for line in text.splitlines()
        if "secrets." in line and not line.strip().startswith("#")
    ]
    assert lines
    for line in lines:
        assert "vars.SVERIFY_STORE == 'r2'" in line or "vars.SVERIFY_STORE == 'minio'" in line, line


def test_a_schedule_a_leap_day_away_has_a_next_run():
    now = datetime(2026, 12, 19, tzinfo=UTC)
    assert lake_module().next_run("0 0 29 2 *", now) == datetime(2028, 2, 29, tzinfo=UTC)


def test_catalog_data_is_one_of_the_modes(monkeypatch):
    lake_py = lake_module()
    monkeypatch.setenv("SVERIFY_CATALOG_DATA", "snapshto")
    with pytest.raises(SystemExit, match="snapshto"):
        lake_py.data_mode("auto", "production")


def test_the_chart_sorts_numbers_skips_null_axes_and_says_what_it_leaves_out():
    import pyarrow as pa

    lake_py = lake_module()
    table = pa.table({"x": [10, 9, None, 2], "y": [1.0, 2.0, 3.0, 4.0]})
    svg = lake_py.chart_svg(table, {"x": "x", "y": "y"})
    assert re.findall(r"text-anchor=\"middle\">(\d+)<", svg) == ["2", "9", "10"]
    many = pa.table({"x": [1] * 14, "s": [f"s{i:02}" for i in range(14)], "y": [1.0] * 14})
    chart = lake_py.chart_svg(many, {"x": "x", "y": "y", "series": "s"})
    assert chart.count("<polyline") == 12
    assert "2 more series not drawn" in chart


def test_the_document_is_the_last_json_printed(monkeypatch):
    import sverify.cli as cli

    lake_py = lake_module()

    def main(argv):
        print(json.dumps({"noise": 1}, indent=2))
        print(json.dumps({"exit": 0, "nodes": []}))
        return 0

    monkeypatch.setattr(cli, "main", main)
    assert lake_py.sverify("refresh", "x") == (0, {"exit": 0, "nodes": []})
    monkeypatch.setattr(cli, "main", lambda argv: print("no document") or 0)
    code, doc = lake_py.sverify("refresh", "x")
    assert code == doc["exit"] == lake_py.ExitCode.ERROR


def test_the_alert_carries_what_a_hold_says_and_names_the_codes():
    lake_py = lake_module()
    held = {"exit": 7, "status": "held", "error": None, "alert": "### n\nHeld: 3 rows."}
    text = lake_py.alert([{"target": "pipelines/gdp.py:n", "exit": 7, "result": held}])
    assert "Held: 3 rows." in text
    assert "`[error]`" not in text
    assert "4 (refused)" in text


def test_the_last_change_is_no_maintenance_commit(tmp_path):
    import pyarrow as pa
    from deltalake import DeltaTable, write_deltalake

    uri = str(tmp_path / "t")
    write_deltalake(uri, pa.table({"a": [1]}))
    write_deltalake(uri, pa.table({"a": [2]}), mode="append")
    wrote = DeltaTable(uri).history(1)[0]["timestamp"]
    DeltaTable(uri).optimize.compact()
    assert DeltaTable(uri).history(1)[0]["operation"] == "OPTIMIZE"
    assert lake_module().last_change(DeltaTable(uri).history()) == wrote


def test_a_remote_lake_lists_every_table(tmp_path, monkeypatch):
    import pyarrow as pa
    from deltalake import write_deltalake

    write_deltalake(str(tmp_path / "unlisted"), pa.table({"a": [1]}))
    assert lake_module().tables(tmp_path.as_uri()) == ["unlisted"]


def test_status_pages_keep_to_their_node_and_hide_error_messages_without_data():
    lake_py = lake_module()

    def entry(name):
        return {"name": name, "rows": 1, "contract": {"node": "n"}}

    pipeline = {"file": "pipelines/gdp.py", "refresh": ["n"]}
    error = {"code": "error", "type": "RuntimeError", "message": "customer 12345"}
    refreshed = {
        "at": "2026-12-19T00:00:00+00:00",
        "runs": [
            {
                "target": "pipelines/gdp.py:n",
                "exit": 8,
                "result": {"error": error, "nodes": [{"node": "n", "write": None}]},
            }
        ],
    }
    now = datetime(2026, 12, 19, tzinfo=UTC)
    page = lake_py.status_page
    for data, shown in (("none", False), ("snapshot", True)):
        args = argparse.Namespace(data=data, banner=None)
        html = page(pipeline, [entry("a")], refreshed, [], now, args)
        assert ("customer 12345" in html) is shown
        assert 'href="a.html"' in html
    # Two tables of one node name: neither is the node's.
    html = page(pipeline, [entry("a"), entry("b")], refreshed, [], now, args)
    assert "a.html" not in html


def test_eurostat_codes_stay_text(tmp_path, monkeypatch):
    csv_text = "freq,geo,OBS_VALUE,OBS_FLAG,TIME_PERIOD\nA,NA,1,,2020\nA,0010,2,p,2020\nA,1e1,3,,2020\nA,10,4,,2020\n"
    (tmp_path / "d.csv").write_text(csv_text)
    monkeypatch.setenv("EUROSTAT_FIXTURES", str(tmp_path))
    monkeypatch.syspath_prepend(str(ROOT / "pipelines"))
    from _eurostat import read

    assert read("d", "k", None, ["freq", "geo"])["geo"].to_pylist() == ["NA", "0010", "1e1", "10"]


def test_a_table_page_proves_only_what_its_commit_recorded():
    """#4317: the check proves `x >= 0` of the code, the refresh that would
    commit it fails, and the stored rows hold `x = -1` under a record that
    promises nothing about `x`. The page shows the record's promises, not the
    check's."""
    lake = lake_module()
    entry = {
        "name": "t",
        "title": "t",
        "description": "",
        "source": None,
        "source_url": None,
        "rows": 1,
        "version": 0,
        "updated": "now",
        "schema": [("x", "int64")],
        "contract": {"node": "t", "not_null": ["x"], "checks": {}, "unique": [], "sources": {}},
        "words": {"guarantees": ["x >= 0"], "checks": ["s: x >= 0"]},
        "files": [],
        "chart": "",
        "chart_label": "",
        "preview": "",
    }
    page = lake.table_page(entry, ["t"], argparse.Namespace(banner=None))
    proved = page.split("<h2>Proved about every row</h2>")[1].split("</ul>")[0]
    assert "x is never NULL" in proved and "x &gt;= 0" not in proved
    assert "s: x &gt;= 0" in page  # what each refresh checks


def test_an_export_that_reads_back_otherwise_is_not_written(env, tmp_path, monkeypatch):
    import sverify as sv

    for name, value in env.items():
        monkeypatch.setenv(name, value)
    other = argparse.Namespace(verdict="unproved")
    monkeypatch.setattr(sv.Report, "from_substrait", lambda plan: other)
    problems = lake_module().export_plans("pipelines/gdp.py", tmp_path / "plans")
    assert len(problems) == 2 and all("reads back as unproved" in p for p in problems)
    assert not list(tmp_path.glob("plans/*"))


@pytest.mark.parametrize("name", ["index", "status-gdp"])
def test_a_table_whose_page_would_overwrite_another_is_named(env, tmp_path, name):
    """The catalog is refused, and names the page (#5958)."""
    lake("refresh", "--out", str(tmp_path / "refresh.json"), env=env)
    tables = Path(env["SVERIFY_LAKE"])
    shutil.copytree(tables / "gdp", tables / name)
    done = lake("catalog", "--out", str(tmp_path / "site"), "--stage", "production", env=env)
    assert done.returncode != 0 and f"{name}.html" in done.stderr
    assert not list((tmp_path / "site").glob("*.html"))


def test_the_default_query_of_an_oddly_named_table_runs(env, tmp_path):
    """The query box starts with a query over the view that `query.js` makes (#5959)."""
    duckdb = pytest.importorskip("duckdb")
    lake("refresh", "--out", str(tmp_path / "refresh.json"), env=env)
    tables = Path(env["SVERIFY_LAKE"])
    for name in ("order", "order-items"):
        shutil.copytree(tables / "gdp", tables / name)
    args = ("--out", str(tmp_path / "site"), "--stage", "production", "--data", "snapshot")
    done = lake("catalog", *args, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    for name in ("order", "order-items"):
        page = (tmp_path / "site" / f"{name}.html").read_text()
        sql = re.search(r"<textarea[^>]*>(.*?)</textarea>", page, re.S)
        con = duckdb.connect()
        con.execute(f'CREATE VIEW "{name}" AS SELECT 1 AS x')
        assert con.execute(html.unescape(sql.group(1))).fetchall() == [(1,)]


def test_the_status_page_reads_stepped_and_unquoted_schedules():
    """A minute field `5/15` runs at 5, 20, 35 and 50, and a schedule needs no
    quotes in YAML (#5960)."""
    lake = lake_module()
    assert lake.cron_values("5/15", 0, 59) == {5, 20, 35, 50}
    found = lake.CRON.findall("    - cron: 17 5 * * *  # daily\n    - cron: '1 2 * * *'\n")
    assert ["".join(g) for g in found] == ["17 5 * * *", "1 2 * * *"]


def test_a_catalog_never_clears_the_templates_own_folder(env, tmp_path):
    """A folder that isn't a catalog, such as the template's own `catalog/`, is
    never cleared (#5919)."""
    done = lake("catalog", "--out", str(ROOT / "catalog"), env=env)
    assert done.returncode != 0
    assert (ROOT / "catalog" / "style.css").exists()


def _refresh_with(monkeypatch, check_code, pipelines):
    """`cmd_refresh` with a stubbed check and CLI: the targets it ran."""
    lake = lake_module()
    ran: list[str] = []

    def fake_sverify(*args):
        ran.append(args[1])
        return 0, {"exit": 0, "nodes": []}

    monkeypatch.setattr(lake, "run_check", lambda a: (check_code, [{"file": "pipelines/gdp.py"}]))
    monkeypatch.setattr(lake, "sverify", fake_sverify)
    monkeypatch.setattr(lake, "config", lambda: {"pipeline": pipelines})
    monkeypatch.setattr(lake, "pipeline_files", lambda: ["pipelines/gdp.py"])
    args = argparse.Namespace(check="check.json", out=None, alert=None)
    return lake.cmd_refresh(args), ran


def test_a_failed_check_leaves_the_tables_unchanged(monkeypatch):
    """No target is refreshed after a failed check, or for a file the check
    doesn't read (#5962)."""
    pipelines = [{"file": "pipelines/gdp.py", "refresh": ["gdp"]}]
    code, ran = _refresh_with(monkeypatch, 1, pipelines)
    assert code == 1 and ran == []
    code, ran = _refresh_with(monkeypatch, 0, pipelines)
    assert code == 0 and ran == ["pipelines/gdp.py:gdp"]
    unchecked = [*pipelines, {"file": "tools/other.py", "refresh": ["x"]}]
    code, ran = _refresh_with(monkeypatch, 0, unchecked)
    assert code != 0 and ran == []


def test_drop_refuses_a_path_that_leaves_the_stage(tmp_path):
    """`staging/pr-7/../../production` is not inside the stage (#5919)."""
    production = tmp_path / "production"
    production.mkdir()
    root = tmp_path / "staging" / "pr-7" / ".." / ".." / "production"
    (tmp_path / "staging" / "pr-7").mkdir(parents=True)
    env = os.environ | {"SVERIFY_LAKE": str(root), "STAGE": "staging/pr-7"}
    done = lake("drop", env=env)
    assert done.returncode != 0 and production.exists()


def test_drop_says_when_a_file_could_not_be_deleted(tmp_path, monkeypatch):
    """It printed `dropped` and exited 0 (#5919)."""
    module = lake_module()
    root = tmp_path / "staging" / "pr-7" / "lake"
    root.mkdir(parents=True)
    monkeypatch.setenv("SVERIFY_LAKE", str(root))
    monkeypatch.setenv("STAGE", "staging/pr-7")

    def rmdir(*args, **kw):
        raise PermissionError("no")

    monkeypatch.setattr(os, "rmdir", rmdir)
    with pytest.raises(PermissionError):
        module.cmd_drop(argparse.Namespace())


def _publish(tmp_path, stage, change):
    """`publish-data.sh` run in a clone of a bare `data` branch: its exit code and
    the files the branch holds afterwards."""
    git = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t"}
    git |= {"GIT_COMMITTER_EMAIL": "t@t"}
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_REPOSITORY"} | git

    def run(*cmd, cwd):
        return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, check=False)

    tmp_path.mkdir(parents=True)
    remote, seed = tmp_path / "remote.git", tmp_path / "seed"
    run("git", "init", "-q", "--bare", "-b", "data", str(remote), cwd=tmp_path)
    seed.mkdir()
    run("git", "init", "-q", "-b", "data", cwd=seed)
    for f in ("production/gdp/a", "site/index.html", "staging/pr-7/gdp/a"):
        (seed / f).parent.mkdir(parents=True, exist_ok=True)
        (seed / f).write_text("1")
    run("git", "add", "-A", cwd=seed)
    run("git", "commit", "-qm", "1", cwd=seed)
    run("git", "push", "-q", str(remote), "data", cwd=seed)
    work = tmp_path / "work"
    work.mkdir(parents=True)
    run("git", "clone", "-q", "-b", "data", f"file://{remote}", "_data", cwd=work)
    change(work / "_data")
    done = subprocess.run(
        ["bash", str(ROOT / "scripts" / "publish-data.sh"), "m"],
        cwd=work,
        env=env | {"STAGE": stage},
        capture_output=True,
        text=True,
        check=False,
    )
    held = run("git", "ls-tree", "-r", "-z", "--name-only", "data", cwd=remote).stdout.split("\0")
    return done.returncode, held


def test_publish_data_writes_only_its_stage(tmp_path):
    """A refresh publishes `production/` and `site/`, a preview its own stage,
    and a change anywhere else fails the push (#5920)."""

    def production(d):
        (d / "production/gdp/b").write_text("2")
        (d / "production/größe").mkdir()
        (d / "production/größe/a").write_text("2")  # a name outside plain ASCII
        (d / "site/index.html").write_text("2")

    code, held = _publish(tmp_path / "a", "production", production)
    assert code == 0 and "production/gdp/b" in held and "production/größe/a" in held

    def stray(d):
        (d / "staging/pr-7/gdp/b").write_text("2")
        (d / "production/gdp/a").write_text("x")

    code, held = _publish(tmp_path / "b", "staging/pr-7", stray)
    assert code != 0 and "staging/pr-7/gdp/b" not in held
