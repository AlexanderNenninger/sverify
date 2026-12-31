"""Backends and example counts: the test suite's hooks and fixtures, as a
pytest plugin. `tests/conftest.py` and each engine package's
(`engines/<engine>/tests/conftest.py`) load it with `pytest_plugins`, so it
applies to every test of the run.

Every test runs under one backend, which is also a marker: `poe test-polars`
(`pytest -m polars`) runs the Polars tests, and CI runs one job per backend.
A test's backend is its `engine` parameter (or `sv_engine`, from sverify's
pytest plugin), else its `backend` mark (on the test or as the module's
`pytestmark`), else the engine whose folder it is in (`engines/<engine>/tests/`),
else `core`: Lean, the producers, and DuckDB as the oracle.
Tests comparing two engines with each other stay in `core`. The engine
tests run on every engine with a profile, Spark's too (`_engines.py`).

Two profiles, chosen by `SVERIFY_PROFILE`: `dev` (the default, except in
CI) runs every Hypothesis test with a tenth of its examples (at least 3), for
a quick local loop; `ci` (the default when `CI` is set, and `poe test-all`)
keeps the full counts. `SVERIFY_EXAMPLES=0.25` sets the fraction itself.
Every `@settings` sets `max_examples` itself, so a Hypothesis profile would
not reach them; this scales the settings each test carries.

`slow` marks the tests `poe test` leaves out (`-m "not slow"`): the ones
that take seconds even in the `dev` profile (engine agreement on many
queries, long streams, replays), and every Spark test, which starts a JVM.
`poe test-all`, `poe qa` and CI run them.

`ledger` marks the tests that read the ledgers (`LEDGER`: facts, probes,
replay ledgers, upstream records) and the ones that walk every docs page
(links, retired phrases): CI's `ledger` job runs them (`pytest -m ledger`)
when a pull request changes only ledgers and docs.

`platform` marks the tests whose result can differ by operating system or
processor (`PLATFORM`; another test carries `@pytest.mark.platform` itself). The
Wheels workflow runs them on every platform's wheel, and the whole suite on one.

`chaos` marks the crash-injection suite in `tests/chaos/` (`poe
test-chaos`). A run collects it only when its `-m` expression names
`chaos`, so `poe test`, `poe test-all` and CI leave it out. The few short
tests there marked `in_ci` run with the others instead.

`snapshot(path, text)` checks a test's output against the file at `path`;
`SVERIFY_UPDATE_SNAPSHOTS=1` writes it there first, so the run re-records
every snapshot it reaches (the SQL snapshots, the pipeline corpus's ledger).
Any other value, or none, compares.

`SVERIFY_SHARD=2/3` keeps the second of three shards of the selected tests
(CI splits `core` and `spark` three ways each); the shards together are the
whole run. `shards.json` (`core`) and `spark_shards.json` assign the tests CI
has timed, balanced by their durations (`sverify_dev.shard_durations`); the
others go by a hash of the node id.

`SVERIFY_ONE_CASE=1` keeps the first case of each parametrized test, and every
case of the tests in `EVERY_CASE`: CI's `outside-repo` job sets it.
"""

import hashlib
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import settings

import _default_engine
from _backends import BACKENDS

# DuckDB runs the plans a test names no engine for, and only those (#5003).
_default_engine.install()


PROFILE = os.environ.get("SVERIFY_PROFILE") or ("ci" if os.environ.get("CI") else "dev")
if PROFILE not in ("dev", "ci"):
    raise ValueError(f"SVERIFY_PROFILE={PROFILE!r}: expected 'dev' or 'ci'")
SCALE = float(os.environ.get("SVERIFY_EXAMPLES") or ("1" if PROFILE == "ci" else "0.1"))


