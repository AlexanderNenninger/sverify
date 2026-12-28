"""The `sverify` command (#744, API review I1–I5): discovery, exit codes, the
JSON document and its schema, the github and sarif formats,
`check --fix`, `refresh`, `explain`, the time budget and DuckDB's memory
limit."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import sverify as sv
from sverify.cli import ExitCode, discover, main, summary
from sverify.cli._main import split_target

HEAD = """\
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import DeltaSink, StaticSource

orders = StaticSource(
    pa.table({"id": [1, 2, 3], "customer": ["a", "b", "a"], "amount": [30, 5, 50]}),
    name="orders",
)
"""

PROVED = """
@sv.transform(
    requires={"orders": [_.amount >= 0, _.amount < 1000, sv.unique("id")]},
    ensures=[_.amount > 10, sv.unique("id")],
)
def paid(orders):
    return orders.filter(orders.amount > 10)


p = orders.pipe(paid)
"""

NOT_PROVED = """
@sv.transform(ensures=[_.amount > 20])
def paid(orders):
    return orders.filter(orders.amount > 10)


p = orders.pipe(paid)
"""

NEEDS = """
@sv.transform()
def doubled(orders):
    return orders.select(orders.id, doubled=orders.amount * 2)


d = orders.pipe(doubled)
"""


def write(tmp_path: Path, body: str, name: str = "pipeline.py") -> Path:
    path = tmp_path / name
    path.write_text(HEAD + textwrap.dedent(body))
    return path


def run(capsys, *argv: str) -> tuple[int, str]:
    code = main(list(argv))
    return code, capsys.readouterr().out


SCHEMAS = Path(sv.__file__).resolve().parent / "schemas"


def run_json(capsys, *argv: str) -> tuple[int, dict]:
    """The command's JSON document, checked against the CLI's schema, and
    each embedded report against the report's."""
    code, out = run(capsys, *argv, "--format", "json")
    doc = json.loads(out)
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(doc, json.loads((SCHEMAS / "cli.schema.json").read_text()))
    report = json.loads((SCHEMAS / "report.schema.json").read_text())
    for item in doc.get("items", []):
        if item["report"] is not None:
            jsonschema.validate(item["report"], report)
    assert doc["exit"] == code
    return code, doc


def test_a_proved_file_exits_0_with_its_contract_in_words(tmp_path, capsys):
    code, out = run(capsys, "check", str(write(tmp_path, PROVED)))
    assert code == 0
    lines = out.splitlines()
    assert lines[0].startswith("Contract of ")
    assert "  The output guarantees:" in lines
    assert "    paid (p): amount > 10; no two rows share id" in lines
    assert "  Each refresh checks on the data:" in lines
    assert any(line.startswith("    paid (p): orders: amount ≥ 0") for line in lines)
    assert "paid (p): proved" in lines
    assert lines[-1] == "paid (p): proved"  # no bare status line after the node's own


def test_a_file_that_is_not_proved_exits_1_with_codes(tmp_path, capsys):
    code, out = run(capsys, "check", str(write(tmp_path, NOT_PROVED)))
    assert code == 1
    assert "  Not proved:" in out
    assert "[may_be_false]" in out
    assert "counterexample:" in out
    assert "NOT proved" in out and out.splitlines()[-1] != "not proved"


def test_the_json_document(tmp_path, capsys):
    path = write(tmp_path, NOT_PROVED)
    code, doc = run_json(capsys, "check", str(path))
    assert code == 1
    assert doc["format"] == 2
    assert doc["command"] == "check"
    assert (doc["exit"], doc["status"]) == (1, "not_proved")
    assert doc["file"] == str(path)
    assert doc["error"] is None
    assert doc["unchecked"] == []
    assert set(doc["budget"]) == {"timeout", "elapsed"}
    [item] = doc["items"]
    assert set(item) == {"name", "nodes", "status", "relaxations", "summary", "links", "report"}
    assert (item["name"], item["nodes"], item["status"]) == ("paid", ["p"], "not_proved")
    assert set(item["summary"]) == {"guarantees", "checks", "not_proved"}
    assert item["report"]["format"] == 7 and item["report"]["proved"] is False


def test_one_node_of_a_file(tmp_path, capsys):
    path = write(tmp_path, PROVED + NOT_PROVED.replace("paid", "late").replace("p =", "q ="))
    code, doc = run_json(capsys, "check", f"{path}:p")
    assert code == 0
    assert [i["nodes"] for i in doc["items"]] == [["p"]]
    code, doc = run_json(capsys, "check", f"{path}:late")
    assert code == 1
    assert [i["name"] for i in doc["items"]] == ["late"]


def test_every_node_is_checked_though_one_fails(tmp_path, capsys):
    """An unproved node does not stop discovery: the ones after it are
    checked too."""
    path = write(tmp_path, NOT_PROVED + PROVED.replace("paid", "ok").replace("p =", "q ="))
    d = discover(path)
    assert d.error is None
    assert [(c.name, c.status) for c in d.checked] == [("paid", "not_proved"), ("ok", "proved")]
    assert d.checked[1].nodes == ["q"]


def test_an_unsupported_construct_exits_3(tmp_path, capsys):
    body = """
    import ibis

    @sv.transform()
    def noisy(orders):
        return orders.select(orders.id, r=ibis.random())


    n = orders.pipe(noisy)
    """
    code, doc = run_json(capsys, "check", str(write(tmp_path, body)))
    assert code == 3
    assert (doc["status"], doc["error"]["code"]) == ("unsupported", "unsupported")
    assert "ibis.random()" in doc["error"]["message"]


def test_needed_preconditions_have_a_code(tmp_path, capsys):
    path = write(tmp_path, NEEDS)
    code, out = run(capsys, "check", str(path))
    assert code == 1
    assert out.count("[needs]") == 2
    code, doc = run_json(capsys, "check", str(path))
    [item] = doc["items"]
    assert {(n["table"], n["column"], n["op"]) for n in item["report"]["needs"]} == {
        ("orders", "amount", ">="),
        ("orders", "amount", "<"),
    }


def test_diff_shows_the_fix_and_fix_writes_it(tmp_path, capsys):
    path = write(tmp_path, NEEDS)
    before = path.read_text()
    code, out = run(capsys, "check", str(path), "--diff")
    assert code == 1
    assert '+@sv.transform(requires={"orders": [' in out
    # It says what the fix does to the input (#881 1.4, ruling 219 D4).
    assert "narrow the input each node accepts: its sources must meet them" in out
    assert path.read_text() == before
    code, doc = run_json(capsys, "check", str(path), "--fix")
    assert code == 0, doc
    assert doc["applied"] is True
    [fix] = doc["fixes"]
    assert fix["placed"] and set(fix["requires"]) == {"orders"}
    assert '@sv.transform(requires={"orders": [_.amount.isnull() | (_.amount >= -2**62)' in (
        path.read_text()
    )
    code, _ = run(capsys, "check", str(path))
    assert code == 0


SUM_ONLY = """
@sv.transform(ensures=[_.total > 0])
def per_customer(orders):
    return orders.group_by("customer").agg(total=orders.amount.sum() * 2 + 1)


p = orders.pipe(per_customer)
"""


def test_diff_names_the_other_fixes_where_no_precondition_helps(tmp_path, capsys):
    """An unbounded SUM needs a row cap, not a `requires` the checker infers:
    `--diff` prints the report's hint instead of a dead end (#1485)."""
    path = write(tmp_path, SUM_ONLY)
    code, out = run(capsys, "check", str(path), "--diff")
    assert "No preconditions to add: no proof" not in out
    assert "sv.max_rows(" in out
    assert "$" not in out


