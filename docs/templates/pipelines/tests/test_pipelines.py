"""The workflows' steps on the recorded Eurostat response: check, refresh,
refresh again, the catalog, and a refresh that the data refuses.

    pip install pytest && pytest

No network: `EUROSTAT_FIXTURES` points the sources at tests/fixtures/.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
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

    done = lake("drop", env=env)
    assert done.returncode == 0
    assert not Path(env["SVERIFY_LAKE"]).exists()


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
    monkeypatch.setattr(m, "cmd_check", lambda args: 1)
    monkeypatch.setattr(m, "config", lambda: {"pipeline": []})
    alert = tmp_path / "alert.md"
    args = argparse.Namespace(
        check=str(tmp_path / "check.json"), out=str(tmp_path / "r.json"), alert=str(alert)
    )
    assert m.cmd_refresh(args) == 1
    assert json.loads((tmp_path / "r.json").read_text())["exit"] == 1
    assert "### `check`" in alert.read_text()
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