def pytest_configure(config: pytest.Config) -> None:
    # The checker's answers go to a cache of the run's own, which its xdist
    # workers share (they inherit the environment), never the user's.
    if not hasattr(config, "workerinput") and "SVERIFY_CACHE_DIR" not in os.environ:
        config._proof_cache = tempfile.mkdtemp(prefix="sverify-test-cache-")  # type: ignore[attr-defined]
        os.environ["SVERIFY_CACHE_DIR"] = config._proof_cache  # type: ignore[attr-defined]
    config.addinivalue_line("markers", "backend(name): the backend a test runs under")
    config.addinivalue_line("markers", "slow: left out of `poe test`, run by CI and `poe test-all`")
    config.addinivalue_line("markers", "chaos: crash injection, only run by `-m chaos`")
    config.addinivalue_line("markers", "in_ci: a short test of the chaos suite, run by CI")
    config.addinivalue_line("markers", "ledger: reads the ledgers, run by CI's `ledger` job")
    config.addinivalue_line(
        "markers", "platform: its result can differ by platform, run on every platform's wheel"
    )
    config.addinivalue_line(
        "markers",
        "polars_uninspectable: its Polars plan is longer than Polars's plan formatter "
        "takes (PL-20), so the streaming check skips it: an exact double sum's limb state",
    )
    for name in BACKENDS:
        config.addinivalue_line("markers", f"{name}: set from the test's backend")
    if os.environ.get("SVERIFY_ONE_CASE"):
        config.pluginmanager.register(_OneCase())


#: `python/`.
_PYTHON = Path(__file__).resolve().parents[1]

#: The test modules that read the ledgers, from the repository's root: the
#: `ledger` mark, which CI's `ledger` job runs.
LEDGER = frozenset(
    {
        "python/tests/test_facts.py",  # the facts' checker
        "python/tests/test_bugs.py",  # the upstream records' checker
        "python/tests/test_functions.py",  # the facts Lean's tables cite
        "python/tests/test_probe.py",  # the probes' `probes.json`
        "python/tests/test_canary.py",  # the canary's `probes.json` identities
        "engines/polars/tests/test_probe_polars.py",
        "engines/polars/tests/test_polars_shims.py",  # its shims' facts, `areas.json`
        "python/tests/test_substrait_cases.py",  # Substrait's test cases, their ST entries
        "engines/duckdb/tests/test_unexplained.py",  # every disagreement's explanation
        "python/tests/test_polars_tests.py",  # the Polars replay's ledgers and triage
        "python/tests/test_case_tables.py",  # `case-differences.json`, the case tables
        "python/tests/test_engine_settings.py",  # the facts' engine settings
        "python/tests/test_realizability.py",  # the facts the obligations cite
        "python/tests/test_context.py",  # the facts its constructs cite
        "python/tests/test_spark_replay.py",  # the Spark replay's ledgers
        "engines/spark/tests/test_spark_evidence.py",  # Spark's facts and replay
        # They walk every docs page, so a docs-only change (V37) must run them.
        "python/tests/test_docs_paths.py",  # the pages' links and anchors
        "python/tests/test_retired_phrases.py",  # the retired phrases
    }
)
_LEDGER_PATHS = {_PYTHON.parent / p for p in LEDGER}

#: The test modules whose result can differ by operating system or processor, from the
#: repository's root: the `platform` mark. The Wheels workflow runs the whole suite on one
#: wheel, and only these on the others. In the two months before, two tests failed on some
#: platforms alone: `test_min_and_max_of_doubles_run_on_polars` on ARM, and
#: `test_a_commit_after_a_failed_write_may_be_another_jobs` on macOS.
PLATFORM = frozenset(
    {
        # Doubles in the engines' native code: which zero `min` gives, the sign of a new NaN,
        # the libm's `ln` and `pow`, an average that goes by the plan's shape (DD-11).
        "engines/duckdb/tests/test_duckdb_corr_range.py",
        "engines/duckdb/tests/test_duckdb_int_sums.py",
        "engines/duckdb/tests/test_duckdb_renderings.py",
        "engines/duckdb/tests/test_duckdb_stat_nan.py",
        "engines/polars/tests/test_polars.py",
        "engines/polars/tests/test_polars_cov_corr.py",
        "engines/polars/tests/test_polars_natives.py",
        "engines/polars/tests/test_polars_shims.py",
        "engines/polars/tests/test_polars_windows.py",
        "engines/spark/tests/test_negzero_spark.py",
        "engines/spark/tests/test_spark_math.py",
        "python/tests/test_aggregate.py",
        "python/tests/test_duckdb_avg_int_set.py",
        "python/tests/test_exact_sum.py",
        "python/tests/test_float32.py",
        "python/tests/test_float_bounds.py",
        "python/tests/test_floats.py",
        "python/tests/test_math.py",
        "python/tests/test_negzero_writer.py",
        "python/tests/test_numeric.py",
        "python/tests/test_round_zero_sign.py",
        "python/tests/test_signed_zero_ties.py",
        "python/tests/test_slt.py",
        # The operating system: file locks, two jobs at once, processes, threads, memory.
        "engines/polars/tests/test_polars_case_memory.py",
        "engines/spark/tests/test_spark_concurrent_runs.py",
        "python/tests/test_checker_build.py",
        "python/tests/test_checker_memory.py",
        "python/tests/test_checker_process.py",
        "python/tests/test_duckdb_lock.py",
        "python/tests/test_final_buckets_two_jobs.py",
        "python/tests/test_io_delta_race.py",
        "python/tests/test_io_iceberg_race.py",
        "python/tests/test_memory_limits.py",
        "python/tests/test_one_refresh.py",
        "python/tests/test_parts.py",
        "python/tests/test_proof_cache.py",
        "python/tests/test_sink_two_jobs.py",
        "python/tests/test_threads.py",
        "python/tests/test_two_jobs_cursor.py",
        "python/tests/test_unread_sink_two_jobs.py",
        # The checker, the one part that differs between the wheels.
        "python/tests/test_checker_cli.py",
        "python/tests/test_deep_plans.py",
        "python/tests/test_reference.py",
    }
)
_PLATFORM_PATHS = {_PYTHON.parent / p for p in PLATFORM}