@pytest.mark.parametrize(
    "decorator",
    [
        '@sv.transform(requires={"orders": [_.id >= 0]})',
        '@sv.transform(requires={"orders": []})',
        "@sv.transform(requires=[_.id >= 0])",
        '@sv.transform(requires={"other": []} if False else {})',
    ],
)
def test_fix_extends_requires(tmp_path, capsys, decorator):
    path = write(tmp_path, NEEDS.replace("@sv.transform()", decorator))
    code, doc = run_json(capsys, "check", str(path), "--fix")
    [fix] = doc["fixes"]
    if "if False" in decorator:
        assert not fix["placed"] and "not a literal" in fix["why"]
        assert code == 1
        return
    assert fix["placed"], fix
    assert code == 0, doc
    text = path.read_text()
    assert "_.amount.isnull() | (_.amount < 2**62)" in text
    if "_.id >= 0" in decorator:
        assert "[_.id >= 0, _.amount.isnull()" in text


def test_a_transform_never_applied_is_not_proved(tmp_path, capsys):
    body = """
    @sv.transform(ensures=[_.amount > 10])
    def paid(orders):
        return orders.filter(orders.amount > 10)
    """
    code, doc = run_json(capsys, "check", str(write(tmp_path, body)))
    assert code == 1
    assert doc["unchecked"] == ["paid"]


def test_declared_schemas_let_check_prove_an_unapplied_transform(tmp_path, capsys):
    body = """
    @sv.transform(
        requires=[_.amount >= 0, _.amount < 2**62],
        ensures=[_.amount >= 0],
        schemas={"orders": {"id": "int64", "amount": "int64"}},
    )
    def paid(orders):
        return orders.filter(orders.amount > 10)
    """
    code, doc = run_json(capsys, "check", str(write(tmp_path, body)))
    assert code == 0
    assert doc["unchecked"] == []
    [item] = doc["items"]
    assert (item["name"], item["status"]) == ("paid", "proved")


def test_declared_schemas_report_what_is_not_proved(tmp_path, capsys):
    body = """
    @sv.transform(
        ensures=[_.amount > 10], schemas={"orders": {"id": "int64", "amount": "int64"}}
    )
    def paid(orders):
        return orders.filter(orders.amount > 0)
    """
    code, doc = run_json(capsys, "check", str(write(tmp_path, body)))
    assert code == 1
    [item] = doc["items"]
    assert item["status"] == "not_proved"


def test_schemas_must_name_the_parameters():
    with pytest.raises(TypeError, match="must name each parameter"):

        @sv.transform(schemas={"other": {"id": "int64"}})
        def paid(orders):
            return orders


def test_a_broken_link_is_reported(tmp_path, capsys):
    body = """
    @sv.transform(ensures=[sv.unique("id")])
    def first(orders):
        return orders.distinct(on="id", keep="first") if False else orders


    @sv.transform(requires={"t": [_.amount >= 0]})
    def second(t):
        return t


    s = orders.pipe(first).pipe(second)
    """
    d = discover(write(tmp_path, body))
    second = next(c for c in d.checked if c.name == "second")
    assert second.status == "not_proved"
    assert second.links and "amount" in second.links[0]


def test_usage_errors_exit_2_and_errors_8(tmp_path, capsys):
    code, doc = run_json(capsys, "check", str(tmp_path / "missing.py"))
    assert code == 2 and doc["status"] == "usage"
    path = write(tmp_path, PROVED)
    assert main(["check", str(path), "--no-such-flag"]) == 2
    assert main(["check", str(path), "--fix", "--diff"]) == 2
    assert main(["refresh", f"{path}:p", "--format", "sarif"]) == 2
    capsys.readouterr()
    code, doc = run_json(capsys, "refresh", str(path))
    assert code == 2 and "<file>:<node>" in doc["error"]["message"]
    code, doc = run_json(capsys, "check", f"{path}:nope")
    assert code == 2
    assert "has no node or transform 'nope'" in doc["error"]["message"]
    code, doc = run_json(
        capsys, "check", str(write(tmp_path, "raise RuntimeError('boom')\n", "b.py"))
    )
    assert code == 8 and doc["error"]["message"] == "boom"


def test_a_refresh_at_import_is_refused_while_checking(tmp_path, capsys):
    code, doc = run_json(capsys, "check", str(write(tmp_path, PROVED + "p.refresh()\n")))
    assert code == 8
    assert "__name__" in doc["error"]["message"]


def test_explain_and_the_full_report(tmp_path, capsys):
    code, out = run(capsys, "explain", "may_be_false")
    assert code == 0 and out.startswith("[may_be_false] ")
    code, doc = run_json(capsys, "explain", "may-be-false")  # kebab case reads too
    assert (code, doc["code"], doc["level"]) == (0, "may_be_false", "error")
    assert doc["status"] == "ok"  # it verified nothing (#6325)
    code, doc = run_json(capsys, "explain", "no-such-code")
    assert code == 2
    path = write(tmp_path, NOT_PROVED)
    code, out = run(capsys, "check", f"{path}:p", "--full")
    assert code == 1
    assert "  ensures (_.amount > 20): NOT proved" in out


def test_every_code_check_prints_is_explained():
    from typing import get_args

    from sverify.cli import _explain
    from sverify.report import UnprovedReason

    reasons = get_args(UnprovedReason)
    assert all(_explain.explain(r) for r in reasons)
    kinds = ["division by zero", "overflow", "cast out of range", "negative exponent"]
    kinds += ["domain error", "SUM overflow", "overflow to infinity"]
    assert all(_explain.explain(k) for k in kinds)


def test_every_error_code_the_cli_prints_is_explained():
    """The CLI prints a `SverifyError`'s own `code` (#3620), and `sverify
    explain` explains each one, and every code `_classify` gives otherwise."""
    import sverify.errors as errors
    from sverify.cli import _explain
    from sverify.cli._main import _classify

    exported = (getattr(errors, n) for n in errors.__all__)
    classes = [c for c in exported if isinstance(c, type) and issubclass(c, errors.SverifyError)]
    # An instance without its arguments: `_classify` reads only its class.
    bare = {c: type(c.__name__, (c,), {"__init__": lambda self: None})() for c in classes}
    printed = {c: _classify(e)[1] for c, e in bare.items()}
    assert all(code == c.code for c, code in printed.items())
    codes = {*printed.values(), "usage", "timeout", "error"}
    assert {"not_proved", "memory_limit", "precondition_failed", "route_refused"} <= codes
    assert not sorted(c for c in codes if not _explain.explain(c))


def test_the_time_budget_reports_what_was_proved(tmp_path, capsys):
    body = (
        PROVED
        + """

@sv.transform()
def slow(orders):
    import time

    time.sleep(60)
    return orders


s = orders.pipe(slow)
"""
    )
    code, doc = run_json(capsys, "check", str(write(tmp_path, body)), "--timeout", "3")
    assert code == 5
    assert doc["error"]["code"] == "timeout"
    assert [(i["name"], i["status"]) for i in doc["items"]] == [
        ("paid", "proved"),
        ("slow", "unfinished"),
    ]
    assert doc["items"][1]["report"] is None


def test_the_time_budget_comes_from_the_environment(tmp_path, capsys, monkeypatch):
    path = write(tmp_path, PROVED)
    monkeypatch.setenv("SVERIFY_TIMEOUT", "0.000001")
    code, _ = run(capsys, "check", str(path))
    assert code == 5
    monkeypatch.setenv("SVERIFY_TIMEOUT", "0")  # off
    code, doc = run_json(capsys, "check", str(path))
    assert code == 0 and doc["budget"]["timeout"] == 0


def _strict(text: str) -> list[dict]:
    """The JSON documents of `text`, refusing `Infinity` and `NaN`, which JSON lacks."""

    def refuse(constant: str) -> None:
        raise ValueError(f"{constant} is no JSON")

    return [json.loads(line, parse_constant=refuse) for line in text.splitlines()]


