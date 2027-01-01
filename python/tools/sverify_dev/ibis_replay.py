"""Replay Ibis's own backend tests through sverify (#860).

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

Ibis's backend test suite (`ibis/backends/tests`, Apache-2.0) runs Ibis
expressions on each backend and compares the results with what Ibis's
developers expect. This module runs the suite on Ibis's DuckDB backend at
the Ibis release `uv.lock` pins (`IBIS_TAG`), with Ibis's test data
(`DATA_COMMIT`), and loads itself as a pytest plugin (`-p
sverify_dev.ibis_replay`). Every expression a test executes
(`Backend.execute`, `to_pyarrow`) is also verified by sverify and run on
DuckDB through sverify, and the rows are compared with Ibis's own. A test
that passes on DuckDB holds Ibis's expected result, so Ibis's rows are the
oracle. Each test is

* `agree`: every expression it executes is proved and gives Ibis's rows;
* `disagree`: an expression is proved and gives other rows (`side:
  "rows"`), or its run fails with an error that is no refusal (`side:
  "run"`); each is a soundness question: a fix, an issue or an engine fact;
* `refused`: sverify refuses an expression, in `verify` or, for a proved
  plan, on the way to DuckDB (`run:`); `construct` names it as the refusal
  does;
* `unproved`: sverify reads the expression but does not prove it, after
  verifying again with the preconditions it suggests
  (`Report.suggested_requires`), as a user would; `reason` says why;
* `skipped`: the test does not pass on DuckDB itself (Ibis's own xfails
  and errors), or it executes nothing the replay reads (a parameter, a
  limit).

A run that refuses Ibis's data for its preconditions is `unproved`, with the
precondition as its reason.

`python -m sverify_dev.ibis_replay` fetches the suite and the data (into
`~/.cache/sverify/ibis-replay`), replays the modules (`MODULES`, or those
named), prints the totals and with `--write` rewrites the ledgers
`python/tests/ibis_replay/<module>.json`, keeping each disagreement's and
each refusal's `issue`. `--check` fails on a new disagreement and on a
test that agreed and no longer does; other changes only print.
"""

from __future__ import annotations

import datetime as dt
import decimal
import json
import math
import os
import re
import subprocess
import tempfile
import warnings
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, cast

from sverify_dev import _git, replay_ledger
from sverify_dev.replay_ledger import normalize

ROOT = Path(__file__).resolve().parents[3]
LEDGERS = ROOT / "python" / "tests" / "ibis_replay"
IBIS_REPO = "https://github.com/ibis-project/ibis"
#: The release `uv.lock` resolves `ibis-framework` to.
IBIS_TAG = "12.0.0"
DATA_REPO = "https://github.com/ibis-project/testing-data"
#: `ibis-project/testing-data`'s master, which Ibis's CI downloads.
DATA_COMMIT = "b26bd40cf29004372319df620c4bbe41420bb6f8"
CACHE = Path(os.environ.get("SVERIFY_IBIS_REPLAY", Path.home() / ".cache/sverify/ibis-replay"))
#: The test modules of `ibis/backends/tests` the replay runs: those whose
#: tests execute relational expressions. The rest test Ibis's client,
#: its IO, UDFs and types sverify does not read (maps, JSON, structs,
#: geospatial, UUIDs).
MODULES = (
    "test_aggregation",
    "test_array",
    "test_binary",
    "test_column",
    "test_conditionals",
    "test_generic",
    "test_join",
    "test_numeric",
    "test_set_ops",
    "test_string",
    "test_temporal",
    "test_window",
)
OUTCOMES = replay_ledger.outcomes("unproved")


# -- the sources -------------------------------------------------------------


