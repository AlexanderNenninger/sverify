"""Memory limits (#783, ruling 190): one error, `MemoryLimitError`, for the
checker's cap during a proof and DuckDB's `memory_limit` during a run or a
refresh; the CLI exits 4 with code `memory` for both."""

from __future__ import annotations

import os
import signal
import subprocess
import sys

import pytest

from sverify._checker import CheckerMemoryError
from sverify.cli import ExitCode
from sverify.cli._main import _classify
from sverify.errors import MemoryLimitError
from sverify_duckdb import database


def test_the_checkers_cap_is_a_memory_limit_error():
    e = CheckerMemoryError("substrait-check used 5000 MB", 100)
    assert isinstance(e, MemoryLimitError) and isinstance(e, MemoryError)
    assert (e.stage, e.limit, e.setting) == ("proof", "100 MB", "SVERIFY_CHECKER_MEMORY_MB")
    assert e.code == "memory_limit"
    assert _classify(e) == (ExitCode.BUDGET, "memory_limit")


def test_the_counterexample_search_stops_at_the_checkers_cap(monkeypatch):
    """#4502 Z34: a candidate whose evaluation takes the checker over its cap
    ends the search with that error: it is not a candidate to skip."""
    import ibis

    from sverify import counterexample

    def capped(_plan, _tables):
        raise CheckerMemoryError("substrait-check used 5000 MB", 100)

    monkeypatch.setattr(counterexample, "evaluate", capped)
    transform = {"relations": [{"root": {"names": ["a"]}}]}
    with pytest.raises(CheckerMemoryError):
        counterexample.search({"t": ibis.schema({"a": "int64"})}, [], {}, transform, [0])


def test_duckdb_out_of_memory_becomes_a_memory_limit_error():
    duckdb = pytest.importorskip("duckdb")
    db = duckdb.connect(config={"memory_limit": "10MB", "temp_directory": ""})
    with pytest.raises(duckdb.Error) as raised:
        db.execute("SELECT list(range) FROM range(20000000)").fetchall()
    e = database.memory_limit_error(raised.value, "refresh", db)
    assert isinstance(e, MemoryLimitError)
    assert (e.stage, e.setting) == ("refresh", "SVERIFY_MEMORY_LIMIT")
    assert "MiB" in e.limit or "MB" in e.limit
    assert "nothing was committed" in str(e)
    assert _classify(e) == (ExitCode.BUDGET, "memory_limit")
    # Any other error stays as it is.
    assert database.memory_limit_error(ValueError("x"), "run", db) is None


FAKE_CHECKER = """\
import sys, time
if "--serve" not in sys.argv:
    print("substrait-check protocol PROTOCOL")  # asked for with --version
    sys.exit(0)
sys.stdin.buffer.readline()
grow = bytearray(400 << 20)
for i in range(0, len(grow), 4096):
    grow[i] = 1
time.sleep(30)
"""

PIPELINE = """\
import pyarrow as pa
import sverify as sv
from sverify.io import StaticSource

@sv.transform()
def ids(orders):
    return orders.select("id")

out = StaticSource(pa.table({"id": [1, 2]}), name="orders").pipe(ids)
"""


def test_the_cli_exits_4_on_the_checkers_memory_cap(tmp_path):
    """In a process of its own, with a checker that grows past its cap: the
    watchdog stops it and `sverify check` exits 4 with code `memory`."""
    import json
    import os
    import subprocess
    import sys

    from sverify import _checker

    if _checker._RSS is None:
        pytest.skip("no way to read a process's memory here")
    fake = tmp_path / "substrait-check"
    script = FAKE_CHECKER.replace("PROTOCOL", str(_checker.PROTOCOL))
    fake.write_text(f"#!{sys.executable}\n{script}")
    fake.chmod(0o755)
    path = tmp_path / "p.py"
    path.write_text(PIPELINE)
    env = {
        **os.environ,
        "SVERIFY_CHECKER": str(fake),
        "SVERIFY_CHECKER_MEMORY_MB": "50",
        "SVERIFY_TIMEOUT": "0",
    }
    argv = [sys.executable, "-m", "sverify.cli", "check", str(path), "--format", "json"]
    done = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == ExitCode.BUDGET, done.stdout + done.stderr
    error = json.loads(done.stdout)["error"]
    assert (error["code"], error["type"]) == ("memory_limit", "CheckerMemoryError")
    assert "SVERIFY_CHECKER_MEMORY_MB" in error["message"]


# Answers each request after as many seconds as it reads.
SLOW_CHECKER = """\
import sys, time
while header := sys.stdin.buffer.readline():
    time.sleep(float(sys.stdin.buffer.read(int(header.split()[-1]))))
    sys.stdout.buffer.write(b"0 0 0\\n")
    sys.stdout.buffer.flush()
"""