@pytest.mark.parametrize("source", ["flag", "environment"])
def test_an_unbounded_time_budget_is_zero_in_the_json(tmp_path, capsys, monkeypatch, source):
    """`--timeout inf` leaves the call unbounded, as `0` does: both write `0`,
    for one target and for several (#4958)."""
    flags = []
    if source == "flag":
        flags = ["--timeout", "inf"]
    else:
        monkeypatch.setenv("SVERIFY_TIMEOUT", "inf")
    path = write(tmp_path, PROVED)
    other = tmp_path / "other.py"
    other.write_text(path.read_text())
    for targets in ([path], [path, other]):
        code, out = run(capsys, "check", *map(str, targets), *flags, "--format", "json")
        docs = _strict(out)
        assert code == 0 and len(docs) == len(targets)
        assert {d["budget"]["timeout"] for d in docs} == {0}


def test_refresh_runs_a_node(tmp_path, capsys):
    sink = tmp_path / "lake" / "paid"
    body = PROVED + f"\nstored = p.write(DeltaSink({str(sink)!r}))\n"
    path = write(tmp_path, body)
    code, doc = run_json(capsys, "refresh", f"{path}:stored")
    assert code == 0, doc
    [node] = doc["nodes"]
    assert node["node"] == "paid"
    assert node["write"]["inserts"] == 2
    assert node["credentials"] == []  # #4323 K53: listed, here none
    code, out = run(capsys, "refresh", f"{path}:stored", "--timeout", "0.000001")
    assert code == 5 and "budget exceeded" in out


def test_a_failed_refresh_reports_the_nodes_it_wrote_first(tmp_path, capsys):
    """#4323 K45: an upstream node's write stays, so the error's JSON lists it."""
    first, second = tmp_path / "lake" / "paid", tmp_path / "lake" / "joined"
    body = (
        PROVED
        + f"""
stored = p.write(DeltaSink({str(first)!r}))
bad = StaticSource(pa.table({{"id": [1, 1]}}), name="bad")


@sv.transform(requires={{"bad": [sv.unique("id")]}})
def joined(paid, bad):
    return paid.semi_join(bad, "id")


out = stored.pipe(joined, bad=bad).write(DeltaSink({str(second)!r}))
"""
    )
    code, doc = run_json(capsys, "refresh", f"{write(tmp_path, body)}:out")
    assert code != 0 and doc["error"] is not None, doc
    assert [n["node"] for n in doc["nodes"]] == ["paid"]
    assert doc["nodes"][0]["write"]["inserts"] == 2


def test_a_source_errors_message_stays_out_of_the_refresh_json(tmp_path, capsys):
    """#4323 K48: without --examples, a source's own exception shows its
    type alone, since its message may quote the data."""
    body = """
class Leaky(Exception):
    pass


class Broken(StaticSource):
    def snapshot(self, version=None):
        raise Leaky("customer alice@example.com owes 42")


broken = Broken(pa.table({"id": [1]}), name="broken")
p = broken.pipe(sv.transform()(lambda broken: broken))
"""
    path = write(tmp_path, body)
    code, doc = run_json(capsys, "refresh", f"{path}:p")
    assert code != 0 and doc["error"]["type"] == "Leaky"
    assert "alice" not in json.dumps(doc)
    code, doc = run_json(capsys, "refresh", f"{path}:p", "--examples")
    assert "alice@example.com" in doc["error"]["message"]


def test_console_lineage_leaves_json_stdout_one_document(tmp_path, capsys):
    """`--format json --lineage console`: the events go to stderr, the
    document alone to stdout (#4275)."""
    sink = tmp_path / "lake" / "paid"
    path = write(tmp_path, PROVED + f"\nstored = p.write(DeltaSink({str(sink)!r}))\n")
    code = main(["refresh", f"{path}:stored", "--format", "json", "--lineage", "console"])
    out, err = capsys.readouterr()
    assert code == 0
    assert json.loads(out)["nodes"][0]["node"] == "paid"
    assert '"eventType": "COMPLETE"' in err


def test_refresh_refuses_an_unproved_node(tmp_path, capsys):
    code, doc = run_json(capsys, "refresh", f"{write(tmp_path, NOT_PROVED)}:p")
    assert code == 1
    assert doc["error"]["type"] == "UnverifiedRunError"
    assert doc["error"]["code"] == "not_proved"


def test_refresh_and_check_agree_on_an_unproved_fused_node(tmp_path, capsys):
    """#4878 (ruling 492 A8): `paid` is fused into `later`, not written; the
    refresh is refused as not proved, as `check` reports `paid`."""
    sink = tmp_path / "lake" / "later"
    body = (
        NOT_PROVED
        + f"""
@sv.transform()
def later(paid):
    return paid.select(paid.id, paid.amount)


stored = p.pipe(later).write(DeltaSink({str(sink)!r}))
"""
    )
    path = write(tmp_path, body)
    code, doc = run_json(capsys, "check", str(path))
    assert code == 1 and any(i["status"] == "not_proved" for i in doc["items"])
    code, doc = run_json(capsys, "refresh", f"{path}:stored")
    assert code == 1
    assert doc["error"]["type"] == "UnverifiedRunError"
    assert doc["error"]["code"] == "not_proved"
    assert "paid (fused into later" in doc["error"]["message"]
    assert not sink.exists()


MEMORY = """
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import DeltaSink, StaticSource

N = 2_000_000
orders = StaticSource(
    pa.table({"id": pa.array(range(N)), "customer": pa.array([i % 1000 for i in range(N)])}),
    name="orders",
)


@sv.transform()
def ids(orders):
    return orders.group_by("customer").aggregate(n=orders.id.nunique())


stored = orders.pipe(ids).write(DeltaSink(SINK))
"""


@pytest.mark.slow
def test_a_duckdb_memory_breach_exits_5_and_writes_nothing(tmp_path):
    """In a process of its own: the limit is the process's DuckDB's."""
    sink, breached = tmp_path / "lake" / "ids", tmp_path / "lake" / "breached"
    path, small = tmp_path / "big.py", tmp_path / "small.py"
    path.write_text(MEMORY.replace("SINK", repr(str(sink))))
    small.write_text(MEMORY.replace("SINK", repr(str(breached))))
    env = {**os.environ, "SVERIFY_TIMEOUT": "0", "SVERIFY_TEMP_DIRECTORY": str(tmp_path / "spill")}

    def refresh(file: Path, *extra: str, **env_: str) -> subprocess.Popen[str]:
        argv = [sys.executable, "-m", "sverify.cli", "refresh", f"{file}:stored"]
        return subprocess.Popen(
            [*argv, "--engine", "duckdb", "--format", "json", *extra],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={**env, **env_},
        )

    # The breach and a run with room, at once: each writes a sink of its own.
    over = refresh(small, "--memory-limit", "20MB", SVERIFY_TEMP_DIRECTORY=str(tmp_path / "over"))
    room = refresh(path, SVERIFY_MEMORY_LIMIT="2GB")
    (out, err), (room_out, room_err) = over.communicate(), room.communicate()
    assert over.returncode == 5, err
    doc = json.loads(out)
    assert doc["error"]["code"] == "memory_limit"
    assert doc["error"]["type"] == "MemoryLimitError"
    assert not breached.exists()
    assert room.returncode == 0, room_out + room_err
    assert sink.exists()
    env["SVERIFY_MEMORY_LIMIT"] = "2GB"
    # A breach after an earlier commit leaves that commit as it was (M7).
    from deltalake import DeltaTable

    from sverify.io import DeltaSink

    version, contract = DeltaTable(str(sink)).version(), DeltaSink(str(sink)).contract()
    assert contract is not None
    # A new version of the source, in another file (Python caches the first's
    # bytecode), so the refresh computes again.
    newer = tmp_path / "newer.py"
    newer.write_text(path.read_text().replace('name="orders",', 'name="orders", version=2,'))
    again = [sys.executable, "-m", "sverify.cli", "refresh", f"{newer}:stored"]
    again += ["--engine", "duckdb", "--format", "json"]
    done = subprocess.run(
        [*again, "--memory-limit", "20MB"], capture_output=True, text=True, env=env
    )
    assert done.returncode == 5, done.stdout + done.stderr
    assert json.loads(done.stdout)["error"]["code"] == "memory_limit"
    after = (DeltaTable(str(sink)).version(), DeltaSink(str(sink)).contract())
    assert after == (version, contract)