def fetch() -> Path:
    """Ibis at `IBIS_TAG` and its test data at `DATA_COMMIT`, in `CACHE`."""
    ibis_dir = CACHE / f"ibis-{IBIS_TAG}"
    if not (ibis_dir / "pyproject.toml").exists():
        ibis_dir.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["git", "clone", "-q", "--depth", "1", "--branch", IBIS_TAG, IBIS_REPO, str(ibis_dir)],
            check=True,
        )
    data = ibis_dir / "ci" / "ibis-testing-data"
    # The cache holds one data checkout: fetch again when it is at another commit.
    if not (data / "parquet").exists() or _git.head(data) != DATA_COMMIT:
        data.mkdir(parents=True, exist_ok=True)
        git = ["git", "-C", str(data)]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "sparse-checkout", "set", "parquet", "tpch"], check=True)
        subprocess.run(
            [*git, "fetch", "-q", "--depth", "1", "--filter=blob:none", DATA_REPO, DATA_COMMIT],
            check=True,
        )
        subprocess.run([*git, "checkout", "-q", "FETCH_HEAD"], check=True)
    return ibis_dir


def replay(
    modules: Sequence[str], workers: int = 2, out: Path | None = None
) -> list[dict[str, Any]]:
    """Run Ibis's tests of `modules` on DuckDB with this module as a plugin;
    one record per test, appended to `out` (a temporary file if None)."""
    ibis_dir = fetch()
    with tempfile.TemporaryDirectory() as tmp:
        out = out or Path(tmp) / "replay.jsonl"
        env = {
            # Ibis's "sandboxed" mode: no extensions from the network, no
            # geospatial tables.
            "NIX_SVERIFY_REPLAY": "1",
            "SVERIFY_IBIS_REPLAY_OUT": str(out),
            "PYTHONPATH": os.pathsep.join([str(ROOT / "python" / "tools"), str(ibis_dir)]),
        }
        # Ibis's own options need pytest-benchmark; its warnings filter turns
        # DuckDB 2's deprecations into errors.
        tests = [f"ibis/backends/tests/{m}.py" for m in modules]
        cmd = replay_ledger.pytest_command(
            "sverify_dev.ibis_replay", workers, "-m", "duckdb", *tests
        )
        return replay_ledger.run_pytest([(cmd, None)], ibis_dir, env, out)


# -- the plugin ----------------------------------------------------------------

_current = replay_ledger.Recorder("SVERIFY_IBIS_REPLAY_OUT")
_tables: dict[tuple[int, str], Any] = {}
_busy = [False]


def _value(v: Any) -> Any:
    """A value in a form two equal results share: doubles to 12 significant
    digits (sverify's plan may sum in another order), NaN as a string, the
    two zeros as one, dates and decimals as text, lists element-wise. Booleans,
    integers and doubles carry their kind, as Python's `==` equates `True`, `1`
    and `1.0`."""
    if isinstance(v, bool):
        return ("bool", v)
    if isinstance(v, int):
        return ("int", v)
    if isinstance(v, float):
        if math.isnan(v):
            return ("float", "nan")
        if math.isinf(v):
            return ("float", str(v))
        return ("float", float(f"{v:.12g}") + 0.0)
    if isinstance(v, dict):
        return tuple(sorted((k, _value(x)) for k, x in v.items()))
    if isinstance(v, list | tuple):
        return tuple(_value(x) for x in v)
    if isinstance(v, decimal.Decimal | dt.date | dt.time | dt.timedelta):
        return str(v)
    return v


def _rows(table: Any) -> list[tuple]:
    cols = [table.column(i).to_pylist() for i in range(table.num_columns)]
    return [tuple(_value(c[r]) for c in cols) for r in range(table.num_rows)]


def _key(row: tuple) -> tuple:
    return tuple((x is None, str(type(x)), str(x)) for x in row)


def same(ours: Any, theirs: Any) -> str | None:
    """None if two results hold the same rows (as multisets: the replay does
    not know which order the test reads), else why not."""
    if ours.num_rows != theirs.num_rows:
        return f"{ours.num_rows} rows, Ibis {theirs.num_rows}"
    if ours.num_columns != theirs.num_columns:
        return f"{ours.num_columns} columns, Ibis {theirs.num_columns}"
    a, b = sorted(_rows(ours), key=_key), sorted(_rows(theirs), key=_key)
    for x, y in zip(a, b, strict=True):
        if x != y:
            return f"row {x} where Ibis has {y}"
    return None