def test_a_memory_sample_does_not_outlive_its_request(monkeypatch, tmp_path):
    """#4502 Z35: a sample over the cap, read while one request runs and
    returned after its answer, does not stop the next request."""
    import sys
    import time

    from sverify import _checker

    fake = tmp_path / "substrait-check"
    fake.write_text(f"#!{sys.executable}\n{SLOW_CHECKER}")
    fake.chmod(0o755)
    armed = []

    def rss(_pid):
        if not armed:
            return 0
        armed.clear()
        time.sleep(0.8)
        return 2 << 30

    monkeypatch.setenv("SVERIFY_CHECKER_MEMORY_MB", "1024")
    monkeypatch.setattr(_checker, "_RSS", rss)
    monkeypatch.setattr(_checker, "_checked", lambda: (str(fake), None))
    checker = _checker._Checker()
    try:
        assert checker.ask((), "0")[0] == 0  # the process is up
        armed.append(True)
        assert checker.ask((), "0.4")[0] == 0
        assert checker.ask((), "1.2")[0] == 0
    finally:
        checker.close()


def test_the_spill_directory_is_private_and_not_guessable(monkeypatch):
    """Without `SVERIFY_TEMP_DIRECTORY`, DuckDB spills to a directory this
    process made for itself, not to a name another user can create first (#3709)."""
    import os
    import stat
    import tempfile

    monkeypatch.setenv("SVERIFY_MEMORY_LIMIT", "1GB")
    monkeypatch.delenv("SVERIFY_TEMP_DIRECTORY", raising=False)
    spill = database.limits()["temp_directory"]
    assert isinstance(spill, str)
    assert spill != os.path.join(tempfile.gettempdir(), f"sverify-spill-{os.getpid()}")
    assert os.path.isdir(spill) and os.stat(spill).st_uid == os.getuid()
    assert stat.S_IMODE(os.stat(spill).st_mode) == 0o700
    assert database.limits()["temp_directory"] == spill  # one per process
    # A forked child inherits the exit handler and leaves this directory alone.
    database._remove(os.getpid() + 1, spill)
    assert os.path.isdir(spill)


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork")
def test_a_fork_while_a_thread_holds_a_cursor_does_not_block_the_child():
    """#4502 Z13: the child of a fork taken while another thread is inside
    `shared_cursor` runs its own query on that owner's cursor."""
    code = """
import os, sys, threading
from sverify_duckdb import database

held, done = threading.Event(), threading.Event()

def use():
    with database.shared_cursor("x"):
        held.set()
        done.wait()

thread = threading.Thread(target=use)
thread.start()
held.wait()
pid = os.fork()
if pid == 0:
    with database.shared_cursor("x", sweep=True) as db:
        assert db.execute("SELECT 1").fetchone() == (1,)
    sys.exit(0)
_, status = os.waitpid(pid, 0)
done.set()
thread.join()
sys.exit(status != 0)
"""
    proc = subprocess.Popen([sys.executable, "-c", code], start_new_session=True)
    try:
        assert proc.wait(timeout=30) == 0
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)  # the blocked child too
            proc.wait()


def _limit(db) -> object:
    return db.execute("SELECT current_setting('memory_limit')").fetchone()[0]


def test_a_limit_set_before_a_run_holds_for_its_first_query(monkeypatch):
    """The core only sets the variable (`_hooks.memory_limit`): the next cursor
    DuckDB's package takes applies it, on a database that is open already."""
    from sverify._hooks import memory_limit

    monkeypatch.delenv("SVERIFY_MEMORY_LIMIT", raising=False)
    with database.shared_cursor("test.limit") as db:
        own = _limit(db)
    with memory_limit("512MB"):
        with database.shared_cursor("test.limit") as db:
            held = _limit(db)
        assert held != own and "MiB" in str(held)
        assert _limit(database.cursor()) == held
    assert _limit(database.cursor()) == own


def test_the_core_asks_the_stores_whether_memory_ran_out(monkeypatch):
    """`Report.run` and a refresh on Polars, whose store runs DuckDB for some
    operations, see DuckDB's error as sverify's, also with no default engine."""
    from sverify._store import memory_limit_error

    monkeypatch.delenv("SVERIFY_ENGINE", raising=False)
    ran_out = RuntimeError("Out of Memory Error: failed to allocate")
    for engine in ("duckdb", "polars", "snowflake", None):
        e = memory_limit_error(ran_out, "refresh", engine)
        assert isinstance(e, MemoryLimitError) and e.stage == "refresh", engine
        assert memory_limit_error(ValueError("x"), "refresh", engine) is None
        assert memory_limit_error(e, "refresh", engine) is None  # it is one already