def test_several_targets_exit_with_the_worst_and_skip_a_plain_module(tmp_path, capsys):
    """`check a.py b.py` checks each in turn and exits with the worst code
    (#2772); among several, a module with no transform is skipped (#2773)."""
    proved = str(write(tmp_path, PROVED, "proved.py"))
    unproved = str(write(tmp_path, NOT_PROVED, "unproved.py"))
    plain = tmp_path / "plain.py"
    plain.write_text("x = 1\n")
    code, out = run(capsys, "check", proved, str(plain), unproved)
    assert code == 1
    assert "paid (p): proved" in out and "NOT proved" in out
    assert f"{plain}: skipped, it defines no contracted transform" in out
    assert run(capsys, "check", str(plain))[0] == 2  # alone, still a usage error
    assert run(capsys, "check", proved, str(plain))[0] == 0


def test_json_is_one_compact_document_per_line_for_any_number_of_targets(tmp_path, capsys):
    """One target is one line, which is also the whole output as one document; a
    failure before the loop is one line too (#4944)."""
    proved = str(write(tmp_path, PROVED, "proved.py"))
    other = str(write(tmp_path, NOT_PROVED, "other.py"))
    for targets in ([proved], [proved, other]):
        _, out = run(capsys, "check", *targets, "--format", "json")
        assert len(out.splitlines()) == len(targets)
        assert [json.loads(line)["command"] for line in out.splitlines()] == ["check"] * len(
            targets
        )
    assert len(json.loads(run(capsys, "check", proved, "--format", "json")[1])) > 1
    code, out = run(capsys, "check", str(tmp_path / "missing.py"), "--format", "json")
    assert code == 2 and len(out.splitlines()) == 1
    code, out = run(capsys, "check", proved, other, "--fix", "--format", "json")
    assert code == 2 and len(out.splitlines()) == 1 and json.loads(out)["status"] == "usage"


def test_several_targets_print_json_lines_and_one_sarif_run(tmp_path, capsys):
    proved = str(write(tmp_path, PROVED, "proved.py"))
    unproved = str(write(tmp_path, NOT_PROVED, "unproved.py"))
    missing = str(tmp_path / "missing.py")
    plain = tmp_path / "plain.py"
    plain.write_text("x = 1\n")
    code, out = run(capsys, "check", proved, unproved, str(plain), missing, "--format", "json")
    docs = [json.loads(line) for line in out.splitlines()]
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((SCHEMAS / "cli.schema.json").read_text())
    for doc in docs:
        jsonschema.validate(doc, schema)
    assert [d["status"] for d in docs] == ["proved", "not_proved", "skipped", "usage"]
    assert code == 2
    code, out = run(capsys, "check", proved, unproved, str(plain), "--format", "sarif")
    (sarif_run,) = json.loads(out)["runs"]
    rules = [r["id"] for r in sarif_run["tool"]["driver"]["rules"]]
    assert code == 1 and sarif_run["results"]
    assert all(rules[r["ruleIndex"]] == r["ruleId"] for r in sarif_run["results"])
    code, out = run(capsys, "check", proved, unproved, "--format", "junit")
    from xml.etree import ElementTree

    root = ElementTree.fromstring(out)
    assert code == 1 and [s.get("name") for s in root] == [proved, unproved]


def test_fix_takes_one_target(tmp_path, capsys):
    a, b = (str(write(tmp_path, NEEDS, f"{n}.py")) for n in "ab")
    assert run(capsys, "check", a, b, "--fix")[0] == 2


def _dbt_is(monkeypatch, *, installed: bool) -> None:
    """Make `sverify_dbt` look installed or not, to the one lookup that asks; every
    other module is found as it is (a stub for all would break lazy imports)."""
    import importlib.util

    real = importlib.util.find_spec
    monkeypatch.setattr(
        "importlib.util.find_spec",
        lambda name, *a, **k: (
            (object() if installed else None) if name == "sverify_dbt" else real(name, *a, **k)
        ),
    )


def test_a_dbt_project_needs_sverify_dbt(tmp_path, capsys, monkeypatch):
    (tmp_path / "dbt_project.yml").write_text("name: x\n")
    _dbt_is(monkeypatch, installed=False)
    code, doc = run_json(capsys, "check", str(tmp_path))
    assert code == 2
    assert "sverify-dbt" in doc["error"]["message"]


def test_a_dbt_check_that_gives_no_document_is_an_error_of_its_target(
    tmp_path, capsys, monkeypatch
):
    """A sverify-dbt of another release, or one that crashes, leaves no JSON that
    agrees with its exit status: the project's own error document stands in its
    place, and the other targets still run (#4957)."""
    (tmp_path / "dbt_project.yml").write_text("name: x\n")
    other = write(tmp_path, PROVED, "proved.py")
    _dbt_is(monkeypatch, installed=True)  # core has no sverify-dbt
    calls: list[list[str]] = []

    def call(argv: list[str], **_: object) -> subprocess.CompletedProcess:
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 2, stdout="")

    monkeypatch.setattr("subprocess.run", call)
    code, out = run(capsys, "check", str(tmp_path), str(other), "--format", "json")
    docs = [json.loads(line) for line in out.splitlines()]
    assert calls[0][:3] == [sys.executable, "-m", "sverify_dbt.cli"]
    # sverify-dbt's own usage error (argparse exits 2) stays a usage error, not an 8.
    assert [d["status"] for d in docs] == ["usage", "proved"] and code == 2
    assert docs[0]["error"]["code"] == "usage"
    assert "exited 2 without a JSON document" in docs[0]["error"]["message"]


def test_a_dbt_project_gets_the_flags_sverify_dbt_parses(tmp_path, capsys, monkeypatch):
    """`sverify check <dbt dir>` hands sverify-dbt the format, the timeout and
    the memory limit, each a flag its parser takes (#891): a rejected flag
    would raise `SystemExit`."""
    sverify_dbt_cli = pytest.importorskip("sverify_dbt.cli")
    (tmp_path / "dbt_project.yml").write_text("name: x\n")
    seen: list[list[str]] = []

    def call(argv: list[str], **_: object) -> subprocess.CompletedProcess:
        seen.append(argv)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = sverify_dbt_cli.main(argv[3:])
        return subprocess.CompletedProcess(argv, code, stdout=out.getvalue())

    monkeypatch.setattr("subprocess.run", call)
    for fmt in ("json", "github", "sarif"):
        code, _ = run(capsys, "check", str(tmp_path), "--format", fmt)
        assert code == 2 and seen[-1][-2:] == ["--format", fmt]  # no target/manifest.json
    code, _ = run(capsys, "check", str(tmp_path), "--timeout", "5", "--memory-limit", "1GB")
    assert code == 2
    assert seen[-1][-4:] == ["--timeout", "5", "--memory-limit", "1GB"]