def _replay_expr(backend: Any, expr: Any, original_to_pyarrow: Any) -> dict[str, Any]:
    """Verify `expr` with sverify, run it on DuckDB and compare with Ibis."""
    import ibis.expr.operations as ops
    import ibis.expr.types as ir

    import sverify as sv
    from sverify.engine import connect, put_table

    if isinstance(expr, ir.Scalar | ir.Column):
        expr = expr.as_table()
    if not isinstance(expr, ir.Table):
        return {"outcome": "skipped", "reason": f"a {type(expr).__name__}"}
    con = connect("duckdb")
    for t in cast(Any, expr.op()).find(ops.DatabaseTable):
        key = (id(backend), t.name)  # per test: `pytest_runtest_setup` clears them
        if key not in _tables:
            _tables[key] = original_to_pyarrow(backend, t.to_expr())
        put_table(con, t.name, _tables[key])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            report = sv.verify(expr, on_inferred="warn")
            if report.verdict == sv.Verdict.UNPROVED and report.suggested_requires:
                report = sv.verify(expr, requires=report.suggested_requires, on_inferred="warn")
        except Exception as e:  # noqa: BLE001 - a construct sverify refuses
            return {"outcome": "refused", "construct": normalize(f"{type(e).__name__}: {e}")}
        if report.verdict == sv.Verdict.UNPROVED:
            why = report.issues[0].shown if report.issues else str(report.verdict)
            kind = report.issues[0].kind if report.issues else ""
            return {"outcome": "unproved", "reason": normalize(f"{kind}: {why}")}
        try:
            ours = report.run(con, "duckdb")
        except Exception as e:  # noqa: BLE001 - a run that fails
            from sverify.errors import PreconditionError, RouteError, UnsupportedError

            if os.environ.get("SVERIFY_IBIS_REPLAY_DEBUG"):
                import traceback

                traceback.print_exc()
            if isinstance(e, PreconditionError):
                return {"outcome": "unproved", "reason": normalize(f"data: {e}")}
            if isinstance(e, UnsupportedError | RouteError):
                # Proved, but no route or writer takes the plan to DuckDB.
                construct = normalize(f"run: {type(e).__name__}: {e}")
                return {"outcome": "refused", "construct": construct}
            reason = normalize(f"{type(e).__name__}: {e}")
            return {"outcome": "disagree", "side": "run", "reason": reason}
    theirs = original_to_pyarrow(backend, expr)
    if not report.deterministic and (ours.num_rows, ours.num_columns) == (
        theirs.num_rows,
        theirs.num_columns,
    ):
        # Rows that tie (a LIMIT without an order, a window's ties): every
        # pick the reference allows is right, and Ibis's is one of them. Which
        # one the rows hold is not compared, only their shape.
        return {"outcome": "agree"}
    if (diff := same(ours, theirs)) is not None:
        return {"outcome": "disagree", "side": "rows", "reason": diff[:300]}
    return {"outcome": "agree"}


def _wrap(name: str, original: Any, original_to_pyarrow: Any) -> Any:
    def wrapper(self: Any, expr: Any, *args: Any, **kwargs: Any) -> Any:
        result = original(self, expr, *args, **kwargs)
        if _busy[0] or _current["test"] is None:
            return result
        _busy[0] = True
        try:
            if kwargs.get("params") or kwargs.get("limit") not in (None, "default"):
                rec = {"outcome": "skipped", "reason": "a parameter or a limit"}
            else:
                rec = _replay_expr(self, expr, original_to_pyarrow)
        except Exception as e:  # noqa: BLE001 - the harness itself
            rec = {"outcome": "skipped", "reason": normalize(f"harness: {type(e).__name__}: {e}")}
        finally:
            _busy[0] = False
        _current["replays"].append(rec)
        return result

    wrapper.__name__ = name
    return wrapper