_ENGINE_BEFORE = pytest.StashKey[str | None]()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item) -> Iterator[None]:
    """A test that leaves `SVERIFY_ENGINE` set would answer every later request
    for a default engine in its process: it fails (`_default_engine`)."""
    before = item.stash.get(_ENGINE_BEFORE, None)
    yield
    if (after := os.environ.get("SVERIFY_ENGINE")) != before:
        os.environ.pop("SVERIFY_ENGINE", None)
        if before is not None:
            os.environ["SVERIFY_ENGINE"] = before
        pytest.fail(f"{item.nodeid} left SVERIFY_ENGINE={after!r}, which was {before!r}")


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    item.stash[_ENGINE_BEFORE] = os.environ.get("SVERIFY_ENGINE")


def pytest_unconfigure(config: pytest.Config) -> None:
    if cache := getattr(config, "_proof_cache", None):
        shutil.rmtree(cache, ignore_errors=True)


def backend(item: pytest.Item) -> str:
    callspec = getattr(item, "callspec", None)
    for param in ("engine", "sv_engine"):  # `sv_engine`: sverify's pytest plugin
        if callspec is not None and param in callspec.params:
            return callspec.params[param]
    if mark := item.get_closest_marker("backend"):
        return mark.args[0]
    folders = (_FOLDERS.get(p) for p in Path(item.path).resolve().parents)
    return next((name for name in folders if name), "core")


#: Each engine package's test folder, `engines/<engine>/tests/`, and the backend
#: its tests run under, in subfolders too, unless they say otherwise.
_FOLDERS = {
    _PYTHON.parent / "engines" / name / "tests": name for name in BACKENDS if name != "core"
}


#: The shard tables, one per split: `core` and `spark` three ways each.
SHARDS = [Path(__file__).with_name(name) for name in ("shards.json", "spark_shards.json")]


def _shard_table(n: int) -> dict[str, int]:
    """The shard of each test, from the tables that split `n` ways."""
    found: dict[str, int] = {}
    for path in SHARDS:
        try:
            table = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if table.get("n") == n:
            found |= table["shard"]
    return found