def test_a_source_with_a_schema_is_checked_without_its_table(tmp_path, capsys):
    """`DeltaSource(uri, schema=...)` lets `check` prove a transform over a table
    that does not exist here: no credentials, no network (#1485, 18)."""
    path = tmp_path / "pipeline.py"
    path.write_text(
        textwrap.dedent(
            """\
            import pyarrow as pa
            import sverify as sv
            from ibis import _
            from sverify.io import DeltaSource

            orders = DeltaSource(
                "s3://no-such-bucket/orders",
                schema=pa.schema([("id", pa.int64()), ("amount", pa.int64())]),
            )


            @sv.transform(requires={"orders": [_.amount >= 0]}, ensures=[_.amount > 10])
            def paid(orders):
                return orders.filter(orders.amount > 10)


            p = orders.pipe(paid)
            """
        )
    )
    code, doc = run_json(capsys, "check", str(path))
    assert code == 0, doc
    [item] = doc["items"]
    assert (item["name"], item["status"]) == ("paid", "proved")


def test_split_target():
    assert split_target("a/b.py:paid") == (Path("a/b.py"), "paid")
    assert split_target("a/b.py") == (Path("a/b.py"), None)
    assert split_target(r"C:\x\b.py") == (Path(r"C:\x\b.py"), None)
    assert split_target(r"C:\x\b.py:p") == (Path(r"C:\x\b.py"), "p")


def test_summary_of_a_report():
    import ibis

    import sverify as sv

    t = ibis.table({"id": "int64", "amount": "int64"}, name="orders")
    report = sv.verify(
        t.filter(t.amount > 10),
        requires={"orders": [ibis._.amount >= 0, ibis._.amount < 100]},
        ensures=[ibis._.amount > 10, ibis._.id.notnull()],
    )
    s = summary(report)
    assert s["guarantees"] == ["amount > 10"]
    assert s["checks"] == ["orders: amount ≥ 0", "orders: amount < 100"]
    assert s["not_proved"][0].startswith("id is never NULL: it may be")


def test_the_entry_point():
    done = subprocess.run(
        [sys.executable, "-m", "sverify.cli", "--version"], capture_output=True, text=True
    )
    assert done.returncode == 0 and done.stdout.startswith("sverify ")


def test_github_annotations(tmp_path, capsys):
    path = write(tmp_path, NOT_PROVED)
    code, out = run(capsys, "check", str(path), "--format", "github")
    assert code == 1
    [line] = out.splitlines()
    line_no = HEAD.count("\n") + 2  # the decorator, after the blank line
    assert line.startswith(
        # A property value escapes `:` and `,` (GitHub's workflow commands): `C%3A\` on Windows.
        f"::error file={str(path).replace(':', '%3A')},line={line_no},"
        "title=sverify may_be_false%3A paid::"
    )
    assert "::amount > 20: it may be FALSE" in line and "%0Acounterexample: " in line


def test_junit(tmp_path, capsys):
    from xml.etree import ElementTree

    path = write(tmp_path, NOT_PROVED)
    code, out = run(capsys, "check", str(path), "--format", "junit")
    assert code == 1
    suites = ElementTree.fromstring(out)
    assert suites.tag == "testsuites"
    [suite] = suites
    assert suite.get("name") == str(path)
    cases = list(suite)
    assert cases and any(c.find("failure") is not None for c in cases)


def test_sarif(tmp_path, capsys):
    path = write(tmp_path, NEEDS + NOT_PROVED.replace("paid", "late").replace("p =", "q ="))
    code, out = run(capsys, "check", str(path), "--format", "sarif")
    assert code == 1
    log = json.loads(out)
    assert log["version"] == "2.1.0"
    [run_] = log["runs"]
    rules = run_["tool"]["driver"]["rules"]
    assert [r["id"] for r in rules] == ["may_be_false", "needs"]
    assert all(r["fullDescription"]["text"] for r in rules)
    results = run_["results"]
    assert [r["ruleId"] for r in results] == ["needs", "needs", "may_be_false"]
    for r in results:
        assert rules[r["ruleIndex"]]["id"] == r["ruleId"]
        assert r["level"] == "error"
        loc = r["locations"][0]["physicalLocation"]
        assert loc["artifactLocation"]["uri"] == str(path) and loc["region"]["startLine"] > 0
    assert "counterexample" in results[2]["properties"]
    # The first `needs` result carries the fix `check --fix` writes (#793).
    [fix] = results[0]["fixes"]
    assert "fixes" not in results[1] and "fixes" not in results[2]
    [change] = fix["artifactChanges"]
    assert change["artifactLocation"]["uri"] == str(path)
    fixed = path.read_bytes()
    for rep in sorted(change["replacements"], key=lambda r: -r["deletedRegion"]["byteOffset"]):
        at, n = rep["deletedRegion"]["byteOffset"], rep["deletedRegion"]["byteLength"]
        fixed = fixed[:at] + rep["insertedContent"]["text"].encode() + fixed[at + n :]
    assert run(capsys, "check", str(path), "--fix")[0] in (0, 1)
    assert fixed == path.read_bytes()


def test_fix_keeps_a_files_crlf_line_endings(tmp_path, capsys):
    """A file with Windows line endings is fixed with them: no line gains a
    second `\r`, and the diff removes only the decorators it rewrites (#183)."""
    path = write(tmp_path, NEEDS + NOT_PROVED.replace("paid", "late").replace("p =", "q ="))
    # Windows' text-mode write has `\r\n` already: normalise, then convert.
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    code, out = run(capsys, "check", str(path), "--diff")
    lines = out.splitlines()
    removed = [line for line in lines if line.startswith("-") and not line.startswith("---")]
    assert removed and all(line.startswith("-@sv.transform(") for line in removed), out
    assert run(capsys, "check", str(path), "--fix")[0] in (0, 1)
    fixed = path.read_bytes()
    assert b"\r\r\n" not in fixed and fixed.count(b"\n") == fixed.count(b"\r\n")


def test_sarif_is_valid(tmp_path, capsys):
    from _sarif import jsonschema, valid_sarif

    path = write(tmp_path, NEEDS + NOT_PROVED.replace("paid", "late").replace("p =", "q ="))
    code, out = run(capsys, "check", str(path), "--format", "sarif")
    assert code == 1
    assert valid_sarif(out)["runs"][0]["results"]
    with pytest.raises(jsonschema.ValidationError):  # the schema is not vacuous
        valid_sarif('{"version": "2.1.0", "runs": 1}')


def test_help_lists_the_exit_codes(capsys):
    assert main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "exit codes, from the best to the worst:" in out
    for code in ExitCode:
        assert f"  {code.value}  {code.meaning}" in out
    assert "  4  refused: no route takes the proved node to the engine" in out
    assert "  8  error" in out


QUARANTINE = """
@sv.transform(
    requires={"orders": [_.amount >= 20, _.amount < 1000, sv.unique("id")]},
    ensures=[_.amount >= 20, sv.unique("id")],
    on_violation="POLICY",
)
def paid(orders):
    return orders.filter(orders.amount > 10)


p = orders.pipe(paid)
"""


@pytest.mark.parametrize(
    ("policy", "code", "status"), [("quarantine", 6, "quarantined"), ("hold", 7, "held")]
)
def test_refresh_exits_apart_when_rows_are_quarantined_or_held(
    tmp_path, capsys, policy, code, status
):
    path = write(tmp_path, QUARANTINE.replace("POLICY", policy))
    got, doc = run_json(capsys, "refresh", f"{path}:p")
    assert got == code and doc["status"] == status and doc["outcome"] == status
    assert doc["alert"] and "(_.amount >= 20)" in doc["alert"]
    # Rows of the data only with --examples (#887).
    assert "| id |" not in doc["alert"]
    assert all(q["examples"] == [] for n in doc["nodes"] for q in n["quarantine"])
    got, shown = run_json(capsys, "refresh", f"{path}:p", "--examples")
    assert got == code and "| id |" in shown["alert"]
    if policy == "quarantine":
        assert any(q["examples"] for n in shown["nodes"] for q in n["quarantine"])
    got, out = run(capsys, "refresh", f"{path}:p")
    assert got == code and "### paid" in out and "| id |" not in out


