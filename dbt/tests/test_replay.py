"""The replay of dbt packages' integration projects (#859, `sverify_dbt.replay`):
its ledgers, and how it records a project's tests."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from sverify_dbt import check, replay
from sverify_dbt.manifest import load


@pytest.fixture(scope="module")
def ledgers() -> dict[str, dict]:
    return {
        p.stem: json.loads(p.read_text())
        for p in sorted(replay.LEDGERS.glob("*.json"))
        if p.name != "constructs.json"
    }


def test_one_ledger_per_source(ledgers) -> None:
    assert set(ledgers) == set(replay.SOURCES)
    for name, led in ledgers.items():
        source = replay.SOURCES[name]
        assert (led["repo"], led["tag"], led["commit"], led["license"]) == (
            source.repo,
            source.tag,
            source.commit,
            source.license,
        )
        assert all("@" in p for p in led["packages"])


#: dbt could not run a test because the suite's project does not install its macro.
_UNINSTALLED_MACRO = re.compile(
    r"is undefined\. This can happen when calling a macro that does not exist"
)


def _dbt_accepts(r: dict) -> bool:
    """Whether a proved record agrees with dbt's own run: a test `pass`es, a constraint's
    model builds (`success`). A test dbt could not run (`error`) is accepted only for a
    reason the replay recognises, the one dbt said in that run (ruling 486, Q67)."""
    if r["dbt"] == "error" and r.get("kind") != "constraint":
        return bool(_UNINSTALLED_MACRO.search(r.get("dbt_error", "")))
    return r["dbt"] == ("success" if r.get("kind") == "constraint" else "pass")


def test_no_proved_test_fails_in_dbt(ledgers) -> None:
    """A test sverify-dbt proves passes in dbt's own run of the project, or dbt could
    not run it for a recognised reason (a macro the suite's project does not install);
    it never fails or warns there, which would make it `unsound`. A constraint it proves
    is on a model dbt builds (`success`)."""
    for name, led in ledgers.items():
        assert led["unsound"] == 0, name
        for key, r in led["results"].items():
            if r["outcome"] != "proved":
                continue
            assert not r.get("unsound"), f"{name}: {key}"
            assert _dbt_accepts(r), f"{name}: {key}: {r}"


def test_a_proved_test_dbt_could_not_run_needs_a_reason_it_recognises() -> None:
    proved = {"outcome": "proved", "dbt": "error"}
    assert not _dbt_accepts(proved)
    assert not _dbt_accepts(proved | {"dbt_error": "Runtime Error in test t: Binder Error"})
    macro = "t: … is undefined. This can happen when calling a macro that does not exist."
    assert _dbt_accepts(proved | {"dbt_error": macro})
    assert _dbt_accepts({"outcome": "proved", "dbt": "pass"})
    assert not _dbt_accepts({"outcome": "proved", "dbt": "error", "kind": "constraint"})


def test_the_summary_says_how_many_proofs_dbt_confirmed(ledgers) -> None:
    """Any figure quoted from the replay is the confirmed count (ruling 486)."""
    for name, led in ledgers.items():
        proved = [r for r in led["results"].values() if r["outcome"] == "proved"]
        assert led["proved_confirmed_by_dbt"] == sum(
            r["dbt"] in ("pass", "success") for r in proved
        )
        assert led["proved_dbt_could_not_run"] == sum(r["dbt"] == "error" for r in proved), name


def test_two_constraints_of_one_label_keep_their_records() -> None:
    """Two checks on one column are both `check(col)`; the second overwrote the first (Q65)."""
    from types import SimpleNamespace as NS

    def c(status: str) -> NS:
        return NS(label="check(a)", status=status, why=None)

    model = NS(
        enforced=True,
        refused=None,
        unique_id="model.p.m",
        name="m",
        tests=[],
        constraints=[c("proved"), c("not_proved")],
    )
    records = replay._records(NS(tests={}, relations={}), NS(models=[model]), {})
    assert {k: r["outcome"] for k, r in records.items()} == {
        "m::check(a)": "proved",
        "m::check(a)#2": "not proved",
    }


def test_summaries_count_the_results(ledgers) -> None:
    for led in ledgers.values():
        counts = {k: 0 for k in replay.OUTCOMES}
        for r in led["results"].values():
            counts[r["outcome"]] += 1
        assert led["summary"] == counts


def test_every_refusal_waits_on_an_issue_or_is_by_design(ledgers) -> None:
    for name, led in ledgers.items():
        for key, r in led["results"].items():
            if r["outcome"] in ("refused", "not checked"):
                assert r.get("issue") or r.get("design"), f"{name}: {key}: {r}"


def test_every_construct_entry_is_used(ledgers) -> None:
    reasons = [
        r.get("construct") or r.get("why") or ""
        for led in ledgers.values()
        for r in led["results"].values()
    ]
    for c in json.loads(replay.CONSTRUCTS.read_text())["constructs"]:
        assert any(c["match"] in x for x in reasons), c["match"]
        assert ("issue" in c) != ("design" in c), c


def test_records_name_every_test_and_flag_a_proof_dbt_contradicts(shop: Path) -> None:
    proj = load(shop)
    result = check(proj, counterexamples=0)
    records = replay._records(proj, result, {})
    tests = {k: r for k, r in records.items() if r.get("kind") != "constraint"}
    assert len(tests) == len(proj.tests)
    enforced = [c for m in result.models if m.enforced for c in m.constraints]
    assert len(records) - len(tests) == len(enforced)
    assert {r["outcome"] for r in records.values()} <= set(replay.OUTCOMES)
    proved = [
        uid
        for uid, t in proj.tests.items()
        if records[uid.split(".", 2)[-1]]["outcome"] == "proved"
    ]
    assert proved, "the shop proves some of its tests"
    failed = replay._records(proj, result, {proved[0]: "fail"})
    assert failed[proved[0].split(".", 2)[-1]].get("unsound") is True
    assert not any(r.get("unsound") for r in records.values())
    # A constraint it proves on a model whose build dbt fails is unsound too.
    held = [
        (m.unique_id, c.label)
        for m in result.models
        if m.enforced and not m.refused
        for c in m.constraints
        if c.status == "proved"
    ]
    assert held, "the shop proves a constraint of an enforced contract"
    model, label = held[0]
    broken = replay._records(proj, result, {model: "error"}, {model: "Database Error: x"})
    record = broken[f"{model.split('.', 2)[-1]}::{label}"]
    assert record.get("unsound") is True
    # A failed build ends in `error` however it failed; the message is what a maintainer reads.
    assert record["dbt_error"] == "Database Error: x"
    assert replay._unsound("k", record) == f"k: {record['test']} (dbt said: Database Error: x)"


def test_an_entry_waiting_on_a_closed_issue_is_found() -> None:
    ledgers = {
        "src": {
            "results": {
                "a": {"issue": 1, "outcome": "refused"},
                "b": {"issue": 1, "outcome": "refused"},
                "c": {"issue": 2, "outcome": "refused"},
                "d": {"design": "x", "outcome": "refused"},
            }
        }
    }
    states = {1: "CLOSED", 2: "OPEN"}
    assert replay.closed_issues(ledgers, states.get) == [
        "#1 is closed; 2 entries wait on it, such as src: a"
    ]
    assert replay.closed_issues(ledgers, lambda n: None) == []


def test_an_unsound_entry_fails_however_the_ledger_reads(monkeypatch, tmp_path) -> None:
    """#859: a proof dbt's own run contradicts exits 2, which fails CI, and is
    read from the fresh run: a ledger that records it, or not, changes nothing.
    A changed outcome alone exits 1, which CI turns into a warning."""
    source = replay.SOURCES["dbt-utils"]
    fresh = {
        "packages": [],
        "results": {
            "t": {"test": "unique(id)", "outcome": "proved", "dbt": "fail", "unsound": True}
        },
    }
    monkeypatch.setattr(replay, "run", lambda s: fresh)
    monkeypatch.setattr(replay, "LEDGERS", tmp_path)
    monkeypatch.setattr(replay, "closed_issues", lambda *a, **k: [])
    assert replay.main(["dbt-utils", "--write"]) == 2  # the ledger now records it
    assert replay.main(["dbt-utils", "--check"]) == 2  # and it still fails
    fresh["results"]["t"].update(dbt="pass", unsound=False)
    fresh["results"]["t"].pop("unsound")
    assert replay.main(["dbt-utils", "--check"]) == 1  # the outcome changed: a warning
    assert source.name == "dbt-utils"


def test_a_project_dbt_refuses_names_dbt_s_error_without_its_path(tmp_path) -> None:
    """A project dbt cannot parse is listed with dbt's own first error, and
    without the temporary path, so a re-recorded ledger only changes where
    the reason does."""
    project = tmp_path / "case"
    out = (
        "12:00:01  Running with dbt=1.12.6\n"
        "12:00:02  Encountered an error:\nParsing Error\n"
        f"  Invalid test config in {project}/models/x.yml\n"
    )
    assert (
        replay.dbt_error(out, project)
        == "Parsing Error: Invalid test config in <project>/models/x.yml"
    )
    # A wrapper that ends in an error's kind: the next line gives the cause.
    nested = "Parsing Error\n  Error reading replay: schema.yml - Runtime Error\n    Syntax error\n"
    assert replay.dbt_error(nested, project) == (
        "Parsing Error: Error reading replay: schema.yml - Runtime Error: Syntax error"
    )
    # Colours and timestamps are not part of the reason.
    coloured = "\x1b[0m10:12:13  Runtime Error in model m (models/m.sql)\n"
    assert replay.dbt_error(coloured, project) == "Runtime Error in model m (models/m.sql)"
    assert replay.dbt_error("12:00:01  Running with dbt=1.12.6\n", project) == "no manifest written"
    e = ValueError(f"no {tmp_path}/case/target/manifest.json: run dbt in {tmp_path}/case")
    assert str(tmp_path) not in replay._unpathed(e, str(tmp_path))


def test_dbt_runs_under_the_source_s_environment_and_vars(monkeypatch, tmp_path) -> None:
    """dbt-core's sources tests read a schema from an environment variable and
    `--vars` their fixtures set: the replay passes the source's own."""
    seen = {}

    def fake(cmd, **kw):
        seen.update(cmd=cmd, env=kw.get("env"))
        return replay.subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(replay.subprocess, "run", fake)
    source = replay.SOURCES["dbt-core"]
    replay._dbt(tmp_path, "build", source=source)
    assert seen["env"]["DBT_TEST_SCHEMA_NAME_VARIABLE"] == "test_run_schema"
    i = seen["cmd"].index("--vars")
    assert json.loads(seen["cmd"][i + 1]) == {
        "test_run_schema": "main",
        "test_loaded_at": '"updated_at"',
    }
    replay._dbt(tmp_path, "deps")
    assert "--vars" not in seen["cmd"] and seen["env"] is None


def test_projects_side_by_side_give_the_serial_run_s_records_in_its_order(
    monkeypatch, tmp_path
) -> None:
    """`--jobs`: a suite's projects finish out of order on a pool, and its
    records, their order and the projects it could not read are the serial
    run's."""
    import time
    from concurrent.futures import ThreadPoolExecutor

    from sverify_dbt import replay_suites

    source = replay.SOURCES["dbt-core"]
    cases = [
        replay_suites.Case(f"tests.functional.m.Test{i}", {"tests/t.sql": "select 1"}, {})
        for i in range(8)
    ]

    def projects(root: Path, pkg: str) -> tuple[list, dict]:
        # Every folder of the suite gives the same classes, under its own package.
        return [
            replay_suites.Case(c.name.replace(".m.", f".{root.name}."), c.files, {}) for c in cases
        ], {}

    def fake_replay(project: Path, src, quiet: bool = False) -> dict:
        i = int(project.name[-1])
        time.sleep(0.01 * (8 - i))  # the later projects finish first
        if i == 3:
            raise replay.DbtRefused("dbt refuses the project: no manifest written")
        return {f"t{i}": {"test": f"unique(id{i})", "outcome": "proved", "dbt": "pass"}}

    monkeypatch.setattr(replay, "_clone", lambda s: tmp_path)
    monkeypatch.setattr(replay_suites, "projects", projects)
    monkeypatch.setattr(replay_suites, "write", lambda case, project: project.mkdir(parents=True))
    monkeypatch.setattr(replay, "_replay", fake_replay)
    serial = replay.run(source)
    with ThreadPoolExecutor(4) as pool:
        side_by_side = replay.run(source, pool)
    assert side_by_side == serial
    assert list(side_by_side["results"]) == list(serial["results"])
    assert len(serial["results"]) == 7 * len(source.folders)
    assert len(serial["unextracted"]) == len(source.folders)