def pytest_configure(config: Any) -> None:
    from ibis.backends.duckdb import Backend

    to_pyarrow = Backend.to_pyarrow
    Backend.execute = _wrap("execute", Backend.execute, to_pyarrow)
    Backend.to_pyarrow = _wrap("to_pyarrow", to_pyarrow, to_pyarrow)


def pytest_collection_modifyitems(session: Any, config: Any, items: list) -> None:
    # Ibis's TPC-DS data is 112 MB; the replay loads TPC-H's only.
    from ibis.backends.duckdb.tests.conftest import TestConf

    TestConf.supports_tpcds = False


def pytest_runtest_setup(item: Any) -> None:
    # A test may create, replace or drop a table of a name another test used.
    _tables.clear()
    _current.start(item.nodeid)


def pytest_runtest_logreport(report: Any) -> None:
    _current.logreport(report)


# -- the ledgers -----------------------------------------------------------------


def classify(rec: dict[str, Any]) -> dict[str, Any]:
    """A test's outcome: its worst replay's, or `skipped`."""
    if not rec["passed"]:
        return {"outcome": "skipped", "reason": "fails or is xfailed on DuckDB in Ibis's own run"}
    return replay_ledger.worst(rec["replays"], "executes nothing")


CONSTRUCTS = LEDGERS / "constructs.json"


def waits_on(construct: str) -> dict[str, Any]:
    """What a refused construct waits on: the issue it names (`#n`), the
    issue or design reason `constructs.json` gives, or nothing."""
    if m := re.search(r"#(\d+)", construct):
        return {"issue": int(m[1])}
    for c in json.loads(CONSTRUCTS.read_text())["constructs"]:
        if c["match"] in construct:
            return {k: c[k] for k in ("issue", "design") if k in c}
    return {}


def _module(test: str) -> str:
    return test.split("::")[0].rsplit("/", 1)[-1].removesuffix(".py")


def ledgers(records: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """One ledger per module. An entry whose outcome is unchanged keeps its
    stored `issue` and `design`, where a refusal's own text and
    `constructs.json` name none (#4828)."""
    result = {}
    for module, results in replay_ledger.by_module(records, _module, classify).items():
        path = LEDGERS / f"{module}.json"
        old = json.loads(path.read_text())["results"] if path.exists() else {}
        for test, r in results.items():
            prev = old.get(test, {})
            kept = (
                {k: prev[k] for k in ("issue", "design") if k in prev}
                if prev.get("outcome") == r["outcome"]
                else {}
            )
            r.update((r["outcome"] == "refused" and waits_on(r["construct"])) or kept)
        result[module] = {
            "ibis": IBIS_TAG,
            "source": f"{IBIS_REPO}/tree/{IBIS_TAG}/ibis/backends/tests/{module}.py",
            "license": "Apache-2.0",
            "data": f"{DATA_REPO}/tree/{DATA_COMMIT}",
            "module": module,
            "summary": replay_ledger.counts(results.values(), OUTCOMES),
            "results": dict(sorted(results.items())),
        }
    return result


def changes(fresh: dict[str, dict[str, Any]]) -> tuple[list[str], list[str], list[str]]:
    """How a fresh replay differs from the stored ledgers (`replay_ledger.changes`)."""
    return replay_ledger.changes(
        fresh, LEDGERS, entries=lambda led: led["results"], name=lambda m, t: f"{m}::{t}"
    )


SUITE = replay_ledger.Suite(
    ledgers=LEDGERS,
    modules=MODULES,
    kinds=OUTCOMES,
    replay=replay,
    judge=ledgers,
    store="python -m sverify_dev.ibis_replay --write",
    changes=changes,
    stored=lambda: replay_ledger.stored(LEDGERS, "test_*.json"),
)


def main(argv: list[str] | None = None) -> int:
    replay_ledger.pin_utc()
    return SUITE.main(argv, (__doc__ or "").splitlines()[0])


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130) from None