def test_a_sql_file_without_schemas_is_a_usage_error_that_names_the_flag(tmp_path, capsys):
    """`sverify check revenue.sql` used to exit 6 with "not a Python file" (#1485); it needs
    `--schema` (#1362)."""
    sql = tmp_path / "revenue.sql"
    sql.write_text("select 1")
    code, out = run(capsys, "check", str(sql))
    assert code == 2
    assert "--schema" in out and "not a Python file" not in out


def test_the_double_cast_is_not_shown_around_an_aggregate(tmp_path, capsys):
    """`amount / DOUBLE(sum(amount))` showed an internal cast (#1485)."""
    src = """
@sv.transform(
    schemas={"orders": {"id": "int64", "amount": "int64"}},
    ensures=[_.share <= 1],
)
def share(orders):
    return orders.select(orders.id, share=orders.amount / orders.amount.sum())
"""
    code, out = run(capsys, "check", str(write(tmp_path, src)))
    assert "DOUBLE(" not in out and "amount / sum(amount)" in out


@pytest.mark.parametrize(
    "start",
    [
        "import sverify.errors",
        "from sverify.errors import SverifyError, UnsupportedError",
        "import sverify.cli",
        "from sverify.cli import main; main(['--help'])",
        "from sverify.cli import main; main(['--version'])",
        "from sverify.cli import main; main(['explain', 'unsupported'])",
    ],
)
def test_the_errors_and_the_commands_that_prove_nothing_load_no_ibis(start):
    """`except sverify.errors.SverifyError` and the command's `--help`, `--version`
    and `explain` load neither Ibis, pyarrow nor SQLGlot (#3621)."""
    code = f"""
import sys
try:
    {start}
except SystemExit:
    pass
print(sorted({{"ibis", "pyarrow", "sqlglot"}} & set(sys.modules)), file=sys.stderr)
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.stderr.splitlines()[-1] == "[]", done.stderr


def test_classifying_an_import_error_in_sverify_errors_does_not_raise(monkeypatch):
    """`sverify.errors` failing to import is the error to classify, not a second
    one raised from the classifier (#1585: a double traceback)."""
    from sverify.cli._main import _classify

    monkeypatch.setitem(sys.modules, "sverify.errors", None)  # `import` then raises
    assert _classify(TypeError("boom")) == (ExitCode.ERROR, "error")


CHECKED = NOT_PROVED.replace(
    "ensures=[_.amount > 20])", 'ensures=[_.amount > 20], on_unproved="check")'
)


WARNED = CHECKED.replace('"check"', '"warn"')
# A plain function has a report of its own: that no run raises.
PLAIN = """
p = orders.pipe(lambda t: t.filter(t.amount > 10))
"""
LINKED = """
@sv.transform()
def every(orders):
    return orders.select("id", "amount")


@sv.transform(requires={"t": [_.amount >= 20]}, on_unproved="warn")
def large(t):
    return t.select("id", "amount")


p = orders.pipe(every)STORED.pipe(large)
"""


@pytest.mark.parametrize(
    ("code", "status", "node", "line"),
    [
        (PROVED, "proved", "proved", ": computed"),
        (CHECKED, "checked", "checked", ": computed"),
        (WARNED, "unverified", "unverified", ": unverified, computed"),
        (PLAIN, "proved", "proved", ": computed"),
    ],
    ids=["proved", "checked", "warned", "plain function"],
)
@pytest.mark.filterwarnings("ignore::sverify.routes.UnverifiedRunWarning")
def test_a_refresh_says_what_stands_behind_its_rows(tmp_path, capsys, code, status, node, line):
    """Only a proved node's refresh says `proved`; all exit 0 (#5971)."""
    path = write(tmp_path, HEAD + code)
    got, doc = run_json(capsys, "refresh", f"{path}:p")
    assert (got, doc["outcome"], doc["status"]) == (0, "ok", status)
    (entry,) = doc["nodes"]
    assert entry["status"] == node and line in entry["summary"]
    got, out = run(capsys, "refresh", f"{path}:p")
    assert got == 0 and line in out


@pytest.mark.parametrize("stored", [False, True], ids=["fused", "stored"])
@pytest.mark.filterwarnings("ignore::sverify.errors.UnprovedWarning")
def test_a_refresh_over_a_precondition_only_warned_about_is_not_proved(tmp_path, capsys, stored):
    """The step before doesn't guarantee the precondition, and `"warn"` lets the
    node be built: its refresh is refused, and never `proved` (#5971)."""
    sink = f".write(DeltaSink({str(tmp_path / 'lake')!r}))" if stored else ""
    path = write(tmp_path, HEAD + LINKED.replace("STORED", sink))
    got, doc = run_json(capsys, "refresh", f"{path}:p")
    assert (got, doc["status"]) == (1, "not_proved")
    # The stored step before it is proved, and written first.
    assert [n["node"] for n in doc["nodes"]] == (["lake"] if stored else [])
    assert "(_.amount >= 20) on t" in doc["error"]["message"]


def test_require_proved_fails_a_node_that_is_only_checked_on_the_data(tmp_path, capsys):
    path = write(tmp_path, HEAD + CHECKED)
    got, doc = run_json(capsys, "check", f"{path}:p")
    assert got == 0 and doc["items"][0]["status"] == doc["status"] == "checked"
    assert doc["items"][0]["relaxations"] == ['on_unproved="check"']
    got, doc = run_json(capsys, "check", f"{path}:p", "--require-proved")
    assert got == 1 and doc["status"] == "not_proved"
    assert [f["code"] for f in doc["findings"]] == ["checked_only"]
    got, out = run(capsys, "explain", "checked_only")
    assert got == 0 and "--require-proved" in out


def test_a_proved_node_has_no_relaxations_and_passes_require_proved(tmp_path, capsys):
    path = write(tmp_path, HEAD + PROVED)
    got, doc = run_json(capsys, "check", f"{path}:p", "--require-proved")
    assert got == 0 and doc["items"][0]["relaxations"] == []


def test_the_relaxations_name_each_setting_that_weakens_the_gate(tmp_path, capsys):
    body = PROVED.replace(
        'ensures=[_.amount > 10, sv.unique("id")],',
        'ensures=[_.amount > 10, sv.unique("id")], on_inferred="ignore", check_requires=False,',
    )
    path = write(tmp_path, HEAD + body)
    _, doc = run_json(capsys, "check", f"{path}:p")
    assert doc["items"][0]["relaxations"] == ['on_inferred="ignore"', "check_requires=False"]


def test_without_sigalrm_the_time_budget_raises_in_the_main_thread(monkeypatch):
    """Windows has no SIGALRM: a timer raises SIGINT, which the budget turns
    into `BudgetExceeded` in the main thread, so the partial report is
    printed and the watchdog's hard stop is not needed (#183). Ctrl-C before
    the timer stays a KeyboardInterrupt. Runs on every platform."""
    import signal
    import time

    from sverify.cli._limits import Budget, BudgetExceeded

    monkeypatch.delattr(signal, "SIGALRM", raising=False)
    before = signal.getsignal(signal.SIGINT)  # Spark's, once a test has started it

    def hard_stop() -> None:
        raise AssertionError("the watchdog stopped the process")

    budget = Budget(0.2, on_hard_stop=hard_stop)
    end = time.monotonic() + 5
    with pytest.raises(BudgetExceeded), budget.armed():
        while time.monotonic() < end:  # Python code, where a raised signal lands on every platform
            time.sleep(0.01)
    assert budget.exceeded and time.monotonic() < end
    with pytest.raises(KeyboardInterrupt), Budget(60, on_hard_stop=hard_stop).armed():
        signal.raise_signal(signal.SIGINT)
    assert signal.getsignal(signal.SIGINT) is before


def test_a_target_that_exits_is_an_error_and_the_others_still_run(tmp_path, capsys):
    """`raise SystemExit(0)` in one target ends neither the check nor its
    output (#4274): that target is an error (exit 8)."""
    stop = tmp_path / "stop.py"
    stop.write_text("raise SystemExit(0)\n")
    unproved = str(write(tmp_path, NOT_PROVED, "unproved.py"))
    code, out = run(capsys, "check", str(stop), unproved, "--format", "json")
    docs = [json.loads(line) for line in out.splitlines()]
    assert [d["status"] for d in docs] == ["error", "not_proved"]
    assert "SystemExit" in docs[0]["error"]["message"]
    assert code == 8
    assert run(capsys, "check", str(stop))[0] == 8


def test_each_target_imports_its_own_neighbours(tmp_path, capsys):
    """Two targets in two folders, each importing a module of the same name
    from its folder (#4274): each is checked against its own."""
    for folder, limit in (("a", 10), ("b", 20)):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "local_contract.py").write_text(f"LIMIT = {limit}\n")
        (tmp_path / folder / "p.py").write_text(
            "import sverify as sv\nfrom ibis import _\nfrom local_contract import LIMIT\n"
            "@sv.transform(schemas={'orders': {'amount': 'int64'}}, ensures=[_.amount > LIMIT])\n"
            "def paid(orders):\n    return orders.filter(orders.amount > 10)\n"
        )
    a, b = (str(tmp_path / f / "p.py") for f in "ab")
    code, out = run(capsys, "check", a, b, "--format", "json")
    assert [json.loads(line)["status"] for line in out.splitlines()] == ["proved", "not_proved"]
    assert code == 1
    assert "local_contract" not in sys.modules