def _shard(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Keep the shard `SVERIFY_SHARD` names (`i/n`, 1-based) of `items`."""
    spec = os.environ.get("SVERIFY_SHARD")
    if not spec:
        return
    i, n = map(int, spec.split("/"))
    if not 1 <= i <= n:
        raise pytest.UsageError(f"SVERIFY_SHARD={spec}: expected i/n with 1 <= i <= n")

    # The assignment `sverify_dev.shard_durations` balanced by CI's recorded
    # durations; a test it doesn't list goes by a hash of its node id.
    table = _shard_table(n)

    def shard(item: pytest.Item) -> int:
        if (i := table.get(item.nodeid)) is not None:
            return i
        return int(hashlib.sha256(item.nodeid.encode()).hexdigest(), 16) % n + 1

    keep = [item for item in items if shard(item) == i]
    config.hook.pytest_deselected(items=[item for item in items if shard(item) != i])
    items[:] = keep


_DELTALAKE = (
    "a case's result depends on deltalake's version, which the job takes unlocked "
    "(seen without the file's `needs_repo`)"
)

#: The tests whose first case can pass where a later one fails for want of the
#: repository or a package, and why: `SVERIFY_ONE_CASE` keeps all their cases.
#: Found by running the fast set outside the repository with every `needs_repo`
#: mark removed, and again without PyYAML and without pyiceberg.
EVERY_CASE = {
    "tests/test_public_api.py::test_every_public_name_is_documented": (
        "each case imports another module, `sverify.io` pyiceberg"
    ),
    "tests/test_skills.py::test_skill_examples_run": "each case runs another page's examples",
    "tests/test_sql_files_lineage.py::test_a_sql_file_checks_as_the_ledger_says": (
        "only its `catalogue:` cases read `catalogue/`"
    ),
    "tests/test_table_constraints.py::test_a_check_expression_is_stored_and_read_as_the_ledger_says": _DELTALAKE,  # noqa: E501
    "tests/test_table_constraints.py::test_a_table_reads_as_the_ledger_says": _DELTALAKE,
}


class _OneCase:
    """Keeps the first case of each test and all of `EVERY_CASE`'s."""

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(
        self, config: pytest.Config, items: list[pytest.Item]
    ) -> None:
        # Last, so the first case is one that `-m` and `-k` keep.
        seen: set[str] = set()
        keep, rest = [], []
        for item in items:
            test = item.nodeid.split("[")[0]
            (rest if test in seen and test not in EVERY_CASE else keep).append(item)
            seen.add(test)
        config.hook.pytest_deselected(items=rest)
        items[:] = keep


def _leave_out_chaos(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Deselect the chaos suite unless `-m` names it."""
    if "chaos" in (config.option.markexpr or ""):
        return
    chaos = [item for item in items if item.get_closest_marker("chaos")]
    if chaos:
        config.hook.pytest_deselected(items=chaos)
        items[:] = [item for item in items if not item.get_closest_marker("chaos")]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    _leave_out_chaos(config, items)
    for item in items:
        name = backend(item)
        if name not in BACKENDS:
            raise pytest.UsageError(f"{item.nodeid}: unknown backend {name!r}")
        item.add_marker(name)
        if item.path in _LEDGER_PATHS:
            item.add_marker("ledger")
        if item.path in _PLATFORM_PATHS:
            item.add_marker("platform")
        if name == "spark":
            item.add_marker("slow")
    _shard(config, items)
    if SCALE == 1:
        return
    # Parametrized items share one test function: scale each once.
    tests: dict[int, Any] = {}
    for item in items:
        test = getattr(item, "obj", None)
        if hasattr(test, "hypothesis"):
            tests[id(test)] = test
    for test in tests.values():
        given = test._hypothesis_internal_use_settings  # noqa: SLF001
        test._hypothesis_internal_use_settings = settings(  # noqa: SLF001
            given, max_examples=max(min(given.max_examples, 3), round(given.max_examples * SCALE))
        )


@pytest.fixture(autouse=True)
def _fresh_writes() -> Iterator[None]:
    """A test that patches a dialect's method writes its own SQL: the SQL and
    the refusals a test before it kept (`to_sql`'s and `writer_plan`'s, #4359)
    are forgotten after each test."""
    yield
    from sverify import engine
    from sverify.sql.core import _base

    _base.forget_written()
    engine._REFUSALS.clear()  # noqa: SLF001


@pytest.fixture(autouse=True)
def _polars_plans_stream(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """Every plan the tests run on Polars runs on the streaming engine with no
    node on the in-memory engine but those `ALLOWED_FALLBACKS` lists, each
    an operation Polars 2.2.0 cannot stream (#444). A new fallback fails the
    test that meets it, and so does a plan Polars cannot describe, except in
    a test marked `polars_uninspectable` (#2801). Where inspecting the plan
    fails otherwise, the plan's own error from `collect` stands, or else the
    test fails with the inspection's: the check never passes unchecked (#3735)."""
    try:
        from sverify_polars import engine as polars_engine
    except ImportError:
        return
    collect = polars_engine.collect
    uninspectable = request.node.get_closest_marker("polars_uninspectable") is not None

    def checked(lf):
        try:
            found, failed = polars_engine.disallowed_fallbacks(lf), None
        except Exception as e:  # noqa: BLE001 - the plan's own error comes from `collect`
            found, failed = [], e
        if uninspectable:
            found = [n for n in found if n != polars_engine.UNINSPECTABLE]
        if found:
            raise AssertionError(
                "the streaming plan runs these nodes on the in-memory engine, which "
                "polars_engine.ALLOWED_FALLBACKS does not allow:\n" + "\n".join(found)
            )
        out = collect(lf)
        if failed is not None:
            raise AssertionError("Polars ran a plan whose streaming was not checked") from failed
        return out

    monkeypatch.setattr(polars_engine, "collect", checked)


def pytest_runtest_logstart(nodeid: str, location: tuple) -> None:
    """Write the test about to run to `$SVERIFY_FUZZ_PROGRESS.<worker>`, if
    set: the nightly fuzz run (`sverify_dev.fuzz_nightly`) names the test a
    batch was on when its watchdog stopped it."""
    if path := os.environ.get("SVERIFY_FUZZ_PROGRESS"):
        worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
        Path(f"{path}.{worker}").write_text(json.dumps({"node": nodeid}), encoding="utf-8")


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    """Append each test phase's duration to `$SVERIFY_TEST_TIMINGS`, if set:
    what `sverify_dev.shard_durations` balances the shards by. Each xdist
    worker appends its own lines; the controller sees every report again, with
    the worker as its `node`, and appends none (#6137)."""
    if (path := os.environ.get("SVERIFY_TEST_TIMINGS")) and not hasattr(report, "node"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"test": report.nodeid, "s": round(report.duration, 4)}) + "\n")


@pytest.fixture(scope="session")
def spark() -> Any:
    """The Spark session of the tests (`spark_session.session`): one JVM for the
    process; without pyspark or a JVM the test is skipped."""
    from spark_session import session

    return session()


#: `SVERIFY_UPDATE_SNAPSHOTS=1`: `snapshot` writes instead of only comparing.
UPDATE_SNAPSHOTS = os.environ.get("SVERIFY_UPDATE_SNAPSHOTS") == "1"


@pytest.fixture
def snapshot() -> Callable[[Path, str], None]:
    """Check `text` against the file at `path`, after writing it there under
    `SVERIFY_UPDATE_SNAPSHOTS=1`. As bytes: a `\\r` in the text stays one, where
    `read_text` reads it as `\\n`."""

    def check(path: Path, text: str) -> None:
        if UPDATE_SNAPSHOTS:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())
        assert path.exists(), f"no snapshot {path.name}; SVERIFY_UPDATE_SNAPSHOTS=1 writes it"
        assert path.read_bytes().decode() == text, (
            f"{path.name} differs; SVERIFY_UPDATE_SNAPSHOTS=1 rewrites it"
        )

    return check


@pytest.fixture
def target(request: pytest.FixtureRequest, engine: str) -> Any:
    """What `run_plan` runs on for the test's `engine` parameter: the name, or
    for Spark the session."""
    return request.getfixturevalue("spark") if engine == "spark" else engine


# A moto S3 server and a bucket on it, for the tests that read or write an object
# store. The server runs in another process: delta-rs hangs against one in this
# process (`docs/upstream/bugs/DL-1.json`).
@pytest.fixture(scope="module")
def endpoint():
    pytest.importorskip("moto.server")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "moto.server", "-p", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            if server.poll() is not None:
                pytest.fail(f"moto's server exited with {server.returncode}")
            # Moto's own page, so that another listener on the port does not pass.
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
            try:
                conn.request("GET", "/moto-api/")
                if conn.getresponse().status == 200:
                    break
            except OSError:
                pass
            finally:
                conn.close()
            time.sleep(0.1)
        else:
            pytest.fail("moto's server did not start")
        yield url
    finally:
        server.kill()
        server.wait()


@pytest.fixture
def lake(endpoint):
    """A new bucket, and the storage options to reach it."""
    from sverify.io import Storage

    boto3 = pytest.importorskip("boto3")
    bucket = f"lake-{uuid.uuid4().hex[:12]}"
    boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id="test",
        aws_secret_access_key="test",
        region_name="us-east-1",
    ).create_bucket(Bucket=bucket)
    options = {
        "AWS_ENDPOINT_URL": endpoint,
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "AWS_REGION": "us-east-1",
        "AWS_ALLOW_HTTP": "true",
        "AWS_CONDITIONAL_PUT": "etag",
    }
    return f"s3://{bucket}", Storage(options)
