"""The nightly fuzz run's ledger (`sverify_dev.fuzz_nightly`), without running
a fuzzer."""

import json

import pytest

from _repo import needs_repo

nightly = pytest.importorskip("sverify_dev.fuzz_nightly")


def test_shape_blanks_literals_and_spacing():
    assert nightly.shape("SELECT  1.5, 'a''b'\n FROM t WHERE i > 42") == (
        "SELECT ?, ? FROM t WHERE i > ?"
    )


@pytest.mark.parametrize(
    ("text", "cls"),
    [
        ("DuckDB raises Error('x')", "error"),
        ("Lean: [(nan,)]", "nan"),
        ("[(inf,)]", "inf"),
        ("[(None,)]", "null"),
        ("[(-0.0,)]", "negzero"),
        ("[(1,)] vs [(2,)]", "value"),
    ],
)
def test_value_class(text, cls):
    assert nightly.value_class(text) == cls


def _batch(path, suite, seed, **files):
    path.mkdir()
    meta = {
        "suite": suite,
        "seed": seed,
        "seconds": 60,
        "status": "ok",
        "elapsed": 61,
        "peak_rss_mb": 900,
        "date": "2026-11-19",
    }
    (path / "batch.json").write_text(json.dumps(meta))
    for name, text in files.items():
        target = path / name.replace("__", "/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    return path


CORE = json.dumps(
    [
        {
            "oracle": "rows:polars",
            "sql": "SELECT i + 1 FROM t",
            "detail": "Lean: [(None,)]",
            "extra": {},
            "seed": 7,
        }
    ]
)
JUNIT = """<testsuites><testsuite><testcase classname="tests.test_floats" name="test_sum[x]">
<failure type="AssertionError" message="assert nan == 0.0"/></testcase>
<testcase classname="tests.test_floats" name="test_ok"/></testsuite></testsuites>"""


def test_merge_dedups_by_signature_and_marks_new(tmp_path):
    a = _batch(tmp_path / "a", "core", 7, **{"core.json": CORE})
    # The same mismatch with other literals: one signature.
    b = _batch(tmp_path / "b", "core", 8, **{"core.json": CORE.replace("+ 1", "+ 2")})
    h = _batch(tmp_path / "h", "hypothesis:1/6", 9, **{"junit.xml": JUNIT})
    ledger, night = nightly.merge({}, [a, b, h])
    assert len(ledger["entries"]) == 2
    core = next(e for e in ledger["entries"].values() if e["suite"] == "core")
    assert core["count"] == 2 and core["seeds"] == [7, 8]
    assert core["signature"] == ["core:rows:polars", "SELECT i + ? FROM t", "null"]
    hyp = next(e for e in ledger["entries"].values() if e["suite"] != "core")
    assert hyp["signature"] == [
        "hypothesis:AssertionError",
        "tests/test_floats.py::test_sum",
        "nan",
    ]
    assert "--hypothesis-seed=9" in hyp["repro"]
    assert all(f["new"] for f in night[:1])

    again, night2 = nightly.merge(ledger, [a])
    assert not any(f["new"] for f in night2)
    assert again["entries"][night2[0]["id"]]["count"] == 3


def test_report_lists_stopped_batches_and_new_findings(tmp_path):
    a = _batch(tmp_path / "a", "core", 7, **{"core.json": CORE})
    ledger, night = nightly.merge({}, [a])
    lost = {
        "suite": "duckdb:float_special",
        "seed": 3,
        "status": "memory",
        "elapsed": 40,
        "peak_rss_mb": 7300,
    }
    held = [
        {
            "rule": rule,
            "engine": "polars",
            "sql": f"SELECT {n}",
            "blind": n == 1,
            "columns": ["SUM"],
        }
        for n, rule in enumerate(("order", "order", "overflow"))
    ]
    only = {"engine": "spark", "sql": "SELECT 1"}
    excused = {"tagged": 3, "on the data": 2, "guard": 5, "report only": [only]}
    excused = {**excused, "held": held, "added": 7}
    text = nightly.report(night, [*ledger["last_batches"], lost, {**lost, "excused": excused}])
    assert "data breaks: 3\n" in text and "found on the data: 2\n" in text
    assert "has their data): 1\n  - `spark: SELECT 1`\n" in text
    assert "rules out: 5\n" in text
    assert "in an open order: 7. " in text and "order of addition: 2 (SUM 2)\n" in text
    assert "than the values: 1\n  - `polars: SELECT 1`\n" in text
    assert "overflowing part-way: 1\n  - `polars: SELECT 2`\n" in text
    text = nightly.report(night, [*ledger["last_batches"], lost])
    assert "2 batches (1 stopped), 1 distinct signatures, 1 new, 1 without an explanation" in text
    assert "unexplained: 1\nclosed-issue rules: 0\n" in text
    assert "`duckdb:float_special` seed 3: memory" in text
    assert "## Unexplained" in text and "repro fuzz-ledger.json" in text


def test_repro_writes_a_core_case_and_prints_its_replay(tmp_path, monkeypatch, capsys):
    a = _batch(tmp_path / "a", "core", 7, **{"core.json": CORE})
    ledger, night = nightly.merge({}, [a])
    path = tmp_path / "ledger.json"
    path.write_text(json.dumps(ledger))
    monkeypatch.setattr(nightly.tempfile, "gettempdir", lambda: str(tmp_path))
    nightly.main(["repro", str(path), night[0]["id"]])
    out = capsys.readouterr().out
    assert (
        "sverify_dev.fuzz --replay" in out and (tmp_path / f"fuzz-{night[0]['id']}.json").exists()
    )


@pytest.mark.slow
def test_batch_stops_at_its_wall_time_and_records_it(tmp_path, monkeypatch):
    sleeper = ([nightly.sys.executable, "-c", "import time; time.sleep(60)"], {})
    monkeypatch.setattr(nightly, "command", lambda *a: sleeper)
    rec = nightly.batch("core", 1, 1, tmp_path / "b", timeout=1, rss_mb=10**6)
    assert rec["status"] == "timeout" and rec["elapsed"] < 30
    assert json.loads((tmp_path / "b" / "batch.json").read_text())["status"] == "timeout"


CASE = {
    "sql": "SELECT i + 7 FROM t",
    "query": {
        "sql": "SELECT i + 7 FROM t",
        "out": {},
        "ordered": False,
        "base": None,
        "tlp_pred": None,
    },
    "tables": {"t": [], "u": []},
}


@pytest.mark.slow
def test_a_stopped_batch_records_the_case_it_was_on(tmp_path, monkeypatch):
    # The fuzzer writes each case to $SVERIFY_FUZZ_PROGRESS before checking
    # it; here the "case" hangs and the wall-time limit stops the batch.
    code = (
        "import json, os, time; "
        f"open(os.environ['SVERIFY_FUZZ_PROGRESS'], 'w').write(json.dumps({CASE!r})); "
        "time.sleep(60)"
    )
    monkeypatch.setattr(nightly, "command", lambda *a: ([nightly.sys.executable, "-c", code], {}))
    rec = nightly.batch("core", 4, 1, tmp_path / "b", timeout=3, rss_mb=10**6)
    assert rec["status"] == "timeout"
    ledger, night = nightly.merge({}, [tmp_path / "b"])
    (entry,) = ledger["entries"].values()
    assert entry["signature"] == ["core:timeout", "SELECT i + ? FROM t", "timeout"]
    assert entry["example"]["sql"] == CASE["sql"]
    assert "sverify_dev.fuzz --replay" in entry["repro"]


def test_a_stopped_test_batch_names_each_workers_test(tmp_path):
    d = _batch(tmp_path / "h", "hypothesis:2/6", 5)
    meta = json.loads((d / "batch.json").read_text())
    (d / "batch.json").write_text(json.dumps({**meta, "status": "memory"}))
    (d / "progress.json.gw1").write_text(json.dumps({"node": "tests/test_numeric.py::test_sum"}))
    (found,) = nightly.findings(d)
    assert found["sig"] == ["hypothesis:memory", "tests/test_numeric.py::test_sum", "memory"]
    assert "--hypothesis-seed=5" in found["repro"]


def test_the_checker_over_its_cap_is_a_memory_finding(tmp_path):
    over = json.dumps(
        [
            {
                "oracle": "checker",
                "sql": "SELECT 1",
                "detail": "memory cap: substrait-check used "
                "5000 MB on one request, over its cap of 4096 MB",
                "extra": {"plan": "{}"},
            }
        ]
    )
    duck = json.dumps(
        {
            "results": [
                {
                    "cls": "checker_memory",
                    "sql": "SELECT 2 FROM t",
                    "detail": "memory cap: ...",
                    "plan": "{}",
                }
            ]
        }
    )
    a = _batch(tmp_path / "a", "core", 1, **{"core.json": over})
    b = _batch(tmp_path / "b", "duckdb:float_arith", 2, **{"duckdb__fuzz__float_arith.json": duck})
    ledger, _ = nightly.merge({}, [a, b])
    sigs = sorted(e["signature"] for e in ledger["entries"].values())
    assert sigs == [
        ["core:checker", "SELECT ?", "memory"],
        ["duckdb:float_arith:checker", "SELECT ? FROM t", "memory"],
    ]


def test_a_duckdb_fuzz_disagreement_that_verify_flags_is_no_finding(tmp_path):
    flagged = {
        "cls": "disagree",
        "sql": "SELECT COALESCE(i, (i // i)) FROM t",
        "lean": "error: Substrait.Issue.divByZero",
        "duckdb": "[[0]]",
        "reason": "verify: division by zero: i / i",
        "raises": ["division by zero"],
    }
    silent = {**flagged, "reason": None, "sql": "SELECT i % -1 FROM t"}
    duck = json.dumps({"results": [flagged, silent]})
    b = _batch(
        tmp_path / "b", "duckdb:int_division", 2, **{"duckdb__fuzz__int_division.json": duck}
    )
    ledger, _ = nightly.merge({}, [b])
    # Only the query `verify` does not flag stays (the rule for `% -1` is tested below).
    [entry] = ledger["entries"].values()
    assert entry["signature"][1] == "SELECT i % -? FROM t"


@needs_repo
def test_the_modulus_rule_explains_a_duckdb_eval_order_mismatch(tmp_path):
    # `i % -1` raises in DuckDB 2.0.0 at MIN (`duckdb-R15-int-modulus`); the
    # reference gives 0. The shipped rule names the fact, whatever the literal.
    mod = {
        "cls": "disagree",
        "sql": "SELECT i % -1 FROM t",
        "lean": "[[0]]",
        "duckdb": "error: Out of Range Error: Overflow in modulus of -9223372036854775808 % -1",
        "reason": None,
    }
    duck = json.dumps({"results": [mod]})
    b = _batch(tmp_path / "b", "duckdb:eval_order", 2, **{"duckdb__fuzz__eval_order.json": duck})
    ledger, night = nightly.merge({}, [b], nightly.load_rules())
    [entry] = ledger["entries"].values()
    assert entry["signature"] == ["duckdb:eval_order", "SELECT i % -? FROM t", "error"]
    assert entry["explained"] == "fact duckdb-R15-int-modulus"
    assert nightly.rule_problems(nightly.load_rules()) == []


@pytest.mark.slow
def test_a_crashed_fuzzer_is_not_ok_and_names_its_last_case(tmp_path, monkeypatch):
    code = (
        "import json, os, sys; "
        f"open(os.environ['SVERIFY_FUZZ_PROGRESS'], 'w').write(json.dumps({CASE!r})); "
        "sys.exit(1)"
    )
    monkeypatch.setattr(nightly, "command", lambda *a: ([nightly.sys.executable, "-c", code], {}))
    # A relative --out, as the workflow passes it: the batch writes there all the same.
    monkeypatch.chdir(tmp_path)
    rec = nightly.batch("core", 4, 1, nightly.Path("out"), timeout=30, rss_mb=10**6)
    assert rec["status"] == "exit 1"
    (found,) = nightly.findings(tmp_path / "out")
    assert found["sig"] == ["core:crash", "SELECT i + ? FROM t", "crash"]


RULES = [
    {"kind": "core:rows:polars", "shape": r"i \+ \?", "class": "null", "issue": 1234},
    {"kind": "hypothesis:AssertionError", "shape": "test_floats", "fact": "duckdb-F1"},
]


@needs_repo
def test_a_rule_explains_its_signatures_only(tmp_path):
    a = _batch(tmp_path / "a", "core", 7, **{"core.json": CORE})
    h = _batch(tmp_path / "h", "hypothesis:1/6", 9, **{"junit.xml": JUNIT})
    ledger, night = nightly.merge({}, [a, h], RULES)
    assert sorted(e["explained"] for e in ledger["entries"].values()) == ["#1234", "fact duckdb-F1"]
    # Another value class is another mismatch: the rule doesn't cover it.
    nan = _batch(tmp_path / "n", "core", 8, **{"core.json": CORE.replace("None", "nan")})
    _, night = nightly.merge({}, [nan], RULES)
    assert night[0]["explained"] is None
    text = nightly.report(night, [])
    assert "1 without an explanation" in text and "## Unexplained" in text


def test_a_rule_naming_a_closed_issue_explains_nothing(tmp_path):
    a = _batch(tmp_path / "a", "core", 7, **{"core.json": CORE})
    _, night = nightly.merge({}, [a], RULES)
    text = nightly.report(night, [], closed={1234})
    assert "1 without an explanation" in text and "which is closed" in text
    assert "unexplained: 1\nclosed-issue rules: 1 (#1234)\n" in text
    assert len(nightly.warnings(night, closed={1234})) == 1
    assert nightly.warnings(night) == []


def test_rule_problems_name_bad_rules(tmp_path):
    (tmp_path / "docs" / "upstream" / "bugs").mkdir(parents=True)
    (tmp_path / "docs" / "upstream" / "bugs" / "DUCK-1.json").write_text("{}")
    rules = [
        {"kind": "k", "shape": "(", "issue": 1},
        {"kind": "k", "shape": "x", "fact": "nope"},
        {"kind": "k", "shape": "x", "upstream": "DUCK-1"},
        {"kind": "k", "shape": "x", "issue": 1, "fact": "duckdb-F1"},
    ]
    problems = nightly.rule_problems(rules, tmp_path)
    assert [p.split(":")[0] for p in problems] == ["rule 0", "rule 1", "rule 3"]


def test_a_rule_can_ask_for_the_findings_detail(tmp_path):
    """Two findings of one signature: the one that no rule explains counts."""
    rules = [{"kind": "core:rows:polars", "shape": "/", "detail": "Subnormal", "issue": 1}]
    known = {"oracle": "rows:polars", "sql": "SELECT d / d FROM t", "detail": "Subnormal error"}
    other = {**known, "detail": "Some other error"}
    for i, found in enumerate(([known], [known, other], [other, known])):
        b = _batch(tmp_path / str(i), "core", 7, **{"core.json": json.dumps(found)})
        ledger, night = nightly.merge({}, [b], rules)
        shown = other if other in found else known
        [entry] = ledger["entries"].values()
        assert entry["explained"] == ("#1" if shown is known else None)
        assert entry["example"] == shown
        text = nightly.report(night, [])
        assert f"unexplained: {int(shown is other)}\n" in text and ", 1 new, " in text
        assert len(nightly.warnings(night)) == int(shown is other)


T_ = "SELECT i AS x, s AS y FROM t WHERE b"
U_ = "SELECT k AS x, v AS y FROM u WHERE TRUE"
CROSSED_UNION = (
    "SELECT DISTINCT TRUE AS c0 FROM (SELECT q.k FROM "
    "(SELECT k FROM u UNION ALL SELECT k FROM u) AS q CROSS JOIN (SELECT 0.25 AS z1) AS z) AS q"
)
SP_14 = (
    "java.lang.ClassCastException: cannot assign instance of X to field "
    "org.apache.spark.sql.execution.UnionExec.children of type Y"
)
TWO_SUMS = "SELECT SUM(d) AS c0, AVG(j) AS c1 FROM t"
SUM_STOP = "sverify: integer overflow in SUM: -9223372036854775809"


@pytest.mark.parametrize(
    ("oracle", "sql", "detail", "why"),
    [
        ("rows:polars", "SELECT d / d FROM t", "polars raises SubnormalDivisor('…')", True),
        ("rows:polars", "SELECT d / d FROM t", "polars raises ComputeError('…')", False),
        ("rows:spark", CROSSED_UNION, f"spark raises Py4JJavaError: {SP_14}", True),
        ("portable:spark", CROSSED_UNION, f"spark raises Py4JJavaError: {SP_14}", True),
        ("rows:spark", CROSSED_UNION, f"spark raises E: SparkException: failed: {SP_14}", True),
        ("rows:spark", CROSSED_UNION, "spark raises Py4JJavaError: java.lang.E: x", False),
        ("rows:spark", "SELECT k FROM u", f"spark raises Py4JJavaError: {SP_14}", False),
        *(
            (f"rows:{engine}", sql, f"{engine} raises E: {text}", why)
            for engine in ("duckdb", "spark")
            for sql, text, why in [
                (TWO_SUMS, f"{SUM_STOP} (Lean: [(inf, -4.6e+18)])", True),
                (TWO_SUMS, f"{SUM_STOP} (Lean: [(-inf, -4.6e+18)])", True),
                # A finite SUM(d) breaks no second assumption, so the raise is another bug's.
                (TWO_SUMS, f"{SUM_STOP} (Lean: [(3.5, -4.6e+18)])", False),
                (TWO_SUMS, "sverify: division by zero (Lean: [(inf, -4.6e+18)])", False),
                ("SELECT AVG(j) AS c1 FROM t", f"{SUM_STOP} (Lean: [(-4.6e+18,)])", False),
            ]
        ),
        *(
            ("runtime", sql.replace("INPUTS", f"{T_} {op} {U_}"), "DuckDB raises E", why)
            for op, sql, why in [
                # The two the nightly found: a raising filter over the set operation.
                ("INTERSECT", "SELECT COUNT(x) AS c FROM (INPUTS) AS q WHERE (x = (x // x))", True),
                ("EXCEPT", "SELECT COUNT(x) AS c0 FROM (INPUTS) AS q WHERE (x = (- x))", True),
                ("UNION", "SELECT COUNT(x) AS c0 FROM (INPUTS) AS q WHERE (x = (- x))", False),
                # The raise is elsewhere: in the output, a sort, a group or a branch.
                ("INTERSECT", "SELECT 10 // x AS y FROM (INPUTS) AS q WHERE x > 1", False),
                ("INTERSECT", "SELECT x FROM (INPUTS) AS q WHERE x > 1 ORDER BY 10 // x", False),
                ("EXCEPT", "SELECT x FROM (INPUTS) AS q WHERE x > 1 GROUP BY (- x)", False),
                ("EXCEPT", "INPUTS AND 10 // k > 1", False),
            ]
        ),
    ],
)
def test_the_shipped_rules_explain_what_they_name(oracle, sql, detail, why):
    sig = nightly.signature(f"core:{oracle}", nightly.shape(sql), "error")
    found = nightly.explanation(sig, nightly.load_rules(), detail)
    assert (found is not None) == why


def test_a_decisions_batch_has_findings_and_a_replay_of_its_own(tmp_path):
    cmd, _ = nightly.command("decisions", 3, 60, tmp_path)
    assert "sverify_dev.decision_fuzz" in cmd
    empty = [{"oracle": "empty", "sql": "ties | every engine", "detail": "no plan gave rows"}]
    b = _batch(tmp_path / "b", "decisions", 7, **{"core.json": json.dumps(empty)})
    ledger, night = nightly.merge({}, [b])
    [entry] = ledger["entries"].values()
    assert entry["signature"][0] == "decisions:empty" and entry["explained"] is None
    assert "decision_fuzz --replay" in entry["repro"]
    assert len(nightly.warnings(night)) == 1


@needs_repo
def test_the_explanations_file_is_well_formed():
    assert nightly.rule_problems(nightly.load_rules()) == []


def test_a_spark_core_batch_runs_the_written_plans_on_spark(tmp_path):
    # #3727: `core:spark` runs the written plans on Spark.
    cmd, _ = nightly.command("core:spark", 3, 60, tmp_path)
    assert cmd[cmd.index("--engine") + 1] == "spark"
    assert "--engine" not in nightly.command("core", 3, 60, tmp_path)[0]


def test_a_class_test_keeps_its_class_and_its_parameter_in_the_repro(tmp_path):
    assert nightly.test_node("tests.test_a.TestK", "test_m[x-1]") == (
        "tests/test_a.py::TestK::test_m[x-1]"
    )
    junit = """<testsuites><testsuite><testcase classname="tests.test_a.TestK" name="test_m[x 1]">
<failure type="AssertionError" message="boom"/></testcase></testsuite></testsuites>"""
    d = _batch(tmp_path / "h", "hypothesis:1/6", 9, **{"junit.xml": junit})
    (found,) = nightly.findings(d)
    assert found["sig"][1] == "tests/test_a.py::TestK::test_m"
    assert "'tests/test_a.py::TestK::test_m[x 1]'" in found["repro"]


def test_a_disagreement_on_rows_is_not_covered_by_a_division_flag(tmp_path):
    rows = {
        "cls": "disagree",
        "sql": "SELECT i + 1, i // j FROM t",
        "lean": "[[1, 2]]",
        "duckdb": "[[1, 3]]",
        "reason": "verify: division by zero: i / j",
    }
    d = _batch(
        tmp_path / "b",
        "duckdb:int_division",
        2,
        **{"duckdb__fuzz__x.json": json.dumps({"results": [rows]})},
    )
    assert len(nightly.findings(d)) == 1


def test_a_rule_that_names_no_fact_explains_nothing(tmp_path):
    rules = [{"kind": "core:rows", "shape": "SELECT", "fact": "NOPE-1"}]
    assert nightly.usable_rules(rules) == []
    a = _batch(tmp_path / "a", "core", 7, **{"core.json": CORE})
    _, night = nightly.merge({}, [a], rules)
    assert night[0]["explained"] is None


def test_an_old_batchs_findings_are_not_the_new_batchs(tmp_path, monkeypatch):
    out = tmp_path / "b"
    _batch(out, "core", 7, **{"core.json": CORE, "progress.json": "{}"})
    (out / "duckdb").mkdir()
    (out / "duckdb" / "x.json").write_text("{}")
    dies = ([nightly.sys.executable, "-c", "import sys; sys.exit(3)"], {})
    monkeypatch.setattr(nightly, "command", lambda *a: dies)
    rec = nightly.batch("core", 8, 1, out, timeout=30, rss_mb=10**6)
    assert rec["status"] == "exit 3"
    assert not (out / "core.json").exists() and not (out / "duckdb").exists()
    assert nightly.findings(out) == []


def test_a_test_run_that_failed_without_a_failed_test_is_a_crash(tmp_path, monkeypatch):
    # Exit 1 and no junit file: pytest ended before it said what failed.
    dies = ([nightly.sys.executable, "-c", "import sys; sys.exit(1)"], {})
    monkeypatch.setattr(nightly, "command", lambda *a: dies)
    rec = nightly.batch("hypothesis:1/6", 8, 1, tmp_path / "b", timeout=30, rss_mb=10**6)
    assert rec["status"] == "exit 1"


def test_the_report_names_what_makes_the_night_incomplete(tmp_path):
    a = _batch(tmp_path / "a", "core", 7, **{"core.json": CORE})
    ledger, night = nightly.merge({}, [a])
    assert "incomplete: 0\n" in nightly.report(night, ledger["last_batches"])
    text = nightly.report(night, ledger["last_batches"], caveats=["the fuzz jobs ended failure"])
    assert "incomplete: 1\n" in text and "- the fuzz jobs ended failure" in text


def test_a_raise_of_another_kind_than_the_flagged_issue_is_a_finding():
    other = {
        "cls": "disagree",
        "sql": "SELECT SUM(i), i // 1 FROM t",
        "lean": "[[1, 1]]",
        "duckdb": "error: Out of Range Error: Overflow in addition",
        "reason": "verify: division by zero: i / 1",
        "raises": ["overflow", "SUM overflow", "cast out of range"],
    }
    assert not nightly.covered_by_verify(other)
    assert nightly.covered_by_verify({**other, "raises": ["division by zero"]})


@pytest.mark.parametrize(
    ("counts", "why"),
    [
        ({"cases": 900, "compared": 400, "broken": 0, "without_rows": ["edges"]}, "case of edges"),
        ({"cases": 900, "compared": 400, "broken": 45}, None),
        ({"cases": 900, "compared": 400, "broken": 46}, "failed on 46 of 900 cases"),
        ({"cases": 900, "compared": 0, "broken": 0}, "compared nothing in 900 cases"),
        ({"cases": 0, "compared": 0, "broken": 0}, "compared nothing in 0 cases"),
        ({}, None),  # pytest's, which fails its own tests
    ],
)
def test_a_suite_that_tests_nothing_fails_its_job(tmp_path, monkeypatch, capsys, counts, why):
    """Findings leave the run green. A suite that is broken does not: after #5003 `decisions` had
    2,003 findings, all its own error, in a green run."""
    record = {"suite": "decisions", "status": "ok", "counts": counts}
    monkeypatch.setattr(nightly, "batch", lambda *a: record)
    argv = ["batch", "decisions", "--seed", "1", "--out", str(tmp_path)]
    if why is None:
        nightly.main(argv)
        assert "::error" not in capsys.readouterr().out
    else:
        with pytest.raises(SystemExit) as failed:
            nightly.main(argv)
        assert failed.value.code == 1 and why in capsys.readouterr().out


def test_a_suite_that_crashes_fails_its_job_and_leaves_the_night_incomplete(tmp_path, monkeypatch):
    """The release gate reads `unexplained` and `incomplete`: a night whose suite fell over at its
    first line must not read clean."""
    crash = ([nightly.sys.executable, "-c", "import no_such_module"], {})
    monkeypatch.setattr(nightly, "command", lambda *a: crash)
    batches = tmp_path / "batches"
    with pytest.raises(SystemExit):
        nightly.main(["batch", "core", "--seed", "1", "--out", str(batches / "b")])
    ledger, report = tmp_path / "ledger.json", tmp_path / "report.md"
    nightly.main(["merge", "--ledger", str(ledger), "--report", str(report), str(batches)])
    text = report.read_text()
    assert "incomplete: 1\n" in text and "`core`: the suite ended by itself (exit 1)" in text


@pytest.mark.parametrize("status", ["memory", "timeout"])
def test_a_batch_stopped_at_its_limit_leaves_the_job_green(status):
    assert nightly.broken({"suite": "core", "status": status, "counts": {}}) is None


@pytest.mark.parametrize("suite", ["core", "core:spark", "decisions", "sql", "duckdb:int_overflow"])
def test_every_search_writes_its_counts(tmp_path, suite):
    argv, _env = nightly.command(suite, 7, 60, tmp_path)
    assert argv[argv.index("--counts") + 1] == str(tmp_path / "counts.json")


def test_a_findings_detail_says_what_the_engine_said():
    fuzz = pytest.importorskip("sverify_dev.fuzz")

    class Said(Exception):
        def __init__(self, text: str):
            self.text = text

        def __str__(self) -> str:
            return self.text

        def __repr__(self) -> str:
            return "Said()"

    java = (
        "An error occurred while calling o1.x.\n: E: aborted\n\tat a.b\nCaused by: J: why\n\tat c"
    )
    assert fuzz.said(Said(java)) == "Said: J: why"
    assert fuzz.said(Said("[CODE] text\nmore")) == "Said: [CODE] text"
    assert fuzz.said(ValueError("x")) == "ValueError('x')"