def test_a_neighbour_imported_lazily_resolves_until_its_target_is_checked(tmp_path):
    """User code that runs after the import, while its target is checked (a
    function condition, a sink under --against-sink or --fix), may import a
    module from the target's folder; once the target is done it is gone
    (#4274)."""
    from sverify.cli import _discover

    (tmp_path / "limits_helper.py").write_text("LIMIT = 10\n")
    p = tmp_path / "p.py"
    p.write_text("def limit():\n    from limits_helper import LIMIT\n    return LIMIT\n")
    with _discover.neighbours(p):
        d = _discover.load(p)
        assert d.module is not None and d.module.limit() == 10
    assert "limits_helper" not in sys.modules
    assert str(tmp_path) not in sys.path


# Output formats and exit codes of failed calls (#4502: R72, Z50-Z55, Z96, Z97, Z101, Z102).


@pytest.mark.parametrize("fmt", ["sarif", "junit", "github"])
def test_a_single_target_that_fails_early_prints_in_the_format(tmp_path, capsys, fmt):
    """A usage error before the check (a missing file, a bad memory limit) is a
    finding in the requested format, as with several targets (R72, Z52)."""
    path = str(write(tmp_path, PROVED))
    for argv in (["check", str(tmp_path / "missing.py")], ["check", path, "--memory-limit", "x"]):
        code, out = run(capsys, *argv, "--format", fmt)
        assert code == 2
        if fmt == "sarif":
            assert json.loads(out)["runs"][0]["results"][0]["level"] == "error"
        elif fmt == "junit":
            from xml.etree import ElementTree

            assert ElementTree.fromstring(out).tag == "testsuites"
        else:
            assert out.startswith("::error")


def test_a_memory_limit_error_is_a_usage_error_in_text_too(tmp_path, capsys):
    path = str(write(tmp_path, PROVED))
    code, out = run(capsys, "check", path, "--memory-limit", "x")
    assert code == 2 and out.startswith("usage: ")


@pytest.mark.parametrize("command", ["explain", "refresh"])
def test_only_check_takes_the_ci_formats(tmp_path, capsys, command):
    target = "may_be_false" if command == "explain" else f"{write(tmp_path, PROVED)}:p"
    for fmt in ("github", "sarif", "junit"):
        assert main([command, target, "--format", fmt]) == 2
        assert capsys.readouterr().out == ""


def test_an_argument_error_with_json_prints_json(capsys):
    code, out = run(capsys, "check", "a.py", "--no-such-flag", "--format", "json")
    doc = json.loads(out)
    assert code == 2 and doc["exit"] == 2 and doc["status"] == "usage"
    assert "--no-such-flag" in doc["error"]["message"]


def test_a_pipelines_missing_data_file_is_an_error_not_a_usage_error(tmp_path, capsys):
    path = write(tmp_path, "open('no-such-data.csv')\n")
    code, doc = run_json(capsys, "check", str(path))
    assert code == 8 and doc["error"]["code"] == "error"


def test_a_transform_that_raised_has_no_timeout_finding(tmp_path, capsys):
    body = """
@sv.transform()
def boom(orders):
    return 1 / 0


p = orders.pipe(boom)
"""
    code, doc = run_json(capsys, "check", str(write(tmp_path, body)), "--timeout", "0")
    assert code == 8
    assert "timeout" not in {f["code"] for f in doc["findings"]}
    assert doc["items"] == []


def test_a_refresh_stopped_by_an_unproved_upstream_node_exits_1(tmp_path, capsys):
    first, sink = tmp_path / "lake" / "paid", tmp_path / "lake" / "later"
    body = (
        NOT_PROVED
        + f"""
@sv.transform()
def later(paid):
    return paid


stored = p.write(DeltaSink({str(first)!r})).pipe(later).write(DeltaSink({str(sink)!r}))
"""
    )
    code, doc = run_json(capsys, "refresh", f"{write(tmp_path, body)}:stored")
    assert code == 1 and doc["error"]["code"] == "not_proved", doc


@pytest.mark.parametrize("fmt", ["json", "sarif", "junit"])
def test_what_a_pipeline_prints_does_not_reach_the_combined_output(tmp_path, capsys, fmt):
    a = str(write(tmp_path, "print('hello from the pipeline')\n" + PROVED, "a.py"))
    b = str(write(tmp_path, PROVED, "b.py"))
    code, out = run(capsys, "check", a, b, "--format", fmt)
    assert code == 0 and "hello" not in out
    code, out = run(capsys, "check", a, "--format", fmt)
    assert code == 0 and "hello" not in out


# What a call takes, sees and leaves behind (#4502: Z21, Z47, Z53, Z65-Z68, Z94, Z99).


def test_a_dbt_project_refuses_the_flags_it_cannot_honour(tmp_path, capsys, monkeypatch):
    (tmp_path / "dbt_project.yml").write_text("name: x\n")
    monkeypatch.setattr("subprocess.run", lambda *a, **k: pytest.fail("sverify-dbt ran"))
    for flag in ("--fix", "--diff", "--against-sink", "--require-proved"):
        code, doc = run_json(capsys, "check", str(tmp_path), flag)
        assert code == 2 and flag in doc["error"]["message"], flag
    code, doc = run_json(capsys, "check", f"{tmp_path}:model")
    assert code == 2 and "dbt project" in doc["error"]["message"]


@pytest.mark.parametrize("value", ["1.5GB", "512B", "512", "2 GB x"])
def test_a_memory_limit_is_a_whole_number_with_a_unit(capsys, value):
    """Spark's driver memory reads whole numbers of KB to TB; so does the CLI (Z68)."""
    code, out = run(capsys, "explain", "may_be_false", "--memory-limit", value)
    assert code == 2 and out.startswith("usage: ")
    assert run(capsys, "explain", "may_be_false", "--memory-limit", "2GB")[0] == 0


@pytest.mark.parametrize("value", ["nan", "-nan"])
def test_a_timeout_must_be_a_number_of_seconds(capsys, value):
    assert main(["explain", "may_be_false", "--timeout", value]) == 2
    assert main(["explain", "may_be_false", "--timeout", "inf"]) == 0  # no limit


def test_a_budget_of_no_finite_seconds_installs_nothing():
    import signal

    from sverify.cli._limits import Budget

    before = signal.getsignal(signal.SIGALRM)
    for seconds in (float("nan"), float("inf")):
        with Budget(seconds, lambda: None).armed():
            pass
        assert signal.getsignal(signal.SIGALRM) is before


def test_a_finite_budget_is_refused_off_the_main_thread():
    """The block would run with no deadline and no word of it: a budget that
    asks for one is refused, and a budget of 0 runs anywhere (#4952)."""
    import threading

    from sverify.cli import budget

    seen: list[str] = []

    def run(timeout: float) -> None:
        try:
            with budget(timeout, default_timeout=0):
                seen.append("ran")
        except RuntimeError as e:
            seen.append(str(e))

    for timeout in (5, 0):
        t = threading.Thread(target=run, args=(timeout,))
        t.start()
        t.join()
    assert "needs the main thread" in seen[0] and seen[1:] == ["ran"]


def test_an_inner_budget_leaves_the_outer_one_running():
    import signal

    from sverify.cli._limits import Budget

    before = signal.getsignal(signal.SIGALRM)
    outer = Budget(60, lambda: None)
    with outer.armed():
        handler = signal.getsignal(signal.SIGALRM)
        with Budget(30, lambda: None).armed():
            assert 0 < signal.getitimer(signal.ITIMER_REAL)[0] <= 30
        assert signal.getsignal(signal.SIGALRM) is handler
        assert 30 < signal.getitimer(signal.ITIMER_REAL)[0] <= 60
        with outer.armed():  # the same budget, entered again
            pass
        assert signal.getsignal(signal.SIGALRM) is handler
        assert 30 < signal.getitimer(signal.ITIMER_REAL)[0] <= 60
    assert signal.getsignal(signal.SIGALRM) is before
    assert signal.getitimer(signal.ITIMER_REAL)[0] == 0


def test_a_call_leaves_the_memory_limit_as_it_found_it(monkeypatch, capsys):
    from sverify_duckdb import database

    monkeypatch.delenv("SVERIFY_MEMORY_LIMIT", raising=False)
    was = database.cursor().execute("SELECT current_setting('memory_limit')").fetchone()
    assert main(["explain", "may_be_false", "--memory-limit", "1GB"]) == 0
    assert "SVERIFY_MEMORY_LIMIT" not in os.environ
    now = database.cursor().execute("SELECT current_setting('memory_limit')").fetchone()
    assert now == was


def test_collecting_is_seen_from_a_worker_thread():
    """A pipeline that refreshes from a thread is as refused as one that does not (Z21)."""
    import threading

    from sverify._hooks import collecting, is_collecting

    seen: list[bool] = []
    run_in_thread = threading.Thread(target=lambda: seen.append(is_collecting()))
    with collecting():
        run_in_thread.start()
        run_in_thread.join()
    assert seen == [True] and not is_collecting()


def test_a_thread_already_running_refreshes_while_another_thread_checks():
    """A check in one thread does not refuse another thread's refresh (#4502)."""
    import threading

    from sverify._hooks import collecting, is_collecting

    opened, asked = threading.Event(), threading.Event()
    seen: list[bool] = []

    def other() -> None:
        opened.wait(10)
        seen.append(is_collecting())
        asked.set()

    thread = threading.Thread(target=other)
    thread.start()
    with collecting():
        assert is_collecting()
        opened.set()
        assert asked.wait(10)
    thread.join()
    assert seen == [False]


@pytest.mark.parametrize("everywhere", [True, False])
def test_a_checks_own_process_refuses_a_thread_that_was_already_running(everywhere):
    """A file may hand its refresh to a pool that existed before the check, so
    the `sverify` command refuses every thread (#4502)."""
    from concurrent.futures import ThreadPoolExecutor

    from sverify._hooks import collecting, is_collecting

    with ThreadPoolExecutor(1) as pool:
        pool.submit(is_collecting).result()
        with collecting(everywhere=everywhere):
            assert pool.submit(is_collecting).result() is everywhere


def test_a_keyword_only_parameter_is_checked_by_its_declared_schema(tmp_path, capsys):
    body = """
    @sv.transform(
        ensures=[_.amount >= 0],
        requires={"orders": [_.amount >= 0, _.amount < 2**62]},
        schemas={"orders": {"id": "int64", "amount": "int64"}, "other": {"id": "int64"}},
    )
    def paid(orders, *, other):
        return orders.filter(orders.amount > 10)
    """
    code, doc = run_json(capsys, "check", str(write(tmp_path, body)))
    assert code == 0, doc
    [item] = doc["items"]
    assert (item["name"], item["status"]) == ("paid", "proved")


def test_a_transform_of_another_file_has_no_line_in_this_one(tmp_path, capsys):
    (tmp_path / "helper.py").write_text(
        textwrap.dedent(
            """\
            import sverify as sv
            from ibis import _


            @sv.transform(ensures=[_.amount > 20])
            def paid(orders):
                return orders.filter(orders.amount > 10)
            """
        )
    )
    body = "from helper import paid\n\np = orders.pipe(paid)\n"
    code, doc = run_json(capsys, "check", str(write(tmp_path, body)))
    assert code == 1
    assert doc["findings"] and all(f["line"] is None for f in doc["findings"])
    code, doc = run_json(capsys, "check", str(write(tmp_path, NOT_PROVED, "own.py")))
    assert doc["findings"] and all(isinstance(f["line"], int) for f in doc["findings"])


LENSES = """
@sv.transform(
    requires={"orders": [sv.max_rows(1000)]},
    ensures=[sv.unique("customer", "amounts")],
)
def grouped(orders):
    return orders.group_by("customer").aggregate(amounts=orders.amount.collect())


p = orders.pipe(grouped)
"""


def test_a_postcondition_that_depends_on_the_lenses_fails_every_format(tmp_path, capsys):
    """The exit code says not proved, so JUnit fails the case and SARIF's
    level is `error`, as the report's own JSON says (#6004)."""
    from xml.etree import ElementTree

    path = write(tmp_path, LENSES)
    code, out = run(capsys, "check", str(path), "--format", "junit")
    assert code == 1
    cases = list(next(iter(ElementTree.fromstring(out))))
    assert [c.find("failure") is not None for c in cases] == [True]
    code, out = run(capsys, "check", str(path), "--format", "sarif")
    assert code == 1
    results = json.loads(out)["runs"][0]["results"]
    assert [(r["ruleId"], r["level"]) for r in results] == [("lenses", "error")]


@pytest.mark.parametrize("fmt", ["sarif", "junit", "github"])
def test_a_dbt_project_that_fails_without_output_is_an_error_finding(
    tmp_path, capsys, monkeypatch, fmt
):
    """An uncompiled dbt project exits 2 and prints no SARIF or JUnit: the
    parent writes the error in that format, so that a merged log or suite
    shows it (#6005)."""
    (tmp_path / "dbt_project.yml").write_text("name: x\n")
    _dbt_is(monkeypatch, installed=True)

    def call(argv: list[str], **_: object) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(argv, 2, stdout="")

    monkeypatch.setattr("subprocess.run", call)
    code, out = run(capsys, "check", str(tmp_path), "--format", fmt)
    assert code == 2
    assert "without output" in out


def test_fix_leaves_a_local_namesake_of_an_imported_transform_alone(tmp_path, capsys):
    """The imported `doubled` needs a bound; a local function of the same name
    is another transform, and `--fix` must not edit it (#6002)."""
    (tmp_path / "helpers_6002.py").write_text(HEAD + textwrap.dedent(NEEDS))
    path = tmp_path / "pipeline.py"
    path.write_text(
        HEAD
        + "from helpers_6002 import doubled as remote\n\n"
        + textwrap.dedent(
            """
            @sv.transform()
            def doubled(orders):
                return orders


            r = orders.pipe(remote)
            """
        )
    )
    before = path.read_text()
    run(capsys, "check", str(path), "--fix")
    assert path.read_text() == before
